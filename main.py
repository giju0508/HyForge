"""HyForge desktop workspace. Only the main thread may call Tk."""
from __future__ import annotations

import copy
import json
import math
import os
import queue
import signal
import sys
import threading
import time
import webbrowser
from dataclasses import asdict, fields
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace

import tkinter as tk
from tkinter import filedialog, font as tkfont, messagebox, ttk

import numpy as np
from matplotlib.backends.backend_tkagg import FigureCanvasTkAgg, NavigationToolbar2Tk
from matplotlib.colors import ListedColormap
from matplotlib.figure import Figure
from matplotlib import rcParams

import calculation as sim
from flow_optimizer import optimize_oxidizer_flow
from nozzle_sizing import run_with_nozzle_sizing
from geometry import build_geometry, geometry_preview
from oxidizer_data import OXIDIZER_PRESETS, get_oxidizer_reference, regression_applicability_warning
from app_version import __version__
from run_history import RunHistory
from ui_workspace import WorkspaceViews, ScrollableWorkspace, RUN_COLORS
from ui_navigation import NavigationViews, ScrollableNavigation
from ui_theme import BG, PAPER, INK, MUTED, ACCENT, BORDER, NAV_BG, NAV_MUTED, apply_modern_style

CHARTS = {"thrust": "Thrust", "pc": "Chamber pressure", "isp": "Specific impulse",
          "of": "Mixture ratio O/F", "web_port": "Web & port diameter",
          "port_area": "Port area", "result": "Propellant consumption"}
SHAPES = {"single": "Circular port", "multiport": "Multiport", "finocyl": "Finocyl"}
STAGES = {"geometry": ("01", "Design", "Define the grain cross-section and dimensions."),
          "fuel": ("02", "Fuel Grain", "Choose the grain material and its regression correlation."),
          "operating": ("03", "Oxidizer", "Set oxidizer flow and requested burn duration."),
          "nozzle": ("04", "Nozzle", "Enter a throat diameter or size it from a pressure limit."),
          "solver": ("05", "Solver", "Adjust numerical settings when needed.")}
END_REASONS = {"duration_reached": "Duration reached", "fuel_burnout": "Fuel burnout",
               "combustion_model_limit": "Model limit · partial result"}
rcParams["font.family"] = ["Segoe UI", "DejaVu Sans"] if sys.platform == "win32" else ["DejaVu Sans"]
rcParams["axes.unicode_minus"] = False
FUEL_FIELDS = ("fuel_formula", "fuel_rho_kg_m3", "fuel_reg_a_mm_s", "fuel_reg_n",
               "fuel_reg_clamp_min_mm_s", "fuel_reg_clamp_max_mm_s",
               "fuel_h_cal_per_mol", "fuel_rho_g_cc")


def resource_path(rel_path: str) -> str:
    return str(Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent)) / rel_path)


class InputError(ValueError):
    def __init__(self, key, message):
        super().__init__(message)
        self.key = key


class ScrollableFrame(ttk.Frame):
    """Fluid-width input area; no fixed canvas width or global wheel capture."""
    def __init__(self, master, **kwargs):
        super().__init__(master, **kwargs)
        self.columnconfigure(0, weight=1)
        self.rowconfigure(0, weight=1)
        self.canvas = tk.Canvas(self, width=1, height=1, background=PAPER, highlightthickness=0, borderwidth=0)
        self.vbar = ttk.Scrollbar(self, orient="vertical", command=self.canvas.yview)
        self.inner = ttk.Frame(self.canvas, style="Paper.TFrame", padding=14)
        self.inner.columnconfigure(0, weight=1)
        self.inner_id = self.canvas.create_window((0, 0), window=self.inner, anchor="nw")
        self.canvas.configure(yscrollcommand=self.vbar.set)
        self.canvas.grid(row=0, column=0, sticky="nsew")
        self.vbar.grid(row=0, column=1, sticky="ns")
        self.inner.bind("<Configure>", lambda _: self.canvas.configure(scrollregion=self.canvas.bbox("all")))
        self.canvas.bind("<Configure>", lambda e: self.canvas.itemconfigure(self.inner_id, width=e.width))

    def scroll_to(self, widget):
        self.update_idletasks()
        y = widget.winfo_rooty() - self.inner.winfo_rooty()
        self.canvas.yview_moveto(max(0, y - 40) / max(self.inner.winfo_height(), 1))




