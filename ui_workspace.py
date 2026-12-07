"""Presentation of the design canvas, performance dashboard and run comparison."""
from __future__ import annotations

import math
import tkinter as tk
from tkinter import ttk

import numpy as np
from matplotlib.figure import Figure
from matplotlib.backends.backend_tkagg import FigureCanvasTkAgg

from ui_theme import BG, PAPER, INK, MUTED, ACCENT, BORDER
from ui_navigation import WORKSPACE_PAGES

RUN_COLORS = ("#087E8B", "#5E65CF", "#CC7A23", "#B85172", "#3C8761", "#426DA8")


class ScrollableWorkspace(ttk.Frame):
    """Preserve readable result panels when a short window needs scrolling."""
    def __init__(self, master):
        super().__init__(master, style="Paper.TFrame")
        self.columnconfigure(0, weight=1)
        self.rowconfigure(0, weight=1)
        self.canvas = tk.Canvas(self, background=PAPER, borderwidth=0, highlightthickness=0, width=1, height=1)
        self.vbar = ttk.Scrollbar(self, command=self.canvas.yview)
        self.inner = ttk.Frame(self.canvas, style="Paper.TFrame", padding=(0, 0, 8, 0))
        self.inner.columnconfigure(0, weight=1)
        self.window_id = self.canvas.create_window(0, 0, anchor="nw", window=self.inner)
        self.canvas.configure(yscrollcommand=self.vbar.set)
        self.canvas.grid(row=0, column=0, sticky="nsew")
        self.vbar.grid(row=0, column=1, sticky="ns")
        self.canvas.bind("<Configure>", self._fit)
        self.inner.bind("<Configure>", self._fit)

    def _fit(self, _event=None):
        self.canvas.itemconfigure(self.window_id, width=max(1, self.canvas.winfo_width()), height=max(self.inner.winfo_reqheight(), self.canvas.winfo_height()))
        self.canvas.configure(scrollregion=self.canvas.bbox("all"))


