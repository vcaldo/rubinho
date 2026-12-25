"""Measure the lateral extent of already classified wheel exits, without recutting laps."""
import argparse
import bisect
import csv
import math
import statistics
from collections import defaultdict
from pathlib import Path

from shared.projection import MARGIN, RANGE
from . import archive, bench, evidence, geometry, limits, profile, response

FIELDS = (
    "source", "id", "stage", "line", "status", "lap", "start", "time_s", "from_m", "to_m",
    "start_s", "end_s", "samples", "sample_span_m", "deepest_at_m", "deepest_s",
    "all_tyres_beyond_m", "excess_over_margin_m", "outermost_tyre_beyond_m", "surfaces",
)


def extent(course, samples):
    """Measure distance past the nearest stripe at the inward edge of each tyre."""
    if not samples:
        raise ValueError("An exit must contain a measured frame")
    depth, outer, surfaces = [], 0.0, set()
    for p in samples:
        index, s = course.locate(p["x"], p["y"])
        if limits.frame(course, p, index)[1] != len(limits.WHEELS):
            raise ValueError("Wheel evidence no longer matches an exit")
        distances = []
        for name in limits.WHEELS:
            w = p["wheels"][name]
            margin = course.clearance(w["x"], w["y"], index)
            distances.append(-margin - w["width"] / 2)
            surfaces.add(w.get("surface", "unknown"))
        depth.append((min(distances), s, p["t"]))
        outer = max(outer, *distances)
    deepest, at, t = max(depth, key=lambda x: x[0])
    length = sum(abs(geometry.xy(q) - geometry.xy(p)) for p, q in zip(samples, samples[1:]))
    return dict(sample_span_m=round(length, 3), deepest_at_m=round(at, 2), deepest_s=t,
                all_tyres_beyond_m=round(deepest, 4), excess_over_margin_m=round(deepest - MARGIN, 4),
                outermost_tyre_beyond_m=round(outer, 4), surfaces=" ".join(sorted(surfaces)))


def points(folder, row, lap):
    if "summary" in row:
        return profile.measured(folder, row, lap["lap"])["path"]
    with archive.attempt(folder, row) as raw:
        if lap.get("time_s") is None:
            return evidence.partial_lap(raw / "partial.json", lap["lap"])["path"]
        filename = raw / f"lap_{lap['lap']:03}.json"
        if bench.digest(filename.read_bytes()) != lap["sha256"]:
            raise ValueError(f"Telemetry changed for {row['id']}")
        return bench.read(filename)["path"]


def excursions(source, folder):
    course = archive.calibration(folder)
    for row in evidence.records(folder):
        for lap in [*row["laps"], row.get("partial", {})]:
            events = [event for event in lap.get("events", []) if event["kind"] == "exit"]
            if not events:
                continue
            path = points(folder, row, lap)
            clock = [p["t"] for p in path]
            for event in events:
                start = bisect.bisect_left(clock, event["start_s"])
                samples = path[start:start + event["samples"]]
                if (len(samples) != event["samples"] or samples[0]["t"] != event["start_s"]
                        or samples[-1]["t"] > event["end_s"]):
                    raise ValueError(f"Inconsistent event clock in {row['id']}")
                yield dict(source=source, id=row["id"], stage=row["stage"], line=row["line"],
                           status=row["status"], lap=lap["lap"], start=lap["start"], time_s=lap["time_s"],
                           from_m=event["at_m"], to_m=event["to_m"], samples=event["samples"],
                           start_s=event["start_s"], end_s=event["end_s"], **extent(course, samples))


def target_offset(course, target, center, normal, station):
    """Intersect the actual submitted polygon, even across a jump in projected station."""
    crossings = []
    for a, b in zip(target, target[1:] + target[:1]):
        p, q = geometry.xy(a) - center, geometry.xy(b) - center
        x, y = geometry.cross(p, normal), geometry.cross(q, normal)
        if x <= 0 < y:
            relative = p + x / (x - y) * (q - p)
            point = center + relative
            found = course.locate(point.real, point.imag)
            if (found and abs(relative) <= 2 * RANGE
                    and abs(math.remainder(found[1] - station, course.length)) <= 2 * RANGE):
                crossings.append(geometry.dot(relative, normal))
    return min(crossings, key=abs, default=None)


