"""Conditional time bounds from painted cross sections and window-average velocities.

This offline diagnostic does not generate a line or participate in eligibility.
The assumptions are testable on sampled traces, not hard limits on BeamNG.
"""
import argparse
import math
from dataclasses import dataclass
from pathlib import Path

from shared import telemetry
from . import archive, bench, evidence, profile
from .geometry import dot, xy

STEP = 10.0  # m between dashboard stations considered as cross sections
START = 30.0  # m after the calibration origin, clear of the sampled timing gate
END_GAP = 20.0  # m before the calibration origin, omit the wrap
EXTENSION = 2.0  # m beyond either painted edge for the measured vehicle reference
MIN_ARM = 35.0  # m minimum station difference for a velocity window
MAX_SPAN = 380.0  # m maximum station difference for any interval
SPEEDS = (51.0, 52.0, 55.0)  # m/s sensitivity scenarios for interval speed
ACCELERATIONS = (10.0, 12.0, 15.0, 20.0)  # m/s² interval acceleration scenarios
BASE_SPEED = 52.0  # m/s for the detailed partition
BASE_ACCEL = 15.0  # m/s² for the detailed partition
WIDE_EXTENSION = 5.5  # m beyond each stripe in the clearance sensitivity check
LONG_SPAN = 1200.0  # m, include whole straights in the speed-independent check
TURN_ACCEL = 11.0  # m/s² for the speed-independent scenario
DISCOUNTS = tuple(i / 10 for i in range(1, 39))  # s allowed per interval that violates the acceleration assumption
CHECKS = (10.0, 11.0, 12.0, 15.0)  # m/s² window acceleration thresholds for counting distinct violations


@dataclass(frozen=True)
class Gate:
    s: float
    center: complex
    left: complex
    radius: float

    def extent(self, axis):
        return abs(dot(axis, self.left)) * self.radius


def gates(track, extension=EXTENSION):
    """Retain trusted gates away from both ends of a measured rolling lap."""
    locations, next_s = [], START
    for (_, _, _, _, _, s), (x, y, u, v, reliable) in zip(track.segments, track.sections, strict=True):
        if not reliable or s < next_s or s > track.length - END_GAP:
            continue
        a, b = complex(x, y), complex(u, v)
        locations.append(Gate(s, (a + b) / 2, (b - a) / abs(b - a), abs(b - a) / 2 + extension))
        next_s = s + STEP
    return locations


def distance(a, b):
    """Minimum projected forward displacement between two cross sections."""
    shift = b.center - a.center
    if not shift:
        return 0.0
    direction = shift / abs(shift)
    return max(0.0, abs(shift) - a.extent(direction) - b.extent(direction))


def bend(a, b, c):
    """Lower bound on duration times sqrt(acceleration), using one common unit axis."""
    incoming, outgoing = a.center - b.center, c.center - b.center
    if not incoming or not outgoing:
        return 0.0
    axis = incoming / abs(incoming) + outgoing / abs(outgoing)
    if abs(axis) < 1e-10:
        return 0.0
    axis /= abs(axis)
    common = b.extent(axis)
    first = dot(incoming, axis) - a.extent(axis) - common
    last = dot(outgoing, axis) - c.extent(axis) - common
    if min(first, last) <= 0:
        return 0.0
    # Change of projected mean velocity is at least first / t1 + last / t2.
    # Cauchy-Schwarz gives the bound without guessing how t1 + t2 is split.
    return math.sqrt(2) * (math.sqrt(first) + math.sqrt(last))


@dataclass(frozen=True)
class Arc:
    start: int
    end: int
    via: int | None
    length: float
    turn: float

    def time(self, speed, accel):
        return max(self.length / speed, self.turn / math.sqrt(accel))


