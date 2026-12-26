# Rubinho Installer 2.0.0 validation

The checks below ran on 2026-12-26. The live drive used the Steam Deck. Migration, export and upload tests used isolated profiles and loopback servers. No test recording, setup, photo or map was published.

## Results

| Environment | Result |
|---|---|
| Windows 11 x64, Python 3.12.10, Qt 6.11.3 | 204 tests, successful with 3 skips. Real Windows sharing violation, Lua 5.1, update validation, file replacement and Qt checks ran. |
| Windows with no desktop dependencies on the Python path | 204 tests, successful with 13 skips including 10 Qt tests. The native installer and headless logic remain independent of PySide. |
| Ubuntu 24.04 x86-64 on WSL2, Python 3.12.3, Qt 6.11.3, LuaJIT | 204 tests, successful with 5 skips. Includes a real permission denial as a non-root user and a temporary Proton directory tree. |
| Optional research suite on Windows | 250 tests passed separately. The desktop packages contain no study code. |
| Physical Steam Deck, SteamOS x86-64, Python 3.14.6, Qt 6.11.3, LuaJIT | 204 tests, successful with 10 skips. The POSIX permissions case ran on the device. The packaged app also ran independently of the test environment. |

All main runs skipped two optional historical lap cases because the source files were absent. Windows skipped the POSIX permissions case. Linux skipped the Windows file lock and two Windows updater cases. The Deck also lacked Node.js for five browser checks, which ran on Windows and WSL. Run Windows test invocations sequentially. Concurrent runs compete for the same player-vehicle lock.

## Installation and interface

- Built the Windows NSIS installer, Windows portable ZIP and Linux tarball with PyInstaller 6.22.3. Inspected both Windows payloads and the Linux archive for the native files, both calibrations, GUI assets and Python license. Checked that game maps, keys, test profiles and research files were absent.
- Installed into temporary Windows directories with `/S /PORTABLE`. Tested a fresh extraction and an upgrade over a separate build of 1.7.4 from `a51b4c0`. Verified the executable version and preservation of the optional update flag. Started and cleanly closed both packaged Windows applications twice without Python on PATH. The normal Start menu, uninstall registration and interactive wizard were not installed into the player's profile.
- Windows process checks correctly blocked both a new ZIP and a 1.7.4 fixture update while the real game or launcher was open. The test target remained unchanged. A matching ZIP could still be verified. Offline tests used temporary folders to cover a closed game, a launch during staging, an unreadable process list, a competing ZIP, a stale profile, disabled copies, missing maps, unsupported releases and changed GP gates.
- The Linux package installed into a temporary Proton prefix, reported the absent maps, verified the mod and preserved its bytes and modification time on a second installation. Tested default and custom XDG locations. Launched the packaged Qt app on a separate 1280 × 800 X11 display with an isolated home and no development environment. The main window measured 1110 × 720.
- Exercised all seven pages using Qt widgets on Windows and Linux at 1280 × 800, 1100 × 690 and 780 × 545 logical pixels. Checked keyboard focus, button sizes, horizontal overflow, error recovery, privacy, the live map indicator using simulated poll replies, a published recording with an image, queue retry, shutdown during a write and rejection of a second instance.

## Recording and delivery

- Compared the four generated native payload members against 1.7.4. All four SHA-256 digests matched. Only the ZIP version marker changed. No lap timing, speed, damage or gate measurement was changed.
- Ran native Lua in an offline game harness, including a new private One Lap session with no manager poll, forward crossings, a saved lap, a photo request and no publication marker. This checks the extension logic but does not exercise a real renderer.
- Generated an old library with the actual 1.7.4 importer, driver history, sharing defaults, car setup, PNG and pending marker. Launched the packaged 2.0.0 app twice in that isolated profile. Verified the originals, one imported lap, photo, setup and preferences. Removing the delivered marker from the new copy did not resurrect it on restart.
- Tested absent directories, corrupt settings, redirected desktops, conflicting files, partial staged copies, interruption before the migration ledger was written, log rotation and a blocked log path. Checked that a private capture and a failed privacy save could not start a new automatic upload.
- Exercised the real HTTP handler on loopback with temporary SQLite databases. Simulated a lost reply after accepting a lap, a pause before the photo, retry after restart, missing setups, rejection and manual confirmation. A photo-only retry left one server lap and its original car setup. Downloaded all three packages through the local site and verified HTTP lengths and SHA-256 against the packaged files.

