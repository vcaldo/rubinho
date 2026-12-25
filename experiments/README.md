# Optional racing-line study

Run from the repository root with Python 3.12. To inspect the archived comparison without driving or changing any files, run

```powershell
python -B -m experiments.racing_line --help
python -B -m experiments.racing_line --work experiments/primary-confirm report
python -B -m unittest discover -s experiments/tests -v
```

The report needs the local evidence. A fresh clone has the [checkpoint](racing_line/CHECKPOINT.md), plans and small results. The study stopped in wave 11. For a live continuation use the exact collector and frozen plan from the corresponding archive. Changed code must use a fresh output directory. Never edit fingerprints to force resumption. The [original plan check](racing_line/REPRODUCE.md#verify-the-original-v1-plan) uses Git revision `428090d` in an isolated folder.

The Python tools use the standard library, the Rubinho bench and shared calibration. Only the optional rollout and horizon models compile the two Rust sources with Rust 2021 support. The two-machine runners use Git, SSH and SCP. Node is optional for the standalone guide check. Live measurements require one unoccupied single-player game per bench with MCP enabled.

## What lives here

- `racing_line/` contains optimizers, diagnostics, reports, HTML templates, the Rust model sources and research notes. The CLI entry point is `racing_line/__main__.py`.
- [samples.json](samples.json), [optimizer-plan.json](optimizer-plan.json), [input-audit.json](input-audit.json) and the study subdirectories hold the frozen selections, forecasts and small results.
- Reports, raw traces, downloaded inputs and exports stay local under their existing paths in this directory. The ignored root session notes and independent `ai_runs/` results remain in place. The main test suite and release packages exclude this tree.

## Campaigns

For fixed reference and candidate comparisons, [run independent pairs on the PC and Steam Deck](BENCHES.md). To optimize a folder of human rolling laps, use the [two-bench folder runner](BENCHES.md#optimize-a-folder-of-recorded-laps). New experiments can time the original reference even with track-limit events, while improved candidates must pass the documented wheel audit. Historical experiments retain their eligibility criteria.

The [December 20 checkpoint](racing_line/CHECKPOINT.md) records the confirmed result, the paused search and how to resume it.

See the [reproduction guide](racing_line/REPRODUCE.md) for a single source or a resumable comparison
of public BeamLap replays and Rubinho recordings. The geometry campaign starts from each source's
seam-only reference, screens new paths and validates the selected candidate on fresh alternating
starts. It exports an interactive driver reference, per-source gains and wheel-limit evidence.

```powershell
python -B -m experiments.racing_line.campaign --manifest experiments/samples.json --output experiments/recorded-setups --only primary run
python -B -m experiments.racing_line.campaign --manifest experiments/samples.json --output experiments/historical-car --historical-fixed-vehicle run
```

Use the same output and options to resume. Each recording freezes its verified setup in its own protocol. A cohort with legacy inputs can use `--legacy-vehicle-config PATH` for those inputs. The historical option uses the stock Sunburst Rally Asphalt manual for the whole cohort in a separate workspace.

The [technical method](racing_line/METHOD.md) explains the first six primary searches, their
[independent confirmation](racing_line/CONFIRMATION.md) and the [later search](racing_line/ADAPTIVE.md)
for a 10% improvement. In the measured workspace open `experiments/overview.html` and select the
winning line or an individual turn. The [driving notes](racing_line/DRIVING.md) explain the live instruments, tyre checks
and printable brake sheet. The [local archives](racing_line/REPRODUCE.md#local-archives) keep the
telemetry and the ready-to-drive JSON outside Git. The [retention guide](racing_line/ARCHIVE.md)
lists the local paths, versioned plans and commands for verifying a separate copy.
