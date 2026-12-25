"""Search separated sectors of one primary geometry, then drive diverse combinations."""
import argparse
import math
import random
from collections import Counter
from dataclasses import asdict, dataclass, replace
from pathlib import Path

from bench import ai as ai_lap
from . import approach, bench, campaign, explore, generate, geometry as geo
from . import horizon, kerb, mesh, rollout, solver

VERSION = "interlagos-primary-sectors-1"
PARENT = "grip-flow"  # rolling screen with no soft wheel readings
SEED = 39587  # random seed for offline variation
BATCH = 40  # children per sector per generation
GENERATIONS = 48  # offline differential search steps
KEEP = 24  # geometries kept per sector
SUPPORT = 0.145  # m minimum translated supporting tyre overlap
CAP = 1.95  # m maximum lateral perturbation
SLIDE = 6.8  # m maximum shift along the parent
WIDTHS = (23, 36, 52, 73, 91, 128, 180)  # m half-widths of the compact displacement
TANGENT = 0.070  # relative weight on longitudinal moves in the diversity metric
RADII = (0.32, 0.22, 0.14, 0.08, 0.04, 0.012, 0.002)  # m RMS separations
PROBES = 10  # different live combinations to prepare
MAX_TRIES = 42  # rejected moves before starting over from the unchanged parent
# label, first and last fixed station, clock start and end in m along the dashboard.
# Alternating groups keep each timing interval in the gap between the other edits.
ZONES = (
    ("Senna", 57, 452, 41, 558),
    ("Sol", 452, 855, 405, 1165),
    ("Lake", 1110, 1745, 1075, 1820),
    ("Ferradura", 1775, 2155, 1750, 2190),
    ("Pinheirinho", 2155, 2575, 2095, 2600),
    ("Bico", 2575, 2818, 2530, 2895),
    ("Mergulho", 2818, 3075, 2795, 3114),
    ("Juncao", 3075, 3770, 3025, 4143),
)


@dataclass(frozen=True)
class Sector:
    name: str
    left: int
    right: int
    start: int
    end: int

    def times(self, prediction):
        trace = prediction["samples"]
        return trace[self.end][0] - trace[self.start][0]


def segments(stations):
    def locate(s):
        return min(range(len(stations)), key=lambda i: abs(stations[i]-s))

    spans = [Sector(zone[0], *map(locate, zone[1:])) for zone in ZONES]
    for i, current in enumerate(spans):
        if not (0 < current.start <= current.left < current.right <= current.end < len(stations)
                and current.right - current.left >= 8):
            raise ValueError(f"Check projected knots for {current.name}")
        if i and spans[i-1].right > current.left:
            raise ValueError("Overlapping movable vertices")
        if i > 1 and (spans[i-2].right > current.start or current.left < spans[i-2].end):
            raise ValueError("Overlapping simultaneous simulations")
    return spans


@dataclass
class Arc:
    nodes: list
    cost: float = 0.
    predicted: tuple = ()
    generation: int = 0

    def record(self):
        return dict(score_s=self.cost, differences_s=self.predicted, generation=self.generation,
                    transforms=[[p.s, p.offset] for p in self.nodes[1:-1]])


def distance(a, b):
    """Mean squared transverse movement plus scaled phase movement in square metres."""
    return sum((p.offset-q.offset)**2+(TANGENT*(p.s-q.s))**2
               for p, q in zip(a.nodes[1:-1], b.nodes[1:-1], strict=True)) / (len(a.nodes)-2)


def distinct(pool, count, radii=RADII):
    """Fill the shortlist with different shapes, reducing separation as necessary."""
    ordered = sorted(pool, key=lambda a: a.cost)
    chosen = []
    left = ordered
    for radius in radii:
        following = []
        for ex in left:
            if all(distance(ex, other) >= radius*radius for other in chosen):
                chosen.append(ex)
                if len(chosen) == count:
                    return chosen
            else:
                following.append(ex)
        left = following
    return chosen


def join(nodes, arcs):
    points = [node.xyz for node in nodes]
    prev = 0
    for zone, arc in sorted(arcs.items(), key=lambda pair: pair[0].left):
        if (zone.left < prev or len(arc.nodes) != zone.right-zone.left+1
                or arc.nodes[0] != nodes[zone.left] or arc.nodes[-1] != nodes[zone.right]):
            raise ValueError("Changed anchor or incompatible sectors")
        points[zone.left+1:zone.right] = [p.xyz for p in arc.nodes[1:-1]]
        prev = zone.right
    return points