## Steam Deck with Proton

- Used a [dedicated bench checkout](../experiments/BENCHES.md#setup). Checked single-player Freeroam, build 0.41.0.0.332972, Spa, the stationary Vivace, an idle native recorder and private capture before changing the session. The packaged installer preserved the unversioned build. An explicit source install returned exit code 4 while BeamNG was open. The ZIP still matched the backup byte for byte.
- Closed BeamNG before running `python3 -B -m installer --install` and `python3 -B -m installer --verify`. Both the source and packaged checks verified 2.0.0 and the existing GP releases of Gheo Interlagos (2026-11-18) and Spa (V11122026). No map was installed or replaced. The sharing preference stayed private.
- Started the packaged executable on the physical 1280 × 800 display with an isolated home. Verified default and custom XDG directories, first installation in a separate Proton prefix, repeated startup and the original files after migration. Using SteamOS Fontconfig removed the build host's parser warnings. Rendered all seven Qt pages with the actual game and mod checks and a read-only view of the installation. None needed horizontal scrolling. The map indicator went from unknown to confirmed, warned on a different selection and recovered when Interlagos was selected again.
- Restarted the Windows game through Steam and loaded Gheo Interlagos. With the manager closed, issued the One Lap HUD command over loopback during a controlled AI run. The temporary route kept every point from `human_20261219_230824_832250_lap_002.json`. Its saved player setup was unavailable on the Deck, so the test used the factory Sunburst asphalt rally manual specified by the recording. The two timed laps used aggression 0.9, racing on, Realistic mode and the usual extra lap of route. The AI bench reported 144.788 s and 140.301 s, 180.2 km/h and zero damage.
- The independent GP gate produced one private rolling lap of 140.255 s with 3,438 samples. Checked forward movement at both ends, the native JSON, the exact setup hash, the external PNG and absence of a publish marker. The AI bench times at the first script point. These are different timing references.
- Ran the packaged app twice on an isolated copy of that capture. It imported one recording, retained the configuration and photo, and queued nothing automatically. Verified the four-file export. Against a loopback archive, the service rejected a mismatched test author. With the recorded driver, a simulated timeout after accepting the lap left the photo pending. A fresh queue scan resumed only the photo. Repeating the upload found the existing lap, and the downloaded setup and PNG matched the imports.

The PC game and its MCP endpoint stayed reserved. Live driving checks used the Deck only. The physical UI checks used Qt on the Deck's gamescope X11 display. A separate KDE Desktop Mode session was not exercised.

## Publication

The [public archive](https://rubinho.dibre.fun/) and desktop downloads were updated after verifying a backup of the preceding site and release files. Tested the candidate image with an isolated database and downloads mount. The deployed service became healthy on the existing archive volume and retained all 75 public laps. Verified all three installer links, displayed sizes and SHA-256 values on the public pages. Checked HTTPS HEAD and GET responses for all five release files against the build.

Published the Windows update executable before switching the signed manifest. The 1.7.4 updater accepted the production signature, downloaded the executable and reused the verified stage. Its exit helper waited for an exclusive lock in a temporary 1.7.4 installation, updated it and kept the previous executable. The updated application opened twice and preserved the migrated files. The 2.0.0 updater reported no newer version. The signature authenticates the update manifest and executable digest. Windows Authenticode was outside this check.

See [the build instructions](../README.md#build-the-desktop-packages) for the main test command. Run the separate study with `python -B -m unittest discover -s experiments/tests -v`. The distributables and their checksum list live outside Git.
