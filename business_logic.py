import os
import io
from datetime import datetime
import textwrap
import re
from tkinter import messagebox

from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.platypus import SimpleDocTemplate, Preformatted
from reportlab.pdfgen import canvas

from PyPDF2 import PdfReader, PdfWriter


# =============================================================================
#  COSTANTI GLOBALI PER I FILE DI MIX
# =============================================================================

FLAG_END_INTRO = "###__END_INTRO__###"


def _student_associations(base_directory):
    """Legge le associazioni salvate nel progetto, senza rendere obbligatorio il manifest."""
    try:
        from project_manager import VerificationProject
        return dict(VerificationProject(base_directory).manifest.get("student_associations", {}))
    except Exception:
        return {}


def _test_key_from_folder(folder_name):
    match = re.search(r"(?:^|__)test(0[1-9]|[12][0-9]|30)$", str(folder_name), re.IGNORECASE)
    return "test" + match.group(1) if match else str(folder_name)


def student_header(base_directory, folder_name):
    """Etichetta completa per ogni elaborato: cartella test e email dell'alunno."""
    student = _student_associations(base_directory).get(_test_key_from_folder(folder_name), "")
    return str(folder_name) + (" — " + str(student) if student else "")


def build_export_header(base_directory, folder_name, header_options=None,
                        class_name="", student_page_number=None, student_page_total=None):
    """
    Crea un'intestazione su due righe, rispettando le opzioni Export.

    Riga 1: Classe | Alunno
    Riga 2: Cartella di test | Data (gg/mm/aaaa)

    Ogni elemento resta facoltativo. Se una riga non contiene elementi
    selezionati, viene omessa senza aggiungere spazi vuoti al PDF.
    """
    options = {
        "class": True, "student": True, "folder": True, "date": True
    }
    if header_options is not None:
        for key in options:
            if key in header_options:
                options[key] = bool(header_options[key])

    actual_class = str(class_name).strip()
    if not actual_class:
        try:
            from project_manager import VerificationProject
            actual_class = str(
                VerificationProject(base_directory).manifest.get("class_name", "")
            ).strip()
        except (OSError, ValueError, KeyError):
            actual_class = ""

    associations = _student_associations(base_directory)
    test_folder = _test_key_from_folder(folder_name)

    first_row = []
    second_row = []

    if options["class"]:
        first_row.append("Classe: " + (actual_class or "—"))
    if options["student"]:
        student = str(associations.get(test_folder, "")).strip()
        first_row.append("Alunno: " + (student or "—"))

    if options["folder"]:
        second_row.append("Cartella di test: " + test_folder)
    if options["date"]:
        second_row.append("Data: " + datetime.now().strftime("%d/%m/%Y"))
    if student_page_number is not None and student_page_total is not None:
        second_row.append(
            "Pagina prova: {} di {}".format(student_page_number, student_page_total)
        )

    rows = []
    if first_row:
        rows.append("    |    ".join(first_row))
    if second_row:
        rows.append("    |    ".join(second_row))

    return "\n".join(rows)


# =============================================================================
#  FUNZIONI DI SUPPORTO
# =============================================================================


def _extract_directory(lbl_or_var_directory):
    """
    Estrae il percorso stringa dalla label o dalla StringVar.
    Restituisce sempre una stringa (eventualmente vuota).
    """
    if lbl_or_var_directory is None:
        return ""
    # Può essere una Label (con .cget) o una StringVar (con .get)
    if hasattr(lbl_or_var_directory, "cget"):
        return str(lbl_or_var_directory.cget("text")).strip()
    if hasattr(lbl_or_var_directory, "get"):
        return str(lbl_or_var_directory.get()).strip()
    return str(lbl_or_var_directory).strip()


def _normalize_text(text):
    """
    Normalizza il testo per evitare problemi di encoding e a capo.
    """
    if text is None:
        return ""
    text = str(text)
    text = text.replace("\r\n", "\n")
    text = text.replace("\r", "\n")
    text = text.replace("\t", "    ")
    text = text.replace("\u00a0", " ")
    return text


def _parse_extensions(ext_value):
    """
    Converte il contenuto del campo estensioni in una lista normalizzata.

    Esempi accettati:
      ".php"
      "php html css"
      ".php, .html, .css"

    Restituisce sempre un elenco del tipo: [".php", ".html", ".css"]
    """
    if ext_value is None:
        return []

    if isinstance(ext_value, list) or isinstance(ext_value, tuple):
        raw_items = []
        i = 0
        while i < len(ext_value):
            raw_items.append(str(ext_value[i]))
            i = i + 1
        joined = " ".join(raw_items)
    else:
        joined = str(ext_value)

    separators = [",", ";"]
    i = 0
    while i < len(separators):
        sep = separators[i]
        joined = joined.replace(sep, " ")
        i = i + 1

    parts = joined.split()

    extensions = []
    i = 0
    while i < len(parts):
        part = parts[i].strip()
        if part != "":
            if not part.startswith("."):
                part = "." + part
            extensions.append(part.lower())
        i = i + 1

    return extensions


