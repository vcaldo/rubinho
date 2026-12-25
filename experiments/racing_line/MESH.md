# Selecting the polygon and the underlying curve together

Changing the placement of vertices can affect how an AI sees the entry and exit of a turn. In the [fixed spline study](ADAPTIVE.md) three resampled versions of the same curve took 126.500 s (334 points), 126.468 s (337 points) and 127.335 s (923 points). The parent took 126.335 s (316 points). Denser sampling alone did not help. The [constant-radius diagnostic](ROLLOUT.md) also gave little reason to use a single repeating pattern around the whole circuit.

This primary-only extension lets the number, longitudinal position and transverse position of vertices change together. It scores the submitted polygon after millimetre rounding. Only XYZ and the original placement orientation reach the game.

## Local coordinates and movement

[Mesh](mesh.py) constructs a periodic cubic spline through a single eligible primary search. The [spline equations](density.py) match second derivatives at the join. A new point has distance s along the original polygon and displacement u to the left of the spline. Its XY position is the spline position at s plus u times the normalized interpolated normal. Its height comes from the original polygon by linear interpolation at s. Keep the 31 m around placement on either side fixed.

Choose a center knot with a seeded draw. Use two kinds of edits.

1. For a lateral move, take a compact displacement with half-width w between 20 and 156 m. Use (1 − t²)³ inside |t| < 1 and zero elsewhere, with t the signed distance from the center divided by w. For one fifth of the draws multiply by 4t to push the two sides in opposite directions. Decrease the maximum amplitude as the generation number increases.
2. To redistribute the polygon, select up to sixteen intervals to either side. Keep the end vertices and add or remove up to two intervals, respecting length limits. For the jth interior point with t = j/n, set the fraction of span to t + a sin(πt)/π + b sin(2πt)/(2π). Draw |a| ≤ 0.49 and |b| ≤ 0.27, reducing these limits linearly to 35% by the end. The derivative is positive. Interpolate offsets from the existing local knots to preserve previous lateral edits.

## Checks before and after the search

The fast check precomputes the remaining margin to the projected parent footprint and surface limits. Use stations no more than 1.65 m apart, debit each measured contact to the two neighboring checks, and compare the normal displacement of the **new chord** at that station. Reject intervals of 3.18 m or less. The old 16 m maximum still applies to ordinary scripts. Only explicitly versioned proposals in this study can request up to 24 m. The 23.90 m search cap lies below the 25 m half-second threshold at 50 m/s. Long chords can still be subdivided on approach.

Near a pit branch the closest map station went backwards by about 4.6 m in the `coupled-turn` parent. Its first generation attempt stopped before search. For local jumps of at most 12 m, freeze the neighborhood within 12 m and sort station indices for matching tyre evidence, keeping the script vertices in their original order. Larger jumps stop generation. The final [track projection](generate.py) must still have forward heading along every subsegment and complete exactly one GP circuit.

Every twelfth generation, take a snapshot. Translate the original measured tyre support to the candidate against the actual polygon, correct remaining shortfalls and verify every chord, including closure, at intervals below a metre. The usual [kerb and hard-shoulder limits](kerb.py) apply. The actual lap is always assessed against the same painted track, pit rule and loaded wheel contacts as its reference.

## Evaluating changes

Three [moving-window simulations](ROLLOUT.md) use the same parent engine table. The first is the fitted setting. The second uses 32 Hz, 0.37 m relaxation, unit split multiplier, 0.28 response, 0.10 drive loss and a 0.19 s rising delay. The third uses 29 Hz, 0.34 m relaxation, 1.15 per second near-point feedback toward the nominal line, a 0.985 split multiplier, 0.33 response and 1.5 m front displacement. These are sensitivity scenarios for numerical prediction. None changes the game.

For each model subtract its time on the unchanged parent. Take 75% of the weighted mean of those differences (50%, 30%, 20%) plus 25% of the worst difference. A proposal must improve this cost by at least 0.001 s. Test up to 56 mutations per round. In order of cost, combine successful changes that leave at least 80 m untouched between them and retest each combination. Keep the lowest full-loop score. Repeat for 72 rounds. The journal stores random seeds, model settings, rejected checks by kind, accepted knot positions, simulation values and snapshot results. After corrections, rank snapshots by 84% of the moving-window difference plus 16% of the [earlier density score](ADAPTIVE.md) difference. Only actual wheel-eligible rolling clocks rank the live screen results.

## Reproduction

Run in the repository root with the initial primary campaign, all parent screens, and both fitted models available. The [toolchain and numerical checks](ROLLOUT.md) are shared with the earlier studies. The optimizer is offline.

```powershell
python -B -u -m experiments.racing_line.mesh mesh-count mesh-both mesh-line mesh-turn mesh-flow
python -B -u -m experiments.racing_line.mesh mesh-hard mesh-early mesh-sweep
python -B -m experiments.racing_line.explore plan mesh-hard mesh-flow mesh-turn mesh-line mesh-early
python -B -u -m experiments.racing_line.explore run
```

