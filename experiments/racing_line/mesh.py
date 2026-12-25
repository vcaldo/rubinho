"""Search over knot counts, locations and smooth lateral changes on one measured primary line."""
import argparse
import bisect
import math
import random
from collections import Counter
from dataclasses import asdict, dataclass, replace
from pathlib import Path

from bench import ai as ai_lap
from . import approach, campaign, density, explore, generate, geometry as geo, horizon
from . import kerb, limits, rollout, solver

VERSION = "interlagos-primary-grid-1"
GATE = 31.0  # m fixed on each side of the timing line
SAMPLE_STEP = 1.65  # m between preliminary checks, full verification stays below 1 m
MIN_STEP = 3.18  # m minimum chord above thinning threshold
PER_BATCH = 56  # proposed geometries per round
ROUND_COUNT = 72  # total mutation rounds
SNAPSHOT = 12  # rounds between full verification candidates
REDUCTION = 0.001  # s minimum predicted reduction in robust cost
WAVELET = (20., 33., 43., 64., 80., 110., 156.)  # m on each side of a smooth displacement
GAP = 80.  # m between independently proposed edits for recombination
BRANCH = 12.0  # m protected around small projection jumps at a map branch
RETRY = 12  # maximum attempts per desired child before evaluating a smaller batch


@dataclass(frozen=True)
class Recipe:
    seed: int
    parent: str = "join-safe"
    lateral: float = 0.5  # probability of a transverse move
    cap: float = 1.3  # m maximum local displacement
    max_gap: float = 23.90  # m longest new chord
    support: float = 0.16  # m minimum projected overlap
    caution: float = 0.25  # fraction of adverse change across simulation scenarios
    sizes: tuple = (1, 2, 3, 5, 8, 12, 16)  # parent intervals to either side
    amplitude: float = 1.0  # multiplier on nominal lateral scales
    iterations: int = ROUND_COUNT


DESIGNS = {
    "mesh-count": Recipe(703, lateral=0.0),
    "mesh-line": Recipe(712, lateral=0.70, max_gap=16.0),
    "mesh-both": Recipe(790),
    "mesh-turn": Recipe(822, "coupled-turn", 0.56, support=0.10, amplitude=1.6),
    "mesh-flow": Recipe(864, "join-flow", 0.36, support=0.10),
    "mesh-hard": Recipe(932, "grip-entry", 0.50, support=0.15),
    "mesh-early": Recipe(970, "grip-inset", 0.49, support=0.15),
    "mesh-sweep": Recipe(1011, "grip-entry-wide", 0.69, support=0.21, amplitude=1.35),
}


def simulations(p):
    return [p, replace(p, fps=32, width=0.37, threshold=1.0, response=0.28, loss=0.10, rise=0.19),
            replace(p, fps=29, width=0.34, feedback=1.15, threshold=0.985, response=0.33, look=1.5)]


def score(models, before, caution):
    delta = [v-u for u, v in zip(before, models, strict=True)]
    center = 0.50*delta[0]+0.30*delta[1]+0.20*delta[2]
    return (1-caution)*center+caution*max(delta)


@dataclass(frozen=True)
class Node:
    s: float  # m along the original closed polygon
    offset: float  # m from the spline to the left
    xyz: dict
    xy: complex


@dataclass
class Proposal:
    nodes: list
    affected: tuple
    models: tuple = ()
    score: float = math.inf

    def path(self):
        return [v.xyz for v in self.nodes]


def sample(nodes, u):
    """Piecewise linear interpolation of existing offsets when a knot is replaced."""
    for a, b in zip(nodes, nodes[1:]):
        if a.s <= u <= b.s:
            return a.offset+(b.offset-a.offset)*(u-a.s)/(b.s-a.s)
    raise ValueError("Offset extrapolation")


