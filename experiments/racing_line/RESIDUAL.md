# Learning the local timing error of the controller model

The [moving-window model](ROLLOUT.md) captures much of the effect of geometry on speed. Individual predictions can still be wrong by several tenths in a corner. An optimizer repeatedly choosing the most favorable predictions also selects errors. We tried to measure how the discrepancy changes with the proposed line. The objective remains the actual BeamNG rolling time.

## A second variable-count search

[The stride search](SCOUT.md) originally used the measured power table. A second version uses the [braking calibration](ROLLOUT.md) trained on the original 32 primary search laps and the next 25 eligible screens through adaptive wave 8. Both versions use the same generator, checks and controller. The first scenario is the fitted configuration. The two additional scenarios vary the following predictions around it.

| Input | Central | Fast response | Slow response |
| --- | ---: | ---: | ---: |
| Updates per simulated second | 24 | 30 | 45 |
| Split threshold multiplier | 1.025 | 0.994 | 0.975 |
| Spring travel (m) | 0.23 | 0.35 | 0.29 |
| Braking limit (g) | 1.025 | 1.20 | 1.08 |
| Power multiplier | 0.94 | 0.98 | 0.925 |
| Lookahead offset (m) | 1.65 | 1.95 | 1.25 |
| Speed response | 0.31 | 0.26 | 0.34 |
| Rise time (s) | 0.25 | 0.19 | 0.28 |
| Shift loss (s) | 0.08 | 0.155 | 0.19 |
| Transverse feedback (1/s) | 0 | 0 | 1.35 |

The four sets of bounds, seeds and proposal counts are in [stride.STOPPING](stride.py). Search the `grip-flow`, `mesh-flow`, `grip-entry-wide` and `mesh-turn` parents separately. A trial costs 50%, 30% and 20% of the respective changes in clock, with part of that weighted sum replaced by the worst change. Use that approach directly for these four experiments. The later `local-*` proposals add the predicted change in model error below.

## A model for each sector

[residual.py](residual.py) uses the same primary training set as the updated brake model. The only predictor inputs for a new line are its coordinates, the local course, and three offline speed profiles. All training clocks come from eligible search laps. No validation or external trace enters the fit.

Divide each route into the [eight common timing intervals](SCOUT.md). Map the submitted vertices onto the circuit, interpolate the simulated clocks at the gates and wrap the final sector across the finish. Call the weighted combination of scenario times m. Use equal station increments up to 7.5 m, extending the window 38 m before and 24 m after each interval. Interpolate the following eight series along this common coordinate.

| Signal | Scale |
| --- | ---: |
| World x and y | 0.45 m each |
| Interval between neighboring vertices in the circuit coordinate | 3.2 m |
| Predicted speed in the central scenario | 0.70 m/s |
| Difference between highest and lowest predicted speed | 0.34 m/s |
| Central requested speed, capped at 55 m/s | 3 m/s |
| Signed lateral demand, speed squared times curvature divided by 0.90 g, clipped at ±1.3 | 0.25 |
| Requested minus central speed, capped above at 6 m/s | 1 m/s |

For two shapes in the same sector, take the mean squared difference of each series divided by the square of its scale. Compute a weighted average over the series using each of the four patterns in `FAMILIES`. The square root is d. Use a Matérn 3/2 covariance with r = √3 d / L and K = (1 + r) exp(−r). A similarity close to 1 indicates nearby training shapes in this representation.

Given the vector y of actual sector durations, fit y − q m. The reference level b is a fitted constant, independent for each sector. For a diagonal regularizer n, let P = (K + n I)⁻¹, u = P 1 and Z = sum(u).

```text
b = dot(u, y − q m) / Z
a = P (y − q m − b)
estimate(x) = q m(x) + b + dot(K(x, training), a)
```

