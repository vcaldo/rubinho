"""Directly optimize the submitted vertices against two discrete turn estimates."""
import argparse
import bisect
import math
from dataclasses import asdict, dataclass
from pathlib import Path

from bench import ai as ai_lap
from . import approach, campaign, explore, generate, geometry as geo, headroom, horizon
from . import kerb, mesh, pace, planning, rollout, solver

VERSION = "interlagos-primary-chord-1"
TRUST = 1.65  # m maximum lateral change from a measured parent
PAD = 0.018  # m minimum initial one-sided freedom except at the fixed gate
STEPS = 33  # damped steps per log barrier
WEIGHTS = (0.00055, 0.00012, 0.000033, 0.000008, 0.000002)  # s barrier weights
SCALES = (1., 0.84, 0.65, 0.45)  # fractions of optimized lateral movement
EDGE_WIDTH = 0.48  # fraction of a parent interval to include for the local bound


@dataclass(frozen=True)
class Recipe:
    parent: str = "grip-flow"
    mix: float = 0.8  # weight of longer chord if it lowers the magnitude of curvature
    smooth: float = 0.06  # s per squared change in vertex angle
    grace: float = 0.14  # m translated wheel reserve
    response: float = 0.30  # fractional speed error for a full-g throttle request
    force: float = 1.06  # actual grip in g, separate from the AI's planned grip
    braking: float = 0.98  # g available while slowing down
    coupling: float = 0.97  # fraction of the planner's modeled brake load
    engine: float = 1.065  # multiplier on the analytic engine approximation
    bending: float = 1.25  # s m per integrated curvature squared
    stroke: float = TRUST  # m maximum lateral freedom
    both: bool = False  # use the longer chord unconditionally


DESIGNS = {
    "chord-short": Recipe(mix=0.),
    "chord-equal": Recipe(mix=0.50),
    "chord-long": Recipe(mix=1.0),
    "chord-flex": Recipe(smooth=0.0, mix=1., force=1.22, bending=0.5),
    "chord-angle": Recipe(smooth=0.62, mix=0.92, grace=0.15),
    "chord-forward": Recipe(mix=0.43, both=True, smooth=0.17),
    "chord-exit": Recipe("grip-entry", mix=0.92, smooth=0.13, grace=0.137),
    "chord-brake": Recipe("grip-entry", mix=0.85, response=0.24, braking=1., coupling=0.88),
    "chord-power": Recipe("grip-entry", mix=0.88, response=0.39, engine=1.13, smooth=0.21),
    "chord-guard": Recipe("join-safe", mix=0.92, smooth=0.23, grace=0.215, coupling=0.93),
}


def corridor(course, points, fp, recipe, settings):
    """Express measured wheel and ground constraints in metres along parent normals."""
    spec = mesh.Recipe(31, recipe.parent, cap=recipe.stroke, support=recipe.grace)
    prior = mesh.Mesh(spec, course, points, fp, settings)
    rows = []
    for i, p in enumerate(prior.start.nodes):
        left = prior.grid[i-1] if i>0 else p.s
        right = prior.grid[i+1]
        lower = bisect.bisect_left(prior.distance, p.s-EDGE_WIDTH*(p.s-left))
        upper = bisect.bisect_right(prior.distance, p.s+EDGE_WIDTH*(right-p.s))
        band = [b[3] for b in prior.guards[lower:upper]]
        lo, hi = [max(PAD, min([spec.cap]+[b[j] for b in band])) for j in (0, 1)]
        if i in (0, 1, len(points)-1):
            lo = hi = 1.
        rows.append(geo.Station(p.xy, prior.normals[i], p.xyz["z"], 0., p.s, -lo, hi,
                                "paving", "paving", False))
    return rows


