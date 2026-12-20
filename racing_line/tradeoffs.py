"""Describe the primary screens without using validation to select new candidates."""
import argparse
import csv
import math
from pathlib import Path

from . import archive, bench, campaign, confirmation, control, diagnose, evidence, profile, response, tyres

GRIDS = (100, 20)  # m nominal section lengths for the retrospective timing check


def partitions(length):
    grids = {"turns": diagnose.GATES}
    for size in GRIDS:
        count = round(length / size)
        grids[f"{size}m"] = [i * length / count for i in range(count)]
    return grids


def minima(rows, gates, duration_key):
    """Allow discontinuous switches for free. This cannot produce a drivable prediction."""
    if not rows or any(len(row[duration_key]) != len(gates) for row in rows):
        raise ValueError("A common complete partition is required")
    best = min(rows, key=lambda row: (row["rolling_s"], row["id"]))
    selected = [min(rows, key=lambda row: (row[duration_key][i], row["id"])) for i in range(len(gates))]
    switches = sum(a["id"] != b["id"] for a, b in zip(selected, selected[1:] + selected[:1]))
    segments = []
    for i, row in enumerate(selected):
        t = row[duration_key][i]
        segments.append(dict(grid=duration_key, start_m=gates[i], end_m=gates[(i + 1) % len(gates)],
                             fastest_id=row["id"], fastest_line=row["line"], time_s=t,
                             best_complete_id=best["id"], best_complete_s=best[duration_key][i],
                             saved_s=best[duration_key][i] - t))
    return dict(count=len(segments), switches=switches, segments=segments,
                sum_s=math.fsum(item["time_s"] for item in segments),
                saved_s=math.fsum(item["saved_s"] for item in segments))


def read_screen(work, study, course, source, row, grids):
    lap = profile.measured(work, row)
    path = lap["path"]
    target = response.target(work, source, row)
    planned = profile.Profile(course, target)
    sectors = diagnose.sectors(course, path, planned)
    _, contact = tyres.inspect(course, path)
    stations = [(course.locate(p["x"], p["y"])[1], p["t"]) for p in path]
    times = {key: diagnose.durations(stations, course.length, path[-1]["t"], gates)
             for key, gates in grids.items()}
    if abs(math.fsum(times["turns"]) - row["rolling_lap_s"]) > .0011:
        raise ValueError("The diagnostic sections disagree with the rolling lap clock")
    audit = evidence.rolling(row)
    return dict(study=study, id=row["id"], line=row["line"], nodes=len(target), rolling_s=row["rolling_lap_s"],
                support_m=audit["min_support_m"], support_at_m=audit["min_support_at_m"],
                minimum_whole=contact["minimum_whole"], soft_frames=contact["soft_frames"],
                soft_s=contact["soft_s"], kerb_s=contact["kerb_s"], painted_runoff_s=contact["painted_runoff_s"],
                brake_s=round(sum(s["braking_s"] for s in sectors), 4),
                full_throttle_s=round(sum(s["full_throttle_s"] for s in sectors), 4),
                neutral_s=round(sum(s["shifting_s"] for s in sectors), 4),
                max_tracking_m=round(max(s["max_tracking_m"] for s in sectors), 4),
                peak_yaw_rad_s=round(max(s["peak_yaw_rad_s"] for s in sectors), 4),
                top_speed_kmh=row["top_speed_kmh"], damage=row["damage"], **times)


def collect(manifest, studies=confirmation.STUDIES):
    primary = confirmation.primary(manifest)
    source = Path(primary["input"])
    root = manifest.parent
    common = bench.read(root / "game-conditions.json")
    initial = bench.read(Path(primary["parent_work"]) / "protocol.json")
    if not campaign.matches_conditions(initial, common):
        raise ValueError("Check the initial primary game conditions")
    course = archive.calibration(root / studies[0])
    grids = partitions(course.length)
    output = []
    seen = set()
    for study in studies:
        work = root / study
        if campaign.fixed_protocol(bench.read(work / "protocol.json")) != campaign.fixed_protocol(initial):
            raise ValueError("Screens require the same simulation conditions")
        rows = [r for r in evidence.records(work) if r["stage"] in ("reference", "search")]
        control.verify(work, source, rows)
        for row in rows:
            if row["stage"] == "search" and evidence.eligible(row):
                if row["id"] in seen:
                    raise ValueError("Duplicate screen")
                seen.add(row["id"])
                output.append(read_screen(work, study, course, source, row, grids))
    if not output:
        raise ValueError("No eligible primary screens")
    return output, grids


