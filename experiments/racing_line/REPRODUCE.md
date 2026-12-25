# Reproducing the Gheo Interlagos experiment

[Current measurement status and restart point](CHECKPOINT.md) · [Local retention](ARCHIVE.md)

The frozen studies below used a standing lap and a rolling lap. Their plans require their original collector bytes. For a new campaign with this checkout use a fresh `--output` directory or the isolated [experimental short-start protocol](SHORT_START.md). The old evidence can still be audited offline.

## Goal and retained evidence

The current goal is **10%**. The screening limit is 0.90 times the median of the initial eligible seam starts. Validation recomputes 0.90 times the median of the fresh eligible seam starts and compares it with the candidate median before display rounding.

The [goal amendment](../goal-change.json) documents the maintainer's revision during the last start of the first independent confirmation. The original 35% study remains in the local `experiments/exports/goal-35/Interlagos-study.zip` at revision `89a0f19`. We recalculated thresholds and dependent checksums from the same measurements, retaining every raw attempt. No additional reference starts were assigned to the external group. A fresh run uses the 10% goal throughout.


Run the PowerShell commands from the repository root. Read the [technical method](METHOD.md) for the solver, eligibility rule and comparison.

| Component | Version or input |
| --- | --- |
| Python | CPython 3.12.10 on Windows, standard library only |
| Additional offline simulations | Rust 1.100.1, x86_64-pc-windows-msvc, only for the [controller models](ROLLOUT.md) and later optimizers that use them. The compiler builds temporary executables with the standard library. |
| Simulator | BeamNG.drive Steam 0.41.0.0.332972, single player, normal speed, static time of day |
| Level | Gheo Interlagos at %LOCALAPPDATA%\BeamNG\BeamNG.drive\current\mods\Gheo_Interlagos.zip |
| Track revision | Four ZIP entry CRCs in the [calibration builder](../../tracks/build_map.py). The live workflow checks the installed ZIP against the [numeric calibration](../../tracks/interlagos.json). |
| Primary recording | [Human rolling lap 2](../../human_runs/human_20261219_230824_832250_lap_002.json) |
| External recordings | The frozen [sample manifest](../samples.json) identifies public replay IDs, exact input hashes, selection rules and reasons for exclusions. The [input audit](../input-audit.json) covers both pages of the public leaderboard and the local aliases. |
| Test vehicle | Sunburst Rally Asphalt manual, vehicles/sunburst2/rally_am_asphalt.pc, clutch assist on |
| AI | Aggression 0.9, racing on, traffic avoidance off, Realistic. Follow the [launch procedure](../../LAUNCH.md). |
| Measurements | rubinho.telemetry/1 with the unified AI and human collector. Two timed laps per start and an extra lap of route. The elapsed time, run-wide peak speed and damage keep their existing definitions. |
| Optimizer | interlagos-geometry-v1. The frozen optimizer plan records the full recipes, search and validation budgets and measurement-code fingerprints. |

No external model, weights or GPU runtime is used. The solvers use short one-dimensional grids and banded systems. Simulator time dominates wall time. A browser with JavaScript and Canvas is enough for the driving reference. Node.js 20.10.0 is optional for the page logic test. The launch queue test can use LuaJIT, Lua 5.1 or a Lua 5.1 shared library selected through `LUA51_DLL`.

## Choose between replaying the evidence and running a new experiment

The original workspace includes measured starts and the plans derived from their IDs. Keep this workspace for resumption and offline verification. Do not copy its study plans into a new experiment. For a fresh measurement of the same cohort, start in a different directory with the source, calibration and advance input decisions. The following PowerShell uses Git to export tracked files from the chosen revision without any attempt logs or private exports.

```powershell
$fresh = Join-Path (Split-Path -Parent $PWD.Path) "rubinho-replication"
$bundle = "$fresh.zip"
if ((Test-Path -LiteralPath $fresh) -or (Test-Path -LiteralPath $bundle)) { throw "Choose an unused path" }
git -c core.autocrlf=false archive --format=zip "--output=$bundle" HEAD -- "*.py" "*.lua" dashboard tracks experiments/racing_line experiments/tests tests README.md LAUNCH.md AGENTS.md .gitignore .gitattributes experiments/.gitignore experiments/interlagos/.gitignore human_runs/human_20261219_230824_832250_lap_002.json experiments/samples.json experiments/input-audit.json experiments/optimizer-plan.json
if ($LASTEXITCODE) { throw "Source export failed" }
python -B -m zipfile -e $bundle $fresh
if ($LASTEXITCODE) { throw "Extraction failed" }
Set-Location -LiteralPath $fresh
```

In the new workspace restore the public samples as below. Use a fresh `--output` directory for a new protocol. The [v1 plan](../optimizer-plan.json) is a historical record. The game conditions are frozen on the first new preflight. Use the same line endings for every subsequent live start. A new measurement gets new start IDs, clocks, tracking errors and possibly different adaptive choices. Recomputing the original numerical results requires the original local evidence.

