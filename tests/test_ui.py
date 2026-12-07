"""Withdrawn Tk integration tests; no desktop input automation or CEA calls."""
import json
from dataclasses import asdict, replace
from pathlib import Path
import tempfile
import threading
import time
import tkinter as tk
import unittest
from unittest.mock import patch

import numpy as np
import pandas as pd

import calculation as sim
import main


def fixture(cfg):
    # A small, dimensionally consistent constant-regression state fixture.
    t = np.linspace(0, 1, 11)
    web = .5 * t
    area = np.pi * (cfg.core_d_mm / 2 + web) ** 2
    perimeter = 2 * np.pi * (cfg.core_d_mm / 2 + web)
    mf = cfg.fuel_rho_kg_m3 * .0005 * perimeter * .001 * cfg.fuel_L_mm * .001 * 1000
    total = cfg.mdot_ox_g_s + mf
    df = pd.DataFrame(dict(t_s=t, F_N=np.full(11, 250.), Pc_bar=np.full(11, 18.),
                          Pe_bar=np.ones(11), Isp_s=250/(total*.001*sim.G0),
                          MR_OF=cfg.mdot_ox_g_s/mf, mdot_ox_g_s=np.full(11, cfg.mdot_ox_g_s),
                          mdot_f_g_s=mf, mdot_total_g_s=total, Gox_kg_m2_s=cfg.mdot_ox_g_s*1000/area,
                          rdot_mm_s=np.full(11, .5), port_area_mm2=area,
                          port_d_each_mm=cfg.core_d_mm+2*web, burn_perimeter_mm=perimeter,
                          burn_area_m2=perimeter*.001*cfg.fuel_L_mm*.001,
                          web_burn_mm=web, web_remain_mm=(cfg.fuel_od_mm-cfg.core_d_mm)/2-web,
                          eps_AeAt=np.full(11, 4.), cstar_m_s=np.full(11, 1600.),
                          Cf_amb=np.full(11, 1.5), Cf_eff=np.full(11, 1.35), port_count=np.ones(11)))
    df.attrs.update(warnings=["Fixture material note"], termination_reason="duration_reached",
                    geometry={"port_ring_radius_mm": 0.})
    return df