def wrap_preserve_indent(text, width):
    """
    Esegue il wrapping del testo preservando l'indentazione di ogni riga.
    Usato per rendere più leggibile il codice nei PDF.
    """
    if text is None:
        return ""

    lines = str(text).splitlines()
    wrapped_lines = []
    i = 0
    while i < len(lines):
        line = lines[i]
        leading_spaces = len(line) - len(line.lstrip(" "))
        indent = " " * leading_spaces
        stripped = line.lstrip(" ")
        if stripped == "":
            wrapped_lines.append("")
        else:
            wrapped = textwrap.wrap(stripped, width=width - leading_spaces) or [""]
            j = 0
            while j < len(wrapped):
                wrapped_lines.append(indent + wrapped[j])
                j = j + 1
        i = i + 1

    return "\n".join(wrapped_lines)


def estrai_contenuto_per_pdf_da_mix(mix_text, folder_name=""):
    """
    Restituisce la parte di testo di un file di mix che deve essere
    inclusa nel PDF finale.

    Logica:
      - se trova una riga che corrisponde esattamente a FLAG_END_INTRO
        (ignorando spazi all'inizio e alla fine), restituisce tutto ciò
        che viene DOPO quella riga;
      - se la flag non è presente, restituisce il testo originale
        (retrocompatibilità con vecchi file di mix).

    L'eventuale riga iniziale con il nome della cartella viene rimossa
    dal PDF: la stessa informazione, insieme all'email, è già presente
    nell'intestazione di ogni pagina.
    """
    if mix_text is None:
        return ""

    text = str(mix_text)

    if "\r\n" in text:
        separator = "\r\n"
        lines = text.split("\r\n")
    else:
        separator = "\n"
        lines = text.split("\n")

    start_index = 0
    index = 0
    found_flag = False

    while index < len(lines):
        current_line = lines[index]
        if current_line.strip() == FLAG_END_INTRO:
            found_flag = True
            start_index = index + 1
            break
        index = index + 1

    if not found_flag:
        return text

    body_lines = []
    index = start_index
    while index < len(lines):
        body_lines.append(lines[index])
        index = index + 1

    # Il file mix mantiene facoltativamente il nome della subdirectory,
    # utile come metadato di testo. Nel PDF evitiamo però di stamparlo
    # due volte perché compare già nell'intestazione.
    if folder_name:
        while body_lines and body_lines[0].strip() == "":
            body_lines.pop(0)
        if body_lines and body_lines[0].strip() == str(folder_name).strip():
            body_lines.pop(0)
            while body_lines and body_lines[0].strip() == "":
                body_lines.pop(0)

    body_text = separator.join(body_lines)

    return body_text.lstrip("\r\n")

def _add_header_to_page(page, header_text):
    """
    Aggiunge l'intestazione nell'area superiore di ogni pagina PDF.

    Il testo viene disposto su un massimo di due righe:
      1. Classe e Alunno
      2. Cartella di test e Data

    La larghezza è misurata realmente con ReportLab. Se necessario, il
    carattere viene ridotto e poi compresso orizzontalmente: non tronchiamo
    mai l'indirizzo dell'alunno e non disegniamo fuori dai margini.
    """
    if page is None or not str(header_text).strip():
        return

    from reportlab.pdfbase.pdfmetrics import stringWidth

    try:
        media_box = page.mediabox
        width = float(media_box.width)
        height = float(media_box.height)
    except Exception:
        width = A4[0]
        height = A4[1]

    margin_x = 35.0
    right_margin = 35.0
    available_width = max(25.0, width - margin_x - right_margin)
    font_name = "Helvetica-Bold"
    preferred_size = 9.0
    minimum_size = 7.0
    line_spacing = 15.0
    baseline_y = height - 31.0

    rows = [row.strip() for row in str(header_text).splitlines() if row.strip()]
    if not rows:
        return

    buffer_stream = io.BytesIO()
    overlay = canvas.Canvas(buffer_stream, pagesize=(width, height))

    for row_index, row_text in enumerate(rows):
        font_size = preferred_size
        text_width = stringWidth(row_text, font_name, font_size)

        # Dimensione del carattere limitata per mantenere la leggibilità.
        while text_width > available_width and font_size > minimum_size:
            font_size = max(minimum_size, font_size - 0.25)
            text_width = stringWidth(row_text, font_name, font_size)

        text_object = overlay.beginText()
        text_object.setTextOrigin(margin_x, baseline_y - row_index * line_spacing)
        text_object.setFont(font_name, font_size)

        # Per pagine strette o indirizzi molto lunghi, preserviamo il testo
        # completo riducendo esclusivamente la scala orizzontale.
        if text_width > available_width:
            text_object.setHorizScale(100.0 * available_width / text_width)

        text_object.textOut(row_text)
        overlay.drawText(text_object)

    overlay.save()
    buffer_stream.seek(0)

    try:
        overlay_reader = PdfReader(buffer_stream)
        page.merge_page(overlay_reader.pages[0])
    except Exception:
        # Come nella funzione originale, l'eventuale overlay non deve
        # bloccare la creazione dei PDF contenenti gli elaborati.
        pass