The implementation uses a Cholesky factor. Try four correlation lengths, four regularizers and four slopes q for every pattern. Withhold each lap from the residual fit in turn. Its predicted minus measured error is −a[i] / (P[i,i] − u[i]²/Z), equivalent to a separate fit without that lap. [Tests](../tests/test_residual.py) compare with direct refitting, including duplicate shapes. Retain the single configuration minimizing the sum of eight mean absolute sector errors plus 0.6 times the lap mean absolute error. All 256 combinations share the fixed upstream power and brake fits. Their training observations overlap these folds. This score selects a model and cannot establish accuracy on new proposals.

[The fit through wave 8](../primary-explore/offline/residual-fit-008.json) selected the mixed pattern, L = 1.8, n = 0.005 and q = 1. Across its 57 training laps the central time MAE was 0.255 s, the three-scenario mean gave 0.322 s and the selected leave-one-out residual estimate gave 0.123 s. The sum of the eight individual MAEs was 0.758, 0.803 and 0.261 s respectively. On four eligible wave 9 screens, known before choosing the method but excluded from training, the central MAE was 0.156 s and the corrected MAE was 0.055 s. Two uncertain rolling laps were excluded from this calculation and remain in the campaign ledger.

## Using the fit to choose geometries

[learning.Correction](learning.py) compares a trial with its own parent. Define e as the corrected sector prediction minus m, and h as the largest covariance with a training case at that sector. Add the following term to the existing wide-window cost.

```text
trust × (e_trial − e_parent) − risk × (h_trial − h_parent)
```

The original wide window retains the effect on exit speed. Apply one correction per disjoint sector. Use all eight changes on the full lap after assembling the individual choices. The `local-base`, `local-rapid`, `local-safe` and `local-inset` searches use trust factors of 0.85, 0.95, 0.75 and 1.0 respectively. Only the third applies a penalty for reduced similarity, with risk = 0.12 s. The new predictors can penalize a shape merely because of its resemblance to a slow run. Estimated improvements have to survive a new live drive and fresh validation.

## Offline commands

Use the parent evidence and environment in the [reproduction guide](REPRODUCE.md). First generate the original stride files. Run the stopping fit in [ROLLOUT.md](ROLLOUT.md) before the next steps.

```powershell
python -B -u -m experiments.racing_line.stride stop-base stop-rapid stop-safe stop-turn
python -B -u -m experiments.racing_line.residual fit
python -B -u -m experiments.racing_line.residual check --first 9 --last 9
python -B -u -m experiments.racing_line.residual predict
python -B -u -m experiments.racing_line.learning local-base local-rapid local-safe local-inset
```

## Where could earlier acceleration matter?

A separate [diagnostic](opening.py) asks how much the measured path might benefit from earlier power. The calculation uses the original logged clock and the same measured path at every setting. Its numerical speeds stay offline. Reproduce the [numbers](../primary-explore/offline/opening.json) with `python -B -m experiments.racing_line.opening` after wave 9.

* Represent speed by E = v². For a measured time step Δt with speeds v and w, use distance d = Δt (v + w) / 2 and slope acceleration G = 9.81 Δz / d. Estimate horizontal curvature k as the inverse circumradius of three observed positions, taking a neighbor about 0.24 s on either side. Use the same signed cross-product formula as in the chord study, then take the absolute value.
* For coefficient c define a(E) = √max(0, (9.81 c)² − (k E)²). Work backwards and restrict the additional speed to what permits braking for the next observed speed or its allowed excess. Bisect for E ≤ E_next + 2d (a(E) + G), with speed at most 50 m/s and k E at most 9.81 c. Anchor every measured braking point (pedal ≥ 0.04) and the endpoints at actual speed. Preserve the observed speed as a floor even where measurement noise or actual motion violates these approximations.
* Work forwards from the original speed. Use the measured change in E divided by 2d. Permit an increase only with a constant gear from second to fifth, clutch disengagement ≤ 0.05, applied throttle below 0.96, and at least 0.12 s after braking. In those windows compare with full thrust from the calibrated power table, reduced in proportion to squared lateral demand and corrected for slope. Limit the result by a(E) − G, charge another 0.095 m/s² per additional m/s, and intersect with the backward limit. Calculate the revised interval time as twice the original distance divided by the sum of the revised endpoint speeds.
* Repeat with one turn group allowed to change at a time. An increase can carry into the next interval. The results are non-additive. The diagnostic ignores the control response needed to obtain the extra thrust, uses the observed gears and does not resolve transient tyre forces or suspension motion. It provides neither a feasible lap nor a bound.