## Verify the original v1 plan

The collector and setup handling changed after the recorded study. A plan check against the current source will reject the old fingerprints. From the repository root, export the matching Git revision into an unused directory. This uses the historical module name and the exact code that matches `experiments/optimizer-plan.json`.

```powershell
$old = Join-Path $env:TEMP ("rubinho-v1-" + [guid]::NewGuid())
git -c core.autocrlf=false archive --format=zip "--output=$old.zip" 428090da636696a998f3e960dd0532274a97c1de
if ($LASTEXITCODE) { throw "Original source export failed" }
python -B -m zipfile -e "$old.zip" $old
if ($LASTEXITCODE) { throw "Extraction failed" }
Push-Location $old
try {
    python -B -m racing_line.campaign --manifest experiments/samples.json check-plan
    if ($LASTEXITCODE) { throw "Frozen plan mismatch" }
} finally { Pop-Location }
```

Keep the measured workspace and old archives intact. Its exact continuation needs the matching evidence, scripts and simulator conditions. Use the current entry point and a separate output directory for a new study.

## Prepare the recordings and simulator

The main campaign uses every eligible source in the frozen manifest. Restore the sanitized public replay files into their original paths and verify the bytes before launching.

```powershell
python -B -m experiments.racing_line.samples --manifest experiments/samples.json --restore
python -B -m unittest discover -s experiments/tests -v
python -B -m experiments.racing_line.followup --manifest experiments/samples.json plan
python -B -m experiments.racing_line.confirmation rules
```

The restore command reads the public replay metadata and trace endpoints. It keeps the original sample rows in order and in their original units. The public time in milliseconds is converted to the seconds field of the offline format. A fingerprint mismatch stops restoration.

For a separate cohort use a new manifest path with the sample command. Selection prefers Sunburst manual recordings, then other Sunburst configurations, then earlier board rank. Only one eligible trace per driver and distinct submitted geometry is admitted. You can supply an offline local export with `--local ALIAS DRIVER FILE`. Keep that export outside the repository. The command takes only the importer fields and each sample's time, XYZ and heading to a sanitized copy. It records the original fingerprint and a local alias. The replay endpoints used by the public cohort need no account credentials.

Open Gheo Interlagos in single player, enable the MCP server in **Options → Advanced**, unpause and leave the car stopped. Keep other recorders stopped. Each recording supplies its own saved setup for a fresh campaign. Use the same environment and assists across attempts. If your MCP server uses a port other than 29292, put `--port NUMBER` before the action.

## Run a fresh campaign or report the frozen cohort

```powershell
python -B -u -m experiments.racing_line.campaign --manifest experiments/samples.json --output experiments/recorded-setups --only primary run
python -B -u -m experiments.racing_line.campaign --manifest experiments/samples.json --output experiments/historical-car --historical-fixed-vehicle run
python -B -m experiments.racing_line.campaign --manifest experiments/samples.json report
```

For each eligible source the runner completes the seam-only reference, screens the planned candidates, selects the fastest eligible result and runs a separate alternating series. Use `--only primary`, `--only external` or a sample ID before `run` to limit the scope. Omit `--only` to process every eligible source in manifest order. For sources without a saved setup, pass `--legacy-vehicle-config PATH` to choose their car. The historical option deliberately uses the Rally Asphalt manual for every recording.

Run the same command after an interruption. The program checks the input fingerprint, effective setup and common simulator conditions before reusing prior results or starting the next attempt. An incompatible saved configuration stops the preflight with the reason. The historical archive can still be reported from its original root.

The normal budget per source is three reference starts, up to three fixed candidates and one tracking refinement for each external recording, then six validation starts. The primary also screens a more conservative pace line. A reference can use up to 12 starts to obtain three eligible rolling laps. Each alternating series can use up to 12 starts. The primary may continue with the next ranked candidate if an alternating series cannot qualify enough laps. Each series starts with the reference. An interrupted pair resumes with the unmeasured turn.

The offline report rebuilds `comparison.md`, `comparison.csv` and `comparison.json` next to the manifest. Each driver stays separate. Eligible counts and exit and failure fields identify the displayed comparison and the whole history. The external median gives equal weight to completed per-driver gains. A best time with a detected exit is stored separately with its stage.

## Run one recording by hand

Use the source's own work directory. A compatible source is a complete forward Rubinho JSON lap with an initial direction and up vector, or a sanitized offline BeamLap file for GP track 1156. Each source keeps its own placement and timing gate. The human lap time only identifies the source. These manual examples are for an independent experiment. The cohort runner already performs these stages and records each attempt.

