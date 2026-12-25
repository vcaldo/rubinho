# Testing a wider line against the controller

The first experiment uses the [frozen optimizer](../optimizer-plan.json). This note covers the subsequent offline development. Its candidates, dates and scores are separate. A model score is only a way to decide what to submit. A single measured result is a screen. A validated gain always requires its own alternating series against `seam`.

The [primary development study](DEVELOPMENT.md) varies point spacing and refines the rounded chords after the response model. The [feasibility analysis](ENVELOPE.md) checks which combinations of speed and acceleration could fit the requested lap time.

## Why use measured wheels?

A clearance at the target is different from the clearance at the car. The vehicle reference point can be off-center and the AI can take a different path through a turn. In the first rolling reference the median projected reach of a loaded tyre was about 1.15 m to the left of the vehicle reference and 0.50 m to the right. A single symmetric reserve leaves some inside space unused and can underestimate risk on the opposite edge.

[`response.tracking`](response.py) takes one measured parent trajectory from the current source, its submitted path and the human recording's 4 m cross sections. For each cross section it intersects nearby oriented trajectory segments with the section normal, with nearest-sample fallback. The signed difference between the two intersections measures tracking error, positive to the left. A 10 m Gaussian average gives an estimated bias b, capped to ±1.5 m. The same filter on absolute residuals gives a local scatter estimate σ. Both feed a new pair of bounds. Each measurement used by this step belongs to one source and one start.

Project each loaded wheel center relative to the measured car onto the section normal. Include half of the measured tyre width. The largest projections to the left and right give potential supporting reaches L and R, capped at 1.2 m. Ignore missing, unloaded, implausibly distant and soft-surface contacts. Let r and l be the right and left stripe coordinates. A candidate offset u with desired support h should satisfy

```text
u ≥ r + h + 1.5 σ − b − L
u ≤ l − h − 1.5 σ − b + R
```

The first inequality leaves a tyre inside the right edge, even if the car tracks farther right than requested. The second protects the other edge. Intersect these bounds with the terrain-adjusted reserve from the original solver. Keep the existing conservative pit bounds and the three fixed placement nodes. The same quadratic initialization and energy optimization now run in this adjusted corridor. Translating an old footprint does not predict every load transfer, changed exit speed or new material contact. The real wheel check remains decisive.

## Predicting the effect of geometry

The [response model](response.py) uses the submitted XY chords and recorded elevation. The offline calculation starts at the tightest corner of the loop. Its outputs are a predicted duration and arrays for diagnosis. The script writer sees only XYZ points and the first orientation.

1. Compute the signed inverse circumradius for each three-point stencil. Smooth it periodically with a Gaussian spread of 2.7 m using the mean chord length. For regular spacing the curvature to the next-but-one point is approximately (2κᵢ + κᵢ₊₁) / 3. Use the smaller of the two absolute estimates. This imitates the two preview distances in the local racing planner. It omits its evolving spring displacements and steering loop.
2. With gravity g = 9.81 m/s² and lateral allowance 0.9 g, cap squared speed at the smaller of 50² and 0.9 g / |κ|. The available longitudinal fraction at speed v is √max(0, 1 − (v² |κ| / (0.9 g))²).
3. Propagate squared speeds backward from each turn using the available fraction times 0.9 g over the next chord. Starting with the downstream acceleration, check the upstream fraction with the resulting speed, update that estimate once if it was lower and keep the conservative speed. This approximates the AI's braking horizon.
4. Propagate forward with acceleration at most the available grip. The simple model uses 84 / v − 0.0004 v² − 0.1 m/s² for available power and resistance. Apply the energy change 2 a d − 2 g Δz over horizontal distance d. The motor version substitutes measured in-gear acceleration. Sum 2 d / (vᵢ + vᵢ₊₁) for the time estimate.

### In-gear variation

[`power.Engine.from_lap`](power.py) fits a small lookup table from the **eligible seam reference nearest the screening median** for this source. In each same-gear full-throttle window of at least 0.22 s, divide Δv + g Δz / mean(v) by elapsed time. The grade correction removes the effect of climbing or descending to first order. The windows require at least 96% applied throttle, at most 5% brake at entry, at most 3% clutch and at most 0.75 g absolute lateral acceleration. Discard limiter speeds at 50 m/s and above. Use the median for each 2 m/s gear bin with at least nine overlapping observations. Interpolate within each gear, cap at its endpoint values and use the analytic power estimate for an unobserved gear. The observations overlap and are not independent samples for inference.

