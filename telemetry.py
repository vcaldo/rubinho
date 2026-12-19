"""Store measured BeamNG samples, independently of the AI's input line."""
import json
import math
from pathlib import Path

CHUNK = 250  # frames per MCP reply
SCHEMA = "rubinho.telemetry/1"
UNITS = {"position": "m", "width": "m", "v": "m/s", "t": "s", "load": "N"}
PEDALS = ("throttle", "brake", "clutch", "parkingbrake")
DRIVER_UNITS = {
    **{name + suffix: "ratio" for name in PEDALS for suffix in ("", "Input")},
    "steeringInput": "ratio", "steeringApplied": "ratio", "steeringDeg": "deg",
    "gLong": "g", "gLat": "g", "gVert": "g", "rpm": "rpm", "yawRate": "rad/s",
    "absActive": "0/1", "tcsActive": "0/1",
}
HUMAN_UNITS = {**UNITS, **DRIVER_UNITS, "wheelSpeed": "m/s"}


def finite(value):
    return type(value) in (float, int) and math.isfinite(value)


def driver_signals(frame):
    return {k: frame[k] for k in DRIVER_UNITS if finite(frame.get(k))}


def distance(a, b):
    return math.dist([a[k] for k in "xyz"], [b[k] for k in "xyz"])


def read_trace(client, state, first=1, last=None):
    count = state["samples"] if last is None else last
    trace = []
    for first in range(first, count + 1, CHUNK):
        size = min(CHUNK, count - first + 1)
        batch = client.lua_json(f"return jsonEncode(extensions.lapLab.readTrace({first}, {size}))")
        if not isinstance(batch, list) or len(batch) != size:
            raise ValueError(f"Incomplete telemetry at sample {first}")
        trace.extend(batch)
    return trace


def sample(frame, start, first):
    point = {k: round(frame[k], 4) for k in "xyzv"}
    point["t"] = round(frame["t"] - start, 7)
    if first:
        for key in ("dir", "up"):
            if key in frame:
                point[key] = frame[key]
    if finite(frame.get("gear")):
        point["gear"] = frame["gear"]
    point["gearbox"] = frame.get("gearbox")
    for key in ("phase", "selector", "ignition", "engineRunning"):
        if key in frame:
            point[key] = frame[key]
    point.update(driver_signals(frame))
    point["wheels"] = {
        name: {k: round(v, 4) if isinstance(v, float) else v for k, v in wheel.items()
               if k != "wheelSpeed" or finite(v)}
        for name, wheel in (frame.get("wheels") or {}).items()
    }
    return point


def split_laps(trace, state, check, source, run_id, reference, gate):
    """GE cuts are one-based, inclusive. Share the crossing sample across the seam."""
    cuts = state["cuts"]
    if source == "ai":
        cuts = [1, *cuts]
    if (len(cuts) != len(state["laps"]) + 1 or cuts[0] != 1 or cuts[-1] != len(trace)
            or any(a >= b for a, b in zip(cuts, cuts[1:]))
            or any(b["t"] <= a["t"] for a, b in zip(trace, trace[1:]))):
        raise ValueError("Invalid trace or lap cuts")
    for number, (a, b, duration) in enumerate(zip(cuts, cuts[1:], state["laps"]), 1):
        standing = number == 1 and source == "ai"
        start = 0 if standing else trace[a - 1]["t"]
        path = [sample(frame, start, i == 0) for i, frame in enumerate(trace[a - 1:b])]
        if abs(path[-1]["t"] - duration) > 0.0001:
            raise ValueError("Lap time disagrees with trace")
        length = sum(map(distance, path, path[1:]))
        yield {
            "schema": SCHEMA, "source": source, "run_id": run_id, "lap": number,
            "level": check["level"], "vehicle": check["vehicle"], "game": check.get("game"),
            "configuration": check.get("configuration"), "transmission": trace[a - 1].get("transmission"),
            "clock": "simulation", "units": HUMAN_UNITS if source == "human" else UNITS,
            "reference": reference,
            "start": "standing" if standing else "rolling",
            "gate": {k: gate[k] for k in ("x", "y", "z", "dir") if k in gate},
            "info": {"time_s": round(duration, 7), "distance_m": round(length, 2),
                     "top_speed_kmh": round(max(p["v"] for p in path) * 3.6, 1),
                     "points": len(path)},
            "path": path,
        }


def write_json(path: Path, data):
    # Publish only complete files to a dashboard running during capture.
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, separators=(",", ":"), allow_nan=False), encoding="utf-8")
    tmp.replace(path)
