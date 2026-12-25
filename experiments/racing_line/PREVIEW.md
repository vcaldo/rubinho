# Matching the line to the AI's approach

This primary-only study asks how to place the knots of an already promising line. It uses the same primary recording as the [development study](DEVELOPMENT.md). All measured parents used for geometry are search starts on this source. The calibrated engine remains the one from the initial median seam reference. Neither the external comparison nor a previous validation trajectory supplies training data.

## Motivation and timing

Two of the three controller-response screens went slower than [the headroom forecast](RESPONSE.md). The errors were +0.224 s on `width-seam`, −0.221 s on `power-coarse` and +0.626 s on `exit-pace`. The inputs had 443, 809 and 526 points respectively. One reason that fewer input points might affect the predictor is the simulator's internal subdivision of long chords. A denser *internal* route can have a different curvature peak from the submitted line. The estimate below is a hypothesis about the planner. We have no log of its internal node count.

The original six variable-density submissions and their execution order were already fixed. Before those cars ran, [prior.json](../primary-preview/prior.json) recorded the model's estimates for each. The 293-point `direct-regular` had 101 chords over the estimated length threshold. The 305-point `direct-power` and `direct-low` had 64 and 65. In contrast the forecast flagged only six of 526 on `exit-pace`. These counts are independent of wheel eligibility and are never used as lap times.

## What the simulator sees

For BeamNG.drive Steam 0.41.0.0.332972, the local file `lua/vehicle/ai.lua` under the game installation has SHA-256 `009fc888b9b1b8b9296d307ff143c8122b1581ffa0950b6e5e05dfc38dad9079`. Its default parameters `str` and `stt` give two time scales, 1 s and 0.5 s. For a chord starting d metres ahead of the car at speed v in m/s, the racing planner's length test has a threshold in metres

```text
H(v,d) = max(6, 0.5 v) + 0.5 max(0, d − max(20, v)).
```

At 20 m/s the near-field threshold is 10 m. At 30 m/s it is 15 m, rising to 17.5 m for a chord that begins 35 m ahead. During acceleration the tightest threshold can occur **before** the car reaches the chord. For every knot at cumulative XY distance s, [`preview.limits`](preview.py) linearly interpolates the estimated speed at s − d for d from 0 to 82 m in steps of 2 m, wrapping at the gate. The minimum over those H values estimates the largest length that might avoid subdivision. Beyond 82 m even the distance term at this car's limiter gives ample room for the maximum permitted chord. Divide the 3D length of each rounded chord by its estimated threshold. A ratio above one means exposure to this test. Count ratios over 0.95 separately to show near misses.

For previously measured lines, repeat this calculation with the actual rolling speeds at the closest dashboard station to each knot. The result remains an estimate. The real planner evaluates from an evolving route with smoothing, steering error, a moving plan horizon, another curvature criterion and finite ticks. Crossing this threshold does not guarantee a split and the absence of an estimated crossing does not guarantee unchanged knots.

## Changing the input

[`preview.Curve`](preview.py) takes the smaller of the two estimated thresholds at each knot, H*. For a ratio r and sagitta ε, request the following local length in metres.

```text
d = clamp(min(r H*, sqrt(8 ε / |κ|)), 3.35, 15.5)
```

Here κ is the same filtered forecast curvature used for the headroom model. The six default ratios are 0.68, 0.76, 0.82, 0.86, 0.90 and 0.925. Cross each with sagittas of 0.15, 0.22 and 0.30 m. Integrate the inverse spacing as in [the previous study](DEVELOPMENT.md), resample the parent with periodic cubic Hermite interpolation in XY and interpolate height along its chords. Preserve the exact initial XYZ and orientation. Round the remaining coordinates to millimetres. This changes the distribution of script points and the geometry of the resulting polygon.

### Measured wheel reserve

