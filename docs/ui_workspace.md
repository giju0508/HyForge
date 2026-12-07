# HyForge UI workspace · 0.5.0 · 2026-09-19

## Workflow

One left vertical navigation contains every setup and analysis view. There is no duplicate horizontal workspace tab bar. **Setup** follows **Design → Fuel Grain → Oxidizer → Nozzle → Solver**; **Analysis** contains **Performance, Time series, Compare, Data, Model evidence**. Setup shows its input inspector alongside the design workspace. Analysis hides the inspector and gives the result the available workspace. Selecting a setup section or **Edit setup** restores the inspector. The current navigation item is highlighted; the result header names the displayed view.

Fuel Grain contains material properties and regression inputs. Oxidizer contains GOX/N2O/LOX selection, manual/automatic mass flow and burn duration. N2O alone shows the liquid normal-boiling versus 298.15 K gas-reference choice; its fixed reference state and non-GOX regression warning remain visible. Nozzle contains manual throat diameter or automatic pressure-limit sizing, ambient pressure, nozzle efficiency and expansion-ratio weighting. Numerical convergence and output settings remain under Solver.

- **Design:** Current initial cross-section, outer-diameter dimension, multiport center ring, initial fuel mass, total port area and initial oxidizer mass flux.
- **Performance:** Mean thrust, peak chamber pressure, total impulse and effective specific impulse. The operating point uses the selected run's actual oxidizer flow and throat; exit diameter is derived from that throat and the fixed expansion ratio. Actual/requested duration, termination reason, O/F range and fuel consumed/remaining provide context. Detailed metrics distinguish the output-sampled pressure peak from automatic sizing's sampled-and-refined verified peak. Switch between thrust/pressure trends and detailed metrics below.
- **Time series:** Shortcuts for thrust F, pressure Pc and O/F, plus a selector for other quantities. The plot toolbar supports zoom, pan and save.
- **Compare:** Metrics and thrust overlays for the latest 6 runs. Select a row to see percentage changes from the first retained run; double-click to open that result. Compare actual duration and termination conditions when interpreting partial results.
- **Data:** Choose Core performance, Fuel & geometry or All columns. Browse 250 samples per page and copy selected rows with Ctrl+C. CSV exports include every column and sample.
- **Model evidence:** Review the selected result's captured reactant state, termination diagnostics, applicability, confidence and primary-source links. Current setup evidence opens separately from Fuel Grain or Oxidizer, so editing the setup does not change the result's evidence.

## Input and result identity

Editing inputs marks the selected result as needing a new analysis. Tables, plots and exports continue to use the same Run ID and the configuration captured for that run.

Selecting a history entry does not change the inputs being edited. Use **Load selected setup** to apply that run's configuration. Exported JSON includes application version, Run ID, the requested and resolved configurations, the oxidizer reference, sources, termination reason and automatic-search/sizing reports when used. The actual selected automatic flow or throat is not mistaken for an edit to its own original request.

The history holds up to 6 runs in memory and is not restored after closing the app. Save setups and export results to retain them. Switching a preset to Custom copies its values so measured properties, such as bulk density, can be edited without re-entering the complete material card.

## Interaction and accessibility

- Setup's input inspector can be collapsed. Analysis hides setup controls automatically; selecting an input section opens it again.
- Analysis hides Open/Save setup controls, setup readiness and idle progress controls; its footer uses **Edit setup**. A running calculation still exposes progress and cancellation.
- Inputs are validated after a short typing delay. Select the error message to jump to the relevant section and field.
- Performance and comparison panels preserve a usable chart height in short windows; scroll vertically to reach all content.
- Ctrl+Enter: run from Setup, or return from Analysis to the retained setup section; Esc: cancel; Ctrl+S: save current setup; Ctrl+O: open setup; Alt+1–5: select an input section.
- The navigation scrolls in short windows; keyboard focus brings its selected button into view.
- Standard Tk/ttk controls retain keyboard focus behavior. Text identifies running, error and partial-result states in addition to color.
- Runtime interface labels use English. Explicit text fonts in the workspace use Segoe UI. The title and navigation footer display application version 0.5.0.

For numerical objectives and applicability, read the [automatic flow](automatic_flow.md), [nozzle sizing](nozzle_sizing.md), [oxidizer references](oxidizer_sources.md) and [fuel evidence](propellant_sources.md) guides. A displayed optimum or pressure limit describes the modeled calculation and its stated numerical checks.

## Packaged application

The current versioned executable is `release/0.5.0/HyForge/HyForge.exe`.
The earlier `release/vertical-nozzle/` distribution is retained as a historical milestone.
See [release history](../CHANGELOG.md) for the distinction between explicit version 0.5.0 and retrospectively assigned earlier milestone labels.

Extract the whole archive and keep the `_internal` directory beside the executable. Earlier distributions and source backups under `review/` are retained.
