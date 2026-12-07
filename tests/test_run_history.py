import math
from dataclasses import FrozenInstanceError
from types import SimpleNamespace
import unittest

import numpy as np
import pandas as pd

from run_history import RunHistory


def sample():
    config = SimpleNamespace(fuel_key="abs", core_type="single", nested={"values": [1]})
    frame = pd.DataFrame({"t_s": [0.0, 1.0], "F_N": [20.0, 25.0]})
    frame.attrs = {"warnings": ["model note"], "config": {"core_d_mm": 20.0}, "termination_reason": "duration_reached"}
    metrics = {"F_mean_N": 22.5, "t_end_s": 1.0, "warnings": ["model note"], "termination_reason": "duration_reached"}
    return config, frame, metrics


class RunHistoryTests(unittest.TestCase):
    def test_source_changes_do_not_change_saved_result(self):
        cfg, df, metrics = sample()
        run = RunHistory().append(cfg, df, metrics, 3.2, optimum=5.1)
        cfg.fuel_key = "pla"
        cfg.nested["values"].append(2)
        df.loc[0, "F_N"] = 100.0
        df.attrs["warnings"].append("new note")
        df.attrs["config"]["core_d_mm"] = 40.0
        metrics["F_mean_N"] = 200.0
        metrics["warnings"].append("new warning")
        self.assertEqual(run.config.fuel_key, "abs")
        self.assertEqual(run.config.nested, {"values": [1]})
        self.assertEqual(run.dataframe.loc[0, "F_N"], 20.0)
        self.assertEqual(run.dataframe.attrs["warnings"], ["model note"])
        self.assertEqual(run.dataframe.attrs["config"]["core_d_mm"], 20.0)
        self.assertEqual(run.metrics["F_mean_N"], 22.5)
        self.assertEqual(run.metrics["warnings"], ["model note"])

    def test_exposed_objects_and_object_cells_are_independent(self):
        cfg, df, metrics = sample()
        df["extra"] = [{"values": [1]}, {"values": [2]}]
        run = RunHistory().append(cfg, df, metrics, 3.2)
        df.loc[0, "extra"]["values"].append(9)
        exposed = run.dataframe
        exposed.loc[0, "extra"]["values"].append(3)
        exposed.attrs["warnings"].clear()
        run.config.nested["values"].append(10)
        run.metrics["warnings"].clear()
        self.assertEqual(run.dataframe.loc[0, "extra"], {"values": [1]})
        self.assertEqual(run.dataframe.attrs["warnings"], ["model note"])
        self.assertEqual(run.config.nested, {"values": [1]})
        self.assertEqual(run.metrics["warnings"], ["model note"])
        with self.assertRaises(FrozenInstanceError):
            run.label = "Changed"

    def test_capacity_order_lookup_and_ids_after_clear(self):
        history = RunHistory()
        cfg, df, metrics = sample()
        for _ in range(8):
            history.append(cfg, df, metrics, 3.2)
        self.assertEqual(history.capacity, 6)
        self.assertEqual(len(history), 6)
        self.assertEqual([run.id for run in history.records], [3, 4, 5, 6, 7, 8])
        self.assertIsNone(history.get(1))
        self.assertIsNone(history.get("3"))
        self.assertIs(history.get(3), history.records[0])
        self.assertIsInstance(history.records, tuple)
        history.clear()
        self.assertEqual(history.records, ())
        self.assertIsNone(history.get(8))
        next_run = history.append(cfg, df, metrics, 3.2)
        self.assertEqual(next_run.id, 9)
        self.assertTrue(next_run.label.startswith("#9"))
        self.assertIsNotNone(next_run.created_at.tzinfo)

    def test_partial_status_and_diagnostics_are_preserved(self):
        cfg, df, metrics = sample()
        df.attrs.update(termination_reason="combustion_model_limit", model_limit_reason="Fuel flow vanishes", requested_end_time_s=5.0)
        metrics.update(termination_reason="combustion_model_limit", fuel_mass_used_ratio=0.997)
        run = RunHistory().append(cfg, df, metrics, 3.2)
        self.assertTrue(run.is_partial)
        self.assertEqual(run.termination_reason, "combustion_model_limit")
        self.assertEqual(run.scalar_metrics["termination_reason"], "combustion_model_limit")
        self.assertEqual(run.dataframe.attrs["model_limit_reason"], "Fuel flow vanishes")
        self.assertEqual(run.metrics["fuel_mass_used_ratio"], 0.997)
        self.assertEqual(run.dataframe.attrs["requested_end_time_s"], 5.0)
        metrics["termination_reason"] = "duration_reached"
        stale_summary = RunHistory().append(cfg, df, metrics, 3.2)
        self.assertTrue(stale_summary.is_partial)
        self.assertEqual(stale_summary.scalar_metrics["termination_reason"], "combustion_model_limit")

    def test_comparison_values_are_raw_safe_and_read_only(self):
        cfg, df, metrics = sample()
        metrics.update(effective_isp_s=np.float64(123.456789), port_count=np.int64(6), unavailable=float("nan"), inf=float("inf"), optional=None)
        run = RunHistory().append(cfg, df, metrics, 3.2)
        values = run.scalar_metrics
        self.assertEqual(values["effective_isp_s"], 123.456789)
        self.assertIsInstance(values["port_count"], int)
        self.assertIsNone(values["unavailable"])
        self.assertIsNone(values["inf"])
        self.assertIsNone(values["optional"])
        self.assertNotIn("warnings", values)
        self.assertTrue(math.isnan(run.metrics["unavailable"]))
        with self.assertRaises(TypeError):
            values["F_mean_N"] = 0

    def test_small_capacity_and_invalid_capacity(self):
        cfg, df, metrics = sample()
        history = RunHistory(capacity=1)
        history.append(cfg, df, metrics, 3.2)
        history.append(cfg, df, metrics, 3.2)
        self.assertEqual([r.id for r in history.records], [2])
        for capacity in (0, -1, 7, 2.5, True, "6"):
            with self.subTest(capacity=capacity), self.assertRaises(ValueError):
                RunHistory(capacity)


if __name__ == "__main__":
    unittest.main()