```powershell
$lap = "human_runs/human_20261219_230824_832250_lap_002.json"
$work = "experiments/manual/primary"
python -B -m experiments.racing_line --work $work --lap $lap reference
python -B -m experiments.racing_line --work $work --lap $lap generate smooth
python -B -m experiments.racing_line --work $work --lap $lap generate smooth-coarse --spacing 6.7
python -B -m experiments.racing_line --work $work --lap $lap generate pace --pace --reserve 1.15 --bending 4
python -B -m experiments.racing_line --work $work --lap $lap generate pace-safe --pace --reserve 1.95 --spacing 5 --bending 9
python -B -m experiments.racing_line --work $work --lap $lap test smooth smooth-coarse pace pace-safe
python -B -m experiments.racing_line --work $work report --csv
```

`reference` sends the normal thinned points with the existing seam correction. The frozen median and the 0.90 screening threshold live in `reference.json`. Stop that source if it cannot establish a reference. The `smooth` candidate changes the full lap. Use `generate` offline to save a reusable geometry JSON under `lines/`. Choose a new name for a changed line. The `test` command performs one independent start per listed line, so run it only for the unmeasured names when resuming by hand. The cohort runner handles these checks and generates the tracking refinement automatically.

To run a single BeamLap source with the frozen budget and automatic resumption, use `python -B -u -m experiments.racing_line.campaign --manifest experiments/samples.json --output experiments/external-replay --only replay-3345 --legacy-vehicle-config vehicles/sunburst2/rally_am_asphalt.pc run`. For manual starts use the `input` from that row as `$lap`, an unused `$work`, and the same explicit config option. Omit `pace-safe` from the external candidate list. Never transfer geometry to a different source.

