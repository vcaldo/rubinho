# Adaptive primary search at the revised goal

The first independent confirmation left 2.8871 seconds to find at the revised 10% goal. Its geometry and result remain in [the confirmation report](CONFIRMATION.md). Further work starts from the **search** telemetry of `polish-protected`, identified by the original primary recording, script and rolling-telemetry hashes. The six confirmation starts are outside the training set.

## What stays fixed

The [policy](../primary-explore/policy.json) and numbered [waves](../primary-explore/waves/) give the timeline. Each wave records the ordered file and XYZ script hashes before the first start of that wave, earlier starts by ID and the digests of previous waves. A resumed wave refuses changes to this history. A proposal receives at most one screening start. We can use a finished lap with an exit for diagnosis. Only eligible rolling times enter the ranking.

The work directory inherits the initial three seam starts. The median of 137.570 s sets the screening limit at 123.813 s. No later reference or candidate comparison can enter that median. The measured vehicle, conditions, launch procedure, eligibility test and clock stay fixed. Only the submitted XYZ positions vary. The final seal closes the ordered list before validation. The fastest eligible search lap advances, with the earliest ID breaking ties. The first six independent outcomes in a clean validation are three seam and three candidate rolling times, alternating with seam first. Finish at the first complete pair with at least three eligible laps per side. After six pairs without enough evidence, retain the incomplete series and try the next eligible screen separately.

## Varying point intervals

A driving line contains two choices. One is where to put the car and the other is how to approximate that curve with a polygon. The game can move individual planner points while balancing adjacent turns. Changing chord lengths changes how much direction changes at each vertex even at constant radius. This can affect both path relaxation and where the car starts to brake.

[`intervals.py`](intervals.py) builds a periodic cubic through the parent positions. Each requested interval has length 3.36 m plus a fraction of the available extra length. The maximum length at a parent point is the lesser of 15.58 m and a multiple of the approach subdivision threshold in [the preview study](PREVIEW.md), subject to the 3.36 m minimum. Sum the desired lengths of one repeating pattern at each parent knot. Integrate the reciprocal of this sum over distance using the reciprocal of the average of each pair of adjacent sums. Round the total number of periods, invert cumulative density to locate their boundaries and redistribute the extra length of each complete period by its weights. This avoids one short chord at closure.

A weight pattern of (0, 1) gives a short and a long interval. (0, 1, 1) gives one short and two long intervals. Transfer the observed supporting wheel margin from the parent, translate it laterally by the change in requested position and correct local deficits with the [compact shifts](direct.py). Retain at least 0.235 m of predicted support and 0.028 m of sampled paint clearance. Heights follow the parent curve. Only the initial XYZ position and its original direction and up vectors are fixed by the placement rule.

The eight offline designs and assumptions remain in `offline/interval-*.json`. We drove the pair for its low relaxed time and the second pattern to distinguish the two models. The other six were less attractive given the predicted cost of unequal adjacent turns.

| Pattern | Static prediction (s) | After relaxation (s) | Measured rolling (s) | Minimum support (m) |
| --- | ---: | ---: | ---: | ---: |
| Short, long | 126.149 | 126.258 | 126.958 | 0.3328 |
| Short, long, long | 126.203 | 133.278 | 131.700 | 0.4576 |

Both rolling laps qualified. The second lost 1.198 s between 1,820 and 2,180 m relative to the parent screen. Exit speed there dropped by about 14.9 km/h. The static model missed this response. The relaxation estimate was more useful for choosing which spacing patterns to avoid.

## Using observed wheel reach

A car can straddle the paint on a paved kerb. It can also run beyond the line requested by the optimizer. Earlier candidates were constrained to keep the target polygon within the stripe. The new proposal family allows limited requests on hard shoulders. [Measured eligibility](limits.py) remains identical for every reference and candidate. The signed target clearance is retained, including negative values. A proposal gains no credit for estimated support if actual contact is missing.