class Envelope:
    def __init__(self, locations, max_span=MAX_SPAN):
        self.gates = locations
        self.max_span = max_span
        self.arcs = [[] for _ in locations]
        for j, b in enumerate(locations):
            for i in range(j - 1, -1, -1):
                a = locations[i]
                if b.s - a.s > max_span:
                    break
                if b.s - a.s < MIN_ARM:
                    continue
                turns = ((bend(a, locations[k], b), k) for k in range(i + 1, j)
                         if min(locations[k].s - a.s, b.s - locations[k].s) >= MIN_ARM)
                turn, via = max(turns, default=(0.0, None))
                self.arcs[j].append(Arc(i, j, via if turn else None, distance(a, b), turn))

    def solve(self, speed, accel):
        """Longest chain of nonoverlapping time inequalities, with free gaps."""
        if min(speed, accel) <= 0 or not self.gates:
            raise ValueError("Require positive limits and a nonempty gate set")
        best = [0.0] * len(self.gates)
        previous = [None] * len(self.gates)
        for j in range(1, len(best)):
            best[j] = best[j - 1]
            for arc in self.arcs[j]:
                duration = best[arc.start] + arc.time(speed, accel)
                if duration > best[j]:
                    best[j], previous[j] = duration, arc
        chosen, j = [], len(best) - 1
        while j > 0:
            arc = previous[j]
            if arc:
                chosen.append(arc)
                j = arc.start
            else:
                j -= 1
        return best[-1], chosen[::-1]

    def required(self, speed, target):
        """Necessary interval acceleration for the bound to allow the target."""
        if target <= 0:
            raise ValueError("Use a positive target time")
        if self.solve(speed, math.inf)[0] > target:
            return None
        low, high = 0.0, 1.0
        while self.solve(speed, high)[0] > target:
            high *= 2
        for _ in range(32):
            mid = (low + high) / 2
            if self.solve(speed, mid)[0] > target:
                low = mid
            else:
                high = mid
        return high

    def speed_distances(self):
        """Lower-bound distance inside each arc using any disjoint chain of shorter projections."""
        distances = {}
        for i in range(len(self.gates)):
            best = [0.0] * len(self.gates)
            for j in range(i + 1, len(self.gates)):
                if self.gates[j].s - self.gates[i].s > self.max_span:
                    break
                best[j] = best[j - 1]
                for arc in self.arcs[j]:
                    if arc.start < i:
                        break
                    best[j] = max(best[j], best[arc.start] + arc.length)
                distances[i, j] = best[j]
        return distances

    def exceptions(self, distances, speed, accel, target, discounts=DISCOUNTS):
        """How many disjoint windows must exceed accel if speed is respected?"""
        if not self.gates or not discounts or min(speed, accel, target, *discounts) <= 0:
            raise ValueError("Require a nonempty gate set and positive limits, times and discounts")
        if self.solve(speed, math.inf)[0] > target:
            return dict(speed_mps=speed, acceleration_mps2=accel, speed_alone=True)
        costs = [[(arc, distances[arc.start, arc.end] / speed, arc.turn / math.sqrt(accel))
                  for arc in group] for group in self.arcs]
        strongest, record = -math.inf, None
        for cap in discounts:
            best, previous = [0.0] * len(self.gates), [None] * len(self.gates)
            for j in range(1, len(self.gates)):
                best[j] = best[j - 1]
                for arc, floor, turn in costs[j]:
                    value = max(floor, min(floor + cap, turn))
                    total = best[arc.start] + value
                    if total > best[j]:
                        best[j], previous[j] = total, (arc, floor, value)
            ratio = (best[-1] - target) / cap
            if ratio <= strongest:
                continue
            intervals, j = [], len(self.gates) - 1
            while j:
                if previous[j] is None:
                    j -= 1
                    continue
                arc, floor, cost = previous[j]
                intervals.append(dict(start_m=self.gates[arc.start].s, end_m=self.gates[j].s,
                                      via_m=self.gates[arc.via].s if cost > floor else None,
                                      speed_floor_s=floor, capped_s=cost))
                j = arc.start
            strongest = ratio
            # Do not infer an extra violation from rounding at an integer boundary.
            count = max(0, math.ceil((best[-1] - target - 1e-8) / cap))
            record = dict(speed_mps=speed, acceleration_mps2=accel, speed_alone=False,
                          discount_s=cap, capped_bound_s=best[-1], necessary_disjoint_windows=count,
                          intervals=intervals[::-1])
        return record

    def partition(self, speed, accel):
        total, chosen = self.solve(speed, accel)
        details = []
        for arc in chosen:
            use_turn = arc.turn / math.sqrt(accel) > arc.length / speed
            details.append(dict(start_m=self.gates[arc.start].s, end_m=self.gates[arc.end].s,
                                via_m=self.gates[arc.via].s if use_turn else None,
                                min_s=arc.time(speed, accel)))
        return dict(speed_mps=speed if math.isfinite(speed) else None,
                    acceleration_mps2=accel, bound_s=total, intervals=details)

    def check(self, points):
        """Measure the same window quantities independently on a rolling trace."""
        crossing = crossings(self.gates, points)
        if crossing is None:
            return dict(all_gates=False)
        peak_speed = peak_accel = 0.0
        peak_turn = None
        for group in self.arcs:
            for arc in group:
                i, j, k = arc.start, arc.end, arc.via
                ta, pa = crossing[i]
                tb, pb = crossing[j]
                peak_speed = max(peak_speed, abs(pb - pa) / (tb - ta))
                if k is None:
                    continue
                tm, pm = crossing[k]
                delta = (pb - pm) / (tb - tm) - (pm - pa) / (tm - ta)
                accel = 2 * abs(delta) / (tb - ta)
                if accel > peak_accel:
                    peak_accel = accel
                    peak_turn = [self.gates[m].s for m in (i, k, j)]
        return dict(all_gates=True, peak_window_speed_mps=peak_speed,
                    peak_window_acceleration_mps2=peak_accel, peak_interval_m=peak_turn)