def displace(nodes, kernel, dy, ds, interpolate):
    out = [nodes[0]]
    for p, h in zip(nodes[1:-1], kernel, strict=True):
        if not h:
            out.append(p)
            continue
        moved = p.s+ds*h
        offset = p.offset+dy*h
        if not nodes[0].s < moved < nodes[-1].s or abs(offset) > CAP:
            return []
        out.append(interpolate(moved, offset))
    out.append(nodes[-1])
    return out


class Population:
    def __init__(self, base, span, seed):
        self.base = base
        self.span = span
        self.rng = random.Random(seed)
        self.initial = Arc(base.start.nodes[span.left:span.right+1])
        self.elite = [self.initial]
        self.stats = Counter()
        self.lineage = []

    def perturb(self, generation):
        rng = self.rng
        f = (generation-1)/GENERATIONS
        for _ in range(MAX_TRIES):
            t = rng.random()
            if t < 0.15:
                parent = self.initial
            elif t < 0.44:
                parent = self.elite[0]
            else:
                parent = self.elite[int(len(self.elite)*rng.random()**1.65)]
            initial = self.initial.nodes
            nodes = parent.nodes
            j = rng.randrange(1, len(nodes)-1)
            center = nodes[j].s
            width = min(rng.choice(WIDTHS), center-nodes[0].s, nodes[-1].s-center)
            if width < 15:
                continue
            # Odd pulses move the turn-in and exit to opposite sides of the parent.
            odd = rng.random() < 0.28
            xs = [(p.s-center)/width for p in nodes[1:-1]]
            kernel = [(1-x*x)**3*(4*x if odd else 1.) if abs(x)<1. else 0. for x in xs]
            scale = (1-0.8*f)*rng.uniform(0.12, 1.)
            roll = rng.random()
            dy = scale*rng.choice((-1, 1))*min(1.05, 0.009*width) if roll < 0.76 else 0.
            ds = scale*rng.choice((-1, 1))*min(6.6, 0.10*width) if roll > 0.60 else 0.
            moved = displace(nodes, kernel, dy, ds, self.base.node)
            if not moved or any(abs(p.s-q.s) > SLIDE for p, q in zip(moved, initial, strict=True)):
                self.stats["amplitude"] += 1
                continue
            problem = self.base.allowed(moved)
            if problem or all(p.xyz == q.xyz for p, q in zip(moved, nodes, strict=True)):
                self.stats[problem or "same"] += 1
                continue
            return Arc(moved, generation=generation)
        self.stats["unchanged"] += 1
        return Arc(self.initial.nodes, generation=generation)

    def update(self, children):
        candidates = [*self.elite, *children]
        # Wider early niches protect alternative approaches from a single optimistic model.
        self.elite = distinct(candidates, KEEP, RADII[1:] if children[0].generation < 30 else RADII[2:])
        first = self.elite[0]
        self.lineage.append(dict(generation=children[0].generation, best=first.cost,
                                 worst=max(c.cost for c in children), count=len(self.elite)))


def assess(exe, motor, base, population, step, reference):
    children = {p.span: [p.perturb(step) for _ in range(BATCH)] for p in population}
    routes = []
    for j in range(BATCH):
        points = join(base.start.nodes, {span: items[j] for span, items in children.items()})
        routes.append(dict(route=horizon.route(points)))
    predictions = rollout.predict(exe, motor, base.parameters, routes, rollout.TRACE)
    for p in population:
        span = p.span
        for j, arc in enumerate(children[span]):
            delta = [span.times(model[j])-span.times(ref[0])
                     for model, ref in zip(predictions, reference, strict=True)]
            # Reduce the influence of a gain that only appears in a single scenario.
            expected = 0.36*delta[0]+0.24*delta[1]+0.20*delta[2]+0.20*delta[3]
            arc.cost = 0.73*expected + 0.27*max(delta)
            arc.predicted = tuple(delta)
        p.update(children[span])

