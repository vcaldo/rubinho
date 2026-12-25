# AGENTS.md

Guidance for AI coding agents working in this repository. See `README.md` for the user-facing docs.

## Project

Rubinho is a framework for experimenting with lap data. The loop it is meant to support:

1. Take a lap of **Gheo Interlagos** (the chosen track) as lap data.
2. Try an improvement to that data, such as a different racing line or speed profile.
3. Have the BeamNG.drive AI drive the modified lap.
4. Measure the result and compare it with the baseline, to see whether the change actually improved the lap.

Keep this in mind when you design anything here: the point is to run many small experiments and compare them, not to hand-tune one lap. Results are only comparable if every run is measured the same way (lap time, damage, top speed), so do not change how a run is measured without saying so.

The native recorder runs with BeamNG alone. The manager imports laps and photos after a drive. The site stores, displays and compares recordings. The AI bench follows recorded points at the AI's own speeds through `ai.driveUsingPath{script = ...}`. Keep it independent of the optional racing-line study. See `LAUNCH.md` for the manual and DCT checks. The removed `road` mode remains in history at `ca736ab`.

Target BeamNG.drive 0.41 (Steam), Windows and the Steam Deck running the Windows game through Proton. Use Python 3 and the standard library only for the runtime.

## Language

- Everything written to files is in **English**: `README.md`, this file, code comments, docstrings, log and console messages, commit messages.
- Chat replies to the maintainer are in Brazilian Portuguese.

## Layout

| Path | What it is | Runs where |
|---|---|---|
| `record_lap.py` | Lap recorder. Reads the game's MotionSim UDP telemetry (`127.0.0.1:4444`) and saves one JSON file per lap | Outside the game, on the PC |
| `lapRec.lua` | Lap recorder as a GE extension. Uses the `hr_start` map node (Hirochi Raceway only) as the finish line | Inside the game |
| `beamng/lapLab.lua` | Lab for the game's AI: builds the lap route from waypoints (a Hirochi preset) or from recorded points (`setScript`), places the car, starts `ai.driveUsingPath`, times laps, records the trajectory | Inside the game |
| `ai_lap.py` and `bench/ai.py` | Drives `lapLab.lua` through the game's MCP server: feeds a recorded lap to the AI (its points, not its speeds), runs the AI for two timed laps (the second one rolling) and saves the result | PC or Deck |
| `ai_runs/` | Results written by `ai_lap.py`, one JSON file per run | Data |
| `laps/` | Recorded laps (JSON), committed on purpose. Do not delete or regenerate them | Data |
| `recorder/` | Native recorder source, installable payload and inbox preference | BeamNG and installer |
| `rubinho_recorder.py`, `manager/` | Import, sharing, optional desktop controls and updates | Desktop |
| `installer/` | Windows release and cross-platform native mod installation | Desktop or Deck |
| `web/`, `dashboard/` | Public archive and local viewer | Server and desktop |
| `shared/`, `tracks/`, `beamng/` | Shared formats and metrics, GP profile and game integration | Libraries |
| `experiments/` | Optional optimizer, research dependencies, plans, evidence and its own tests | Separate research workspace |

`lapRec.lua` is copied by hand to `<BeamNG user folder>/lua/ge/extensions/` and loaded with `extensions.load('<name>')` from the in-game console. `ai_lap.py` does not need that for `lapLab.lua`: it sends the repo copy to the game with the MCP `run_lua` tool and loads it through `package.preload`. The repo copy is the source of truth, so edit it here.

## Running and checking