[`widen.py`](widen.py) starts at the same human normals and interpolates the difference between observed and requested offsets there. Let b be the smoothed leftward tracking offset, σ the local smoothed absolute residual, L and R the measured reach of a loaded hard-surface tyre to the left and right, and F the requested reserve plus a multiple of σ. At the right boundary keep a margin of at least F − b − L. At the left boundary keep at least F + b − R. Negative margins are possible. Limit each by the option's maximum extension for the adjacent surface. Keep at least 0.15 m inward on grass, 0.35 m on gravel and 0.14 m at unclassified edges in the continuous solver. Keep the existing pit controls.

The existing energy and headroom model takes those bounds. The table of `OPTIONS` sets the assumed power, controller response, bending cost, tracking reserve and surface extensions. Sample each solution at six approach ratios from 0.875 to 0.959 with a nominal sagitta limit of 0.30 m. Correct the transferred support and gross outline shortfalls, then correct any remaining measured-map restrictions. Choose the lowest weighted score, 60% of the relaxed prediction and 40% of the three-scenario estimate.

[`kerb.Target`](kerb.py) checks the rounded chords, including closure, at intervals below a metre. For a point outside the stripe it looks up the adjacent surveyed surface. On the narrow unclassified painted strip up to 0.40 m outside, probe 0.48 m from the edge on the same side. Reject soft or unknown terrain, ambiguous pit extensions, over 0.90 m on a kerb or over 0.55 m onto other paving. Hold this adapter separate from the track used by the wheel checker. These distances are conservative design choices within this proposal family. They do not redefine the circuit.

The retained `kerb-*` drafts failed the XYZ-only check because the first sample still had recording fields. The `width-*` drafts failed local terrain checks after the placement fix. None was submitted. The `shoulder-*` proposals protect the sampled terrain and the translated footprint separately. Simulated wheel motion can still differ from the forecast.

## Reproduction

Use the single-player instructions in [REPRODUCE.md](REPRODUCE.md). Each generation step is offline. The `plan` step appends an immutable wave once. Use `check` to verify it and `run` again to resume. On an existing journal skip any already planned waves. To reproduce a fresh wave history, use a separate checkout with a fresh primary campaign. Measured IDs and telemetry-dependent outputs can change.

```powershell
python -B -m experiments.racing_line.intervals interval-pair interval-long interval-short interval-ramp interval-fall interval-wide interval-close interval-sparse
python -B -m experiments.racing_line.explore plan interval-pair interval-long
python -B -m experiments.racing_line.explore check
python -B -u -m experiments.racing_line.explore run
python -B -m experiments.racing_line.widen shoulder-opening shoulder-inset shoulder-late shoulder-early shoulder-radius
python -B -m experiments.racing_line.explore plan shoulder-opening
python -B -u -m experiments.racing_line.explore run
```

All three qualified. They ran 126.567 s, 126.801 s and 126.546 s in the registered order. Each reached its minimum measured support between 2,548.92 and 2,551.04 m, with 0.0213, 0.0593 and 0.0252 m, respectively. Relative to the v6 parent screen, `coupled-entry` saved 0.146 s from 2,180 to 2,610 m but lost 0.249 s from 3,050 to 4,130 m. `coupled-turn` saved 0.164 s from 30 to 1,130 m and lost 0.234 s in that last interval.

## Gear and point density

Examine the gear, speed and time from the 42 primary screens up to wave 4. The [nine overlapping windows](sector_screen.py) define timing intervals and shorter apex windows. Interpolate each gate crossing in simulation time between consecutive telemetry samples. Keep only the lowest non-neutral gear in each apex window to group results. Individual gear durations and shifts are retained in the underlying samples. These windows overlap deliberately. They do not form a lap total.

| Window | Gear | Eligible runs | Median window (s) | Best window (s) |
| --- | ---: | ---: | ---: | ---: |
| 1,130–1,810 m, Lake | 4 | 8 | 19.032 | 18.711 |
| 1,130–1,810 m, Lake | 5 | 34 | 18.571 | 18.434 |
| 3,100–3,720 m, uphill exit | 3 | 9 | 19.575 | 19.338 |
| 3,100–3,720 m, uphill exit | 4 | 33 | 19.383 | 19.304 |

