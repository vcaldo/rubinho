"""Time the BeamNG AI over a recorded lap, driving it through the game's MCP server.

    python ai_lap.py                # the AI drives the recorded line, choosing its own speeds
    python ai_lap.py --mode road    # the AI drives the same roads, choosing its own line and speeds

The lap is one recorded with record_lap.py (the fastest one in laps/, or --lap). The script sends
lapLab.lua to the running game, starts the game's own AI and times two laps with the game's clock
(simulation time, not the PC's). Lap 1 starts from standstill (in road mode, from a 25 m run-up).
Lap 2 is a rolling lap, and it is the time that counts. The AI is given one extra lap so that lap 2
ends at racing speed; the car is braked afterwards. The result is saved to ai_runs/.

In lap mode only the lap's points are sent, not its speeds: the AI brakes and accelerates as it
would anywhere else. The game puts the car on the lap's first point, and the finish line is across
that point, so the time is directly comparable with the recorded lap. In road mode the lap is matched to
the level's AI road network, which gives the list of road nodes it follows.

Needs: BeamNG in single player on the level where the lap was recorded, with a car, and
Options > Advanced > Enable MCP server turned on. BeamMP disables the MCP server while you are
connected to a server. Nothing to install.
"""
import argparse
import heapq
import json
import math
import socket
import statistics
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent
LAPLAB = HERE / "lapLab.lua"
LAPS_DIR = HERE / "laps"
DEFAULT_PORT = 29292            # the game's MCP port, unless it was changed with -mcpport
DEFAULT_LAPS = 2                # laps timed; the last one is the rolling lap that counts
DEFAULT_AGGRESSION = 0.9        # AI aggression, 0.3 (calm) to 1 (limit of traction)
RUN_TIMEOUT = 900.0             # give up on a run after this long (s)
REQUEST_TIMEOUT = 20.0          # longest wait for one answer from the game (s)
START_DISTANCE = 25             # where the car is placed, behind the finish line (m)
SETTLE_SECONDS = 2.0            # pause after placing the car, before the AI starts (s)
POLL_SECONDS = 1.0              # time between progress checks (s)
SCRIPT_SPACING = 3.0            # lap mode: distance between the recorded points sent to the AI (m)
MAX_START_DISTANCE = 1000.0     # lap mode: the car is farther than this from the lap: wrong level (m)
SAMPLE_STEP = 3                 # use every Nth point of the recorded lap (about 1 m apart) when matching it to roads
MAX_MEDIAN_OFFSET = 30.0        # recorded lap farther than this from the roads (median, m): wrong level
OFFSET_CAP = 60.0               # a point is never counted as farther than this from a road (m), so a stretch
                                # without roads does not decide the match
WRONG_WAY_COST = 100.0          # matching a point to a road driven the other way costs as much as this distance (m)
SKIP_COST = 5.0                 # extra cost of skipping a whole road segment between two points (m)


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
        missing = {"run_lua", "get_navgraph"} - tools
        if missing:
            raise McpError(f"this game's MCP server has no {', '.join(sorted(missing))} tool, which this script needs")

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


# ---- Recorded lap -> list of road nodes

def load_lap(path):
    """The lap in `path`, or the fastest one in laps/. Returns (file name, lap)."""
    if path is None:
        files = sorted(LAPS_DIR.glob("lap_*.json"))
        if not files:
            raise McpError(f"no recorded lap in {LAPS_DIR}: record one with record_lap.py, or pass --lap")
        path = min(files, key=lambda f: json.loads(f.read_text(encoding="utf-8"))["info"]["time_s"])
    try:
        lap = json.loads(Path(path).read_text(encoding="utf-8"))
        lap["info"], lap["path"]
    except (OSError, ValueError, KeyError):
        raise McpError(f"{path} is not a lap written by record_lap.py")
    return Path(path).name, lap


def node_position(node):
    return node["pos"]["x"], node["pos"]["y"], node["pos"]["z"]


def shortest_path(roads, start, goal):
    """Node names from start to goal; roads[a][b] is the distance between neighbours."""
    best, came, queue = {start: 0.0}, {}, [(0.0, start)]
    while queue:
        distance, name = heapq.heappop(queue)
        if name == goal:
            path = [goal]
            while path[-1] != start:
                path.append(came[path[-1]])
            return path[::-1]
        if distance > best[name]:
            continue
        for neighbour, length in roads[name].items():
            if distance + length < best.get(neighbour, math.inf):
                best[neighbour] = distance + length
                came[neighbour] = name
                heapq.heappush(queue, (distance + length, neighbour))
    raise McpError(f"the recorded lap and the level's roads do not match: no road from {start} to {goal}")


