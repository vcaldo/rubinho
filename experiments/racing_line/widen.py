"""Adapt the time solver to estimated tyre reach on surveyed kerbs and hard shoulders."""
import argparse
import copy
from dataclasses import asdict, dataclass, replace
from pathlib import Path

from bench import ai as ai_lap
from . import approach, campaign, direct, explore, generate, geometry as geo, headroom
from . import kerb, pace, preview, profile, response, solver, springs

VERSION = "interlagos-primary-width-2.2"
RATIOS = (0.875, 0.896, 0.915, 0.934, 0.948, 0.959)  # fractions of the estimated split limit
PARENT = "polish-protected"
STUDY = "primary-polish"


@dataclass(frozen=True)
class Option:
    support: float = 0.23  # m support before local translation checks
    floor: float = 0.14  # m measured projection after local changes
    kerbs: float = 0.74  # m available beyond the regular edge
    paving: float = 0.28  # m available beyond paint on paved aprons
    power: float = 1.07  # fraction of analytical available drive
    head: float = 0.34  # fraction of normalized acceleration
    bending: float = 3.0  # s m per integrated curvature squared
    scatter: float = 0.80  # multiples of local tracking residual


OPTIONS = {
    "shoulder-opening": Option(),
    "shoulder-late": Option(0.17, 0.085, 0.79, 0.31, 0.98, 0.41, 1.9, 0.52),
    "shoulder-early": Option(0.22, 0.135, 0.72, 0.24, 1.16, 0.26, 2.4, 0.9),
    "shoulder-radius": Option(0.19, 0.10, 0.78, 0.28, 1.09, 0.32, 7.0, 0.62),
    "shoulder-inset": Option(0.35, 0.19, 0.49, 0.18, 1.05, 0.33, 3.5, 1.3),
}


def corridor(rows, feedback, option):
    edges = {"kerb": option.kerbs, "paving": option.paving, "grass": -0.15, "gravel": -0.35, "unknown": -0.14}
    target = []
    for row, t in zip(rows, feedback, strict=True):
        if row.pit:
            target.append(row)
            continue
        left, right = row.outside_left, row.outside_right
        pad = option.support + option.scatter * t.scatter
        low = max(-edges[right], pad - t.offset - t.left)
        high = max(-edges[left], pad + t.offset - t.right)
        # Cancel the old constant offsets so the bound uses only this proposal's margins.
        target.append(replace(row, right=row.right + low - solver.EDGE[right],
                              left=row.left - high + solver.EDGE[left]))
    return target


def base(source, course, points, path, option):
    original = ai_lap.load_lap(source)[1]
    first = original["path"][0]
    rows = geo.corridor(original, course)
    measured = profile.Profile(course, path)
    feedback = response.tracking(rows, profile.Profile(course, points), measured)
    target = corridor(rows, feedback, option)
    bounds = solver.Recipe(reserve=0.0)
    settings = pace.Pace(0.90, 0.90, option.power, option.bending)
    model = headroom.Model(target, first, bounds, settings, option.head)
    initial = solver.smooth(target, first, bounds)
    x = model.optimize(model.initial(initial))
    path_xy = model.line(x)
    xyz = [dict(x=z.real, y=z.imag, z=u.height) for z, u in zip(path_xy, target)]
    xyz[0] = {k: first[k] for k in ("x", "y", "z", "dir", "up")}
    return xyz, model.evaluate(x, 0)[1]


def build(manifest, tag, names):
    _, output = explore.setup(manifest, tag)
    source, course, engine, points, path, parent = approach.context(manifest, manifest.parent / STUDY, PARENT)
    original = ai_lap.load_lap(source)[1]
    fp = approach.Footprint(course, points, path)
    # Keep wheel measurements tied to the unmodified track. Correct only target coordinates.
    restricted = copy.copy(fp)
    restricted.course = kerb.Target(course)
    measured = profile.Profile(course, path)
    for name in names:
        spec = OPTIONS[name]
        xyz, time_s = base(source, course, points, path, spec)
        curve = preview.Curve(xyz, engine, course, measured)
        print(f"{name} continuous estimate {time_s:.3f} s")
        detail = dict(version=VERSION, parent=parent, option=asdict(spec), time_s=time_s, trials=[], selected=None)
        best = None
        for ratio in RATIOS:
            item = dict(ratio=ratio)
            detail["trials"].append(item)
            try:
                new = curve.sample(ratio, 0.30)
                new, overlap, where, shifts = fp.protect(new, spec.floor, -0.875)
                new, overlap, where, changes = restricted.protect(new, spec.floor, 0.0)
                shifts += changes
                item.update(shifts=shifts, overlap_m=overlap, limiting_at_m=where)
                dist = geo.distances(list(map(geo.xy, new)))[-1]
                recipe = solver.Recipe(reserve=0.0, spacing=dist / len(new))
                data = kerb.line_data(source, original, new, course, recipe, overlap, where)
                raw = direct.forecast(new, engine)
                smooth = springs.compare(new, engine)
                cost = 0.6 * smooth["estimated_s"] + 0.4 * raw.score_s
                item.update(cost_s=cost, direct=asdict(raw), springs=smooth, margin_m=data["minimum_stripe_m"])
                if best is None or cost < detail["selected"]["cost_s"]:
                    best = data
                    detail["selected"] = item
                print(f"{ratio:.3f} predicted {smooth['estimated_s']:.3f} s and support {overlap:.3f} m")
            except (ai_lap.McpError, ValueError) as error:
                item["rejected"] = str(error)
                print(ratio, item["rejected"])
        campaign.freeze(output / "offline" / (name + ".json"), detail)
        if best is not None:
            best["width"] = dict(version=VERSION, parent=parent, option=asdict(spec), choice=detail["selected"])
            generate.save(output / "lines" / (name + ".json"), best)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", type=Path, default=explore.DEFAULT)
    parser.add_argument("--tag", default=explore.SERIES)
    parser.add_argument("names", nargs="+", choices=OPTIONS)
    args = parser.parse_args()
    build(args.manifest, args.tag, args.names)
