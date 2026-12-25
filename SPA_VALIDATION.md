# Rubinho 1.7.0 GP validation

The release covers **Gheo Interlagos GP** and **Spa-Francorchamps GP**. [Course definitions and rules](tracks/README.md) describe the gate, direction, branch checks, eligibility and calibrated paint. Both computers ran the Windows game in single-player Freeroam. Dates and times in this record use UTC.

## Inventory before installation

Inventory taken on 2026-12-25 at 21:00, before changing either installation. The baseline was `405b8b3`.

| Component | Windows PC | Steam Deck |
| --- | --- | --- |
| Host | Windows 11 Pro Insider, 10.0.26320 | SteamOS, Linux 7.2.15 Valve |
| Steam build | 27318751 | 27318751 |
| BeamNG.drive | 0.41.0.0.332972 | 0.41.0.0.332972 |
| Proton | Native Windows | 11.0-3-x86_64 |
| Active user folder | `%LOCALAPPDATA%\BeamNG\BeamNG.drive\current` | `~/.local/share/Steam/steamapps/compatdata/284160/pfx/drive_c/users/steamuser/AppData/Local/BeamNG/BeamNG.drive/current` |
| Manager → test release | 1.6.2 → 1.7.0, Windows installer | 1.6.2 → 1.7.0, SteamOS launcher |
| Original recorder | `RubinhoRecorder.zip`, 1.6.2 | `RubinhoRecorder.zip`, 1.6.2 |
| Interlagos | `gheo_interlagos/gp`, 2026-11-18 | Same archive and layout |
| Spa | `gheo_spa_2026/gp`, V11122026 | Same archive and layout |
| Manager test runtime | Python 3.12.10, Tk | Python 3.14.6, Tk |

The original recorder ZIPs differed in entry timestamps. All four members matched. Version 1.7.0 uses fixed metadata and stored bytes for reproducible packaging. Each installation used the local map archives. The original Spa ZIP in Windows Downloads was also verified against the mounted copy. The separate Interlagos V17122026 download failed the calibrated revision check and was left untouched. With the game and launcher closed, installing Spa from a local ZIP into an isolated user directory and running `--verify --track gheo_spa_2026/gp` succeeded on each host. The game used the existing maps. No map was added to the distribution.

### SHA-256

| Artifact | Digest |
| --- | --- |
| Interlagos ZIP, both | `232d24cb7072ef1ebdf8d34e32bda9234aafe6d75d577e4652da18c376e18f86` |
| Spa ZIP, both | `3ed4dfe075197acc472c6d6e9b0655364417f8164b9b8fa2b4e0fed02bf105b0` |
| Original recorder, Windows | `e5afec97b98318b67067e939fa8156aaf7f566614903450aea8a1e7c656a641b` |
| Original recorder, Steam Deck | `d370d65c2a32838eaaaa98ff6e418f1b350a8f308dce8626f1fe7f57d4c82e00` |
| First 1.7.0 test recorder, both | `f40dc7218e9271d32210bf24c66cb3d1d21f6e9bd41a5b8da990488f83c39f9f` |
| **Final 1.7.0 recorder, both** | `b1ed04a7fdc165326a26ef2639035f0732ba408172de45e111c0ba29bdcce7d9` |
| Windows recorder executable | `a464332255fbec85a499622fe20640262fab80a3bf0b351d7e12f643e2d4c86e` |
| Windows installer | `d810c3e226969ce35222b7d8bbe81ccf6fc3908a5db6a95470ea10355e0121d6` |
| Signed update manifest | `7e0eac267e8fcfed14ecf99a8cc3be48a40c4bb55f27bea23491a581c3a39bcf` |

### Geometry and proximity