def _number_source_lines(text):
    """
    Numera le righe logiche del singolo sorgente prima dell'impaginazione.

    Ogni file riparte da 1. Le righe vuote vengono conteggiate; le righe
    visivamente a capo per il wrapping PDF non ricevono nuovi numeri.
    """
    lines = _normalize_text(text).splitlines()
    if not lines:
        return ""
    width = max(3, len(str(len(lines))))
    numbered = []
    for line_index, line_text in enumerate(lines, start=1):
        numbered.append(
            "{number:>{width}} | {text}".format(
                number=line_index, width=width, text=line_text
            )
        )
    return "\n".join(numbered)


def _number_legacy_mix_sources(text):
    """
    Applica la numerazione anche ai mix storici, riconoscendo i separatori
    già presenti. L'intestazione di ogni file non è una riga di codice.
    """
    separator = "###############################################################"
    lines = _normalize_text(text).splitlines()
    result = []
    index = 0

    while index < len(lines):
        line = lines[index]
        if line.strip() != separator:
            result.append(line)
            index += 1
            continue

        # Struttura del mix: separatore, riga vuota, nome file, contenuto.
        result.append(line)
        index += 1
        if index < len(lines) and not lines[index].strip():
            result.append(lines[index])
            index += 1
        if index < len(lines):
            result.append(lines[index])
            index += 1

        # Le righe vuote del separatore successivo non appartengono al
        # sorgente. Vengono preservate senza numerazione.
        source_lines = []
        while index < len(lines) and lines[index].strip() != separator:
            source_lines.append(lines[index])
            index += 1
        while source_lines and source_lines[-1] == "":
            source_lines.pop()
        numbered = _number_source_lines("\n".join(source_lines))
        if numbered:
            result.extend(numbered.splitlines())
        result.append("")
        result.append("")

    return "\n".join(result)


def _decorate_student_pages(writer, base_directory, folder_name,
                            header_options=None, class_name=""):
    """
    Intesta tutte le pagine del singolo elaborato DOPO averle generate.

    Questo garantisce che 'n di m' comprenda testi e PDF consegnati dal
    medesimo alunno, ma escluda le pagine bianche aggiunte dal MegaMerge.
    """
    options = header_options or {}
    show_student_number = bool(options.get("student_page", False))
    total = len(writer.pages)
    if total == 0:
        return writer

    # IMPORTANTE: PyPDF2 non può importare in sicurezza i font di un
    # overlay ReportLab direttamente in una pagina già appartenente al
    # PdfWriter finale. Cloniamo la pagina in un nuovo writer DOPO l'overlay,
    # così i riferimenti indiretti alle risorse del font vengono risolti.
    stamped_writer = PdfWriter()
    for page_index, page in enumerate(writer.pages, start=1):
        current = None
        count = None
        if show_student_number:
            current = page_index
            count = total
        header = build_export_header(
            base_directory, folder_name, header_options, class_name,
            student_page_number=current, student_page_total=count
        )
        if header:
            _add_header_to_page(page, header)
        stamped_writer.add_page(page)
    return stamped_writer


def add_document_page_numbers(writer):
    """
    Numera tutte le pagine del MegaMerge, incluse le pagine bianche
    necessarie alla stampa fronte/retro. Non modifica i PDF individuali.
    """
    from reportlab.pdfbase.pdfmetrics import stringWidth

    total = len(writer.pages)
    stamped_writer = PdfWriter()
    for index, page in enumerate(writer.pages, start=1):
        width = float(page.mediabox.width)
        height = float(page.mediabox.height)
        label = "Pagina {} di {}".format(index, total)
        font_name = "Helvetica"
        font_size = 8.5
        margin = 30.0
        baseline = 22.0
        left = max(8.0, width - margin - stringWidth(label, font_name, font_size))

        buffer = io.BytesIO()
        overlay = canvas.Canvas(buffer, pagesize=(width, height))
        overlay.setFont(font_name, font_size)
        overlay.drawString(left, baseline, label)
        overlay.save()
        buffer.seek(0)
        page.merge_page(PdfReader(buffer).pages[0])
        stamped_writer.add_page(page)

    return stamped_writer


# =============================================================================
#  CREAZIONE FILE MIX
# =============================================================================


