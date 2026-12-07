"""Independent geometry invariants and analytic benchmark cases."""
import math
from types import SimpleNamespace
import unittest

import numpy as np

from geometry import build_geometry, geometry_preview, validate_geometry


def config(**changes):
    values = dict(core_type="single", fuel_od_mm=60.0, core_d_mm=20.0,
                  port_count=6, port_ring_radius_mm=None, fin_d_mm=40.0,
                  fin_width_mm=6.0, fin_count=8)
    values.update(changes)
    return SimpleNamespace(**values)


class GeometryTests(unittest.TestCase):
    def assertDerivative(self, model, web):
        h = min(1e-4, model.web_limit_mm / 100000)
        derivative = (model.area_mm2(web + h) - model.area_mm2(web - h)) / (2 * h)
        self.assertAlmostEqual(derivative, model.perimeter_mm(web), delta=max(1e-5, abs(derivative) * 2e-6))

    def test_single_exact_geometry_and_burnout(self):
        model = build_geometry(config())
        self.assertEqual(model.web_limit_mm, 20.0)
        for web in (0.0, 3.5, 20.0):
            self.assertAlmostEqual(model.area_mm2(web), math.pi * (10 + web)**2)
            self.assertAlmostEqual(model.perimeter_mm(web), 2 * math.pi * (10 + web))
        self.assertEqual(model.area_mm2(30.0), model.grain_area_mm2)

    def test_invalid_multiport_cannot_create_negative_fuel(self):
        with self.assertRaisesRegex(ValueError, "cannot fit"):
            build_geometry(config(core_type="multiport", core_d_mm=30.0))
        for ring in (5.0, 25.0, 30.0):
            with self.assertRaises(ValueError):
                build_geometry(config(core_type="multiport", core_d_mm=10.0, port_ring_radius_mm=ring))

    def test_two_port_lens_analytic_benchmark(self):
        model = build_geometry(config(core_type="multiport", fuel_od_mm=200.0,
                                      core_d_mm=10.0, port_count=2, port_ring_radius_mm=20.0))
        radius, separation = 25.0, 40.0
        overlap = 2 * radius**2 * math.acos(separation / (2 * radius)) - 0.5 * separation * math.sqrt(4 * radius**2 - separation**2)
        self.assertAlmostEqual(model.area_mm2(20.0), 2 * math.pi * radius**2 - overlap, places=9)
        self.assertDerivative(model, 20.0)

    def test_multiport_union_merger_casing_and_mass_conservation(self):
        cfg = config(core_type="multiport", core_d_mm=10.0)
        model = build_geometry(cfg)
        self.assertAlmostEqual(model.initial_port_area_mm2, 6 * math.pi * 25)
        web_values = np.linspace(0.0, model.web_limit_mm, 501)
        area = np.array([model.area_mm2(w) for w in web_values])
        self.assertTrue(np.all(np.diff(area) >= -1e-9))
        self.assertAlmostEqual(area[-1], model.grain_area_mm2)
        fuel_area = model.grain_area_mm2 - area[0]
        self.assertAlmostEqual(sum(np.diff(area)), fuel_area)
        self.assertEqual(model.perimeter_mm(model.web_limit_mm), 0.0)
        for fraction in (0.05, 0.25, 0.45, 0.65, 0.85, 0.98):
            self.assertDerivative(model, model.web_limit_mm * fraction)
        # Compare the analytic union to an independently rasterized exact
        # distance field after merger and after casing contact.
        for fraction in (0.5, 0.85):
            preview = geometry_preview(cfg, 1200, model.web_limit_mm * fraction)
            raster_area = np.sum(preview["image"] == 1.0) * (60.0 / 1200)**2
            self.assertAlmostEqual(raster_area, preview["area_mm2"], delta=0.7)

    def test_finocyl_overall_tip_definition_and_validation(self):
        model = build_geometry(config(core_type="finocyl"))
        self.assertAlmostEqual(float(model.signed_distance_mm(20.0, 0.0)), 0.0)
        self.assertGreater(float(model.signed_distance_mm(20.1, 0.0)), 0.0)
        for changes in (dict(fin_d_mm=60.0), dict(fin_width_mm=22.0), dict(fin_d_mm=24.0)):
            with self.assertRaises(ValueError):
                validate_geometry(config(core_type="finocyl", **changes))

    def test_two_fin_initial_area_closed_form(self):
        model = build_geometry(config(core_type="finocyl", fin_count=2))
        radius, half_width, endpoint = 10.0, 3.0, 17.0
        intersection = math.sqrt(radius**2 - half_width**2)
        quarter_core = 0.5 * (intersection * half_width + radius**2 * math.asin(intersection / radius))
        area = 4 * (quarter_core + half_width * (endpoint - intersection)) + math.pi * half_width**2
        self.assertAlmostEqual(model.initial_port_area_mm2, area, places=8)

    def test_finocyl_continuous_area_derivative_and_mass(self):
        cfg = config(core_type="finocyl")
        model = build_geometry(cfg)
        area = np.array([model.area_mm2(w) for w in np.linspace(0, model.web_limit_mm, 200)])
        self.assertTrue(np.all(np.diff(area) >= -1e-9))
        self.assertAlmostEqual(area[-1], model.grain_area_mm2)
        for fraction in (0.01, 0.1, 0.3, 0.5, 0.7, 0.9, 0.99):
            self.assertDerivative(model, model.web_limit_mm * fraction)
        for fraction in (0.0, 0.5, 0.9):
            preview = geometry_preview(cfg, 1200, model.web_limit_mm * fraction)
            raster_area = np.sum(preview["image"] == 1.0) * (60.0 / 1200)**2
            # Straight slots aligned with pixel rows create subpixel aliasing;
            # the closed-form benchmark above verifies integration accuracy.
            self.assertAlmostEqual(raster_area, preview["area_mm2"], delta=1.5)

    def test_validation_rejects_nonfinite_and_fractional_geometry(self):
        for value in (float("nan"), float("inf"), 0, -1):
            with self.assertRaises(ValueError):
                validate_geometry(config(fuel_od_mm=value))
        with self.assertRaisesRegex(ValueError, "integer"):
            validate_geometry(config(core_type="multiport", port_count=2.5))
        # Invalid fields that belong to another geometry have no effect.
        validate_geometry(config(fin_d_mm="", port_count=float("nan")))

    def test_finite_dimensions_that_overflow_or_underflow_area_are_rejected(self):
        for diameter in (1e200, 1e-200):
            with self.subTest(diameter=diameter):
                cfg = config(fuel_od_mm=diameter, core_d_mm=diameter / 3)
                with self.assertRaisesRegex(ValueError, "numerically supported range"):
                    validate_geometry(cfg)
                with self.assertRaisesRegex(ValueError, "numerically supported range"):
                    build_geometry(cfg)
        with self.assertRaisesRegex(ValueError, "numerically supported range"):
            build_geometry(config(core_d_mm=1e-200))

    def test_boundary_distance_matches_burnout(self):
        for cfg in (config(core_type="multiport", core_d_mm=10.0), config(core_type="finocyl")):
            model = build_geometry(cfg)
            theta = np.linspace(0.0, 2 * math.pi, 20001)
            dist = model.signed_distance_mm(30 * np.cos(theta), 30 * np.sin(theta))
            center = float(model.signed_distance_mm(0.0, 0.0))
            self.assertAlmostEqual(max(float(np.max(dist)), center), model.web_limit_mm, delta=1e-5)


if __name__ == "__main__":
    unittest.main()
