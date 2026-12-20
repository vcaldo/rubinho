"""Build a self-contained HTML reference from one real validation lap."""
import bisect
import csv
import json
import math
import statistics
from pathlib import Path

import ai_lap
import telemetry
from . import bench, braking, diagnose, evidence, limits, profile

TEMPLATE = Path(__file__).with_name("guide.html")
REFERENCE_STEP = 1  # m between samples of the speed chart
SCALE = 100  # centimetres per metre for compact map coordinates


def points(path):
    return [[round(p["x"] * SCALE), round(p["y"] * SCALE)] for p in path]


def pedal(point, name):
    return round(point[name] * 100) if name in point else None


def timeline(track, path):
    """Keep actual frame order even where the nearest reference station moves backwards."""
    if not path or any(any(k not in p for k in ("x", "y", "z", "t", "v", "gear", "brake", "throttle"))
                       for p in path):
        return None
    along = profile.Profile(track, [dict(p, index=i) for i, p in enumerate(path)])
    ordered = sorted(along.samples, key=lambda p: p["index"])
    if len(ordered) != len(path):
        return None
    length = round(track.length)
    arclength = 0.0
    frames = []
    for i, p in enumerate(ordered):
        if i:
            arclength += telemetry.distance(ordered[i - 1], p)
        frames.append([round(p["t"] * 1000), round(arclength * 10), round(p["s"]) % length,
                       round(p["v"] * 3.6, 1), p["gear"], pedal(p, "brake"),
                       pedal(p, "throttle"), round(p["lateral"], 2)])
    try:
        zones = [[start, end, profile.SECTORS[bisect.bisect_right(diagnose.GATES, ordered[low]["s"]) - 1][2]]
                 for start, end, low, _, _ in braking.episodes(ordered)]
    except ValueError:
        return None
    return dict(frames=frames, nearest=[along.at(s)["index"] for s in range(length)], zones=zones)


def gate(path):
    """Use the direction and precision of the Lua script for the displayed timing line."""
    origin = ai_lap.script_gate(path)
    if "dir" not in origin:
        return None
    return [origin["x"], origin["y"], round(origin["dir"]["x"], 6), round(origin["dir"]["y"], 6)]


def payload(track, source, candidate, measured, base, result):
    recorded = profile.Profile(track, measured["path"])
    control = profile.Profile(track, base["path"])
    samples = []
    for s in range(0, round(track.length), REFERENCE_STEP):
        p, b = recorded.at(s), control.at(s)
        samples.append([round(p["x"] * SCALE), round(p["y"] * SCALE), round(p["v"] * 3.6, 1),
                        round(b["v"] * 3.6, 1), p.get("gear"), pedal(p, "brake"), pedal(p, "throttle"),
                        round(p["lateral"], 2), b.get("gear"), pedal(b, "brake"), pedal(b, "throttle")])
    return dict(sections=track.sections, outlines=track.outlines, scale=SCALE, gate=gate(candidate["path"]),
                source=points(source["path"]), target=points(candidate["path"]),
                driven=points(measured["path"]), baseline=points(base["path"]), samples=samples, turns=list(recorded.corners()),
                time=measured["info"]["time_s"], id=measured["run_id"], base_id=base["run_id"],
                vehicle=measured["configuration"], comparison=result)


def details(track, measured, series):
    """Time each eligible group consistently and pinpoint the displayed car's least support."""
    sides = {"base": [], "candidate": []}
    for group, lap in series:
        sequence = []
        for p in lap["path"]:
            found = track.locate(p["x"], p["y"])
            if not found or "t" not in p:
                return []
            sequence.append((found[1], p["t"]))
        try:
            sides[group].append(diagnose.durations(sequence, track.length, lap["info"]["time_s"]))
        except ValueError:
            # Missing diagnostic crossings do not invalidate a measured lap.
            return []
    if not all(sides.values()):
        return []
    closest = [None] * len(profile.SECTORS)
    for p in measured["path"]:
        index, s = track.locate(p["x"], p["y"])
        group = bisect.bisect_right(diagnose.GATES, s) - 1
        _, outside, support, pit, _ = limits.frame(track, p, index)
        if support is None or (closest[group] and closest[group]["support"] <= support):
            continue
        wheels = []
        for name in limits.WHEELS:
            wheel = p.get("wheels", {}).get(name, {})
            if ("x" in wheel and "y" in wheel and
                    math.hypot(wheel["x"] - p["x"], wheel["y"] - p["y"]) < limits.MAX_HUB_DISTANCE):
                surface = wheel.get("surface") if wheel.get("load", 0) > 0 else None
                wheels.append([name, wheel["x"], wheel["y"], surface])
        closest[group] = dict(s=s, support=support, pit=pit, outside=outside, wheels=wheels,
                              x=p["x"], y=p["y"], t=p["t"])
    result = []
    for i, frame in enumerate(closest):
        times = {key: statistics.median(row[i] for row in values) for key, values in sides.items()}
        result.append(dict(**times, tightest=frame))
    return result


def build(folder, source, course, key, series):
    rows = evidence.records(folder)
    result = evidence.validation(rows, key, series)
    if not result["confirmed"]:
        raise ValueError("Complete the alternating validation first")
    group = [r for r in rows if r["stage"] == series]
    chosen = profile.representative(group, key)
    measured = profile.measured(folder, chosen)
    reference = profile.representative(group, result["base"])
    base = profile.measured(folder, reference)
    candidate = bench.read(folder / "lines" / f"{key}.json")
    if bench.digest(source.read_bytes()) != candidate["source_sha256"]:
        raise ValueError("Wrong human source for the driver's reference")
    data = payload(course, ai_lap.load_lap(source)[1], candidate, measured, base, result)
    if result["base"] == "seam":
        data["timeline"] = timeline(course, measured["path"])
        chosen_laps = {chosen["id"]: measured, reference["id"]: base}
        actual = (("base" if r["line"] == result["base"] else "candidate",
                   chosen_laps.get(r["id"]) or profile.measured(folder, r)) for r in group if evidence.eligible(r))
        data["details"] = details(course, measured, actual)
    text = json.dumps(data, separators=(",", ":"), allow_nan=False).replace("<", "\\u003c")
    html = TEMPLATE.read_text(encoding="utf-8").replace("__RUBINHO_DATA__", text)
    (folder / "drive.html").write_text(html, encoding="utf-8", newline="\n")
    with (folder / "corners.csv").open("w", newline="", encoding="utf-8") as file:
        writer = csv.DictWriter(file, data["turns"][0].keys(), lineterminator="\n")
        writer.writeheader()
        writer.writerows(data["turns"])
    print(f"Driver reference from {measured['run_id']} saved in {folder}")
