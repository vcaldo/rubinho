"""Time the BeamNG AI over a recorded lap, driving it through the game's MCP server.

    python ai_lap.py                # the AI drives the recorded line, choosing its own speeds

The default input is the fastest Rubinho JSON in laps/. Use --lap for a specific Rubinho JSON or a
BeamLap export from Gheo Interlagos. The script sends
lapLab.lua to the running game. By default lap 1 includes launch and lap 2 is rolling.
With --short-start the first forward crossing starts timing and every timed lap is rolling.
The AI has at least one extra lap to avoid early braking. Results go to ai_runs/.

Only the lap's points are sent, not its speeds: the AI brakes and accelerates as it would anywhere
else. The finish line stays across the lap's first point, with
a simulation clock. MotionSim recordings use wall time. The car's gearbox is put in "realistic" for
the run, whatever mode the player had, and the player's mode is back when the AI stops.

Needs: BeamNG in single player on the level where the lap was recorded, with a car, and
Options > Advanced > Enable MCP server turned on. BeamMP disables the MCP server while you are
connected to a server. Nothing to install.
"""
import argparse
import hashlib
import json
import math
import socket
import sys
import time
import urllib.error
import urllib.request
import uuid

from contextlib import nullcontext
from datetime import datetime
from pathlib import Path

import beamlap
import outlap
import telemetry
from dashboard.live import Session

HERE = Path(__file__).resolve().parent
LAPLAB = HERE / "lapLab.lua"
LAPS_DIR = HERE / "laps"
DEFAULT_PORT = 29292            # the game's MCP port, unless it was changed with -mcpport
DEFAULT_LAPS = 2                # laps timed; the last one is the rolling lap that counts
DEFAULT_AGGRESSION = 0.9        # AI aggression, 0.3 (calm) to 1 (limit of traction)
RUN_TIMEOUT = 900.0             # give up on a run after this long (s)
REQUEST_TIMEOUT = 20.0          # longest wait for one answer from the game (s)
POLL_SECONDS = 1.0              # original progress polling interval without preview (s)
LIVE_POLL_SECONDS = 0.125       # delay between MCP trace checks (s)
LAUNCH_TIMEOUT = 15.0           # simulation seconds to get moving from the start command
LAUNCH_SPEED = 1.0              # m/s, ignore suspension settling
SCRIPT_SPACING = 3.0            # distance between the recorded points sent to the AI (m)
SEAM_LENGTH = 60.0              # approach to smooth before the finish line (m)
SEAM_MAX_ANGLE = 5.0            # largest approach heading difference from the exit on a straight (degrees)
SEAM_MAX_SHIFT = 2.0            # largest lateral correction allowed on the straight (m)
SEAM_RADIUS_LENGTH = 60.0       # distance along the route on each side of the finish line (m)
MAX_START_DISTANCE = 1000.0     # the car is farther than this from the lap: wrong level (m)
SAMPLE_STEP = 3                 # use every Nth point of the recorded lap (about 1 m apart) when finding the car on it


class McpError(RuntimeError):
    pass


