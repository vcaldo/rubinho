# Telemetry format and validation

Use [the quick start](../README.md#local-telemetry-dashboard) for recording and viewing. The browser only reads local files through the dashboard server. It never talks to the game.

## Storage

| File | Contents |
| --- | --- |
| `laps/lap_*.json` | Original MotionSim `info` and `path`. Wall clock with pause gaps removed. The existing files are known human laps of Gheo Interlagos. Vehicle and wheels are unknown. |
| `human_runs/human_*.json` | One complete human telemetry lap. |
| `ai_runs/ai_*.json` | Run summary. `telemetry` lists the timed laps in order and `target` points to the script. Paths are relative to the output directory. |
| `ai_runs/<run_id>/lap_NNN.json` | Actual vehicle samples for one timed lap, including the standing start. |
| `ai_runs/<run_id>/target.json` | Array of `[x,y,z]` in metres after thinning and any smoothing. The AI closes the loop. No speed or timestamps. |

Each new lap is self-contained and has `schema = "rubinho.telemetry/1"`. Its top-level fields are as follows.

| Field | Meaning |
| --- | --- |
| `level`, `vehicle`, `configuration`, `transmission`, `game` | Level ID, JBeam model, game part configuration, gearbox device type and BeamNG build where available. |
| `source`, `run_id`, `lap`, `start` | `human` or `ai`, recording identifier, one-based number, `standing` or `rolling`. For AI, the ID is also the summary basename. |
| `reference`, `gate` | Input filename and gate origin in world coordinates with forward `dir` when supplied. Gates belong to the reference lap. The official finish line is not assumed. |
| `clock`, `units` | `simulation`. Position and width in m, time in s, speed in m/s and raw normal load in N. |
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
      "ids": [10, 4], "load": 3391, "surface": "ASPHALT"
    }
  }
}
```

`FL`, `FR`, `RL`, `RR` are the vehicle's named front/rear, left/right wheels. Wheel XYZ is the midpoint between axle nodes `node1` and `node2` plus `obj:getPosition()` in the z-up world. This is a hub, not the tyre contact patch. Position, 3D velocity magnitude, axle nodes, tyre widths, gear, controller mode, `downForceRaw` and both `contactMaterialID` values come from the same vehicle VM call. The game reports recent physical material IDs per wheel. The recorder resolves the non-rubber side through `particles.getMaterialsParticlesTable()` when one side is rubber (4), a tyre is present, the wheel is intact and the reported load is positive. Two different surfaces under one tyre cannot be reconstructed. Short touches between samples can be missed.

## Measurement changes and baseline

The Game Engine extension tags each vehicle request with accumulated `dtSim` before queueing it. Delayed replies keep that timestamp. There can be frame-level latency between the GE clock and vehicle VM evaluation. The analysis does not claim sub-frame timing accuracy. The target storage rate is 50 Hz, limited by simulation frames. Every crossing is retained. The validation laps ranged from roughly 30 to 50 samples/s.

- The forward gate is 35 m wide across the first script point. Lap timing still uses simulation seconds, the first observed frame past the line and a half-route minimum distance before another crossing counts. Measurement now uses the synchronized vehicle samples for position and speed. There is no crossing-time interpolation for official lap totals. Adjacent files share their crossing sample. The first standing lap starts at command time, so its first valid sample may have `t > 0`. Human recording waits for the first forward crossing. Reset and position jumps abort the attempt.
- Run damage retains the maximum `map.objects[vehicleId].damage` from GE updates. Run top speed is now the largest velocity magnitude across accepted vehicle replies, including frames between stored samples. Placement must settle within 12 m of the gate and below 15 m/s before samples count. Old summaries include impossible peaks, including 16,100 km/h. The per-lap saved peak can be slightly lower than the overall peak.
- On 0.41.0.0.332972 the script placement could switch the controller back to arcade after the original realistic command. The new code saves the player's mode, starts the AI, sets realistic and reasserts it during placement. It reads the actual mode and rejects mismatches. DCT launch selects D and requests ignition if off. No target speeds are sent. The manual rally Sunburst stayed stationary in realistic mode. Use the tested RS DCT for comparisons.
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

The server checks the installed ZIP before enabling the bundled calibration. On a shape revision mismatch only the reversed `aiRoad` and `aiRoadTen` guide is available. Nominal widths of 14 and 10 m are never used for legality. Without the ZIP, track limits and reference-based splits are unavailable.

`interlagos.json` is numeric calibration for this mod revision. `build_map.py` documents the extraction. The regular server does not decompress CDAE bodies. To regenerate with Python 3.14 or newer (standard-library Zstandard), run the following command from the root.

```powershell
python -B dashboard/build_map.py "$env:LOCALAPPDATA\BeamNG\BeamNG.drive\current\mods\Gheo_Interlagos.zip"
```

The CDAE reader is specific to these files. It checks ZIP entry CRCs, reads MessagePack arrays from the compressed body, applies the shape rotation and the TSStatic translation from `main/MissionGroup/Objs/DAEs/items.level.json`. The white stripe was checked against `nocol/roadline004`, material `ROADLINE` and the white band in `roadln_ALPH.dds`. One edge of the approximately 0.25 m stripe mesh is followed, so its location relative to the visible outer edge varies. Cross sections pair that edge with the opposite stripe in racing direction. Of 2,736 sections, 168 near the pit split and merge are flagged uncertain. Those portions of the white lines are omitted. Coordinates are rounded to centimetres, which is storage resolution only.

The optional terrain overlay traces boundary edges of projected triangles in `base.cdae`. It shows `RMB*` kerbs, `GRASSA` grass, `SANDA` gravel and `RDIL*` external paving. Some paved regions include service areas. These outlines are visual context only. `main.materials.json` and `groundmodels/trackmodels.json` associate surfaces such as `RUMBLE_STRIP`, `TRACKGRASS` and `TRACKGRAVEL` with physical materials. A render mesh cannot prove tyre contact.

The classifier measures signed XY clearance to each stripe near the car. It requires positive load and width. A hub must be past a stripe by more than **half the tyre width plus 0.35 m** to count as fully outside. Inside requires that clearance from both sides. The allowance covers stripe width and some hub projection uncertainty. It is an engineering choice, without a surveyed error bound. Missing data, ambiguous areas or near-line samples stay unknown. Camber, tyre deformation and steering can move the actual footprint. Change `MARGIN` in `track.py` to recalibrate.

A kerb event requires measured `RUMBLE_STRIP`. An estimated exit requires the chosen wheel count simultaneously outside. Event duration runs from the first positive sample to the first non-matching sample, capped at the last known sample at gaps over 0.15 s or lap end. The list shows entry speed and the union of affected wheels. Hover for peak speed.

The fixed reference is the centre of the paired stripes, about 4,310 m around. Distance zero is near the recorded gate. Each sample projects to this common line. The chart uses actual driven metres when displaying one lap. In comparisons, times are interpolated at 100 m reference gates with a short final section, wrapping across the recording seam. Missing crossings suppress affected deltas. There is no time delta between MotionSim wall time and simulation time.
