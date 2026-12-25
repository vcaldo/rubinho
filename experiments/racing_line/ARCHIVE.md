# Keeping a campaign accessible

## Original workspace

The local workspace contains the only live journals. Run commands from the Rubinho repository root. Read the [reproduction guide](REPRODUCE.md) before starting additional measurements. Keep one simulator owner. Use the same single-player vehicle and launch conditions for every start.

- The original recording is `human_runs/human_20261219_230824_832250_lap_002.json`. Its Git entry predates this campaign. The public input selection lives in [samples.json](../samples.json) and [input-audit.json](../input-audit.json).
- The first three primary screening starts live in `experiments/interlagos`. Later primary studies retain the same three IDs as their screening reference. Each validation has its own new starts. The [study list](REPRODUCE.md#versioned-primary-follow-up) gives the paths.
- The five external series live in `experiments/beamlap/replay-<id>`. The original v1 [comparison table](../comparison.csv) and [reference report](../reference-limits.md) explain why no external winner was exported. Clean public inputs are in `experiments/beamlap/inputs` and `experiments/board-survey/inputs`. Keep private client exports outside the study.
- The [primary search](../primary-explore/) contains `policy.json`, `waves/`, `lines/`, `offline/`, `diagnostics/`, `runs/`, `evidence/` and the current `campaign-state.json`. While an attempt is live its working files are under `raw/`. After archiving, the ZIP at `evidence/<start-id>.zip` preserves its original files. The [ledger](../unique-starts.csv) lists every indexed start and its digest, counting inherited references once.
- For an interrupted primary wave, inspect `python -B -m experiments.racing_line.explore check` first. Use `python -B -u -m experiments.racing_line.explore run` to complete planned starts or resume a sealed validation. Without a seal, only add `--finish` when the entire search is ready to close. A sealed study retains its candidate order. Use a new study directory for new work.
- The local [overview](../overview.html) connects the selected line, driving guide, brake references and per-source results. The [CSV](../validated.csv) identifies the selected study directory.

## Version control

The root [.gitignore](../../.gitignore) covers BeamLap exports, generated AI output, Python cache files and local handoff notes. The [experiment rules](../.gitignore) keep compact cohort definitions, frozen plans, the sanitized public inventory, nomination records and the numbered chronology in Git. These small files describe the experiment. The clocks, generated geometries, raw telemetry, local log files and large bundles stay on disk. Check for ignored files already in the index with the commands below. The first command should print no paths.

```powershell
git ls-files --cached --ignored --exclude-standard
git ls-files -- experiments
python -B -m experiments.racing_line.storage --policy-only
```

The root [.gitattributes](../../.gitattributes) protects the line endings of fingerprinted code and the bytes of recorded laps. Avoid a directory-wide cleanup, including `git clean -x`, on a working campaign. Checking out the Git history alone cannot restore the measured starts.

The current source deliberately rejects the old run fingerprints. Follow the [frozen v1 procedure](REPRODUCE.md#verify-the-original-v1-plan) to check those files. For an existing archive, use the code and commands in its own `START-HERE.txt`.

## Verify the archives and make a second copy

First run the [offline audit and full export](REPRODUCE.md#local-archives). Then verify them against the working files. The example uses a sibling directory outside the repository. Choose a new destination for a changed study.

```powershell
$copy = Join-Path (Split-Path -Parent $PWD.Path) "rubinho-backups\interlagos-20261220\goal-10"
python -B -m experiments.racing_line.storage --copy-to $copy
python -B -m experiments.racing_line.storage --check-copy $copy
```

The [storage command](storage.py) checks the source files against each internal digest, raw start files against their archived copies, the membership of the two delivery archives, tracked study records, the separate files and their external SHA-256 list. It accepts a matching existing copy and refuses a changed file, a hard link or a destination inside the repository. Run it immediately after an export. If code or reports have since changed, verify the previous ZIP against that copy's `SHA256SUMS.txt` and extract into an unused directory for offline inspection. The earlier goal has a separate pair under `experiments/exports/goal-35`.

An ignored file has no special protection. The local second copy survives loss of the working directory but is on the same physical drive in this example. Protection from drive loss requires another storage device. The full ZIP includes the primary human recording. Keep it private. There is no need to publish or push the archives.

To inspect the stored study offline, extract `Interlagos-study.zip` to an unused directory. Read `START-HERE.txt` there and run the commands it lists. To drive the selected geometry, extract `Interlagos-reference.zip` and open its `START-HERE.txt`. The two archives have different directory structures.

## Checkpoint on December 20, 2026

See [the exact restart point](CHECKPOINT.md). The goal-10 pair retains the confirmation and the paused search together. The original, earlier goal-35 pair has its own sibling copy. A further intermediate snapshot at `rubinho-backups/interlagos-20261220/checkpoint-009/Interlagos-checkpoint.zip` contains measurements through wave 9. Use the goal-10 snapshot for the last measured state. Private BeamLap client exports and unrelated AI runs remain in their original locations, outside these bundles.

The 40 files under `experiments/` tracked at the pause comprise the two ignore rules, cohort and input audit, public inventory and derived survey, amended thresholds, frozen selection plans, numbered waves and small prospective model estimates. The full archive includes all 40. Raw measurements, run archives and private exports are excluded from Git. A historical extra trailing blank line in `racing_line/optimize.py` from the frozen v1 revision is retained so the original code hash continues to verify.
