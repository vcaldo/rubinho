"""Optimize lateral position, vehicle kinetic energy and a separate internal speed envelope."""
import argparse
import copy
import math
from dataclasses import asdict, dataclass
from pathlib import Path

from bench import ai as ai_lap
from . import approach, campaign, direct, explore, generate, geometry as geo, headroom, kerb, pace, preview
from . import profile, response, rollout, solver, springs, widen

VERSION = "interlagos-primary-envelope-1"
BAND = 20  # scalar slots spanning four adjacent folded stations
CEILING = 70.0  # m/s, upper bound on the auxiliary planned speed
EPS = 0.004  # dimensionless smoothing width of the acceleration hinge
RATIOS = (0.852, 0.884, 0.903, 0.918, 0.936, 0.949)  # fractions of the estimated split limit
MAX_UPDATES = 20  # per barrier weight
RELATIVE_DAMPING = 1e-9  # diagonal regularization at nearly active constraints
WARM = (0.00032, 0.00009, 0.000027, 0.000008, 0.000002)  # s barrier weights for the seeded solve
FRACTION = 0.982  # fraction of the limiting plan before refining


@dataclass(frozen=True)
class Config:
    grip: float = 0.965  # g available to the actual car
    brake: float = 0.965  # g available to the actual car for braking
    power: float = 1.075  # multiple of the analytic drive envelope
    smoothing: float = 2.0  # s m per integrated curvature squared
    planner: float = 0.90  # g assumed for the planned reference
    head: float = 0.30  # normalized acceleration demand
    forward: float = 0.20  # fraction of next curvature used by planner
    brake_scale: float = 1.0  # dimensionless steering and braking coupling
    reserve: float = 0.31  # m support before discretization
    floor: float = 0.15  # m minimum translated measured overlap
    width: float = 0.56  # m nominal kerb reach
    seeded: bool = False  # initialize the two profiles from a feasible driving line


CONFIGS = {
    "plan-profile": Config(),
    "plan-drive": Config(power=1.01, head=0.39, smoothing=2.8, reserve=0.28, floor=0.12, width=0.70),
    "plan-entry": Config(power=1.18, head=0.25, smoothing=1.3, reserve=0.24, floor=0.11, width=0.74),
    "plan-turn": Config(grip=1.03, brake=1.0, forward=0.42, brake_scale=0.9, reserve=0.23, floor=0.10, width=0.72),
    "plan-balance": Config(grip=0.94, brake=0.99, forward=0.09, brake_scale=0.96, reserve=0.36, floor=0.19),
    "plan-launch": Config(grip=1.0, brake=1.02, power=1.11, head=0.44, forward=0.0, smoothing=0.6,
                          brake_scale=0.95, reserve=0.29, floor=0.135, width=0.66),
}
CONFIGS.update({k.replace("plan-", "coupled-"): Config(**dict(asdict(v), seeded=True))
                for k, v in list(CONFIGS.items())})


def expand(i):
    return i + i // 2


class PairBlock:
    """Map the original two-variable lateral and vehicle constraints onto the new triple."""
    def __init__(self, system):
        self.system = system

    def term(self, jac, first, second):
        self.system.term([(expand(i), v) for i, v in jac], first, second)

    def single(self, i, first, second):
        self.system.single(expand(i), first, second)


class System(pace.System):
    def __init__(self, n):
        self.g = [0.] * n
        self.a = [[0.] * (BAND+1) for _ in range(n)]

    def direction(self):
        # The two-variable solver uses a narrower matrix. Keep its positive band layout.
        a = self.a
        y = [-v for v in self.g]
        for i, row in enumerate(a):
            diag = row[0]*(1 + RELATIVE_DAMPING) + pace.RIDGE
            width = min(i, BAND)
            for offset in range(width, 0, -1):
                prev = a[i-offset]
                value = row[offset]
                for k in range(offset+1, width+1):
                    value -= row[k] * prev[k-offset]
                value /= prev[0]
                row[offset] = value
                diag -= value*value
                y[i] -= value*y[i-offset]
            row[0] = math.sqrt(diag)
            y[i] /= row[0]
        for i in range(len(a)-1, -1, -1):
            for j in range(1, min(len(a)-i, BAND+1)):
                y[i] -= a[i+j][j] * y[i+j]
            y[i] /= a[i][0]
        return y


