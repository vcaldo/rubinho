"""An optimistic distance and speed budget for the ordered painted corridor."""
import argparse
import math
from pathlib import Path

from shared import telemetry
from . import archive, bench, envelope, evidence, profile
from .geometry import cross, dot

RELAX = 1.9  # dimensionless over-relaxation of one gate coordinate
PASSES = 1000  # full sweeps before accepting a wider certificate gap
TOLERANCE = 0.00001  # m maximum desired gap between lower and feasible length
BANDS = (80, 100, 120, 140)  # km/h thresholds on adjacent-gate average XY speed


def certificate(gates, points):
    """Project every segment onto a unit vector, then minimize over each gate separately."""
    chords = [q - p for p, q in zip(points, points[1:])]
    axes = [0j] + [v / max(abs(v), 1e-12) for v in chords] + [0j]
    lower = sum(dot(g.center, a - b) - g.extent(a - b) for g, a, b in zip(gates, axes, axes[1:]))
    return lower, sum(map(abs, chords))


def shortest(gates):
    """Draw a short open polygon, with a lower certificate independent of convergence."""
    if len(gates) < 2:
        raise ValueError("Need at least two gates")
    if any(abs(abs(g.left) - 1) > 1e-9 or g.radius < 0 for g in gates):
        raise ValueError("Provide unit gate directions and nonnegative half-widths")
    points = [g.center for g in gates]
    last = len(points) - 1
    for step in range(1, PASSES + 1):
        for i, g in enumerate(gates):
            if i in (0, last):
                goal = dot(points[1 if i == 0 else last - 1] - g.center, g.left)
            else:
                a, b = points[i - 1] - g.center, points[i + 1] - g.center
                x, y = abs(cross(a, g.left)), abs(cross(b, g.left))
                # Reflect one neighbor if they are on the same side of the supporting line.
                desired = (a * y + b * x) / (x + y) if x + y > 0 else (a + b) / 2
                current = dot(points[i] - g.center, g.left)
                goal = current + RELAX * (dot(desired, g.left) - current)
            points[i] = g.center + g.left * max(-g.radius, min(g.radius, goal))
        if step % 10 == 0:
            lower, upper = certificate(gates, points)
            if upper - lower < TOLERANCE:
                break
    lower, upper = certificate(gates, points)
    return dict(passes=step, lower_m=lower, feasible_m=upper,
                offsets_m=[dot(p - g.center, g.left) for g, p in zip(gates, points, strict=True)])


def budgets(distance, target, speed, thresholds=BANDS):
    """At time T and speed cap V, allow instantaneous transitions between any two speeds."""
    if min(distance, target, speed) <= 0 or any(not 0 <= t / 3.6 < speed for t in thresholds):
        raise ValueError("Check distance, target, speed cap and band thresholds")
    if distance > target * speed:
        return None
    return {str(t): min(target, (speed * target - distance) / (speed - t / 3.6)) for t in thresholds}


def measure(gates, path):
    crossings = envelope.crossings(gates, path)
    if crossings is None:
        return dict(all_gates=False)
    windows = [(u - t, abs(y - x) / (u - t)) for (t, x), (u, y) in zip(crossings, crossings[1:])]
    return dict(all_gates=True, length_m=sum(v * dt for dt, v in windows),
                elapsed_s=sum(dt for dt, _ in windows), max_adjacent_mps=max(v for _, v in windows),
                below_s={str(t): sum(dt for dt, v in windows if v < t / 3.6) for t in BANDS})


def analyze(work):
    rows = evidence.records(work)
    selected = bench.read(work / "campaign-state.json")["best"]
    check = evidence.validation(rows, selected["line"], selected["stage"])
    if check != selected or not check["confirmed"] or check["base"] != "seam":
        raise ValueError("Complete and verify the alternating series first")
    target = check["threshold_s"]
    course = archive.calibration(work)
    tests = []
    for extension in (envelope.EXTENSION, envelope.WIDE_EXTENSION):
        gates = envelope.gates(course, extension)
        chain = shortest(gates)
        bound = chain["lower_m"]
        measurements = []
        for row in rows:
            if row["stage"] != check["stage"] or not evidence.eligible(row):
                continue
            path = profile.measured(work, row)["path"]
            data = measure(gates, path)
            measurements.append(dict(id=row["id"], line=row["line"], **data))
        tests.append(dict(extension_m=extension, gate_count=len(gates), shortest=chain,
                          required_mean_kmh=3.6 * bound / target, cap_mps=envelope.BASE_SPEED,
                          allowed_below_s=budgets(bound, target, envelope.BASE_SPEED), measurements=measurements))
    return dict(version="interlagos-distance-v1", protocol_sha256=bench.digest((work / "protocol.json").read_bytes()),
                validation=check, tests=tests)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--work", type=Path, required=True)
    args = parser.parse_args()
    result = analyze(args.work)
    telemetry.write_json(args.work / "speed-budget.json", result)
    for case in result["tests"]:
        print(f"Gate extension {case['extension_m']:g} m per side, length at least "
              f"{case['shortest']['lower_m']:.3f} m, mean at least {case['required_mean_kmh']:.3f} km/h")
        if case["allowed_below_s"] is not None:
            print(f"Allowed seconds by speed band {case['allowed_below_s']}")
