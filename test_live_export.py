"""Test di regressione per l'export e la scansione Live diluita."""

import json
from pathlib import Path
import tempfile
import threading
import unittest

import business_logic
from PyPDF2 import PdfWriter
from project_manager import VerificationProject
from session_manager import SessionManager
from utils import scan_remote_directory, scan_test_folder


class ExportHeaderTests(unittest.TestCase):
    def setUp(self):
        self.working = tempfile.TemporaryDirectory()
        self.base = Path(self.working.name)
        project = VerificationProject.create(
            str(self.base), "Test Export", class_name="4ASA"
        )
        project.manifest["student_associations"] = {
            "test01": "studente@example.edu"
        }
        project.save()

    def tearDown(self):
        self.working.cleanup()

    def test_all_fields_enabled_by_default(self):
        result = business_logic.build_export_header(str(self.base), "test01")
        self.assertIn("Classe: 4ASA", result)
        self.assertIn("Alunno: studente@example.edu", result)
        self.assertIn("Cartella di test: test01", result)
        self.assertRegex(result, r"Data: \d{2}/\d{2}/\d{4}")

    def test_header_uses_exactly_two_rows_in_correct_order(self):
        header = business_logic.build_export_header(str(self.base), "test01")
        rows = header.splitlines()
        self.assertEqual(len(rows), 2)
        self.assertTrue(rows[0].startswith("Classe: 4ASA"))
        self.assertIn("Alunno: studente@example.edu", rows[0])
        self.assertNotIn("Cartella di test:", rows[0])
        self.assertTrue(rows[1].startswith("Cartella di test: test01"))
        self.assertRegex(rows[1], r"Data: \\d{2}/\\d{2}/\\d{4}")

    def test_header_is_merged_into_pdf_with_both_lines(self):
        writer = PdfWriter()
        page = writer.add_blank_page(width=595, height=842)
        header = business_logic.build_export_header(str(self.base), "test01")
        business_logic._add_header_to_page(page, header)
        text = page.extract_text()
        self.assertIn("Classe: 4ASA", text)
        self.assertIn("Alunno: studente@example.edu", text)
        self.assertIn("Cartella di test: test01", text)
        self.assertIn("Data:", text)
        self.assertLess(
            text.index("Classe:"),
            text.index("Cartella di test:"),
        )

    def test_long_student_email_fits_even_on_narrow_page(self):
        writer = PdfWriter()
        page = writer.add_blank_page(width=330, height=650)
        header = (
            "Classe: 4AI    |    Alunno: "
            + "cognome.nomeconindirizzomoltoesteso" * 4
            + "@example.edu.it\\n"
            + "Cartella di test: test01    |    Data: 12/12/2026"
        )
        business_logic._add_header_to_page(page, header)
        pdf_content = page.get_contents().get_data()
        self.assertIn(b"Tz", pdf_content)
        self.assertIn("Cartella di test", page.extract_text())

    def test_each_field_is_independent(self):
        options = {
            "class": False, "student": False,
            "folder": True, "date": False
        }
        result = business_logic.build_export_header(
            str(self.base), "test01", header_options=options
        )
        self.assertEqual(result, "Cartella di test: test01")

    def test_empty_header_does_not_add_unwanted_text(self):
        options = {
            "class": False, "student": False,
            "folder": False, "date": False
        }
        result = business_logic.build_export_header(
            str(self.base), "test01", header_options=options
        )
        self.assertEqual(result, "")


class RemoteFolderScannerTests(unittest.TestCase):
    def setUp(self):
        self.working = tempfile.TemporaryDirectory()
        self.base = Path(self.working.name)
        self.remote = self.base / "remote"
        (self.remote / "test01").mkdir(parents=True)
        (self.remote / "test02").mkdir(parents=True)
        (self.remote / "test01" / "program.py").write_text(
            "print(1)\nprint(2)\n", encoding="utf-8"
        )
        (self.remote / "test01" / "notes.txt").write_text(
            "notes\n", encoding="utf-8"
        )
        (self.remote / "test02" / "program.py").write_text(
            "print(3)\n", encoding="utf-8"
        )

    def tearDown(self):
        self.working.cleanup()

    def test_single_folder_does_not_read_other_student(self):
        first = scan_test_folder(
            "test01", str(self.remote / "test01"), ".py", count_lines=True
        )
        self.assertEqual(first[0], "test01")
        self.assertEqual(first[1], 1)
        self.assertEqual(first[2], 2)
        self.assertEqual(first[3], ["program.py"])

    def test_cancelled_folder_scan_does_not_read_more_files(self):
        """
        Una cancellazione già impostata impedisce nuove letture remote.
        Le funzioni storiche senza cancel_event restano compatibili.
        """
        cancel = threading.Event()
        cancel.set()
        result = scan_test_folder(
            "test01", str(self.remote / "test01"), ".py",
            count_lines=True, cancel_event=cancel
        )
        self.assertEqual(result[0], "test01")
        self.assertEqual(result[1], 0)
        self.assertEqual(result[2], 0)

    def test_existing_full_scan_api_is_compatible(self):
        results = scan_remote_directory(str(self.remote), ".py", count_lines=True)
        by_name = {}
        for result in results:
            by_name[result[0]] = result
        self.assertEqual(by_name["test01"][2], 2)
        self.assertEqual(by_name["test02"][2], 1)


class SessionBaselineTests(unittest.TestCase):
    def test_first_monitoring_round_has_baseline_for_all_students(self):
        with tempfile.TemporaryDirectory() as working:
            base = Path(working)
            project_directory = base / "session"
            VerificationProject.create(
                str(project_directory), "Live Test"
            )
            first = base / "test01"
            second = base / "test02"
            first.mkdir()
            second.mkdir()
            (first / "x.py").write_text("print(1)\n", encoding="utf-8")
            (second / "x.py").write_text("print(2)\n", encoding="utf-8")

            manager = SessionManager(str(project_directory), extensions=".py")
            for name, folder in (("test01", first), ("test02", second)):
                captured = manager.add_sample(
                    [{"name": name, "source_folder": str(folder), "line_count": 1}],
                    baseline_override=True,
                    complete_cycle=False,
                )
                self.assertEqual(len(captured), 1)
                self.assertTrue(captured[0]["baseline"])

            manager.complete_sampling_cycle()
            (first / "x.py").write_text("print(1)\nprint(2)\n", encoding="utf-8")
            next_sample = manager.add_sample(
                [{"name": "test01", "source_folder": str(first), "line_count": 2}],
            )
            self.assertEqual(len(next_sample), 1)
            self.assertFalse(next_sample[0]["baseline"])


if __name__ == "__main__":
    unittest.main()