The forward pass estimates the active gear with different upshift and downshift thresholds from this test car. An upshift removes 0.20 s of effective drive and a downshift 0.14 s. The remaining acceleration is multiplied by 1 − 0.45 (1 − available fraction) to approximate partial throttle in bends. Delay the plotted speed by up to 0.12 s for comparing local profiles. The duration uses the pre-delay values. These heuristics affect only the estimate. The real launcher still selects gears using its normal RPM rules.

The primary [forecast snapshot](../interlagos/response/power-prototype.json) records the estimates available after `smooth` and before `smooth-coarse` finished. It used 8.83 m/s² for the 0.9 g limits. The reusable module evaluates 0.9 × 9.81 directly, which changes these estimates by about 0.005 s. It is important to distinguish a check on an unseen submitted geometry from a fit to a known time.

### Leaving room for acceleration

The `pace` screen gained time yet spent only about 63 s at full throttle, compared with about 78 s on `smooth`. The in-gear model predicted 126.82 s on `pace`. The measured rolling time was 128.606 s. A car can have extra engine torque and still receive little throttle if its speed is close to the planner's limit. The `exit-speed-3` variant estimates this effect and tries to open the steering earlier.

Let a = 0.9 g and vₚ be the speed allowed by a planned curvature and the next braking zone. Use an extra forward acceleration cap of a × max(0, 1 − v / vₚ) / λ. Estimate λ at partial throttle with the local curvature ceiling √(a / |κ|) as a proxy for vₚ. The calculation in [headroom.ratios](headroom.py) uses the following variables.

```text
acceleration = (speed six samples later − speed six samples earlier) / elapsed time
λ = a (1 − v √(|κ| / a)) / acceleration
```

Keep observations with applied throttle between 25% and 90%, |lateral acceleration| above 0.45 g, the same gear above first at all three samples, and acceleration of at least 0.5 m/s². Read |κ| from the nearest distance on the rounded submitted line after curvature filtering. The median for the 801 overlapping `pace` observations was 0.336, compared with 0.627 on the seam used by the initial calibration. Use a fixed λ = 1/3 for this entire version. The spread reflects the simplification of using an evolving controller's local curvature limit, particularly on the less regular reference. Subsequent observations in `headroom.json` are diagnostics only.

For the forward simulation, keep the backward plan up to 70 m/s so the speed difference on a straight can be nonzero below the car's limiter. Use the root mean square of the two planned endpoint speeds for vₚ. Estimate v at the midpoint from the mean of the current speed and the tentative downstream speed constrained by the plan. Apply the acceleration cap to the energy update and retain the original 50 m/s vehicle cap. Reduce the separate loss coefficient from 0.45 to 0.08 to avoid counting the throttle reduction twice. The refinement log's `engine` object records the original fitted model. The `residual_loss` field overrides its loss in this variant.

The geometry search also needs this behavior. Let e = v² / (2 a) be the solver energy variable, h = (eᵢ₊₁ − eᵢ) / d the acceleration normalized by a, and q = 2 e κ the normalized lateral acceleration. If the local speed limit governs, then v / vₚ ≈ √|q|. Rearranging the added cap gives two slacks.

```text
room = 1 − λ h
room > 0
room² − q > 0   and   room² + q > 0
```

[headroom.Model](headroom.py) adds the negative log of each slack, scaled by the existing barrier parameter, to the joint time and shape objective. It differentiates the slacks with respect to the three adjacent offsets and two energies. A positive rank-one approximation per slack preserves the banded solve. The original grip and braking constraints remain. A turn at the full lateral budget now leaves essentially no drive. A wider exit can lower total time even if it is longer. The model omits controller state, load transfer, exact tyre friction and the coupling of braking with gear choices.

The [forecast snapshot](../interlagos/response/headroom-forecasts.json) predates the rolling result for `tracked` and all three follow-up screens. It uses millimetre-rounded script points and records the model and script fingerprints. The comparison on `pace` itself is an in-sample check.

## Choosing the submitted script

