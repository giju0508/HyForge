"""One native, keyboard-accessible navigation rail for setup and analysis."""
from __future__ import annotations

import tkinter as tk
from tkinter import ttk

from app_version import __version__
from ui_theme import NAV_BG


RESULT_PAGES = {
    "summary": "Performance",
    "charts": "Time series",
    "compare": "Compare",
    "data": "Data",
    "model": "Model evidence",
}
WORKSPACE_PAGES = {"design": "Design", **RESULT_PAGES}


class ScrollableNavigation(ttk.Frame):
    """A compact rail that can scroll at small heights or large font scales.

    ``canvas`` and ``inner`` intentionally match the application's other scroll
    containers so its pointer-aware mouse-wheel dispatcher also handles the rail.
    Focused buttons are revealed without flushing Tk's idle layout queue.
    """

    def __init__(self, master):
        super().__init__(master, style="Nav.TFrame")
        self.columnconfigure(0, weight=1)
        self.rowconfigure(0, weight=1)
        self.canvas = tk.Canvas(self, background=NAV_BG, width=1, height=1,
                                borderwidth=0, highlightthickness=0)
        self.vbar = ttk.Scrollbar(self, orient="vertical", command=self.canvas.yview,
                                  style="Nav.Vertical.TScrollbar")
        self.inner = ttk.Frame(self.canvas, style="Nav.TFrame", padding=(8, 0, 4, 10))
        self.inner.columnconfigure(0, weight=1)
        self.window_id = self.canvas.create_window(0, 0, anchor="nw", window=self.inner)
        self.canvas.configure(yscrollcommand=self.vbar.set, yscrollincrement=14)
        self.canvas.grid(row=0, column=0, sticky="nsew")
        self.vbar.grid(row=0, column=1, sticky="ns")
        self.canvas.bind("<Configure>", self._resize)
        self.inner.bind("<Configure>", self._set_scrollregion)

    def _resize(self, event):
        self.canvas.itemconfigure(self.window_id, width=max(1, event.width))
        self._set_scrollregion()

    def _set_scrollregion(self, _event=None):
        self.canvas.configure(scrollregion=self.canvas.bbox("all"))

    def reveal(self, widget):
        if not self.canvas.winfo_ismapped():
            return
        top = widget.winfo_rooty() - self.inner.winfo_rooty()
        bottom = top + widget.winfo_height()
        view_top = self.canvas.canvasy(0)
        view_bottom = view_top + self.canvas.winfo_height()
        height = max(1, self.inner.winfo_height())
        if top < view_top:
            self.canvas.yview_moveto(max(0, top - 4) / height)
        elif bottom > view_bottom:
            self.canvas.yview_moveto(max(0, bottom + 4 - self.canvas.winfo_height()) / height)


