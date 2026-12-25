"""Translate a primary polygon smoothly away from observed soft ground and low supporting overlap."""
import argparse
import math
from dataclasses import asdict, dataclass
from pathlib import Path

from bench import ai as ai_lap
from . import approach, campaign, density, explore, generate, geometry as geo, horizon, kerb
from . import limits, rollout, solver

VERSION = "interlagos-primary-surface-1"
STATION = 2.0  # m between neighboring groups of contact constraints
STEP = 0.035  # m between terrain probes
DEPTH = 1.4  # m of maximum local soft ground correction
EPS = 0.001  # m largest permitted residual at the sampled observations
ITERATIONS = 1000  # upper bound on dual coordinate steps
WIDTHS = (23., 32., 42., 56., 70.)  # m, standard deviation of the kernel
GUARD = 0.012  # m additional clearance for rounding and interpolation
WEIGHT = 0.6  # relative weight of moving-window prediction
GATE = 30.  # m from the start either way to protect


@dataclass(frozen=True)
class Recipe:
    parent: str
    minimum: float = 0.17  # m minimum translated supporting overlap
    buffer: float = 0.10  # m inside the expected end of the grass or gravel
    reach: float = 1.0  # fraction of observed depth to correct


DESIGNS = {
    "grip-entry": Recipe("coupled-entry"),
    "grip-entry-light": Recipe("coupled-entry", 0.11, 0.035, 0.73),
    "grip-entry-wide": Recipe("coupled-entry", 0.28, 0.19),
    "grip-turn": Recipe("coupled-turn"),
    "grip-launch": Recipe("coupled-launch"),
    "grip-flow": Recipe("join-flow", 0.19, 0.10),
    "grip-flow-tight": Recipe("join-flow", 0.11, 0.04),
    "grip-safe": Recipe("join-safe", 0.32, 0.10),
    "grip-inset": Recipe("shoulder-inset", 0.22, 0.13),
    "grip-edge": Recipe("evolve-edge", 0.19, 0.14),
}


@dataclass(frozen=True)
class Constraint:
    s: float  # m along reference
    direction: int  # +1 to move left on the submitted line
    lower: float  # m in this direction
    cause: str


def depth(terrain, wheel, normal, margin):
    """Retreat from measured soft ground until the mapped patch ends."""
    # The outline inventory can be empty in the narrow transition at the stripe.
    if not terrain.at(wheel) & {"grass", "gravel"}:
        return max(STEP, -margin)
    for i in range(1, round(DEPTH/STEP)+1):
        if not terrain.at(wheel-i*STEP*normal) & {"grass", "gravel"}:
            return i*STEP
    raise ValueError("No nearby hard surface in the mapped patch")


def constraints(course, terrain, footprint, path, recipe):
    grouped = {}
    events = []
    for (row, _), p in zip(footprint.bounds, path, strict=True):
        bound = Constraint(row.s, -row.side, recipe.minimum+GUARD-row.overlap, "support")
        index, _ = course.locate(p["x"], p["y"])
        for name in limits.WHEELS:
            wheel = p["wheels"].get(name, {})
            if wheel.get("surface") not in limits.SOFT or wheel.get("load", 0) <= 0:
                continue
            margin = course.clearance(wheel["x"], wheel["y"], index)
            if margin is None:
                raise ValueError("Missing soft contact margin at pit entry")
            inward = depth(terrain, geo.xy(wheel), row.side*row.normal, margin)
            target = recipe.reach*inward+recipe.buffer
            events.append(dict(s=row.s, wheel=name, depth_m=inward, shift_m=target))
            if target > bound.lower:
                bound = Constraint(row.s, -row.side, target, "soft")
        bin_key = (round(row.s/STATION), row.side)
        if bin_key not in grouped or bound.lower > grouped[bin_key].lower:
            grouped[bin_key] = bound
    return list(grouped.values()), events


def kernel(distance, width):
    return math.exp(-0.5*(distance/width)**2)


