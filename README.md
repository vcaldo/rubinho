# Rubinho

A framework for trying improvements to lap data and seeing whether the BeamNG.drive AI drives them better. The idea is a loop: take a recorded lap, change it, have the AI drive the modified lap, and compare the result with the baseline. The chosen track is **Gheo Interlagos**.

The first piece is `record_lap.py`, a lap recorder that saves your laps to files Python can read directly.

## Status

- [x] Lap recorder, tested with simulated laps
- [ ] Test the recorder with the real game
- [ ] Record a good lap at Interlagos, to use as the baseline
- [x] Script that times the game's AI over two laps (`ai_lap.py`)
- [ ] Test `ai_lap.py` with the real game (it is being checked, see `TODO.md`)
- [ ] Script that makes the AI follow a recorded lap
- [ ] Framework to try improvements to the lap data (racing line, speed) and compare each run with the baseline

## Requirements

- BeamNG.drive. The telemetry format was checked against version 0.41.
- Python 3. No packages to install.

## Recording a lap

1. In the game, open **Options → Protocols** and turn on **MotionSim UDP protocol**. Leave the address at `127.0.0.1` and the port at `4444`.
2. In this folder, run:

   ```powershell
   python record_lap.py
   ```

3. Drive. When the script prints `Receiving data from the car`, it is working.
4. When you pass the same point on the track again, the lap is complete and is saved to `laps/`.
5. Press **Ctrl+C** to stop.

The script finds the finish line by itself on the first lap, near where you started driving on the track. It is not the circuit's official line, but it stays in the same place until the car is reset or the script is closed. Lap times within that period can be compared with each other.

### Options

| Option | Default | Purpose |
|---|---|---|
| `--port` | `4444` | Port set in the game |
| `--dir` | `laps/` next to the script | Where laps are saved |
| `--min-lap` | `500` | Shortest lap accepted, in meters |

## File format

Each lap is saved as `lap_YYYYMMDD_HHMMSS.json`:

```json
{
  "info": {"time_s": 83.412, "distance_m": 2667.0, "top_speed_kmh": 201.3, "points": 2480},
  "path": [
    {"x": 0.0, "y": 0.0, "z": 0.0, "t": 0.0, "v": 41.2, "dir": {}, "up": {}},
    {"x": 0.9, "y": 0.5, "z": 0.0, "t": 0.0243, "v": 41.3}
  ]
}
```

The numbers above are only an example.

| Field | Meaning |
|---|---|
| `time_s` | Lap time, in seconds |
| `distance_m` | Lap length, in meters |
| `top_speed_kmh` | Top speed, in km/h |
| `points` | Number of points in `path` |
| `x`, `y`, `z` | Position on the map, in meters |
| `t` | Time since the start of the lap, in seconds |
| `v` | Speed, in m/s |
| `dir`, `up` | First point only: the car's forward and up directions (`x`, `y`, `z`) |

To load a lap in Python:

```python
import json

with open("laps/FILE_NAME.json") as f:
    lap = json.load(f)

print(lap["info"])
points = lap["path"]
```

## Things to watch for

- **Resetting or teleporting** discards the current lap, and the script finds a new finish line.
- **Slow motion breaks the lap time**, because time is measured with the PC clock. Pausing the game is fine.
- **Port already in use:** another program is using 4444. Change the port in the game and pass the same number to `--port`.
- **Online races:** this should work, because BeamMP and BeamJoy do not touch this telemetry, but it has not been tested yet.

## Alternative: the in-game recorder

In single player you can use the game's own recorder: **F11 → Window → Gameplay → Script AI Manager**. Its files are saved in `%LOCALAPPDATA%\BeamNG\BeamNG.drive\current\replays\scriptai\tracks`.

| | `record_lap.py` | F11 menu |
|---|---|---|
| Speed in the file | Yes | No |
| Laps | One file per lap | Everything in one file |
| Points in the JSON | `["path"]` | `["recording"]["path"]` |

## Timing the game's AI

`ai_lap.py` drives a car around the circuit with the game's own AI and records its lap times. It talks to the game through its **MCP server**, so no mod is needed. (BeamNGpy is not expected to connect to the Steam release of version 0.41, because that release does not include the `techCore` module.)

The lap to drive is one you recorded with `record_lap.py`: by default the fastest one in `laps/`, or another one with `--lap`. The AI drives **the recorded line** and chooses its own speeds. The script sends only the lap's points (one every 3 m, as `x, y, z`, plus the car's direction at the first one) and the game's AI follows them with `ai.driveUsingPath{script = ...}`. The recorded speeds are **not** sent, because a speed on a point forces the AI to that speed there. This is what the experiment loop needs: change the points (a different line) and the AI drives that line as it would drive any road. Each point becomes a road node as wide as the car. The game puts the car on the lap's first point, standing still, and the finish line is across that point, so the time is directly comparable with the recorded lap.

The car's gearbox is put in **`realistic`** for every run, whatever mode you had, so runs do not depend on your setting. The game restores your mode when the AI stops. Do not press **Q** during a run. The game's AI has no gear-changing code of its own, so check that the car you use shifts in this mode (see `TODO.md`).

