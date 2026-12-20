# Gheo Interlagos · December 20, 2026 checkpoint

The live study stopped at the maintainer's request after the first start of wave 11. The simulator was stationary and the original single-player pause was restored. There is no live runner or following job. All measured attempts have reusable evidence. The open study remains in the search phase.

## Confirmed result

**Use [polish-protected](../experiments/primary-confirm/best-line.json) for driving.** This is the identical 316-point geometry selected in v6 and retested without reselection. [Open the overview](../experiments/overview.html) or the [interactive map](../experiments/primary-confirm/drive.html). The [braking sheet](../experiments/primary-confirm/braking.html) has the main corner references.

| Series | Reference B (s) | Candidate C (s) | Saved (s) | Gain | Eligible B / C |
| --- | ---: | ---: | ---: | ---: | ---: |
| v6, selected across six studies | 137.540 | 126.534 | 11.006 | 8.002% | 3 / 3 |
| Independent retest of the same script | 137.461 | 126.602 | 10.859 | 7.900% | 3 / 3 |

In the independent series the reference clocks were 137.434, 137.461 and 137.520 s. Candidate clocks were 126.568, 126.621 and 126.602 s. Each pair began with a fresh seam-only start and used the same conditions. There were no exits or failures. The 10% cutoff was 123.7149 s. The median missed it by 2.8871 s. The seven series have [separate clocks](../experiments/primary-studies.csv). No new median was calculated from repeated selection of the fastest measurements.

All five additional drivers used the same test car. Each consumed 12 reference attempts. All 60 rolling laps had confirmed exits, so none met the requirement of three eligible starts. Five comparisons are inconclusive. The improvement count, proportion, group median and 10% count are undefined with zero completed comparisons. Three replay alternatives were excluded before driving. See [the results table](../experiments/validated.md), [CSV](../experiments/validated.csv) and [wheel map](../experiments/reference-map.html).

## Preserved work

The [unique ledger](../experiments/unique-starts.csv) has 179 independent starts, 358 timed laps, zero failed starts and no recorded damage. The first start began at 00:12:53 UTC and the last ended at 14:16:55 UTC. Their individual elapsed intervals sum to 13 h 24 min 45 s. The span including gaps was 14 h 04 min 02 s. These wall-clock durations are context only. Lap times are the collector's simulation clocks.

The primary recording accounts for 119 starts. Of those, 117 rolling laps were eligible. The [open study](../experiments/primary-explore/attempts.csv) contains 42 new screens and three inherited reference IDs counted once. Forty of its rolling laps qualified. `apex-flow` and `apex-fit` had unresolved wheel support. Both clocks are retained. The final start, `stride-shape`, finished in 133.004 s from standing and 126.502 s rolling. It had 0.106 m minimum support and no recorded damage.

Of 72 eligible [primary screening laps](../experiments/primary-screens.md) across all searches, [mesh-flow](../experiments/primary-explore/lines/mesh-flow.json) was fastest at **126.102 s**, 8.336% below the initial reference median of 137.570 s. Its minimum supporting overlap was 0.1168 m. This single screening observation has no independent validation. Keep its file and the [per-start diagnostics](../experiments/primary-explore/diagnostics/mesh-flow.json) for follow-up.

## Resume from this workspace

Use PowerShell at the repository root. Start with these **offline** checks. The `explore check` command verifies all 45 planned scripts, including the three remaining starts. The live runner checks for earlier measured IDs before starting another car.

```powershell
python -B -m racing_line.campaign check-plan
python -B -m racing_line.explore check
python -B -m racing_line --work experiments/primary-explore --lap human_runs/human_20261219_230824_832250_lap_002.json verify --audit
```

Wave [011](../experiments/primary-explore/waves/011.json) contains four geometries. The first is complete. The remaining order is `stride-hard`, `stride-rapid`, `stride-guard`. The user requested the stop during `stride-shape`. A temporary read lock on the following file stopped the original runner at the next input boundary before placement. The lock was released and the next file's hash was checked. The stop generated no abandoned attempt. No queue will restart by itself.

**Only after a decision to resume live testing**, restore the [single-player launch conditions](REPRODUCE.md), unpause at normal speed and use the exact work directory. To finish the three remaining screens while keeping the search open, run

```powershell
python -B -u -m racing_line.explore run
```

To close this search and validate its fastest eligible candidate, run `python -B -u -m racing_line.explore run --finish`. It also completes any pending planned screens before validation. That choice permanently closes this tag to new candidates. With three screens left, the shortest path to a fresh comparison takes nine starts, about 40 minutes if all six validation starts qualify. The 16 additional generated proposals are optional and have no scheduled starts. They are the four [relay](SCOUT.md) variants and the four each of [stop, local and release](RESIDUAL.md). Their line files, parameters, forecasts and rejected alternatives are stored in the work directory. The [online sector search](ARENA.md) has only an offline pilot and no measured starts.

For the saved state use [the offline report commands](REPRODUCE.md) with `--paused explore`. After completing a new independent validation replace that flag with `--extension explore`. Keep the original ZIPs, use a new export directory for a changed study, and keep private recordings and raw telemetry local. See [the retention and backup instructions](ARCHIVE.md).
