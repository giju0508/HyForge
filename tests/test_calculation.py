"""Numerical contracts and regressions for the complete calculation path."""
from dataclasses import replace
import math
import unittest
from unittest.mock import patch

import numpy as np

import calculation as sim


def config(**changes):
    values = dict(mdot_ox_g_s=100., fuel_od_mm=60., fuel_L_mm=400.,
                  core_type="single", core_d_mm=30., throat_d_mm=12.,
                  burn_time_s=1., dt_s=.1)
    values.update(changes)
    return sim.SimConfig(**values)


class CalculationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.cfg = config()
        cls.df, _, cls.eps = sim.run_two_pass(cls.cfg)

    def test_gox_card_and_fuel_identity(self):
        cea = sim.make_cea(self.cfg)
        self.assertEqual(cea.cea_obj.oxName, "GOX")
        # Independent direct library call checks the selected reactant card.
        reference = sim.CEA_Obj(oxName="GOX", fuelName=sim._cea_fuel_name(self.cfg),
                                pressure_units="Bar", cstar_units="m/s")
        self.assertAlmostEqual(sim.cea_cstar(cea, 20., 4.), reference.get_Cstar(Pc=20., MR=4.), places=8)
        pla = config(fuel_key="pla")
        self.assertEqual(pla.fuel_formula, sim.FUEL_PRESETS["pla"].formula)
        self.assertEqual(pla.fuel_rho_kg_m3, sim.FUEL_PRESETS["pla"].fuel_rho_kg_m3)
        self.assertIsNot(sim.make_cea(pla), cea)

    def test_final_fractional_interval_and_dt_longer_than_burn(self):
        for end, dt in [(1., .3), (.1, .3), (.3, .1), (1., 1.), (1e-13, .3)]:
            cfg = config(burn_time_s=end, dt_s=dt)
            df, _, eps = sim.run_two_pass(cfg)
            m = sim.summarize_metrics(df, cfg, eps)
            self.assertEqual(df.t_s.iloc[0], 0.)
            self.assertEqual(df.t_s.iloc[-1], end)
            self.assertTrue(np.all(np.diff(df.t_s) > 0))
            self.assertAlmostEqual(m["oxidizer_mass_kg"], end * .1, places=12)
            self.assertGreater(m["fuel_mass_used_kg"], 0)

    def test_output_step_does_not_change_regression_solution(self):
        cfg = config(dt_s=.3)
        df, _, _ = sim.run_two_pass(cfg)
        self.assertAlmostEqual(df.web_burn_mm.iloc[-1], self.df.web_burn_mm.iloc[-1], places=8)
        self.assertAlmostEqual(df.fuel_used_kg.iloc[-1], self.df.fuel_used_kg.iloc[-1], places=10)

    def test_single_port_exact_burnout_and_mass_conservation(self):
        cfg = config(fuel_od_mm=22., core_d_mm=20., burn_time_s=3., dt_s=.3,
                     fuel_reg_a_mm_s=1., fuel_reg_n=0.)
        df, _, eps = sim.run_two_pass(cfg)
        m = sim.summarize_metrics(df, cfg, eps)
        self.assertAlmostEqual(df.t_s.iloc[-1], 1., places=8)
        self.assertEqual(m["termination_reason"], "fuel_burnout")
        self.assertAlmostEqual(m["web_rem_end_mm"], 0., places=10)
        self.assertAlmostEqual(m["fuel_mass_used_ratio"], 1., places=10)
        self.assertTrue(np.all(df.fuel_remaining_kg >= 0))
        self.assertTrue(np.allclose(df.fuel_used_kg + df.fuel_remaining_kg, m["fuel_mass_initial_kg"]))

    def test_multiport_invalid_initial_layout_rejected(self):
        with self.assertRaisesRegex(ValueError, "overlap|fit"):
            sim.run_two_pass(config(core_type="multiport", port_count=6, core_d_mm=30.))

    def test_multiport_merged_ports_conserve_fuel(self):
        cfg = config(core_type="multiport", port_count=6, core_d_mm=10.,
                     port_ring_radius_mm=11., fuel_reg_a_mm_s=1., fuel_reg_n=0.,
                     burn_time_s=3., dt_s=.3)
        df, _, eps = sim.run_two_pass(cfg)
        self.assertGreater(df.web_burn_mm.iloc[-1], .5)  # merger at half a millimetre
        masses = sim.mass_profiles(df, cfg)
        self.assertLess(masses["fuel_used_kg"][-1], masses["fuel_initial_kg"])
        self.assertTrue(np.all(np.diff(df.port_area_mm2) >= 0))
        independent_circle_area = 6 * math.pi * (5 + df.web_burn_mm.iloc[-1])**2
        self.assertLess(df.port_area_mm2.iloc[-1], independent_circle_area)

    def test_finocyl_runs_and_preserves_mass(self):
        cfg = config(core_type="finocyl")
        df, _, eps = sim.run_two_pass(cfg)
        self.assertTrue(np.isfinite(df.select_dtypes(include=[np.number])).all().all())
        m = sim.summarize_metrics(df, cfg, eps)
        self.assertGreater(m["fuel_mass_used_ratio"], 0.)
        self.assertLess(m["fuel_mass_used_ratio"], 1.)

    def test_multiport_tail_is_explicit_partial_result_not_fabricated_burnout(self):
        cfg = config(core_type="multiport", port_count=6, core_d_mm=10.,
                     mdot_ox_g_s=1000., throat_d_mm=30., fuel_reg_a_mm_s=1.,
                     fuel_reg_n=0., burn_time_s=20., dt_s=.1)
        df, _, eps = sim.run_two_pass(cfg)
        self.assertEqual(df.attrs["termination_reason"], "combustion_model_limit")
        self.assertTrue(any("Partial result" in note for note in df.attrs["warnings"]))
        self.assertGreater(df.fuel_remaining_kg.iloc[-1], 0.)
        self.assertTrue(np.isfinite(df.select_dtypes(include=[np.number])).all().all())
        self.assertLess(df.t_s.iloc[-1], cfg.burn_time_s)

    def test_coarse_requested_step_keeps_performance_integration_accurate(self):
        cfg = config(core_type="multiport", port_count=6, core_d_mm=10.,
                     mdot_ox_g_s=1000., throat_d_mm=30., fuel_reg_a_mm_s=1.,
                     fuel_reg_n=0., burn_time_s=12., dt_s=.05)
        fine, _, fine_eps = sim.run_two_pass(cfg)
        coarse_cfg = replace(cfg, dt_s=20.)
        coarse, _, coarse_eps = sim.run_two_pass(coarse_cfg)
        fine_m = sim.summarize_metrics(fine, cfg, fine_eps)
        coarse_m = sim.summarize_metrics(coarse, coarse_cfg, coarse_eps)
        self.assertAlmostEqual(coarse_m["total_impulse_Ns"] / fine_m["total_impulse_Ns"], 1., delta=5e-4)
        self.assertAlmostEqual(coarse_eps / fine_eps, 1., delta=5e-4)

    def test_pressure_initial_guess_independence_and_balance(self):
        cfg = config(pc0_guess_bar=1000.)
        df, _, eps = sim.run_two_pass(cfg)
        self.assertTrue(np.allclose(df.Pc_bar, self.df.Pc_bar, rtol=3e-6))
        self.assertTrue(np.allclose(df.F_N, self.df.F_N, rtol=5e-6))
        at = math.pi * (.012 / 2)**2
        target = df.mdot_total_g_s.to_numpy() * .001 * df.cstar_m_s.to_numpy() / at / 1e5
        self.assertTrue(np.allclose(df.Pc_bar, target, rtol=cfg.pc_tolerance))
        self.assertAlmostEqual(eps, self.eps, places=4)

    def test_nonconverged_pressure_is_an_error(self):
        with self.assertRaisesRegex(sim.SimulationError, "converge"):
            sim.run_two_pass(config(pc_iters=1, pc0_guess_bar=1000.))

    def test_low_pressure_cannot_return_nan_success(self):
        with self.assertRaisesRegex(sim.SimulationError, "ambient|choked"):
            sim.run_two_pass(config(mdot_ox_g_s=1., core_d_mm=20.))

    def test_numeric_input_validation_and_formula(self):
        for key in ["mdot_ox_g_s", "fuel_od_mm", "fuel_L_mm", "core_d_mm", "throat_d_mm",
                    "burn_time_s", "dt_s", "pamb_bar", "fuel_rho_kg_m3", "fuel_rho_g_cc",
                    "pc0_guess_bar", "fuel_h_cal_per_mol", "fuel_reg_a_mm_s", "fuel_reg_n"]:
            for value in [float("nan"), float("inf")]:
                with self.subTest(key=key, value=value), self.assertRaises(ValueError):
                    sim.validate_config(replace(self.cfg, **{key: value}))
        for key, value in [("pc_iters", 0), ("pc_iters", 1.2), ("fuel_reg_clamp_min_mm_s", -1.),
                           ("fuel_reg_clamp_max_mm_s", 0), ("fuel_formula", "C 3\nfuel BAD"),
                           ("fuel_formula", "Xx 4"), ("fuel_rho_g_cc", .9)]:
            with self.subTest(key=key), self.assertRaises(ValueError):
                sim.validate_config(replace(self.cfg, **{key: value}))
        # Inactive shape fields must not block Single Port.
        sim.validate_config(replace(self.cfg, fin_d_mm=float("nan"), fin_count=1.2))

    def test_cancellation_before_work_and_optimal_of(self):
        with self.assertRaises(sim.SimulationCancelled):
            sim.run_two_pass(self.cfg, cancelled=lambda: True)
        with self.assertRaises(sim.SimulationCancelled):
            sim.find_cea_opt_of_for_pc(self.cfg, 20., 4., cancelled=lambda: True)

    def test_time_weighted_metrics_and_thrust_weighted_nozzle(self):
        m = sim.summarize_metrics(self.df, self.cfg, self.eps)
        self.assertAlmostEqual(m["F_mean_N"], np.trapezoid(self.df.F_N, self.df.t_s), places=10)
        self.assertAlmostEqual(m["effective_isp_s"], m["total_impulse_Ns"] / (m["propellant_mass_kg"]*sim.G0), places=10)
        df, _, eps = sim.run_two_pass(config(eps_avg_mode="thrust"))
        self.assertGreaterEqual(eps, 1.)
        self.assertTrue(np.isfinite(df.F_N).all())

    def test_cea_cache_isolated_and_invalid_values_rejected(self):
        class FakeCEA:
            def __init__(self, value):
                self.value = value
            def get_Cstar(self, **_):
                return self.value
        self.assertEqual(sim.cea_cstar(FakeCEA(1000), 20., 4.), 1000)
        self.assertEqual(sim.cea_cstar(FakeCEA(1500), 20., 4.), 1500)
        with self.assertRaises(sim.SimulationError):
            sim.cea_cstar(FakeCEA(float("nan")), 20., 4.)


if __name__ == "__main__":
    unittest.main()
