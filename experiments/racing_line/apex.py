"""Compensate for measured steering offset over wide kerbs on the primary lap."""
import argparse
from dataclasses import asdict, dataclass
from pathlib import Path

from bench import ai as ai_lap
from . import approach, campaign, density, direct, explore, generate, geometry as geo, horizon
from . import kerb, mesh, rollout, solver

VERSION = "interlagos-primary-reach-1"
MARGINS = (0.18, 0.38, 0.56, 0.74, 0.90, 1.0)  # fractions of available transverse correction
EXTRA = 0.035  # m additional allowance for discretization
MAXIMUM = 1.3  # m maximum move relative to one eligible measurement
LIMIT = 16  # combined proposals to verify against all original frames
WINDOWS = {
    # local stations, half-widths in m, direction along the left normal
    "Sol": ((538, 554, 568, 585, 602, 624), (72, 98, 124, 155, 201), 1),
    "Lake": ((1534, 1548, 1560, 1574), (54, 72, 92, 130), 1),
    "Sweep": ((2910, 2925, 2942, 2958, 2973), (63, 81, 103, 134, 154), 1),
    "Climb": ((3580, 3606, 3624, 3651), (64, 86, 102, 144), 1),
}
# Consecutive requested reaches are far enough apart for these shapes not to overlap.


@dataclass(frozen=True)
class Recipe:
    parent: str = "grip-entry"
    floor: float = 0.14  # m minimum translated supporting overlap
    earliest: float = 0.0  # m minimum movement at Sol for extrapolation probes
    full: bool = False  # take a sizeable shift at every listed turn
    width: float = 1.0  # multiplier on support of each move
    caution: float = 0.30  # fraction on worst predicted time change


DESIGNS = {
    "apex-fit": Recipe(),
    "apex-wide": Recipe(floor=0.16, earliest=0.63),
    "apex-drive": Recipe(floor=0.13, earliest=0.52, full=True, width=1.08),
    "apex-risk": Recipe(floor=0.12, earliest=0.85, full=True),
    "apex-safe": Recipe("join-safe", 0.235, 0.5),
    "apex-guard": Recipe("grip-entry-wide", 0.24, 0.58),
    "apex-first": Recipe("grip-inset", 0.185, 0.69, True),
    "apex-flow": Recipe("grip-flow", 0.155, 0.48),
}


def amplitude(fp, center, width, side, floor):
    """Approximate the largest shift allowed by the parent footprint at every affected frame."""
    return max(0., min([MAXIMUM]+[(b.overlap-floor-EXTRA)/(1-((b.s-center)/width)**2)**3
           for b, _ in fp.bounds if b.side == side and abs(b.s-center) < width]))


def proposals(fp, zone, recipe):
    centers, widths, side = WINDOWS[zone]
    for center in centers:
        for size in widths:
            width = size*recipe.width
            peak = amplitude(fp, center, width, side, recipe.floor)
            for fraction in MARGINS:
                delta = peak*fraction
                if delta < max(0.06, recipe.earliest if zone == "Sol" else 0.18 if recipe.full else 0.):
                    continue
                yield dict(zone=zone, center_m=center, width_m=width, shift_m=side*delta)


class Target:
    def __init__(self, course, points):
        self.parent = points
        path = list(map(geo.xy, points))
        self.ts = [course.locate(q.real, q.imag)[1] for q in path]
        self.grid = geo.distances(path)
        self.normal = [1j*t for t in geo.tangents(path)]

    def shifted(self, moves):
        path = self.parent
        for g in moves:
            if not g["shift_m"]:
                continue
            j = min(range(len(self.ts)), key=lambda i: abs(self.ts[i]-g["center_m"]))
            path = direct.shift(path, self.grid, self.normal, self.grid[j], g["width_m"], g["shift_m"])
        return path


def rank(exe, motor, scenarios, target, grouped, base, recipe):
    examples = [dict(route=horizon.route(target.shifted(row["moves"]))) for row in grouped]
    if not examples:
        return []
    pred = rollout.predict(exe, motor, scenarios, examples)
    for i, row in enumerate(grouped):
        values = [r[i]["estimated_s"] for r in pred]
        row.update(estimated_s=values, score_s=mesh.score(values, base, recipe.caution))
    return sorted(grouped, key=lambda x:x["score_s"])