def mix_files(lbl_or_var_directory,
              entry_prompt,
              entry_extension,
              tree,
              report_text,
              include_prompt,
              include_subdir=False, excluded_names=""):
    """
    Funzione principale richiamata dalla scheda di Correzione per creare
    tutti i file di mix all'interno della directory 00_MixOutput.

    Parametri:
      - lbl_or_var_directory : Label o StringVar con la directory selezionata
      - entry_prompt         : widget Text contenente il prompt/intro
      - entry_extension      : widget Entry con le estensioni
      - tree                 : Treeview con elenco subdirectory (testXX)
      - report_text          : widget Text per il log
      - include_prompt       : bool, include o meno l'intro nel mix
      - include_subdir       : compatibilità con versioni precedenti; i nuovi
                               flussi non lo usano perché il PDF ha già una
                               intestazione completa con test e alunno.
    """
    base_dir = _extract_directory(lbl_or_var_directory)

    report_text.delete("1.0", "end")

    if base_dir == "" or not os.path.isdir(base_dir):
        messagebox.showwarning(
            "Attenzione",
            "Directory di lavoro non valida.\nSeleziona una directory dalla GUI."
        )
        return

    prompt_string = entry_prompt.get("1.0", "end").strip()
    extensions_text = entry_extension.get()

    if extensions_text.strip() == "":
        messagebox.showwarning(
            "Attenzione",
            "Specificare almeno una estensione per i file da mixare."
        )
        return

    extensions = _parse_extensions(extensions_text)

    output_directory = os.path.join(base_dir, "00_MixOutput")
    try:
        os.makedirs(output_directory, exist_ok=True)
    except Exception as exc:
        messagebox.showerror(
            "Errore",
            "Impossibile creare la directory 00_MixOutput:\n" + str(exc)
        )
        return

    report_text.insert("end", "Inizio creazione dei file di mix...\n")

    # Azzeriamo prima la colonna "mix_file" per tutte le righe
    items = tree.get_children()
    idx = 0
    while idx < len(items):
        item_id = items[idx]
        try:
            tree.set(item_id, "mix_file", "")
        except Exception:
            # In caso di problemi non blocchiamo l'esecuzione
            pass
        idx = idx + 1

    # Ora creiamo i file di mix e aggiorniamo la tabella
    items = tree.get_children()
    idx = 0
    while idx < len(items):
        item_id = items[idx]
        values = tree.item(item_id, "values")
        if values and len(values) > 0:
            subdir = str(values[0]).strip()
            if subdir != "" and not subdir.startswith("00"):
                msg, mix_path = create_mix_file(
                    base_directory=base_dir,
                    subdir=subdir,
                    prompt_string=prompt_string,
                    extensions=extensions,
                    output_directory=output_directory,
                    include_prompt=include_prompt,
                    include_subdir=include_subdir,
                    excluded_names=excluded_names,
                )

                # Log dell'operazione
                report_text.insert("end", msg)

                # Se il file di mix è stato creato correttamente,
                # aggiorniamo la colonna "mix_file" della riga corrispondente
                if mix_path is not None and mix_path != "":
                    try:
                        tree.set(item_id, "mix_file", mix_path)
                    except Exception:
                        # Non blocchiamo in caso di errore sulla Treeview
                        pass

        idx = idx + 1

    report_text.insert("end", "Creazione dei file di mix completata.\n")

    report_text.see("end")


# =============================================================================
# SELEZIONE COMUNE DEI FILE DELLA VERIFICA
# =============================================================================

def selected_source_files(directory, extensions, excluded_names=""):
    """Seleziona ricorsivamente i file, senza entrare nelle cartelle di servizio."""
    extensions = _parse_extensions(extensions)
    excluded = set()
    for name in str(excluded_names or "").replace(";", ",").split(","):
        if name.strip():
            excluded.add(name.strip().casefold())
    paths = []
    for root, dirs, files in os.walk(directory):
        dirs[:] = sorted(d for d in dirs if not d.startswith("00"))
        for name in sorted(files):
            if name.casefold() in excluded:
                continue
            if any(name.lower().endswith(ext) for ext in extensions):
                paths.append(os.path.join(root, name))
    return paths


def read_source_text(path):
    """Estrae il testo PDF senza leggere i dati binari come codice."""
    if path.lower().endswith(".pdf"):
        reader = PdfReader(path)
        parts = []
        for index, page in enumerate(reader.pages, 1):
            content = page.extract_text()
            if not content or not content.strip():
                content = "[Pagina senza testo estraibile]"
            parts.append("[Pagina " + str(index) + "]\n" + content)
        return "\n\n".join(parts)
    try:
        with open(path, "r", encoding="utf-8") as source:
            return source.read()
    except UnicodeDecodeError:
        with open(path, "r", encoding="latin-1", errors="replace") as source:
            return source.read()