def route_from_lap(lap, graph):
    """Road nodes, in the order the lap drives them and closed into a loop.

    Map matching: every point of the lap is matched to a stretch of road (the segment between two
    linked nodes, in one direction), and the best chain of stretches is picked with the Viterbi
    algorithm. Matching to the nearest node does not work here: nodes are up to 200 m apart, and the
    pit lane, kart track and main straight run side by side. Roads are used in both directions:
    the game's pathfinder ignores one-way flags, and a lap may well be driven against them.
    """
    nodes = {node["name"]: node for node in graph["nodes"]}
    if not nodes:
        raise McpError("this level has no AI road network")
    neighbours = {name: set() for name in nodes}
    roads = {name: {} for name in nodes}
    for name, node in nodes.items():
        for link in node["links"]:
            if link["to"] in nodes:
                neighbours[name].add(link["to"])
                neighbours[link["to"]].add(name)
                length = link.get("len") or math.dist(node_position(node), node_position(nodes[link["to"]]))
                roads[name][link["to"]] = roads[link["to"]][name] = length

    stretches = [(a, b) for a in nodes for b in sorted(neighbours[a])]       # a -> b, both directions
    index = {stretch: i for i, stretch in enumerate(stretches)}
    geometry = []       # per stretch: start point, vector to the end, its squared length, unit direction (x, y)
    for a, b in stretches:
        pa, pb = node_position(nodes[a]), node_position(nodes[b])
        vector = (pb[0] - pa[0], pb[1] - pa[1], pb[2] - pa[2])
        flat = math.hypot(vector[0], vector[1]) or 1e-9
        geometry.append((pa, vector, sum(v * v for v in vector) or 1e-9, (vector[0] / flat, vector[1] / flat)))
    after = [[index[(b, c)] for c in neighbours[b] if c != a] for a, b in stretches]    # no U-turns
    reach = [sorted(set(first) | {t for f in first for t in after[f]}) for first in after]
    skipped = [set(t for f in first for t in after[f]) - set(first) for first in after]

    points = lap["path"][::SAMPLE_STEP]
    if len(points) < 3:
        raise McpError("the recorded lap is too short")

    def offset(point, heading, i):
        (ax, ay, az), (vx, vy, vz), length2, (dx, dy) = geometry[i]
        along = ((point[0] - ax) * vx + (point[1] - ay) * vy + (point[2] - az) * vz) / length2
        along = 0.0 if along < 0 else 1.0 if along > 1 else along
        distance = math.dist(point, (ax + along * vx, ay + along * vy, az + along * vz))
        return min(distance, OFFSET_CAP) + (WRONG_WAY_COST if heading[0] * dx + heading[1] * dy < 0 else 0.0)

    def heading_at(k):
        a, b = points[max(k - 1, 0)], points[min(k + 1, len(points) - 1)]
        flat = math.hypot(b["x"] - a["x"], b["y"] - a["y"]) or 1e-9
        return (b["x"] - a["x"]) / flat, (b["y"] - a["y"]) / flat

    def xyz(k):
        return points[k]["x"], points[k]["y"], points[k]["z"]

    total = [offset(xyz(0), heading_at(0), i) for i in range(len(stretches))]
    came = []
    for k in range(1, len(points)):
        point, heading = xyz(k), heading_at(k)
        step_cost = [offset(point, heading, i) for i in range(len(stretches))]
        new_total, previous = [math.inf] * len(stretches), [0] * len(stretches)
        for i, cost in enumerate(total):
            for j in [i] + reach[i]:
                candidate = cost + step_cost[j] + (SKIP_COST if j in skipped[i] else 0.0)
                if candidate < new_total[j]:
                    new_total[j], previous[j] = candidate, i
        total = new_total
        came.append(previous)
    chain = [min(range(len(stretches)), key=total.__getitem__)]
    for previous in reversed(came):
        chain.append(previous[chain[-1]])
    chain.reverse()

    offsets = [offset(xyz(k), heading_at(k), i) for k, i in enumerate(chain)]
    if statistics.median(offsets) > MAX_MEDIAN_OFFSET:
        raise McpError(f"the recorded lap is {statistics.median(offsets):.0f} m from the roads on "
                       "average: it was probably driven on another level")
    drive = [chain[0]]
    for i in chain[1:]:
        if i != drive[-1]:
            drive.append(i)
    if len(drive) > 1 and drive[-1] == drive[0]:
        drive.pop()                     # the lap ended where it began: the line is crossed once per lap
    route = [stretches[drive[0]][0]] + [stretches[i][1] for i in drive]
    if route[-1] != route[0]:
        route.extend(shortest_path(roads, route[-1], route[0])[1:])
    return route


# ---- Recorded lap -> points for the AI to drive as given

def script_from_lap(lap):
    """The lap thinned to about SCRIPT_SPACING m between points. Speeds are left out on purpose: the AI chooses them."""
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


