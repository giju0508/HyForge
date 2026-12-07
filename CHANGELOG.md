# HyForge release history

HyForge now identifies the application as **0.5.0**. Application versions describe
the program, while the `schema_version` in setup/result JSON describes its file
format; these are separate values.

**Versions 0.1.0–0.4.0 below are retrospectively assigned development milestones.**
The retained source, executable and QA records did not identify themselves with
these version numbers. This document does not rename those older binaries, imply
that corresponding Git tags existed, or invent an original publication date.
Dates below are supported by the recorded reviews and verification notes.

## 0.5.0 Windows distribution refresh — 2026-09-21

- Rebuilt the unchanged 0.5.0 application as a Windows x64 portable distribution.
  Added a dated archive name, Korean quick-start instructions, accessible copies
  of the documentation, Python's license and a SHA-256 sidecar.
- Kept application and Windows file/product versions at 0.5.0. This is a
  packaging and installation refresh; no calculation or UI behavior was changed.
- Replaced the old local installation used by the Start Menu shortcut with the
  latest package. Removed superseded release ZIPs/executables and old build and
  diagnostic outputs after recording their paths, sizes and executable/ZIP hashes.
- Preserved historical source snapshots, changelog entries, QA logs and saved
  calculation outputs. Historical binary paths below describe removed artifacts.
- Verified 113 regression tests, the fuel regression validator, ZIP CRC/layout,
  EXE version metadata and a complete default calculation from the extracted EXE.

Current archive: `release/0.5.0-20260921/HyForge-0.5.0-Windows-x64-20260921.zip`.
[Detailed packaging and cleanup record](docs/changes_2026-09-21.md).

## 0.5.0 — 2026-09-19

Original versioned release: `release/0.5.0/HyForge/HyForge.exe`
(superseded binary removed on 2026-09-21; QA records retained).

### Oxidizer selection and reference-state evidence

- Added GOX, N2O and LOX selection. CEA construction and thermochemistry caches
  distinguish the selected oxidizer and reference card.
- GOX retains gaseous oxygen at 298.15 K. LOX uses the stock liquid-oxygen card
  at 90.18 K. N2O offers the stock normal-boiling liquid reference at 184.4 K
  and the stock gas reference at 298.15 K; the former is the N2O default.
- Displayed and exported reference information identifies the actual CEA card,
  elemental formula, temperature, enthalpy and sources. The N2O normal-boiling
  reference is not a pressurized-room-temperature tank-state calculation.
- Added explicit warnings that GOX-derived regression correlations are not
  validated for another oxidizer simply because a different CEA card is selected.
  The existing PLA regression placeholder remains unverified.
- Old setup files without oxidizer fields retain GOX behavior. Selecting another
  oxidizer changes the submitted configuration and marks an old result as stale.

### Analysis workspace and resolved geometry

- Analysis views use the available workspace without retaining the setup
  inspector beside the results; selecting a setup section restores its controls.
- Added a result operating-point card that uses the selected run's oxidizer,
  flow and nozzle configuration. It shows resolved flow, throat diameter, exit
  diameter and fixed expansion ratio, with manual/automatic mode labels.
- Derived exit diameter follows `De = Dt * sqrt(Ae/At)`. These dimensions do not
  define a manufactured nozzle contour or a thermal/structural design.
- Kept setup-only actions out of analysis views. Their footer and Ctrl+Enter
  return to the retained setup section; current setup evidence opens separately
  from the selected result's Model evidence page.
- Preserved the separation between current edited inputs, requested automatic
  constraints and the resolved configuration used for a saved result.

### Versioning and documentation

- Added `app_version.py` with version 0.5.0 and a Windows executable version
  resource. The application identity, release directory and executable metadata
  now have an explicit version.
- Added this reconstructed history and updated the workspace, build and oxidizer
  documentation. Prior verification records and source backups remain intact.
- Continued the existing numerical and UI regression coverage for manual and
  automatic flow/nozzle modes, snapshots, exports and cancellation. Current build
  verification is recorded separately from the older milestone counts below.

