# Iterative sector search using measured starts

[arena.py](arena.py) keeps eight independent models of the change in BeamNG time relative to one eligible primary search lap. It chooses the next batch from the results of earlier batches. The reference recording, launch, gate, gearbox and verification rules remain those of [the primary study](ADAPTIVE.md). Each new script receives the usual complete independent start. A result assembled by adding the fastest sector times cannot pass validation.

## Data boundary

Set the last completed wave before the study as the cutoff. Check the ordered search IDs and script hashes. Select the fastest eligible primary screen through that cutoff with at least 0.095 m of supporting tyre overlap and no aim farther than 0.90 m beyond paint. Resolve equal times by earlier start ID. Keep this anchor for all rounds. Exclude references, validation laps and all other recordings from the local response models.

Take the eight fixed anchor pairs, overlapping simulation windows and variable-count representation from [the sector search](SCOUT.md). The coarse band retains 0.088 m of projected tyre support and permits at most 1.65 m of lateral motion. This projection assumes the parent tracking error carries over. Reject a proposal below 0.070 m in the finer check. Verify the resulting geometry again against the actual course. The original, unchanged rules on measured wheel positions and surfaces decide eligibility in BeamNG.

For each eligible trial obtain disjoint durations, entry speeds and exit speeds from the observed rolling trace. Apply 75% of the [speed transfer correction](SCOUT.md) to each local time difference. These signed adjustments sum to zero. A sector only becomes an observation if the complete rolling lap qualifies. The manifest of every round includes the earlier attempt IDs and eligibility flags. It uses the actual clocks of that round only in subsequent rounds.

## Response and uncertainty

Three calibrated controller simulations give changes for the wider timing interval of each arc. The prior mean m is 0.38 times the usual mesh score. In this experiment the score is 81% of the weighted mean (scenario weights 0.5, 0.3 and 0.2) and 19% of the least favorable change. The shrinkage limits the influence of the simulation when actual times are scarce.

Sample both shapes at 15 fixed parent distances. Compute D as the root mean squared difference of the horizontal positions with an extra squared term for the interval difference scaled by 0.055. Let T be the RMS difference of the three simulated time changes. Define f(D,L) = (1 + √3 D/L) exp(−√3 D/L). The correlation between two sectors is

```text
K = [0.56 f(D, 0.11 m) + 0.44 f(D, 0.42 m)] [0.68 + 0.32 exp(−0.5 (T / 0.067 s)²)]
```

The two spatial scales retain sensitivity to small changes as well as a shared trend among similar lines. For each of the eight problems use the following prior standard deviation and observation noise in seconds. These are engineering choices reflecting the order of magnitude of the changes, especially at the exits onto longer straights.

| Sector | Prior | Noise |
| --- | ---: | ---: |
| Senna | 0.070 | 0.028 |
| Sol | 0.100 | 0.033 |
| Lago | 0.120 | 0.049 |
| Ferradura | 0.040 | 0.015 |
| Pinheirinho | 0.100 | 0.040 |
| Bico de Pato | 0.070 | 0.025 |
| Mergulho | 0.045 | 0.018 |
| Junção and climb | 0.120 | 0.052 |

Let σ denote the prior deviation and τ the noise. Factor the training correlation matrix plus (τ/σ)² I into L Lᵀ. For a proposed shape with correlations k against the measured shapes, solve z = L⁻¹ k and a = L⁻¹ (y − m), where y contains their adjusted changes in seconds. The predicted change is m(proposal) + dot(z, a). Its uncertainty for ranking is σ √max(0, 1 − dot(z,z)). This is a regularized model of variation. Repeated arcs can have different observations because of the adjoining curves, gear changes and variation between starts. The model does not make the estimates statistically independent.

## Selection and evidence

Start with the anchor and up to eight best distinct measured shapes. In a generation, run 18 offline steps using 27 new variants of each sector per step. Mutations can resample part or all of an arc, displace knots longitudinally or laterally or interpolate and extrapolate the offsets from two previous shapes. Each step runs two batches of four alternating sectors. This gives 972 full simulated geometries and 3,888 local trials, with some duplicates when a mutation fails. The random seed is 59,471 + 167 times the generation number plus 2,357 times the zero-based sector number.

Keep diverse shapes with low predicted time minus a multiple of uncertainty. Rotate the multiple through 0, 1.4, 0.65, 2.2, 0 and 0.35. After the last step consider the best 45 proposals each at 0, 1 and 2. Exclude shapes with a previous eligible measurement. For the six batch positions use multiples 0, 0.45, 0.95, 1.95, 1.25 and 2.50. Reduce the remaining variance after each choice using its covariance with the selected shapes, including the observation noise. This reduces redundant choices without inserting invented times. A minimum descriptor separation relaxes from 0.16 m to 0.001 m when necessary. Check the complete polygon with one changed sector at a time and then all sectors together. Keep the rejected cases and causes in the generation log.

From the second generation on, also try the lowest measured adjusted change in each sector. The final combination step can additionally use raw time, a penalty for soft contact and low support, and the estimated mean of already measured shapes. An identical script never receives a second search attempt. Save offsets, generations, exact sector and full script hashes, model results, selected and rejected combinations and the previous log hashes. On restart rebuild each eligible sector, require the original script hash, and resume the incomplete wave. A newly eligible screen at or under the screening threshold stops further batch generation pending the alternating validation.

## Commands

For a short offline check of reconstruction use the nine completed adaptive waves. It runs four iterations of twelve variants, stores [the pilot](../primary-explore/offline/pilot-01.json) and exports no candidate.

```powershell
python -B -u -m experiments.racing_line.arena --through 9 --prefix pilot --round 1 --pilot
```

For the full sequence choose the exact cutoff of the previous study. The following commands illustrate a cutoff of 15. Use `--drive` only with the simulator available for exclusive single-player driving. A standalone round generates files only. The batch command generates missing rounds, freezes each wave and calls the usual driver. Repeating the batch command continues missing measurements. The `--final` switch adds a last set of combinations. The independent validation still needs its own seal.

```powershell
python -B -u -m experiments.racing_line.arena --through 15 --round 1
python -B -u -m experiments.racing_line.arena --through 15 --drive --until 8 --final
```

At the [recorded stop](CHECKPOINT.md), only the pilot had run. Wave 11 of the original search was incomplete. There is no live arena campaign to resume. To keep a later search separate from a sealed study, pass `--tag arena --anchor-tag explore` and set `--through` to the last completed parent wave. This reads only the parent's reference and search records, leaves its validation untouched and starts a distinct wave history in `experiments/primary-arena`. The two histories must be included separately in any later audit. The split-directory pilot reproduced the original log and all six geometry hashes offline. The live multi-generation driver has not been exercised in this campaign.
