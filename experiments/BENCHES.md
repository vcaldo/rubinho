# Steam Deck as a second test bench

The Deck can run independent Gheo Interlagos experiments while the PC runs its own. In the initial validation with BeamNG.drive 0.41.0.0.332972, the median rolling-lap gain from the seam-only reference to `polish-protected` was 11.007 s on the PC and 11.029 s on the Deck. The largest within-station range was 0.143 s across three starts. The Deck completed the full test protocol in about the same wall time as the PC, with graphics on Low.

The parallel runner completed one pair per station in 9 min 16 s from the first attempt start to the last finish. The four recorded attempt durations add up to 18 min 17 s, excluding setup and between-attempt settling. All four rolling laps passed the wheel audit.

## Setup

1. On both machines, load Gheo Interlagos in single player, spawn a stopped car, unpause the game and enable MCP. Use normal simulation speed and static time of day. Leave the Deck graphics preset on Low. Keep other Rubinho runners stopped.
2. Use the same game build and exact track ZIP. Put the source recording's saved `.pc` in the same game-relative location on both machines. The runner verifies the parts, tuning and transmission through the game's MCP server. For a legacy recording with no saved setup, pass the same `--legacy-vehicle-config vehicles/MODEL/FILE.pc` to the runner.
3. Use Windows OpenSSH and Python 3 on the PC. The Steam Deck needs Python 3 on its SSH path. Verify native Windows SSH in PowerShell.

   ```powershell
   ssh -o BatchMode=yes -o StrictHostKeyChecking=yes -o IdentitiesOnly=yes -i "$env:USERPROFILE/.ssh/rubinho_deck_ed25519" deck@192.168.1.206 true
   ```

The default identity is `~/.ssh/rubinho_deck_ed25519` on Windows. Keep it in the user profile with read access limited to its owner. Use `--deck USER@HOST` and `--identity PATH` if the address or identity changes. SSH must already trust the Deck's host key. The game MCP servers stay on their respective loopback interfaces.

The default Deck track path is the Steam Proton user directory for app 284160. Use `--deck-mod /absolute/path/to/Gheo_Interlagos.zip` if the Deck uses another game user directory. Use `--pc-mod PATH` for a non-default Windows install.

## Run a comparison

From the repository root, choose the original recording and a `rubinho.line/1` candidate generated from it. The example uses the previously generated winner in the main checkout. Point `$candidate` at its actual local copy or generate a new candidate using the [reproduction guide](racing_line/REPRODUCE.md).

```powershell
$source = "human_runs/human_20261219_230824_832250_lap_002.json"
$candidate = "C:/Users/vini/lab/rubinho/experiments/primary-confirm/best-line.json"

python -B -m experiments.racing_line.parallel_bench --check --source $source --candidate $candidate
python -B -m experiments.racing_line.parallel_bench --source $source --candidate $candidate --pairs 4
```

`--check` transfers a source snapshot and verifies SSH, MCP, track calibration, inputs and the Deck graphics preset. A live run then selects the recorded setup on both machines and verifies matching protocols before starting a timed lap. If a car needs replacement, Rubinho saves its outgoing setup under `vehicles/<model>/rubinho_backup_*.pc`. The test car stays selected after the run.

`--pairs` is the total, with odd pairs on the PC and even pairs on the Deck. Each pair runs the seam-only reference followed by the candidate on the same station. Four pairs give each machine two references and two candidates. For three of each per station, use `--pairs 6`. The full-start protocol keeps aggression at 0.9, racing on, two timed laps and an extra lap of route. Times and evidence come from the existing collector. Both workers start together and each runs one car at a time.

Use the paired gain for each station when comparing effects. For a new line with a gain near the observed timing spread, collect more pairs before ranking it. Run the adaptive campaign from one workspace, where its screening and validation state is shared by the sequential runner.

## Optimize a folder of recorded laps

Point the folder runner at the directory containing the Rubinho human rolling-lap JSON files or the desktop recorder's `*_share.zip` files. It scans that directory and assigns recordings alternately to the PC and the Deck in filename order. Each recording is scheduled once if both copies are present. Its reference, candidate screening and validation stay on its assigned station. When a share ZIP is available, the runner verifies and installs its recorded `.pc` in the user folder containing the configured track mod under `mods/`. Existing configuration files must match the recording. For a loose JSON without a share ZIP, install its saved setup on the assigned station at its original path. For legacy recordings lacking a saved setup, supply `--legacy-vehicle-config vehicles/MODEL/FILE.pc` if they all use that setup.

```powershell
python -B -m experiments.racing_line.folder_bench "C:\path\to\recorded-laps"
```

