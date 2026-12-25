"""Sample a smooth primary search line with repeated short and long chord intervals."""
import argparse
import bisect
from pathlib import Path

from bench import ai as ai_lap
from . import approach, campaign, direct, explore, generate, geometry as geo
from . import preview, profile, solver, springs

VERSION = "interlagos-intervals-1"
FLOOR = 0.235  # m of translated measured overlap
PAINT = 0.028  # m of clearance at sampled target positions
SHORT = 3.36  # m, above the script thinning threshold
LONG = 15.58  # m upper chord length for the design grid
PARENT = "polish-protected"
STUDY = "primary-polish"
# Each weight interpolates between the shortest chord and a scaled approach distance.
PATTERNS = {
    "interval-pair": ((0, 1), 0.938),
    "interval-long": ((0, 1, 1), 0.944),
    "interval-short": ((0, 0, 1), 0.94),
    "interval-ramp": ((0, 0.4, 1), 0.94),
    "interval-fall": ((1, 0.4, 0), 0.94),
    "interval-wide": ((0, 0, 1, 1), 1.18),
    "interval-close": ((0, 1, 0.2, 0.5), 0.74),
    "interval-sparse": ((0, 1), 1.55),
}


def knots(grid, limits, weights, ratio):
    """Fit whole periods to the loop, varying the length of a period with approach speed."""
    if (len(grid) != len(limits) + 1 or grid[0] != 0 or min(limits) <= 0 or
            not weights or not sum(weights) or not all(0 <= w <= 1 for w in weights) or ratio <= 0):
        raise ValueError("Check closed grid, positive approach lengths and interval weights")
    upper = [min(LONG, max(SHORT, ratio * a)) for a in limits]
    spans = [SHORT * len(weights) + (value - SHORT) * sum(weights) for value in upper]
    periods = [0.0]
    for i, (a, b) in enumerate(zip(grid, grid[1:])):
        periods.append(periods[-1] + 2 * (b - a) / (spans[i] + spans[(i + 1) % len(spans)]))
    count = round(periods[-1])
    if count < 2:
        raise ValueError("Need at least two periods")
    boundaries = []
    for j in range(count):
        q = periods[-1] * j / count
        i = bisect.bisect_right(periods, q) - 1
        fraction = (q - periods[i]) / (periods[i+1] - periods[i])
        boundaries.append(grid[i] + fraction * (grid[i+1] - grid[i]))
    positions = []
    for a, b in zip(boundaries, boundaries[1:] + [grid[-1]]):
        extra = (b - a - SHORT * len(weights)) / sum(weights)
        for w in weights:
            positions.append(a)
            a += SHORT + extra * w
    return positions


def sample(curve, weights, ratio):
    positions = knots(curve.grid, curve.bound, weights, ratio)
    result = [curve.points[0].copy()]
    for s in positions[1:]:
        p = geo.cubic(curve.grid, curve.xy, curve.tangent, s)
        result.append(dict(x=round(p.real, 3), y=round(p.imag, 3),
                           z=round(geo.interpolate(curve.grid, curve.z, s), 3)))
    return result


def build(manifest, tag, names):
    _, output = explore.setup(manifest, tag)
    source, course, engine, points, path, parent = approach.context(manifest, manifest.parent / STUDY, PARENT)
    original = ai_lap.load_lap(source)[1]
    measured = profile.Profile(course, path)
    curve = preview.Curve(points, engine, course, measured)
    footprint = approach.Footprint(course, points, path)
    for name in names:
        weights, ratio = PATTERNS[name]
        detail = dict(version=VERSION, parent=parent, weights=list(weights), ratio=ratio,
                      floor_m=FLOOR, paint_m=PAINT, short_m=SHORT, long_m=LONG)
        try:
            candidate = sample(curve, weights, ratio)
            candidate, overlap, where, changes = footprint.protect(candidate, FLOOR, PAINT)
            dist = geo.distances(list(map(geo.xy, candidate)))
            recipe = solver.Recipe(spacing=dist[-1] / len(candidate))
            data = generate.line_data(source, original, candidate, course, recipe)
            detail.update(predicted_overlap_m=overlap, limiting_m=where, changes=changes,
                          preview=preview.describe(course, engine, candidate, measured),
                          springs=springs.compare(candidate, engine),
                          direct_s=direct.forecast(candidate, engine).score_s)
        except (ai_lap.McpError, ValueError) as error:
            detail.update(rejected=str(error))
            print(name, detail["rejected"])
        campaign.freeze(output / "offline" / (name + ".json"), detail)
        if "rejected" not in detail:
            data["intervals"] = detail
            generate.save(output / "lines" / (name + ".json"), data)
            print(f"Preview {detail['preview']['predicted_s']:.3f}, "
                  f"springs {detail['springs']['estimated_s']:.3f}, support {overlap:.3f}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", type=Path, default=explore.DEFAULT)
    parser.add_argument("--tag", default=explore.SERIES)
    parser.add_argument("names", nargs="+", choices=PATTERNS)
    args = parser.parse_args()
    build(args.manifest, args.tag, args.names)
