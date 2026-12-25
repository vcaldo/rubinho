"""Box-constrained quadratic smoothing on one lateral variable per station."""
from dataclasses import dataclass

from .geometry import dot, xy

EPS = 1e-8  # m, active bound tolerance
TIE = 1e-9  # 1/m^4, regularization toward the recording on unconstrained straights
EDGE = {"grass": 0.35, "gravel": 0.5, "kerb": -0.15, "paving": 0.0, "unknown": 0.2}  # m
PIT_MARGIN = 1.65  # m from both sides of the narrower pit corridor


@dataclass(frozen=True)
class Recipe:
    reserve: float = 1.65  # m in from the white line
    tension: float = 0.00006  # 1/m^2, length cost relative to bending
    memory: float = TIE  # 1/m^4, cost of departing from human offsets
    spacing: float = 3.35  # m between AI script points
    passes: int = 5  # relinearizations of segment lengths


def bounds(stations, first, recipe):
    """Keep the original timing gate and anchor the tangent on either side."""
    low, high = [], []
    for r in stations:
        right = recipe.reserve + EDGE[r.outside_right]
        left = recipe.reserve + EDGE[r.outside_left]
        if r.pit:
            right, left = max(right, PIT_MARGIN), max(left, PIT_MARGIN)
        low.append(r.right + right)
        high.append(r.left - left)
        if low[-1] > high[-1]:
            raise ValueError(f"No usable corridor at {r.s:.1f} m")
    normal = 1j * xy(first["dir"])
    for i in (-1, 0, 1):
        r = stations[i]
        projection = dot(r.normal, normal)
        if projection < 0.85:
            raise ValueError("Initial direction is inconsistent with the recorded line")
        u = dot(xy(first) - r.center, normal) / projection
        if not r.right < u < r.left:
            raise ValueError("Start gate or tangent outside the track")
        low[i] = high[i] = u
    return low, high


