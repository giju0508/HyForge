"""Native navigation integration checks without thermochemistry calls."""
from dataclasses import replace
import tkinter as tk
from tkinter import ttk
import unittest

import pandas as pd

import main
from ui_navigation import RESULT_PAGES


class NavigationTests(unittest.TestCase):
    def setUp(self):
        self.root = tk.Tk()
        self.root.withdraw()
        self.root.geometry("1180x720")
        main.apply_modern_style(self.root)
        self.app = main.HyForgeApp(self.root)
        self.root.update_idletasks()

    def tearDown(self):
        self.app._close()

    def assert_selected(self, key):
        self.assertEqual(self.app._active_navigation, key)
        active = [name for name, button in self.app.nav_buttons.items()
                  if button.cget("style") == "NavActive.TButton"]
        self.assertEqual(active, [key])

    def test_stage_result_and_queued_changes_have_one_current_selection(self):
        for key in self.app.stage_specs:
            self.app._select_stage(key)
            self.root.update()
            self.assert_selected(key)
            self.assertEqual(self.app._stage, key)
            self.assertEqual(self.app.tabs.select(), str(self.app.tab_design))
        for key, title in RESULT_PAGES.items():
            self.app._select_result(key)
            self.root.update()
            self.assert_selected(key)
            self.assertEqual(self.app.workspace_title.get(), title)
            self.assertFalse(self.app._input_visible)
            self.assertNotIn(str(self.app.left), tuple(map(str, self.app.panes.panes())))
            self.assertEqual(self.app.input_toggle.winfo_manager(), "")
        # Old virtual events are queued, but the last real selection wins.
        self.app._select_stage("fuel")
        self.app._select_result("summary")
        self.app._select_stage("nozzle")
        self.root.update()
        self.assert_selected("nozzle")
        self.app.tabs.select(self.app.tab_model)
        self.root.update()
        self.assert_selected("model")
        self.app.tabs.select(self.app.tab_design)
        self.root.update()
        self.assert_selected("nozzle")
        self.assertEqual(self.app._stage, "nozzle")
        self.assertTrue(self.app._input_visible)
        self.assertEqual(self.app.input_toggle.winfo_manager(), "pack")

    def test_results_hide_inspector_and_setup_reopens_it_with_edits(self):
        self.app._select_stage("fuel")
        self.app.inputs["fuel_L_mm"].set("185")
        for key in RESULT_PAGES:
            self.app._select_result(key)
            self.root.update()
            self.assertFalse(self.app._input_visible)
        self.app._select_stage("operating")
        self.assertTrue(self.app._input_visible)
        self.assert_selected("operating")
        self.assertEqual(self.app.inputs["fuel_L_mm"].get(), "185")
        self.assertEqual(str(self.app.tabs.cget("style")), "App.TNotebook")
        self.assertEqual(ttk.Style(self.root).layout("App.TNotebook.Tab"), [("null", {"sticky": "nswe"})])

    def test_resolved_operating_point_and_modes_ignore_live_edits(self):
        cfg = replace(self.app._make_config(), mdot_ox_g_s=168.75, throat_d_mm=12.,
                      oxidizer_flow_mode="auto", nozzle_mode="pressure_limit",
                      chamber_pressure_limit_bar=24.)
        frame = pd.DataFrame({"t_s": [0., 1.]})
        self.app._update_operating_point(frame, cfg, 4.)
        self.assertEqual(self.app.operating_values["flow"].get(), "168.75 g/s")
        self.assertEqual(self.app.operating_values["throat"].get(), "12 mm")
        self.assertEqual(self.app.operating_values["exit"].get(), "24 mm")
        self.assertEqual(self.app.operating_values["expansion"].get(), "4")
        self.assertIn("Auto O/F", self.app.operating_modes["flow"].get())
        self.assertIn("Auto Pc", self.app.operating_modes["throat"].get())
        self.app.inputs["mdot_ox_g_s"].set("250")
        self.app.inputs["throat_d_mm"].set("20")
        self.assertEqual(self.app.operating_values["flow"].get(), "168.75 g/s")
        self.assertEqual(self.app.operating_values["exit"].get(), "24 mm")
        manual = replace(cfg, oxidizer_flow_mode="manual", nozzle_mode="manual")
        self.app._update_operating_point(frame, manual, 4.)
        self.assertIn("Manual flow", self.app.operating_modes["flow"].get())
        self.assertEqual(self.app.operating_modes["throat"].get(), "Manual throat")
        for reference, label in (("liquid_nbp", "N₂O liquid (NBP)"), ("gas_298", "N₂O gas")):
            nitrous = replace(manual, oxidizer_key="n2o", n2o_reference=reference)
            self.app._update_operating_point(frame, nitrous, 4.)
            self.assertIn(label, self.app.operating_modes["flow"].get())
        self.app._update_operating_point(None, None, None)
        self.assertEqual(self.app.operating_values["exit"].get(), "—")

    def test_keyboard_focus_reveals_last_item_in_a_short_rail(self):
        self.root.attributes("-alpha", 0)
        self.root.geometry("1180x400+10000+10000")
        self.root.deiconify()
        self.root.update()
        scroll = self.app.navigation_scroll
        self.assertGreater(scroll.inner.winfo_height(), scroll.canvas.winfo_height())
        scroll.canvas.yview_moveto(0)
        last = self.app.result_buttons["model"]
        last.focus_force()
        self.root.update()
        self.assertGreater(scroll.canvas.yview()[0], 0)
        self.assertGreaterEqual(last.winfo_rooty(), scroll.canvas.winfo_rooty())
        self.assertLessEqual(last.winfo_rooty() + last.winfo_height(),
                             scroll.canvas.winfo_rooty() + scroll.canvas.winfo_height())
        last.invoke()
        self.root.update()
        self.assert_selected("model")

    def test_pressure_limit_uses_selected_result_snapshot(self):
        cfg = self.app._make_config()
        self.app.result_config = replace(cfg, nozzle_mode="pressure_limit", chamber_pressure_limit_bar=24.)
        self.app.df = pd.DataFrame({"t_s": [0., 1.], "F_N": [250., 230.], "Pc_bar": [20., 18.]})
        self.app._render_dashboard()
        pressure_axis = self.app._dashboard_canvas.figure.axes[1]
        cap_line = pressure_axis.lines[1]
        self.assertEqual(list(cap_line.get_ydata()), [24., 24.])
        self.assertEqual(cap_line.get_linestyle(), "--")
        self.assertGreater(pressure_axis.get_ylim()[1], 24.)
        self.app._suspend_changes = True  # This small plot fixture has no history record.
        self.app.inputs["chamber_pressure_limit_bar"].set("30")
        self.app._suspend_changes = False
        self.assertEqual(list(cap_line.get_ydata()), [24., 24.])
        self.app.result_config = cfg
        self.app._render_dashboard()
        self.assertEqual(len(self.app._dashboard_canvas.figure.axes[1].lines), 1)


if __name__ == "__main__":
    unittest.main()
