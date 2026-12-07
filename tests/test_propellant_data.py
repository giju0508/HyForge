"""Source and unit invariants for material cards, independent of RocketCEA.

These tests protect transcription and unit conversions, not material validity.
Source assumptions and uncertainties remain in docs/propellant_sources.md.
"""
from __future__ import annotations

import math
import unittest
from urllib.parse import urlparse

from propellant_data import FUEL_PRESETS, OXIDIZER_REFERENCE


def composition(formula: str) -> dict[str, float]:
    tokens = formula.split()
    return {element: float(amount) for element, amount in zip(tokens[::2], tokens[1::2])}


class PropellantSourceTests(unittest.TestCase):
    def test_gox_reference_is_gas_at_ambient_reference_temperature(self):
        # Official RocketCEA propellants.html#gox. O2 is a separate LOX card.
        self.assertEqual(OXIDIZER_REFERENCE["cea_card_name"], "GOX")
        self.assertEqual(OXIDIZER_REFERENCE["phase"], "gas")
        self.assertEqual(composition(OXIDIZER_REFERENCE["formula"]), {"O": 2.0})
        self.assertEqual(OXIDIZER_REFERENCE["temperature_K"], 298.15)
        self.assertEqual(OXIDIZER_REFERENCE["h_cal_per_mol"], 0.0)

    def test_abs_formula_is_normalized_to_the_reported_monomer_mixture(self):
        # Whitmore 2013: 50% butadiene C4H6, 43% acrylonitrile C3H3N,
        # 7% styrene C8H8. Enthalpy belongs to one mole of this mixture.
        expected = {
            "C": 0.50 * 4 + 0.43 * 3 + 0.07 * 8,
            "H": 0.50 * 6 + 0.43 * 3 + 0.07 * 8,
            "N": 0.43,
        }
        actual = composition(FUEL_PRESETS["abs"].formula)
        self.assertEqual(actual.keys(), expected.keys())
        for element, amount in expected.items():
            self.assertAlmostEqual(actual[element], amount)

    def test_abs_enthalpy_preserves_reported_positive_sign_and_molar_basis(self):
        # doi:10.2514/1.B34382, Table 2: reported total +62.63 kJ/g-mol.
        # g-mol denotes a mole, not a gram denominator. Preserve the published
        # nominal total. Its styrene polymer cell says 63.31, but the source
        # monomer/polymerization entries give 146.91-84.60=62.31; the reported
        # weighted contribution 4.36 and total 62.63 agree with that subtraction.
        preset = FUEL_PRESETS["abs"]
        self.assertGreater(preset.fuel_h_cal_per_mol, 0.0)
        self.assertAlmostEqual(preset.fuel_h_cal_per_mol * 4.184 / 1000.0, 62.63)
        group_sum_kj_mol = (
            0.43 * (172.62 - 74.31)
            + 0.50 * (104.10 - 72.10)
            + 0.07 * (146.91 - 84.60)
        )
        self.assertAlmostEqual(group_sum_kj_mol, 62.63, delta=0.01)
        self.assertIn("LOW", preset.thermo_confidence)
        self.assertIn("10.2514/1.B34382", " ".join(preset.source_urls))

    def test_pla_enthalpy_reproduces_published_hess_law_estimate(self):
        # EUCASS2025-078 pp.3-4: HHV~18 MJ/kg and M=0.072 kg/mol;
        # C3H4O2 + 3 O2 -> 3 CO2(g) + 2 H2O(l).
        # Products: -393.5 and -285.8 kJ/mol; subtract combustion enthalpy.
        heat_of_combustion_kj_per_mol = -18_000.0 * 0.072
        formation_kj_per_mol = 3 * -393.5 + 2 * -285.8 - heat_of_combustion_kj_per_mol
        preset = FUEL_PRESETS["pla"]
        self.assertEqual(composition(preset.formula), {"C": 3.0, "H": 4.0, "O": 2.0})
        self.assertAlmostEqual(formation_kj_per_mol, -456.10)
        self.assertAlmostEqual(preset.fuel_h_cal_per_mol * 4.184 / 1000.0, formation_kj_per_mol)
        self.assertIn("LOW", preset.thermo_confidence)
        self.assertIn("10.13009/EUCASS2025-078", " ".join(preset.source_urls))

    def test_paraffin_uses_nist_solid_enthalpy_per_c32_molecule(self):
        # NIST WebBook CAS544-85-4 condensed phase: -231.3 kcal/mol.
        preset = FUEL_PRESETS["paraffin"]
        self.assertEqual(composition(preset.formula), {"C": 32.0, "H": 66.0})
        self.assertEqual(preset.fuel_phase, "solid")
        self.assertAlmostEqual(preset.fuel_h_cal_per_mol / 1000.0, -231.3)
        self.assertIn("solid", preset.thermo_confidence)
        self.assertIn("surrogate", preset.thermo_confidence)

    def test_sp1a_flux_conversion_matches_original_cgs_correlation(self):
        # AIAA2003-1162 Eq.(2): rdot(mm/s)=0.488*Gox(g/cm^2/s)^0.62.
        preset = FUEL_PRESETS["paraffin"]
        for g_cgs in (1.0, 10.0, 36.9):
            g_si = g_cgs * 0.001 / (0.01 ** 2)
            expected_mm_s = 0.488 * g_cgs ** 0.62
            actual_mm_s = preset.fuel_reg_a_mm_s * g_si ** preset.fuel_reg_n
            self.assertAlmostEqual(actual_mm_s, expected_mm_s, places=12)
        self.assertEqual((preset.valid_of_min, preset.valid_of_max), (1.7, 2.3))
        self.assertEqual(preset.valid_gox_max_kg_m2_s, 36.9 * 10.0)

    def test_density_conversions_and_reference_states_are_consistent(self):
        # Nominal source values: Yu ABS wire, Ingeo resin, SP-1a reduction.
        for key, expected_rho in (("abs", 1050.0), ("pla", 1240.0), ("paraffin", 920.0)):
            with self.subTest(fuel=key):
                preset = FUEL_PRESETS[key]
                self.assertEqual(preset.fuel_rho_kg_m3, expected_rho)
                # 1 g/cm^3 = 0.001 kg / 1e-6 m^3.
                self.assertAlmostEqual(preset.fuel_rho_g_cc * 0.001 / 1e-6, expected_rho)
                self.assertEqual(preset.reference_temperature_K, 298.15)
                self.assertEqual(preset.fuel_phase, "solid")
                self.assertTrue(math.isfinite(preset.fuel_h_cal_per_mol))

    def test_uncertainty_and_provenance_are_available_for_every_preset(self):
        for key, preset in FUEL_PRESETS.items():
            with self.subTest(fuel=key):
                self.assertTrue(preset.thermo_confidence)
                self.assertTrue(preset.regression_confidence)
                self.assertTrue(preset.warning_note)
                self.assertTrue(preset.reference_note)
                self.assertTrue(preset.thermo_note)
                self.assertTrue(preset.density_note)
                self.assertIsInstance(preset.source_urls, tuple)
                self.assertTrue(preset.source_urls)
                for url in preset.source_urls:
                    parsed = urlparse(url)
                    self.assertEqual(parsed.scheme, "https")
                    self.assertTrue(parsed.netloc)
        # No source verified the legacy PLA regression pair: guard against
        # falsely inheriting an ABS operating range or an upgraded confidence.
        pla = FUEL_PRESETS["pla"]
        self.assertIn("UNVERIFIED", pla.regression_confidence)
        self.assertIsNone(pla.valid_gox_min_kg_m2_s)
        self.assertIsNone(pla.valid_gox_max_kg_m2_s)
        self.assertIsNone(pla.valid_of_min)
        self.assertIsNone(pla.valid_of_max)


if __name__ == "__main__":
    unittest.main()
