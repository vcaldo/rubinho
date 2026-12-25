"""Estimate where the local racing planner may subdivide a geometric chord."""
import argparse
import csv
import math
from pathlib import Path

from shared import telemetry
from . import archive, bench, campaign, control, evidence, geometry as geo
from . import headroom, power, profile, response, spacing, variants

VERSION = "interlagos-preview-1"
AI_SHA256 = "009fc888b9b1b8b9296d307ff143c8122b1581ffa0950b6e5e05dfc38dad9079"
WINDOW = 82  # m behind a chord start, beyond any binding preview in this campaign
STEP = 2  # m between hypothetical approach positions
MIN_LENGTH = 6.0  # m near the vehicle at low speed
MIN_DISTANCE = 20.0  # m of close preview at low speed
LOOKAHEAD = 1.0  # s in the distance term of the plan split test
TRAVEL = 0.5  # s of traversal time in the near field
SLOPE = 0.5  # m per m of additional lookahead
HEADROOM = 0.95  # fraction of estimated threshold to flag for caution
DEFAULT_ROOT = Path("experiments")


def limit(speed, distance):
    """Distance-dependent threshold in the local 0.41 racing planner's length test."""
    if speed < 0 or distance < 0:
        raise ValueError("Expected a nonnegative speed and forward distance")
    close = max(MIN_LENGTH, TRAVEL * speed)
    free = max(MIN_DISTANCE, LOOKAHEAD * speed)
    return close + SLOPE * max(0.0, distance - free)


def limits(grid, speed):
    """Estimate the tightest upper length across all sampled approach positions."""
    if len(grid) != len(speed) + 1 or grid[-1] <= 0 or min(speed) <= 0:
        raise ValueError("A closed distance grid with positive speeds is required")
    return [min(limit(geo.interpolate(grid, speed, s - d), d) for d in range(0, WINDOW + 1, STEP))
            for s in grid[:-1]]


def exposure(points, grid, speed):
    bounds = limits(grid, speed)
    ratios = [telemetry.distance(a, b) / h
              for a, b, h in zip(points, points[1:] + points[:1], bounds, strict=True)]
    return dict(count=sum(r > 1 for r in ratios), near=sum(r > HEADROOM for r in ratios),
                max_ratio=max(ratios), excess=sum(max(0, r - 1) for r in ratios))


def measured_speed(course, points, actual):
    return [actual.at(course.locate(p["x"], p["y"])[1])["v"] for p in points]


class Curve:
    """Resample the same target under a ceiling on approach-dependent chord length."""
    def __init__(self, points, engine, course, actual):
        self.points = points
        self.xy = list(map(geo.xy, points))
        self.z = [p["z"] for p in points]
        self.grid = geo.distances(self.xy)
        self.tangent = geo.tangents(self.xy)
        plan = headroom.predict(points, engine)
        actual_v = measured_speed(course, points, actual)
        self.bound = [min(a, b) for a, b in zip(limits(self.grid, plan.speed), limits(self.grid, actual_v))]
        self.curvature = plan.curvature

    def sample(self, ratio, sagitta):
        if not (0 < ratio <= 1 and sagitta > 0):
            raise ValueError("Use a positive sagitta and a preview ratio in (0, 1]")
        desired = [max(spacing.MINIMUM, min(spacing.MAXIMUM, ratio * threshold,
                       math.sqrt(8 * sagitta / max(k, spacing.MIN_CURVATURE))))
                   for threshold, k in zip(self.bound, self.curvature, strict=True)]
        knots = spacing.locations(self.grid, desired)
        result = [self.points[0].copy()]
        for s in knots[1:]:
            p = geo.cubic(self.grid, self.xy, self.tangent, s)
            result.append(dict(x=round(p.real, 3), y=round(p.imag, 3),
                               z=round(geo.interpolate(self.grid, self.z, s), 3)))
        return result


def describe(course, engine, points, observed=None):
    forecast = headroom.predict(points, engine)
    grid = geo.distances(list(map(geo.xy, points)))
    result = dict(points=len(points), predicted_s=forecast.time_s, **exposure(points, grid, forecast.speed))
    if observed is not None:
        speeds = measured_speed(course, points, observed)
        result.update({"from_trace_" + k: v for k, v in exposure(points, grid, speeds).items()})
    return result


def inventory(root, additional=()):
    manifest = bench.read(root / "samples.json")
    primary = next(e for e in manifest["samples"] if e["group"] == "primary")
    source = Path(primary["input"])
    work = Path(primary["work"])
    if bench.digest(source.read_bytes()) != primary["input_sha256"]:
        raise ValueError("Primary source changed")
    course = archive.calibration(work)
    refs = [r for r in evidence.records(work) if r["stage"] == "reference"]
    parent = profile.representative(refs, "seam")
    engine = power.Engine.from_lap(profile.measured(work, parent)["path"])
    items = []
    for folder in (work, root / "response" / primary["id"], root / "primary-dev", *additional):
        rows = [r for r in evidence.records(folder) if r["stage"] == "search"] if (folder / "protocol.json").exists() else []
        if rows:
            control.verify(folder, source, rows)
        by_name = {r["line"]: r for r in rows}
        keys = variants.SCREENS if folder == root / "primary-dev" else list(by_name)
        for key in keys:
            path = folder / "lines" / (key + ".json")
            data = bench.read(path)
            if data["source_sha256"] != primary["input_sha256"]:
                raise ValueError(f"Different source for {key}")
            row = by_name.get(key)
            measured = profile.Profile(course, profile.measured(folder, row)["path"]) if (
                row and row["status"] == "finished") else None
            info = describe(course, engine, data["path"], measured)
            duration = row["rolling_lap_s"] if row else None
            items.append(dict(folder=folder.as_posix(), line=key, line_sha256=bench.digest(path.read_bytes()),
                              id=row["id"] if row else None, eligible=evidence.eligible(row) if row else None,
                              actual_s=duration, residual_s=duration - info["predicted_s"] if duration else None,
                              **info))
    return dict(version=VERSION, ai_sha256=AI_SHA256, source_sha256=primary["input_sha256"],
                engine_calibration_id=parent["id"], lines=items)


def write(root, freeze, additional):
    out = root / "primary-preview"
    out.mkdir(exist_ok=True)
    data = inventory(root, additional)
    if freeze:
        path = out / "prior.json"
        stamp = bench.read(path)["created_utc"] if path.exists() else bench.timestamp()
        campaign.freeze(path, dict(created_utc=stamp, **data))
        print(f"Frozen preview diagnostic at {path}")
        return
    with (out / "exposure.csv").open("w", newline="", encoding="utf-8") as file:
        fields = dict.fromkeys(k for row in data["lines"] for k in row)
        writer = csv.DictWriter(file, fields, lineterminator="\n")
        writer.writeheader()
        for row in data["lines"]:
            writer.writerow({k: round(v, 6) if isinstance(v, float) else v for k, v in row.items()})
    print(f"Compared {len(data['lines'])} primary geometries in {out}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=DEFAULT_ROOT)
    parser.add_argument("--freeze", action="store_true", help="keep a dated snapshot before new screens")
    parser.add_argument("--additional", type=Path, action="append", default=[])
    args = parser.parse_args()
    write(args.root, args.freeze, args.additional)