class Quadratic:
    """E = u' A u - 2 b' u + const. Store A's diagonal and two lower bands."""
    def __init__(self, size):
        self.diagonal = [0.0] * size
        self.lower = [0.0] * size
        self.outer = [0.0] * size
        self.b = [0.0] * size

    def term(self, start, coefficients, residual, weight):
        """Expand w |residual + sum(c_j u_j)|^2 into A and b."""
        for j, c in enumerate(coefficients):
            i = start + j
            self.b[i] -= weight * dot(residual, c)
            self.diagonal[i] += weight * dot(c, c)
            if j:
                self.lower[i] += weight * dot(c, coefficients[j - 1])
            if j == 2:
                self.outer[i] += weight * dot(c, coefficients[0])

    def solve(self, fixed):
        """Symmetric elimination of clamped rows followed by banded LDL'."""
        d, l, m, x = self.diagonal[:], self.lower[:], self.outer[:], self.b[:]
        n = len(d)
        for i, value in fixed.items():
            if i:
                x[i - 1] -= l[i] * value
                l[i] = 0.0
            if i >= 2:
                x[i - 2] -= m[i] * value
                m[i] = 0.0
            if i + 1 < n:
                x[i + 1] -= l[i + 1] * value
                l[i + 1] = 0.0
            if i + 2 < n:
                x[i + 2] -= m[i + 2] * value
                m[i + 2] = 0.0
            d[i], x[i] = 1.0, value
        for i in range(1, n):
            if i >= 2:
                l[i] -= m[i] * l[i - 1]
                m[i] /= d[i - 2]
                d[i] -= m[i] ** 2 * d[i - 2]
                x[i] -= m[i] * x[i - 2]
            l[i] /= d[i - 1]
            d[i] -= l[i] ** 2 * d[i - 1]
            x[i] -= l[i] * x[i - 1]
            if d[i] <= 0:
                raise ValueError("Non-positive smoothing matrix")
        for i in range(n - 1, -1, -1):
            x[i] /= d[i]
            if i + 1 < n:
                x[i] -= l[i + 1] * x[i + 1]
            if i + 2 < n:
                x[i] -= m[i + 2] * x[i + 2]
        return x

    def gradient(self, i, u):
        n = len(u)
        g = self.diagonal[i] * u[i] - self.b[i]
        if i:
            g += self.lower[i] * u[i - 1]
        if i > 1:
            g += self.outer[i] * u[i - 2]
        if i + 1 < n:
            g += self.lower[i + 1] * u[i + 1]
        if i + 2 < n:
            g += self.outer[i + 2] * u[i + 2]
        return g

    def bounded(self, low, high):
        """Add the largest violation in each excursion and release wrong-sign constraints."""
        fixed = {i: a for i, (a, b) in enumerate(zip(low, high)) if a == b}
        seen = set()
        for _ in range(len(low)):
            active = frozenset(fixed.items())
            if active in seen:
                # Simultaneous releases can cycle at a rapidly changing boundary.
                return self.feasible(low, high, fixed)
            seen.add(active)
            u = self.solve(fixed)
            violations = {}
            side = 0
            for i, v in enumerate(u):
                sign = -1 if v < low[i] - EPS else 1 if v > high[i] + EPS else 0
                if sign:
                    bound = low[i] if sign < 0 else high[i]
                    if sign != side:
                        start = i
                    violations[start] = max((abs(v - bound), i, bound), violations.get(start, (0,)))
                side = sign
            if violations:
                fixed.update((i, bound) for _, i, bound in violations.values())
                continue
            release = [i for i in fixed if low[i] != high[i]
                       and self.gradient(i, u) * (1 if u[i] == low[i] else -1) < -1e-11]
            if not release:
                return u
            for i in release:
                del fixed[i]
        raise ValueError("Lateral constraints did not converge")

    def feasible(self, low, high, fixed):
        """Fallback active set. Move only as far as the first newly encountered bound."""
        now = [min(b, max(a, u)) for a, b, u in zip(low, high, self.solve(fixed))]
        for _ in range(4 * len(low)):
            goal = self.solve(fixed)
            alpha, stop = 1.0, None
            for i, v in enumerate(goal):
                if low[i] - EPS <= v <= high[i] + EPS:
                    continue
                limit = min(high[i], max(low[i], v))
                step = (limit - now[i]) / (v - now[i])
                if step < alpha:
                    alpha, stop = max(step, 0), (i, limit)
            if stop is not None:
                now = [a + alpha * (b - a) for a, b in zip(now, goal)]
                i, value = stop
                fixed[i] = now[i] = value
                continue
            wrong, i = min(((self.gradient(i, goal) * (1 if v == low[i] else -1), i)
                            for i, v in fixed.items() if low[i] != high[i]), default=(0, None))
            if wrong >= -1e-11:
                return goal
            del fixed[i]
            now = goal
        raise ValueError("Infeasible corridor")


def xy_line(stations, offsets):
    return [r.center + r.normal * u for r, u in zip(stations, offsets)]


def objective(rows, path, recipe):
    """Integrated squared tangent change with frozen chord lengths."""
    q = Quadratic(len(rows))
    lengths = [abs(a - b) for a, b in zip(path, path[1:] + path[:1])]
    for i, row in enumerate(rows):
        prev, pos, nxt = rows[i - 1], row, rows[(i + 1) % len(rows)]
        a, b = lengths[i - 1], lengths[i]
        h = (a + b) / 2
        q.diagonal[i] += h * recipe.memory
        q.b[i] += h * recipe.memory * row.human
        # At the seam all three variables are fixed. Omitted terms are constant.
        if i:
            q.term(i - 1, [-prev.normal, pos.normal], pos.center - prev.center, recipe.tension / a)
        if 0 < i < len(rows) - 1:
            coefficients = [prev.normal / a, -pos.normal * (1 / a + 1 / b), nxt.normal / b]
            residual = (nxt.center - pos.center) / b - (pos.center - prev.center) / a
            q.term(i - 1, coefficients, residual, 1 / h)
    return q


def smooth(rows, first, recipe):
    low, high = bounds(rows, first, recipe)
    path = [r.center for r in rows]
    for _ in range(recipe.passes):
        offsets = objective(rows, path, recipe).bounded(low, high)
        path = xy_line(rows, offsets)
    return path
