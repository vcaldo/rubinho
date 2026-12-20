"""Report stricter tyre margins and surface exposure without changing eligibility."""
import argparse
import bisect
import csv
import math
from collections import Counter
from pathlib import Path

from . import archive, bench, diagnose, evidence, limits, profile

HARD = {"ASPHALT", "COBBLESTONE", "RUMBLE_STRIP"}  # confirmed hard contact labels on this circuit


def whole(course, p, index):
    """Return each loaded hard tyre's distance inside with both tyre edges accounted for."""
    margins = []
    for name in limits.WHEELS:
        wheel = p.get("wheels", {}).get(name, {})
        if (wheel.get("load", 0) <= 0 or wheel.get("surface") not in HARD or wheel.get("width", 0) <= 0
                or "x" not in wheel or "y" not in wheel):
            continue
        x, y = wheel["x"], wheel["y"]
        if math.hypot(x - p["x"], y - p["y"]) >= limits.MAX_HUB_DISTANCE:
            continue
        edge = course.clearance(x, y, index)
        if edge is None:
            inside = limits.pit_clearance(course, x, y, index)
            if inside is None or wheel["surface"] != "ASPHALT":
                continue
            edge = inside - limits.MARGIN
        margins.append(edge - wheel["width"] / 2)
    return margins


def view(p, s, support, pit, outside, count):
    wheels = []
    for name in limits.WHEELS:
        w = p.get("wheels", {}).get(name, {})
        if ("x" in w and "y" in w and math.hypot(w["x"] - p["x"], w["y"] - p["y"]) < limits.MAX_HUB_DISTANCE):
            surface = w.get("surface") if w.get("load", 0) > 0 else None
            wheels.append([name, w["x"], w["y"], surface])
    return dict(s=s, support=support, pit=pit, outside=outside, wheels=wheels, whole=count,
                x=p["x"], y=p["y"], t=p["t"])


def inspect(course, path):
    groups = [dict(tightest=None, soft=None, soft_frames=0, minimum_whole=None) for _ in diagnose.GATES]
    histogram = Counter()
    best, where = math.inf, None
    totals = Counter()
    exposure = Counter()
    for i, p in enumerate(path):
        index, s = course.locate(p["x"], p["y"])
        group = groups[bisect.bisect_right(diagnose.GATES, s) - 1]
        hits, outside, support, pit, _ = limits.frame(course, p, index)
        margins = whole(course, p, index)
        count = sum(value >= 0 for value in margins)
        histogram[count] += 1
        strongest = max(margins, default=-math.inf)
        if strongest < best:
            best, where = strongest, s
        dt = path[i + 1]["t"] - p["t"] if i + 1 < len(path) else 0
        for key in hits:
            totals[key] += 1
            exposure[key] += dt
        if group["minimum_whole"] is None or group["minimum_whole"] > count:
            group["minimum_whole"] = count
        if support is None:
            continue
        tightest = group["tightest"]
        if not tightest or support < tightest["support"]:
            group["tightest"] = view(p, s, support, pit, outside, count)
        if "soft" in hits:
            group["soft_frames"] += 1
            # Show the most loaded wheels on soft ground at once, breaking ties by lower support.
            current = group["soft"]
            soft = len(hits["soft"])
            if not current or (soft, -support) > (current["count"], -current["support"]):
                group["soft"] = dict(**view(p, s, support, pit, outside, count), count=soft)
    if not histogram:
        raise ValueError("An observed rolling lap is required")
    summary = dict(frames=len(path), minimum_whole=min(histogram),
                   worst_full_margin_m=round(best, 4) if math.isfinite(best) else None,
                   at_m=round(where, 2) if where is not None else None)
    summary.update({f"frames_with_{n}_whole": histogram[n] for n in range(5)})
    for field in ("kerb", "soft", "painted_runoff"):
        summary[field + "_frames"] = totals[field]
        summary[field + "_s"] = round(exposure[field], 4)
    return groups, summary


def report(work):
    state = bench.read(work / "campaign-state.json")
    rows = evidence.records(work)
    if state["phase"] != "complete":
        raise ValueError("A confirmed validation series is required")
    selection = state["best"]
    check = evidence.validation(rows, selection["line"], selection["stage"])
    if check != selection or not check["confirmed"]:
        raise ValueError("The chosen comparison has changed")
    course = archive.calibration(work)
    output = []
    for row in rows:
        if row["stage"] != check["stage"] or not evidence.eligible(row):
            continue
        _, data = inspect(course, profile.measured(work, row)["path"])
        output.append(dict(start_id=row["id"], line=row["line"], time_s=row["rolling_lap_s"], **data))
    with (work / "tyres.csv").open("w", encoding="utf-8", newline="") as file:
        writer = csv.DictWriter(file, fieldnames=output[0].keys(), lineterminator="\n")
        writer.writeheader()
        writer.writerows(output)
    print(f"{work.name} checked {len(output)} eligible validation laps and {sum(r['frames'] for r in output)} frames")
    return output


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--work", type=Path, required=True)
    report(parser.parse_args().work)