class WorkspaceViews:
    @staticmethod
    def _dispose_canvas(canvas):
        if canvas is None:
            return
        widget = canvas.get_tk_widget()
        for name in ("_idle_draw_id", "_event_loop_id"):
            handle = getattr(canvas, name, None)
            if handle is not None:
                widget.after_cancel(handle)
                setattr(canvas, name, None)

    def _build_results(self):
        context = ttk.Frame(self.right)
        context.grid(row=0, column=0, sticky="ew", pady=(0, 12))
        context.columnconfigure(0, weight=1)
        self.workspace_title = tk.StringVar(value="Design")
        self.workspace_heading = ttk.Label(context, textvariable=self.workspace_title, style="WorkspaceTitle.TLabel")
        self.workspace_heading.grid(row=0, column=0, columnspan=2, sticky="w", pady=(0, 5))
        self.result_status = tk.StringVar(value="Current design · Set inputs and run the analysis")
        self.status_badge = ttk.Label(context, textvariable=self.result_status, style="Status.TLabel", wraplength=500)
        self.status_badge.grid(row=1, column=0, sticky="ew", columnspan=2, pady=(0, 7))
        self.status_badge.bind("<Configure>", lambda e: self.status_badge.configure(wraplength=max(100, e.width)))
        history = ttk.Frame(context)
        history.grid(row=2, column=0, sticky="ew")
        history.columnconfigure(1, weight=1)
        ttk.Label(history, text="Result", style="Status.TLabel").grid(row=0, column=0, padx=(0, 8))
        self.history_choice = tk.StringVar(value="No results yet")
        self.history_picker = ttk.Combobox(history, textvariable=self.history_choice, state="disabled", width=22)
        self.history_picker.grid(row=0, column=1, sticky="ew")
        self.history_picker.bind("<<ComboboxSelected>>", self._select_history)
        actions = ttk.Frame(context)
        actions.grid(row=2, column=1, sticky="e", padx=(8, 0))
        self.export_csv_btn = ttk.Button(actions, text="CSV", width=5, command=self.on_export_csv, state="disabled")
        self.export_csv_btn.pack(side="left", padx=(0, 4))
        self.export_png_btn = ttk.Button(actions, text="Save plots", command=self.on_export_png, state="disabled")
        self.export_png_btn.pack(side="left")
        self.tabs = ttk.Notebook(self.right, style="App.TNotebook")
        self.tabs.grid(row=1, column=0, sticky="nsew")
        for key, title in WORKSPACE_PAGES.items():
            page = ttk.Frame(self.tabs, style="Paper.TFrame", padding=16)
            setattr(self, "tab_" + key, page)
            self.tabs.add(page, text=title)
            page.columnconfigure(0, weight=1)
        self.tabs.bind("<<NotebookTabChanged>>", self._tab_changed)
        self._build_design()
        self._build_dashboard()
        self._build_charts()
        self._build_compare()
        self._build_data()
        self._build_model()

    def _build_design(self):
        page = self.tab_design
        page.rowconfigure(2, weight=1)
        top = ttk.Frame(page, style="Paper.TFrame")
        top.grid(row=0, column=0, sticky="ew", pady=(0, 12))
        top.columnconfigure(0, weight=1)
        ttk.Label(top, text="Grain geometry", style="CardTitle.TLabel").grid(row=0, column=0, sticky="w")
        ttk.Label(top, text="LIVE DESIGN  ·  t = 0 s", style="Note.TLabel").grid(row=0, column=1, sticky="e")
        self.design_values = {}
        strip = ttk.Frame(page, style="Paper.TFrame")
        strip.grid(row=1, column=0, sticky="ew", pady=(0, 12))
        for i, (key, title) in enumerate((("mass", "Initial fuel mass"), ("area", "Total port area"), ("flux", "Initial oxidizer flux"))):
            strip.columnconfigure(i, weight=1, uniform="geometry")
            cell = tk.Frame(strip, background=BG)
            cell.grid(row=0, column=i, sticky="ew", padx=(0 if i == 0 else 4, 0 if i == 2 else 4))
            tk.Label(cell, text=title, background=BG, foreground=MUTED, font=("Segoe UI", 8), anchor="w").pack(fill="x", padx=10, pady=(9, 3))
            value = tk.StringVar(value="—")
            self.design_values[key] = value
            tk.Label(cell, textvariable=value, background=BG, foreground=INK, font=("Segoe UI", 14, "bold"), anchor="w").pack(fill="x", padx=10, pady=(0, 9))
        self.geom_fig = Figure(figsize=(6, 4), dpi=100, facecolor=PAPER, layout="constrained")
        self.geom_ax = self.geom_fig.add_subplot(111)
        self.geom_canvas = FigureCanvasTkAgg(self.geom_fig, master=page)
        self.geom_canvas.get_tk_widget().configure(width=1, height=1)
        self.geom_canvas.get_tk_widget().grid(row=2, column=0, sticky="nsew")
        self.geometry_note = tk.StringVar(value="Preparing geometry…")
        note = ttk.Label(page, textvariable=self.geometry_note, style="Note.TLabel", wraplength=600, justify="left")
        note.grid(row=3, column=0, sticky="ew", pady=(10, 10))
        note.bind("<Configure>", lambda e: note.configure(wraplength=max(100, e.width)))
        self.design_recipe = tk.StringVar(value="")
        recipe = ttk.Label(page, textvariable=self.design_recipe, style="Note.TLabel", wraplength=600, justify="left")
        recipe.grid(row=4, column=0, sticky="ew", pady=(2, 2))
        recipe.bind("<Configure>", lambda e: recipe.configure(wraplength=max(100, e.width)))

    def _build_dashboard(self):
        self.tab_summary.rowconfigure(0, weight=1)
        self.dashboard_scroll = ScrollableWorkspace(self.tab_summary)
        self.dashboard_scroll.grid(row=0, column=0, sticky="nsew")
        page = self.dashboard_scroll.inner
        page.rowconfigure(5, weight=1, minsize=int(245*self._scale))
        self.snapshot_label = ttk.Label(page, text="No results yet. Select Edit setup to define and run a design.", style="Note.TLabel", wraplength=600)
        self.snapshot_label.grid(row=0, column=0, sticky="ew", pady=(0, 8))
        self.snapshot_label.bind("<Configure>", lambda e: self.snapshot_label.configure(wraplength=max(100, e.width)))
        self.k_thrust, self.k_pc, self.k_isp, self.k_impulse = (tk.StringVar(value="—") for _ in range(4))
        self.kpi_host = ttk.Frame(page, style="Paper.TFrame")
        self.kpi_host.grid(row=1, column=0, sticky="ew", pady=(0, 10))
        self._kpi_cards, self._kpi_columns = [], None
        for title, var, symbol, color in (("Mean thrust", self.k_thrust, "Fmean", ACCENT), ("Peak chamber pressure", self.k_pc, "Pc,max · absolute", "#5264AA"), ("Total impulse", self.k_impulse, "It", "#C38B37"), ("Effective Isp", self.k_isp, "Isp,eff", "#42876C")):
            card = tk.Frame(self.kpi_host, background=BG)
            tk.Frame(card, background=color, height=3).pack(fill="x")
            tk.Label(card, text=title, background=BG, foreground=MUTED, font=("Segoe UI", 9), anchor="w").pack(fill="x", padx=12, pady=(10, 2))
            tk.Label(card, textvariable=var, background=BG, foreground=INK, font=("Segoe UI", 19, "bold"), anchor="w").pack(fill="x", padx=12)
            tk.Label(card, text=symbol, background=BG, foreground=MUTED, font=("Segoe UI", 8), anchor="w").pack(fill="x", padx=12, pady=(2, 9))
            self._kpi_cards.append(card)
        self.kpi_host.bind("<Configure>", self._layout_kpis)
        self._build_operating_point(page)
        self.quick_metrics = tk.StringVar(value="Results will appear here.")
        quick = ttk.Label(page, textvariable=self.quick_metrics, style="Note.TLabel", wraplength=600)
        quick.grid(row=3, column=0, sticky="ew", pady=(0, 10))
        quick.bind("<Configure>", lambda e: quick.configure(wraplength=max(100, e.width)))
        self.warning_label = ttk.Label(page, text="", style="Warning.TLabel", cursor="hand2", wraplength=600)
        self.warning_label.grid(row=4, column=0, sticky="ew", pady=(0, 4))
        self.warning_label.grid_remove()
        self.warning_label.bind("<Configure>", lambda e: self.warning_label.configure(wraplength=max(100, e.width-24)))
        self.warning_label.bind("<Button-1>", lambda _: self._show_result_model())
        self.summary_tabs = ttk.Notebook(page, style="Workspace.TNotebook")
        self.summary_tabs.grid(row=5, column=0, sticky="nsew")
        self.dashboard_host = ttk.Frame(self.summary_tabs, style="Paper.TFrame")
        # Matplotlib may adjust its canvas request when DPI changes. The chart
        # follows the notebook's allocated height instead of enlarging the
        # dashboard's scroll region on every render/resize.
        self.dashboard_host.configure(width=1, height=1)
        self.dashboard_host.grid_propagate(False)
        detail = ttk.Frame(self.summary_tabs, style="Paper.TFrame", padding=(0, 8, 0, 0))
        self.summary_tabs.add(self.dashboard_host, text="Performance trends")
        self.summary_tabs.add(detail, text="Detailed metrics")
        for child in (self.dashboard_host, detail):
            child.columnconfigure(0, weight=1)
            child.rowconfigure(0, weight=1)
        ttk.Label(self.dashboard_host, text="Run an analysis to view thrust and pressure together.", style="Note.TLabel").grid(row=0, column=0)
        self.summary_tree = self._tree(detail, ("item", "value", "unit"), ("Metric", "Value", "Unit"), (270, 115, 85), row=0)
        # A hidden detail table must not force the visible trend panel taller
        # than the available desktop; it expands naturally when selected.
        self.summary_tree.configure(height=3)
        self.summary_tree.column("value", anchor="e")

    def _build_operating_point(self, page):
        self.operating_card = ttk.Frame(page, style="Card.TFrame", padding=(14, 12))
        self.operating_card.grid(row=2, column=0, sticky="ew", pady=(0, 12))
        self.operating_card.columnconfigure(0, weight=1)
        ttk.Label(self.operating_card, text="Operating point / nozzle geometry", style="CardTitle.TLabel").grid(
            row=0, column=0, sticky="w", pady=(0, 10))
        self.operating_metrics = ttk.Frame(self.operating_card, style="Paper.TFrame")
        self.operating_metrics.grid(row=1, column=0, sticky="ew")
        self.operating_values, self.operating_modes = {}, {}
        self._operating_cells, self._operating_columns = [], None
        for key, title in (("flow", "Resolved oxidizer flow"), ("throat", "Throat diameter · Dt"),
                           ("exit", "Exit diameter · De"), ("expansion", "Fixed expansion · Ae/At")):
            cell = ttk.Frame(self.operating_metrics, style="Paper.TFrame")
            cell.columnconfigure(0, weight=1)
            ttk.Label(cell, text=title, style="Note.TLabel").grid(row=0, column=0, sticky="w")
            self.operating_values[key] = tk.StringVar(value="—")
            ttk.Label(cell, textvariable=self.operating_values[key], style="OperatingValue.TLabel").grid(
                row=1, column=0, sticky="w", pady=(3, 2))
            self.operating_modes[key] = tk.StringVar(value="Awaiting result")
            note = ttk.Label(cell, textvariable=self.operating_modes[key], style="Note.TLabel", wraplength=220)
            note.grid(row=2, column=0, sticky="ew")
            # Use the allocated parent width: a label's own requested width must
            # never feed back into its wrapping and cause an idle geometry loop.
            cell.bind("<Configure>", lambda event, label=note: label.configure(wraplength=max(80, event.width)))
            self._operating_cells.append(cell)
        self.operating_metrics.bind("<Configure>", self._layout_operating_point)

    def _layout_operating_point(self, event):
        columns = 4 if event.width >= 650 * self._scale else 2
        if columns == self._operating_columns:
            return
        self._operating_columns = columns
        for index in range(4):
            self.operating_metrics.columnconfigure(index, weight=1 if index < columns else 0,
                                                   uniform="operating" if index < columns else "")
        for index, cell in enumerate(self._operating_cells):
            column, row = index % columns, index // columns
            cell.grid(row=row, column=column, sticky="nsew", padx=(0 if column == 0 else 12, 0),
                      pady=(0 if row == 0 else 12, 0))

    def _update_operating_point(self, df, cfg, eps_avg):
        """Render only the resolved configuration captured with this result."""
        if cfg is None or df is None:
            for key in self.operating_values:
                self.operating_values[key].set("—")
                self.operating_modes[key].set("Awaiting result")
            return
        exit_diameter = cfg.throat_d_mm * math.sqrt(eps_avg)
        self.operating_values["flow"].set(f"{cfg.mdot_ox_g_s:,.5g} g/s")
        self.operating_values["throat"].set(f"{cfg.throat_d_mm:,.5g} mm")
        self.operating_values["exit"].set(f"{exit_diameter:,.5g} mm")
        self.operating_values["expansion"].set(f"{eps_avg:,.5g}")
        oxidizer = {"gox": "GOX", "n2o": "N₂O", "lox": "LOX"}.get(
            getattr(cfg, "oxidizer_key", "gox"), getattr(cfg, "oxidizer_key", "gox").upper())
        if getattr(cfg, "oxidizer_key", "gox") == "n2o":
            oxidizer = "N₂O gas" if cfg.n2o_reference == "gas_298" else "N₂O liquid (NBP)"
        flow_mode = "Auto O/F" if cfg.oxidizer_flow_mode == "auto" else "Manual flow"
        nozzle_mode = (f"Auto Pc · limit {cfg.chamber_pressure_limit_bar:g} bar(a)"
                       if cfg.nozzle_mode == "pressure_limit" else "Manual throat")
        self.operating_modes["flow"].set(f"{oxidizer} · {flow_mode}")
        self.operating_modes["throat"].set(nozzle_mode)
        self.operating_modes["exit"].set("De = Dt × √(Ae/At)")
        self.operating_modes["expansion"].set("Fixed for this result")

    def _layout_kpis(self, event):
        columns = 4 if event.width >= 670 * self._scale else 2
        if columns == self._kpi_columns:
            return
        self._kpi_columns = columns
        for i in range(4):
            self.kpi_host.columnconfigure(i, weight=1 if i < columns else 0, uniform="kpi" if i < columns else "")
        for i, card in enumerate(self._kpi_cards):
            col, row = i % columns, i // columns
            card.grid(row=row, column=col, sticky="nsew", padx=(0 if col == 0 else 4, 0 if col == columns-1 else 4), pady=(0, 8))

    def _render_dashboard(self):
        if self.df is None:
            return
        self._dispose_canvas(self._dashboard_canvas)
        for child in self.dashboard_host.winfo_children():
            child.destroy()
        fig = Figure(figsize=(7, 3.5), dpi=100, facecolor=PAPER, layout="constrained")
        axes = fig.subplots(2, 1, sharex=True)
        color = RUN_COLORS[((self.active_run_id or 1)-1) % len(RUN_COLORS)]
        for ax, column, label in ((axes[0], "F_N", "Thrust [N]"), (axes[1], "Pc_bar", "Pc [bar(a)]")):
            t, y = self.df.t_s.to_numpy(), self.df[column].to_numpy()
            ax.plot(t, y, color=color, linewidth=2)
            ax.fill_between(t, y, color=color, alpha=.07)
            ax.set_ylabel(label, fontsize=9, color=MUTED)
            self._style_axis(ax)
            ax.set_ylim(bottom=0)
            ax.margins(x=.02, y=.15)
        if getattr(self.result_config, "nozzle_mode", "manual") == "pressure_limit":
            cap = self.result_config.chamber_pressure_limit_bar
            axes[1].axhline(cap, color="#B4772B", linestyle="--", linewidth=1.3,
                            label=f"Pc limit · {cap:g} bar(a)")
            axes[1].set_ylim(0, max(axes[1].get_ylim()[1], cap * 1.12))
            axes[1].legend(loc="upper right", fontsize=8, frameon=False)
        axes[-1].set_xlabel("Time [s]", fontsize=9, color=MUTED)
        self._dashboard_canvas = FigureCanvasTkAgg(fig, master=self.dashboard_host)
        self._dashboard_canvas.get_tk_widget().configure(width=1, height=1)
        self._dashboard_canvas.get_tk_widget().grid(row=0, column=0, sticky="nsew")
        self._dashboard_canvas.draw_idle()

    @staticmethod
    def _style_axis(ax):
        ax.set_axisbelow(True)
        ax.grid(axis="y", color="#E5EBF2", linewidth=.7)
        ax.spines[["top", "right"]].set_visible(False)
        ax.spines[["left", "bottom"]].set_color(BORDER)
        ax.tick_params(colors=MUTED, labelsize=8)

    def _build_charts(self):
        page = self.tab_charts
        self.chart_choice = tk.StringVar(value=self.chart_titles["thrust"])
        top = ttk.Frame(page, style="Paper.TFrame")
        top.grid(row=0, column=0, sticky="ew", pady=(0, 8))
        for key, label in (("thrust", "F"), ("pc", "Pc"), ("of", "O/F")):
            ttk.Button(top, text=label, width=4, style="Quiet.TButton", command=lambda k=key: self.chart_choice.set(self.chart_titles[k])).pack(side="left", padx=(0, 4))
        ttk.Combobox(top, textvariable=self.chart_choice, values=tuple(self.chart_titles.values()), state="readonly", width=19).pack(side="right")
        self.chart_choice.trace_add("write", lambda *_: self._render_selected_chart())
        self.chart_host = ttk.Frame(page, style="Paper.TFrame")
        self.chart_host.grid(row=1, column=0, sticky="nsew")
        self.chart_host.columnconfigure(0, weight=1)
        self.chart_host.rowconfigure(0, weight=1)
        page.rowconfigure(1, weight=1)
        empty = ttk.Label(self.chart_host, text="Run an analysis to explore performance and fuel over time.", style="Note.TLabel", wraplength=380, justify="center")
        empty.grid(row=0, column=0, sticky="ew")
        empty.bind("<Configure>", lambda e: empty.configure(wraplength=max(100, e.width)))

    def _build_data(self):
        self.data_page = 0
        self.data_caption = tk.StringVar(value="No simulation data")
        top = ttk.Frame(self.tab_data, style="Paper.TFrame")
        top.grid(row=0, column=0, sticky="ew", pady=(0, 10))
        top.columnconfigure(0, weight=1)
        ttk.Label(top, textvariable=self.data_caption, style="Note.TLabel").grid(row=0, column=0, sticky="w")
        self.data_group = tk.StringVar(value="Core performance")
        group = ttk.Combobox(top, textvariable=self.data_group, values=("Core performance", "Fuel & geometry", "All columns"), state="readonly", width=18)
        group.grid(row=0, column=1, padx=8)
        group.bind("<<ComboboxSelected>>", lambda _: self._render_data())
        self.data_previous = ttk.Button(top, text="←", width=3, command=lambda: self._render_data(-1), state="disabled")
        self.data_previous.grid(row=0, column=2, padx=4)
        self.data_next = ttk.Button(top, text="→", width=3, command=lambda: self._render_data(1), state="disabled")
        self.data_next.grid(row=0, column=3)
        self.tab_data.rowconfigure(1, weight=1)
        self.data_tree = self._tree(self.tab_data, ("t_s",), ("Time [s]",), (120,), row=1)
        self.data_tree.bind("<Control-c>", self._copy_data_rows)
        help_text = ttk.Label(self.tab_data, text="Select rows and press Ctrl+C · CSV exports all samples and setup metadata.", style="Note.TLabel", wraplength=500)
        help_text.grid(row=2, column=0, sticky="ew", pady=(8, 0))
        help_text.bind("<Configure>", lambda e: help_text.configure(wraplength=max(100, e.width)))

    def _copy_data_rows(self, _event=None):
        rows = self.data_tree.selection()
        if not rows:
            return "break"
        columns = self.data_tree["columns"]
        text = "\t".join(columns) + "\n" + "\n".join("\t".join(map(str, self.data_tree.item(row, "values"))) for row in rows)
        self.master.clipboard_clear()
        self.master.clipboard_append(text)
        self.prog_lbl.configure(text=f"Copied {len(rows)} data rows.")
        return "break"

    def _build_model(self):
        page = self.tab_model
        page.rowconfigure(2, weight=1)
        top = ttk.Frame(page, style="Paper.TFrame")
        top.grid(row=0, column=0, sticky="ew", pady=(0, 8))
        self.model_view = tk.StringVar(value="result")
        ttk.Label(top, text="SELECTED RESULT", style="Note.TLabel").pack(side="left")
        self.model_scope = tk.StringVar(value="No result selected")
        scope = ttk.Label(page, textvariable=self.model_scope, style="CardTitle.TLabel", wraplength=500)
        scope.grid(row=1, column=0, sticky="ew", pady=(0, 10))
        scope.bind("<Configure>", lambda e: scope.configure(wraplength=max(100, e.width)))
        frame = ttk.Frame(page, style="Paper.TFrame")
        frame.grid(row=2, column=0, sticky="nsew")
        frame.columnconfigure(0, weight=1)
        frame.rowconfigure(0, weight=1)
        self.model_text = tk.Text(frame, background=PAPER, foreground=INK, wrap="word", borderwidth=0, highlightthickness=0, padx=4, pady=8, font=("Segoe UI", 10), spacing3=5, width=1, height=1)
        bar = ttk.Scrollbar(frame, command=self.model_text.yview)
        self.model_text.configure(yscrollcommand=bar.set)
        self.model_text.grid(row=0, column=0, sticky="nsew")
        bar.grid(row=0, column=1, sticky="ns")
        self._refresh_model_notes()

    def _show_result_model(self):
        self.model_view.set("result")
        self._refresh_model_notes()
        self.tabs.select(self.tab_model)

    def _build_compare(self):
        self.tab_compare.rowconfigure(0, weight=1)
        self.comparison_scroll = ScrollableWorkspace(self.tab_compare)
        self.comparison_scroll.grid(row=0, column=0, sticky="nsew")
        page = self.comparison_scroll.inner
        page.rowconfigure(3, weight=1, minsize=int(235*self._scale))
        top = ttk.Frame(page, style="Paper.TFrame")
        top.grid(row=0, column=0, sticky="ew", pady=(0, 8))
        top.columnconfigure(0, weight=1)
        ttk.Label(top, text="Run comparison", style="CardTitle.TLabel").grid(row=0, column=0, sticky="w")
        self.restore_btn = ttk.Button(top, text="Load selected setup", command=self._restore_result_inputs, state="disabled")
        self.restore_btn.grid(row=0, column=1, sticky="e")
        self.compare_note = tk.StringVar(value="The latest 6 runs are kept for this session. Run at least two analyses to compare results.")
        note = ttk.Label(page, textvariable=self.compare_note, style="Note.TLabel", wraplength=600)
        note.grid(row=1, column=0, sticky="ew", pady=(0, 10))
        note.bind("<Configure>", lambda e: note.configure(wraplength=max(100, e.width)))
        self.compare_tree = self._tree(page, ("run", "time", "thrust", "pc", "impulse", "isp", "status"),
                                       ("Run", "Duration [s]", "Mean F [N]", "Peak Pc [bar(a)]", "It [N·s]", "Isp,eff [s]", "Termination"), (180, 95, 115, 140, 110, 115, 120), row=2)
        self.compare_tree.configure(height=3, selectmode="browse")
        self.compare_tree.bind("<<TreeviewSelect>>", self._compare_selected)
        self.compare_tree.bind("<Double-1>", lambda _: self._open_compare_result())
        self.compare_host = ttk.Frame(page, style="Paper.TFrame")
        self.compare_host.grid(row=3, column=0, sticky="nsew", pady=(10, 0))
        self.compare_host.rowconfigure(0, weight=1)
        self.compare_host.columnconfigure(0, weight=1)
        ttk.Label(self.compare_host, text="Change inputs and run again to overlay thrust curves.", style="Note.TLabel").grid(row=0, column=0)

    def _render_comparison(self, draw_plot=True):
        records = self.history.records
        self.compare_tree.delete(*self.compare_tree.get_children())
        for record in records:
            m = record.scalar_metrics
            values = (record.label, f"{m.get('t_end_s', 0):.3g}", f"{m.get('F_mean_N', 0):.1f}", f"{m.get('Pc_peak_bar', 0):.2f}", f"{m.get('total_impulse_Ns', 0):.1f}", f"{m.get('effective_isp_s', 0):.1f}", "Partial result" if record.is_partial else "Duration reached" if record.termination_reason == "duration_reached" else "Fuel depleted")
            self.compare_tree.insert("", "end", iid=str(record.id), values=values)
        self._comparison_dirty = not draw_plot
        if not draw_plot:
            return
        self._dispose_canvas(self._compare_canvas)
        for child in self.compare_host.winfo_children():
            child.destroy()
        if not records:
            return
        fig = Figure(figsize=(7, 3.4), dpi=100, facecolor=PAPER, layout="constrained")
        ax = fig.add_subplot(111)
        for record in records:
            df = record.dataframe
            label = f"Run {record.id:02d}" + (" · partial" if record.is_partial else "")
            ax.plot(df.t_s, df.F_N, color=RUN_COLORS[(record.id-1) % len(RUN_COLORS)], linewidth=2, label=label)
        ax.set_ylabel("Thrust [N]", color=MUTED, fontsize=9)
        ax.set_xlabel("Time [s]", color=MUTED, fontsize=9)
        self._style_axis(ax)
        ax.set_ylim(bottom=0)
        ax.legend(loc="best", frameon=False, fontsize=8, ncol=min(len(records), 3))
        self._compare_canvas = FigureCanvasTkAgg(fig, master=self.compare_host)
        self._compare_canvas.get_tk_widget().configure(width=1, height=1)
        self._compare_canvas.get_tk_widget().grid(row=0, column=0, sticky="nsew")
        self._compare_canvas.draw_idle()
        self.compare_note.set("Latest 6 runs · Select a row for changes from the first retained run; double-click to open it.\nPartial results cover different durations. Check termination conditions when comparing total impulse.")

    def _compare_selected(self, _event=None):
        selection = self.compare_tree.selection()
        if not selection:
            return
        record = self.history.get(int(selection[0]))
        baseline = self.history.records[0]
        if record is None:
            return
        pieces = []
        for key, label in (("F_mean_N", "Mean thrust"), ("Pc_peak_bar", "Peak pressure"), ("total_impulse_Ns", "Total impulse")):
            value, base = record.scalar_metrics.get(key), baseline.scalar_metrics.get(key)
            if isinstance(value, (int, float)) and isinstance(base, (int, float)) and base != 0:
                pieces.append(f"{label} {(value/base-1)*100:+.1f}%")
        self.compare_note.set(f"Run {record.id:02d} / baseline Run {baseline.id:02d}  ·  " + "  /  ".join(pieces) + "\nCheck run durations and termination conditions. Double-click to open the result.")

    def _open_compare_result(self):
        selection = self.compare_tree.selection()
        if selection:
            self._load_history_record(int(selection[0]))

    def _build_run_bar(self):
        footer = ttk.Frame(self, padding=(22, 10, 22, 16))
        self.run_footer = footer
        footer.grid(row=2, column=1, sticky="ew")
        footer.columnconfigure(0, weight=1)
        self.readiness = tk.StringVar(value="Checking inputs…")
        self.readiness_label = ttk.Label(footer, textvariable=self.readiness, style="Status.TLabel", cursor="hand2", wraplength=500)
        self.readiness_label.grid(row=0, column=0, sticky="ew", padx=(0, 12))
        self.readiness_label.bind("<Button-1>", lambda _: self._focus_validation_error())
        self.readiness_label.bind("<Configure>", lambda e: self.readiness_label.configure(wraplength=max(100, e.width)))
        self.prog_lbl = ttk.Label(footer, text="Ctrl+Enter to run · Esc to cancel", style="Status.TLabel", wraplength=600)
        self.prog_lbl.grid(row=1, column=0, sticky="ew", padx=(0, 12), pady=(4, 0))
        self.prog_lbl.bind("<Configure>", lambda e: self.prog_lbl.configure(wraplength=max(100, e.width)))
        self.cancel_btn = ttk.Button(footer, text="Cancel", command=self.on_cancel, state="disabled")
        self.cancel_btn.grid(row=0, column=1, rowspan=2, sticky="ns", padx=(0, 8))
        self.run_btn = ttk.Button(footer, text="Run analysis  →", style="Accent.TButton", command=self.on_run)
        self.run_btn.grid(row=0, column=2, rowspan=2, sticky="ns")
        self.prog = ttk.Progressbar(footer, maximum=100, mode="determinate")
        self.prog.grid(row=2, column=0, columnspan=3, sticky="ew", pady=(10, 0))
