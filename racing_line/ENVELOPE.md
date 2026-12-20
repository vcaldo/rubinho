# How demanding is a 35% reduction at Interlagos?

A rolling lap must turn as well as cover distance. Dividing the lap length by the maximum observed speed understates the restriction on sharp bends. A different line can shorten the route, so the length of the fastest observed trajectory is also a poor basis for a universal bound.

[`envelope.py`](envelope.py) asks how little time a vehicle could take **under explicit assumptions about motion through the painted corridor**. It uses only the local circuit calibration to compute each time bound. It then checks those assumptions on every eligible rolling trace from one campaign. The result is a sensitivity analysis. No scenario changes the car, the target path, wheel classification, timing or the optimization objective.

## Geometric assumptions

Use the origin and positive direction of the dashboard reference. Start at the first trustworthy section at least 30 m from the origin. Keep trustworthy sections at least 10 m apart up to 20 m before the end of the circuit. Skip ambiguous pit pairings. Each selected gate is a straight line segment joining the painted edges, extended **2 m beyond each edge**. The extension leaves the vehicle reference point room to move past the paint when one or more tyres still touch the track. The model requires a chronological crossing of every such gate within a rolling lap. It gives the car the skipped part of the lap for free.

This produces 365 gates on the checked calibration. Legal wheel evidence alone does not imply the crossing assumption. The diagnostic explicitly checks it by intersecting consecutive measured XY segments with each gate in the forward direction, interpolating the time at the crossing. This is separate from the game's finish-line measurement. The output marks a trace with a missing crossing and leaves its speed and acceleration diagnostics uncomputed.

## Two inequalities for elapsed time

For any two retained gates at least 35 m and at most 380 m apart along the reference, let their actual crossing points be **P** and **Q**. Put a unit vector **n** along the line from the center of the first gate to the center of the second. Its projected displacement is at least

```text
D = max(0, |center₂ − center₁| − extent₁(n) − extent₂(n))
extent(n) = half of the extended width × |n · unit gate direction|
```

This favors the driver by allowing the most advantageous endpoint on each gate. If the magnitude of the mean XY velocity for that interval is at most **V** m/s, its duration is at least **D / V** seconds. This allows instant acceleration to the speed cap.

For a bend, consider three gates in order. Take the unit bisector of the directions from the middle center to the first and last centers. Project the first and last gates onto that axis. Subtract the largest middle-gate projection from the smallest projection at each end. Call the two resulting distances **p** and **q**. Use only triples with both distances positive and both arms at least 35 m along the reference.

Let **x** and **y** be the two crossing durations. The first mean velocity has projection at most −p/x and the second at least q/y. Define **window acceleration** as the magnitude of the vector difference of the two mean velocities divided by the time between the centers of the two windows, (x + y)/2. Assume this quantity is at most **A** m/s². Cauchy–Schwarz gives

```text
A (x + y) / 2 ≥ p / x + q / y ≥ (√p + √q)² / (x + y)
x + y ≥ √(2 / A) (√p + √q).
```

For example, one can approach and leave a reversal at constant acceleration. With p = q = 45 m and A = 10 m/s², the minimum is 6 s. The synthetic test uses x(t) = 5 t² from −3 to +3 s and reaches that bound.

An instantaneous XY acceleration limit A would imply the window limit by averaging velocity differences across each pair of intervals. The weaker window assumption suffices. A high-frequency suspension impact can produce a high accelerometer peak without a comparable change in the mean horizontal velocity. The diagnostic calculates the actual window statistic from measured positions and times. It does not interpret `gLat` or `gLong` peaks as absolute limits.

## Combining the bounds

For each outer pair, keep the strongest bend inequality over middle gates. Take the larger of that bound and D/V. The two inequalities cover the **same elapsed time**. Adding them would overstate the minimum.

`Envelope.solve` computes the strongest sum of nonoverlapping intervals by dynamic programming. For each end gate j, either keep the preceding bound or append an interval i → j to the best bound through i. Gaps contribute zero. A traceback gives the chosen intervals and their individual time contributions in `detail.intervals`. This construction allows incompatible optimal placements on consecutive gates and imposes no power curve, gear changes, braking lag, vehicle dimensions, traction circle or climb penalty. Those simplifications favor a short time.

The JSON includes these three checks.

- `measurements` reports the maximum speed over the retained pairs and maximum window acceleration over the retained triples on each eligible rolling lap. It uses no traces from other recordings.
- `scenarios` sweeps assumed window speeds of 51, 52 and 55 m/s against 10, 12, 15 and 20 m/s². These round numbers are sensitivity scenarios. They are independent of any specific driver's result.
- `required_acceleration_mps2` uses bisection on A to find the least acceleration allowance consistent with the target at each V. A null result means the speed bound alone exceeds the target. Passing this check does not imply a feasible line exists.

