# Adaptive primary search at the revised goal

The first independent confirmation left 2.8871 seconds to find at the revised 10% goal. Its geometry and result remain in [the confirmation report](CONFIRMATION.md). Further work starts from the **search** telemetry of `polish-protected`, identified by the original primary recording, script and rolling-telemetry hashes. The six confirmation starts are outside the training set.

## What stays fixed

The [policy](../experiments/primary-explore/policy.json) and numbered [waves](../experiments/primary-explore/waves/) give the timeline. Each wave records the ordered file and XYZ script hashes before the first start of that wave, earlier starts by ID and the digests of previous waves. A resumed wave refuses changes to this history. A proposal receives at most one screening start. We can use a finished lap with an exit for diagnosis. Only eligible rolling times enter the ranking.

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
python -B -m racing_line.intervals interval-pair interval-long interval-short interval-ramp interval-fall interval-wide interval-close interval-sparse
python -B -m racing_line.explore plan interval-pair interval-long
python -B -m racing_line.explore check
python -B -u -m racing_line.explore run
python -B -m racing_line.widen shoulder-opening shoulder-inset shoulder-late shoulder-early shoulder-radius
python -B -m racing_line.explore plan shoulder-opening
python -B -u -m racing_line.explore run
```
