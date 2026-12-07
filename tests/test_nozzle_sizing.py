from dataclasses import asdict, replace
import json
import math
import unittest
from unittest.mock import patch

import numpy as np
import pandas as pd

import calculation as sim
import flow_optimizer
import nozzle_sizing as sizing


def config(**changes):
    values = dict(mdot_ox_g_s=100., fuel_od_mm=60., fuel_L_mm=400.,
                  core_type="single", core_d_mm=20., throat_d_mm=12.,
                  burn_time_s=3., dt_s=.1, nozzle_mode="pressure_limit",
                  chamber_pressure_limit_bar=20., fuel_reg_a_mm_s=1., fuel_reg_n=0.)
    values.update(changes)
    return sim.SimConfig(**values)


class ConstantCEA:
    """Analytic c*=1600 m/s oracle exercised through the complete solver."""
    def __init__(self):
        self._hyforge_cache = {}

    def get_Cstar(self, **_):
        return 1600.

    def get_Throat_PcOvPe(self, **_):
        return 1.8

    def get_eps_at_PcOvPe(self, **_):
        return 2.

    def get_PcOvPe(self, **_):
        return 2.

    def get_PambCf(self, **_):
        return 1.6, 1.4, "analytic fixture"


class NozzleSizingTests(unittest.TestCase):
    def test_peak_sizing_matches_analytic_end_state_not_mean_or_initial(self):
        cfg = config()
        original = asdict(cfg)
        with patch.object(sim, "make_cea", side_effect=lambda _: ConstantCEA()):
            resolved, frame, _, _, report = sizing.run_with_nozzle_sizing(cfg)
        radius_final_m = (cfg.core_d_mm/2 + cfg.burn_time_s*cfg.fuel_reg_a_mm_s)*.001
        mdot_fuel = cfg.fuel_rho_kg_m3*.001*(2*math.pi*radius_final_m)*(cfg.fuel_L_mm*.001)
        required_area = (cfg.mdot_ox_g_s*.001+mdot_fuel)*1600/(cfg.chamber_pressure_limit_bar*1e5)
        expected_diameter = 2*math.sqrt(required_area*(1+sizing.AREA_MARGIN_FRACTION)/math.pi)*1000
        self.assertEqual(asdict(cfg), original)
        self.assertAlmostEqual(resolved.throat_d_mm, expected_diameter, places=8)
        self.assertAlmostEqual(float(frame.Pc_bar.max()), cfg.chamber_pressure_limit_bar/(1+sizing.AREA_MARGIN_FRACTION), places=7)
        self.assertLess(frame.Pc_bar.iloc[0], frame.Pc_bar.iloc[-1])
        self.assertLess(frame.Pc_bar.mean(), report["verified_peak_pressure_bar"])
        self.assertLessEqual(report["verified_peak_pressure_bar"], cfg.chamber_pressure_limit_bar)
        self.assertEqual(frame.t_s.iloc[-1], cfg.burn_time_s)
        self.assertEqual(frame.attrs["config"], asdict(resolved))
        self.assertEqual(frame.attrs["nozzle_sizing"], report)
        json.dumps(report, allow_nan=False)

    def test_design_is_independent_of_output_dt_and_hidden_manual_seed(self):
        first = config(dt_s=10., throat_d_mm=float("nan"))
        second = replace(first, dt_s=.013, throat_d_mm=90.)
        with patch.object(sim, "make_cea", side_effect=lambda _: ConstantCEA()):
            a = sizing.run_with_nozzle_sizing(first)
            b = sizing.run_with_nozzle_sizing(second)
        self.assertAlmostEqual(a[0].throat_d_mm, b[0].throat_d_mm, places=10)
        self.assertEqual(a[4]["history_sample_count"], b[4]["history_sample_count"])
        self.assertLessEqual(max(a[1].Pc_bar.max(), b[1].Pc_bar.max()), 20.)

    def test_multiport_merger_peak_between_time_samples_is_sized_and_verified(self):
        cfg = config(core_type="multiport", core_d_mm=10., port_count=6,
                     port_ring_radius_mm=11., burn_time_s=2.73, dt_s=.7)
        with patch.object(sim, "make_cea", side_effect=lambda _: ConstantCEA()):
            resolved, frame, _, _, report = sizing.run_with_nozzle_sizing(cfg)
            fine, _, _ = sim.run_two_pass(replace(resolved, nozzle_mode="manual", dt_s=.002))
        # Neighbouring circles first meet at radius 5.5 mm. The cusp in burning
        # perimeter occurs between the uniform output samples for this burn.
        self.assertAlmostEqual(report["limiting_regression_mm"], .5, places=7)
        self.assertLessEqual(float(fine.Pc_bar.max()), cfg.chamber_pressure_limit_bar)
        self.assertGreater(report["predicted_peak_pressure_bar"], float(frame.Pc_bar.max()))
        self.assertGreater(report["predicted_peak_pressure_bar"], float(fine.Pc_bar.iloc[-1]))

    def test_manual_wrapper_preserves_numeric_api_and_ignores_unused_cap(self):
        cfg = config(nozzle_mode="manual", chamber_pressure_limit_bar=float("nan"))
        with patch.object(sim, "make_cea", side_effect=lambda _: ConstantCEA()):
            resolved, frame, initial, average, report = sizing.run_with_nozzle_sizing(cfg)
            direct, direct_initial, direct_average = sim.run_two_pass(cfg)
        self.assertIsNone(report)
        self.assertEqual(resolved.throat_d_mm, cfg.throat_d_mm)
        pd.testing.assert_frame_equal(frame, direct)
        self.assertEqual((initial, average), (direct_initial, direct_average))
        self.assertNotIn("nozzle_sizing", frame.attrs)

    def test_invalid_pressure_modes_and_unusable_choking_are_rejected(self):
        for changes in (dict(nozzle_mode="unknown"), dict(chamber_pressure_limit_bar=float("nan")),
                        dict(chamber_pressure_limit_bar=float("inf")), dict(chamber_pressure_limit_bar=0.),
                        dict(chamber_pressure_limit_bar=1.01325)):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                sizing.run_with_nozzle_sizing(config(**changes))
        with patch.object(sim, "make_cea", side_effect=lambda _: ConstantCEA()):
            with self.assertRaisesRegex(sim.SimulationError, "choked"):
                sizing.run_with_nozzle_sizing(config(chamber_pressure_limit_bar=1.1))

    def test_early_burnout_and_partial_verification_do_not_return_designs(self):
        with patch.object(sim, "run_two_pass") as run:
            with self.assertRaisesRegex(sim.SimulationError, "grain burns out"):
                sizing.run_with_nozzle_sizing(config(fuel_od_mm=22., core_d_mm=20.))
            run.assert_not_called()
        original_run = sim.run_two_pass
        def partial(*args, **kwargs):
            frame, initial, average = original_run(*args, **kwargs)
            frame = frame.iloc[:-1].copy()
            frame.attrs["termination_reason"] = "combustion_model_limit"
            return frame, initial, average
        with patch.object(sim, "make_cea", side_effect=lambda _: ConstantCEA()), patch.object(sim, "run_two_pass", side_effect=partial):
            with self.assertRaisesRegex(sim.SimulationError, "full requested burn"):
                sizing.run_with_nozzle_sizing(config())

    def test_cancellation_before_and_inside_sizing_propagates(self):
        with patch.object(sim, "run_two_pass") as run:
            with self.assertRaises(sim.SimulationCancelled):
                sizing.run_with_nozzle_sizing(config(), cancelled=lambda: True)
            run.assert_not_called()
        checks = []
        def cancelled():
            checks.append(1)
            return len(checks) > 30
        with patch.object(sim, "make_cea", side_effect=lambda _: ConstantCEA()), patch.object(sim, "run_two_pass") as run:
            with self.assertRaises(sim.SimulationCancelled):
                sizing.run_with_nozzle_sizing(config(), cancelled=cancelled)
            run.assert_not_called()

    def test_failed_pressure_verification_cannot_return_an_accepted_design(self):
        original_run = sim.run_two_pass
        def overshoot(*args, **kwargs):
            frame, initial, average = original_run(*args, **kwargs)
            frame["Pc_bar"] *= 1.05
            return frame, initial, average
        with patch.object(sim, "make_cea", side_effect=lambda _: ConstantCEA()), patch.object(sim, "run_two_pass", side_effect=overshoot):
            with self.assertRaisesRegex(sim.SimulationError, "exceeded the chamber-pressure limit"):
                sizing.run_with_nozzle_sizing(config())

    def test_joint_flow_search_sizes_every_candidate_and_returns_actual_throat(self):
        cfg = config(burn_time_s=.5, oxidizer_flow_mode="auto")
        with patch.object(sim, "make_cea", side_effect=lambda _: ConstantCEA()), patch.object(flow_optimizer, "MAX_EVALUATIONS", 18):
            resolved, frame, _, _, report = flow_optimizer.optimize_oxidizer_flow(cfg, 50., 160.)
        self.assertEqual(resolved.nozzle_mode, "pressure_limit")
        self.assertEqual(report["selected_throat_d_mm"], resolved.throat_d_mm)
        self.assertEqual(report["nozzle_sizing"], frame.attrs["nozzle_sizing"])
        self.assertTrue(report["nozzle_sizing"]["pressure_limit_satisfied"])
        self.assertLessEqual(float(frame.Pc_bar.max()), cfg.chamber_pressure_limit_bar)
        feasible = [entry for entry in report["evaluations"] if entry["feasible"]]
        self.assertGreater(len({entry["throat_d_mm"] for entry in feasible}), 5)
        self.assertTrue(all(entry["verified_peak_pressure_bar"] <= cfg.chamber_pressure_limit_bar for entry in feasible))
        self.assertEqual(frame.attrs["config"]["throat_d_mm"], resolved.throat_d_mm)

    def test_real_cea_cap_and_manual_direct_replay(self):
        cfg = config(core_d_mm=30., burn_time_s=.5, fuel_reg_a_mm_s=sim.FUEL_PRESETS["abs"].fuel_reg_a_mm_s,
                     fuel_reg_n=sim.FUEL_PRESETS["abs"].fuel_reg_n)
        resolved, frame, initial, average, report = sizing.run_with_nozzle_sizing(cfg)
        manual = replace(resolved, nozzle_mode="manual")
        replay, replay_initial, replay_average = sim.run_two_pass(manual)
        pd.testing.assert_frame_equal(frame, replay)
        self.assertEqual((initial, average), (replay_initial, replay_average))
        self.assertLessEqual(report["verified_peak_pressure_bar"], cfg.chamber_pressure_limit_bar)
        self.assertGreater(report["verified_peak_pressure_bar"], cfg.chamber_pressure_limit_bar*.995)


if __name__ == "__main__":
    unittest.main()
