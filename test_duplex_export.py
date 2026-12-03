"""Regressione: ogni verifica deve iniziare su una pagina dispari."""

import io
import unittest

from PyPDF2 import PdfReader, PdfWriter
from reportlab.pdfgen import canvas

from business_logic import append_duplex_student


class Report:
    def __init__(self):
        self.messages = []

    def insert(self, position, message):
        self.messages.append(message)


def make_student_pdf(student, count, size):
    """Produce pagine identificabili, anche con dimensioni differenti."""
    buffer = io.BytesIO()
    document = canvas.Canvas(buffer, pagesize=size)
    for index in range(count):
        document.drawString(40, 100, student + " pagina " + str(index + 1))
        document.showPage()
    document.save()
    buffer.seek(0)
    return PdfReader(buffer)


class DuplexExportTest(unittest.TestCase):
    def test_student_start_pages_after_serialization(self):
        writer = PdfWriter()
        report = Report()
        for student, count, size, expected in (
            ("test01", 3, (595, 842), (1, 3)),
            ("test02", 2, (842, 595), (5, 6)),
            ("test03", 1, (842, 595), (7, 7)),
            ("test04", 4, (595, 842), (9, 12)),
        ):
            reader = make_student_pdf(student, count, size)
            self.assertEqual(
                append_duplex_student(writer, reader, student, report),
                expected,
            )
        output = io.BytesIO()
        writer.write(output)
        output.seek(0)
        final = PdfReader(output)
        self.assertEqual(len(final.pages), 12)
        for page_number, student in ((1, "test01"), (5, "test02"),
                                     (7, "test03"), (9, "test04")):
            self.assertIn(student, final.pages[page_number - 1].extract_text())
        for page_number in (4, 8):
            self.assertFalse(final.pages[page_number - 1].extract_text().strip())
        self.assertEqual(float(final.pages[7].mediabox.width), 842)
        self.assertEqual(float(final.pages[7].mediabox.height), 595)

    def test_existing_odd_page_is_padded_before_next_student(self):
        writer = PdfWriter()
        writer.add_blank_page(width=595, height=842)
        reader = make_student_pdf("test01", 1, (595, 842))
        self.assertEqual(append_duplex_student(writer, reader, "test01", Report()), (3, 3))
        self.assertEqual(len(writer.pages), 4)


if __name__ == "__main__":
    unittest.main()