A slower apex can trigger an extra downshift and stronger subsequent acceleration. Neither of these comparisons gave a clear reason to pursue it. Geometry, speed and gear vary together, so this is not a causal estimate of changing gear. The gearbox code remained untouched.

[density.py](density.py) holds the `join-safe` input knots fixed and fits a periodic cubic spline through them. Match the first and second derivatives of consecutive Hermite segments. With w equal to the outgoing length divided by the sum of incoming and outgoing lengths, let u and v be the respective incoming and outgoing unit directions. Solve 2Dᵢ + wDᵢ₋₁ + (1 − w)Dᵢ₊₁ = 3(wu + (1 − w)v) for the derivatives D by 45 Jacobi iterations. Maximum row contraction is 1/2. Elevation stays linearly interpolated along the same segments.

Compute the nominal interval as the minimum of the recipe cap, preview fraction times the local subdivision threshold, and the desired turn angle divided by curvature magnitude. Modulate that interval by the relative change of curvature magnitude over 24 m to either side. Clamp to 3.38–15.5 m, with the upper bound also limited by 95% of the preview threshold when feasible. Redistribute the intervals over the loop by cumulative density. Correct the footprint to at least 0.18 m predicted supporting overlap and require hard terrain under any requested extensions. Check three small overall variations per schedule. Minimize 45% of the fitted clock, 35% of the relaxed prediction and 20% of the direct estimate.

The twelve schedules include a wide range of sampling densities. `density-pace` had a low score with no forecast additions in the first fitted model. `density-early` was the best of the four recipes that respond to the sign of the curvature gradient. `density-fine` tests the shortest uniform cap as a contrast. The remaining schedules stayed offline. A separate [moving-window model](ROLLOUT.md) made [three forecasts](../primary-explore/offline/horizon-predicted-006.json) before the live trials.

```powershell
python -B -m experiments.racing_line.sector_screen 4
python -B -u -m experiments.racing_line.density density-fine density-repeat density-middle density-angle density-light density-early density-late density-brake density-drive density-short density-tight density-pace
python -B -m experiments.racing_line.horizon test
python -B -m experiments.racing_line.horizon fit
python -B -m experiments.racing_line.horizon check --wave 4
python -B -m experiments.racing_line.explore plan density-pace density-early density-fine
python -B -u -m experiments.racing_line.explore run
python -B -m experiments.racing_line.horizon check --wave 6
```

## Corrections from soft contact and narrow support

The first coupled proposals had grass contact in braking near the Lake and during sustained acceleration on the final climb. In places the measured tyre remained on grass more than 0.30 m from the end of the mapped patch. Other tyres still supported the car on the circuit. That is why the laps qualified while showing a time loss. [traction.py](traction.py) attempts to prevent this loss.

For each loaded wheel measured on soft terrain, probe inward along the reference normal in 0.035 m steps for at most 1.4 m. If the surveyed surface did not show the soft patch at the measured position, use the distance outside the paint with at least one step. The requested correction is a fraction of this depth plus a buffer. Also require enough displacement to meet the recipe's predicted support reserve with an extra 0.012 m. Keep the strongest signed condition per side in each 2 m station bin.

Use a continuous offset f(s) along the submitted line's normal. For each requirement i with inward sign dᵢ, impose dᵢ f(sᵢ) ≥ bᵢ, the smallest needed displacement. Represent f(s) by a sum of Gaussian functions exp(−Δs²/(2w²)) centered at the observations, with Δs measured around the shorter side of the loop. Each signed coefficient is dᵢ αᵢ with nonnegative αᵢ. For the minimum norm solution in this local kernel model, a single dual coordinate changes by max(−αᵢ, bᵢ − dᵢ f(sᵢ)). Select the largest absolute update, then update the field at all observations. Stop within 0.001 m or reject after 1,000 steps. Preserve placement, orientation, elevation and the 30 m gate neighborhood. Correct any remaining projected support or outline deficits on the rounded chords.

Test w of 23, 32, 42, 56 and 70 m. Rank each recipe by 60% of the moving-window time and 40% of the density study score. Every one of ten recipes chose 70 m. This suggests comparing wider corrections in later work. Wave 7 chooses a standard and a conservative correction of the lowest forecast family (`coupled-entry`), a correction of the fastest measured parent (`join-flow`), and a correction of the strongest early sector (`shoulder-inset`). Avoid selecting only the smallest buffers on predictions separated by hundredths of a second.