[`refine.py`](refine.py) uses three versions. `primary-width-1` uses the analytic forward estimate. `width-power-2` uses the measured engine table for the main estimate. `exit-speed-3` adds controller response to both the solver and the forecast. All three re-evaluate a slower model with 0.86 g lateral and braking limits, 81 W/kg, 1.6 m filtering and no longer curvature preview. The search score in seconds is 65% of the main estimate plus 35% of the conservative estimate plus 12 times the sum of squared adjacent changes in conservative absolute curvature. This last term penalizes isolated spikes.

From the optimized energy curve, try both signs of compact displacement functions. A point at signed distance x inside a half-width w moves by A (1 − (x/w)²)³ along its normal. The function and its first two derivatives vanish at the endpoints. Reduce A to stay inside every local bound and skip moves below 0.025 m. In up to three deterministic passes, half-widths are 64, 40 and 24 m with amplitudes up to 0.50, 0.24 and 0.10 m. Accept only the better move if it saves more than 0.001 s of score. The control grid is approximate, so rescore the actual resampling.

Try 3.15, 3.35, 4.25, 5.2, 6.7, 8, 9.5 and 11 m spacing. Apply the same geometry gate, direction, clearance and thinning tests as the base optimizer. Add 0.002 s per squared metre of spacing in excess of 6 m to discourage long chords. Use the lowest remaining score. The matching file under `response/` records the fitted offsets and tyre reach, moves, rejected spacings, costs, input fingerprints and selected spacing. The reusable JSON target is under `lines/`.

## Reproduce the offline primary variants

Run in the repository root with the collected evidence available. Exact IDs identify the parents from this campaign. In a new campaign use its own IDs. None of these commands moves the car.

```powershell
$work = "experiments/interlagos"
$lap = "human_runs/human_20261219_230824_832250_lap_002.json"
python -B -m experiments.racing_line.refine --work $work --lap $lap --parent 20261220T002238_117855Z --preset refined width-seam
python -B -m experiments.racing_line.refine --work $work --lap $lap --parent 20261220T003201_837134Z --gears --preset late power-coarse
python -B -m experiments.racing_line.refine --work $work --lap $lap --parent 20261220T003634_686006Z --headroom --preset refined exit-pace
```

The `refined` preset uses 0.48 m nominal reserve, 0.8 m anticipated support, 0.9 g lateral and braking budgets, normal power, bending weight 4 and three passes. The `late` preset uses 0.38 m reserve, 0.6 m support, 0.92 g lateral, 0.85 g braking, power multiplier 0.88, bending weight 2 and three passes. The lower assumed power places greater value on preserving exit speed. All variants retain the same simulated car and AI controls.

## Repeat the cohort with the frozen response model

The [v2 plan](../response/plan.json) was frozen before the first external start and after the primary v1 screens. The first-pass experiment remains in the original work directories. This second study is a **repeat evaluation** on the same recordings. Run it after v1 has completed or recorded its blocking condition on each source. Use the same Python, track installation, car, simulator and game settings as [the main reproduction guide](REPRODUCE.md). No additional packages, GPU runtime or weights are needed.

```powershell
$manifest = "experiments/samples.json"
python -B -m experiments.racing_line.followup --manifest $manifest plan
python -B -u -m experiments.racing_line.followup --manifest $manifest --only primary run
python -B -u -m experiments.racing_line.followup --manifest $manifest run
python -B -m experiments.racing_line.followup --manifest $manifest report
```

`plan` is offline and verifies an existing plan if present. `run` drives the car and resumes using existing indexed starts. One full invocation also covers the primary. Use `--only replay-3345` for one external sample. `report` is offline and regenerates `comparison.csv`, `comparison.json` and `comparison.md` under `experiments/response/`. Keep v1's separate table in the parent directory. Do not select the better of the two gains per driver when estimating the effect of either method.

Each second-study directory contains byte-identical copies of its original screening reference, protocol, indexes and evidence ZIPs, identified by `inherited.json`. These starts have the original IDs. Count each once in campaign totals. The frozen screening median and threshold cannot change. If the v1 run failed to establish a reference, report an inconclusive result and skip screening on that source. Initial reference attempts can inform calibration only. No initial reference attempt is counted in a validation median.

| Screen | Source of tracking data for the same driver | Solver and forecast |
| --- | --- | --- |
| `width-seam` | Eligible seam reference nearest the screening median | Refined settings and analytic acceleration |
| `power-coarse` | First completed `smooth-coarse` screen | Late settings and the reference's in-gear table |
| `exit-pace` | First completed `pace` screen | Refined settings, in-gear table and acceleration headroom |