class Mesh:
    def __init__(self, spec, course, points, fp, settings):
        self.spec = spec
        self.rng = random.Random(spec.seed)
        self.position = list(map(geo.xy, points))
        self.tangent = density.derivatives(self.position)
        self.normals = [1j*v/abs(v) for v in self.tangent]
        self.z = [p["z"] for p in points]
        self.grid = geo.distances(self.position)
        self.limit = self.grid[-1]-GATE
        self.start = Proposal([Node(s, 0., p, xy) for s, p, xy in zip(self.grid, points, self.position)],
                              (0., self.grid[-1]))
        self.parameters = simulations(settings)
        self.stats = Counter()
        self.bounds(course, fp)

    def bounds(self, course, fp):
        # Associate limits from the parent chords and every measured frame with the same curvilinear axis.
        terrain = kerb.Target(course)
        self.guards, self.locations = [], []
        nodes = self.start.nodes
        for a, b in zip(nodes, nodes[1:]):
            length = b.s-a.s
            n = math.ceil(length/SAMPLE_STEP)
            normal = 1j*(b.xy-a.xy)/length
            for j in range(n):
                s = a.s + length*j/n
                xy = a.xy+(b.xy-a.xy)*(j/n)
                i, where = course.locate(xy.real, xy.imag)
                x, y, u, v, _ = course.sections[i]
                side = int(geo.dot(xy-complex(x+u, y+v)*0.5, complex(u-x, v-y)) >= 0)
                reach = terrain.clearance(xy.real, xy.imag, i)
                if reach is None:
                    reach = limits.pit_clearance(course, xy.real, xy.imag, i)
                if reach is None:
                    raise ValueError("No map margin for existing polygon")
                pair = [self.spec.cap, self.spec.cap]
                pair[side] = min(self.spec.cap, max(0.001, reach-0.017))
                self.guards.append((s, xy, normal, pair))
                self.locations.append(where)
        self.distance = [g[0] for g in self.guards]
        # A nearby pit branch can change the nearest projected segment by a few metres.
        # Freeze the ambiguous neighborhood and keep chord ordering separate from station ordering.
        for j, (a, b) in enumerate(zip(self.locations, self.locations[1:])):
            if a-b > BRANCH:
                raise ValueError("Local station order crosses the gate")
            if a > b:
                for s, _, _, pair in self.guards:
                    if self.distance[j]-BRANCH <= s <= self.distance[j+1]+BRANCH:
                        pair[:] = [1e-8, 1e-8]
        indices = sorted(range(len(self.locations)), key=self.locations.__getitem__)
        positions = [self.locations[i] for i in indices]
        for bound, _ in fp.bounds:
            j = bisect.bisect_left(positions, bound.s)
            i = int(bound.side > 0)
            for k in (j-1, j):
                if 0 <= k < len(self.guards):
                    limits_here = self.guards[indices[k]][3]
                    limits_here[i] = min(limits_here[i], max(0.001, bound.overlap-self.spec.support))

    def allowed(self, nodes):
        # Compare changed chords with a local projection of wheel and terrain clearances.
        j = bisect.bisect_left(self.distance, nodes[0].s)
        for a, b in zip(nodes, nodes[1:]):
            if not MIN_STEP < abs(b.xy-a.xy) <= self.spec.max_gap:
                return "length"
            if b.s <= a.s:
                return "direction"
            while j < len(self.guards) and self.distance[j] < b.s:
                s, xy, normal, (lo, hi) = self.guards[j]
                q = a.xy+(b.xy-a.xy)*((s-a.s)/(b.s-a.s))
                lateral = geo.dot(q-xy, normal)
                if not -lo <= lateral <= hi:
                    return "band"
                j += 1
        return None

    def node(self, s, offset):
        q = geo.cubic(self.grid, self.position, self.tangent, s)
        normal = geo.interpolate(self.grid, self.normals, s)
        p = q+normal*(offset/abs(normal))
        z = geo.interpolate(self.grid, self.z, s)
        xyz = dict(x=round(p.real, 3), y=round(p.imag, 3), z=round(z, 3))
        return Node(s, offset, xyz, geo.xy(xyz))

    def lateral(self, nodes, i, fraction):
        center = nodes[i].s
        w = min(self.rng.choice(WAVELET), center-GATE, self.limit-center)
        scale = (0.18+0.82*(1-fraction)) * min(0.6, 0.0065*w)*self.spec.amplitude
        a = scale*self.rng.uniform(0.16, 1.)*self.rng.choice((-1, 1))
        tilt = self.rng.random()<0.20
        start, end = i-1, i+1
        while start>0 and nodes[start].s>center-w:
            start -= 1
        while end+1<len(nodes) and nodes[end].s<center+w:
            end += 1
        segment = [nodes[start]]
        for k in range(start+1, end):
            p = nodes[k]
            t = (p.s-center)/w
            shift = a*(1.-t*t)**3*(4*t if tilt else 1.)
            segment.append(self.node(p.s, p.offset+shift))
        segment.append(nodes[end])
        return start, end, segment

    def redistribute(self, nodes, i, fraction):
        width = self.rng.choice(self.spec.sizes)
        lo = max(0, i-width)
        hi = min(len(nodes)-1, i+width)
        while lo<i and nodes[lo].s<GATE:
            lo += 1
        while hi>i and nodes[hi].s>self.limit:
            hi -= 1
        if lo>=i or hi<=i:
            return None
        a, b = nodes[lo], nodes[hi]
        lower = max(1, math.ceil((b.s-a.s)/self.spec.max_gap))
        upper = max(lower, math.floor((b.s-a.s)/(MIN_STEP+0.04)))
        delta = self.rng.choice((-2, -1, -1, 0, 0, 1, 1, 2))
        n = max(lower, min(upper, hi-lo+delta))
        u = self.rng.uniform(-0.49, 0.49)*(1.-0.65*fraction)
        v = self.rng.uniform(-0.27, 0.27)*(1.-0.65*fraction)
        original = nodes[lo:hi+1]
        segment = [a]
        for j in range(1, n):
            t = j/n
            ratio = t + (u*math.sin(math.pi*t)+0.5*v*math.sin(2*math.pi*t))/math.pi
            s = a.s+(b.s-a.s)*ratio
            segment.append(self.node(s, sample(original, s)))
        segment.append(b)
        return lo, hi, segment

    def mutate(self, parent, fraction):
        nodes = parent.nodes
        i = self.rng.randrange(1, len(nodes)-1)
        if not GATE+2. < nodes[i].s < self.limit-2.:
            self.stats["placement"] += 1
            return None
        if self.rng.random()<self.spec.lateral:
            trial = self.lateral(nodes, i, fraction)
        else:
            trial = self.redistribute(nodes, i, fraction)
        if trial is None:
            self.stats["end"] += 1
            return None
        a, b, sub = trial
        reason = self.allowed(sub)
        if reason or sub==nodes[a:b+1]:
            self.stats[reason or "same"] += 1
            return None
        return Proposal(nodes[:a]+sub+nodes[b+1:], (nodes[a].s, nodes[b].s))

    def evaluate(self, exe, engine, population):
        if not population:
            return
        examples = [dict(route=horizon.route(child.path())) for child in population]
        results = rollout.predict(exe, engine, self.parameters, examples)
        for j, child in enumerate(population):
            child.models = tuple(row[j]["estimated_s"] for row in results)
            child.score = score(child.models, self.start.models, self.spec.caution)

    def merge(self, parent, ranked):
        ranges, combined = [], []
        current = parent.nodes[:]
        for child in ranked:
            a, b = child.affected
            if any(not (b+GAP<lo or hi+GAP<a) for lo, hi in ranges):
                continue
            current = ([k for k in current if k.s<a]+[k for k in child.nodes if a<=k.s<=b]
                       + [k for k in current if k.s>b])
            ranges.append((a, b))
            if len(ranges)>1:
                combined.append(Proposal(current, (min(x for x, _ in ranges), max(y for _, y in ranges))))
        return combined

    def optimize(self, exe, engine):
        parent = self.start
        self.evaluate(exe, engine, [parent])
        snapshots, rounds = [], []
        tested = 0
        for generation in range(self.spec.iterations):
            choices = []
            for _ in range(PER_BATCH*RETRY):
                child = self.mutate(parent, generation/self.spec.iterations)
                if child:
                    choices.append(child)
                if len(choices)==PER_BATCH:
                    break
            self.evaluate(exe, engine, choices)
            better = sorted((p for p in choices if p.score<parent.score-REDUCTION), key=lambda x:x.score)
            groups = self.merge(parent, better)
            self.evaluate(exe, engine, groups)
            tested += len(choices)+len(groups)
            winner = min([parent, *better, *groups], key=lambda x:x.score)
            step = dict(generation=generation+1, tested=len(choices)+len(groups), improved=len(better),
                        models=list(winner.models), predicted_delta_s=winner.score, vertices=len(winner.nodes))
            if winner is not parent:
                step["range_m"] = list(winner.affected)
                step["add"] = [[k.s, k.offset] for k in winner.nodes if
                               winner.affected[0]<k.s<winner.affected[1]]
            parent = winner
            rounds.append(step)
            if (generation+1)%SNAPSHOT==0 or generation+1==self.spec.iterations:
                snapshots.append((generation+1, parent))
                print(generation+1, len(parent.nodes), round(parent.score, 4), [round(t, 3) for t in parent.models])
        return snapshots, dict(rounds=rounds, tested=tested, rejected=dict(self.stats), initial=list(self.start.models))


