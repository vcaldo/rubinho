# Confirming the selected geometry

Each study screens one group of candidates and then validates its fastest eligible proposal on fresh starts. Selecting the smallest candidate median across several studies can still favor one unusually fast series. A final independent comparison addresses that selection effect.

We froze the [selection rule](../primary-confirm/rules.json) during the block-combination screens, before the v5 and v6 validation series. Only the six scheduled primary studies enter this choice. The simultaneous sensitivity pilot in [POLISH.md](POLISH.md) stayed offline. The public sources stay in the original comparison.

1. Recompute the alternating series from their recorded attempts, checking the original primary recording, seam reference, simulation conditions and script hashes. Ignore incomplete series and rank confirmed geometries by candidate median in seconds. Use study order and then series name for exact ties.
2. Freeze [the selected file and submission fingerprints](../primary-confirm/choice.json). Copy the file byte for byte. The screening reference is linked to the same three initial attempts. Its clock only sets the screening threshold.
3. Start a new series with the seam-only reference. Alternate with the frozen geometry through the first complete pair containing at least three eligible starts per side in total. The budget of six pairs counts every exit, failure and uncertainty. A fresh start cannot share an ID with any previous attempt. Retain the result even if slower or inconclusive. The last series cannot trigger another selection.
4. Calculate B and C as medians in this new series. Report 100 × (B − C) / B and check C ≤ 0.90 B without intermediate rounding. The [comparison table](../validated.md) shows this result separately from the six selection comparisons. The original source and external reports keep their own clocks.

## Reproduction

Use the single-player setup in [REPRODUCE.md](REPRODUCE.md). Each command starts at the repository root. Run the first command before completing the selection studies. The pick step requires all six finished or explicitly blocked. Only `run` accesses the game. It resumes after an interruption and checks that the decision has stayed fixed.

```powershell
python -B -m experiments.racing_line.confirmation rules
python -B -m experiments.racing_line.confirmation pick
python -B -u -m experiments.racing_line.confirmation run
$lap = "human_runs/human_20261219_230824_832250_lap_002.json"
$work = "experiments/primary-confirm"
python -B -m experiments.racing_line --work $work --lap $lap verify --audit
python -B -m experiments.racing_line.diagnose --work $work --lap $lap --series confirm-1
python -B -m experiments.racing_line.braking --work $work --lap $lap --series confirm-1
python -B -m experiments.racing_line.envelope --work $work --series confirm-1
python -B -m experiments.racing_line.envelope --work $work --series confirm-1 --exceptions
python -B -m experiments.racing_line.budget --work $work
python -B -m experiments.racing_line.tyres --work $work
python -B -m experiments.racing_line.excursions --manifest experiments/samples.json --primary $work
python -B -m experiments.racing_line.results --manifest experiments/samples.json --confirmation --audit
```

The last command checks the full chronological ledger from the original archives. It automatically includes the selection studies and counts an inherited reference just once. The result remains local. See [the driving guide](DRIVING.md) for a replay of the measured lap and a fresh simulator demonstration.

## Independent measurement for the first six studies

The selected script was `polish-protected` from v6. Its submission SHA-256 was
`9985b5af7e3286ca78b519d244417d68a84fced4ccb9556460e8121b99b45a04`.

| Pair | Seam (s) | Selected (s) |
| --- | ---: | ---: |
| 1 | 137.434 | 126.568 |
| 2 | 137.461 | 126.621 |
| 3 | 137.520 | 126.602 |

All six [fresh starts](../primary-confirm/validation/confirm-1.json) qualified with zero damage. Medians were **137.461 s and 126.602 s**. This saved **10.859 s (7.900%)**. The smallest measured candidate support was about 0.293 m. See the [interactive lap](../primary-confirm/drive.html) and [corner breakdown](../primary-confirm/sectors-confirm-1.md).

During the final start the maintainer changed the goal to a 10% reduction. The unrounded threshold is 123.7149 s. This comparison closes the original six-study selection, including its observed 2.8871 s shortfall. Further experiments under the revised goal leave this result intact.
