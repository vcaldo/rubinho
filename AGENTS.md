# AGENTS.md

Guidance for AI coding agents working in this repository. See `README.md` for the user-facing docs.

## Project

Rubinho is a framework for experimenting with lap data. The loop it is meant to support:

1. Take a lap of **Gheo Interlagos** (the chosen track) as lap data.
2. Try an improvement to that data, such as a different racing line or speed profile.
3. Have the BeamNG.drive AI drive the modified lap.
4. Measure the result and compare it with the baseline, to see whether the change actually improved the lap.

Keep this in mind when you design anything here: the point is to run many small experiments and compare them, not to hand-tune one lap. Results are only comparable if every run is measured the same way (lap time, damage, top speed), so do not change how a run is measured without saying so.

Where things stand: lap recording (`record_lap.py`, `lapRec.lua`) and an AI test bench that runs the AI and times its laps (`lapLab.lua`) are implemented, and `ai_lap.py` drives that bench through the game's MCP server. Its `road` mode (the AI picks its own line on the roads of the recorded lap) was run once in the real game, on Gheo Interlagos. Its `lap` mode (the AI drives the recorded points, with its own speeds, through `ai.driveUsingPath{script = ...}`) has only run against a simulated game. Feeding modified lap data to the AI, and comparing runs automatically, are not built yet.

Target: BeamNG.drive 0.41 (Steam release), Windows, Python 3 with the standard library only.

## Language

- Everything written to files is in **English**: `README.md`, this file, code comments, docstrings, log and console messages, commit messages.
- Chat replies to the maintainer are in Brazilian Portuguese.

## Layout

| Path | What it is | Runs where |
|---|---|---|
| `record_lap.py` | Lap recorder. Reads the game's MotionSim UDP telemetry (`127.0.0.1:4444`) and saves one JSON file per lap | Outside the game, on the PC |
| `lapRec.lua` | Lap recorder as a GE extension. Uses the `hr_start` map node (Hirochi Raceway only) as the finish line | Inside the game |
| `lapLab.lua` | Lab for the game's AI: builds the lap route from waypoints (a Hirochi preset) or from a list of road nodes (`setRoute`), places the car, starts `ai.driveUsingPath`, times laps, records the trajectory | Inside the game |
| `ai_lap.py` | Drives `lapLab.lua` through the game's MCP server: feeds a recorded lap to the AI (`--mode lap`: its points, not its speeds; `--mode road`: the road nodes it follows), runs the AI for two timed laps (the second one rolling) and saves the result | Outside the game, on the PC |
| `ai_runs/` | Results written by `ai_lap.py`, one JSON file per run | Data |
| `laps/` | Recorded laps (JSON), committed on purpose. Do not delete or regenerate them | Data |
| `TODO.md` | Known problems and open work, most important first. Read it before changing how laps are recorded or measured | Docs |

`lapRec.lua` is copied by hand to `<BeamNG user folder>/lua/ge/extensions/` and loaded with `extensions.load('<name>')` from the in-game console. `ai_lap.py` does not need that for `lapLab.lua`: it sends the repo copy to the game with the MCP `run_lua` tool and loads it through `package.preload`. The repo copy is the source of truth, so edit it here. `README.md` documents `ai_lap.py` but not the Lua files yet.

## Running and checking

- Run the recorder: `python record_lap.py` (options: `--port`, `--dir`, `--min-lap`).
- Time the game's AI: `python ai_lap.py` (options in `README.md`). It needs the game in **single player** on the level where the lap was recorded, with **Enable MCP server** on.
- There is no build step, no package to install and no test suite committed. Do not add third-party dependencies to `record_lap.py`.
- Without the game running, you can still check the Python logic. Feed `LapRecorder.add(packet, now)` simulated packets, or check that it imports with `python -B -c "import record_lap"`. The `-B` keeps `__pycache__` out of the repo, which has no `.gitignore`.
- `lapRec.lua` has a self-test that does not touch the car or write files. Run `lapRec.selfTest()` in the in-game console.
- Lua cannot be run outside the game, so say so when you change it. Never claim a Lua change works without having run it in BeamNG.

## Data formats

The producers write **different** JSON shapes. Check which one you are reading before you write code that loads laps.

- `record_lap.py` (the files in `laps/`): `{"info": {time_s, distance_m, top_speed_kmh, points}, "path": [{x, y, z, t, v}, ...]}`. Only the first point also has `dir` and `up`, which the game's AI uses to place the car.
- `lapRec.lua`: flat `{level, vehicle, time, length, sense, damage, points: [{x, y, z, dx, dy, v, t}, ...]}`, saved under `/lapLab/laps/` in the BeamNG user folder, not in this repo's `laps/`.
- `lapLab.lua` `saveTrace`: `{label, laps, trace: [{x, y, z, v, t}, ...]}`.
- `ai_lap.py` (`ai_runs/`): `{date, label, mode, level, vehicle, lap_file, recorded_lap_s, settings: {laps, aggression, racing}, laps_s, rolling_lap_s, route_nodes (road mode) or script_points (lap mode), route_length_m, top_speed_kmh, damage}`. Files written before `mode` existed are `road` runs. `laps_s[0]` starts almost from standstill; the last lap is the rolling one.

