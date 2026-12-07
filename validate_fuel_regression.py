"""Quick fuel-model regression checks without opening Tk or running RocketCEA.

Run from the project environment: python validate_fuel_regression.py
GUI interactions are covered separately by tests/test_ui.py.
"""
from __future__ import annotations

import math
import warnings
from unittest.mock import patch

import calculation as sim


def _assert_close(name: str, actual: float, expected: float, tol: float) -> None:
    if not math.isfinite(actual) or abs(actual - expected) > tol:
        raise AssertionError(f"{name}: expected {expected}, got {actual}")


def _config(**changes) -> sim.SimConfig:
    values = dict(
        mdot_ox_g_s=100.0,
        fuel_od_mm=60.0,
        fuel_L_mm=400.0,
        core_type="single",
        core_d_mm=20.0,
        throat_d_mm=10.0,
    )
    values.update(changes)
    return sim.SimConfig(**values)


def _check_regression_numbers() -> None:
    abs_preset = sim.FUEL_PRESETS["abs"]
    abs_mm_s, abs_m_s = sim.compute_regression_rate(
        100.0, abs_preset.fuel_reg_a_mm_s, abs_preset.fuel_reg_n
    )
    _assert_close("ABS rdot mm/s", abs_mm_s, 0.5359, 1e-3)
    _assert_close("ABS rdot m/s", abs_m_s, 0.0005359, 1e-6)

    pla_preset = sim.FUEL_PRESETS["pla"]
    pla_mm_s, pla_m_s = sim.compute_regression_rate(
        220.0, pla_preset.fuel_reg_a_mm_s, pla_preset.fuel_reg_n
    )
    # This protects the legacy placeholder conversion, not physical validation.
    _assert_close("PLA rdot mm/s", pla_mm_s, 0.339, 2e-3)
    _assert_close("PLA rdot m/s", pla_m_s, 0.000339, 2e-6)

    paraffin_preset = sim.FUEL_PRESETS["paraffin"]
    paraffin_mm_s, paraffin_m_s = sim.compute_regression_rate(
        100.0, paraffin_preset.fuel_reg_a_mm_s, paraffin_preset.fuel_reg_n
    )
    paraffin_original_units = 0.488 * (10.0 ** 0.62)
    _assert_close("Paraffin rdot mm/s", paraffin_mm_s, 2.0343, 1e-3)
    _assert_close("Paraffin rdot m/s", paraffin_m_s, 0.0020343, 1e-6)
    _assert_close("Paraffin original-unit equivalence", paraffin_mm_s, paraffin_original_units, 1e-8)

    clamp_mm_s, clamp_m_s = sim.compute_regression_rate(
        1.0e9, paraffin_preset.fuel_reg_a_mm_s, paraffin_preset.fuel_reg_n
    )
    _assert_close("Clamp rdot mm/s", clamp_mm_s, sim.MAX_RDOT_MM_S, 1e-12)
    _assert_close("Clamp rdot m/s", clamp_m_s, sim.MAX_RDOT_MM_S * 1e-3, 1e-15)

    zero_mm_s, zero_m_s = sim.compute_regression_rate(
        0.0, paraffin_preset.fuel_reg_a_mm_s, paraffin_preset.fuel_reg_n
    )
    _assert_close("Zero Gox rdot mm/s", zero_mm_s, 0.0, 0.0)
    _assert_close("Zero Gox rdot m/s", zero_m_s, 0.0, 0.0)


