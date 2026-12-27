"""Read local lap files and keep measured materials independent of estimated legality."""
import json
import math
import os
from bisect import bisect_right
from pathlib import Path

from tracks.interlagos import LEVEL
from shared.telemetry import (COMMON_UNITS, HUMAN_UNITS, LEGACY_HUMAN_UNITS, SCHEMA, UNITS,
                       WHEEL_SIGNAL_UNITS, distance, finite as number, signals)

WHEELS = ("FL", "FR", "RL", "RR")
MAX_GAP = 0.15  # s, never bridge missing telemetry when measuring events
SECTION = 100  # m along the fixed reference per timing interval
ROOT = Path(__file__).resolve().parents[1]
ARCHIVE = (
    "laps/lap_*.json",
    "human_runs/human_*.json",
    "ai_runs/ai_*/lap_*.json",
    "ai_runs/experiments/*/ai_*/lap_*.json",
)
ARCHIVE_UNITS = {"ai": (UNITS, COMMON_UNITS), "human": (UNITS, LEGACY_HUMAN_UNITS, HUMAN_UNITS)}


def candidates(root, excluded=()):
    for pattern in ARCHIVE:
        if ("ai" if pattern.startswith("ai_runs/") else "human") in excluded:
            continue
        for path in root.glob(pattern):
            if archive_file(path, root):
                yield path


def archive_file(path, root):
    try:
        return path.is_file() and path.resolve().is_relative_to(root)
    except (OSError, RuntimeError, ValueError):
        return False


def folder_candidates(folder):
    for directory, children, files in os.walk(folder):
        parent = Path(directory)
        # Skip links and junctions so an experiment tree cannot loop or scan another tree.
        for name in children[:]:
            child = parent / name
            try:
                if child.resolve() == child:
                    continue
            except (OSError, RuntimeError):
                pass
            children.remove(name)
        for name in files:
            path = parent / name
            if path.suffix.lower() == ".json" and archive_file(path, folder):
                yield path