def crossings(locations, points):
    """Interpolate signed plane crossings in order using only measured samples."""
    index, result = 0, []
    for gate in locations:
        direction = -1j * gate.left
        while index + 1 < len(points):
            p, q = points[index:index + 2]
            a, b = xy(p), xy(q)
            x, y = dot(a - gate.center, direction), dot(b - gate.center, direction)
            if x <= 0 < y:
                u = -x / (y - x)
                pos = a + (b - a) * u
                time = p["t"] + (q["t"] - p["t"]) * u
                if abs(pos - gate.center) <= gate.radius and (not result or time > result[-1][0]):
                    result.append((time, pos))
                    break
            index += 1
        else:
            return None
    return result


def sensitivity(course, traces, target, extension, span, speed, accel):
    """Audit the exact measurement windows used in an alternate partition."""
    model = Envelope(gates(course, extension), span)
    partition = model.partition(speed, accel)
    if math.isfinite(speed):
        required = model.required(speed, target)
    else:
        # All positive costs scale as 1 / sqrt(A) when the distance-only cost is zero.
        required = (model.solve(math.inf, 1.0)[0] / target)**2
    return dict(extension_m=extension, max_span_m=span, detail=partition,
                required_acceleration_mps2=required,
                measurements=[dict(id=k, **model.check(points)) for k, points in traces])


