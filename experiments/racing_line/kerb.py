"""Audit extended primary proposals against paved shoulders, kerbs and translated wheel evidence."""
import math
from dataclasses import asdict

from shared import telemetry
from . import bench, generate, geometry as geo, limits

VERSION = "interlagos-kerb-target-1"
LIMIT = 0.90  # m maximum requested displacement beyond the stripe on a kerb
PAVING = 0.55  # m on an apron adjacent to the stripe
PAINT_WIDTH = 0.40  # m, small unclassified strip before mapped outside terrain
HARD_PROBE = 0.48  # m beyond paint to classify a point within that strip
LOWEST = 0.045  # m of predicted supporting tyre overlap, a search filter
LONG_CHORD = 24.0  # m, below the estimated high-speed half-second subdivision distance
MESH = "interlagos-variable-grid-1"
REACH = "interlagos-kerb-compensation-1"
EXTENDED_KERB = 2.15  # m maximum aim over continuous kerbing with expected support
REACH_FLOOR = 0.12  # m minimum translated measured overlap for long kerb reaches
PROBE_STEP = 0.10  # m spacing for internal kerb checks beyond the original allowance


class Target:
    """Only for verifying proposed chords. Never use this adapter for measured contact."""

    def __init__(self, track, *, compensate=False):
        self.track = track
        self.length = track.length
        self.locate = track.locate
        self.sections = track.sections
        self.segments = track.segments
        self.terrain = geo.Terrain(track)
        self.minimum = math.inf
        self.compensate = compensate

    def clearance(self, x, y, i):
        d = self.track.clearance(x, y, i)
        if d is None:
            return None
        self.minimum = min(self.minimum, d)
        if d >= 0:
            return d
        if limits.pit_clearance(self.track, x, y, i) is not None:
            return d
        a, b, c, e, _ = self.sections[i]
        n = complex(c - a, e - b)
        p = complex(x, y)
        if geo.dot(p - complex(a + c, b + e) / 2, n) < 0:
            n = -n
        cover = self.terrain.at(p)
        if not cover and d >= -PAINT_WIDTH:
            cover = self.terrain.at(p + (HARD_PROBE + d) * n / abs(n))
        if cover & {"grass", "gravel"}:
            return d
        if "kerb" in cover:
            if self.compensate and d < -LIMIT:
                # The closest edge can hide a narrow gap between the stripe and a distant kerb.
                length = -d-HARD_PROBE
                count = max(1, math.ceil(length/PROBE_STEP))
                for j in range(1, count+1):
                    section = self.terrain.at(p-(j*length/count)*n/abs(n))
                    if "kerb" not in section or section & {"grass", "gravel"}:
                        return d+LIMIT
                return d+EXTENDED_KERB
            return d + LIMIT
        if "paving" in cover:
            return d + PAVING
        return d


def inspection_copy(line):
    """Split only for the frozen v1 checker. Keep the same sub-metre probe locations."""
    points = line["path"]
    work = []
    for p, q in zip(points, points[1:]+points[:1]):
        work.append(p)
        length = abs(geo.xy(q)-geo.xy(p))
        if length > LONG_CHORD + 0.1:
            raise ValueError("Excessive chord length")
        if length > generate.MAX_SPACING:
            # One existing probe becomes the join. For n=floor(length)+1 and any
            # 0<k<n the checker samples k segments on a length of k*length/n.
            count = int(length)+1
            ratio = (count//2)/count
            work.append({key:p[key]+ratio*(q[key]-p[key]) for key in "xyz"})
    return dict(line, path=work)


def check(line, original, course):
    """Keep the original validation for all other proposals and all existing studies."""
    if "kerb_target" not in line:
        return generate.geometry_check(line, original, course)
    request = line["kerb_target"]
    if (request.get("version") != VERSION or not math.isfinite(request["overlap_m"])
            or request["overlap_m"] < LOWEST):
        raise ValueError("Check proposal version and predicted supporting tyre margin")
    if "reach" in request:
        if request["reach"] != REACH or request["overlap_m"] < REACH_FLOOR:
            raise ValueError("Check extended kerb reach and translated support")
        target = Target(course, compensate=True)
    else:
        target = Target(course)
    if "mesh" in request:
        if request["mesh"] != MESH:
            raise ValueError("Check variable spacing version")
        # Inspect the complete straight segments at the same density, including the closing chord.
        generate.geometry_check(inspection_copy(line), original, target)
    else:
        generate.geometry_check(line, original, target)
    return round(target.minimum, 3)


def line_data(source, original, points, course, recipe, overlap, where, *, mesh=False, compensate=False):
    request = dict(version=VERSION, overlap_m=overlap, limiting_at_m=where)
    if mesh:
        request["mesh"] = MESH
    if compensate:
        request["reach"] = REACH
    result = dict(schema=generate.SCHEMA, level=bench.LEVEL, source_file=source.name,
                  source_sha256=bench.digest(source.read_bytes()), recipe=asdict(recipe),
                  info={k: original["info"][k] for k in ("distance_m", "time_s")}, path=points, kerb_target=request)
    result["minimum_stripe_m"] = check(result, original, course)
    result["length_m"] = round(sum(map(telemetry.distance, points, points[1:] + points[:1])), 3)
    return result