Small point shifts can matter. The narrowest supporting contact of `power-coarse` was 0.0305 m near station 2,180 m. A filtered average can smooth away such a short excursion. [`approach.Footprint`](approach.py) uses the recorded path and loaded contacts at every measured frame of the parent. Let m be its audited strongest hard-surface overlap. At that frame intersect the local leftward normal with the old and new polygons, yielding signed distances u and w. Use side a = +1 if the car is left of the local center and −1 otherwise. The new support estimate is

```text
m_new = m − a (w − u).
```

The sign is chosen so that a shift toward the same edge reduces the overlap. Applying this model to the unchanged parent exactly recovers its observed minimum. The approximation holds steering deviations, support side, wheel positions relative to the reference, tyre loads, surface class and the geometry of the local stripe fixed. It is most useful for small changes to the same parent. The live wheel audit is the only decision on eligibility.

If the minimum is below the requested floor, 0.28 m by default, move the nearest knot toward the center by the deficit plus 0.04 m and spread the displacement along the original normals with the same compact cubic profile as [direct refinement](DEVELOPMENT.md). Each correction covers 52 m either side. Check every frame again. Reject a correction larger than 0.80 m, a change in the protected gate region, a missing hard-surface projection or more than 18 corrections. The regular geometry checks still require the whole rounded polygon to run forward and clear the calibrated edges. Require at least 0.01 m sampled paint clearance. Recalculate both estimated split ratios on this candidate using its own predicted speeds and the measured parent speeds projected to the new knots. Reject a maximum above 0.99 in either test. Rank the survivors by the same three-scenario score as direct refinement. Save the tested schedules, corrections, rejections and scores.

The new JSON files carry the source fingerprint and an `approach` record with the measured parent and the chosen parameters. Their generic `recipe.spacing` is the mean XY distance. The recipe defaults for a fresh baseline solver are unused here. Only XYZ and the placement orientation enter the AI script.

## Offline commands

Run at repository root with the archived runs from the matching campaign. This uses the same standard library and local calibration as [REPRODUCE.md](REPRODUCE.md). No model downloads are required. The diagnostic can recompute measured residuals after the six development starts. `--freeze` was used only to preserve the original forecast before those screens. It refuses to overwrite a different snapshot.

```powershell
python -B -m experiments.racing_line.preview
$from = "experiments/response/primary"
python -B -m experiments.racing_line.approach --from-work $from --parent exit-pace preview-exit
python -B -m experiments.racing_line.approach --from-work $from --parent width-seam preview-width
python -B -m experiments.racing_line.approach --from-work $from --parent power-coarse preview-power
```

The commands use the original primary source in the manifest, check every parent submission and take no control of the simulator. No predicted velocity, gear, steering, pedal, wheel load or replay clock goes into the driving path. Changing knot spacing cannot substitute for an independent measurement.

## Extending the test after the development screens

The six development screens finished 1.21–1.76 s slower than the nominal point-based forecasts. The measured-speed version of the exposure calculation flagged 71–108 chords per input. The [exposure table](../primary-preview/exposure.csv) gives both estimates. Several effects can produce this pattern, including roughness, steering lag and acceleration during corner exit. Point redistribution tests the entire change together.

On the `direct-regular` search the least supported frame had only 0.0035 m left beyond the conservative pit requirement. Correcting the predicted wheel deficit still left every one of 18 redistributed proposals outside a painted boundary. The log for `preview-direct` records each rejection. The v4.1 option `--outline 0.06` adds a second deficit to the loop. It samples the entire polygon at intervals below 1 m and finds the least paint clearance, using the existing conservative pit boundary where paint cannot be resolved. Take the larger of the positive support and outline shortfalls, apply a 52 m half-width correction toward the center and retest both. Retain the same 0.04 m extra displacement. It can reduce the usable width, especially near an apex.

Use the six completed [development screens](DEVELOPMENT.md) to prepare the remaining alternatives.

