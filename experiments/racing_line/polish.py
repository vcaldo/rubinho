"""Optimize lateral displacement and local chord length against two different planner models."""
import argparse
import math
from bisect import bisect_left, bisect_right
from dataclasses import asdict, dataclass
from pathlib import Path

from bench import ai as ai_lap
from . import approach, bench, campaign, direct, generate, geometry as geo, preview, profile, solver, springs

VERSION = "interlagos-primary-v6"
GUARDED = "interlagos-primary-v6.1"
PASSES = (
    ("offset", 84, 0.48), ("offset", 54, 0.26), ("slide", 64, 2.2),
    ("offset", 34, 0.14), ("slide", 42, 1.15), ("offset", 24, 0.07)
)  # displacement type, half-width in m, maximum amplitude in m
MIN_GAIN = 0.002  # s minimum reduction of the blended objective
MAX_LOSS = 0.014  # s maximum regression of either forecast at one step
MAX_SHIFT = 1.10  # m maximum lateral displacement from the measured parent
LOWER = 0.22  # m minimum translated supporting overlap
MIX = 0.55  # share of the relaxed forecast in the objective


@dataclass(frozen=True)
class Score:
    cost_s: float
    relaxed_s: float
    direct_s: float
    nominal_s: float
    additions: int

    def admissible(self, old):
        return (self.cost_s <= old.cost_s - MIN_GAIN and
                self.relaxed_s - old.relaxed_s <= MAX_LOSS and self.direct_s - old.direct_s <= MAX_LOSS)


def score(points, engine, mix):
    raw = direct.forecast(points, engine)
    relaxed = springs.compare(points, engine)
    return Score(mix * relaxed["estimated_s"] + (1 - mix) * raw.score_s, relaxed["estimated_s"],
                 raw.score_s, raw.nominal_s, relaxed["estimated_points"] - len(points))


def slide(points, center, width, distance):
    """Move a group of knots along the present Hermite curve without touching placement."""
    path = list(map(geo.xy, points))
    grid = geo.distances(path)
    if (abs(distance) > width / 4 or center - width < direct.PROTECTED
            or center + width > grid[-1] - direct.PROTECTED):
        raise ValueError("Check slide magnitude or gate overlap")
    tangents = geo.tangents(path)
    z = [p["z"] for p in points]
    result = points[:]
    for i in range(bisect_right(grid, center - width), bisect_left(grid, center + width)):
        delta = distance * (1 - ((grid[i] - center) / width)**2)**3
        s = grid[i] + delta
        p = geo.cubic(grid, path, tangents, s)
        result[i] = dict(x=round(p.real, 3), y=round(p.imag, 3), z=round(geo.interpolate(grid, z, s), 3))
    return result


def mobility(course, curve, footprint, floor):
    """Screen the transferred footprint and limit extrapolation from the parent response."""
    target = profile.Profile(course, curve)
    minimum, where = math.inf, None
    for bound, ceiling in footprint.bounds:
        offset = approach.intersection(target, bound)
        overlap = ceiling - bound.side * offset
        if abs(overlap - bound.overlap) > MAX_SHIFT:
            raise ValueError(f"Too far from the measured parent at {bound.s:.1f} m")
        if overlap < floor:
            raise ValueError(f"Insufficient wheel support near {bound.s:.1f} m")
        if overlap < minimum:
            minimum, where = overlap, bound.s
    return minimum, where


def check_splits(course, engine, points, measured, value):
    estimate = preview.describe(course, engine, points, measured)
    if value.additions or max(estimate["max_ratio"], estimate["from_trace_max_ratio"]) > approach.HARD_RATIO:
        raise ValueError("Predicted split or insufficient preview margin")
    return estimate


def attempt(course, original, engine, footprint, points, old, mix, floor, measured=None):
    distance = geo.distances(list(map(geo.xy, points)))
    gaps = [b - a for a, b in zip(distance, distance[1:])]
    if min(gaps) <= ai_lap.SCRIPT_SPACING or max(gaps) > generate.MAX_SPACING:
        return None, dict(rejected="spacing")
    trial = score(points, engine, mix)
    result = asdict(trial)
    if not trial.admissible(old):
        return None, dict(result, rejected="cost")
    try:
        if measured is not None:
            check_splits(course, engine, points, measured, trial)
        paint = generate.geometry_check({"path": points}, original, course)
        if paint < direct.PAINT:
            raise ValueError("Insufficient sampled paint clearance")
        minimum, where = mobility(course, points, footprint, floor)
        return trial, dict(result, paint_m=paint, predicted_overlap_m=minimum, minimum_at_m=where)
    except (ValueError, ai_lap.McpError) as error:
        return None, dict(result, rejected=str(error))


