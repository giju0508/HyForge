"""Traceable exploratory propellant presets; see docs/propellant_sources.md.

Formation enthalpies are cal per mole of the EXACT formula written in each
preset, at 298.15 K. Literature support is distinct from validation for a
particular printed/cast grain. No preset certifies an unknown commercial grade.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

MIN_RDOT_MM_S = 0.0
MAX_RDOT_MM_S = 5.0  # User-adjustable numerical limit, not a material property.
J_PER_CAL = 4.184

ROCKETCEA_SOURCE = "https://rocketcea.readthedocs.io/en/latest/propellants.html#gox"
ABS_THERMO_SOURCE = "https://doi.org/10.2514/1.B34382"
ABS_REGRESSION_SOURCE = "https://doi.org/10.3390/aerospace9110696"
PLA_DENSITY_SOURCE = (
    "https://www.natureworksllc.com/~/media/Technical_Resources/one-pagers/"
    "ingeo-resin-grades-brochure_pdf"
)
PLA_THERMO_SOURCE = "https://doi.org/10.13009/EUCASS2025-078"
PARAFFIN_THERMO_SOURCE = (
    "https://webbook.nist.gov/cgi/cbook.cgi?ID=C544854&Mask=2&Units=CAL"
)
PARAFFIN_REGRESSION_SOURCE = "https://doi.org/10.2514/6.2003-1162"

OXIDIZER_REFERENCE = {
    "name": "GOX - gaseous oxygen",
    "cea_card_name": "GOX",
    "formula": "O 2",
    "phase": "gas",
    "temperature_K": 298.15,
    "h_cal_per_mol": 0.0,
    "thermo_confidence": "REFERENCE STATE",
    "source_urls": (ROCKETCEA_SOURCE,),
    "reference_note": (
        "RocketCEA GOX is O2 gas at 298.15 K with h=0 cal/mol. "
        "O2/LOX are liquid-oxygen cards at 90.18 K. "
        "Oxidizer mass flow is prescribed; tank density, blowdown and injector "
        "thermodynamics are not modeled."
    ),
}


@dataclass(frozen=True)
class FuelPreset:
    display_name: str
    formula: str
    fuel_rho_kg_m3: float
    fuel_reg_a_mm_s: float
    fuel_reg_n: float
    fuel_reg_clamp_min_mm_s: Optional[float]
    fuel_reg_clamp_max_mm_s: Optional[float]
    fuel_h_cal_per_mol: float
    fuel_rho_g_cc: float
    regression_model: str = "power_law"
    regression_unit_note: str = "Gox in kg/m^2/s; rdot in mm/s before SI conversion."
    valid_gox_min_kg_m2_s: Optional[float] = None
    valid_gox_max_kg_m2_s: Optional[float] = None
    valid_of_min: Optional[float] = None
    valid_of_max: Optional[float] = None
    confidence: str = "UNVERIFIED"
    reference_note: str = ""
    warning_note: Optional[str] = None
    cea_card_name: Optional[str] = None
    source_urls: tuple[str, ...] = ()
    thermo_confidence: str = "UNVERIFIED"
    regression_confidence: str = "UNVERIFIED"
    density_note: str = "Use measured bulk grain density."
    thermo_note: str = ""
    reference_temperature_K: float = 298.15
    fuel_phase: str = "solid"


FUEL_PRESETS: dict[str, FuelPreset] = {
    "abs": FuelPreset(
        display_name="ABS",
        # Whitmore 2013 assumed copolymer composition; NOT a universal ABS unit.
        formula="C 3.85 H 4.85 N 0.43",
        fuel_rho_kg_m3=1050.0,
        fuel_reg_a_mm_s=0.070,
        fuel_reg_n=0.442,
        fuel_reg_clamp_min_mm_s=MIN_RDOT_MM_S,
        fuel_reg_clamp_max_mm_s=MAX_RDOT_MM_S,
        fuel_h_cal_per_mol=62630.0 / J_PER_CAL,
        fuel_rho_g_cc=1.05,
        confidence="LOW - mixed literature surrogate",
        thermo_confidence="LOW - assumed composition",
        regression_confidence="CONDITIONAL - printed ABS / GOX experiment",
        reference_note=(
            "Thermochemistry: Whitmore et al. (2013), assumed ABS formulation. "
            "Regression: Yu et al. (2022), 100% print packing, a=0.070, n=0.442; "
            "GOX, 3 g/s, approximately 1 MPa, 30 mm long laboratory grain."
        ),
        warning_note=(
            "Exploratory ABS surrogate: thermochemistry and regression come from "
            "different materials. Commercial ABS composition and printed bulk "
            "density vary. This combination is not validated for your grain; "
            "replace it with grade-specific composition, calorimetry and motor data."
        ),
        source_urls=(ABS_THERMO_SOURCE, ABS_REGRESSION_SOURCE),
        density_note=(
            "1050 kg/m^3 is the ABS wire density reported by Yu, not a measured "
            "printed grain density. Measure mass divided by net grain volume."
        ),
        thermo_note=(
            "+62.63 kJ/mol of C3.85H4.85N0.43 at 298.15 K; group-addition "
            "estimate for 50:43:7 butadiene:acrylonitrile:styrene mole fractions. "
            "This is an assumed copolymer composition, not a unique ABS repeat unit."
        ),
    ),
    "pla": FuelPreset(
        display_name="PLA",
        formula="C 3 H 4 O 2",
        fuel_rho_kg_m3=1240.0,
        # Retained solely to permit explicitly exploratory comparisons.
        # No primary motor-test source establishes this coefficient/exponent pair.
        fuel_reg_a_mm_s=0.03125,
        fuel_reg_n=0.442,
        fuel_reg_clamp_min_mm_s=MIN_RDOT_MM_S,
        fuel_reg_clamp_max_mm_s=MAX_RDOT_MM_S,
        fuel_h_cal_per_mol=-456100.0 / J_PER_CAL,
        fuel_rho_g_cc=1.24,
        confidence="LOW - exploratory only",
        thermo_confidence="LOW - heating-value estimate",
        regression_confidence="UNVERIFIED - placeholder",
        reference_note=(
            "Density: NatureWorks Ingeo resin data. Thermochemistry: Pedro et al., "
            "EUCASS 2025, estimated -456.10 kJ/mol. Regression coefficients are "
            "legacy exploratory placeholders without a verified test correlation."
        ),
        warning_note=(
            "PLA regression is unverified; a=0.03125 and n=0.442 must be replaced "
            "with measured GOX/PLA regression data. Formation enthalpy is a "
            "literature estimate from approximate heating value, not calorimetry "
            "of your filament. No validated Gox or O/F interval is claimed."
        ),
        source_urls=(PLA_DENSITY_SOURCE, PLA_THERMO_SOURCE),
        density_note=(
            "1240 kg/m^3 is nominal neat Ingeo resin density (specific gravity "
            "1.24); infill, additives and print voids require bulk-density measurement."
        ),
        thermo_note=(
            "-456.10 kJ/mol per C3H4O2 repeat unit, estimated by Hess's law from "
            "approximately 18 MJ/kg heat of combustion. LOW confidence for a "
            "specific grade; do not substitute lactide-monomer enthalpy."
        ),
    ),
    "paraffin": FuelPreset(
        display_name="Paraffin",
        formula="C 32 H 66",
        fuel_rho_kg_m3=920.0,
        # 1 g/(cm^2 s) = 10 kg/(m^2 s); preserve the correlation's rdot mm/s.
        fuel_reg_a_mm_s=0.488 / (10.0 ** 0.62),
        fuel_reg_n=0.62,
        fuel_reg_clamp_min_mm_s=MIN_RDOT_MM_S,
        fuel_reg_clamp_max_mm_s=MAX_RDOT_MM_S,
        fuel_h_cal_per_mol=-231300.0,
        fuel_rho_g_cc=0.92,
        # Only the explicitly supported average-flux upper bound is retained.
        valid_gox_max_kg_m2_s=369.0,
        valid_of_min=1.7,
        valid_of_max=2.3,
        confidence="CONDITIONAL - SP-1a / n-C32 surrogate",
        thermo_confidence="HIGH for solid n-C32H66; surrogate for wax",
        regression_confidence="CONDITIONAL - SP-1a / GOX",
        reference_note=(
            "NIST solid n-dotriacontane enthalpy; Karabeyoglu et al. (2003), "
            "SP-1a/GOX regression. Uncorrected fit recommends O/F 1.7-2.3; "
            "reported maximum average Gox is 369 kg/m^2/s."
        ),
        warning_note=(
            "The CEA card is pure solid n-C32H66; SP-1a is a paraffin-based "
            "formulation. Combining them is an exploratory surrogate, not a "
            "validated wax grade. The averaged regression fit is used locally "
            "in time; melt entrainment, additives, scale and O/F affect it."
        ),
        cea_card_name="Paraffin_C32H66",
        source_urls=(PARAFFIN_THERMO_SOURCE, PARAFFIN_REGRESSION_SOURCE),
        density_note=(
            "920 kg/m^3 is the nominal SP-1a density used in its original data "
            "reduction, not a universal paraffin or pure n-C32 density."
        ),
        thermo_note=(
            "NIST standard solid formation enthalpy -231.3 +/- 2.1 kcal/mol "
            "of n-C32H66. This is solid-phase data, not gas-phase enthalpy; "
            "commercial wax mixtures need a composition-matched card."
        ),
    ),
}
