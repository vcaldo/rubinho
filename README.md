# Rubinho

Record, share and compare laps on **Interlagos, Spa, Suzuka, Marina Bay and Nürburgring** in BeamNG.drive 0.41. Drive in single player with the game alone. The Windows or SteamOS manager imports the native recordings, photos and car setups afterwards. The AI bench and racing-line study remain Interlagos projects.

## Components and entry points

Run Python commands from the repository root. The recorders, headless installer, server and bench use Python 3.12 and the standard library. Only the desktop interface and distribution use [PySide6 Essentials and PyInstaller](installer/requirements.txt). For development, install those requirements in a virtual environment. End users can run either package without installing Python.

| Component | Entry point | Dependencies and responsibility |
| --- | --- | --- |
| Public site | [web/server.py](web/server.py) via `python -B -m web.server` | SQLite, shared formats and analysis, track calibration and dashboard viewer assets. Use Docker Compose for production. |
| Native recorder | [rubinhoRecorder.lua](recorder/mod/lua/ge/extensions/rubinhoRecorder.lua) through the Rubinho controls | [recorder/native.py](recorder/native.py) embeds the timing lab, setup, photo helpers and course spec. The installed ZIP only needs single-player BeamNG and the map. |
| Recordings manager | `python -B rubinho_recorder.py` | [manager/app.py](manager/app.py) scans the native inbox, binds pictures and setups, and manages the upload queue and signed updates. MCP is optional for desktop controls. |
| Desktop packages | [Windows](installer/setup.ps1) and [SteamOS](installer/build_linux.py) | PyInstaller bundles the app, libraries and native recorder. The Windows installer uses NSIS. [installer/setup.py](installer/setup.py) installs the mod and checks local courses. |
| BeamNG AI bench | `python -B ai_lap.py --lap FILE` | [bench/ai.py](bench/ai.py), [beamng/lapLab.lua](beamng/lapLab.lua) and single-player MCP. See [launch checks](LAUNCH.md). |
| Local viewer and other recorders | `python -B -m dashboard`, `python -B record_lap.py` and `python -B record_telemetry.py` | [Dashboard](dashboard/README.md), MotionSim UDP or single-player MCP, respectively. |

[shared/](shared/) owns telemetry, lap validation, the package and photo formats, projection and comparable metrics. [beamng/](beamng/) owns MCP, vehicle snapshots, route handling, capture and the simulation clock. [tracks/](tracks/README.md) defines each layout and explains how to calibrate another one. The [experimental optimizer](experiments/README.md) is a separate consumer. No release step runs or installs it.

Run `python -B -m unittest discover -s tests -v` for the main offline suite. Use a Lua 5.1 VM for the queue and mod checks. Install Node to include the chart, lap details and leaderboard checks in that command. See the [layout validation report](LAYOUT_VALIDATION.md) and [previous installer checks](installer/VALIDATION.md).

## Public lap library