def analyze(folder, rows, target):
    """Only compare the conditional bound with verified rolling laps in this work directory."""
    course = archive.calibration(folder)
    model = Envelope(gates(course))
    results, traces = [], []
    for row in rows:
        if not evidence.eligible(row):
            continue
        # Only the clock and horizontal projection enter the motion inequalities.
        path = [dict(t=p["t"], x=p["x"], y=p["y"]) for p in profile.measured(folder, row)["path"]]
        traces.append((row["id"], path))
        check = model.check(path)
        results.append(dict(id=row["id"], line=row["line"], stage=row["stage"],
                            time_s=row["rolling_lap_s"], **check))
    return dict(schema="rubinho.envelope/1", protocol_sha256=bench.digest((folder / "protocol.json").read_bytes()),
                role="Conditional feasibility diagnostic only. The limits are assumptions, not game constants.",
                target_s=target, gates=len(model.gates), extension_m=EXTENSION,
                min_arm_m=MIN_ARM, max_span_m=MAX_SPAN, measurements=results,
                scenarios=[dict(speed_mps=v, required_acceleration_mps2=model.required(v, target),
                                bounds=[dict(acceleration_mps2=a, minimum_s=model.solve(v, a)[0])
                                        for a in ACCELERATIONS]) for v in SPEEDS],
                detail=model.partition(BASE_SPEED, BASE_ACCEL),
                wide_gates=sensitivity(course, traces, target, WIDE_EXTENSION, MAX_SPAN, BASE_SPEED, BASE_ACCEL),
                no_speed_cap=sensitivity(course, traces, target, EXTENSION, LONG_SPAN, math.inf, TURN_ACCEL))


def exceptions(folder, target, series):
    """Keep the original validation diagnostic intact and link the supplement to its bytes."""
    path = folder / "envelope.json"
    original = bench.read(path)
    if original["series"] != series or original["target_s"] != target:
        raise ValueError("Select the same measured series as envelope.json")
    if original["protocol_sha256"] != bench.digest((folder / "protocol.json").read_bytes()):
        raise ValueError("The protocol differs from the original envelope")
    model = Envelope(gates(archive.calibration(folder)))
    distances = model.speed_distances()
    bounds = [model.exceptions(distances, BASE_SPEED, accel, target) for accel in CHECKS]
    telemetry.write_json(folder / "exception-bounds.json", dict(
        envelope_sha256=bench.digest(path.read_bytes()), target_s=target, series=series,
        assumption="All modeled gates crossed in order, speed bound on every interval.", bounds=bounds))
    for r in bounds:
        print(f"At {BASE_SPEED:g} m/s, at least {r.get('necessary_disjoint_windows', 'unknown')} disjoint "
              f"windows above {r['acceleration_mps2']:g} m/s² required for {target:.6f} s")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--work", type=Path, required=True)
    parser.add_argument("--series", help="use the validation baseline of a complete series instead of screening")
    parser.add_argument("--exceptions", action="store_true", help="supplement an existing envelope for that series")
    args = parser.parse_args()
    rows = evidence.records(args.work)
    target = evidence.reference(rows)["threshold_s"]
    if args.series:
        stage = "validation-" + args.series
        choice = next((r["line"] for r in rows if r["stage"] == stage and r["line"] != "seam"), None)
        if not choice or not (result := evidence.validation(rows, choice, stage))["confirmed"]:
            parser.error("Choose a completed alternating series")
        target = result["threshold_s"]
    if args.exceptions:
        exceptions(args.work, target, args.series)
        return
    data = analyze(args.work, rows, target)
    data["series"] = args.series
    telemetry.write_json(args.work / "envelope.json", data)
    covered = [r for r in data["measurements"] if r["all_gates"]]
    print(f"{len(covered)} of {len(data['measurements'])} eligible rolling laps crossed all {data['gates']} gates")
    if covered:
        print(f"Peak measured window speed {max(r['peak_window_speed_mps'] for r in covered):.3f} m/s")
        print(f"Peak measured window acceleration {max(r['peak_window_acceleration_mps2'] for r in covered):.3f} m/s²")
    for item in data["scenarios"]:
        required = item["required_acceleration_mps2"]
        condition = ("speed limit alone rules out the target" if required is None
                     else f"necessary window acceleration {required:.3f} m/s²")
        print(f"Target {target:.6f} s at {item['speed_mps']} m/s, {condition}")


if __name__ == "__main__":
    main()