- Run the recorder: `python record_lap.py` (options: `--port`, `--dir`, `--min-lap`).
- Time the game's AI: `python ai_lap.py` (options in `README.md`). It needs the game in **single player** on the level where the lap was recorded, with **Enable MCP server** on.
- Run `python -B -m unittest discover -s tests -v`. There is no build step or Python package to install. Do not add third-party dependencies to `record_lap.py`.
- Without the game running, you can still check the Python logic. Feed `LapRecorder.add(packet, now)` simulated packets, or check that it imports with `python -B -c "import record_lap"`. The `-B` keeps `__pycache__` out of the repo, including the source bundles sent to the Deck.
- `lapRec.lua` has a self-test that does not touch the car or write files. Run `lapRec.selfTest()` in the in-game console.
- The offline launch queue test uses LuaJIT, lua5.1 or a Lua 5.1 shared library selected via `LUA51_DLL`. It stubs the game and skips if no VM is provided. Never claim a Lua change works without having run it in BeamNG.
- Run the optional study suite separately with `python -B -m unittest discover -s experiments/tests -v`. See [experiments/README.md](experiments/README.md). Keep its code, results and build tools out of the product dependency graph.

- Never replace a mounted `RubinhoRecorder.zip`. BeamNG 0.41 can read a missing `appData` in `ui/apps.lua` during a live ZIP replacement. Preserve the final process check before writing on Windows and Proton. Verification is read-only and works with the game open.

## Steam Deck

