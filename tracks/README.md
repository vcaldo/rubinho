# Course profiles

## Additional GheoLei layouts

| Selection | Level and layout | Release | Timing mission | XY length | Gate half-width | Ordered checkpoints |
|---|---|---|---|---:|---:|---:|
| [Suzuka GP](suzuka.py) | `gheo_suzuka/gp` | V23122026 | `001-SuzukaGPTT` | 5,807.32 m | 11 m | 21 within 10 m |
| [Marina Bay GP](marina_bay.py) | `gheo_singapore_marina_bay/gp` | V23122026 | `001-SingaporeGP` | 4,932.06 m | 8.6 m | 20 within 11 m |
| [Nürburgring GP-Strecke](gp_strecke.py) | `gheo_nordschleife_2026/gp` | V05112026 | `001-GPTT` | 5,134.71 m | 13.2 m | 20 within 14 m |
| [Nürburgring Nordschleife](nordschleife.py) | `gheo_nordschleife_2026/nordschleife` | V05112026 | `004-NordsTT` | 20,782.12 m | 7 m | 46 within 10 m |

Use the forward normal of start node 5 in the named mission. The gate origin, direction, ordered distances and release signatures are in each linked profile. The native and desktop start is 1,080 horizontal metres upstream when placement is requested. S numbers in the analysis identify groups along the reference, separate from official corner numbers and from the 100 m timing splits.

The Nürburgring archive installs once. In Freeroam both lines can be accessible. Choose the layout in the HUD before recording and make the same selection in Tracks when using the manager. The recorder clears the selection on leaving the level. It refuses incompatible visible barrier groups and foreground missions. The official GP route includes the arena and tight chicane. Nordschleife times the closed T13 loop. Sprint, 24-hour combinations, tourist timing, the fast chicane and routes bypassing the arena have no ranking. Suzuka Moto, East, West and West Moto are also excluded. On an open track the recorder can only detect a different route when the car leaves the selected limits or fails the checkpoint sequence.

The [calibration builder](build_layouts.py) follows white paint in world coordinates. It connects the racing-side endpoints across openings, including pit entries and the tourist entrance. At Suzuka it follows the car chicane and projects samples using elevation to distinguish the overpass from the lower road. At Marina Bay it follows the continuous straight instead of the former detour. The contours describe the timed surface. They do not model surrounding buildings or runoff. Endpoint joins, tyre contact between frames and unloaded wheels remain sources of uncertainty.

To compare the four references with the original ZIPs without changing files, run `python -B -m tracks.build_layouts ~/Downloads --check` with Python 3.14 and the expanded path to the folder. Omit `--check` only when intentionally rebuilding the references.

Run `python -B -m tests.check_edges` for the offline sweep of both sides of these four references and Spa GP. At each cross section a virtual car follows the local tangent with a reference point 0.35 m inside the paint and then 2.35, 4, 5 and 7 m outside it. Each excursion must fail the projection or four-tyre test. These are isolated samples. They do not predict whether a physical car can reach a point, stay on the ground or fit through a barrier.

The closest reference samples on the two levels of Suzuka's bridge are 0.59 m apart in XY and 6.19 m apart in Z. Suzuka rejects candidate segments beyond the height tolerance before choosing the closest in XYZ. This keeps both directions through the crossing on the right part of the lap. Other layouts keep the previous XY projection. The GP-Strecke and Nordschleife midlines approach to about 56 m near T13. The selected profile stays fixed throughout the attempt, even near a connector. [Branch checks](../tests/test_courses.py) cover the gaps between close sections as well as alternative routes.

The Nordschleife desktop control allows 1,800 wall seconds per crossing. The native timeout remains 1,800 simulation seconds on every layout. The archive accepts up to 24 MiB on the wire and 64 MiB of expanded lap JSON. The manager uses a share ZIP when a setup is available and gzip for large JSON-only laps. Analysis handles up to 54,000 samples and 25 km. At 50 Hz the sample budget is about 18 minutes, and larger wheel or setup payloads can reach the byte limits sooner. Keep the local originals. A file beyond an upload limit stays local and a stored lap beyond an analysis limit cannot rank.