```powershell
python -B -u -m experiments.racing_line.traction grip-entry grip-entry-light grip-entry-wide grip-turn grip-launch grip-flow grip-flow-tight grip-safe grip-inset grip-edge
python -B -m experiments.racing_line.explore plan grip-entry grip-inset grip-flow grip-entry-wide
python -B -u -m experiments.racing_line.explore run
```

## Measured shoulders and new connections

The first four proposed shoulder lines all completed both timed laps. The following clocks are single **search** measurements. The `shoulder-late` alternative was retained offline. It had a less favorable relaxed estimate than `shoulder-early` with less forecast support.

| Line | Rolling (s) | Minimum support (m) | Limiting station (m) |
| --- | ---: | ---: | ---: |
| shoulder-opening | 126.535 | 0.0921 | 3,073.44 |
| shoulder-early | 126.656 | 0.0943 | 3,072.85 |
| shoulder-inset | 126.373 | 0.2335 | 3,077.46 |
| shoulder-radius | 126.569 | 0.0686 | 3,072.51 |

Relative to the 126.534 s parent screen, `shoulder-inset` saved about 0.314 s between stations 30 and 1,130 m. It lost 0.095 s over the next 690 m and about 0.211 s between 3,050 and 4,130 m. All four showed the same direction of loss in the latter two ranges. The contact evidence included grass near the approach to T4 and on the climb. Hard-surface support remained at other loaded tyres. Results from the other drivers were never used in this diagnosis.

[`connections.py`](connections.py) uses the [v5 transition](BLEND.md) with a new set of stations. The gates at 890, 1,860, 2,540, 3,110 and 4,160 m separate the approach to the Lake, the central bends, the hairpin and sweep, the final uphill section and the opening section. They are close to junctions where the measured parents have similar position and heading. Test five sets of transition half-widths. Both parents' translated wheel footprints must pass across each connector and 14 m on either side. Require at least 0.065 m projected support, preserve placement and reject any incompatible edge or knot gap. Within each assignment minimize an equal blend of the [fitted response](ROLLOUT.md) and the mean of the earlier static and relaxed scores.

`join-flow` preserved the first section from `shoulder-inset`, the Lake and the climb from `polish-protected`, and the central sections from `shoulder-opening` and `shoulder-early`. Its independent roll was 126.236 s with 0.0462 m of support. Its inputs' separate section times summed to 125.955 s. `join-safe` retained more of the earlier geometry. It ran 126.335 s with a larger 0.2905 m margin. In both cases the continuous connectors changed the approach. A sum of separate timings cannot confirm the effect of a combination.

## Evolving the rounded vertices

[`evolve.py`](evolve.py) starts from a measured eligible screen. Keep the 27 m around either side of placement untouched. For each original knot store a lateral change u and a progress change d. A cubic through the parent positions gives the new XY coordinate at the original arc length plus d. Add u times the normal at the original knot. Heights are interpolated on the parent. Limit d to ±4 m and u to the lesser of the recipe cap and the precomputed support allowances of both adjacent chords. Round positions to the same millimetres used by the game. Keep consecutive lengths between 3.13 and 16 m.

Each of 72 generations draws 72 alternative compact shifts. The seed, probability of a progress move and lateral scale are in `RECIPES`. Each move uses one knot as a center and a width between 22 and 144 m on either side. At normalized distance t use (1 − t²)³ inside the support and zero outside. A fraction of the moves multiply this by 4t to perturb the two sides in opposite directions. The maximum amplitude decreases as the generation number grows.

Each child is scored on the entire loop with three [response scenarios](ROLLOUT.md). The first uses the fitted settings. The next two use 40 and 16 initial bending steps and smaller lateral displacement limits. The robust part of the score uses 60% of the middle model and 40% of the shortest relaxation. A recipe chooses how to blend that with the fitted estimate. Cache subdivision thresholds for nine generations at a time. Also evaluate combinations of improving moves at least 76 m apart. Retain the best score, then refresh all thresholds at the next checkpoint. The final choice checks every checkpoint against the actual rounded target, the local surface allowance and the projected footprint. Recompute the estimates after corrections.

