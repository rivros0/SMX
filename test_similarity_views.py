"""Test di regressione per le etichette e la rete di similarità."""

import unittest

from similarity import _student_label_for_mix_file
from similarity_graph import _connected_components, _layout_components
from utils import student_surname_for_display


class SimilarityLabelsTests(unittest.TestCase):
    def test_email_student_label_uses_only_surname(self):
        association = {
            "test07": "furone.francesco2009@example.edu.it"
        }
        label = _student_label_for_mix_file(
            "/tmp/00_MixOutput/test07_mix.txt", association
        )
        self.assertEqual(label, "test07 — Furone")
        self.assertNotIn("@", label)

    def test_student_without_email(self):
        association = {"test02": "Rossi Mario"}
        label = _student_label_for_mix_file(
            "/tmp/00_MixOutput/test02_mix.txt", association
        )
        self.assertEqual(label, "test02 — Rossi")

    def test_unassociated_student_displays_test_key(self):
        label = _student_label_for_mix_file(
            "/tmp/00_MixOutput/test16_mix.txt", {}
        )
        self.assertEqual(label, "test16")

    def test_timestamped_mix_filename(self):
        label = _student_label_for_mix_file(
            "/tmp/00_MixOutput/prova__test03_mix.txt",
            {"test03": "bianchi.luca@example.edu"},
        )
        self.assertEqual(label, "test03 — Bianchi")


class CorrectionStudentDisplayTests(unittest.TestCase):
    def test_email_shows_only_surname(self):
        value = "rossi.mario2009@scuola.edu.it"
        self.assertEqual(student_surname_for_display(value), "Rossi")

    def test_full_name_shows_only_surname(self):
        self.assertEqual(student_surname_for_display("Bianchi Luca"), "Bianchi")

    def test_missing_association_is_placeholder(self):
        self.assertEqual(student_surname_for_display(""), "—")

    def test_email_address_does_not_leak_into_display(self):
        result = student_surname_for_display("verdi.giulia@example.org")
        self.assertNotIn("@", result)
        self.assertNotIn("giulia", result.lower())


class SimilarityGraphTests(unittest.TestCase):
    def test_layout_preserves_every_node(self):
        components = _connected_components(
            4, [(0, 1, 84.0), (1, 2, 75.0)]
        )
        self.assertEqual(components[0], [0, 1, 2])
        self.assertIn([3], components)
        positions = _layout_components(components)
        self.assertEqual(set(positions.keys()), {0, 1, 2, 3})

    def test_all_isolated_nodes_visible(self):
        components = _connected_components(3, [])
        positions = _layout_components(components)
        self.assertEqual(len(positions), 3)


if __name__ == "__main__":
    unittest.main()