def repeated_extents(events):
    """Keep long sequences of exit notifications from overweighting one start."""
    groups = defaultdict(list)
    for event in events:
        groups[event["id"]].append(event)
    peaks = [max(e["all_tyres_beyond_m"] for e in group) for group in groups.values()]
    spans = [sum(e["sample_span_m"] for e in group) for group in groups.values()]
    return dict(least_peak_m=min(peaks, default=None),
                median_peak_m=round(statistics.median(peaks), 4) if peaks else None,
                median_sample_span_m=round(statistics.median(spans), 3) if spans else None)


def reference_row(entry, events):
    """Keep clock availability, geometric exits and uncertainty separate at the admission stage."""
    root = Path(entry["work"])
    refs = [r for r in evidence.records(root) if r["stage"] == "reference"]
    if any(r["line"] != "seam" for r in refs):
        raise ValueError("This reference table requires seam-only starts")
    rolling = {r["id"]: lap for r in refs for lap in r["laps"] if lap["start"] == "rolling"}
    exits, uncertain, by_turn = set(), set(), defaultdict(set)
    for key, lap in rolling.items():
        reasons = set(lap["reasons"])
        if "exit" in reasons:
            exits.add(key)
        if reasons - {"exit"}:
            uncertain.add(key)
    occurrences = [e for e in events if e["source"] == entry["id"] and e["id"] in rolling
                   and e["start"] == "rolling" and e["time_s"] is not None]
    if exits != {e["id"] for e in occurrences}:
        raise ValueError("Exit extent logs do not match the recorded reference")
    for event in occurrences:
        sector = next((name for start, end, _, name in profile.SECTORS
                       if start <= event["deepest_at_m"] < end), "Gate")
        by_turn[sector].add(event["id"])
    fastest = min((r["rolling_lap_s"] for r in refs if r["rolling_lap_s"] is not None), default=None)
    row = dict(sample=entry["id"], starts=len(refs), completed_rolling=len(rolling),
               eligible=sum(evidence.eligible(r) for r in refs), with_exit=len(exits),
               uncertain=len(uncertain), uncertain_only=len(uncertain - exits),
               failures=sum(r["status"] != "finished" for r in refs),
               fastest_clock_s=fastest, exit_groups=", ".join(f"{n} ({len(v)})" for n, v in by_turn.items()),
               deepest_m=None, at_m=None, requested_lateral_m=None, driven_lateral_m=None,
               tracking_delta_m=None, deepest_id=None, contact_materials=None, **repeated_extents(occurrences))
    if not occurrences:
        return row
    worst = max(occurrences, key=lambda e: e["all_tyres_beyond_m"])
    attempt = next(r for r in refs if r["id"] == worst["id"])
    course = archive.calibration(root)
    requested = response.target(root, Path(entry["input"]), attempt)
    samples = points(root, attempt, rolling[attempt["id"]])
    p = next(p for p in samples if p["t"] == worst["deepest_s"])
    i, s = course.locate(p["x"], p["y"])
    a, b, x, y, _ = course.sections[i]
    direction = complex(x - a, y - b)
    normal = direction / abs(direction)
    # Intersect the script with the transverse line through the measured position.
    correction = target_offset(course, requested, geometry.xy(p), normal, s)
    actual = geometry.dot(geometry.xy(p) - complex(a + x, b + y) / 2, normal)
    row.update(deepest_m=worst["all_tyres_beyond_m"], at_m=worst["deepest_at_m"],
               requested_lateral_m=round(actual + correction, 3) if correction is not None else None,
               driven_lateral_m=round(actual, 3),
               tracking_delta_m=round(-correction, 3) if correction is not None else None, deepest_id=attempt["id"],
               contact_materials=" ".join(sorted({w.get("surface", "unknown") for w in p["wheels"].values()})))
    return row


