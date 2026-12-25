# Testing local gains on a complete lap

The primary [controller study](RESPONSE.md) and [point-spacing studies](DEVELOPMENT.md) showed that a slower overall geometry can be faster over a whole series of turns. The [approach study](PREVIEW.md) provides another group of alternatives. This step tests whether the useful sections can be joined without losing the advantage in the next braking zone.

Every parent is an earlier eligible **screen on the primary recording**, identified by source, submitted script and telemetry hashes. No other driver's data enters this step. Only requested XYZ geometry passes between lines. Actual car positions, sector times and controls serve as observations. The new car follows a single complete script from launch through the rolling lap.

## Where the time came from

The pilot uses four cuts, expressed in the common reference distance of the dashboard. They are on the back straight, the exit of the double right, the exit of the downhill sweep and the finish straight. This keeps most hard braking, turn-in, apex and acceleration events together. The last block spans the original timing gate.

| Block in metres | Main turns | Fast parent | Time (s) | Alternative | Time (s) |
| --- | --- | --- | ---: | --- | ---: |
| 960–2,140 | T4–7 | direct-power | 31.431 | exit-pace | 31.731 |
| 2,140–3,020 | T8–11 | exit-pace | 34.234 | direct-power | 34.495 |
| 3,020–4,140 | T12 through the climb | direct-power | 30.406 | reference-shape | 30.407 |
| 4,140 through the gate to 960 | S and back straight | exit-pace | 30.750 | direct-power | 31.002 |

The [pilot record](../primary-blend/pilot.json) preserves these primary screen inputs and all 12 offline trials. The four quickest times sum to about 126.82 s. The entry speeds, steering response and gear may disagree where one parent gives way to another. Only the simulator can measure the time on the new loop.

## Block selection

[`blend.Parent`](blend.py) measures each crossing by linear interpolation of the observed simulation clock between the two adjacent telemetry frames. The wrap uses the collector's rolling time. The four durations must sum to that clock. The same partition on the nominal model's predicted chord durations gives four forecasts. At each entry record the nearest measured speed. For each block take the smallest measured supporting tyre overlap, including the conservative pit rule.

Two fixed proposals preserve the pilot comparison. Both use the faster parents in the first, second and final blocks. The third block uses either `reference-shape` or `direct-power`. The two times are nearly identical but the measured support in that block differs by more than 0.35 m.

[`blend_study.recipes`](blend_study.py) then considers all ordered four-block choices with at least two different parents from v2, v3 and v4. For each block with time t and nominal forecast f, score

```text
(1 − w) t + w f + 0.04 (v_entry − v_previous)².
```

Here the speeds in m/s come from both parents at the same entry station. This discourages selecting a fast section that requires approach speed the previous geometry may not supply. The coefficient is a preference in seconds per squared m/s. Sum the four scores, including the last-to-first transition. The following settings produce up to four additional proposals.

| Family | Parent overlap required in each block (m) | Forecast weight w | Earlier screens |
| --- | ---: | ---: | --- |
| observed | 0.15 | 0 | All three studies |
| guarded | 0.40 | 0 | All three studies |
| model | 0.20 | 0.30 | All three studies |
| preview | 0.15 | 0 | Only v4 and v4.1 |

For each family keep the lowest scoring new assignment within 0.08 s of that family's minimum. Resolve ties by the ordered list of names. The logs keep the number of patterns, the shortlist, discarded repeats and the reason when no distinct choice remains. The support requirement here filters parent blocks. A separate calculation checks the assembled proposal.

## Building the transition

[`blend.transition`](blend.py) retains both original polygons outside the local connectors. At a cut between two distinct parents, find the last incoming knot before the cut minus the half-width and the first outgoing knot after the cut plus the half-width. Map each endpoint's circuit station onto the other parent's cumulative XY distance by linear interpolation. This gives one interval on each parent. A fraction u between zero and one samples each interval by its own chord length. Each sample uses the existing periodic cubic Hermite interpolation for horizontal position and linear height interpolation.

Blend the two 3D positions using the weight below for the outgoing point. Its first and second derivatives vanish at both ends. This avoids adding a discontinuity in heading to the underlying curves, although rounding and chord spacing can still change their effective curvature.

```text
weight = 10 u³ − 15 u⁴ + 6 u⁵
```

