"""Fixed geometry search and one optional tracking-error refinement per recording."""
from dataclasses import asdict, replace
import math
import statistics

from dashboard.catalog import SECTION
from . import bench, evidence, generate, geometry, pace, profile, solver

VERSION = "interlagos-geometry-v1"
RECIPES = {
    "smooth": (solver.Recipe(), None),
    "smooth-coarse": (solver.Recipe(spacing=6.7), None),
    "pace": (solver.Recipe(reserve=1.15), pace.Pace(bending=4)),
    "pace-safe": (solver.Recipe(reserve=1.95, spacing=5), pace.Pace(bending=9)),
}
EXTERNAL = ("smooth", "smooth-coarse", "pace")
PRIMARY = (*EXTERNAL, "pace-safe")
REFINEMENT = "tracked"
ERROR_SCALE = 0.65  # fraction of observed signed tracking error to subtract
MAX_CORRECTION = 1.1  # m of requested lateral correction before smoothing
TRACK_FILTER = 18  # m standard deviation for the periodic error filter
TRACK_WEIGHT = 0.00005  # 1/m^4 pull toward the corrected profile


def specification(recipes):
    return dict(version=VERSION, recipes=[dict(name=key, recipe=asdict(RECIPES[key][0]),
                                               model=asdict(RECIPES[key][1]) if RECIPES[key][1] else None)
                                         for key in recipes],
                tracking=dict(scale=ERROR_SCALE, max_m=MAX_CORRECTION, gaussian_m=TRACK_FILTER,
                              weight=TRACK_WEIGHT),
                search_starts_max=len(recipes) + 1,
                selection="Rank by eligible screening time, then attempt ID. "
                          "For tracking, fall back to fastest finished screened lap if none is eligible.",
                validation="Alternate seam and selected candidate. Up to 12 starts per series. "
                           "Primary may try the next ranked candidate if a series is inconclusive.",
                physics=dict(gravity=pace.G, speed_ceiling=pace.MAX_SPEED,
                             specific_power=pace.SPECIFIC_POWER, resistance=pace.RESISTANCE,
                             barrier_schedule=list(pace.SCHEDULE), steps=pace.MAX_STEPS))


def rank(rows, clean=True):
    return sorted((r for r in rows if r["stage"] == "search"
                   and (evidence.eligible(r) if clean else r["status"] == "finished")),
                  key=lambda r: (r["rolling_lap_s"], r["id"]))


def refine(work, source, course, parent, original):
    """Correct persistent lateral tracking bias from this source's measured rolling path."""
    measured = profile.Profile(course, profile.measured(work, parent)["path"])
    target = bench.read(work / "lines" / f"{parent['line']}.json")
    requested = profile.Profile(course, target["path"])
    stations = geometry.corridor(original, course)
    errors, offsets = [], []
    for row in stations:
        planned = geometry.xy(requested.at(row.s))
        actual = geometry.xy(measured.at(row.s))
        errors.append(geometry.dot(actual - planned, row.normal))
        offsets.append(geometry.dot(planned - row.center, row.normal))
    error = geometry.blur(errors, TRACK_FILTER / geometry.GRID_STEP)
    offsets = geometry.blur(offsets, (geometry.GRID_STEP / 2) / geometry.GRID_STEP)
    goals = [u - max(-MAX_CORRECTION, min(MAX_CORRECTION, ERROR_SCALE * e))
             for u, e in zip(offsets, error)]
    desired = [replace(row, human=u) for row, u in zip(stations, goals)]
    recipe = replace(solver.Recipe(**target["recipe"]), memory=TRACK_WEIGHT)
    first = original["path"][0]
    points = generate.resample(solver.smooth(desired, first, recipe), desired, first, recipe.spacing)
    result = generate.line_data(source, original, points, course, recipe)
    result["tracking"] = dict(parent=parent["line"], attempt=parent["id"],
                              max_filtered_error_m=round(max(map(abs, error)), 3))
    return result


def diagnose(work, source, course, rows, attempt):
    """Keep local speed, pedal, wheel and tracking diagnostics beside the decision."""
    measured = profile.Profile(course, profile.measured(work, attempt)["path"])
    baseline = profile.representative([r for r in rows if r["stage"] == "reference"], "seam")
    base = profile.Profile(course, profile.measured(work, baseline)["path"])
    line = bench.read(work / "lines" / f"{attempt['line']}.json")
    target = profile.Profile(course, line["path"])
    a, b = evidence.rolling(baseline)["splits_s"], evidence.rolling(attempt)["splits_s"]
    events = evidence.rolling(attempt)["events"]
    result = []
    for i, (base_s, trial_s) in enumerate(zip(a, b)):
        start, end = i * SECTION, min((i + 1) * SECTION, course.length)
        stations = range(start, math.ceil(end), 2)
        positions = [measured.at(s) for s in stations]
        errors = [p["lateral"] - target.at(s)["lateral"] for s, p in zip(stations, positions)]
        widths = [min(p["left"], p["right"]) for p in positions]
        base_samples = [base.at(s) for s in stations]
        speeds = [p["v"] * 3.6 for p in positions]

        def duty(frames, field, threshold):
            values = [p[field] for p in frames if field in p]
            return round(sum(v >= threshold for v in values) / len(values), 3) if values else None

        result.append(dict(
            start_m=start, base_s=base_s, candidate_s=trial_s,
            loss_s=round(trial_s - base_s, 4) if None not in (base_s, trial_s) else None,
            min_speed_kmh=round(min(speeds), 1),
            base_min_speed_kmh=round(min(p["v"] * 3.6 for p in base_samples), 1),
            brake_distance_fraction=duty(positions, "brake", profile.BRAKE),
            base_brake_distance_fraction=duty(base_samples, "brake", profile.BRAKE),
            throttle_distance_fraction=duty(positions, "throttle", profile.THROTTLE),
            base_throttle_distance_fraction=duty(base_samples, "throttle", profile.THROTTLE),
            median_tracking_error_m=round(statistics.median(errors), 3),
            peak_tracking_error_m=round(max(map(abs, errors)), 3),
            lowest_center_clearance_m=round(min(widths), 3),
            events=[e for e in events if e["at_m"] is not None and start <= e["at_m"] < end]))
    return dict(attempt=attempt["id"], seam_attempt=baseline["id"],
                source_sha256=bench.digest(source.read_bytes()), segments=result)

