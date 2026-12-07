"""Oxidizer card identity, reference-state metadata and cache separation."""
from dataclasses import asdict, replace
import json
import math
import re
import unittest
from unittest.mock import patch

import numpy as np
import pandas as pd

import calculation as sim
import flow_optimizer
from nozzle_sizing import run_with_nozzle_sizing
from oxidizer_data import OXIDIZER_PRESETS, N2O_REFERENCE_PRESETS, get_oxidizer_reference, regression_applicability_warning


def config(**changes):
    values = dict(mdot_ox_g_s=100., fuel_od_mm=60., fuel_L_mm=400.,
                  core_type="single", core_d_mm=30., throat_d_mm=12.,
                  burn_time_s=.2, dt_s=.05)
    values.update(changes)
    return sim.SimConfig(**values)


class OxidizerDataTests(unittest.TestCase):
    def test_registry_exactly_matches_installed_card_reference_values(self):
        from rocketcea.input_cards import oxCards
        presets = (OXIDIZER_PRESETS["gox"], OXIDIZER_PRESETS["lox"], *N2O_REFERENCE_PRESETS.values())
        for preset in presets:
            with self.subTest(card=preset.cea_name):
                card = " ".join(oxCards[preset.cea_name])
                enthalpy = float(re.search(r"h,cal\s*=\s*([-+\d.]+)", card).group(1))
                temperature = float(re.search(r"t\(k\)\s*=\s*([-+\d.]+)", card).group(1))
                self.assertEqual(preset.h_cal_per_mol, enthalpy)
                self.assertEqual(preset.temperature_K, temperature)
                self.assertTrue(preset.source_urls)
                json.dumps(asdict(preset), allow_nan=False)
        self.assertEqual(get_oxidizer_reference(config(oxidizer_key="n2o")).cea_name, "N2O_nbp")
        self.assertEqual(get_oxidizer_reference(config(oxidizer_key="n2o", n2o_reference="gas_298")).cea_name, "N2O")

    def test_invalid_active_selection_rejected_and_inactive_n2o_reference_ignored(self):
        for key in ("oxygen", "", None, []):
            with self.subTest(key=key), self.assertRaisesRegex(ValueError, "oxidizer_key"):
                sim.validate_config(config(oxidizer_key=key))
        for reference in ("room_temperature_liquid", None, []):
            with self.subTest(reference=reference), self.assertRaisesRegex(ValueError, "n2o_reference"):
                sim.validate_config(config(oxidizer_key="n2o", n2o_reference=reference))
        for key in ("gox", "lox"):
            sim.validate_config(config(oxidizer_key=key, n2o_reference="inactive garbage"))

    def test_applicability_warning_distinguishes_presets_and_custom_values(self):
        self.assertIsNone(regression_applicability_warning(config()))
        for key in ("lox", "n2o"):
            cfg = config(oxidizer_key=key)
            warning = regression_applicability_warning(cfg)
            self.assertIn("GOX-based", warning)
            self.assertIn("not validated", warning)
            custom = replace(cfg, fuel_key="custom")
            self.assertIn("user supplied", regression_applicability_warning(custom))
            self.assertNotIn("GOX-based", regression_applicability_warning(custom))
            self.assertEqual(custom.fuel_reg_a_mm_s, cfg.fuel_reg_a_mm_s)
            self.assertEqual(custom.fuel_reg_n, cfg.fuel_reg_n)

    def test_flow_search_preserves_active_oxidizer_and_reports_selected_state(self):
        cfg = config(oxidizer_key="n2o", n2o_reference="gas_298")
        seen = []
        def run(candidate, progress=None, cancelled=None):
            seen.append((candidate.oxidizer_key, candidate.n2o_reference))
            flow = candidate.mdot_ox_g_s
            frame = pd.DataFrame({"t_s":[0., candidate.burn_time_s], "F_N":[100., 100.]})
            frame.attrs.update(termination_reason="duration_reached", warnings=[], score=200-math.log(flow/80)**2)
            return frame, 3., 3.
        def metrics(frame, *_):
            return {"effective_isp_s":frame.attrs["score"], "OF_min":4., "OF_mean":5., "OF_max":6.}
        with patch.object(sim, "run_two_pass", side_effect=run), patch.object(sim, "summarize_metrics", side_effect=metrics):
            resolved, frame, _, _, report = flow_optimizer.optimize_oxidizer_flow(cfg, 30., 150.)
        self.assertTrue(seen)
        self.assertEqual(set(seen), {("n2o", "gas_298")})
        self.assertEqual(resolved.n2o_reference, "gas_298")
        self.assertEqual(report["oxidizer_cea_name"], "N2O")
        self.assertEqual(report["oxidizer_reference"]["temperature_K"], 298.15)
        self.assertIn("N2O", report["warnings"][0])
        self.assertNotIn("GOX flow", report["warnings"][0])