def read_lap(path, *, data=None, legacy=False):
    if data is None:
        data = json.loads(path.read_text(encoding="utf-8"))
    info, points = data["info"], data["path"]
    if len(points) < 2 or not all(number(info[k]) and info[k] > 0
                                  for k in ("time_s", "distance_m", "top_speed_kmh")):
        raise ValueError("Invalid lap summary")
    if "schema" not in data and (legacy or path.parent.name == "laps"):
        data.setdefault("vehicle", "Unknown")
        data.update(clock="wall", source="human", level=LEVEL,
                    run_id=path.stem, lap=1, start="recorded", gate=points[0])
    elif (data["schema"] != SCHEMA or data["clock"] != "simulation"
          or data["units"] not in ARCHIVE_UNITS.get(data["source"], ()) or not isinstance(data["lap"], int)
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
    fields = ("source", "level", "layout", "map_version", "vehicle", "lap", "run_id", "clock", "start", "reference",
              "configuration", "transmission", "driver_name", "driver", "outlap", "entry")
    return {**{k: data.get(k) for k in fields}, "id": key, **data["info"],
            "wheels": any(p.get("wheels") for p in data["path"])}


def crossings_at(points, length, gates):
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
        if x == 0:
            crossings[0] = a["t"]
        # A single frame can cross the last section and the seam at Spa.
        for i in range(bisect_right(gates, x), bisect_right(gates, y)):
            gate = gates[i]
            key = 0 if gate == length else gate
            crossings[key] = a["t"] + (b["t"] - a["t"]) * (gate - x) / (y - x)
    return crossings


def section_times(points, length, duration):
    count = math.ceil(length / SECTION)
    gates = [i * SECTION for i in range(count)] + [length]
    crossings = {int(s // SECTION): t for s, t in crossings_at(points, length, gates).items()}
    return [round((crossings[(i + 1) % count] - crossings[i]) % duration, 4)
            if i in crossings and (i + 1) % count in crossings else None for i in range(count)]


class EventLog:
    """Events can span multiple batches. Only the two active events can still change."""

    def __init__(self, threshold):
        if threshold not in range(1, 5):
            raise ValueError("Outside wheel threshold must be 1 to 4")
        self.threshold = threshold
        self.active = {}
        self.events = []
        self.changes = []

    def extend(self, points):
        for i in range(len(self.changes), len(points)):
            self.changes.append([])
            self._add(points, i)

    def _add(self, points, i):
        p = points[i]
        kerb, outside = [], []
        for name in WHEELS:
            wheel = p["wheels"].get(name, {})
            if wheel.get("surface") == "RUMBLE_STRIP":
                kerb.append(name)
            if wheel.get("limit") == "outside":
                outside.append(name)
        gap = i and p["t"] - points[i - 1]["t"] > MAX_GAP
        for kind, names in (("kerb", kerb), ("exit", outside if len(outside) >= self.threshold else [])):
            if gap:
                self.active.pop(kind, None)
            if kind not in self.active and names:
                self.active[kind] = len(self.events)
                self.events.append(dict(kind=kind, index=i, wheels=[], peak=p["v"]))
            if kind not in self.active:
                continue
            number = self.active[kind]
            event = self.events[number]
            event["end"] = i
            event["duration"] = p["t"] - points[event["index"]]["t"]
            if names:
                event["wheels"] = sorted(set(event["wheels"]) | set(names))
                event["peak"] = max(event["peak"], p["v"])
            else:
                del self.active[kind]
            self.changes[-1].append(number)

    def since(self, first):
        changed = {n for batch in self.changes[first:] for n in batch}
        return {n: self.events[n].copy() for n in changed}


def find_events(points, threshold=4):
    log = EventLog(threshold)
    log.extend(points)
    return log.events


def wheel_limit(track, point, wheel, projection):
    if projection and "x" in wheel and "y" in wheel and math.hypot(
            wheel["x"] - point["x"], wheel["y"] - point["y"]) < 5:
        return track.limit(wheel, projection[0])
    return "unknown"


def has_track_exit(data, track):
    """Short-circuit the default four-wheel exit check without building a trajectory."""
    if (not track.sections or data["level"].lower() != (track.level or LEVEL)
            or track.layout and data.get("layout", track.layout) != track.layout):
        return False
    for point in data["path"]:
        wheels = point.get("wheels", {})
        if not all(name in wheels for name in WHEELS):
            continue
        projection = track.locate(point["x"], point["y"], point.get("z"))
        if all(wheel_limit(track, point, wheels[name], projection) == "outside" for name in WHEELS):
            return True
    return False


class Trajectory:
    def __init__(self, track, level):
        self.track = track if track.sections and level.lower() == (track.level or LEVEL) else None
        self.points = []
        self.previous = None
        self.length = 0.0
        self.has_signals = False

    def add(self, p):
        if self.previous is not None:
            self.length += distance(p, self.previous)
        self.previous = p
        projection = self.track.locate(p["x"], p["y"], p.get("z")) if self.track else None
        wheels = {}
        for name, w in p.get("wheels", {}).items():
            status = wheel_limit(self.track, p, w, projection)
            surface = w.get("surface") if w.get("load", 0) > 0 else None
            wheel = {k: w[k] for k in ("x", "y", "z", "load", *WHEEL_SIGNAL_UNITS) if number(w.get(k))}
            wheel.update(surface=surface, limit=status)
            wheels[name] = wheel
            self.has_signals = self.has_signals or any(k in wheel for k in WHEEL_SIGNAL_UNITS)
        point = dict(x=p["x"], y=p["y"], z=p["z"], t=p["t"], v=round(p["v"] * 3.6, 2),
                     d=round(self.length, 3), s=round(projection[1], 3) if projection else None,
                     wheels=wheels, gear=p.get("gear"), gearbox=p.get("gearbox"))
        readings = signals(p)
        self.has_signals = self.has_signals or bool(readings)
        point.update(readings)
        self.points.append(point)


def analyse(data, track, threshold=4):
    trajectory = Trajectory(track, data["level"])
    for p in data["path"]:
        trajectory.add(p)
    result = trajectory.points
    splits = section_times(result, track.length, data["info"]["time_s"]) if trajectory.track else []
    return dict(points=result, gate=data.get("gate"), events=find_events(result, threshold),
                splits=splits, section=SECTION, driverTelemetry=trajectory.has_signals, maxGap=MAX_GAP)
