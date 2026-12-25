"""Shared script, preflight and trace polling for human and AI sessions."""
import json
import math
import sys
import time
from pathlib import Path

from shared import telemetry
from . import beamlap
from .mcp import DEFAULT_PORT, McpClient, McpError, lua_string

HERE = Path(__file__).resolve().parents[1]
LAPLAB = Path(__file__).with_name("lapLab.lua")
LAPS_DIR = HERE / "laps"
RUN_TIMEOUT = 900.0             # give up on a run after this long (s)
REQUEST_TIMEOUT = 20.0          # longest wait for one answer from the game (s)
POLL_SECONDS = 1.0              # original progress polling interval without preview (s)
LIVE_POLL_SECONDS = 0.125       # delay between MCP trace checks (s)
LAUNCH_TIMEOUT = 15.0           # simulation seconds to get moving from the start command
LAUNCH_SPEED = 1.0              # m/s, ignore suspension settling
SCRIPT_SPACING = 3.0            # distance between the recorded points sent to the AI (m)
MAX_START_DISTANCE = 1000.0     # the car is farther than this from the lap: wrong level (m)
SAMPLE_STEP = 3                 # use every Nth point of the recorded lap (about 1 m apart) when finding the car on it


def load_lap(path):
    """The lap in `path`, or the fastest one in laps/. Returns (file name, lap)."""
    if path is None:
        files = sorted(LAPS_DIR.glob("lap_*.json"))
        if not files:
            raise McpError(f"no recorded lap in {LAPS_DIR}: record one with record_lap.py, or pass --lap")
        path = min(files, key=lambda f: json.loads(f.read_text(encoding="utf-8"))["info"]["time_s"])
    path = Path(path)
    if path.suffix.lower() == ".beamlap":
        try:
            return path.name, beamlap.load(path)
        except (OSError, ValueError, OverflowError) as error:
            raise McpError(f"invalid BeamLap lap {path}: {error}") from error
    try:
        lap = json.loads(path.read_text(encoding="utf-8"))
        lap["info"], lap["path"]
    except (OSError, ValueError, KeyError):
        raise McpError(f"{path} is not a lap written by record_lap.py")
    return path.name, lap


def script_from_lap(lap):
    """Thin the recorded lap to about SCRIPT_SPACING m between points."""
    points = []
    for point in lap["path"]:
        if not points or math.dist((point["x"], point["y"]), (points[-1]["x"], points[-1]["y"])) >= SCRIPT_SPACING:
            points.append(point)
    first = points[0]
    if len(points) > 3 and math.dist((first["x"], first["y"]), (points[-1]["x"], points[-1]["y"])) < SCRIPT_SPACING:
        points.pop()                    # the lap ends where it began: the loop closes on the first point
    if len(points) < 3:
        raise McpError("the recorded lap is too short to drive")
    return points


def lua_points(points, radius_scales=None):
    """Send only coordinates, initial orientation and optional radius multipliers."""
    def vector(v):
        return "{x=%.6f,y=%.6f,z=%.6f}" % (v["x"], v["y"], v["z"])
    items = []
    for i, point in enumerate(points):
        fields = "x=%.3f,y=%.3f,z=%.3f" % (point["x"], point["y"], point["z"])
        if i == 0 and "dir" in point and "up" in point:
            fields += ",dir=" + vector(point["dir"]) + ",up=" + vector(point["up"])
        if radius_scales and i in radius_scales:
            fields += f",radiusScale={radius_scales[i]}"
        items.append("{" + fields + "}")
    return ",".join(items)


# ---- Lua sent to the game. Each chunk returns a string (JSON when there is more than one value).

PREFLIGHT = """
local veh = getPlayerVehicle(0)
local pos = veh and veh:getPosition()
return jsonEncode({
  game = beamng_version,
  configuration = veh and veh:getField('partConfig', '') or '',
  busy = (extensions.rubinhoRecorder and extensions.rubinhoRecorder.isRecording and extensions.rubinhoRecorder.isRecording())
      or extensions.lapLab and extensions.lapLab.state() and extensions.lapLab.state().status == 'running',
  multiplayer = MPCoreNetwork and MPCoreNetwork.isMPSession(),
  level = getCurrentLevelIdentifier and getCurrentLevelIdentifier() or "",
  vehicle = veh and veh:getJBeamFilename() or "",
  vehicle_id = veh and veh:getID(),
  pos = pos and {x = pos.x, y = pos.y, z = pos.z} or {x = 0, y = 0, z = 0},
})
"""

# lapLab.lua goes through package.preload so the game always runs the copy in this repo,
# with nothing installed in the game's folders.
INSTALL = """
package.preload['lapLab'] = assert(loadstring({source}, '@lapLab.lua'))
if extensions.isExtensionLoaded('lapLab') then extensions.unload('lapLab') end
package.loaded['lapLab'] = nil
extensions.load('lapLab')
return tostring(extensions.isExtensionLoaded('lapLab') and extensions.lapLab ~= nil)
"""

SET_SCRIPT = """
local points, length = extensions.lapLab.setScript({{{points}}})
if not points then return jsonEncode({{error = tostring(length)}}) end
return jsonEncode({{points = points, length = length}})
"""

