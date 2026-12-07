"""Explicit oxidizer reactant reference states for the installed RocketCEA cards.

These are fixed CEA input states, not tank, injector, vaporization or blowdown
models. In particular a normal-boiling liquid-N2O reference is not a saturated
room-temperature, self-pressurized N2O tank model.
"""
from __future__ import annotations

from dataclasses import dataclass


ROCKETCEA_CARDS_SOURCE = "https://rocketcea.readthedocs.io/en/latest/propellants.html"
NIST_OXYGEN_SOURCE = "https://webbook.nist.gov/cgi/cbook.cgi?ID=C7782447&Mask=4"
NIST_NITROUS_SOURCE = "https://webbook.nist.gov/cgi/cbook.cgi?ID=C10024972&Mask=5"
ROCKETPROPS_NITROUS_SOURCE = "https://rocketprops.readthedocs.io/en/latest/n2o_prop.html"


@dataclass(frozen=True)
class OxidizerPreset:
    key: str
    display_name: str
    cea_name: str
    formula: str
    state: str
    temperature_K: float
    h_cal_per_mol: float
    reference_note: str
    source_urls: tuple[str, ...]
    regression_warning: str | None = None
    reference_key: str = "standard"


_NON_GOX_REGRESSION_WARNING = (
    "Built-in fuel regression correlations are GOX-based and are not validated "
    "for this oxidizer/reference state. The supplied regression coefficients "
    "are preserved; calibrate them for the selected oxidizer, phase and feed conditions."
)

N2O_REFERENCE_PRESETS = {
    "liquid_nbp": OxidizerPreset(
        key="n2o", display_name="N2O", cea_name="N2O_nbp", formula="N 2 O 1",
        state="liquid normal-boiling reference", temperature_K=184.4,
        h_cal_per_mol=14583.0, reference_key="liquid_nbp",
        reference_note=(
            "HyForge interprets RocketCEA N2O_nbp as a normal-boiling liquid reference "
            "at 184.4 K and h=14583 cal/mol. These are the exact library card values; "
            "the stock NitrousOxide card does not include an explicit (L) phase tag. This cryogenic "
            "reference does not represent pressurized liquid N2O at room temperature; "
            "tank pressure, saturation, two-phase injection and blowdown are not modeled."
        ),
        source_urls=(ROCKETCEA_CARDS_SOURCE+"#n2o-nbp", NIST_NITROUS_SOURCE, ROCKETPROPS_NITROUS_SOURCE),
        regression_warning=_NON_GOX_REGRESSION_WARNING,
    ),
    "gas_298": OxidizerPreset(
        key="n2o", display_name="N2O", cea_name="N2O", formula="N 2 O 1",
        state="gas reference", temperature_K=298.15,
        h_cal_per_mol=19467.0, reference_key="gas_298",
        reference_note=(
            "HyForge interprets RocketCEA N2O as a gas reference at 298.15 K and "
            "h=19467 cal/mol (81.449928 kJ/mol); the stock card has no explicit (G) tag. "
            "This is the library's supplied reactant enthalpy (NIST lists 82.05 kJ/mol for gas), "
            "not a temperature/pressure-dependent tank model. It does not represent "
            "a saturated or pressurized liquid-N2O feed."
        ),
        source_urls=(ROCKETCEA_CARDS_SOURCE, NIST_NITROUS_SOURCE),
        regression_warning=_NON_GOX_REGRESSION_WARNING,
    ),
}

OXIDIZER_PRESETS = {
    "gox": OxidizerPreset(
        key="gox", display_name="GOX", cea_name="GOX", formula="O 2",
        state="gas", temperature_K=298.15, h_cal_per_mol=0.0,
        reference_note=(
            "RocketCEA GOX is O2 gas at 298.15 K with h=0 cal/mol, the elemental "
            "reference state. Mass flow is prescribed; tank density, blowdown "
            "and injector thermodynamics are not modeled."
        ),
        source_urls=(ROCKETCEA_CARDS_SOURCE, NIST_OXYGEN_SOURCE),
    ),
    "n2o": N2O_REFERENCE_PRESETS["liquid_nbp"],
    "lox": OxidizerPreset(
        key="lox", display_name="LOX", cea_name="LOX", formula="O 2",
        state="liquid", temperature_K=90.18, h_cal_per_mol=-3102.0,
        reference_note=(
            "RocketCEA LOX is O2 liquid at its 90.18 K card reference with "
            "h=-3102 cal/mol. O2 and LO2 are library aliases of this liquid card; "
            "GOX is a distinct gas card. Cryogenic feed heating, vaporization "
            "and injector thermodynamics are not modeled."
        ),
        source_urls=(ROCKETCEA_CARDS_SOURCE, NIST_OXYGEN_SOURCE),
        regression_warning=_NON_GOX_REGRESSION_WARNING,
    ),
}


def get_oxidizer_reference(cfg) -> OxidizerPreset:
    """Resolve a config's active oxidizer, ignoring inactive N2O settings."""
    key = cfg.oxidizer_key
    if not isinstance(key, str) or key not in OXIDIZER_PRESETS:
        raise ValueError("oxidizer_key must be gox, n2o or lox.")
    if key == "n2o":
        reference = cfg.n2o_reference
        if not isinstance(reference, str) or reference not in N2O_REFERENCE_PRESETS:
            raise ValueError("n2o_reference must be liquid_nbp or gas_298 when oxidizer_key is n2o.")
        return N2O_REFERENCE_PRESETS[reference]
    return OXIDIZER_PRESETS[key]


def regression_applicability_warning(cfg) -> str | None:
    """Shared UI/result warning without relabeling custom data as a GOX fit."""
    oxidizer = get_oxidizer_reference(cfg)
    if cfg.oxidizer_key == "gox":
        return None
    if cfg.fuel_key == "custom":
        return (f"{oxidizer.display_name}: custom regression coefficients are user supplied. "
                "Their applicability to this oxidizer, reference state and feed conditions "
                "has not been independently validated; HyForge preserves the supplied values.")
    return f"{oxidizer.display_name}: {_NON_GOX_REGRESSION_WARNING}"
