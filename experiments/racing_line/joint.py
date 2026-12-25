"""Test smooth directions from finite differences of the closed-loop speed forecast."""
import argparse
from dataclasses import asdict
from pathlib import Path

from bench import ai as ai_lap
from . import approach, campaign, direct, generate, geometry as geo, headroom, pace
from . import polish, profile, sparse, springs

VERSION = "interlagos-primary-v7"
SCHEDULE = ((23, .060, .30), (17, .040, .25), (14, .034, .22), (12, .028, .18),
            (10, .021, .15), (8, .012, .12), (7, .009, .08), (5, .006, .04))  # m filter, difference, step
ACTIVE_LIMIT = 5  # maximum smoothing solves per pass
TOLERANCE = .001  # m near an active lateral bound
RESERVE = 0.22  # m of translated measured tyre support
CAP = 0.60  # m maximum lateral displacement from the parent
SHIELD = 0.86  # fraction of the conservative parent displacement budget
SCALES = (1, .5, .25, .125, .0625)  # fractions of one step
EPS = 0.0007  # s minimum predicted progress per iteration
REGRESSION = 0.007  # s maximum tolerated forecast loss at a step


def derivative(points, normals, distance, engine, active, relaxed=False):
    """Approximate the elapsed time gradient, optionally around the relaxed mesh."""
    if len(normals) != len(points) or len(active) != len(points) or distance <= 0:
        raise ValueError("Check normal frames, free knots and difference step")
    trial = springs.relax(points, springs.PRE_STEPS, springs.PARENT_LIMIT) if relaxed else list(points)
    gradient = []
    for i, (n, free) in enumerate(zip(normals, active)):
        if not free:
            gradient.append(0.)
            continue
        p = trial[i]
        offset = n * distance
        trial[i] = dict(p, x=p["x"] - offset.real, y=p["y"] - offset.imag)
        low = headroom.predict(trial, engine).time_s
        trial[i] = dict(p, x=p["x"] + offset.real, y=p["y"] + offset.imag)
        high = headroom.predict(trial, engine).time_s
        trial[i] = p
        gradient.append((high - low) / (2 * distance))
    return gradient


def descent(gradient, steps, width, active):
    """Penalize rapid changes of the lateral adjustment on nonuniform knots."""
    n = len(gradient)
    if n < 6 or min(steps) <= 0 or len(steps) != n or len(active) != n or width < 0:
        raise ValueError("Need a positive closed distance grid and a nonnegative smoothing length")
    order = [pace.fold(i, n) for i in range(n)]
    linear = pace.System(n)
    for i, j in enumerate(order):
        a, b = steps[i - 1], steps[i]
        linear.single(j, gradient[i] if active[i] else 0., 1.)
        w = width ** 2 * 2 / (a + b)
        jac = [(order[k], factor * w) for k, factor in (
            (i - 1, 1 / a), (i, -1 / a - 1 / b), ((i + 1) % n, 1 / b)) if active[k]]
        linear.term(jac, 0., 1.)
    direction = linear.direction()
    return [direction[j] for j in order]


def displaced(rows, original, offsets):
    """Preserve the exact placement and all heights."""
    points = []
    for row, p, shift in zip(rows, original, offsets, strict=True):
        if not shift:
            points.append(p)
            continue
        q = row.center + row.normal * shift
        points.append(dict(p, x=round(q.real, 3), y=round(q.imag, 3)))
    return points


def active_direction(gradient, steps, width, active, offsets, limits):
    """If the suggested step pushes against an active side, hold it and fit again."""
    for _ in range(ACTIVE_LIMIT):
        direction = descent(gradient, steps, width, active)
        clipped = [free and ((move < 0 and u <= -left + TOLERANCE) or (move > 0 and u >= right - TOLERANCE))
                   for free, move, u, (left, right) in zip(active, direction, offsets, limits, strict=True)]
        if not any(clipped):
            break
        active = [a and not b for a, b in zip(active, clipped)]
    return direction


def options(points, rows, footprint, engine, course, original, measured):
    xy = list(map(geo.xy, points))
    steps = [abs(p - q) for p, q in zip(xy, xy[1:] + xy[:1])]
    grid = geo.distances(xy)
    normals = [row.normal for row in rows]
    sides = sparse.bands(course, rows, footprint)
    limits = [[min(CAP, m * SHIELD) for m in r] for r in sides]
    active = [min(s, grid[-1] - s) > direct.PROTECTED for s in grid[:-1]]
    current, offsets = points, [0.] * len(points)
    cost = polish.score(points, engine, polish.MIX)
    log = dict(initial=asdict(cost), passes=[])
    schedule = [(w, d, h, r) for w, d, h in SCHEDULE for r in (False, True)]
    for width, delta, step, relaxed in schedule:
        gradient = derivative(current, normals, delta, engine, active, relaxed)
        direction = active_direction(gradient, steps, width, active, offsets, limits)
        maximum = max(map(abs, direction))
        if not maximum:
            break
        history, accepted = [], []
        for ratio in SCALES:
            update = [min(b, max(-a, u + d * ratio * step / maximum))
                      for d, u, (a, b) in zip(direction, offsets, limits)]
            trial = displaced(rows, points, update)
            score = polish.score(trial, engine, polish.MIX)
            record = dict(scale=ratio, **asdict(score))
            history.append(record)
            if (score.cost_s > cost.cost_s - EPS or score.direct_s > cost.direct_s + REGRESSION
                    or score.relaxed_s > cost.relaxed_s + REGRESSION):
                record["rejected"] = "cost"
            elif score.additions:
                record["rejected"] = "split"
            else:
                accepted.append((score.cost_s, ratio, score, trial, update, record))
        selected = 0
        for _, ratio, score, trial, update, record in sorted(accepted):
            try:
                polish.check_splits(course, engine, trial, measured, score)
                margin = generate.geometry_check({"path": trial}, original, course)
                if margin < direct.PAINT:
                    raise ValueError("Insufficient sampled paint clearance")
                overlap, where = polish.mobility(course, trial, footprint, RESERVE)
            except (ValueError, ai_lap.McpError) as error:
                record["rejected"] = str(error)
                continue
            selected = ratio
            current, offsets, cost = trial, update, score
            record.update(support_m=overlap, minimum_at_m=where, paint_m=margin)
            break
        log["passes"].append(dict(width_m=width, difference_m=delta, step_m=step, relaxed=relaxed,
                                  choices=history, chosen=selected))
        print(f"Filter {width} m, accepted scale {selected}, forecast {cost.cost_s:.5f} s", flush=True)
    log.update(final=asdict(cost), max_shift_m=max(map(abs, offsets)))
    return current, log


def pilot(manifest):
    key = "preview-inset-high"
    folder = manifest.parent / "primary-preview"
    source, course, engine, parent, path, info = approach.context(manifest, folder, key)
    if not info["eligible"]:
        raise ValueError("Select an eligible preview screen")
    footprint = approach.Footprint(course, parent, path)
    rows = sparse.stations(course, parent)
    original = ai_lap.load_lap(source)[1]
    measured = profile.Profile(course, path)
    _, history = options(parent, rows, footprint, engine, course, original, measured)
    out = manifest.parent / "primary-joint"
    campaign.freeze(out / "pilot.json", dict(version=VERSION, parent=info, **history))
    print("Final score", history["final"])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", type=Path, default=Path("experiments/samples.json"))
    pilot(parser.parse_args().manifest)
