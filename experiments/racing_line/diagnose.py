"""Compare corner groups from all eligible rolling traces in one alternating series."""
import argparse
import bisect
import csv
import math
import statistics
from pathlib import Path

from shared import telemetry
from shared.catalog import MAX_GAP
from . import archive, bench, control, evidence, geometry, limits, profile, response

GATES = [sector[0] for sector in profile.SECTORS]  # m along the calibrated reference
SIGNALS = ("time_s", "minimum_kmh", "braking_s", "full_throttle_s", "shifting_s", "tracking_rms_m",
           "max_tracking_m", "min_vehicle_clearance_m", "min_support_m", "peak_lateral_g", "peak_yaw_rad_s")


def durations(points, length, duration, gates=GATES):
    """Split only the diagnostic view. The total and comparison keep the original clocks."""
    times = {}
    for (a, t), (b, u) in zip(points, points[1:]):
        if not (0 < u - t <= MAX_GAP):
            continue
        if a - b > length / 2:
            b += length
        if not 0 < b - a < 20:
            continue
        i = bisect.bisect_right(gates, a)
        gate = gates[i] if i < len(gates) else gates[0] + length
        if gate <= b:
            times.setdefault(i % len(gates), t + (u - t) * (gate - a) / (b - a))
    if len(times) != len(gates):
        raise ValueError("Missing sector crossing")
    elapsed = [(times[(i + 1) % len(gates)] - times[i]) % duration for i in range(len(gates))]
    if abs(sum(elapsed) - duration) > 0.0001:
        raise ValueError("Sector times do not reproduce the rolling clock")
    return elapsed


def sectors(course, path, planned):
    """Use every measured frame for support and pedal exposure, including the seam."""
    blocks = [[] for _ in GATES]
    points = []
    for i, p in enumerate(path):
        index, s = course.locate(p["x"], p["y"])
        a, b, x, y, _ = course.sections[index]
        normal = complex(x - a, y - b)
        width = abs(normal)
        row = geometry.Station(complex(a + x, b + y) / 2, normal / width, 0, 0, s, -width / 2, width / 2,
                               "unknown", "unknown", False)
        offset = geometry.dot(geometry.xy(p) - row.center, row.normal)
        error = offset - response.intersection(row, planned)
        support = limits.frame(course, p, index)[2]
        dt = path[i + 1]["t"] - p["t"] if i + 1 < len(path) else 0.0
        blocks[bisect.bisect_right(GATES, s) - 1].append((p, dt, error, width / 2 - abs(offset), support))
        points.append((s, p["t"]))
    result = []
    for t, block in zip(durations(points, course.length, path[-1]["t"]), blocks, strict=True):
        if not block:
            raise ValueError("Empty sector")
        samples, dt, error, clearance, support = zip(*block)

        def duty(field, test):
            if all(field in p for p in samples):
                return sum(step for p, step in zip(samples, dt) if test(p[field]))

        def peak(field):
            return max((abs(p[field]) for p in samples if field in p), default=None)

        result.append(dict(
            time_s=t, minimum_kmh=min(p["v"] for p in samples) * 3.6,
            braking_s=duty("brake", lambda b: b >= profile.BRAKE),
            full_throttle_s=duty("throttle", lambda b: b >= profile.THROTTLE),
            shifting_s=duty("gear", lambda g: g == 0),
            tracking_rms_m=math.sqrt(statistics.mean(v * v for v in error)),
            max_tracking_m=max(map(abs, error)), min_vehicle_clearance_m=min(clearance),
            min_support_m=min((v for v in support if v is not None), default=None),
            peak_lateral_g=peak("gLat"), peak_yaw_rad_s=peak("yawRate")))
    return result


def compare(series):
    """Compute medians separately. A median of sector times need not sum to a lap median."""
    result = []
    for i, (start, end, number, name) in enumerate(profile.SECTORS):
        row = dict(turn=number, name=name, start_m=start, end_m=end)
        for group in ("base", "candidate"):
            samples = [lap["sectors"][i] for lap in series if lap["group"] == group]
            for field in SIGNALS:
                values = [sample[field] for sample in samples]
                row[f"{group}_{field}"] = None if None in values else statistics.median(values)
            row[f"{group}_range_s"] = max(s["time_s"] for s in samples) - min(s["time_s"] for s in samples)
        row["saved_s"] = row["base_time_s"] - row["candidate_time_s"]
        result.append(row)
    return result