| Eligible parent | Estimated saving with 0.90 g (s) | T9 only (s) | T11 only (s) | 0.95 g full lap (s) |
| --- | ---: | ---: | ---: | ---: |
| grip-flow | 0.899 | 0.266 | 0.138 | 1.932 |
| mesh-flow | 1.086 | 0.269 | 0.149 | 1.995 |
| grip-entry | 0.986 | 0.268 | 0.150 | 1.927 |
| mesh-sweep | 1.086 | 0.304 | 0.135 | 1.971 |

The larger result at 0.95 g illustrates sensitivity to the lateral cap. The actual AI setting remains fixed throughout. The most consistent unclaimed time in the calculation at 0.90 g is in the left turn between the tight right and Bico de Pato.

## Searching for earlier power

[release.py](release.py) uses the delayed throttle regions to create a new objective for the same geometry search. It reads a measured search parent and its braking, throttle, gear, clutch and lateral acceleration. Sample the path with at least 0.085 s between probes. Ignore the first 0.12 s after braking, gears outside second to fifth, clutch disengagement above 0.05, throttle fractions outside [0.05, 0.985), and the area within 38 m of the gate. Back the probe up by speed times an optional response delay. Use the same price of an extra m/s as [relay.py](SCOUT.md), multiplied by the elapsed sampling interval capped at 0.15 s.

At probe i the measured engine table and lateral load give full thrust F. For both proposals interpolate the offline planned speed R and the simulated actual speed at this station. V is the observed parent speed, or a mixture of it with the simulated speed. With simulated grip A in m/s² and response parameter b, let demand be A (1 − V / R) / b, clipped between zero and F. Clipping both demands before subtraction is important. A decrease from 12 to 7 m/s² at a point where the engine offers 4 m/s² does not reduce delivered thrust.

For applied throttle fraction u, limit the change between demands to [−F u, F (1 − u)] and ±4 m/s². Multiply by minus the probe weight and sum over a sector. Take the same weighted scenario change as in the main controller search, with 18% assigned to the least favorable scenario. Apply the multiplier below and add the resulting cost to the timing score. This is a search preference. The clock still comes from the game. The estimates overlap the existing model of acceleration, so interpreting the difference in score as additional seconds saved would double-count some of the effect.

| Proposal | Measured parent | Multiplier | Delay (s) | Observed fraction of V |
| --- | --- | ---: | ---: | ---: |
| release-base | grip-flow | 0.85 | 0 | 1 |
| release-rapid | mesh-flow | 1.50 | 0.11 | 0.65 |
| release-safe | grip-entry-wide | 0.62 | 0.07 | 1 |
| release-turn | mesh-turn | 1.95 | 0.04 | 1 |

Generate with `python -B -u -m experiments.racing_line.release release-base release-rapid release-safe release-turn`. The logged sample lists and predicted acceleration changes are analysis fields. The controller receives only the verified spatial script.

[The online sector search](ARENA.md) uses subsequent independent starts to estimate both the local time change and the remaining uncertainty.

## First check on the fixed-count sector proposals

On [the ten wave 10 screens](../primary-explore/offline/residual-008-010-010.json), the central stopping fit gave a mean absolute error of 0.219 s. The local correction gave 0.114 s and its mean signed error was −0.013 s. Part of this wave was already known during development. For an independent check [freeze the estimates](../primary-explore/offline/residual-forecasts-008.json) for the eight stride and stopping proposals before the first of those runs. All subsequent fits must be kept separate. The observed performance of `local-*` proposals also tests selection bias because their shapes were optimized directly against the estimated error.
