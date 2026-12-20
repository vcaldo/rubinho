"""Diagnose local clocks, gear choice and support on primary screens only."""
import argparse
import bisect
import csv
import io
import statistics
from pathlib import Path

from . import archive, bench, confirmation, control, diagnose, evidence, explore, limits, profile

# Each tuple gives the timing window start, apex window start, apex window end and timing window end, in m.
ZONES = {
    "T1": (180, 210, 345, 404),
    "T2-3": (404, 435, 580, 1130),
    "T4-5": (1130, 1290, 1420, 1810),
    "T6-7": (1810, 1930, 2080, 2180),
    "T8": (2190, 2230, 2310, 2360),
    "T9": (2330, 2350, 2430, 2600),
    "T10": (2540, 2660, 2750, 2890),
    "T11": (2840, 2870, 2960, 3100),
    "T12-14": (3100, 3170, 3280, 3720),
}
# The diagnostic windows can overlap and do not sum to a lap. The ramp through the hairpin is shared.
GATES = sorted({s for window in ZONES.values() for s in window})


def selected(manifest, tag, wave):
    entry, work = explore.setup(manifest, tag)
    source = Path(entry["input"])
    if wave < 1:
        raise ValueError("Select an existing completed wave")
    names = [s["line"] for i in range(1, wave+1) for s in
             bench.read(work / "waves" / f"{i:03d}.json")["scripts"]]
    for folder in [manifest.parent / d for d in confirmation.STUDIES] + [work]:
        rows = [r for r in evidence.records(folder) if r["stage"] == "search"]
        if folder == work:
            rows = rows[:len(names)]
            if [r["line"] for r in rows] != names:
                raise ValueError("Complete the selected waves first")
        control.verify(folder, source, rows)
        for row in rows:
            yield folder, row


def windows(course, path):
    clock, support = [], []
    for p in path:
        pos = course.locate(p["x"], p["y"])
        if pos is None:
            raise ValueError("Missing sector projection")
        i, s = pos
        frame = limits.frame(course, p, i)
        clock.append((s, p["t"]))
        support.append((s, frame[2], "soft" in frame[0]))
    parts = diagnose.durations(clock, course.length, path[-1]["t"], GATES)
    by_s = profile.Profile(course, path)

    def dt(a, b):
        return sum(parts[bisect.bisect_left(GATES, a):bisect.bisect_left(GATES, b)])

    for label, (a, c, d, b) in ZONES.items():
        window = by_s.section(c, d)
        gears = [int(p["gear"]) for p in window if p.get("gear", 0) > 0]
        if not gears or not window:
            raise ValueError("Missing drive gear information")
        valid = [margin for s, margin, _ in support if a <= s < b and margin is not None]
        yield dict(zone=label, start_m=a, turn_in_m=c, through_m=d, end_m=b,
                   elapsed_s=dt(a, b), to_exit_s=dt(a, d), after_exit_s=dt(d, b),
                   lowest_gear=min(gears), minimum_kmh=min(p["v"] for p in window)*3.6,
                   through_kmh=by_s.at(d)["v"]*3.6, end_kmh=by_s.at(b)["v"]*3.6,
                   min_support_m=min(valid, default=None), soft_frames=sum(soft for s, _, soft in support if a <= s < b))


def analyze(manifest, tag, wave):
    _, work = explore.setup(manifest, tag)
    track = archive.calibration(work)
    rows = []
    for folder, row in selected(manifest, tag, wave):
        if row["status"] != "finished":
            continue
        path = profile.measured(folder, row)["path"]
        for zone in windows(track, path):
            rows.append(dict(work=folder.as_posix(), id=row["id"], line=row["line"], eligible=evidence.eligible(row),
                             lap_s=row["rolling_lap_s"], **zone))
    result = io.StringIO(newline="")
    writer = csv.DictWriter(result, fieldnames=rows[0].keys(), lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows)
    file = work / f"sector-screen-{wave:03d}.csv"
    payload = result.getvalue().encode("utf-8")
    if file.exists() and file.read_bytes() != payload:
        raise ValueError("Refusing to overwrite a different sector audit")
    file.write_bytes(payload)
    print(file, len(rows), "observations, overlapping windows")
    for zone in ZONES:
        subset = [r for r in rows if r["zone"] == zone and r["eligible"]]
        for gear in sorted({r["lowest_gear"] for r in subset}):
            group = [r for r in subset if r["lowest_gear"] == gear]
            best = min(group, key=lambda x: x["elapsed_s"])
            mid = statistics.median(r["elapsed_s"] for r in group)
            print(f"{zone} gear {gear} n={len(group)} median {mid:.3f} best {best['elapsed_s']:.3f} {best['line']}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", type=Path, default=explore.DEFAULT)
    parser.add_argument("--tag", default=explore.SERIES)
    parser.add_argument("wave", type=int)
    args = parser.parse_args()
    analyze(args.manifest, args.tag, args.wave)