## 0.4.0 — 2026-09-19 · retrospective milestone

Corresponding retained distribution: `release/vertical-nozzle/`.

### Navigation

- Replaced duplicate horizontal result navigation with one left vertical rail.
  Setup became Design, Fuel Grain, Oxidizer, Nozzle and Solver; analysis retained
  Performance, Time series, Compare, Data and Model evidence.
- Split oxidizer flow/burn settings from the dedicated Nozzle page. Active
  navigation uses bold text; keyboard selection and scrolling reveal controls
  in short windows. Queued events preserve the selected view.

### Pressure-limit sizing

- Added automatic fixed-throat sizing from a peak chamber-pressure limit in bar
  absolute, while preserving manual throat input.
- Constructed a required-area envelope from total oxidizer-plus-fuel flow and
  CEA characteristic velocity. Sampling includes regression-depth/time grids,
  geometry merger/contact states and local peak refinement.
- Applied a 0.1% throat-area numerical allowance, then verified the resolved
  throat through the normal full-burn calculation. Unsupported, partial and
  early-burnout candidates cannot establish the requested full-burn constraint.
- Coupled Auto O/F to sizing: every oxidizer-flow candidate receives its own
  pressure-limited throat before its effective Isp is scored.
- Captured requested limits, resolved throat dimensions, sampled/refined pressure
  checks and sizing diagnostics in results and metadata. Pressure plots retain
  the selected run's limit after later edits.
- Added hidden-field parsing, error focus, save/load/history/export and
  cancellation checks for the new mode; old setup files default to manual throat.

Recorded verification: **99 tests passed**, plus the legacy regression validator.
The QA record includes analytic checks, actual CEA replay, six Tk size/scaling
conditions and native executable manual, automatic-nozzle and joint-auto runs.
The recorded numerical allowance is not a structural pressure rating.
[QA details](review/verification/vertical_nozzle_QA.md),
[source/build hashes and package record](review/verification/vertical_nozzle_manifest.json).

## 0.3.0 — 2026-09-19 · retrospective milestone

This groups the recorded `modern-ui` and subsequent `english-auto` stages. Their
original distributions and QA records are retained separately.

### Workspace and result history

- Rebuilt the interface around a navigation rail, input inspector, live geometry
  preview and result workspace. Added scrollable dashboards and usable chart
  minimum heights for smaller windows.
- Added six-run session history, comparison metrics and thrust overlays. Selecting
  an earlier result preserves edits; restoring a setup is a separate action.
- Separated material evidence for current inputs from evidence captured by a run.
  Added direct navigation to invalid fields and consistent preset-to-custom copying.
- Added data groups, pagination and correctly ordered displayed values; exports
  continue to include all data rather than only the visible page.
- Translated runtime interface labels to English and standardized explicit text
  fonts. Fixed selected-tab label movement and a hidden-page wrap-width oscillation.
- Deferred comparison/chart creation until needed and cancelled pending drawing
  callbacks when replacing or closing views.

### Automatic oxidizer-flow search

- Added a bounded search for the constant oxidizer flow with the best evaluated
  full-burn effective Isp for the current grain, regression law and nozzle.
- Used a logarithmic coarse search and bounded local refinement with an evaluation
  budget. Reported boundary selections, rejected candidates and refinement limits.
- Excluded incomplete/unsupported candidates, propagated cancellation and unexpected
  errors, and preserved the previous result when a run is cancelled.
- Separated the requested auto-flow seed and bounds from the actual selected flow
  in snapshots and exports. Resolved flow no longer falsely marks its own result stale.

Recorded verification progressed from **56 tests** for the modern workspace to
**76 tests** for English UI and Auto O/F, with the legacy validator passing in each
record. Native executable checks and source/package hashes were recorded.
[Modern UI QA](review/verification/modern_ui_QA.md),
[English/Auto O/F QA](review/verification/english_auto_QA.md),
[English/Auto O/F manifest](review/verification/english_auto_manifest.json).

