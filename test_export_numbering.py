"""Regressioni: numerazione individuale/globale e righe sorgenti nei PDF SMX."""

from pathlib import Path
import tempfile
import unittest

from PyPDF2 import PdfReader, PdfWriter

import business_logic
from project_manager import VerificationProject


class FakeReport:
    """Widget minimo compatibile con il log della scheda Export."""

    def __init__(self):
        self.messages = []

    def insert(self, _position, message):
        self.messages.append(message)

    def see(self, _position):
        return


class PdfNumberingTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.base = Path(self.temp.name)
        self.project = VerificationProject.create(
            str(self.base), "Esame", class_name="4AI"
        )
        self.project.save(
            student_associations={"test01": "rossi.mario@example.edu"}
        )
        self.student = self.base / "test01"
        self.student.mkdir()
        self.report = FakeReport()

    def tearDown(self):
        self.temp.cleanup()

    def test_source_line_numbers_restart_for_each_file(self):
        first = business_logic._number_source_lines("alpha\n\nbeta\n")
        second = business_logic._number_source_lines("gamma\ndelta\n")
        self.assertEqual(first.splitlines(), [
            "  1 | alpha", "  2 | ", "  3 | beta",
        ])
        self.assertEqual(second.splitlines(), [
            "  1 | gamma", "  2 | delta",
        ])

    def test_original_pdf_and_source_share_student_page_total(self):
        # Il testo deve occupare più pagine; il PDF originale è accodato.
        source = self.student / "A.java"
        source.write_text(
            "\n".join("System.out.println({});".format(i) for i in range(250)),
            encoding="utf-8"
        )
        other = self.student / "B.java"
        other.write_text("System.out.println(1);\n", encoding="utf-8")
        original = self.student / "grafico.pdf"
        original_writer = PdfWriter()
        original_writer.add_blank_page(width=595, height=842)
        with original.open("wb") as stream:
            original_writer.write(stream)

        options = {
            "class": True, "student": True, "folder": True, "date": True,
            "student_page": True, "line_numbers": True,
        }
        paths = business_logic.create_filtered_pdfs(
            str(self.base), self.report, ".java .pdf",
            header_options=options, class_name="4AI"
        )
        self.assertEqual(len(paths), 1)
        reader = PdfReader(paths[0])
        total = len(reader.pages)
        self.assertGreaterEqual(total, 3)

        for index, page in enumerate(reader.pages, start=1):
            try:
                text = page.extract_text()
            except Exception:
                resources = page.get("/Resources", {})
                fonts = resources.get("/Font", {}) if resources else {}
                print("DEBUG pagina:", index, "risorse font:", str(fonts)[:1300])
                for name, font in fonts.items():
                    try:
                        actual = font.get_object()
                        print("DEBUG font:", name, "tipo:", type(actual), "keys:", list(actual.keys()))
                    except Exception as error:
                        print("DEBUG font dereference error:", str(error))
                raise
            self.assertIn("Pagina prova: {} di {}".format(index, total), text)
            self.assertIn("Classe: 4AI", text)
            self.assertIn("Cartella di test: test01", text)

        first_page = reader.pages[0].extract_text()
        self.assertIn("1 | System.out.println", first_page)
        # Anche l'ultima pagina PDF originale riceve il contatore studente.
        self.assertIn(
            "Pagina prova: {} di {}".format(total, total),
            reader.pages[-1].extract_text()
        )

    def test_legacy_pdf_header_page_number_optional(self):
        header = business_logic.build_export_header(
            str(self.base), "test01",
            header_options={"class": False, "student": False,
                            "folder": False, "date": False},
            student_page_number=2, student_page_total=7,
        )
        self.assertEqual(header, "Pagina prova: 2 di 7")
        default = business_logic.build_export_header(
            str(self.base), "test01",
            header_options={"class": False, "student": False,
                            "folder": False, "date": False},
        )
        self.assertEqual(default, "")

    def test_global_footer_numbers_all_merged_pages(self):
        writer = PdfWriter()
        for index in range(4):
            writer.add_blank_page(width=595, height=842)

        business_logic.add_document_page_numbers(writer)
        for index, page in enumerate(writer.pages, start=1):
            self.assertIn(
                "Pagina {} di 4".format(index), page.extract_text()
            )

    def test_no_numbers_when_disabled(self):
        (self.student / "Main.java").write_text(
            "public class Main {}\n", encoding="utf-8"
        )
        paths = business_logic.create_filtered_pdfs(
            str(self.base), self.report, ".java",
            header_options={"student_page": False, "line_numbers": False}
        )
        self.assertEqual(len(paths), 1)
        text = PdfReader(paths[0]).pages[0].extract_text()
        self.assertNotIn("Pagina prova:", text)
        self.assertNotIn("1 | public class", text)


if __name__ == "__main__":
    unittest.main()
