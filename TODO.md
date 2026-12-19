# TODO

Known problems and open work, most important first. Tick an item when it is fixed and say how in the commit.
Items marked **measuring** change how a lap is measured, so say so in the commit and in the README
(`AGENTS.md`: results are only comparable if every run is measured the same way).

## High priority

- [x] **Run `ai_lap.py` in the real game** (measuring). The first verified Realistic baseline used the
  Sunburst RS DCT. See [the telemetry notes](dashboard/README.md) for the original measurements.
- [x] **Launch the rally manual in Realistic**. Placement reset the ignition and selected Arcade.
  Hold throttle through reset, confirm engine and gear, then shift the manual with the clutch assistant.
  [Launch checks](LAUNCH.md) include the simulation timestamps and results. The standing clock still
  includes preparation.
- [ ] **Complete a human wheel recording** in single player with `record_telemetry.py`. Arming and stopping
  worked in BeamNG. Compare wheel contacts on the rolling lap with the AI validation examples.
- [ ] **Check the white line estimate** against visible tyre edges in more corners, including the pit
  split and merge, and measure the error before tightening the 0.35 m allowance.

- [ ] **`record_lap.py` invents the finish line and the first point of the lap** (measuring)
  - **What happens.** The script does not know where the circuit starts. It waits until the car passes near
    a place it has already been, then puts the finish line on a recorded point of the *first pass*, about 30 m
    ahead (`2 * MATCH_RADIUS` in `LapRecorder.add`). The line is wherever the driver happened to be.
  - **Evidence.** `laps/lap_20261219_143104.json` starts at (-483.9, -264.0) at 18 m/s, an arbitrary spot on the
    straight. The next lap starts at the interpolated crossing of that invented line, at (-485.5, -264.5).
  - **Where the line really is.** In both laps in `laps/` the line is 30.3 to 30.4 m after the level's **Grid
    Start** (the pole position, quick travel point "Grid Start"), straight along the main straight (0.1 and 0.5
    degrees off the lap's direction). Recording began at the Grid Start, the game's default spawn here, and the
    line goes 30 m past the place the car first passed again. Grid Start is the spawn sphere `SpawnSphere_Line`
    at (-492.894, -235.073, 135.791), in `levels/Gheo_Interlagos/main/MissionGroup/PlayerDropPoints/` of
    `mods/Gheo_Interlagos.zip` (the rotation matrix there was not used: it is unclear which axis is forward).
    So the line in `laps/` is not random, but it only holds if recording starts at the Grid Start.
  - **Decision (maintainer).** This is not fixed yet. `ai_lap.py` times the AI between two crossings of
    the same line the recorded lap was timed on, so the two times are comparable as they are. Use the Grid Start as
    the official start only if the real runs show a precision problem measuring a lap. How to tell:
    repeat the same run a few times to get the run-to-run spread, and run the same lap with the loop rotated to
    start somewhere else: the rolling lap should not change by more than the spread.
  - **Why it matters.**
    - The line changes every time the script is restarted or the car is reset, so laps from different sessions
      start at different places on the track and cannot be lined up point by point.
    - The first lap of a session is rebuilt from the first pass and starts mid-speed, so it is not a clean lap.
  - **Fix.** Use one finish line that belongs to the track, shared by the recorder and `ai_lap.py`: a line
    (position and direction) per level, stored in a small file in the repo or taken from a fixed map node as
    `lapRec.lua` does on Hirochi. `record_lap.py` should cut every lap exactly on that line and drop the partial
    first pass instead of saving it as a lap.
  - **Do not** rewrite or delete the existing files in `laps/`: they are committed on purpose. Mark new files as
    recorded with the fixed line, for example with a field in `info`.

- [x] **Align AI and human laps by section.** The dashboard projects samples onto a common
  reference and interpolates section times for matching clocks. Use `record_telemetry.py` for human simulation time.

- [ ] **Run-to-run spread of the AI is unknown.** The dashboard has one original-line DCT baseline and one
  intentional runoff experiment. Repeat `ai_lap.py` several times with the same settings and note how much the time varies. Without that, a gain of a
  second from a change cannot be told apart from noise.

## Medium priority

- [ ] **`record_lap.py` lap time is wall-clock time** (measuring). `lapLab.lua` and `ai_lap.py` use simulation
  time, so slow motion breaks the recorder and the two numbers are not directly comparable. The game log shows the
  MotionSim protocol running at 200 Hz, so counting packets may give simulation time. Check it before relying on it.

- [x] **Save the AI trajectory.** Each result links to timed laps and a separate target file.

- [ ] **Paths of `ai_lap.py` never run in the real game:** Ctrl+C, `--timeout`, `--laps 3` or more, `--no-racing`,
  `--lap` with the other recorded lap, and the game's Lua being reloaded in the middle of a run. They are only
  tested against a simulated game.

- [ ] **`lapRec.lua` only works on Hirochi Raceway.** It looks for the `hr_start` node, so on Interlagos
  `lapRec.arm()` says the finish line was not found. Move it to the shared finish line, or delete it if
  `record_lap.py` replaces it.

- [ ] **`lapLab.lua` still carries the Hirochi preset** (`WAYPOINTS`, `buildRoute`, `buildRouteNoUturn`,
  `pathNoUturn`). It does not work on Interlagos: `pathNoUturn` treats the map's one-way links as the only legal
  direction, and on this map they point against the real racing direction (a bug in the map). `ai_lap.py` uses
  `setScript` instead. Remove the preset or make it optional.

## Low priority

- [ ] **`lapLab.lua` does not interpolate the lap time at the finish line** (measuring). A lap ends in the frame
  where the car is first seen past the line, so each lap time is off by up to one frame (about 16 ms at 60 fps, which
  is 0.8 m at 180 km/h). `lapRec.lua` already interpolates inside the frame; do the same here.

- [ ] **Add a full game simulation to the existing Python tests.** The simulated-game test (LuaJIT with stubs for the game, a mock MCP server and
  the real `lapLab.lua` and `ai_lap.py`, 23 checks) lives only in a temporary folder. Put it in `tests/`. It needs
  the third-party package `lupa`, so keep it out of the scripts themselves, which stay standard-library only.

- [ ] **Document standalone Lua use** of the Hirochi recorder and preset.

- [ ] **Decide what to commit from `ai_runs/`.** `laps/` is committed on purpose. Results of AI runs are small, and
  they are the baseline the next experiments are compared with.

- [ ] **No `.gitignore`.** `__pycache__/` ends up in the repo whenever a script is imported without `python -B`.

## Questions for the maintainer

- Is aggression `0.9` with racing mode on the right baseline for the AI, or should the baseline be the AI's
  defaults?