## 0.2.0 — 2026-09-18 · retrospective milestone

Corresponding retained distribution: `release/HyForge/`.

### Numerical corrections

- Corrected the GOX-labelled calculation from RocketCEA's liquid `O2` card to
  its gaseous `GOX` card.
- Replaced independent Multiport circle sums with a shared continuous geometry
  model, including initial layout validation, union area, exposed burning arcs,
  port merger and casing contact. Preview and simulation use the same geometry.
- Defined Finocyl diameter as the overall rounded-tip diameter, validated its
  clearances and replaced the pixel-contour calculation with continuous boundary
  calculations and numerical quadrature.
- Added finite/domain checks for CEA outputs and choked-nozzle conditions; invalid
  states fail explicitly or terminate as clearly marked partial results.
- Required chamber-pressure convergence by a relative mass-flow equilibrium
  residual instead of returning an unconverged final iterate.
- Added adaptive regression integration, exact requested/burnout endpoints,
  minimum performance sampling and geometry-derived fuel consumption.
- Separated total impulse, effective Isp and time-mean Isp; prevented mass-balance
  violations from being hidden by display clamping.
- Reused combustion history for nozzle post-processing, bounded CEA caches,
  serialized in-process Fortran access and removed the scikit-image runtime need.

### Inputs, material evidence and UI fixes

- Validated finite numbers and integer fields before starting work. Parsed only
  active shape inputs and restored controls after errors/cancellation.
- Linked custom density units, stored run configurations and marked results stale
  after edits. Added setup/result JSON metadata and source provenance.
- Corrected cramped summary/input layouts, added scaling-aware scrolling and
  replaced clipped plot-end labels with internal legends.
- Audited ABS, PLA and paraffin composition, density, formation enthalpy and
  regression sources. Corrected source-backed values while preserving explicit
  low-confidence/conditional/unverified annotations.

Recorded verification: **41 tests passed** and the regression validator passed;
the developer PC also ran the packaged Single Port and Finocyl cases.
[Change record](docs/changes_2026-09-18.md),
[initial audit](review/HyForge_review_2026-09-18.md),
[initial release manifest](review/verification/release_manifest.json).

## 0.1.0 — original date unknown · retrospective baseline

This names the unversioned program captured before the 2026-09-18 overhaul. It is
an archival reference, not a newly validated or recommended release.

- Tk interface with Single Port, Multiport and Finocyl choices, ABS/PLA/paraffin
  presets and custom fuel inputs.
- RocketCEA-based chamber/nozzle calculations, fuel regression, summary/charts
  and a Windows PyInstaller packaging workflow.
- A legacy regression validator existed, but did not cover the oxidizer-card
  mismatch, shared geometry, mass conservation, pressure convergence or exact
  time endpoints subsequently identified by the audit.

Evidence: [baseline source snapshot](review/baseline_before_overhaul/README.md)
and the [2026-09-18 audit](review/HyForge_review_2026-09-18.md). The snapshot proves
the program existed by the audit; it does not establish its creation date or any
earlier release sequence.

## Reconstruction method and limits

This history was assembled on 2026-09-19 from the initial audit, its change record,
the retained `review/baseline_before_overhaul/`, `review/before_modern_ui/`,
`review/before_english_auto_flow/`, `review/before_vertical_nav_nozzle/` and
`review/before_0_5_0/` source snapshots, and the QA/manifests linked above.
Each later milestone describes changes relative to the preceding recorded stage.

Historical test counts are the counts recorded for those stages; they do not claim
the same test suite was run on every old binary. File hashes identify the captured
build inputs/artifacts, not motor-model accuracy. GUI scaling checks changed Tk
scaling, not Windows display settings. The records do not establish testing on a
clean machine without Python, physical motor validation, commercial-material
qualification, or a continuous-time/structural pressure guarantee.

No unavailable dates, Git tags, authorship claims or intermediate releases have
been inferred from file modification times. Keep this reconstruction separate from
future dated release entries and preserve the original evidence when updating it.