def table(rows, checks):
    ordered = sorted(rows, key=lambda r: (r["rolling_s"], r["id"]))
    lines = ["# Gheo Interlagos · Candidate screening", "",
             f"The {len(rows)} eligible primary screens below use one rolling lap apiece. "
             "All times are in simulation seconds. No validation or public replay enters this diagnosis. "
             "Use the [independent comparison](validated.md) to judge the selected line.", "",
             "Support is the smallest overlap under the common rule. Whole is the smallest simultaneous "
             "count of fully supported hard-surface tyres. Soft counts seconds with at least one loaded wheel "
             "on grass, gravel, sand or dirt. Both diagnostics are stricter descriptions of the measured paths. "
             "They never change eligibility. Brake and power count readings at or above 10% brake and 90% "
             "throttle, respectively, weighted by the time to the next frame.", "",
             "[All measurements](primary-screens.csv) · [Attempts, exits and failures](unique-starts.csv) · "
             "[Reading the tyre evidence](../racing_line/DRIVING.md)", "",
             "| Study | Line | Time (s) | Support (m) | Whole | Soft (s) | Brake (s) | Power (s) |",
             "| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |"]
    for row in ordered:
        lines.append(f"| {row['study']} | {row['line']} | {row['rolling_s']:.3f} | {row['support_m']:.4f} | "
                     f"{row['minimum_whole']} | {row['soft_s']:.3f} | {row['brake_s']:.2f} | "
                     f"{row['full_throttle_s']:.2f} |")
    lines += ["", "## What if every fastest section could be kept?", "",
              f"The best complete screen was {ordered[0]['line']} at {ordered[0]['rolling_s']:.3f} s. "
              "At each common interval, take the shortest clock from any screen, then add all of those "
              "clocks. Changes count switches between starts including the join. The last interval wraps "
              "through zero. All original frame times are retained until display.", "",
              "| Partition | Sections | Changes | Sum (s) | Extra saving (s) |",
              "| --- | ---: | ---: | ---: | ---: |"]
    for key, data in checks.items():
        lines.append(f"| {key} | {data['count']} | {data['switches']} | {data['sum_s']:.3f} | "
                     f"{data['saved_s']:.3f} |")
    lines += ["", "The [interval table](section-minima.csv) compares each choice with the same part of "
              "the fastest complete screen. The calculation allows discontinuous changes of position, "
              "speed, gear and steering. It favors the luckiest timing fluctuations, especially on the "
              "shortest intervals. It describes the measured library only. No such composite was driven, "
              "and an entirely new line can improve on the sum. See the [separate motion assumptions]"
              "(../racing_line/ENVELOPE.md) for conditional time bounds."]
    return "\n".join(lines) + "\n"


def write_csv(path, rows):
    with path.open("w", newline="", encoding="utf-8") as file:
        writer = csv.DictWriter(file, fieldnames=rows[0].keys(), lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def report(manifest, extensions=(), paused=None):
    from . import explore

    if len(set(extensions)) != len(extensions) or paused in extensions:
        raise ValueError("Duplicate extension")
    extra = [explore.verify_extension(manifest, tag).relative_to(manifest.parent).as_posix()
             for tag in extensions]
    if paused:
        extra.append(explore.verify_paused(manifest,paused).name)
    rows, grids = collect(manifest, (*confirmation.STUDIES, *extra))
    checks = {key: minima(rows, gates, key) for key, gates in grids.items()}
    out = manifest.parent
    write_csv(out / "primary-screens.csv", [{k: v for k, v in row.items() if k not in grids} for row in rows])
    write_csv(out / "section-minima.csv", [item for check in checks.values() for item in check["segments"]])
    (out / "primary-screens.md").write_text(table(rows, checks), encoding="utf-8", newline="\n")
    print(f"Checked {len(rows)} primary screens")
    for key, check in checks.items():
        print(f"{key}  {check['sum_s']:.3f} s with {check['switches']} changes")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", type=Path, default=Path("experiments/samples.json"))
    parser.add_argument("--extension", action="append", default=[],
                        help="include the eligible screens of a sealed primary study by tag")
    parser.add_argument("--paused",help="add completed screens of a paused study by tag")
    args = parser.parse_args()
    report(args.manifest, args.extension, args.paused)