def analyze(folder, source, stage):
    rows = evidence.records(folder)
    control.verify(folder, source, rows)
    course = archive.calibration(folder)
    choice = next((r["line"] for r in rows if r["stage"] == stage and r["line"] != "seam"), None)
    if not choice or not (result := evidence.validation(rows, choice, stage))["confirmed"]:
        raise ValueError("Select an alternating validation series with a confirmed comparison")
    if result["base"] != "seam":
        raise ValueError("Sector diagnosis expects the seam reference")
    series, targets = [], {}
    for row in rows:
        if row["stage"] != stage or not evidence.eligible(row):
            continue
        if row["line"] not in targets:
            targets[row["line"]] = profile.Profile(course, response.target(folder, source, row))
        path = profile.measured(folder, row)["path"]
        series.append(dict(id=row["id"], group="base" if row["line"] == "seam" else "candidate",
                           line=row["line"], time_s=row["rolling_lap_s"], frames=len(path),
                           sectors=sectors(course, path, targets[row["line"]])))
    return dict(validation=result, rolling_laps=series, sector_medians=compare(series))


def summary(data):
    """Keep local medians and the observed between-start variation visible side by side."""
    valid = data["validation"]
    a, b = valid["base_clean_s"], valid["candidate_clean_s"]
    least, most = min(a) - max(b), max(a) - min(b)
    gain = valid['base_s'] - valid['candidate_s']
    change = f"The candidate {'saved' if gain >= 0 else 'lost'} **{abs(gain):.3f} s**"
    lines = [
        f"# Gheo Interlagos · {valid['line']} against seam",
        "",
        f"The median of {len(a)} eligible reference laps was **{valid['base_s']:.3f} s**. "
        f"The median of {len(b)} eligible candidate laps was **{valid['candidate_s']:.3f} s**. "
        f"{change} ({abs(valid['gain_pct']):.3f}%).",
        "",
        f"Pairing each observed baseline time with each candidate time gives savings from "
        f"{least:+.3f} to {most:+.3f} s. This describes the observed range only. "
        f"The {evidence.TARGET_LABEL} cutoff for this comparison was {valid['threshold_s']:.6f} s.",
        "",
        "Each row uses the same fixed distance boundaries on all eligible rolling laps. "
        "Positive savings mean the candidate was faster. Minimum speeds are in km/h. "
        "Braking counts seconds at or above 10% applied brake. The last column gives the "
        "median of the smallest supporting tyre overlap per lap in that group.",
        "",
        "| Turn | Group | Seam (s) | Candidate (s) | Saved (s) | Minimum speed B → C | Braking B → C (s) | Support C (m) |",
        "| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]

    def show(value, digits):
        return "—" if value is None else f"{value:.{digits}f}"

    for row in data["sector_medians"]:
        values = [str(row["turn"]), row["name"], show(row["base_time_s"], 3),
                  show(row["candidate_time_s"], 3), f"{row['saved_s']:+.3f}"]
        for field, decimals in (("minimum_kmh", 1), ("braking_s", 2)):
            values.append(" → ".join(show(row[group + "_" + field], decimals) for group in ("base", "candidate")))
        values.append(show(row["candidate_min_support_m"], 2))
        lines.append("| " + " | ".join(values) + " |")
    lines += ["", "Sector medians can come from different laps, so they need not add to the "
              "median lap time. The comparison uses the unmodified rolling clocks. "
              "The CSV includes throttle, neutral time, steering response and tracking error for both lines."]
    return "\n".join(lines) + "\n"


def write(folder, data):
    prefix = folder / ("sectors-" + data["validation"]["stage"].removeprefix("validation-"))
    telemetry.write_json(prefix.with_suffix(".json"), data)
    prefix.with_suffix(".md").write_text(summary(data), encoding="utf-8", newline="\n")
    with prefix.with_suffix(".csv").open("w", newline="", encoding="utf-8") as file:
        rows = data["sector_medians"]
        keys = ["turn", "name", "start_m", "end_m", "base_time_s", "candidate_time_s", "saved_s"]
        fields = keys + [k for k in rows[0] if k not in keys]
        writer = csv.DictWriter(file, fields, lineterminator="\n")
        writer.writeheader()
        for row in rows:
            writer.writerow({k: round(v, 4) if isinstance(v, float) else v for k, v in row.items()})


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--work", type=Path, required=True)
    parser.add_argument("--lap", type=Path, required=True)
    parser.add_argument("--series", default="final")
    args = parser.parse_args()
    data = analyze(args.work, args.lap, "validation-" + args.series)
    write(args.work, data)
    for row in data["sector_medians"]:
        print(f"{row['name']:32} {row['saved_s']:+.3f} s saved")


if __name__ == "__main__":
    main()
