"""Mutate compact groups of script knots and score each whole route with controller models."""
import argparse
import bisect
import copy
import math
import random
from dataclasses import asdict, dataclass, replace
from pathlib import Path

from bench import ai as ai_lap
from . import approach, campaign, direct, explore, generate, geometry as geo, kerb, preview
from . import profile, rollout, solver, sparse, springs

VERSION = "interlagos-primary-evolve-1"
GATE = 27.0  # m fixed on each side of the timing line
FAMILY = 72  # local mutations per generation
GENERATIONS = 72  # generations per deterministic recipe
WIDTH = (22.0, 34.0, 48.0, 70.0, 96.0, 144.0)  # m support on each side
FREE_SPACE = 76.0  # m beyond each mutation before combining neighborhoods
MIN_STEP = 3.13  # m minimum consecutive spacing
MAX_STEP = 16.0  # m maximum spacing
MIN_CHANGE = 0.00015  # s to accept a predicted improvement
RECHECK = 9  # generations between full recalculations of preview exposure
ORIGINAL = "polish-protected"


@dataclass(frozen=True)
class Recipe:
    seed: int
    parent: str = ORIGINAL
    safety: float = 0.15  # m minimum projected wheel overlap
    scale: float = 1.0  # lateral change multiplier
    travel: float = 0.38  # fraction of longitudinal mutations
    robust: float = 0.45  # fraction of two shorter relaxation runs
    cap: float = 1.20  # m lateral extrapolation limit
    loose: bool = False  # allow extension over surveyed kerbs at generation time
    iterations: int = GENERATIONS


RECIPES = {
    "evolve-guard": Recipe(116),
    "evolve-edge": Recipe(177, "shoulder-inset", 0.13, 1.4, 0.27, 0.54, 1.45, True),
    "evolve-model": Recipe(238, ORIGINAL, 0.12, 1.5, 0.42, 0.02, 1.55, True),
    "evolve-shape": Recipe(299, "shoulder-opening", 0.07, 1.4, 0.12, 0.60, 1.60, True),
}


def scenarios(settings):
    return [settings, replace(settings, pre=40, post=7, split=1.0, radius=0.35),
            replace(settings, pre=16, post=8, split=0.99, radius=0.35, delay=0.18, response=0.265)]


def score(costs, ratio):
    return (1.0-ratio) * costs[0] + ratio * (0.6*costs[1] + 0.4*costs[2])


@dataclass
class Individual:
    position: list  # pairs of lateral offset and progress change in m
    path: list
    affected: tuple
    models: tuple = ()
    value: float = math.inf


class Search:
    def __init__(self, spec, course, parent, engine, footprint, settings):
        self.spec = spec
        self.original = parent
        self.engine = engine
        self.scenarios = scenarios(settings)
        self.rng = random.Random(spec.seed)
        self.xy = list(map(geo.xy, parent))
        self.z = [p["z"] for p in parent]
        self.ds = geo.distances(self.xy)
        self.dir = geo.tangents(self.xy)
        self.stations = sparse.stations(course, parent)
        target = kerb.Target(course) if spec.loose else course
        self.bounds = sparse.bands(target, self.stations, footprint)
        self.bounds = [(min(spec.cap, a), min(spec.cap, b)) for a, b in self.bounds]
        # Draw knots rather than metres. A dense corner gets more proposals.
        self.free = [i for i in range(len(parent)) if GATE+WIDTH[0] < self.ds[i] < self.ds[-1]-GATE-WIDTH[0]]
        self.start = Individual([(0., 0.)]*len(parent), parent, (0, len(parent)-1))
        self.recompute(self.start)

    def recompute(self, subject):
        self.base = rollout.route(subject.path, self.engine)

    def evaluate(self, exe, population):
        examples = []
        for child in population:
            raw = self.base.copy()
            a, b = child.affected
            for i in range(a, b+1):
                k = child.path[i]
                raw[4*i:4*i+3] = k["x"], k["y"], k["z"]
            examples.append(dict(route=raw))
        costs = rollout.predict(exe, self.engine, self.scenarios, examples)
        for i, subject in enumerate(population):
            subject.models = tuple(row[i]["estimated_s"] for row in costs)
            subject.value = score(subject.models, self.spec.robust)

    def mutate(self, parent, progress):
        i = self.rng.choice(self.free)
        center = self.ds[i]
        width = min(self.rng.choice(WIDTH), center-GATE, self.ds[-1]-center-GATE)
        idx = bisect.bisect_right(self.ds, center-width)
        end = bisect.bisect_left(self.ds, center+width) - 1
        sign = self.rng.choice((-1, 1))
        along = self.rng.random() < self.spec.travel
        amplitude = self.rng.uniform(0.18, 1.0) * (0.15 + 0.85*(1-progress)**1.25)
        amplitude *= sign * (min(4.0, 0.055*width) if along else min(0.6, 0.006*width) * self.spec.scale)
        differential = self.rng.random() < 0.21
        path, pos = parent.path[:], parent.position[:]
        for j in range(idx, end+1):
            t = (self.ds[j]-center)/width
            movement = amplitude * (1-t*t)**3 * (4*t if differential else 1)
            u, delta = pos[j]
            if along:
                delta = min(4.0, max(-4.0, delta+movement))
            else:
                low, high = self.bounds[j]
                u = max(-low, min(high, u+movement))
            pos[j] = u, delta
            s = self.ds[j]+delta
            z = self.z[j] if not delta else geo.interpolate(self.ds, self.z, s)
            xy = self.xy[j] if not delta else geo.cubic(self.ds, self.xy, self.dir, s)
            xy += 1j * self.dir[j] * u
            path[j] = dict(x=round(xy.real, 3), y=round(xy.imag, 3), z=round(z, 3))
        if path[idx:end+1] == parent.path[idx:end+1]:
            return None
        for j in range(idx-1, end+1):
            length = abs(geo.xy(path[j+1]) - geo.xy(path[j]))
            if not MIN_STEP < length <= MAX_STEP:
                return None
        return Individual(pos, path, (idx, end))

    def merge(self, parent, winners):
        selected, output = [], []
        pos, path = parent.position[:], parent.path[:]
        for winner in winners:
            a, b = winner.affected
            if any(not (self.ds[b]+FREE_SPACE < self.ds[i] or self.ds[j]+FREE_SPACE < self.ds[a])
                   for i, j in selected):
                continue
            selected.append((a, b))
            pos[a:b+1], path[a:b+1] = winner.position[a:b+1], winner.path[a:b+1]
            if len(selected) > 1:
                output.append(Individual(pos[:], path[:], (min(i for i, _ in selected), max(j for _, j in selected))))
        return output

    def optimize(self, exe):
        parent = self.start
        self.evaluate(exe, [parent])
        records, visits, checkpoints = [], 0, []
        for generation in range(self.spec.iterations):
            proposals = []
            for _ in range(FAMILY*6):
                child = self.mutate(parent, generation/self.spec.iterations)
                if child is not None:
                    proposals.append(child)
                if len(proposals) == FAMILY:
                    break
            self.evaluate(exe, proposals)
            winners = sorted((child for child in proposals if child.value < parent.value - MIN_CHANGE),
                             key=lambda child: child.value)
            merged = self.merge(parent, winners)
            if merged:
                self.evaluate(exe, merged)
            visits += len(proposals) + len(merged)
            next_one = min([parent, *winners, *merged], key=lambda child: child.value)
            step = dict(generation=generation, before=parent.value, after=next_one.value,
                        tested=len(proposals)+len(merged), improving=len(winners), models=list(next_one.models))
            if next_one is not parent:
                step["changes"] = [[i, *b] for i, (a, b) in enumerate(zip(parent.position, next_one.position)) if a != b]
            records.append(step)
            parent = replace(next_one)
            start, end = parent.affected
            for i in range(start, end+1):
                node = parent.path[i]
                self.base[4*i:4*i+3] = node["x"], node["y"], node["z"]
            if (generation+1) % RECHECK == 0 or generation+1 == self.spec.iterations:
                self.recompute(parent)
                self.evaluate(exe, [parent])
                step["checked"] = parent.value
                checkpoints.append((parent.value, generation, parent))
        return sorted(checkpoints), dict(visits=visits, initial=self.start.value, generations=records)

