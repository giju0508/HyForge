# HyForge 0.5.0

Hybrid-motor exploratory simulation for Single Port, Multiport and Finocyl grains,
with GOX, N2O and LOX reactant references.

Current Windows executable: `release/0.5.0-20260921/HyForge/HyForge.exe`.
Distribution ZIP: `release/0.5.0-20260921/HyForge-0.5.0-Windows-x64-20260921.zip`.
The local Start Menu shortcut uses the current copy at
`C:/LGJ_Rocketry/HyForge_windows/HyForge/HyForge.exe`.
Extract the complete distribution and keep `_internal` beside the executable.
[Packaging and cleanup record](docs/changes_2026-09-21.md) documents the current
ZIP, verification and removal of superseded binaries. The ZIP includes `README_KO.txt`.
[Release history](CHANGELOG.md) records the changes and their supporting QA evidence.
Milestones 0.1.0–0.4.0 were assigned retrospectively; 0.5.0 introduces explicit
application versioning. Application version and JSON `schema_version` are separate.

## Run and verify

```powershell
.\.venv\Scripts\python.exe main.py
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
.\.venv\Scripts\python.exe validate_fuel_regression.py
```

`requirements.txt` records the runtime versions used with Python 3.14 on Windows.
No account, network connection or external service is required for calculation.
Source links open externally only when selected.

## Workspace

The English workspace uses a dark navigation rail, a collapsible input inspector,
and one vertical navigation for setup and analysis views.
See [the UI workflow guide](docs/ui_workspace.md) for shortcuts and result-history behavior.
The selected navigation item uses bold text. The duplicate horizontal workspace tabs are removed.

- **Setup:** Design → Fuel Grain → Oxidizer → Nozzle → Solver. Each shape keeps its own dimensions.
- **Design:** live initial cross-section from the same geometry model used in the solver.
- **Performance:** results for the captured run configuration, including impulse and mass balance.
  Analysis views use the full result workspace; choosing a setup section restores its inspector.
  The operating-point card shows the actual selected flow, throat, expansion ratio
  and derived exit diameter, with the relation `De = Dt * sqrt(Ae/At)`.
- **Time series / Data:** selectable charts and paged numerical data. Legends remain within the plot.
- **Model evidence:** reactant state, assumptions, material confidence, source links and warnings.
- **Run / Cancel:** background calculation with cancellation. Changing inputs marks existing results as stale.
- **Save / Load setup:** JSON configuration. Results export includes CSV and a JSON metadata sidecar;
  plot export preserves the run snapshot.
- **Comparison:** up to six independent runs in the current session; selecting a run preserves current edits.
  A separate restore action applies its settings. History is not persisted across app restarts.
- **Auto O/F:** choose manual flow or a bounded, grain-aware search for the constant
  oxidizer flow with the highest full-burn effective Isp. See [automatic flow](docs/automatic_flow.md)
  for the objective, eligibility rules, result metadata and model limits.
- **Auto nozzle:** enter a throat diameter or set a peak chamber-pressure limit in
  bar absolute. A fixed throat is sized and verified over the full requested burn.
  With Auto O/F, each flow candidate receives its own pressure-limited throat.
  See [nozzle sizing](docs/nozzle_sizing.md).
- **Oxidizer:** select GOX, N2O or LOX. N2O has explicit normal-boiling liquid-reference
  and 298.15 K gas-reference options. See [oxidizer references](docs/oxidizer_sources.md)
  for the supplied card values and their limits.

## Numerical model

GOX remains the default and uses RocketCEA's gaseous oxygen card at 298.15 K.
LOX uses the liquid-oxygen card at 90.18 K. N2O defaults to the stock `N2O_nbp`
reference at 184.4 K; its gas option uses `N2O` at 298.15 K. These are fixed reactant
energy references, not tank-state models. Fuel cards use 298.15 K. Oxidizer mass flow
remains constant within each run, either entered manually or selected by Auto O/F.
Switching oxidizer does not validate or automatically replace GOX-derived fuel
regression coefficients. Non-GOX runs retain an explicit applicability warning.

Regression is uniform normal recession using `rdot [mm/s] = a * Gox [kg/(m² s)]^n`.
Grain ends and casing are inhibited. Multiport uses equally spaced ports on one ring;
blank ring radius chooses a feasible ring with initial clearances. Union areas and
exposed burning arcs account for merger and casing contact. Remaining fuel slivers
are assumed to remain mechanically retained. Finocyl uses rounded radial slots;
**Fin D means the overall diameter including rounded tips**. Fin width must not
exceed Core D, and Fin D must be at least Core D + Fin width and smaller than Fuel OD.
The retired pixel/profile parameters are accepted in old files but are not used.

