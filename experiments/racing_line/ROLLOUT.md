# Estimating the AI response to small changes in geometry

The driver chooses its own speed. The role of the model is to choose **which geometry to test**. All its speeds, times, gear estimates and auxiliary numbers stay outside BeamNG. An independent experiment still needs the two real clocks per start and the wheel audit.

## Inputs and outputs

[`rollout.py`](rollout.py) takes one primary screen at a time. Input coordinates are the actual rounded vertices submitted to the AI. A fourth column in the **offline model only** is the prospective chord length at which the planner may split the path. It comes from the approach distance calculation in [PREVIEW.md](PREVIEW.md) with the static headroom speed estimate. The power table is derived from the initial eligible seam lap closest to the reference median. At integer speeds from 0 to 60 m/s we evaluate [the in-gear interpolation](RESPONSE.md) for each gear, preserving its constant end extrapolation. This is a small table, particularly sparse in second gear.

The model returns a clock in seconds and a count of internal vertices. Trace mode also returns cumulative time, forward speed, planned speed and signed curvature at each original vertex. Error mode compares predicted speeds against measured rolling speeds at the closest common reference stations. It reads these observations only after simulation. They never enter speed planning.

## Resolving turns

[`forecast.rs`](forecast.rs) is a stand-alone approximation. It has no connection to the running game. It uses the geometry response of the local AI build described in [the approach study](PREVIEW.md) as a design guide. It does not duplicate the AI's moving horizon, transient solver state or tyre forces.

1. For a chord unit tangent tᵢ compute the direction change dᵢ = tᵢ − tᵢ₋₁. The stress vector qᵢ = dᵢ |dᵢ| emphasizes large changes. Project 2qᵢ − qᵢ₋₁ − qᵢ₊₁ on the initial local normal. Skip a move when its sign reverses on successive iterations. Clamp the step to ±0.10 m and the total displacement to a calibrated radius. `bend` applies these iterations to the whole circuit.
2. Split chords whose 3D length exceeds the estimated threshold times a fitted multiplier. Insert one midpoint, then apply a second relaxation with a smaller displacement cap. This approximation cannot predict the exact frame at which subdivision occurs.
3. For three XY points A, B and C, signed inverse radius is twice the cross product of B − A and C − B divided by |B − A||C − B||C − A|. Compare the next-vertex result with one using the second vertex ahead. When the second is smaller in magnitude, interpolate toward that value by the preview parameter. Smooth with adjacent weights σ² / (σ² + L²), where L is the adjacent chord length. Normalize by one plus both weights. This estimates the curvature used to set speed at each vertex.
4. With A equal to the fixed 0.9 planning coefficient times 9.81 m/s², the initial squared speed limit is the lesser of 70² and A / |κ|. Start at the tightest turn and propagate allowable speeds backward. The remaining longitudinal acceleration for squared speed w is the square root of max(0, A² − (wκ)²). Add twice chord length times this allowance to the downstream squared speed. Re-evaluate the allowance at the upstream end. If smaller, use that revised speed to evaluate the upstream allowance once more and retain the smaller admissible estimate. Respect each vertex's original limit. This makes the braking decision ahead of the bend, including across closure.

## Simulating forward motion

`forecast` integrates in substeps of at most 1.65 m. The leading eight chords before the timing gate let the speed filter settle. The car starts near its measured fifth-gear limit on the straight. The model interpolates the backward plan a small distance ahead and filters the result by Δt / (τ + Δt). Rising and falling references have separate time constants.

For current speed v, filtered request r and fractional speed error λ, the positive acceleration request is A(1 − v/r) / λ. An increasing request has an additional 0.09 s lag. The maximum available drive comes from the gear table scaled by the power multiplier. Reduce it with the square of normalized lateral demand, deduct the time lost in an upshift or downshift and subtract 9.81 times the elevation change divided by step length. Use the smaller of requested and available acceleration. Above the requested speed, deceleration is proportional to the speed excess, limited by a braking cap reduced at high lateral demand. The small grade correction during braking is an approximation. The original manual driver's RPM thresholds are approximated by speed thresholds in each gear.

Advance squared speed by twice the step length times acceleration. The step duration is twice its length divided by the sum of endpoint speeds. The model limits speed to 50 m/s and sums durations only after the lead-in. It predicts elapsed time along the estimated planner path. It has no explicit steering states, detailed surface friction, brake temperature, elevation-dependent wheel travel or knowledge of future shifts. Physical feasibility and eligibility are evaluated in the real car.

## Calibration and checks

Only the 32 primary search laps in v1–v6 enter the fit. There are no validation starts or recordings from another driver in it. The score is mean absolute lap error in seconds plus 0.45 times mean absolute speed error in m/s. Average speed errors within each start first, giving every start the same weight. `rollout.fit` makes three ordered coordinate sweeps over `VALUES`. Keep the current value on exact ties. The planning coefficient and measured settings remain fixed. The fitted radius and iteration counts are effective parameters of the surrogate.