## First primary validation

The [v1 diagnostic](../experiments/interlagos/envelope.json) used all fourteen eligible rolling trajectories on the primary input. All crossed all 365 gates. The largest measured window speed was 50.074 m/s and the largest measured window acceleration was 9.298 m/s². The [screening snapshot](../experiments/interlagos/envelope-screening.json) contains the three earlier reference checks separately.

The v1 validation baseline was 137.471 s, so the target was **89.35615 s**. At the generous assumed limits of 52 m/s and 15 m/s², the gate inequalities already require at least **92.647 s**. Even 55 m/s at the same acceleration requires about **90.474 s**. At 52 m/s the acceleration limit would have to be at least 17.304 m/s² for these inequalities to allow the target. That is about 1.86 times the largest measured change of window velocity per second.

Two sensitivity checks change one important assumption at a time. Both recompute the interval partition and recheck all fourteen trajectories. All still crossed all gates in order.

| Case | Gate extension per side | Longest window | Speed cap | Assumed window acceleration | Measured maximum | Conditional minimum |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Wider lateral allowance | 5.5 m | 380 m | 52 m/s | 15 m/s² | 9.252 m/s² | 90.241 s |
| Turning alone | 2 m | 1,200 m | None | 11 m/s² | 9.298 m/s² | 92.725 s |

The first calculation allows over twice as much lateral freedom at every gate. The second removes the speed ceiling completely and allows longer windows spanning whole straights. Only changes in mean velocity then contribute to the eleven selected time inequalities. With no speed term, each window contribution scales as 1/√A. The same holds for the longest chain because all the chains scale by that same factor. If the bound at unit acceleration is T₁, reaching a time T requires at least (T₁ / T)² m/s². For the primary v1 target this gives **11.845 m/s²**, even with no top speed, gear or power restriction. The JSON keys are `wide_gates` and `no_speed_cap`.

These are necessary conditions for the assumed motion. The bounds omit time lost to gear changes, limited power and steering lag. Conversely, an untested trajectory could exceed the assumed speed or acceleration, or miss a modeled gate while satisfying the actual wheel rule. These results explain the scale of the target and provide a check against implausible forecasts. They do not prove a universal limit or replace the live comparison.

## Reproduction and limits

Run after collecting the reference. For a completed validation series, pass the suffix of its stage name, such as `final-1`, to replace the screening threshold with **0.65 times the fresh validation baseline**.

```powershell
python -B -m racing_line.envelope --work experiments/interlagos --series final-1
python -B -m unittest discover -s tests -p test_envelope.py -v
```

The command reads the raw traces or their portable archives, verifies each rolling file against its journal hash and writes `envelope.json`. Use the directory containing all retained search traces. The results are conditional on ordered crossings, assumed velocity and acceleration limits and the accuracy of sampled positions. An observed maximum does not certify the physical maximum across all possible geometries. Only fresh alternating starts and wheel audits can confirm an improvement.

## Could one exceptional corner be enough?

Keep the ordered gate assumption and a 52 m/s cap on the magnitude of the mean XY velocity in every retained pair. Now allow arbitrarily large window accelerations in some intervals. The question is how many **disjoint** intervals must exceed a given acceleration A for the target to be possible.

An interval with a reversal can have nearly coincident endpoints. It still takes time to reach the middle gate. For each outer pair i,j, `Envelope.speed_distances` computes the strongest sum of nonoverlapping projected distances contained entirely between those gates. Dividing by V gives a speed-only lower bound F. This holds even with unrestricted acceleration.

Let U be the strongest turn bound between i and j at acceleration A. Pick a positive discount c in seconds and assign the interval the capped cost

```text
C = max(F, min(U, F + c)).
```

If the relevant acceleration window respects A, the actual duration is at least C. Even if it exceeds A, the actual duration is at least F, which is at least C − c. As before, choose the chain of disjoint intervals with the largest sum S of these costs. With k violations in the selected windows, the rolling duration must be at least S − k c. Reaching T seconds therefore requires k ≥ (S − T) / c. Round that lower bound up, allowing 10⁻⁸ s for arithmetic error. The implementation searches discounts from 0.1 to 3.8 s in 0.1 s increments and records the strongest certificate. The search does not have to find the globally best discount. Every chosen value gives a valid conditional inequality.

For example, the [v2 supplement](../experiments/response/primary/exception-bounds.json) used T = 89.379550 s and obtained the following necessary counts. The last column still allows unlimited acceleration in one fewer interval than required.