Take the harmonic mean of the adjoining chord lengths. Multiply by 1.0 or 0.78 and clip the desired interval to 3.35–15.5 m. Round the longer parent's interval length divided by this step to the nearest integer, using at least two intervals and enough to span it at 15.5 m or less. Round new knots to the nearest millimetre. Keep all other coordinates and the original source placement. The three sets of half-widths in metres are (76, 49, 49, 76), (110, 67, 69, 92) and (65, 36, 36, 58). No transition may overlap the protected 25 m near the gate.

The usual geometry test checks direction, spacing, the complete closing chord and at least 0.01 m sampled paint clearance. Each parent supplies its rolling footprint within its own blocks. For the entire connector and 20 m beyond each end, use both parents independently. [Translate each observed frame](PREVIEW.md#measured-wheel-reserve) to the new polygon, requiring a minimum predicted overlap of 0.15 m. This prediction can miss a change in the controller's tracking error, so every real start still needs the full wheel audit.

## From forecast to measurement

For each block choice there are six connector schedules. Add the sum of the four observed block times to the nominal model's full-loop time on the new script, then subtract the sum of the four model forecasts on the parent blocks. This retains measured errors on the original blocks and uses the model for the combined effect of changing the transitions and speed continuity. Select the lowest adjusted prediction with all checks passed. Preserve all trials, including any rejection, in `offline/`. Before launch, rederive the plan, geometry and code hashes. Use each distinct survivor for one independent screen. Fastest eligible rolling time determines the first finalist, with start ID as a tiebreaker.

The first three primary seam references keep their original IDs. Fresh validation alternates seam then candidate, ending after a complete pair when both sides have at least three eligible rolling starts. A series with fewer after six pairs is inconclusive. The next eligible screen may then enter its own alternating series. The 10% comparison uses only these fresh measurements.

## Reproduction

Use the repository root and the same environment and data as in [REPRODUCE.md](REPRODUCE.md). `pilot` needs the eligible v2 and v3 screens. `plan` also needs all [preview screens](PREVIEW.md). Only `run` accesses BeamNG. The same command resumes an interrupted search or comparison.

For the full sequence through v6, first compute the six [local proposals on preview parents](POLISH.md#reproduction) and run `python -B -m experiments.racing_line.shortlist reserve` before the first live block start. The last slot depends on the block screens and is filled afterward.

```powershell
python -B -m experiments.racing_line.blend_study pilot
python -B -m experiments.racing_line.blend_study plan
python -B -u -m experiments.racing_line.blend_study run
$lap = "human_runs/human_20261219_230824_832250_lap_002.json"
$work = "experiments/primary-blend"
python -B -m experiments.racing_line --work $work --lap $lap verify --audit
python -B -m experiments.racing_line.diagnose --work $work --lap $lap --series blend-1
python -B -m experiments.racing_line.braking --work $work --lap $lap --series blend-1
python -B -m experiments.racing_line.envelope --work $work --series blend-1
python -B -m experiments.racing_line.budget --work $work
python -B -m experiments.racing_line.springs --extra $work
python -B -m experiments.racing_line.excursions --manifest experiments/samples.json --primary $work
python -B -m experiments.racing_line.results --manifest experiments/samples.json --extra-primary experiments/primary-dev --extra-primary experiments/primary-preview --extra-primary $work --audit
```

Use the recorded validation suffix if it differs from `blend-1`. Rebuilding a frozen study requires its original telemetry. A fresh simulator run generates different IDs and may produce different parents or choose a different assignment. Use an independent campaign root for fresh experiments and preserve the original evidence.

The [next primary experiment](POLISH.md) tests small lateral and longitudinal changes to one measured geometry at a time.

## Other timing hypotheses

We also explored two changes to the polygon inside braking and acceleration zones. Reproduce the offline records with `python -B -m experiments.racing_line.spacing_checks`. Neither diagnostic uses a validation trajectory.

- **Knot phase** keeps the count fixed. Within each of seven zones, shift the knots of `exit-pace` along its periodic Hermite curve by fractions −0.8 through +0.8 of the neighboring chord, in increments of 0.2. Taper the displacement over 65 m at each end with the same quintic function. Pick the best [relaxed forecast](PREVIEW.md#a-forecast-made-before-the-preview-screens) per zone and check the whole combination. In 63 trials, the selected offsets changed the relaxed prediction from 126.905 s to 126.852 s while the three-scenario score worsened by about 0.002 s. That small and inconsistent signal did not justify a separate live screen. The full log is `phase-diagnostic.json`.
- **Constant distance through turns** preserves the parent knots on the straights. Inside six zones defined by `DENSITY_ZONES`, pick the parent knots nearest the endpoints. Divide the arc between them into equal distances with a count chosen by rounding its length divided by the requested spacing. Try 11 spacings from 3.8 to 14.9 m on both `exit-pace` and `direct-power`. The [footprint and outline correction](PREVIEW.md) requires 0.24 m projected support and 0.055 m nominal clearance. The relaxed forecasts on `exit-pace` favor 7 m while the direct forecasts favor longer chords. The longest spacing on `direct-power` required excessive correction at 2,703 m and was rejected. See `density-exit-pace.json` and `density-direct-power.json`. These forecasts are sensitive to when the planner splits its input chords.

## Block outcomes

All six full scripts qualified on their measured rolling lap. Every start finished both timed laps without damage. The time column is the simulation clock, and the support column is the smallest measured overlap on the rolling lap.

| Screen | Nodes | Adjusted forecast (s) | Time (s) | Support (m) |
| --- | ---: | ---: | ---: | ---: |
| blend-pilot | 395 | 126.839 | 126.765 | 0.5384 |
| blend-power | 397 | 126.868 | 126.902 | 0.2115 |
| blend-observed | 342 | 126.500 | 126.736 | 0.3011 |
| blend-guarded | 312 | 126.581 | 126.702 | 0.5349 |
| blend-model | 320 | 126.525 | 126.667 | 0.3055 |
| blend-preview | 343 | 126.540 | 126.635 | 0.3024 |

The mean absolute error of the adjusted forecast on these six clocks was 0.117 s. In a separate [retrospective check](../primary-blend/spring-errors.json), the plain headroom model's error was 0.550 s and the relaxed forecast's error was 0.307 s. These combinations have partly identical sections. Their prediction errors need not be independent.

The adjusted forecast preferred `blend-observed` by 0.040 s over `blend-preview`. In the simulator it took 0.101 s longer. Its 960–2,140 m block lost 0.158 s compared with the parent block of `direct-power`. The two scripts shared all 58 XYZ points between 1,160 and 2,040 m, and both reached the first cut at speeds within 0.02 m/s of each other and stayed in fifth at the T4 minimum. The measured minima near that turn differed by 0.58 m/s. Even identical submitted points inside a block cannot guarantee an identical approach, steering history or time. The measured data do not isolate one cause.

The fastest new script kept the first, second and fourth blocks of `preview-inset-high` and took the third from `preview-dense`. Its screen was 0.067 s slower than the earlier full `preview-inset-high` screen. It also passed the 0.22 m threshold for [the reserved local search](POLISH.md).

## Alternating validation

The [six new rolling clocks](../primary-blend/validation/blend-1.json) were all eligible. The seam starts took 137.372, 137.540 and 137.503 s. The corresponding `blend-preview` starts took 126.635, 126.567 and 126.568 s. Medians of **137.503 and 126.568 s** yield a saving of **10.935 s (7.953%)**. The target was 123.752700 s. The candidate median improved by only 0.033 s over the v4 candidate median. Their observed timing ranges overlap, so the ranking alone gives little evidence of a repeatable advantage over v4.

The two scripts with 1,269 and 343 points both reached about 180 km/h. The [section medians](../primary-blend/sectors-blend-1.md) improved in all 13 groups. Median brake exposure fell from 22.50 to 20.40 s, near-full throttle rose from 73.63 to 76.07 s and time with a neutral gear reading fell from 2.37 to 1.60 s. At the first left the candidate's median minimum speed actually fell by 3.1 km/h. The following right switchback gained 1.208 s and its minimum rose from 60.0 to 83.2 km/h. Maximum speed in isolation would miss this change in the approach and exit.

Across the three candidate laps, the smallest measured support was 0.3043 m. The [supplementary tyre check](../primary-blend/tyres.csv) found at least two whole hard-surface tyres inside on every measured frame. Loaded soft-ground contact lasted 0.862 to 1.001 s per lap. All six starts finished with no exit or damage. The [driving guide](../primary-blend/drive.html) uses the last candidate start, which was also its median clock.
