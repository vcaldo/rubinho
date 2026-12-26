"""Locate a human GP approach or plan an Interlagos script launch without moving a vehicle."""
import argparse
import math

from tracks import interlagos as track, registry

MAX_OFFSET = 30.0  # m either side of the requested station to find a usable script point
MIN_CLEARANCE = 1.5  # m from the vehicle centre to each calibrated stripe at placement
SPAWN_TOLERANCE = 4.0  # m, reject a safe teleport displaced by obstacles
SPAWN_SPEED = 0.5  # m/s, allow suspension settling
SPAWN_SETTLE = 0.6  # real seconds before checking the placement reset
SPAWN_DOT = 0.95  # minimum forward alignment, dimensionless


def metres(text):
    value = float(text)
    if not 0 < value < track.GP_LENGTH:
        raise argparse.ArgumentTypeError("use a positive distance shorter than the circuit in metres")
    return value


def option(parser):
    parser.add_argument("--short-start", type=metres, metavar="METRES",
                        help=f"experimental rolling start after this much of the target (try {track.SHORT_START})")


def calibration():
    return track.calibration()


def gp_guide(distance, profile=track):
    """The painted midline is in XY. Its station zero differs from the GP gate."""
    course = registry.calibration(profile)
    _, gate = course.locate(profile.GP_GATE["x"], profile.GP_GATE["y"])
    station = (gate - distance) % course.length
    for i, (x, y, dx, dy, length, start) in enumerate(course.segments):
        if start <= station < start + length:
            point = dict(x=x + dx * (station - start), y=y + dy * (station - start),
                         dir=dict(x=dx, y=dy), distance_m=distance)
            if course.heights:
                point["z"] = course.heights[i]
            return point
    raise ValueError("Invalid GP station")


def plan(points, distance):
    """Keep the original gate and all chords. Index the millimetre script sent to GE."""
    xyz = [tuple(round(p[k], 3) for k in "xyz") for p in points]
    back = 0.0
    candidates = []
    for i in range(len(xyz) - 1, -1, -1):
        back += math.dist(xyz[i], xyz[(i + 1) % len(xyz)])
        if distance is not None and i and abs(back - distance) <= MAX_OFFSET:
            candidates.append((abs(back - distance), i, back))
    if distance is None:
        return dict(mode="full", index=1, point=dict(zip("xyz", xyz[0])), distance_m=round(back, 3))
    if not 0 < distance < back:
        raise ValueError("Short start must be inside one target lap")
    course = calibration()
    for _, i, actual in sorted(candidates):
        x, y, z = xyz[i]
        found = course.locate(x, y)
        if not found or (course.clearance(x, y, found[0]) or 0) < MIN_CLEARANCE:
            continue
        # A secant through the adjacent vertices follows the grade and the recorded direction.
        tangent = [b - a for a, b in zip(xyz[i - 1], xyz[(i + 1) % len(xyz)])]
        dx, dy = course.segments[found[0]][2:4]
        if tangent[0] * dx + tangent[1] * dy <= 0:
            continue
        direction = dict(zip("xyz", (v / math.hypot(*tangent) for v in tangent)))
        return dict(mode="short", index=i + 1, requested_m=distance, distance_m=round(actual, 3),
                    point=dict(x=x, y=y, z=z), dir=direction)
    raise ValueError("No forward script point with enough stripe clearance near this short start")


def crossing(point):
    return {k: round(point[k], 4) for k in "xyzv"}