`ai.startFollowing` is not used, on purpose. With a file that has no speeds (like the F11 recorder's) it plays the recording back by time, like a ghost car. With speeds it forces the AI to them. `ai_lap.py` calls `ai.driveUsingPath{script = ...}` instead, which leaves the speeds to the AI.

1. In the game, turn on **Options → Advanced → Enable MCP server**, start **single player** on the level where the lap was recorded and spawn a car. **Do not join a BeamMP server:** BeamMP turns the MCP server off on purpose during online sessions, so the port stays open but the game never answers.
2. In this folder, run:

   ```powershell
   python ai_lap.py
   ```

3. The script starts the AI. Lap 1 starts from standstill. **Lap 2 is a rolling lap, and it is the result.** The AI is given one extra lap so that lap 2 ends at racing speed; afterwards the car is braked to a stop and the result is saved to `ai_runs/`. Ctrl+C stops the AI.

The finish line is across the lap's first point, along its direction (35 m wide).

The script sends `lapLab.lua` to the game with the `run_lua` tool, so the game always runs the copy in this folder and nothing is installed in the game's folders. Lap times use the game's own clock (simulation time), so they do not depend on the PC clock like `record_lap.py` does.

| Option | Default | Purpose |
|---|---|---|
| `--lap` | fastest in `laps/` | Recorded lap to drive |
| `--smooth-seam` | off | Smooth the last 60 m of a finish straight into the first segment |
| `--seam-radius-scale FACTOR` | off | Increase the AI point radius at the line by a factor greater than 1, tapering over 60 m on each side |
| `--laps` | `2` | Laps to time; the last one is the result (at least 2) |
| `--aggression` | `0.9` | AI aggression, from `0.3` (calm) to `1` (limit of traction) |
| `--no-racing` | off | Turn the AI's racing mode off |
| `--label` | empty | Note saved with the result |
| `--dir` | `ai_runs/` next to the script | Where results are saved |
| `--port` | `29292` | The game's MCP port |
| `--timeout` | `900` | Give up after this many seconds |
| `--request-timeout` | `20` | Seconds to wait for each answer from the game |

Each run is saved as `ai_YYYYMMDD_HHMMSS.json`:

```json
{
  "date": "2026-12-19T15:14:19", "label": "", "mode": "lap", "level": "gheo_interlagos", "vehicle": "sunburst2",
  "lap_file": "lap_20261219_143312.json", "recorded_lap_s": 127.895, "gearbox": "realistic",
  "settings": {"laps": 2, "aggression": 0.9, "racing": true},
  "laps_s": [143.5, 137.4], "rolling_lap_s": 137.4,
  "script_points": 1248, "route_length_m": 4246.7, "top_speed_kmh": 180.3, "damage": 0
}
```

The numbers above are only an example. `route_length_m` is the length of the straight lines between the points, so it differs a little from the recorded lap's `distance_m`. The script stops if the car is more than 1000 m from the lap: it was probably driven on another level. `mode` is always `lap`. Files in `ai_runs/` without `gearbox` were written before the gearbox was fixed to `realistic`, so do not compare them with newer runs without saying so. The two oldest files also have no `mode`: they come from a `road` mode that was removed (the AI drove the level's road nodes with its own line; see git history).

### Testing the join on the finish straight

The car can cross the same line at slightly different lateral positions on consecutive laps. Closing the recorded path onto its first point can then create two sharp turns on a straight. To test whether this makes the AI brake, use the same car and settings for both runs on Gheo Interlagos.

```powershell
python -B ai_lap.py --lap laps/lap_20261219_143312.json
python -B ai_lap.py --lap laps/lap_20261219_143312.json --smooth-seam
```

After thinning the points, `--smooth-seam` adjusts only lateral positions in the last 60 m on an in-memory copy. A cubic curve matches the incoming direction at the start of the adjustment and lines up the closing segment with the first segment. The first point, `dir`, `up`, elevations, point count and timing method stay the same. The AI still chooses its speeds. The option requires a straight approach within 5 degrees of the exit and rejects shifts over 2 m.

Smoothed runs have `settings.smooth_seam` set to `true` in the result. A missing field means smoothing was off. Watch the speed near both crossings and compare `rolling_lap_s` and damage. The effect on braking still needs to be checked in BeamNG. See `TODO.md` for the other live checks.

### Testing a wider radius at the line

To see whether extra lateral room reduces steering corrections or braking, compare the baseline above with this run using the same car and settings.

```powershell
python -B ai_lap.py --lap laps/lap_20261219_143312.json --seam-radius-scale 2
```

In BeamNG 0.41, the default script point radius is the vehicle's initial width in meters. A factor of 2 doubles that radius at the first point, which the AI reuses on each lap. The multiplier follows a smooth cubic curve on both sides of the line. It drops to 1.5 at 30 m and returns to the default at 60 m, measured along the route including the closing segment. Points outside that window use the game's default.

The radius option leaves the coordinates, AI speed choice and timing method unchanged. You can also combine it with `--smooth-seam` to calculate the radius along the smoothed line. Only runs with the radius option record `settings.seam_radius_scale` and `settings.seam_radius_length_m` (distance on each side). Check the effect on braking in BeamNG and compare rolling lap time and damage.

Run `python -B -m unittest discover -s tests -v` to check both experiments offline.