class Study:
    def __init__(self, manifest, tag, parent=PARENT):
        _, self.work = explore.setup(manifest, tag)
        self.source, self.course, self.engine, self.points, path, self.info = approach.context(
            manifest, self.work, parent)
        if not self.info["eligible"]:
            raise ValueError("Check primary source eligibility")
        self.original = ai_lap.load_lap(self.source)[1]
        self.fp = approach.Footprint(self.course, self.points, path)
        self.settings = horizon.load(manifest.parent)
        self.base = mesh.Mesh(mesh.Recipe(SEED, parent, cap=CAP, support=SUPPORT), self.course,
                              self.points, self.fp, self.settings)
        self.base.parameters.append(replace(self.settings, fps=48))
        self.spans = segments([self.course.locate(x.real, x.imag)[1] for x in self.base.position])

    def script(self, arcs):
        pts = join(self.base.start.nodes, arcs)
        margin, where, _ = self.fp.worst(pts)
        if margin < SUPPORT-0.009:
            raise ValueError("Translated wheel support below the sector reserve")
        length = geo.distances(list(map(geo.xy, pts)))[-1]
        return kerb.line_data(self.source, self.original, pts, self.course,
                              solver.Recipe(reserve=0., spacing=length/len(pts)), margin, where, mesh=True)

    def decode(self, zone, sample):
        begin = self.base.start.nodes[zone.left:zone.right+1]
        body = [self.base.node(s, off) if s != p.s or off != 0. else p
                for p, (s, off) in zip(begin[1:-1], sample["transforms"], strict=True)]
        return Arc([begin[0], *body, begin[-1]], sample["score_s"],
                   tuple(sample["differences_s"]), sample["generation"])

    def search(self, exe):
        populations = [Population(self.base, s, SEED+j*673) for j, s in enumerate(self.spans)]
        ref = rollout.predict(exe, self.engine, self.base.parameters,
                              [dict(route=horizon.route(self.points))], rollout.TRACE)
        for t in range(1, GENERATIONS+1):
            for batch in (populations[::2], populations[1::2]):
                assess(exe, self.engine, self.base, batch, t, ref)
            if t % 8 == 0:
                print(t, *(round(p.elite[0].cost, 3) for p in populations))
        records = []
        for population in populations:
            s = population.span
            record = dict(zone=asdict(s), steps=population.lineage, rejects=dict(population.stats),
                          bank=[], rejected=[])
            for arc in population.elite:
                if arc.generation == 0:
                    continue
                try:
                    line = self.script({s: arc})
                except (ai_lap.McpError, ValueError) as err:
                    record["rejected"].append(dict(arc=arc.record(), reason=str(err)))
                    continue
                reconstructed = self.decode(s, arc.record())
                if [p.xyz for p in reconstructed.nodes] != [p.xyz for p in arc.nodes]:
                    raise ValueError("Failed to reconstruct a sector")
                record["bank"].append(dict(**arc.record(), margin_m=line["kerb_target"]["overlap_m"],
                                           paint_m=line["minimum_stripe_m"]))
            if not record["bank"]:
                raise ValueError("No selectable shape in "+s.name)
            print(s.name, len(record["bank"]), "verified arcs")
            records.append(record)
        return dict(version=VERSION, parent=self.info, seed=SEED, trials=2*GENERATIONS*BATCH,
                    scenarios=[asdict(x) for x in self.base.parameters],
                    baseline_s=[r[0]["estimated_s"] for r in ref], sectors=records)

    def drive_set(self, exe, bank, choices, names):
        cases = []
        for combination in choices:
            controls = {span: self.decode(span, record["bank"][j])
                        for span, record, j in zip(self.spans, bank["sectors"], combination, strict=True)
                        if j is not None}
            cases.append(self.script(controls))
        models = rollout.predict(exe, self.engine, self.base.parameters,
                                 [dict(route=horizon.route(c["path"])) for c in cases])
        for i, (indices, line, name) in enumerate(zip(choices, cases, names, strict=True)):
            forecast = [m[i]["estimated_s"] for m in models]
            line["sectors"] = dict(version=VERSION, parent=self.info, selections=indices,
                                   model_s=forecast, baseline_s=bank["baseline_s"])
            generate.save(self.work / "lines" / (name+".json"), line)
            print(name, *(round(v-b, 3) for v, b in zip(forecast, bank["baseline_s"], strict=True)))

    def build(self):
        path = self.work / "offline" / "scout-library.json"
        with horizon.binary() as exe:
            if path.exists():
                bank = bench.read(path)
                if (bank["version"] != VERSION or bank["parent"] != self.info
                        or bank["scenarios"] != [asdict(x) for x in self.base.parameters]
                        or [s["zone"] for s in bank["sectors"]] != [asdict(z) for z in self.spans]):
                    raise ValueError("Check sector library version, parent and predictors")
            else:
                bank = self.search(exe)
                campaign.freeze(path, bank)
            rng = random.Random(SEED+8017)
            columns = []
            for sector in bank["sectors"]:
                if len(sector["bank"]) < PROBES:
                    raise ValueError("Insufficient diversity")
                draw = list(range(1, PROBES))
                rng.shuffle(draw)
                columns.append([0]+draw)
            choices = list(map(list, zip(*columns, strict=True)))
            names = [f"scout-{i:02d}" for i in range(1, len(choices)+1)]
            self.drive_set(exe, bank, choices, names)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", type=Path, default=explore.DEFAULT)
    parser.add_argument("--tag", default=explore.SERIES)
    args = parser.parse_args()
    Study(args.manifest, args.tag).build()