Units in files: position in meters, `t` in seconds from the start of the lap, `v` in m/s. The only km/h value is `top_speed_kmh`. BeamNG coordinates have **z up**; `dx`, `dy` are unit vectors on the ground plane.

If you change the format of a file that `record_lap.py` writes, update the "File format" section of `README.md` in the same change.

## Conventions

- Python: standard library only. Tunable values are module-level constants at the top, each with a comment that gives the unit. Keep the class and function split of `record_lap.py` (`parse_packet`, `LapRecorder`, `main`), where `LapRecorder` does no I/O and takes the clock as an argument so it can be tested with fake data.
- Lua: module table `M` returned at the end, `local` for everything that is not exported, 2-space indent. Constants at the top. Section dividers look like `---------------------------------------------------------------- name`.
- Comments say why, not what. Keep them short and in English.
- Keep console and in-game messages short and in English.

## Things that are easy to get wrong

- **Lap time in `record_lap.py` is wall-clock time** (`time.perf_counter`), minus any gap longer than `PAUSE_GAP`. Slow motion breaks it. `lapRec.lua` and `lapLab.lua` use simulation time (`dtSim`) instead, so the numbers from the two are not directly comparable.
- **The Python recorder invents its own finish line** on the first lap (near where the driver started). It is not the circuit's official line. The Lua recorders use the map's real nodes.
- A jump in position (reset or teleport) must discard the current lap in both recorders. Keep that behavior when you change the lap logic.
- The MotionSim packet is `"BNG1"` plus 21 little-endian floats (`PACKET` in `record_lap.py`). A packet with the wrong size, wrong magic or a non-finite value is dropped silently.
- `BeamNGpy` is not expected to connect to the Steam 0.41 build, because it has no `techCore` module. The plan for controlling the AI from Python is the game's own MCP server (**Options → Advanced → Enable MCP server**). Do not build on `beamngpy`.
- **Match a recorded lap to the road network by road segment, not by nearest node.** AI road nodes can be 200 m apart, and the pit lane, kart track and main straight run side by side on Gheo Interlagos. Nearest-node matching gave a route 25% longer than the lap. `route_from_lap` in `ai_lap.py` runs Viterbi over directed road segments and the result is checked against the lap (4326 m of route for a 4247 m lap, every lap point within 10 m of it).
- **The map's roads point the opposite way to the recorded laps, and the map is the one that is wrong.** Every link on Gheo Interlagos is one-way, against the real racing direction, which is the direction the laps in `laps/` were driven (confirmed by the maintainer). The game's pathfinder ignores that unless `driveInLane` is on, and `ai.driveUsingPath{path = ...}` follows the node list as given, so the AI drives the lap's direction. Do not use `lapLab.lua`'s `pathNoUturn` for this map: it treats the links as the only legal direction.
- **BeamMP turns the MCP server off while you are connected to a server.** Its `MPVehicleGE.lua` wraps `extensions.mcp_server.onUpdate` and only calls it outside multiplayer sessions, so the port still listens but never answers. Use single player. Do not try to get around this: the MCP tools (`run_lua`, `set_position`, `spawn`, ...) are exactly what BeamMP blocks on shared servers.
- **Lap mode must not send speeds to the AI.** The point of it is to give the AI the recorded line and let it choose how fast to drive it. A `v` on a script point forces the AI to that speed there (`ai.lua`: `n1.speed = n1.manSpeed or ...`), and `ai.startFollowing` either replays a file without `v` by time or forces the speeds of a file with `v`. `lapLab.lua` calls `ai.driveUsingPath{script = ...}` with points that have only `x, y, z` (plus `dir` and `up` on the first one).
- **A manual car needs the gearbox in `arcade` for the AI to shift.** The AI does not shift a gearbox in `realistic` mode (the player's Q key, `toggleShifterMode`, switches between the two): the car stays in the gear it is in, at the rev limiter. The game's `ai.setMode` puts the gearbox in `arcade` for node routes and restores the player's mode when the AI stops, but `ai.driveUsingPath{script = ...}` does not go through it, so `lapLab.start` does the same for script routes (`ai.saveGearboxMode()` then `setGearboxMode('arcade')`). Do not press Q during a run: nothing puts the mode back.
- **The AI brakes to a stop at the end of its route.** `lapLab.lua` therefore gives the AI one lap more than `opts.laps`, which is the number of timed laps. Without that, the last timed lap would end while the car is braking.

## Git

- Do not commit unless asked.
- `laps/*.json` are about 270 KB each. Do not add more laps or edit existing ones as a side effect of another change.
