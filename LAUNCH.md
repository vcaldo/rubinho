# Realistic launch checks

BeamNG.drive 0.41.0.0.332972, single player, Gheo Interlagos. The manual was the player's `sunburst2`, `vehicles/sunburst2/rally_am_asphalt.pc`, with clutch assist on. The RS DCT was a separate vehicle. The active spawn ignition setting was 0. No game settings or installed files were changed.

```powershell
python -B ai_lap.py --lap laps/lap_20261219_143312.json --aggression 1 --use-current-vehicle
```

## What turned the engine off

I instrumented the original commands in memory and observed the controller setter on the vehicle side. GE queues the commands at the start of the run. The vehicle then executes them in order. In the script branch of `lua/vehicle/ai.lua`, `driveUsingPath` sets **AI** mode to `manual` and queues `vehicleSetPositionRotation` back to GE. It leaves the gearbox and ignition alone in that call. The later placement triggers `onVehicleReset` in `lua/vehicle/main.lua`. Its `ai.reset()` calls `setMode()` with the active AI mode and selects Arcade. Then `electrics.reset()` applies the spawn ignition level, followed by powertrain and controller reset. This explains the change even when the car initially has a running engine and Realistic selected.

The table uses vehicle simulation seconds relative to execution of `driveUsingPath`. The pre-queue reading precedes the GE start request. The GE reset callback was at 0.022 s on the separate run clock. Positions are metres. R means Realistic and A means Arcade. The requested mode column identifies setter calls. A pair in the effective column gives readings immediately before and after the call. C/T/B are clutch, throttle and brake, with 1 meaning a fully depressed pedal. On this manual, C = 1 disengages the clutch.

| Vehicle s | Event | XYZ | Request | Effective | Key | RPM | Running | Gear | C/T/B | m/s |
| ---: | --- | --- | --- | --- | ---: | ---: | ---: | ---: | --- | ---: |
| -0.022 | Before queue | -486.304, -262.902, 136.792 | — | R | 2 | 1187 | 1 | 0 | 1/0/0 | 0.000 |
| 0.000 | Before and after drive | -486.304, -262.902, 136.792 | — | R | 2 | 1185 | 1 | 0 | 1/0/0 | 0.000 |
| 0.000 | Original unconditional call | -486.304, -262.902, 136.792 | R | R → R | 2 | 1185 | 1 | 0 | 1/0/0 | 0.000 |
| 0.022 | Game reset | -486.300, -262.905, 136.833 | A | R → A | 2 | 1183 | 1 | 0 | 1/0/0 | 0.000 |
| 0.022 | Original placement sample | -486.300, -262.905, 136.833 | R | A → R | 0 | 1183 | 1 | 0 | 0/0/0 | 0.000 |
| 0.033 | Next sample | -486.300, -262.905, 136.832 | — | R | 0 | 0 | 0 | 0 | 1/0/0 | 0.036 |
| 0.207 | AI at full throttle | -486.301, -262.903, 136.809 | — | R | 0 | 0 | 0 | 0 | 1/1/0 | 0.145 |
| 16.028 | Still stationary | -486.313, -262.906, 136.792 | — | R | 0 | 0 | 0 | 0 | 1/0/1 | 0.000 |

The probe continued past the normal Python cutoff to 16.093 simulation seconds and peaked at 0.162 m/s. The reported earlier failure started in first. This reproduction started in neutral. The reset switched the key off before the placement sample selected Realistic. The RPM and running signals lagged by one frame. The engine's `isStalled` flag stayed false. There was no attempted gear engagement preceding the shutdown. All listed signals were available in the probe. The earlier uninstrumented attempt lacks engine and ignition readings, so its exact sequence remains unknown.

Removing the unconditional call still produced Arcade and key 0 at 0.023 s, then zero RPM at 0.034 s. Starting the engine and selecting first with the existing clutch assistant launched the car, but it stayed in first at about 7,620 RPM and 15.6 m/s until stopped. A separate start from Arcade with the engine off also launched, reached 5.49 m/s by 2.095 s and returned to Arcade on stop.

## Current sequence

The Python driver verifies the saved model, selected parts, tuning and supported transmission before installing the route. Manual and sequential controllers require clutch assist. DCT controllers select Drive. This check is outside the timed start sequence below.

1. Save the original mode with `ai.saveGearboxMode()`, preserve the throttle input filter and hold throttle at zero. Queue the original geometry and AI settings. The clock starts here.
2. Require the GE reset event and a later sample within the existing placement radius and speed limits. A pre-reset reading can already satisfy both near the gate. The vehicle handles the mode check once, even if several GE requests are pending. It requests Realistic only on mismatch.
3. Require ignition 2, positive RPM and `engineRunning == 1`. The controller excludes cranking from this flag. Request starter level 3 once if needed. Confirm first gear and a disengaged clutch for manual and sequential gearboxes. Confirm D and first for the DCT. Keep the five-second preparation limit and the 15-second movement check.
4. Restore the input filter. The AI chooses speed. For manual and sequential gearboxes, request one gear up at 94% of maximum RPM under throttle or one down below 48% when the lower ratio leaves room. Wait through shifts and clutch slip. The DCT handles its own shifts. A mode mismatch or stopped engine interrupts the run. No driving command selects a gearbox mode.
5. On cancellation during preparation, release the filter, return the key to its prior level if still cranking, disable AI and engage the parking brake. Otherwise use the game's stop mode to brake. BeamNG restores the saved mode when disabled, which can include a same-mode setter call after driving ends.