def positive(x):
    r = math.sqrt(x*x + EPS**2)
    return 0.5*(x+r), 0.5*(1+x/r)


def combine(a, u, b, v):
    result = {key: value*u for key, value in a}
    for key, value in b:
        result[key] = result.get(key, 0.) + value*v
    return list(result.items())


class Model:
    def __init__(self, rows, first, recipe, settings):
        self.settings = settings
        self.car = pace.Model(rows, first, recipe, pace.Pace(settings.grip, settings.brake,
                                                            settings.power, settings.smoothing))
        self.order = [expand(i) for i in self.car.order]
        self.limit = CEILING**2 / (2*self.car.a)

    def initial(self, path):
        old = self.car.initial(path)
        return [v for i in range(0, len(old), 2) for v in (old[i], old[i+1], 1.12*old[i+1])]

    def pairs(self, x):
        return [v for i in range(0, len(x), 3) for v in (x[i], x[i+1])]

    def ceiling(self, x):
        """Maximal auxiliary profile on a fixed path for the quadratic brake approximation."""
        cfg = self.settings
        shape = self.shape(self.line(x), False)
        n = len(shape)
        c = [2*((1-cfg.forward)*k + cfg.forward*shape[(i+1)%n][0]) for i, (k, _, _, _) in enumerate(shape)]
        limit = cfg.planner/cfg.grip*FRACTION
        q = [min(self.limit*0.90, limit/max(1e-8, abs(k))) for k in c]
        tight = q.index(min(q))
        for shift in range(1, n):
            i = (tight-shift)%n
            end = q[(i+1)%n]
            if q[i] <= end:
                continue
            slope = cfg.brake_scale/shape[i][1]
            a = c[i]**2 + slope**2
            q[i] = min(q[i], (slope**2*end+math.sqrt(max(0, a*limit**2-(c[i]*slope*end)**2)))/a)
        return q

    def seed(self, x, car, state):
        for i, j in enumerate(self.order):
            old = car.order[i]
            x[j] = state[old]
            x[j+1] = state[old+1]*car.a/self.car.a
        for j, q in zip(self.order, self.ceiling(x), strict=True):
            x[j+2] = q
        for _ in range(100):
            if math.isfinite(self.evaluate(x, 0)[0]):
                return x
            for j in self.order:
                x[j+1] *= 0.99
        raise ValueError("Cannot initialize the coupled profiles from the original solution")

    def line(self, x):
        return self.car.line(self.pairs(x))

    def shape(self, path, gradients):
        n = len(path)
        chords = [q-p for p, q in zip(path, path[1:] + path[:1])]
        ds = list(map(abs, chords))
        result = []
        for i in range(n):
            prev, d = ds[i-1], ds[i]
            length = (d+prev)*0.5
            k = math.atan2(geo.cross(chords[i-1], chords[i]), geo.dot(chords[i-1], chords[i])) / length
            dl, dk = [], []
            if gradients:
                f, b = chords[i]/d, chords[i-1]/prev
                for m, before, after in ((i-1, -1, 0), (i, 1, -1), ((i+1)%n, 0, 1)):
                    if not self.car.free[m]:
                        continue
                    normal = self.car.rows[m].normal
                    dt = after*geo.cross(f, normal)/d - before*geo.cross(b, normal)/prev
                    dd = after*geo.dot(f, normal)
                    dh = (before*geo.dot(b, normal) + dd)*0.5
                    dk.append((self.order[m], (dt - k*dh)/length))
                    if after:
                        dl.append((self.order[m], dd))
            result.append((k, d, dk, dl))
        return result

    def evaluate(self, x, mu, system=None):
        pair = self.pairs(x)
        value, elapsed = self.car.evaluate(pair, mu, PairBlock(system) if system is not None else None)
        if not math.isfinite(value):
            return value, elapsed
        config = self.settings
        ratio = config.grip/config.planner
        transfer = config.head * ratio
        weight = config.forward
        shape = self.shape(self.car.line(pair), system is not None)
        for i, j in enumerate(self.order):
            nxt = (i+1) % len(shape)
            m = self.order[nxt]
            e, q = x[j+1], x[j+2]
            if not 0 < q < self.limit:
                return math.inf, None
            k, d, dk, dl = shape[i]
            later, _, dk2, _ = shape[nxt]
            bend = (1-weight)*k + weight*later
            fraction = math.sqrt(e/q)
            delta = (x[m+1]-e)/d
            drive, drive_grad = positive(delta)
            head = 1.0 - fraction - transfer*drive
            decel = (q-x[m+2])/d
            braking, brake_grad = positive(decel)
            tangential = config.brake_scale*ratio*braking
            lateral = 2*ratio*q*bend
            slack = 1-lateral*lateral-tangential*tangential
            if slack <= 0 or head <= 0:
                return math.inf, None
            value -= mu*math.log(slack*head*q*(self.limit-q))
            if system is None:
                continue
            system.single(j+2, mu*(1/(self.limit-q)-1/q), mu*((self.limit-q)**-2+q**-2))
            sensitivity = transfer*drive_grad/d
            gradient = [(j+1, sensitivity-fraction/(2*e)), (j+2, fraction/(2*q)), (m+1, -sensitivity)]
            gradient.extend((i, sensitivity*delta*v) for i, v in dl)
            system.term(gradient, -mu/head, mu/head**2)
            if config.seeded:
                # Positive contributions to the curvature of the smooth acceleration hinge.
                turn_on = [(j+1, -1/d), (m+1, 1/d)] + [(idx, -delta*v/d) for idx, v in dl]
                curvature = EPS**2/(2*(delta*delta + EPS**2)**1.5)
                system.term(turn_on, 0, mu*transfer*curvature/head)
                system.single(j+2, 0, mu*fraction/(2*q*q*head))
            ax = config.brake_scale*ratio*brake_grad/d
            along = [(i, -ax*decel*v) for i, v in dl] + [(j+2, ax), (m+2, -ax)]
            across = combine(dk, 2*ratio*q*(1-weight), dk2, 2*ratio*q*weight)
            across.append((j+2, 2*ratio*bend))
            system.term(across, 2*mu*lateral/slack, 2*mu/slack)
            system.term(along, 2*mu*tangential/slack, 2*mu/slack)
            system.term(combine(across, lateral, along, tangential), 0, 4*mu/slack**2)
        return value, elapsed

    def optimize(self, x):
        log = []
        for mu in (WARM if self.settings.seeded else pace.SCHEDULE):
            for step in range(MAX_UPDATES * (2 if self.settings.seeded else 1)):
                system = System(len(x))
                value, elapsed = self.evaluate(x, mu, system)
                if not math.isfinite(value):
                    raise ValueError("Invalid joint plan initialization")
                move = system.direction()
                descent = -sum(d*g for d, g in zip(move, system.g))
                if descent < mu*2:
                    break
                scale = 1.0
                while scale > 1e-7:
                    trial = [v+scale*u for v, u in zip(x, move)]
                    val, _ = self.evaluate(trial, mu)
                    if val < value-0.01*scale*descent:
                        x = trial
                        break
                    scale *= 0.5
                else:
                    break
            log.append(dict(mu=mu, steps=step+1, time_s=self.evaluate(x, 0)[1]))
        return x, log