## Original GP profiles

[registry.py](registry.py) lists the supported pairs of BeamNG level and layout. Each module supplies the GP timing plane, station order, version markers, scene rules, short start, sector names and a numeric calibration. No release contains a map archive.

| Property | [Interlagos](interlagos.py) | [Spa-Francorchamps](spa.py) |
| --- | --- | --- |
| Level and layout | `gheo_interlagos/gp` | `gheo_spa_2026/gp` |
| Site query | `track=interlagos&layout=gp` | `track=spa&layout=gp` |
| Accepted revision | 2026-11-18, last edit of the installed archive | V11122026 |
| Time trial and start node | `001-InterlagosGPTT/startNode/5` | `001-SpaGPTT/startNode/5` |
| Origin in BeamNG XYZ, metres | −479.4905, −272.3583, 137.0773 | 162.5976, −786.8907, 144.1126 |
| Forward XY before normalization | 0.246827, −0.968592 | 0.533188, −0.845822 |
| Gate half-width | 17.5 m | 8 m |
| Painted midline length in XY | 4,309.945 m | 7,003.099 m |
| Gate station on midline | 9.672 m | 15.100 m |
| Ordered checks | 11 original section indices, radius 45 m | 20 fixed stations including all 9 GP splits, radius 12 m |
| [Numeric calibration](registry.py) | [interlagos.json](interlagos.json) | [spa.json](spa.json) |

## From game to archive

1. [The installer](../installer/track.py) looks in `mods` and `mods/repo`, including versioned filenames. It checks active copies, CRCs, file identities and the time trial node. Local installation stages outside `mods`, verifies again and checks for a running Windows or Proton game immediately before adding the ZIP. Existing maps are left in place.
2. [The mod builder](../recorder/native.py) embeds the profiles, [scene and tyre rules](../recorder/course.lua) and the existing [human timing lab](../beamng/lapLab.lua). At runtime the HUD reads the current level, foreground mission and optional barrier groups. Freeroam initially hides all optional groups. The GP group may be shown. An active alternate group, an unrelated mission, missing geometry or a different calibrated member blocks recording. Release detection uses the VFS contents, independent of the ZIP name. It does not identify cosmetic replacements outside those files.
3. [The native recorder](../recorder/mod/lua/ge/extensions/rubinhoRecorder.lua) saves `level`, `layout`, `map_version`, `reference`, `gate` and `start` with the original simulation telemetry. Each finish owns a fresh file ID, photo and snapshot of the session setup. [The manager](../manager/native_laps.py) verifies the ID and setup digest, imports all supported tracks and queues only recordings shared at capture and import. Retries reuse the validated lap and photo.
4. [The server](../web/server.py) validates the submitted format and resolves its profile before saving. [Eligibility](../shared/eligibility.py) is recomputed from the samples independently of the HUD. [Analysis](../web/analysis.py) uses the profile's calibration and sectors. The server separates laps by level and layout before ranking, separates clock and start type for gaps, and rejects mixed-layout comparisons. [Page rendering](../web/courses.py) resolves old and new direct links by ID and draws the same centerline used for projection.
5. The pre-layout archive only contained Interlagos. Legacy Interlagos readings keep their original clock and gate. The database migration updates searchable columns without editing the original JSON. A partial set of modern identity fields or a Spa recording without its layout is rejected. Historical limits, splits and original downloads remain available.

## Capture and eligibility