The launch pilot accepts the original recording and its confirmed optimized file with `python -B -m experiments.racing_line.pilot --work experiments/launch-pilot --lap $lap --best-line path/to/best-line.json --short-start 1080 next`. The pilot runs one start per invocation and freezes the setup across both launch modes.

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
python -B -m experiments.racing_line --work $work --lap $lap validate $choice --series manual
python -B -m experiments.racing_line --work $work --lap $lap pack
python -B -m experiments.racing_line --work $work --lap $lap verify --audit
python -B -m experiments.racing_line --work $work --lap $lap guide $choice --series manual
python -B -m experiments.racing_line --work $work report --csv
```

The validator keeps the standing and rolling times, exits, uncertainty and failures in order. Only the fresh validation rolling laps that pass the wheel audit enter the medians. Screening and validation use different starts. A gain of at least 10% requires a candidate median at or below 0.90 of the validation baseline before display rounding.

## Inspect and reuse results

Raw game files and attempt journals are in `raw/<UTC-start-ID>/`. The portable ZIPs in `evidence/` preserve the original bytes. The manual `pack` command and the cohort runner preserve reference, screening, validation and failed starts. `runs/` contains both lap audits and their hashes. `attempts.csv` and `events.csv` include completed times and exit locations. The `diagnostics/` per-candidate files compare timing, brake and throttle use, line tracking and event locations in 100 m sections. The shared protocol fingerprints the collection code and the calibration.

Each study exports its confirmed selection as `best-line.json`. To drive it again with the same AI settings and regular launch, run the following command on the same level.

```powershell
python -B ai_lap.py --lap experiments/primary-confirm/best-line.json --aggression 0.9 --no-live
```

Open the winning study's `drive.html` in a browser after validation. The map shows the submitted candidate, the actual candidate and seam-only AI trajectories and the original human line on request. Click the map or the speed plot for measured speed, gear, brake and throttle on both validation laps. Each group uses its actual lap nearest the validation median. `corners.csv` lists the first brake of at least 10%, the minimum speed and the first subsequent throttle of at least 90%, where the measured pedal crosses those thresholds.


## Versioned primary follow-up

The stock cohort remains on interlagos-geometry-v1. The separate [controller-response study](RESPONSE.md)
uses this campaign's frozen screening reference and fresh candidate and validation starts. Run the
primary-only repeat after the v1 runner stops. Keep both versions' work directories.

```powershell
python -B -u -m experiments.racing_line.followup --manifest experiments/samples.json --only primary run
python -B -m experiments.racing_line.followup --manifest experiments/samples.json report
python -B -m experiments.racing_line.envelope --work experiments/interlagos --series final-1
```

Execute the linked generation and planning steps in order, followed by each document's live command.
Keep exclusive access to the game. Each `run` command resumes the corresponding frozen study.
After v4, complete the [v6 offline reservation](POLISH.md#reproduction) before starting v5 in the
simulator. Complete the reserved slot using the v5 screens before starting v6.

| Study | Offline inputs and parameter choices | Saved work directory |
| --- | --- | --- |
| [v2 response](RESPONSE.md) | Initial seam calibration and v1 search results | `experiments/response/primary` |
| [v3 variable spacing](DEVELOPMENT.md) | Original time model, v2 response and normal offsets | `experiments/primary-dev` |
| [v4 approach spacing](PREVIEW.md) | Measured approach speeds, projected tyres and split limits | `experiments/primary-preview` |
| [v5 block combinations](BLEND.md) | Four measured sections drawn only from primary v2–v4 screens | `experiments/primary-blend` |
| [v6 local refinement](POLISH.md) | Lateral and longitudinal moves on v4 and v5 screens | `experiments/primary-polish` |
| [Independent confirmation](CONFIRMATION.md) | Identical file from the lowest validated median across v1–v6 | `experiments/primary-confirm` |
| [Adaptive primary search](ADAPTIVE.md) | Numbered waves, [simulation models](ROLLOUT.md), [mesh changes](MESH.md), [sector combinations](SCOUT.md) and [local correction](RESIDUAL.md) using only primary search feedback | `experiments/primary-explore` |

Use the original manifest and a different work folder per study. All later primary studies reuse
the initial three reference IDs only for screening. Each comparison has separate alternating
starts. See [the feasibility estimate](ENVELOPE.md) for the assumptions behind the time bound.

After the initial confirmation, generate each new wave and run it as in [ADAPTIVE.md](ADAPTIVE.md).
Use `python -B -m experiments.racing_line.explore check` to verify the current history. Resume planned
screens with `python -B -u -m experiments.racing_line.explore run`. Once all waves have been planned,
use `python -B -u -m experiments.racing_line.explore run --finish` to seal the order and complete
the independent alternating starts. The seal is permanent for that tag.

After v1 and v2 have stopped, the optional `--report-unavailable` step in [RESPONSE.md](RESPONSE.md)
records why a repeat could not start for a source lacking a reference. To regenerate the original
external table, the wheel maps and the final comparisons from local evidence, use these offline commands.

```powershell
python -B -m experiments.racing_line.campaign --manifest experiments/samples.json report
python -B -m experiments.racing_line.excursions --manifest experiments/samples.json
python -B -m experiments.racing_line.footprint --manifest experiments/samples.json
python -B -m experiments.racing_line.excursions --primary experiments/primary-explore
python -B -m experiments.racing_line.tradeoffs --manifest experiments/samples.json --paused explore
python -B -m experiments.racing_line.results --manifest experiments/samples.json --confirmation --paused explore --audit
python -B -m experiments.racing_line.resolution
python -B -m experiments.racing_line.overview
```

The saved search ends after the first of four planned screens in wave 11. Both `--paused explore` flags include its measured starts in the audit and screening report while preserving the original confirmation. If the study has since completed alternating validation, use `--extension explore` in both places. For the earlier state immediately after confirmation omit the `--primary` excursions command and both study flags. Keep later comparisons separate.
Use `comparison.csv` for transfer of the v1 procedure. The [final index](../validated.md)
and [CSV](../validated.csv) combine the fixed-line primary confirmation with the per-source
external outcomes. The [series CSV](../primary-studies.csv) retains the separate
selection measurements. The [screening report](../primary-screens.md) compares elapsed time,
support and surface contact for the primary search attempts. Its separate interval table uses no
validation times or external laps. The [driving instructions](DRIVING.md) explain offline playback,
braking, throttle and the wheel close-ups.

## Local archives

See [keeping a campaign accessible](ARCHIVE.md) for the versioned plans, local paths and verification of a second copy.

Run the offline checks above in the original checkout before making portable copies. The small archive needs only Python and the completed study. Creating the full archive also needs Git to list tracked project files. Use this command after the independent confirmation.

```powershell
python -B -m experiments.racing_line.bundle --full
```

- Open `experiments/exports/Interlagos-reference.zip` for the geometry, interactive map, braking sheet, validation clocks and comparison tables. Extract the files first and open `overview.html`. See `START-HERE.txt` for the winning folder. The CSV paths refer to the full workspace. Omit `--full` to create only this archive.
- Keep `experiments/exports/Interlagos-study.zip` private. It contains the original human recording, source code, numerical map, plans, saved candidate files, reports, per-start ZIPs and the public inventory. Only the sanitized public replay files are included for BeamLap. Each must match its expected path, replay ID, hash, course, direction and numeric eight-column sample format. The collector's original private exports remain outside both archives.

`bundle.py` checks the selected geometry and medians, verifies archived attempts against the unique-start ledger and reopens each output ZIP to check every member. Each copy includes `START-HERE.txt` and `SHA256SUMS.txt`. A changed bundle requires a separate directory such as `--output experiments/exports-2`. To audit the study on another machine, extract it to an unused directory, open PowerShell there and repeat the offline report commands above. Python reads each original start directly from its ZIP. No game installation, MCP server or network connection is required to recheck the archived times and wheel evidence.
