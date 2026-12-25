"""Estimate steady in-gear acceleration from one measured rolling lap for use offline."""
import argparse
import csv
import statistics
from collections import defaultdict
from dataclasses import dataclass, replace
from pathlib import Path

from shared import telemetry
from . import archive, evidence, headroom, profile, response

WINDOW = 0.22  # s before calculating mean acceleration
BIN = 2  # m/s per in-gear bin
MIN_SAMPLES = 9  # overlapping windows per populated bin
MAX_SPEED = 50  # m/s, discard observations against the limiter
UP = (0, 15.4, 21.35, 29.45, 39.58)  # m/s, approximate manual upshift speeds
DOWN = (0, 0, 9.5, 14.48, 20.07, 23.89)  # m/s, approximate manual downshift speeds
THROTTLE = 0.96  # minimum fraction of applied throttle
BRAKE = 0.05  # maximum fraction of applied brake
CLUTCH = 0.03  # maximum disengagement
LAT_LIMIT = 0.75  # g, avoid the most heavily loaded turns


def observations(path):
    bins = defaultdict(list)
    j = 1
    for i, p in enumerate(path):
        while j < len(path) and path[j]["t"] < p["t"] + WINDOW:
            j += 1
        if j >= len(path):
            break
        gear = int(p.get("gear", 0))
        if not 1 <= gear <= 5 or p.get("brake", 1) > BRAKE:
            continue
        if any(q.get("gear") != gear or q.get("throttle", 0) < THROTTLE
               or q.get("clutch", 1) > CLUTCH or abs(q.get("gLat", 0)) > LAT_LIMIT
               for q in path[i:j + 1]):
            continue
        q = path[j]
        speed = (p["v"] + q["v"]) / 2
        if not 0 < speed < MAX_SPEED:
            continue
        accel = (q["v"] - p["v"] + response.GRAVITY * (q["z"] - p["z"]) / speed) / (q["t"] - p["t"])
        bins[gear, int(speed // BIN) * BIN].append(accel)
    return bins


@dataclass(frozen=True)
class Engine:
    axes: dict
    shift: float = 0.20  # s of equivalent interrupted acceleration
    loss: float = 0.45  # fraction of power lost when all lateral grip is in use
    lag: float = 0.12  # s, profile alignment only

    @classmethod
    def from_lap(cls, path):
        axes = {}
        for (gear, low), values in sorted(observations(path).items()):
            if len(values) >= MIN_SAMPLES:
                axes.setdefault(gear, []).append((low + BIN / 2, statistics.median(values)))
        return cls(axes)

    def lookup(self, gear, speed, fallback):
        pairs = self.axes.get(gear)
        if not pairs:
            return fallback
        if speed <= pairs[0][0]:
            return pairs[0][1]
        for (a, y), (b, z) in zip(pairs, pairs[1:]):
            if a <= speed <= b:
                return y + (z - y) * (speed - a) / (b - a)
        return pairs[-1][1]

    def start(self):
        # The forward pass begins at the tightest bend and applies hysteresis immediately.
        gear, interrupted = 3, 0.0

        def accelerate(speed, distance, remaining, fallback):
            nonlocal gear, interrupted
            if gear < 5 and speed > UP[gear]:
                gear += 1
                interrupted = self.shift
            elif gear > 2 and speed < DOWN[gear]:
                gear -= 1
                interrupted = self.shift * 0.7
            cut = min(1.0, interrupted * speed / distance)
            interrupted = max(0.0, interrupted - distance / speed)
            available = self.lookup(gear, speed, fallback)
            return available * (1 - cut) * (1 - self.loss * (1 - remaining))

        return accelerate


def check_headroom(work, source, course, row):
    target = response.target(work, source, row)
    forecast = response.predict(target)
    k = profile.Profile(course, [dict(p, k=value) for p, value in zip(target, forecast.curvature, strict=True)])
    samples = profile.measured(work, row)["path"]
    ratios = list(headroom.ratios(samples, lambda p: k.at(course.locate(p["x"], p["y"])[1])["k"]))
    return dict(id=row["id"], line=row["line"], windows=len(ratios),
                quartiles=statistics.quantiles(ratios, n=4) if len(ratios) > 1 else None)


def report(work, source):
    rows = evidence.records(work)
    if evidence.reference(rows)["line"] != "seam":
        raise ValueError("Estimate in-gear acceleration from an eligible seam calibration")
    calibration = profile.representative([r for r in rows if r["stage"] == "reference"], "seam")
    engine = Engine.from_lap(profile.measured(work, calibration)["path"])
    course = archive.calibration(work)
    results = []
    options = response.Dynamics()
    models = (("analytic", None, options), ("in-gear", engine, options),
              ("headroom", replace(engine, loss=headroom.RESIDUAL_LOSS),
               replace(options, headroom=headroom.HEADROOM)))
    for mode, motor, dynamics in models:
        scores = response.calibration(work, course, source, rows, dynamics, engine=motor)
        for score in scores:
            results.append(dict(model=mode, calibration_id=calibration["id"] if motor else None, **score))
    with (work / "predictions.csv").open("w", newline="", encoding="utf-8") as file:
        writer = csv.DictWriter(file, results[0].keys(), lineterminator="\n")
        writer.writeheader()
        writer.writerows(results)
    diagnostics = [check_headroom(work, source, course, r) for r in rows if r["status"] == "finished"]
    telemetry.write_json(work / "headroom.json", dict(chosen=headroom.HEADROOM, measured=diagnostics))
    return results


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--work", type=Path, required=True)
    parser.add_argument("--lap", type=Path, required=True)
    args = parser.parse_args()
    for record in report(args.work, args.lap):
        print(f"{record['model']:9} {record['line']:18} {record['predicted_s']:.3f} s, "
              f"error {record['error_s']:+.3f} s, speed MAE {record['speed_mae_mps']:.3f} m/s")
