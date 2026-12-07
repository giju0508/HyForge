from dataclasses import asdict, replace
import json
import math
import unittest
from unittest.mock import patch

import numpy as np
import pandas as pd

import calculation as sim
import flow_optimizer as optimizer


def config(**changes):
    values = dict(mdot_ox_g_s=100., fuel_od_mm=60., fuel_L_mm=400.,
                  core_type="single", core_d_mm=30., throat_d_mm=12.,
                  burn_time_s=1., dt_s=.1)
    values.update(changes)
    return sim.SimConfig(**values)


def fake_solver(objective, partial_above=None, early_above=None, captured=None):
    def run(cfg, progress=None, cancelled=None):
        if cancelled is not None and cancelled():
            raise sim.SimulationCancelled()
        flow = cfg.mdot_ox_g_s
        duration = cfg.burn_time_s
        termination = "duration_reached"
        if partial_above is not None and flow >= partial_above:
            termination = "combustion_model_limit"
        if early_above is not None and flow >= early_above:
            duration *= .8
            termination = "fuel_burnout"
        frame = pd.DataFrame({"t_s": [0., duration], "F_N": [flow, flow]})
        frame.attrs = {"termination_reason": termination, "warnings": ["original material warning"],
                       "test_score": objective(cfg), "test_flow": flow}
        if progress:
            progress(100, 100, "Fake candidate complete")
        if captured is not None:
            captured.append((cfg, frame))
        return frame, 3., 3.5
    return run


def fake_metrics(frame, cfg, eps):
    return {"effective_isp_s": frame.attrs["test_score"], "OF_min": 3., "OF_mean": 4., "OF_max": 5.}