- Keep the native mod working on the Deck as well as on Windows. Use the Deck as a separate single-player bench while the PC is in use. Leave the PC game and its MCP endpoint alone until the maintainer releases it. Use the trusted SSH destination and identity in [BENCHES.md](experiments/BENCHES.md#setup). Run the bench on the Deck itself against loopback. Keep jobs and test output in a dedicated subdirectory of `~/rubinho-bench/`.
- For a mod change, copy the matching `beamng/`, `shared/`, `tracks/`, `recorder/` and `installer/` source files, including `beamng/lapLab.lua`, the calibration JSON and the four mod assets. Do not copy a map ZIP or a key. On SteamOS run `python3 -B -m installer --install` and `python3 -B -m installer --verify` from that checkout. See the [Proton paths and checks](README.md#steam-deck). Preserve the installed course, other mods, control bindings, profiles and saved laps.
- Verify the installed extension in BeamNG, with the manager closed, on Gheo Interlagos. Check the forward crossings, native JSON, matching setup and photo, then the manager import. For unattended tests use the same commands as the HUD and keep the recordings private. The native recorder requires neither MCP nor Python during a drive. Use MCP only in single player for a controlled test or the AI bench. Check the game build, map, selected car and idle state first. Keep the two timed laps and extra route lap for the default bench. Report exactly what ran on each machine.

## Data formats

The producers write **different** JSON shapes. Check which one you are reading before you write code that loads laps.

- `record_lap.py` (the files in `laps/`): `{"info": {time_s, distance_m, top_speed_kmh, points}, "path": [{x, y, z, t, v}, ...]}`. Only the first point also has `dir` and `up`, which the game's AI uses to place the car.
- `lapRec.lua`: flat `{level, vehicle, time, length, sense, damage, points: [{x, y, z, dx, dy, v, t}, ...]}`, saved under `/lapLab/laps/` in the BeamNG user folder, not in this repo's `laps/`.
- `lapLab.lua` `saveTrace`: `{label, laps, trace: [{x, y, z, v, t}, ...]}`.
- `ai_lap.py` (`ai_runs/`): `{date, label, mode, level, vehicle, lap_file, recorded_lap_s, gearbox, launch, settings: {laps, aggression, racing}, laps_s, rolling_lap_s, script_points, route_length_m, top_speed_kmh, damage, telemetry, target, measurement}`. Older files lack launch diagnostics. `mode` is always `"lap"`. The two oldest files have no `mode`: they are runs of the removed `road` mode (`route_nodes` instead of `script_points`). Files without `gearbox` were not forced to `realistic`, so do not compare them with newer runs without saying so. `laps_s[0]` starts almost from standstill; the last lap is the rolling one.

Units in files: position in meters, `t` in seconds from the start of the lap, `v` in m/s. The only km/h value is `top_speed_kmh`. BeamNG coordinates have **z up**; `dx`, `dy` are unit vectors on the ground plane.

If you change the format of a file that `record_lap.py` writes, update the "File format" section of `README.md` in the same change.

## Conventions

- Python: standard library only. Tunable values are module-level constants at the top, each with a comment that gives the unit. Keep the class and function split of `record_lap.py` (`parse_packet`, `LapRecorder`, `main`), where `LapRecorder` does no I/O and takes the clock as an argument so it can be tested with fake data.
- Lua: module table `M` returned at the end, `local` for everything that is not exported, 2-space indent. Constants at the top. Section dividers look like `---------------------------------------------------------------- name`.
- Comments say why, not what. Keep them short and in English.
- Keep console and in-game messages short and in English.

## Things that are easy to get wrong

- **Lap time in `record_lap.py` is wall-clock time** (`time.perf_counter`), minus any gap longer than `PAUSE_GAP`. Slow motion breaks it. `lapRec.lua` and `lapLab.lua` use simulation time (`dtSim`) instead, so the numbers from the two are not directly comparable.
- **MotionSim invents its own finish line** near where the driver started. The native recorder and default human telemetry use the GP gate from `tracks/interlagos.py`. The AI bench times the crossing at the first script point. Keep these timing references distinct.
- A jump in position (reset or teleport) must discard the current lap in both recorders. Keep that behavior when you change the lap logic.
- The MotionSim packet is `"BNG1"` plus 21 little-endian floats (`PACKET` in `record_lap.py`). A packet with the wrong size, wrong magic or a non-finite value is dropped silently.
- `BeamNGpy` is not expected to connect to the Steam 0.41 build, because it has no `techCore` module. The plan for controlling the AI from Python is the game's own MCP server (**Options → Advanced → Enable MCP server**). Do not build on `beamngpy`.
- **The map's roads point the opposite way to the recorded laps, and the map is the one that is wrong.** Every link on Gheo Interlagos is one-way, against the real racing direction, which is the direction the laps in `laps/` were driven (confirmed by the maintainer). Do not use `lapLab.lua`'s `pathNoUturn` for this map: it treats the links as the only legal direction.
- **BeamMP turns the MCP server off while you are connected to a server.** Its `MPVehicleGE.lua` wraps `extensions.mcp_server.onUpdate` and only calls it outside multiplayer sessions, so the port still listens but never answers. Use single player. Do not try to get around this: the MCP tools (`run_lua`, `set_position`, `spawn`, ...) are exactly what BeamMP blocks on shared servers.
- **`ai_lap.py` must not send speeds to the AI.** The point is to give the AI the recorded line and let it choose how fast to drive it. A `v` on a script point forces the AI to that speed there (`ai.lua`: `n1.speed = n1.manSpeed or ...`), and `ai.startFollowing` either replays a file without `v` by time or forces the speeds of a file with `v`. `lapLab.lua` calls `ai.driveUsingPath{script = ...}` with points that have only `x, y, z` (plus `dir` and `up` on the first one).
- **Save the player mode and hold throttle before starting the AI.** For scripts, `ai.driveUsingPath` sets AI mode to manual and queues placement. The later vehicle reset can select Arcade and reset ignition. Wait for the reset, position and speed checks. Request Realistic only on a mismatch during preparation, then confirm the effective mode, running engine and gear before release. Never set the mode during driving. Abort on a mismatch. Preserve the game's restoration on disable or stop and release the throttle filter on cancellation. See [LAUNCH.md](LAUNCH.md).
- **Gear selection is separate from gearbox mode.** The rally manual uses the existing clutch assistant and RPM-based `shiftToGearIndex` requests. The RS DCT selects D and shifts itself. Do not press Q or send target speeds. Keep preparation in the standing lap and retain the extra AI lap.
- **The AI brakes to a stop at the end of its route.** `lapLab.lua` therefore gives the AI one lap more than `opts.laps`, which is the number of timed laps. Without that, the last timed lap would end while the car is braking.

## Git

- Commit completed changes for the current task by default, without asking for confirmation. Leave unrelated changes out of the commit.
- `laps/*.json` are about 270 KB each. Do not add more laps or edit existing ones as a side effect of another change.
