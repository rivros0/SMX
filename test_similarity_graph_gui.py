"""Test reale TkAgg della scheda Grafo, eseguibile in Xvfb su Linux."""

import os
import tempfile
import tkinter as tk
from tkinter import ttk
import unittest
from unittest import mock

import numpy as np
from similarity_graph import create_similarity_graph
from similarity import plot_similarity_matrix


class GraphTkIntegrationTests(unittest.TestCase):
    def setUp(self):
        self.root = tk.Tk()
        self.root.geometry("1100x800")
        self.tabs = ttk.Notebook(self.root)
        self.tabs.pack(fill="both", expand=True)
        self.matrix_tab = ttk.Frame(self.tabs)
        self.graph_tab = ttk.Frame(self.tabs)
        self.tabs.add(self.matrix_tab, text="Matrice")
        self.tabs.add(self.graph_tab, text="Grafo")
        self.root.update()

    def tearDown(self):
        self.root.destroy()

    def test_graph_contains_nodes_after_selecting_tab(self):
        matrix = np.array([
            [100, 87, 30, 45],
            [73, 100, 24, 19],
            [10, 25, 100, 81],
            [15, 16, 75, 100],
        ], dtype=float)
        files = ["test01_mix.txt", "test02_mix.txt", "test03_mix.txt", "test04_mix.txt"]
        labels = ["test01 — Rossi", "test02 — Verdi",
                  "test03 — Bianchi", "test04 — Neri"]

        def open_pair(_first, _second):
            return

        figure = create_similarity_graph(
            self.graph_tab, files, matrix, labels, open_pair
        )
        self.tabs.select(self.graph_tab)
        self.root.update_idletasks()
        self.root.update()

        if hasattr(figure, "smx_refresh"):
            figure.smx_refresh()
            self.root.update()

        self.assertEqual(len(figure.axes), 1)
        axes = figure.axes[0]
        self.assertEqual(
            len(axes.collections), 4,
            "La scheda Grafo deve contenere quattro nodi disegnati."
        )
        self.assertTrue(
            any(text.get_text() == "test01 — Rossi" for text in axes.texts)
        )
        self.assertEqual(axes.axison, False)

    def test_graph_is_created_after_notebook_tab_selection(self):
        """
        Test di integrazione completo: matrice prima, grafo dopo.
        Riproduce il flusso reale dell'utente nella finestra Correzione.
        """
        with tempfile.TemporaryDirectory() as working:
            mix_directory = os.path.join(working, "00_MixOutput")
            os.makedirs(mix_directory)
            for index in range(1, 11):
                filename = "test{:02d}_mix.txt".format(index)
                filepath = os.path.join(mix_directory, filename)
                with open(filepath, "w", encoding="utf-8") as output:
                    output.write("print('hello world')\\n" * 4)
                    output.write("# student {:02d}\\n".format(index))

            files, matrix = plot_similarity_matrix(mix_directory)
            self.assertEqual(len(files), 10)
            self.assertEqual(matrix.shape, (10, 10))

            analysis_window = None
            for widget in self.root.winfo_children():
                if isinstance(widget, tk.Toplevel):
                    analysis_window = widget

            self.assertIsNotNone(analysis_window)
            notebook = None
            for widget in analysis_window.winfo_children():
                if isinstance(widget, ttk.Notebook):
                    notebook = widget
            self.assertIsNotNone(notebook)
            self.assertEqual(len(notebook.tabs()), 2)

            heatmap_tab = notebook.nametowidget(notebook.tabs()[0])
            self.assertTrue(hasattr(heatmap_tab, "smx_heatmap_axes"))
            heatmap_axes = heatmap_tab.smx_heatmap_axes
            self.assertEqual(
                list(heatmap_axes.get_xticks()),
                [index + 0.5 for index in range(10)],
            )
            self.assertEqual(
                list(heatmap_axes.get_yticks()),
                [index + 0.5 for index in range(10)],
            )
            for tick_label in heatmap_axes.get_xticklabels():
                self.assertEqual(tick_label.get_horizontalalignment(), "right")
                self.assertEqual(tick_label.get_rotation(), 45.0)

            graph_tab = notebook.nametowidget(notebook.tabs()[1])
            self.assertFalse(hasattr(graph_tab, "smx_graph_figure"))

            notebook.select(graph_tab)
            for _step in range(5):
                self.root.update_idletasks()
                self.root.update()

            self.assertTrue(hasattr(graph_tab, "smx_graph_figure"))
            axes = graph_tab.smx_graph_figure.axes[0]
            self.assertEqual(len(axes.collections), 10)
            self.assertFalse(axes.axison)

    def test_graph_is_rendered_even_if_navigation_toolbar_crashes(self):
        """
        Regressione Linux/PyInstaller: una risorsa mancante della toolbar
        non deve lasciare la scheda Grafo con gli assi vuoti da 0 a 1.
        """
        matrix = np.array([
            [100.0, 91.0, 30.0],
            [80.0, 100.0, 45.0],
            [25.0, 40.0, 100.0],
        ])

        def open_pair(_first, _second):
            return

        with mock.patch(
            "similarity_graph.NavigationToolbar2Tk",
            side_effect=RuntimeError("Manca icona PNG nel pacchetto Linux"),
        ):
            graph = create_similarity_graph(
                self.graph_tab,
                ["test01", "test02", "test03"],
                matrix,
                ["test01 — Rossi", "test02 — Bianchi", "test03 — Verdi"],
                open_pair,
            )

        self.tabs.select(self.graph_tab)
        self.root.update()
        graph.smx_refresh()
        self.root.update()

        axes = graph.axes[0]
        self.assertEqual(len(axes.collections), 3)
        self.assertTrue(any("Rossi" in item.get_text() for item in axes.texts))
        self.assertNotEqual(axes.get_xlim(), (0.0, 1.0))
        self.assertFalse(axes.axison)

        button_texts = []
        for parent in self.graph_tab.winfo_children():
            for child in parent.winfo_children():
                if isinstance(child, tk.Button):
                    button_texts.append(child.cget("text"))
        self.assertIn("Esporta PNG", button_texts)
        self.assertIn("Adatta vista", button_texts)
        self.assertIn("Zoom +", button_texts)

    def test_graph_remains_visible_with_no_edges(self):
        matrix = np.array([[100, 10], [10, 100]], dtype=float)
        def open_pair(_first, _second):
            return
        figure = create_similarity_graph(
            self.graph_tab, ["test01", "test02"], matrix,
            ["test01 — Rossi", "test02 — Neri"], open_pair
        )
        self.tabs.select(self.graph_tab)
        self.root.update()
        figure.smx_refresh()
        self.root.update()
        self.assertEqual(len(figure.axes[0].collections), 2)


if __name__ == "__main__":
    unittest.main()
