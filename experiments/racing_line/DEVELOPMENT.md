# Primary development after the cohort methods

This study asks whether the car can carry more speed with a better distribution of script points and a second pass on the submitted geometry. The [v1 method](METHOD.md) optimizes a fine grid and samples it at one interval. The [v2 model](RESPONSE.md) adds steering and acceleration tradeoffs inferred from the primary screens. Both still use constant spacing. The following calculations use the primary recording, local course and **only that source's own** initial seam calibration and `pace` screen. The follow-up is separate from the external effect estimates.

## How to reproduce it

Use the repository root, the initial primary campaign on the updated collector, Python 3.12.10 and the same game and mod as in [REPRODUCE.md](REPRODUCE.md). No model weights, numerical libraries or GPU software are required. The search uses scalar operations on about a thousand ordered sections, a narrow band solve and repetitions of a small number of deterministic vehicle forecasts. The simulator continues to own the GPU.

```powershell
$lap = "human_runs/human_20261219_230824_832250_lap_002.json"
$work = "experiments/interlagos"
$dev = "experiments/primary-dev"
python -B -m experiments.racing_line.variants --work $work --lap $lap --output $dev generate
python -B -m experiments.racing_line.direct --work $work --lap $lap --folder $dev --seed reference-shape --unconstrained-diagnostic risk-prototype
python -B -m experiments.racing_line.direct --work $work --lap $lap --folder $dev --seed reference-shape --floor 0.32 direct-regular
python -B -m experiments.racing_line.direct --work $work --lap $lap --folder $dev --seed higher-power --floor 0.32 direct-power
python -B -m experiments.racing_line.direct --work $work --lap $lap --folder $dev --seed low-headroom --floor 0.32 direct-low
python -B -m experiments.racing_line.variants --work $work --lap $lap --output $dev plan
```

All commands above are offline. Use a fresh output directory to recompute the 11 solutions. In an existing directory the generator checks the recorded parameters and scores. The logs under `offline/` retain rejected candidates and the chosen point distribution. The control file [development-plan.json](../primary-dev/development-plan.json) lists the six preselected shapes, ordered starts, fingerprints and forecasts.

The following `run` command requires exclusive access to the game. It resumes the screens and alternating validation by ID. The other commands use only local files.

```powershell
python -B -u -m experiments.racing_line.variants --work $work --lap $lap --output $dev run
python -B -m experiments.racing_line --work $dev --lap $lap verify --audit
python -B -m experiments.racing_line --work $dev --lap $lap report --csv
python -B -m experiments.racing_line.diagnose --work $dev --lap $lap --series development-1
python -B -m experiments.racing_line.excursions --manifest experiments/samples.json --primary $dev
python -B -m experiments.racing_line.results --manifest experiments/samples.json --extra-primary $dev --audit
```