def reference_report(root, entries, events):
    rows = [reference_row(e, events) for e in entries if e["eligible"]
            and (Path(e["work"]) / "protocol.json").is_file()]
    if not rows:
        return
    with (root / "reference-limits.csv").open("w", newline="", encoding="utf-8") as file:
        writer = csv.DictWriter(file, rows[0], lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)
    text = [
        "# Seam reference eligibility", "",
        "Each row covers the original screening starts only. Track-limit counts are numbers of "
        "completed rolling laps. A lap can have both an exit and unresolved samples. "
        "The fastest recorded clock can include an ineligible lap and is shown for context only.",
        "",
        "| Sample | Starts | Eligible | Exit | Uncertain | Failed | Fastest clock (s) | Deepest exit (m) | At (m) | Exit groups (laps) |",
        "| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | --- |",
    ]
    for row in rows:
        cells = [str(row[k]) for k in ("sample", "starts", "eligible", "with_exit", "uncertain", "failures")]
        cells += ["—" if row[k] is None else f"{row[k]:.3f}" for k in ("fastest_clock_s", "deepest_m", "at_m")]
        text.append("| " + " | ".join(cells + [row["exit_groups"] or "—"]) + " |")
    text += ["", "Depth measures the inward edge of the tyre nearest the track when all four "
             "loaded tyres are beyond the stripe. The location is distance along the common circuit "
             "reference. Each exit is assigned to the group containing its deepest sample. The "
             "[CSV](reference-limits.csv) gives the measured and requested lateral positions at the "
             "worst rolling exit. Positive offsets point left. The delta is driven minus requested. "
             "A missing delta means there was no nearby forward intersection with the script.",
             "", "## Repeatability of confirmed exits", "",
             "For each rolling lap with a confirmed exit, take the deepest four-tyre departure and "
             "sum the distances between consecutive samples inside each exit. The distance excludes "
             "uncertain intervals and the gaps between separate events. The table gives equal weight "
             "to each affected lap. Even a lap with several excursions contributes one observation.",
             "",
             "| Sample | Affected laps | Least peak depth (m) | Median peak depth (m) | Median distance outside (m) |",
             "| --- | ---: | ---: | ---: | ---: |"]
    for row in rows:
        if row["with_exit"]:
            text.append(f"| {row['sample']} | {row['with_exit']} | {row['least_peak_m']:.4f} | "
                        f"{row['median_peak_m']:.4f} | {row['median_sample_span_m']:.3f} |")
    text += ["", "A reference needs three eligible rolling starts before any candidate can be tested. "
             "See [the reference maps](reference-map.html) for the four wheel positions and "
             "[all measured exit extents](excursions.csv) for clocks and wheel evidence."]
    (root / "reference-limits.md").write_text("\n".join(text) + "\n", encoding="utf-8", newline="\n")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", type=Path, default=Path("experiments/samples.json"))
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--response", action="store_true", help="use the separate response journals")
    group.add_argument("--primary", type=Path, help="another primary work directory")
    args = parser.parse_args()
    events = []
    root = args.manifest.parent
    entries = bench.read(args.manifest)["samples"]
    if args.response:
        from . import followup
        root, entries = followup.load_cohort(args.manifest)
    if args.primary:
        root = args.primary
        entry = next(item for item in entries if item["group"] == "primary")
        entries = [dict(entry, work=root.as_posix())]
    for entry in entries:
        directory = Path(entry["work"])
        if entry["eligible"] and (directory / "protocol.json").exists():
            if bench.read(directory / "protocol.json")["source_sha256"] != entry["input_sha256"]:
                parser.error(f"Source mismatch for {entry['id']}")
            events.extend(excursions(entry["id"], directory))
    target = root / "excursions.csv"
    with target.open("w", newline="", encoding="utf-8") as file:
        writer = csv.DictWriter(file, FIELDS, lineterminator="\n")
        writer.writeheader()
        writer.writerows(sorted(events, key=lambda e: (e["id"], e["lap"], e["start_s"])))
    print(f"Verified the wheel extent of {len(events)} recorded exits in {target}")
    if not args.primary and not args.response:
        reference_report(root, entries, events)


if __name__ == "__main__":
    main()