class FlowOptimizerTests(unittest.TestCase):
    def test_bounded_search_uses_full_precision_best_snapshot_and_keeps_input(self):
        cfg = config()
        before = asdict(cfg)
        target = 47.123456789
        captured, progress_values = [], []
        run = fake_solver(lambda c: 250 - 30 * math.log(c.mdot_ox_g_s / target)**2, captured=captured)
        with patch.object(sim, "run_two_pass", side_effect=run), patch.object(sim, "summarize_metrics", side_effect=fake_metrics):
            resolved, df, start, average, report = optimizer.optimize_oxidizer_flow(
                cfg, 10, 200, progress=lambda value, total, phase: progress_values.append(value))
        self.assertEqual(asdict(cfg), before)
        self.assertLess(abs(resolved.mdot_ox_g_s / target - 1), 2e-4)
        self.assertEqual((start, average), (3., 3.5))
        self.assertEqual(report["evaluation_count"], len(captured))
        self.assertLessEqual(len(captured), optimizer.MAX_EVALUATIONS)
        self.assertTrue(all(10 <= c.mdot_ox_g_s <= 200 for c, _ in captured))
        winner = next(frame for candidate, frame in captured if candidate.mdot_ox_g_s == resolved.mdot_ox_g_s)
        self.assertIs(df, winner)
        self.assertEqual(resolved.mdot_ox_g_s, df.attrs["test_flow"])
        self.assertEqual(report["selected_flow_g_s"], resolved.mdot_ox_g_s)
        self.assertEqual(resolved.oxidizer_flow_mode, "auto")
        self.assertEqual((resolved.oxidizer_flow_min_g_s, resolved.oxidizer_flow_max_g_s), (10., 200.))
        self.assertEqual(df.attrs["config"], asdict(resolved))
        self.assertIn("budget_limited", report)
        self.assertTrue(report["refinements"])
        self.assertIn("success", report["refinements"][0])
        self.assertIn("original material warning", df.attrs["warnings"])
        self.assertEqual(df.attrs["oxidizer_optimization"], report)
        self.assertEqual(progress_values[-1], 100)
        self.assertTrue(all(a <= b for a, b in zip(progress_values, progress_values[1:])))
        json.dumps(report, allow_nan=False)

    def test_partial_and_early_burnout_cannot_win_by_high_score(self):
        for limits in ({"partial_above": 60.}, {"early_above": 60.}):
            with self.subTest(limits=limits):
                run = fake_solver(lambda c: 100 + c.mdot_ox_g_s, **limits)
                with patch.object(sim, "run_two_pass", side_effect=run), patch.object(sim, "summarize_metrics", side_effect=fake_metrics):
                    resolved, df, _, _, report = optimizer.optimize_oxidizer_flow(config(), 10, 100)
                self.assertLess(resolved.mdot_ox_g_s, 60.)
                self.assertEqual(df.t_s.iloc[-1], 1.)
                self.assertEqual(report["duration_coverage"], 1.)
                self.assertGreater(report["rejected_count"], 0)

    def test_no_feasible_candidate_has_useful_failure(self):
        with patch.object(sim, "run_two_pass", side_effect=sim.SimulationError("No choked-flow state")):
            with self.assertRaisesRegex(sim.SimulationError, "No feasible.*full requested.*No choked-flow"):
                optimizer.optimize_oxidizer_flow(config(), 10, 100)

    def test_invalid_bounds_fail_before_solver(self):
        with patch.object(sim, "run_two_pass") as run:
            for lower, upper in ((0, 100), (-1, 100), (10, 10), (100, 10), (10, math.inf), (math.nan, 100), (True, 10)):
                with self.subTest(lower=lower, upper=upper), self.assertRaises(ValueError):
                    optimizer.optimize_oxidizer_flow(config(), lower, upper)
            run.assert_not_called()

    def test_cancellation_before_and_during_search_propagates(self):
        with patch.object(sim, "run_two_pass") as run:
            with self.assertRaises(sim.SimulationCancelled):
                optimizer.optimize_oxidizer_flow(config(), 10, 100, cancelled=lambda: True)
            run.assert_not_called()
        calls = []
        run = fake_solver(lambda c: 200., captured=calls)
        with patch.object(sim, "run_two_pass", side_effect=run), patch.object(sim, "summarize_metrics", side_effect=fake_metrics):
            with self.assertRaises(sim.SimulationCancelled):
                optimizer.optimize_oxidizer_flow(config(), 10, 100, cancelled=lambda: len(calls) >= 2)
        self.assertEqual(len(calls), 2)

    def test_unexpected_solver_errors_are_not_hidden_as_bad_candidates(self):
        with patch.object(sim, "run_two_pass", side_effect=RuntimeError("programming defect")):
            with self.assertRaisesRegex(RuntimeError, "programming defect"):
                optimizer.optimize_oxidizer_flow(config(), 10, 100)

    def test_nonfinite_objective_is_rejected_and_report_stays_json_safe(self):
        run = fake_solver(lambda c: float("nan") if c.mdot_ox_g_s >= 60 else 200.)
        with patch.object(sim, "run_two_pass", side_effect=run), patch.object(sim, "summarize_metrics", side_effect=fake_metrics):
            _, _, _, _, report = optimizer.optimize_oxidizer_flow(config(), 10, 100)
        self.assertGreater(report["rejected_count"], 0)
        json.dumps(report, allow_nan=False)

    def test_flow_selection_depends_on_actual_grain_and_reports_bound_optimum(self):
        run = fake_solver(lambda c: 250 - 30 * math.log(c.mdot_ox_g_s / (2*c.core_d_mm))**2)
        with patch.object(sim, "run_two_pass", side_effect=run), patch.object(sim, "summarize_metrics", side_effect=fake_metrics):
            first = optimizer.optimize_oxidizer_flow(config(core_d_mm=20), 10, 100)
            second = optimizer.optimize_oxidizer_flow(config(core_d_mm=30), 10, 100)
        self.assertAlmostEqual(first[0].mdot_ox_g_s, 40., delta=.01)
        self.assertAlmostEqual(second[0].mdot_ox_g_s, 60., delta=.01)
        run = fake_solver(lambda c: 100 + c.mdot_ox_g_s)
        with patch.object(sim, "run_two_pass", side_effect=run), patch.object(sim, "summarize_metrics", side_effect=fake_metrics):
            resolved, _, _, _, report = optimizer.optimize_oxidizer_flow(config(), 10, 100)
        self.assertEqual(resolved.mdot_ox_g_s, 100.)
        self.assertEqual(report["boundary"], "upper")
        self.assertTrue(any("upper search bound" in note for note in report["warnings"]))

    def test_real_cea_selected_run_matches_direct_replay(self):
        cfg = config(burn_time_s=.2)
        resolved, frame, eps_start, eps_avg, report = optimizer.optimize_oxidizer_flow(cfg, 30., 180.)
        replay, replay_start, replay_avg = sim.run_two_pass(resolved)
        pd.testing.assert_frame_equal(frame, replay)
        self.assertEqual(eps_start, replay_start)
        self.assertEqual(eps_avg, replay_avg)
        self.assertEqual(frame.t_s.iloc[-1], cfg.burn_time_s)
        self.assertEqual(report["effective_isp_s"], sim.summarize_metrics(replay, resolved, replay_avg)["effective_isp_s"])
        self.assertEqual(cfg.mdot_ox_g_s, 100.)
        self.assertGreaterEqual(report["feasible_count"], 1)


if __name__ == "__main__":
    unittest.main()
