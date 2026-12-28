"""Sweep the height-calibrated references offline with python -B -m tests.check_edges."""
import math

from shared import catalog
from tracks import registry
from .test_courses import hubs

INSIDE = -.35  # m from the stripe towards the midline
HEIGHT = .35  # m from the surface to the simulated vehicle reference point
EXCURSIONS = (2.35, 4, 5, 7)  # m beyond either calibrated stripe
# Section indices and offsets in metres at tight bends where the inside paint
# turns much more sharply than the midline. Also checked in the game VM.
BENDS = {
    registry.spa: ((183, 2.35), (190, 4), (209, 7)),
    registry.suzuka: ((1450, 7), (3414, 4)),
    registry.marina_bay: ((1762, 2.35),),
    registry.gp_strecke: ((427, 2.35), (447, 7), (804, 2.35)),
}


def across(track, index, edge, offset):
    """Measure from the actual paint along the cross section, keeping a tangent heading."""
    row = track.sections[index]
    x, y, dx, dy, _, _ = track.segments[index]
    a, b = row[edge:edge + 2]
    half = math.hypot(a - x, b - y)
    x, y = a + offset * (a - x) / half, b + offset * (b - y) / half
    return dict(x=x, y=y, z=track.heights[index] + HEIGHT, wheels=hubs(x, y, dx, dy))


def sweep(course):
    track = registry.calibration(course)
    off_course = 0
    for i in range(len(track.sections)):
        for edge in (0, 2):
            for offset in (INSIDE, *EXCURSIONS):
                p = across(track, i, edge, offset)
                location = track.locate(p["x"], p["y"], p["z"])
                if location is None:
                    off_course += 1
                rejected = location is None or all(
                    catalog.wheel_limit(track, p, w, location) == "outside" for w in p["wheels"].values())
                if rejected != (offset > 0):
                    raise AssertionError((course.LEVEL, course.LAYOUT, i, edge, offset, location))
    count = 2 * len(track.sections)
    print(registry.title(course), count, "near passes,", count * len(EXCURSIONS),
          "rejected excursions including", off_course, "off course")


if __name__ == "__main__":
    for profile in (*BENDS, registry.nordschleife):
        sweep(profile)