| Parameter | Selected |
| --- | ---: |
| Initial and additional iterations | 120 and 3 |
| Radius and split multiplier | 0.43 m and 0.96 |
| Smoothing distance and preview fraction | 1.6 m and 1 |
| Power multiplier and fractional headroom | 0.98 and 0.31 |
| Rising and falling lags | 0.25 s and 0.04 s |
| Braking cap and lateral drive loss | 0.92 g and 0.12 |
| Upshift interruption and preview distance | 0.14 s and 1.0 m |

| Primary screens | Static clock MAE (s) | Relaxed clock MAE (s) | Fitted clock MAE (s) | Fitted speed MAE (m/s) |
| --- | ---: | ---: | ---: | ---: |
| 32 fitting screens | 0.714 | 0.490 | 0.171 | 0.340 |
| 6 separate interval and kerb screens | 1.529 | 0.851 | 0.381 | 0.399 |

MAE means mean absolute error. Four of the six new clocks were already available when the model was fitted. They informed the decision to investigate smoothing but did not enter the fit. The [six forecasts](../primary-explore/rollout-predictions.json) were recorded before the final two screens finished. Treat this as a check on separate data with limited prospective evidence. The fitted model predicted 126.028 s for `shoulder-early` and 126.495 s for `shoulder-inset`. Their measured order reversed, at 126.656 s and 126.373 s. This illustrates why small predicted differences alone cannot select a winner.

## Reproduction

Building the optional native model used Rust 1.100.1, commit 20ddd01716a87c0fcf06ae4752d85a4abc15bcdf, Windows x86-64 MSVC target and a working linker. Check with `rustc -Vv`. The standard Rust installation with the matching MSVC build tools is sufficient. No crates, model downloads, GPU runtime or Python packages are needed. Python compiles this model into a temporary directory with `rustc --edition=2021 -O`. Reusing a selected geometry or auditing an existing comparison needs only the Python tools.

```powershell
python -B -m experiments.racing_line.rollout test
python -B -m experiments.racing_line.rollout fit
python -B -m experiments.racing_line.rollout check
```

The three prospective estimates in order were 126.263, 126.180 and 126.845 s. The measured clocks were 126.500, 126.468 and 127.335 s, in the same ranking. Mean absolute error was 0.338 s. The model was optimistic in each case.

## Constant-radius sensitivity

An isolated curve is a useful diagnostic when selecting between repeated interval changes and deliberate changes at entries or exits. [circles.py](circles.py) generates idealized planar turns with radii of 28, 48, 100 and 147 m. These are mathematical test cases with no other driving data. No circle is used as a path in the game. With seed 741, draw 260 patterns each for periods of two through six chords. Vary interval and radial displacement within the ranges in `draws`. Fit a whole number of periods around each circle. Integrate two consecutive revolutions to allow the car to decelerate from the lead-in. For length L of a single polygon, divide L by the second simulated revolution time. Compare this speed to sqrt(0.90 × 9.81 × L/(2π)), the constant-radius steady speed of a circle with circumference L.

Of 1,300 patterns at each radius, the best average speed ratios over the three [mesh study scenarios](MESH.md) were 0.9964, 0.9983, 0.9939 and 0.9939. No evidence emerged of a systematic steady-state speed advantage from this family. This diagnostic omits bank, grade, steering, the entry transient and competing demands at switches between turns. It is not a bound for the real circuit.

```powershell
python -B -m experiments.racing_line.circles
```

All 5,200 tests are retained in `experiments/primary-explore/offline/circle-screen.json`.

The fit uses the first six selection studies. The check additionally needs the six named search starts in [ADAPTIVE.md](ADAPTIVE.md). Detailed local results are in `experiments/primary-explore/rollout-fit.json` and `rollout-check.json`. Reproducing model hashes requires LF file endings. Live repetitions can change observations and hence the selected model.

## A second model with a rolling horizon

The fixed solver relaxes all corners at once. This can put too much weight on a possible future subdivision or smooth a point before it is in range. [horizon.rs](horizon.rs) instead plans in a window that travels around the circuit, using the same table, speed controller approximation, in-gear model and input geometry. [horizon.py](horizon.py) compiles the new predictor in a temporary Rust module with the reused vector operations and input and output code of `forecast.rs`. Both files remain unchanged during compilation. The toolchain is the one above.