- Rebuilding both calibrations with Python 3.14 on each machine reproduced the checked-in JSON. The Spa XY length is 7,003.099 m. The elevation data comes from the same world-space mesh as the markings.
- BeamNG static raycasts at both stripes and the midpoint of 4,670 Spa sections gave 14,010 readings on each machine. The two arrays matched exactly (SHA-256 `09b4c02d63619eac1af2409fd69a9f1bf63e9c85180bf01d1e0f03c44ece07c7`). Median absolute midpoint deviation was 0.044 m, maximum 0.215 m. Banking changes the height across the road.
- The GP pit lane runs alongside the finish straight. Driving it from 65 m before to 62 m after the plane left the recorder armed with zero cuts and zero saved files. At the nearest reading the car was 18.33 m off the gate axis on Windows and 18.31 m on Deck. The GP half-width is 8 m. The white lines have openings at the pit joins. The calibration bridges them as described in the [limits documentation](tracks/README.md#capture-and-eligibility). Individual wheel decisions there remain estimates.
- For a reproducible engine check, `python -B -m tests.in_game_course` uses fixed positions and a separate in-memory timing lab. These probes are distinct from the driven laps below. They do not operate the vehicle. The bike shortcut, kart road and pit samples come from the Spa map. The paint controls legality. A wheel touching a rumble strip does not by itself invalidate an attempt.

## Driving protocol

Both managers stayed closed. Each game used the same Sunburst `sunburst2/trackday_M.pc`, realistic manual gearbox, clutch assistant, 1× simulation speed, private capture and continuous recording. Graphics settings were left as installed. Local single-player MCP invoked the HUD controls and sampled status. A temporary vehicle input script drove the actual car with steering, gears, throttle and brakes. Timing, telemetry, setup snapshots and photos came from the installed extension. No AI bench, playback of saved lap times or repositioning between laps was used.

From rest around station 120 m, drive the preparation lap. Cross in motion, complete two timed laps and take the second close to the left stripe. On the third, drive beyond the same stripe. Keep driving through the next two forward crossings to start and finish a recovery lap. Stop and cancel the remaining partial lap. Check the original JSON, setup and photo for each finish. For both courses the expected saved count is 0 → 1 → 2 → 2 after the exit → 3 after recovery. The times below come from independent drives on each machine.

### Final package, 2026-12-25 UTC

| Scenario | Windows PC | Steam Deck with Proton |
| --- | --- | --- |
| Spa detected, manager closed | GP V11122026 | GP V11122026 |
| Spa, preparation | 0 saved, first forward cut opened timing | Same |
| Spa, first rolling lap | 4:34.202, 8,224 samples | 4:34.423, 6,646 samples |
| Spa, second rolling lap | 4:34.212, 8,220 samples | 4:34.420, 6,579 samples |
| Spa, near edge around 2,045 m | Accepted, right hubs ≥0.627 m inside at closest approach | Accepted, right hubs 0.630 m inside |
| Spa, exit on the same stretch | Invalidated, centre reached 3.00 m outside | Invalidated, centre reached 3.01 m outside |
| Spa, recovered rolling lap | 4:34.169, 8,226 samples | 4:34.346, 6,633 samples |
| Spa, each saved lap | 71/71 splits, clear, eligible | 71/71 splits, clear, eligible |
| Spa, pit road past the gate | No crossing or save | No crossing or save |
| Spa, Bike and Combined Pits groups | Both blocked, GP restored | Both blocked, GP restored |
| Interlagos detected, manager closed | GP 2026-11-18 | GP 2026-11-18 |
| Interlagos, preparation | 0 saved, first forward cut opened timing | Same |
| Interlagos, first rolling lap | 3:15.029, 5,847 samples | 3:15.164, 5,034 samples |
| Interlagos, second rolling lap | 3:15.075, 5,848 samples | 3:15.166, 5,059 samples |
| Interlagos, near edge around 1,093 m | Accepted, centre 0.35 m inside | Accepted, centre 0.35 m inside |
| Interlagos, exit on the same stretch | Invalidated, centre reached 2.27 m outside | Invalidated, centre reached 2.27 m outside |
| Interlagos, recovered rolling lap | 3:15.036, 5,852 samples | 3:15.086, 5,066 samples |
| Interlagos, each saved lap | 44/44 splits, limits unknown, eligible | 44/44 splits, limits unknown, eligible |
| Interlagos, CART1 and GPCHICANE groups | Both blocked, GP restored | Both blocked, GP restored |
| Both courses, crossing backwards | Stayed armed, no time or JSON | Same |
| Both courses, one-lap reset and separate 10 m teleport | Discarded, reasons `reset` and `teleport` | Same |
| Both courses, continuous exit | Cleared cuts, retained 2 saves, displayed `Track exit · Cross again` | Same |
| Both courses, skipped checkpoint probe | `Checkpoint out of order`, no finish | Same |
| Both courses, mismatched mission hash in the version check | `Unsupported map version` | Same |
| Desktop 1,080 m placement, Spa / Interlagos | 1,080.022 / 1,080.026 m | 1,080.022 / 1,080.027 m |

At each consecutive finish the last saved sample and the next opening sample matched in every shared field except elapsed time. The new clock began at zero without a stop or reset. Each recovery began at the next forward crossing. Its first XYZ position and velocity matched the new timing entry to within 0.00001 in game units. Each recorder produced three distinct files per circuit. No setup, photo, JSON or pending record was attributed to the preparation or invalid attempt.

Simulation frame cadence affected sample counts and separately driven times. The recorded field sets, units, clock, start classification, checkpoint and validity outcomes agreed. Interlagos keeps its historical uncertainty at the pit joins. The tests cover the measured surfaces, named alternate routes and recorded samples. They cannot establish continuous tyre contact between samples or recognize changes to unrelated cosmetic files.

### Offline checks

`python -B -m unittest discover -s tests -v` ran on both machines from the same source bundle. Two optional historical MotionSim inputs absent from the working tree were read from Git history in the isolated checkouts only. Windows passed all 148 tests. SteamOS passed 146, with the two Windows-only signature and executable replacement tests skipped. The normal Windows checkout also passed with the two missing historical inputs skipped. The runs included the Lua 5.1 and Node checks. Recalculation with both release profiles, read-only installer verification and the isolated ZIP install all passed on both hosts.

## Analysis, import and publication tests

Reanalyzing a pre-release SQLite snapshot preserved all 75 original recordings, their 75 setup packages, the three existing photo rows and every historical validity and split array. The SHA-256 of the concatenated original JSON bytes in ID order was `722850d63df640cfc94104337b6b18ef5666f7771f083d0d7099945014c00c7b`. The rehearsal kept 63 historical laps eligible with unknown limits and excluded all 12 proven exits. [Interlagos lap 84](https://rubinho.dibre.fun/laps/84) has no layout in its original JSON. The link still displays 1:53.106 and the download hash is `b79bc16ae9f464056c4ba13065af2f2c31805f8d3bcc6230e90f761c3b451646`.

For a fixed-input comparison, each machine analyzed identical bytes for a historical Interlagos lap, rolling and standing starts on each course, and a Spa cut. The reference samples come from [the course tests](tests/test_courses.py). After rounding floats to six decimal places, the two checks of samples, wheel decisions, events, corner groups, speeds, splits and eligibility produced the same digest, `3da0d97c66615262d8ab16c86f6699504fe529f0ef8d0faed520a815c4911811`. The cut was ineligible. Clocks and start types partition records and gaps.

The site test used the real HTTP handler and a copy of the archive on loopback. A reverse SSH tunnel provided the same endpoint to SteamOS. Separate Tk processes ran the 1.7.0 manager code with isolated user folders and the local test URL. The manager scanned copies of the six private captures from its own device. Only the first copy per course was marked for test publication. The server accepted each package, then dropped the photo connection. The manager was closed and started again in a new process. Unique IDs, raw telemetry, setup bytes, photo digests, configuration ZIP members and pending state were checked on both attempts. The original game files remained private.

| Final test site | Windows PC | Steam Deck |
| --- | --- | --- |
| Auto-detection with only the local Spa ZIP installed | V11122026 GP verified | V11122026 GP verified |
| Automatic import and local viewer | 3 Spa + 3 Interlagos | 3 Spa + 3 Interlagos |
| Test Spa ID before and after restart | 85 → 85 | 88 → 88 |
| Test Interlagos ID before and after restart | 87 → 87 | 90 → 90 |
| Uploaded photos and setups | 2 of 2 matched | 2 of 2 matched |
| Private copies absent by fingerprint | 4 of 4 | 4 of 4 |
| Pending after successful retry | 0 | 0 |
| Historical link, recording and download | 84, Interlagos GP | 84, Interlagos GP |

The configuration ZIPs contained just the matching vehicle `.pc` and companion `info_*.json`. All 12 imported recordings opened with their own photo, reference, splits and sharing state in the local viewers. The live game inboxes were checked against the generated IDs before moving the test files into private QA folders. Both original inventories and capture preferences were checked again. The installed map hashes and the Windows Downloads ZIP still matched the initial inventory.

Windows Chrome also opened the direct Spa and historical Interlagos links in the first rehearsal. The lap view showed the course, outline, driver, time, eligibility, telemetry, external image and vehicle setup. Both browser Back and the lap's leaderboard link retained the Spa filter. The final site test checked both navigation choices, direct links, both outlines, the library, rankings, pagination and comparisons on both machines. The two Spa uploads differed by 0.221 s in the cumulative comparison. Cross-layout comparison returned HTTP 400.

Both clients submitted a deliberately faster synthetic Spa cut in the isolated archive. The duplicate resolved to the same test ID (95), with reason `Track exit`. It stayed out of the leaderboard. Unknown or missing course fields, the wrong start type and a client-supplied eligibility flag returned HTTP 400. The test library held 77 Interlagos laps (65 ranked) and three Spa laps (two ranked). The server sorted times and computed positions, gaps and personal bests within each eligible group. No test uploads were sent to production.

For the final cross-check, both computers downloaded all four real test recordings and computed their own analyses. All 13 compared outputs per lap agreed with the HTTP analysis at six-decimal precision, including wheel limits, samples, splits, corner groups, events and eligibility. The check included hashes of the original recording, photo and vehicle save. Both reports had SHA-256 `8231333fa95835405236e367c6d22970001fde769a4202054956b4e2b7d39ebd`. The two independent checks of the site after the synthetic cut also matched, SHA-256 `4b1b42afc1220108686ab96058c770d04b7cfea0184dc8540a02f2081b9643b8`.

## Release preparation

The Windows update signature was verified locally. The packaged manager matched the installed Windows executable. The Deck launcher points to the same 1.7.0 sources. A fresh SQLite online backup immediately before rollout passed the integrity check and matched the rehearsal snapshot, SHA-256 `443f6a21ece462609f852901e7cbe1c4fb7f696bec4de5cbf7514f9dfe510004`.

## Published release

The remote `main` branch reached [715ff55](https://github.com/vcaldo/rubinho/commit/715ff55bd348420424c490ac1a531d4e7494704f) by fast-forward. The deployment archive for that commit had SHA-256 `dafd71f6efc42de3fac7f3e07194e097e76f9c1daaf022f8d672301f93c21807`. Only the Rubinho service was rebuilt and restarted through Docker Compose. The new container started on 2026-12-25 at 23:00:28 UTC. Its health check passed.

- The production database passed SQLite's integrity check. Once all 75 analyses were ready, the pre-deployment backup matched every original recording, fingerprint, time, distance, top speed, setup, photo, validity and split array. The original JSON digest matched the rehearsal.
- Windows and SteamOS independently checked the public HTTPS library, navigation, profiles, map outlines, pagination, exclusions, ordering, gaps and driver records. Both reports had SHA-256 `1016c44836e8b12c0a6758a76a4c442c0ab342663b962e9ed2f90f401d0d66e5`. [Interlagos GP](https://rubinho.dibre.fun/leaderboard?track=interlagos&layout=gp) had 63 ranked recordings, a best of 1:45.346 and 12 excluded exits. [Spa GP](https://rubinho.dibre.fun/leaderboard?track=spa&layout=gp) had no public recordings at rollout. Test lap IDs in this report belong to the isolated archive.
- In Windows Chrome, switching from Spa to Interlagos changed the URL, outline and results. Opening [lap 81](https://rubinho.dibre.fun/laps/81) and using Back kept the Interlagos filter. The direct link to [lap 84](https://rubinho.dibre.fun/laps/84) showed 1:53.106, 5,656 samples, the external photo and the correct leaderboard link. Both clients retrieved all 5,656 samples, matched the photo and vehicle save to the stored bytes and found only the `.pc` and companion JSON in the configuration ZIP. The public API rejected unknown layouts and duplicate track parameters with HTTP 400.
- All 12 public JavaScript, CSS and SVG assets checked over HTTPS matched the release commit. The installer, recorder and signed manifest passed HEAD and GET checks and matched the hashes above. The Windows updater authenticated the manifest, offered 1.7.0 to a 1.6.2 client and reported 1.7.0 current. Both machines passed a final read-only verification of the installed recorder and both GP maps.
