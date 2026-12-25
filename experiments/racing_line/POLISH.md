# Small changes to a measured polygon

The [approach study](PREVIEW.md) gained more than half a second on several primary screens by changing point density. The [four-block experiment](BLEND.md) tests whether the best corner groups from those runs can work together. This experiment takes the next step on a single measured submission. Keep its knot count and decide *where* to move a knot, both across the road and along the curve. Evaluate every proposed move on two representations of what the AI might drive.

## Data used by the search

Take one eligible primary **search** start from `primary-preview` or `primary-blend`. Load the submitted polygon, the rolling samples including the wheel observations, the common painted track calibration and the existing primary engine fit. Check the original file, parent script and telemetry hashes. No other recording supplies a path, speed observation or fitted parameter. All time estimates below are offline. The live script still contains positions and the original placement orientation only.

## Why use two predictions?

One estimate prices the rounded coordinates we can send. Another includes a model of internal path relaxation. Optimizing one alone can reward an abrupt change that the other predictor smooths away, or cause a new long chord to split just before a braking point. [The direct estimate](DEVELOPMENT.md) combines three power, curvature and braking scenarios plus a curvature roughness penalty. [The relaxed estimate](PREVIEW.md#a-forecast-made-before-the-preview-screens) uses sixteen relaxation steps, possible midpoint insertion and eight further steps before computing the nominal time. They share the same underlying speed model and can both be wrong in the same place.

[`polish.score`](polish.py) gives a slight preference to the relaxed model.

```text
score = 0.55 × relaxed time + 0.45 × direct score
```

All terms are in seconds. Use a proposed move only if it reduces the score by at least 0.002 s and neither component gets worse by more than 0.014 s relative to the current accepted polygon. This is a local rule. It can miss combinations whose first step would make a lap slower.

## How a knot moves

The pressure to optimize the point spacing is strongest near a corner. An abrupt change in spacing there can also change the curvature forecast several knots away. Use a smooth profile centered at c metres of horizontal arc length, with half-width w, peak displacement d and knot station s.

```text
u = (s − c) / w
displacement = d (1 − u²)³     when |u| < 1
displacement = 0              elsewhere
```

For each pass, start at w + 20 m and advance in steps of w/2. Keep the end of the support at least 20 m clear of the closing gate. Try both signs at the current center. Among accepted moves take the smaller score and break ties in favor of the negative sign. If neither passes, retain the current line.

- A lateral move in [`direct.shift`](direct.py) uses the left normal to the normalized angle bisector of the two neighboring chords. Fix this frame at the start of the pass. Preserve height.
- A longitudinal move in `polish.slide` adds the displacement to each affected knot's station on the current periodic curve. Evaluate XY by cubic Hermite interpolation and height by linear interpolation. Recompute that curve after each accepted change. This redistributes the knots and changes the rounded chord geometry between them.

Round every changed coordinate to millimetres. Both move types preserve the gate. The six passes below progress from broad edits affecting corner entry and exit to adjustments of a few knots.

| Pass | Type | Half-width (m) | Peak displacement in either direction (m) |
| ---: | --- | ---: | ---: |
| 1 | Across | 84 | 0.48 |
| 2 | Across | 54 | 0.26 |
| 3 | Along | 64 | 2.20 |
| 4 | Across | 34 | 0.14 |
| 5 | Along | 42 | 1.15 |
| 6 | Across | 24 | 0.07 |

## Limits and forecasts

Reject any spacing that Rubinho would thin or that exceeds the geometry limit. Require forward projection, the original placement and at least 0.01 m sampled paint clearance. Translate the strongest observed wheel overlap on every measured frame using the [parent footprint](PREVIEW.md#measured-wheel-reserve). Restrict the lateral change there to 1.10 m relative to the original parent. The default overlap floor is 0.22 m. This only forecasts support. Differences in steering, tyre load, kerb contact or runoff surface can invalidate the translation.

The v6.1 option `--guarded` additionally rejects a proposal if the relaxed model inserted any point, or if any chord exceeds 99% of its estimated subdivision threshold on either the predicted or the measured approach speed. This includes the unmodified parent. For example, on `preview-exit` the default search predicted 125.873 s after relaxation with two inserted midpoints. Requiring 0.40 m reserve and enabling the guard predicted 125.933 s, with no inserted points. A small nominal time difference motivated testing both. Actual track eligibility and ranking use measured evidence alone.

## Reproduction

Run at repository root with the archived primary screens and the environment in [REPRODUCE.md](REPRODUCE.md). Each offline command logs both signs at every step including all rejections in `experiments/primary-polish/offline` and writes the reusable result in `lines`. The two `preview-exit` refinements contrast the footprint and subdivision constraints. The next two test different approach lines derived from `direct-regular` and `direct-power`.

```powershell
python -B -m experiments.racing_line.polish --parent preview-exit polish-exit
python -B -m experiments.racing_line.polish --parent preview-exit --guarded --floor 0.40 polish-protected
python -B -m experiments.racing_line.polish --parent preview-inset polish-inset
python -B -m experiments.racing_line.polish --parent preview-inset-high --guarded --floor 0.28 polish-high
```

Two additional variants use the same guarded settings on the lower-headroom seed and on a denser proposal. The [shortlist](../primary-polish/selection.json) retains the lower score of these two. Their combined costs were 126.006 s and 126.139 s, respectively.

```powershell
python -B -m experiments.racing_line.polish --parent preview-inset-low --guarded --floor 0.28 polish-low
python -B -m experiments.racing_line.polish --parent preview-dense --guarded --floor 0.28 polish-dense
python -B -m experiments.racing_line.shortlist reserve
```

Before the first block-combination start we also reserved one slot for the fastest eligible **screen** in that study with observed support at least 0.22 m. Break ties by start ID. Omit the slot if no parent qualifies or there is no distinct acceptable new script. Apply the default v6 settings. No earlier validation trajectory influences the changes.

Run the [v5 block study](BLEND.md) after the reservation. Once the planned block screens are all recorded, `fill` checks the frozen log hashes, selects that last parent, computes its local refinements, rejects a duplicate script and freezes the final v6 order. The refinement and checks run offline. Start the new live runner only after the block runner has stopped. Reuse the same `run` command to resume. The suffix below assumes that the first eligible finalist completed its comparison.

```powershell
python -B -m experiments.racing_line.shortlist fill
python -B -u -m experiments.racing_line.polish_study run
$lap = "human_runs/human_20261219_230824_832250_lap_002.json"
$work = "experiments/primary-polish"
python -B -m experiments.racing_line --work $work --lap $lap verify --audit
python -B -m experiments.racing_line.diagnose --work $work --lap $lap --series polish-1
python -B -m experiments.racing_line.braking --work $work --lap $lap --series polish-1
python -B -m experiments.racing_line.envelope --work $work --series polish-1
python -B -m experiments.racing_line.budget --work $work
python -B -m experiments.racing_line.springs --extra $work
python -B -m experiments.racing_line.excursions --manifest experiments/samples.json --primary $work
python -B -m experiments.racing_line.results --manifest experiments/samples.json --extra-primary experiments/primary-dev --extra-primary experiments/primary-preview --extra-primary experiments/primary-blend --extra-primary $work --audit
```

After these comparisons, continue with [the independent confirmation](CONFIRMATION.md).

On the original run the reserved slot went to `blend-preview`, a 126.635 s screen with 0.3024 m minimum observed support. The six passes accepted 4, 9, 13, 7, 9 and 8 changes. The final script retained 343 knots with projected support of 0.2205 m. The [frozen panel](../primary-polish/polish-plan.json) lists the five earlier proposals followed by `polish-blend`. The latter depends only on the measured screen and initial seam calibration. Its subsequent validation clocks remain independent.

[`polish_study.replay`](polish_study.py) reconstructs the winner of every move from the log. It checks the proposal schedule, cost acceptance, resulting polygon and initial and final forecasts, along with the final geometry, contact and guarded subdivision checks. The plan records the full log hash per proposal and the submitted script hash, and refuses repeated scripts. Regenerate the logs in a separate workspace to repeat the computation of all rejected alternatives independently.

The [shared runner](study.py) inherits only the three initial seam references. It drives one independent start per shortlisted geometry, ranks eligible rolling times with start ID as the tiebreaker and enters fresh alternating validation. Each complete pair starts with the seam. Finish at the first pair boundary with at least three eligible laps per side. The cap is six pairs per finalist. Advance in rank only when the earlier comparison was inconclusive. Keep all original attempts. The target still compares the unrounded candidate median with 0.90 times the fresh baseline median.

## A rejected alternative on the same knots

We also tried moving every lateral coordinate simultaneously, with the original [joint speed and geometry solver](METHOD.md) applied directly to the 322 already spaced knots of `preview-inset-high`. This avoids solving at 4 m and resampling afterward. Each center is the submitted XY point. Its lateral axis is the left normal to the tangent through that point. Height and the first and last 20 m of the loop are fixed. The previous [headroom barrier](RESPONSE.md) and the same three-scenario and relaxed scores apply.

[`sparse.solve`](sparse.py) tries five combinations of maximum offset, grip, power, bending cost and headroom with a small 0.05 m endpoint clearance. Every new polygon needed more than the permitted corrections to satisfy the paint and wheel filters. One gave a combined score of 126.073 s against the parent's 126.287 s, but its unconstrained geometry went 0.349 m beyond the sampled paint and projected a 0.701 m support deficit. The requested line and the projected contact need independent checks.

A second version charges the support limit at each measured station to both ends of its enclosing submitted chord. It reserves 0.25 m overlap on the observed side. At intervals shorter than a metre along each chord, it also limits both ends by the remaining paint margin minus 0.03 m. A minimum opening of 0.002 m keeps the barrier well defined on an active edge. Check the actual rounded result again. We repeated the initial five settings and added seven, varying the assumed power by up to 30% above nominal. The best constrained score was 126.315 s, worse than its starting geometry. None of these trials entered the simulator.

```powershell
python -B -m experiments.racing_line.sparse --parent preview-inset-high
```

The [17-trial log](../primary-polish/sparse-preview-inset-high.json) preserves the input IDs, parameters in the order above, score components, polygon hashes and exclusions. These are exploratory predictions. The geometry comparisons still use only independent BeamNG starts.

## Differentiating the planner forecast

A separate v7 pilot in [joint.py](joint.py) tested moving all free lateral positions in one step using the estimated time of the controller. It starts at the same measured `preview-inset-high` screen. The first and last 20 m stay fixed.

For each free knot i, evaluate the nominal model after shifting that point along its initial normal by ±δ. Divide the difference of the two predicted times by 2δ to get a sensitivity gᵢ in s/m. Repeat each pass on a copy of the current polygon after 16 spring iterations. In this second calculation the perturbation comes **after** relaxation. This is a direction heuristic because the derivatives of the relaxation steps are omitted.

The direction u solves (I + w⁴ DᵀD) u = −g, where D is the second derivative on the nonuniform initial grid. For the incoming and outgoing lengths a and b its value is

```text
(Du)ᵢ = 2 ((uᵢ₊₁ − uᵢ)/b − (uᵢ − uᵢ₋₁)/a) / (a + b).
```

This suppresses oscillating offsets. Set fixed variables to zero and solve in the folded band order from the original pace solver. Freeze points where the direction would push against a bound within 1 mm and repeat up to five solves. Normalize the largest displacement to the scheduled step. Apply fractions 1, ½, ¼, ⅛ and ¹⁄₁₆. Clip cumulative shifts to 86% of the constrained solver's clearance above, with an absolute 0.60 m cap. Recheck the rounded proposals, subdivision, outline and the full measured footprint. Require 0.22 m projected support, 0.0007 s combined improvement and no regression above 0.007 s in either model.

```powershell
python -B -m experiments.racing_line.joint
```

The [pilot log](../primary-joint/pilot.json) records the filter lengths from 23 to 5 m, finite differences from 60 to 6 mm, step sizes from 0.30 to 0.04 m and all 80 line-search trials. Ten moves with a maximum cumulative shift of 0.198 m changed the score from 126.287 to 126.233 s. The direct nominal forecast gained 0.157 s but the relaxed one gained only 0.035 s. Even the combined improvement fell well short of the paired local search on the same parent (126.039 s). We retained this diagnostic offline.

## Measured effects of moving the submitted points

All six screens completed both timed laps without damage. Each rolling lap qualified. The two savings columns compare a proposal with its own single measured parent screen. The predicted saving subtracts the final 55/45 score from that parent's initial score. The observed saving uses their two official rolling clocks. These figures describe search behavior only.

| Screen | Parent | Predicted saving (s) | Measured saving (s) | Clock (s) | Estimated support (m) | Measured support (m) | Minimum whole tyres |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| polish-exit | preview-exit | +0.734 | −0.066 | 126.801 | 0.2224 | 0.1260 | 0 |
| polish-protected | preview-exit | +0.663 | +0.201 | 126.534 | 0.4026 | 0.2913 | 2 |
| polish-inset | preview-inset | +0.285 | −0.068 | 126.768 | 0.2227 | 0.1975 | 0 |
| polish-high | preview-inset-high | +0.248 | −0.066 | 126.634 | 0.2850 | 0.2217 | 0 |
| polish-low | preview-inset-low | +0.278 | +0.027 | 126.707 | 0.2801 | 0.2677 | 2 |
| polish-blend | blend-preview | +0.283 | +0.067 | 126.568 | 0.2205 | 0.1461 | 0 |

All six predictions overstated the gain. The mean overstatement was 0.399 s. The score underestimated the measured clock by 0.618 s on average. The translation approximation overestimated the minimum wheel support by 0.064 m on average. A hard-surface tyre can overlap a painted edge while no tyre is wholly inside under [the stricter diagnostic](DRIVING.md). Four screens reached that condition. They all retained support under the common rule. The two candidates with the highest measured support kept at least two whole tyres inside throughout their screens.

Two screens on the same parent illustrate the problem. A 0.734 s predicted improvement for `polish-exit` concealed a 0.108 s loss in the first left. The first 90% throttle sample following the minimum moved from 305 to 323 m. The downhill sweep also acquired 0.334 s of braking. At 2,188 m, support fell from about 0.878 m on the nearest parent frame to 0.126 m. The controller's approach into the corner differed enough to make simple translation unreliable.

The guarded `polish-protected` gained 0.159 s of its 0.201 s advantage in the downhill left alone. Its minimum there rose from 86.9 to 91.1 km/h in fifth and its brake exposure fell from 3.599 to 2.899 s. The two variants differ in both motion and spacing, so this single comparison cannot isolate the effect of internal subdivisions. The fastest measured screen entered the fresh validation first.

The [retrospective spring calculation](../primary-polish/spring-errors.json) reduced mean absolute error from 0.839 to 0.776 s for the nominal forecast. Relaxation alone left a larger error than the combined score. The [screening report](../primary-screens.md) compares all measured primary proposals with the same section boundaries and exposure checks.

## Selection validation

The first ranked script, `polish-protected`, has 316 submitted points. Its [six independent validation starts](../primary-polish/validation/polish-1.json) all completed without an exit or damage. The three seam clocks were 137.503, 137.540 and 137.580 s. The three candidate clocks were 126.605, 126.534 and 126.499 s. Their medians were **137.540 and 126.534 s**, saving **11.006 s (8.002%)**. The target was 123.786000 s.

The [13 section medians](../primary-polish/sectors-polish-1.md) all improved. The largest saving, 1.523 s, came through the double right. The candidate kept a 106.5 km/h median minimum there, compared with 91.6 km/h on the reference. Brake use in that group increased from 1.94 to 2.23 s. Across the whole lap, the median time at or above 10% brake fell from 22.87 to 20.50 s. Near-full throttle stayed close at 73.87 and 73.77 s. Neutral time fell from 2.35 to 1.60 s. Peak speed remained about 180 km/h.

The [tyre check](../primary-polish/tyres.csv) found at least two whole loaded tyres inside on every candidate frame. The smallest support was 0.2953 m near 3,089 m. The car also put loaded tyres on grass for 1.200 to 1.401 s per rolling lap, on the outside of the approach to T4 and on the climb after T12. The [measured guide](../primary-polish/drive.html) shows those frames.

This was the lowest eligible candidate median in the six selection studies, 0.034 s below the v5 median. Their [sampling intervals](../timing-resolution.csv) overlap. We retained the exact script under the [predeclared rule](CONFIRMATION.md) for a new comparison with no further selection.
