import os
from datetime import datetime
import tkinter as tk

import data_handler  # per riutilizzare la logica su test01..test30


# =============================================================================
#  PARSING ESTENSIONI
# =============================================================================

def parse_extensions(ext_string: str):
    """
    Converte una stringa di estensioni in una lista normalizzata.

    Esempi accettati:
      - ".cpp"
      - "cpp"
      - ".php, .html, .css"
      - "php html css"
      - "php,html css"

    Restituisce una lista di estensioni in minuscolo, con il punto iniziale:
      [".php", ".html", ".css"]
    """
    if not ext_string:
        return []

    work = ext_string.replace(";", ",")  # giusto in caso…

    tokens = []
    for chunk in work.split(","):
        chunk = chunk.strip()
        if not chunk:
            continue
        for part in chunk.split():
            part = part.strip()
            if not part:
                continue
            if not part.startswith("."):
                part = "." + part
            tokens.append(part.lower())

    seen = set()
    result = []
    for t in tokens:
        if t not in seen:
            seen.add(t)
            result.append(t)
    return result


def enable_mousewheel(widget):
    """Rende affidabile lo scorrimento con rotella per Text e ScrolledText."""
    def on_enter(_event):
        widget.focus_set()

    def on_wheel(event):
        step = -1 if event.delta > 0 else 1
        widget.yview_scroll(step, "units")
        return "break"

    widget.bind("<Enter>", on_enter, add="+")
    widget.bind("<MouseWheel>", on_wheel, add="+")


class ToolTip:
    """Suggerimento leggero mostrato quando il mouse resta su un widget."""

    def __init__(self, widget, text, delay=550):
        self.widget = widget
        self.text = text
        self.delay = delay
        self._after_id = None
        self._window = None
        widget.bind("<Enter>", self._schedule, add="+")
        widget.bind("<Leave>", self.hide, add="+")
        widget.bind("<ButtonPress>", self.hide, add="+")
        widget.bind("<Destroy>", self.hide, add="+")

    def _schedule(self, _event=None):
        self.hide()
        self._after_id = self.widget.after(self.delay, self.show)

    def show(self):
        self._after_id = None
        if self._window is not None or not self.text:
            return
        try:
            window = tk.Toplevel(self.widget)
            window.wm_overrideredirect(True)
            window.wm_geometry(
                "+{}+{}".format(self.widget.winfo_rootx() + 14, self.widget.winfo_rooty() + self.widget.winfo_height() + 8)
            )
            tk.Label(
                window, text=self.text, justify="left", wraplength=360,
                bg="#1e293b", fg="white", padx=8, pady=5,
                font=("Segoe UI", 9), relief="solid", borderwidth=1,
            ).pack()
            self._window = window
        except tk.TclError:
            self._window = None

    def hide(self, _event=None):
        if self._after_id is not None:
            try:
                self.widget.after_cancel(self._after_id)
            except tk.TclError:
                pass
            self._after_id = None
        if self._window is not None:
            try:
                self._window.destroy()
            except tk.TclError:
                pass
            self._window = None


def add_tooltip(widget, text):
    """Collega un tooltip a un controllo e restituisce l'oggetto creato."""
    return ToolTip(widget, text)


def student_surname_for_display(association):
    """
    Mostra soltanto il cognome associato a una postazione.

    Per le email scolastiche nel formato cognome.nome@dominio usa la parte
    precedente al primo punto; supporta anche nominativi separati da spazi
    o underscore. L'associazione originale rimane invariata nel progetto.
    """
    import re

    value = str(association or "").strip()
    if not value:
        return "—"

    local_part = value.split("@", 1)[0].strip()
    tokens = re.split(r"[.\\s_]+", local_part, maxsplit=1)
    surname = tokens[0].strip()
    if not surname:
        return "—"
    return surname.capitalize()


# =============================================================================
#  UTILITÀ PER LA SCHEDA "CORREZIONE"
# =============================================================================

