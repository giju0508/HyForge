# Pressure-limit nozzle sizing

Pressure-limit mode chooses one fixed throat diameter for a requested design. The
constraint uses **sampled and refined chamber pressure in bar absolute**, not mean
pressure, initial pressure, gauge pressure, or nozzle exit pressure. The result is
a prediction of HyForge's quasi-steady model; it is not a measured pressure rating
or a structural qualification.

## Governing relation and units

For choked, one-dimensional, homogeneous, adiabatic, isentropic flow, the mass-flow
relation is `mdot = Pc * At / cstar`. NASA's *Thermochemically-Closed Sonic-Flow
Inversion*, section II, equation (1), states this relation and distinguishes the
ideal relation from an experimentally calibrated discharge coefficient.
[NASA primary report](https://ntrs.nasa.gov/api/citations/20260003123/downloads/Rodrigues_TSIF_AIAA_Aviation2026_STRIVES.pdf?attachment=true).

HyForge solves its rearranged form:

```text
mdot_total_kg_s = (mdot_oxidizer_g_s + mdot_fuel_g_s) * 0.001
At_m2 = pi * (throat_d_mm * 0.0005)**2
Pc_bar = mdot_total_kg_s * cstar(Pc_bar, OF) / At_m2 / 100000
```

The sum includes regressing fuel. The pressure-dependent characteristic velocity
requires a converged pressure solve. HyForge constructs RocketCEA's units wrapper
with `pressure_units="Bar"` and `cstar_units="m/s"`; raw RocketCEA defaults are
different. [RocketCEA units example](https://rocketcea.readthedocs.io/en/latest/simple_examples.html#simple-si-units-example).

NASA describes throat choking as Mach 1 flow and distinguishes throat area, which
sets the choked mass flow, from exit-to-throat area ratio, which determines exit
conditions. Consequently, throat sizing and expansion-ratio selection are separate
steps. [NASA rocket thrust](https://www1.grc.nasa.gov/beginners-guide-to-aeronautics/rocket-thrust/).

## Application to this model

The following are deductions from HyForge's equations, not an independent NASA
validation of this hybrid motor model:

1. At a fixed oxidizer flow, the current regression law depends on oxidizer flux
   and grain geometry. It does not include chamber pressure. Thus the geometry,
   fuel-flow and O/F histories can be evaluated before choosing the throat.
2. The area construction evaluates
   `mdot_total(t) * cstar(Plimit, OF(t)) / Plimit` over that history and takes its
   maximum, with SI units throughout. HyForge multiplies the resulting area by
   `1.001`, a 0.1% numerical area allowance. The area is converted to a diameter
   using `d_mm = 2000 * sqrt(At_m2 / pi)`.
3. The resolved diameter must be run through the normal pressure and fixed-nozzle
   calculation. The actual returned pressure trace, including the endpoints,
   determines whether the sampled pressure constraint passed. A sizing estimate
   alone is insufficient, particularly if the pressure solver or chemistry fails.
4. A partial combustion/nozzle-domain result cannot establish compliance over the
   requested burn. Early fuel burnout must also be distinguished from completion
   of that interval. Failed or unsupported candidates must not be labelled as a
   successful pressure-limited design.

This construction assumes the existing pressure-independent regression law and a
supported pressure solution. Adding pressure-dependent regression, injector flow,
tank blowdown or throat erosion would require a coupled sizing calculation.

## Choked-flow and fixed-nozzle constraints

The existing solver requires chamber pressure above ambient and checks
`Pc/Pamb` against RocketCEA's chamber-to-throat pressure ratio at each state.
`get_Throat_PcOvPe` supplies that ratio. This is the domain of HyForge's current
matched-expansion workflow, not a complete back-pressure criterion for every
converging-diverging nozzle with internal shocks.
[RocketCEA throat API](https://rocketcea.readthedocs.io/en/latest/functions.html#rocketcea.cea_obj.CEA_Obj.get_Throat_PcOvPe).

An excessively low pressure limit can leave no supported throat for the full
burn. Such a request must fail clearly. The expansion ratio remains fixed during
each final burn; a changing matched expansion ratio is an intermediate design
calculation. Ambient thrust uses the second return value, `CFamb`, from
`get_PambCf`, whose documented result also identifies underexpanded, overexpanded
and separated regimes. Pressure compliance alone does not establish acceptable
nozzle performance. [RocketCEA ambient performance](https://rocketcea.readthedocs.io/en/latest/ambient_isp.html#thrust-coefficient).

## Coupling with Auto O/F

When both modes are automatic, **each oxidizer-flow candidate needs its own
pressure-limited throat and fixed expansion ratio before its effective Isp is
scored**. Optimizing flow with one throat and resizing only the winning candidate
would optimize a different objective. The selected oxidizer flow and selected
throat stay constant throughout the final burn; O/F and pressure can change.

The score remains integrated impulse divided by consumed propellant mass and
standard gravity. Only candidates covering the required interval and satisfying
the pressure and model-domain checks are eligible. A bounded search returns the
best evaluated candidate, without a guarantee of a global optimum.

## Numerical interpretation and result evidence

The sizing envelope combines 201 uniform time samples, 257 uniform regression
depth samples and explicit geometry contact/merger states. It refines up to eight
of the largest detected local-maximum neighborhoods, with at most 32 evaluations
per refinement. The limiting refined state is pressure-solved with the selected
throat, and the complete normal burn is then simulated. Acceptance uses the
larger of that refined-state pressure and the final trace's sampled maximum.

These are finite searches, not a mathematical bound on every continuous-time
state. Narrow peaks, unrefined local maxima and model uncertainty remain distinct
limitations. The exported report separates `predicted_peak_pressure_bar`,
`verified_sampled_peak_pressure_bar` and `verified_peak_pressure_bar`, and reports
sample counts, refinement outcomes and the limiting regression depth. A smaller
output interval and a grid-convergence check can strengthen numerical evidence.

Any built-in numerical margin must be reported separately from the user's
pressure limit. It accommodates solver/sampling effects only to the extent
actually checked; it is not a physical safety factor. Do not silently reinterpret
the user's limit as a different pressure rating.

Saved results preserve the requested mode and pressure limit separately from the
resolved throat diameter, peak checks, area allowance, sample counts, coverage
and sizing diagnostics. The result time series retains its own sample times.
Restoring
an automatic run should restore the sizing request rather than treating its
resolved diameter as a new manual input.

Sources checked on 2026-09-19. Primary sources support the general relations and
RocketCEA API behavior. The sizing/search policy and finite-grid limitations above
are HyForge-specific engineering and software design decisions.
