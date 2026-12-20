"""Store measured BeamNG samples, independently of the AI's input line."""
import json
import math
import os
import tempfile
from contextlib import contextmanager
from pathlib import Path

CHUNK = 250  # frames per MCP reply
SCHEMA = "rubinho.telemetry/1"
UNITS = {"position": "m", "width": "m", "v": "m/s", "t": "s", "load": "N"}
PEDALS = ("throttle", "brake", "clutch", "parkingbrake")
SIGNAL_UNITS = {
    **dict.fromkeys(PEDALS, "ratio"),
    "steeringApplied": "ratio", "steeringDeg": "deg",
    "gLong": "g", "gLat": "g", "gVert": "g", "rpm": "rpm", "yawRate": "rad/s",
    "absActive": "0/1", "tcsActive": "0/1",
}
INPUT_UNITS = {**{name + "Input": "ratio" for name in PEDALS}, "steeringInput": "ratio"}
SAMPLE_SIGNALS = (*SIGNAL_UNITS, *INPUT_UNITS)
WHEEL_SIGNAL_UNITS = {"wheelSpeed": "m/s", "steerDeg": "deg"}
COMMON_UNITS = {**UNITS, **SIGNAL_UNITS, **WHEEL_SIGNAL_UNITS, "gear": "index"}
HUMAN_UNITS = {**COMMON_UNITS, **INPUT_UNITS}
LEGACY_HUMAN_UNITS = {**UNITS, **SIGNAL_UNITS, **INPUT_UNITS, "wheelSpeed": "m/s"}


@contextmanager
def vehicle_session():
    """Keep local recorders and AI runs from sharing the player car, even without MCP."""
    path = Path(tempfile.gettempdir()) / "rubinho-beamng-player.lock"
    with path.open("a+b") as lock:
        try:
            if os.name == "nt":
                import msvcrt
                lock.seek(0)
                msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as error:
            raise ValueError("Stop the other Rubinho recording or test before using the player vehicle") from error
        yield


def finite(value):
    return type(value) in (float, int) and math.isfinite(value)


def signals(frame):
    return {k: frame[k] for k in SAMPLE_SIGNALS if finite(frame.get(k))}


def distance(a, b):
    return math.dist([a[k] for k in "xyz"], [b[k] for k in "xyz"])


def read_trace(client, state, first=1, last=None, checkpoint=None):
    count = state["samples"] if last is None else last
    trace = []
    for first in range(first, count + 1, CHUNK):
        if checkpoint:
            checkpoint()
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
    for key in ("gearbox", "phase", "selector", "ignition", "engineRunning"):
        if frame.get(key) is not None:
            point[key] = frame[key]
    point.update(signals(frame))
    point["wheels"] = {
        name: {
            **{k: round(wheel[k], 4) for k in ("x", "y", "z", "width", "load", *WHEEL_SIGNAL_UNITS)
               if finite(wheel.get(k))},
            **{k: wheel[k] for k in ("ids", "surface") if wheel.get(k) is not None},
        }
        for name, wheel in (frame.get("wheels") or {}).items()
    }
    return point


def split_laps(trace, state, check, source, run_id, reference, gate):
    """GE cuts are one-based, inclusive. Share the crossing sample across the seam."""
    cuts = state["cuts"]
    short = source == "ai" and bool(state.get("shortStart"))
    if source == "ai" and not short:
        cuts = [1, *cuts]
    if (len(cuts) != len(state["laps"]) + 1 or cuts[0] < 1 or (not short and cuts[0] != 1)
            or cuts[-1] != len(trace)
            or any(a >= b for a, b in zip(cuts, cuts[1:]))
            or any(b["t"] <= a["t"] for a, b in zip(trace, trace[1:]))):
        raise ValueError("Invalid trace or lap cuts")
    for number, (a, b, duration) in enumerate(zip(cuts, cuts[1:], state["laps"]), 1):
        standing = number == 1 and source == "ai" and not short
        start = 0 if standing else trace[a - 1]["t"]
        path = [sample(frame, start, i == 0) for i, frame in enumerate(trace[a - 1:b])]
        if abs(path[-1]["t"] - duration) > 0.0001:
            raise ValueError("Lap time disagrees with trace")
        length = sum(map(distance, path, path[1:]))
        yield {
            "schema": SCHEMA, "source": source, "run_id": run_id, "lap": number,
            "level": check["level"], "vehicle": check["vehicle"], "game": check.get("game"),
            "configuration": check.get("configuration"), "transmission": trace[a - 1].get("transmission"),
            "clock": "simulation", "units": HUMAN_UNITS if source == "human" else COMMON_UNITS,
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
