"""Offline minimum-time approximation with lateral and kinetic-energy variables.

The auxiliary energy profile stays in Python. Only the optimized XY curve is exported.
"""
import math
from dataclasses import dataclass

from . import geometry as geo, solver

G = 9.81  # m/s²
MAX_SPEED = 50.0  # m/s at the observed fifth-gear limit
SPECIFIC_POWER = 85.0  # m²/s³, approximate wheel power per unit mass
RESISTANCE = 0.8  # m/s², effective loss over the operating range
BAND = 9  # variables separating the ends of a three-point stencil in folded order
SCHEDULE = (0.01, 0.003, 0.0007, 0.00015, 0.00003, 0.000006)  # barrier weights in seconds
MAX_STEPS = 18  # Newton iterations per barrier weight
RIDGE = 1e-7  # s/m² diagonal damping


@dataclass(frozen=True)
class Pace:
    grip: float = 0.9  # fraction of g available for cornering
    brake: float = 0.9  # fraction of g available for braking
    power: float = 1.0  # fraction of the fitted acceleration envelope
    bending: float = 1.0  # s m per integrated curvature squared


class System:
    """Positive band matrix with a rank-one update for each local derivative."""
    def __init__(self, size):
        self.a = [[0.0] * (BAND + 1) for _ in range(size)]
        self.g = [0.0] * size

    def single(self, i, gradient, hessian):
        self.g[i] += gradient
        self.a[i][0] += hessian

    def term(self, jac, first, second):
        for i, di in jac:
            self.g[i] += first * di
            row = self.a[i]
            coef = second * di
            for j, dj in jac:
                if j <= i:
                    row[i - j] += coef * dj

    def direction(self):
        """Banded Cholesky solve for the downhill step, overwriting the matrix."""
        a = self.a
        n = len(a)
        x = [-v for v in self.g]
        for i, row in enumerate(a):
            diag = row[0] + RIDGE
            width = min(i, BAND)
            for j in range(width, 0, -1):
                prev = a[i - j]
                v = row[j]
                for k in range(j + 1, width + 1):
                    v -= row[k] * prev[k - j]
                v /= prev[0]
                row[j] = v
                diag -= v * v
                x[i] -= v * x[i - j]
            row[0] = math.sqrt(diag)
            x[i] /= row[0]
        for i in range(n - 1, -1, -1):
            for j in range(1, min(n - i, BAND + 1)):
                x[i] -= a[i + j][j] * x[i + j]
            x[i] /= a[i][0]
        return x


def fold(i, n):
    """Interleave the two ends of the loop to keep all cyclic neighbors close."""
    return 2 * i if i <= (n - 1) // 2 else 2 * (n - i) - 1


