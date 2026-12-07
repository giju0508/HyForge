# Oxidizer reference states and sources · HyForge 0.5.0

HyForge supports GOX, N2O and LOX. These choices select fixed **CEA reactant
energy reference states**. They do not add a tank, injector or two-phase feed
model. GOX remains the default for new designs and older setup files.

## Supplied cards and units

The values below are the stock RocketCEA input-card values used by HyForge.
Enthalpy is per mole of the displayed chemical formula; temperature is the
reactant reference temperature. The values are not all standard formation
enthalpies at 298.15 K.

| UI selection | Configuration | CEA card | Formula | Reference temperature | Card enthalpy |
| --- | --- | --- | --- | ---: | ---: |
| GOX | `oxidizer_key="gox"` | `GOX` | O2 | 298.15 K | 0 cal/mol |
| LOX | `oxidizer_key="lox"` | `LOX` | O2 | 90.18 K | −3102 cal/mol |
| N2O, liquid normal-boiling reference (default N2O option) | `oxidizer_key="n2o"`, `n2o_reference="liquid_nbp"` | `N2O_nbp` | N2O | 184.4 K | 14583 cal/mol |
| N2O, gas reference | `oxidizer_key="n2o"`, `n2o_reference="gas_298"` | `N2O` | N2O | 298.15 K | 19467 cal/mol |

RocketCEA explicitly tags its GOX card `O2(G)` and its LOX card `O2(L)`.
The stock `O2` and `LO2` names are aliases of the **liquid** oxygen card;
HyForge therefore uses the explicit `GOX` name for gaseous oxygen.
See the official [GOX](https://rocketcea.readthedocs.io/en/latest/propellants.html#gox)
and [LOX](https://rocketcea.readthedocs.io/en/latest/propellants.html#lox) cards
and the developer's [input-card source](https://github.com/sonofeft/RocketCEA/blob/master/rocketcea/input_cards.py).

### N2O interpretation and evidence limits

The stock [N2O_nbp card](https://rocketcea.readthedocs.io/en/latest/propellants.html#n2o-nbp)
supplies 184.4 K and 14583 cal/mol. HyForge interprets this as a liquid
normal-boiling reference. **The card itself does not contain an explicit `(L)`
phase tag.** The same developer's [RocketProps liquid-N2O property table](https://rocketprops.readthedocs.io/en/latest/n2o_prop.html)
lists a normal boiling temperature of 332.4 degrees Rankine, approximately
184.67 K. [NIST phase-change data](https://webbook.nist.gov/cgi/cbook.cgi?ID=C10024972&Mask=4)
also include a vaporization enthalpy measurement at 184.7 K. These support the
normal-boiling context; they do not independently establish the exact stock
184.4 K/14583 cal/mol pair. HyForge preserves the supplied card values.

The stock [N2O card](https://rocketcea.readthedocs.io/en/latest/propellants.html#n2o)
supplies 298.15 K and 19467 cal/mol, without an explicit `(G)` phase tag.
HyForge interprets it as the gas reference. Using 1 cal = 4.184 J, its supplied
enthalpy is **81.449928 kJ/mol**. [NIST gas-phase thermochemistry](https://webbook.nist.gov/cgi/cbook.cgi?ID=C10024972&Mask=1)
lists a standard gas formation enthalpy of **82.05 kJ/mol**. The difference is
0.600072 kJ/mol, about 0.73%; the stock card is retained for reproducibility,
not presented as an exact match to that NIST value.

The two cards also use different temperatures. Their enthalpy difference must
not be treated as a latent heat measured at one temperature.

## What selecting an oxidizer changes

- The selected CEA card, including its supplied reactant enthalpy and temperature,
  is used in chamber/nozzle thermochemistry, flow optimization and pressure-limit
  sizing. Cache identity distinguishes oxidizer and N2O reference state.
- Model evidence and result metadata capture the actual selected reference,
  source URLs and applicability notes. Result views retain their captured state
  after the setup editor changes.
- Saved setups retain `oxidizer_key` and `n2o_reference`. The latter is active only
  for N2O. Older files without these fields load with GOX and the default N2O option.

## What remains outside the model

Oxidizer flow is prescribed and constant during a run. HyForge does not calculate
tank density or pressure, saturation, feed heating, liquid vaporization,
two-phase injector behavior or blowdown. In particular, the cryogenic 184.4 K
N2O reference is **not pressurized liquid N2O at room temperature**. The LOX
reference similarly does not model the cryogenic feed system.

Changing a reactant card does not validate a fuel regression correlation for
that oxidizer. Built-in fuel correlations are GOX-based; the PLA correlation
already carries an unverified-placeholder warning. N2O and LOX preserve the
supplied coefficients and show an explicit applicability warning. Custom
coefficients remain user supplied and require their own applicable evidence.
Auto O/F and auto nozzle sizing operate on that selected model and do not remove
its material or feed-state limitations. See the [fuel source audit](propellant_sources.md),
[flow search](automatic_flow.md) and [nozzle sizing](nozzle_sizing.md).

## Verification provenance

The reference audit checked the installed RocketCEA cards against the official
published card list and developer source, then compared N2O's interpretation
with the primary property references above. This is a card/provenance audit;
it is not experimental validation of an oxidizer/fuel pair or of a tank/feed
system. The release's software checks are recorded separately in its QA record.
