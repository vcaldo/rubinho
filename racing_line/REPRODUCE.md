# Reproducing the Gheo Interlagos experiment

Run the PowerShell commands from the repository root. Read the [technical method](METHOD.md) for the solver, eligibility rule and comparison.

| Component | Version or input |
| --- | --- |
| Python | CPython 3.12.10 on Windows, standard library only |
| Simulator | BeamNG.drive Steam 0.41.0.0.332972, single player, normal speed, static time of day |
| Level | Gheo Interlagos at %LOCALAPPDATA%\BeamNG\BeamNG.drive\current\mods\Gheo_Interlagos.zip |
| Track revision | Four ZIP entry CRCs in the [calibration builder](../dashboard/build_map.py). The live workflow checks the installed ZIP against the [numeric calibration](../dashboard/interlagos.json). |
| Primary recording | [Human rolling lap 2](../human_runs/human_20261219_230824_832250_lap_002.json) |
| External recordings | The frozen [sample manifest](../experiments/samples.json) identifies public replay IDs, exact input hashes, selection rules and reasons for exclusions. The [input audit](../experiments/input-audit.json) covers both pages of the public leaderboard and the local aliases. |
| Test vehicle | Sunburst Rally Asphalt manual, vehicles/sunburst2/rally_am_asphalt.pc, clutch assist on |
| AI | Aggression 0.9, racing on, traffic avoidance off, Realistic. Follow the [launch procedure](../LAUNCH.md). |
| Measurements | rubinho.telemetry/1 with the unified AI and human collector. Two timed laps per start and an extra lap of route. The elapsed time, run-wide peak speed and damage keep their existing definitions. |
| Optimizer | interlagos-geometry-v1. The frozen optimizer plan records the full recipes, search and validation budgets and measurement-code fingerprints. |

No external model, weights or GPU runtime is used. A browser with JavaScript and Canvas is enough for the driving reference.

## Prepare the recordings and simulator

The main campaign uses every eligible source in the frozen manifest. Restore the sanitized public replay files into their original paths and verify the bytes before launching.

```powershell
python -B -m racing_line.samples --manifest experiments/samples.json --restore
python -B -m unittest discover -s tests -v
```

The restore command reads the public replay metadata and trace endpoints. It keeps the original sample rows in order and in their original units. The public time in milliseconds is converted to the seconds field of the offline format. A fingerprint mismatch stops restoration.

For a separate cohort use a new manifest path with the sample command. Selection prefers Sunburst manual recordings, then other Sunburst configurations, then earlier board rank. Only one eligible trace per driver and distinct submitted geometry is admitted. You can supply an offline local export with `--local ALIAS DRIVER FILE`. Keep that export outside the repository. The command takes only the importer fields and each sample's time, XYZ and heading to a sanitized copy. It records the original fingerprint and a local alias. The replay endpoints used by the public cohort need no account credentials.

Load the test car on Gheo Interlagos in single player, enable the MCP server in **Options → Advanced**, unpause and leave the car stopped. Keep other recorders stopped. Use the same car parts, tuning, environment and assists. If your MCP server uses a port other than 29292, put `--port NUMBER` before the action.

## Resume the frozen cohort

```powershell
python -B -u -m racing_line.campaign --manifest experiments/samples.json run
python -B -m racing_line.campaign --manifest experiments/samples.json report
```

The run command processes the primary recording first. For each eligible source it completes the seam-only reference, screens the planned candidates, selects the fastest eligible result and runs a separate alternating series. Use `--only primary`, `--only external` or a sample ID before `run` to limit the scope. Run the same command after an interruption. Completed sources are skipped. The program checks the input fingerprint and the common simulator conditions for new starts, then continues with the next recorded turn. One blocked source can be reported while the other recordings continue under the same game conditions.

The normal budget per source is three reference starts, up to three fixed candidates and one tracking refinement for each external recording, then six validation starts. The primary also screens a more conservative pace line. A reference can use up to 12 starts to obtain three eligible rolling laps. Each alternating series can use up to 12 starts. The primary may continue with the next ranked candidate if an alternating series cannot qualify enough laps. Each series starts with the reference. An interrupted pair resumes with the unmeasured turn.

The offline report rebuilds `comparison.md`, `comparison.csv` and `comparison.json` next to the manifest. Each driver stays separate. Eligible counts and exit and failure fields identify the displayed comparison and the whole history. The external median gives equal weight to completed per-driver gains. A best time with a detected exit is stored separately with its stage.

## Run one recording by hand

Use the source's own work directory. A compatible source is a complete forward Rubinho JSON lap with an initial direction and up vector, or a sanitized offline BeamLap file for GP track 1156. Each source keeps its own placement and timing gate. The human lap time only identifies the source.