STATE = "return jsonEncode(extensions.lapLab.state() or {})"
LIVE_STATE = """
local lab = extensions.lapLab
local s = lab.{state_call}
if s and s.samples >= {first} then
  s.batch = lab.readTrace({first}, {count})
end
return jsonEncode(s or {{}})
"""
# the AI brakes to a standstill, then gives the car back to the player
STOP = "return extensions.lapLab.stop('stop')"


def format_time(seconds):
    return f"{int(seconds // 60)}:{seconds % 60:06.3f}"


def car_state(state):
    car = state.get("car") or {}
    fields = ("ignition", "rpm", "engineRunning", "gear", "selector", "clutch", "throttle", "brake", "v")
    return (f"phase={state.get('phase', 'placement')} t={state['t']:.3f}s gearbox={state.get('gearbox', '?')} "
            + " ".join(f"{key}={car.get(key, '?')}" for key in fields))


def wait_for_laps(client, laps, timeout, human=False, preview=None, on_laps=None,
                  on_state=None, state_call="state()"):
    """Poll the game until the run is finished and return its final state."""
    deadline = time.monotonic() + timeout
    shown = 0
    armed = human
    live = sys.stdout is not None and sys.stdout.isatty()
    state_query = f"return jsonEncode(extensions.lapLab.{state_call} or {{}})"
    while True:
        if preview is None:
            state = client.lua_json(state_query)
        else:
            # Take the cut indices and their samples in the same GE call.
            first = preview.first
            try:
                state = client.lua_json(LIVE_STATE.format(first=first, count=telemetry.CHUNK,
                                                         state_call=state_call))
            except McpError:
                state = client.lua_json(state_query)
        if not isinstance(state, dict) or not state:
            raise McpError("lapLab has no run in progress (was the game's Lua reloaded?)")
        if on_state:
            on_state(state)
        if preview and state["status"] in ("running", "finished"):
            batch = state.pop("batch", [])
            expected = min(telemetry.CHUNK, state.get("samples", 0) - first + 1)
            if isinstance(batch, list) and len(batch) == expected:
                preview.ingest(state, first, batch)
        done = state.get("laps") or []
        if armed and state.get("cuts"):
            armed = False
            deadline = time.monotonic() + timeout
            print("\nRecording. Each forward crossing completes a lap.", flush=True)
        if live:
            print(f"\r  {state['t']:6.1f} s   {state['speed'] * 3.6:4.0f} km/h", end="", flush=True)
        for number in range(shown, len(done)):
            kind = "standing start" if number == 0 and not human and not state.get("shortStart") else "rolling"
            print(f"\rLap {number + 1}: {format_time(done[number])}  ({kind})        ")
        if len(done) > shown and on_laps:
            on_laps(state)
            deadline = time.monotonic() + timeout
        shown = len(done)
        if state["status"] == "finished":
            return state
        if state["status"] != "running":
            detail = "" if human else " " + car_state(state)
            raise McpError(f"the run ended early (status: {state['status']}){detail}")
        if not human and state["t"] >= LAUNCH_TIMEOUT and state["topSpeed"] < LAUNCH_SPEED:
            raise McpError("no launch in realistic mode. " + car_state(state))
        if time.monotonic() > deadline:
            detail = "" if human else " " + car_state(state)
            if human:
                raise McpError(f"no crossing within {timeout:g} s ({shown} laps done)")
            raise McpError(f"timed out after {timeout:g} s with {shown} of {laps} laps done{detail}")
        time.sleep(LIVE_POLL_SECONDS if preview else POLL_SECONDS)


def prepare_lap(lap, check):
    """Keep the original gate first, regardless of placement."""
    if lap.get("source") == "beamlap" and check["level"].lower() != beamlap.LEVEL:
        raise McpError("load Gheo Interlagos before driving a BeamLap lap")
    here = (check["pos"]["x"], check["pos"]["y"], check["pos"]["z"])
    nearest = min(math.dist(here, (p["x"], p["y"], p["z"])) for p in lap["path"][::SAMPLE_STEP])
    if nearest > MAX_START_DISTANCE:
        raise McpError(f"the car is {nearest:.0f} m from the recorded lap: it was probably driven on another level")
    return script_from_lap(lap)


def connect(port, request_timeout=REQUEST_TIMEOUT):
    client = McpClient(f"http://127.0.0.1:{port}/mcp", request_timeout)
    client.connect()
    check = client.lua_json(PREFLIGHT)
    if check.get("multiplayer") or check.get("busy"):
        raise McpError("use single player and finish the active recording first")
    if not check["vehicle"]:
        raise McpError("there is no car: spawn one on the track first")
    return client, check


def install_extension(client, guard=""):
    if client.lua(guard + INSTALL.format(source=lua_string(LAPLAB.read_text(encoding="utf-8")))) != "true":
        raise McpError("the game did not load lapLab.lua; see beamng.log")


def install(client, points, scales=None, check=None):
    from beamng.vehicle_config import assert_current

    guard = assert_current(check) if check and "vehicle_setup" in check else ""
    install_extension(client, guard)
    route = client.lua_json(SET_SCRIPT.format(points=lua_points(points, scales)))
    if "error" in route:
        raise McpError(f"could not set the route: {route['error']}")
    return route