The short-chord alternative `mesh-line` had a larger predicted gain than `mesh-count` and `mesh-both` on their shared parent `join-safe`. It provides a control for the longer permitted chords. The four other proposals in wave 8 start from `grip-entry`, `join-flow`, `coupled-turn` and `grip-inset`, respectively in the order they appear in the command. The first `mesh-turn` offline attempt encountered a jump in the reference projection near 3,923 m. Freeze the 12 m neighborhood of such jumps before testing mutations. All other previously generated candidates remained identical after this check.

## Compensating the tracking error over kerbs

Near the long exit of the Senna S, the measured car can run more than a metre outside the requested arc. This leaves some of the inside kerb unused. [The reach study](apex.py) tries to turn the AI earlier with a rounded inward shift at four separated turns. The original measured wheel positions and the expected surface under each proposed chord constrain the size of the move.

For each trial centre and half-width w in `WINDOWS`, take the displacement profile g(s) = (1 − ((s − centre)/w)²)³ inside the support and zero outside. For each frame on the limiting side, divide its supporting overlap minus the chosen floor and a 0.035 m discretization reserve by g(s). Take the smallest positive feasible amplitude, capped at 1.30 m, or zero when any constraint is already violated. Try 18%, 38%, 56%, 74%, 90% and 100% of this amplitude. For application, centre the smooth shift on the nearest requested knot and use the distance along the submitted path. Preserve the initial pose, elevation and direction.

First score each turn separately in the three moving-window simulations. Keep up to five distinct moves per turn, merging centres less than 15 m apart if their amplitudes differ by less than 0.10 m. Combine the moves sequentially, retaining at most 16 proposals each time. The score uses 70% of the weighted mean and 30% of the worst change. Recheck all original wheel frames under the proposed shift and correct remaining deficits as in the approach study. Rerank after the corrections. Aiming past the ordinary kerb allowance is permitted only on a continuous mapped kerb. It changes no track-limit decision about the car. The `apex-risk` recipe tests the effect of a larger displacement and the `apex-safe` recipe retains at least 0.235 m of projected support.

```powershell
python -B -u -m experiments.racing_line.apex apex-fit apex-wide apex-drive apex-risk apex-safe apex-first
python -B -u -m experiments.racing_line.apex apex-flow apex-guard
```

The [sector study](SCOUT.md) follows these probes. It uses a separate eligible parent from wave 7 and fixed attachment points to test more than one idea in the same start.

## Live results of the mesh search

The first five choices were wave 8. The sixth uses the more conservative `grip-entry-wide` parent and ran first in wave 9. The predicted change is the final snapshot score. The observed change compares a single eligible rolling clock with its own eligible search parent. Both columns use seconds and negative values mean a saving.

| Line | Parent | Predicted change | Measured change | Clock (s) | Minimum overlap (m) | Loaded grass readings |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| mesh-hard | grip-entry | −0.367 | +0.104 | 126.405 | 0.0393 | 64 |
| mesh-flow | join-flow | −0.357 | −0.134 | 126.102 | 0.1168 | 62 |
| mesh-turn | coupled-turn | −0.569 | −0.193 | 126.353 | 0.0944 | 32 |
| mesh-line | join-safe | −0.296 | −0.035 | 126.300 | 0.0659 | 36 |
| mesh-early | grip-inset | −0.468 | +0.044 | 126.501 | 0.0600 | 26 |
| mesh-sweep | grip-entry-wide | −0.373 | −0.201 | 126.235 | 0.1216 | 18 |

The model overestimated all six improvements. The fastest measured path gained 0.104 s over its parent from 1,130 to 1,820 m, but only 0.030 s on the rest of the lap. The `mesh-early` car was 0.154 s quicker from 3,050 to 4,130 m but lost 0.201 s between 30 and 1,130 m. It helps to measure the sectors independently before combining changes. Unlike a count of frames, exposure in seconds accounts for variable sampling frequency. In particular `mesh-hard` recorded about 48 readings per second and `mesh-flow` about 30. The wheel rule is applied to every recorded frame in both cases.

For the next wave use the sixth mesh variant followed by the two strongest reach forecasts, the first-sector parent, the minimum-change recipe and a deliberately larger reach. This covers several measured parents before committing more starts to a particular part of the track.

```powershell
python -B -m experiments.racing_line.explore plan mesh-sweep apex-flow apex-safe apex-first apex-fit apex-risk
python -B -u -m experiments.racing_line.explore run
```

## Optimize the actual vertices

The first coupled solver in [ADAPTIVE.md](ADAPTIVE.md) operates on a dense path before the final choice of chord lengths. [chord.py](chord.py) repeats the joint solve directly on the parent's 316 or 320 submitted positions. Use the same physical and planned energy constraints. The free variables are one lateral displacement and two kinetic energies per position. Compute the local bound on displacement by taking the smallest translational allowances of the measured parent within 48% of the adjacent chord on each side. Allow at most 1.65 m of lateral motion. Give each side 0.018 m of numerical freedom before the full wheel and terrain checks. Hold the timing gate fixed and set the neighboring tangents to the original heading as in the dense solver.

