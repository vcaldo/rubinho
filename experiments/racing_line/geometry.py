"""Closed XY polylines, the human reference and cross sections of the painted strip."""
import bisect
import math
from collections import defaultdict
from dataclasses import dataclass

from beamng import beamlap
from shared import telemetry
from .bench import LEVEL

GRID_STEP = 4.0  # m along the recorded lap per optimization variable
SMOOTH = 12.0  # m standard deviation for the local frame
HEIGHT_SMOOTH = 4.0  # m standard deviation for recorded elevation
WINDOW = 22  # sections searched either way for a stripe intersection
OUTLINE_BIN = 4  # m per bucket in the ray crossing index
MAX_INPUT_GAP = 12  # m between consecutive Rubinho samples including the seam
TERRAIN_STEPS = (0.25, 0.75, 1.5, 2.5)  # m outside each stripe for surface probes


def cross(a, b):
    return a.real * b.imag - a.imag * b.real


def dot(a, b):
    return a.real * b.real + a.imag * b.imag


def xy(p):
    return complex(p["x"], p["y"])


def distances(path):
    values = [0.0]
    for a, b in zip(path, path[1:] + path[:1]):
        values.append(values[-1] + abs(b - a))
    return values


def curvature(a, b, c):
    """Signed inverse circumradius in 1/m."""
    return 2 * cross(b - a, c - b) / (abs(b - a) * abs(c - b) * abs(c - a))


def tangents(path):
    result = []
    for i, p in enumerate(path):
        a, b = p - path[i - 1], path[(i + 1) % len(path)] - p
        v = a / abs(a) + b / abs(b)
        result.append(v / abs(v))
    return result


def cubic(grid, path, directions, distance):
    """Piecewise Hermite interpolation in cumulative chord length."""
    distance %= grid[-1]
    i = bisect.bisect_right(grid, distance) - 1
    j = (i + 1) % len(path)
    span = grid[i + 1] - grid[i]
    u = (distance - grid[i]) / span
    return (path[i] + (path[j] - path[i]) * (3 - 2 * u) * u ** 2
            + span * u * (1 - u) * ((1 - u) * directions[i] - u * directions[j]))


def interpolate(grid, values, distance):
    """Linear interpolation including the short closing segment of a periodic array."""
    distance %= grid[-1]
    i = bisect.bisect_right(grid, distance) - 1
    u = (distance - grid[i]) / (grid[i + 1] - grid[i])
    return values[i] * (1 - u) + values[(i + 1) % len(values)] * u


def blur(values, sigma):
    """Periodic Gaussian convolution with sigma in samples."""
    radius = math.ceil(3 * sigma)
    weights = [(i, math.exp(-0.5 * (i / sigma) ** 2)) for i in range(-radius, radius + 1)]
    total = sum(w for _, w in weights)
    size = len(values)
    return [sum(values[(i + j) % size] * w for j, w in weights) / total for i in range(size)]


class Terrain:
    """Even-odd fill of the local mod's closed outlines, with a Y bucket index."""
    def __init__(self, track):
        self.bins = defaultdict(list)
        for kind, loops in track.outlines.items():
            for loop in loops:
                for (ax, ay), (bx, by) in zip(loop, loop[1:]):
                    if ay == by:
                        continue
                    low, high = sorted((ay, by))
                    slope = (bx - ax) / (by - ay)
                    for j in range(math.floor(low / OUTLINE_BIN), math.floor(high / OUTLINE_BIN) + 1):
                        self.bins[j].append((kind, low, high, slope, ax - ay * slope))

    def at(self, point):
        x, y = point.real, point.imag
        inside = set()
        for kind, low, high, slope, intercept in self.bins[math.floor(y / OUTLINE_BIN)]:
            if low <= y < high and x < slope * y + intercept:
                inside.symmetric_difference_update((kind,))
        return inside

    def beyond(self, point, normal):
        """Return the nearest terrain beyond the stripe, including external paving."""
        for step in TERRAIN_STEPS:
            found = self.at(point + normal * step)
            for kind in ("kerb", "grass", "gravel", "paving"):
                if kind in found:
                    return kind
        return "unknown"