The first four searches tested 21,873 alternative changes before those final checks. The two smallest adjusted model scores were 125.836 s for `evolve-shape` and 125.853 s for `evolve-edge`. The two related proposals, `evolve-guard` and `evolve-model`, were slower on the blended forecast and stayed offline. Generation logs retain all accepted offset changes, model costs, counts and rejection reasons. Deterministic seeds regenerate the rejected perturbations.

## Further commands in order

Run the following after the first two waves. The first six completed primary selection studies and the original primary search inputs must be available. The [model guide](ROLLOUT.md) specifies the optional Rust toolchain for generation.

```powershell
python -B -m experiments.racing_line.explore plan shoulder-early shoulder-inset shoulder-radius
python -B -u -m experiments.racing_line.explore run
python -B -m experiments.racing_line.rollout fit
python -B -m experiments.racing_line.rollout check
python -B -m experiments.racing_line.connections join-mid join-climb join-short join-inset join-first join-flow join-safe join-apex join-radius join-wide join-drive
python -B -m experiments.racing_line.evolve evolve-guard evolve-edge evolve-model evolve-shape
python -B -m experiments.racing_line.explore plan join-flow join-safe evolve-edge evolve-shape
python -B -u -m experiments.racing_line.explore run
```

The `fit` step can run during the shoulder tests because it reads only the earlier 32 search starts. Wait for the six new probe results before the `check` command. The new connections require eligible parent screens. A failed parent must remain in the journal.

Both selected evolutions slowed the AI. `evolve-edge` recorded 126.946 s and `evolve-shape` recorded 126.596 s. Both qualified. The latter had only 0.0363 m supporting overlap at 3,068 m. Their modeled plans added over 30 vertices to each route. The model underestimated the cost of the new irregularities. Keep the two connection lines in the eligible ranking.

## Separating the planned and achievable speeds

An ideal driver would use the forces available to the car. The AI also needs a difference between the speed it requests and the speed it has achieved in order to accelerate. The [sensitivity experiment](ideal.py) compares a continuous energy solution with a forward simulation of the AI on a polygon from that solution. The first three cases assume 0.90 g for both cornering and braking and multiply the drive curve by 1.08. Reducing the headroom coefficient from 0.33 to 0.20 to zero took the continuous clock from 125.422 to 124.336 to 123.004 s. The corresponding AI estimates rose from 125.857 to 126.052 to 126.279 s. All ten diagnostic polygons exceeded the requested paint allowance somewhere. They were never submitted. None of these estimates establishes a physical performance limit.

### A coupled optimization

[planning.Model](planning.py) augments each lateral offset and normalized vehicle energy e with another unknown q. With A equal to the assumed peak lateral acceleration of the car, e = v²/(2A) and q = r²/(2A), where r is the planner's auxiliary speed. Keep the existing constraints on the car, trajectory cost, travel time and lateral bounds. Use the same smoothed tracking discrepancy and tyre reach as the shoulder proposals. For each station i compute the chord length d to the next station, signed heading change divided by mean adjacent chord length k, and K = (1 − f) kᵢ + f kᵢ₊₁. The forward weight f approximates the longer curvature calculation in the AI.

Let ρ be car grip divided by assumed planner grip, λ the headroom coefficient, β the planner's braking scale and h(x) = (x + sqrt(x² + 0.004²))/2 a smooth positive part. Impose three extra requirements at every station, including the join.

- 0 < qᵢ < 70²/(2A) keeps the auxiliary speeds finite.
- sqrt(eᵢ/qᵢ) + λρ h((eᵢ₊₁ − eᵢ)/d) < 1 forces extra radius or lower vehicle speed where acceleration is needed.
- (2ρ qᵢ K)² + (βρ h((qᵢ − qᵢ₊₁)/d))² < 1 reserves steering force where the planner needs to brake.

