"""Bracket finish-crossing resolution without retiming or ranking a single lap."""
import argparse
import csv
import statistics
from pathlib import Path

from dashboard.catalog import MAX_GAP
from . import bench, confirmation, evidence, profile

ROUNDING = .0005  # s either side of the stored millisecond lap time


def crossing_width(lap):
    """Use only the last two actual frames. No assumption of constant speed is needed."""
    gate = lap["gate"]
    if "dir" not in gate or len(lap["path"]) < 2:
        raise ValueError("A bracket needs an oriented gate and two measured positions")

    def signed(p):
        return sum((p[k] - gate[k]) * round(gate["dir"][k], 6) for k in ("x", "y"))

    before, after = lap["path"][-2:]
    width = after["t"] - before["t"]
    if not (0 < width <= MAX_GAP and signed(before) < 0 <= signed(after)):
        raise ValueError("Recorded endpoints do not bracket a forward crossing")
    return width


def bracket(standing, rolling, official):
    """An earlier finish shortens the elapsed duration. An earlier start lengthens it."""
    if (standing["gate"] != rolling["gate"] or standing["run_id"] != rolling["run_id"]
            or standing["start"] != "standing" or rolling["start"] != "rolling"
            or any(standing["path"][-1][k] != rolling["path"][0][k] for k in ("x", "y", "z"))
            or abs(official - rolling["path"][-1]["t"]) > ROUNDING + 1e-6):
        raise ValueError("Expected the two consecutive cuts of a single start")
    first, last = crossing_width(standing), crossing_width(rolling)
    return official - last - ROUNDING, official + first + ROUNDING


def interval(base, candidate):
    """Both the median and the percentage formula are monotone in each endpoint."""
    if min(len(base), len(candidate)) < evidence.MIN_RUNS:
        raise ValueError("Use a complete validation series")
    groups = []
    for group in (base, candidate):
        if any(not 0 < lo <= hi for lo, hi in group):
            raise ValueError("Expected ordered positive times")
        groups.append(tuple(statistics.median(v) for v in zip(*group)))
    (b0, b1), (c0, c1) = groups
    return dict(base_low_s=b0, base_high_s=b1, candidate_low_s=c0, candidate_high_s=c1,
                gain_low_pct=100 * (1 - c1 / b0), gain_high_pct=100 * (1 - c0 / b1))


def check(work, stage, line):
    rows = evidence.records(work)
    selected = evidence.validation(rows, line, stage)
    if not selected["confirmed"] or selected["base"] != "seam":
        raise ValueError("Only confirmed seam comparisons have resolution diagnostics")
    data = {"seam": [], line: []}
    for row in rows:
        if row["stage"] == stage and evidence.eligible(row):
            a, b = profile.measured(work, row, 1), profile.measured(work, row, 2)
            data[row["line"]].append(bracket(a, b, row["rolling_lap_s"]))
    return dict(line=line, stage=stage, base_s=selected["base_s"], candidate_s=selected["candidate_s"],
                gain_pct=selected["gain_pct"], **interval(data["seam"], data[line]))


def report(root):
    with (root / "primary-studies.csv").open(newline="", encoding="utf-8") as file:
        series = list(csv.DictReader(file))
    output = []
    for row in series:
        if row["confirmed"] != "True":
            continue
        folder = Path(row["attempts_csv"]).parent
        if folder.as_posix() not in (*confirmation.STUDIES, confirmation.NAME):
            raise ValueError("Unexpected primary folder")
        result = check(root / folder, row["stage"], row["line"])
        if any(result[key] != float(row[key]) for key in ("base_s", "candidate_s", "gain_pct")):
            raise ValueError("Refresh the comparison index before checking resolution")
        output.append(dict(study=row["study"], **result))
    if not output:
        raise ValueError("No complete series")
    with (root / "timing-resolution.csv").open("w", newline="", encoding="utf-8") as file:
        writer = csv.DictWriter(file, fieldnames=output[0].keys(), lineterminator="\n")
        writer.writeheader()
        writer.writerows(output)
    for result in output:
        print(f"{result['study']}  {result['candidate_low_s']:.4f} to {result['candidate_high_s']:.4f} s  "
              f"{result['gain_low_pct']:.4f} to {result['gain_high_pct']:.4f}%")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path("experiments"))
    report(parser.parse_args().root)