def turn(path, rows, free, order, i, reach, need):
    """Return signed inverse circumradius, angle and their lateral derivatives."""
    a, b, c = i-1, i, (i+reach)%len(path)
    u, v = path[b]-path[a], path[c]-path[b]
    h, k, length = abs(u), abs(v), abs(u+v)
    cross, dot = geo.cross(u, v), geo.dot(u, v)
    curve = 2*cross/(h*k*length)
    angle = math.atan2(cross, dot)
    dk, da = [], []
    if need:
        for index, before, after in ((a, -1, 0), (b, 1, -1), (c, 0, 1)):
            if not free[index]:
                continue
            n = rows[index].normal
            du, dv = before*n, after*n
            # Work with the derivative of the signed area, including at a straight vertex.
            darea = geo.cross(du, v)+geo.cross(u, dv)
            scale = geo.dot(du, u)/h**2+geo.dot(dv, v)/k**2+geo.dot(du+dv, u+v)/length**2
            dk.append((order[index], 2*darea/(h*k*length)-curve*scale))
            da.append((order[index], geo.cross(v, dv)/k**2-geo.cross(u, du)/h**2))
    return curve, angle, dk, da


class System(planning.System):
    def term(self, jac, first, second):
        # The next-vertex weight is exactly zero in this formulation.
        super().term([(i, c) for i, c in jac if c], first, second)


class Model(planning.Model):
    def __init__(self, rows, first, spec):
        self.spec, self.first = spec, first
        settings = planning.Config(grip=spec.force, brake=spec.braking, power=spec.engine,
                                   smoothing=spec.bending, head=spec.response, forward=0.,
                                   brake_scale=spec.coupling, seeded=True)
        super().__init__(rows, first, solver.Recipe(reserve=0.), settings)

    def shape(self, path, gradients):
        out = []
        rows = self.car.rows
        for i, p in enumerate(path):
            j = (i+1)%len(path)
            a, _, da, _ = turn(path, rows, self.car.free, self.order, i, 1, gradients)
            b, _, db, _ = turn(path, rows, self.car.free, self.order, i, 2, gradients)
            chord = path[j]-p
            d = abs(chord)
            dl = [(self.order[m], sign*geo.dot(chord, rows[m].normal)/d)
                  for m, sign in ((i, -1.), (j, 1.)) if gradients and self.car.free[m]]
            w = self.spec.mix if self.spec.both or (abs(b)<abs(a) and a*b>=0) else 0.
            out.append((a+w*(b-a), d, planning.combine(da, 1-w, db, w), dl))
        return out

    def evaluate(self, x, mu, system=None):
        value, elapsed = super().evaluate(x, mu, system)
        penalty = self.spec.smooth
        if not math.isfinite(value) or not penalty:
            return value, elapsed
        path = self.line(x)
        rows = self.car.rows
        turns = [turn(path, rows, self.car.free, self.order, i, 1, system is not None)
                 for i in range(len(rows))]
        for prev, current in zip(turns[-1:]+turns[:-1], turns):
            change = current[1]-prev[1]
            value += penalty*change**2
            if system is not None:
                jac = planning.combine(current[3], 1., prev[3], -1.)
                system.term(jac, 2*penalty*change, 2*penalty)
        return value, elapsed

    def solve(self):
        path = [r.center for r in self.car.rows]
        state = self.initial(path)
        # Reuse the feasible initialization from the coupled model, now at the submitted knots.
        seed = headroom.Model(self.car.rows, self.first, solver.Recipe(reserve=0.),
                              pace.Pace(0.90, 0.89, self.spec.engine, self.spec.bending), self.spec.response)
        initial = seed.optimize(seed.initial(path))
        x = self.seed(state, seed, initial)
        log = []
        for mu in WEIGHTS:
            for step in range(STEPS):
                system = System(len(x))
                value, _ = self.evaluate(x, mu, system)
                if not math.isfinite(value):
                    raise ValueError("Check discrete profile feasibility")
                dx = system.direction()
                descent = -sum(a*b for a, b in zip(dx, system.g, strict=True))
                if descent < 1.5*mu:
                    break
                scale = 1.
                while scale > 1e-7:
                    trial = [v+scale*u for v, u in zip(x, dx, strict=True)]
                    if self.evaluate(trial, mu)[0] < value-0.01*scale*descent:
                        x = trial
                        break
                    scale *= 0.5
                else:
                    break
            log.append(dict(weight=mu, steps=step+1, ideal_s=self.evaluate(x, 0)[1]))
        return self.line(x), log