class McpClient:
    """Minimal MCP client for the game's server: JSON-RPC over HTTP POST, one JSON reply each."""

    def __init__(self, url, timeout):
        self.url, self.timeout, self.next_id = url, timeout, 0

    def _post(self, message):
        request = urllib.request.Request(
            self.url, json.dumps(message, ensure_ascii=False).encode("utf-8"),
            {"Content-Type": "application/json", "Accept": "application/json"})
        try:
            with urllib.request.urlopen(request, timeout=self.timeout) as response:
                return response.read()
        except urllib.error.URLError as error:
            reason = error.reason
        except OSError as error:        # reset or timeout while reading the answer
            reason = error
        if isinstance(reason, socket.timeout):
            raise McpError(f"the game accepted the connection but did not answer within {self.timeout:g} s. "
                           "BeamMP switches the MCP server off on purpose while you are connected to a "
                           "server: leave the server and load the track in single player. If you are "
                           "already in single player, check that the game is not stuck loading.")
        raise McpError(f"cannot reach the game's MCP server at {self.url} ({reason}). "
                       "Is BeamNG running with Options > Advanced > Enable MCP server on?")

    def request(self, method, params=None):
        self.next_id += 1
        message = {"jsonrpc": "2.0", "id": self.next_id, "method": method}
        if params is not None:
            message["params"] = params
        reply = json.loads(self._post(message))
        if "error" in reply:
            raise McpError(f"{method}: {reply['error'].get('message')}")
        return reply["result"]

    def connect(self):
        self.request("initialize", {"protocolVersion": "2025-06-18", "capabilities": {},
                                    "clientInfo": {"name": "rubinho-ai-lap", "version": "1.0"}})
        self._post({"jsonrpc": "2.0", "method": "notifications/initialized"})
        tools = {tool["name"] for tool in self.request("tools/list")["tools"]}
        if "run_lua" not in tools:
            raise McpError("this game's MCP server has no run_lua tool, which this script needs")

    def tool(self, name, **arguments):
        result = self.request("tools/call", {"name": name, "arguments": arguments})
        text = "".join(part.get("text", "") for part in result.get("content", []))
        if result.get("isError"):
            raise McpError(f"{name}: {text}")
        return text

    def lua(self, code):
        """Run Lua in the game's GE VM and return tostring() of what the chunk returns."""
        return self.tool("run_lua", code=code)

    def lua_json(self, code):
        text = self.lua(code)
        try:
            return json.loads(text)
        except ValueError:
            raise McpError(f"unexpected answer from the game: {text[:200]!r}")


def lua_string(text):
    """A Lua long-bracket string that holds `text` exactly."""
    level = 0
    while f"]{'=' * level}]" in text:
        level += 1
    bar = "=" * level
    return f"[{bar}[\n{text}]{bar}]"     # the newline right after the opening bracket is skipped


# ---- Recorded lap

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


def original_recording(line, line_path, source=None):
    """Resolve optimized geometry by its original file's content fingerprint."""
    if line.get("schema") != "rubinho.line/1":
        if source is not None:
            raise McpError("--source-lap requires optimized Rubinho geometry")
        return line
    name = line.get("source_file")
    if not isinstance(name, str) or not name or Path(name).name != name or name in (".", ".."):
        raise McpError("optimized line has an invalid source filename")
    paths = [source] if source is not None else [
        Path(line_path).parent / name, HERE / "human_runs" / name, LAPS_DIR / name,
        HERE / "experiments" / "beamlap" / "inputs" / name,
    ]
    for path in paths:
        path = Path(path)
        if path.is_file() and hashlib.sha256(path.read_bytes()).hexdigest() == line.get("source_sha256"):
            original = load_lap(path)[1]
            if original.get("schema") == "rubinho.line/1":
                raise McpError("the line source must be a recording")
            return original
    raise McpError(f"cannot verify original recording {name}; pass its unchanged file with --source-lap")


# ---- Recorded lap -> points for the AI to drive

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


