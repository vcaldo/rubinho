# Rubinho Installer 2.0.0 validation

The checks below ran on 2026-12-26. Test profiles, recordings, HTTP servers and package staging directories were isolated from the player's files. No public laps, maps, updates or installers were published.

## Results

| Environment | Result |
|---|---|
| Windows 11 x64, Python 3.12.10, Qt 6.11.3 | 203 tests, successful with 3 skips. Real Windows sharing violation, Lua 5.1, update validation, file replacement and Qt checks ran. |
| Windows with no desktop dependencies on the Python path | 203 tests, successful with 13 skips including 10 Qt tests. The native installer and headless logic remain independent of PySide. |
| Ubuntu 24.04 x86-64 on WSL2, Python 3.12.3, Qt 6.11.3, LuaJIT | 203 tests, successful with 5 skips. Includes a real permission denial as a non-root user and a temporary Proton directory tree. |
| Optional research suite on Windows | 250 tests passed separately. The desktop packages contain no study code. |
| Physical Steam Deck | Preliminary read-only checks only. The screen was 1280 × 800. Qt initialized in an isolated virtual environment. BeamNG 0.41.0.0.332972 was in single-player Freeroam on Spa with an armed native recorder. The session was left alone. Later SSH attempts timed out. |

Both main runs skipped two optional historical lap cases because the source files were absent. Windows skipped the POSIX permissions case. Linux skipped the Windows file lock and two Windows updater cases. Run Windows test invocations sequentially. Concurrent runs compete for the same player-vehicle lock.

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
- Exercised the real HTTP handler on loopback with temporary SQLite databases. Simulated a lost reply after accepting a lap, a pause before the photo, retry after restart, missing setups, rejection and manual confirmation. A photo-only retry left one server lap and its original car setup. Downloaded the actual Windows installer and Linux package through the local site and verified HTTP lengths and SHA-256 against the packaged files.

## Remaining live checks

The PC game and its MCP endpoint were reserved. No game session, map, installed mod or player profile was changed on either machine. No new in-game 2.0.0 recording, real Deck package launch, physical Deck permissions test or public signed update was verified. The Linux tests above used WSL2.

When a Deck is available and idle, use a dedicated checkout as described in [the bench instructions](../experiments/BENCHES.md#setup). Check the game build, level, vehicle and idle state. Close the game and launcher before installing. Verify the bundled mod on Gheo Interlagos, then start a private lap with the manager closed. Check the forward crossings, native JSON, setup, PNG and absence of a publish marker. Reopen Rubinho, verify the import and export, then restart it to check for duplicates. Keep test laps private.

See [the build instructions](../README.md#build-the-desktop-packages) for the main test command. Run the separate study with `python -B -m unittest discover -s experiments/tests -v`. The distributables and their checksum list live outside Git.