Use the series suffix from the completed comparison if it differs from `development-1`. The last command builds [validated.md](../validated.md) and [validated.csv](../validated.csv) once the studies are packed. The index selects the lowest **candidate median** within each source across completed comparisons and preserves its paired baseline, validation counts, script path and file digest. It also checks the [unique-start ledger](RESPONSE.md#read-the-evidence). Use the v1 and v2 tables separately when assessing transfer. A table of the fastest observed choices across studies would favor the more extensively tested recordings.

## From a continuous line to controller input

The two different point densities of the same v1 smoothed curve produced different rolling times. The coarser one gained about half a second on its screen. The local racing planner uses a short preview of successive chords, subdivides some long chords as the car approaches and smooths curvature. The spatial distances it sees depend on the input point distribution. A very long chord across a tight corner can cross paint. Very short chords magnify position rounding and reduce effective preview.

[`variants.Experiment`](variants.py) starts from the same projected tyre footprint, corridor, quadratic initialization and joint time model as the v2 `exit-pace` proposal. The 11 settings in `SHAPES` vary the safety reserve, lateral and braking budgets, assumed power, price of bending and desired acceleration headroom. The scale of the power variations comes from the fitted in-gear table. For example, the middle of fourth gear at 33 m/s gave about 2.25 m/s² of grade-corrected acceleration, above the smooth 85 / v − 0.8 approximation of 1.78 m/s². Both are model inputs. The game car and its gearing stay the same.

For each optimized shape, [`spacing.Curve`](spacing.py) evaluates the nominal headroom forecast and computes a desired chord length at each point. Let v be the smaller of the predicted speed here and the predicted speed 0.28 s ahead at the current speed. Let κ be the magnitude of the forecast's filtered curvature, τ a time interval in seconds and ε a desired sagitta in metres.

```text
desired length = clamp(min(τ v, √(8 ε / |κ|)), 3.35, 15.5) metres
```

For a circular arc, the inward distance from the arc to a chord of length d is about |κ| d² / 8. This approximation limits the length on tight bends. The 3.35 m floor leaves some margin above the driver's thinning threshold. The 15.5 m cap leaves room below the 16 m maximum. Each of six schedules takes one (τ, ε) pair from (0.20, 0.08), (0.30, 0.16), (0.38, 0.17), (0.45, 0.24), (0.48, 0.28) and (0.53, 0.36).

Integrate point density around the loop by dividing each distance by the mean desired length at the ends. Round the total density to an integer count. Divide the integrated density into that many equal intervals and invert the map. This avoids an exceptional gap at the join. Use the existing periodic cubic interpolation in XY and interpolate height along the curve. Restore the exact first position and orientation, round the remaining coordinates to millimetres and apply the existing full geometry check, including the closing chord. The `recipe.spacing` value is the mean XY distance. The embedded `development` record identifies the schedule or its parent.

For a valid shape, use the v2 time score and the worst predicted tyre support m across the reliable stations. Add 3 × max(0, 0.42 − m)² seconds. The footprint calculation uses the measured left and right reach separately, signed tracking bias and 1.5 times the local scatter. The stationary assumption behind the translated footprint is imperfect. All six schedules on a shape can still fail the geometry check. Every real run is classified independently from the measured wheels.

## Refining the submitted chords

The optimizer's 4 m frame and the script sent to the game can have different curvature peaks. [`direct.optimize`](direct.py) therefore tests changes to the rounded XY nodes themselves. It holds the point count, heights, orientation and 20 m either side of the timing gate fixed. Centers are separated by half the support radius. Each trial moves points along the original seed normals using the smooth compact profile (1 − (x / w)²)³ within ±w. The four passes use radii 92, 60, 38 and 26 m and displacements of ±0.60, ±0.35, ±0.18 and ±0.08 m.

Evaluate three variants of the same forward and backward calculation to reduce sensitivity to assumptions about the controller.

| Assumption | Lateral / braking g | Curvature filter | Longer preview | Headroom λ | Residual drive loss | Upshift cut |
| --- | --- | --- | --- | --- | --- | --- |
| Nominal | 0.90 / 0.90 | 2.7 m | Yes | 1/3 | 0.08 | 0.20 s |
| Lower grip | 0.875 / 0.87 | 3.0 m | No | 0.27 | 0.12 | 0.235 s |
| Higher grip | 0.925 / 0.94 | 2.1 m | Yes | 0.39 | 0.09 | 0.18 s |

Use 50% nominal and 25% of each other duration. Add 100 times the sum of squared changes in the lower-grip model's absolute curvature. Reject a move if it saves less than 0.002 s of combined score, harms any of the three forecasts by more than 0.020 s, fails the geometry check, leaves less than 0.01 m nominal paint clearance at the sampled resolution or predicts less than 0.32 m of tyre overlap. Keep the lower score of the two passing moves. These are geometric prefilters. They do not alter the definitions of an exit or an eligible lap.

The diagnostic without the footprint constraint reached an estimate of 125.688 s. Its least-supported position near the 2,708 m station was −0.133 m. The car could lose the last supporting tyre there. That calculation produces an explicit rejection record only. Enforcing the 0.32 m reserve on the same seed cost about 0.087 s of nominal forecast.

## Screening and validation

The three seeds cover the new point distribution on the same continuous v2 solution, a higher assumed power budget, and a less conservative throttle response. The corresponding direct refinements give paired tests of changing rounded chords. The remaining shapes are retained as offline alternatives. All source and parent fingerprints must agree.

The development directory inherits the initial source reference with unchanged IDs and archive bytes. No other study's validation enters the journal. Run each of the six distinct candidates once. Rank eligible rolling times, breaking ties by start ID. Start a new alternating series against `seam` for the fastest, always with the baseline first. Use up to six pairs, stopping once both sides have three eligible rolling laps at a pair boundary. If the series is inconclusive, try the next screen in rank order in a separate series. The measured result is the difference of the eligible rolling medians divided by the baseline median. The 10% decision uses the unrounded comparison C ≤ 0.90 B.

A second-order approximation, a predicted margin or a closely fitted forecast cannot establish a valid result. The eligible wheel telemetry and the independently measured clocks remain authoritative.

See [the approach study](PREVIEW.md) for a test of planner sensitivity to the distribution of long chords and a second method for checking support at individual wheel frames.

## Measured result on the primary input

All six screens were eligible. The first three shapes took 127.600, 127.601 and 127.735 s in plan order. After the direct adjustments their respective times were 127.535, 127.334 and 127.568 s. The fastest screen was `direct-power`. The worst contact on the `direct-regular` search left only 0.0035 m beyond the stricter pit test, despite the displacement model's 0.32 m forecast floor. The mismatch motivated the [frame-by-frame support model](PREVIEW.md#measured-wheel-reserve).

The new seam validation laps took 137.468, 137.465 and 137.504 s. The alternating candidate laps took 127.334, 127.335 and 127.368 s. All six qualified. The medians of **137.468 s and 127.335 s** give a 10.133 s saving, or **7.371%**. The target was 123.7212 s. The minimum candidate support was 0.181 m, and the two groups both had zero damage. Every corner group improved over the seam baseline, with the largest reduction at T6–7. See the [sector medians](../primary-dev/sectors-development-1.md).

This outcome was 0.069 s slower on the candidate median than the v2 `exit-pace` result. The small gap between studies is sensitive to repeat variation. Both series retain their own fresh baselines and their own clocks. The [series index](../primary-studies.csv) includes the start IDs used for each comparison.
