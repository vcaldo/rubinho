"""Start Freeroam or switch a stopped single-player session on explicit request."""
import json
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

from beamng import mcp
from installer import folders, track
from recorder import game
from tracks import registry

EXE = "BeamNG.drive.x64.exe"
MCP_TIMEOUT = 5  # seconds per local request
START_TIMEOUT = 60  # seconds to wait for the game process
LAYOUT_TIMEOUT = 90  # seconds to wait for a shared level to load
VEHICLE = re.compile(r"[a-zA-Z0-9_][a-zA-Z0-9_ -]*/\w[\w .()-]*")


def windows_executable():
    local = Path(os.environ.get("LOCALAPPDATA", Path.home()))
    install = folders.setting(local / "BeamNG/BeamNG.drive.ini", "installPath")
    default = Path(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)"))
    for root in (Path(install), default / "Steam/steamapps/common/BeamNG.drive"):
        path = root / "Bin64" / EXE
        if root.is_absolute() and path.is_file():
            return path


def recent_vehicles(user):
    """BeamNG stores selector keys newest first. The Freeroam tile is separate."""
    settings = user / "settings"

    def read(name, key):
        try:
            data = json.loads((settings / name).read_bytes())
        except (OSError, ValueError, RecursionError):
            return None
        return data.get(key) if isinstance(data, dict) else None

    recent = read("vehicleSelectorData.json", "recentItems")
    keys = recent if isinstance(recent, list) else []
    tile = read("freeroamConfigurator.json", "vehicleTile")
    if isinstance(tile, dict) and all(isinstance(tile.get(k), str) for k in ("modelKey", "configKey")):
        keys.append(f"{tile['modelKey']}/{tile['configKey']}")
    return list(dict.fromkeys(k for k in keys if isinstance(k, str) and VEHICLE.fullmatch(k)))


def saved_vehicle(user, path):
    """BeamNG expects a model/config key relative to the profile's vehicles directory."""
    relative = path.resolve().relative_to((user / "vehicles").resolve())
    key = relative.with_suffix("").as_posix()
    if relative.suffix.lower() != ".pc" or not path.is_file() or not VEHICLE.fullmatch(key):
        raise ValueError("Invalid vehicle configuration.")
    return key


def start(course, vehicle, executable):
    args = ["-level", course.LEVEL]
    if vehicle:
        if not VEHICLE.fullmatch(vehicle):
            raise ValueError("Choose a BeamNG vehicle configuration.")
        args.extend(["-vehicleConfig", vehicle + ".pc"])
    env = os.environ.copy()
    if sys.platform == "win32":
        if not executable or executable.name.lower() != EXE.lower() or not executable.is_file():
            raise ValueError(f"Choose {EXE} in the game's Bin64 folder.")
        command = [str(executable), "-nosteam"]
        cwd = executable.parent.parent
    elif sys.platform == "linux":
        steam = shutil.which("steam")
        if not steam:
            raise ValueError("Could not find Steam. Start Steam and check its installation.")
        command = [steam, "-applaunch", "284160", "-nolauncher"]
        cwd = None
        if getattr(sys, "frozen", False):
            # Do not pass the bundled Qt libraries to Steam.
            env.pop("LD_LIBRARY_PATH", None)
            if "LD_LIBRARY_PATH_ORIG" in env:
                env["LD_LIBRARY_PATH"] = env["LD_LIBRARY_PATH_ORIG"]
    else:
        raise ValueError("Game launch requires Windows or SteamOS.")
    if game.is_open():
        raise ValueError("BeamNG is already open. Refresh and use Switch track.")
    if sys.platform == "win32" and getattr(sys, "frozen", False):
        # A child inherits PyInstaller's DLL directory, which can shadow the game's libraries.
        import ctypes
        set_directory = ctypes.windll.kernel32.SetDllDirectoryW
        set_directory(None)
        try:
            subprocess.Popen(command + args, cwd=cwd, env=env)
        finally:
            set_directory(sys._MEIPASS)
    else:
        subprocess.Popen(command + args, cwd=cwd, env=env)
    deadline = time.monotonic() + START_TIMEOUT
    while not game.is_open():
        if time.monotonic() >= deadline:
            raise ValueError("Launch sent. Check Steam and BeamNG before trying again.")
        time.sleep(1)
    hint = f" Select {registry.layout_name(course)} in the HUD." if getattr(course, "CHOICE", False) else ""
    return f"Opening {registry.title(course)}.{hint} Press Record when ready."