```powershell
$from = "experiments/primary-dev"
python -B -m experiments.racing_line.approach --from-work $from --parent reference-shape preview-shape
python -B -m experiments.racing_line.approach --from-work $from --parent higher-power preview-high
python -B -m experiments.racing_line.approach --from-work $from --parent low-headroom preview-low
python -B -m experiments.racing_line.approach --from-work $from --parent direct-regular preview-direct
python -B -m experiments.racing_line.approach --from-work $from --parent direct-regular preview-inset --outline 0.06
python -B -m experiments.racing_line.approach --from-work $from --parent direct-power preview-inset-high --outline 0.06
python -B -m experiments.racing_line.approach --from-work $from --parent direct-low preview-inset-low --outline 0.06
python -B -m experiments.racing_line.approach --from-work $from --parent direct-power preview-dense --outline 0.06 --ratios 0.46 0.52 0.58 0.64
python -B -m experiments.racing_line.preview_study plan preview-exit preview-high preview-inset preview-inset-high preview-inset-low preview-dense
```

The [plan](../primary-preview/preview-plan.json) fixes the order and includes the generating version for every candidate. It covers the best v2 screen, the lowest offline score among the redistributed v3 seeds, all three corrected direct refinements and a denser schedule on the fastest v3 screen. The last two schedules on `direct-power` test a bigger margin from the estimated threshold at the cost of more points. The `plan` command reconstructs each selected line, checks the source, screen, script and rolling telemetry hashes, verifies the nominal and alternative forecasts, and refuses duplicate AI scripts.

## Drive and inspect

Only the first command needs exclusive control of the simulator. Resume with that same command. The runner rechecks the plan and the initial three seam references, skips completed screens, keeps any interruption in the journal and resumes at the next turn in an alternating series. The first six screens each get one start. The lowest eligible rolling clock wins, with start ID breaking ties. Validation begins with a fresh seam start and ends at the first pair boundary with at least three eligible laps on both sides. A maximum of six pairs per finalist applies. Advance to the next eligible screen only if the previous comparison was inconclusive.

```powershell
python -B -u -m experiments.racing_line.preview_study run
$lap = "human_runs/human_20261219_230824_832250_lap_002.json"
$work = "experiments/primary-preview"
python -B -m experiments.racing_line.preview --additional $work
python -B -m experiments.racing_line --work $work --lap $lap verify --audit
python -B -m experiments.racing_line.diagnose --work $work --lap $lap --series preview-1
python -B -m experiments.racing_line.braking --work $work --lap $lap --series preview-1
python -B -m experiments.racing_line.envelope --work $work --series preview-1
python -B -m experiments.racing_line.excursions --manifest experiments/samples.json --primary $work
python -B -m experiments.racing_line.results --manifest experiments/samples.json --extra-primary experiments/primary-dev --extra-primary $work --audit
```

If needed, take the actual validation suffix from `campaign-state.json`. All results continue to use the independent measured lap clocks, the common wheel audit and the unrounded 0.90 comparison. This stage uses one recording and cannot estimate a transfer effect on other drivers.

The [next primary study](BLEND.md) tests whether the strongest sections of several screens from the same source can work together on a full lap.

## A forecast made before the preview screens

An error in a lap model can come from the geometry the controller uses internally. A second forecast in [`springs.py`](springs.py) estimates two operations found in the local racing planner. The test only changes an array inside the calculator. Its outputs are a predicted duration and a count of internal points. Neither array nor estimate passes into `ai.driveUsingPath`.

Let dᵢ be a unit vector on chord i, rᵢ = dᵢ − dᵢ₋₁ and fᵢ = |rᵢ| rᵢ. Two times one minus the cosine of the local heading change equals |rᵢ|². This gives a stronger force at a more abrupt change. In one iteration project 2 fᵢ − fᵢ₋₁ − fᵢ₊₁ on the original node normal. Ignore an immediate reversal of displacement, clip each step to ±0.10 m and hold total lateral displacement within ±0.35 m. Recompute the chords. The cap approximates the room left when the game's default path radius is one car width and the planner reserves about 80% of that width.