def smooth_seam(points):
    """Align the closing segment with the exit on a finish straight, keeping the start and all heights."""
    # Measure distance back along the first segment and lateral offset from its extension.
    first, second = points[:2]
    dx, dy = first["x"] - second["x"], first["y"] - second["y"]
    length = math.hypot(dx, dy)
    dx, dy = dx / length, dy / length

    def project(point):
        x, y = point["x"] - first["x"], point["y"] - first["y"]
        return x * dx + y * dy, y * dx - x * dy

    distance, offset = project(points[-1])
    end = distance
    if not 0 < end < SEAM_LENGTH:
        raise McpError("--smooth-seam needs a final point just before the line")

    tail = []
    for i in range(len(points) - 2, 1, -1):
        back, side = project(points[i])
        angle = math.atan2(side - offset, back - distance)
        if abs(math.degrees(angle)) > SEAM_MAX_ANGLE:
            raise McpError("--smooth-seam needs a straight approach to the finish")
        if distance >= SEAM_LENGTH:
            # The segment just outside the window gives the incoming tangent.
            slope = (side - offset) / (back - distance)
            break
        tail.append((distance, offset))
        distance, offset = back, side
    else:
        raise McpError("the recorded lap is too short for --smooth-seam")

    span = distance - end
    result = points.copy()
    # Cubic Hermite interpolation from zero offset and slope at the last point
    # to the recorded offset and slope at the first untouched point upstream.
    for i, (back, side) in enumerate(tail, 1):
        t = (back - end) / span
        target = t * t * ((3 - 2 * t) * offset + (t - 1) * span * slope)
        shift = target - side
        if abs(shift) > SEAM_MAX_SHIFT:
            raise McpError(f"--smooth-seam would move a point by more than {SEAM_MAX_SHIFT:g} m")
        p = points[-i]
        result[-i] = dict(p, x=p["x"] - dy * shift, y=p["y"] + dx * shift)
    return result


def seam_radius_scales(points, peak):
    """Taper the radius multiplier to 1 along both sides of the closed route."""
    def xyz(p):
        return p["x"], p["y"], p["z"]

    scales = {0: peak}
    for indices in (range(1, len(points)), range(len(points) - 1, 0, -1)):
        previous = points[0]
        distance = 0.0
        for i in indices:
            distance += math.dist(xyz(previous), xyz(points[i]))
            if distance >= SEAM_RADIUS_LENGTH:
                break
            # Smoothstep has zero slope at the line and at the edge of the window.
            t = 1 - distance / SEAM_RADIUS_LENGTH
            scale = 1 + (peak - 1) * (t * t * (3 - 2 * t))
            scales[i] = max(scales.get(i, 1), scale)  # shorter arc if the two windows overlap
            previous = points[i]
    return scales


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