def build(manifest, tag, name):
    _, work = explore.setup(manifest, tag)
    spec = DESIGNS[name]
    source, course, engine, parent, path, info = approach.context(manifest, work, spec.parent)
    if not info["eligible"]:
        raise ValueError("An eligible primary screen is required")
    original = ai_lap.load_lap(source)[1]
    fp = approach.Footprint(course, parent, path)
    search = Mesh(spec, course, parent, fp, horizon.load(manifest.parent))
    fp.course = kerb.Target(course)
    log = dict(version=VERSION, parent=info, spec=asdict(spec), scenarios=[asdict(p) for p in search.parameters],
               trials=[], selected=None)
    best = None
    with horizon.binary() as exe, rollout.binary() as fixed:
        snapshots, progress = search.optimize(exe, engine)
        log.update(progress)
        first = density.forecast(fixed, rollout.load(manifest.parent), engine, parent)
        log["fixed"] = first
        for generation, subject in snapshots:
            entry = dict(generation=generation)
            log["trials"].append(entry)
            try:
                points, overlap, where, shifts = fp.protect(subject.path(), spec.support, 0.0)
                length = geo.distances(list(map(geo.xy, points)))[-1]
                data = kerb.line_data(source, original, points, course,
                                      solver.Recipe(reserve=0., spacing=length/len(points)), overlap, where, mesh=True)
                entry.update(overlap_m=overlap, limiting_at_m=where, shifts=shifts)
                models = rollout.predict(exe, engine, search.parameters, [dict(route=horizon.route(points))])
                times = [r[0]["estimated_s"] for r in models]
                horizon_score = score(times, search.start.models, spec.caution)
                other = density.forecast(fixed, rollout.load(manifest.parent), engine, points)
                value = 0.84*horizon_score+0.16*(other["cost"]-first["cost"])
                entry.update(models=times, horizon_s=horizon_score, fixed=other, delta_s=value,
                             added=[r[0]["knots"]-len(points) for r in models], knots=len(points))
                if best is None or value < log["selected"]["delta_s"]:
                    best = data
                    log["selected"] = entry
            except (ai_lap.McpError, ValueError) as error:
                entry["rejected"] = str(error)
    campaign.freeze(work / "offline" / (name+".json"), log)
    if best is None:
        print(name, "rejected", [r["rejected"] for r in log["trials"]])
        return
    best["grid"] = dict(version=VERSION, parent=info, spec=asdict(spec), selected=log["selected"])
    generate.save(work / "lines" / (name+".json"), best)
    print("Selected", log["selected"]["generation"], round(log["selected"]["delta_s"], 3))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", type=Path, default=explore.DEFAULT)
    parser.add_argument("--tag", default=explore.SERIES)
    parser.add_argument("names", nargs="+", choices=DESIGNS)
    args = parser.parse_args()
    for key in args.names:
        print("Searching", key)
        build(args.manifest, args.tag, key)