def lua_points(points):
    """Lua table body for the points: {x=..,y=..,z=..}, the first one with dir and up when the lap has them."""
    def vector(v):
        return "{x=%.6f,y=%.6f,z=%.6f}" % (v["x"], v["y"], v["z"])
    items = []
    for i, point in enumerate(points):
        fields = "x=%.3f,y=%.3f,z=%.3f" % (point["x"], point["y"], point["z"])
        if i == 0 and "dir" in point and "up" in point:
            fields += ",dir=" + vector(point["dir"]) + ",up=" + vector(point["up"])
        items.append("{" + fields + "}")
    return ",".join(items)


# ---- Lua sent to the game. Each chunk returns a string (JSON when there is more than one value).

PREFLIGHT = """
local veh = getPlayerVehicle(0)
local graph = map.getMap()
local count = 0
for _ in pairs(graph and graph.nodes or {}) do count = count + 1 end
local pos = veh and veh:getPosition()
return jsonEncode({
  level = getCurrentLevelIdentifier and getCurrentLevelIdentifier() or "",
  vehicle = veh and veh:getJBeamFilename() or "",
  nodes = count,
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

SET_ROUTE = """
local points, length = extensions.lapLab.setRoute({{{names}}})
if not points then return jsonEncode({{error = tostring(length)}}) end
return jsonEncode({{points = points, length = length}})
"""

SET_SCRIPT = """
local points, length = extensions.lapLab.setScript({{{points}}})
if not points then return jsonEncode({{error = tostring(length)}}) end
return jsonEncode({{points = points, length = length}})
"""

PLACE = "return extensions.lapLab.placeAtStart({distance})"

START = """
return extensions.lapLab.start({{laps = {laps}, aggression = {aggression}, racing = {racing}, label = {label}}})
"""

STATE = "return jsonEncode(extensions.lapLab.state() or {})"
# the AI brakes to a standstill, then gives the car back to the player
STOP = "return extensions.lapLab.stop('stop')"


def format_time(seconds):
    return f"{int(seconds // 60)}:{seconds % 60:06.3f}"


def wait_for_laps(client, laps, timeout, first_lap):
    """Poll the game until the run is finished and return its final state."""
    deadline = time.monotonic() + timeout
    shown = 0
    live = sys.stdout.isatty()
    while True:
        state = client.lua_json(STATE)
        if not isinstance(state, dict) or not state:
            raise McpError("lapLab has no run in progress (was the game's Lua reloaded?)")
        done = state.get("laps") or []
        if live:
            print(f"\r  {state['t']:6.1f} s   {state['speed'] * 3.6:4.0f} km/h", end="", flush=True)
        for number in range(shown, len(done)):
            kind = first_lap if number == 0 else "rolling"
            print(f"\rLap {number + 1}: {format_time(done[number])}  ({kind})        ")
        shown = len(done)
        if state["status"] == "finished":
            return state
        if state["status"] != "running":
            raise McpError(f"the run ended early (status: {state['status']})")
        if time.monotonic() > deadline:
            raise McpError(f"timed out after {timeout:g} s with {shown} of {laps} laps done")
        time.sleep(POLL_SECONDS)


def prepare_road(client, lap, check):
    """Road mode: match the lap to the level's roads and give the AI that list of nodes."""
    graph = json.loads(client.tool("get_navgraph", all=True, maxNodes=100000))
    names = route_from_lap(lap, graph)
    return names, SET_ROUTE.format(names=",".join(lua_string(n) for n in names)), "from a 25 m run-up"


def prepare_lap(client, lap, check):
    """Lap mode: give the AI the lap's own points, and nothing else about how to drive them."""
    here = (check["pos"]["x"], check["pos"]["y"], check["pos"]["z"])
    nearest = min(math.dist(here, (p["x"], p["y"], p["z"])) for p in lap["path"][::SAMPLE_STEP])
    if nearest > MAX_START_DISTANCE:
        raise McpError(f"the car is {nearest:.0f} m from the recorded lap: it was probably driven on another level")
    points = script_from_lap(lap)
    return points, SET_SCRIPT.format(points=lua_points(points)), "standing start"