def solution(rows, feedback, first, settings):
    options = widen.Option(support=settings.reserve, scatter=0.85, kerbs=settings.width, paving=0.23)
    target = widen.corridor(rows, feedback, options)
    recipe = solver.Recipe(reserve=0.0)
    model = Model(target, first, recipe, settings)
    initial = solver.smooth(target, first, recipe)
    state = model.initial(initial)
    if settings.seeded:
        seed = headroom.Model(target, first, recipe, pace.Pace(0.9, 0.89, settings.power, settings.smoothing),
                              settings.head)
        warm = seed.optimize(seed.initial(initial))
        state = model.seed(state, seed, warm)
    x, steps = model.optimize(state)
    xyz = [dict(x=p.real, y=p.imag, z=row.height) for p, row in zip(model.line(x), target, strict=True)]
    xyz[0] = {k: first[k] for k in ("x", "y", "z", "dir", "up")}
    return model, x, xyz, steps


def build(manifest, tag, names):
    root = manifest.parent
    _, work = explore.setup(manifest, tag)
    source, course, engine, points, path, parent = approach.context(manifest, root / widen.STUDY, widen.PARENT)
    real = profile.Profile(course, path)
    original = ai_lap.load_lap(source)[1]
    rows = geo.corridor(original, course)
    feedback = response.tracking(rows, profile.Profile(course, points), real)
    fitted = rollout.load(root)
    fp = approach.Footprint(course, points, path)
    guard = copy.copy(fp)
    guard.course = kerb.Target(course)
    with rollout.binary() as exe:
        for name in names:
            settings = CONFIGS[name]
            model, x, xyz, steps = solution(rows, feedback, original["path"][0], settings)
            print(name, "planned", steps[-1]["time_s"])
            curve = preview.Curve(xyz, engine, course, real)
            config = asdict(settings)
            if not settings.seeded:
                config.pop("seeded")
            log = dict(version=VERSION, parent=parent, config=config, solver=steps, trials=[], selected=None)
            best = None
            for ratio in RATIOS:
                trial = dict(ratio=ratio)
                log["trials"].append(trial)
                try:
                    candidate = curve.sample(ratio, 0.28)
                    candidate, _, _, shifts = fp.protect(candidate, settings.floor, -0.85)
                    candidate, overlap, where, more = guard.protect(candidate, settings.floor, 0.0)
                    ds = geo.distances(list(map(geo.xy, candidate)))[-1]
                    data = kerb.line_data(source, original, candidate, course,
                                          solver.Recipe(reserve=0.0, spacing=ds/len(candidate)), overlap, where)
                    predicted = rollout.predict(exe, engine, [fitted], [dict(route=rollout.route(candidate, engine))])[0][0]
                    before = direct.forecast(candidate, engine)
                    after = springs.compare(candidate, engine)
                    cost = 0.5*predicted["estimated_s"] + 0.3*after["estimated_s"] + 0.2*before.score_s
                    trial.update(support_m=overlap, limiting_at_m=where, shifts=shifts+more, cost=cost,
                                 model=predicted, static=asdict(before), relaxed=after)
                    if best is None or cost < log["selected"]["cost"]:
                        log["selected"] = trial
                        best = data
                except (ai_lap.McpError, ValueError) as error:
                    trial["rejected"] = str(error)
            campaign.freeze(work / "offline" / (name + ".json"), log)
            if best is not None:
                best["planning"] = dict(version=VERSION, parent=parent, config=config, choice=log["selected"])
                generate.save(work / "lines" / (name + ".json"), best)
                print("Forecast", log["selected"]["model"]["estimated_s"], "score", log["selected"]["cost"])
            else:
                print(name, "rejected", [x.get("rejected") for x in log["trials"]])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", type=Path, default=explore.DEFAULT)
    parser.add_argument("--tag", default=explore.SERIES)
    parser.add_argument("names", nargs="+", choices=CONFIGS)
    args = parser.parse_args()
    build(args.manifest, args.tag, args.names)