def create_mix_file(base_directory,
                    subdir,
                    prompt_string,
                    extensions,
                    output_directory,
                    include_prompt,
                    include_subdir, excluded_names=""):
    """
    Crea il file di mix per una specifica subdirectory (es. test01).

    - Cerca ricorsivamente tutti i file con le estensioni indicate;
    - Ignora qualunque sottocartella che inizi con '00';
    - Scrive un file '<subdir>_mix.txt' nella directory 00_MixOutput.
    - Estrae il testo dei PDF selezionati e applica le esclusioni per nome.
    """
    if not isinstance(extensions, list) and not isinstance(extensions, tuple):
        extensions = _parse_extensions(extensions)

    normalized_exts = []
    i = 0
    while i < len(extensions):
        ext = str(extensions[i]).strip().lower()
        if ext != "":
            if not ext.startswith("."):
                ext = "." + ext
            normalized_exts.append(ext)
        i = i + 1

    full_path = os.path.join(base_directory, subdir)
    mix_file_path = os.path.join(output_directory, subdir + "_mix.txt")

    try:
        files_to_mix = selected_source_files(full_path, normalized_exts, excluded_names)
        warnings = []

        if len(files_to_mix) == 0:
            message = (
                "Nessun file con estensioni "
                + ", ".join(normalized_exts)
                + " trovato nella subdirectory "
                + subdir
                + " (sottocartelle '00*' escluse). File di mix NON creato.\n"
            )
            # Non lasciare un vecchio mix con file ora esclusi.
            if os.path.isfile(mix_file_path):
                os.remove(mix_file_path)
            return message, None

        with open(mix_file_path, "w", encoding="utf-8") as mix_file:
            # -------------------------------------------------------------
            # INTRO: solo prompt (se richiesto)
            # Questa parte non verrà inclusa nel PDF, perché si trova
            # prima della flag FLAG_END_INTRO.
            # -------------------------------------------------------------
            if include_prompt and prompt_string:
                intro_text = _normalize_text(prompt_string)
                mix_file.write(intro_text + "\n\n")

            # -------------------------------------------------------------
            # FLAG DI FINE INTRO
            # Tutto ciò che si trova sopra questa riga potrà essere
            # scartato in fase di creazione del PDF.
            # -------------------------------------------------------------
            mix_file.write(FLAG_END_INTRO + "\n\n")

            # -------------------------------------------------------------
            # DA QUI IN POI IL CONTENUTO VIENE PRESERVATO NEL PDF
            # -------------------------------------------------------------
            if include_subdir:
                mix_file.write(subdir + "\n\n")

            z = 0
            while z < len(files_to_mix):
                file_path = files_to_mix[z]
                z = z + 1

                try:
                    content = read_source_text(file_path)
                except Exception as exc:
                    content = "[Errore di lettura: " + str(exc) + "]"
                    warnings.append(file_path + ": " + str(exc))

                content = _normalize_text(content)

                # Separatore visivo tra i file, come nel tuo esempio
                mix_file.write("###############################################################\n\n")
                mix_file.write(os.path.basename(file_path) + "\n")
                mix_file.write(content + "\n\n")

        message = (
            "File di mix creato per "
            + subdir
            + ": "
            + mix_file_path
            + "\n"
        )
        for warning in warnings:
            message += "ATTENZIONE: " + warning + "\n"
        return message, mix_file_path

    except Exception as exc:
        message = "Errore durante il mix per " + subdir + ": " + str(exc) + "\n"
        return message, None


def create_missing_mix_files(base_directory, extensions_text, prompt_string, report_text=None, excluded_names=""):
    """Crea solo i mix mancanti nella copia locale, senza sovrascrivere nulla."""
    base_dir = _extract_directory(base_directory)
    if not base_dir or not os.path.isdir(base_dir):
        if report_text is not None:
            report_text.insert("end", "Impossibile creare i mix: Dir Locale non valida.\n")
        return None

    extensions = _parse_extensions(extensions_text)
    if not extensions:
        if report_text is not None:
            report_text.insert("end", "Impossibile creare i mix: specifica almeno un'estensione.\n")
        return None

    output_directory = os.path.join(base_dir, "00_MixOutput")
    try:
        os.makedirs(output_directory, exist_ok=True)
    except Exception as exc:
        if report_text is not None:
            report_text.insert("end", "Impossibile preparare 00_MixOutput: " + str(exc) + "\n")
        return None

    import data_handler
    folders = []
    try:
        for name in sorted(os.listdir(base_dir)):
            if os.path.isdir(os.path.join(base_dir, name)) and data_handler.is_local_student_folder(name):
                folders.append(name)
    except Exception as exc:
        if report_text is not None:
            report_text.insert("end", "Impossibile leggere la copia locale: " + str(exc) + "\n")
        return None

    created = 0
    skipped = 0
    for folder in folders:
        mix_path = os.path.join(output_directory, folder + "_mix.txt")
        if os.path.exists(mix_path):
            skipped += 1
            continue
        message, result_path = create_mix_file(
            base_dir, folder, prompt_string, extensions, output_directory,
            include_prompt=True, include_subdir=False, excluded_names=excluded_names,
        )
        if report_text is not None:
            report_text.insert("end", message)
        if result_path:
            created += 1

    if report_text is not None:
        report_text.insert(
            "end",
            "Mix automatico: " + str(created) + " nuovi file creati, "
            + str(skipped) + " file esistenti lasciati invariati.\n",
        )
    return created



# =============================================================================
#  CREAZIONE PDF INDIVIDUALI DA *_mix.txt
# =============================================================================