- The opening crossing must go from the negative to the nonnegative side of the normalized horizontal plane within the gate. The first sample across it is time zero. Preparation does not count. The closing crossing requires at least half the reference length integrated from speed and all checkpoints in order. Entry speed ≥0.5 m/s is rolling. Duration remains elapsed simulation time, recorded distance sums XYZ chords, and peak speed uses the saved samples.
- **Continuous** retains the exact crossing sample, resets the checkpoint sequence and begins the next timed lap in place. A cut, reversed return, missed or out-of-order checkpoint, reset, teleport or timeout discards the active attempt. A fresh forward crossing is required to restart. Changing the car or layout ends recording. **One lap** requires rearming after a discard. Desktop MCP keeps the existing warning and save behavior. Ineligible uploads can still be inspected in the library.
- The [shared projection](../shared/projection.py) looks for a local center segment within 30 m. Spa and the four additional layouts also check that the car is within 4 m vertically of the calibrated surface. Each loaded wheel is tested against both white stripes around that segment. The search covers four neighboring sections in each direction at Interlagos, eight at the Nordschleife, 12 at Suzuka, 20 at Marina Bay, 32 at the GP-Strecke and 40 at Spa. A tight bend can compress many midline sections into a few metres of inside paint. A tyre counts as outside only if its hub is past a stripe by more than **half the tyre width plus 0.35 m**. The stricter inside classification requires that clearance from both sides. A track exit requires all four loaded tyres outside in one saved sample. Kerb contact is a separate event. Painted edges govern even on asphalt runoff.
- The site rechecks modern gate coordinates and heading, projection, ordered stations, forward winding, jump and gap limits, wheel telemetry, duration, distance and speed. The leaderboard hides exits by default. Either a native warning or a four-wheel exit in the recorded samples counts, including on historical laps. **Include exits** keeps all other course and telemetry checks in force. A lap that passes the checks with no detected exit is shown as **Valid**, even when tyre clearance is uncertain at some samples. The site does not provide driver authentication or continuous physical inspection between saved samples.
- Interlagos keeps its historical uncertainty flags near the pit merge and split, roughly 743–957 m and 3,879–3,929 m. The road links run opposite the racing direction. Only the local elevation guide reverses the road data.
- At La Source the short inside stripe needs a wider search to locate all four hubs. On the outside of the hairpin, a valid position can project more than 1 m past the ends of both adjacent centerline segments. Spa considers projections up to 2 m past a segment end and clamps them to that endpoint. The tyre allowance stays at 0.35 m. Spa follows the outside GP bend at Speakers. The bike time trial shares the finish but passes roughly 10 m beyond the GP paint at its ninth node. The endurance course uses a different line and the kart course has a separate route. At the GP pits a line bridges the entry opening and the exit boundary follows the separator before tapering into the downhill stripe. These joins are estimates across openings in the paint. They exclude the parallel lane at the finish. See [the in-game checks](../SPA_VALIDATION.md).

## Rebuilding and extending

Only the offline shape readers require Python 3.14 and its standard-library Zstandard decoder. Rebuild from a local authorized ZIP in a working copy when auditing a profile.

```sh
python3.14 -B -m tracks.build_map /path/to/Gheo_Interlagos.zip
python3.14 -B -m tracks.build_spa /path/to/Gheo_Spa_2026V11122026.zip
```

[build_geometry.py](build_geometry.py) reads the pinned shape format, transforms the scene to world XYZ, chains edges and closes terrain polygons. [build_map.py](build_map.py) retains the original Interlagos geometry. [build_spa.py](build_spa.py) extracts the white bands from the GP decal UVs, pairs the two rails at approximately 1.5 m intervals, records heights and exports contextual outlines for grass, gravel, paving and kerbs.

For a reproducible engine check, open the matching mod in single-player Freeroam, stop the car and leave recording off. With the local MCP server enabled, run `python -B -m tests.in_game_course` on that machine. It checks the mounted extension digest and active layout, then feeds fixed samples to a separate timing lab in the game VM. It compares the tyre decisions with Python, checks a skipped checkpoint and leaves the car, HUD and inbox untouched. This complements the full driving checks.

To add a layout, supply a profile and its own calibration, register it in `COURSES`, and add a release link and tests. Keep distinct layout IDs for incompatible geometry. Check branch visibility and mission IDs in game. Verify road and paint transforms with static raycasts, direction, short start, adjacent lanes and a paired edge and cut passage. Exercise the same continuous and recovery protocol on both platforms. Review the [release checklist](../README.md#publish-a-recorder-update) and existing historical recordings before deployment.

MotionSim retains wall time and its session line. A custom MCP reference uses its own gate. The Interlagos AI bench uses its first script point and extra route lap. The Hirochi prototype and optional racing-line study are independent.