START = """
return extensions.lapLab.start({{laps = {laps}, aggression = {aggression}, racing = {racing}, label = {label},
                                startIndex = {index}, startToken = {token}}})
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
    from vehicle_config import assert_current

    guard = assert_current(check) if check and "vehicle_setup" in check else ""
    install_extension(client, guard)
    route = client.lua_json(SET_SCRIPT.format(points=lua_points(points, scales)))
    if "error" in route:
        raise McpError(f"could not set the route: {route['error']}")
    return route


@telemetry.vehicle_session()
def run(args):
    from vehicle_config import prepare_vehicle

    lap_name, lap = load_lap(args.lap)
    source = original_recording(lap, args.lap, getattr(args, "source_lap", None))
    client, check = connect(args.port, args.request_timeout)
    points = prepare_lap(lap, check)
    if args.smooth_seam:
        points = smooth_seam(points)
    if args.short_start is not None and check["level"].lower() != "gheo_interlagos":
        raise McpError("Short starts require Gheo Interlagos")
    placement = outlap.plan(points, args.short_start)
    scales = seam_radius_scales(points, args.seam_radius_scale) if args.seam_radius_scale else None
    check = prepare_vehicle(client, source, use_current=getattr(args, "use_current_vehicle", False),
                            legacy_config=getattr(args, "legacy_vehicle_config", None))
    route = install(client, points, scales, check)
    session = nullcontext() if getattr(args, "no_live", False) else Session(
        "ai", check=check, gate=script_gate(points), target=target_line(points), total=args.laps,
        short_start=args.short_start is not None)
    with session as preview:
        drive(args, client, check, points, route, scales, lap, lap_name, preview, placement)


def script_gate(points):
    gate = dict(zip("xyz", target_line(points[:1])[0]))
    if "dir" in points[0] and "up" in points[0]:
        gate["dir"] = points[0]["dir"]
    return gate


def drive(args, client, check, points, route, scales, lap, lap_name, preview, placement=None):
    from vehicle_config import assert_current

    line = "the recorded line with a smoothed seam" if args.smooth_seam else "the recorded line"
    if scales:
        line += f", peak seam radius {args.seam_radius_scale:g}x over {SEAM_RADIUS_LENGTH:g} m each side"
    print(f"{check['vehicle']} on {check['level']}: {len(points)} points, {route['length']:.0f} m, {line} "
          f"(recorded lap {lap['info']['distance_m']:.0f} m, {lap_name}).\n"
          f"AI aggression {args.aggression:g}, racing {'on' if args.racing else 'off'}.")

    short = placement and placement["mode"] == "short"
    if short:
        print(f"Experimental short start {placement['distance_m']:.1f} m before the gate.")
    guarded = "vehicle_setup" in check
    token = lua_string(uuid.uuid4().hex) if guarded else "nil"
    start = START.format(laps=args.laps, aggression=args.aggression, label=lua_string(args.label), token=token,
                         index=placement["index"] if short else "nil",
                         racing="true" if args.racing else "false")
    if guarded:
        start = assert_current(check) + start
    started = time.monotonic()
    queued = False
    try:
        if (answer := client.lua(start)) != "ok":
            raise McpError(f"could not start the AI: {answer}")
        queued = True
        state = wait_for_laps(client, args.laps, args.timeout, preview=preview)
    finally:
        # The AI is on one extra lap when the last timed lap ends (or the run failed): brake the car.
        try:
            if queued or not guarded:
                client.lua(STOP)
            else:
                client.lua("local lab = extensions.lapLab\n"
                           "local state = lab and lab.state()\n"
                           f"if state and state.startToken == {token} then {STOP} end")
        except McpError as error:
            print(f"\nwarning: could not stop the AI: {error}", file=sys.stderr)

    laps = state["laps"]
    if len(laps) != args.laps or state.get("shortStart") != (placement["index"] if short else None):
        raise McpError("Unexpected lap count or start protocol")
    result = {
        "date": datetime.now().isoformat(timespec="seconds"),
        "label": args.label,
        "mode": "lap",                  # kept so that files from the removed road mode (no `mode` field) stay distinguishable
        "level": check["level"],
        "vehicle": check["vehicle"],
        "configuration": check.get("configuration"),
        "lap_file": lap_name,
        "recorded_lap_s": lap["info"]["time_s"],
        "gearbox": state["gearbox"],
        "settings": {"laps": args.laps, "aggression": args.aggression, "racing": args.racing},
        "laps_s": [round(t, 3) for t in laps],
        "rolling_lap_s": round(laps[-1], 3),
        "script_points": len(points),
        "route_length_m": round(route["length"], 1),
        "top_speed_kmh": round(state["topSpeed"] * 3.6, 1),
        "damage": round(state["damage"], 1),
        "outlap": placement,
        "entry": state.get("entry"),
    }
    if guarded:
        result["vehicle_setup"] = check["vehicle_setup"]
    if lap.get("schema") == "rubinho.line/1":
        result.update(source_file=lap["source_file"], source_sha256=lap["source_sha256"])
    if "released" in state:
        result["launch"] = {key: state.get(key) for key in ("resetAt", "modeChange", "released")}
    if args.smooth_seam:
        result["settings"]["smooth_seam"] = True
    if short:
        result["settings"]["short_start_m"] = placement["requested_m"]
    if scales:
        result["settings"]["seam_radius_scale"] = args.seam_radius_scale
        result["settings"]["seam_radius_length_m"] = SEAM_RADIUS_LENGTH
    args.dir.mkdir(parents=True, exist_ok=True)
    run_id = datetime.now().strftime("ai_%Y%m%d_%H%M%S_%f")
    file = args.dir / (run_id + ".json")
    if file.exists():
        raise FileExistsError(file)
    trace = telemetry.read_trace(client, state)
    if not trace or any(p.get("gearbox") != "realistic" for p in trace):
        raise McpError("missing samples or unverified realistic gearbox")
    if preview:
        preview.ingest(state, 1, trace)
    directory = args.dir / run_id
    directory.mkdir()
    result["target"] = f"{run_id}/target.json"
    telemetry.write_json(directory / "target.json", target_line(points))
    if short:
        result["approach"] = f"{run_id}/approach.json"
        telemetry.write_json(directory / "approach.json", trace[:state["cuts"][0]])
    result["telemetry"] = []
    result["measurement"] = telemetry.SCHEMA
    for data in telemetry.split_laps(trace, state, check, "ai", run_id, lap_name, points[0]):
        name = f"lap_{data['lap']:03}.json"
        data["outlap"] = placement
        if guarded:
            data["vehicle_setup"] = check["vehicle_setup"]
        if data["start"] == "rolling":
            data["entry"] = outlap.crossing(data["path"][0])
        telemetry.write_json(directory / name, data)
        if preview:
            preview.saved(directory / name, data["lap"])
        result["telemetry"].append(f"{run_id}/{name}")
    result["wall_s"] = round(time.monotonic() - started, 3)
    telemetry.write_json(file, result)
    print(f"\nRolling lap {format_time(laps[-1])}   top {result['top_speed_kmh']:.0f} km/h   "
          f"damage {result['damage']:g}   -> {file.name}")


def target_line(points):
    """Keep the geometry sent to the AI for overlay, without any recorded speed."""
    return [[round(p[k], 3) for k in "xyz"] for p in points]


def aggression_value(text):
    value = float(text)
    if not 0.3 <= value <= 1:
        raise argparse.ArgumentTypeError("must be between 0.3 and 1")
    return value


def seam_radius_value(text):
    value = float(text)
    if not math.isfinite(value) or value <= 1:
        raise argparse.ArgumentTypeError("must be a finite multiplier greater than 1")
    return value


def main():
    from vehicle_config import vehicle_options

    parser = argparse.ArgumentParser(description="Time the BeamNG AI on a recorded circuit through MCP.")
    parser.add_argument("--no-live", action="store_true", help="disable the dashboard preview")
    parser.add_argument("--lap", type=Path, help="Rubinho JSON or offline .beamlap lap (default: fastest JSON in laps/)")
    parser.add_argument("--source-lap", type=Path, help="original recording for an optimized line")
    vehicle_options(parser)
    parser.add_argument("--smooth-seam", action="store_true",
                        help=f"smooth the last {SEAM_LENGTH:g} m into the first segment on a finish straight")
    parser.add_argument("--seam-radius-scale", type=seam_radius_value, metavar="FACTOR",
                        help=f"multiply the AI point radius at the line (>1), tapering over {SEAM_RADIUS_LENGTH:g} m each side")
    parser.add_argument("--port", type=int, default=DEFAULT_PORT, help="the game's MCP port")
    outlap.option(parser)
    parser.add_argument("--laps", type=int, help="timed laps (default 2, or 1 rolling with --short-start)")
    parser.add_argument("--aggression", type=aggression_value, default=DEFAULT_AGGRESSION,
                        help="AI aggression, 0.3 (calm) to 1 (limit of traction)")
    parser.add_argument("--no-racing", dest="racing", action="store_false", help="turn the AI's racing mode off")
    parser.add_argument("--label", default="", help="note saved with the result")
    parser.add_argument("--dir", type=Path, default=HERE / "ai_runs", help="where results are saved")
    parser.add_argument("--timeout", type=float, default=RUN_TIMEOUT, help="give up after this many seconds")
    parser.add_argument("--request-timeout", type=float, default=REQUEST_TIMEOUT,
                        help="seconds to wait for each answer from the game")
    args = parser.parse_args()
    minimum = DEFAULT_LAPS if args.short_start is None else 1
    if args.laps is None:
        args.laps = minimum
    if args.laps < 1:
        parser.error("--laps must be positive")
    if args.laps < minimum:
        parser.error("--laps must be at least 2, or there is no rolling lap")
    try:
        run(args)
    except (McpError, ValueError, OSError) as error:
        sys.exit(f"error: {error}")
    except KeyboardInterrupt:
        sys.exit("\nstopped")


if __name__ == "__main__":
    main()