Each attempt uses a single timed rolling lap after an approach of about 1,080 m. The runner measures the seam reference, screens the `smooth` and `pace` candidates and alternates the reference and the fastest eligible candidate for validation. When the seam correction fails its geometry or placement checks, the reference uses the original recorded line, and the summary identifies the reference and reason. If the fastest candidate fails to validate or shows no gain, the runner tries the next eligible one. Validated gain compares median rolling times from the same station. The 10% target is recorded separately.

New experiments use the `rubinho.contact/2` wheel-contact policy. A continuous unresolved contact event is tolerated when the measured hard-surface support shortfall is at most 0.15 m for at most 0.5 simulation seconds. A gap of at most two consecutive missing wheel samples is tolerated between confirmed contact frames. Four-wheel exits and other unresolved contact remain track-audit failures. Tolerated events remain visible in `events.csv`, and `attempts.csv` identifies the policy, warning and count.

The `rubinho.reference/2` comparison policy accepts complete original-line reference laps even when the wheel audit reports exits or unresolved contact. Three independent timed reference laps establish the baseline, and the same rule applies to reference starts during alternating validation. Improved candidates must pass the wheel audit. Failed starts, missing circuit coverage and telemetry timestamp gaps remain ineligible on both lines. The CSV separates track-audit validity from comparison eligibility and identifies reference times accepted with track-limit events. The timing gate, clock, damage and peak-speed measurements are unchanged. Historical attempts retain their original eligibility policy. Start a new benchmark directory under the new policy.

Open `bench-results/<job-id>/summary.csv` in the input folder for each recording's result. The combined `attempts.csv` and `events.csv` identify the input file and station for every row. Each per-recording directory retains raw telemetry, candidates, validation data, `drive.html` and `corners.csv` when validation completes. The runner writes `best-line.json` when validation measures a gain. A failure is reported with its reason and the station proceeds to its next recording.

Add `--check` to verify SSH, the game and the track on both stations without driving. Ctrl+C requests a clean stop on both stations and collects available results. A fresh invocation creates a separate job directory.

To continue a previous batch at the candidate screening stage, provide its job ID or absolute directory with `--resume`.

```powershell
python -B -m experiments.racing_line.folder_bench "C:\path\to\recorded-laps" --resume PREVIOUS_JOB_ID
```

The new job imports the first three eligible complete references in chronological order for each unchanged recording. Previous recordings stay on their original bench, with the original measurements and metadata preserved. The runner checks collector code, recording identity, target, vehicle, track and live protocol conditions before reuse. If fewer than three references qualify, the station measures the missing references. If the live protocol differs, it records the reason and measures a fresh baseline. Candidate screening and alternating validation run anew. The previous job and its evidence remain available; the new reports identify imported attempts and their origin.

If a worker stops during screening or validation, the same job snapshot can resume its unfinished results with `python -B -u -m experiments.racing_line.folder_bench --worker resume-drive deck` from the Deck job directory (use `pc` from the PC job directory). Stop the original worker before restarting it, restore the original game conditions and clear an explicit cancellation marker only when resuming intentionally. The continuation skips completed recordings and completed screens, keeps failed starts in validation order, and saves the previous summary in `resume-history.json`. Collect the Deck results again if the original coordinator has already exited.

## Logs and recovery

- Each job is recorded under `experiments/parallel-benches/<job-id>/` on the PC and `~/rubinho-bench/jobs/<job-id>/` on the Deck. The PC stores a ZIP of the actual code and inputs used by both workers. The source recording and candidate are copied unchanged.
- Read `pc.log` and `deck.log` during the job. Afterwards, `comparison.csv` lists individual starts, rolling time, wall time, peak speed, damage and wheel-audit eligibility. `pairs.csv` contains gains for pairs with two eligible rolling laps. Each station's `results/raw/` contains its original JSON and journal.
- Ctrl+C requests cancellation on both stations. Each worker stops its current attempt through the existing AI cleanup and keeps its journal. If the SSH connection drops, reconnect and check the remote job before launching another. To request a stop on the Deck or recover the raw results, substitute the printed job identifier in these commands.

  ```powershell
  $job = "<job-id>"
  $key = "$env:USERPROFILE/.ssh/rubinho_deck_ed25519"
  ssh -o StrictHostKeyChecking=yes -i $key deck@192.168.1.206 "touch rubinho-bench/jobs/$job/cancel"
  scp -o StrictHostKeyChecking=yes -i $key -r "deck@192.168.1.206:rubinho-bench/jobs/$job/results" "experiments/parallel-benches/$job/deck/"
  ```

Use a fresh job to repeat an interrupted comparison. Keep each attempt labeled with its station and pair.