def create_filtered_pdfs(base_directory, report_text, extensions, excluded_names="",
                         header_options=None, class_name=""):
    """Crea un unico PDF per studente dai sorgenti selezionati.
    Il codice viene impaginato; le pagine PDF originali non vengono convertite.
    Restituisce esclusivamente i percorsi prodotti in questa esecuzione.
    """
    import data_handler

    base_dir = _extract_directory(base_directory)
    output = os.path.join(base_dir, "00_Pdf")
    if not os.path.isdir(base_dir) or not _parse_extensions(extensions):
        report_text.insert("end", "Directory o estensioni non valide.\n")
        return []
    os.makedirs(output, exist_ok=True)
    generated = []
    style = ParagraphStyle("SMXSource", fontName="Courier", fontSize=9, leading=11)

    for folder in sorted(os.listdir(base_dir)):
        directory = os.path.join(base_dir, folder)
        if not os.path.isdir(directory) or not data_handler.is_local_student_folder(folder):
            continue
        paths = selected_source_files(directory, extensions, excluded_names)
        if not paths:
            continue
        writer = PdfWriter()
        target = os.path.join(output, folder + "_mix.pdf")
        temporary = target + ".tmp"
        try:
            # Accorpa i blocchi di codice e inserisce i PDF nella stessa sequenza.
            text_blocks = []
            for path in paths:
                if path.lower().endswith(".pdf"):
                    if text_blocks:
                        _append_source_pages(writer, text_blocks, style, None)
                        text_blocks = []
                    reader = PdfReader(path)
                    for page in reader.pages:
                        # Nessun overlay sull'originale: protegge diagrammi e intestazioni.
                        writer.add_page(page)
                else:
                    content = _normalize_text(read_source_text(path))
                    if (header_options or {}).get("line_numbers", False):
                        content = _number_source_lines(content)
                    text_blocks.append("###############################################################\n\n"
                                       + os.path.relpath(path, directory) + "\n" + content)
            if text_blocks:
                _append_source_pages(writer, text_blocks, style, None)
            if len(writer.pages) == 0:
                continue
            # Applica la numerazione locale soltanto dopo aver contato
            # tutte le pagine effettive della verifica.
            writer = _decorate_student_pages(
                writer, base_dir, folder, header_options, class_name
            )
            with open(temporary, "wb") as stream:
                writer.write(stream)
            os.replace(temporary, target)
            generated.append(target)
            report_text.insert("end", "Creato PDF: " + target + "\n")
        except Exception as exc:
            report_text.insert("end", "ERRORE PDF " + folder + ": " + str(exc) + "\n")
        finally:
            if os.path.exists(temporary):
                os.remove(temporary)
    report_text.see("end")
    return generated


def _append_source_pages(writer, blocks, style, header):
    """Impagina il testo in memoria, conservando il font e le intestazioni SMX."""
    buffer = io.BytesIO()
    document = SimpleDocTemplate(buffer, pagesize=A4)
    content = wrap_preserve_indent("\n\n".join(blocks), 95)
    document.build([Preformatted(content, style)])
    buffer.seek(0)
    reader = PdfReader(buffer)
    for page in reader.pages:
        if header:
            _add_header_to_page(page, header)
        writer.add_page(page)


