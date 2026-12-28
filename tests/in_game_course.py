"""Read-only layout check in single-player Freeroam. Run with python -B -m tests.in_game_course."""
import hashlib
import json
import math

from beamng import mcp
from recorder import native
from shared import catalog
from tracks import registry
from .check_edges import BENDS, INSIDE, across
from .test_courses import BRANCHES, hubs, sample

TIMEOUT = 15  # s for a loopback request
ACCEPTED = {"inside", "kerb", "bridge_lower", "bridge_upper", "la_source_outer"} | {
    f"near_{index}" for bends in BENDS.values() for index, _ in bends}
EDGE_STATIONS = {"spa": 2050, "interlagos": 1100, "suzuka": 4780, "marina-bay": 193,
                 "nurburgring": 4050, "nordschleife": 18250}  # m along the reference

# Use a private lab with the clock display disconnected. No vehicle input, callbacks or file writes.
CHECK = """
local v = getPlayerVehicle(0)
assert(not (MPCoreNetwork and MPCoreNetwork.isMPSession()))
assert(core_gamestate.state.state == 'freeroam' and v and v:getVelocity():length() < 0.1)
assert(extensions.rubinhoRecorder and not extensions.rubinhoRecorder.isRecording())
local source = readFile('/%s')
assert(hashStringSHA256(source) == '%s', 'Install the matching recorder first')
local nativeSpec = jsonDecode(source:match('local nativeSpec = jsonDecode%%(%%[=%%[(.-)%%]=%%]%%)'))
local be = {executeJS = function() end}
local rules = (function()
%s
end)()
local lab = (function()
%s
end)()
local layout = extensions.rubinhoRecorder.state().layout
if layout then rules.choose(layout) end
local course = assert(rules.current())
local inputs = jsonDecode(%s)
local result = {level = course.level, layout = course.layout}
for name, frame in pairs(inputs) do
  result[name] = rules.invalid(course, frame) or 'ok'
end
if inputs.bridge_upper then
  local high = inputs.bridge_upper
  high.z = high.z + 8
  assert(rules.invalid(course, high) == 'Off course')
end
local g = course.gate
assert(lab.setHumanGate(g.x,g.y,g.z,g.dir.x,g.dir.y,course.length,course.halfWidth) == 'ok')
assert(lab.arm(1, nil, {id='probe', checkpoints=course.checkpoints, radius=course.radius}) == 'ok')
local function hit(t, x, y)
  lab.accept(v:getID(), t, {x=x, y=y, z=g.z, v=50})
end
hit(1, g.x-g.dir.x, g.y-g.dir.y)
hit(2, g.x+g.dir.x, g.y+g.dir.y)
assert(#lab.state().cuts == 1 and #lab.state().laps == 0)
-- Deliberately skip the first checkpoint. Keep the synthetic step below the jump threshold.
hit(60, course.checkpoints[2][1], course.checkpoints[2][2])
result.order = lab.state().status
assert(#lab.state().laps == 0)
return jsonEncode(result)
"""


def frames(course):
    track = registry.calibration(course)
    station = EDGE_STATIONS.get(course.LAYOUT, EDGE_STATIONS[course.SLUG])
    i = min(range(len(track.segments)), key=lambda j: abs(track.segments[j][-1] - station))
    a, b, c, d, _ = track.sections[i]
    half = math.hypot(a-c, b-d) / 2
    inputs = {"inside": sample(course, i), "kerb": sample(course, i, half - .55),
              "cut": sample(course, i, half + 2.35)}
    for w in inputs["kerb"]["wheels"].values():
        w["surface"] = "RUMBLE_STRIP"
    if course is registry.suzuka:
        inputs["bridge_lower"] = sample(course, 1515)
        inputs["bridge_upper"] = sample(course, 3098)
    if course is registry.spa:
        inputs["la_source_outer"] = across(track, 202, 2, INSIDE)
    for index, distance in BENDS.get(course, ()):
        inputs[f"near_{index}"] = across(track, index, 0, INSIDE)
        inputs[f"cut_{index}"] = across(track, index, 0, distance)
    for name, (x, y) in BRANCHES.get(course, {}).items():
        index, _ = track.locate(x, y)
        inputs[name] = dict(x=x, y=y, z=track.heights[index], wheels=hubs(x, y, 1, 0))
    return inputs


def main():
    client = mcp.McpClient(f"http://127.0.0.1:{mcp.DEFAULT_PORT}/mcp", TIMEOUT)
    client.connect()
    state = client.lua_json("return jsonEncode(extensions.rubinhoRecorder.state())")
    course = registry.resolve(state.get("level"), state.get("layout"))
    inputs = frames(course)
    filename = native.FILES[0]
    digest = hashlib.sha256(native.payload()[filename]).hexdigest()
    result = client.lua_json(CHECK % (filename, digest, native.COURSE.read_text(encoding="utf-8"),
                                      native.LAPLAB.read_text(encoding="utf-8"), mcp.lua_string(json.dumps(inputs))))
    expected = dict(level=course.LEVEL, layout=course.LAYOUT, order="Checkpoint out of order")
    for name, point in inputs.items():
        data = dict(level=course.LEVEL, layout=course.LAYOUT, path=[point])
        outside = catalog.has_track_exit(data, registry.calibration(course))
        assert outside == (name not in ACCEPTED), name
        expected[name] = "Track exit" if outside else "ok"
    assert result == expected, (result, expected)
    print(json.dumps(result, sort_keys=True))


if __name__ == "__main__":
    main()
