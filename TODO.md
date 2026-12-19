# TODO

Known problems and open work, most important first. Tick an item when it is fixed and say how in the commit.
Items marked **measuring** change how a lap is measured, so say so in the commit and in the README
(`AGENTS.md`: results are only comparable if every run is measured the same way).

## High priority

- [ ] **Run `ai_lap.py` in the real game** (checking). It makes the AI drive the recorded points, with its own speeds,
  through `ai.driveUsingPath{script = ...}`. That, the `setScript` / lap-distance changes in `lapLab.lua` and the
  gearbox change below have not been verified in the real game (the Python side was run against a mock MCP server;
  Lua cannot be run outside the game). On the first live run, check:
  - the car is put on the first point facing along the lap (the game does it from `dir` and `up`);
  - the AI drives at its own speeds (none are sent) and stays on the recorded line; how far its lap time is from the
    recorded one, and whether it cuts corners or leaves the line anywhere;
  - lap 1 ends at the second crossing of the line, not at the first one right after the start (the car stands a
    little behind the first point, so it crosses the line almost at once; `MIN_LAP_FRACTION` is meant to skip that);
  - **the gearbox is in `realistic` for the whole run, and the car still shifts** (**measuring**). `lapLab.start` now
    forces `realistic` for every run (it used to force `arcade`), after saving the player's mode. The game's AI has no
    gear-changing code, and an earlier note said a manual car then stays in one gear at the rev limiter. If the car
    does not shift, say so before trusting any lap time. Also check that `ai_runs/*.json` says `"gearbox": "realistic"`
    and that the player's own mode is back after the run;
  - the 3 m spacing and the 35 m line (`SCRIPT_SPACING`, `GATE_HALF_WIDTH`) are fine on the real track.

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

- [ ] **AI and human laps cannot be compared section by section** (measuring). Depends on the item above. Once both
  use the same line, compare the speed and the time at each distance along the lap, not only the total.

- [ ] **Run-to-run spread of the AI is unknown.** There is no run to measure it on yet: the runs in `ai_runs/`
  were made before the `road` mode was removed and the gearbox fixed to `realistic`. Run
  `ai_lap.py` several times with the same settings and note how much the time varies. Without that, a gain of a
  second from a change cannot be told apart from noise.

## Medium priority

- [ ] **`record_lap.py` lap time is wall-clock time** (measuring). `lapLab.lua` and `ai_lap.py` use simulation
  time, so slow motion breaks the recorder and the two numbers are not directly comparable. The game log shows the
  MotionSim protocol running at 200 Hz, so counting packets may give simulation time. Check it before relying on it.

- [ ] **`ai_lap.py` does not save the AI's trajectory.** `lapLab.saveTrace` exists but is never called, so a run
  keeps only its times. Comparing racing lines with a human lap needs the path and speed of the AI too.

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

- [ ] **Tests are not in the repo.** The simulated-game test (LuaJIT with stubs for the game, a mock MCP server and
  the real `lapLab.lua` and `ai_lap.py`, 23 checks) lives only in a temporary folder. Put it in `tests/`. It needs
  the third-party package `lupa`, so keep it out of the scripts themselves, which stay standard-library only.

- [ ] **README is out of date in places.** It does not describe `lapRec.lua` and `lapLab.lua` or how to load them.
  Its status list still shows "Test the recorder with the real game" as open, although the laps in `laps/` come
  from the real game.

- [ ] **Decide what to commit from `ai_runs/`.** `laps/` is committed on purpose. Results of AI runs are small, and
  they are the baseline the next experiments are compared with.

- [ ] **No `.gitignore`.** `__pycache__/` ends up in the repo whenever a script is imported without `python -B`.

## Questions for the maintainer

- Is aggression `0.9` with racing mode on the right baseline for the AI, or should the baseline be the AI's
  defaults?
