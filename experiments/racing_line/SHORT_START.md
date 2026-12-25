# Experimental short starts on Gheo Interlagos

The default AI protocol still times a standing lap and a rolling lap. A short start trades the standing lap for a shorter approach from rest. The question is whether the car reaches the gate in the same state and whether changing the approach changes the measured benefit of a line. Test each car and setup separately.

## What is measured

- The human recorder waits for a forward crossing of the GP gate or the gate in `--reference`. Use [manual placement or explicit teleport](../../README.md#experimental-short-start) before arming. The first file is a complete rolling cut. Check its entry speed even if it is the only lap. The older UDP recorder has its own wall clock and gate.
- The AI keeps the same 35 m gate through point 1 of the original input script. After thinning and any seam correction, walk backwards in XYZ over the millimetre coordinates, including the closing chord. Choose the closest existing vertex within 30 m of the request with at least 1.5 m estimated centre clearance from each painted edge and a forward tangent. This is a placement heuristic. It cannot certify tyre clearance, camber or grip.
- Rotate the closed AI loop to that vertex, derive forward and up from the adjacent chord and grade, and check the post-reset position there. Every original segment remains in the same direction. The gate and `target.json` remain in the original order. AI speed is free. The first loop includes a partial approach, so N timed laps use N + 2 loops to leave at least one full lap for braking. The default uses N + 1.
- [Launch checks](../../LAUNCH.md), Realistic, shifting, cancellation and reset handling apply to both modes. The simulation clock uses the first accepted frame beyond the line in the correct direction, with the original lateral test and half-lap distance filter between crossings. There is no interpolation of official lap times. Short starts need N + 1 crossings for N rolling laps. The first is `lap_001.json`. Its first sample is shared with the end of `approach.json`. The standing clock in full mode still includes preparation.
- `outlap` identifies the mode, one-based target index, XYZ point, planned distance in metres and, for short starts, requested distance and direction. The run's `entry` records the first opening frame of the rolling clock, including XYZ, speed `v` in m/s, simulation timestamp and cumulative damage. Each rolling lap also has its own entry sample. The distance in `outlap` follows the target. Actual distance driven may differ.
- The summary peak covers all accepted AI frames after placement and the mode check, including the approach. Damage is the maximum seen by GE over the run, including preparation. Each timed file's peak covers its saved samples only. Shorter exposure changes the chance of a peak, damage or an exit. Compare like protocols. `laps_s` contains only timed laps. The last rolling lap supplies `rolling_lap_s`.
- Campaign `wall_s` measures monotonic elapsed seconds from opening the attempt before installation through collection and the final conditions check or recovery. It excludes settling between attempts and offline processing. Standalone summary `wall_s` runs from the start command through telemetry export. Compare durations with the same boundary.
- The campaign audits the approach separately, including wheel exits. Its events have `start=approach` and no lap number. Standing and approach events stay visible in `attempts.csv` and `events.csv`. The rolling audit alone determines campaign eligibility after a successful start. On failure, inspect `attempt.json`, any saved approach, completed cuts and partial trace. A disconnect can prevent recovery. A failed start consumes its validation turn.

## Pilot before a campaign

Use the same Sunburst rally manual, setup, clutch assistant, static weather and time of day, normal simulation speed, racing on and aggression 0.9. Load Gheo Interlagos in single player, enable MCP and stop the car. Reserve the game for each attempt. The two targets are the archived primary recording with the campaign seam correction and the independently confirmed `polish-protected` geometry in `experiments/primary-confirm/best-line.json`. Both files must be available locally.

```powershell
python -B -m experiments.racing_line.pilot --work experiments/start-test-1080 --short-start 1080 next
python -B -m experiments.racing_line.pilot --work experiments/start-test-1080 report
```

Only `next` drives, for one independent attempt. Repeat it with the same arguments. Each block runs full reference, short reference, full optimized, short optimized. A failure stays in sequence. Aim for at least three eligible independent rolling laps per group, twelve starts if all qualify. The pilot also requires zero recorded damage, no detected exit anywhere in the attempt and a usable sector split for the clean comparison. Inspect unresolved wheel frames separately. Stop and investigate repeated failures. The offline report reads both folders, prints each attempt and shows medians and ranges once all groups qualify.

The first diagnostic sector runs from the unchanged opening sample to the 360 m station on the dashboard reference, the end of the first corner group. Only the diagnostic endpoint is interpolated. Review entry speed, XYZ and lateral displacement relative to the gate, sector and rolling times, spread, damage, exits and wall duration. The longitudinal coordinate can vary by a frame. Compare median shifts against the fresh full-start range for each target. Compare the change in the reference minus optimized advantage with the sum of their full-start ranges. A shift outside these ranges, larger dispersion, or repeated incidents calls for investigation. Use another directory and a longer approach if the car arrives too slowly. Small samples and frame quantization limit any equivalence claim.

For orientation, the earlier independent confirmation had rolling medians of 137.461 and 126.602 s, with ranges of 0.086 and 0.053 s. Its first-sector ranges computed with this definition were 0.107 and 0.054 s. Those archived runs do not enter the pilot.

### First block in BeamNG.drive 0.41

The pilot stopped after one complete block at the maintainer's request. The scope was checking single-lap collection and reuse. The Sunburst Rally Asphalt manual used the same conditions as the historical confirmation. All four rolling cuts passed the wheel audit. There were no detected exits, unresolved support, gaps or damage on the approach or timed laps. The two short attempts each saved one rolling file, with zero initial time and no standing cut. Offline re-auditing reproduced both records and the requested target hashes. Raw evidence and attempt tables are local under `experiments/start-test-1080/{full,short}/`.

| Target | Start | Target approach m | Entry m/s | Lateral m | First sector s | Rolling s | Wall s |
|---|---|---:|---:|---:|---:|---:|---:|
| Seam reference | Full | 4248.911 | 49.9734 | -0.783 | 11.3272 | 137.259 | 285.281 |
| Seam reference | Short | 1079.450 | 49.8087 | -0.773 | 11.3843 | 137.533 | 172.000 |
| Polish protected | Full | 4208.289 | 49.9914 | -0.792 | 10.6687 | 126.601 | 262.766 |
| Polish protected | Short | 1080.267 | 49.9811 | -0.773 | 10.6799 | 126.570 | 159.750 |

Lateral position is the signed horizontal displacement to the left of the original heading through the input point. Wall savings were **113.281 s (39.7%)** and **103.016 s (39.2%)**. The rolling differences were +0.274 s and −0.031 s. The measured advantage changed from 10.658 to 10.963 s. The 0.305 s difference exceeds the sum of the two historical ranges, but the fresh full-start reference itself was faster than the archived range. One start per combination cannot estimate current dispersion or establish bias. Keep the protocols separate.

The maintainer subsequently confirmed the human placement and recording workflow in the game. Two single-lap human files covered the full circuit without gaps and supplied usable AI geometry. The wheel audit flagged exits in both. Use `python -B -m experiments.racing_line.check_lap FILE` to check a recording independently of the AI pilot.

## New campaign and resume

Use the same prerequisites as the [cohort](REPRODUCE.md). Each command below uses the original manifest as input. Run only after deciding to proceed with a campaign.

```powershell
python -B -u -m experiments.racing_line.campaign --only primary --short-start 1080 run
python -B -m experiments.racing_line.campaign --short-start 1080 check-plan
python -B -m experiments.racing_line.campaign --short-start 1080 report
```

Repeat the first command to resume. Omit `--only primary` for the whole cohort with its available inputs. The default short root is `experiments/short-start/1080.0/`. A different distance has its own root. Supply `--output PATH` on all commands for another independent campaign, including a new full-mode baseline. The plan and per-source protocol pin settings, inputs, calibration and collector code. The old frozen plan rejects this collector. Leave historical directories intact and use their original revision for live resumption.

Every reference, screen, tracking refinement and validation start in a short campaign uses one rolling lap after the same requested distance along its own geometry. The actual vertex and distance can vary by line. The same three-start reference, ranking rule, alternating validation and 10% goal apply. Manual `python -B -m experiments.racing_line` stages also accept `--short-start 1080` before the action. Use one fresh `--work` per protocol and supply the same option on every driving action. Archived `verify --audit` reads the saved protocol.
