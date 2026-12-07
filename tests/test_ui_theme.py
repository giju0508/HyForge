"""Native tab geometry checks; transparent windows stay outside the desktop."""
import tkinter as tk
from tkinter import font as tkfont, ttk
import unittest

from ui_theme import apply_modern_style


TABS = ("Design", "Performance", "Time series", "Compare", "Data", "Model evidence")


def tab_geometry(notebook):
    """Read native hit-test geometry instead of inferring it from style values."""
    boundaries = []
    for x in range(notebook.winfo_width()):
        try:
            index = notebook.index(f"@{x},5")
        except tk.TclError:
            continue
        if not boundaries or boundaries[-1][0] != index:
            boundaries.append([index, x, x])
        else:
            boundaries[-1][2] = x
    labels = []
    for index, left, right in boundaries:
        center = (left + right) // 2
        pixels = [y for y in range(90) if notebook.identify(center, y).endswith("label")]
        if not pixels:
            raise AssertionError(f"Tab {index} has no visible label element")
        labels.append((min(pixels), max(pixels)))
    return boundaries, labels


class NotebookThemeTests(unittest.TestCase):
    def make_notebook(self, scaling, width, style_name="Workspace.TNotebook"):
        root = tk.Tk()
        root.withdraw()
        root.attributes("-alpha", 0)
        root.tk.call("tk", "scaling", scaling)
        style = apply_modern_style(root)
        notebook = ttk.Notebook(root, style=style_name)
        notebook.pack(fill="both", expand=True)
        for title in TABS:
            notebook.add(ttk.Frame(notebook), text=title)
        root.geometry(f"{width}x180+10000+10000")
        root.deiconify()
        root.update()
        self.addCleanup(root.destroy)
        return root, style, notebook

    def test_english_tab_geometry_is_identical_for_every_selection(self):
        # Actual minimum workspace widths and a tighter, user-dragged splitter.
        for scaling, minimum_width, narrow_width in ((1.3333, 592, 430),
                                                     (1.6667, 765, 538),
                                                     (2.0, 934, 645)):
            with self.subTest(scaling=scaling):
                root, style, notebook = self.make_notebook(scaling, minimum_width)
                for width in (minimum_width, narrow_width):
                    root.geometry(f"{width}x180+10000+10000")
                    root.update()
                    baseline = None
                    for selected in range(len(TABS)):
                        notebook.select(selected)
                        root.update()
                        geometry = tab_geometry(notebook)
                        self.assertEqual(len(geometry[0]), len(TABS))
                        self.assertLess(geometry[0][-1][2], width)
                        self.assertEqual(len(set(geometry[1])), 1)
                        if baseline is None:
                            baseline = geometry
                        self.assertEqual(geometry, baseline,
                                         "Selecting a bold tab moved a label or its neighbors")
                    tab_style = str(notebook.cget("style")) + ".Tab"
                    normal = tkfont.Font(root=root, font=style.lookup(tab_style, "font"))
                    selected = tkfont.Font(root=root, font=style.lookup(tab_style, "font", ("selected",)))
                    self.assertEqual(normal.actual("weight"), "normal")
                    self.assertEqual(selected.actual("weight"), "bold")
                    # Tab padding is the CONTENT inset, not label padding.
                    self.assertTrue(all(float(str(value)) == 0
                                        for tab in notebook.tabs()
                                        for value in notebook.tab(tab, "padding")))

    def test_native_keyboard_cycle_and_hidden_app_tabs_are_preserved(self):
        root, _, notebook = self.make_notebook(1.3333, 592)
        root.tk.call("ttk::notebook::CycleTab", str(notebook), 1)
        root.update()
        self.assertEqual(notebook.index(notebook.select()), 1)
        self.assertEqual(len(tab_geometry(notebook)[0]), len(TABS))
        hidden = ttk.Notebook(root, style="App.TNotebook")
        hidden.add(ttk.Frame(hidden), text="Inputs")
        hidden.pack()
        root.update()
        self.assertEqual(str(hidden.cget("style")), "App.TNotebook")
        self.assertFalse(hidden.tab(0, "image"))
        self.assertNotIn("Notebook.label", str(ttk.Style(root).layout("App.TNotebook.Tab")))


if __name__ == "__main__":
    unittest.main()