def search(course, original, engine, parent, path, mix, floor, steps, guarded=False):
    if not 0 < mix < 1 or not 0.1 <= floor <= 0.6:
        raise ValueError("Check objective weights and wheel reserve")
    footprint = approach.Footprint(course, parent, path)
    points = parent
    value = score(points, engine, mix)
    measured = profile.Profile(course, path) if guarded else None
    if guarded:
        check_splits(course, engine, parent, measured, value)
    original_margin = footprint.worst(points)[0]
    if original_margin < floor:
        raise ValueError("Select an eligible parent with enough support")
    history = dict(initial=asdict(value), minimum_parent_m=original_margin, passes=[])
    for kind, width, amplitude in steps:
        if kind not in ("offset", "slide"):
            raise ValueError("Unknown displacement type")
        current = list(map(geo.xy, points))
        grid = geo.distances(current)
        normals = [1j * t for t in geo.tangents(current)]
        center = width + direct.PROTECTED
        moves, accepted = [], 0
        while center < grid[-1] - width - direct.PROTECTED:
            options, choices = [], []
            for delta in (amplitude, -amplitude):
                proposed = (slide(points, center, width, delta) if kind == "slide" else
                            direct.shift(points, grid, normals, center, width, delta))
                assessment, log = attempt(course, original, engine, footprint, proposed, value, mix, floor, measured)
                options.append(dict(delta_m=delta, **log))
                if assessment:
                    choices.append((assessment.cost_s, delta, assessment, proposed))
            selected = 0.0
            if choices:
                _, selected, value, points = min(choices)
                accepted += 1
            moves.append(dict(center_m=center, trials=options, accepted_m=selected))
            center += width / 2
        history["passes"].append(dict(kind=kind, width_m=width, amplitude_m=amplitude, moves=moves,
                                      accepted=accepted, final=asdict(value)))
        print(f"{kind} {width} m, accepted {accepted} moves, cost {value.cost_s:.4f} s", flush=True)
    margin, where = mobility(course, points, footprint, floor)
    history.update(final=asdict(value), predicted_overlap_m=margin, minimum_at_m=where)
    if guarded:
        history["exposure"] = check_splits(course, engine, points, measured, value)
    return points, history


def build(manifest, folder, parent, work, name, mix=MIX, floor=LOWER, guarded=False):
    if not name.replace("-", "").isalnum() or work.resolve() == folder.resolve():
        raise ValueError("Use a new name and output directory")
    source, course, engine, points, path, info = approach.context(manifest, folder, parent)
    if not info["eligible"]:
        raise ValueError("A local search needs an eligible parent screen")
    original = ai_lap.load_lap(source)[1]
    result, log = search(course, original, engine, points, path, mix, floor, PASSES, guarded)
    spec = dict(version=GUARDED if guarded else VERSION, parent=info, mix=mix, floor_m=floor,
                source_sha256=bench.digest(source.read_bytes()))
    campaign.freeze(work / "offline" / (name + ".json"), dict(**spec, **log))
    if result == points:
        print("No changes to submit")
        return
    spacing = geo.distances(list(map(geo.xy, result)))[-1] / len(result)
    data = generate.line_data(source, original, result, course, solver.Recipe(spacing=spacing))
    data["polish"] = dict(**spec, score=log["final"], predicted_overlap_m=log["predicted_overlap_m"])
    generate.save(work / "lines" / (name + ".json"), data)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", type=Path, default=Path("experiments/samples.json"))
    parser.add_argument("--from-work", type=Path, default=Path("experiments/primary-preview"))
    parser.add_argument("--work", type=Path, default=Path("experiments/primary-polish"))
    parser.add_argument("--parent", required=True)
    parser.add_argument("--mix", type=float, default=MIX)
    parser.add_argument("--floor", type=float, default=LOWER)
    parser.add_argument("--guarded", action="store_true", help="reject changes near either estimated split threshold")
    parser.add_argument("name")
    args = parser.parse_args()
    build(args.manifest, args.from_work, args.parent, args.work, args.name, args.mix, args.floor, args.guarded)