class OxidizerCEATests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.cases = {
            "gox":config(), "lox":config(oxidizer_key="lox"),
            "n2o_liquid":config(oxidizer_key="n2o"),
            "n2o_gas":config(oxidizer_key="n2o", n2o_reference="gas_298"),
        }
        # All CEA calls are sequential, including the different reference states.
        cls.results = {key:sim.run_two_pass(cfg) for key, cfg in cls.cases.items()}

    def test_each_reference_uses_separate_cea_identity_and_correct_thermochemistry(self):
        objects = []
        cstars = []
        for key, cfg in self.cases.items():
            with self.subTest(key=key):
                preset = get_oxidizer_reference(cfg)
                cea = sim.make_cea(cfg)
                objects.append(cea)
                self.assertEqual(cea.cea_obj.oxName, preset.cea_name)
                direct = sim.CEA_Obj(oxName=preset.cea_name, fuelName=sim._cea_fuel_name(cfg),
                                     pressure_units="Bar", cstar_units="m/s")
                value = sim.cea_cstar(cea, 20., 4.)
                self.assertAlmostEqual(value, direct.get_Cstar(Pc=20., MR=4.), places=8)
                cstars.append(value)
                self.assertIs(cea, sim.make_cea(cfg))
        self.assertEqual(len({id(obj) for obj in objects}), 4)
        self.assertEqual(len({round(value, 3) for value in cstars}), 4)

    def test_legacy_default_gox_numeric_results_are_preserved(self):
        legacy = asdict(config())
        del legacy["oxidizer_key"]
        del legacy["n2o_reference"]
        old_setup = sim.SimConfig(**legacy)
        replay, start, average = sim.run_two_pass(old_setup)
        explicit, expected_start, expected_average = self.results["gox"]
        pd.testing.assert_frame_equal(replay, explicit)
        self.assertEqual((start, average), (expected_start, expected_average))

    def test_outputs_metadata_coefficients_and_derived_exit_diameter(self):
        baseline = self.results["gox"][0]
        for key, cfg in self.cases.items():
            with self.subTest(key=key):
                preset = get_oxidizer_reference(cfg)
                frame, _, eps = self.results[key]
                self.assertTrue(np.isfinite(frame.select_dtypes(include=[np.number])).all().all())
                self.assertEqual(frame.attrs["oxidizer_key"], cfg.oxidizer_key)
                self.assertEqual(frame.attrs["oxidizer_cea_name"], preset.cea_name)
                self.assertEqual(frame.attrs["oxidizer_temperature_K"], preset.temperature_K)
                self.assertEqual(frame.attrs["oxidizer_reference"], asdict(preset))
                self.assertEqual(frame.attrs["config"]["fuel_reg_a_mm_s"], cfg.fuel_reg_a_mm_s)
                self.assertEqual(frame.attrs["config"]["fuel_reg_n"], cfg.fuel_reg_n)
                np.testing.assert_array_equal(frame.port_area_mm2, baseline.port_area_mm2)
                np.testing.assert_array_equal(frame.mdot_f_g_s, baseline.mdot_f_g_s)
                if key != "gox":
                    self.assertIn(regression_applicability_warning(cfg), frame.attrs["warnings"])
                metrics = sim.summarize_metrics(frame, cfg, eps)
                self.assertEqual(metrics["nozzle_exit_d_mm"], cfg.throat_d_mm*math.sqrt(eps))
                self.assertEqual(metrics["throat_d_mm"], cfg.throat_d_mm)
                self.assertEqual(metrics["mdot_ox_g_s"], cfg.mdot_ox_g_s)

    def test_automatic_nozzle_uses_selected_liquid_nitrous_reference(self):
        cfg = replace(self.cases["n2o_liquid"], nozzle_mode="pressure_limit", chamber_pressure_limit_bar=20.)
        resolved, frame, _, _, report = run_with_nozzle_sizing(cfg)
        self.assertEqual(resolved.oxidizer_key, "n2o")
        self.assertEqual(resolved.n2o_reference, "liquid_nbp")
        self.assertEqual(frame.attrs["oxidizer_cea_name"], "N2O_nbp")
        self.assertTrue(report["pressure_limit_satisfied"])
        self.assertLessEqual(report["verified_peak_pressure_bar"], cfg.chamber_pressure_limit_bar)


if __name__ == "__main__":
    unittest.main()