def update_directory_listing(directory, entry_extension, report_text):
    """
    Popola la text-area di report con l'elenco dei file trovati nella directory
    (ricerca ricorsiva), filtrando per UNA O PIÙ estensioni.
    """
    report_text.delete("1.0", "end")

    if not directory or not os.path.isdir(directory):
        report_text.insert("end", "Directory non valida o inesistente.\n")
        return

    ext_string = entry_extension.get().strip() if hasattr(entry_extension, "get") else str(entry_extension).strip()
    exts = parse_extensions(ext_string)

    report_text.insert("end", f"Scansione di:\n  {directory}\n")
    if exts:
        report_text.insert("end", f"Filtri estensioni: {', '.join(exts)}\n\n")
    else:
        report_text.insert("end", "Nessun filtro di estensione applicato.\n\n")

    for root, _dirs, files in os.walk(directory):
        for file in files:
            if not exts:
                match = True
            else:
                fname = file.lower()
                match = any(fname.endswith(e) for e in exts)
            if match:
                file_path = os.path.join(root, file)
                report_text.insert("end", f"{file_path}\n")

    report_text.see("end")


def count_directory_content(directory, entry_extension):
    """
    Conta:
      - quante sottocartelle
      - quanti file totali
      - quanti file con le estensioni selezionate
      - l'elenco dei file con quelle estensioni

    Restituisce: (num_folders, num_files, num_extension_files, extension_files)
    """
    num_folders = 0
    num_files = 0
    num_extension_files = 0
    extension_files = []

    ext_string = entry_extension.get().strip() if hasattr(entry_extension, "get") else str(entry_extension).strip()
    exts = parse_extensions(ext_string)

    for _root, dirs, files in os.walk(directory):
        num_folders += len(dirs)
        num_files += len(files)

        if exts:
            current_extension_files = [
                f for f in files if any(f.lower().endswith(e) for e in exts)
            ]
        else:
            current_extension_files = list(files)

        num_extension_files += len(current_extension_files)
        extension_files += current_extension_files

    return num_folders, num_files, num_extension_files, extension_files


def check_directory_content(base_directory, subdir, tree, entry_extension):
    """
    Calcola le statistiche sulla sottocartella `subdir` e inserisce una riga
    nella Treeview (Correzione / Preparazione).
    """
    full_path = os.path.join(base_directory, subdir)
    num_folders, num_files, num_extension_files, extension_files = count_directory_content(
        full_path, entry_extension
    )

    # NOTA: ci aspettiamo che l'albero abbia anche una colonna "mix_file":
    # per le schede che non la usano mettiamo stringa vuota.
    tree.insert(
        "",
        "end",
        values=(
            subdir,
            num_folders,
            num_files,
            num_extension_files,
            ", ".join(extension_files),
            "",
        ),
    )


def update_subdirectories_list(selected_directory, tree, entry_extension):
    """
    Elenca le sottodirectory immediate di `selected_directory`, le ordina
    alfabeticamente e per ciascuna calcola le statistiche inserendole
    nella Treeview.
    """
    if not selected_directory or not os.path.isdir(selected_directory):
        tree.delete(*tree.get_children())
        return

    subdirectories = [
        d for d in os.listdir(selected_directory)
        if os.path.isdir(os.path.join(selected_directory, d))
        and data_handler.is_local_student_folder(d)
    ]
    subdirectories.sort()

    tree.delete(*tree.get_children())
    for subdir in subdirectories:
        check_directory_content(selected_directory, subdir, tree, entry_extension)


# =============================================================================
#  UTILITÀ PER LA SCHEDA "LIVE"
# =============================================================================

def _format_age(last_mod_timestamp: float | None) -> str:
    """
    Converte un timestamp di ultima modifica in una stringa del tipo:
      - "2g 3h"
      - "3h 15m"
      - "12m"
      - "<1m"
    """
    if last_mod_timestamp is None:
        return "-"

    dt = datetime.fromtimestamp(last_mod_timestamp)
    now = datetime.now()
    delta = now - dt

    days = delta.days
    seconds = delta.seconds
    hours = seconds // 3600
    minutes = (seconds % 3600) // 60

    if days > 0:
        return f"{days}g {hours}h"
    if hours > 0:
        return f"{hours}h {minutes}m"
    if minutes > 0:
        return f"{minutes}m"
    return "<1m"