def export(points, path, scale):
    trial = []
    for p, q in zip(points, path, strict=True):
        base = geo.xy(p)
        target = base+scale*(q-base)
        trial.append(dict(x=round(target.real, 3), y=round(target.imag, 3), z=p["z"]))
    trial[0] = points[0].copy()
    return trial


def build(manifest, tag, designs):
    _, work = explore.setup(manifest, tag)
    parameters = horizon.load(manifest.parent)
    models = mesh.simulations(parameters)
    cached = {}
    with horizon.binary() as exe:
        for name in designs:
            spec = DESIGNS[name]
            print("Solving", name)
            if spec.parent not in cached:
                src, course, engine, points, path, row = approach.context(manifest, work, spec.parent)
                if not row["eligible"]:
                    raise ValueError("Check prior primary screen")
                fp = approach.Footprint(course, points, path)
                fp.course = kerb.Target(course)
                ref = rollout.predict(exe, engine, models, [dict(route=horizon.route(points))])
                cached[spec.parent] = (src, course, engine, points, row, fp, ai_lap.load_lap(src)[1],
                                       [m[0]["estimated_s"] for m in ref])
            src, course, engine, points, row, fp, original, base = cached[spec.parent]
            log = dict(version=VERSION, parent=row, settings=asdict(spec), baseline_s=base,
                       forecasts=[asdict(m) for m in models], selected=None, trials=[])
            rows = corridor(course, points, fp, spec, parameters)
            model = Model(rows, points[0], spec)
            best = None
            try:
                line, log["iterations"] = model.solve()
                print("Ideal", log["iterations"][-1])
            except (ValueError, ArithmeticError) as err:
                log["rejected"] = str(err)
                campaign.freeze(work/"offline"/(name+".json"), log)
                print("Rejected", str(err))
                continue
            for scale in SCALES:
                trial = dict(scale=scale)
                log["trials"].append(trial)
                try:
                    path = export(points, line, scale)
                    path, overlap, where, shifts = fp.protect(path, spec.grace, 0.)
                    recipe = solver.Recipe(reserve=0., spacing=geo.distances(list(map(geo.xy, path)))[-1]/len(path))
                    data = kerb.line_data(src, original, path, course, recipe, overlap, where, mesh=True)
                    pred = rollout.predict(exe, engine, models, [dict(route=horizon.route(path))])
                    times = [s[0]["estimated_s"] for s in pred]
                    score = mesh.score(times, base, 0.30)
                    trial.update(model_s=times, added=[s[0]["knots"]-len(path) for s in pred], score_s=score,
                                 margin_m=overlap, limiting_at_m=where, corrections=shifts)
                    if best is None or score < log["selected"]["score_s"]:
                        best = data
                        log["selected"] = trial
                except (ai_lap.McpError, ValueError) as err:
                    trial["rejected"] = str(err)
            campaign.freeze(work/"offline"/(name+".json"), log)
            if best is not None:
                best["discrete"] = dict(parent=row, version=VERSION, settings=asdict(spec), choice=log["selected"])
                generate.save(work/"lines"/(name+".json"), best)
                print("Selected", log["selected"]["scale"], round(log["selected"]["score_s"], 3))
            else:
                print("All scales rejected")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", type=Path, default=explore.DEFAULT)
    parser.add_argument("--tag", default=explore.SERIES)
    parser.add_argument("names", nargs="+", choices=DESIGNS)
    args = parser.parse_args()
    build(args.manifest, args.tag, args.names)