def select(exe, motor, scenarios, target, fp, recipe, base, log):
    beam = [dict(moves=[])]
    for zone in WINDOWS:
        pool = [dict(moves=[g]) for g in proposals(fp, zone, recipe)]
        if (zone != "Sol" or not recipe.earliest) and not recipe.full:
            pool.append(dict(moves=[dict(zone=zone, shift_m=0.)]))
        ordered = rank(exe, motor, scenarios, target, pool, base, recipe)
        log["per_zone"][zone] = ordered
        if not ordered:
            raise ValueError(f"No feasible trial in {zone}")
        different = []
        for g in ordered:
            candidate = g["moves"][0]
            if any(abs(q.get("center_m", 0)-candidate.get("center_m", 0))<15 and
                   abs(q["shift_m"]-candidate["shift_m"])<0.10 for q in different):
                continue
            different.append(candidate)
            if len(different)>=5:
                break
        combined = [dict(moves=r["moves"]+[g]) for g in different for r in beam]
        beam = rank(exe, motor, scenarios, target, combined, base, recipe)[:LIMIT]
    return beam


def build(manifest, tag, names):
    _, work = explore.setup(manifest, tag)
    scenarios = mesh.simulations(horizon.load(manifest.parent))
    fitted = rollout.load(manifest.parent)
    cached = {}
    with horizon.binary() as exe, rollout.binary() as fixed:
        for name in names:
            recipe = DESIGNS[name]
            key = recipe.parent
            if key not in cached:
                inputs = approach.context(manifest, work, key)
                source, course, engine, points, path, item = inputs
                if not item["eligible"]:
                    raise ValueError("Check prior eligible primary geometry")
                fp = approach.Footprint(course, points, path)
                fp.course = kerb.Target(course, compensate=True)
                target = Target(course, points)
                base = [r[0]["estimated_s"] for r in rollout.predict(exe, engine, scenarios,
                                                                       [dict(route=horizon.route(points))])]
                cached[key] = inputs, fp, target, base, ai_lap.load_lap(source)[1]
            (source, course, engine, _, _, item), fp, target, base, original = cached[key]
            log = dict(version=VERSION, parent=item, recipe=asdict(recipe), base=base, per_zone={}, selected=None,
                       trials=[])
            best = None
            try:
                log["trials"] = select(exe, engine, scenarios, target, fp, recipe, base, log)
            except ValueError as error:
                log["rejected"] = str(error)
            for trial in log["trials"]:
                try:
                    path = target.shifted(trial["moves"])
                    if path == target.parent:
                        raise ValueError("Unchanged parent")
                    path, overlap, where, shifts = fp.protect(path, recipe.floor, 0.)
                    ds = geo.distances(list(map(geo.xy, path)))[-1]
                    data = kerb.line_data(source, original, path, course, solver.Recipe(reserve=0., spacing=ds/len(path)),
                                          overlap, where, compensate=True)
                    if data["minimum_stripe_m"] >= -kerb.LIMIT:
                        raise ValueError("No extended reach on the final sampled geometry")
                    result = rollout.predict(exe, engine, scenarios, [dict(route=horizon.route(path))])
                    times = [r[0]["estimated_s"] for r in result]
                    value = mesh.score(times, base, recipe.caution)
                    trial.update(overlap_m=overlap, limiting_at_m=where, corrections=shifts, final_s=times,
                                 paint_m=data["minimum_stripe_m"], delta_s=value)
                    if best is None or value < log["selected"]["delta_s"]:
                        log["selected"] = trial
                        best = data
                except (ai_lap.McpError, ValueError) as error:
                    trial["rejected"] = str(error)
            if best is not None:
                log["check"] = density.forecast(fixed, fitted, engine, best["path"])
            campaign.freeze(work / "offline" / (name+".json"), log)
            if best is None:
                print(name, log.get("rejected", "No extended reach"), [x.get("rejected") for x in log["trials"][:2]])
                continue
            best["reach"] = dict(version=VERSION, parent=item, recipe=asdict(recipe), selected=log["selected"])
            generate.save(work / "lines" / (name+".json"), best)
            print("Forecast delta", log["selected"]["delta_s"])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", type=Path, default=explore.DEFAULT)
    parser.add_argument("--tag", default=explore.SERIES)
    parser.add_argument("names", nargs="+", choices=DESIGNS)
    args = parser.parse_args()
    build(args.manifest, args.tag, args.names)