If a named search parent is missing or incomplete, use the median representative of this driver's seam reference. A complete screen with an exit can inform the footprint correction. It cannot enter a validation median. No v1 validation times or trajectories enter this procedure. The initial prototype JSON files on the primary are kept for comparison. The repeat regenerates them from the stated ancestors.

Check candidate spacing, stripe clearance, original fingerprint, first point and orientation. Reject a duplicate submitted script. Start each distinct passing geometry once in table order. Rank only these three screens by eligible rolling time, earliest start ID first in a tie. Give the winner one new series called `response-2` starting with the seam and continuing in pairs until both lines have at least three eligible laps or the 12-start cap is reached. The comparison uses all eligible laps from that series, including extra clean baseline laps if one candidate lap went outside. Keep all other starts and classify any unfinished comparison as inconclusive.

For the primary follow-up evidence, use the original `$lap` and the new folder.

```powershell
$work = "experiments/response/primary"
python -B -m experiments.racing_line --work $work --lap $lap verify --audit
python -B -m experiments.racing_line.diagnose --work $work --lap $lap --series response-2
python -B -m experiments.racing_line.power --work $work --lap $lap
```

## Read the evidence

```powershell
$work = "experiments/interlagos"
python -B -m experiments.racing_line.power --work $work --lap $lap
python -B -m experiments.racing_line.diagnose --work $work --lap $lap --series final-1
python -B -m experiments.racing_line.braking --work $work --lap $lap --series final-1
python -B -m experiments.racing_line.excursions --manifest experiments/samples.json
python -B -m experiments.racing_line.footprint --manifest experiments/samples.json
python -B -m experiments.racing_line.ledger --manifest experiments/samples.json --audit
```

`predictions.csv` compares the three offline estimates with each completed rolling trajectory, including ineligible attempts. The signed time error is the estimate minus the measured time. The speed error compares each target point with the nearest measured sample along the dashboard distance axis. The table labels the reference used to fit the in-gear lookup. These reconstructed comparisons include calibration data.

Use the suffix of a confirmed series for `diagnose`. Its CSV and JSON files report every eligible rolling lap and separate corner-group medians. Interpolate forward crossings of the same distance boundaries as the guide. The difference of the two median sector times explains where gains and regressions occurred. Sector medians need not sum to the lap median. The official time always uses the existing lap clock. The diagnostics count braking above 10%, throttle at or above 90% and the recorded time in neutral during shifts. Steering stability is described by tracking error, lateral load and absolute yaw rate.

`excursions.csv` includes the peak distance of the least outside tyre past a stripe, the amount beyond the dashboard's 0.35 m allowance and the furthest tyre-edge excursion. Distances use the edge of each tyre nearest the track. The sample span adds XY chords between the first and last outside samples. A one-frame event has zero observed span and still counts. The original starts, event clocks, uncertainty classifications and times are unchanged. Add `--response` for the separate v2 file or `--primary experiments/primary-dev` for the development study.

[`ledger.py`](ledger.py) checks this campaign's frozen manifest against [the input inventory](../input-audit.json). It reloads each original or sanitized input and recomputes the ordered XYZ fingerprint, first position and orientation, seam eligibility, gate and serialized geometry. Local aliases are represented by checksums, with any exact public duplicate linked to its replay ID. Private files are unnecessary. The audit includes the second leaderboard page and records the source URLs and the selection order.

The ledger verifies shared conditions, measurement and geometry fingerprints and recalculates the validation medians by position in each series. It saves `experiments/unique-starts.csv` and `experiments/integrity.json`. A repeated ID must match the initial screening reference exactly. A reused search or validation ID is an error. Add `--audit` once runs are packed to reclassify the wheels and check times against each distinct ZIP. Counts are for record keeping only. Each driver's gain still comes from its own comparison.

After the live repeat has stopped, `python -B -m experiments.racing_line.results --manifest experiments/samples.json --report-unavailable` can report sources that have no eligible v1 reference to inherit. This is an offline operation. It verifies the frozen plan, input and 12 initial seam starts, records the parent IDs for the reason and writes no starts. A v2 row with that reason and zero exits means no new attempt was permitted. The original exits stay in the v1 report and unique-start ledger. This option never closes an active study or one with an eligible reference.

