"""Read local lap files and keep measured materials independent of estimated legality."""
import json
import math
from pathlib import Path

from telemetry import SCHEMA, UNITS, distance

WHEELS = ("FL", "FR", "RL", "RR")
MAX_GAP = 0.15  # s, never bridge missing telemetry when measuring events
SECTION = 100  # m along the fixed reference per timing interval
ROOT = Path(__file__).resolve().parents[1]


def number(value):
    return type(value) in (float, int) and math.isfinite(value)


def candidates(root):
    for pattern in ("laps/lap_*.json", "human_runs/human_*.json", "ai_runs/ai_*/lap_*.json"):
        for path in root.glob(pattern):
            if path.is_file() and path.resolve().is_relative_to(root):
                yield path


def read_lap(path):
    data = json.loads(path.read_text(encoding="utf-8"))
    info, points = data["info"], data["path"]
    if len(points) < 2 or not all(number(info[k]) and info[k] > 0
                                  for k in ("time_s", "distance_m", "top_speed_kmh")):
        raise ValueError("Invalid lap summary")
    if "schema" not in data and path.parent.name == "laps":
        data.update(clock="wall", source="human", vehicle="Unknown", level="gheo_interlagos",
                    run_id=path.stem, lap=1, start="recorded", gate=points[0])
    elif (data["schema"] != SCHEMA or data["units"] != UNITS or data["clock"] != "simulation"
          or data["source"] not in ("ai", "human") or not isinstance(data["lap"], int)
          or not all(isinstance(data[k], str) for k in ("run_id", "level", "vehicle", "start"))):
        raise ValueError("Unsupported telemetry")
    previous = -1
    for p in points:
        if (not all(number(p[k]) for k in "xyztv") or p["t"] < 0 or p["t"] <= previous or p["v"] < 0):
            raise ValueError("Invalid trajectory")
        previous = p["t"]
        for w in p.get("wheels", {}).values():
            if not all(number(w[k]) for k in ("x", "y", "z", "width", "load") if k in w):
                raise ValueError("Invalid wheel")
    if abs(points[-1]["t"] - info["time_s"]) > 0.002:
        raise ValueError("Inconsistent duration")
    return data


def summary(data, key):
    fields = ("source", "level", "vehicle", "lap", "run_id", "clock", "start", "reference",
              "configuration", "transmission")
    return {**{k: data.get(k) for k in fields}, "id": key, **data["info"],
            "wheels": any(p.get("wheels") for p in data["path"])}


def section_times(points, length, duration):
    """Interpolate forward crossings of fixed gates, even across a rotated recording seam."""
    crossings = {}
    for a, b in zip(points, points[1:]):
        x, y = a["s"], b["s"]
        if x is None or y is None or b["t"] - a["t"] > MAX_GAP:
            continue
        if x - y > length / 2:
            y += length
        if not 0 < y - x < 20:
            continue
        gate = min((int(x // SECTION) + 1) * SECTION, length)
        if x == 0:
            crossings[0] = a["t"]
        if gate <= y:
            key = 0 if gate == length else int(gate // SECTION)
            crossings[key] = a["t"] + (b["t"] - a["t"]) * (gate - x) / (y - x)
    count = math.ceil(length / SECTION)
    return [round((crossings[(i + 1) % count] - crossings[i]) % duration, 4)
            if i in crossings and (i + 1) % count in crossings else None for i in range(count)]


def find_events(points, threshold=4):
    if threshold not in range(1, 5):
        raise ValueError("Outside wheel threshold must be 1 to 4")
    active = {}
    events = []
    for i, p in enumerate(points):
        kerb, outside = [], []
        for name in WHEELS:
            wheel = p["wheels"].get(name, {})
            if wheel.get("surface") == "RUMBLE_STRIP":
                kerb.append(name)
            if wheel.get("limit") == "outside":
                outside.append(name)
        gap = i and p["t"] - points[i - 1]["t"] > MAX_GAP
        for kind, names in (("kerb", kerb), ("exit", outside if len(outside) >= threshold else [])):
            if kind in active and (gap or not names):
                event = active.pop(kind)
                event["end"] = i - 1 if gap else i
            if names:
                if kind not in active:
                    active[kind] = dict(kind=kind, index=i, wheels=[], peak=p["v"])
                    events.append(active[kind])
                event = active[kind]
                event["wheels"] = sorted(set(event["wheels"]) | set(names))
                event["peak"] = max(event["peak"], p["v"])
    for event in events:
        event.setdefault("end", len(points) - 1)
        event["duration"] = points[event["end"]]["t"] - points[event["index"]]["t"]
    return events


def analyse(data, track, threshold=4):
    result, length = [], 0.0
    use_map = bool(track.sections and data["level"].lower() == "gheo_interlagos")
    prev = data["path"][0]
    for p in data["path"]:
        length += distance(p, prev)
        prev = p
        projection = track.locate(p["x"], p["y"]) if use_map else None
        wheels = {}
        for name, w in p.get("wheels", {}).items():
            status = "unknown"
            if projection and "x" in w and "y" in w and math.hypot(w["x"] - p["x"], w["y"] - p["y"]) < 5:
                status = track.limit(w, projection[0])
            surface = w.get("surface") if w.get("load", 0) > 0 else None
            wheels[name] = dict(x=w.get("x"), y=w.get("y"), surface=surface, limit=status)
        result.append(dict(x=p["x"], y=p["y"], t=p["t"], v=round(p["v"] * 3.6, 2),
                           d=round(length, 3), s=round(projection[1], 3) if projection else None,
                           wheels=wheels, gear=p.get("gear"), gearbox=p.get("gearbox")))
    splits = section_times(result, track.length, data["info"]["time_s"]) if use_map else []
    return dict(points=result, gate=data.get("gate"), events=find_events(result, threshold),
                splits=splits, section=SECTION)
