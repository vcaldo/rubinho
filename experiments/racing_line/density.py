"""Sample a periodic spline at controlled turn angles and preview-dependent intervals."""
import argparse
import math
from dataclasses import asdict, dataclass
from pathlib import Path

from bench import ai as ai_lap
from . import approach, campaign, direct, explore, generate, geometry as geo, kerb, preview
from . import profile, rollout, solver, spacing, springs

VERSION = "interlagos-spline-1"
PARENT = "join-safe"
SWEEPS = 45  # iterations, contraction factor at most 1/2
OFFSET = 24.0  # m either side of the current target request
FLOOR = 0.18  # m of projected tyre support after sampling
FRACTIONS = (0.956, 1.0, 1.044)  # small changes in the nominal chord length


@dataclass(frozen=True)
class Recipe:
    cap: float = 15.44  # m, longest desired chord
    angle: float = 0.34  # rad, reference turning increment
    ratio: float = 0.92  # fraction of the preview limit
    change: float = 0.0  # fractional change with curvature gradient
    minimum: float = 3.38  # m, above the script thinning threshold


DESIGNS = {
    "density-fine": Recipe(cap=4.36),
    "density-repeat": Recipe(cap=6.45),
    "density-middle": Recipe(cap=8.85),
    "density-angle": Recipe(angle=0.11),
    "density-light": Recipe(angle=0.177),
    "density-early": Recipe(change=-0.42),
    "density-late": Recipe(change=0.42),
    "density-brake": Recipe(angle=0.16, change=0.59),
    "density-drive": Recipe(angle=0.16, change=-0.59),
    "density-short": Recipe(ratio=0.67),
    "density-tight": Recipe(angle=0.065),
    "density-pace": Recipe(ratio=0.83, angle=0.155),
}


def derivatives(xy):
    """Match cubic second derivatives at all knots, including the gate."""
    if len(xy) < 4:
        raise ValueError("A closed spline needs four or more distinct stations")
    edge = [b-a for a, b in zip(xy, xy[1:]+xy[:1])]
    h = list(map(abs, edge))
    if min(h) <= 0:
        raise ValueError("Duplicate consecutive spline knot")
    chords = [d/s for d, s in zip(edge, h, strict=True)]
    left = [h[i] / (h[i-1] + h[i]) for i in range(len(h))]
    rhs = [3*(w*chords[i-1]+(1-w)*chords[i]) for i, w in enumerate(left)]
    v = chords
    for _ in range(SWEEPS):
        v = [(rhs[i]-w*v[i-1]-(1-w)*v[(i+1) % len(v)]) * 0.5 for i, w in enumerate(left)]
    return v


def desired(curve, recipe, fraction):
    if min(recipe.cap, recipe.angle, recipe.ratio, fraction) <= 0 or recipe.minimum < spacing.MINIMUM:
        raise ValueError("Check positive sample spacing and turn angle")
    lengths = []
    for s, limit, k in zip(curve.grid[:-1], curve.bound, curve.curvature, strict=True):
        a = abs(geo.interpolate(curve.grid, curve.curvature, s-OFFSET))
        b = abs(geo.interpolate(curve.grid, curve.curvature, s+OFFSET))
        ratio = (b-a)/(a+b+0.006)
        angular = recipe.angle/max(1e-8, abs(k))
        chord = fraction * min(recipe.cap, recipe.ratio*limit, angular) * (1+recipe.change*ratio)
        lengths.append(max(recipe.minimum, min(spacing.MAXIMUM, chord, 0.95*limit)))
    return lengths


def sample(curve, recipe, fraction):
    grid = spacing.locations(curve.grid, desired(curve, recipe, fraction))
    v = derivatives(curve.xy)
    samples = [curve.points[0].copy()]
    for s in grid[1:]:
        p = geo.cubic(curve.grid, curve.xy, v, s)
        samples.append(dict(x=round(p.real, 3), y=round(p.imag, 3), z=round(geo.interpolate(curve.grid, curve.z, s), 3)))
    return samples


def forecast(exe, settings, engine, points):
    static = direct.forecast(points, engine)
    relaxed = springs.compare(points, engine)
    model = rollout.predict(exe, engine, [settings], [dict(route=rollout.route(points, engine))])[0][0]
    cost = 0.45*model["estimated_s"]+0.35*relaxed["estimated_s"]+0.2*static.score_s
    return dict(model=model, static=asdict(static), relaxed=relaxed, cost=cost)


def build(manifest, tag, names):
    _, work = explore.setup(manifest, tag)
    source, course, engine, points, path, parent = approach.context(manifest, work, PARENT)
    if not parent["eligible"]:
        raise ValueError("Select an eligible density parent")
    original = ai_lap.load_lap(source)[1]
    measured = profile.Profile(course, path)
    curve = preview.Curve(points, engine, course, measured)
    fitted = rollout.load(manifest.parent)
    guard = approach.Footprint(course, points, path)
    guard.course = kerb.Target(course)
    with rollout.binary() as exe:
        for name in names:
            recipe = DESIGNS[name]
            log = dict(version=VERSION, parent=parent, recipe=asdict(recipe), trials=[], selected=None)
            best = None
            for scale in FRACTIONS:
                trial = dict(scale=scale)
                log["trials"].append(trial)
                try:
                    candidate = sample(curve, recipe, scale)
                    candidate, overlap, where, shifts = guard.protect(candidate, FLOOR, 0.0)
                    ds = geo.distances(list(map(geo.xy, candidate)))[-1]
                    data = kerb.line_data(source, original, candidate, course,
                                          solver.Recipe(reserve=0.0, spacing=ds/len(candidate)), overlap, where)
                    trial.update(points=len(candidate), overlap_m=overlap, at_m=where, shifts=shifts,
                                 **forecast(exe, fitted, engine, candidate))
                    if best is None or trial["cost"] < log["selected"]["cost"]:
                        log["selected"] = trial
                        best = data
                except (ai_lap.McpError, ValueError) as error:
                    trial["rejected"] = str(error)
            campaign.freeze(work / "offline" / (name+".json"), log)
            if best is None:
                print(name, "rejected", [r["rejected"] for r in log["trials"]])
                continue
            best["density"] = dict(version=VERSION, parent=parent, recipe=asdict(recipe), selected=log["selected"])
            generate.save(work / "lines" / (name+".json"), best)
            print("Forecast", round(log["selected"]["cost"], 3))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", type=Path, default=explore.DEFAULT)
    parser.add_argument("--tag", default=explore.SERIES)
    parser.add_argument("names", nargs="+", choices=DESIGNS)
    args = parser.parse_args()
    build(args.manifest, args.tag, args.names)