An optional regression test for the guide uses only the built-in Node.js modules (checked with Node.js 20.10.0). Run `node experiments/tests/guide.cjs experiments/interlagos/drive.html` on any generated guide. The test executes the page logic with the embedded telemetry, two simulated canvas sizes and a minimal document stub. It checks every corner button, slider, keys, layer switches, zoom, chart and map selection, baseline signals and print preparation. A browser is still needed to inspect rendering. Neither collection nor optimization needs Node.js.

The first-pass excursion report also creates [reference-limits.md](../reference-limits.md) and its CSV. Each completed rolling lap with an exit counts once even if it leaves in several turns. Unresolved intervals are counted independently and can occur on the same lap as an exit. At the deepest exit, project the measured car onto the local track normal and intersect that normal with the seam target. This separates requested lateral position from tracking deviation without changing the boundary test. Positive values are left of center. A recorded time remains in the evidence even when the reference never supplies three eligible starts.

For these exit diagnostics, `excursions.target_offset` checks the original sequence of submitted chords, including closure. Very far inside a bend, adjacent points can be over 20 m apart in projected station despite being close in world XY. The usual local forecast lookup may miss the chord spanning a station jump. The report takes the closest forward crossing within 60 m in both world XY and calibrated station, or leaves the delta blank. This affects the lateral comparison alone.

[`footprint.py`](footprint.py) renders a self-contained [map of the wheel evidence](../reference-map.html) for each initial reference. It selects the deepest confirmed rolling exit, then the first unresolved rolling frame if there were no exits, then the smallest measured rolling support if every frame was resolved. The drawing points in the direction of travel. It uses the actual hubs, car position, nearby paint and terrain, and the precise seam script sent for that start. The drawing keeps the original sample order and leaves gaps in telemetry blank. The marker radius is purely graphical. The signed distances in the table are calculated with each measured tyre width. Dashed boundaries show uncertain calibration near the pits, where the normal edge distance can be unavailable.

## Read the braking sheet

Run [`braking.py`](braking.py) with the same folder and series as `diagnose`. It builds a [printable companion to the map](../interlagos/braking.html) and `braking.csv`. The two views use the same actual rolling lap, selected by proximity to the candidate median. All marker distances use the common dashboard station. The positions of the car in world XY remain in the CSV.

Take every sample with at least 10% applied brake. Merge pulses when qualifying samples are at most 0.25 s apart. Count only the duration of qualifying samples. Keep episodes lasting at least 0.55 s and find the minimum speed in the 2.75 s from their final brake sample, stopping before the next episode. Show measured gears at brake onset and this minimum. Mark the first subsequent period of at least 0.30 s with throttle at or above 90%. A missing throttle marker means no such interval was observed before the next episode or the finish. Short brake taps stay in the telemetry and the sector analysis.

Match a marker on each eligible candidate lap by the turn containing its minimum and a brake onset within 35 m of the displayed one. Ambiguous matches are left out. Report the observed onset range and the number of unique matches. This is a description of repeated simulator behavior. Neither the grouping nor the matching affects any lap time, validation or AI command.

## What geometry was available on the public board?

The [supplementary survey](../board-survey/survey.md) uses the 64 replay IDs captured in the original two-page inventory. It was added after the first two external references finished. It does not replace a driver, introduce any additional measurements in the main comparison or tune any candidate. For each trace it reports the input hash, the result of the common loader, forward corridor and seam checks, and the distance of the rounded seam polygon to the paint. The calculation reads no AI results.

Run these commands after restoring the original manifest's public samples. The first can fetch missing public replays. The second repeats the computation from local files and checks the fingerprints and results against the frozen survey.

```powershell
python -B -m experiments.racing_line.survey --download
python -B -m experiments.racing_line.survey
```

[`survey.clearance`](survey.py) subdivides each existing XY chord into equal intervals of at most 1 m and evaluates the signed distance to the closer calibrated stripe at the start of each interval. This tests the submitted polygon, without adding points to the recording or sending any new points to the AI. A negative distance is outside. The sum of the lengths of negative intervals estimates the distance outside. It can miss excursions shorter than one interval. The CSV separates distances to uncertain pit boundaries from the reliable paint. Unprojectable intervals remain unknown. The numerical margin is for the target reference point. It cannot establish measured wheel contact, predict driver skill or replace the required rolling laps.