def scan_test_folder(folder_name, folder_path, extension, count_lines=False, cancel_event=None):
    """
    Legge una sola cartella remota, senza scandire le altre postazioni.

    Restituisce la stessa tupla già utilizzata dalla dashboard Live:
    (cartella, file, righe, percorsi_relativi, modifica, età).
    """
    exts = parse_extensions(str(extension).strip())
    files_found = []
    total_lines = 0
    last_mod = None

    def on_walk_error(_error):
        # Un file temporaneamente non disponibile non ferma le altre letture.
        return

    for current_root, _directories, files in os.walk(folder_path, onerror=on_walk_error):
        # La cancellazione è cooperativa: non può interrompere un'operazione
        # SMB già in corso, ma evita di avviare altre letture quando ritorna.
        if cancel_event is not None and cancel_event.is_set():
            break
        for file_name in files:
            if cancel_event is not None and cancel_event.is_set():
                break
            matched = not exts
            if exts:
                matched = any(file_name.lower().endswith(ext) for ext in exts)
            if not matched:
                continue

            full_path = os.path.join(current_root, file_name)
            relative_path = os.path.relpath(full_path, folder_path)
            files_found.append(relative_path)

            try:
                modified = os.path.getmtime(full_path)
                if last_mod is None or modified > last_mod:
                    last_mod = modified
            except OSError:
                continue

            if count_lines:
                try:
                    try:
                        with open(full_path, "r", encoding="utf-8") as source:
                            total_lines += sum(1 for _line in source)
                    except UnicodeDecodeError:
                        with open(full_path, "r", encoding="latin-1", errors="replace") as source:
                            total_lines += sum(1 for _line in source)
                except OSError:
                    continue

    files_found.sort()
    last_mod_str = "-"
    if last_mod is not None:
        last_mod_str = datetime.fromtimestamp(last_mod).strftime("%Y-%m-%d %H:%M:%S")

    line_count = None
    if count_lines:
        line_count = total_lines
    return (
        folder_name, len(files_found), line_count, files_found,
        last_mod_str, _format_age(last_mod)
    )


def scan_remote_directory(remote_directory, extension, count_lines=False):
    """
    Compatibilità con tutte le chiamate precedenti: esegue la scansione
    sequenziale completa, delegando ogni singola cartella a scan_test_folder.
    """
    results = []
    if not remote_directory or not os.path.isdir(remote_directory):
        return results

    for folder_name, folder_path in data_handler._iter_test_folders(remote_directory):
        if not os.path.isdir(folder_path):
            continue
        result = scan_test_folder(folder_name, folder_path, extension, count_lines)
        results.append(result)

    results.sort(key=lambda result: result[0])
    return results


def copy_test_directories(remote_directory, destination_root, nome_verifica):
    """
    Copia SOLO le cartelle test01..test30 esistenti da `remote_directory`
    dentro una nuova cartella creata sotto `destination_root`.
    """
    nome_verifica = (nome_verifica or "").strip()
    if not nome_verifica:
        return "⚠️ Nome verifica mancante."

    if not remote_directory or not os.path.isdir(remote_directory):
        return "⚠️ Directory remota non valida."

    if not destination_root or not os.path.isdir(destination_root):
        return "⚠️ Directory di destinazione non valida."

    from datetime import datetime as _dt

    timestamp = _dt.now().strftime("%Y%m%d_%H-%M")
    dest_base = os.path.join(destination_root, f"{timestamp}_{nome_verifica}")
    os.makedirs(dest_base, exist_ok=True)

    copied = data_handler._copy_test_folders(remote_directory, dest_base, report_text=None)

    if not copied:
        return f"⚠️ Nessuna cartella test01–test30 trovata in {remote_directory}."

    return f"✅ Copiate {len(copied)} cartelle di test in {dest_base}."


# =============================================================================
#  WRAPPER DI COMPATIBILITÀ
# =============================================================================

def choose_directory(lbl_directory, update_directory_listing_func, update_subdirectories_list_func):
    data_handler.choose_directory(lbl_directory, update_directory_listing_func, update_subdirectories_list_func)


def open_selected_directory(selected_directory):
    data_handler.open_selected_directory(selected_directory)