## Corrected manual trace

The following readings come from the first completed run. The times are GE simulation timestamps attached when queuing a sample. The vehicle executes later and the callback can arrive another frame later. A phase marks the action taken on that sample. Key and gear readings precede the action and effective mode is read after it. GE observed reset at 0.068 s.

| GE s | Phase | XYZ | Request | Effective | Key | RPM | Running | Gear | C/T/B | m/s |
| ---: | --- | --- | --- | --- | ---: | ---: | ---: | ---: | --- | ---: |
| 0.136 | Mode | -486.300, -262.905, 136.827 | R | A → R | 0 | 0 | 0 | 0 | 1/0/0.3 | 0.132 |
| 0.169 | Starter | -486.301, -262.905, 136.822 | — | R | 0 | 0 | 0 | 0 | 1/0/0 | 0.152 |
| 0.203 | Cranking | -486.301, -262.906, 136.817 | — | R | 3 | 0 | 0 | 0 | 1/0/0 | 0.145 |
| 1.038 | Request first | -486.299, -262.908, 136.793 | — | R | 2 | 800 | 1 | 0 | 1/0/0 | 0.003 |
| 1.138 | Release | -486.299, -262.907, 136.793 | — | R | 2 | 1280 | 1 | 1 | 1/0/0 | 0.021 |
| 1.171 | First throttle | -486.299, -262.907, 136.793 | — | R | 2 | 1427 | 1 | 1 | 0.804/1/0 | 0.005 |
| 1.570 | Moving | -486.237, -263.134, 136.814 | — | R | 2 | 2472 | 1 | 1 | 0.490/1/0 | 1.283 |
| 3.901 | Shifting | -481.283, -282.849, 137.479 | — | R | 2 | 7400 | 1 | 0 | 1/0/0 | 15.240 |
| 3.968 | Second | -481.031, -283.841, 137.508 | — | R | 2 | 7434 | 1 | 2 | 0.162/0/0 | 15.493 |

The original Rubinho issued two mode requests before driving, one redundant. The corrected run issued one after reset. In both starts from Realistic the game itself selected Arcade during reset, so the two effective transitions were R → A → R. A start from Arcade needs only A → R, followed by restoration to Arcade after stopping. The game's own calls at reset and restoration are separate from Rubinho's requests.

The standing lap still includes the whole interval from the command. The first accepted sample now follows reset and the mode check. The rolling lap, gate crossing, peak speed across accepted frames, maximum damage, 1,248-point target and extra untimed lap use the same criteria. Keep preparation and shift strategy consistent when comparing runs.

## Validation

The manual has five forward gears. Its clutch assistant was active throughout. The RS DCT used Drive and reached sixth. The tests used aggression 1 and racing mode with no geometry options. Times below are simulation seconds. Release is the timestamp of the sample that unblocked throttle.

| Run in `ai_runs/` | Car | Initial mode | Release | Standing | Rolling | Peak km/h | Damage |
| --- | --- | --- | ---: | ---: | ---: | ---: | ---: |
| `ai_20261219_200146_132194` | Rally manual | Realistic | 1.138 | 138.272 | 133.364 | 180.4 | 0 |
| `ai_20261219_200637_055041` | RS DCT | Realistic | 1.059 | 134.633 | 129.988 | 205.6 | 0 |
| `ai_20261219_201148_875814` | Rally manual | Arcade, engine off | 1.147 | 138.325 | 133.231 | 180.4 | 0 |

All six lap files reported Realistic throughout, zero throttle during preparation and a running engine in every saved sample from release onward. Each run recorded one Arcade to Realistic request during preparation and none during driving. The second manual run restored Arcade after braking. The original manual was left in its initial Realistic mode, parked in neutral with the engine off.

The three archived targets matched the same thinned input coordinates. The Live feed showed both laps and both archive links in each session. On the second manual run, incremental HTTP reads advanced during each lap and the final two links returned 4,919 and 4,895 samples. These checks cover the recorder and dashboard data, without visual inspection of the browser.

During a separate cancellation check the manual started in Arcade with the engine off. At 0.539 s the run was in the ignition phase at 462 RPM with key 3 and `engineRunning = 0`. After cancellation the controller reported Arcade, key 0, starter disengaged, neutral, parking brake applied and AI disabled. The original throttle input filter was restored. The unexpected mode change test uses a stub vehicle to avoid changing modes during an actual timed lap.

Run `python -B -m unittest discover -s tests -v` from the repository root. The optional queue test executes the real Lua commands with a simulated reset, gearbox and AI. It uses a local Lua interpreter (`luajit`, `lua5.1` or `lua` on PATH) or the path to a Lua 5.1 shared library in `LUA51_DLL`. Without a VM this one test skips. The Python code uses only the standard library.
