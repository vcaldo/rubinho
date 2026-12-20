"""Read the offline lap payload written by BeamLap 0.1.275."""
import json
import math

from dashboard.track import GP_GATE, REFERENCE, Track
from telemetry import finite

LEVEL = "gheo_interlagos"
START_RADIUS = 20  # m from the GP timing node to the first and last samples
START_HALF_WIDTH = 12  # m, GP gate half-width plus room for the car and sample spacing
MAX_SEGMENT = 35  # m, including the seam between the last and first samples
EDGE_TIME = 1  # s of tolerance at either end of the nominal 10 Hz trace
GATE_TOLERANCE = 1  # m of longitudinal tolerance for samples near the timing plane


def validate_gp(positions, heading):
    """Check the seam against the GP gate and wind once around the GP reference."""
    origin = tuple(GP_GATE[k] for k in "xyz")
    forward = GP_GATE["dir"]["x"], GP_GATE["dir"]["y"]
    first, last = positions[0], positions[-1]
    start_side, end_side = [sum((p[i] - origin[i]) * forward[i] for i in range(2))
                            for p in (first, last)]
    lateral = max(abs((p[0] - origin[0]) * forward[1] - (p[1] - origin[1]) * forward[0])
                  for p in (first, last))
    if (max(math.dist(p, origin) for p in (first, last)) > START_RADIUS
            or lateral > START_HALF_WIDTH
            or start_side < -GATE_TOLERANCE or end_side > GATE_TOLERANCE):
        raise ValueError("the trace must start and finish at the Gheo Interlagos GP timing line")
    if sum(a * b for a, b in zip(heading, forward)) <= 0:
        raise ValueError("the initial heading must face forward at the GP timing line")

    reference = Track(json.loads(REFERENCE.read_text(encoding="utf-8"))["sections"])
    stations = []
    for x, y, _ in positions:
        projection = reference.locate(x, y)
        if projection is None:
            raise ValueError("the trace leaves the Gheo Interlagos GP reference")
        stations.append(projection[1])
    advance = sum(math.remainder(b - a, reference.length)
                  for a, b in zip(stations, stations[1:] + stations[:1]))
    if not math.isclose(advance, reference.length, abs_tol=1):
        raise ValueError("the trace must cover one forward Gheo Interlagos GP lap")


def load(path):
    data = json.loads(path.read_text(encoding="utf-8-sig"))
    if not isinstance(data, dict) or data.get("direction") != "forward":
        raise ValueError("expected an offline BeamLap payload in the forward direction")
    course = data.get("course")
    if course is not None and (not isinstance(course, dict) or course.get("closed") is not True
                               or str(course.get("levelId", "")).lower() != LEVEL):
        raise ValueError("expected a closed course on Gheo Interlagos")
    duration = data.get("lapTime")
    if not finite(duration) or duration <= 0:
        raise ValueError("missing or invalid lapTime in seconds")
    trace = data.get("trace")
    samples = trace.get("samples") if isinstance(trace, dict) else None
    if not isinstance(samples, list) or len(samples) < 3:
        raise ValueError("missing or insufficient trace samples")

    positions = []
    previous = -1
    for i, sample in enumerate(samples, 1):
        if (not isinstance(sample, list) or len(sample) < 5
                or not all(finite(value) for value in sample[:5])):
            raise ValueError(f"sample {i} must contain time, XYZ in metres and heading in degrees")
        t, x, y, z, heading = sample[:5]
        if not (0 <= t <= duration and t > previous):
            raise ValueError(f"sample {i} is outside the lap clock or out of order")
        if not -180 <= heading <= 180:
            raise ValueError(f"sample {i} has an invalid heading")
        positions.append((x, y, z))
        previous = t
    if samples[0][0] > EDGE_TIME or duration - previous > EDGE_TIME:
        raise ValueError("the trace does not cover the full lap time")
    distances = [math.dist(a, b) for a, b in zip(positions, positions[1:] + positions[:1])]
    if max(distances) > MAX_SEGMENT:
        raise ValueError("the trace has a gap or does not close at the finish")

    yaw = math.radians(samples[0][4])
    direction = math.cos(yaw), math.sin(yaw)
    validate_gp(positions, direction)
    points = [dict(zip("xyz", xyz)) for xyz in positions]
    points[0]["dir"] = dict(x=direction[0], y=direction[1], z=0)
    points[0]["up"] = dict(x=0, y=0, z=1)
    return {"source": "beamlap", "path": points,
            "info": {"time_s": duration, "distance_m": sum(distances)}}