def create_individual_pdfs(base_directory, report_text, header_options=None, class_name=""):
    """
    Crea PDF individuali nella directory 00_Pdf.

    1) PDF da file *_mix.txt in 00_MixOutput:
       - usa font monospaziato (Courier);
       - ignora file che iniziano per '00';
       - SALTA i mix relativi a cartelle che possiedono già PDF originali
         (per evitare duplicati rispetto ai *_pdfmix.pdf).

    2) PDF da file .pdf originali nelle cartelle testXX:
       - cerca ricorsivamente tutti i .pdf;
       - crea un unico PDF per cartella;
       - applica su OGNI pagina un'intestazione con il nome della cartella
         (es. 'accogli.joele__test01');
       - salva in 00_Pdf come '<cartella>_pdfmix.pdf'.

    La logica delle pagine pari per la stampa fronte/retro è gestita
    successivamente dal MEGAmerge nella scheda Export.
    """
    base_dir = _extract_directory(base_directory)
    if base_dir == "" or not os.path.isdir(base_dir):
        messagebox.showwarning(
            "Attenzione",
            "Directory di lavoro non valida per la creazione dei PDF."
        )
        return

    mix_output_directory = os.path.join(base_dir, "00_MixOutput")
    pdf_output_directory = os.path.join(base_dir, "00_Pdf")

    try:
        os.makedirs(pdf_output_directory, exist_ok=True)
    except Exception as exc:
        messagebox.showerror(
            "Errore",
            "Impossibile creare la directory 00_Pdf:\n" + str(exc)
        )
        return

    styles = getSampleStyleSheet()
    monospace_style = ParagraphStyle(
        "Monospace",
        parent=styles["Normal"],
        fontName="Courier",
        fontSize=9,
        leading=11,
    )

    max_char_width = 95

    report_text.insert("end", "Inizio creazione dei PDF individuali...\n")
    report_text.see("end")

    created_count = 0

    # ============================================================
    # 0) Prima passo: verifico quali cartelle contengono PDF originali
    #    → costruisco un set di nomi cartella (es. 'accogli.joele__test01')
    # ============================================================
    subdirs_con_pdf = set()

    try:
        entries = sorted(os.listdir(base_dir))
    except Exception:
        entries = []

    idx_entry = 0
    while idx_entry < len(entries):
        entry_name = entries[idx_entry]
        idx_entry = idx_entry + 1

        if entry_name.startswith("00"):
            continue

        subdir_path = os.path.join(base_dir, entry_name)
        if not os.path.isdir(subdir_path):
            continue

        # scandisco la cartella per vedere se esiste almeno un .pdf
        found_pdf = False

        for root, dirs, files in os.walk(subdir_path):
            # escludo eventuali sottocartelle "00*"
            safe_dirs = []
            d_idx = 0
            while d_idx < len(dirs):
                dname = str(dirs[d_idx])
                if not dname.startswith("00"):
                    safe_dirs.append(dname)
                d_idx = d_idx + 1
            dirs[:] = safe_dirs

            f_idx = 0
            while f_idx < len(files):
                fn = files[f_idx]
                f_idx = f_idx + 1

                if fn.lower().endswith(".pdf"):
                    found_pdf = True
                    break

            if found_pdf:
                break

        if found_pdf:
            subdirs_con_pdf.add(entry_name)

    # ============================================================
    # 1) PDF dai file *_mix.txt (comportamento originario,
    #    ma saltando le cartelle che hanno PDF originali)
    # ============================================================
    if os.path.isdir(mix_output_directory):
        try:
            names = sorted(os.listdir(mix_output_directory))
        except Exception:
            names = []
    else:
        names = []

    i = 0
    while i < len(names):
        file_name = names[i]
        i = i + 1

        if file_name.startswith("00"):
            continue

        if not file_name.endswith("_mix.txt"):
            continue

        # ricavo il "nome cartella" dal nome del mix:
        # es. 'accogli.joele__test01_mix.txt' -> 'accogli.joele__test01'
        base_name = file_name[:-len("_mix.txt")]

        # se per questa cartella esistono già PDF originali,
        # NON creo il PDF dal mix per evitare duplicati
        if base_name in subdirs_con_pdf:
            continue

        mix_path = os.path.join(mix_output_directory, file_name)

        try:
            with open(mix_path, "r", encoding="utf-8") as f:
                content = f.read()
        except UnicodeDecodeError:
            try:
                with open(
                    mix_path,
                    "r",
                    encoding="latin-1",
                    errors="replace",
                ) as f:
                    content = f.read()
            except Exception as exc:
                report_text.insert(
                    "end",
                    "Errore nella lettura di "
                    + file_name
                    + ": "
                    + str(exc)
                    + "\n",
                )
                report_text.see("end")
                continue
        except Exception as exc:
            report_text.insert(
                "end",
                "Errore nella lettura di "
                + file_name
                + ": "
                + str(exc)
                + "\n",
            )
            report_text.see("end")
            continue

        content = _normalize_text(content)
        content_for_pdf = estrai_contenuto_per_pdf_da_mix(content, base_name)
        if (header_options or {}).get("line_numbers", False):
            content_for_pdf = _number_legacy_mix_sources(content_for_pdf)
        wrapped = wrap_preserve_indent(content_for_pdf, max_char_width)

        pdf_name = os.path.splitext(file_name)[0] + ".pdf"
        pdf_path = os.path.join(pdf_output_directory, pdf_name)

        try:
            doc = SimpleDocTemplate(pdf_path, pagesize=A4)
            story = [Preformatted(wrapped, monospace_style)]
            doc.build(story)
            # Applica il contatore n di m dopo aver creato TUTTE le pagine.
            reader = PdfReader(pdf_path)
            writer = PdfWriter()
            for page in reader.pages:
                writer.add_page(page)
            writer = _decorate_student_pages(
                writer, base_dir, base_name, header_options, class_name
            )
            temporary_pdf = pdf_path + ".tmp"
            with open(temporary_pdf, "wb") as output_stream:
                writer.write(output_stream)
            os.replace(temporary_pdf, pdf_path)
            created_count = created_count + 1
            report_text.insert("end", "Creato PDF da mix: " + pdf_name + "\n")
            report_text.see("end")
        except Exception as exc:
            report_text.insert(
                "end",
                "Errore nella creazione del PDF da "
                + file_name
                + ": "
                + str(exc)
                + "\n",
            )
            report_text.see("end")

    # ============================================================
    # 2) PDF originali per cartella (solo da .pdf)
    #    → un PDF per cartella, header con nome cartella su ogni pagina
    # ============================================================
    # riutilizzo 'entries' già letti sopra
    idx_entry = 0
    while idx_entry < len(entries):
        entry_name = entries[idx_entry]
        idx_entry = idx_entry + 1

        if entry_name.startswith("00"):
            continue

        subdir_path = os.path.join(base_dir, entry_name)
        if not os.path.isdir(subdir_path):
            continue

        writer = PdfWriter()
        pages_found = 0

        for root, dirs, files in os.walk(subdir_path):
            # escludo eventuali sottocartelle "00*"
            safe_dirs = []
            d_idx = 0
            while d_idx < len(dirs):
                dname = str(dirs[d_idx])
                if not dname.startswith("00"):
                    safe_dirs.append(dname)
                d_idx = d_idx + 1
            dirs[:] = safe_dirs

            f_idx = 0
            while f_idx < len(files):
                fn = files[f_idx]
                f_idx = f_idx + 1

                if not fn.lower().endswith(".pdf"):
                    continue

                pdf_input_path = os.path.join(root, fn)

                try:
                    reader = PdfReader(pdf_input_path)
                except Exception as exc:
                    report_text.insert(
                        "end",
                        "Errore nella lettura del PDF '"
                        + fn
                        + "' in "
                        + entry_name
                        + ": "
                        + str(exc)
                        + "\n",
                    )
                    report_text.see("end")
                    continue

                p_index = 0
                while p_index < len(reader.pages):
                    page = reader.pages[p_index]
                    # Originale invariato: intestazione aggiunta soltanto
                    # dopo aver calcolato il totale delle pagine consegnate.
                    writer.add_page(page)
                    pages_found = pages_found + 1
                    p_index = p_index + 1

        if pages_found == 0:
            # nessun PDF trovato in questa cartella, passo alla successiva
            continue

        writer = _decorate_student_pages(
            writer, base_dir, entry_name, header_options, class_name
        )
        out_name = entry_name + "_pdfmix.pdf"
        out_path = os.path.join(pdf_output_directory, out_name)

        try:
            with open(out_path, "wb") as out_f:
                writer.write(out_f)
            created_count = created_count + 1
            report_text.insert(
                "end",
                "Creato PDF da PDF originali per cartella "
                + entry_name
                + ": "
                + out_name
                + " (pagine: "
                + str(pages_found)
                + ")\n",
            )
            report_text.see("end")
        except Exception as exc:
            report_text.insert(
                "end",
                "Errore nella scrittura del PDF di gruppo per "
                + entry_name
                + ": "
                + str(exc)
                + "\n",
            )
            report_text.see("end")

    report_text.insert(
        "end",
        "Creazione dei PDF individuali completata. Totale PDF creati: "
        + str(created_count)
        + "\n",
    )
    report_text.see("end")





