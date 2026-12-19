# Reproducing the Gheo Interlagos experiment

Read [the method](METHOD.md) first for the track-limit rule, solver and selection logic. Run commands in PowerShell at the repository root. None of the offline replay commands launches a car.

## What was used

| Component | Version or input |
| --- | --- |
| Python | CPython 3.12.10 on Windows, standard library only. Use `-B` to avoid bytecode files. |
| Simulator | BeamNG.drive Steam 0.41.0.0.332972, single player, normal speed, static time of day |
| Level | `gheo_interlagos`, installed as `%LOCALAPPDATA%\BeamNG\BeamNG.drive\current\mods\Gheo_Interlagos.zip` |
| Track revision | Four ZIP entry CRCs in [the calibration builder](../dashboard/build_map.py). The regular workflow reads the checked-in [numeric calibration](../dashboard/interlagos.json). No rebuild or Python 3.14 is required. |
| Human recording | [Rolling lap 2](../human_runs/human_20261219_230824_832250_lap_002.json). Each new campaign records the source SHA-256, game configuration and environment in `protocol.json`. |
| Vehicle | `sunburst2`, `vehicles/sunburst2/rally_am_asphalt.pc`, manual, clutch assistant on. The active parts and tuning must match. |
| AI | Aggression 0.9, racing on, traffic avoidance off, Realistic. The original [launch and shifting procedure](../LAUNCH.md) applies. No radius changes. |
| Measurements | `rubinho.telemetry/1`, two timed laps and one extra AI lap. Use the rolling result from each independent start. |

No external model, weights, driving data, package manager or GPU runtime is involved. A browser with JavaScript and Canvas is enough to open the driver reference. The code only needs the locally installed game for live measurement.

## Inspect a completed campaign

The trial data has been cleared. Use these commands after completing and packing a new campaign in the directory named below.

```powershell
$lap = "human_runs/human_20261219_230824_832250_lap_002.json"
$saved = "experiments/interlagos"
python -B -m racing_line --work $saved report
python -B -m racing_line --work $saved --lap $lap verify --audit
python -B -m unittest discover -s tests -v
```

`report` computes medians from the individual journals in `runs/`. Add `--csv` to rebuild `attempts.csv` and `events.csv`. The column `vs_selected_control_pct` compares each candidate rolling time with the selected reference. The column `vs_original_pct` stays blank unless the raw recording was measured separately. The table includes times with exits. Check eligibility before interpreting a gain. Only the alternating validation series decides the target.

`verify` independently regenerates the original script and the seam-only script from the source recording. It checks every submitted script hash, the archived target hash for each completed attempt and the protocol identity. `--audit` additionally opens the portable ZIPs for reference runs, optional seam comparisons, failed starts and validation, re-reads both timed lap files when present, recomputes wheel eligibility and compares the entire derived record. It uses the archived calibration fingerprint, so the mod and game are unnecessary for this check.

The test suite includes optional cases for historical recordings and a standalone Lua 5.1 interpreter. It can skip those cases on a clean Windows installation. The live path uses BeamNG's own Lua runtime.

## Run a new experiment

1. Select the input in `$lap`. Use a single compatible human `record_telemetry.py` or `record_lap.py` JSON from this circuit. It needs `info.time_s`, `info.distance_m` and a complete forward `path` of XYZ points with initial `dir` and `up`. Record a straight finish for the existing seam option. The older flat Lua files have a different format. The human recorder's clock is never used for comparing the AI's two lines.
2. Load the correct car in single player, enable the MCP server in **Options → Advanced**, use static time of day, unpause the simulation and leave the car stopped. Do not join BeamMP. Use the same car, configuration, assists and environment for the entire comparison. Keep other recorders stopped. Use the global `--port` option before the subcommand if the server does not use 29292.
3. Use a fresh work directory for a new experiment. Reusing an existing session resumes its recorded counts. The following commands actually drive the car.

```powershell
$lap = "human_runs/human_20261219_230824_832250_lap_002.json"
$work = "experiments/interlagos"
python -B -m racing_line --work $work --lap $lap reference
```

`reference` applies **only** the existing `--smooth-seam` operation to the normally loaded human line. It saves the median of at least three new eligible independent rolling laps in `reference.json`. Final validation uses the same corrected geometry for fresh reference starts. No earlier trial times are needed.

For an optional diagnostic in a separate fresh directory, run `reference --original` followed by `seam-control` there. This measures both versions, records the repeatability decision in `control.json` and writes the crossing diagnostics to `seam_analysis.json` and `seam.svg`. The command below reproduces a single corrected run directly through the original driver, outside the experiment journal.

```powershell
python -B ai_lap.py --lap $lap --smooth-seam --no-live
```

### Generate and test candidates

```powershell
python -B -m racing_line --work $work --lap $lap generate smooth
python -B -m racing_line --work $work --lap $lap generate pace --pace --reserve 1.15 --bending 4
python -B -m racing_line --work $work --lap $lap test smooth pace
python -B -m racing_line --work $work report --csv
```

`generate` works offline with the calibrated ZIP. It writes one JSON file in `lines/`. A different geometry needs a new name. The example `smooth` is a full-lap candidate. The seam-only reference is named `seam`. `test` measures each named target once. It requires a completed reference and blocks during an incomplete seam comparison. An exit never ends a trial. Keep the same work folder after a cancelled attempt. The saved cut times, partial trace when recoverable and failure reason remain available on resumption.

| Generation option | Default | Meaning |
| --- | ---: | --- |
| `--reserve` | 1.65 | Distance in metres from the stripes before terrain adjustments |
| `--tension` | 0.00006 | Cost of extra length relative to bending, in 1/m² |
| `--memory` | 0.000000001 | Pull toward recorded lateral positions, in 1/m⁴ |
| `--spacing` | 3.35 | Metres between resampled points. The existing thinning must leave every point intact. |
| `--pace` | off | Run the offline minimum-time refinement after smoothing |
| `--grip`, `--brake` | 0.9 each | Offline acceleration assumptions in g |
| `--power` | 1 | Multiplier of the offline acceleration envelope |
| `--bending` | 1 | Additional offline bending cost in s m |

### Validate the selected geometry

```powershell
$choice = "pace"
python -B -m racing_line --work $work --lap $lap validate $choice --series final
python -B -m racing_line --work $work --lap $lap pack
python -B -m racing_line --work $work --lap $lap guide $choice --series final
python -B -m racing_line --work $work report --csv
```

Use the name of the selected candidate instead of the example. Validation alternates the selected control with that candidate in complete pairs. At least three eligible rolling times per line are required. The report computes the gain from the two fresh validation medians. A failed trial occupies its original position. Resolve the cause and rerun the same command to continue. Give a new comparison a new series name. A guard stops a series after 12 attempts for investigation.

Raw game files are stored under `raw/<UTC start ID>/`. `pack` preserves their byte streams in the portable `evidence/` archives for references, optional seam comparisons, failures and validation. Search summaries retain both lap audits, splits, events and target hashes. The local raw directories also retain every search trace. No command rewrites the input human laps.

Open `drive.html` in a browser. Select a turn to zoom, click the map or the speed plot and use the arrow keys to advance by reference distance. The switch for the human route starts off. The measured AI lap nearest its validation median supplies the speed, selected gear, pedal positions and physical path. The dashed target is the reusable geometry. `corners.csv` lists the first brake reading of at least 10% in each section, the section minimum speed and the first throttle reading of at least 90% at or after that minimum. A missing threshold crossing leaves the cell empty. Those values describe a single simulated drive.
