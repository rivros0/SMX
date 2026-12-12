import os
import datetime
import queue
import threading
import time

import data_handler
from session_manager import SessionManager
from student_card_widget import StudentCard
from activity_heatmap import ActivityHeatmap
import tkinter as tk
from tkinter import ttk, scrolledtext, messagebox
from utils import enable_mousewheel, scan_test_folder, add_tooltip

DEFAULT_SCAN_SECONDS = 3.0  # pausa tra le singole cartelle test
MIN_SCAN_SECONDS = 1.0
MAX_SCAN_SECONDS = 300.0

# Limite per ciascuna cartella: non costituisce un timeout del sistema SMB.
# Permette alla GUI di recuperare il controllo quando un thread rimane bloccato.
FOLDER_WATCHDOG_SECONDS = 30
MAX_ORPHAN_WORKERS = 2

def create_frame_live(root, global_config):
    frame = tk.Frame(root, bg='#046276')
    monitoring_active = True
    
    # === Controlli del monitoraggio: una cartella per intervallo === #
    monitoring_controls = tk.Frame(frame, bg="#046276")
    monitoring_controls.grid(row=0, column=0, padx=(10, 8), pady=5, sticky="w")

    btn_monitoring = tk.Button(
        monitoring_controls, text="● Monitoraggio attivo", width=23,
        bg="#bbf7d0", fg="#14532d", font=("Segoe UI", 9, "bold")
    )
    btn_monitoring.pack(side="left", padx=(0, 5))

    scan_seconds_var = tk.StringVar(value=str(int(DEFAULT_SCAN_SECONDS)))
    tk.Label(
        monitoring_controls, text="Intervallo (s):",
        bg="#046276", fg="white"
    ).pack(side="left")
    entry_scan_seconds = tk.Entry(
        monitoring_controls, textvariable=scan_seconds_var, width=5
    )
    entry_scan_seconds.pack(side="left", padx=(4, 0))

    # Evita che le scansioni manuali e automatiche aprano letture sovrapposte.
    scan_events = queue.Queue()
    scan_state = {
        "active": False,
        "folders": [],
        "index": 0,
        "results": {},
        "errors": 0,
        "baseline": False,
        "automatic": False,
        "scan_delay": DEFAULT_SCAN_SECONDS,
        "current": None,
        "token": 0,
        "worker": None,
        "started_at": None,
        "cancel_event": None,
        "blocked_workers": {},
        "failed_folders": set(),
    }

    lbl_ext = tk.Label(frame, text='Estensioni:', bg='white')
    lbl_ext.grid(row=0, column=1, sticky='w', padx=5, pady=5)

    entry_ext = tk.Entry(
        frame,
        width=30,
        textvariable=global_config['file_extension'],
    )
    entry_ext.grid(row=0, column=2, padx=5, pady=5, sticky='w')

    lbl_threshold = tk.Label(frame, text='Soglia Alert:', bg='white')
    lbl_threshold.grid(row=0, column=3, sticky='w', padx=5, pady=5)

    threshold_source = global_config.get('alert_threshold', 30)
    threshold_value = threshold_source.get() if hasattr(threshold_source, 'get') else threshold_source
    threshold_var = tk.StringVar(value=str(threshold_value))
    entry_threshold = tk.Entry(
        frame,
        width=10,
        textvariable=threshold_var,
    )
    entry_threshold.grid(row=0, column=4, padx=5, pady=5, sticky='w')

    # === Pulsanti controllo === #
    btn_scan = tk.Button(frame, text='Scan', width=15)
    btn_scan.grid(row=0, column=5, padx=5, pady=5)

    btn_heatmap = tk.Button(frame, text='Heatmap attività', width=17)
    btn_heatmap.grid(row=0, column=6, padx=5, pady=5)

    btn_clear = tk.Button(frame, text='Pulisci Dashboard', width=15)
    btn_clear.grid(row=0, column=7, padx=5, pady=5)

    # === Dashboard Area con Scrollbar === #
    # Contenitore esterno per la scorrimento
    dashboard_outer = tk.Frame(frame, bg='#e1e1e1', bd=2, relief='ridge')
    dashboard_outer.grid(row=1, column=0, columnspan=8, padx=10, pady=10, sticky='nsew')
    frame.grid_rowconfigure(1, weight=1)
    frame.grid_columnconfigure(0, weight=1)
    frame.grid_columnconfigure(1, weight=1)
    frame.grid_columnconfigure(2, weight=1)
    frame.grid_columnconfigure(3, weight=1)
    frame.grid_columnconfigure(4, weight=1)
    frame.grid_columnconfigure(5, weight=1)
    frame.grid_columnconfigure(6, weight=1)
    frame.grid_columnconfigure(7, weight=1)

    canvas = tk.Canvas(dashboard_outer, bg='white', highlightthickness=0)
    scrollbar = ttk.Scrollbar(dashboard_outer, orient="vertical", command=canvas.yview)
    
    # Il contenitore interno dove andremo a mettere le card
    dashboard_container = tk.Frame(canvas, bg='white')
    cards = {}  # {student_name: StudentCard}
    last_results = []
    dashboard_layout_job = None
    
    # Configurazione del canvas
    dashboard_window = canvas.create_window(
        (0, 0), window=dashboard_container, anchor="nw", tags="dashboard_inner"
    )
    canvas.configure(yscrollcommand=scrollbar.set)

    scrollbar.pack(side=tk.RIGHT, fill=tk.Y)
    canvas.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)

    def on_canvas_configure(event):
        # Forza la larghezza del contenitore interno a corrispondere alla larghezza del canvas
        canvas.itemconfigure(dashboard_window, width=event.width)
        canvas.configure(scrollregion=canvas.bbox("all"))
        if last_results:
            schedule_dashboard_layout()

    canvas.bind("<Configure>", on_canvas_configure)
    dashboard_container.bind(
        "<Configure>", lambda _event: canvas.configure(scrollregion=canvas.bbox("all"))
    )

    # === Area Log Live === #
    lbl_log = tk.Label(frame, text='Log di Sistema:', bg='white')
    lbl_log.grid(row=2, column=0, sticky='nw', padx=10, pady=(0, 2))
    
    log_area = scrolledtext.ScrolledText(frame, height=10, font=("Consolas", 9))
    log_area.grid(row=3, column=0, columnspan=8, padx=10, pady=(0, 5), sticky='nsew')
    enable_mousewheel(log_area)

    lbl_esito = tk.Label(frame, text='', fg='green', bg='white')
    lbl_esito.grid(row=4, column=1, columnspan=7, sticky='w', padx=5, pady=5)

    auto_job_id = None
    scan_poll_job = None
    scan_watchdog_job = None
    last_valid_seconds = DEFAULT_SCAN_SECONDS

    def build_session_manager():
        local_dir = global_config['local_directory'].get().strip()
        if not local_dir:
            return None
        initial_threshold = 30
        try:
            initial_threshold = int(threshold_var.get())
        except (TypeError, ValueError):
            # Un valore non numerico non blocca la frame: resta la soglia predefinita.
            pass
            
        try:
            return SessionManager(
                local_directory=local_dir,
                verification_name=global_config['verifica_name'].get(),
                alert_threshold=initial_threshold,
                remote_directory=global_config['remote_directory'].get().strip(),
                extensions=global_config['file_extension'].get().strip(),
            )
        except (OSError, ValueError):
            # Può rimanere in memoria un vecchio percorso locale che non è un
            # progetto SMX. Live deve restare apribile e chiedere di crearne/caricarne uno.
            return None

    session_manager = build_session_manager()
    heatmap_window = ActivityHeatmap(frame.winfo_toplevel())
    is_finalized = bool(session_manager and session_manager.project.manifest.get("status") == "finalized")
    if is_finalized:
        monitoring_active = False
        btn_monitoring.config(text="● Verifica terminata", bg="#e2e8f0", fg="#475569", state="disabled")

    def log_to_ui(message):
        log_area.insert(tk.END, f"[{datetime.datetime.now().strftime('%H:%M:%S')}] {message}\n")
        log_area.see(tk.END)

    def render_dashboard(risultati):
        """Ridisegna la griglia senza cambiare la dimensione delle card."""
        cards.clear()
        for widget in dashboard_container.winfo_children():
            widget.destroy()
        if not risultati or session_manager is None:
            return

        # Le card restano larghe 460 px: l'allargamento della finestra aggiunge
        # colonne (fino a tre) invece di dilatare le righe esistenti.
        available_width = max(canvas.winfo_width(), StudentCard.CARD_WIDTH + 12)
        columns = min(3, max(1, available_width // (StudentCard.CARD_WIDTH + 8)))
        for column in range(columns):
            dashboard_container.grid_columnconfigure(column, weight=0,
                                                     minsize=StudentCard.CARD_WIDTH + 8)

        def create_header(column):
            header = tk.Frame(dashboard_container, bg="#e2e8f0", width=StudentCard.CARD_WIDTH, height=30)
            header.grid(row=0, column=column, padx=4, pady=(4, 1), sticky="w")
            header.grid_propagate(False)
            header.columnconfigure(3, weight=1)
            for header_column, text, width in (
                (0, "Test / alunno", 15), (1, "Righe", 12),
                (2, "Aggiornamento", 17), (3, "Andamento", 8), (4, "", 8),
            ):
                tk.Label(header, text=text, bg="#e2e8f0", fg="#334155", anchor="w",
                         width=width, font=("Segoe UI", 8, "bold")).grid(
                    row=0, column=header_column,
                    sticky="ew" if header_column == 3 else "w", padx=5, pady=6
                )

        for column in range(columns):
            create_header(column)
        for index, (nome_dir, _num_file, _num_righe, _files, _ultima_mod, _age_str) in enumerate(risultati):
            column = index % columns
            row = index // columns + 1
            display_name = global_config.get("student_associations", {}).get(nome_dir, nome_dir)
            if "@" in display_name:
                display_name = display_name.split("@", 1)[0]
            cards[nome_dir] = StudentCard(dashboard_container, nome_dir, session_manager, row, column,
                                          display_name=display_name)
        dashboard_container.update_idletasks()
        canvas.configure(scrollregion=canvas.bbox("all"))
        if scan_state["active"] and scan_state["current"] is not None:
            set_scanning_card(scan_state["current"])

    def schedule_dashboard_layout():
        nonlocal dashboard_layout_job
        if dashboard_layout_job is not None:
            frame.after_cancel(dashboard_layout_job)
        dashboard_layout_job = frame.after(120, lambda: render_dashboard(last_results))

    def raccogli_copia_locale():
        """Copia soltanto test01…test30 dal server alla verifica locale."""
        local_dir = global_config['local_directory'].get().strip()
        remote_dir = global_config['remote_directory'].get().strip()
        if not local_dir or not remote_dir:
            lbl_esito.config(text="⚠️ Imposta Dir Remota e carica una verifica locale.", fg="red")
            return
        try:
            from project_manager import VerificationProject
            project = VerificationProject(local_dir)
            project.save(
                remote_directory=remote_dir,
                file_extensions=global_config['file_extension'].get().strip(),
            )
            collection = project.copy_from_remote(return_details=True)
            copied = collection["folders"]
            removed_files = collection["removed_files"]
            session_path = project.save_session_file()
            message = (
                f"✅ Raccolte {len(copied)} cartelle test nella Dir Locale.\n"
                f"Salvate in: {local_dir}"
            )
            lbl_esito.config(text=message, fg="green")
            log_to_ui(message)
            if removed_files:
                log_to_ui(f"Rimossi {len(removed_files)} file locali non più presenti sul server:")
                for removed_file in removed_files:
                    log_to_ui(f"  - {removed_file}")
            else:
                log_to_ui("Nessun file locale obsoleto da rimuovere.")
            log_to_ui(f"Sessione SMX aggiornata: {session_path}")
            for refresh_key in ("refresh_correzione", "refresh_export"):
                refresh = global_config.get(refresh_key)
                if callable(refresh):
                    refresh()
        except Exception as exc:
            message = f"⚠️ Raccolta non riuscita: {exc}"
            lbl_esito.config(text=message, fg="red")
            log_to_ui(message)

    collection_actions = tk.Frame(frame, bg="#046276")
    collection_actions.grid(row=4, column=0, padx=(10, 5), pady=5, sticky="w")
    btn_collect = tk.Button(
        collection_actions, text="Raccogli copia locale", command=raccogli_copia_locale,
        bg="#d9f99d", font=("Segoe UI", 9, "bold"),
    )
    btn_collect.pack(side="left")

    def finalize_delivery():
        """Crea una consegna immutabile e conserva testXX visibili nella Dir Locale."""
        nonlocal monitoring_active, auto_job_id, is_finalized
        local_dir = global_config['local_directory'].get().strip()
        remote_dir = global_config['remote_directory'].get().strip()
        if not local_dir or not remote_dir:
            messagebox.showwarning("Finalizza consegna", "Imposta Dir Remota e apri una verifica locale.")
            return
        if scan_state["active"]:
            messagebox.showwarning(
                "Scansione in corso",
                "La scansione di una cartella è ancora in corso. "
                "Sospendi il monitoraggio e ripeti la finalizzazione dopo il suo completamento."
            )
            return
        confirmed = messagebox.askyesno(
            "Finalizza consegna",
            "SMX eseguirà un'ultima raccolta dal server e creerà una sessione CONSEGNA immutabile.\n\n"
            "Le cartelle testXX resteranno visibili nella Dir Locale anche senza SMX. "
            "Il monitoraggio verrà terminato.\n\nProcedere?",
        )
        if not confirmed:
            return
        try:
            from project_manager import VerificationProject
            project = VerificationProject(local_dir)
            project.save(
                remote_directory=remote_dir,
                file_extensions=global_config['file_extension'].get().strip(),
            )
            collection, delivery_path = project.finalize_delivery()
            removed_files = collection["removed_files"]
            message = (
                "✅ Consegna finalizzata.\n"
                f"Cartelle testXX disponibili in: {local_dir}\n"
                f"Sessione immutabile: {delivery_path}"
            )
            lbl_esito.config(text="✅ Consegna finalizzata: cartelle testXX e sessione CONSEGNA salvate.", fg="green")
            log_to_ui(message)
            if removed_files:
                log_to_ui(f"Rimossi {len(removed_files)} file locali obsoleti durante la raccolta finale.")
                for removed_file in removed_files:
                    log_to_ui(f"  - {removed_file}")

            monitoring_active = False
            is_finalized = True
            if auto_job_id is not None:
                frame.after_cancel(auto_job_id)
            auto_job_id = None
            btn_monitoring.config(text="● Verifica terminata", bg="#e2e8f0", fg="#475569", state="disabled")
            btn_scan.config(state="disabled")
            btn_collect.config(state="disabled")
            btn_finalize.config(text="Consegna finalizzata", state="disabled", bg="#e2e8f0")
            messagebox.showinfo("Consegna finalizzata", message)
        except Exception as exc:
            message = f"⚠️ Finalizzazione non riuscita: {exc}"
            lbl_esito.config(text=message, fg="red")
            log_to_ui(message)

    btn_finalize = tk.Button(
        collection_actions, text="Finalizza consegna e termina verifica", command=finalize_delivery,
        bg="#fef08a", font=("Segoe UI", 9, "bold"),
    )
    btn_finalize.pack(side="left", padx=(8, 0))

    def validate_scan_interval(_event=None):
        """
        Il valore configura la pausa tra DUE cartelle, non fra due giri.
        Si acquisisce all'inizio di ciascuna scansione; un valore errato
        viene ripristinato senza interrompere un controllo già avviato.
        """
        nonlocal last_valid_seconds
        try:
            requested = float(scan_seconds_var.get().replace(",", "."))
            if requested < MIN_SCAN_SECONDS or requested > MAX_SCAN_SECONDS:
                raise ValueError("outside range")
            last_valid_seconds = requested
        except ValueError:
            scan_seconds_var.set(str(last_valid_seconds))
            lbl_esito.config(
                text="Intervallo non valido: scegliere da 1 a 300 secondi.",
                fg="#b91c1c"
            )
        return last_valid_seconds

    def cancel_scan_timer():
        """Annulla solo gli appuntamenti in Tkinter, mai un file in lettura."""
        nonlocal auto_job_id
        if auto_job_id is not None:
            try:
                frame.after_cancel(auto_job_id)
            except tk.TclError:
                pass
            auto_job_id = None

    def schedule_automatic_scan():
        """Esegue un nuovo giro dopo la pausa impostata, senza sovrapporsi."""
        nonlocal auto_job_id
        cancel_scan_timer()
        if monitoring_active and not is_finalized and not scan_state["active"]:
            delay = int(validate_scan_interval() * 1000)
            auto_job_id = frame.after(delay, aggiorna_dashboard)

    def cancel_scan_watchdog():
        """Rimuove il controllo temporizzato della lettura corrente."""
        nonlocal scan_watchdog_job
        if scan_watchdog_job is not None:
            try:
                frame.after_cancel(scan_watchdog_job)
            except tk.TclError:
                pass
            scan_watchdog_job = None

    def live_workers_still_blocked():
        """
        Scarta i thread terminati: un timeout GUI non interrompe
        una chiamata di rete già entrata nel sistema operativo.
        """
        blocked = scan_state["blocked_workers"]
        for name, worker in list(blocked.items()):
            if not worker.is_alive():
                blocked.pop(name, None)
        return len(blocked)

    def abandon_current_folder(reason):
        """
        Sblocca immediatamente il ciclo GUI e ignora i risultati tardivi.
        Il thread remoto non viene terminato forzatamente: i filesystem
        montati possono non supportare l'interruzione di una lettura.
        """
        nonlocal monitoring_active
        current = scan_state["current"]
        worker = scan_state["worker"]
        cancel_scan_watchdog()
        cancellation = scan_state["cancel_event"]
        if cancellation is not None:
            cancellation.set()
        if current and worker is not None and worker.is_alive():
            scan_state["blocked_workers"][current] = worker
        scan_state["token"] += 1
        scan_state["active"] = False
        scan_state["current"] = None
        scan_state["worker"] = None
        scan_state["cancel_event"] = None
        cancel_scan_timer()
        set_scanning_card(None)
        btn_scan.configure(state="normal")
        if not is_finalized:
            btn_collect.configure(state="normal")
            btn_finalize.configure(state="normal")
        monitoring_active = False
        btn_monitoring.configure(
            text="○ Monitoraggio sospeso", bg="#fee2e2", fg="#991b1b"
        )
        log_to_ui(reason)
        lbl_esito.configure(text=reason, fg="#b91c1c")

    def watchdog_current_folder(token, folder_name):
        """Scatta se la cartella non ha concluso la lettura entro 30 s."""
        nonlocal scan_watchdog_job
        scan_watchdog_job = None
        if not scan_state["active"] or token != scan_state["token"]:
            return
        if scan_state["current"] != folder_name:
            return

        scan_state["failed_folders"].add(folder_name)
        display_name = folder_name
        if folder_name == "__discovery__":
            display_name = "elenco cartelle remote"
        abandon_current_folder(
            "⚠️ Timeout monitoraggio: {} supera {} s. "
            "Monitoraggio sospeso; Scan manuale nuovamente disponibile. "
            "La richiesta in corso sarà temporaneamente saltata.".format(
                display_name, FOLDER_WATCHDOG_SECONDS
            )
        )

    def set_scanning_card(folder_name):
        """Spegne tutti gli spinner prima di accenderne uno soltanto."""
        for card_name, card in list(cards.items()):
            if card.winfo_exists():
                card.set_loading(card_name == folder_name)

    def update_card_result(result):
        """Aggiorna solo la card interessata, senza ricreare l'intera griglia."""
        nonlocal last_results
        name = result[0]
        associations = global_config.get("student_associations", {})
        existing = {}
        for item in last_results:
            existing[item[0]] = item
        existing[name] = result
        last_results = [
            item for key, item in sorted(existing.items())
            if associations.get(key)
        ]
        if name in cards:
            card = cards[name]
            if card.winfo_exists():
                card.update_card()

    def start_next_folder():
        """Avvia una singola lettura non concorrente per la cartella corrente."""
        nonlocal auto_job_id, scan_watchdog_job
        auto_job_id = None
        if not scan_state["active"]:
            return
        if is_finalized or (scan_state["automatic"] and not monitoring_active):
            finish_scan()
            return
        if scan_state["index"] >= len(scan_state["folders"]):
            finish_scan()
            return

        folder_name, folder_path = scan_state["folders"][scan_state["index"]]
        scan_state["index"] += 1

        # Una lettura SMB bloccata non va duplicata nello stesso percorso.
        # La scansione manuale può così proseguire sugli altri studenti.
        blocked = scan_state["blocked_workers"].get(folder_name)
        if blocked is not None and blocked.is_alive():
            log_to_ui(
                "⚠️ {} saltata: lettura precedente ancora in corso sul server.".format(
                    folder_name
                )
            )
            scan_state["errors"] += 1
            if scan_state["index"] >= len(scan_state["folders"]):
                finish_scan()
            else:
                auto_job_id = frame.after(
                    int(scan_state["scan_delay"] * 1000), start_next_folder
                )
            return

        scan_state["current"] = folder_name
        set_scanning_card(folder_name)
        token = scan_state["token"]
        scan_extension = scan_state["extensions"]
        manager = scan_state["manager"]
        baseline = scan_state["baseline"]
        cancellation = threading.Event()
        scan_state["cancel_event"] = cancellation
        scan_state["started_at"] = time.monotonic()

        def read_student_folder():
            """
            Le operazioni SMB rimangono nel thread secondario.
            Dopo una sospensione si evita di creare NUOVI snapshot;
            un'operazione SMB già iniziata non può essere interrotta qui.
            """
            try:
                result = scan_test_folder(
                    folder_name, folder_path, scan_extension,
                    count_lines=True, cancel_event=cancellation
                )
                if cancellation.is_set():
                    return

                sampled = manager.add_sample(
                    [{
                        "name": folder_name,
                        "line_count": result[2],
                        "source_folder": folder_path,
                    }],
                    baseline_override=baseline,
                    complete_cycle=False,
                )
                if cancellation.is_set():
                    return
                scan_events.put((token, "success", result, sampled))
            except Exception as error:
                if not cancellation.is_set():
                    scan_events.put((token, "error", folder_name, str(error)))

        worker = threading.Thread(target=read_student_folder, daemon=True)
        scan_state["worker"] = worker
        worker.start()
        cancel_scan_watchdog()
        scan_watchdog_job = frame.after(
            FOLDER_WATCHDOG_SECONDS * 1000,
            watchdog_current_folder,
            token, folder_name
        )

    def finish_scan():
        """Conclude il giro, preservando la baseline e aggiornando heatmap."""
        nonlocal auto_job_id, last_results
        cancel_scan_watchdog()
        set_scanning_card(None)
        if scan_state["baseline"] and scan_state["results"]:
            scan_state["manager"].complete_sampling_cycle()

        count = len(scan_state["results"])
        errors = scan_state["errors"]
        scan_state["active"] = False
        scan_state["current"] = None
        scan_state["worker"] = None
        scan_state["cancel_event"] = None
        btn_scan.configure(state="normal")
        if not is_finalized:
            btn_collect.configure(state="normal")
            btn_finalize.configure(state="normal")

        if count:
            log_to_ui(
                "Monitoraggio: {} cartelle lette; {} errori. "
                "Pausa tra cartelle: {} s.".format(
                    count, errors, scan_state["scan_delay"]
                )
            )
            associations = global_config.get("student_associations", {})
            last_results = [
                scan_state["results"][key] for key in sorted(scan_state["results"])
                if associations.get(key)
            ]
            heatmap_window.refresh(
                scan_state["manager"],
                [result[0] for result in last_results],
                associations,
                scan_state["manager"].alert_threshold,
            )
        else:
            log_to_ui("Nessuna cartella letta durante il giro di scansione.")

        if monitoring_active and not is_finalized:
            schedule_automatic_scan()

    def poll_scan_events():
        """Applica gli esiti alla GUI solo nel thread principale Tkinter."""
        nonlocal scan_poll_job, auto_job_id, last_results
        try:
            while True:
                token, status, first, second = scan_events.get_nowait()
                if token != scan_state["token"] or not scan_state["active"]:
                    continue
                cancel_scan_watchdog()
                set_scanning_card(None)
                scan_state["worker"] = None
                scan_state["cancel_event"] = None

                if status == "discovered":
                    folders = first
                    scan_state["folders"] = folders
                    if not folders:
                        lbl_esito.configure(
                            text="Nessuna cartella test trovata.", fg="orange"
                        )
                        finish_scan()
                        continue

                    # Costruisce card e intestazioni soltanto nel thread Tk.
                    associations = global_config.get("student_associations", {})
                    placeholder_results = []
                    for name, _folder in folders:
                        if associations.get(name):
                            placeholder_results.append(
                                (name, 0, 0, [], "-", "-")
                            )
                    if sorted(cards) != sorted(result[0] for result in placeholder_results):
                        last_results = placeholder_results
                        render_dashboard(last_results)

                    scan_state["current"] = None
                    start_next_folder()
                    continue

                if status == "discovery_error":
                    abandon_current_folder(
                        "⚠️ Impossibile elencare la directory remota: "
                        + str(first)
                    )
                    continue

                if status == "success":
                    result = first
                    captured = second
                    scan_state["results"][result[0]] = result
                    update_card_result(result)
                    for entry in captured:
                        if entry.get("alert_delta") is not None:
                            log_to_ui(
                                "⚠️ ALERT {}: +{} righe (soglia {}).".format(
                                    entry["file_name"], entry["alert_delta"],
                                    scan_state["manager"].alert_threshold
                                )
                            )
                else:
                    scan_state["errors"] += 1
                    log_to_ui("Lettura {} non riuscita: {}".format(first, second))

                if scan_state["index"] >= len(scan_state["folders"]):
                    finish_scan()
                elif scan_state["automatic"] and not monitoring_active:
                    finish_scan()
                else:
                    # Pausa REALE fra la fine di una richiesta e la successiva.
                    delay = int(scan_state["scan_delay"] * 1000)
                    auto_job_id = frame.after(delay, start_next_folder)
        except queue.Empty:
            pass

        if frame.winfo_exists():
            scan_poll_job = frame.after(120, poll_scan_events)

    def aggiorna_dashboard():
        """
        Avvia un giro non concorrente: test01, pausa, test02, pausa, ...
        La scansione manuale utilizza lo stesso percorso e la stessa pausa.
        """
        nonlocal auto_job_id, session_manager, last_results, scan_watchdog_job
        cancel_scan_timer()
        if is_finalized or scan_state["active"]:
            return
        blocked_count = live_workers_still_blocked()
        if blocked_count >= MAX_ORPHAN_WORKERS:
            message = (
                "⚠️ {} letture remote risultano ancora bloccate. "
                "Nuove scansioni sospese per non sovraccaricare il server."
            ).format(blocked_count)
            lbl_esito.configure(text=message, fg="red")
            log_to_ui(message)
            return
        if global_config["current_mode"].get() != "Live" and monitoring_active:
            # La scheda non visibile non deve generare traffico periodico.
            schedule_automatic_scan()
            return

        remote_path = global_config["remote_directory"].get().strip()
        if not remote_path:
            lbl_esito.config(text="⚠️ Directory remota non impostata.", fg="red")
            schedule_automatic_scan()
            return

        if session_manager is None:
            session_manager = build_session_manager()
        if session_manager is None:
            lbl_esito.config(
                text="⚠️ Crea o carica una verifica per attivare lo storico.",
                fg="red"
            )
            schedule_automatic_scan()
            return

        try:
            session_manager.alert_threshold = int(threshold_var.get())
            global_config["alert_threshold"].set(session_manager.alert_threshold)
        except (TypeError, ValueError):
            pass

        scan_state["active"] = True
        scan_state["token"] += 1
        scan_state["index"] = 0
        scan_state["errors"] = 0
        scan_state["folders"] = []
        scan_state["results"] = {}
        scan_state["current"] = "__discovery__"
        scan_state["baseline"] = session_manager._baseline_pending
        scan_state["manager"] = session_manager
        scan_state["automatic"] = monitoring_active
        scan_state["extensions"] = global_config["file_extension"].get().strip()
        scan_state["scan_delay"] = validate_scan_interval()
        btn_scan.configure(state="disabled")
        btn_collect.configure(state="disabled")
        btn_finalize.configure(state="disabled")

        token = scan_state["token"]
        cancellation = threading.Event()
        scan_state["cancel_event"] = cancellation
        scan_state["started_at"] = time.monotonic()

        def discover_folders():
            """
            Anche la verifica del mount e l'elenco delle cartelle SMB devono
            rimanere fuori dal thread grafico: possono bloccarsi senza timeout.
            """
            try:
                if not os.path.isdir(remote_path):
                    raise OSError("Directory remota non disponibile: " + remote_path)
                folders = list(data_handler._iter_test_folders(remote_path))
                if not cancellation.is_set():
                    scan_events.put((token, "discovered", folders, None))
            except Exception as error:
                if not cancellation.is_set():
                    scan_events.put((token, "discovery_error", str(error), None))

        worker = threading.Thread(target=discover_folders, daemon=True)
        scan_state["worker"] = worker
        worker.start()
        cancel_scan_watchdog()
        scan_watchdog_job = frame.after(
            FOLDER_WATCHDOG_SECONDS * 1000,
            watchdog_current_folder,
            token, "__discovery__"
        )

    def clear_dashboard():
        nonlocal last_results
        last_results = []
        cards.clear()
        for widget in dashboard_container.winfo_children():
            widget.destroy()
        canvas.configure(scrollregion=canvas.bbox("all"))

    def show_activity_heatmap():
        """Apre la vista storica Live senza avviare ulteriori scansioni remote."""
        if session_manager is None:
            messagebox.showwarning(
                "Heatmap attività",
                "Crea o carica una verifica per visualizzare i campioni del monitoraggio.",
            )
            return
        associations = global_config.get("student_associations", {})
        students = [result[0] for result in last_results]
        if not students:
            students = [name for name in associations if associations.get(name)]
        try:
            threshold = int(threshold_var.get())
        except (TypeError, ValueError):
            threshold = session_manager.alert_threshold
        heatmap_window.show(session_manager, students, associations, threshold)
        log_to_ui("Heatmap attività aperta: usa esclusivamente i campioni già registrati.")

    btn_scan.config(command=aggiorna_dashboard)
    btn_clear.config(command=clear_dashboard)
    btn_heatmap.config(command=show_activity_heatmap)

    def toggle_monitoring():
        nonlocal monitoring_active
        monitoring_active = not monitoring_active
        if monitoring_active:
            btn_monitoring.config(
                text="● Monitoraggio attivo", bg="#bbf7d0", fg="#14532d"
            )
            log_to_ui("Monitoraggio automatico attivato.")
            if not scan_state["active"]:
                aggiorna_dashboard()
        else:
            if scan_state["active"]:
                abandon_current_folder(
                    "Monitoraggio automatico interrotto dall'utente. "
                    "Scan manuale nuovamente disponibile."
                )
            else:
                cancel_scan_timer()
                btn_monitoring.config(
                    text="○ Monitoraggio sospeso", bg="#fee2e2", fg="#991b1b"
                )
                log_to_ui("Monitoraggio automatico sospeso.")

    btn_monitoring.config(command=toggle_monitoring)
    entry_scan_seconds.bind("<FocusOut>", validate_scan_interval)
    entry_scan_seconds.bind("<Return>", validate_scan_interval)

    # Suggerimenti sintetici per le operazioni che incidono sul flusso Live.
    add_tooltip(btn_monitoring, "Attiva o sospende le scansioni automatiche. Scan manuale resta sempre disponibile.")
    add_tooltip(entry_scan_seconds, "Secondi di pausa fra una cartella test e la successiva (1–300). Valore predefinito: 3.")
    add_tooltip(btn_scan, "Esegue subito una scansione sequenziale delle cartelle test; la dashboard mostra solo quelle associate.")
    add_tooltip(btn_heatmap, "Visualizza gli incrementi di righe nel tempo senza eseguire altre letture del server.")
    add_tooltip(btn_clear, "Nasconde le card dalla dashboard; non elimina storico, file o associazioni.")
    add_tooltip(btn_collect, "Copia tutte le cartelle test nella Dir Locale per proseguire correzione ed export.")
    add_tooltip(btn_finalize, "Esegue l'ultima raccolta, crea una sessione CONSEGNA immutabile e ferma il monitoraggio.")

    if is_finalized:
        btn_scan.config(state="disabled")
        btn_collect.config(state="disabled")
        btn_finalize.config(text="Consegna finalizzata", state="disabled", bg="#e2e8f0")

    def on_destroy(event):
        # I Destroy dei figli risalgono ai padri: chiudiamo i timer soltanto
        # quando viene distrutto il frame Live, non una singola card.
        nonlocal scan_poll_job
        if event.widget is not frame:
            return
        scan_state["token"] += 1
        cancellation = scan_state["cancel_event"]
        if cancellation is not None:
            cancellation.set()
        cancel_scan_timer()
        cancel_scan_watchdog()
        if scan_poll_job is not None:
            try:
                frame.after_cancel(scan_poll_job)
            except tk.TclError:
                pass
            scan_poll_job = None

    frame.bind("<Destroy>", on_destroy, add="+")
    scan_poll_job = frame.after(120, poll_scan_events)
    schedule_automatic_scan()

    global_config["refresh_live"] = aggiorna_dashboard

    # Espone lo stato delle letture al menu Modifica: il percorso remoto
    # non può essere cambiato mentre un thread elabora la vecchia cartella.
    def is_live_scanning():
        return bool(scan_state["active"])

    global_config["is_live_scanning"] = is_live_scanning

    return frame