# =============================================================================
#  MEGAMERGE PDF (BACKWARD COMPATIBLE)
# =============================================================================


def append_duplex_student(writer, reader, student_name, report_text):
    """Accoda un elaborato completo, garantendo l'inizio su pagina dispari."""
    pages = list(reader.pages)
    if not pages:
        raise ValueError("Elaborato senza pagine: " + student_name)

    # La parità è calcolata sul documento complessivo, non sui numeri
    # stampati nelle pagine originali dei singoli file.
    if len(writer.pages) % 2 != 0:
        previous = writer.pages[-1]
        writer.add_blank_page(width=previous.mediabox.width,
                              height=previous.mediabox.height)

    start_page = len(writer.pages) + 1
    for page in pages:
        writer.add_page(page)

    end_page = len(writer.pages)
    if end_page % 2 != 0:
        last_page = pages[-1]
        writer.add_blank_page(width=last_page.mediabox.width,
                              height=last_page.mediabox.height)
        report_text.insert("end", student_name + ": pagina bianca aggiunta "
                           + str(end_page + 1) + ".\n")

    if start_page % 2 != 1 or len(writer.pages) % 2 != 0:
        raise RuntimeError("Errore di parità nell'elaborato " + student_name)

    report_text.insert("end", student_name + ": pagine "
                       + str(start_page) + "-" + str(end_page)
                       + " (" + str(len(pages)) + " pagine originali).\n")
    return start_page, end_page


def merge_all_files(base_directory, report_text,  verifica_name=None):
    """
    Esegue il merge di tutti i PDF presenti in 00_Pdf in un unico file:

      - usa solo i PDF che NON iniziano con '00';
      - per ogni elaborato, assicura un numero PARI di pagine
        aggiungendo una pagina bianca se necessario;
      - salva il risultato come 00_MEGAmerged_output_final.pdf
        all'interno di 00_Pdf.

    Nota: questa funzione viene mantenuta per compatibilità con versioni
    precedenti. La logica è coerente con quella usata nella scheda Export.
    """
    base_dir = _extract_directory(base_directory)
    if base_dir == "" or not os.path.isdir(base_dir):
        messagebox.showwarning(
            "Attenzione",
            "Directory di lavoro non valida per il MEGAmerge."
        )
        return

    pdf_output_directory = os.path.join(base_dir, "00_Pdf")
    if not os.path.isdir(pdf_output_directory):
        messagebox.showwarning(
            "Attenzione",
            "La directory 00_Pdf non esiste. Crea prima i PDF multipli."
        )
        return

    report_text.insert("end", "Inizio MEGAmerge dei PDF...\n")
    report_text.see("end")

    pdf_files = sorted(os.listdir(pdf_output_directory))
    writer = PdfWriter()

    i = 0
    while i < len(pdf_files):
        pdf_name = pdf_files[i]
        i = i + 1

        if pdf_name.startswith("00") or pdf_name.startswith("MEGAmerge_"):
            continue

        if not pdf_name.lower().endswith(".pdf"):
            continue

        pdf_path = os.path.join(pdf_output_directory, pdf_name)
        try:
            reader = PdfReader(pdf_path)
        except Exception as exc:
            report_text.insert(
                "end",
                "Errore nella lettura del PDF "
                + pdf_name
                + ": "
                + str(exc)
                + "\n",
            )
            report_text.see("end")
            continue

        try:
            append_duplex_student(writer, reader, pdf_name, report_text)
        except Exception as exc:
            report_text.insert("end", "MEGAmerge interrotto: " + str(exc) + "\n")
            return

    if verifica_name is None or str(verifica_name).strip() == "":
        final_pdf_name = "00_MEGAmerged_output_final.pdf"
    else:
        safe_name = str(verifica_name).strip()
        final_pdf_name = "00_MEGAmerged_output_final_" + safe_name + ".pdf"

    final_pdf_path = os.path.join(pdf_output_directory, final_pdf_name)

    try:
        with open(final_pdf_path, "wb") as out_file:
            writer.write(out_file)
        report_text.insert(
            "end",
            "MEGAmerge completato. File PDF finale creato:\n"
            + final_pdf_path
            + "\n",
        )
        report_text.see("end")
    except Exception as exc:
        report_text.insert(
            "end",
            "Errore durante la scrittura del PDF finale: "
            + str(exc)
            + "\n",
        )
        report_text.see("end")