class UITests(unittest.TestCase):
    def setUp(self):
        self.root = tk.Tk()
        self.root.withdraw()
        self.root.geometry("1180x760")
        main.apply_modern_style(self.root)
        self.app = main.HyForgeApp(self.root)
        self.root.update_idletasks()

    def tearDown(self):
        self.app._close()

    def accept_fixture(self, termination_reason="duration_reached"):
        cfg = self.app._make_config()
        df = fixture(cfg)
        df.attrs["termination_reason"] = termination_reason
        metrics = sim.summarize_metrics(df, cfg, 4.)
        self.app._accept_result(df, cfg, 4., 4., metrics, 2.)
        return df, cfg

    def validate_now(self):
        # Execute the scheduled action synchronously without leaving its prior
        # timer registered against a widget that tearDown will destroy.
        if self.app._validation_after is not None:
            self.root.after_cancel(self.app._validation_after)
            self.app._validation_after = None
        self.app._validate_live()

    def configure_auto(self):
        self.app.inputs["oxidizer_flow_mode"].set("auto")
        self.app.inputs["oxidizer_flow_min_g_s"].set("40.5")
        self.app.inputs["oxidizer_flow_max_g_s"].set("260.75")
        self.app.inputs["burn_time_s"].set("1")
        return self.app._make_config()

    def auto_fixture(self, requested, flow=157.35):
        resolved = replace(requested, mdot_ox_g_s=flow)
        df = fixture(resolved)
        report = {
            "objective": "effective_isp_s",
            "bounds_g_s": {"min": requested.oxidizer_flow_min_g_s,
                           "max": requested.oxidizer_flow_max_g_s},
            "selected_flow_g_s": flow,
            "evaluation_count": 3, "feasible_count": 3, "rejected_count": 0,
            "duration_coverage": 1.0,
        }
        df.attrs.update(requested_configuration=asdict(requested),
                        oxidizer_optimization=report, config=asdict(resolved))
        return resolved, df, 4., 4., report

    def accept_auto_fixture(self, requested, flow=157.35):
        resolved, df, eps_start, eps_avg, report = self.auto_fixture(requested, flow)
        metrics = sim.summarize_metrics(df, resolved, eps_avg)
        self.app._accept_result(df, resolved, eps_start, eps_avg, metrics, 2.)
        return resolved, df, report

    def configure_auto_nozzle(self):
        self.app.inputs["nozzle_mode"].set("pressure_limit")
        self.app.inputs["chamber_pressure_limit_bar"].set("22.5")
        self.app.inputs["burn_time_s"].set("1")
        return self.app._make_config()

    def nozzle_fixture(self, requested, diameter=14.375):
        resolved = replace(requested, throat_d_mm=diameter)
        if requested.oxidizer_flow_mode == "auto":
            resolved, df, _, _, _ = self.auto_fixture(resolved)
        else:
            df = fixture(resolved)
        report = {
            "requested_pressure_limit_bar": requested.chamber_pressure_limit_bar,
            "selected_throat_d_mm": diameter,
            "area_margin_fraction": .001,
            "verified_sampled_peak_pressure_bar": float(df.Pc_bar.max()),
            "verified_peak_pressure_bar": float(df.Pc_bar.max()),
            "pressure_limit_satisfied": True,
            "duration_coverage": 1.,
        }
        df.attrs.update(nozzle_sizing=report, requested_configuration=asdict(requested),
                        config=asdict(resolved))
        return resolved, df, 4., 4., report

    def accept_nozzle_fixture(self, requested):
        resolved, df, eps_start, eps_avg, report = self.nozzle_fixture(requested)
        self.app._accept_result(df, resolved, eps_start, eps_avg,
                                sim.summarize_metrics(df, resolved, eps_avg), 2.)
        return resolved, df, report

    def wait_for_worker(self):
        deadline = time.monotonic() + 4
        while self.app._busy and time.monotonic() < deadline:
            self.root.update()
            time.sleep(.01)
        self.assertFalse(self.app._busy, "Worker event was not handled by the Tk queue")

    def test_nan_input_does_not_disable_run(self):
        self.app.inputs["burn_time_s"].set("nan")
        with patch.object(main.messagebox, "showerror") as error:
            self.app.on_run()
            error.assert_called_once()
        self.assertFalse(self.app._busy)
        self.assertNotEqual(str(self.app.run_btn.cget("state")), "disabled")

    def test_hidden_shape_fields_and_integer_validation(self):
        self.app.inputs["fin_d_mm"].set("")
        self.app.inputs["fin_count"].set("bad")
        sim.validate_config(self.app._make_config())
        self.app.core_type_var.set("multiport")
        self.assertEqual(self.app.inputs["core_d_mm"].get(), "10.0")
        sim.validate_config(self.app._make_config())
        self.app.inputs["port_count"].set("6.7")
        with self.assertRaises(main.InputError):
            self.app._make_config()

    def test_custom_density_is_linked(self):
        self.app.fuel_type_var.set("custom")
        self.app.inputs["fuel_rho_kg_m3"].set("980")
        cfg = self.app._make_config()
        self.assertEqual(cfg.fuel_rho_g_cc, .98)
        self.assertEqual(float(self.app.inputs["fuel_rho_g_cc"].get()), .98)

    def test_snapshot_stale_state_and_export_metadata(self):
        df, cfg = self.accept_fixture()
        self.app.inputs["core_d_mm"].set("32")
        self.assertIn("Inputs changed", self.app.result_status.get())
        self.assertEqual(self.app.result_config.core_d_mm, 30.)
        with tempfile.TemporaryDirectory() as folder:
            filename = str(Path(folder) / "result.csv")
            with patch.object(main.filedialog, "asksaveasfilename", return_value=filename):
                self.app.on_export_csv()
            metadata = json.loads(Path(folder, "result.metadata.json").read_text(encoding="utf-8"))
            self.assertEqual(metadata["configuration"]["core_d_mm"], 30.)
            self.assertIn("source_urls", metadata["fuel_provenance"])
            self.assertIn("geometry", metadata["data_attributes"])
            self.assertEqual(len(pd.read_csv(filename)), len(df))

    def test_setup_save_load_preserves_custom_inputs(self):
        self.app.fuel_type_var.set("custom")
        self.app.inputs["fuel_rho_kg_m3"].set("975")
        self.app.inputs["fuel_reg_n"].set("0.51")
        with tempfile.TemporaryDirectory() as folder:
            path = str(Path(folder) / "setup.json")
            with patch.object(main.filedialog, "asksaveasfilename", return_value=path):
                self.app.on_save_config()
            self.app.inputs["fuel_rho_kg_m3"].set("1200")
            with patch.object(main.filedialog, "askopenfilename", return_value=path):
                self.app.on_load_config()
            cfg = self.app._make_config()
            self.assertEqual(cfg.fuel_key, "custom")
            self.assertEqual(cfg.fuel_rho_kg_m3, 975.)
            self.assertEqual(cfg.fuel_reg_n, .51)

    def test_partial_result_is_visible_and_figures_render(self):
        from matplotlib.backends.backend_agg import FigureCanvasAgg
        df, cfg = self.accept_fixture("combustion_model_limit")
        self.app._refresh_result_status()
        self.assertIn("Partial result", self.app.result_status.get())
        self.assertTrue(self.app.history.get(self.app.active_run_id).is_partial)
        for key in main.CHARTS:
            fig = self.app._figure(key)
            FigureCanvasAgg(fig).draw()
            self.assertGreater(len(fig.axes[0].lines), 0)

    def test_history_selection_preserves_editor_and_exports_selected_run(self):
        first_df, first_cfg = self.accept_fixture()
        first_id = self.app.active_run_id
        first_timestamp = self.app.result_metadata["created_at_utc"]
        self.app.inputs["mdot_ox_g_s"].set("150")
        self.accept_fixture()
        second_id = self.app.active_run_id
        self.assertNotEqual(first_id, second_id)
        self.app.inputs["mdot_ox_g_s"].set("175")
        edited_inputs = {key: var.get() for key, var in self.app.inputs.items()}

        self.app.history_picker.current(self.app._history_ids.index(first_id))
        self.app._select_history()
        self.assertEqual(self.app.active_run_id, first_id)
        self.assertEqual(self.app.result_metadata["run_id"], first_id)
        self.assertEqual(self.app.result_metadata["created_at_utc"], first_timestamp)
        self.assertEqual(asdict(self.app.result_config), asdict(first_cfg))
        self.assertEqual({key: var.get() for key, var in self.app.inputs.items()}, edited_inputs)
        self.assertEqual(len(self.app.history), 2)
        pd.testing.assert_frame_equal(self.app.df, first_df)
        self.assertIn("Inputs changed", self.app.result_status.get())

        with tempfile.TemporaryDirectory() as folder:
            filename = str(Path(folder) / "selected.csv")
            with patch.object(main.filedialog, "asksaveasfilename", return_value=filename):
                self.app.on_export_csv()
            metadata = json.loads(Path(folder, "selected.metadata.json").read_text(encoding="utf-8"))
            self.assertEqual(metadata["run_id"], first_id)
            self.assertEqual(metadata["configuration"]["mdot_ox_g_s"], first_cfg.mdot_ox_g_s)
            self.assertTrue((pd.read_csv(filename).mdot_ox_g_s == first_cfg.mdot_ox_g_s).all())

    def test_restore_uses_selected_comparison_configuration(self):
        _, first_cfg = self.accept_fixture()
        first_id = self.app.active_run_id
        self.app.fuel_type_var.set("custom")
        self.app.inputs["fuel_rho_kg_m3"].set("975")
        self.app.inputs["mdot_ox_g_s"].set("150")
        self.accept_fixture()
        displayed_run_id = self.app.active_run_id
        self.app.inputs["mdot_ox_g_s"].set("175")
        self.app.compare_tree.selection_set(str(first_id))
        self.app._restore_result_inputs()
        self.assertEqual(asdict(self.app._make_config()), asdict(first_cfg))
        self.assertEqual(self.app.active_run_id, displayed_run_id)
        self.assertEqual(self.app.result_metadata["run_id"], displayed_run_id)
        self.assertEqual(self.app._stage, "geometry")
        self.assertIn("Inputs changed", self.app.result_status.get())
        self.assertEqual(len(self.app.history), 2)

    def test_history_capacity_is_reflected_in_picker_comparison_and_metadata(self):
        for flow in range(100, 108):
            self.app.inputs["mdot_ox_g_s"].set(str(flow))
            self.accept_fixture()
        self.assertEqual([record.id for record in self.app.history.records], [3, 4, 5, 6, 7, 8])
        self.assertEqual(self.app._history_ids, [8, 7, 6, 5, 4, 3])
        self.assertEqual(set(self.app._history_metadata), {3, 4, 5, 6, 7, 8})
        self.assertEqual(self.app.compare_tree.get_children(), ("3", "4", "5", "6", "7", "8"))
        self.assertEqual(len(self.app.history_picker.cget("values")), 6)
        self.assertIsNone(self.app.history.get(1))
        self.app._load_history_record(3)
        self.assertEqual(self.app.active_run_id, 3)
        self.assertEqual(len(self.app.history), 6)

    def test_input_and_saved_result_material_evidence_are_separate(self):
        self.accept_fixture()
        self.app.fuel_type_var.set("pla")
        self.app._select_stage("fuel")
        self.app._show_input_model()
        input_text = self.app._input_evidence_text.get("1.0", "end")
        self.assertEqual(self.app._selected_workspace(), "design")
        self.assertEqual(self.app._stage, "fuel")
        self.assertIn("Current setup", self.app._input_evidence_window.title())
        self.assertIn(sim.FUEL_PRESETS["pla"].formula, input_text)
        self.assertNotIn("Fixture material note", input_text)
        self.app._show_result_model()
        result_text = self.app.model_text.get("1.0", "end")
        self.assertEqual(self.app.model_view.get(), "result")
        self.assertIn("Run 01", self.app.model_scope.get())
        self.assertIn(sim.FUEL_PRESETS["abs"].formula, result_text)
        self.assertIn("Fixture material note", result_text)
        self.assertEqual(self.app.fuel_type_var.get(), "pla")
        self.assertEqual(self.app.result_config.fuel_key, "abs")

    def test_empty_analysis_evidence_does_not_display_current_inputs(self):
        self.app._select_result("model")
        self.root.update()
        text = self.app.model_text.get("1.0", "end")
        self.assertIn("Run an analysis", text)
        self.assertNotIn(sim.FUEL_PRESETS["abs"].formula, text)
        self.assertFalse(self.app._input_visible)
        self.assertEqual(self.app.readiness_label.winfo_manager(), "")
        self.assertEqual(self.app.load_btn.winfo_manager(), "")
        self.assertEqual(self.app.save_btn.winfo_manager(), "")
        self.assertEqual(self.app.prog_lbl.winfo_manager(), "")
        self.assertIn("Edit setup", self.app.run_btn.cget("text"))
        self.app.run_btn.invoke()
        self.root.update()
        self.assertTrue(self.app._input_visible)
        self.assertEqual(self.app.load_btn.winfo_manager(), "pack")
        self.assertEqual(self.app.readiness_label.winfo_manager(), "grid")

    def test_oxidizer_selection_updates_reference_and_preserves_regression(self):
        coefficients = (self.app.inputs["fuel_reg_a_mm_s"].get(), self.app.inputs["fuel_reg_n"].get())
        for oxidizer, reference, card in (("gox", "liquid_nbp", "GOX"),
                                         ("n2o", "liquid_nbp", "N2O_nbp"),
                                         ("n2o", "gas_298", "N2O"), ("lox", "gas_298", "LOX")):
            with self.subTest(oxidizer=oxidizer, reference=reference):
                self.app.inputs["oxidizer_key"].set(oxidizer)
                self.app.inputs["n2o_reference"].set(reference)
                cfg = self.app._make_config()
                sim.validate_config(cfg)
                self.assertEqual(main.get_oxidizer_reference(cfg).cea_name, card)
                self.assertEqual(self.app.n2o_reference_frame.winfo_manager(), "pack" if oxidizer == "n2o" else "")
                self.assertEqual((self.app.inputs["fuel_reg_a_mm_s"].get(), self.app.inputs["fuel_reg_n"].get()), coefficients)
                self.assertEqual(bool(self.app.oxidizer_warning.cget("text")), oxidizer != "gox")

    def test_oxidizer_result_snapshot_and_inactive_reference_staleness(self):
        self.app.inputs["oxidizer_key"].set("lox")
        _, cfg = self.accept_fixture()
        self.app.inputs["n2o_reference"].set("gas_298")
        self.assertIn("Complete", self.app.result_status.get())
        self.app.inputs["oxidizer_key"].set("n2o")
        self.app._refresh_model_notes()
        self.assertIn("Inputs changed", self.app.result_status.get())
        self.assertIn("LOX", self.app._snapshot_description())
        self.assertEqual(self.app.result_metadata["oxidizer"]["cea_name"], "LOX")
        self.assertEqual(self.app.result_metadata["configuration"]["oxidizer_key"], "lox")
        self.assertIn("CEA LOX card", self.app.model_text.get("1.0", "end"))
        self.assertIn("LOX", self.app.operating_modes["flow"].get())
        self.assertEqual(self.app.result_config, cfg)

    def test_n2o_reference_and_version_roundtrip_export(self):
        self.app.inputs["oxidizer_key"].set("n2o")
        self.app.inputs["n2o_reference"].set("gas_298")
        _, cfg = self.accept_fixture()
        with tempfile.TemporaryDirectory() as folder:
            setup = Path(folder) / "nitrous.json"
            result = Path(folder) / "nitrous.csv"
            with patch.object(main.filedialog, "asksaveasfilename", return_value=str(setup)):
                self.app.on_save_config()
            saved = json.loads(setup.read_text(encoding="utf-8"))
            self.assertEqual(saved["app_version"], main.__version__)
            self.assertEqual(saved["configuration"]["n2o_reference"], "gas_298")
            self.app.inputs["oxidizer_key"].set("gox")
            with patch.object(main.filedialog, "askopenfilename", return_value=str(setup)):
                self.app.on_load_config()
            self.assertEqual(self.app._make_config(), cfg)
            with patch.object(main.filedialog, "asksaveasfilename", return_value=str(result)):
                self.app.on_export_csv()
            metadata = json.loads(result.with_suffix(".metadata.json").read_text(encoding="utf-8"))
            self.assertEqual(metadata["app_version"], main.__version__)
            self.assertEqual(metadata["oxidizer"]["reference_key"], "gas_298")
            self.assertEqual(metadata["metrics"]["nozzle_exit_d_mm"], cfg.throat_d_mm * 2)

    def test_legacy_setup_without_oxidizer_defaults_to_gox(self):
        values = asdict(self.app._make_config())
        values.pop("oxidizer_key")
        values.pop("n2o_reference")
        self.app.inputs["oxidizer_key"].set("lox")
        with tempfile.TemporaryDirectory() as folder:
            setup = Path(folder) / "legacy.json"
            setup.write_text(json.dumps({"schema": "hyforge.setup", "schema_version": 1, "configuration": values}), encoding="utf-8")
            with patch.object(main.filedialog, "askopenfilename", return_value=str(setup)), patch.object(main.messagebox, "showerror") as error:
                self.app.on_load_config()
            error.assert_not_called()
        self.assertEqual(self.app._make_config().oxidizer_key, "gox")
        self.assertEqual(self.app.n2o_reference_frame.winfo_manager(), "")

    def test_error_action_reveals_correct_stage_and_focuses_field(self):
        self.app.inputs["pc_iters"].set("2.5")
        self.validate_now()
        self.assertIsNotNone(self.app._validation_error)
        self.assertTrue(self.app.readiness_label.bind("<Button-1>"))
        self.app._toggle_inputs()
        self.assertFalse(self.app._input_visible)
        entry = self.app.input_entries["pc_iters"]
        # A withdrawn window cannot own OS keyboard focus; verify the actual
        # click callback requests focus on the correct Tk entry.
        with patch.object(entry, "focus_set") as focus:
            self.app._focus_validation_error()
        focus.assert_called_once()
        self.assertTrue(self.app._input_visible)
        self.assertEqual(self.app._stage, "solver")
        self.assertEqual(self.app.setup_tabs.select(), str(self.app.setup_pages["solver"]))
        self.assertEqual(entry.cget("style"), "Error.TEntry")

    def test_geometry_validation_error_action_reveals_geometry_stage(self):
        self.app.core_type_var.set("multiport")
        self.app.inputs["core_d_mm"].set("30")
        self.app._select_stage("operating")
        self.validate_now()
        self.assertIsNotNone(self.app._validation_error)
        self.app._toggle_inputs()
        entry = self.app.input_entries["core_d_mm"]
        with patch.object(entry, "focus_set") as focus:
            self.app._focus_validation_error()
        self.assertTrue(self.app._input_visible)
        self.assertEqual(self.app._stage, "geometry")
        focus.assert_called_once()

    def test_switching_preset_to_custom_keeps_copied_values_editable(self):
        for fuel in ("abs", "pla", "paraffin"):
            with self.subTest(fuel=fuel):
                self.app.fuel_type_var.set(fuel)
                before = {key: self.app.inputs[key].get() for key in main.FUEL_FIELDS}
                self.app.fuel_type_var.set("custom")
                self.assertEqual({key: self.app.inputs[key].get() for key in main.FUEL_FIELDS}, before)
                for key in main.FUEL_FIELDS:
                    if key in self.app.input_entries:
                        self.assertEqual(str(self.app.input_entries[key].cget("state")), "normal")
                self.assertEqual(self.app._make_config().fuel_key, "custom")

    def test_data_page_buttons_follow_first_and_last_page(self):
        self.assertEqual(str(self.app.data_previous.cget("state")), "disabled")
        self.assertEqual(str(self.app.data_next.cget("state")), "disabled")
        source, _ = self.accept_fixture()
        for count in (11, 250, 251, 500, 501):
            with self.subTest(count=count):
                self.app.df = pd.concat([source] * (count // len(source) + 1), ignore_index=True).iloc[:count].copy()
                self.app.data_page = 0
                self.app._render_data()
                self.assertEqual(len(self.app.data_tree.get_children()), min(250, count))
                self.assertEqual(str(self.app.data_previous.cget("state")), "disabled")
                self.assertEqual(str(self.app.data_next.cget("state")), "normal" if count > 250 else "disabled")
                self.app._render_data(999)
                last_page = (count - 1) // 250
                self.assertEqual(self.app.data_page, last_page)
                self.assertEqual(len(self.app.data_tree.get_children()), count - last_page * 250)
                self.assertEqual(str(self.app.data_previous.cget("state")), "normal" if last_page else "disabled")
                self.assertEqual(str(self.app.data_next.cget("state")), "disabled")
                self.app._render_data(-999)
                self.assertEqual(self.app.data_page, 0)
                self.assertEqual(str(self.app.data_previous.cget("state")), "disabled")

    def test_data_group_columns_match_displayed_values_in_group_order(self):
        source, _ = self.accept_fixture()
        # Reordering the source ensures the displayed row cannot accidentally
        # use the DataFrame's original order instead of the chosen group.
        self.app.df = source.loc[:, list(reversed(source.columns))].copy()
        expected_groups = {
            "Core performance": ("t_s", "F_N", "Pc_bar", "Isp_s", "MR_OF", "mdot_ox_g_s", "mdot_f_g_s"),
            "Fuel & geometry": ("t_s", "Gox_kg_m2_s", "rdot_mm_s", "web_burn_mm", "web_remain_mm", "port_area_mm2", "port_d_each_mm", "burn_perimeter_mm"),
            "All columns": tuple(self.app.df.columns),
        }
        for group, columns in expected_groups.items():
            with self.subTest(group=group):
                self.app.data_group.set(group)
                self.app._render_data()
                self.assertEqual(tuple(self.app.data_tree.cget("columns")), columns)
                first_row = self.app.data_tree.get_children()[0]
                displayed = tuple(str(value) for value in self.app.data_tree.item(first_row, "values"))
                expected = tuple(f"{value:.7g}" for value in self.app.df.loc[:, list(columns)].iloc[0])
                self.assertEqual(displayed, expected)

    def test_auto_ignores_invalid_hidden_manual_flow(self):
        self.app.inputs["mdot_ox_g_s"].set("not a number")
        requested = self.configure_auto()
        sim.validate_config(requested)
        self.assertEqual(requested.mdot_ox_g_s, 100.)
        self.assertEqual(requested.oxidizer_flow_mode, "auto")
        self.assertEqual(self.app.flow_auto.winfo_manager(), "pack")
        self.assertEqual(self.app.flow_manual.winfo_manager(), "")
        self.validate_now()
        self.assertIsNone(self.app._validation_error)

    def test_manual_ignores_invalid_hidden_search_bounds(self):
        self.configure_auto()
        self.app.inputs["oxidizer_flow_min_g_s"].set("nan")
        self.app.inputs["oxidizer_flow_max_g_s"].set("not a number")
        self.app.inputs["oxidizer_flow_mode"].set("manual")
        self.app.inputs["mdot_ox_g_s"].set("123.45")
        cfg = self.app._make_config()
        sim.validate_config(cfg)
        self.assertEqual(cfg.mdot_ox_g_s, 123.45)
        self.assertEqual(self.app.flow_manual.winfo_manager(), "pack")
        self.assertEqual(self.app.flow_auto.winfo_manager(), "")
        self.accept_fixture()
        self.app.inputs["oxidizer_flow_min_g_s"].set("-inf")
        self.assertNotIn("Inputs changed", self.app.result_status.get())
        self.validate_now()
        self.assertIsNone(self.app._validation_error)

    def test_auto_invalid_bounds_stop_worker_and_reveal_offending_field(self):
        cases = (
            ("", "260.75", "oxidizer_flow_min_g_s"),
            ("nan", "260.75", "oxidizer_flow_min_g_s"),
            ("0", "260.75", "oxidizer_flow_min_g_s"),
            ("40.5", "inf", "oxidizer_flow_max_g_s"),
            ("40.5", "-1", "oxidizer_flow_max_g_s"),
            ("100", "99", "oxidizer_flow_max_g_s"),
        )
        self.configure_auto()
        for lower, upper, field in cases:
            with self.subTest(lower=lower, upper=upper):
                self.app.inputs["oxidizer_flow_min_g_s"].set(lower)
                self.app.inputs["oxidizer_flow_max_g_s"].set(upper)
                self.app._select_stage("geometry")
                self.validate_now()
                self.assertIsNotNone(self.app._validation_error)
                self.assertIn("Check inputs", self.app.readiness.get())
                entry = self.app.input_entries[field]
                with patch.object(main.messagebox, "showerror") as error, \
                     patch.object(main, "optimize_oxidizer_flow") as optimizer, \
                     patch.object(entry, "focus_set") as focus:
                    self.app.on_run()
                error.assert_called_once()
                optimizer.assert_not_called()
                focus.assert_called_once()
                self.assertFalse(self.app._busy)
                self.assertEqual(self.app._stage, "operating")
                self.assertEqual(entry.cget("style"), "Error.TEntry")

    def test_auto_resolved_flow_matches_request_until_bounds_or_geometry_change(self):
        requested = self.configure_auto()
        resolved, _, _ = self.accept_auto_fixture(requested)
        self.assertNotEqual(resolved.mdot_ox_g_s, requested.mdot_ox_g_s)
        self.assertEqual(self.app.result_config.mdot_ox_g_s, 157.35)
        self.assertNotIn("Inputs changed", self.app.result_status.get())
        self.app.inputs["mdot_ox_g_s"].set("invalid hidden manual flow")
        self.assertNotIn("Inputs changed", self.app.result_status.get())
        for field, changed, original in (
            ("oxidizer_flow_min_g_s", "45", "40.5"),
            ("oxidizer_flow_max_g_s", "280", "260.75"),
            ("core_d_mm", "32", str(requested.core_d_mm)),
        ):
            with self.subTest(field=field):
                self.app.inputs[field].set(changed)
                self.assertIn("Inputs changed", self.app.result_status.get())
                self.app.inputs[field].set(original)
                self.assertNotIn("Inputs changed", self.app.result_status.get())

    def test_auto_history_selection_and_restore_preserve_mode_and_bounds(self):
        requested = self.configure_auto()
        resolved, source, report = self.accept_auto_fixture(requested)
        auto_id = self.app.active_run_id
        self.app.inputs["oxidizer_flow_mode"].set("manual")
        self.app.inputs["mdot_ox_g_s"].set("175")
        self.accept_fixture()
        editor = {key: var.get() for key, var in self.app.inputs.items()}
        self.app.history_picker.current(self.app._history_ids.index(auto_id))
        self.app._select_history()
        self.assertEqual({key: var.get() for key, var in self.app.inputs.items()}, editor)
        self.assertEqual(asdict(self.app.result_config), asdict(resolved))
        self.assertEqual(self.app.result_metadata["oxidizer_optimization"], report)
        self.assertEqual(self.app.result_metadata["requested_configuration"], asdict(requested))
        pd.testing.assert_frame_equal(self.app.df, source)
        self.assertIn("Inputs changed", self.app.result_status.get())

        self.app.compare_tree.selection_set(str(auto_id))
        self.app._restore_result_inputs()
        self.assertEqual(asdict(self.app._make_config()), asdict(requested))
        self.assertEqual(self.app.inputs["oxidizer_flow_mode"].get(), "auto")
        self.assertEqual(self.app.flow_auto.winfo_manager(), "pack")
        self.assertIn("Optimize & run", self.app.run_btn.cget("text"))
        self.assertEqual(self.app.active_run_id, auto_id)
        self.assertEqual(len(self.app.history), 2)
        self.assertNotIn("Inputs changed", self.app.result_status.get())

    def test_auto_setup_save_load_preserves_search_request(self):
        requested = self.configure_auto()
        with tempfile.TemporaryDirectory() as folder:
            path = str(Path(folder) / "auto_setup.json")
            with patch.object(main.filedialog, "asksaveasfilename", return_value=path):
                self.app.on_save_config()
            payload = json.loads(Path(path).read_text(encoding="utf-8"))
            self.assertEqual(payload["configuration"], asdict(requested))
            self.app.inputs["oxidizer_flow_mode"].set("manual")
            self.app.inputs["oxidizer_flow_min_g_s"].set("2")
            self.app.inputs["oxidizer_flow_max_g_s"].set("3")
            with patch.object(main.filedialog, "askopenfilename", return_value=path), \
                 patch.object(main.messagebox, "showerror") as error:
                self.app.on_load_config()
            error.assert_not_called()
        self.assertEqual(asdict(self.app._make_config()), asdict(requested))
        self.assertEqual(self.app.flow_auto.winfo_manager(), "pack")
        self.assertEqual(self.app.flow_manual.winfo_manager(), "")
        self.assertIn("Optimize & run", self.app.run_btn.cget("text"))

    def test_auto_export_separates_requested_seed_resolved_flow_and_search_report(self):
        requested = self.configure_auto()
        resolved, source, report = self.accept_auto_fixture(requested)
        # An unrelated edit must not replace the saved run's request or bounds.
        self.app.inputs["oxidizer_flow_max_g_s"].set("999")
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "auto_result.csv"
            with patch.object(main.filedialog, "asksaveasfilename", return_value=str(path)), \
                 patch.object(main.messagebox, "showerror") as error:
                self.app.on_export_csv()
            error.assert_not_called()
            metadata = json.loads(path.with_suffix(".metadata.json").read_text(encoding="utf-8"))
            exported = pd.read_csv(path)
        self.assertEqual(metadata["requested_configuration"], asdict(requested))
        self.assertEqual(metadata["configuration"], asdict(resolved))
        self.assertEqual(metadata["requested_configuration"]["mdot_ox_g_s"], 100.)
        self.assertEqual(metadata["configuration"]["mdot_ox_g_s"], 157.35)
        self.assertEqual(metadata["oxidizer_optimization"], report)
        self.assertEqual(metadata["data_attributes"]["oxidizer_optimization"], report)
        self.assertEqual(metadata["data_attributes"]["requested_configuration"], asdict(requested))
        np.testing.assert_array_equal(exported.mdot_ox_g_s, source.mdot_ox_g_s)

    def test_auto_worker_routes_optimizer_and_uses_resolved_config(self):
        requested = self.configure_auto()
        response = self.auto_fixture(requested)
        resolved = response[0]
        # The UI worker itself must capture the submitted request in the result.
        response[1].attrs.pop("requested_configuration")
        with patch.object(main, "optimize_oxidizer_flow", return_value=response) as optimizer, \
             patch.object(sim, "run_two_pass") as manual, \
             patch.object(sim, "find_cea_opt_of_for_pc", return_value=2.25) as reference, \
             patch.object(main.messagebox, "showerror") as error:
            self.app.on_run()
            self.wait_for_worker()
        error.assert_not_called()
        manual.assert_not_called()
        optimizer.assert_called_once()
        args, kwargs = optimizer.call_args
        self.assertEqual(asdict(args[0]), asdict(requested))
        self.assertEqual(args[1:], (40.5, 260.75))
        self.assertTrue(callable(kwargs["progress"]))
        self.assertTrue(callable(kwargs["cancelled"]))
        reference.assert_called_once()
        self.assertEqual(asdict(reference.call_args.args[0]), asdict(resolved))
        self.assertEqual(asdict(self.app.result_config), asdict(resolved))
        self.assertEqual(self.app.result_metadata["requested_configuration"], asdict(requested))
        self.assertEqual(self.app.result_metadata["oxidizer_optimization"], response[4])
        self.assertEqual(self.app._opt_of, 2.25)
        self.assertNotIn("Inputs changed", self.app.result_status.get())
        self.assertEqual(len(self.app.history), 1)

    def test_auto_worker_cancel_preserves_previous_result_and_history(self):
        previous_df, previous_cfg = self.accept_fixture()
        previous_metadata = json.dumps(self.app.result_metadata, sort_keys=True)
        previous_id = self.app.active_run_id
        self.configure_auto()
        started = threading.Event()
        completed = threading.Event()

        def blocked_optimizer(cfg, lower, upper, progress=None, cancelled=None):
            started.set()
            try:
                deadline = time.monotonic() + 3
                while time.monotonic() < deadline:
                    if cancelled():
                        raise sim.SimulationCancelled("Optimization cancelled")
                    time.sleep(.005)
                raise RuntimeError("Cancellation was not received")
            finally:
                completed.set()

        with patch.object(main, "optimize_oxidizer_flow", side_effect=blocked_optimizer) as optimizer, \
             patch.object(sim, "run_two_pass") as manual, \
             patch.object(sim, "find_cea_opt_of_for_pc") as reference, \
             patch.object(main.messagebox, "showerror") as error:
            self.app.on_run()
            self.assertTrue(started.wait(1), "Optimization worker did not start")
            self.assertTrue(self.app._busy)
            self.app.on_cancel()
            self.wait_for_worker()
        self.assertTrue(completed.is_set())
        optimizer.assert_called_once()
        manual.assert_not_called()
        reference.assert_not_called()
        error.assert_not_called()
        self.assertEqual(self.app.active_run_id, previous_id)
        self.assertEqual(asdict(self.app.result_config), asdict(previous_cfg))
        self.assertEqual(json.dumps(self.app.result_metadata, sort_keys=True), previous_metadata)
        pd.testing.assert_frame_equal(self.app.df, previous_df)
        self.assertEqual(len(self.app.history), 1)
        self.assertIn("previous result retained", self.app.prog_lbl.cget("text"))
        self.assertEqual(str(self.app.run_btn.cget("state")), "normal")
        self.assertEqual(str(self.app.export_csv_btn.cget("state")), "normal")
        self.assertEqual(str(self.app.cancel_btn.cget("state")), "disabled")

    def test_nozzle_modes_ignore_invalid_inactive_fields(self):
        self.app.inputs["throat_d_mm"].set("invalid hidden diameter")
        automatic = self.configure_auto_nozzle()
        sim.validate_config(automatic)
        self.assertEqual(automatic.throat_d_mm, 12.)
        self.assertEqual(self.app.nozzle_auto.winfo_manager(), "pack")
        self.assertEqual(self.app.nozzle_manual.winfo_manager(), "")
        self.validate_now()
        self.assertIsNone(self.app._validation_error)
        self.assertIn("Size nozzle & run", self.app.run_btn.cget("text"))

        self.app.inputs["nozzle_mode"].set("manual")
        self.app.inputs["throat_d_mm"].set("11.75")
        self.app.inputs["chamber_pressure_limit_bar"].set("nan")
        manual = self.app._make_config()
        sim.validate_config(manual)
        self.assertEqual(manual.throat_d_mm, 11.75)
        self.assertEqual(self.app.nozzle_manual.winfo_manager(), "pack")
        self.assertEqual(self.app.nozzle_auto.winfo_manager(), "")
        self.accept_fixture()
        self.app.inputs["chamber_pressure_limit_bar"].set("-inf")
        self.assertNotIn("Inputs changed", self.app.result_status.get())
        self.validate_now()
        self.assertIsNone(self.app._validation_error)

    def test_invalid_pressure_limit_reveals_nozzle_stage_without_starting_worker(self):
        self.configure_auto_nozzle()
        field = "chamber_pressure_limit_bar"
        entry = self.app.input_entries[field]
        for limit in ("", "nan", "inf", "0", "-1", "1.01325", "1"):
            with self.subTest(limit=limit):
                self.app.inputs[field].set(limit)
                self.app._select_stage("geometry")
                self.validate_now()
                self.assertIsNotNone(self.app._validation_error)
                with patch.object(main.messagebox, "showerror") as error, \
                     patch.object(main, "run_with_nozzle_sizing") as sizing, \
                     patch.object(entry, "focus_set") as focus:
                    self.app.on_run()
                error.assert_called_once()
                sizing.assert_not_called()
                focus.assert_called_once()
                self.assertEqual(self.app._stage, "nozzle")
                self.assertEqual(self.app.setup_tabs.select(), str(self.app.setup_pages["nozzle"]))
                self.assertEqual(entry.cget("style"), "Error.TEntry")
                self.assertFalse(self.app._busy)

    def test_resolved_nozzle_throat_is_current_until_request_changes(self):
        requested = self.configure_auto_nozzle()
        resolved, _, _ = self.accept_nozzle_fixture(requested)
        self.assertNotEqual(resolved.throat_d_mm, requested.throat_d_mm)
        self.assertEqual(self.app.result_config.throat_d_mm, 14.375)
        self.assertNotIn("Inputs changed", self.app.result_status.get())
        self.app.inputs["throat_d_mm"].set("invalid hidden diameter")
        self.assertNotIn("Inputs changed", self.app.result_status.get())
        for field, changed, original in (
            ("chamber_pressure_limit_bar", "25", "22.5"),
            ("core_d_mm", "32", str(requested.core_d_mm)),
            ("mdot_ox_g_s", "175", str(requested.mdot_ox_g_s)),
        ):
            with self.subTest(field=field):
                self.app.inputs[field].set(changed)
                self.assertIn("Inputs changed", self.app.result_status.get())
                self.app.inputs[field].set(original)
                self.assertNotIn("Inputs changed", self.app.result_status.get())

    def test_sized_nozzle_history_restores_request_without_changing_resolved_result(self):
        requested = self.configure_auto_nozzle()
        resolved, source, report = self.accept_nozzle_fixture(requested)
        sized_id = self.app.active_run_id
        self.app.inputs["nozzle_mode"].set("manual")
        self.app.inputs["throat_d_mm"].set("10")
        self.accept_fixture()
        self.app._load_history_record(sized_id)
        self.assertEqual(self.app.inputs["nozzle_mode"].get(), "manual")
        self.assertEqual(asdict(self.app.result_config), asdict(resolved))
        self.assertEqual(self.app.result_metadata["nozzle_sizing"], report)
        self.assertIn("Inputs changed", self.app.result_status.get())
        self.app.compare_tree.selection_set(str(sized_id))
        self.app._restore_result_inputs()
        self.assertEqual(asdict(self.app._make_config()), asdict(requested))
        self.assertEqual(asdict(self.app.result_config), asdict(resolved))
        self.assertEqual(self.app.nozzle_auto.winfo_manager(), "pack")
        self.assertIn("Size nozzle & run", self.app.run_btn.cget("text"))
        self.assertNotIn("Inputs changed", self.app.result_status.get())
        self.assertEqual(len(self.app.history), 2)
        pd.testing.assert_frame_equal(self.app.df, source)

    def test_pressure_limit_setup_roundtrip_keeps_both_automatic_modes(self):
        self.configure_auto()
        requested = self.configure_auto_nozzle()
        with tempfile.TemporaryDirectory() as folder:
            path = str(Path(folder) / "both_auto.json")
            with patch.object(main.filedialog, "asksaveasfilename", return_value=path):
                self.app.on_save_config()
            self.assertEqual(json.loads(Path(path).read_text(encoding="utf-8"))["configuration"],
                             asdict(requested))
            self.app.inputs["nozzle_mode"].set("manual")
            self.app.inputs["oxidizer_flow_mode"].set("manual")
            self.app.inputs["chamber_pressure_limit_bar"].set("40")
            with patch.object(main.filedialog, "askopenfilename", return_value=path), \
                 patch.object(main.messagebox, "showerror") as error:
                self.app.on_load_config()
            error.assert_not_called()
        self.assertEqual(asdict(self.app._make_config()), asdict(requested))
        self.assertEqual(self.app.nozzle_auto.winfo_manager(), "pack")
        self.assertEqual(self.app.flow_auto.winfo_manager(), "pack")
        self.assertIn("Optimize & run", self.app.run_btn.cget("text"))

    def test_old_setup_without_nozzle_fields_loads_as_manual_throat(self):
        old_values = asdict(self.app._make_config())
        old_values.pop("nozzle_mode")
        old_values.pop("chamber_pressure_limit_bar")
        old_values["throat_d_mm"] = 11.25
        self.configure_auto_nozzle()
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "older_setup.json"
            path.write_text(json.dumps({"schema": "hyforge.setup", "schema_version": 1,
                                       "configuration": old_values}), encoding="utf-8")
            with patch.object(main.filedialog, "askopenfilename", return_value=str(path)), \
                 patch.object(main.messagebox, "showerror") as error:
                self.app.on_load_config()
            error.assert_not_called()
        restored = self.app._make_config()
        self.assertEqual(restored.nozzle_mode, "manual")
        self.assertEqual(restored.throat_d_mm, 11.25)
        self.assertEqual(self.app.nozzle_manual.winfo_manager(), "pack")
        self.assertIn("Run analysis", self.app.run_btn.cget("text"))

    def test_sized_nozzle_export_keeps_requested_and_resolved_both_auto_configuration(self):
        self.configure_auto()
        requested = self.configure_auto_nozzle()
        resolved, source, report = self.accept_nozzle_fixture(requested)
        self.app.inputs["chamber_pressure_limit_bar"].set("40")
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "sized.csv"
            with patch.object(main.filedialog, "asksaveasfilename", return_value=str(path)):
                self.app.on_export_csv()
            metadata = json.loads(path.with_suffix(".metadata.json").read_text(encoding="utf-8"))
        self.assertEqual(metadata["requested_configuration"], asdict(requested))
        self.assertEqual(metadata["configuration"], asdict(resolved))
        self.assertEqual(metadata["configuration"]["throat_d_mm"], 14.375)
        self.assertEqual(metadata["configuration"]["mdot_ox_g_s"], 157.35)
        self.assertEqual(metadata["requested_configuration"]["throat_d_mm"], 12.)
        self.assertEqual(metadata["requested_configuration"]["mdot_ox_g_s"], 100.)
        self.assertEqual(metadata["nozzle_sizing"], report)
        self.assertEqual(metadata["oxidizer_optimization"], source.attrs["oxidizer_optimization"])
        self.assertEqual(metadata["data_attributes"]["nozzle_sizing"], report)

    def test_pressure_limit_worker_routes_sizing_or_joint_optimizer(self):
        for flow_mode in ("manual", "auto"):
            with self.subTest(flow_mode=flow_mode):
                if flow_mode == "auto":
                    self.configure_auto()
                requested = self.configure_auto_nozzle()
                response = self.nozzle_fixture(requested)
                response[1].attrs.pop("requested_configuration")
                with patch.object(main, "run_with_nozzle_sizing", return_value=response) as sizing, \
                     patch.object(main, "optimize_oxidizer_flow", return_value=response) as optimizer, \
                     patch.object(sim, "run_two_pass") as manual, \
                     patch.object(sim, "find_cea_opt_of_for_pc", return_value=2.25) as reference, \
                     patch.object(main.messagebox, "showerror") as error:
                    self.app.on_run()
                    self.wait_for_worker()
                error.assert_not_called()
                manual.assert_not_called()
                selected, unused = (sizing, optimizer) if flow_mode == "manual" else (optimizer, sizing)
                selected.assert_called_once()
                unused.assert_not_called()
                self.assertEqual(asdict(selected.call_args.args[0]), asdict(requested))
                self.assertTrue(callable(selected.call_args.kwargs["cancelled"]))
                self.assertTrue(callable(selected.call_args.kwargs["progress"]))
                reference.assert_called_once()
                self.assertEqual(asdict(reference.call_args.args[0]), asdict(response[0]))
                self.assertEqual(asdict(self.app.result_config), asdict(response[0]))
                self.assertEqual(self.app.result_metadata["nozzle_sizing"], response[4])
                self.assertEqual(self.app.result_metadata["requested_configuration"], asdict(requested))
                self.assertNotIn("Inputs changed", self.app.result_status.get())

    def test_nozzle_sizing_cancel_preserves_previous_result_and_history(self):
        previous_df, previous_cfg = self.accept_fixture()
        previous_id = self.app.active_run_id
        previous_metadata = json.dumps(self.app.result_metadata, sort_keys=True)
        self.configure_auto_nozzle()
        started = threading.Event()
        completed = threading.Event()

        def blocked_sizing(cfg, progress=None, cancelled=None):
            started.set()
            try:
                deadline = time.monotonic() + 3
                while time.monotonic() < deadline:
                    if cancelled():
                        raise sim.SimulationCancelled("Nozzle sizing cancelled")
                    time.sleep(.005)
                raise RuntimeError("Cancellation was not received")
            finally:
                completed.set()

        with patch.object(main, "run_with_nozzle_sizing", side_effect=blocked_sizing) as sizing, \
             patch.object(sim, "run_two_pass") as manual, \
             patch.object(sim, "find_cea_opt_of_for_pc") as reference, \
             patch.object(main.messagebox, "showerror") as error:
            self.app.on_run()
            self.assertTrue(started.wait(1), "Sizing worker did not start")
            self.app.on_cancel()
            self.wait_for_worker()
        self.assertTrue(completed.is_set())
        sizing.assert_called_once()
        manual.assert_not_called()
        reference.assert_not_called()
        error.assert_not_called()
        self.assertEqual(self.app.active_run_id, previous_id)
        self.assertEqual(asdict(self.app.result_config), asdict(previous_cfg))
        self.assertEqual(json.dumps(self.app.result_metadata, sort_keys=True), previous_metadata)
        pd.testing.assert_frame_equal(self.app.df, previous_df)
        self.assertEqual(len(self.app.history), 1)
        self.assertIn("previous result retained", self.app.prog_lbl.cget("text"))
        self.assertIn("Edit setup", self.app.run_btn.cget("text"))
        self.app.run_btn.invoke()
        self.root.update()
        self.assertIn("Size nozzle & run", self.app.run_btn.cget("text"))
        self.assertEqual(str(self.app.export_csv_btn.cget("state")), "normal")

    def test_worker_cancel_restores_controls_via_queue(self):
        def blocked_run(cfg, progress=None, cancelled=None):
            deadline = time.monotonic() + 2
            while time.monotonic() < deadline:
                if cancelled():
                    raise sim.SimulationCancelled()
                time.sleep(.005)
            raise RuntimeError("Cancellation was not received")
        with patch.object(sim, "run_two_pass", side_effect=blocked_run):
            self.app.on_run()
            self.assertTrue(self.app._busy)
            self.app.on_cancel()
            deadline = time.monotonic() + 2
            while self.app._busy and time.monotonic() < deadline:
                self.root.update()
                time.sleep(.01)
            self.assertFalse(self.app._busy)
            self.assertNotEqual(str(self.app.run_btn.cget("state")), "disabled")


if __name__ == "__main__":
    unittest.main()