def solve(bounds, width, length):
    """Minimize the squared norm in a Gaussian kernel by projecting dual coordinates."""
    if width <= 0 or length <= 0 or not bounds:
        raise ValueError("Check shift width, loop length and observed constraints")
    if any(b.direction not in (-1, 1) for b in bounds):
        raise ValueError("Expected signed lateral normals")
    values = [0.]*len(bounds)
    multipliers = [0.]*len(bounds)
    rows = {}
    for step in range(ITERATIONS):
        best = EPS
        move = None
        for i, b in enumerate(bounds):
            delta = max(-multipliers[i], b.lower-b.direction*values[i])
            if abs(delta) > best:
                best = abs(delta)
                move = (i, delta)
        if move is None:
            return [(b, alpha) for b, alpha in zip(bounds, multipliers) if alpha > 1e-10], step
        i, delta = move
        b = bounds[i]
        if i not in rows:
            rows[i] = [kernel(math.remainder(c.s-b.s, length), width) for c in bounds]
        multipliers[i] += delta
        factor = b.direction*delta
        for j, k in enumerate(rows[i]):
            values[j] += factor*k
    raise ValueError("Conflicting lateral observations or slow kernel convergence")


def offset(s, moves, width, length):
    return sum(alpha*b.direction*kernel(math.remainder(s-b.s, length), width) for b, alpha in moves)


def translated(course, parent, moves, width):
    xy = list(map(geo.xy, parent))
    answer = []
    for p, q, d in zip(parent, xy, geo.tangents(xy), strict=True):
        _, s = course.locate(p["x"], p["y"])
        shift = offset(s, moves, width, course.length)
        if not answer or abs(math.remainder(s, course.length)) < GATE:
            if abs(shift) > EPS:
                raise ValueError("Move reaches the protected timing gate")
            answer.append(p.copy())
            continue
        moved = q+1j*d*shift
        answer.append(dict(x=round(moved.real, 3), y=round(moved.imag, 3), z=p["z"]))
    return answer


def build(manifest, tag, names):
    _, work = explore.setup(manifest, tag)
    fitted, future = rollout.load(manifest.parent), horizon.load(manifest.parent)
    cached = {}
    with rollout.binary() as exe, horizon.binary() as moving:
        for name in names:
            recipe = DESIGNS[name]
            key = recipe.parent
            if key not in cached:
                inputs = approach.context(manifest, work, key)
                source, course, _, points, path, data = inputs
                if not data["eligible"]:
                    raise ValueError("Use an eligible parent")
                fp = approach.Footprint(course, points, path)
                fp.course = kerb.Target(course)
                cached[key] = (inputs, fp, ai_lap.load_lap(source)[1])
            (source, course, engine, points, path, parent), fp, original = cached[key]
            bounds, events = constraints(course, fp.course.terrain, fp, path, recipe)
            log = dict(version=VERSION, parent=parent, recipe=asdict(recipe), observations=events,
                       constraints=len(bounds), trials=[], selected=None)
            best = None
            for width in WIDTHS:
                trial = dict(width_m=width)
                log["trials"].append(trial)
                try:
                    moves, steps = solve(bounds, width, course.length)
                    trial.update(active=[dict(**asdict(b), coefficient=m) for b, m in moves], iterations=steps)
                    if not moves:
                        raise ValueError("No correction required")
                    candidate = translated(course, points, moves, width)
                    candidate, overlap, where, shifts = fp.protect(candidate, recipe.minimum, 0.)
                    ds = geo.distances(list(map(geo.xy, candidate)))[-1]
                    data = kerb.line_data(source, original, candidate, course,
                                          solver.Recipe(reserve=0.0, spacing=ds/len(candidate)), overlap, where)
                    predicted = density.forecast(exe, fitted, engine, candidate)
                    model = rollout.predict(moving, engine, [future], [dict(route=horizon.route(candidate))])[0][0]
                    cost = WEIGHT*model["estimated_s"]+(1-WEIGHT)*predicted["cost"]
                    trial.update(overlap_m=overlap, at_m=where, shifts=shifts, fixed=predicted, moving=model, cost=cost)
                    if best is None or trial["cost"] < log["selected"]["cost"]:
                        log["selected"] = trial
                        best = data
                except (ai_lap.McpError, ValueError) as error:
                    trial["rejected"] = str(error)
            campaign.freeze(work / "offline" / (name+".json"), log)
            if best is None:
                print(name, "rejected", [r["rejected"] for r in log["trials"]])
                continue
            best["traction"] = dict(version=VERSION, parent=parent, recipe=asdict(recipe), selected=log["selected"])
            generate.save(work / "lines" / (name+".json"), best)
            print("Forecast", round(log["selected"]["cost"], 3))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", type=Path, default=explore.DEFAULT)
    parser.add_argument("--tag", default=explore.SERIES)
    parser.add_argument("names", nargs="+", choices=DESIGNS)
    args = parser.parse_args()
    build(args.manifest, args.tag, args.names)
