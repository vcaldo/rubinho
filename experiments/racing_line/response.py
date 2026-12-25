"""Estimate the AI response to a closed target and compare it with measured trajectories.

A separate offline model can rank smooth candidate lines. Its arrays of speeds
never enter a BeamNG script, and its predictions cannot qualify an attempt.
"""
import math
import statistics
from dataclasses import dataclass, replace

from bench import ai as ai_lap
from . import bench, control, evidence, geometry as geo, limits, profile, solver

VERSION = "response-1"
GRAVITY = 9.81  # m/s², standard gravitational acceleration for the model
MAX_SPEED = 50.0  # m/s on the first primary reference in fifth
PLAN_CEILING = 70.0  # m/s above the limiter, leaving acceleration headroom on straights
POWER = 84.0  # W/kg, effective specific wheel power including shift losses
DRAG = 0.0004  # 1/m, speed-squared acceleration loss
ROLLING = 0.1  # m/s², constant resistance
PROJECTION_WINDOW = 16.0  # m in either direction for a local path intersection
BIAS_FILTER = 10.0  # m, spread used to estimate persistent lateral tracking bias
MAX_BIAS = 1.5  # m, cap on the expected lateral tracking shift
TYRE_REACH = 1.2  # m of usable outward tyre reach from the car reference
MIN_CONTACT = 0.35  # m, floor on the predicted support reserve


@dataclass(frozen=True)
class Dynamics:
    lateral: float = 0.90  # g available in bends
    braking: float = 0.90  # g available for braking on a straight
    power: float = POWER  # W/kg effective wheel power
    filter_m: float = 2.7  # m standard deviation for curvature smoothing
    preview: bool = True  # consider the chord ending one point farther ahead
    headroom: float = 0.0  # curve-speed penalty per g-normalized acceleration, zero disables


@dataclass
class Prediction:
    time_s: float
    speed: list
    durations: list
    curvature: list


def filtered_curvature(path, distances, settings):
    """Approximate the racing planner's two lookahead lengths and local smoothing."""
    n = len(path)
    k = [geo.curvature(path[i - 1], p, path[(i + 1) % n]) for i, p in enumerate(path)]
    if settings.filter_m > 0:
        k = geo.blur(k, settings.filter_m * n / sum(distances))
    if not settings.preview:
        return list(map(abs, k))
    # With nearly equal chords, the longer stencil has weights 2/3 and 1/3.
    return [min(abs(value), abs(2 * value + k[(i + 1) % n]) / 3) for i, value in enumerate(k)]


def predict(points, settings=Dynamics(), *, engine=None):
    """Approximate the backward braking plan, then impose power, grade and tyre demand."""
    path = list(map(geo.xy, points))
    n = len(path)
    distance = [abs(b - a) for a, b in zip(path, path[1:] + path[:1])]
    if n < 4 or min(distance) < 0.1 or min(settings.lateral, settings.braking, settings.power) <= 0:
        raise ValueError("Check closed path spacing and model parameters")
    curv = filtered_curvature(path, distance, settings)
    scale = [value / (settings.lateral * GRAVITY) for value in curv]
    ceiling = PLAN_CEILING if settings.headroom else MAX_SPEED
    vv = [min(ceiling**2, 1 / max(value, 1e-10)) for value in scale]
    brake = GRAVITY * settings.braking

    def available(index, speed_sq):
        return brake * math.sqrt(max(0.0, 1 - (speed_sq * scale[index]) ** 2))

    # Anchor the cycle at the tightest turn so a timing gate doesn't reset the plan.
    origin = vv.index(min(vv))
    for i in range(origin - 1, origin - n, -1):
        j = i + 1
        if vv[i] <= vv[j]:
            continue
        ds2 = 2 * distance[i]
        end_limit = vv[j] + ds2 * available(j, vv[j])
        start_limit = vv[j] + ds2 * available(i, end_limit)
        if start_limit < end_limit:
            end_limit = min(end_limit, vv[j] + ds2 * available(i, start_limit))
        vv[i] = min(vv[i], end_limit)
    planned = vv[:] if settings.headroom else None
    vv[origin] = min(vv[origin], MAX_SPEED**2)
    drivetrain = engine.start() if engine is not None else None
    for k in range(n):
        i = (origin + k) % n
        j = (i + 1) % n
        v = math.sqrt(vv[i])
        traction = available(i, vv[i])
        accel = settings.power / v - DRAG * vv[i] - ROLLING
        if drivetrain is not None:
            accel = drivetrain(v, distance[i], traction / brake, accel)
        rise = points[j]["z"] - points[i]["z"]
        next_sq = vv[i] + 2 * distance[i] * min(accel, traction) - 2 * GRAVITY * rise
        if next_sq <= 0:
            raise ValueError("The speed approximation stalled on an uphill section")
        if planned is not None:
            target = math.sqrt((planned[i] + planned[j]) / 2)
            mid = (v + math.sqrt(min(next_sq, planned[j]))) / 2
            available_drive = settings.lateral * GRAVITY * max(0.0, 1 - mid / target) / settings.headroom
            next_sq = min(next_sq, vv[i] + 2 * distance[i] * available_drive)
        vv[j] = min(vv[j], next_sq, MAX_SPEED**2)
    speed = list(map(math.sqrt, vv))
    dt = [2 * d / (speed[i] + speed[(i + 1) % n]) for i, d in enumerate(distance)]
    if engine is not None:
        speed = [v + min(1.0, engine.lag / dt[i - 1]) * (speed[i - 1] - v)
                 for i, v in enumerate(speed)]
    return Prediction(sum(dt), speed, dt, curv)


