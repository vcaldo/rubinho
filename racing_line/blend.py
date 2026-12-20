"""Combine complementary sections of earlier geometry screens from one primary source."""
import bisect
import math
from dataclasses import dataclass

from . import approach, diagnose, direct, generate, geometry as geo, headroom, profile

VERSION = "interlagos-primary-v5"
GATES = (960, 2140, 3020, 4140)  # m along the common reference at entry to each block
RANGES = ((76, 49, 49, 76), (110, 67, 69, 92), (65, 36, 36, 58))  # m on each side of the gates
MAX_GAP = 15.5  # m between consecutive transition points
MIN_GAP = 3.35  # m, leave room for the input spacing check
RESERVE = 0.15  # m minimum translated supporting overlap anywhere on the new loop
CUSHION = 20  # m outside each end of a new connector checked with both parents
GATE_GUARD = 25  # m of the original parent retained either side of placement


def fade(t):
    """Quintic smoothstep with zero first and second derivatives at both ends."""
    if not 0 <= t <= 1:
        raise ValueError("Blend fraction must be in [0, 1]")
    return t**3 * (10 + t * (6 * t - 15))


def locate(course, p):
    hit = course.locate(p["x"], p["y"])
    if hit is None:
        raise ValueError("Missing position on the calibrated circuit")
    return hit[1]


def block(s):
    """The final block contains the start and end of the rolling trace."""
    return (bisect.bisect_right(GATES, s) - 1) % len(GATES)


def model_splits(stations, plan, length):
    clocks, elapsed = {}, 0.0
    for a, b, dt in zip(stations, stations[1:] + stations[:1], plan.durations, strict=True):
        ds = math.remainder(b - a, length)
        for gate in GATES:
            diff = math.remainder(gate - a, length)
            if 0 <= diff < ds:
                if gate in clocks:
                    raise ValueError("Model crossed the same split twice")
                clocks[gate] = elapsed + diff / ds * dt
        elapsed += dt
    if len(clocks) != len(GATES):
        raise ValueError("Missing crossing on the model path")
    times = [(clocks[b] - clocks[a]) % plan.time_s for a, b in zip(GATES, GATES[1:] + GATES[:1])]
    if abs(sum(times) - plan.time_s) > 1e-5:
        raise ValueError("Time partition is inconsistent")
    return times


class Curve:
    def __init__(self, course, points):
        self.points = points
        self.xy = list(map(geo.xy, points))
        self.z = [p["z"] for p in points]
        self.grid = geo.distances(self.xy)
        self.tangent = geo.tangents(self.xy)
        start = locate(course, points[0])
        self.stations = [start + (locate(course, p) - start) % course.length for p in points]
        if (min(self.stations) != start or any(a >= b for a, b in zip(self.stations, self.stations[1:]))
                or self.stations[-1] >= start + course.length):
            raise ValueError("Expected strictly ordered knots from the primary gate")

    def interval(self, at, width):
        i = bisect.bisect_right(self.stations, at - width) - 1
        j = bisect.bisect_left(self.stations, at + width)
        if (width <= 0 or i < 1 or j + 1 >= len(self.points) or self.grid[i] <= GATE_GUARD
                or self.grid[-1] - self.grid[j] <= GATE_GUARD):
            raise ValueError("Connector touches the protected timing gate")
        return i, j

    def along(self, station):
        i = bisect.bisect_right(self.stations, station) - 1
        if not 0 <= i < len(self.stations) - 1:
            raise ValueError("Connector crosses the placement point")
        t = (station - self.stations[i]) / (self.stations[i + 1] - self.stations[i])
        return (1 - t) * self.grid[i] + t * self.grid[i + 1]

    def at(self, s):
        return geo.cubic(self.grid, self.xy, self.tangent, s), geo.interpolate(self.grid, self.z, s)


@dataclass
class Join:
    left: int
    right: int
    start_m: float
    end_m: float
    inside: list


def transition(a, b, center, width, scale=1.0):
    """Sample an XY and elevation transition while preserving both adjacent parent knots."""
    i, _ = a.interval(center, width)
    _, j = b.interval(center, width)
    first, last = a.stations[i], b.stations[j]
    x0, x1 = a.grid[i], a.along(last)
    y0, y1 = b.along(first), b.grid[j]
    length = max(x1 - x0, y1 - y0)
    if length <= 0 or not 0.5 <= scale <= 1.5:
        raise ValueError("Check connector length and spacing scale")
    start = a.grid[i] - a.grid[i - 1]
    end = b.grid[j + 1] - b.grid[j]
    step = max(MIN_GAP, min(MAX_GAP, scale * 2 / (1 / start + 1 / end)))
    count = max(2, round(length / step), math.ceil(length / MAX_GAP))
    inside = []
    for k in range(1, count):
        t = k / count
        weight = fade(t)
        x, h = a.at(x0 + t * (x1 - x0))
        y, z = b.at(y0 + t * (y1 - y0))
        p = x + weight * (y - x)
        inside.append(dict(x=round(p.real, 3), y=round(p.imag, 3), z=round(h + weight * (z - h), 3)))
    return Join(i, j, first, last, inside)