def build(manifest, tag, name):
    _, work = explore.setup(manifest, tag)
    spec = RECIPES[name]
    folder = manifest.parent / "primary-polish" if spec.parent == ORIGINAL else work
    source, course, engine, points, path, parent = approach.context(manifest, folder, spec.parent)
    if not parent["eligible"]:
        raise ValueError("Evolution needs a measured eligible parent")
    original = ai_lap.load_lap(source)[1]
    settings = rollout.load(manifest.parent)
    fp = approach.Footprint(course, points, path)
    restricted = copy.copy(fp)
    restricted.course = kerb.Target(course)
    search = Search(spec, course, points, engine, fp, settings)
    best = None
    with rollout.binary() as exe:
        checkpoints, log = search.optimize(exe)
        print(f"{name} {log['visits']} forecasts. From {log['initial']:.4f} s to {checkpoints[0][0]:.4f} s")
        log.update(version=VERSION, parent=parent, recipe=asdict(spec),
                   scenarios=[asdict(p) for p in search.scenarios], checkpoints=[], selected=None)
        for value, iteration, step in checkpoints:
            item = dict(predicted_s=value, iteration=iteration)
            log["checkpoints"].append(item)
            try:
                new, overlap, where, shifts = restricted.protect(step.path, spec.safety, 0.0)
                dist = geo.distances(list(map(geo.xy, new)))[-1]
                data = kerb.line_data(source, original, new, course, solver.Recipe(spacing=dist/len(new)), overlap, where)
                forecast = rollout.predict(exe, engine, search.scenarios, [dict(route=rollout.route(new, engine))])
                cost = score([v[0]["estimated_s"] for v in forecast], spec.robust)
                item.update(cost=cost, support_m=overlap, limiting_at_m=where, shifts=shifts, models=[v[0] for v in forecast],
                            static=asdict(direct.forecast(new, engine)), relaxed=springs.compare(new, engine),
                            preview=preview.describe(course, engine, new, profile.Profile(course, path)))
                if best is None or cost < log["selected"]["cost"]:
                    log["selected"] = item
                    best = data
            except (ai_lap.McpError, ValueError) as error:
                item["rejected"] = str(error)
    campaign.freeze(work / "offline" / (name + ".json"), log)
    if best is not None:
        best["evolution"] = dict(version=VERSION, parent=parent, recipe=asdict(spec), selected=log["selected"])
        generate.save(work / "lines" / (name + ".json"), best)
        entry = log["selected"]
        print(f"Generation {entry['iteration']} adjusted score {entry['cost']:.4f} s. Support {entry['support_m']:.3f} m")
    else:
        print("No checkpoint passed the preflight checks")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", type=Path, default=explore.DEFAULT)
    parser.add_argument("--tag", default=explore.SERIES)
    parser.add_argument("names", nargs="+", choices=RECIPES)
    args = parser.parse_args()
    for key in args.names:
        build(args.manifest, args.tag, key)