class HyForgeApp(NavigationViews, WorkspaceViews, ttk.Frame):
    chart_titles = CHARTS
    stage_specs = STAGES
    def __init__(self, master):
        super().__init__(master)
        self.master = master
        master.title(f"HyForge {__version__} · Hybrid internal ballistics")
        master.protocol("WM_DELETE_WINDOW", self._close)
        self.df = self.result_config = self.result_metadata = self.eps_avg = None
        self.metrics, self.figures, self.canvases = {}, {}, {}
        self.inputs, self.input_entries = {}, {}
        self._field_labels, self._field_pages, self._field_frames = {}, {}, {}
        self._events, self._cancel_event = queue.SimpleQueue(), threading.Event()
        self._busy = self._closed = False
        self._suspend_changes = True
        self._preview_after = self._validation_after = None
        self._plot_canvas = self._plot_toolbar = self._opt_of = None
        self._dashboard_canvas = self._compare_canvas = None
        self._mode_core = {"single": "30.0", "multiport": "10.0", "finocyl": "20.0"}
        self._previous_core = "single"
        self._scale = max(.9, float(master.tk.call("tk", "scaling")) / 1.3333)
        self.history, self.active_run_id = RunHistory(capacity=6), None
        self._history_ids, self._input_visible = [], True
        self._stage = "geometry"
        self._active_navigation = "geometry"
        self.project_name = tk.StringVar(value="Untitled design")
        self.grid(sticky="nsew")
        master.columnconfigure(0, weight=1)
        master.rowconfigure(0, weight=1)
        self.columnconfigure(1, weight=1)
        self.rowconfigure(1, weight=1)
        self._build_sidebar()
        self._build_header()
        self.panes = tk.PanedWindow(self, orient="horizontal", sashwidth=12, sashrelief="flat", background=BG, borderwidth=0, opaqueresize=True)
        self.panes.grid(row=1, column=1, sticky="nsew", padx=(22, 22), pady=(4, 12))
        self.left = ttk.Frame(self.panes, style="Paper.TFrame")
        self.right = ttk.Frame(self.panes)
        for pane in (self.left, self.right):
            pane.columnconfigure(0, weight=1)
            pane.rowconfigure(1, weight=1)
        self.panes.add(self.left, minsize=int(280 * self._scale), width=int(330 * self._scale), stretch="never")
        self.panes.add(self.right, minsize=int(430 * self._scale), stretch="always")
        inspector = ttk.Frame(self.left, style="Paper.TFrame", padding=(18, 18, 18, 12))
        inspector.grid(row=0, column=0, sticky="ew")
        self.stage_title = ttk.Label(inspector, text=STAGES["geometry"][1], style="CardTitle.TLabel")
        self.stage_title.pack(anchor="w")
        self.stage_hint = ttk.Label(inspector, text=STAGES["geometry"][2], style="Note.TLabel", wraplength=250)
        self.stage_hint.pack(fill="x", pady=(6, 0))
        self.stage_hint.bind("<Configure>", lambda e: self.stage_hint.configure(wraplength=max(100, e.width)))
        self.setup_tabs = ttk.Notebook(self.left, style="App.TNotebook")
        self.setup_tabs.grid(row=1, column=0, sticky="nsew")
        self.setup_pages = {}
        for key, (_, title, _) in STAGES.items():
            page = ScrollableFrame(self.setup_tabs)
            self.setup_tabs.add(page, text=title)
            self.setup_pages[key] = page
        self.scroll = self.setup_pages["geometry"]
        self.setup_tabs.bind("<<NotebookTabChanged>>", self._stage_changed)
        self._build_inputs()
        self._build_results()
        self._build_run_bar()
        self._suspend_changes = False
        for key, var in self.inputs.items():
            var.trace_add("write", lambda *_args, field=key: self._input_changed(field))
        self.core_type_var.trace_add("write", lambda *_: self._core_changed())
        self.fuel_type_var.trace_add("write", lambda *_: self._apply_fuel_preset())
        master.bind("<MouseWheel>", self._mousewheel, add="+")
        master.bind("<Control-Return>", lambda _: self._select_stage(self._stage)
                    if self._selected_workspace() != "design" and not self._busy else self.on_run())
        master.bind("<Control-s>", lambda _: self.on_save_config())
        master.bind("<Control-o>", lambda _: self.on_load_config())
        master.bind("<Escape>", lambda _: self.on_cancel())
        for n, stage in enumerate(STAGES, 1):
            master.bind(f"<Alt-Key-{n}>", lambda _e, key=stage: self._select_stage(key))
        self._schedule_geometry_preview()
        self._schedule_validation()
        self._poll_after = master.after(60, self._poll_events)


    def _build_header(self):
        header = ttk.Frame(self, padding=(22, 20, 22, 14))
        header.grid(row=0, column=1, sticky="ew")
        header.columnconfigure(0, weight=1)
        heading = ttk.Frame(header)
        heading.grid(row=0, column=0, sticky="w")
        ttk.Label(heading, text="Hybrid internal ballistics", style="PageTitle.TLabel").pack(anchor="w")
        ttk.Label(heading, textvariable=self.project_name, style="Status.TLabel").pack(anchor="w", pady=(4, 0))
        actions = ttk.Frame(header)
        actions.grid(row=0, column=1, sticky="e")
        self.input_toggle = ttk.Button(actions, text="Hide inputs", style="Quiet.TButton", command=self._toggle_inputs)
        self.input_toggle.pack(side="left", padx=(0, 10))
        self.load_btn = ttk.Button(actions, text="Open", command=self.on_load_config)
        self.load_btn.pack(side="left", padx=3)
        self.save_btn = ttk.Button(actions, text="Save design", command=self.on_save_config)
        self.save_btn.pack(side="left", padx=(3, 0))

    def _set_analysis_chrome(self, analysis):
        if not hasattr(self, "input_toggle"):
            return
        for button in (self.input_toggle, self.load_btn, self.save_btn):
            button.pack_forget()
        if not analysis:
            self.input_toggle.pack(side="left", padx=(0, 10))
            self.load_btn.pack(side="left", padx=3)
            self.save_btn.pack(side="left", padx=(3, 0))
        if not hasattr(self, "run_btn"):
            return
        if self.df is None and not self._busy:
            self.result_status.set("No results yet · Select Edit setup to define and run a design" if analysis
                                   else "Current design · Set inputs and run the analysis")
        if analysis:
            self.readiness_label.grid_remove()
        else:
            self.readiness_label.grid()
        for control in (self.cancel_btn, self.prog, self.prog_lbl):
            control.grid() if not analysis or self._busy else control.grid_remove()
        action = ("Edit setup  →" if analysis else
                  "Optimize & run  →" if self.inputs["oxidizer_flow_mode"].get() == "auto" else
                  "Size nozzle & run  →" if self.inputs["nozzle_mode"].get() == "pressure_limit" else "Run analysis  →")
        self.run_btn.configure(text="Running…" if self._busy else action,
                               command=(lambda: self._select_stage(self._stage)) if analysis else self.on_run)

    def _toggle_inputs(self):
        if self._input_visible:
            self._inspector_width = self.left.winfo_width()
            self.panes.forget(self.left)
        else:
            self.panes.add(self.left, before=self.right, minsize=int(280 * self._scale), width=getattr(self, "_inspector_width", int(330*self._scale)), stretch="never")
        self._input_visible = not self._input_visible
        self.input_toggle.configure(text="Hide inputs" if self._input_visible else "Show inputs")




    def _section(self, page, text, note=None):
        frame = ttk.Frame(self.setup_pages[page].inner, style="Paper.TFrame")
        frame.pack(fill="x", pady=(0, 20))
        ttk.Label(frame, text=text, style="Section.TLabel").pack(anchor="w", pady=(0, 8))
        if note:
            label = ttk.Label(frame, text=note, style="Note.TLabel", justify="left", wraplength=260)
            label.pack(fill="x", pady=(0, 8))
            label.bind("<Configure>", lambda e, w=label: w.configure(wraplength=max(80, e.width)))
        return frame

    def _field(self, parent, page, key, label, default, unit="", note=None):
        frame = ttk.Frame(parent, style="Paper.TFrame")
        frame.pack(fill="x", pady=(0, 10))
        frame.columnconfigure(0, weight=1)
        title = ttk.Label(frame, text=label, style="Paper.TLabel")
        title.grid(row=0, column=0, columnspan=2, sticky="w", pady=(0, 4))
        var = tk.StringVar(value=str(default))
        self.inputs[key] = var
        entry = ttk.Entry(frame, textvariable=var, width=10)
        entry.grid(row=1, column=0, sticky="ew")
        ttk.Label(frame, text=unit, style="Note.TLabel", width=8, anchor="e").grid(row=1, column=1, sticky="e", padx=(6, 0))
        if note:
            hint = ttk.Label(frame, text=note, style="Note.TLabel", wraplength=250, justify="left")
            hint.grid(row=2, column=0, columnspan=2, sticky="ew", pady=(4, 0))
            hint.bind("<Configure>", lambda e, w=hint: w.configure(wraplength=max(80, e.width)))
        self.input_entries[key] = entry
        self._field_labels[key], self._field_pages[key], self._field_frames[key] = label, page, frame
        return title

    def _build_inputs(self):
        geo = self._section("geometry", "Port geometry")
        self.core_type_var = tk.StringVar(value="single")
        choices = ttk.Frame(geo, style="Paper.TFrame")
        choices.pack(fill="x", pady=(0, 16))
        for n, (key, label) in enumerate(SHAPES.items()):
            choices.columnconfigure(n, weight=1, uniform="shapes")
            ttk.Radiobutton(choices, text=label.replace(" port", ""), value=key, variable=self.core_type_var, style="Segment.TRadiobutton").grid(row=0, column=n, sticky="ew", padx=(0, 3))
        self.core_d_label = self._field(geo, "geometry", "core_d_mm", "Initial port diameter · Dp", 30, "mm")
        self._field(geo, "geometry", "port_count", "Port count", 6)
        self._field(geo, "geometry", "port_ring_radius_mm", "Port ring radius", "", "mm", "Leave blank for automatic non-overlapping placement.")
        self._field(geo, "geometry", "fin_d_mm", "Overall fin diameter", 48, "mm", "Tip-to-tip diameter, including rounded ends.")
        self._field(geo, "geometry", "fin_width_mm", "Fin width", 6, "mm")
        self._field(geo, "geometry", "fin_count", "Fin count", 8)
        grain = self._section("geometry", "Grain dimensions")
        self._field(grain, "geometry", "fuel_od_mm", "Outer diameter · Do", 60, "mm")
        self._field(grain, "geometry", "fuel_L_mm", "Grain length · L", 400, "mm")
        self._next_stage("geometry", "fuel", "Next · Fuel Grain")
        fuel = self._section("fuel", "Fuel material")
        self.fuel_type_var = tk.StringVar(value="abs")
        self.fuel_display = tk.StringVar(value="ABS")
        self.fuel_names = {"abs": "ABS", "pla": "PLA", "paraffin": "Paraffin", "custom": "Custom"}
        picker = ttk.Combobox(fuel, textvariable=self.fuel_display, values=tuple(self.fuel_names.values()), state="readonly", width=12)
        picker.pack(fill="x", pady=(0, 10))
        picker.bind("<<ComboboxSelected>>", lambda _: self.fuel_type_var.set(next(k for k, v in self.fuel_names.items() if v == self.fuel_display.get())))
        ttk.Button(fuel, text="Copy preset to custom material", style="Quiet.TButton", command=lambda: self.fuel_type_var.set("custom")).pack(fill="x", pady=(0, 12))
        self.fuel_note = ttk.Label(fuel, text="", style="Note.TLabel", wraplength=260, justify="left")
        self.fuel_note.pack(fill="x", pady=(0, 8))
        self.fuel_note.bind("<Configure>", lambda e: self.fuel_note.configure(wraplength=max(80, e.width)))
        ttk.Button(fuel, text="View material evidence ↗", style="Quiet.TButton", command=self._show_input_model).pack(fill="x", pady=(0, 12))
        preset = sim.FUEL_PRESETS["abs"]
        self._field(fuel, "fuel", "fuel_rho_kg_m3", "Grain bulk density · ρf", preset.fuel_rho_kg_m3, "kg/m³")
        self.density_note = ttk.Label(fuel, text="", style="Note.TLabel")
        self.density_note.pack(anchor="w", pady=(0, 8))
        self.inputs["fuel_rho_g_cc"] = tk.StringVar(value=str(preset.fuel_rho_g_cc))
        reg = self._section("fuel", "Fuel regression", "ṙ = a · Goxⁿ\nGox [kg/m²/s] · ṙ [mm/s]")
        self._field(reg, "fuel", "fuel_reg_a_mm_s", "Regression coefficient · a", preset.fuel_reg_a_mm_s)
        self._field(reg, "fuel", "fuel_reg_n", "Regression exponent · n", preset.fuel_reg_n)
        thermo = self._section("fuel", "Thermochemistry", "Reference state: 298.15 K. Formation enthalpy is per mole of the formula below.")
        self._field(thermo, "fuel", "fuel_formula", "CEA elemental formula", preset.formula)
        self._field(thermo, "fuel", "fuel_h_cal_per_mol", "Formation enthalpy · ΔHf°", preset.fuel_h_cal_per_mol, "cal/mol")
        self._next_stage("fuel", "operating", "Next · Oxidizer")
        oxidizer = self._section("operating", "Oxidizer")
        self.inputs["oxidizer_key"] = tk.StringVar(value="gox")
        oxidizer_choices = ttk.Frame(oxidizer, style="Paper.TFrame")
        oxidizer_choices.pack(fill="x", pady=(0, 12))
        for i, key in enumerate(OXIDIZER_PRESETS):
            oxidizer_choices.columnconfigure(i, weight=1, uniform="oxidizer")
            ttk.Radiobutton(oxidizer_choices, text=key.upper(), value=key,
                            variable=self.inputs["oxidizer_key"], style="Segment.TRadiobutton").grid(
                                row=0, column=i, sticky="ew", padx=(0, 3))
        self.inputs["n2o_reference"] = tk.StringVar(value="liquid_nbp")
        self.n2o_reference_names = {"liquid_nbp": "Liquid · normal boiling point", "gas_298": "Gas · 298.15 K"}
        self.n2o_reference_display = tk.StringVar(value=self.n2o_reference_names["liquid_nbp"])
        self.n2o_reference_frame = ttk.Frame(oxidizer, style="Paper.TFrame")
        ttk.Label(self.n2o_reference_frame, text="N2O thermochemical reference", style="Paper.TLabel").pack(anchor="w", pady=(0, 4))
        reference_picker = ttk.Combobox(self.n2o_reference_frame, textvariable=self.n2o_reference_display,
                                       values=tuple(self.n2o_reference_names.values()), state="readonly", width=12)
        reference_picker.pack(fill="x")
        reference_picker.bind("<<ComboboxSelected>>", lambda _: self.inputs["n2o_reference"].set(
            next(key for key, value in self.n2o_reference_names.items() if value == self.n2o_reference_display.get())))
        self.oxidizer_note = ttk.Label(oxidizer, style="Note.TLabel", wraplength=250, justify="left")
        self.oxidizer_note.pack(fill="x", pady=(0, 8))
        self.oxidizer_warning = ttk.Label(oxidizer, style="Note.TLabel", wraplength=250, justify="left")
        self.oxidizer_warning.pack(fill="x", pady=(0, 8))
        self.setup_pages["operating"].canvas.bind("<Configure>", lambda e: (
            self.oxidizer_note.configure(wraplength=max(80, e.width - 28)),
            self.oxidizer_warning.configure(wraplength=max(80, e.width - 28))), add="+")
        self.oxidizer_evidence_btn = ttk.Button(oxidizer, text="View oxidizer & model evidence ↗", style="Quiet.TButton", command=self._show_input_model)
        self.oxidizer_evidence_btn.pack(fill="x")
        self._apply_oxidizer_visibility()
        run = self._section("operating", "Mass flow & burn duration", "Constant oxidizer mass flow during the requested burn.")
        self.inputs["oxidizer_flow_mode"] = tk.StringVar(value="manual")
        flow_choices = ttk.Frame(run, style="Paper.TFrame")
        flow_choices.pack(fill="x", pady=(0, 12))
        for i, (key, title) in enumerate((("manual", "Manual flow"), ("auto", "Auto O/F"))):
            flow_choices.columnconfigure(i, weight=1, uniform="flow")
            ttk.Radiobutton(flow_choices, text=title, value=key, variable=self.inputs["oxidizer_flow_mode"],
                            style="Segment.TRadiobutton").grid(row=0, column=i, sticky="ew", padx=(0, 3))
        self.flow_manual = ttk.Frame(run, style="Paper.TFrame")
        self.flow_auto = ttk.Frame(run, style="Paper.TFrame")
        self._field(self.flow_manual, "operating", "mdot_ox_g_s", "Oxidizer mass flow · ṁox", 100, "g/s")
        self._field(self.flow_auto, "operating", "oxidizer_flow_min_g_s", "Search minimum flow", 10, "g/s")
        self._field(self.flow_auto, "operating", "oxidizer_flow_max_g_s", "Search maximum flow", 500, "g/s")
        hint = ttk.Label(self.flow_auto, style="Note.TLabel", justify="left", wraplength=250,
                         text="Find the constant flow with the highest effective Isp for this grain over the full requested burn. O/F may vary during the burn. Each candidate uses a calculated fixed nozzle expansion ratio.")
        hint.pack(fill="x", pady=(0, 10))
        # Wrap against the viewport, not the label's own requested width. A
        # self-sizing callback can oscillate while this setup page is hidden.
        self.setup_pages["operating"].canvas.bind(
            "<Configure>", lambda e: hint.configure(wraplength=max(80, e.width - 28)), add="+")
        self.flow_anchor = ttk.Frame(run, style="Paper.TFrame")
        self.flow_anchor.pack(fill="x")
        self._apply_flow_visibility()
        self._field(run, "operating", "burn_time_s", "Requested burn duration · tb", 5, "s")
        self._next_stage("operating", "nozzle", "Next · Nozzle")
        nozzle = self._section("nozzle", "Throat sizing")
        self.inputs["nozzle_mode"] = tk.StringVar(value="manual")
        nozzle_choices = ttk.Frame(nozzle, style="Paper.TFrame")
        nozzle_choices.pack(fill="x", pady=(0, 12))
        for i, (key, title) in enumerate((("manual", "Manual throat"), ("pressure_limit", "Auto · Pc limit"))):
            nozzle_choices.columnconfigure(i, weight=1, uniform="nozzle")
            ttk.Radiobutton(nozzle_choices, text=title, value=key, variable=self.inputs["nozzle_mode"],
                            style="Segment.TRadiobutton").grid(row=0, column=i, sticky="ew", padx=(0, 3))
        self.nozzle_manual = ttk.Frame(nozzle, style="Paper.TFrame")
        self.nozzle_auto = ttk.Frame(nozzle, style="Paper.TFrame")
        self._field(self.nozzle_manual, "nozzle", "throat_d_mm", "Throat diameter · Dt", 12, "mm")
        self._field(self.nozzle_auto, "nozzle", "chamber_pressure_limit_bar", "Chamber pressure limit · Pc,max", 20, "bar(a)")
        nozzle_hint = ttk.Label(self.nozzle_auto, style="Note.TLabel", justify="left", wraplength=250,
                               text="Size a fixed throat from the peak modeled pressure over the full requested burn. The limit is absolute pressure. With Auto O/F, each flow candidate gets a pressure-limited throat.")
        nozzle_hint.pack(fill="x", pady=(0, 10))
        self.setup_pages["nozzle"].canvas.bind(
            "<Configure>", lambda e: nozzle_hint.configure(wraplength=max(80, e.width - 28)), add="+")
        self.nozzle_anchor = ttk.Frame(nozzle, style="Paper.TFrame")
        self.nozzle_anchor.pack(fill="x")
        self._apply_nozzle_visibility()
        environment = self._section("nozzle", "Operating environment")
        self._field(environment, "nozzle", "pamb_bar", "Ambient pressure · Pa (absolute)", 1.01325, "bar(a)")
        self._field(environment, "nozzle", "noz_eff_pct", "Nozzle thrust efficiency · ηn", 90, "%")
        expansion = self._section("nozzle", "Expansion-ratio weighting", "A fixed expansion ratio is calculated for each run using the selected weighting.")
        self.inputs["eps_avg_mode"] = tk.StringVar(value="time")
        for key, title in (("time", "Time weighted"), ("thrust", "Thrust weighted")):
            ttk.Radiobutton(expansion, text=title, value=key, variable=self.inputs["eps_avg_mode"]).pack(anchor="w", pady=4)
        self._next_stage("nozzle", "solver", "Next · Solver")
        solver = self._section("solver", "Numerical solver", "Start with the defaults. Adjust output spacing and pressure convergence as needed.")
        self._field(solver, "solver", "dt_s", "Maximum output interval · Δt", .02, "s", "Integration is adaptive. Additional output samples may be added for accuracy.")
        self._field(solver, "solver", "pc0_guess_bar", "Initial pressure estimate", 20, "bar(a)")
        self._field(solver, "solver", "pc_iters", "Maximum pressure iterations", 80)
        self._field(solver, "solver", "pc_tolerance", "Pressure relative tolerance", "1e-6")
        limits = self._section("solver", "Numerical regression limits", "Numerical clamps, not experimental validity limits. Editable for custom fuels.")
        self._field(limits, "solver", "fuel_reg_clamp_min_mm_s", "Minimum regression rate", preset.fuel_reg_clamp_min_mm_s, "mm/s")
        self._field(limits, "solver", "fuel_reg_clamp_max_mm_s", "Maximum regression rate", preset.fuel_reg_clamp_max_mm_s, "mm/s")
        self._apply_core_visibility()
        self._apply_fuel_preset()

    def _next_stage(self, current, next_stage, text):
        ttk.Button(self.setup_pages[current].inner, text=text + "  →", style="Quiet.TButton", command=lambda: self._select_stage(next_stage)).pack(fill="x", pady=(4, 14))

    def _apply_flow_visibility(self):
        auto = self.inputs["oxidizer_flow_mode"].get() == "auto"
        self.flow_manual.pack_forget()
        self.flow_auto.pack_forget()
        (self.flow_auto if auto else self.flow_manual).pack(fill="x", before=self.flow_anchor)

    def _apply_nozzle_visibility(self):
        auto = self.inputs["nozzle_mode"].get() == "pressure_limit"
        self.nozzle_manual.pack_forget()
        self.nozzle_auto.pack_forget()
        (self.nozzle_auto if auto else self.nozzle_manual).pack(fill="x", before=self.nozzle_anchor)

    @staticmethod
    def _request_signature(cfg):
        """Compare operative inputs, excluding the unresolved auto-flow seed."""
        values = asdict(cfg)
        if cfg.oxidizer_flow_mode == "auto":
            values.pop("mdot_ox_g_s")
        else:
            values.pop("oxidizer_flow_min_g_s")
            values.pop("oxidizer_flow_max_g_s")
        if cfg.nozzle_mode == "pressure_limit":
            values.pop("throat_d_mm")
        else:
            values.pop("chamber_pressure_limit_bar")
        if cfg.oxidizer_key != "n2o":
            values.pop("n2o_reference")
        return values


    def _tree(self, parent, columns, headings, widths, row):
        host = ttk.Frame(parent, style="Paper.TFrame")
        host.grid(row=row, column=0, sticky="nsew")
        host.columnconfigure(0, weight=1)
        host.rowconfigure(0, weight=1)
        tree = ttk.Treeview(host, columns=columns, show="headings", height=6)
        for key, heading, width in zip(columns, headings, widths):
            tree.heading(key, text=heading)
            tree.column(key, width=int(width * self._scale), minwidth=int((width if key == "item" else min(width, 120)) * self._scale), stretch=(key == "item"))
        tree.tag_configure("odd", background="#F7F9FB")
        ybar, xbar = ttk.Scrollbar(host, command=tree.yview), ttk.Scrollbar(host, orient="horizontal", command=tree.xview)
        tree.configure(yscrollcommand=ybar.set, xscrollcommand=xbar.set)
        tree.grid(row=0, column=0, sticky="nsew")
        ybar.grid(row=0, column=1, sticky="ns")
        xbar.grid(row=1, column=0, sticky="ew")
        return tree

    def _mousewheel(self, event):
        widget = self.master.winfo_containing(event.x_root, event.y_root)
        # Native scrollable controls already process their own wheel binding.
        # Do not also scroll the enclosing results page for the same event.
        if isinstance(widget, (ttk.Treeview, tk.Text)):
            return None
        while widget is not None:
            if isinstance(widget, (ScrollableFrame, ScrollableWorkspace, ScrollableNavigation)):
                if widget.inner.winfo_height() > widget.canvas.winfo_height():
                    widget.canvas.yview_scroll(-int(event.delta / 120) * 3, "units")
                return "break"
            widget = getattr(widget, "master", None)

    def _core_changed(self):
        if self._suspend_changes:
            return
        mode = self.core_type_var.get()
        self._mode_core[self._previous_core] = self.inputs["core_d_mm"].get()
        self._previous_core = mode
        self.inputs["core_d_mm"].set(self._mode_core.get(mode, "20"))
        self._apply_core_visibility()
        self._input_changed("core_type")

    def _apply_core_visibility(self):
        mode = self.core_type_var.get()
        self.core_d_label.configure(text="Initial diameter per port · Dp" if mode == "multiport" else "Initial port diameter · Dp")
        for key in ("port_count", "port_ring_radius_mm", "fin_d_mm", "fin_width_mm", "fin_count"):
            frame = self._field_frames[key]
            show = (key.startswith("port_") and mode == "multiport") or (key.startswith("fin_") and mode == "finocyl")
            if show:
                frame.pack(fill="x", pady=(0, 10))
            else:
                frame.pack_forget()

    def _apply_fuel_preset(self):
        """Also usable by the lightweight fuel-regression compatibility probe."""
        mode = self.fuel_type_var.get()
        if hasattr(self, "fuel_display"):
            self.fuel_display.set(self.fuel_names[mode])
        preset = sim.FUEL_PRESETS.get(mode)
        if preset is not None:
            for key in FUEL_FIELDS:
                self.inputs[key].set(str(preset.formula if key == "fuel_formula" else getattr(preset, key)))
        for key in FUEL_FIELDS:
            entry = self.input_entries.get(key)
            if entry is not None:
                entry.configure(state="normal" if mode == "custom" else "disabled")
        if "fuel_note" in self.__dict__:
            if preset:
                confidence = "Unvalidated correlation" if mode == "pla" else "Condition-specific literature correlation"
                self.fuel_note.configure(text=f"{preset.display_name} · {confidence}\nCheck the actual grain density and material match.")
            else:
                self.fuel_note.configure(text="Custom material · previous values copied.\nUse measured properties and a matching correlation.")
            self._sync_density()
        if "model_text" in self.__dict__:
            self._refresh_model_notes()
        if "_suspend_changes" in self.__dict__ and not self._suspend_changes:
            self._input_changed("fuel_key")

    def _sync_density(self):
        try:
            density = float(self.inputs["fuel_rho_kg_m3"].get())
            if not math.isfinite(density):
                raise ValueError
            self.inputs["fuel_rho_g_cc"].set(str(density / 1000))
            self.density_note.configure(text=f"CEA density {density / 1000:.5g} g/cm³ · linked conversion")
        except ValueError:
            self.density_note.configure(text="Enter a finite density in kg/m³.")

    def _apply_oxidizer_visibility(self):
        if not hasattr(self, "oxidizer_note"):
            return
        key = self.inputs["oxidizer_key"].get()
        reference = self.inputs["n2o_reference"].get()
        self.n2o_reference_display.set(self.n2o_reference_names.get(reference, reference))
        if key == "n2o":
            self.n2o_reference_frame.pack(fill="x", pady=(0, 10), before=self.oxidizer_note)
        else:
            self.n2o_reference_frame.pack_forget()
        cfg = SimpleNamespace(oxidizer_key=key, n2o_reference=reference, fuel_key=self.fuel_type_var.get())
        try:
            oxidizer = get_oxidizer_reference(cfg)
            state = "liquid" if "liquid" in oxidizer.state else "gas"
            note = f"CEA {state} reference · {oxidizer.temperature_K:g} K.\nReactant enthalpy: {oxidizer.h_cal_per_mol:g} cal/mol."
            if key == "n2o":
                note += "\nThis reference does not model a pressurized liquid tank or two-phase feed."
            self.oxidizer_note.configure(text=note)
            warning = ("Custom regression: confirm its applicability to this oxidizer and feed conditions."
                       if cfg.fuel_key == "custom" else "GOX-based regression coefficients are retained. Calibration for this oxidizer is required.")
            if regression_applicability_warning(cfg):
                self.oxidizer_warning.configure(text=warning)
                self.oxidizer_warning.pack(fill="x", pady=(0, 8), before=self.oxidizer_evidence_btn)
            else:
                self.oxidizer_warning.configure(text="")
                self.oxidizer_warning.pack_forget()
        except (KeyError, ValueError):
            self.oxidizer_note.configure(text="Choose a supported oxidizer and reference state.")
            self.oxidizer_warning.configure(text="")

    def _input_changed(self, key):
        if self._suspend_changes:
            return
        if key in {"oxidizer_key", "n2o_reference", "fuel_key"}:
            self._apply_oxidizer_visibility()
        if key == "oxidizer_flow_mode":
            self._apply_flow_visibility()
            self._set_busy(self._busy)
        if key == "nozzle_mode":
            self._apply_nozzle_visibility()
            self._set_busy(self._busy)
        if key in self.input_entries:
            self.input_entries[key].configure(style="TEntry")
        if key == "fuel_rho_kg_m3":
            self._sync_density()
        if self.df is not None:
            self._refresh_result_status()
        if key in {"core_type", "core_d_mm", "port_count", "port_ring_radius_mm", "fin_d_mm", "fin_width_mm", "fin_count", "fuel_od_mm", "fuel_L_mm"}:
            self._schedule_geometry_preview()
        if key.startswith("fuel_") and self.df is None:
            self._refresh_model_notes()
        elif key.startswith("fuel_") and self.model_view.get() == "input":
            self._refresh_model_notes()
        if key in {"fuel_key", "fuel_rho_kg_m3", "mdot_ox_g_s", "oxidizer_flow_mode"}:
            self._schedule_geometry_preview()
        if key.startswith("oxidizer_flow") and self.model_view.get() == "input":
            self._refresh_model_notes()
        if key in {"nozzle_mode", "chamber_pressure_limit_bar", "throat_d_mm", "pamb_bar"} and self.model_view.get() == "input":
            self._refresh_model_notes()
        self._schedule_validation()

    def _refresh_result_status(self):
        if self.df is None:
            return
        try:
            stale = self._request_signature(self._make_config()) != self._request_signature(self.result_config)
        except ValueError:
            stale = True
        partial = self.df.attrs.get("termination_reason") == "combustion_model_limit"
        label = ("Partial result · Inputs changed · Rerun needed" if partial else "Inputs changed · Rerun needed") if stale else ("Partial result · model limit" if partial else "Complete")
        self.result_status.set(f"Run {self.active_run_id:02d}  ·  {label}  ·  {self.result_metadata['created_at_local'][11:]}")
        self.status_badge.configure(style="Status.TLabel" if stale else "Success.TLabel" if not partial else "Status.TLabel")
        self.snapshot_label.configure(text=("Inputs have changed. Results and exports show the selected run.\n" if stale else "") + self._snapshot_description())

    def _snapshot_description(self):
        cfg = self.result_config
        if cfg is None:
            return "Run an analysis when your design is ready."
        reason = self.df.attrs.get('termination_reason', 'duration_reached')
        nozzle = f"Dt {cfg.throat_d_mm:.4g} mm"
        if cfg.nozzle_mode == "pressure_limit":
            nozzle += f" · Pc limit {cfg.chamber_pressure_limit_bar:g} bar(a)"
        oxidizer = self._oxidizer_label(cfg)
        return (f"{cfg.fuel_key.upper()} / {oxidizer}  ·  {SHAPES[cfg.core_type]}  ·  Ø{cfg.fuel_od_mm:g} × {cfg.fuel_L_mm:g} mm  ·  "
                f"{cfg.mdot_ox_g_s:.4g} g/s ({'Auto O/F' if cfg.oxidizer_flow_mode == 'auto' else 'manual'})\n"
                f"{nozzle}  ·  Simulated {self.metrics.get('t_end_s', 0):.3g} / {cfg.burn_time_s:g} s  ·  {END_REASONS.get(reason, reason)}")

    @staticmethod
    def _oxidizer_label(cfg):
        if cfg.oxidizer_key == "n2o":
            return "N2O liquid (NBP)" if cfg.n2o_reference == "liquid_nbp" else "N2O gas"
        return cfg.oxidizer_key.upper()

    def _get_float(self, key, optional=False):
        raw = self.inputs[key].get().strip()
        if optional and raw.lower() in {"", "none"}:
            return None
        try:
            value = float(raw)
            if not math.isfinite(value):
                raise ValueError
            return value
        except (ValueError, OverflowError):
            raise InputError(key, f"{self._field_labels.get(key, key)}: Enter a finite number.") from None

    def _get_int(self, key):
        value = self._get_float(key)
        if not value.is_integer():
            raise InputError(key, f"{self._field_labels.get(key, key)}: Enter an integer.")
        return int(value)

    def _make_config(self):
        mode = self.core_type_var.get()
        numeric = ("fuel_od_mm", "fuel_L_mm", "core_d_mm", "burn_time_s", "dt_s", "pamb_bar",
                   "fuel_rho_kg_m3", "fuel_reg_a_mm_s", "fuel_reg_n", "fuel_h_cal_per_mol", "pc0_guess_bar", "pc_tolerance")
        values = {key: self._get_float(key) for key in numeric}
        values["oxidizer_key"] = self.inputs["oxidizer_key"].get()
        values["n2o_reference"] = self.inputs["n2o_reference"].get()
        auto = self.inputs["oxidizer_flow_mode"].get() == "auto"
        values["oxidizer_flow_mode"] = self.inputs["oxidizer_flow_mode"].get()
        # Auto mode does not require a valid value in the hidden manual entry.
        # A fixed seed makes the search independent of a previous manual edit.
        values["mdot_ox_g_s"] = 100.0 if auto else self._get_float("mdot_ox_g_s")
        if auto:
            for key in ("oxidizer_flow_min_g_s", "oxidizer_flow_max_g_s"):
                values[key] = self._get_float(key)
        values["nozzle_mode"] = self.inputs["nozzle_mode"].get()
        auto_nozzle = values["nozzle_mode"] == "pressure_limit"
        values["throat_d_mm"] = 12.0 if auto_nozzle else self._get_float("throat_d_mm")
        if auto_nozzle:
            values["chamber_pressure_limit_bar"] = self._get_float("chamber_pressure_limit_bar")
        values.update(core_type=mode, fuel_key=self.fuel_type_var.get(), fuel_formula=self.inputs["fuel_formula"].get().strip(),
                      nozzle_efficiency=self._get_float("noz_eff_pct") / 100, pc_iters=self._get_int("pc_iters"),
                      fuel_rho_g_cc=values["fuel_rho_kg_m3"] / 1000, eps_avg_mode=self.inputs["eps_avg_mode"].get())
        for key in ("fuel_reg_clamp_min_mm_s", "fuel_reg_clamp_max_mm_s"):
            values[key] = self._get_float(key, optional=True)
        if mode == "multiport":
            values.update(port_count=self._get_int("port_count"), port_ring_radius_mm=self._get_float("port_ring_radius_mm", optional=True))
        elif mode == "finocyl":
            values.update(fin_d_mm=self._get_float("fin_d_mm"), fin_width_mm=self._get_float("fin_width_mm"), fin_count=self._get_int("fin_count"))
        return sim.SimConfig(**values)

    def _show_input_error(self, error):
        self._validation_error = error
        self._focus_validation_error()
        self.prog_lbl.configure(text="Check your input. The relevant field is selected.")
        messagebox.showerror("Check input", str(error), parent=self.master)

    def _focus_validation_error(self):
        error = getattr(self, "_validation_error", None)
        if error is None:
            return
        key = getattr(error, "key", None)
        if key is None:
            matches = [name for name in self.input_entries if name in str(error)]
            key = min(matches, key=lambda name: str(error).index(name)) if matches else None
        if key is None:
            message = str(error).lower()
            aliases = (("nozzle_efficiency", "noz_eff_pct"), ("multiport circles cannot", "core_d_mm"),
                       ("port ring radius", "port_ring_radius_mm"), ("multiport circles", "port_ring_radius_mm"),
                       ("port count", "port_count"), ("fin count", "fin_count"), ("fin width", "fin_width_mm"),
                       ("fin overall diameter", "fin_d_mm"), ("core/port diameter", "core_d_mm"),
                       ("fuel od", "fuel_od_mm"), ("geometry dimensions", "fuel_od_mm"),
                       ("derived throat", "throat_d_mm"), ("derived grain", "fuel_od_mm"))
            key = next((field for phrase, field in aliases if message.startswith(phrase)), None)
        if key in self.input_entries:
            page = self.setup_pages[self._field_pages[key]]
            self._select_stage(self._field_pages[key])
            entry = self.input_entries[key]
            entry.configure(style="Error.TEntry")
            page.scroll_to(entry)
            entry.focus_set()
            entry.selection_range(0, "end")

    def _schedule_validation(self):
        if self._validation_after is not None:
            self.master.after_cancel(self._validation_after)
        self._validation_after = self.master.after(280, self._validate_live)

    def _validate_live(self):
        self._validation_after = None
        try:
            cfg = self._make_config()
            sim.validate_config(cfg)
            self._validation_error = None
            self.readiness.set("●  Inputs valid · Ready to run")
            self.readiness_label.configure(style="Success.TLabel")
            flow = (f"Auto O/F · {cfg.oxidizer_flow_min_g_s:g}–{cfg.oxidizer_flow_max_g_s:g} g/s"
                    if cfg.oxidizer_flow_mode == "auto" else f"ṁox {cfg.mdot_ox_g_s:g} g/s")
            nozzle = (f"Auto throat · Pc ≤ {cfg.chamber_pressure_limit_bar:g} bar(a)"
                      if cfg.nozzle_mode == "pressure_limit" else f"Dt {cfg.throat_d_mm:g} mm")
            self.design_recipe.set(f"Current inputs  ·  {cfg.fuel_key.upper()} / {self._oxidizer_label(cfg)}  ·  {flow}  ·  {nozzle}  ·  {cfg.burn_time_s:g} s")
        except (ValueError, OverflowError) as error:
            self._validation_error = error
            self.readiness.set("●  Check inputs · " + str(error)[:100])
            self.readiness_label.configure(style="Error.TLabel")
            self.design_recipe.set("Some inputs are invalid. Click the message below to locate the field.")

    def _schedule_geometry_preview(self):
        if self._preview_after is not None:
            self.master.after_cancel(self._preview_after)
        self._preview_after = self.master.after(180, self._update_geometry_preview)

    def _update_geometry_preview(self):
        self._preview_after = None
        ax = self.geom_ax
        ax.clear()
        try:
            mode = self.core_type_var.get()
            values = {key: self._get_float(key) for key in ("fuel_od_mm", "fuel_L_mm", "core_d_mm")}
            values.update(core_type=mode, mdot_ox_g_s=100, throat_d_mm=12)
            if mode == "multiport":
                values.update(port_count=self._get_int("port_count"), port_ring_radius_mm=self._get_float("port_ring_radius_mm", optional=True))
            elif mode == "finocyl":
                values.update(fin_d_mm=self._get_float("fin_d_mm"), fin_width_mm=self._get_float("fin_width_mm"), fin_count=self._get_int("fin_count"))
            cfg = sim.SimConfig(**values)
            preview = geometry_preview(cfg, resolution=320)
            ax.imshow(preview["image"], origin="lower", extent=preview["extent"], cmap=ListedColormap(["#439AAB", PAPER]), vmin=0, vmax=1, interpolation="bilinear")
            radius = cfg.fuel_od_mm / 2
            theta = np.linspace(0, math.tau, 300)
            ax.plot(radius * np.cos(theta), radius * np.sin(theta), color=INK, linewidth=1.2)
            ax.axhline(0, color=BORDER, linewidth=.6, linestyle="--", zorder=0)
            ax.axvline(0, color=BORDER, linewidth=.6, linestyle="--", zorder=0)
            if mode == "multiport":
                rr = preview["ring_radius_mm"]
                ax.plot(rr*np.cos(theta), rr*np.sin(theta), color="#226979", linewidth=.7, linestyle="--")
                centers = np.asarray(preview["centers"] if "centers" in preview else preview["port_centers_mm"])
                ax.scatter(centers[:, 0], centers[:, 1], color=MUTED, marker="+", s=24, linewidths=.8)
            ax.annotate("", xy=(-radius, -radius*1.16), xytext=(radius, -radius*1.16), arrowprops=dict(arrowstyle="|-|", color=MUTED, lw=.8))
            ax.text(0, -radius*1.28, f"Do = {cfg.fuel_od_mm:g} mm", ha="center", va="center", fontsize=9, color=MUTED)
            ax.set_xlim(-radius*1.23, radius*1.23)
            ax.set_ylim(-radius*1.42, radius*1.15)
            ax.set_aspect("equal")
            ax.set_xlabel("x [mm]", color=MUTED)
            ax.set_ylabel("y [mm]", color=MUTED)
            ax.tick_params(colors=MUTED, labelsize=9)
            for spine in ax.spines.values():
                spine.set_visible(False)
            pieces = [f"{SHAPES[mode]}  ·  Grain length L {cfg.fuel_L_mm:g} mm  ·  Initial burning perimeter {preview['perimeter_mm']:,.1f} mm",
                      "Teal = fuel / white = port · Preview and solver use the same geometry."]
            if mode == "multiport":
                pieces.insert(1, f"Port ring radius {preview['ring_radius_mm']:.3f} mm")
            self.geometry_note.set("\n".join(pieces))
            self.design_values["area"].set(f"{preview['area_mm2']:,.1f} mm²")
            try:
                rho = self._get_float("fuel_rho_kg_m3")
                if rho <= 0:
                    raise ValueError
                mass = (math.pi*radius**2-preview['area_mm2'])*cfg.fuel_L_mm*rho*1e-6
                self.design_values["mass"].set(f"{mass:,.1f} g")
                if self.inputs["oxidizer_flow_mode"].get() == "auto":
                    self.design_values["flux"].set("Auto · after run")
                else:
                    flow = self._get_float("mdot_ox_g_s")
                    self.design_values["flux"].set(f"{flow*1000/preview['area_mm2']:,.1f} kg/m²/s" if flow > 0 else "—")
            except ValueError:
                self.design_values["mass"].set("—")
                self.design_values["flux"].set("—")
        except Exception as error:
            ax.set_axis_off()
            ax.text(.5, .5, "Check geometry inputs", ha="center", va="center", transform=ax.transAxes, color=MUTED, fontsize=14)
            self.geometry_note.set(str(error))
            for value in self.design_values.values():
                value.set("—")
        self.geom_canvas.draw_idle()

    def on_run(self):
        if self._busy:
            return
        try:
            cfg = self._make_config()
            sim.validate_config(cfg)
        except Exception as error:
            self._show_input_error(error)
            return
        self._cancel_event.clear()
        self._set_busy(True)
        self.prog.configure(value=0, maximum=100)
        self.prog_lbl.configure(text="Starting analysis…")
        self.result_status.set("Running · using the submitted input snapshot")
        self._started = time.monotonic()
        def worker():
            last_progress = 0.0
            def progress(index, total, phase):
                nonlocal last_progress
                now = time.monotonic()
                if now - last_progress > .08 or index >= total:
                    self._events.put(("progress", index, total, phase))
                    last_progress = now
            try:
                resolved_cfg = cfg
                def simulation_progress(index, total, phase):
                    progress(round(95 * index / max(total, 1)), 100, phase)
                if cfg.oxidizer_flow_mode == "auto":
                    resolved_cfg, df, eps_start, eps_avg, _ = optimize_oxidizer_flow(
                        cfg, cfg.oxidizer_flow_min_g_s, cfg.oxidizer_flow_max_g_s,
                        progress=simulation_progress, cancelled=self._cancel_event.is_set)
                elif cfg.nozzle_mode == "pressure_limit":
                    resolved_cfg, df, eps_start, eps_avg, _ = run_with_nozzle_sizing(
                        cfg, progress=simulation_progress, cancelled=self._cancel_event.is_set)
                else:
                    df, eps_start, eps_avg = sim.run_two_pass(cfg, progress=simulation_progress, cancelled=self._cancel_event.is_set)
                df.attrs["requested_configuration"] = asdict(cfg)
                if self._cancel_event.is_set():
                    raise sim.SimulationCancelled("Simulation cancelled.")
                self._events.put(("progress", 98, 100, "Evaluating reference mixture ratio"))
                optimum = None
                try:
                    t = df["t_s"].to_numpy()
                    mean_pc = float(np.trapezoid(df["Pc_bar"], t) / (t[-1] - t[0]))
                    optimum = sim.find_cea_opt_of_for_pc(resolved_cfg, pc_bar=mean_pc, eps=eps_avg, cancelled=self._cancel_event.is_set)
                except sim.SimulationCancelled:
                    raise
                except Exception as error:
                    df.attrs.setdefault("warnings", []).append(f"Reference optimum O/F unavailable: {error}")
                if self._cancel_event.is_set():
                    raise sim.SimulationCancelled("Simulation cancelled.")
                metrics = sim.summarize_metrics(df, resolved_cfg, eps_avg)
                self._events.put(("done", df, resolved_cfg, eps_start, eps_avg, metrics, optimum))
            except sim.SimulationCancelled:
                self._events.put(("cancelled",))
            except Exception as error:
                self._events.put(("error", str(error)))
        try:
            threading.Thread(target=worker, name="HyForge-simulation", daemon=True).start()
        except Exception as error:
            self._set_busy(False)
            self.prog_lbl.configure(text="Could not start simulation")
            messagebox.showerror("Analysis error", str(error), parent=self.master)

    def _set_busy(self, busy):
        self._busy = busy
        action = ("Optimize & run  →" if self.inputs["oxidizer_flow_mode"].get() == "auto" else
                  "Size nozzle & run  →" if self.inputs["nozzle_mode"].get() == "pressure_limit" else "Run analysis  →")
        self.run_btn.configure(state="disabled" if busy else "normal", text="Running…" if busy else action)
        self.cancel_btn.configure(state="normal" if busy else "disabled")
        self.load_btn.configure(state="disabled" if busy else "normal")
        self.export_csv_btn.configure(state="normal" if self.df is not None and not busy else "disabled")
        self.export_png_btn.configure(state="normal" if self.df is not None and not busy else "disabled")
        self.history_picker.configure(state="readonly" if self.df is not None and not busy else "disabled")
        self.restore_btn.configure(state="normal" if self.df is not None and not busy else "disabled")
        self._set_analysis_chrome(self._selected_workspace() != "design")

    def on_cancel(self):
        if self._busy:
            self._cancel_event.set()
            self.cancel_btn.configure(state="disabled")
            self.prog_lbl.configure(text="Cancelling at the next calculation step…")

    def _poll_events(self):
        if self._closed:
            return
        try:
            while True:
                event = self._events.get_nowait()
                kind = event[0]
                if kind == "progress":
                    _, value, total, label = event
                    self.prog.configure(maximum=max(1, total), value=min(value, total))
                    if not self._cancel_event.is_set():
                        phase = {"Preparing geometry": "Preparing geometry", "Integrating regression": "Integrating regression", "Evaluating reference mixture ratio": "Evaluating reference O/F"}.get(label, label)
                        self.prog_lbl.configure(text=f"{phase} · {time.monotonic() - self._started:.1f} s elapsed")
                elif kind == "done":
                    try:
                        self._accept_result(*event[1:])
                        self.prog.configure(maximum=100, value=100)
                        label = "Partial result · model limit" if self.df.attrs.get("termination_reason") == "combustion_model_limit" else "Complete"
                        self.prog_lbl.configure(text=f"{label} · {time.monotonic() - self._started:.1f} s · {len(self.df):,} samples")
                    except Exception as error:
                        self.prog_lbl.configure(text="Result display error")
                        messagebox.showerror("Result display error", str(error), parent=self.master)
                    finally:
                        self._set_busy(False)
                elif kind in {"error", "cancelled"}:
                    self._set_busy(False)
                    self.prog.configure(value=0)
                    self.prog_lbl.configure(text="Cancelled · previous result retained" if kind == "cancelled" else f"Calculation failed · {event[1]}")
                    if self.df is None:
                        self.result_status.set("Analysis cancelled" if kind == "cancelled" else "Analysis failed · check inputs and model conditions")
                    else:
                        self._refresh_result_status()
                    if kind == "error":
                        messagebox.showerror("Analysis error", event[1], parent=self.master)
        except queue.Empty:
            pass
        self._poll_after = self.master.after(60, self._poll_events)

    def _accept_result(self, df, cfg, eps_start, eps_avg, metrics, optimum, history_record=None):
        record = history_record or self.history.append(cfg, df, metrics, eps_avg, optimum)
        self.active_run_id = record.id
        self.df, self.result_config = df, copy.deepcopy(cfg)
        self.eps_avg, self.metrics, self._opt_of = float(eps_avg), metrics, optimum
        self.figures.clear()
        self.canvases.clear()
        now = record.created_at
        preset = sim.FUEL_PRESETS.get(cfg.fuel_key)
        geometry = build_geometry(cfg)
        self.result_metadata = {
            "schema": "hyforge.result", "schema_version": 1, "app_version": __version__,
            "run_id": record.id,
            "created_at_utc": now.isoformat(), "created_at_local": now.astimezone().strftime("%Y-%m-%d %H:%M:%S"),
            "configuration": asdict(cfg), "oxidizer": asdict(get_oxidizer_reference(cfg)),
            "requested_configuration": copy.deepcopy(df.attrs.get("requested_configuration", asdict(cfg))),
            "oxidizer_optimization": copy.deepcopy(df.attrs.get("oxidizer_optimization")),
            "nozzle_sizing": copy.deepcopy(df.attrs.get("nozzle_sizing")),
            "fuel_provenance": asdict(preset) if preset else {"source": "User supplied custom material"},
            "eps_start": eps_start, "eps_avg": eps_avg, "reference_optimum_OF": optimum,
            "metrics": copy.deepcopy(metrics), "warnings": list(df.attrs.get("warnings", [])),
            "termination_reason": df.attrs.get("termination_reason", "requested duration reached"),
            "columns": list(df.columns), "data_attributes": copy.deepcopy(df.attrs),
            "geometry": {"port_centers_mm": np.asarray(geometry.port_centers_mm).tolist(),
                         "ring_radius_mm": geometry.ring_radius_mm, "web_limit_mm": geometry.web_limit_mm},
        }
        if not hasattr(self, "_history_metadata"):
            self._history_metadata = {}
        if history_record is not None and record.id in self._history_metadata:
            self.result_metadata = copy.deepcopy(self._history_metadata[record.id])
        else:
            self._history_metadata[record.id] = copy.deepcopy(self.result_metadata)
        self._history_metadata = {item.id: self._history_metadata[item.id] for item in self.history.records if item.id in self._history_metadata}
        self._update_history_picker()
        self._update_summary(df, cfg, eps_avg)
        self._refresh_result_status()
        self._refresh_model_notes()
        self.data_page = 0
        self._render_data()
        self._clear_chart_host()
        self._render_dashboard()
        self._render_comparison(draw_plot=False)
        self._set_busy(self._busy)
        self.tabs.select(self.tab_summary)

    def _update_history_picker(self):
        records = list(reversed(self.history.records))
        self._history_ids = [record.id for record in records]
        labels = [f"Run {record.id:02d} · {record.created_at.astimezone():%H:%M:%S} · {record.config.fuel_key.upper()} / {self._oxidizer_label(record.config)}" + (" · partial" if record.is_partial else "") for record in records]
        self.history_picker.configure(values=labels)
        if self.active_run_id in self._history_ids:
            self.history_picker.current(self._history_ids.index(self.active_run_id))

    def _select_history(self, _event=None):
        index = self.history_picker.current()
        if not self._busy and 0 <= index < len(self._history_ids):
            self._load_history_record(self._history_ids[index])

    def _load_history_record(self, run_id):
        if self._busy:
            return
        record = self.history.get(run_id)
        if record is None:
            return
        metadata = self._history_metadata[run_id]
        self._accept_result(record.dataframe, record.config, metadata['eps_start'], record.eps_avg, record.metrics, record.optimum, history_record=record)
        self.prog_lbl.configure(text=f"Run {run_id:02d} displayed · editor inputs retained")

    def _restore_result_inputs(self):
        if self._busy:
            return
        selected = self.compare_tree.selection()
        record = self.history.get(int(selected[0]) if selected else self.active_run_id)
        if record is not None:
            self._apply_config(record.config)
            self.project_name.set(f"Run {record.id:02d} imported design")
            self.prog_lbl.configure(text=f"Run {record.id:02d} settings restored to inputs")

    def _apply_config(self, cfg):
        self._suspend_changes = True
        try:
            self.core_type_var.set(cfg.core_type)
            self._previous_core = cfg.core_type
            self.fuel_type_var.set(cfg.fuel_key)
            for name, value in asdict(cfg).items():
                if name in self.inputs:
                    self.inputs[name].set("" if value is None else str(value))
            self.inputs["noz_eff_pct"].set(str(cfg.nozzle_efficiency * 100))
            self._mode_core[cfg.core_type] = str(cfg.core_d_mm)
            self._apply_core_visibility()
            self._apply_flow_visibility()
            self._apply_nozzle_visibility()
            self._apply_oxidizer_visibility()
            self._sync_density()
        finally:
            self._suspend_changes = False
        self._set_busy(self._busy)
        self._refresh_result_status()
        self._refresh_model_notes()
        self._schedule_geometry_preview()
        self._schedule_validation()
        self._select_stage("geometry")

    def _update_summary(self, df, cfg, eps_avg):
        self._update_operating_point(df, cfg, eps_avg)
        m = dict(self.metrics or sim.summarize_metrics(df, cfg, eps_avg))
        m["mdot_ox_g_s"] = cfg.mdot_ox_g_s
        m["throat_d_mm"] = cfg.throat_d_mm
        m["nozzle_exit_d_mm"] = cfg.throat_d_mm * math.sqrt(eps_avg)
        sizing = df.attrs.get("nozzle_sizing") or {}
        verified_peak = sizing.get("verified_peak_pressure_bar", m["Pc_peak_bar"])
        if cfg.nozzle_mode == "pressure_limit":
            m["pressure_limit_bar"] = cfg.chamber_pressure_limit_bar
            m["verified_peak_bar"] = verified_peak
        self.k_thrust.set(f"{m['F_mean_N']:,.1f} N")
        self.k_pc.set(f"{verified_peak:,.2f} bar")
        self.k_isp.set(f"{m.get('effective_isp_s', m['Isp_mean_s']):,.1f} s")
        self.k_impulse.set(f"{m.get('total_impulse_Ns', 0):,.1f} N·s")
        remaining = (m['fuel_mass_initial_kg']-m['fuel_mass_used_kg'])*1000
        self.quick_metrics.set(f"O/F {m['OF_min']:.2f}–{m['OF_max']:.2f}  ·  Fuel used {m['fuel_mass_used_kg']*1000:.1f} g / remaining {remaining:.1f} g  ·  ε {eps_avg:.3f}")
        specs = (
            ("mdot_ox_g_s", "Oxidizer flow · Auto O/F" if cfg.oxidizer_flow_mode == "auto" else "Oxidizer flow · manual", "g/s", 4),
            ("throat_d_mm", "Throat diameter · auto Pc limit" if cfg.nozzle_mode == "pressure_limit" else "Throat diameter · manual", "mm", 4),
            ("nozzle_exit_d_mm", "Nozzle exit diameter · fixed expansion", "mm", 4),
            ("pressure_limit_bar", "Requested chamber pressure limit", "bar(a)", 3),
            ("verified_peak_bar", "Verified peak · sampled and refined", "bar(a)", 4),
            ("t_end_s", "Simulated duration", "s", 4), ("F_mean_N", "Mean thrust", "N", 2),
            ("F_peak_N", "Peak thrust", "N", 2), ("total_impulse_Ns", "Total impulse", "N·s", 2),
            ("Pc_mean_bar", "Mean chamber pressure (absolute)", "bar", 3), ("Pc_peak_bar", "Sampled peak chamber pressure (absolute)", "bar", 3),
            ("Isp_mean_s", "Time-averaged specific impulse", "s", 2), ("effective_isp_s", "Effective specific impulse", "s", 2),
            ("OF_mean", "Mean O/F", "", 3), ("OF_min", "Minimum O/F", "", 3),
            ("OF_max", "Maximum O/F", "", 3), ("eps_avg", "Fixed nozzle expansion ratio Ae/At", "", 3),
            ("cstar_mean_m_s", "Mean characteristic velocity c*", "m/s", 1),
            ("mdot_f_mean_g_s", "Mean fuel mass flow", "g/s", 3), ("mdot_total_mean_g_s", "Mean total mass flow", "g/s", 3),
            ("fuel_mass_initial_kg", "Initial fuel mass", "kg", 5), ("fuel_mass_used_kg", "Fuel consumed", "kg", 5),
            ("oxidizer_mass_kg", "Oxidizer consumed", "kg", 5), ("propellant_mass_kg", "Total propellant consumed", "kg", 5),
            ("rdot_min_mm_s", "Minimum regression rate", "mm/s", 4), ("rdot_max_mm_s", "Maximum regression rate", "mm/s", 4),
            ("web_burn_end_mm", "Final regression distance", "mm", 4), ("web_rem_end_mm", "Final remaining web", "mm", 4),
            ("port_d_end_mm", "Final equivalent port diameter (total area)" if cfg.core_type != "single" else "Final port diameter", "mm", 3),
            ("port_area_end_mm2", "Final total port area", "mm²", 2))
        self.summary_tree.delete(*self.summary_tree.get_children())
        for index, (key, label, unit, precision) in enumerate(specs):
            if key in m:
                self.summary_tree.insert("", "end", values=(label, f"{m[key]:,.{precision}f}", unit), tags=("odd",) if index % 2 else ())
        # Preserve whole metric labels; small windows scroll horizontally instead of truncating.
        body_font = tkfont.Font(root=self.master, font=ttk.Style(self.master).lookup("Treeview", "font"))
        label_width = max(body_font.measure(label) for _, label, _, _ in specs) + 26
        self.summary_tree.column("item", width=label_width, minwidth=label_width)
        warnings = df.attrs.get("warnings", [])
        if warnings:
            if df.attrs.get("termination_reason") == "combustion_model_limit":
                note = f"Partial result: model limit reached at {m['t_end_s']:.3g} s."
            elif cfg.oxidizer_key != "gox":
                note = f"{cfg.oxidizer_key.upper()} regression applicability requires review. See the captured oxidizer reference and model notes."
            elif any("outside the preset reference range" in warning for warning in warnings):
                names = [name for name in ("Gox", "O/F") if any(warning.startswith(name + " range") for warning in warnings)]
                note = f"{' · '.join(names)} exceeds the reference range; regression correlation extrapolated."
            elif any("clamp" in warning for warning in warnings):
                note = "Regression clamp reached. Check limits and model conditions."
            elif df.attrs.get("oxidizer_optimization", {}).get("boundary"):
                note = "Auto O/F selected a search boundary. Review the flow bounds."
            elif df.attrs.get("oxidizer_optimization", {}).get("budget_limited"):
                note = "Auto O/F reached a refinement limit. Review the optimization report."
            elif cfg.fuel_key == "pla":
                note = "PLA regression is unvalidated. Measured data is required."
            else:
                note = "Review material surrogate assumptions and model conditions."
            self.warning_label.configure(text=f"{note}  ·  View {len(warnings)} notes ↗")
            self.warning_label.grid()
        else:
            self.warning_label.grid_remove()

    def _tab_changed(self, _event=None):
        self._sync_navigation()
        if self.tabs.select() == str(self.tab_charts):
            self._render_selected_chart()
        elif self.tabs.select() == str(self.tab_compare) and getattr(self, "_comparison_dirty", False):
            self._render_comparison()

    def _clear_chart_host(self):
        self._dispose_canvas(self._plot_canvas)
        for widget in self.chart_host.winfo_children():
            widget.destroy()
        self._plot_canvas = self._plot_toolbar = None

    def _figure(self, key):
        if key in self.figures:
            return self.figures[key]
        df, cfg = self.df, self.result_config
        fig = Figure(figsize=(7.5, 4.6), dpi=100, facecolor=PAPER, layout="constrained")
        ax = fig.add_subplot(111)
        t = df["t_s"].to_numpy()
        single = {"thrust": ("F_N", "Thrust [N]"), "pc": ("Pc_bar", "Pressure [bar absolute]"),
                  "isp": ("Isp_s", "Specific impulse [s]"), "of": ("MR_OF", "Oxidizer / fuel mass ratio"), "port_area": ("port_area_mm2", "Area [mm²]")}
        if key in single:
            column, ylabel = single[key]
            ax.plot(t, df[column], color=RUN_COLORS[((self.active_run_id or 1)-1) % len(RUN_COLORS)], linewidth=2)
            ax.set_ylabel(ylabel)
            if key == "of" and self._opt_of is not None:
                ax.axhline(self._opt_of, color="#CA8540", linestyle="--", linewidth=1.4, label=f"CEA reference optimum O/F = {self._opt_of:.3f}")
                ax.legend(loc="best", frameon=False, fontsize=9)
            elif key == "pc" and cfg.nozzle_mode == "pressure_limit":
                ax.axhline(cfg.chamber_pressure_limit_bar, color="#CA8540", linestyle="--", linewidth=1.4,
                           label=f"Pc limit = {cfg.chamber_pressure_limit_bar:g} bar(a)")
                ax.legend(loc="best", frameon=False, fontsize=9)
        elif key == "web_port":
            ax.plot(t, df["web_remain_mm"], color=ACCENT, linewidth=2, label="Remaining web")
            ax.plot(t, df["port_d_each_mm"], color="#CA8540", linewidth=2,
                    label="Equivalent port diameter" if cfg.core_type != "single" else "Port diameter")
            ax.set_ylabel("Length [mm]")
            ax.legend(loc="best", frameon=False)
        elif key == "result":
            masses = sim.mass_profiles(df, cfg)
            ax.plot(t, np.asarray(masses["fuel_used_kg"]) * 1000, color=ACCENT, linewidth=2, label="Fuel consumed")
            ax.axhline(masses["fuel_initial_kg"] * 1000, color="#697A90", linestyle="--", label="Initial fuel mass")
            ax.plot(t, np.asarray(masses["ox_used_kg"]) * 1000, color="#CA8540", linewidth=2, label="Oxidizer consumed")
            ax.set_ylabel("Mass [g]")
            ax.legend(loc="best", frameon=False)
        ax.set_title(CHARTS[key], loc="left", fontsize=14, fontweight="bold", color=INK, pad=16)
        ax.set_xlabel("Time [s]")
        ax.grid(True, color="#E5EDF2", linewidth=.8)
        ax.set_axisbelow(True)
        ax.spines[["top", "right"]].set_visible(False)
        ax.spines[["left", "bottom"]].set_color(BORDER)
        ax.tick_params(colors=MUTED)
        ax.set_ylim(bottom=0)
        ax.margins(x=.025, y=.15)
        self.figures[key] = fig
        return fig

    def _render_selected_chart(self):
        if self.df is None or self.tabs.select() != str(self.tab_charts):
            return
        key = next((key for key, value in CHARTS.items() if value == self.chart_choice.get()), "thrust")
        self._clear_chart_host()
        canvas = FigureCanvasTkAgg(self._figure(key), master=self.chart_host)
        widget = canvas.get_tk_widget()
        widget.configure(width=1, height=1)
        widget.grid(row=0, column=0, sticky="nsew")
        toolbar_frame = ttk.Frame(self.chart_host, style="Paper.TFrame")
        toolbar_frame.grid(row=1, column=0, sticky="ew")
        self._plot_toolbar = NavigationToolbar2Tk(canvas, toolbar_frame, pack_toolbar=False)
        self._plot_toolbar.pack(fill="x")
        self._plot_canvas = canvas
        self.canvases = {key: canvas}
        canvas.draw_idle()

    def _render_data(self, move=0):
        if self.df is None:
            return
        size, count = 250, len(self.df)
        self.data_page = min(max(0, self.data_page + move), max(0, (count - 1) // size))
        start, end = self.data_page * size, min(count, (self.data_page + 1) * size)
        group = self.data_group.get()
        groups = {"Core performance": ("t_s", "F_N", "Pc_bar", "Isp_s", "MR_OF", "mdot_ox_g_s", "mdot_f_g_s"),
                  "Fuel & geometry": ("t_s", "Gox_kg_m2_s", "rdot_mm_s", "web_burn_mm", "web_remain_mm", "port_area_mm2", "port_d_each_mm", "burn_perimeter_mm")}
        columns = tuple(key for key in groups.get(group, self.df.columns) if key in self.df.columns)
        names = {"t_s": "Time [s]", "F_N": "Thrust [N]", "Pc_bar": "Pc [bar(a)]", "Isp_s": "Isp [s]", "MR_OF": "O/F",
                 "mdot_ox_g_s": "Oxidizer flow [g/s]", "mdot_f_g_s": "Fuel flow [g/s]", "Gox_kg_m2_s": "Gox [kg/m²/s]",
                 "rdot_mm_s": "Regression rate [mm/s]", "web_burn_mm": "Regression distance [mm]", "web_remain_mm": "Remaining web [mm]",
                 "port_area_mm2": "Total port area [mm²]", "port_d_each_mm": "Port diameter [mm]" if self.result_config.core_type == "single" else "Equivalent diameter [mm]",
                 "burn_perimeter_mm": "Burning perimeter [mm]"}
        self.data_tree.configure(columns=columns)
        for column in columns:
            self.data_tree.heading(column, text=names.get(column, column))
            self.data_tree.column(column, width=int(145 * self._scale), minwidth=95, stretch=False, anchor="e")
        self.data_tree.delete(*self.data_tree.get_children())
        for index, row in enumerate(self.df.loc[:, list(columns)].iloc[start:end].itertuples(index=False, name=None)):
            values = [f"{value:.7g}" if isinstance(value, (float, np.floating)) else value for value in row]
            self.data_tree.insert("", "end", values=values, tags=("odd",) if index % 2 else ())
        self.data_caption.set(f"{start + 1:,}–{end:,} / {count:,} samples")
        self.data_previous.configure(state="normal" if start > 0 else "disabled")
        self.data_next.configure(state="normal" if end < count else "disabled")

    def _show_input_model(self):
        previous = getattr(self, "_input_evidence_window", None)
        if previous is not None and previous.winfo_exists():
            previous.destroy()
        dialog = self._input_evidence_window = tk.Toplevel(self.master)
        dialog.title(f"HyForge {__version__} · Current setup evidence")
        dialog.transient(self.master)
        dialog.geometry(f"{min(800, self.master.winfo_screenwidth()-80)}x{min(720, self.master.winfo_screenheight()-100)}")
        dialog.columnconfigure(0, weight=1)
        dialog.rowconfigure(1, weight=1)
        ttk.Label(dialog, text="Current setup · Material & model evidence", style="CardTitle.TLabel", padding=16).grid(row=0, column=0, sticky="ew")
        host = ttk.Frame(dialog, style="Paper.TFrame", padding=(16, 0, 16, 0))
        host.grid(row=1, column=0, sticky="nsew")
        host.columnconfigure(0, weight=1)
        host.rowconfigure(0, weight=1)
        text = tk.Text(host, background=PAPER, foreground=INK, wrap="word", borderwidth=0,
                       highlightthickness=0, padx=6, pady=8, font=("Segoe UI", 10), spacing3=5, width=1, height=1)
        self._input_evidence_text = text
        scroll = ttk.Scrollbar(host, command=text.yview)
        text.configure(yscrollcommand=scroll.set)
        text.grid(row=0, column=0, sticky="nsew")
        scroll.grid(row=0, column=1, sticky="ns")
        ttk.Button(dialog, text="Close", command=dialog.destroy).grid(row=2, column=0, sticky="e", padx=16, pady=12)
        dialog.bind("<Escape>", lambda _: dialog.destroy())
        self._refresh_model_notes(current_inputs=True, target=text)

    def _refresh_model_notes(self, *, current_inputs=False, target=None):
        if "model_text" not in self.__dict__:
            return
        text = self.model_text if target is None else target
        viewing_result = self.result_config is not None and not current_inputs
        if not current_inputs:
            self.model_view.set("result")
            if not viewing_result:
                self.model_scope.set("No selected result")
                text.configure(state="normal")
                text.delete("1.0", "end")
                text.insert("end", "Run an analysis to view the selected result's material evidence, model assumptions and diagnostics.\n\nCurrent setup evidence is available from Fuel Grain or Oxidizer in SETUP.")
                text.configure(state="disabled")
                return
        cfg = self.result_config if viewing_result else None
        if not viewing_result:
            try:
                cfg = self._make_config()
            except (ValueError, OverflowError):
                pass
        key = cfg.fuel_key if cfg else self.fuel_type_var.get()
        preset = sim.FUEL_PRESETS.get(key)
        if target is None:
            self.model_scope.set(f"Run {self.active_run_id:02d} · Material & model evidence" if viewing_result else "Current inputs · Material & model evidence")
        reference_cfg = cfg or SimpleNamespace(oxidizer_key=self.inputs["oxidizer_key"].get(),
                                              n2o_reference=self.inputs["n2o_reference"].get(), fuel_key=key)
        oxidizer = get_oxidizer_reference(reference_cfg)
        lines = []
        if viewing_result:
            reason = self.df.attrs.get("termination_reason", "duration_reached")
            lines += ["Analysis diagnostics", f"Termination: {END_REASONS.get(reason, reason)} · Simulated {self.metrics.get('t_end_s', 0):.3g} s"]
            lines += list(self.df.attrs.get("warnings", [])) or ["No additional domain warnings."]
        if cfg is not None and cfg.oxidizer_flow_mode == "auto":
            lines += ["Automatic oxidizer flow",
                      "Search for the highest full-burn effective Isp using this grain geometry, fuel regression law, nozzle throat and ambient pressure. Each candidate computes its own fixed expansion ratio using the selected weighting rule.",
                      f"Search bounds: {cfg.oxidizer_flow_min_g_s:g}–{cfg.oxidizer_flow_max_g_s:g} g/s. Only candidates completing the requested burn duration are eligible.",
                      "The selected flow remains constant. O/F changes as the grain regresses. This is a bounded model search, not active O/F control or a guaranteed global optimum."]
            if cfg.nozzle_mode == "pressure_limit":
                lines.append("Every flow candidate receives a newly sized throat for the same pressure limit before its effective Isp is evaluated.")
            if viewing_result:
                report = self.df.attrs.get("oxidizer_optimization", {})
                lines += [f"Selected flow: {cfg.mdot_ox_g_s:.6g} g/s · Effective Isp: {self.metrics['effective_isp_s']:.4g} s",
                          f"O/F mean {self.metrics['OF_mean']:.4g} · range {self.metrics['OF_min']:.4g}–{self.metrics['OF_max']:.4g}",
                          f"Evaluations: {report.get('evaluation_count', '—')} · Eligible: {report.get('feasible_count', '—')} · Rejected: {report.get('rejected_count', '—')}",
                          "Full candidate details and refinement status are included in exported result metadata."]
        if cfg is not None and cfg.nozzle_mode == "pressure_limit":
            lines += ["Automatic nozzle sizing",
                      f"Requested peak chamber-pressure limit: {cfg.chamber_pressure_limit_bar:g} bar absolute.",
                      "A fixed throat is calculated from total mass flow and CEA characteristic velocity over the full requested burn, including refined checks near pressure peaks. The selected throat is verified with a complete simulation.",
                      "A 0.1% throat-area allowance is applied; sampled and refined pressures are then checked against the limit. This applies to the quasi-steady model; ignition transients, throat erosion and structural pressure ratings are not modeled."]
            if viewing_result:
                verified_peak = (self.df.attrs.get("nozzle_sizing") or {}).get("verified_peak_pressure_bar", self.metrics["Pc_peak_bar"])
                lines += [f"Selected throat diameter: {cfg.throat_d_mm:.6g} mm · Verified modeled peak pressure: {verified_peak:.6g} bar(a)",
                          "The sizing details and numerical margin are included in exported result metadata."]
        lines += ["Oxidizer", f"{oxidizer.display_name} · {oxidizer.state} · reference temperature {oxidizer.temperature_K:g} K · CEA {oxidizer.cea_name} card",
                  oxidizer.reference_note,
                  "Oxidizer mass flow is constant. Tank blowdown, phase-change feed dynamics and injector pressure drop are not modeled."]
        applicability = regression_applicability_warning(reference_cfg)
        if applicability:
            lines.append(applicability)
        lines += ["Fuel & regression correlation"]
        if preset:
            lines += [preset.display_name, f"Thermochemistry confidence: {getattr(preset, 'thermo_confidence', preset.confidence)}",
                      f"Regression confidence: {getattr(preset, 'regression_confidence', preset.confidence)}", preset.reference_note]
            for attr in ("thermo_note", "density_note", "regression_note", "warning_note"):
                if getattr(preset, attr, None):
                    lines.append(str(getattr(preset, attr)))
            actual = cfg if cfg is not None else preset
            formula = actual.fuel_formula if cfg is not None else preset.formula
            lines += [f"{'Captured' if cfg is not None else 'Preset'} formula: {formula}", f"Density: {actual.fuel_rho_kg_m3:g} kg/m³",
                      f"Formation enthalpy: {actual.fuel_h_cal_per_mol:g} cal/mol of the stated formula",
                      f"Regression: ṙ = {actual.fuel_reg_a_mm_s:g} · Gox^{actual.fuel_reg_n:g} [mm/s]"]
            low, high = preset.valid_gox_min_kg_m2_s, preset.valid_gox_max_kg_m2_s
            if low is not None and high is not None:
                lines.append(f"Reported Gox range: {low:g}–{high:g} kg/m²/s")
            elif high is not None:
                lines.append(f"Reported Gox upper bound: ≤ {high:g} kg/m²/s; lower bound not established.")
            elif low is not None:
                lines.append(f"Reported Gox lower bound: ≥ {low:g} kg/m²/s; upper bound not established.")
            if preset.valid_of_min is not None:
                lines.append(f"Reported O/F range: {preset.valid_of_min:g}–{preset.valid_of_max:g}")
        else:
            lines.append("User-supplied properties; no built-in source or validated range is assigned.")
            if cfg is not None:
                lines += [f"Formula: {cfg.fuel_formula} · Density: {cfg.fuel_rho_kg_m3:g} kg/m³", f"Formation enthalpy: {cfg.fuel_h_cal_per_mol:g} cal/mol", f"Regression law: ṙ = {cfg.fuel_reg_a_mm_s:g} · Gox^{cfg.fuel_reg_n:g} [mm/s]"]
        lines += ["Model assumptions & metrics", "Quasi-steady uniform chamber pressure, uniform regression and fixed grain length are assumed. End faces and the outer wall are inhibited. Ignition transients and nozzle erosion are not modeled.",
                  "Regression correlations depend on material, manufacturing and test conditions. Literature correlations do not replace validation of the actual motor.",
                  "The combustion history determines a fixed nozzle expansion ratio. The O/F chart reference is the CEA optimum at the time-averaged chamber pressure.",
                  "Effective Isp = total impulse / (consumed propellant mass × g₀). Time-averaged Isp is listed separately in the detailed metrics."]
        if viewing_result:
            lines += ["Configuration snapshot", json.dumps(asdict(cfg), ensure_ascii=False, indent=2)]
        text.configure(state="normal")
        text.delete("1.0", "end")
        headings = {"Oxidizer", "Fuel & regression correlation", "Model assumptions & metrics", "Analysis diagnostics", "Configuration snapshot", "Automatic oxidizer flow", "Automatic nozzle sizing", "Optimization report"}
        text.tag_configure("heading", foreground=INK, font=("Segoe UI", 11, "bold"), spacing1=12, spacing3=8)
        for line in lines:
            text.insert("end", str(line) + "\n\n", "heading" if line in headings else ())
        urls = tuple(oxidizer.source_urls) + (getattr(preset, "source_urls", ()) if preset else ())
        if urls:
            text.insert("end", "\nPrimary sources · click to open\n", "heading")
            for index, url in enumerate(urls):
                tag = f"source_{index}"
                text.insert("end", f"\n{url}\n", tag)
                text.tag_configure(tag, foreground=ACCENT, underline=True)
                text.tag_bind(tag, "<Button-1>", lambda _event, link=url: webbrowser.open(link))
        text.configure(state="disabled")

    @staticmethod
    def _json_default(value):
        if isinstance(value, np.generic):
            return value.item()
        if isinstance(value, np.ndarray):
            return value.tolist()
        raise TypeError(f"Cannot serialize {type(value).__name__}")

    def on_save_config(self):
        try:
            cfg = self._make_config()
            sim.validate_config(cfg)
        except Exception as error:
            self._show_input_error(error)
            return
        filename = filedialog.asksaveasfilename(parent=self.master, title="Save current design", defaultextension=".json", filetypes=[("HyForge setup", "*.json")], initialfile="hyforge_setup.json")
        if filename:
            try:
                Path(filename).write_text(json.dumps({"schema": "hyforge.setup", "schema_version": 1, "app_version": __version__, "configuration": asdict(cfg)}, indent=2, ensure_ascii=False, allow_nan=False), encoding="utf-8")
                self.prog_lbl.configure(text=f"Design saved · {Path(filename).name}")
            except Exception as error:
                messagebox.showerror("Save error", str(error), parent=self.master)

    def on_load_config(self):
        if self._busy:
            return
        filename = filedialog.askopenfilename(parent=self.master, title="Open design or result metadata", filetypes=[("HyForge JSON", "*.json")])
        if not filename:
            return
        try:
            payload = json.loads(Path(filename).read_text(encoding="utf-8-sig"))
            if payload.get("schema") not in {"hyforge.setup", "hyforge.result"} or payload.get("schema_version") != 1:
                raise ValueError("Unsupported HyForge JSON schema or version.")
            values = payload["configuration"]
            allowed = {item.name for item in fields(sim.SimConfig)}
            if set(values) - allowed:
                raise ValueError("File contains unsupported configuration fields.")
            cfg = sim.SimConfig(**values)
            sim.validate_config(cfg)
            self._apply_config(cfg)
            self.project_name.set(Path(filename).stem)
            self.prog_lbl.configure(text=f"Design loaded · {Path(filename).name}")
        except Exception as error:
            self._suspend_changes = False
            messagebox.showerror("Open design error", str(error), parent=self.master)

    def on_export_csv(self):
        if self.df is None:
            return
        filename = filedialog.asksaveasfilename(parent=self.master, title="Export selected result (CSV + JSON metadata)", defaultextension=".csv", filetypes=[("CSV data", "*.csv")], initialfile="hyforge_results.csv")
        if filename:
            try:
                path = Path(filename)
                metadata = path.with_suffix(".metadata.json")
                content = json.dumps(self.result_metadata, indent=2, ensure_ascii=False, default=self._json_default, allow_nan=False)
                self.df.to_csv(path, index=False, encoding="utf-8-sig")
                metadata.write_text(content, encoding="utf-8")
                self.prog_lbl.configure(text=f"Run {self.active_run_id:02d} saved · {path.name} + metadata")
            except Exception as error:
                messagebox.showerror("Export error", str(error), parent=self.master)

    def on_export_png(self):
        if self.df is None:
            return
        directory = filedialog.askdirectory(parent=self.master, title="Save selected charts and metadata")
        if directory:
            try:
                for key in CHARTS:
                    self._figure(key).savefig(Path(directory) / f"hyforge_{key}.png", dpi=180, bbox_inches="tight", facecolor=PAPER)
                (Path(directory) / "hyforge_run.metadata.json").write_text(json.dumps(self.result_metadata, indent=2, ensure_ascii=False, default=self._json_default, allow_nan=False), encoding="utf-8")
                self.prog_lbl.configure(text=f"Run {self.active_run_id:02d} · {len(CHARTS)} charts and metadata saved")
            except Exception as error:
                messagebox.showerror("Chart export error", str(error), parent=self.master)

    def _close(self):
        self._closed = True
        self._cancel_event.set()
        for handle in (getattr(self, "_poll_after", None), self._preview_after, self._validation_after):
            if handle is not None:
                self.master.after_cancel(handle)
        for canvas in (self.geom_canvas, self._plot_canvas, self._dashboard_canvas, self._compare_canvas):
            self._dispose_canvas(canvas)
        self.master.destroy()


def main():
    os.environ.setdefault("USER_HOME_DIR", str(Path.home()))
    if sys.platform == "win32":
        try:
            import ctypes
            ctypes.windll.shcore.SetProcessDpiAwareness(1)
        except (AttributeError, OSError):
            pass
    root = tk.Tk()
    apply_modern_style(root)
    try:
        root.iconbitmap(resource_path("hyforge_logo.ico"))
    except tk.TclError:
        pass
    screen_w, screen_h = root.winfo_screenwidth(), root.winfo_screenheight()
    scale = max(.9, float(root.tk.call("tk", "scaling")) / 1.3333)
    width, height = min(int(1480 * scale), screen_w - 60), min(int(900 * scale), screen_h - 100)
    # Windows' default placement can leave the footer below the work area.
    x = max(20, (screen_w - width) // 2)
    y = max(20, (screen_h - height - 60) // 2)
    root.geometry(f"{width}x{height}+{x}+{y}")
    root.minsize(min(int(1180 * scale), width), min(int(720 * scale), height))
    HyForgeApp(root)
    try:
        signal.signal(signal.SIGINT, signal.SIG_IGN)
    except (ValueError, OSError):
        pass
    root.mainloop()


if __name__ == "__main__":
    main()
