"""Read the offline lap payload written by BeamLap 0.1.275."""
import json
import math

from tracks.interlagos import LEVEL, validate_gp
from shared.telemetry import finite

MAX_SEGMENT = 35  # m, including the seam between the last and first samples
EDGE_TIME = 1  # s of tolerance at either end of the nominal 10 Hz trace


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
