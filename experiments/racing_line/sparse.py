"""Evaluate the time model directly on sparse measured script knots. No live submissions."""
import argparse
import bisect
import math
from dataclasses import asdict, replace
from pathlib import Path

from bench import ai as ai_lap
from . import approach, bench, campaign, direct, generate, geometry as geo, headroom, limits, pace, polish, solver

# Lateral change cap in m, grip in g, power multiplier, bending penalty in s m, headroom coefficient.
INITIAL = ((1, .9, 1, 1, .33), (2.2, .9, 1, 2, .29), (2.2, .9, 1.14, 2, .33),
           (.7, .925, 1.14, 4, .28), (1.2, .9, .95, 12, .32))
EXTRA = ((1.4, .9, 1.22, 2, .27), (1.2, .9, 1.3, 1, .28), (1.2, .9, 1.23, 1, .4),
         (1.5, .9, 1.15, .4, .32), (1.6, .885, 1.17, 4, .34), (.65, .89, 1.16, .5, .3),
         (1.2, .9, 1.18, 7, .38))
RESERVE = 0.25  # m of translated support applied to both neighboring knots
PAINT = 0.03  # m sampled target reserve in the constrained solver
SLACK = 0.002  # m minimum room for the barrier solver at an almost active edge


def stations(course, parent):
    path = list(map(geo.xy, parent))
    rows = []
    for p, t, knot in zip(path, geo.tangents(path), parent, strict=True):
        index, s = course.locate(p.real, p.imag)
        a, b, x, y, reliable = course.sections[index]
        normal = complex(x - a, y - b)
        width = abs(normal)
        right = geo.dot(p - complex(a, b), normal / width)
        rows.append(geo.Station(p, 1j * t, knot["z"], 0, s, -right, width - right,
                                "unknown", "unknown", not reliable))
    return rows


def bands(course, rows, footprint):
    """Charge an outward change to both ends of a chord, even for mid-chord contacts."""
    order = sorted((row.s, i) for i, row in enumerate(rows))
    positions = [s for s, _ in order]
    allowed = [[math.inf, math.inf] for _ in rows]
    for bound, _ in footprint.bounds:
        i = bisect.bisect_right(positions, bound.s)
        side = int(bound.side > 0)
        for k in (order[i - 1][1], order[i % len(order)][1]):
            allowed[k][side] = min(allowed[k][side], max(SLACK, bound.overlap - RESERVE))
    for i, row in enumerate(rows):
        end = (i + 1) % len(rows)
        chord = rows[end].center - row.center
        n = int(abs(chord)) + 1
        for j in range(n):
            p = row.center + chord * (j / n)
            index, _ = course.locate(p.real, p.imag)
            a, b, x, y, _ = course.sections[index]
            side = int(geo.dot(p - complex(a + x, b + y) / 2, complex(x - a, y - b)) > 0)
            margin = course.clearance(p.real, p.imag, index)
            if margin is None:
                margin = limits.pit_clearance(course, p.real, p.imag, index)
            if margin is None:
                raise ValueError("Missing clearance estimate")
            for k in (i, end):
                allowed[k][side] = min(allowed[k][side], max(SLACK, margin - PAINT))
    return allowed


def solve(rows, parent, settings, allowed=None):
    cap, grip, power, bending, coefficient = settings
    pace_model = pace.Pace(grip, .9, power, bending)
    # Replace the ordinary dense solver's initialization bands before the first optimization step.
    init = [replace(row, right=-5, left=5) for row in rows]
    model = headroom.Model(init, parent[0], solver.Recipe(), pace_model, coefficient)
    path = list(map(geo.xy, parent))
    s = geo.distances(path)
    for i, row in enumerate(rows):
        lo, hi = allowed[i] if allowed else (max(.005, -row.right - .05), max(.005, row.left - .05))
        model.low[i], model.high[i] = -min(cap, lo), min(cap, hi)
        if min(s[i], s[-1] - s[i]) < direct.PROTECTED:
            model.low[i] = model.high[i] = 0
            model.free[i] = False
    state = model.optimize(model.initial(path))
    points = [dict(x=round(p.real, 3), y=round(p.imag, 3), z=knot["z"])
              for p, knot in zip(model.line(state), parent, strict=True)]
    points[0] = parent[0]
    return points, model.evaluate(state, 0)[1]


def diagnostic(manifest, key):
    source, course, engine, parent, path, info = approach.context(manifest, manifest.parent / "primary-preview", key)
    if not info["eligible"]:
        raise ValueError("An eligible primary screen is required")
    original = ai_lap.load_lap(source)[1]
    footprint = approach.Footprint(course, parent, path)
    rows = stations(course, parent)
    constraints = bands(course, rows, footprint)
    baseline = polish.score(parent, engine, polish.MIX)
    trials = []
    for guarded, settings in [(False, v) for v in INITIAL] + [(True, v) for v in INITIAL + EXTRA]:
        trial = dict(constrained=guarded, parameters=list(settings))
        trials.append(trial)
        try:
            proposal, forecast = solve(rows, parent, settings, constraints if guarded else None)
            trial.update(proxy_s=forecast, score=asdict(polish.score(proposal, engine, polish.MIX)),
                         overlap_m=footprint.worst(proposal)[0], paint_m=approach.worst_outline(course, proposal)[0],
                         proposal_sha256=bench.digest(ai_lap.lua_points(proposal).encode()))
            floor, outline = (.23, .012) if guarded else (.24, .055)
            final, support, _, corrections = footprint.protect(proposal, floor, outline)
            checked = generate.geometry_check({"path": final}, original, course)
            cost = polish.score(final, engine, polish.MIX)
            trial.update(corrections=corrections, final_overlap_m=support, final_clearance_m=checked,
                         final=asdict(cost), final_sha256=bench.digest(ai_lap.lua_points(final).encode()))
            if not cost.admissible(baseline):
                trial.update(rejected="No admissible reduction of the two-model score")
        except (ValueError, ai_lap.McpError) as err:
            trial["rejected"] = str(err)
    return dict(version="interlagos-sparse-diagnostic-v1", parent=info, original=asdict(baseline), trials=trials)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", type=Path, default=Path("experiments/samples.json"))
    parser.add_argument("--parent", default="preview-inset-high")
    args = parser.parse_args()
    report = diagnostic(args.manifest, args.parent)
    location = args.manifest.parent / "primary-polish" / ("sparse-" + args.parent + ".json")
    campaign.freeze(location, report)
    print(f"Recorded {len(report['trials'])} offline checks at {location}")