From this relaxed curve compute the nominal speed and the minimum approach threshold H at every knot. When a horizontal chord exceeds H, insert its midpoint in XYZ. Apply eight more iterations with displacement capped at ±0.10 m from the expanded geometry. Forecast the resulting duration with the ordinary headroom model. At zero preliminary iterations, omit the second relaxation as well. This isolates what midpoint insertion alone would do.

We compared 0, 4, 16, 50, 145 and 360 iterations, each with and without splitting, on the 14 completed primary screens from v1 through v3. We minimized the mean absolute error of the rolling clock, giving every submission equal weight. Sixteen initial steps plus splitting reduced this *in-sample* error from 0.792 s to 0.441 s. Full-curve relaxation does not follow the real-time horizon. The game can insert only one new point at a time, vary the available width and retain a history of filtered curvature. The offline calculation processes the whole loop at once. Its parameters are estimates.

The [prospective forecast](../primary-preview/spring-prior.json) contains the training errors, six new predictions, code fingerprint and the IDs of all earlier screens. It was made after the preview order was fixed and before the first preview start. `--freeze` requires the original training screens and refuses to replace a different file. The second command compares the original and revised predictions on all six new measured lines. Later `--extra` checks are retrospective.

```powershell
python -B -m experiments.racing_line.springs --freeze
python -B -m experiments.racing_line.springs
python -B -m experiments.racing_line.springs --extra experiments/primary-blend
```

## What BeamNG measured

All six eligible screens were faster than the earlier full-lap screens used to generate them. Every measured-speed estimate had zero chords exceeding the length threshold. The small wheel and paint corrections also changed the polygons. These comparisons cannot isolate the effect of internal subdivision alone.

| Screen | Earlier line | Earlier time (s) | New time (s) | Saved (s) | Minimum observed support (m) |
| --- | --- | ---: | ---: | ---: | ---: |
| preview-exit | exit-pace | 127.300 | 126.735 | 0.565 | 0.4876 |
| preview-high | higher-power | 127.601 | 127.033 | 0.568 | 0.4215 |
| preview-inset | direct-regular | 127.535 | 126.700 | 0.835 | 0.3088 |
| preview-inset-high | direct-power | 127.334 | 126.568 | 0.766 | 0.3045 |
| preview-inset-low | direct-low | 127.568 | 126.734 | 0.834 | 0.2978 |
| preview-dense | direct-power | 127.334 | 127.001 | 0.333 | 0.3218 |

The 322-knot `preview-inset-high` beat the 415-knot version on the same parent by 0.433 s. Relative to `direct-power`, the faster proposal gained about 0.355 s through the first three groups and 0.220 s in T10. It gave up 0.027 s in the double right. The [next study](BLEND.md) tests whether the best of these groups can work together.

The [prospective forecast check](../primary-preview/spring-errors.json) lowered mean absolute timing error on the six new submissions from 0.572 s to 0.503 s. Both models were optimistic on every start. The relaxed model preferred `preview-inset-low` to `preview-inset-high` by less than 0.003 s. The measured result reversed their order by 0.166 s. This illustrates why the [local search](POLISH.md) checks two predictors and why the live measurement determines the finalist.

In [fresh alternating validation](../primary-preview/sectors-preview-1.md), the seam clocks were 137.568, 137.506 and 137.470 s. The new line took 126.635, 126.600 and 126.601 s. All six rolling laps qualified, with no damage. The median fell from 137.506 to 126.601 s, saving 10.905 s (7.931%). The required clock was 123.7554 s. The candidate's worst observed support was 0.3033 m.

All 13 groups were faster. The double right gained 1.540 s even though the median time on the brakes in that group increased by 0.13 s. The group's median minimum speed rose from 91.5 to 106.4 km/h. Over the whole lap, median brake time at 10% or more fell from 22.47 to 20.37 s, throttle at 90% or more rose from 73.67 to 75.77 s and neutral time fell from 2.60 to 1.60 s. Peak speed remained near 180.4 km/h. See the [interactive map](../primary-preview/drive.html) and [braking sheet](../primary-preview/braking.html).
