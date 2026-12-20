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
