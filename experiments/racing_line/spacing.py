"""Distribute geometric samples along a closed line for smoother controller preview."""
import math
from bisect import bisect_right
from dataclasses import dataclass

from bench import ai as ai_lap
from . import geometry as geo, headroom

MINIMUM = 3.35  # m, keep a reserve above the driver's 3 m thinning threshold
MAXIMUM = 15.5  # m, below the geometry gate's 16 m maximum chord
PREVIEW = 0.28  # s ahead on the offline speed approximation
MIN_CURVATURE = 1e-10  # 1/m, curvature floor on straight chords


@dataclass(frozen=True)
class Schedule:
    interval: float  # s of predicted travel between points
    sagitta: float  # m of approximate maximum inward chord displacement
    maximum: float = MAXIMUM  # m
    minimum: float = MINIMUM  # m

    def spacing(self, speed, curvature):
        if not (0 < self.interval and 0 < self.sagitta
                and MINIMUM <= self.minimum <= self.maximum <= MAXIMUM and speed > 0):
            raise ValueError("Check the point spacing schedule")
        length = self.interval * speed
        curve = math.sqrt(8 * self.sagitta / max(abs(curvature), MIN_CURVATURE))
        return max(self.minimum, min(self.maximum, length, curve))


def locations(grid, desired):
    """Integrate sample density on the entire loop. No last-segment rounding error."""
    if len(grid) != len(desired) + 1 or grid[0] != 0 or len(desired) < 4 or min(desired) <= 0:
        raise ValueError("Expected one positive spacing per closed chord")
    density = [0.0]
    for i, (a, b) in enumerate(zip(grid, grid[1:])):
        if b <= a:
            raise ValueError("Consecutive target points must be distinct")
        density.append(density[-1] + 2 * (b - a) / (desired[i] + desired[(i + 1) % len(desired)]))
    count = round(density[-1])
    if count < 4:
        raise ValueError("Target curve too short for the proposed spacing")
    result = []
    for j in range(count):
        value = density[-1] * j / count
        index = bisect_right(density, value) - 1
        fraction = (value - density[index]) / (density[index + 1] - density[index])
        result.append(grid[index] + fraction * (grid[index + 1] - grid[index]))
    return result


class Curve:
    def __init__(self, path, heights, first, engine):
        if len(path) != len(heights) or abs(path[0] - geo.xy(first)) > 1e-5:
            raise ValueError("Keep the original gate and one height per point")
        self.heights = list(heights)
        self.heights[0] = first["z"]
        self.first = {k: first[k] for k in ("x", "y", "z", "dir", "up")}
        self.path = path
        self.grid = geo.distances(path)
        self.tangents = geo.tangents(path)
        points = [dict(x=p.real, y=p.imag, z=h) for p, h in zip(path, self.heights)]
        plan = headroom.predict(points, engine)
        self.speeds = [min(v, geo.interpolate(self.grid, plan.speed, self.grid[i] + PREVIEW * v))
                       for i, v in enumerate(plan.speed)]
        self.curvature = plan.curvature

    def sample(self, schedule):
        desired = [schedule.spacing(v, k) for v, k in zip(self.speeds, self.curvature, strict=True)]
        knots = locations(self.grid, desired)
        points = [self.first.copy()]
        for s in knots[1:]:
            p = geo.cubic(self.grid, self.path, self.tangents, s)
            h = geo.interpolate(self.grid, self.heights, s)
            points.append(dict(x=round(p.real, 3), y=round(p.imag, 3), z=round(h, 3)))
        if len(ai_lap.script_from_lap({"path": points})) != len(points):
            raise ValueError("A variable interval would be thinned")
        return points
