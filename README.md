# Rubinho

A project to improve the BeamNG.drive AI until it can drive a good lap of a track. The chosen track is **Hirochi Raceway**.

The first piece is `record_lap.py`, a lap recorder that saves your laps to files Python can read directly.

## Status

- [x] Lap recorder, tested with simulated laps
- [ ] Test the recorder with the real game
- [ ] Record a good lap at Hirochi
- [ ] Script that makes the AI follow the recorded lap
- [ ] Improve the racing line and speed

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

## Next step: the AI

BeamNGpy is not expected to connect to the Steam release of version 0.41, because that release does not include the `techCore` module. The plan is to use the **game's own MCP server**, turned on in **Options → Advanced → Enable MCP server**. Through it, Python can send the lap and call `ai.startFollowing(...)` on the car.