def run(args):
    lap_name, lap = load_lap(args.lap)
    client = McpClient(f"http://127.0.0.1:{args.port}/mcp", args.request_timeout)
    client.connect()

    check = client.lua_json(PREFLIGHT)
    if not check["vehicle"]:
        raise McpError("there is no car: spawn one on the track first")
    items, set_route, first_lap = (prepare_road if args.mode == "road" else prepare_lap)(client, lap, check)

    if client.lua(INSTALL.format(source=lua_string(LAPLAB.read_text(encoding="utf-8")))) != "true":
        raise McpError("the game did not load lapLab.lua; see beamng.log")
    route = client.lua_json(set_route)
    if "error" in route:
        raise McpError(f"could not set the route: {route['error']}")
    if args.mode == "road":     # in lap mode the game puts the car on the first point itself
        if (answer := client.lua(PLACE.format(distance=START_DISTANCE))) != "ok":
            raise McpError(f"could not place the car: {answer}")
        what = f"{len(items) - 1} road nodes, {route['length']:.0f} m"
    else:
        what = f"{len(items)} points, {route['length']:.0f} m, the recorded line"
    print(f"{check['vehicle']} on {check['level']}: {what} (recorded lap {lap['info']['distance_m']:.0f} m, "
          f"{lap_name}).\nAI aggression {args.aggression:g}, racing {'on' if args.racing else 'off'}.")
    if args.mode == "road":
        time.sleep(SETTLE_SECONDS)

    start = START.format(laps=args.laps, aggression=args.aggression, label=lua_string(args.label),
                         racing="true" if args.racing else "false")
    if (answer := client.lua(start)) != "ok":
        raise McpError(f"could not start the AI: {answer}")

    try:
        state = wait_for_laps(client, args.laps, args.timeout, first_lap)
    finally:
        # The AI is on one extra lap when the last timed lap ends (or the run failed): brake the car.
        try:
            client.lua(STOP)
        except McpError as error:
            print(f"\nwarning: could not stop the AI: {error}", file=sys.stderr)

    laps = state["laps"]
    result = {
        "date": datetime.now().isoformat(timespec="seconds"),
        "label": args.label,
        "mode": args.mode,
        "level": check["level"],
        "vehicle": check["vehicle"],
        "lap_file": lap_name,
        "recorded_lap_s": lap["info"]["time_s"],
        "settings": {"laps": args.laps, "aggression": args.aggression, "racing": args.racing},
        "laps_s": [round(t, 3) for t in laps],
        "rolling_lap_s": round(laps[-1], 3),
        "route_nodes" if args.mode == "road" else "script_points": len(items) - 1 if args.mode == "road" else len(items),
        "route_length_m": round(route["length"], 1),
        "top_speed_kmh": round(state["topSpeed"] * 3.6, 1),
        "damage": round(state["damage"], 1),
    }
    args.dir.mkdir(parents=True, exist_ok=True)
    file = args.dir / datetime.now().strftime("ai_%Y%m%d_%H%M%S.json")
    file.write_text(json.dumps(result, indent=2), encoding="utf-8")
    versus = ""
    if args.mode == "lap":
        versus = f"   recorded lap {format_time(result['recorded_lap_s'])} ({laps[-1] - result['recorded_lap_s']:+.3f} s)"
    print(f"\nRolling lap {format_time(laps[-1])}{versus}   top {result['top_speed_kmh']:.0f} km/h   "
          f"damage {result['damage']:g}   -> {file.name}")


def aggression_value(text):
    value = float(text)
    if not 0.3 <= value <= 1:
        raise argparse.ArgumentTypeError("must be between 0.3 and 1")
    return value


def main():
    parser = argparse.ArgumentParser(description="Time the BeamNG AI on a recorded circuit through MCP.")
    parser.add_argument("--lap", type=Path, help="recorded lap to drive (default: fastest in laps/)")
    parser.add_argument("--mode", choices=("lap", "road"), default="lap",
                        help="lap: the AI drives the lap's line with its own speeds; road: the AI drives the same roads "
                             "with its own line and speeds")
    parser.add_argument("--port", type=int, default=DEFAULT_PORT, help="the game's MCP port")
    parser.add_argument("--laps", type=int, default=DEFAULT_LAPS,
                        help="laps to drive and time; the last one is the result (at least 2)")
    parser.add_argument("--aggression", type=aggression_value, default=DEFAULT_AGGRESSION,
                        help="AI aggression, 0.3 (calm) to 1 (limit of traction)")
    parser.add_argument("--no-racing", dest="racing", action="store_false", help="turn the AI's racing mode off")
    parser.add_argument("--label", default="", help="note saved with the result")
    parser.add_argument("--dir", type=Path, default=HERE / "ai_runs", help="where results are saved")
    parser.add_argument("--timeout", type=float, default=RUN_TIMEOUT, help="give up after this many seconds")
    parser.add_argument("--request-timeout", type=float, default=REQUEST_TIMEOUT,
                        help="seconds to wait for each answer from the game")
    args = parser.parse_args()
    if args.laps < 2:
        parser.error("--laps must be at least 2, or there is no rolling lap")
    try:
        run(args)
    except McpError as error:
        sys.exit(f"error: {error}")
    except KeyboardInterrupt:
        sys.exit("\nstopped")


if __name__ == "__main__":
    main()