class Model:
    def __init__(self, rows, first, recipe, pace):
        self.rows, self.pace = rows, pace
        self.low, self.high = solver.bounds(rows, first, recipe)
        self.free = [a < b for a, b in zip(self.low, self.high)]
        self.n = n = len(rows)
        self.order = [2 * fold(i, n) for i in range(n)]
        self.a = pace.grip * G
        self.emax = MAX_SPEED ** 2 / (2 * self.a)

    def initial(self, path):
        x = [0.0] * (2 * self.n)
        for i, j in enumerate(self.order):
            low, high = self.low[i], self.high[i]
            u = geo.dot(path[i] - self.rows[i].center, self.rows[i].normal)
            pad = min(0.03, (high - low) / 4)
            x[j] = min(high - pad, max(low + pad, u))
            x[j + 1] = 3.0  # m of initial kinetic head, safely below normal corner limits
        return x

    def line(self, x):
        return [r.center + r.normal * x[j] for r, j in zip(self.rows, self.order)]

    def evaluate(self, x, mu, system=None):
        n, a, pace = self.n, self.a, self.pace
        order, rows, free = self.order, self.rows, self.free
        path = self.line(x)
        cost, duration = 0.0, 0.0
        energies = [x[j + 1] for j in order]
        if min(energies) <= 0 or max(energies) >= self.emax:
            return math.inf, None
        inv = [1 / math.sqrt(2 * a * e) for e in energies]
        chords = [q - p for p, q in zip(path, path[1:] + path[:1])]
        ds = list(map(abs, chords))
        if min(ds) < 0.5:
            return math.inf, None
        for i, j in enumerate(order):
            e, v1, u = energies[i], inv[i], x[j]
            if free[i]:
                lower, upper = u - self.low[i], self.high[i] - u
                if lower <= 0 or upper <= 0:
                    return math.inf, None
                cost -= mu * math.log(lower * upper)
                if system:
                    system.single(j, mu * (1 / upper - 1 / lower), mu * (1 / lower**2 + 1 / upper**2))
            cap = self.emax - e
            cost -= mu * math.log(e * cap)
            nxt = (i + 1) % n
            d, prev = ds[i], ds[i - 1]
            length = (d + prev) / 2
            time = length * v1
            duration += time
            theta = math.atan2(geo.cross(chords[i - 1], chords[i]), geo.dot(chords[i - 1], chords[i]))
            k = theta / length
            curve = 2 * e * k
            head = (energies[nxt] - e) / d
            grade = (rows[nxt].height - rows[i].height) / d
            accel = (head * a / G + grade) / pace.brake
            power = pace.power * (SPECIFIC_POWER * v1 - RESISTANCE) / (G * pace.brake)
            drive = power - accel
            grip = 1 - curve * curve - accel * accel
            if drive <= 0 or grip <= 0:
                return math.inf, None
            cost += pace.bending * k * k * length - mu * math.log(grip * drive)
            if system is None:
                continue
            system.single(j + 1, mu * (1 / cap - 1 / e) - time / (2 * e),
                          mu * (1 / cap**2 + 1 / e**2) + 0.75 * time / e**2)
            # Differential of each adjacent segment's length and heading.
            f, b = chords[i] / d, chords[i - 1] / prev
            right = order[nxt]
            dl, da, dk, dh_jac = [], [], [], []
            for m, before, after in ((i - 1, -1, 0), (i, 1, -1), (nxt, 0, 1)):
                if not free[m]:
                    continue
                normal = rows[m].normal
                dt = after * geo.cross(f, normal) / d - before * geo.cross(b, normal) / prev
                dd = after * geo.dot(f, normal)
                dh = (before * geo.dot(b, normal) + dd) / 2
                dh_jac.append((order[m], dh))
                dk.append((order[m], (dt - k * dh) / length))
                if after:
                    dl.append((order[m], dd))
                    da.append((order[m], after * geo.cross(f, normal)))
            weight = 0.5 * (v1 + inv[nxt])
            system.term(dl, weight, 0)
            system.term(da, 0, weight / d)
            system.term(dh_jac, pace.bending * k * k, 0)
            system.term(dk, 2 * pace.bending * k * length, 2 * pace.bending * length)
            lateral = [(m, value * 2 * e) for m, value in dk] + [(j + 1, 2 * k)]
            factor = a / (d * G * pace.brake)
            longitudinal = [(m, -accel * value / d) for m, value in dl] + [(j + 1, -factor), (right + 1, factor)]
            # Positive approximation to the Hessian of -log(1 - ax^2 - ay^2).
            system.term(lateral, 2 * mu * curve / grip, 2 * mu / grip)
            system.term(longitudinal, 2 * mu * accel / grip, 2 * mu / grip)
            radial = {m: value * curve for m, value in lateral}
            for m, value in longitudinal:
                radial[m] = radial.get(m, 0) + accel * value
            system.term(list(radial.items()), 0, 4 * mu / grip**2)
            dp = pace.power * SPECIFIC_POWER * v1 / (2 * e * G * pace.brake)
            longitudinal[-2] = (j + 1, -factor + dp)
            system.term(longitudinal, mu / drive, mu / drive**2)
        return cost + duration, duration

    def optimize(self, x, verbose=False):
        for mu in SCHEDULE:
            for step in range(MAX_STEPS):
                system = System(len(x))
                value, duration = self.evaluate(x, mu, system)
                if not math.isfinite(value):
                    raise ValueError("Infeasible time model initialization")
                delta = system.direction()
                descent = -sum(d * g for d, g in zip(delta, system.g))
                if descent < mu * 2:
                    break
                scale = 1.0
                while scale > 1e-7:
                    trial = [v + scale * d for v, d in zip(x, delta)]
                    new, _ = self.evaluate(trial, mu)
                    if new < value - 0.01 * scale * descent:
                        x = trial
                        break
                    scale /= 2
                else:
                    break
            if verbose:
                print(f"mu={mu:g} steps={step+1} proxy={duration:.3f} s", flush=True)
        return x
