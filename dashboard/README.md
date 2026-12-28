# Telemetry format and validation

Use [the quick start](../README.md#local-telemetry-dashboard) for recording and viewing. The browser only reads local files through the dashboard server. It never talks to the game.

## Recordings

Select the circuit and layout above the library. Each choice filters recordings, leaderboard entries and comparisons together. Native recordings identify their level, layout and calibrated release. GP-Strecke and Nordschleife use the same Nürburgring level and have separate results. Only legacy Interlagos recordings may omit the layout and map version. See the [course profiles](../tracks/README.md) for gates, limits and eligibility.

Select **Skip AI laps** to skip scanning the AI archive and any configured AI folder. The tab remembers this choice across refreshes. Clear it to restore the previous AI folder.

The **Track limits** badge marks a native warning or a sample showing all four tyres outside the calibrated lines. The leaderboard hides those laps before choosing each run's best. **Include exits** shows them while keeping other course checks in force. The **Exit** control only changes the events shown during inspection. Missing wheel data or calibration can prevent detection.

## Live telemetry

With the [experimental short start](../experiments/racing_line/SHORT_START.md), Live waits for the opening gate. AI lap 1 is rolling and its first sample has zero elapsed time. The archive labels short starts with their actual approach distance. The separate `approach.json` contains raw pre-gate frames through the shared entry sample and stays outside the lap list. Use `start` for the cut type and `entry.v` in m/s for the observed crossing speed when present. A run number or lap number alone says nothing about entry quality.

Start `python -B -m dashboard` in the same checkout as the recorder. Open [the dashboard](http://127.0.0.1:8765/) and select **Live**. Use one recorder at a time. The server binds to IPv4 loopback. A different HTTP port, such as `--port 8766`, needs no recorder configuration.

### Reproduce the demo

1. Run `python -B -m dashboard --demo --port 8766` and open [the demo](http://127.0.0.1:8766/). In **Recordings**, compare the two AI rolling laps, zoom in and set **Exit** to three wheels.
2. Select **Live**. The demo replays the bundled runoff example `ai_20261219_183913_142034` at 4× speed through a separate temporary cache. It needs no game and writes no recordings. It repeats after a ten-second hold. Stop the demo with Ctrl+C.
3. Check that the speed trace ends at the car's driven distance. Click a covered section of the chart to hold the map marker, sample and chart cursor. The session timer and line keep advancing. Select **Follow live**, toggle **AI target**, then zoom or pan. The camera stays put across updates. **Fit** restores the circuit.
4. The standing lap ends at **02:19.475**. The rolling lap starts at the same sample with distance and time zero. With the calibrated mod and the four-wheel threshold, inspect **Exit est. · 189 m** on lap 2. At **02:14.769** the display stops on the last timed lap and both **Open in Recordings** links appear. Opening a file explicitly selects it as A. Switching tabs normally restores the previous comparison and controls.

### Signal and storage

The recorder assigns a new session ID. An asynchronous writer publishes the current lap to `rubinho-live-<checkout key>.sqlite3` in Python's temporary directory. SQLite is part of the Python standard library. The single pending update references the accumulated samples up to a fixed index. Slow writes can coalesce updates without dropping intermediate samples. The cache holds at most 100,000 samples in the current preview and the latest 200 lap times. At the sample cap the trace stops growing and the UI reports the limit. These caps do not apply to the saved files. The latest session stays available after exit until replaced or the temporary cache is cleared.

The server reads a consistent snapshot at `GET /api/live`. The client sends `session`, `stream` and `after` (the number of samples already applied). Points have consecutive zero-based indices starting at `first`. A changed session, lap, reset, invalidated cursor or MotionSim realignment replaces the trajectory. The target is sent on session change. History has its own version. The server extends distance, projections and wheel events only for new points. A new **Exit** threshold can request an event refresh without reloading positions. Live starts with a 4,500 m distance axis and 220 km/h colour and speed scales, expanding in steps if needed.

The browser polls serially at a nominal 125 ms interval while active. It draws measured samples and extends the cached map and chart between camera or scale changes. Two seconds without fresh signal marks the preview stale. A failed HTTP request also freezes the display and triggers retries. The clock never extrapolates during a pause. A new session replaces all old lap data. Files outside the three archive patterns below, including custom output folders, have no archive link.

- **MotionSim** uses the original UDP socket, recorder clock, pause handling and retained metre-spaced points. Between points the latest packet supplies a temporary cursor. The first pass is provisional. When the recorder finds its line, Live replaces the path with the retained suffix and subtracts the retained start time. A jump discards the attempt. Ctrl+C shows the last complete lap if available for that attempt. Gear, wheel contact and limits are unavailable.
- **Telemetry** uses the recorder's MCP connection. One GE call reads `lapLab.state()` and at most 250 new samples from `lapLab.readTrace(first, count)`, with a nominal 125 ms delay between calls. The one-based, inclusive cuts set the boundaries. The final trace is still fetched independently for validation and storage. The human recorder waits for its first crossing. The first AI timestamp can exceed zero because the clock starts at the command. The target uses the actual thinned, optionally smoothed coordinates. The final cut freezes the last timed lap. Reset, teleport, vehicle change, early stop and timeout cancel the attempt.

### Check in BeamNG.drive 0.41

Use **single player**, Gheo Interlagos, Grid Start, normal racing direction. Run the server without `--demo`. Enable **Options → Advanced → Enable MCP server** for all three commands. Stay out of BeamMP. Use the same car and settings across comparisons.

To check a human recording, apply a distinct tuning change such as front brake bias without saving it manually. Start the recorder, note the printed path and finish a lap. Open the lap JSON and follow `vehicle_config_path` from the [BeamNG user folder](../README.md#save-the-car-with-a-human-recording). Check the `.pc` model, parts and the changed value in `vars`. More MotionSim laps in the same session should link to that file. Restart the recorder after changing the setup or switching cars.

| Flow | Procedure | Expected result |
| --- | --- | --- |
| Human · MotionSim | Enable **Options → Protocols → MotionSim UDP protocol** on `127.0.0.1:4444`. Start `python -B record_lap.py`. Drive a lap, pause for several seconds, resume and cross the line. Continue briefly, then press Ctrl+C. | The provisional trace realigns, paused wall time is removed and the first completed time matches the file in `laps/`. The next trace starts at the interpolated crossing. Test a reset separately and check for a clean new attempt. |
| Human · Telemetry | Run `python -B record_telemetry.py`. Cross the yellow line three times, then press Ctrl+C. Try a reset or vehicle switch on a separate attempt. | No timed samples before the first crossing. The second crossing saves lap one and starts lap two. Compare its wheels and events with `human_runs/`. Stopping discards only the partial lap. |
| AI · Telemetry | Use the Sunburst RS DCT. Run `python -B ai_lap.py --lap laps/lap_20261219_143312.json --smooth-seam`. Enable **AI target**. Do not press Q. | Verify realistic mode and a standing then rolling lap. Compare the overlay with the run's `target.json` and the times with the summary in `ai_runs/`. No third timed lap appears. |

During each check, reload the page mid-lap, switch tabs and stop and restart the HTTP server. Check continuity, the stale indicator and the final link. For a cost comparison, repeat with the same command plus `--no-live`. That disables publishing and restores the original one-second MCP delay. Measure game frame times, MCP round trips and sample-to-display latency over repeated runs before assessing the 5–10 updates/s goal. The HTTP response's `signal` is the recorder's wall-clock receipt time in seconds, independent of lap timing. It excludes any earlier game-to-recorder delay.

### Validation scope

Run `python -B -m unittest discover -s tests -v`. The Live tests use synthetic packets, scripted MCP replies, temporary output and a loopback server on an ephemeral port. They compare the same inputs with and without preview, including the saved AI target, full telemetry and summary. The browser demo is a replay.

The vehicle save was checked on BeamNG.drive 0.41.0.0.332972 in single player with a stationary Sunburst. Both recorders saved a front brake bias of 73% applied in memory while the source file still held 79%. Reopening the paths from temporary lap JSONs verified 172 part entries and all 28 tuning values. Three synthetic UDP laps shared one save. The human telemetry recorder armed in the game and used a simulated trace for the JSON check. With the same requested name the game added a suffix and preserved the first file. The original settings were restored.

In a read-only check on BeamNG.drive 0.41.0.0.332972, the game was in the background on Gheo Interlagos with a stationary car and an already stopped run containing zero samples. Two roughly six-second intervals each of ordinary and Live polling gave 30 FPS throughout, measured by changes in `Engine.Render.getFrameId()`. The two Live intervals had median MCP round trips of 8.22 and 8.18 ms. This only exercises the empty state query. The [launch checks](../LAUNCH.md) later verified Live data and archive links on real AI runs. Full display latency and the human driving checks remain unverified.

## Storage

| File | Contents |
| --- | --- |
| `laps/lap_*.json` | MotionSim `info` and `path`, plus `vehicle` and `vehicle_config_path` when saved. Wall clock with pause gaps removed. No wheel data. |
| `human_runs/human_*.json` | One complete human telemetry lap, including the original `configuration` and the session's `vehicle_config_path` when available. |
| `ai_runs/ai_*.json` | Run summary. `telemetry` lists the timed laps in order and `target` points to the script. Paths are relative to the output directory. |
| `ai_runs/<run_id>/lap_NNN.json` | Actual vehicle samples for one timed lap, including the standing start. |
| `ai_runs/<run_id>/target.json` | Array of `[x,y,z]` in metres after thinning and any smoothing. The AI closes the loop. No speed or timestamps. |

Both human recorders ask BeamNG to save the active car before capture. The game may change the filename. The recorder verifies the new file through BeamNG's virtual filesystem before using the path. With BeamMP installed in single player, the save call can lose its return value. In that case the recorder requires exactly one new `.pc` in the vehicle directory with the requested display name and matching model. Multiplayer recording through MCP remains disabled.

Use `python -B record_lap.py --no-vehicle-save` for the older MotionSim format without any MCP connection. Human wheel telemetry always requires MCP. Older files without a save link remain readable.

Human and AI wheel telemetry use `schema = "rubinho.telemetry/1"` with the following top-level fields.

| Field | Meaning |
| --- | --- |
| `level`, `vehicle`, `configuration`, `transmission`, `game` | Level ID, JBeam model, original game part configuration, gearbox device type and BeamNG build where available. |
| `vehicle_config_path` | Human recordings only. Virtual path to the session save, for example `vehicles/sunburst2/rubinho_20261219_143312_123456.pc`. The original `configuration` can refer to an earlier setup. |
| `source`, `run_id`, `lap`, `start` | `human` or `ai`, recording identifier, one-based number, `standing` or `rolling`. For AI, the ID is also the summary basename. |
| `reference`, `gate` | GP timing node ID (`001-InterlagosGPTT/startNode/5`) or input filename, plus world coordinates and forward `dir` when supplied. Use `--reference` to match a recorded gate. |
| `clock`, `units` | Simulation time and a unit map for supported fields. New files from both recorders declare the common units below. Human files additionally declare input ratios. |
| `info` | `time_s`, `distance_m` (sum of 3D sample chords), `top_speed_kmh` (largest saved speed times 3.6), `points`. |
| `path` | Samples ordered by increasing lap-local time. The first includes the actual `dir` and `up` vectors for reuse with the AI. |

An illustrative sample with one wheel shown follows. Missing material names and missing wheels mean unknown.

```json
{
  "t": 5.2, "x": -440.1, "y": -446.3, "z": 140.1, "v": 36.2,
  "gear": 3, "gearbox": "realistic",
  "wheels": {
    "FL": {
      "x": -439.1, "y": -447.0, "z": 140.3, "width": 0.225,
      "ids": [10, 4], "load": 3391, "surface": "ASPHALT", "wheelSpeed": 35.8, "steerDeg": -2.4
    }
  }
}
```

`FL`, `FR`, `RL`, `RR` are the vehicle's named front/rear, left/right wheels. Wheel XYZ is the midpoint between axle nodes `node1` and `node2` plus `obj:getPosition()` in the z-up world. This is a hub, not the tyre contact patch. Position, 3D velocity magnitude, axle nodes, tyre widths, gear, controller mode, `downForceRaw` and both `contactMaterialID` values come from the same vehicle VM call. The game reports recent physical material IDs per wheel. The recorder resolves the non-rubber side through `particles.getMaterialsParticlesTable()` when one side is rubber (4), a tyre is present, the wheel is intact and the reported load is positive. Two different surfaces under one tyre cannot be reconstructed. Short touches between samples can be missed.

## Common telemetry

Both `record_telemetry.py` and `ai_lap.py` use the same vehicle VM call and Python serializer for these fields. The dashboard and a model can compare each field directly where both recordings contain a reading. Match the vehicle and configuration for comparisons affected by hardware or assists. Use the same gate or align samples by track distance when comparing different cuts. Each sample keeps its original GE simulation timestamp and lap boundary.

The sources below are relative to the installed BeamNG.drive 0.41.0.0.332972 `lua/vehicle/` directory.

| JSON fields | Units and source |
| --- | --- |
| `x`, `y`, `z`, `v`, `t` | Z-up world position in metres, magnitude of 3D vehicle velocity in m/s and lap-local simulation seconds. |
| `throttle`, `brake`, `clutch`, `parkingbrake` | 0–1 controller outputs from `electrics.values`. `controller/vehicleController/vehicleController.lua` publishes throttle, brake and 1 minus clutch ratio (1 disengaged). `electrics.lua` publishes the processed parking brake. Measuring wheel torque or hydraulic pressure would require separate sensors. |
| `steeringApplied` | −1 full left, 0 centred, +1 full right. `electrics.values.steering_input` after input filtering, steering assistance and limits. Normalized controls are clamped to their ranges. |
| `steeringDeg` | Degrees of simulated steering wheel travel, positive right. `hydros.lua` uses steering hydro state and the vehicle's steering lock. The recorder negates `electrics.values.steering` to match input direction and requires a steering hydro. This is separate from the front tyres' steer angles. |
| `rpm`, `gear` | Engine revolutions per minute and gear index from `electrics.values.rpm` and `gearIndex` in the vehicle controller. Neutral is 0. |
| `gLong`, `gLat`, `gVert` | Vehicle axes in standard g. Positive forward, right and up respectively. See below for gravity and filtering. |
| `yawRate` | rad/s, positive right. Third return of `obj:getRollPitchYawAngularVelocity()`, also used by `controller/drivingDynamics/sensors/sensorHub.lua`. |
| `wheels.<name>.x/y/z`, `width`, `load`, `ids`, `surface` | Hub position and tyre width in metres, raw normal load in N, contact material IDs and resolved material name. |
| `wheels.<name>.wheelSpeed` | Signed circumferential speed in m/s, positive forward. `wheels.lua` uses wheel angular speed, wheel direction and radius. Slip can make this differ from vehicle speed. |
| `wheels.<name>.steerDeg` | Road wheel heading relative to the chassis in degrees, positive right. Derived from the axle nodes projected into the vehicle's forward/right plane. Includes toe and suspension movement. An unusable axle or a broken wheel leaves the angle absent. |
| `absActive`, `tcsActive` | 1 intervening, 0 inactive. The recorder uses the activity values in `electrics.values` from `wheels.lua` and `controller/esc.lua` or `controller/drivingDynamics/supervisors/tractionControl.lua`. The latter smooths the activity flag. A missing flag or an explicitly absent system (`hasABS` or `hasTCS` false) leaves the field out. |

`sensors.lua` reads `sensorX`, `sensorY` and `sensorZnonInertial` in m/s² and applies BeamNG's `newTemporalSmoothingNonLinear(7)` once per graphics update. The recorder uses **−gy2, −gx2, −gz2** divided by **9.80665 m/s²**. The first two channels exclude gravity. The third retains the vertical load including gravity. With Earth gravity and a settled car on level ground, expect approximately **(0, 0, +1) g**. Pitch, banking, bumps and sensor smoothing can affect the readings. The filters can lag a command even when samples share a timestamp.

Optional readings are sparse. Missing keys mean unavailable for that sample, including non-finite values or sensors the vehicle lacks. A zero is a valid observation, including neutral gear, a released pedal, zero wheel load or an inactive assist. The `units` map describes the format. Check individual samples for availability. Older MotionSim, human telemetry and AI telemetry files remain readable with the fields originally saved.

### Mode-specific data

- Human samples may include `throttleInput`, `brakeInput`, `clutchInput` and `parkingbrakeInput` (0 released, 1 fully pressed), and `steeringInput` (−1 left, +1 right). These are the latest accepted events from `input.state[name].val` before input smoothing, assistance and controller processing. A binding, toggle or automatic parking brake can affect the event value. The applied fields in the table are the shared comparison channels.
- AI summaries keep `launch.resetAt`, `launch.modeChange` and `launch.released` in simulation seconds from the start command. AI samples can carry `phase`, `ignition`, `engineRunning` and `selector` to explain preparation and launch. The shared RPM, gear and applied pedal values can also be inspected during that phase.

### Inspect a recording

In **Recordings → Library**, open the lap and move across the map or any of the four plots. Click a plot and press **←** or **→** to advance one saved sample at a time. The shared cursor uses driven metres for one lap and reference metres for an aligned comparison. The additional plots follow the focused lap A or B. **Sample** shows position, driven distance, time, speed, RPM, gear, ABS, traction control, yaw and each wheel's speed, angle, load and contact surface when available.

- Use the pedal checkboxes to overlay throttle and brake, then add clutch or handbrake. **Applied** is the default. Choose **Driver input** on a lap with raw input to inspect assistance. Both views use percent.
- Select driver steering, applied steering or steering wheel travel. The centred scale shows right above zero and left below. Road wheel angles appear in the tyre table.
- Select longitudinal, lateral and vertical G-forces independently. The centre line is zero. Positive longitudinal values indicate acceleration, negative values braking or deceleration.
- Missing values show a dash at the cursor. An entirely absent series says **Unavailable**. Lines break at missing values, simulation gaps longer than 0.15 s and the reference seam. The detail endpoint `GET /api/lap` keeps these fields in their saved units. Only vehicle speed `v` is converted to km/h.

### Checks on this installation

In single player on Gheo Interlagos, isolated direct input events on the stationary rally Sunburst produced 61% brake, 100% clutch, 33% throttle, handbrake released and applied, and −32% / +32% steering with −86.4° / +86.4° wheel travel. At rest the three readings settled near 0, 0 and +1 g. The rally car reported no ABS or traction control. On a separate Sunburst RS DCT, both flags were 0 at rest. Hard braking on asphalt triggered ABS and accelerating on grass triggered traction control.

An **AI-driven validation lap** used the existing path driver and a separate temporary output directory for the human recorder. It covered 4,277.95 m in 143.1765 s with 4,293 samples. Matching the signs against changes in speed and the direction of successive XY segments gave median longitudinal readings of +0.30 g accelerating and −0.90 g braking. Median lateral readings were −0.64 g turning left and +0.81 g turning right.

Recordings showed 69% brake and −0.51 g at 194.8 m. At 297.8 m it showed fourth gear and −0.91 g lateral. At 299.1 m the gearbox passed through neutral at 3,620 rpm with 100% applied clutch and zero clutch input. Third gear followed at 303.7 m in the file. This exercise checked the recorder and dashboard with scripted input. A complete lap with physical driver inputs remains a separate check.

The shared collector was tested on the rally Sunburst in single player. The AI recorded 142.414 s standing and 137.943 s rolling, with a 180.4 km/h peak and zero damage. A scripted driver also completed a 139.579 s lap through `record_telemetry.py` at the GP gate. Both recorders saved the applied controls, G-forces, yaw rate and measurements for all four wheels, including road wheel angle. ABS and traction control flags were absent on this configuration. Chrome displayed the saved laps in an aligned comparison and showed missing wheel signals in older recordings. This check covers the human recorder with scripted inputs.

## Measurement changes and baseline

The Game Engine extension tags each vehicle request with accumulated `dtSim` before queueing it. Delayed replies keep that timestamp. There can be frame-level latency between the GE clock and vehicle VM evaluation. The analysis does not claim sub-frame timing accuracy. The target storage rate is 50 Hz, limited by simulation frames. Every crossing is retained. The validation laps ranged from roughly 30 to 50 samples/s.

- The forward gate is 35 m wide across the GP timing node for default human telemetry or the first script point for recorded routes. Lap timing still uses simulation seconds, the first observed frame past the line and a half-route minimum distance before another crossing counts. Measurement now uses the synchronized vehicle samples for position and speed. There is no crossing-time interpolation for official lap totals. Adjacent files share their crossing sample. The first standing lap starts at command time, so its first valid sample may have `t > 0`. Human recording waits for the first forward crossing. Reset and position jumps abort the attempt.
- Run damage retains the maximum `map.objects[vehicleId].damage` from GE updates. Run top speed is now the largest velocity magnitude across accepted vehicle replies, including frames between stored samples. Placement must settle within 12 m of the gate and below 15 m/s before samples count. Old summaries include impossible peaks, including 16,100 km/h. The per-lap saved peak can be slightly lower than the overall peak.
- The DCT baseline below predates the [launch fix](../LAUNCH.md). Current runs wait for reset and placement with throttle held, select Realistic at most once during preparation, then verify engine and gear. The full standing time still includes preparation. Compare rolling laps with matching vehicle, assists and shift strategy.
- AI preparation diagnostics use simulation seconds from the command. The first accepted sample can be delayed by the asynchronous reset and mode check.
- Only compare like-for-like starts, vehicles, configurations, clocks, settings and measurement versions. `recorded_lap_s` is the input file's metadata. A modified input can retain its original time. The reference lap and target geometry are never substituted for vehicle samples.

### Results on this installation

Both runs used single player, Sunburst `sport_RS_DCT.pc`, aggression 0.9, racing on, two timed laps and an extra untimed lap. All 21,878 saved samples reported realistic mode. The DCT shifted through gears 1–6. The original manual car was reactivated after testing.

| Run | Standing | Rolling | Max | Damage |
| --- | ---: | ---: | ---: | ---: |
| `ai_20261219_183427_741451` · original line, new baseline | 138.491 s | 133.488 s | 201.8 km/h | 0 |
| `ai_20261219_183913_142034` · intentional runoff test | 139.475 s | 134.769 s | 202.0 km/h | 0 |

Use the rolling laps to inspect the following observations.

1. The baseline starts on asphalt with all four hub projections inside. At 277.84 m (8.313 s) only FL reported `RUMBLE_STRIP`. Other wheels were still inside or uncertain. This did not trigger a four-wheel exit.
2. The runoff test used a temporary copy of the input with smooth lateral excursions near the first corner and the end of the back straight. The exact XY/Z target is saved with the run. Select **Exit est. · 189 m**. The first sample at 5.067 s reads asphalt on all four wheels and all four are estimated outside. Between 206.85 and 282.87 m, 87 consecutive samples showed that combination. The entire event lasted 3.800 s and included other surfaces too.
3. The baseline and runoff trajectories differ from their targets. A single run does not measure run-to-run variance. This is a telemetry check, not a performance claim.

The human recorder was armed and stopped in BeamNG. Completing a manually driven lap with the new recorder still needs a driver. The offline suite simulates the human MCP replies, lap cuts, missing evidence, section alignment and HTTP delivery. Run `python -B -m unittest discover -s tests -v` from the repository root.

## Map and uncertainty

For Interlagos the server checks the installed ZIP before enabling the calibration. On a shape revision mismatch only the reversed `aiRoad` and `aiRoadTen` guide is available. Nominal widths of 14 and 10 m are never used for legality. Use `--mod PATH` for a custom archive. Spa uses its versioned [numeric calibration](../tracks/spa.json) directly. Neither viewer needs to unpack the original map.

[interlagos.json](../tracks/interlagos.json) is numeric calibration for this mod revision. `build_map.py` documents the extraction. The regular server does not decompress CDAE bodies. To regenerate with Python 3.14 or newer (standard-library Zstandard), run the following command from the root.

```powershell
python -B -m tracks.build_map "$env:LOCALAPPDATA\BeamNG\BeamNG.drive\current\mods\Gheo_Interlagos.zip"
```

The CDAE reader is specific to these files. It checks ZIP entry CRCs, reads MessagePack arrays from the compressed body, applies the shape rotation and the TSStatic translation from `main/MissionGroup/Objs/DAEs/items.level.json`. The white stripe was checked against `nocol/roadline004`, material `ROADLINE` and the white band in `roadln_ALPH.dds`. One edge of the approximately 0.25 m stripe mesh is followed, so its location relative to the visible outer edge varies. Cross sections pair that edge with the opposite stripe in racing direction. Of 2,736 sections, 168 near the pit split and merge are flagged uncertain. Those portions of the white lines are omitted. Coordinates are rounded to centimetres, which is storage resolution only.

The optional terrain overlay traces boundary edges of projected triangles in `base.cdae`. It shows `RMB*` kerbs, `GRASSA` grass, `SANDA` gravel and `RDIL*` external paving. Some paved regions include service areas. These outlines are visual context only. `main.materials.json` and `groundmodels/trackmodels.json` associate surfaces such as `RUMBLE_STRIP`, `TRACKGRASS` and `TRACKGRAVEL` with physical materials. A render mesh cannot prove tyre contact.

The classifier measures signed XY clearance to each stripe near the car. It requires positive load and width. A hub must be past a stripe by more than **half the tyre width plus 0.35 m** to count as fully outside. Inside requires that clearance from both sides. The allowance covers stripe width and some hub projection uncertainty. It is an engineering choice, without a surveyed error bound. Missing data, ambiguous areas or near-line samples stay unknown. Camber, tyre deformation and steering can move the actual footprint. Change `MARGIN` in `track.py` to recalibrate.

A kerb event requires measured `RUMBLE_STRIP`. An estimated exit requires the chosen wheel count simultaneously outside. Event duration runs from the first positive sample to the first non-matching sample, capped at the last known sample at gaps over 0.15 s or lap end. The list shows entry speed and the union of affected wheels. Hover for peak speed.

The fixed reference is the centre of the paired stripes, about 4,310 m around. The GP timing node projects about 9.7 m past distance zero. Each sample projects to this common line. The chart uses actual driven metres when displaying one lap. In comparisons, times are interpolated at 100 m reference gates with a short final section, wrapping across the recording seam. Missing crossings suppress affected deltas. There is no time delta between MotionSim wall time and simulation time.
