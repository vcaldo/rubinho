"""Check the submitted path independently of any recorder status or claimed time."""
import math

from tracks import registry
from . import catalog
from .projection import HEIGHT
from .telemetry import finite

JUMP = 8  # m of unexplained motion, same as the native timing lab
GATE_TRAVEL = 12  # m beyond the plane, allowing for the first simulation frame
MIN_LAP_FRACTION = .5  # same minimum integrated distance as the timing lab
MAX_STEP = 20  # m between neighboring track projections, as for section crossings


def gate_coordinates(p, gate):
    dx, dy = gate["dir"]["x"], gate["dir"]["y"]
    norm = math.hypot(dx, dy)
    x, y = p["x"] - gate["x"], p["y"] - gate["y"]
    return (x * dx + y * dy) / norm, abs(x * dy - y * dx) / norm


def reason(data, course, points, outside):
    """Return a displayable exclusion reason. Old session gates can be anywhere on Interlagos."""
    # An opt-in ranking may include exits only after every course check passes.
    track = registry.calibration(course)
    path = data["path"]
    modern = "layout" in data
    if modern:
        for p in (path[0], path[-1]):
            along, lateral = gate_coordinates(p, course.GP_GATE)
            if (not -.01 <= along <= GATE_TRAVEL or lateral >= course.GATE_HALF_WIDTH
                    or abs(p["z"] - course.GP_GATE["z"]) > HEIGHT):
                return "Incorrect finish line"
        facing = path[0]["dir"]
        if sum(facing[k] * course.GP_GATE["dir"][k] for k in "xy") <= 0:
            return "Wrong direction"
    checks = registry.checkpoints(course)
    next_index = 0
    progress = driven = 0
    for i, (p, view) in enumerate(zip(path, points)):
        station = view["s"]
        if station is None:
            return "Off course"
        if modern:
            if track.heights:
                location = track.locate(p["x"], p["y"], p["z"])
                if not location:
                    return "Off course"
                index = location[0]
                if abs(p["z"] - track.heights[index]) > HEIGHT:
                    return "Off course"
            # A missing contact is never evidence that a tyre is on the tarmac.
            wheels = p["wheels"]
            if not all(name in wheels and all(finite(wheels[name].get(k)) for k in ("x", "y", "width", "load"))
                       and 0 < wheels[name]["width"] < 2
                       and math.hypot(wheels[name]["x"] - p["x"], wheels[name]["y"] - p["y"]) < 5
                       for name in catalog.WHEELS):
                return "Incomplete wheel telemetry"
        if i:
            prev = path[i-1]
            dt = p["t"] - prev["t"]
            step = math.remainder(station - points[i-1]["s"], track.length)
            if modern:
                if not 0 < dt <= catalog.MAX_GAP:
                    return "Telemetry gap"
                if (math.dist([p[k] for k in "xyz"], [prev[k] for k in "xyz"]) > JUMP + 2 * prev["v"] * dt
                        or abs(step) >= MAX_STEP):
                    return "Position jump"
                along, lateral = gate_coordinates(p, course.GP_GATE)
                if lateral < course.GATE_HALF_WIDTH and abs(along) <= MAX_STEP:
                    last = gate_coordinates(prev, course.GP_GATE)[0]
                    if along < 0 <= last:
                        return "Wrong direction"
                    if last < 0 <= along and i != len(path)-1:
                        return "Early finish crossing"
            progress += step
            driven += p["v"] * dt
        if next_index < len(checks):
            x, y = p["x"], p["y"]
            a, b = checks[next_index]
            if (x-a)**2 + (y-b)**2 < course.CHECKPOINT_RADIUS**2:
                next_index += 1
            elif modern and any((x-a)**2 + (y-b)**2 < course.CHECKPOINT_RADIUS**2
                                for a, b in checks[next_index+1:]):
                return "Checkpoint out of order"
    if modern and (next_index != len(checks) or driven < MIN_LAP_FRACTION * course.GP_LENGTH
                   or gate_coordinates(path[-2], course.GP_GATE)[0] >= 0):
        return "Incomplete lap"
    if abs(progress - track.length) > MAX_STEP:
        return "Incomplete or reversed lap"
    return "Track exit" if outside else None