# Check and act in one game frame. Never send a delayed vehicle replacement or a Record command.
SWITCH = """
if MPCoreNetwork and MPCoreNetwork.isMPSession() then return 'Leave multiplayer first.' end
if core_gamestate.loading() then return 'Wait for BeamNG to finish loading.' end
local mode = core_gamestate.state.state or ''
local level = getCurrentLevelIdentifier() or ''
if (career_career and career_career.isActive())
    or (gameplay_missions_missionManager and gameplay_missions_missionManager.getForegroundMissionId())
    or (mode ~= 'freeroam' and (level ~= '' or (mode ~= '' and mode ~= 'menu' and mode ~= 'mainmenu'))) then
  return 'Return to the main menu or single-player Freeroam first.'
end
local r = extensions.rubinhoRecorder
if r and r.isRecording() then return 'Finish or cancel the recording first.' end
local v = be:getPlayerVehicle(0)
if v and not (v:getVelocity():length() < 0.1) then return 'Stop the vehicle first.' end
if level:lower() == target then return 'same' end
local vehicle
if v then
  local data = core_vehicle_manager.getVehicleData(v:getID())
  local path = data and data.config and data.config.partConfigFilename
  if type(path) == 'string' and path:match('%.pc$') and FS:fileExists(path) then
    vehicle = {v:getJBeamFilename(), {config = path}}
  end
end
if not freeroam_freeroam.startFreeroamByName(target, nil, nil, vehicle) then
  return 'Check that the map is enabled in the Mod Manager.'
end
return 'loading'
"""

LAYOUT = """
if MPCoreNetwork and MPCoreNetwork.isMPSession() then return 'stop' end
if core_gamestate.loading() then return 'wait' end
local r = extensions.rubinhoRecorder
if core_gamestate.state.state ~= 'freeroam' or (getCurrentLevelIdentifier() or ''):lower() ~= target
    or not r or r.isRecording() then return 'stop' end
return r.chooseLayout(layout)
"""


def switch(course):
    if not game.is_open():
        raise ValueError("BeamNG has closed. Refresh and use Open BeamNG.")
    client = mcp.McpClient(f"http://127.0.0.1:{mcp.DEFAULT_PORT}/mcp", MCP_TIMEOUT)
    target = f"local target = {mcp.lua_string(course.LEVEL)}\n"
    try:
        client.connect()
        state = client.lua(target + SWITCH)
    except (mcp.McpError, OSError, ValueError, KeyError) as error:
        raise ValueError("Check BeamNG in single player. Enable Options → Advanced → Enable MCP server "
                         "and wait for the game to finish loading. No second instance started.") from error
    if state not in ("loading", "same"):
        raise ValueError(state or "Could not switch tracks. Check BeamNG.")
    if getattr(course, "CHOICE", False):
        code = target + f"local layout = {mcp.lua_string(course.LAYOUT)}\n" + LAYOUT
        deadline = time.monotonic() + LAYOUT_TIMEOUT
        # A map load can block the GE thread for tens of seconds on the Deck.
        while (remaining := deadline - time.monotonic()) > 0:
            client.timeout = remaining
            try:
                result = client.lua(code)
            except (mcp.McpError, OSError, ValueError, KeyError):
                result = "stop"
            if result == "ok":
                break
            if result != "wait":
                raise ValueError(f"Check the map and select {registry.layout_name(course)} in the HUD.")
            time.sleep(1)
        else:
            raise ValueError(f"Still loading. Select {registry.layout_name(course)} in the HUD.")
    action = "Already on" if state == "same" else "Opening"
    return f"{action} {registry.title(course)}. Press Record when ready."


def open_track(user, course, running, vehicle=None, executable=None):
    if course not in registry.COURSES:
        raise ValueError("Select a supported track.")
    track.check(user, course)
    return switch(course) if running else start(course, vehicle, executable)