class NavigationViews:
    """Coordinate the hidden notebooks and one visible navigation selection."""

    def _build_sidebar(self):
        self.sidebar = ttk.Frame(self, style="Nav.TFrame", width=round(184 * self._scale))
        self.sidebar.grid(row=0, column=0, rowspan=3, sticky="nsew")
        self.sidebar.grid_propagate(False)
        self.sidebar.columnconfigure(0, weight=1)
        self.sidebar.rowconfigure(1, weight=1)
        brand = ttk.Frame(self.sidebar, style="Nav.TFrame", padding=(18, 22, 8, 21))
        brand.grid(row=0, column=0, sticky="ew")
        ttk.Label(brand, text="HyForge", style="NavBrand.TLabel").pack(anchor="w")

        self.navigation_scroll = ScrollableNavigation(self.sidebar)
        self.navigation_scroll.grid(row=1, column=0, sticky="nsew")
        body = self.navigation_scroll.inner
        self.stage_buttons, self.result_buttons, self.nav_buttons = {}, {}, {}
        self.navigation_groups = {}
        row = 0
        for section, entries, callback, group in (
            ("SETUP", ((key, spec[1]) for key, spec in self.stage_specs.items()), self._select_stage, self.stage_buttons),
            ("ANALYSIS", RESULT_PAGES.items(), self._select_result, self.result_buttons),
        ):
            panel = ttk.Frame(body, style="NavGroup.TFrame", padding=(4, 0, 4, 6))
            panel.grid(row=row, column=0, sticky="ew", pady=(0 if row == 0 else 18, 0))
            panel.columnconfigure(0, weight=1)
            heading = ttk.Label(panel, text=section, style="NavGroupHeading.TLabel", takefocus=False)
            heading.grid(row=0, column=0, sticky="w", padx=12, pady=(12, 7))
            ttk.Separator(panel, style="Nav.TSeparator").grid(row=1, column=0, sticky="ew", padx=12, pady=(0, 5))
            self.navigation_groups[section] = panel
            for index, (key, title) in enumerate(entries, 2):
                button = ttk.Button(panel, text=title, style="Nav.TButton", width=1,
                                    command=lambda value=key, action=callback: action(value))
                button.grid(row=index, column=0, sticky="ew", pady=1)
                button.bind("<FocusIn>", lambda _event, widget=button: self.navigation_scroll.reveal(widget))
                group[key] = self.nav_buttons[key] = button
            row += 1
        footer = ttk.Frame(self.sidebar, style="Nav.TFrame", padding=(18, 12, 10, 18))
        footer.grid(row=2, column=0, sticky="ew")
        self.version_label = ttk.Label(footer, text=f"Version {__version__}", style="NavMuted.TLabel")
        self.version_label.pack(anchor="w")
        self._active_navigation = getattr(self, "_active_navigation", "geometry")
        self._paint_navigation()

    def _selected_stage(self):
        selected = str(self.setup_tabs.select())
        return next((key for key, page in self.setup_pages.items() if str(page) == selected), "geometry")

    def _selected_workspace(self):
        if not hasattr(self, "tabs"):
            return "design"
        selected = str(self.tabs.select())
        return next((key for key in WORKSPACE_PAGES
                     if str(getattr(self, "tab_" + key, "")) == selected), "design")

    def _update_stage_context(self):
        self._stage = self._selected_stage()
        _, title, hint = self.stage_specs[self._stage]
        self.stage_title.configure(text=title)
        self.stage_hint.configure(text=hint)
        self.scroll = self.setup_pages[self._stage]

    def _paint_navigation(self):
        for key, button in self.nav_buttons.items():
            button.configure(style="NavActive.TButton" if key == self._active_navigation else "Nav.TButton")

    def _set_navigation_layout(self, setup):
        """Analysis owns the entire workspace; setup restores its inspector."""
        if hasattr(self, "panes") and self._input_visible != setup:
            self._toggle_inputs()
        if hasattr(self, "_set_analysis_chrome"):
            self._set_analysis_chrome(not setup)
            return
        if not hasattr(self, "input_toggle"):
            return
        if setup:
            if not self.input_toggle.winfo_manager():
                options = dict(getattr(self, "_input_toggle_pack", {"side": "left", "padx": (0, 10)}))
                options["before"] = self.load_btn
                self.input_toggle.pack(**options)
        elif self.input_toggle.winfo_manager():
            self._input_toggle_pack = self.input_toggle.pack_info()
            self.input_toggle.pack_forget()

    def _select_stage(self, key):
        if key not in self.stage_specs:
            raise KeyError(key)
        self._active_navigation = key
        self.setup_tabs.select(self.setup_pages[key])
        self.tabs.select(self.tab_design)
        self._update_stage_context()
        self._sync_navigation()

    def _stage_changed(self, _event=None):
        self._update_stage_context()
        self._sync_navigation()

    def _select_result(self, key):
        if key not in RESULT_PAGES:
            raise KeyError(key)
        self._active_navigation = key
        self.tabs.select(getattr(self, "tab_" + key))
        self._sync_navigation()

    def _sync_navigation(self):
        # Read the current selection rather than trusting the queued event.
        # Multiple rapid selections can enqueue old NotebookTabChanged events;
        # those events must never restore an obsolete stage or highlight.
        page = self._selected_workspace()
        if page == "design":
            self._active_navigation = self._selected_stage()
        else:
            self._active_navigation = page
        self._set_navigation_layout(page == "design")
        self._paint_navigation()
        if hasattr(self, "workspace_title"):
            self.workspace_title.set(WORKSPACE_PAGES[page])
