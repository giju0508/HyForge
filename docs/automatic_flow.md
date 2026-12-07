# Automatic oxidizer flow

In **Oxidizer → Mass flow & burn duration**, choose **Manual flow** or **Auto O/F**.

Manual mode uses the entered constant mass flow of the selected oxidizer. Auto O/F searches between
the entered minimum and maximum flows and selects the evaluated constant flow
with the highest **effective specific impulse over the requested burn**:

`Isp,eff = total impulse / (consumed fuel + consumed oxidizer) / g0`.

The candidate calculation includes the selected oxidizer/reference card, current grain geometry, fuel density and
regression correlation, nozzle throat, ambient pressure, efficiency and burn
duration. When **Nozzle → Auto · Pc limit** is selected, each flow candidate first
receives a fixed throat sized against the entered peak pressure limit. With manual
nozzle sizing, the entered throat diameter is used for every candidate.
Each candidate uses the existing two-pass model to calculate its own
fixed nozzle expansion ratio with the selected averaging rule. This is not a
search at one fixed chamber pressure or a user-specified exit area.

The mass flow remains constant throughout the selected burn. O/F still varies
as the grain regresses; this feature does not simulate a feedback controller,
injector, tank blowdown or time-varying oxidizer flow.
The GOX-derived built-in regression correlations do not become validated for N2O
or LOX when the oxidizer is changed. See [oxidizer references](oxidizer_sources.md).

## Search and result interpretation

- A logarithmic coarse grid covers the supplied bounds. Up to two promising
  regions receive bounded local refinement, with at most 35 full simulations.
- Every candidate uses the normal solver and requested output interval. The
  winning result is reused at its original full precision.
- Partial combustion-model results and early burnouts are excluded, so a
  shortened burn cannot win by hiding its later performance.
- If no full-duration candidate is found, the application reports an error and
  keeps the previous result. Revise the bounds, grain, nozzle or requested time.
- Boundary selections and an exhausted refinement budget are reported. The
  returned value is the best **evaluated** candidate inside the bounds, not a
  guarantee of a global optimum or an experimentally validated motor setting.
- Material validity warnings, extrapolation and numerical regression clamps
  remain visible. Optimization does not establish missing regression data.
- Escape or **Cancel** interrupts the search and preserves the previous result.

**Performance** shows the selected flow, effective Isp and O/F range. The detailed
metrics include oxidizer mass flow. **Model evidence** includes
the objective, bounds, evaluation counts and warnings. The full candidate report
is included in exported JSON metadata.
The O/F plot's dashed CEA reference is evaluated at time-averaged chamber pressure;
it is a separate thermochemical reference, not a commanded O/F trajectory.

Setup JSON saves the chosen mode and bounds. Result metadata saves both the
submitted configuration and the resolved flow, plus the optimization report.
History selection preserves editor inputs. **Load selected setup** explicitly
restores the selected run's mode, bounds and other design inputs. Legacy setup
files with no flow-mode fields continue to open in manual mode.

## Definition sources

The effective-Isp objective follows the total-impulse/propellant-mass definition
in [NASA Glenn: Specific Impulse](https://www1.grc.nasa.gov/beginners-guide-to-aeronautics/specific-impulse/).
Thermochemical performance uses the existing RocketCEA calculation; its pressure,
mixture-ratio, area-ratio and ambient-pressure parameters are documented in the
[RocketCEA function reference](https://rocketcea.readthedocs.io/en/latest/functions.html).
The bounded full-burn search is a HyForge implementation choice, not a method
claimed to be prescribed or validated by these references.