Each numerical tick has duration Δt in seconds. The driver starts 125 m before the timing gate on this track. Use speed v and A = 0.9 × 9.81 to extend the window to the smaller of 3v + πv²/(4A) and v²/(0.4 × 9.81), clipped to 30–300 m. Retain at least four knots before advancing. The front station is the estimated car station plus a fitted small displacement. Starting at the nearest chord in the active window, insert at most one midpoint per tick when the chord exceeds the scaled [distance test](PREVIEW.md). Also permit splitting within 20 m when the chord exceeds 4 m and half its length times estimated curvature magnitude exceeds 0.29661. Midpoint position, grade and filtered curvature are interpolated. No extra point is inserted into the real input script.

Relax the current window interior once per tick with the angular force described above. Keep the end points fixed for that step. Scale the allowed displacement slightly with turning angle. One optional estimate shifts the near portion of the plan toward the nominal front position. The fitted gain of zero disabled this correction. For distance L ahead, update each interior signed curvature estimate toward the smaller-magnitude curvature with interpolation fraction u/(1+u), where u = Δt min(100, 5 + 0.005L²). Discard passed vertices and keep the first vertex's filtered curvature until it too is passed.

Recompute a backward speed plan on this window alone, reducing local acceleration by the cosine of the grade angle. Interpolate the first two requested speeds at the front station. Advance the longitudinal model in equal time increments, with a trapezoidal distance update. Interpolate the gate time when crossing it and when closing the loop. Trace mode retains simulated cumulative time, actual-speed approximation, filtered speed request and local curvature at each original vertex. This approximation moves along the submitted chord distances. It does not simulate the lateral vehicle dynamics or the resulting change in distance driven.

The [same 32 primary search runs](ADAPTIVE.md) determined parameters in two sweeps. The selected effective rate was 24 Hz, width 0.25 m, subdivision factor 1.025 and front displacement 1.9 m. The fitted longitudinal parameters remained unchanged. The actual recorder rate and AI controls were left alone. Mean absolute error in speed was 0.312 m/s on these screens, with a 0.179 s clock error. Across the next ten screens from waves 1–4 the errors were 0.347 m/s and 0.400 s. The mean signed clock error was −0.329 s in that group. All ten outcomes were available before this assessment. The three wave 6 numbers were saved in advance. Results for that wave provide a stronger check against after-the-fact explanations.

```powershell
python -B -m experiments.racing_line.horizon test
python -B -m experiments.racing_line.horizon fit
python -B -m experiments.racing_line.horizon check --wave 4
python -B -m experiments.racing_line.horizon check --wave 6
```

## Calibrating available acceleration with more primary screens

The original reference had one speed bin with usable full-throttle second-gear measurements. At Bico de Pato, the measured car frequently exits in second at 80% to 93% pedal. Excluding these readings left the drive model nearly blind to that turn. [drive_fit.py](drive_fit.py) uses the 32 primary search starts of the first six studies. All validation clocks are held out.

Collect windows lasting at least 0.225 s, at least 0.105 s apart. Require one engaged gear with clutch release below 0.035, brake below 0.02 and speed at most 49.25 m/s over the window and the previous 0.23 s. Interpolate five equally spaced pedal readings with each assumed delay from 0 to 0.22 s. Demand at least 60% mean throttle for all those delays. The resulting 16,322 overlapping windows include 447 in second gear, 3,006 in third, 5,585 in fourth and 7,284 in fifth. They are repeated, correlated measurements on the same circuit.

For start speed v, end speed w, duration h and elevation change z, take mean speed m = (v + w)/2 and grade-corrected acceleration a = (w − v)/h + 9.81 z/(mh). Fit one table F per gear with linear interpolation every 2 m/s over the ranges in `REGIONS`. Estimate

```text
a ≈ F(m) + b (pedal − 1) − c mean((gLat / 0.90)²)
```

The two additional coefficients reduce bias from partial power and lateral load. Prevent a negative lateral loss coefficient by refitting with c fixed to zero if necessary. This was necessary in second gear. Use five weighted least-squares passes. After the first pass, downweight errors above 0.28 m/s² in inverse proportion to their size. Add four prior observations per speed knot from the original calibration, 12 per coefficient and a smoothness cost of 12 times the sum of squared second differences of the table. Choose the pedal delay minimizing the equally weighted mean absolute error across gears. This selected 0.070 s. The fitted full-throttle second-gear value at 17 m/s was 4.55 m/s².

Only the full-throttle table enters the moving-window simulation. The fitted delay aligns observations to the pedal and does not add a second lag to the planned speed response. With the new table we refit the power, lateral loss, rise, fall, response, braking, shift and lookahead parameters using the same combined loss and up to three sweeps. The power multiplier moved from 0.980 to 0.955, the modeled fractional lateral loss from 0.12 to 0.16 and the equivalent shift interruption from 0.14 to 0.16 s. The remaining selected settings stayed unchanged.