Let u be the incoming chord and v either the outgoing chord or the sum of the next two. The signed reciprocal circumradius of the three positions is

```text
k = 2 cross(u,v) / (|u| |v| |u+v|)
```

The two versions correspond to looking one or two points ahead. If both turn the same way and the longer view is gentler, interpolate toward that curvature by the recipe's mix. The forward control recipe always uses the mixture. The instantaneous vehicle stress still uses the local heading change divided by mean chord length. This separates what the discrete planner might see from the turn that the car must drive. Add a penalty for the sum of squared differences between consecutive signed turn angles to reduce the spring forces that would redistribute them.

The derivative of the numerator is twice the sum of cross(du,v) and cross(u,dv). Divide it by the length product and subtract k times the sum of the three relative length derivatives. Each length derivative is the projection of the change in the chord on its unit tangent. The angle derivative is the difference of the two signed changes of direction. These analytic derivatives enter the same damped banded search. [Tests](../tests/test_chord.py) check all free derivatives numerically for odd and even numbers of vertices, including the seam, as well as both circumradius estimates on a circle.

Try 100%, 84%, 65% and 45% of the solved motion. After correction for predicted contact and verification of the full polygon, select by the mesh score with 30% weight on the worst case. The largest predicted savings were 0.089 s at 65% on `chord-guard` and 0.082 s at 45% on `chord-long`. Intermediate optimization clocks were much faster than the separate moving-window prediction.

For example [chord_check.py](chord_check.py) compared `chord-brake` at full displacement to the fitted model. The least-cost auxiliary speed calculation gave 123.580 s. Simulating the same vertices before correction gave 126.000 s, with six small support corrections 126.008 s. Turning off lateral relaxation in the model saved 0.060 s, and doubling its split threshold made no difference. Assuming 1.15 times the measured power table, 10% loss at the lateral limit and a 0.09 s power interruption cut the prediction to 124.985 s. Faster demand response and braking produced 125.484 s. Reducing the rise and fall delays to 0.025 and 0.015 s gave 125.444 s. Each of these changes was an independent numerical experiment. They are coupled in real driving, so their effects cannot be added. None was applied to the car or the AI. The available drive and the time it takes to bring it back after a turn were more influential than small changes in spring relaxation.

```powershell
python -B -u -m experiments.racing_line.chord chord-short chord-equal chord-long chord-flex chord-angle chord-forward chord-exit chord-brake chord-power chord-guard
python -B -m experiments.racing_line.chord_check
```

## Compatibility with the frozen source fingerprints

The original v1 checker limits ordinary chords to 16 m. A transient extension added an optional argument to its function, which changed the file digest even for ordinary candidates. The original source is restored byte for byte. [kerb.inspection_copy](kerb.py) now passes the checker a temporary inspection copy for mesh proposals. It rejects a chord longer than the mesh allowance and divides a segment longer than 16 m at one of the original probe positions. For chord length d and probe count n = floor(d) + 1, the first part ends after k = floor(n/2) probes, at fraction k/n. Its length lies strictly between k − 1 and k. The original checker places exactly k probes there and n − k in the remaining part. The probe positions, order and linear height interpolation agree up to floating-point rounding. The AI receives the original proposed vertices, with no inspection points added. Both the frozen v1 plan and the prior adaptive script hashes can be rechecked offline.

## Measured effect of the additional kerb reach

The five probes finished under the original clock. This table uses metres for the narrowest overlap and seconds for elapsed time. The sign of a rolling change refers to the corresponding search parent. Both uncertain rolling times remain in the journal and are omitted from the ranking.

| Line | Rolling time | Change | Standing overlap | Rolling overlap | Rolling decision |
| --- | ---: | ---: | ---: | ---: | --- |
| apex-flow | 126.300 | +0.032 | −0.1478 | −0.0798 | Unresolved |
| apex-safe | 126.332 | −0.003 | −0.0542 | 0.0462 | Eligible |
| apex-first | 126.401 | −0.056 | −0.0003 | 0.1869 | Eligible |
| apex-fit | 126.401 | +0.100 | −0.1329 | −0.0936 | Unresolved |
| apex-risk | 126.468 | +0.167 | 0.1270 | 0.1284 | Eligible |

The two unresolved rolling intervals occurred in Curva do Sol, at 540.02–551.96 m for `apex-flow` and 538.86–551.97 m for `apex-fit`. In each case at least one tyre remained close enough to the edge that the four-wheel departure was unconfirmed. The standing laps of the first four proposals also contained uncertain intervals. The largest displacement cost 0.167 s despite staying eligible. The size of an aim change alone is a poor guide to the car's eventual steering response. None of these five proposals beat the fastest measured parent of the mesh study.
