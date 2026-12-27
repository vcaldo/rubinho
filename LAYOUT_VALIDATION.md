# Rubinho 2.1.0 course validation

## Scope of the release decision

The maintainer approved completing the last in-game checks on the Steam Deck and releasing with the Windows gaps listed below. Full parity on the final build has not been demonstrated. The first recorder build and the revised build use the same timing and sampling rules. Their native payloads differ only in the search distance along three inside stripes, described under [Tight bends](#tight-bends). Both builds used the same five original maps and the same game build. The ZIP digests distinguish the two test builds of 2.1.0.

| Windows driving evidence | Continuous, including recovery | One Lap | Desktop placement and lap | Reset and teleport after the start |
|---|---|---|---|---|
| Marina Bay GP and GP-Strecke | Revised | Revised | Initial | Initial |
| Suzuka GP | Revised | Initial | Initial | Initial |
| Nordschleife, Spa and Interlagos | Initial | Initial | Initial | Initial |

The initial Windows run covered all six courses. The later Windows run covered the three affected courses in Continuous and two in One Lap before the game was handed back. The final manager and server also processed private copies from both Windows runs. No Windows game control was used after handover. The separate tests of the Windows portable package, installer and updater ran in isolated directories. The verification command checked the installed files in read-only mode.

## Baseline and local maps

Spa was already integrated in `715ff55` and published in 1.7.0. At the start of these checks the signed production release was 2.0.0. Its public Spa route and layout metadata were live. The archive had no public Spa laps, so the historical link tests also used a private copy of the 1.7.0 validation archive. The deployed gear chart matched `a6715b5`. This work retains those changes.

A loopback test used the 2.0.0 importer and site from `36d4180` with six generated 2.1.0-format native records in one inbox. Interlagos and Spa imported with photos and setups and reached their respective leaderboards. The four unrecognized layouts stayed pending. After an upgrade in place, the 2.1.0 client and server kept the first two IDs and imported the four pending records once each. Repeating the import and each upload left one entry on each leaderboard. Each download matched its own fixture, with six distinct PNGs and six distinct setup files. No fixture went to production.

The reverse compatibility check used the original clients at `715ff55` (1.7.0) and `36d4180` (2.0.0) against an isolated 2.1.0 site. The clients sent copies of five historical recordings, including two Spa laps and Interlagos lap 84. The site deliberately dropped a photo request from each client before saving its pixels. The 2.1.0 manager resumed the two queued uploads on their original IDs. Both older clients then recognized the completed uploads. The test ended with three ranked Interlagos times, two ranked Spa times and no pending items. Every JSON, photo and vehicle save matched its source bytes.

The private 1.7.0 test archive held 77 Interlagos recordings and three Spa recordings. Reanalysis preserved all 80 originals, their setup and photo associations, splits, eligibility and exclusion reasons. Old Spa detail links in that archive still resolved to 4:34.202 and 4:34.423 in order. Both laps displayed the corresponding finish image and vehicle setup and opened together for comparison. The third link showed **Track exit** and remained absent from the valid times. IDs in that archive are independent of public lap IDs.

The three downloads each contain a `License.md` with SHA-256 `f55095f2ba39b0aef4c448652174228718bcc81821aacc5f39fad925e0775684`. All three carry version 2.0 of the terms dated 2026-10-01. Section 2 covers personal installation and backup. Section 5 restricts separate reuse of the author's contributions. The QA copies are private, unmodified installations on the maintainer's own devices. The ZIPs in Downloads are unchanged. The installer and site direct players to GheoLei. The release includes the timing profiles and sampled course measurements. It contains no map ZIPs, rendered maps, meshes, textures, mission files or map scripts.

| Original download | Time trials in the ZIP | Timed reference |
|---|---|---|
| [`Gheo_SuzukaV23122026.zip`](https://www.beamng.com/threads/suzuka-circuit-free.111784/) | GP, Moto, East, West, West Moto | GP, car chicane |
| [`Gheo_Singapore_Marina_BayV23122026.zip`](https://www.beamng.com/threads/singapore-marina-bay-circuit-free.112962/) | Singapore GP | Marina Bay GP, continuous back straight |
| [`Gheo_Nordschleife_2026V05112026.zip`](https://www.beamng.com/threads/nordschleife-n%C3%BCrburgring-2026-free.111335/) | GP, Sprint, 24-hour, Nordschleife | GP-Strecke with the arena and tight chicane, or the separate Nordschleife T13 loop |

Sprint, combined and tourist routes, alternate chicanes and the four other Suzuka time trials have no supported ranking. The two Nürburgring references have independent start planes, lengths, checkpoints, limits and result sets. Freeroam requires an explicit HUD selection on that level. In an open layout, deviations are detectable from the selected boundaries, progress and checkpoints. See [course profiles and limitations](tracks/README.md).

| Same bytes on Windows and Steam Deck | SHA-256 |
|---|---|
| Suzuka V23122026 | `0f6523eb4f591dc9bbd3e252576b2d1414ef85dc156f42b0d85461c3ddf145c0` |
| Marina Bay V23122026 | `9dc747f8cb4674799e61f575bb5ad39fdd55b69959f902378ec3429c3858e766` |
| Nürburgring V05112026 | `df7a9115406aa933d18992eb1a785acd00020492e55bdd8d71735d3d3de894cc` |
| Interlagos 2026-11-18 | `232d24cb7072ef1ebdf8d34e32bda9234aafe6d75d577e4652da18c376e18f86` |
| Spa V11122026 | `3ed4dfe075197acc472c6d6e9b0655364417f8164b9b8fa2b4e0fed02bf105b0` |
| RubinhoRecorder.zip 2.1.0 | `4f5aae3def4c00cedfb83f2888719a4f2d69ab72dc264d5fbb3970b7e666327e` |

## Driving protocol

Both installations used BeamNG.drive Steam build 27318751, game version 0.41.0.0.332972, with Proton 11.0-3-x86_64 on the Deck. The repeated Windows checks started the Steam build directly from Bin64 with the `-nosteam` option. The recorder was installed with the game closed on each machine. Read-only verification checked the mounted digest against the source. Checks ran in single-player Freeroam, in real time, with the Sunburst `vehicles/sunburst2/trackday_M.pc` and realistic manual shifting.

The native runs used the installed recorder with the desktop manager closed, sharing off and the same commands as the HUD. A temporary test driver applied steering, throttle, braking and gear inputs to a real simulated car. A local MCP connection issued the commands and observed the car and recorder. No scripted positions, times or telemetry were supplied to the recorder during a lap. The AI bench and study were not used. The input driver and private recordings stay outside the release. All controlled runs deliberately use the same parts and tuning. The existing setup matcher checks the car model, selected parts and effective tuning. The saved .pc in these runs contains no paint information, so the colour seen in a finish image can differ between spawns. The mod does not need the test driver, MCP or Python to record a player's lap.

1. Check build, level, car, stopped state, release and selected layout. Probe the mounted timing logic separately in the game VM with `python -B -m tests.in_game_course`. This exercises fixed wheel samples, branch locations, kerb contact, a cut and skipping checkpoint one. These are logic probes, separate from the driving tests.
2. Cross backwards, reset the vehicle and separately displace it 10 m while armed. Check that no lap is saved. Drive the parallel pit lane through the plane where tested. Use the actual desktop placement path to verify the car settles facing forward 1,080 m upstream.
3. Use Continuous. The approach is untimed. Save a full rolling lap and another close to the paint. Check that the exact closing sample opens the next lap with a new time origin. Go beyond the stripe on the third attempt. Require a fresh forward crossing and exactly one saved recovery lap. Stop during the next unfinished attempt. Expected save counts are 0, 1, 2, 2 and 3.
4. Select One Lap and record from the short start. Confirm one new file, its opening sample, the setup digest, finish image, lap identity and all timing splits. Neither a kerb material nor a tyre touching a stripe is sufficient for an exit. All four loaded tyres must be beyond a stripe by more than half their width plus the existing 0.35 m allowance. An invalid single attempt needs rearming.

Times are simulation seconds from the first forward sample to the closing forward sample. Recorded distance, peak speed and the rolling threshold remain unchanged. Sampling frequency and physics steps vary between machines. Equal lap times or identical pictures are not required. The comparisons below concern detection, chronology, eligibility and file association.

## What the checks cover

The [calibration tool](tracks/build_layouts.py) reads local copies of the pinned maps. The direction comes from the forward normal of each time trial's actual start node. The boundaries follow the racing side of the painted lines, including short joins at openings in the paint. The [in-game check](tests/in_game_course.py) verifies the installed recorder digest before feeding the limits and timing code with controlled samples. The separate driving tests check how real tyre contacts behave.

| Layout | Additional locations and decisions checked in the game VM |
|---|---|
| Suzuka GP | Both levels of the crossover, pit lane, west pits, hairpin bypass and Moto chicane |
| Marina Bay GP | Parallel pit lane, edge and cut at the first corner |
| GP-Strecke | Pit road, Sprint, arena bypass, fast chicane, space between bends and between layouts |
| Nordschleife | T13 pits, tourist road, inside of the banking and space between layouts |

An alternate foreground mission or visible incompatible barrier group blocks recording before a lap starts. In an open Freeroam configuration the user selects the Nürburgring layout explicitly. The group checks temporarily showed one alternative at a time and verified that it was hidden again. A branch probe establishes the result at one point. It cannot certify every line a driver could take through an unblocked junction.

On each machine the first Record command on the open Nürburgring level returned **Choose a layout** and saved nothing. In the final test the existing HUD was present on Windows. The Steam Deck had no HUD in its UI layout. There the test compiled the packaged directive in a temporary 300 px panel in BeamNG's Angular UI. On both machines the test selected each option through its change event and checked the installed extension. Both selections returned the matching layout, and the desktop guard rejected the other layout. Removing the temporary panel left the player's UI layout untouched.

The pit-lane test drove a car past the finish plane on every layout. At Interlagos the parallel lane passed about 16.5 m from the timing node, inside the original 17.5 m half-width. On both machines the wheel test rejected that crossing before it could start a lap. The other five pit runs stayed outside the timing gate. None produced a timed lap. The Interlagos gate remains unchanged for existing recordings.

Two additional driving tests on the revised Proton build followed alternate roads from a rolling start in One Lap. In GP-Strecke the driver took the short connector that bypasses the arena. At Suzuka the driver took the side road near 2.9 km. Both produced **Track exit** and stayed discarded after rejoining the main road, with no output file. The observer checked the status roughly every 0.15 s. It first saw the discard at station 694.60 m on GP-Strecke and 2,906.50 m on Suzuka. The vehicle reference point was then 2.85 m and 3.56 m outside the respective stripe. These distances describe the observations. The recorder uses the tyre positions to decide when to discard a lap.

At Suzuka the eight laps in the driving comparison contained 1,062 samples within 30 m horizontally of the crossover. On each lap, the two samples closest to each other on different roads were 0.21–0.55 m apart in XY and 6.17–6.18 m apart vertically. An XY-only replay placed one Windows sample on a section more than 500 m away along the circuit. With the height check enabled, consecutive projected positions on each pass through the crossing were at most 1.28 m apart.

An offline geometry check intersected each finish plane with the two nearby stripe segments. All six gates span both edges. Each pair of checkpoint circles is disjoint within each layout. The table gives the extra distance from each stripe to the corresponding end of the gate, and the smallest margin by which a checkpoint radius exceeds the distance to the local paint. Measurements are in horizontal metres, relative to the calibration.

| New course | Right gate margin | Left gate margin | Minimum checkpoint margin |
|---|---:|---:|---:|
| Suzuka GP | 0.39 | 6.08 | 2.24 |
| Marina Bay GP | 1.54 | 0.48 | 3.22 |
| GP-Strecke | 0.49 | 7.49 | 5.00 |
| Nordschleife | 0.64 | 3.80 | 4.22 |

Spa retains a limitation at La Source. The nearest painted edges are about 12.43 and 12.42 m from the first checkpoint centre. Its pre-existing radius is 12 m. A line with the vehicle reference point very close to the paint throughout that bend can miss the checkpoint even with a tyre inside. The paired physical edge and cut at Spa were farther along the lap. This release keeps the historical checkpoint and its radius.

### Tight bends

An offline sweep of both sides of each section found that a search extending eight sections each way could leave the closest stripe unresolved in tight bends. With the car centre 2.35 m beyond the inside paint, nine Marina Bay and eleven GP-Strecke samples had at least one unresolved wheel. Suzuka had additional misses at larger offsets. A separate GP-Strecke sample failed the course projection, which already blocks the lap.

The final build extends the stripe search in both directions to 12 sections for Suzuka, 20 for Marina Bay and 32 for GP-Strecke. The two native test payloads in the driving comparison differ only in those three numbers. The previous ZIP had SHA-256 `d41c6c1a6720e4448824b9b3ed137606f75f11ce8f3828a14ff909c3a6ca7bb2`. The tyre width calculation, 0.35 m tolerance, four-wheel rule and sampling interval are unchanged. Spa, Interlagos and the Nordschleife retain their previous search ranges.

The [offline sweep](tests/check_edges.py) places a tangent car with four loaded tyres at five offsets from each stripe. These geometry probes do not simulate barriers, suspension or vehicle motion. The outcomes below count two edges per section. The final column is a subset of rejected positions. These failed projection before the tyre test. A standalone Lua 5.1 VM ran the rule text included in the recorder payload with the same offsets. Python and Lua agreed on all 244,450 acceptance decisions and on the number of failed projections for each layout. SteamOS repeated both sweeps using Python and LuaJIT with the same counts as Windows. Replaying all samples from 42 captured laps and six generated cuts against the revised Lua rules also agreed with Python.

| Layout | Allowed 0.35 m inside | Rejected 2.35, 4, 5 and 7 m outside | Off course |
|---|---:|---:|---:|
| Suzuka GP | 7,748 | 30,992 | 3 |
| Marina Bay GP | 6,578 | 26,312 | 6 |
| GP-Strecke | 6,850 | 27,400 | 8 |
| Nordschleife | 27,714 | 110,856 | 3 |

### Driving the tight bends on Proton

The revised mod was also tested with the Sunburst driving into each of the three bends above. A temporary observer collected hub coordinates, width and tyre load within 21 m of the target. An approach from 85 m before the start line opened a timed attempt. Each near pass stayed in **Recording** and was cancelled after the bend. The separate cut at each bend produced **Track exit** and no file. These six attempts are additional to the full laps below.

The signed clearances in metres are the smallest observed for the vehicle reference point. Positive values are inside the paint. The GP-Strecke near run shows why a reference point alone cannot decide a four-tyre exit. The two right columns count observer frames where the revised test found four loaded tyres outside, and the subset where the previous search would have missed at least one tyre. Each cut also had frames detectable with the earlier search. These counts compare individual samples and do not establish that the earlier build would have accepted the entire cut.

| Course | Near station (m) | Near clearance (m) | Cut station (m) | Cut clearance (m) | Exit frames | Additional exit frames |
|---|---:|---:|---:|---:|---:|---:|
| GP-Strecke | 645.18 | −0.03 | 646.86 | −2.90 | 15 | 7 |
| Marina Bay GP | 2646.32 | 0.54 | 2638.80 | −2.65 | 13 | 7 |
| Suzuka GP | 5119.79 | 0.34 | 5112.79 | −4.41 | 32 | 8 |

An initial GP-Strecke probe ended early when the car reported that braking was complete before the next game update had confirmed a stable stop. The repeated checks waited for the game to report less than 0.1 m/s while retaining the same timing state.

### Reading the surface checks

The static checks cast three vertical rays per cross section, one at the midpoint and one on each boundary. A ray starts 3 m above the reference midpoint and has 8 m of range. Distances below compare the collision surface with the paint height. The tyre rules use the signed horizontal distance to a stripe. Ray heights only check the geometry and the choice of road.

The Nordschleife has a pronounced bank around 11,935–12,021 m. The two painted edges differ in height by up to 2.11 m. The high stripe accounts for 58 readings more than a metre from the midpoint height. Comparing the hits with the separate edge elevations resolves these. One boundary ray at 8,829 m missed the surface and hit again 0.10 m toward the middle. At Marina Bay, 18 boundary rays missed the surface, and the same rays hit 0.10 m toward the middle. These narrow discontinuities and joins across openings limit what can be inferred about contacts exactly on the paint. Four Spa edge hits from 281.5 to 285.9 m were 1.006 to 1.020 m above the reference midpoint height. This is a vertical difference across the track. The original Spa limits and timing node are unchanged.

### Interrupted runs

The Windows pilot on Marina Bay stopped with a Direct3D device loss after a large window resize. No partial lap entered the test archive. The first retry used a smaller game window. For the repeat after handover the Windows game was maximized back to its original 3840 x 2054 before the timed laps. In a separate pilot a deep excursion beyond the Marina Bay barrier reached the edge of the collision surface. The paired edge and cut test uses the first corner, where the car can return under its own power. Early Windows recordings made while an older manager was open were set aside. The counted Windows runs check the process list before, during and after each drive.

Three fallback screenshots on Windows were written together after a rendering interruption, 87–768 seconds after their respective finishes. They showed the current menu. The manager now compares a fallback screenshot's modification time with the original JSON finish write and ignores it outside the existing six-second photo window. Reimporting isolated copies of all three files kept the laps and correct setups with **No photo**. A separate upload test confirmed the stale picture never reached the archive. A driver view inside the window remains supported. Timestamps alone cannot verify what is visible in the image. A further Windows test with a 0 x 0 canvas reproduced the delay. The driver image was written 103.2 s after the JSON when the window was restored. The manager ignored that image as well. Keep the game rendering during recording.

In an excluded Windows Marina Bay run the test operator paused simulation during the first lap when the game reported a zero-size window. For 84 consecutive observations the recorder stayed at 5,427 samples, with an unchanged simulation clock, position and velocity. At station 2,941.57 m the next sample advanced by 13.5 ms. The longest gap on that lap was 67 ms. The external image appeared 0.19 s after the JSON. These are measurements of the game pause. The recorder itself does not pause the game. A later interruption on the second lap was followed by a reset and an implausible vehicle velocity while paused. The recorder discarded that lap, kept the first and saved nothing else. The cause of the reset is undetermined. The full sequence was restarted in a fresh game session.

The Deck lost connectivity during a Suzuka attempt. On reconnection the local test continued and the longest gap observed in that group was 0.050 s in simulation time. The interrupted group and the partial Windows attempt at handover are excluded from the comparison.

On December 27 the SteamOS journal recorded a separate deep sleep from 09:19:00 to 10:34:13 UTC. The first two Spa laps were already saved. The third attempt had left the track and the recorder was waiting for a fresh forward crossing. The local process survived the SSH disconnect. After wake it drove across the line again, finished one 274.425 s recovery lap and stopped. The saved count changed from two to three. The external photo was written 0.245 s after the recovery JSON. The sleep occurred outside the saved laps. The test ID had been reserved earlier, so the timestamp in a filename alone would be a poor way to identify the finish image.

At 11:34:48 UTC the Deck entered deep sleep during a separate desktop attempt on GP-Strecke. The system resumed at 11:53:52. The manager timed out on the local game connection. The car stopped, the recorder was idle and no partial lap appeared in the inbox. This attempt is excluded. The next series ran with sleep disabled on AC by the maintainer.

The SteamOS journal recorded another suspension from 15:40:39 to 15:48:22 UTC during a Marina Bay interruption test. The test continued locally after wake and the teleport cleared the timer. The desktop lap started afterwards. Both Marina Bay interruptions were repeated without suspension. The measurements below use the uninterrupted repeat.

At Interlagos a precondition failed before the timed teleport. The check required both active timing and a stopped car. Its original assertion did not say which condition failed. Cleanup cancelled the attempt. The repeat required four consecutive observations of active timing below 0.06 m/s before each action. Reset and teleport then cleared the timed attempts as expected.

## Native driving results

All Proton rows in these tables use the revised build. The Windows labels identify the most recent completed test for each case. At Suzuka, **mixed** means three revised Continuous recordings and one initial One Lap recording. Times are in simulation seconds. The recovery follows the discarded third attempt. Each row represents four distinct JSON files. The first two share one boundary sample. The recovery and One Lap each start on a fresh forward crossing. The last column gives the sample counts in the same order.

| Course | Machine | First | Second | Recovery | One Lap | Samples |
|---|---|---:|---:|---:|---:|---|
| Gheo Interlagos GP | Windows, initial | 195.103 | 195.084 | 195.036 | 195.036 | 5854 / 5848 / 5852 / 5852 |
| Gheo Interlagos GP | Proton | 195.174 | 195.067 | 195.153 | 195.110 | 4675 / 4668 / 4821 / 4732 |
| Spa-Francorchamps GP | Windows, initial | 274.610 | 274.577 | 274.507 | 274.296 | 13731 / 13721 / 13726 / 9525 |
| Spa-Francorchamps GP | Proton | 274.590 | 274.516 | 274.483 | 274.488 | 6093 / 6159 / 6128 / 6205 |
| Suzuka GP | Windows, mixed | 246.031 | 246.010 | 245.937 | 245.790 | 7383 / 7375 / 7451 / 11443 |
| Suzuka GP | Proton | 246.249 | 246.099 | 246.201 | 246.152 | 6154 / 6208 / 6120 / 6264 |
| Marina Bay GP | Windows, revised | 224.667 | 224.611 | 224.539 | 224.569 | 8059 / 6824 / 6735 / 6738 |
| Marina Bay GP | Proton | 224.788 | 224.791 | 224.739 | 224.699 | 4949 / 4819 / 5066 / 5187 |
| Nürburgring GP-Strecke | Windows, revised | 224.998 | 225.147 | 224.902 | 224.935 | 6850 / 7205 / 6748 / 6749 |
| Nürburgring GP-Strecke | Proton | 225.256 | 225.336 | 225.162 | 225.271 | 4891 / 4777 / 4857 / 4880 |
| Nürburgring Nordschleife | Windows, initial | 821.545 | 821.164 | 820.931 | 821.178 | 41078 / 41034 / 41048 / 41060 |
| Nürburgring Nordschleife | Proton | 823.172 | 822.978 | 822.728 | 822.944 | 17448 / 17401 / 17606 / 17378 |

### Physical edge and cut

Stations and clearances are in metres. The distances refer to the vehicle reference point. Each near pass is within 20 m along the track of the corresponding cut. The outside distance is the largest observed excursion during the discarded attempt, sampled by the external observer about once per second. The in-game recorder checks more frequently. Loaded / outside counts the tyres with load and how many were classed as outside on the near pass. Tyres in the uncertainty band do not count as outside. The last two columns check the saved sample closest to the cut station on the valid lap. They show its inside clearance and how far apart the two stations are.

| Course | Machine | Near station | Inside | Cut station | Outside | Continuous approach (m) | Loaded / outside | Paired clearance | Station gap |
|---|---|---:|---:|---:|---:|---:|---|---:|---:|
| Gheo Interlagos GP | Windows, initial | 1093 | 0.35 | 1087 | 2.20 | 1080.03 | 4 / 2 | 0.41 | 0.26 |
| Gheo Interlagos GP | Proton | 1093 | 0.35 | 1085 | 2.10 | 1080.03 | 4 / 2 | 0.48 | 0.18 |
| Spa-Francorchamps GP | Windows, initial | 2046 | 0.25 | 2036 | 2.80 | 1080.02 | 4 / 2 | 0.39 | 0.24 |
| Spa-Francorchamps GP | Proton | 2044 | 0.24 | 2047 | 2.95 | 1080.02 | 4 / 2 | 0.26 | 0.01 |
| Suzuka GP | Windows, revised | 4772 | 0.34 | 4773 | 2.60 | 1080.00 | 4 / 2 | 0.34 | 0.21 |
| Suzuka GP | Proton | 4772 | 0.34 | 4785 | 2.46 | 1080.00 | 4 / 2 | 0.44 | 0.03 |
| Marina Bay GP | Windows, revised | 183 | 0.46 | 196 | 1.88 | 1079.99 | 4 / 2 | 0.58 | 0.02 |
| Marina Bay GP | Proton | 183 | 0.48 | 180 | 1.87 | 1079.99 | 4 / 2 | 0.55 | 0.35 |
| Nürburgring GP-Strecke | Windows, revised | 4044 | 0.35 | 4054 | 2.46 | 1080.00 | 4 / 2 | 0.45 | 0.23 |
| Nürburgring GP-Strecke | Proton | 4043 | 0.35 | 4036 | 2.55 | 1080.00 | 4 / 2 | 0.45 | 0.05 |
| Nürburgring Nordschleife | Windows, initial | 18247 | 0.37 | 18240 | 2.79 | 1079.99 | 4 / 0 | 0.42 | 0.18 |
| Nürburgring Nordschleife | Proton | 18243 | 0.40 | 18235 | 2.67 | 1079.99 | 4 / 0 | 0.50 | 0.22 |

### Crossings and sampling

Entry speeds refer to the four saved laps. The pit offset is the smallest observed lateral distance from the timing node within 10 m of its plane. Splits are the number of complete section times per lap. The sample rate is the highest lap average of the four. The gap and station step are maxima across the four laps. The target interval is 20 ms, bounded by the available simulation frames. Gate crossings are always included. Lower sample rates leave wider intervals between observed tyre contacts.

| Course | Machine | Opening speed (km/h) | Pit offset (m) | Splits | Samples/s | Gap (ms) | Step (m) |
|---|---|---:|---:|---:|---:|---:|---:|
| Gheo Interlagos GP | Windows, initial | 142.3–142.3 | 16.50 | 44 | 30.0 | 45.0 | 2.13 |
| Gheo Interlagos GP | Proton | 142.3–142.3 | 16.50 | 44 | 24.7 | 50.0 | 2.23 |
| Spa-Francorchamps GP | Windows, initial | 142.8–142.8 | 18.19 | 71 | 50.0 | 36.5 | 1.65 |
| Spa-Francorchamps GP | Proton | 142.9–142.9 | 18.17 | 71 | 22.6 | 50.0 | 1.99 |
| Suzuka GP | Windows, mixed | 144.2–144.2 | 20.35 | 59 | 46.6 | 47.5 | 1.90 |
| Suzuka GP | Proton | 144.1–144.2 | 20.36 | 59 | 25.4 | 50.0 | 2.04 |
| Marina Bay GP | Windows, revised | 143.2–143.4 | 14.12 | 50 | 35.9 | 50.0 | 1.99 |
| Marina Bay GP | Proton | 143.4–143.4 | 14.12 | 50 | 23.1 | 50.0 | 1.99 |
| Nürburgring GP-Strecke | Windows, revised | 124.3–124.6 | 15.33 | 52 | 32.0 | 48.5 | 1.69 |
| Nürburgring GP-Strecke | Proton | 123.5–124.4 | 15.32 | 52 | 21.7 | 50.0 | 2.00 |
| Nürburgring Nordschleife | Windows, initial | 99.0–99.1 | 10.84 | 208 | 50.0 | 50.0 | 1.57 |
| Nürburgring Nordschleife | Proton | 99.0–99.2 | 10.83 | 208 | 21.4 | 50.0 | 2.01 |

### Static surface readings

Each row lists the ray count per machine and absolute midpoint height errors. The last column includes the effects of crossfall described above. The raw ray results had identical SHA-256 digests on Windows and Proton. Interlagos retains the historical XY calibration and has no equivalent midpoint height series.

| Course | Rays | Median (m) | Maximum (m) | Boundary readings over 1 m from midpoint height |
|---|---:|---:|---:|---:|
| Spa-Francorchamps GP | 14010 | 0.044 | 0.215 | 4 |
| Suzuka GP | 11622 | 0.019 | 0.093 | 0 |
| Marina Bay GP | 9867 | 0.010 | 0.056 | 18 |
| Nürburgring GP-Strecke | 10275 | 0.179 | 0.277 | 0 |
| Nürburgring Nordschleife | 41571 | 0.102 | 0.566 | 59 |

### Desktop controls

With the wrong course selected, **Record lap** remained disabled. Selecting the matching course in **Tracks** enabled the short start in **Driving guide**. Approach is the distance upstream along the centreline. Alignment is the dot product of the car's forward direction with the course tangent after placement. Each completed attempt produced a separate rolling lap, a matching finish photo and a share package with its saved vehicle configuration.

| Course | Machine | Approach (m) | Alignment | Time (s) | Photo |
|---|---|---:|---:|---:|---|
| Gheo Interlagos GP | Windows, initial | 1080.03 | 0.9994 | 195.036 | external |
| Gheo Interlagos GP | Proton | 1080.03 | 0.9994 | 195.214 | external |
| Spa-Francorchamps GP | Windows, initial | 1080.02 | 0.9996 | 274.268 | external |
| Spa-Francorchamps GP | Proton | 1080.02 | 0.9996 | 274.507 | external |
| Suzuka GP | Windows, initial | 1080.00 | 1.0000 | 246.069 | external |
| Suzuka GP | Proton | 1080.00 | 1.0000 | 246.319 | external |
| Marina Bay GP | Windows, initial | 1079.99 | 1.0000 | 224.535 | external |
| Marina Bay GP | Proton | 1079.99 | 1.0000 | 224.685 | external |
| Nürburgring GP-Strecke | Windows, initial | 1080.00 | 1.0000 | 224.974 | external |
| Nürburgring GP-Strecke | Proton | 1080.00 | 1.0000 | 225.209 | external |
| Nürburgring Nordschleife | Windows, initial | 1079.99 | 1.0000 | 822.266 | external |
| Nürburgring Nordschleife | Proton | 1079.99 | 1.0000 | 823.097 | external |

### Reset and teleport during timing

Each course also had two separate rolling starts with the native recorder and the manager closed. Opening speeds ranged from 43.8 to 44.6 km/h on the initial Windows build and 43.8 to 44.7 km/h on the revised Proton build. The car then braked to a stop beyond the line while the timer was still running. In One Lap a reset discarded the attempt. In Continuous a 10 m teleport cleared the timing state and returned to **Ready** for a fresh forward crossing. None of the 24 attempts produced a JSON file or a pending upload.

## Large recordings and server identity

An 821.545 s Windows Nordschleife lap contains 41,078 samples over 20,811.85 m. Its 49,466,232 bytes of JSON plus the car setup compressed to 10,985,914 bytes in the HTTP test package. The server produced all 208 splits. The longer circuit needs higher storage and analysis limits. The clock, sample interval, start classification, crossing detection, distance and speed calculations are unchanged.

The isolated HTTP test ran with one CPU, no external network, a read-only container and a private empty database. It sent actual GP-Strecke and Nordschleife laps. A retry of the Nordschleife package during analysis returned the same ID. Peak memory for the container, including the temporary in-memory database, was 863.33 MiB on the first run and 835.04 MiB after the stripe search adjustment, against a 1,280 MiB limit. A separate 54,000-sample memory test used a repeated trace to size the analysis path. The repeated trace has no sporting result.

| Request in the isolated server | Result |
|---|---|
| Unknown map revision, Sprint layout or wrong gate for the selected layout | HTTP 400 |
| Same trajectory fingerprint under the other layout with its gate and reference | HTTP 409 |
| GP-Strecke driving data with a distinct fingerprint and Nordschleife metadata | Incorrect finish line, absent from the valid leaderboard |
| Matching package submitted again | HTTP 200, same lap |
| Comparison across the two layouts or a Nürburgring leaderboard without a layout | HTTP 400 |
| Valid original recording for each layout | One independent first place on each layout, original download byte-for-byte identical, configuration ZIP containing just the submitted car setup |

### Long laps without a setup

When the native setup file was absent, a long Windows lap imported as JSON but the library and uploader applied the 24 MiB network limit to that local file. The library now reads up to 64 MiB of JSON. Only an oversized JSON request uses gzip. The archive checks both the wire size and the expanded size. A truncated, invalid or multi-member stream is rejected. ZIP and photo requests retain their original format. The Windows HTTPS fallback also passes the encoding header.

Isolated inboxes used the longest file by byte count from each original Nordschleife run, keeping the matching photograph and omitting the setup. The test broke the connection after the server stored the recording. The next attempt recovered the photo on the existing ID. A third check skipped it. Both originals and photos downloaded intact, the configuration endpoint returned 404 and the only ranking was Nordschleife. A separate container run sent the large Windows JSON and added its matching setup ZIP during analysis. That kept one ID and peaked at 955.91 MiB including the temporary database.

| Original capture | JSON bytes | HTTP body bytes | Encoding |
|---|---:|---:|---|
| Windows | 49,466,232 | 12,276,806 | gzip |
| Steam Deck | 21,463,639 | 21,463,639 | identity |

Repeating the missing-setup test with the revised Deck build used 21,198,203 bytes of JSON. The upload retained that exact byte count. The retry recovered the photograph on the same ID, the Nordschleife result ranked once and the configuration endpoint returned HTTP 404. The GP-Strecke leaderboard stayed empty.

The SteamOS suite also exposed a race between consecutive POST requests. The client could read the first reply before the server released the upload slot, then receive HTTP 429 on the next request. Holding the handler open after its reply reproduced the failure on Windows. The server now releases the slot after storage and before sending the ID. The regression test submits the photo while the first handler is still open. Simultaneous uploads and the per-minute request rate remain bounded.

## Invalid submissions

A private loopback site started from a copy of the archive. For each of the six layouts a generated trace crossed a stripe near the physical test station, with a smooth excursion of 2.35 m beyond the stripe at its peak. These are server fixtures. The native recorder discards the actual cut without creating a lap file.

The site reported **Track exit** on all six submitted cuts. Each was visible in the correct library and absent from its leaderboard. Resubmission returned the same ID. Changing just the map version or layout to an unrecognized value returned HTTP 400. Checks also covered direct links, empty leaderboards, the original link for lap 84, and pagination of the historical Interlagos results.

An additional HTTP test used the first real continuous lap from each layout and machine. For each of these 12 recordings the test submitted the original identity and then each of the five other complete identities, changing the level, layout, revision, reference and gate together. Every case started with its own empty database. The test verified all six libraries and rankings for each case. The 12 correct submissions ranked. Among the 60 relabelled recordings, 42 were excluded for an incorrect finish line and 18 for a track exit. Neither Nürburgring layout accepted the other layout's driving data as a ranked lap.

The archive retains a recording with recognized metadata and failed driving checks for inspection. Its trajectory fingerprint remains reserved. Submitting the unchanged path under a different layout after that returns HTTP 409, including when the corrected identity arrives second. It cannot change the layout of the existing entry. Unknown revisions or layouts rejected at intake do not create an entry.

## Import and recovery

### Release evidence

The final manager imported 24 recordings from each machine into two private test libraries. The test only marked the continuous laps for sharing on isolated copies. Each first attempt stored a lap on a loopback site and interrupted the connection before the photo could be attached. On the Deck the first upload was a Marina Bay recording. Its photo was attached to the existing ID after reopening the manager. Both queues resumed all 18 uploads and emptied. The six single laps on each machine stayed private, with no server ID.

The combined site held 36 unique shared native laps. The 48 imported JSON files retained all original fields, with the manager's vehicle dependency data added. There were 48 distinct photo hashes and one common configuration hash for the chosen Sunburst. All shared JSON, photo and vehicle files downloaded byte for byte as imported. Configuration ZIPs contained just the vehicle save and its information file.

Each machine also submitted six private copies of its desktop recordings to the test site. Repeating the operation returned the same IDs. Across the 48 native and 12 desktop recordings, all 60 finish images had distinct SHA-256 digests. The 48 shared tests had 48 distinct trajectories and one entry each in the appropriate ranking. The other 12 captures remained local. The combined database passed SQLite's integrity check with 143 recordings, 137 setups, 65 photos and no missing reserved photo. The 20 excluded recordings consisted of the 14 historical exits and the six new test cuts.

| Private site | Library | Ranked | Excluded |
|---|---:|---:|---:|
| Interlagos GP, including 89 historical records | 98 | 83 | 15 |
| Spa GP | 9 | 8 | 1 |
| Suzuka GP | 9 | 8 | 1 |
| Marina Bay GP | 9 | 8 | 1 |
| Nürburgring GP-Strecke | 9 | 8 | 1 |
| Nürburgring Nordschleife | 9 | 8 | 1 |
| **Total** | **143** | **123** | **20** |

Both computers opened the detail and analysis links for all 143 recordings and verified the available configuration ZIPs against the individual vehicle saves. All 15 pairs of different layouts returned HTTP 400 for a comparison. The read-only checks covered the six different outlines, calibration points, pagination, sorting, positions, leader gaps, driver records, the 12 static web assets and lap 84 with its original bytes, photo, setup and 5,656 samples. The reports from both systems had SHA-256 `6ad6ff8596065f4d5a18b60e82e8843f2b03924a39b632f33a6d8f2734dce4fd`.

Headless Chrome on Linux rendered 49 pages from the 143-record archive. Each layout had a library, leaderboard, native recording, both desktop recordings, an excluded cut, a single-lap analysis and a comparison. The last page was the original link to Interlagos lap 84. The twelve desktop recordings showed their corresponding finish photos and setup links. Cuts appeared in the library with **Track exit** and stayed out of the leaderboards.

At 390 × 920 and 1350 × 880, a single tab retained the search and six filters for each layout through the detail page and back, both via **Leaderboard** and via browser history. The tests revisited the layouts in reverse order. Each comparison used a native and a desktop recording from each machine. Both sizes passed reference changes, four photo loads, section counts, cursor and zoom controls, and rendering checks for the map, speed and time difference.

After the final runs the Deck returned to Interlagos with its original rally Sunburst stopped within 0.02 m of its starting position. Continuous was selected, recording was stopped and sharing was off. The test recordings were archived privately. The original inbox and preferences were preserved.

### Earlier build

The test manager used isolated storage and a private copy of the archive. All unattended drives had sharing disabled in the game. The import test used copies with the sharing marker on the three continuous laps per layout. Each One Lap recording remained private. The server accepted the first lap and deliberately dropped the connection before storing the image. A fresh manager process then resumed the queue against the same archive.

On each machine the manager imported 24 native laps and resumed all 18 pending uploads. The first upload on each machine kept its original ID and acquired the missing photo. All twelve private recordings had no server ID. Across both machines there were 48 distinct native files, 48 distinct external images and 36 unique archived lap IDs. Import added `vehicle_dependencies` and preserved all native fields. For every uploaded lap the JSON and photo downloads matched the imported files byte for byte. The configuration ZIP contained just the matching `.pc` and its `info_*.json` metadata. The recorded setup had SHA-256 `e27c23558b1dcdfceda60403c56d315939d74fbaf925c84016ec02112d7c24fa`.

The test checked the archive page, telemetry, track identity, section times, same-layout comparison, sort order, gaps to the leader and driver bests on each layout. The six search and filter states were independent within one browser tab. A comparison between GP-Strecke and Nordschleife, Suzuka and Marina Bay, or Interlagos and Spa returned HTTP 400.

The browser checks used a private snapshot with 89 historical laps, 6 cut fixtures, 18 native uploads and 6 desktop uploads from Windows. Each desktop recording was copied before manual upload. A second request with the same package returned the existing ID. The input copies and recorder output were kept separate.

Headless Chrome 157 on Linux rendered the library, leaderboard, individual lap, ineligible cut, analysis, desktop recording and four-lap comparison on all six layouts. The comparison used the three native laps and the desktop recording for that layout. The six comparisons each showed four finish photographs. The tests included 390 px and 414 px phone widths. A separate direct link to Interlagos lap 84 still showed 1:53.106. A browser session and a [repeatable JavaScript test](tests/public_leaderboard.js) checked filter restoration. An additional run of the same page script with the staged API responses checked the search, all six facets, gaps and driver bests, including switching between the two layouts on the same level.

A second private snapshot contained 137 recordings, including the 18 Proton uploads. Reanalysis after the stripe search change preserved all 137 original records, 131 setups, 59 photos, splits, validity and eligibility decisions. At both 1350 x 880 and 390 x 920, an isolated Chrome session set all six filters and a separate search on each layout, followed **Details**, checked the loaded photo and configuration link, and returned through **Leaderboard**. The test switched courses using the page selector, revisited them in reverse order in the same tab, checked the exact filtered rows and gaps and cleared each filter set. A second pass at each size returned with the browser's Back command and restored the same selections. The test also compared four recordings at once on each course, changed the reference, chose another lap at the cursor and zoomed in and out. The script checked the section count, four loaded photographs and nonblank map, speed and time difference charts after loading each comparison. Chrome initially applied a minimum window width of 500 px. The repeated sessions used a virtual screen and verified the actual page width and height at each visit.

### Import after a Windows handover

During a separate repeat on Windows the maintainer took back the game during the Suzuka single attempt. The test stopped the car and cancelled the incomplete attempt. It left the original sharing preference and continuous mode in place. The 11 completed test recordings, their setups and their external photos were moved out of the game inbox after checking each copy by SHA-256. No unfinished lap entered the staging archive.

An isolated copy of the final manager then imported those 11 recordings together with 13 from the earlier Windows build. The revised set covered all four Marina Bay and GP-Strecke files plus three continuous Suzuka laps. The remaining Suzuka single and four laps each on Interlagos, Spa and Nordschleife came from the earlier run. The test process could connect only to its own loopback server and used copies outside the game folder. Eighteen shared records, nine from each build, resumed after an interrupted photo upload. The server kept the first Nordschleife ID and the six private laps stayed local. All 24 photos were distinct. JSON downloads and the photos and car files matched the corresponding local imports byte for byte.

The same separate server accepted the six earlier Windows desktop recordings. Repeating each request returned the same ID. All 24 shared results had telemetry, complete splits, a matching setup and photo and an entry in the correct leaderboard. The server excluded the six generated cuts. This tests file compatibility across builds. It does not replace driving with each build.

## Comparing the two machines

### Release evidence

The Windows set in the tables above contains 327,889 samples across the 11 revised and 13 initial recordings. The Deck set contains 177,486 samples from 24 revised recordings. Each file started at zero and ended at its stated simulation time. The penultimate sample was on the approach side. The recorded opening and closing points were at most 1.181 m past the line on Windows and 1.855 m on Proton. Lap median intervals ranged from 20.0 to 33.5 ms on Windows and 39.0 to 50.0 ms on Proton.

The largest time difference between independent drives was 1.814 s on the second Nordschleife lap. On Proton the path was 2.649 m longer and mean speed was 0.190 km/h lower. At 25%, 50% and 75% of each lap's own recorded distance, the elapsed times differed by 0.347, 0.648 and 1.358 s respectively. The difference grew before the finish. Replaying a common file provides a separate check of the calculation.

Each runtime downloaded and analysed the same twelve first laps, one from each platform on each course, from the combined test archive. Both agreed on all 127,165 projected positions and four per-wheel limit decisions per position, as well as file hashes, trajectory fingerprints, times, distances, peak speeds, events, eligibility and splits. This establishes agreement for the sampled inputs. The Windows driving coverage is listed at the top of this report.

### Earlier build

The 24 native files from each machine held 376,808 samples on Windows and 186,026 on Proton. In all 48 files the first timestamp was zero and the last was exactly the reported duration. The sample before the finish was on the approach side. The recorded opening and closing points lay at most 1.035 m past the line on Windows and 1.514 m on Proton. Each lap's median sample interval was between 16.5 and 33.5 ms on Windows and between 36.0 and 47.0 ms on Proton. The recording loop keeps every crossing and targets 20 ms otherwise, subject to the available simulation frames.

Both Python runtimes separately analysed the same twelve downloaded files, the first continuous lap from each machine on each layout. All 142,024 samples agreed on projected distance along the course and limit decisions for each wheel. Source and trajectory digests, time, length, peak speed, eligibility, event lists and splits agreed exactly.

The largest time difference between independent drives was 1.635 s on the Nordschleife recovery lap. On Proton the measured path was 1.755 m longer and its mean speed was 0.174 km/h lower. Comparing elapsed times at 25%, 50% and 75% of each recorded distance gave differences of 0.346, 0.555 and 1.200 s. This diagnostic uses interpolation between the actual path samples. It shows the two drives were already diverging over the lap. It does not change the result, reference line or sampling rule.

## Packages and offline tests

The Windows suite used `python -B -m unittest discover -s tests -v` with the desktop dependencies, a Lua 5.1 VM and Node 20.10.0. It ran 216 tests with three skips in the working tree. A second run in an isolated source bundle restored both optional lap fixtures from Git history outside the working tree. That run had one skip for a POSIX permissions check. No tracked recording changed. The Qt checks used a separate home and offscreen rendering. The Windows offscreen plugin needed the Windows Fonts directory in `QT_QPA_FONTDIR` to match normal text sizing. A separate six-profile walkthrough with simulated installation states checked Tracks, Overview, Driving guide and Diagnostics at 1280 x 800, 1100 x 690 and 780 x 545. All four pages fit without horizontal scrolling and enabled buttons retained keyboard focus.

The same isolated test bundle ran 216 tests on SteamOS with three skips for Windows file locks, exit-time replacement and Windows signature verification. The POSIX check ran there. The input archive SHA-256 matched on both machines (`99f9aa0220df915dedb393c273ed696208a7328b42d67798168fc68ca15a2daf`). The same source bundle produced both installers and the signed update.

The packaged Windows and Linux executables verified the installed recorder and all six layouts. The Windows installer ran in isolated directories for a clean install and for an upgrade from 2.0.0. The signed update was verified separately from the installer, including replacement at exit. No package contains any of the GheoLei archives.

The portable Windows and SteamOS executables each opened twice with separate user profiles and the Qt offscreen plugin. On each system a 1.x-style Desktop folder contained a copy of one Interlagos recording and its three attachments. The private test inbox had one actual One Lap recording for each layout. After the first import and restart each library held seven matching sets of four files. All 28 hashes were stable on each machine. The old files, privacy setting and selected Nordschleife layout were intact. No upload or publication receipt was created.

Chrome tested the download dialog for all six selections at 360 × 740 and 1280 × 800. The dialog showed the three expected package links and checksums, five map sources and the Nürburgring selection instructions. The tests checked the dialog width, keyboard focus on close and scroll position on reopen.

| Rubinho 2.1.0 file | Bytes | SHA-256 |
|---|---:|---|
| `Rubinho-Setup.exe` | 40,458,955 | `c677d1526ff5d7035706c3dec38ebc93006ce15ab29984b5d3c6d555196054a6` |
| `Rubinho-Recorder.exe` | 40,681,936 | `9667e975e52848aefe5b40d942b048465617310108d1c27c27bf980ff7e3821d` |
| `Rubinho-Lap-Recorder-Windows-x64.zip` | 40,753,612 | `12f9711c93362cc7c16a18f474cb13d89fbb53b4ec72a4c3974239175d7c486e` |
| `Rubinho-Installer-Linux-x86_64.tar.gz` | 62,061,285 | `4f2c597ce351e284bcea33065c9619aa12847469fafe29d4b340ae60d982e285` |
| `latest.json` | 640 | `8622da0f6df70f3d978fb61eee7c340c32ee50c5157f928dba2aeaabd205469e` |

## Published release

The remote `main` branch reached [8ec9815](https://github.com/vcaldo/rubinho/commit/8ec98155afe8729d7c649b6686e69fd59b0c9e9d) by fast-forward. The source manifest for the 50 server files had SHA-256 `6960cbcbfeeb7b63dd001cad02410bec07d1d3944a807158796910c96354dd9e`. The 2.1.0 image passed isolated HTTP tests locally and on the server with an empty database. A SQLite online backup of the live 2.0.0 archive passed integrity checks on the host and off the host. Both copies had SHA-256 `e90fcffb65d5ee45e53e1493e169ca946bff3b0b5eaff658fd6f3aaa05d42486`.

The rollout preserved the previous code and five downloads and installed the signed manifest last. Docker Compose rebuilt only Rubinho. The container started on December 27, 2026 at 16:53:18 UTC, passed its health check and ran as user 10001 with a read-only root filesystem. Its application files and the mounted downloads matched the release manifests.

All five downloads passed GET and HEAD checks over HTTPS with the byte counts and hashes above. The published dialog listed five distinct GheoLei sources. An isolated Windows 2.0.0 client authenticated the published 2.1.0 update, waited for release of the busy executable, replaced it and retained the old copy. The 2.1.0 client reported no newer version. This did not update the maintainer's Windows app. On SteamOS the downloaded package matched the one tested. The existing Rubinho menu entry now starts the 2.1.0 executable. The previous entry was backed up and the 1.7.0 files remain available.

The public leaderboard pages and API accepted the original [Interlagos](https://rubinho.dibre.fun/leaderboard?track=interlagos) and [Spa](https://rubinho.dibre.fun/leaderboard?track=spa) selections without a layout. They rejected Nürburgring without an explicit layout and eight unsupported variants with HTTP 400. Chrome on Linux rendered the six leaderboard links, the Suzuka and Nordschleife libraries, [lap 84](https://rubinho.dibre.fun/laps/84) and its [analysis](https://rubinho.dibre.fun/analyze?ids=84) over HTTPS. The historical lap still showed 1:53.106.

After the background analysis completed, Windows and SteamOS independently checked the public archive at 16:56 UTC. The reports were byte-identical with SHA-256 `fd08a3833685bec6ebff8bc487650890f9ba30d84adf86ac67f83f764af76a63`. They verified pagination, ordering, positions, leader gaps, driver records, exclusion of exits and direct links. All six outlines, the 12 static assets, and lap 84 with 5,656 samples, splits, original download, external photo and configuration matched the private rehearsal. The configuration ZIP contained the vehicle save and its companion metadata.

| Public leaderboard at that check | Recorded | Ranked | Excluded |
|---|---:|---:|---:|
| [Interlagos GP](https://rubinho.dibre.fun/leaderboard?track=interlagos&layout=gp) | 104 | 90 | 14 |
| [Spa GP](https://rubinho.dibre.fun/leaderboard?track=spa&layout=gp) | 0 | 0 | 0 |
| [Suzuka GP](https://rubinho.dibre.fun/leaderboard?track=suzuka&layout=gp) | 0 | 0 | 0 |
| [Marina Bay GP](https://rubinho.dibre.fun/leaderboard?track=marina-bay&layout=gp) | 0 | 0 | 0 |
| [Nürburgring GP-Strecke](https://rubinho.dibre.fun/leaderboard?track=nurburgring&layout=gp) | 0 | 0 | 0 |
| [Nürburgring Nordschleife](https://rubinho.dibre.fun/leaderboard?track=nurburgring&layout=nordschleife) | 0 | 0 | 0 |

The empty pages are the public results at rollout. All test uploads, including the cut fixtures and the historical Spa checks, stayed in the private archives. The three original GheoLei downloads still matched the map digests above after publication.

The second online backup passed SQLite integrity and foreign key checks and had SHA-256 `7fe3aa52231f6a71091786992a2a2c4a79e40f2e542164a6ab5514a1efe9e4a2` both on and off the server. It contained every previous row in the recording, setup and photo tables unchanged, including 102 original recordings, 102 setups and 30 photos. Two new public submissions arrived with their setups and photos. The 104 analyses were current and no photo was pending.

All 102 historical eligibility decisions, exclusion reasons, validity flags and split arrays matched. The decompressed analyses retained all previous values, including 556,925 samples, 2,227,700 wheel readings, 4,488 split entries and 813 events. The only new field in those views was the GP layout label. The service had no restarts or out-of-memory events during the checks.
