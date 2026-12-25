"""Allocate extra turning radius where the controller needs room to accelerate."""
import math
from dataclasses import replace

from . import geometry as geo, pace, response

HEADROOM = 1 / 3  # dimensionless controller response to normalized speed error
RESIDUAL_LOSS = 0.08  # fraction of drive lost at full lateral demand beyond the error term
VERSION = "exit-speed-3"
DELTA = 6  # logged samples on either side of the speed difference
MIN_ACCELERATION = 0.5  # m/s², reduce the influence of near-zero denominators
PART_THROTTLE = (0.25, 0.90)  # applied pedal range
MIN_LATERAL = 0.45  # g at the center sample


def ratios(samples, curvature):
    """Reconstruct the calibration diagnostic without fitting a new parameter."""
    lateral = response.Dynamics().lateral * response.GRAVITY
    for i in range(DELTA, len(samples) - DELTA):
        a, p, b = samples[i - DELTA], samples[i], samples[i + DELTA]
        if not (PART_THROTTLE[0] <= p["throttle"] <= PART_THROTTLE[1]
                and abs(p["gLat"]) > MIN_LATERAL and a["gear"] == p["gear"] == b["gear"] > 1
                and b["t"] > a["t"]):
            continue
        acceleration = (b["v"] - a["v"]) / (b["t"] - a["t"])
        if acceleration >= MIN_ACCELERATION:
            yield lateral * (1 - p["v"] * math.sqrt(curvature(p) / lateral)) / acceleration


def predict(points, engine):
    return response.predict(points, replace(response.Dynamics(), headroom=HEADROOM),
                            engine=replace(engine, loss=RESIDUAL_LOSS))


class Model(pace.Model):
    """Add two local log barriers to the existing joint line and speed solver."""

    def __init__(self, rows, first, recipe, settings, headroom=HEADROOM):
        super().__init__(rows, first, recipe, settings)
        self.headroom = headroom

    def evaluate(self, x, mu, system=None):
        cost, duration = super().evaluate(x, mu, system)
        if not math.isfinite(cost):
            return cost, duration
        path, n = self.line(x), self.n
        chords = [q - p for p, q in zip(path, path[1:] + path[:1])]
        ds = list(map(abs, chords))
        for i, j in enumerate(self.order):
            nxt = (i + 1) % n
            right = self.order[nxt]
            e = x[j + 1]
            prev, d = ds[i - 1], ds[i]
            length = (prev + d) / 2
            theta = math.atan2(geo.cross(chords[i - 1], chords[i]), geo.dot(chords[i - 1], chords[i]))
            k = theta / length
            ratio = 2 * e * k
            head = (x[right + 1] - e) / d
            room = 1 - self.headroom * head
            lower, upper = room * room - ratio, room * room + ratio
            if min(lower, upper, room) <= 0:
                return math.inf, None
            cost -= mu * math.log(lower * upper)
            if system is None:
                continue
            # Differentiate the two slacks (1 - lambda * delta_e / d)^2 +/- 2 e k.
            forward, backward = chords[i] / d, chords[i - 1] / prev
            factor = 2 * room * self.headroom / d
            derivatives = [(j + 1, factor, 2 * k), (right + 1, -factor, 0)]
            for m, before, after in ((i - 1, -1, 0), (i, 1, -1), (nxt, 0, 1)):
                if not self.free[m]:
                    continue
                normal = self.rows[m].normal
                dtheta = (after * geo.cross(forward, normal) / d
                          - before * geo.cross(backward, normal) / prev)
                dd = after * geo.dot(forward, normal)
                dh = (before * geo.dot(backward, normal) + dd) / 2
                dk = (dtheta - k * dh) / length
                derivatives.append((self.order[m], factor * head * dd, 2 * e * dk))
            for sign, slack in ((-1, lower), (1, upper)):
                jac = [(idx, dr + sign * dq) for idx, dr, dq in derivatives]
                system.term(jac, -mu / slack, mu / slack**2)
        return cost, duration