def intersection(rows, index, edge, center, normal):
    """Intersect the human normal with nearby segments of one continuous painted rail."""
    crossings = []
    for j in range(index - WINDOW, index + WINDOW):
        a = complex(*rows[j % len(rows)][edge:edge + 2])
        b = complex(*rows[(j + 1) % len(rows)][edge:edge + 2])
        denom = cross(normal, b - a)
        if abs(denom) < 1e-8:
            continue
        t = cross(a - center, normal) / denom
        if 0 <= t <= 1:
            crossings.append(cross(a - center, b - a) / denom)
    if not crossings:
        raise ValueError(f"No stripe intersection near section {index}")
    return min(crossings, key=abs)


@dataclass(frozen=True)
class Station:
    center: complex
    normal: complex
    height: float
    human: float
    s: float
    right: float
    left: float
    outside_right: str
    outside_left: str
    pit: bool


def check_lap(lap, track):
    level = lap.get("level", LEVEL)
    if (lap.get("source", "human") not in ("human", "beamlap")
            or not isinstance(level, str) or level.lower() != LEVEL):
        raise ValueError("Provide one human lap of Gheo Interlagos")
    if not track.sections or not track.outlines:
        raise ValueError("The calibrated Gheo Interlagos mod is required")
    points = lap["path"]
    if not isinstance(points, list) or len(points) < 3 or not all(
            isinstance(p, dict) and all(telemetry.finite(p.get(k)) for k in "xyz") for p in points):
        raise ValueError("A finite XYZ trajectory is required")
    for name in ("dir", "up"):
        vec = points[0].get(name, {})
        if (not isinstance(vec, dict) or not all(telemetry.finite(vec.get(k)) for k in "xyz")
                or abs(math.hypot(*(vec[k] for k in "xyz")) - 1) > 0.05):
            raise ValueError("The recording needs initial unit dir and up vectors")
    path = list(map(xy, points))
    gap = beamlap.MAX_SEGMENT if lap.get("source") == "beamlap" else MAX_INPUT_GAP
    if max(abs(a - b) for a, b in zip(path, path[1:] + path[:1])) > gap:
        raise ValueError("The recording has a gap or does not close")
    return path


def corridor(lap, track):
    """Use a smoothed copy of the human lap as the origin of each lateral variable."""
    path = check_lap(lap, track)
    grid = distances(path)
    count = round(grid[-1] / GRID_STEP)
    if not 0.9 * track.length < grid[-1] < 1.1 * track.length:
        raise ValueError("Expected one circuit of Gheo Interlagos")
    step = grid[-1] / count
    human = [interpolate(grid, path, i * step) for i in range(count)]
    elevations = [p["z"] for p in lap["path"]]
    z = blur([interpolate(grid, elevations, i * step) for i in range(count)], HEIGHT_SMOOTH / step)
    centers = blur(human, SMOOTH / step)
    centers[0] = human[0]
    terrain = Terrain(track)
    result = []
    for i, center in enumerate(centers):
        chord = centers[(i + 1) % count] - centers[i - 1]
        found = track.locate(center.real, center.imag)
        if found is None or abs(chord) < step:
            raise ValueError("A smooth forward lap within the calibrated track is required")
        j, s = found
        normal = 1j * chord / abs(chord)
        if dot(chord, complex(*track.segments[j][2:4])) <= 0:
            raise ValueError("The recording must follow the calibrated racing direction")
        a, b = [intersection(track.sections, j, edge, center, normal) for edge in (0, 2)]
        if not 4 < b - a < 28:
            raise ValueError(f"Unusable track width at {s:.1f} m")
        result.append(Station(center, normal, z[i], dot(human[i] - center, normal), s, a, b,
                              terrain.beyond(center + a * normal, -normal),
                              terrain.beyond(center + b * normal, normal), not track.sections[j][4]))
    return result