def _check_mdot_uses_si_rdot() -> None:
    """Exercise the actual backend against an analytic cylindrical benchmark.

    Constant regression (n=0) gives an exactly linear radius and fuel flow.
    Only thermochemical lookups are replaced; geometry, integration, fuel-flow
    calculation and the chamber-pressure solver run normally. No CEA object is
    constructed, so this check neither writes CEA work files nor depends on its
    combustion predictions.
    """
    density = 900.0
    rate_mm_s = 2.0343
    rate_m_s = rate_mm_s / 1000.0
    cfg = _config(
        fuel_key="custom", fuel_formula="C 32 H 66",
        fuel_h_cal_per_mol=-231300.0, fuel_rho_kg_m3=density,
        fuel_reg_a_mm_s=rate_mm_s, fuel_reg_n=0.0,
        fuel_reg_clamp_min_mm_s=None, fuel_reg_clamp_max_mm_s=None,
        burn_time_s=0.25, dt_s=0.07,
    )
    sim.validate_config(cfg)
    cstar = 1500.0
    with patch.object(sim, "cea_cstar", return_value=cstar), \
            patch.object(sim, "eps_match_pe_pamb", return_value=2.0):
        df, _, throat_area = sim._combustion_history(object(), cfg)

    initial_radius_m = cfg.core_d_mm / 2000.0
    length_m = cfg.fuel_L_mm / 1000.0
    oxidizer_flow_kg_s = cfg.mdot_ox_g_s / 1000.0
    _assert_close("Requested end time", float(df.t_s.iloc[-1]), cfg.burn_time_s, 1e-12)
    for row in df.itertuples(index=False):
        radius_m = initial_radius_m + rate_m_s * row.t_s
        burn_area_m2 = 2.0 * math.pi * radius_m * length_m
        expected_fuel_flow_kg_s = density * rate_m_s * burn_area_m2
        expected_flux = oxidizer_flow_kg_s / (math.pi * radius_m ** 2)
        expected_pc_bar = (oxidizer_flow_kg_s + expected_fuel_flow_kg_s) * cstar / throat_area / 1e5
        _assert_close("Integrated port radius", row.port_d_each_mm / 2000.0, radius_m, 1e-12)
        _assert_close("Burn area in m2", row.burn_area_m2, burn_area_m2, 1e-12)
        _assert_close("Fuel flow uses SI regression", row.mdot_f_g_s / 1000.0, expected_fuel_flow_kg_s, 1e-11)
        _assert_close("Oxidizer flux in SI", row.Gox_kg_m2_s, expected_flux, 1e-8)
        _assert_close("Pressure mass-flow consistency", row.Pc_bar, expected_pc_bar, 1e-8)

    # Exact here: the cylindrical perimeter and mass flow are linear in time.
    times = df.t_s.to_numpy()
    flows_kg_s = df.mdot_f_g_s.to_numpy() / 1000.0
    integrated_mass_kg = sum(
        0.5 * (left + right) * (end - start)
        for start, end, left, right in zip(times[:-1], times[1:], flows_kg_s[:-1], flows_kg_s[1:])
    )
    final_radius_m = initial_radius_m + rate_m_s * cfg.burn_time_s
    geometric_mass_kg = density * math.pi * length_m * (final_radius_m ** 2 - initial_radius_m ** 2)
    _assert_close("Integrated fuel mass equals consumed volume", integrated_mass_kg, geometric_mass_kg, 1e-11)


def _check_preset_selection() -> None:
    """Check the public configuration contract without obsolete Tk internals."""
    for key, preset in sim.FUEL_PRESETS.items():
        with warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter("always")
            cfg = _config(fuel_key=key)
        if caught:
            raise AssertionError("Preset selection should not emit terminal warnings")
        expected = {
            "fuel_formula": preset.formula,
            "fuel_rho_kg_m3": preset.fuel_rho_kg_m3,
            "fuel_reg_a_mm_s": preset.fuel_reg_a_mm_s,
            "fuel_reg_n": preset.fuel_reg_n,
            "fuel_reg_clamp_min_mm_s": preset.fuel_reg_clamp_min_mm_s,
            "fuel_reg_clamp_max_mm_s": preset.fuel_reg_clamp_max_mm_s,
            "fuel_h_cal_per_mol": preset.fuel_h_cal_per_mol,
            "fuel_rho_g_cc": preset.fuel_rho_g_cc,
        }
        for field, value in expected.items():
            if getattr(cfg, field) != value:
                raise AssertionError(f"{key} configuration {field}: expected {value}, got {getattr(cfg, field)}")
        sim.validate_config(cfg)

    custom_values = dict(
        fuel_formula="C 3 H 4 O 2", fuel_rho_kg_m3=1175.0,
        fuel_reg_a_mm_s=0.045, fuel_reg_n=0.51,
        fuel_reg_clamp_min_mm_s=None, fuel_reg_clamp_max_mm_s=None,
        fuel_h_cal_per_mol=-100000.0,
    )
    cfg = _config(fuel_key="custom", **custom_values)
    for field, value in custom_values.items():
        if getattr(cfg, field) != value:
            raise AssertionError(f"Custom configuration overwrote {field}")
    _assert_close("Custom density is synchronized", cfg.fuel_rho_g_cc, 1.175, 1e-12)
    sim.validate_config(cfg)


def _check_paraffin_cea_card_name() -> None:
    cfg = _config(fuel_key="paraffin")
    if sim._cea_fuel_name(cfg) != "Paraffin_C32H66":
        raise AssertionError("Paraffin CEA card name mismatch")


def main() -> None:
    _check_regression_numbers()
    _check_mdot_uses_si_rdot()
    _check_preset_selection()
    _check_paraffin_cea_card_name()
    print("fuel regression validation: PASS")


if __name__ == "__main__":
    main()
