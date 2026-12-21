# How Rubinho searches for a faster line

This document describes the original full-start studies. The [short-start experiment](SHORT_START.md) keeps the same eligibility and selection rules and replaces the timed standing lap with a separately audited approach.

The unit of comparison is **one independent start, one timed standing lap and one timed rolling lap**. The first lap includes preparation. Every new start reinstalls the repository's `lapLab.lua`, places the same vehicle and leaves the AI an extra untimed lap for braking. Only the ordered coordinates after the initial placement can change. The purpose of the model is to choose which geometry to drive next. All reported improvements come from the game.

## What goes into the search

1. One human recording supplies the route, direction of travel, placement, elevation and an initial lateral reference. Its time stays attached to the input for identification. The default reference applies only `ai_lap.smooth_seam` to the usual `ai_lap.script_from_lap` output. No human lap time enters the improvement formula.
2. The local Gheo Interlagos calibration supplies two painted edges, kerb, grass, gravel and paved outlines. The installed ZIP must match the [dashboard calibration](../dashboard/README.md#map-and-uncertainty). The road graph on this map faces the opposite direction. It plays no role in the calculation.
3. Measured BeamNG laps supply actual positions, wheel contacts, damage, speed and time. A target close to a stripe can lead to wheels on either side of it. The limit test always follows the measured wheels.

The initial recording and the map use the same metre-based, z-up coordinate system. Distances along the recording, the candidate and the dashboard reference have different origins and lengths. A station in this document is a location along a curve. A reported location in metres refers to the **dashboard's painted-strip midpoint reference**, approximately 4,310 m around. On this recording the timing gate projects near 10 m.

## Isolating the join on the finish straight

The original AI script is sampled from the recording in its original order, keeping a point after at least 3 m in XY and dropping a closing near-duplicate. Crossing the same line twice at different lateral positions can leave a sharp closing chord. To keep this recording artifact out of the optimization gain, the default control **seam** repeats the original loading and thinning, then calls the existing `ai_lap.smooth_seam` once. The search entry named `smooth` is a full-lap candidate, distinct from `seam`.

The seam procedure projects the last 60 m onto the extension of the first segment. A cubic Hermite displacement matches the recorded lateral position and slope at the upstream end. It reaches zero lateral offset and slope at the last point so that the closing chord continues straight into the first segment. It preserves point count, heights, gate and placement, and refuses large shifts or a curved approach. On this recording, 17 of 1,269 points move by at most 0.558 m. The two signed heading changes go from +7.645° and −7.762° to −0.132° and effectively 0° before serialization. The comparison hashes the exact Lua point string and the separately archived target array.

Each replay is checked before observing AI outcomes. The BeamLap loader validates the forward GP course, full XYZ coverage, ordered sample times, closure, heading at the GP gate and forward winding around the calibrated circuit. The cohort tool also checks corridor construction and the existing seam correction. The source fingerprint covers the whole sanitized input. The geometry fingerprint covers the XYZ sequence submitted for the seam reference. Human times and original configurations describe the sample, then the same Rally Asphalt manual runs the whole cohort.

The position and direction used for each experiment remain those of that source. The existing AI measurement uses the line across the first submitted point, in the forward direction of the route, with a 35 m total gate width. This keeps previously recorded measurements reproducible while holding the crossing definition constant between the two lines for each source.

## From a measured lap to a strip of feasible positions

`geometry.corridor` closes the human XY samples, accumulates horizontal chord lengths and interpolates at nearly 4 m intervals. One sample per frame would give slow corners more variables per metre than straights. Periodic Gaussian smoothing with a 12 m standard deviation defines an origin C at each station. Rotate the unit chord from the preceding to the following origin 90° counterclockwise to obtain a left-pointing unit normal N. Each candidate point has the form **P = C + u N**, where u is one real number in metres. The dot product of the original unsmoothed displacement with N gives the recorded lateral offset. The code uses complex numbers as pairs of XY coordinates.

Intersect each normal with the two nearby stripe polylines. Each segment has endpoints A and B. Solving C + u N = A + t (B − A) gives u = cross(A − C, B − A) / cross(N, B − A). Keep intersections on the segment and choose the nearest on each rail. Right and left values set lower and upper bounds. The direction check rejects a reversed traversal. The recording must be one closed circuit without large jumps.

For each edge, probe 0.25, 0.75, 1.5 and 2.5 m beyond the stripe. Odd parity of the horizontal ray crossings with a material's outline means the point lies inside it. The first recognized material adjusts the reserve. A kerb reduces it by 0.15 m, grass adds 0.35 m, gravel adds 0.50 m, external paving adds zero and an unknown material adds 0.20 m. The smaller reserve at a kerb still keeps the target on the track. Asphalt beyond the edge grants no extra width. At the ambiguous pit branches, each reserve is at least 1.65 m. These are engineering choices, separate from the wheel-based exit rule.

The first point is copied exactly, including its direction and up vectors. Adjacent offsets on both sides are fixed so those points lie on the initial heading through the gate. This prevents a short lateral step at the timing seam from appearing as a sharp corner. Elevation follows the recording at the same stations with a 4 m Gaussian smoothing scale. This preserves the hills but only approximates differences across the camber.

## A smooth feasible starting curve

`solver.smooth` alternates between measuring segment lengths and solving for lateral offsets. Let d be the horizontal length of a segment, h the mean of its two adjacent lengths at a vertex and T the segment displacement divided by its previous measured length. With lengths frozen, minimize the sum of three quadratic costs.

| Term | Effect on the curve |
| --- | --- |
| Σ ‖Tᵢ − Tᵢ₋₁‖² / hᵢ | Penalizes concentrated heading changes. For short segments this approximates integrated squared curvature. |
| tension × Σ ‖Pᵢ₊₁ − Pᵢ‖² / dᵢ | Favors shorter routes when two lines turn by similar amounts. |
| memory × Σ hᵢ (uᵢ − uʰᵢ)² | Breaks near ties toward the original human offset uʰ, especially on straight sections. |

Each term involves at most three consecutive offsets. The fixed seam removes the wraparound coupling between free variables. A symmetric matrix with two off-diagonals on either side is sufficient. The solver eliminates fixed values, factors the remaining system as LDLᵀ and solves by substitution. For each run of bound violations, it fixes the worst offender. Once feasible it releases active constraints whose gradients point back into the allowed interval. If an active set repeats, it moves along feasible line segments until the next bound and releases one wrong-sign constraint at a time. Five updates of the segment lengths are used by default. This is a local smoothing procedure. No global optimum is assumed.

## Trading distance against exit speed

The optional second stage in `pace.Model` optimizes the curve together with a **private estimate** of the speed a car could carry. Squared speed makes longitudinal acceleration nearly linear. Store kinetic head e = v² / (2 a), in metres, with a = grip × g and g = 9.81 m/s². The reciprocal speed is 1 / √(2 a e). Estimate travel time by adding the mean adjacent chord length divided by speed at each vertex. A small additional bending cost, bending × Σ h κ², discourages abrupt turns that a time-only approximation can favor.

| Calculation | Inputs, output and use |
| --- | --- |
| Signed curvature κ | Divide the signed angle between adjacent XY chords by h. The angle comes from atan2 of their cross and dot products. A wider turn costs less lateral acceleration at the same speed. |
| Lateral demand | 2 e κ equals v² κ / a. This dimensionless ratio approaches one when the assumed cornering allowance is used up. |
| Longitudinal demand | Compute [a (eᵢ₊₁ − eᵢ) + g (zᵢ₊₁ − zᵢ)] / dᵢ. Positive climb consumes acceleration. Divide by brake × g for a dimensionless ratio. |
| Grip | Keep the sum of the squares of the two ratios below one. This approximation gives less room to brake during a turn. It can favor an earlier, straighter braking phase. |
| Acceleration | Cap positive longitudinal demand at power × (85 / v − 0.8) m/s² before normalization. The inverse-speed form approximates constant wheel power with a loss term. It discourages sacrificing speed before long uphill straights. |
| Top speed | Keep v below 50 m/s. The recorded Sunburst reached about 180 km/h in fifth on both the human and AI laps. |

The acceleration expression is a fixed, approximate envelope for the Sunburst. It omits clutch delay, gear selection, explicit aerodynamic loads, suspension motion, kerb impacts, transient slip and steering-controller delay. The lateral and longitudinal settings only affect the geometry calculated offline. All candidates use the same car and AI controls in the game.

### Numerical method

Start from the smooth curve slightly inside its bounds, at a uniform initial head of 3 m. For every inequality with positive slack b, add −μ log(b) to the objective. Reduce μ from 0.01 to 0.000006 s in six stages. Differentiate the local lengths, heading angles, energy and acceleration terms. For example, for a displacement vector D, a small change δD changes length by dot(D, δD) / ‖D‖ and angle by cross(D, δD) / ‖D‖². These derivatives give the effect of moving one station on its neighboring turns and times.

The solver uses a positive approximation to the Hessian with local derivative outer products, positive length and speed terms and diagonal damping. It interleaves stations from the two ends of the loop to keep cyclic neighbors within a narrow band. A banded Cholesky solve gives a proposed direction. Backtracking halves the step until the iterate stays feasible and decreases the barrier objective sufficiently. At most 18 steps are taken per barrier weight. A proxy time describes one local solution under these assumptions. It is neither a measured time nor a physical lower bound.

## From the solver to BeamNG

`generate.resample` uses cubic Hermite interpolation in cumulative XY chord length. The normalized sum of incoming and outgoing unit directions gives each tangent. Sample equal intervals around the loop, interpolate the height, retain the first placement and round the rest to millimetres. Reject a result that Rubinho's usual 3 m thinning would change. Inspect every chord, including the closing chord, at intervals below 1 m for painted-edge crossings, direction and circuit coverage.

The reusable JSON has a geometry-only `path`. Its `info` is the recorded source metadata expected by `ai_lap.py`. The separate candidate length and any proxy estimate describe the planned line. `ai_lap.lua_points` sends XYZ and the initial orientation. Rubinho's standard extra lap prevents planned end-of-route braking on the measured rolling lap. There are no custom radii, speed fields, replay timestamps or additional control commands.

## Screening geometries and correcting tracking

The fixed sequence screens a minimum-bending line, the same smooth method at coarser node spacing, and a time-model line with a smaller reserve. Coarser spacing changes the submitted chords and can reduce the influence of closely spaced heading changes on the AI. The pace model seeks wider and straighter exits, while its smaller reserve leaves less room for tracking error. A fourth, more conservative time-model line is screened on the primary input. Exact Lua-script hashes catch redundant translations of the same submitted geometry.

For the tracking candidate, `optimize.refine` projects the fastest eligible screened target and its measured rolling path on the same dashboard reference. When every screened lap is ineligible, it uses the fastest finished one to look for recoverable tracking error. At each corridor station take the difference between the two XY positions along the source's local normal. This signed error indicates where the AI went inside or outside the requested line. Smooth the errors periodically with an 18 m Gaussian and subtract 65% of the result from the corresponding target offset, capped at 1.1 m in either direction. A second constrained smoothing solve uses these corrected offsets as its preferred positions. It retains the original gate and the parent's painted-edge reserve, and the same chord-by-chord legality check applies. The process uses only that recording's own measured lap. It can correct a sustained steering bias, while isolated errors, saturation and different braking after moving the target can reduce its effectiveness.

For each completed screen, `optimize.diagnose` compares the measured rolling trace with a representative eligible seam lap. In each 100 m reference interval it stores the elapsed-time difference, minimum speeds, the fraction of reference samples above the brake and throttle thresholds, lateral target-to-car error, lowest centre clearance and any detected wheel events. A sampled distance fraction describes where a pedal is used along the track. The candidate ranking uses verified rolling time from the independent starts.

## Testing the driven lap

The classifier runs **after** the timed attempt. An exit never interrupts the AI. `bench.run` calls the same `ai_lap.drive` for every line, with two timed laps, aggression 0.9 and racing on. It checks the level, game build, selected parts, tuning, environment, simulation speed, clutch setting, source file, calibration and Lua code against the initial protocol. The standing clock includes the reset and gearbox preparation. The forward crossing at the original 35 m gate, simulation time, maximum damage and peak speed keep their existing definitions. The run-wide peak can exceed a peak calculated from saved samples.

For each retained frame, project the car onto the nearest segment of the dashboard reference. Find the closest nearby stripe segment on each side for each loaded wheel. The smaller of the two inward signed distances is the hub clearance c. Use the dashboard's convention for a fully outside tyre. With tyre width w, a tyre is outside when **c + w/2 < −0.35 m**. The first frame with four simultaneous outside tyres opens an estimated exit. Even a single such frame counts. The event ends at the next negative sample or the end of continuous coverage. Dirt, grass, gravel, kerbs and outside asphalt are logged separately. Four tyres on a paved escape road can all be outside.

Eligibility adds a conservative check to that exit rule. Each frame needs evidence for at least one loaded tyre overlapping the nominal strip. On calibrated segments its support is c + w/2. A tyre on soft ground cannot provide that evidence. Where the stripe pairing is ambiguous near the pits, use the narrowest of the seven neighboring cross sections and the continuous right rail. Only measured asphalt can supply support there. Subtract the half-width and the full 0.35 m margin from the hub's smaller inward distance to this corridor. That requires an entire tyre clearly inside. Keep the strongest support at each frame and record the minimum over the lap. Unknown frames with no nonnegative support, missing circuit coverage or gaps longer than 0.15 s make the lap unverified. Unknown and four-wheel exit are separate outcomes. The same rules apply to both lines.

This is a sampled, map-based classification. Wheel hubs approximate tyre footprints and the map edges have no surveyed error bound. A very short excursion between frames might go unseen. In particular, the pit check is a conservative proxy in regions the dashboard marks uncertain. It does not certify track limits to the precision of a race official.

## Selecting a result

The historical studies below used strict wheel eligibility for both lines. New protocols use the [versioned contact and reference policies](../BENCHES.md#optimize-a-folder-of-recorded-laps). Complete original-line reference times with exit or unresolved-contact events can enter the baseline and alternating reference medians. Improved candidates must pass the wheel audit. The original measurements and track events remain available for both lines.

The journal opens before installation and retains the line fingerprint, stage, run ID and protocol fingerprint. Successful runs retain both lap times and audits. When the game still has the trace after a failure, `bench.recover` saves each completed cut plus the partial trace. A reset, aborted launch, lost telemetry or change in conditions cannot enter the comparison as a valid rolling result.

The initial reference and the validation series have separate roles. Freeze the median of at least three new eligible independent rolling laps on the seam-smoothed recording before testing candidates. Screen measured rolling laps against that median. During validation, start with the seam-only reference and alternate, keeping every attempt in order. A failed or outside lap consumes its turn. Continue in pairs until each line has at least three eligible rolling laps. The standing lap is retained even if it has an exit. Only the rolling lap determines eligibility for the time comparison.

Use the existing millisecond summary times. For validation medians B and C, the improvement is **100 × (B − C) / B**. Confirm the goal only if C ≤ 0.90 B, before rounding the displayed percentage. The comparison rejects duplicate start IDs, mixed protocols, changed geometry under one name and broken alternation. Search runs never enter the final medians.


The same frozen optimizer and screening budget apply to every eligible external recording. The external report uses the median of the separately validated percentage gains and counts positive gains, regressions, ties and 10% outcomes. It assigns each completed driver one observation. Comparisons with too few eligible laps remain inconclusive and keep their original attempted times. The condition-based feasibility analysis in [the envelope note](ENVELOPE.md) helps assess the target independently of the optimizer. Its estimates do not certify a gain or exclude a measured result.


## Primary validation and further search

In the v1 primary validation, the three eligible seam starts gave a median of 137.471 s and the
three eligible pace starts gave a median of 128.537 s. The time saved was 8.934 s, or 6.499%.
The right switchback and the double right made two of the largest contributions. The right
switchback's median minimum speed rose from 60.1 to 82.5 km/h and its median braking time fell
from 0.80 to 0.07 s. The full [sector comparison](../experiments/interlagos/sectors-final-1.md)
uses independent rolling laps and the same distance boundaries for both lines.

The tracked candidate reduced the median absolute section tracking bias from 0.534 to 0.506 m
in screening. Its 131.003 s rolling lap was slower than pace, with about half a second lost between
3,900 and 4,100 m. Improving lateral tracking alone did not maintain the upstream braking and
exit speed of the submitted parent. The primary investigates further shapes in the versioned
[controller-response study](RESPONSE.md). Its results are distinct from the original external
evaluation. See [the development notes](DEVELOPMENT.md) for resampling with speed and curvature
schedules and for local adjustments to rounded XY nodes. The [approach-based spacing study](PREVIEW.md)
uses the racing planner's estimated distance threshold, the measured parent's projected speed and a
wheel-support estimate to choose point spacing. Its output remains geometry only.

The [v5 combination study](BLEND.md) cuts this recording's own measured screens into four
blocks near long acceleration zones. It scores assignments using observed times, model
forecasts and changes of entry speed. A quintic weight with flat first and second derivatives
at both ends joins the requested paths. The combined polygon must pass both the painted-edge
test and a wheel projection before driving. A good parent block can lose time on a new approach
even when its interior coordinates remain identical.

The [v6 refinement](POLISH.md) moves small groups of points along or across a measured primary
polygon. It charges 55% of the time estimated after modeling internal path smoothing and
45% of a three-scenario score on the submitted polygon. It rejects large losses in either
component, tests the rounded geometry and predicts the minimum supporting tyre margin by
translating the parent's observed wheel evidence. One guarded version also limits potential
chord subdivision. These are screening filters. Only the simulator decides the order of the
eligible candidates.

| Primary study | Validated line | Seam median (s) | Candidate median (s) | Gain |
| --- | --- | ---: | ---: | ---: |
| Geometry v1 | pace | 137.471 | 128.537 | 6.499% |
| Controller response v2 | exit-pace | 137.507 | 127.266 | 7.448% |
| Variable spacing and local refinement v3 | direct-power | 137.468 | 127.335 | 7.371% |
| Approach-based spacing v4 | preview-inset-high | 137.506 | 126.601 | 7.931% |
| Combining blocks v5 | blend-preview | 137.503 | 126.568 | 7.953% |
| Local refinement v6 | polish-protected | 137.540 | 126.534 | 8.002% |

Every series in the table has three eligible rolling laps per line. The v4 candidate saved
10.905 s and had 322 submitted points. In its [sector comparison](../experiments/primary-preview/sectors-preview-1.md),
the largest measured sector saving was 1.540 s through the double right. The minimum median speed
through the right switchback rose from 60.1 to 83.3 km/h. The representative trace for the
[driving reference](../experiments/primary-preview/drive.html) comes from the validation series.

The [independent repeat](CONFIRMATION.md) used the exact 316-point v6 winner selected across these
six studies. Its three eligible seam starts gave 137.461 s and the three fresh candidate starts
gave 126.602 s. The saving was 10.859 s (7.900%). The revised 10% cutoff of 123.7149 s leaves a
2.8871 s gap. The [goal amendment](../experiments/goal-change.json) records the previous archive's
fingerprint and every changed threshold or plan fingerprint. We retained the original validation
order, exact clocks, fixed selection, vehicle and experimental settings. Additional primary work
under the revised goal uses a separate directory and fresh validation.

The [conditional feasibility calculation](../experiments/primary-confirm/envelope.json) gives a
92.647 s lower bound assuming a cap of 52 m/s on window-average speed and 15 m/s² on changes of
mean velocity per second. The revised target passes these necessary conditions. This calculation
cannot tell us which line will deliver the missing seconds.

## How precisely can one tell two fast candidates apart?

The simulator records elapsed time at the update where it detects the gate crossing.
Three displayed decimal places can conceal a larger interval between position samples.
We keep every official time intact and inspect the [sampling intervals](../experiments/timing-resolution.csv)
separately. This check is run after validation and cannot rerank a candidate.

`resolution.crossing_width` checks the last two retained positions on each timed lap. The
dot product of the horizontal displacement from the gate with the script's horizontal
placement direction must go from negative to nonnegative. Let a be the time difference
between those two positions at the end of the standing lap and b the corresponding
difference at the end of the rolling lap. Require the same gate, run and shared cut point.
If the continuous passage occurs between those samples, either crossing could have happened
earlier than the recorded cut. An earlier start increases the rolling duration and an
earlier finish decreases it. With T the official rolling time in seconds rounded to milliseconds,
the resulting interval is [T − b − 0.0005, T + a + 0.0005].

Take the median of the lower limits and the median of the upper limits separately for each
line. A lower gain estimate uses the smallest baseline and largest candidate median. Reverse
the choices for the upper estimate. These intervals describe sampling and rounding only.
They have no statistical confidence level and do not account for run-to-run variation.
For example, the candidate intervals of v4 (126.5675–126.6345 s) and v5
(126.5340–126.6020 s) overlap. Their measured 0.033 s difference is a weak basis for
claiming a repeatable advantage.

## Diagnosing the remaining opportunity

The [screening report](../experiments/primary-screens.md) uses eligible primary search starts only.
Each geometry has a measured rolling clock, brake and power exposure, largest absolute lateral
tracking error, smallest wheel overlap and a count of the minimum whole tyres inside at once.
The [driving notes](DRIVING.md) describe the separate soft-ground and whole-tyre checks.
These reveal different compromises even between lines within a few tenths of each other.

To estimate how much time is represented by the faster sections already observed,
`tradeoffs.minima` splits each complete trace three ways. One split uses the 13 corner groups.
For nominal intervals of 100 or 20 m, divide the reference length by the rounded interval count
to avoid a short final section. Project each recorded XY frame onto that reference.
`diagnose.durations` linearly interpolates time between the two frames spanning each forward
crossing, then subtracts consecutive crossing times modulo the rolling duration. It rejects
missing crossings or interval sums that disagree with the original duration.

For each fixed interval j, let tᵢⱼ be its measured time on screen i. Sum minᵢ tᵢⱼ over j.
Subtract this sum from the interval total of the fastest complete screen. The difference
describes the potential saving **if** every fastest section could be retained. That calculation
allows jumps in speed, position, gear and steering at each boundary, and rewards measurement
noise. It helps explain the return from block combinations. It cannot certify a time, constrain
an entirely new shape or change which line enters validation.

Across 32 primary screens the fastest full clock was 126.534 s. Taking the best of 13 groups
separately gave 126.015 s using 12 changes of start. Using 43 sections of roughly 100 m
gave 125.493 s. With 215 sections of roughly 20 m the sum fell to 124.769 s, but required
156 changes. Even that artificial sequence was 0.956 s above the revised primary screening
cutoff. Moving from one measured proposal to another in smaller pieces offered little
prospect of meeting the requested reduction.

## Further primary optimization

At the revised 10% goal we resumed the primary search in a separate directory. The
[adaptive study](ADAPTIVE.md) describes the sequence of experiments, the source of each
parent geometry and the use of measured wheel positions and surfaces. The
[controller estimates](ROLLOUT.md) predict the effect of changes in spacing, braking
and throttle response. The [mesh study](MESH.md) varies both position and point count.
The [sector study](SCOUT.md) tests eight local changes per start and measures the price
of a difference in entry speed before combining them on a new continuous line.
The best rolling time in each numbered search still needs a new alternating comparison.
The original power model keeps its 32 training observations. The [stopping and local residual study](RESIDUAL.md) adds the 25 eligible primary search laps through wave 8 for later models. Passing `--extension explore` to
`racing_line.tradeoffs` adds eligible later screens to the descriptive tables only.

## External reference outcome

All five selected BeamLap replays completed the 12-start reference budget without an eligible
rolling lap. Every reference completed both timed laps. The wheel audit found repeated exits at
source-specific locations, including paved runoff as well as kerbs and grass. The measured AI
lines in the fixed Rally Asphalt test car are the subject of these observations. The original
public leaderboard times and the drivers' own track-limit classifications serve as sample context.

The protocol requires an eligible seam-only reference before screening a candidate. The campaign
therefore has five inconclusive external comparisons and no per-source external gains to aggregate.
The [reference eligibility report](../experiments/reference-limits.md) lists the evidence for each
source. The [comparison table](../experiments/comparison.md) preserves the selected cohort and the
three public replays excluded before driving because the seam correction exceeded its shift limit.