```powershell
$lap = "human_runs/human_20261219_230824_832250_lap_002.json"
$work = "experiments/interlagos"
python -B -m racing_line --work $work --lap $lap reference
python -B -m racing_line --work $work --lap $lap generate smooth
python -B -m racing_line --work $work --lap $lap generate smooth-coarse --spacing 6.7
python -B -m racing_line --work $work --lap $lap generate pace --pace --reserve 1.15 --bending 4
python -B -m racing_line --work $work --lap $lap generate pace-safe --pace --reserve 1.95 --spacing 5 --bending 9
python -B -m racing_line --work $work --lap $lap test smooth smooth-coarse pace pace-safe
python -B -m racing_line --work $work report --csv
```

`reference` sends the normal thinned points with the existing seam correction. The frozen median and the 0.65 screening threshold live in `reference.json`. The `smooth` candidate changes the full lap. Use `generate` offline to save a reusable geometry JSON under `lines/`. Choose a new name for a changed line. The `test` command performs one independent start per listed line, so run it only for the unmeasured names when resuming by hand. The cohort runner handles these checks and generates the tracking refinement automatically.

| Option | Default | Effect |
| --- | ---: | --- |
| Reserve | 1.65 m | Painted-edge clearance before terrain adjustment |
| Tension | 0.00006 1/m² | Length cost relative to bending |
| Memory | 0.000000001 1/m⁴ | Pull toward recorded lateral positions |
| Spacing | 3.35 m | Resampling interval before the normal 3 m input thinning |
| Grip and braking | 0.9 g each | Lateral and longitudinal limits in the offline pace model |
| Power | 1.0 | Multiplier of the offline acceleration envelope |
| Bending | 1.0 s m | Additional offline bending cost for the pace refinement |

Choose the fastest eligible screened candidate. The name below is an example.

```powershell
$choice = "pace"
python -B -m racing_line --work $work --lap $lap validate $choice --series manual
python -B -m racing_line --work $work --lap $lap pack
python -B -m racing_line --work $work --lap $lap verify --audit
python -B -m racing_line --work $work --lap $lap guide $choice --series manual
python -B -m racing_line --work $work report --csv
```

The validator keeps the standing and rolling times, exits, uncertainty and failures in order. Only the fresh validation rolling laps that pass the wheel audit enter the medians. Screening and validation use different starts. A gain of at least 35% requires a candidate median at or below 0.65 of the validation baseline before display rounding.

## Inspect and reuse results

Raw game files and attempt journals are in `raw/<UTC-start-ID>/`. The portable ZIPs in `evidence/` preserve the original bytes. The manual `pack` command and the cohort runner preserve reference, screening, validation and failed starts. `runs/` contains both lap audits and their hashes. `attempts.csv` and `events.csv` include completed times and exit locations. The `diagnostics/` per-candidate files compare timing, brake and throttle use, line tracking and event locations in 100 m sections. The shared protocol fingerprints the collection code and the calibration.

Each study exports its confirmed selection as `best-line.json`. To drive it again with the same AI settings and regular launch, run the following command on the same level.

```powershell
python -B ai_lap.py --lap experiments/primary-preview/best-line.json --aggression 0.9 --no-live
```

Open the winning study's `drive.html` in a browser after validation. The map shows the submitted candidate, the actual candidate and seam-only AI trajectories and the original human line on request. Click the map or the speed plot for measured speed, gear, brake and throttle on both validation laps. Each group uses its actual lap nearest the validation median. `corners.csv` lists the first brake of at least 10%, the minimum speed and the first subsequent throttle of at least 90%, where the measured pedal crosses those thresholds.


## Versioned primary follow-up

The stock cohort remains on interlagos-geometry-v1. The separate [controller-response study](RESPONSE.md)
uses this campaign's frozen screening reference and fresh candidate and validation starts. Run the
primary-only repeat after the v1 runner stops. Keep both versions' work directories.

```powershell
python -B -u -m racing_line.followup --manifest experiments/samples.json --only primary run
python -B -m racing_line.followup --manifest experiments/samples.json report
python -B -m racing_line.envelope --work experiments/interlagos --series final-1
```

The [primary development study](DEVELOPMENT.md) tests variable node spacing and local adjustments
to rounded chords. The separate [approach-based spacing study](PREVIEW.md) tests a geometry change
motivated by the game's racing planner. Run these sequentially, with exclusive access to the game.
Each study uses its own alternating validation starts. See [the feasibility estimate](ENVELOPE.md)
for the assumptions behind the time bound.

To regenerate the reference-limit analysis and the best confirmed line index across the finished
studies, run the following offline commands from the same root.

```powershell
python -B -m racing_line.excursions --manifest experiments/samples.json
python -B -m racing_line.results --manifest experiments/samples.json --extra-primary experiments/primary-dev --extra-primary experiments/primary-preview --audit
```

The index projects each confirmed result back to its own validation series. Use the original
comparison for the transfer question. For the primary recording, the best confirmed candidate
across the separate studies determines which reusable geometry and guide to consult.