Regression is integrated adaptively, independently of the output step. The maximum
time step also bounds performance samples; at least 201 samples are used to avoid
coarse-grid impulse and expansion-ratio integration errors. Exact requested end
times and supported fuel-burnout endpoints are included. Fuel consumption is derived
from lost grain volume, so it cannot exceed the initial modeled fuel mass.

Chamber pressure must converge to `Pc = mdot * c* / At`. Invalid CEA outputs and
unchoked conditions are rejected. When the model becomes invalid after a valid burn
interval, the result is explicitly marked **partial / combustion model limit** and
stops at the last supported state. Remaining fuel is reported; later thrust and
oxidizer delivery are not predicted. This is not reported as complete fuel burnout.

The nozzle uses a constant expansion ratio selected from time- or thrust-weighted
matched expansion ratios. This averaging rule is a design heuristic, not a global
nozzle optimizer. Total impulse is the time integral of thrust; effective Isp is
impulse divided by consumed propellant mass and g0. Time-mean Isp is reported separately.
Nozzle efficiency is a simple multiplier on thrust, not an injector or combustion-efficiency model.

## Material evidence

Read [the source audit](docs/propellant_sources.md) before interpreting preset comparisons.
ABS thermochemistry is an assumed literature composition, PLA formation enthalpy is
a heating-value estimate, and PLA regression remains an explicitly unverified placeholder.
Paraffin combines pure solid n-C32 thermochemistry with an SP-1a regression correlation.
None of these combinations verifies a particular commercial filament or cast wax.
The UI and exported metadata carry the confidence level, sources and applicable conditions.
For custom fuels, density in g/cm³ is derived from the entered bulk density in kg/m³.

The original audit is in `review/HyForge_review_2026-09-18.md`. Source snapshots before
this overhaul are in `review/baseline_before_overhaul/`.

## Windows release build

Build the current version into its own directory from the repository root:

```powershell
.\.venv\Scripts\python.exe -m PyInstaller --noconfirm --distpath release/0.5.0-20260921 --workpath build/distribution-20260921 Hyforge.spec
```

The application version is defined in `app_version.py`; the Windows version
resource is `packaging/windows_version_info.txt`. Keep both values aligned when
making a future release. `Hyforge.spec` owns packaging and includes the version
resource. The release executable and runtime must have this layout:

```text
release/0.5.0-20260921/
  HyForge/
    HyForge.exe
    _internal/
      python314.dll
      rocketcea/
        _version.py
      ...
```

The older convenience command `scripts/build_windows.ps1` still builds into
`dist/` and creates `dist/HyForge_windows.zip`. It:

- upgrades `pyinstaller` and `pyinstaller-hooks-contrib`
- deletes `build/` and `dist/`
- runs PyInstaller with `--clean` through `Hyforge.spec`
- keeps UPX disabled through `upx=False` in `Hyforge.spec`
- creates `dist/HyForge_windows.zip`
- verifies the executable and runtime layout

`HyForge.exe` must stay beside `_internal`, never inside `_internal`.

Release ZIP layout:

```text
HyForge/
  HyForge.exe
  _internal/
    python314.dll
    ...
```

Installer shortcuts must target:

```text
<install_dir>\HyForge.exe
```

Do not target:

```text
<install_dir>\_internal\HyForge.exe
```

## Distribution verification

The retained QA records describe tests on the development PC. They do not establish
testing on a separate clean Windows machine without Python. For that portability check:

- unzip the complete release ZIP
- confirm `HyForge.exe` and `_internal` are at the same level
- confirm `HyForge\_internal\rocketcea\_version.py` exists
- run `HyForge\HyForge.exe`
- confirm there is no `HyForge\_internal\_internal` directory
- confirm any installer shortcut points to `<install_dir>\HyForge.exe`
- confirm the application and Windows file properties identify the intended version

Superseded release, build and diagnostic binaries were removed on 2026-09-21
at the owner's request. Historical changelog entries, source snapshots and QA
records remain available; binary paths in those older records are historical.
The current versioned path is `release/0.5.0-20260921/HyForge/HyForge.exe`.