Select a layout in the top navigation. The available rankings are [Interlagos GP](https://rubinho.dibre.fun/leaderboard?track=interlagos&layout=gp), [Spa GP](https://rubinho.dibre.fun/leaderboard?track=spa&layout=gp), [Suzuka GP](https://rubinho.dibre.fun/leaderboard?track=suzuka&layout=gp), [Marina Bay GP](https://rubinho.dibre.fun/leaderboard?track=marina-bay&layout=gp), [GP-Strecke](https://rubinho.dibre.fun/leaderboard?track=nurburgring&layout=gp) and [Nordschleife](https://rubinho.dibre.fun/leaderboard?track=nurburgring&layout=nordschleife). Search by driver or vehicle. A direct link such as `/laps/84` selects the recorded layout automatically, including for historical Interlagos links. Open a row to see the lap, car, selected parts, tuning and available downloads. The website is read-only. Publish from Rubinho Installer or `record_lap.py` with a public driver name. No account is needed. Names are self-reported. Desktop packages include the original vehicle save. Older JSON-only recordings remain available with their original data.

### Analyze public laps

Choose **Analyze Lap** in the [library](https://rubinho.dibre.fun/) or [leaderboard](https://rubinho.dibre.fun/leaderboard). Choose **Compare Laps**, check two to four recordings from the same layout, then press the button again. Drivers, vehicles and setups can differ. The first selection is A. Change **Reference** to move another lap to A. **Copy link** shares the ordered selection at `/analyze?ids=ID,ID`. One ID opens an individual lap.

- Select the setup status on a lap card to compare its vehicle model, installed parts and effective tuning with A. Changed rows appear first. **≠** marks each value that differs from A. **Empty slot** means no part was installed. **Unknown** means the recording lacks that information. A confirmed difference takes priority over missing data. Matching factory and manual settings count as equal. Livery, colors and configuration file metadata are excluded. The lap details page retains the file SHA-256 for download verification.
- Hover over any chart or the map, then click or tap to pin. Use the arrow buttons or Left/Right with a canvas focused. Unpin or press Escape to resume inspection. Drag the map, zoom with +/− or the wheel, and use Fit. Chart zoom centers on the sample. Use the slider to pan and Full lap to reset.
- **Map** defaults to **Fastest by section** for two to four laps with the same clock and start type, **Lap color** for mixed clocks or starts and **Speed** for a single lap. In **Fastest by section**, each stretch of the reference line takes the color of the quickest lap in the corresponding **Corner groups** row, including any straight in that group. Hover or tap to see each time and the gap to the runner-up. White marks a tie at the displayed millisecond precision. Gray means at least one time is missing. Neither counts as a win.
- The charts start with **Speed**, **Cumulative Δ vs A** for comparable laps, **Driver actions**, **Engine RPM** and **Gear**. **Steering**, **Pedals** and **G-forces** follow. Charts without data are hidden.
- Hover over, focus or tap the **?** beside a chart title for a quick explanation. Select **Chart guide** next to the map controls to jump to **How to read the charts** below the lap breakdown.
- **Driver actions** shows one strip per lap. Select a strip to inspect that lap at that distance. In comparisons, the turn labels use the fastest lap’s color when there is a winner. Switch **Pedals** between **Applied** and **Driver input** to change both charts. Clutch use appears in **Driver actions** only.
  - Each sample shows one action, in priority order. Handbrake and brake engage at 2% travel, clutch at 50%, full throttle at 98% and partial throttle at 2%. **Coast** means none of those thresholds was met. Check **Pedals** for simultaneous inputs.
  - Both throttle and brake readings are required. Missing data and telemetry gaps leave blank stretches. The chart is hidden if no recording has both signals.
- Speed is in km/h. The average is recorded distance divided by lap duration. Map coloring uses recorded speed, longitudinal G or pedal application when available. Each lap keeps its color and line pattern across the comparison charts. Select a speed in the toolbar to highlight that lap on the charts and map. Select it again to restore all laps. Pedals and G-forces are split by channel so the values for each lap are visible together. Select channels, switch between applied and input pedals, inspect wheel contact and jump to estimated exits or kerbs. A dash means unavailable.
- Individual charts use driven distance. Comparisons use the same projected circuit distance and interpolated forward crossings as the local dashboard. Sections start at reference zero, which can differ from the recording gate. The accumulated delta sums the displayed 100 m section times (including the short last section), stops at the first missing split and can differ slightly from the total due to rounding. Green means faster than A. Wall time and simulation time have separate rankings and no cross-clock deltas. Slow motion affects wall time. Legacy start lines can differ.
- Corner groups use the project's informal boundaries. Entry and exit are the first and last speeds inside the group with a measured boundary crossing. Estimated apex speed uses a sample within 3 m of the strongest reference bend, measured using directions five segments before and after it. This is a geometric estimate for the group. Minimum speed and its gear are separate. Brake is the first applied reading ≥10% and power the first ≥90% at or after minimum speed. Positions are reference metres.
- Each track and layout has its own library and leaderboard. The leaderboard only includes analyzed laps that complete the course in the racing direction and pass the server checks. Times, personal bests and gaps are grouped by clock and start type. Filter by driver, vehicle, configuration, clock, start or track limits. The leaderboard hides detected exits by default, including historical ones. Choose **Include exits** for the combined ranking or **Track exit** for flagged laps only. **Clear filters** restores **Valid only**. Positions, gaps and driver bests reflect the current filters. Each layout remembers its search and filters in this browser tab when session storage is enabled. Shared links omit those filters. Switching layouts clears the comparison.
- **Track exit** uses the four-wheel rule and 0.35 m allowance. **Valid** means the lap passed the server checks and no exit was detected. This includes laps through sections with uncertain painted edges. **Pending** laps stay out of the ranking until checked. Changing the event threshold only affects inspection.
- The server verifies the declared level, layout, map revision and gate, then checks the trajectory and tyre data against the bundled calibration. It cannot authenticate the player's installation. [Course rules](tracks/README.md) describe the checks, legacy fallback and limitations.


### Windows installer

**Rubinho Installer 2.2.0** installs and verifies the native recorder. The mod records with BeamNG alone. Open the app after driving and keep it open while it imports and sends laps. All desktop packages include Python and Qt. Get the package for your system from the [download dialog](https://rubinho.dibre.fun/) when available. Check the displayed SHA-256 against the file you downloaded.

For a portable Windows installation, extract the entire ZIP into a writable folder and run `Rubinho Lap Recorder.exe` inside. Keep `_internal` next to it. This skips Start menu shortcuts and uninstaller registration. Recordings and preferences still use your Windows profile.

1. Run BeamNG.drive 0.41 once to create the user folder. Close the game, its launcher and any older copy of Rubinho. Run `Rubinho-Setup.exe` as your Windows user. The default installation is `%LOCALAPPDATA%\Programs\Rubinho`. Open **Rubinho Installer** from Start.
2. Follow **Overview**. If Rubinho cannot locate BeamNG, use **Manage User Folder** in its launcher. In **Settings → Choose folder**, select the active folder above `mods`. A missing manual location stays selected until you change it or choose **Use automatic detection**.
3. Choose **Install Mod** or **Update mod** if prompted. **Check again** and `python -B -m installer --verify` are read-only for mod and map files. They work with BeamNG open. Installing or replacing a ZIP requires a successful process check immediately before the write. Close both the game and launcher. A matching mod stays in place. An unversioned build counts as current only if its files match. The packaged installer leaves a version it cannot identify in place. Back up your custom changes before confirming **Reinstall mod** in the app. A source maintainer can explicitly run `python -B -m installer --install` to replace a recognized Rubinho ZIP with unknown version metadata.
4. In **Tracks**, select your layout. **Get map** opens GheoLei’s page for [Interlagos](https://buymeacoffee.com/gheolei/e/577459), [Spa-Francorchamps](https://buymeacoffee.com/gheolei/e/570029), [Suzuka](https://www.beamng.com/threads/suzuka-circuit-free.111784/), [Marina Bay](https://www.beamng.com/threads/singapore-marina-bay-circuit-free.112962/) or [Nürburgring](https://www.beamng.com/threads/nordschleife-n%C3%BCrburgring-2026-free.111335/). With the game closed, use **Install ZIP** to add the original download. Rubinho checks the archive and calibrated layout. It never replaces a map. Enable one compatible release per circuit in BeamNG’s Mod Manager. Both Nürburgring layouts use the same ZIP. Choose GP-Strecke or Nordschleife in the HUD and match that choice in Tracks.
5. Check **Uploads** before driving. New installations start private. Existing users keep their saved choice. On **Overview** or **Tracks**, use **Open BeamNG** for the selected verified track. Windows starts `Bin64/BeamNG.drive.x64.exe -nosteam`. SteamOS starts app 284160 through Steam and Proton. Both open Freeroam at the map's default spawn point. Choose the most recent vehicle from the BeamNG selector, another recent configuration, a saved `.pc` under `vehicles/<model>` via **Browse**, or **BeamNG default**. The selector history can differ from the last car driven. You can change cars in the game. Choose the Nürburgring layout in the HUD after a fresh launch.
   With BeamNG already open, **Switch track** uses the local MCP server for this action only. Enable **Options → Advanced → Enable MCP server** in single player. Finish or cancel recording, save any changes and stop the car. Changing maps ends the current session and reuses the car's saved configuration when available. On the same map the car stays in place. Check the layout and press **Record** when ready. Follow **Driving guide** or the [in-game instructions](#beamng-controls-and-hud). You can close the installer for the entire drive.
6. Reopen Rubinho. **Recordings** checks the inbox about every five seconds. Choose a lap to review the car setup and photo, use **Open folder** or use **Export lap** to save an additional ZIP containing the available JSON, original share ZIP and matching photo files. Keep the share ZIP intact. Its `vehicles` folder contains the saved configuration. See [START HERE.txt](installer/START%20HERE.txt).

**Diagnostics** reports the game, mod, track and active map separately. An installed track does not establish which map is running. Without a verified live report from the optional single-player connection, check the map in the in-game HUD. An open game only prevents ZIP changes. You can import and upload with the game closed.

### Steam Deck

In Desktop Mode, extract **Rubinho-Installer-Linux-x86_64.tar.gz** into a writable folder. Keep the entire `Rubinho-Installer` directory together, including `_internal`. Run the `Rubinho-Installer` executable directly on SteamOS. If necessary, enable execution in **Properties → Permissions**. BeamNG.drive itself runs through Proton. Use the same Overview, Tracks, Uploads and Recordings steps as on Windows. To update the app, extract a fresh package to a separate directory and check the mod again.

The default game folder is `~/.local/share/Steam/steamapps/compatdata/284160/pfx/drive_c/users/steamuser/AppData/Local/BeamNG/BeamNG.drive/current`. For another Steam library, select its `current` directory in Settings or set `STEAM_COMPAT_DATA_PATH` to its `compatdata/284160` directory. Only the game files belong in that prefix.

For development or a headless checkout, the standard-library installer works without Qt. Add `--user-folder "/absolute/path/to/current"` for a custom profile. Without `--map-zip` it installs only the recorder and its sharing preference. The optional last two commands check the Spa release specifically. Use `gheo_interlagos/gp` for Interlagos.

```sh
python3 -B -m installer --install
python3 -B -m installer --verify
python3 -B -m installer --install --track gheo_spa_2026/gp --map-zip ~/Downloads/Gheo_Spa_2026V11122026.zip
python3 -B -m installer --verify --track gheo_spa_2026/gp
```

### Local files and upgrades from 1.x

The desktop library has moved off the Desktop. Update shortcuts, backups, scripts and dashboard paths that referred to `Desktop/rubinho-laps`. Diagnostics opens the library, configuration and logs. Back up the entire data and configuration directories including hidden entries. The app creates directories as needed. Empty or relative XDG variables use the defaults below.

| Purpose | Windows under `%LOCALAPPDATA%\Rubinho` | SteamOS and Linux | Linux default |
|---|---|---|---|
| Recordings, photos, setups, `.rubinho-pending` and `.rubinho-published` | `data\recordings` | `$XDG_DATA_HOME/rubinho/recordings` | `~/.local/share/rubinho/recordings` |
| Migration history and running-instance lock | `data` | `$XDG_DATA_HOME/rubinho` | `~/.local/share/rubinho` |
| App choices in `desktop.json` and CLI defaults in `sharing.json` | `config` | `$XDG_CONFIG_HOME/rubinho` | `~/.config/rubinho` |
| Rotating `recorder.log` | `state\logs` | `$XDG_STATE_HOME/rubinho/logs` | `~/.local/state/rubinho/logs` |
| Disposable cache, reserved for future use | `cache` | `$XDG_CACHE_HOME/rubinho` | `~/.cache/rubinho` |

If LocalAppData is unset, Windows uses the user profile’s `AppData\Local`. The app currently needs no persistent cache. Its data, settings and queue have no retention limit. Windows keeps the optional `auto-update.enabled` flag beside the executable. Setup checks the registered installation and, when none is registered, the old `Desktop/Rubinho Lap Recorder` portable folder for this choice. The program filename remains `Rubinho Lap Recorder.exe` for the existing updater. The native ZIP, preferences, inbox, screenshots and saved vehicle configurations **stay in the active BeamNG user folder**. Uninstalling the app leaves the library and game data in place.

**Upgrade procedure**

1. Close the 1.x app before installing or opening 2.0. A portable copy can stay in its old location. Do not run both versions on the same inbox. The first launch checks the old Desktop library, including the Windows shell Desktop, OneDrive locations and Linux desktop location from `user-dirs.dirs`. The app also checks `~/.rubinho/desktop.json` and `~/.rubinho/sharing.json`. The existing CLI and setup can read these settings before the first launch.
2. Migration copies regular files through temporary siblings, preserves timestamps and checks SHA-256 before making each copy visible. It accepts identical existing files and retains newer settings at the destination. Original files, old logs and portable programs stay where they were. A pending marker requires a matching recording and migrates after its attachments. Keep `migration-v2.json` with the library. It remembers processed paths across restarts, including delivered markers. Additional files with new names are picked up on later launches.
3. Import and upload wait until migration succeeds. On an error, use **Open location** and, for conflicts, **Open other copy**. Close the old app, ensure cloud files are available offline, check storage space and write permissions, then **Retry**. For a partial or conflicting destination, move one complete set to a separate backup folder, including its JSON, share ZIP, photo files and any related pending markers. Restore missing originals beside the old queue. Compare both sets before choosing which to keep. Never combine unrelated files with the same name. To share a separately retained private lap later, place the complete set under unused names in the library and review it in Recordings first.
4. For a nonstandard legacy location, copy the old library including its hidden queue to an empty `~/Desktop/rubinho-laps` in your current profile, keeping a separate backup. Reopen 2.0 and verify the imported laps, names, photos, setups and pending uploads. Do not delete the originals while resolving problems. Leave linked folders and unrelated files outside the library. If you ran an older Windows manager inside a separate Proton prefix, look under its `pfx/drive_c/users/steamuser` for the old Desktop and `.rubinho`. Copy the settings into `~/.rubinho` only when there is no existing preference with that name. Keep both versions separately otherwise. Reselect the active BeamNG folder in Settings if the saved path uses a Windows drive letter.

The default for a missing publication choice is now private. MCP desktop controls are opt-in for each session. The GP gates, simulation timing, reset handling, AI bench, lap JSON formats and MotionSim timing are unchanged.

### Finish photos

Starting with Rubinho 1.4.0, the desktop recorder and `record_lap.py` take one picture when a lap finishes. The site shows the photo in **Details** and **Lap analysis**, including comparisons. The library and leaderboard do not load images for lap rows. In the local dashboard, select a recording and open **Finish photos** in the sample panel. Select a photo to open the full PNG. Refresh after a capture or upload finishes. Older laps still open without a picture.

BeamNG.drive 0.41 Steam in single player renders a separate 768 × 432 view of the player car. The native mod requests it directly. Desktop recorders use MCP. The driver keeps the same camera and controls. If the external render is unavailable, Rubinho requests an in-game screenshot instead. **Driver view** can include the HUD and may show only part of the car. Capture happens shortly after detection, so the photo is not an exact timing frame.

Keep the game rendering through the finish. A minimized game can defer screenshots until a later scene is visible. The manager ignores a native **Driver view** if its modification time differs from the original lap JSON by more than six seconds. It keeps the original files and imports the lap and available setup without that image.

Photos follow the lap's sharing settings. **Publishing shares the picture publicly**, including with **Upload all laps** and manual Python uploads. Turn off publishing for private laps. Python recording stays local by default. Use `--no-photo` to skip capture in a MotionSim session. The UDP-only option `--no-vehicle-save` skips all MCP calls, including photos.

Capture and upload run in the background. The original recording is saved even if the picture fails. A failed capture is reported on the lap. A network interruption can leave **Photo upload pending** on the website while the lap is already available. Keep the [matching files](#file-format) together for retries. The local dashboard reports the latest upload status. An image rejected by the archive stays local. A missing photo cannot be reconstructed by photographing a different lap.

### BeamNG controls and HUD

**Native mode** runs entirely in single-player BeamNG. In **One Lap** with the manager closed, press **Record** anywhere on a supported layout. Drive through the yellow line, complete the layout in the racing direction and cross again. **Cancel** discards the attempt. No MCP server or external process is required. To install from source or refresh after an executable-only update, launch `python -B rubinho_recorder.py` and click **Install Mod**. This creates `mods/RubinhoRecorder.zip` in the selected user folder. Remove that ZIP with the game closed to uninstall the mod.

The native recorder uses the first simulation frame across the selected time trial's start node 5. The approach is untimed. A forward crossing opens a lap. The next forward crossing after a full circuit closes it. The HUD defaults to **One Lap**. Choose **Continuous** before arming to start a new lap on the very same sample, with no reset or placement. The recorder tags entry speed ≥0.5 m/s as `rolling` and lower speeds as `standing`. Duration, distance and top speed retain their original definitions.

In **Continuous**, stop and hold the brake before pressing **Record**. **Record** in Continuous and **Restart** in either mode place the car 1,080 m before the timing line, even with the manager closed. From idle, stop before restarting. Hold the brake until the HUD prompts you to drive. During an active lap, **Restart** can return a moving car to that point. Normal finishes and recovery after an invalid lap never move the car.

The Continuous HUD counts saved laps. The opening drive produces no file. With publishing enabled at capture and import, Rubinho queues a separate upload for each completed lap. Keep the manager open to upload while driving. **Stop** (the **Cancel** binding) ends the session and drops only the unfinished lap. After three valid finishes, stopping halfway through the fourth leaves three saved laps and their uploads intact. The HUD remembers the selected mode.

Interlagos retains its 17.5 m gate half-width and 11 ordered checkpoints of radius 45 m. Spa uses 8 m and 20 checkpoints of radius 12 m. Since 2.1.1 the first checkpoint is at the exit of La Source so both sides of the hairpin count in the mod and the archive. Kerb contact alone is allowed. The recorder still rejects a four-wheel exit on the initial crossing and discards a **One Lap** attempt on an exit.

In **Continuous**, a four-wheel exit during a timed lap shows **TRACK LIMITS EXCEEDED** in yellow and turns the running timer yellow for the rest of that lap. Finish the circuit to save it with `track_exit: true` or press **Stop** to abandon it. The next lap starts immediately with a white timer. The library keeps flagged laps, their photos and setups under the usual privacy settings.

A reverse return, missing or out-of-order checkpoint, jump, reset, car switch or 30-minute simulation timeout still discards the attempt. In Continuous a yellow banner replaces the timer while the recorder waits for another crossing after a discard. A car or layout change ends the session. A one-lap attempt needs another **Record**. See [measurements and limitations](tracks/README.md).

The active user folder holds `settings/rubinho/laps/ID.json` (human telemetry with `level`, `layout`, `map_version`, `start`, `clock`, `gate`, `reference` and a `human_native_` run ID), an optional matching `.setup` snapshot and a `.publish` marker for shared attempts. Images use `screenshots/rubinho/rubinho_ID.png` or `rubinho_ID_current.png`. Import retains the originals, marks completed IDs with `.imported` and uses the existing desktop photo metadata and retry queue. A missing setup leaves a JSON-only lap. MotionSim still uses elapsed wall time and its session-specific line. The comparison page identifies both methods and suppresses time differences across clocks.

1. In single-player Freeroam, select your vehicle and configuration. The mod uses player one's custom display name, then the online player name BeamNG provides. If neither is usable, enter a **Fallback driver** in the manager.
2. Under **Options → Controls → Gameplay**, search for **Rubinho**. Bind each action to a wheel, joystick or keyboard button. The mod assigns no default keys.
3. Add **Rubinho Lap Recorder** in the UI Apps editor. At Nürburgring, choose **GP-Strecke** or **Nordschleife** here each time you load the level. On the other tracks the app is optional. It shows the driver, recording stage and publishing setting. The panel fades during the approach and timed lap. Hover to bring back the contrast. In-game notifications also work without the app.

Click the pencil next to the driver in the HUD before recording, enter a name and choose **Save**. **Auto** restores the BeamNG name. The override stays in `settings/rubinhoRecorder.json` and only applies to new laps.

**Desktop short start** records one lap independently of the mode saved in the HUD. Keep the manager open and enable **Options → Advanced → Enable MCP server** in single player. Select the matching layout in **Tracks**, then enable **Driving guide → Connect to BeamNG for this session**. Wait for the active layout to match. Never use MCP during a multiplayer session.

| Action | Effect |
|---|---|
| Record lap | Stop and hold the brake. Rubinho places the current car 1,080 m before the timing line. Wait for the prompt to drive. |
| Cancel lap | Discard the current attempt and any pending restart. Saved laps stay intact. |
| Restart lap | Discard the attempt and return to the short start in one press, even while driving an armed or timed lap. Hold the brake through placement. From idle, the car must be stopped. |

The first forward crossing starts the simulation clock. The next valid crossing saves one lap. Restart repeats the position, speed, heading and setup checks. An ordinary vehicle reset, switch or teleport still invalidates the run. The same driver is used in the JSON, share ZIP and upload queue even if the profile later changes.

### Native validation on BeamNG 0.41

See [Spa and Interlagos release validation](SPA_VALIDATION.md) for the 1.7.0 matrix. The following earlier tests predate the continuous mode and native exit check.

On 2026-12-25 the Steam build recorded two AI-driven single-player laps using the native controls with the desktop manager closed. MCP launched the AI and triggered the controls. Both native durations matched the independent bench run to the displayed millisecond. These were integration tests, with estimated track exits on both laps.

| Vehicle | Configuration source | Simulated time | Samples |
|---|---|---:|---:|
| Cherrier Vivace | Public lap 81, verified .pc | 131.569 s | 3,948 |
| 2020 Hirochi CCF, Rework 1.2.5.2 | Local site configuration ZIP, verified against installed files | 135.227 s | 4,237 |

Reset and a 10 m teleport each discarded an armed attempt. The manager imported both laps, photos and setups. Local HTTP tests exercised upload, comparison and configuration-only downloads without posting test laps to the public leaderboard. The first shot caught the fence. The second used the revised track-side camera. Offline tests cover reverse crossings, checkpoint order and interrupted uploads.

For the 1.6.0 refactor, the same native Lua ran in single player on Windows via MCP and from the installed ZIP on Steam Deck under Proton. The manager stayed closed during capture. These were AI-driven integration laps. The desktop import on Windows and the manager scan on the Deck found the new files. A local web container served identical photos and configuration-only downloads. No test uploads went to the public site.

| Station | Car | Native lap | Samples | Photo | Default two-lap bench, rolling |
| --- | --- | ---: | ---: | --- | ---: |
| Windows | Sunburst | 131.213 s | 4,084 | Driver view after focus returned | Short-start check only |
| Windows | Sunburst | 133.655 s | 4,601 | External | 131.176 s |
| Steam Deck | LeGran | 139.719 s | 3,755 | External | 136.588 s |

Native timing starts on the first forward GP crossing. The bench uses the script gate and reports its second timed lap. These are separate measurements. Both default runs ended with zero damage.

The remaining manual check is a cold game start with MCP disabled, a human-driven lap with wheel or Deck bindings, HUD interaction and framing on more cars. Keep the game visible until the finish photo is written.

### Recorder updates

On Windows, select **Install signed app updates on exit** in setup or toggle **Settings → Update the app on exit**. The preference is stored as `auto-update.enabled` in the installation folder. Automatic updates are off by default and independent of lap publishing.

Rubinho checks at launch and every six hours while idle. **Check for updates** works with automatic checks off and asks before downloading a newer version. After the recorder confirms a verified download, close it normally and wait a few seconds before reopening. The updater replaces only the recorder executable. It preserves the previous executable as `Rubinho Lap Recorder.exe.previous`, along with the original track, settings, pending uploads and recordings. If the check or download fails, keep using the installed version and retry later. The update requires Windows PowerShell, a writable installation folder and HTTPS access to rubinho.dibre.fun.

### Reproduce a setup

Open the lap page, check the game version and install the listed dependencies. **Download configuration** (`GET /api/laps/ID/configuration`) includes only the original `.pc` and optional companion JSON. Copy its `vehicles` directory into the active BeamNG user folder, keeping the relative paths and preserving existing files. Restart BeamNG, open Vehicles and choose the indicated vehicle and configuration. **Full package** also includes the lap. For automated checks, `vehicle_config.prepare_vehicle` verifies the original configuration hash, selected parts and effective tuning, including defaults. It backs up the current vehicle before replacement.

Mod detection follows the selected JBeam parts and main part to their source archives. Unresolved parts are listed separately. External assets, scripts and transitive dependencies may require additional mods. Check the original mod descriptions. A repository link points to the author's resource and may offer a different version.

### Recover desktop uploads

**Uploads → Automatically publish new laps** sends pending uploads and new public recordings. The native recorder reads the choice in `settings/rubinho/publish.json` when you start. It adds a `.publish` marker only for a public capture. Automatic import requires the app’s permission too before it can queue an upload. A private capture stays private when you turn this on later. A name missing from the lap and Settings keeps that recording local. Uploads warns when the game choice needs to be applied again.

Turn off automatic publishing to pause the queue. An in-flight request may still finish. Automatic retries run about once per minute for connection failures. Reopen Rubinho to resume after closing. Use **Retry now** after correcting a failed item or **Send queued** to confirm a one-time send while automatic publishing is off. Originals stay local on rejection. Unreadable markers and unrecognized drivers or sites stay on hold. Use **Open queue** to identify the file. Check its original settings and destination before deciding whether to publish manually. No BeamNG session or MCP connection is needed.

**Recordings → Upload lap** publishes only the selected recording. **Uploads → Upload all laps** checks every local recording, including private ones. Both require confirmation. A manual selection is not added to the automatic queue. Repeat the same operation after an interruption. Rubinho checks the archive for matching trajectory, time and speed samples before posting. It can resume just a pending finish photo or attach a missing setup to a matching lap. A completed upload is skipped. When a share ZIP exists, it takes precedence over its matching JSON. Unpaired `human_*.json` and `lap_*.json` files use the original driver or the fallback name.

The Recordings page remembers a confirmed public lap number in `.rubinho-published` for the exact file and destination. This allows **View on site** to work after restarting. The receipt is local history. Every retry still checks the server. Missing history never triggers an upload.

Public packages include telemetry, driver name, the original vehicle configuration, companion metadata when available, parts, tuning, the detected mod inventory and available finish photo. Vehicle mod archives stay local. Review driver-view photos for HUD information before publishing.

On Windows, a Python certificate verification failure when contacting rubinho.dibre.fun triggers one retry through the system curl.exe. HTTPS verification remains enabled for lap checks, uploads and signed updates. If both clients fail, check the system date and certificate chain.

**Diagnostics → Open logs** opens the [state directory’s logs folder](#local-files-and-upgrades-from-1x). `recorder.log` rotates at 2 MiB with three previous files, about 8 MiB total. Entries are limited to 1,024 message characters. They include times, recording filenames, operation names, exception types, HTTP status codes and public IDs. The logger masks the home directory, URLs and common credential fields and omits tracebacks. Review filenames before sharing a log. Logging failures do not stop recording, import or upload. Old 1.x logs remain under `~/.rubinho`. BeamNG manages its own logs.

### Publish from the Python recorder

Use Python 3.12 from the repository root. Sharing uses only the standard library. The following commands work without BeamNG running.

```powershell
python -B record_lap.py --author "Alex" --upload laps/lap_20261219_143104.json
python -B record_lap.py --author "Alex" --upload "C:\path\human_example_share.zip"
python -B record_lap.py --author "Alex" --upload-dir laps
python -B record_lap.py --configure --author "Alex" --server https://rubinho.dibre.fun
```

Replace the example filename with your own. Folder mode tries every JSON file directly in the folder, reports each result and exits with a nonzero status if any failed. Network failures, timeouts, HTTP 429 and server errors get two retries. Rerunning the command is safe.

Only `--configure` writes defaults to `sharing.json` in the [user configuration directory](#local-files-and-upgrades-from-1x). Options on other commands override them for one invocation. The default server is https://rubinho.dibre.fun. Use HTTPS for public servers. Recording stays local by default and requires no name.

```powershell
# Use the saved author for one recording session.
python -B record_lap.py --auto-upload
# Or persist automatic publishing for future sessions.
python -B record_lap.py --configure --author "Alex" --auto-upload
python -B record_lap.py
# Turn it off again.
python -B record_lap.py --configure --no-auto-upload
```

The usual recording and MCP requirements still apply during capture. Each completed lap is saved before the background worker sends it. The worker retries transient failures every minute and on new laps. After Ctrl+C, resume with auto-upload enabled and the same output directory, author and server. Keep the original files and the hidden `.rubinho-pending` directory together. Unqueued recordings stay private. A permanent rejection or queue write error leaves the original available for manual submission. No timing, finish-line or JSON format changes are required.

### Public HTTP API

All paths are relative to https://rubinho.dibre.fun. Responses are JSON except for attachments. The public API has no client authentication. Any HTTP client can submit a valid recording with a driver name. Use `/laps/ID` for a shareable web page.

The library, leaderboard and track endpoints accept the same `track` and `layout` parameters as the ranking links above. Always include a layout for `track=nurburgring`. Interlagos GP is the default for existing clients. Append `&before=ID` to the same query when paging. A missing or incompatible course on a modern upload is an error.

| Method and path | Request and result |
| --- | --- |
| `GET /api/tracks` | Supported track slugs, level IDs, layouts, release IDs and display names. |
| `GET /api/leaderboard` | Eligible laps by default, fastest first within each clock and start type. Use `include_exits=1` on every page to also rank laps excluded solely for track limits. Their `eligible` flag remains false. Each row adds position, gap_s, driver_best, configuration, setup_hash and validity. Continue with the previous next_before ID. The browser reranks filtered rows. |
| `GET /api/track` | Calibrated sections, terrain outlines, reference length and tyre allowance in metres. |
| `GET /api/laps/ID/analysis` | Human summary, points (v in km/h, t in seconds, d driven and s projected metres), wheel limits, events, alternate exit thresholds, splits, corner groups, minimum and average speeds. Use the existing metadata endpoint for setup data. Supports gzip. |
| `GET /api/compare?ids=A,B` | Two to four distinct numeric IDs on one layout, reference first. Returns ids, section length and delta_s arrays in the same order, starting at zero. Empty arrays indicate incompatible clocks or starts. Fetch individual analyses for overlays. |
| `GET /api/laps` | Returns `{total, laps, next_before}` with up to 50 metadata rows, newest first. Pass `?before=ID` using the previous `next_before` until it is null. |
| `GET /api/laps/ID` | Lap, driver, time, speed, distance, vehicle, clock, start, course identity and setup details. The site shows **Valid** when `eligible` is true, **Analysis pending** when null and the exclusion `reason` otherwise. The `validity` field describes tyre evidence (`clear`, `unknown` or `exit`). |
| `GET /api/laps/ID/configuration` | Vehicle-only ZIP with the saved .pc and optional companion info JSON. |
| `GET /api/laps/ID/download` | Returns the exact original bytes as a JSON attachment named `lap_ID.json`. |
| `GET /api/laps/ID/photo` | Returns the finish photo as `image/png`, or 404 when unavailable. The lap detail, submission and fingerprint check return `photo` as `external`, `current`, `pending`, `failed` or null. |
| `POST /api/laps/ID/photo` | Send the raw PNG with `Content-Type: image/png` and the same `X-Author` as the original lap. A matching retry returns HTTP 200. A conflicting submission returns HTTP 409. |
| `GET /api/laps/ID/setup` | Original BeamNG format 2 `.pc` attachment, or 404 for JSON-only laps. |
| `GET /api/laps/ID/package` | ZIP with original member bytes and validated paths, or 404 for JSON-only laps. |
| `POST /api/laps` | Send a single raw JSON file (`application/json`) or recorder package (`application/zip`) with Content-Length and `X-Author` containing a percent-encoded UTF-8 name (1–80 printable characters). An embedded driver must match. Returns `{lap, duplicate}` with metadata and a boolean. HTTP 201 creates a lap. HTTP 200 reports a duplicate. |

The first `POST /api/laps` can include `X-Rubinho-Photo: external/SHA256` or `current/SHA256` with the lowercase digest of the PNG, or `failed` for a capture failure. Only that original submission can reserve a photo. Send the image after the lap is accepted. SQLite stores it separately and never replaces an existing image. Images are limited to 4 MiB and 2048 × 1536 pixels, non-interlaced RGB8 PNG with only IHDR, IDAT and IEND chunks.

ZIP upload accepts one top-level lap JSON, its exact `vehicles/MODEL/NAME.pc` and optional sibling `info_NAME.json`. Limits are 24 MiB per request, 64 MiB for expanded lap JSON and 1 MiB per setup file. The API checks the recorded SHA-256 and model and rebuilds the ZIP with approved entries only. An identical JSON recording under the same name can gain its missing setup. A conflicting package for an existing trajectory returns HTTP 409. No upload replaces the first driver's files.

The server accepts legacy Interlagos MotionSim and supported human telemetry (`rubinho.telemetry/1`) files with `info` and `path`, including legacy and current vehicle metadata. The 24 MiB request limit also applies to JSON-only laps. If a long lap has no setup package and exceeds that limit, the manager sends the JSON with `Content-Encoding: gzip`. The server accepts one complete gzip member with up to 64 MiB of expanded JSON. Downloads, finish photos and duplicate checks use the original bytes and samples.

The server checks finite numbers, first-point orientation, point count, chronological times and summary values against the samples with rounding tolerances. The ordered x, y, z, t and v samples identify duplicates regardless of filename, whitespace or author. These checks do not prove a lap was driven in the game. Compare times only for compatible routes and starts.

Errors include 400 for invalid input, 404 for missing laps, 413 for oversized files, 415 for the wrong content type, 429 for busy uploads or over 60 requests per IP per minute, and 503 for unavailable storage. The proxy may return its own error body.

### Docker deployment

Vehicle downloads require an operator license review. For a release that explicitly permits redistribution, place the verified original archive and its redistribution terms under `downloads/mods/SHA256.zip` and `downloads/mods/SHA256.txt`, replacing SHA256 with the lowercase digest. The server verifies the digest and requires both files. The lap page links the matching version and its terms. Drivers cannot publish mods through lap uploads.

The Linode stack lives in `/opt/stacks/rubinho`. The app listens on container port 8080 with no published host port. Compose joins the existing Caddy network `beammp-manager_default` (override with `PROXY_NETWORK`). SQLite stores metadata and original files in `/data/laps.sqlite3` on the named volume `rubinho_archive`. Keep at least 5 GiB free on the host. Never use `docker compose down -v` when updating.

The release files live in `/opt/stacks/rubinho/downloads` mounted read-only at `/downloads`. Keep them outside the image and repository. For each installer, upload it under a temporary name, compare its SHA-256 with the build and rename it to `Rubinho-Setup.exe`, `Rubinho-Lap-Recorder-Windows-x64.zip` or `Rubinho-Installer-Linux-x86_64.tar.gz`. Deploy the matching application version. The download dialog shows only present, nonempty files with their computed sizes and digests. Verify the HTTPS downloads against the same digests. Keep maps out of installer packages, release manifests, Git and Docker images.

An authorized map mirror uses a separate, unlisted URL. Only with the author's permission for this channel, place the unmodified archive in `downloads/maps/KEY/Gheo_Interlagos.zip` on the host. Generate a fresh 22-character key with `python -c "from secrets import token_urlsafe; print(token_urlsafe(16))"`. Verify the SHA-256 against the approved file before publication. Keep the actual key out of source control, site navigation, the download dialog and the vehicle mod catalog. The site serves `GET` and `HEAD` at `/maps/KEY/Gheo_Interlagos.zip` and supports single byte ranges for interrupted downloads. Anyone with the URL can use it. Move the file out of that directory to withdraw the link. The installer continues to point to GheoLei's release page.

#### Publish a recorder update

1. Increase `VERSION` in `shared/release.py` using three numeric components. Never reuse a released version. Build with `installer/setup.ps1 -SignUpdate` using the [Windows build tools](#build-the-desktop-packages). The same build produces the installer, `Rubinho-Recorder.exe` and `latest.json`. The latter two files are the only ones required for an automatic update. Explorer shows the same product version on both executables. Signing checks that it matches the updater version.
2. Signing uses the non-exportable Windows user key container `Rubinho.Update.Release.v1` on the release machine. Keep that Windows profile available. Losing the key requires distributing a fresh installer with a new pinned public key. An unsigned build can still produce a standalone installer. The update signature is separate from Windows Authenticode.
3. Check all three file hashes after uploading to staging. Move the two executables to the persistent downloads directory first and replace `latest.json` last. Deploy the matching site and check the version, sizes and digests in the download dialog. Running an older client against the new release should offer an update. The current version must report that it is up to date.
4. Verify `GET /downloads/latest.json` and `GET /downloads/Rubinho-Recorder.exe` over HTTPS. Both also support HEAD. The manifest contains `version`, `size` in bytes, lowercase `sha256` and a Base64 RSA/SHA-256 signature over the ASCII string `rubinho/windows-x64/VERSION/SIZE/SHA256`. The client checks the signature, version, byte count and hash before staging the update. The exit helper checks the staged and installed file hashes again before replacement.

Back up SQLite before updating an existing installation (see below). The additive analyses table stores a compressed view per lap. A background worker processes missing entries serially. Changes to analysis code, shared Python modules or calibration invalidate the cache automatically. Originals and setup downloads remain independent. Analysis allows five concurrent requests, one computation at a time, 54,000 points, up to eight wheels per sample and 216,000 wheel readings per lap, 0.01–25,000 m, and 64 MiB uncompressed per view. The container allows 1,280 MiB for one concurrent upload and one analysis of a long lap. Unsupported analyses return 422, busy requests 429. Existing uploads remain downloadable.

Run these commands from WSL in the checkout to deploy or update just Rubinho.

```sh
ssh admin@172.233.123.150 'mkdir -p /opt/stacks/rubinho'
scp -r web dashboard shared tracks Dockerfile .dockerignore compose.yaml Caddyfile.rubinho admin@172.233.123.150:/opt/stacks/rubinho/
ssh admin@172.233.123.150 'cd /opt/stacks/rubinho && docker compose up -d --build --no-deps rubinho && docker compose ps'
```

For initial setup, point the domain to the host and append the block from `Caddyfile.rubinho` once to `/opt/stacks/beammp-manager/caddy/Caddyfile`. Keep the existing sites and the bind-mounted file in place. Back it up before editing. The running Caddy instance handles certificates, renewal and HTTP redirects. Validate and reload on the host only when changing the proxy.

```sh
docker exec beammp-caddy caddy validate --config /etc/caddy/Caddyfile &&
docker exec beammp-caddy caddy reload --config /etc/caddy/Caddyfile
curl -fsS https://rubinho.dibre.fun/api/laps
```

For an online backup, run the following in the server stack directory and copy the resulting database off the host.

```sh
docker compose exec -T rubinho python -c "import sqlite3; sqlite3.connect('/data/laps.sqlite3').backup(sqlite3.connect('/data/backup.sqlite3'))"
docker compose cp rubinho:/data/backup.sqlite3 ./backup.sqlite3
```

## Local telemetry dashboard

From the repository root, run the following command and open [127.0.0.1:8765](http://127.0.0.1:8765/). Ctrl+C stops the server.

```powershell
python -B -m dashboard
```

The read-only server runs on Python 3 (tested with 3.12) and binds to IPv4 loopback only. No packages, network services or running game are needed for analysis. Use `--port 8766` for another port or `--mod "C:\path\Gheo_Interlagos.zip"` for another copy of the mod. With the mod missing the recorded lines, speeds and measured wheel contacts still work. The server reads the original human files in `laps/`, new human files in `human_runs/` and measured AI laps under `ai_runs/ai_*/`. Older AI summaries have no measured positions and are ignored.

**Recordings** opens first. Switch to **Live** to follow the current recorder from this same checkout. Run one of the following commands in another terminal. You can start the recorder first, open Live mid-lap or restart the dashboard during a run.

| Command | Live session | Timing |
| --- | --- | --- |
| `python -B record_lap.py` | Human · MotionSim | Wall clock with pauses removed. The first pass is provisional until the recorder finds its line. |
| `python -B record_telemetry.py` | Human · Telemetry | Simulation time from the first forward gate crossing. |
| `python -B ai_lap.py --lap human_runs/FILE_NAME.json` | AI · Telemetry | Simulation time from the standing start, then rolling laps. |

Select a point on the live chart or map to hold it for inspection. **Follow live** returns to the newest sample. **AI target** shows the line sent to the game. The sidebar lists completed laps and links to files in the archive once saved. Switching tabs keeps the Recordings comparison, filters and camera. Closing the page or stopping the server leaves the recorder running.

For a demo without the game, run `python -B -m dashboard --demo` and select **Live**. See [Live telemetry and game checks](dashboard/README.md#live-telemetry) for the replay, signal handling, measurement limits and offline tests. All three recorders accept `--no-live` to run without publishing a preview.

### Inspect saved laps

- In **Recordings → Recording folders**, enter separate paths for human and AI recordings and select **Load folders**. Use an absolute path or a path relative to the repository, such as `experiments` for AI runs. The dashboard reads lap JSON files in that folder and its subfolders. Leave either field blank to restore its default archive. The selection survives a reload in the same browser tab.
- In **Recordings**, **Leaderboard** shows the fastest matching lap from each run. Filters for car, source, start type, clock and driver apply before ranking. For example, selecting **Standing** shows a run's standing start even if a rolling lap was faster. **Driver** appears only when a recording supplies a name. Select **Include exits** to show otherwise eligible flagged laps. **Clear filters** restores the default ranking.
- **Library** and **Leaderboard** show one card per `run_id`, with the best lap first. Select **1 more lap** (or the number shown) to see the rest in order of time and the gap to the best lap. Single laps and recordings without a known run ID stay separate. Ranking uses the full recorded time and displays milliseconds.
- Select any lap on the leaderboard to open it in **Library**. Expand a card there to inspect, download or compare laps from the same run with **+ Compare**.
- Match clocks and start types before comparing times. MotionSim uses wall time and does not identify a standing or rolling start. Older recordings without car details appear under **Unknown**.
- Select a recording, then hover over the map or the speed plot. Scroll to zoom, drag to pan, and use **Fit** to return to the whole circuit. **JSON** downloads the original lap. Refresh the archive after recording.
- For either telemetry recorder, inspect **Pedals**, **Steering** and **G-forces** on the same distance axis as speed. Click a chart and use the arrow keys to step through a shift. **Sample** shows position, gear, RPM, yaw rate, assist activity and individual wheel speeds, angles, loads and surfaces when available. Human recordings can also show **Driver input** alongside the applied controls. See the [common signal definitions](dashboard/README.md#common-telemetry).
- Select an event to zoom to the first sample. Contact comes from the game. Limits are estimates against painted lines. Set **Exit** to the minimum number of tyres fully outside, default four. Human MotionSim laps have no wheel measurements.
- Use **+ Compare** for a second lap. A is solid and B dashed. Both use the same speed scale. **AI target A** adds the geometry sent to the AI. With calibration, the plot uses common circuit distance and shows the time difference for the selected 100 m section when clocks match. The sample readout always shows that car's own distance and time.
- See [telemetry format and validation](dashboard/README.md) for units, measurement changes, limits, calibration and real-game checks.

## Save the car with a human recording

In BeamNG.drive 0.41, load the track in **single player**, enable **Options → Advanced → Enable MCP server**, select your car and apply your parts and tuning changes. No manual save is needed. Start either human recorder and wait for `Saved vehicle configuration` or `Reused vehicle configuration` and the file path before driving.

Each recorder reuses a Rubinho `.pc` when the model, selected parts and effective tuning match. Missing overrides use the defaults for the selected parts. Otherwise BeamNG creates a new file. It checks the file and model before recording, without moving the car, opening a menu or taking a thumbnail. All laps from that session link to the same file. **Restart the recorder after changing cars, parts or tuning.** MotionSim cannot detect those changes.

**Clean Up Saved Setups** in the desktop app counts files before asking for confirmation. It checks generated names and matching labels in both the `.pc` and companion JSON under the selected user folder, including Rubinho backups. Incomplete pairs are skipped. Lap JSONs and share ZIPs remain available for upload. For local replay after cleanup, restore the `vehicles` entries from the corresponding ZIP. Keep separate copies of any setups needed for recordings without ZIPs.

To find the save, open the active BeamNG user folder and follow the printed `vehicle_config_path`, for example `vehicles/sunburst2/rubinho_20261219_143312_123456.pc`. The usual Windows user folder is `%LOCALAPPDATA%\BeamNG\BeamNG.drive\current`. Keep the save with its companion `info_*.json` there. Each new lap JSON records the path, the SHA-256 of the file contents and the tuning values applied at recording time, including defaults.

If MCP is unavailable, the player has no car or the save cannot be verified, recording stops before collecting samples. A timeout may leave a file in the user folder. The recorder never retries the save. For UDP alone, run `python -B record_lap.py --no-vehicle-save`.

## Record a human lap with wheel contacts

The desktop recorder and `record_telemetry.py` show **TRACK LIMITS EXCEEDED** in the upper left and turn the in-game timer yellow for the rest of the lap and its result. The warning uses the dashboard's four-wheel estimate, including the 0.35 m allowance. It needs a matching calibrated track and wheel samples. No warning does not prove a clean lap. Timing, recording and publishing continue unchanged.

1. Load **a supported layout in single player** on BeamNG.drive 0.41. Enable **Options → Advanced → Enable MCP server**. Use Grid Start or the [manual short start](#experimental-short-start) and face the normal racing direction. Keep the game unpaused. Run only one recorder or AI experiment at a time.
2. Apply your setup and run `python -B record_telemetry.py` from the repository root. The recorder [saves the car](#save-the-car-with-a-human-recording) before arming the gate. The default yellow line is the selected time trial start/finish gate. No previous lap or data folder is required. To match a previous recording, use `python -B record_telemetry.py --reference laps/FILE_NAME.json` with an existing lap.
3. Drive through the yellow line. The first forward crossing starts the recording. Each subsequent valid crossing saves a JSON file under `human_runs/` and starts the next lap. Stop with Ctrl+C or use `--laps 1` for a single lap. A reset, teleport, vehicle change or timeout (default 900 seconds per crossing) ends the session. Completed files are kept.
4. Refresh the dashboard and select the human recording. For Interlagos only, pass the saved file to `python -B ai_lap.py --lap human_runs/FILE_NAME.json`.

**Interlagos timing.** The default gate is pinned to startNode 5 in the mod's `gameplay/missions/gheo_interlagos/timeTrial/001-InterlagosGPTT/race.race.json` at (-479.4905, -272.3583, 137.0773) m. Its horizontal normal points along the racing direction, opposite the road links. Grid Start is the spawn before the line. The GP gate is about 9.7 m past the dashboard distance origin. The 35 m gate and half-lap distance check use the existing crossing rules with a 4,309.945 m GP centreline. Earlier sessions used a recorded lap's gate. Match gates and clocks before comparing times. MotionSim and AI timing are unchanged.

This recorder uses the repository copy of `beamng/lapLab.lua` through MCP, leaves vehicle controls alone and needs no MotionSim setup. It supports `--port`, `--request-timeout`, `--timeout` and `--dir` like the AI script. The default timeout is 900 wall seconds. Custom directories are outside the default dashboard archive. BeamMP disables MCP in multiplayer.

## Build the desktop packages

Qt 6 via PySide6 Essentials provides the same widgets, keyboard focus, scalable graphics, fonts and accessibility interfaces on Windows and SteamOS. The controller handles worker results on the GUI thread. Filesystem checks, native import, large ZIPs and HTTP work run in background workers. Headless checks and the game do not import Qt. Use Python 3.12 x64 on the target OS and the pinned desktop requirements. A build needs neither a map nor a running game.

On Windows, install NSIS 3 with `makensis.exe` on PATH. From the repository root in PowerShell, run

```powershell
python -m venv "$env:TEMP\rubinho-package-env"
$python = "$env:TEMP\rubinho-package-env\Scripts\python.exe"
& $python -m pip install -r installer/requirements.txt
& $python -B -m unittest discover -s tests -v
& .\installer\setup.ps1 -Python $python
```

By default `Rubinho-Setup.exe` goes to `Rubinho-packages` next to the repository. Override the compiler or destination with `-Compiler` and `-Output`. [installer/build.ps1](installer/build.ps1) creates a portable ZIP. To test extraction without registration, shortcuts or mod installation use `/S /PORTABLE /D=C:\path\to\empty-folder` with the destination last.

On x86-64 Linux, use a build host compatible with the target glibc and Qt desktop libraries. The archive uses the system Fontconfig library already present on SteamOS so it can read the device's current font rules. Build in a Linux filesystem and keep the executable bit and symlinks in the tarball.

```sh
python3 -m venv /tmp/rubinho-package-env
py=/tmp/rubinho-package-env/bin/python
"$py" -m pip install -r installer/requirements.txt
"$py" -B -m unittest discover -s tests -v
"$py" -B -m installer.build_linux --output ../Rubinho-packages
```

Run either packaged executable with `--install-mod` to install and verify, or `--verify-install` for a read-only check. Add `--report-file status.txt` for a UTF-16LE report. Exit 0 confirms the recorder and a matching layout calibration. Exit 1 indicates a folder or recorder problem, including a disabled mod. Exit 2 means no map is present. Exit 3 means a map is disabled, ambiguous, unreadable or incompatible. Exit 4 means the game was open or its state could not be checked before installation. Setup can install the recorder before any track is present.

## Experimental short start

The [optional desktop controls](#beamng-controls-and-hud) use the 1,080 m short start and the same GP timing as the command below. Rubinho saves the JSON and share ZIP in the [user library](#local-files-and-upgrades-from-1x). For [vehicle replay](#save-the-car-with-a-human-recording), extract the `vehicles` entries into the recipient’s active BeamNG user folder and open the lap JSON with the dashboard or `ai_lap.py --lap`. Car and parts mods must be installed separately.

For **human telemetry**, stop your car in single player on a supported layout with MCP enabled and the game unpaused. Hold the brake. Use one of these commands to reset and place the current car facing forward. The first stops after placement. The second also arms the recorder for one lap after checking position, speed and heading.

```powershell
python -B record_telemetry.py --spawn-start 1080
python -B record_telemetry.py --spawn-start 1080 --laps 1
```

The explicit teleport uses BeamNG's safe placement and requires the calibrated mod for the default GP guide. Check ignition and gear after the reset. Adding `--reference FILE` uses that lap's approach and gate. Wait for the crossing prompt before driving when recording.

For manual placement, find a starting position offline. Place the car while the recorder is stopped. At 1,080 m the GP guide gives XY **(-115.80, 474.03)** on the uphill exit of turn 12. Face towards decreasing X and increasing Y, along **(-0.879, 0.477)**. Stop there, then arm the recorder.

```powershell
python -B record_telemetry.py --show-start 1080
python -B record_telemetry.py --laps 1
```

The guide measures back along the calibrated painted midline in XY from the GP gate. For a different gate, pass the same `--reference FILE` to both commands. That guide uses the recorded script in XYZ. Neither command moves the car. Manual placement avoids a queued reset during arming and leaves ignition, gear and setup under player control.

Accelerate through the yellow line. Only the first forward crossing opens the clock. The next valid one completes lap 1. Use `--laps N` for N complete files. The first file has no numeric suffix and is immediately usable in the dashboard, `ai_lap.py --lap` and the optimizer. Check the actual entry speed and path before choosing it. A rolling label describes the timing method, even if the driver barely accelerated. The approach is absent from the human path, time and peak speed. MotionSim still discovers its own line and uses a wall clock.

To check a single file with the calibrated mod installed, run `python -B -m experiments.racing_line.check_lap human_runs/FILE_NAME.json`. This offline command checks the rolling cut, course coverage, gaps, wheel support and human input geometry. It prints entry speed for review. It also accepts the AI summary or a measured AI lap. A passing wheel audit alone cannot establish repeatability or equal entry conditions.

For the **AI**, reserve the car in single player, load the matching vehicle and keep other recorders stopped. This command places the car and times one rolling lap.

```powershell
python -B ai_lap.py --lap human_runs/human_20261219_230824_832250_lap_002.json --short-start 1080 --laps 1
```

The input's first point still defines the gate. The AI starts on its own target, follows the remaining tail and crosses the gate before timing starts. Each timed file starts at a real crossing. The last lap supplies the result. Run-wide peak speed and maximum damage include the approach. Reducing the distance changes exposure to damage, exits and peak speeds. Keep protocols separate until the [alternating pilot](experiments/racing_line/SHORT_START.md) establishes whether entry conditions and gains are comparable.

## Record position and speed only with MotionSim

1. [Prepare the car and MCP](#save-the-car-with-a-human-recording). Open **Options → Protocols** and turn on **MotionSim UDP protocol**. Leave the address at `127.0.0.1` and the port at `4444`.
2. Run the recorder from this folder. It uses MCP before opening the UDP socket and for each finish photo.

   ```powershell
   python -B record_lap.py
   ```

3. Drive. When the script prints `Receiving data from the car`, it is working.
4. When you pass the same point on the track again, the lap is complete and is saved to `laps/`.
5. Press **Ctrl+C** to stop.

The script finds the finish line by itself on the first lap, near where you started driving on the track. It is not the circuit's official line, but it stays in the same place until the car is reset or the script is closed. Lap times within that period can be compared with each other.

### Options

| Option | Default | Purpose |
|---|---|---|
| `--port` | `4444` | MotionSim UDP port set in the game |
| `--mcp-port` | `29292` | MCP port for the vehicle save and finish photos |
| `--no-photo` | off | Skip finish photos while keeping the vehicle save |
| `--no-vehicle-save` | off | Skip MCP and save only `info` and `path` |
| `--dir` | `laps/` next to the script | Where laps are saved |
| `--min-lap` | `500` | Shortest lap accepted, in meters |

## File format

MotionSim writes each lap to `lap_YYYYMMDD_HHMMSS.json`, adding a numeric suffix on a name collision. [Finish photos](#finish-photos) leave the lap JSON and desktop ZIP unchanged. For example, keep `lap_20261225_140000.photo.png` and `lap_20261225_140000.photo` beside `lap_20261225_140000.json`. Desktop photos also use the JSON stem, without `_share`. The small `.photo` file contains JSON with the view, upload state and SHA-256 digests of the matching recording, package (if present) and picture (if captured). An unrelated image with a similar name is never uploaded.

This example shows the structure of a lap with a vehicle save.

```json
{
  "vehicle": "sunburst2",
  "vehicle_config_path": "vehicles/sunburst2/rubinho_20261219_143312_123456.pc",
  "vehicle_config_sha256": "<64 hexadecimal characters>",
  "vehicle_config_effective_tuning": {"$fuel": 45},
  "info": {"time_s": 83.412, "distance_m": 2667.0, "top_speed_kmh": 201.3, "points": 2480},
  "path": [
    {"x": 0.0, "y": 0.0, "z": 0.0, "t": 0.0, "v": 41.2, "dir": {}, "up": {}},
    {"x": 0.9, "y": 0.5, "z": 0.0, "t": 0.0243, "v": 41.3}
  ]
}
```

The numbers above are only an example. Both human recorders use the same two top-level vehicle fields. Older MotionSim laps and laps recorded with `--no-vehicle-save` omit both. Older [human telemetry](dashboard/README.md#storage) can have a model and an original `configuration` without a session save. The dashboard and AI input loader accept all these files.

| Field | Meaning |
|---|---|
| `vehicle` | JBeam model of the player's vehicle at session start |
| `vehicle_config_path` | Verified virtual path to the new local `.pc`, relative to the BeamNG user folder |
| `vehicle_config_sha256` | SHA-256 of the saved `.pc` bytes when recording started |
| `vehicle_config_effective_tuning` | Applied JBeam tuning values when recording started |
| `path` | Ordered trajectory samples |
| `time_s` | Lap time, in seconds |
| `distance_m` | Lap length, in meters |
| `top_speed_kmh` | Top speed, in km/h |
| `points` | Number of points in `path` |
| `x`, `y`, `z` | Position on the map, in meters |
| `t` | Time since the start of the lap, in seconds |
| `v` | Speed, in m/s |
| `dir`, `up` | First point only: the car's forward and up directions (`x`, `y`, `z`) |

To load a lap in Python:

```python
import json

with open("laps/FILE_NAME.json") as f:
    lap = json.load(f)

print(lap["info"])
points = lap["path"]
```

## Things to watch for

- **Resetting or teleporting** discards the current lap, and the script finds a new finish line.
- **Slow motion breaks the lap time**, because time is measured with the PC clock. Pausing the game is fine.
- **Port already in use:** another program is using 4444. Change the port in the game and pass the same number to `--port`.
- **Multiplayer** disables MCP in BeamMP. Use single player to save the car. MotionSim alone with `--no-vehicle-save` has not been tested online.

## Alternative: the in-game recorder

In single player you can use the game's own recorder: **F11 → Window → Gameplay → Script AI Manager**. Its files are saved in `%LOCALAPPDATA%\BeamNG\BeamNG.drive\current\replays\scriptai\tracks`.

| | `record_lap.py` | F11 menu |
|---|---|---|
| Speed in the file | Yes | No |
| Laps | One file per lap | Everything in one file |
| Points in the JSON | `["path"]` | `["recording"]["path"]` |

## Timing the game's AI

`ai_lap.py` drives a car around the circuit with the game's own AI and records its lap times. It talks to the game through its **MCP server**, so no mod is needed. (BeamNGpy is not expected to connect to the Steam release of version 0.41, because that release does not include the `techCore` module.)

With no `--lap`, the default is the fastest Rubinho JSON in `laps/`. Pass `--lap` to choose another Rubinho JSON or a BeamLap export. The AI follows the recorded line with `ai.driveUsingPath{script = ...}` and chooses its own speeds. The script sends XYZ points spaced at least 3 m apart in the horizontal plane and the initial orientation when available. By default it starts the car from standstill at the beginning of the line and times it across a gate at that point. MotionSim and simulation clocks differ.

### Replay a recorded setup

Open Gheo Interlagos in single player, enable MCP and leave the player car stopped with the game unpaused.

```powershell
python -B ai_lap.py --lap human_runs/human_20261219_230824_832250_lap_002.json
python -B ai_lap.py --lap path/to/optimized-line.json --source-lap path/to/original.json
```

Rubinho reads the exact `.pc` named by the original recording. Optimized lines use the source fingerprint to locate the recording alongside the line or in the standard input folders. Use `--source-lap` when the recording is stored elsewhere. The source, references, candidates and validation all use the same setup.

Before installing the route, Rubinho verifies the effective model, selected parts and applied tuning. It reuses a matching car or saves the outgoing setup to a new `rubinho_backup_*.pc` in the user folder and replaces the player car in place. If the file, model, parts or tuning cannot be verified, the AI stays off. The `vehicle_setup` result includes the selection method, file path, file fingerprint, transmission and effective setup.

For older recordings with a `.pc` and no recording-time fingerprint, Rubinho verifies against the file currently in the game and records that limit. For a recording without a saved setup, select the car in BeamNG and pass `--use-current-vehicle`, or supply a specific virtual path with `--legacy-vehicle-config vehicles/sunburst2/rally_am_asphalt.pc`. Results identify either choice as explicit. A broken recorded path still stops the replay.

### BeamLap on Gheo Interlagos

```powershell
python -B ai_lap.py --lap "C:\path\to\volta.beamlap" --use-current-vehicle
```

Use the offline `.beamlap` export for the forward [Interlagos GP Circuit](https://beamlap.com/records?track=1156) with a complete trace. BeamLap saves exports in `settings/beamlap/outbox` under the BeamNG user folder. Rubinho reads them locally and uses the game's MCP server for driving. Keep your exports private because they can contain your BeamLap client key. See the [BeamLap export instructions](https://beamlap.com/upload).

The BeamLap 0.1.275 exporter writes JSON with a lap time in seconds and chronological samples containing time in seconds, world XYZ in metres with Z up, and horizontal heading in degrees counterclockwise from +X. Rubinho uses the first heading with world up because the export supplies yaw alone. The finish gate remains at the first stored point, which can be a few metres past the GP timing line at 10 Hz. Rubinho checks the start, finish, closing gap and forward traversal against its GP reference before placing the car. Files with missing height or incomplete traces are rejected. Recorded controls and timestamps stay out of the AI path. See the [BeamLap mod release](https://beamlap.com/get-beamlap).

The import was checked with the public samples from [BeamLap replay 3345](https://beamlap.com/replay/3345), saved locally in the verified export format. A Sunburst rally manual on BeamNG.drive 0.41 completed a 137.704 s standing lap and a 132.241 s rolling lap in single player.

### Racing-line experiments

The [optional study](experiments/README.md) contains the optimizer, analysis, offline models, campaign records and separate tests. The AI bench works independently of it. Use the public **Analyze Lap** page or the local dashboard for routine telemetry comparisons.

### Launch and timing

Manual and sequential gearboxes require the game's clutch assistant. Rubinho also supports the DCT launch. Other transmissions are rejected before the attempt. To reproduce the Sunburst rally manual launch on Gheo Interlagos, select that car and run

```powershell
python -B ai_lap.py --lap laps/lap_20261219_143312.json --aggression 1 --use-current-vehicle
```

Rubinho saves your gearbox mode and holds the throttle at zero while the AI places the car. The placement reset can select Arcade and turn the engine off. Once the reset and position are confirmed, Rubinho requests **Realistic** only if necessary. It verifies engine operation, starts the engine if needed and waits for first gear and a disengaged clutch. The RS DCT uses Drive. Preparation has a five-second simulation limit. The existing 1 m/s launch check still runs at 15 simulation seconds from the start command.

After release, the AI owns steering, throttle and braking. For manuals and sequentials, Rubinho requests adjacent gears through the vehicle controller using engine RPM. The DCT shifts itself. Do not press **Q** during a run. A mode change aborts the attempt. The game restores your saved mode when the AI stops. Errors include the phase and the most recent vehicle readings, with `?` for missing signals.

**In the default mode, lap 1 includes all preparation time** from the start command, even when the first accepted sample is later. Use the rolling lap for comparisons. Keep vehicle, assists, settings and shift logic consistent. See the [launch investigation](LAUNCH.md) for the reset sequence and measurements.

`ai.startFollowing` is not used, on purpose. With a file that has no speeds (like the F11 recorder's) it plays the recording back by time, like a ghost car. With speeds it forces the AI to them. `ai_lap.py` calls `ai.driveUsingPath{script = ...}` instead, which leaves the speeds to the AI.

1. In the game, turn on **Options → Advanced → Enable MCP server**, start **single player** on the level where the lap was recorded and spawn a car. **Do not join a BeamMP server:** BeamMP turns the MCP server off on purpose during online sessions, so the port stays open but the game never answers.
2. In this folder, run:

   ```powershell
   python -B ai_lap.py --lap human_runs/human_20261219_230824_832250_lap_002.json
   ```

3. The script starts the AI. Lap 1 starts from standstill. **Lap 2 is a rolling lap, and it is the result.** The AI is given one extra lap so that lap 2 ends at racing speed; afterwards the car is braked to a stop and the result is saved to `ai_runs/`. Ctrl+C stops the AI.

The clock at the top of the screen shows simulation time in `M:SS.cc`. It pauses and slows down with the game. At each finish it shows the recorded time for five real seconds while the next lap runs in the background. After the last result it disappears. The clock leaves the saved Freeroam layout unchanged.

The finish line is across the lap's first point, along its direction (35 m wide).

The script sends `beamng/lapLab.lua` to the game with the `run_lua` tool, so the game always runs the copy in this folder and nothing is installed in the game's folders. Lap times use the game's own clock (simulation time), so they do not depend on the PC clock like `record_lap.py` does.

| Option | Default | Purpose |
|---|---|---|
| `--lap` | fastest in `laps/` | Recorded lap to drive |
| `--source-lap` | resolve by fingerprint | Original recording for optimized geometry |
| `--use-current-vehicle` | off | Explicitly use the current setup for legacy inputs |
| `--legacy-vehicle-config PATH` | off | Load a specific BeamNG `.pc` for legacy inputs |
| `--smooth-seam` | off | Smooth the last 60 m of a finish straight into the first segment |
| `--seam-radius-scale FACTOR` | off | Increase the AI point radius at the line by a factor greater than 1, tapering over 60 m on each side |
| `--short-start METRES` | off | Experimental approach on Gheo Interlagos, measured along this target |
| `--laps` | `2` full, `1` short | Timed laps, at least the default for the selected mode. The last one is the result |
| `--aggression` | `0.9` | AI aggression, from `0.3` (calm) to `1` (limit of traction) |
| `--no-racing` | off | Turn the AI's racing mode off |
| `--label` | empty | Note saved with the result |
| `--dir` | `ai_runs/` next to the script | Where results are saved |
| `--port` | `29292` | The game's MCP port |
| `--timeout` | `900` | Give up after this many seconds |
| `--request-timeout` | `20` | Seconds to wait for each answer from the game |

The summary is written to `ai_runs/ai_YYYYMMDD_HHMMSS_ffffff.json`. Its `telemetry` array points to the measured files `lap_001.json`, `lap_002.json`, etc. in a sibling folder named after the run. The separate `target.json` holds the script coordinates. Use [the new reference run and timing conventions](dashboard/README.md) when comparing results. Earlier summaries may contain placement velocity spikes and a configured gearbox mode that disagreed with the actual controller.

### Testing the join on the finish straight

The car can cross the same line at slightly different lateral positions on consecutive laps. Closing the recorded path onto its first point can then create two sharp turns on a straight. To test whether this makes the AI brake, use the same car and settings for both runs on Gheo Interlagos.

```powershell
python -B ai_lap.py --lap laps/lap_20261219_143312.json --use-current-vehicle
python -B ai_lap.py --lap laps/lap_20261219_143312.json --use-current-vehicle --smooth-seam
```

After thinning the points, `--smooth-seam` adjusts only lateral positions in the last 60 m on an in-memory copy. A cubic curve matches the incoming direction at the start of the adjustment and lines up the closing segment with the first segment. The first point, `dir`, `up`, elevations, point count and timing method stay the same. The AI still chooses its speeds. The option requires a straight approach within 5 degrees of the exit and rejects shifts over 2 m.

Smoothed runs have `settings.smooth_seam` set to `true` in the result. A missing field means smoothing was off. Watch the speed near both crossings and compare `rolling_lap_s` and damage. The effect on braking still needs to be checked in BeamNG. See `TODO.md` for the other live checks.

### Testing a wider radius at the line

To see whether extra lateral room reduces steering corrections or braking, compare the baseline above with this run using the same car and settings.

```powershell
python -B ai_lap.py --lap laps/lap_20261219_143312.json --use-current-vehicle --seam-radius-scale 2
```

In BeamNG 0.41, the default script point radius is the vehicle's initial width in meters. A factor of 2 doubles that radius at the first point, which the AI reuses on each lap. The multiplier follows a smooth cubic curve on both sides of the line. It drops to 1.5 at 30 m and returns to the default at 60 m, measured along the route including the closing segment. Points outside that window use the game's default.

The radius option leaves the coordinates, AI speed choice and timing method unchanged. You can also combine it with `--smooth-seam` to calculate the radius along the smoothed line. Only runs with the radius option record `settings.seam_radius_scale` and `settings.seam_radius_length_m` (distance on each side). Check the effect on braking in BeamNG and compare rolling lap time and damage.

Run `python -B -m unittest discover -s tests -v` to check both experiments offline.