def target(work, source, row):
    """Use the archived submission coordinates, including the driver's millimetre rounding."""
    if row["line"] == "seam":
        raw = ai_lap.load_lap(source)[1]
        points = ai_lap.smooth_seam(ai_lap.script_from_lap(raw))
    else:
        data = bench.read(work / "lines" / (row["line"] + ".json"))
        if data["source_sha256"] != bench.digest(source.read_bytes()):
            raise ValueError("Parent and recording disagree")
        points = data["path"]
    control.check_script(points, row)
    return [dict(zip("xyz", triplet)) for triplet in ai_lap.target_line(points)]


def calibration(work, course, source, rows, settings=Dynamics(), *, engine=None):
    """Report out-of-optimizer speed errors for every completed input of a single source."""
    control.verify(work, source, rows)
    results, predictions = [], {}
    for row in rows:
        if row["status"] != "finished":
            continue
        if row["line"] not in predictions:
            points = target(work, source, row)
            estimate = predict(points, settings, engine=engine)
            stations = [course.locate(p["x"], p["y"])[1] for p in points]
            predictions[row["line"]] = estimate, stations
        prediction, stations = predictions[row["line"]]
        actual = profile.Profile(course, profile.measured(work, row)["path"])
        residuals = [v - actual.at(s)["v"] for s, v in zip(stations, prediction.speed, strict=True)]
        results.append(dict(id=row["id"], line=row["line"], stage=row["stage"],
                            eligible=evidence.eligible(row), actual_s=row["rolling_lap_s"],
                            predicted_s=round(prediction.time_s, 4),
                            error_s=round(prediction.time_s - row["rolling_lap_s"], 4),
                            speed_mae_mps=round(statistics.mean(map(abs, residuals)), 4),
                            speed_bias_mps=round(statistics.mean(residuals), 4)))
    return results


def intersection(row, path):
    """Find a path at one solver station even when the script is coarser than the solver."""
    center, normal = row.center, row.normal
    samples = path.section(row.s - PROJECTION_WINDOW, row.s + PROJECTION_WINDOW)
    if row.s < PROJECTION_WINDOW:
        samples = path.section(path.length + row.s - PROJECTION_WINDOW, path.length) + samples
    if row.s + PROJECTION_WINDOW >= path.length:
        samples += path.section(0, row.s + PROJECTION_WINDOW - path.length)
    crossing = []
    for p, q in zip(samples, samples[1:]):
        a, b = geo.xy(p) - center, geo.xy(q) - center
        x, y = geo.cross(a, normal), geo.cross(b, normal)
        if x <= 0 < y:
            crossing.append(geo.dot(a + x / (x - y) * (b - a), normal))
    if crossing:
        return min(crossing, key=abs)
    return geo.dot(geo.xy(path.at(row.s)) - center, normal)


def contact_reach(point, normal):
    """Estimate usable footprint on either side using only loaded, hard-surface wheels."""
    left, right = [], []
    for name in limits.WHEELS:
        w = point.get("wheels", {}).get(name, {})
        if (w.get("surface") in limits.SOFT or not w.get("surface") or w.get("load", 0) <= 0
                or w.get("width", 0) <= 0 or "x" not in w or "y" not in w):
            continue
        delta = geo.xy(w) - geo.xy(point)
        if abs(delta) >= limits.MAX_HUB_DISTANCE:
            continue
        offset = geo.dot(delta, normal)
        left.append(offset + w["width"] / 2)
        right.append(-offset + w["width"] / 2)
    return min(TYRE_REACH, max(left, default=0.0)), min(TYRE_REACH, max(right, default=0.0))


@dataclass(frozen=True)
class Tracking:
    offset: float  # m predicted leftward displacement of the AI
    scatter: float  # m size of the high-frequency residual
    left: float  # m from the car reference to a potential supporting tyre edge
    right: float  # m to the opposite edge


def tracking(stations, requested, measured):
    """Estimate systematic displacement and reserve room for deviations around it."""
    raw, reaches = [], []
    for row in stations:
        raw.append(intersection(row, measured) - intersection(row, requested))
        reaches.append(contact_reach(measured.at(row.s), row.normal))
    bias = geo.blur(raw, BIAS_FILTER / geo.GRID_STEP)
    scatter = geo.blur([abs(a - b) for a, b in zip(raw, bias)], BIAS_FILTER / geo.GRID_STEP)
    return [Tracking(max(-MAX_BIAS, min(MAX_BIAS, offset)), deviation, left, right)
            for offset, deviation, (left, right) in zip(bias, scatter, reaches, strict=True)]


def guarded(stations, feedback, recipe, support):
    """Tighten local optimization bands when a translated footprint could lose support."""
    if support < MIN_CONTACT:
        raise ValueError("Insufficient predicted tyre support")
    safe = []
    for i, (row, t) in enumerate(zip(stations, feedback, strict=True)):
        if i in (0, 1, len(stations) - 1) or row.pit:
            safe.append(row)
            continue
        reserve = support + 1.5 * t.scatter
        lower = reserve - t.offset - t.left
        upper = reserve + t.offset - t.right
        pad_r = max(0.0, lower - recipe.reserve - solver.EDGE[row.outside_right])
        pad_l = max(0.0, upper - recipe.reserve - solver.EDGE[row.outside_left])
        safe.append(replace(row, right=row.right + pad_r, left=row.left - pad_l))
    return safe