| A (m/s²) | Discount c (s) | Capped sum S (s) | Required disjoint windows above A | Minimum time with one fewer (s) |
| ---: | ---: | ---: | ---: | ---: |
| 10 | 2.8 | 101.380 | 5 | 90.180 |
| 11 | 3.1 | 100.603 | 4 | 91.303 |
| 12 | 2.8 | 97.680 | 3 | 92.080 |
| 15 | 2.5 | 92.154 | 2 | 89.654 |

The windows within any one row do not overlap in elapsed time. Adjacent windows may share a boundary gate. Different rows choose different chains, so the counts cannot be added together. The maximum measured window acceleration on **any** of the eligible v2 laps was about 9.20 m/s². The constraint uses changes in average velocity over tens of metres or more. An isolated high accelerometer reading does not satisfy it. Exceeding the speed assumption or missing a modeled gate can invalidate the counts.

Run after the matching envelope command. The new JSON points to the exact original diagnostic by SHA-256 and retains each chosen chain with costs and gate positions.

```powershell
python -B -m racing_line.envelope --work experiments/response/primary --series response-2 --exceptions
```

## How much could simply shortening the line save?

A separate [distance calculation](budget.py) uses the same 365 ordered gates. The first is at 30.88 m and the last at 4,285.69 m. It allows corners with arbitrary heading changes, a free start and finish anywhere on the two end segments, and no driving time for the rest of the lap. It only requires the planar location of each crossing. This approximation gives an optimistic lower bound on distance. It cannot supply a usable racing line.

For a short trial polygon, repeatedly update one crossing on each gate. With both neighboring crossings fixed, minimize the sum of distances to them. If both lie on the same side of the gate's line, reflect one across that line. The straight segment between the resulting points intersects the line at the minimizing point. In coordinates along the gate, weight each neighbor by the other neighbor's perpendicular distance to the line and divide by the sum of the two perpendicular distances. Use the midpoint when both lie on the line. For an end gate simply project the only neighbor. For interior gates take 1.9 times the change toward the minimizing coordinate to accelerate convergence. Clip the result to the segment. This gives a feasible upper estimate on the relaxed geometric problem.

There is a lower estimate even when those iterations have not converged. Let Pᵢ be an arbitrary admissible crossing, Gᵢ the gate center, uᵢ the corresponding trial chord's unit direction, and set u to zero before the first gate and beyond the last gate. Every possible polygon satisfies

```text
length ≥ Σ uᵢ · (Pᵢ₊₁ − Pᵢ)
       = Σ (uᵢ₋₁ − uᵢ) · Pᵢ
       ≥ Σ [(uᵢ₋₁ − uᵢ) · Gᵢ − extentᵢ(uᵢ₋₁ − uᵢ)] = D.
```

The last step minimizes the linear functional on each complete gate. Unlike independently picking the best endpoints for each chord, it requires the incoming and outgoing endpoints at a shared gate to agree. `budget.shortest` checks the gap between the two estimates every ten sweeps, stopping at 0.00001 m or 1,000 sweeps. This is numerical convergence on the calibrated geometry. The true paint and hub positions have a much larger uncertainty.

Use D to bound the time budget for slower sections. Suppose the magnitude of the mean XY velocity between **consecutive** crossings is at most V. Add up the elapsed time b of windows below v, where v is less than V. For a lap no longer than T, even allowing instant acceleration and braking,

```text
D ≤ b v + (T − b) V
b ≤ (V T − D) / (V − v).
```

These windows are shorter than the ones used for the turning bound. Their average speeds use the XY distance between successive interpolated gate crossings divided by the time between crossings. They differ from instantaneous speedometer readings. This calculation needs no acceleration assumption.

For example, the [v2 speed budget](../experiments/response/primary/speed-budget.json) has a target of 89.379550 s and D = 4,044.861 m for gates extended by 2 m. The required mean speed is at least 162.918 km/h. At V = 52 m/s, the sum of windows below 120 km/h could take at most 32.297 s. The three eligible candidate laps spent 69.476, 69.545 and 69.540 s in those windows. The maximum measured adjacent-window speed among all six validation laps was 50.163 m/s. Even with the extension increased to 5.5 m per side, the minimum geometric length is about 3,970.272 m and the allowance below 120 km/h only grows to 36.293 s. This identifies the scale of the missing corner speed. Faster unseen trajectories could have a different distribution.

Regenerate both calculations for a completed primary study using its `campaign-state.json` selection. The output retains the lateral coordinates, both distance estimates, assumed speed cap, time allowances and every eligible validation start's measured values. The test suite checks the lower inequality against simple exact geometries.

```powershell
python -B -m racing_line.budget --work experiments/response/primary
python -B -m unittest discover -s tests -p test_budget.py -v
```