The two speed curves are only solver variables. They never reach the game. The ellipse depends on a local curvature approximation and cannot capture the full steering, gear, lag and throttle history. These constraints favor a line the controller can accelerate along after a corner. The [rollout](ROLLOUT.md) estimates how the rounded chords would actually drive.

### Numerical solution and choice

Minimize time plus the existing bending penalty and negative log barriers on the slacks. Differentiate the local slacks with respect to the offset and both energies. The original folded ordering groups three variables per station, with a symmetric positive approximation to the Hessian stored in a band of 20 off-diagonal entries. Use a regularized Cholesky solve and backtrack to a feasible decrease. The six `plan-*` first attempts started with uniformly low energies. Their short iteration budget ended far from convergence, so none advanced.

The six `coupled-*` attempts start with the earlier [headroom solver](headroom.py) at 0.90 g lateral and 0.89 g braking. First bound q by the local radius, with 1.8% slack. Start from the tightest bound and walk backwards around the circle. At each station preceding a slower one, solve the quadratic ellipse with its successor fixed. If needed, lower all car energies by 1% at a time until every inequality holds. Include positive second derivative terms from the acceleration hinge. Use the five barrier weights in `WARM`, allowing 40 steps per weight. The [tests](../tests/test_planning.py) check the analytic gradient against central differences and exercise the initialization and the two-profile solve.

Sample six fractions of the approach subdivision threshold with a 0.28 m sagitta limit. Correct projected wheel support and hard-surface limits, then minimize 50% of the fitted clock, 30% of the relaxed clock and 20% of the direct estimate. For wave 5 take the three smallest weighted forecasts across recipes. These are `coupled-entry` (125.939 s), `coupled-launch` (126.058 s) and `coupled-turn` (126.086 s). The remaining profiles stayed offline.

```powershell
python -B -m experiments.racing_line.ideal
python -B -m experiments.racing_line.planning plan-profile plan-drive plan-entry plan-turn plan-balance plan-launch
python -B -m experiments.racing_line.planning coupled-profile coupled-drive coupled-entry coupled-turn coupled-balance coupled-launch
python -B -m experiments.racing_line.explore plan coupled-entry coupled-launch coupled-turn
python -B -u -m experiments.racing_line.explore run
```

## What happened on the road

The measured rolling clocks in waves 5–7 were all eligible. Soft contacts count individual wheel readings on grass. The minimum refers to the supporting tyre in the least favorable frame under the shared wheel rule. Neither value measures the distance from the requested path to the painted edge.

| Wave | Line | Time (s) | Minimum (m) | Grass contacts |
| ---: | --- | ---: | ---: | ---: |
| 5 | coupled-entry | 126.567 | 0.0213 | 115 |
| 5 | coupled-launch | 126.801 | 0.0593 | 118 |
| 5 | coupled-turn | 126.546 | 0.0252 | 114 |
| 6 | density-pace | 126.500 | 0.2438 | 44 |
| 6 | density-early | 126.468 | 0.2662 | 38 |
| 6 | density-fine | 127.335 | 0.1343 | 18 |
| 7 | grip-entry | 126.301 | 0.1704 | 0 |
| 7 | grip-inset | 126.457 | 0.2324 | 0 |
| 7 | grip-flow | 126.268 | 0.1923 | 0 |
| 7 | grip-entry-wide | 126.436 | 0.2439 | 0 |

All three coupled designs came closest to losing support near the 2,550 m station. Samples on grass appeared on the approach to the Lake and the final climb. Relative to `coupled-entry`, `grip-entry` saved 0.266 s. The interval from 3,050 to 4,130 m accounted for 0.240 s of the gain. The wider correction saved 0.252 s in this interval but only 0.131 s overall. The two other corrections eliminated grass while adding 0.084 s to `shoulder-inset` and 0.032 s to `join-flow`. Despite the identical first 71 requested positions on `shoulder-inset` and `grip-inset`, their clocks from 30 to 1,130 m differed by 0.174 s. The incoming vehicle state, shift timing and variation across starts can hide or mimic a local effect.

Run the coupled study before the density and traction steps above. Continue with the [variable mesh and kerb study](MESH.md). Every live step uses the same primary input and measurement code. The projected tyre overlap and the estimated speed serve only to select proposals.