The average absolute time error fell from 0.179 to 0.170 s in training. In the 25 later screens of waves 1–8, excluded from fitting, it fell from 0.498 to 0.458 s and the average absolute speed error fell from 0.344 to 0.293 m/s. The fitted clocks remained optimistic by 0.425 s on average. These results were already known before specifying this fit. We therefore also saved [advance predictions](../primary-explore/offline/drive-forecasts.json) for the ten [sector alternatives](SCOUT.md) before any of them ran. The predictions refer to the exact generated files. No power or pedal information is submitted to the AI.

```powershell
python -B -u -m experiments.racing_line.drive_fit fit
python -B -u -m experiments.racing_line.drive_fit check --wave 8
python -B -u -m experiments.racing_line.drive_fit predict
```

## Detecting fictitious gains under braking

The first [multi-sector proposal](SCOUT.md), `scout-01`, made the weakness of the power fit clear. At the end of the approach to the Senna S, the simulation put the car about 2 m/s above the controller's planned speed, while the car in the game was already within 0.1 m/s of that plan. The same issue appeared at Bico de Pato. For a normalized lateral demand L the forward model limits braking to b × 9.81 × (1 − 0.50 L²) m/s². When b is too low, a script can earn a simulated gain by approaching a slow turn with too little speed reduction. Treat this as a model defect. No brake, throttle or speed commands are sent to the car.

[brake_fit.py](brake_fit.py) keeps the measured power table and recalibrates the moving-window dynamics. Use only the 32 original primary search laps and 25 eligible screens from the first eight adaptive waves. Exclude all validations, reference clocks and the later screens. This change was motivated by observations in wave 10, so waves 9 and 10 serve as a retrospective check. The four stride proposals were generated with the earlier model. [Both sets of estimates](../primary-explore/offline/brake-forecasts.json) were frozen before their starts.

Project the measured path and each script onto the same track coordinate. Interpolate each clock at the eight fixed gates in [SCOUT.md](SCOUT.md) and check that the durations, including the wrap across the start line, sum to the lap time. Interpolate the measured speed and brake at each script vertex. For each configuration compute the following averages, giving one vote to each lap.

* T is the mean absolute lap error in seconds.
* A is the sum of the eight mean absolute sector errors. C is the same sum after subtracting the median signed error of each sector. This prevents a consistent location bias from obscuring discrimination between shapes at that location.
* V is the mean absolute speed error in m/s. D restricts the calculation to points where measured brake input is at least 0.12. Average the errors within each lap first.

Minimize 0.36 T + 0.40 C + 0.15 A + 0.4 V + 0.6 D. These are engineering weights, with implicit seconds per m/s for the last two terms. Initialize b at 1.10. Try each value of each parameter grid in the order stored in `SETTINGS`, keeping the previous value on ties. End on an unchanged sweep or after three sweeps. [The calibration file](../primary-explore/offline/brake-fit.json) retains all tested scores, the input identities, the prior settings by hash and the per-lap errors. In addition to b = 1.025, the main changes are a power multiplier of 0.94 and an equivalent shift loss of 0.08 s. The fitted settings describe the numerical approximation. They have no direct interpretation as measured physical parameters.

| Calibration on 57 search laps | T (s) | C (s) | A (s) | V (m/s) | D (m/s) |
| --- | ---: | ---: | ---: | ---: | ---: |
| Measured power | 0.296 | 0.465 | 0.777 | 0.282 | 0.267 |
| Change b to 1.10 only | 0.268 | 0.455 | 0.805 | 0.273 | 0.210 |
| Joint fit | 0.255 | 0.439 | 0.758 | 0.271 | 0.213 |

For the full sequence use the following commands. The first pair can run once the stride geometries exist. Check the original power forecasts after wave 10 and the braking forecasts after wave 11. The forecast comparisons include completed clocks and their eligibility flags, independently of the eligibility filter for calibration.

```powershell
python -B -u -m experiments.racing_line.brake_fit fit
python -B -u -m experiments.racing_line.brake_fit predict
python -B -u -m experiments.racing_line.brake_fit check --first 9 --last 10
python -B -m experiments.racing_line.brake_fit assess-drive
python -B -m experiments.racing_line.brake_fit assess-brake
```

Both advance forecasts chose `scout-01`, the fastest of ten eligible trials. The initial model had a mean absolute error of 0.774 s. The updated engine reduced it to 0.713 s and both underestimated every clock. Of 44 pairs with unequal recorded times, they ordered 21 and 22 correctly. The [per-case comparison](../primary-explore/offline/drive-assessment.json) uses the submitted file digests.

Revisiting the fourteen eligible screens from waves 9 and 10, the [stopping fit](../primary-explore/offline/brake-check-009-010.json) reduced mean absolute lap error from 0.631 to 0.201 s. The mean absolute speed error on braking samples fell from 0.351 to 0.211 m/s. Residual biases in specific curves motivated a [separate sector correction](RESIDUAL.md).