def connect(parents, keys, widths, scale):
    """Insert only transition points. Keep the final block on both sides of the lap gate."""
    if len(keys) != len(GATES) or len(widths) != len(keys) or len(set(keys)) < 2:
        raise ValueError("Choose one parent per block and at least two distinct parents")
    current = parents[keys[-1]].curve
    points, joins, position = [], [], 0
    for i, center in enumerate(GATES):
        if keys[i] == keys[i - 1]:
            continue
        new = parents[keys[i]].curve
        join = transition(current, new, center, widths[i], scale)
        if join.left < position:
            raise ValueError("Overlapping connectors")
        points.extend(current.points[position:join.left + 1])
        points.extend(join.inside)
        joins.append(dict(center_m=center, start_m=join.start_m, end_m=join.end_m,
                          before=keys[i - 1], after=keys[i], inserted=len(join.inside)))
        current, position = new, join.right
    points.extend(current.points[position:])
    return points, joins


class Parent:
    """Summarize a single measured screen. Only its submitted coordinates may enter a child."""
    def __init__(self, course, engine, points, path, info):
        if not info["eligible"]:
            raise ValueError("Require a clean parent screen")
        self.curve = Curve(course, points)
        self.footprint = approach.Footprint(course, points, path)
        self.info = info
        measured = [(locate(course, p), p["t"]) for p in path]
        times = diagnose.durations(measured, course.length, info["rolling_s"], GATES)
        model = model_splits(self.curve.stations, headroom.predict(points, engine), course.length)
        observed = profile.Profile(course, path)
        self.blocks = []
        for i, s in enumerate(GATES):
            support = min(row.overlap for row, _ in self.footprint.bounds if block(row.s) == i)
            self.blocks.append(dict(start_m=s, measured_s=times[i], expected_s=model[i],
                                    min_support_m=support, entry_mps=observed.at(s)["v"]))


def projected_support(course, parents, keys, points, joins):
    """Require the unchanged block's footprint and both forecasts across each transition."""
    target = profile.Profile(course, points)
    worst = (math.inf, None, None)
    for name in sorted(set(keys)):
        connects = [(j["start_m"] - CUSHION, j["end_m"] + CUSHION) for j in joins if name in (j["before"], j["after"])]
        for row, ceiling in parents[name].footprint.bounds:
            if keys[block(row.s)] != name and not any(a <= row.s <= b for a, b in connects):
                continue
            worst = min(worst, (ceiling - row.side * approach.intersection(target, row), row.s, name))
    if not math.isfinite(worst[0]):
        raise ValueError("No compatible footprint evidence")
    return worst


def estimate(parents, keys, forecast):
    blocks = [parents[name].blocks[i] for i, name in enumerate(keys)]
    observed = sum(row["measured_s"] for row in blocks)
    nominal = sum(row["expected_s"] for row in blocks)
    mismatches = [row["entry_mps"] - parents[keys[i - 1]].blocks[i]["entry_mps"]
                  for i, row in enumerate(blocks)]
    return dict(block_sum_s=observed, nominal_sum_s=nominal, entry_mismatch_mps=mismatches,
                corrected_s=observed + forecast.nominal_s - nominal)


def assess(course, original, engine, parents, keys, widths, scale):
    points, joins = connect(parents, keys, widths, scale)
    margin = generate.geometry_check({"path": points}, original, course)
    if margin < direct.PAINT:
        raise ValueError("Insufficient sampled paint clearance")
    overlap, at, parent = projected_support(course, parents, keys, points, joins)
    if overlap < RESERVE:
        raise ValueError(f"Projected support {overlap:.4f} m near {at:.1f} m from {parent}")
    f = direct.forecast(points, engine)
    metrics = dict(joins=joins, paint_m=margin, min_support_m=overlap, min_at_m=at, limiting_parent=parent,
                   points=len(points), nominal_s=f.nominal_s, score_s=f.score_s, **estimate(parents, keys, f))
    return points, metrics
