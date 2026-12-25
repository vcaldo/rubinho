"""Choose geometric point density using approach speeds and measured contact on the primary lap."""
import argparse
import math
from dataclasses import asdict, dataclass
from pathlib import Path

from bench import ai as ai_lap
from . import archive, bench, campaign, control, direct, evidence, generate, geometry as geo
from . import limits, power, preview, profile, response, solver

VERSION = "interlagos-primary-v4"
OUTLINE_VERSION = "interlagos-primary-v4.1"
RATIOS = (0.68, 0.76, 0.82, 0.86, 0.90, 0.925)  # fractions of the approach threshold
SAGITTAS = (0.15, 0.22, 0.30)  # m maximum nominal arc-to-chord displacement
HARD_RATIO = 0.99  # maximum permitted chord-to-split threshold ratio
MARGIN = 0.28  # m minimum translated supporting overlap
EXTRA = 0.04  # m added to clear an active footprint constraint
BUMP_WIDTH = 52.0  # m on each side of a local correction
MAX_BUMP = 0.80  # m maximum single correction
MAX_BUMPS = 18  # maximum number of corrections before rejecting a proposal
BRACKET = 44.0  # m in either direction when intersecting the submitted chords


@dataclass(frozen=True)
class Bound:
    s: float
    center: complex
    normal: complex
    side: int
    overlap: float


def intersection(line, row):
    """Measure a signed lateral distance on the actual chord crossing the normal."""
    s = row.s
    points = line.section(s - BRACKET, s + BRACKET)
    if s < BRACKET:
        points = line.section(line.length + s - BRACKET, line.length) + points
    if s + BRACKET >= line.length:
        points += line.section(0, s + BRACKET - line.length)
    for p, q in zip(points, points[1:]):
        a, b = geo.xy(p) - row.center, geo.xy(q) - row.center
        x, y = geo.cross(a, row.normal), geo.cross(b, row.normal)
        if x <= 0 < y:
            return geo.dot(a + x / (x - y) * (b - a), row.normal)
    raise ValueError(f"No forward chord near station {s:.1f} m")


def worst_outline(course, points):
    """Find the smallest paint clearance at the same subdivision as the geometry check."""
    path = list(map(geo.xy, points))
    worst = (math.inf, None, None)
    for a, b in zip(path, path[1:] + path[:1]):
        count = int(abs(b - a)) + 1
        for j in range(count):
            point = a + (b - a) * (j / count)
            found = course.locate(point.real, point.imag)
            if not found:
                raise ValueError("Unprojectable candidate")
            i, s = found
            margin = course.clearance(point.real, point.imag, i)
            if margin is None:
                margin = limits.pit_clearance(course, point.real, point.imag, i)
                if margin is None:
                    raise ValueError("Unknown paint and pit geometry")
            if margin < worst[0]:
                x, y, u, v, _ = course.sections[i]
                side = 1 if geo.dot(point - complex(x + u, y + v) / 2, complex(u - x, v - y)) >= 0 else -1
                worst = (margin, s, side)
    return worst


class Footprint:
    """Hold the observed car response fixed while translating its support along each normal."""
    def __init__(self, course, points, path):
        line = profile.Profile(course, points)
        self.course = course
        self.bounds = []
        for p in path:
            found = course.locate(p["x"], p["y"])
            if not found:
                raise ValueError("Missing car projection")
            i, s = found
            a, b, x, y, _ = course.sections[i]
            vector = complex(x - a, y - b)
            normal = vector / abs(vector)
            support = limits.frame(course, p, i)[2]
            if support is None:
                raise ValueError(f"No hard-surface evidence near station {s:.1f} m")
            side = 1 if geo.dot(geo.xy(p) - complex(a + x, b + y) / 2, normal) >= 0 else -1
            row = Bound(s, geo.xy(p), normal, side, support)
            self.bounds.append((row, support + side * intersection(line, row)))

    def worst(self, points):
        target = profile.Profile(self.course, points)
        return min((ceiling - row.side * intersection(target, row), row.s, row.side)
                   for row, ceiling in self.bounds)

    def protect(self, points, floor, outline=None):
        """Correct the largest predicted shortfall first and recheck all frames after each change."""
        path = list(map(geo.xy, points))
        grid = geo.distances(path)
        normals = [1j * t for t in geo.tangents(path)]
        stations = [self.course.locate(p.real, p.imag)[1] for p in path]
        history = []
        for _ in range(MAX_BUMPS + 1):
            overlap, where, side = self.worst(points)
            shortfall, reason = floor - overlap, "wheel"
            if outline is not None:
                clearance, at, edge = worst_outline(self.course, points)
                if outline - clearance > max(0, shortfall):
                    shortfall, where, side, reason = outline - clearance, at, edge, "outline"
            if shortfall <= 0:
                return points, overlap, where, history
            distance = -side * (floor + EXTRA - overlap if reason == "wheel" else shortfall + EXTRA)
            if abs(distance) > MAX_BUMP or len(history) == MAX_BUMPS:
                raise ValueError(f"Excessive footprint correction near {where:.1f} m")
            i = min(range(len(path)), key=lambda j: abs(math.remainder(stations[j] - where, self.course.length)))
            points = direct.shift(points, grid, normals, grid[i], BUMP_WIDTH, distance)
            history.append(dict(at_m=where, before_m=overlap if reason == "wheel" else clearance, shift_m=distance))
            if outline is not None:
                history[-1]["constraint"] = reason
        raise AssertionError("Correction loop did not finish")


def context(manifest, folder, parent):
    """Use a completed primary screen. A validation run can never be the parent."""
    entry = next(s for s in bench.read(manifest)["samples"] if s["group"] == "primary")
    source = Path(entry["input"])
    if bench.digest(source.read_bytes()) != entry["input_sha256"]:
        raise ValueError("The primary source changed")
    rows = [r for r in evidence.records(folder) if r["stage"] in ("reference", "search")]
    control.verify(folder, source, rows)
    refs = [r for r in rows if r["stage"] == "reference"]
    if evidence.reference(rows) != bench.read(Path(entry["work"]) / "reference.json"):
        raise ValueError("Different initial primary reference")
    calibration = profile.representative(refs, "seam")
    engine = power.Engine.from_lap(profile.measured(folder, calibration)["path"])
    selected = [r for r in rows if r["stage"] == "search" and r["line"] == parent and r["status"] == "finished"]
    if len(selected) != 1:
        raise ValueError(f"Need one completed search for {parent}")
    row = selected[0]
    course = archive.calibration(folder)
    path = profile.measured(folder, row)["path"]
    points = response.target(folder, source, row)
    data = bench.read(folder / "lines" / (parent + ".json"))
    points[0] = data["path"][0].copy()
    parent_data = dict(work=folder.as_posix(), line=parent, id=row["id"], script_sha256=row["script_sha256"],
                       rolling_sha256=evidence.rolling(row)["sha256"], rolling_s=row["rolling_lap_s"],
                       eligible=evidence.eligible(row), calibration_id=calibration["id"])
    return source, course, engine, points, path, parent_data


def build(manifest, folder, key, output, name, floor=MARGIN, ratios=RATIOS, outline=None):
    if not 0.15 <= floor <= 1.0 or not name.replace("-", "").isalnum():
        raise ValueError("Check the support floor and proposal name")
    source, course, engine, parent, path, info = context(manifest, folder, key)
    original = ai_lap.load_lap(source)[1]
    measured = profile.Profile(course, path)
    curve = preview.Curve(parent, engine, course, measured)
    log = dict(version=VERSION, source_sha256=bench.digest(source.read_bytes()), parent=info, floor_m=floor,
               ratios=list(ratios), sagittas=list(SAGITTAS), alternatives=[], selected=None)
    if outline is not None:
        if not direct.PAINT <= outline <= 0.6:
            raise ValueError("Outline reserve must be between 0.01 and 0.60 m")
        log.update(version=OUTLINE_VERSION, outline_m=outline)
    footprint = Footprint(course, parent, path)
    winner = None
    for ratio in ratios:
        for sagitta in SAGITTAS:
            entry = dict(ratio=ratio, sagitta_m=sagitta)
            log["alternatives"].append(entry)
            try:
                points = curve.sample(ratio, sagitta)
                points, overlap, where, changes = footprint.protect(points, floor, outline)
                entry.update(changes=changes, points=len(points), predicted_overlap_m=overlap, minimum_at_m=where)
                paint = generate.geometry_check({"path": points}, original, course)
                params = preview.describe(course, engine, points, measured)
                entry.update(paint_m=paint, exposure=params, **asdict(direct.forecast(points, engine)))
                if paint < direct.PAINT:
                    raise ValueError("Insufficient clearance of the rounded target")
                if max(params["max_ratio"], params["from_trace_max_ratio"]) > HARD_RATIO:
                    raise ValueError("Chord too close to the estimated planner split threshold")
            except (ai_lap.McpError, ValueError) as error:
                entry["rejected"] = str(error)
                continue
            if winner is None or entry["score_s"] < log["selected"]["score_s"]:
                log["selected"], winner = entry, points
    campaign.freeze(output / "offline" / (name + ".json"), log)
    if winner is None:
        print(f"{name} rejected at every spacing")
        return
    spacing = geo.distances(list(map(geo.xy, winner)))[-1] / len(winner)
    line = generate.line_data(source, original, winner, course, solver.Recipe(spacing=spacing))
    line.update(approach=dict(version=log["version"], parent=info, floor_m=floor, selected=log["selected"]))
    if outline is not None:
        line["approach"]["outline_m"] = outline
    generate.save(output / "lines" / (name + ".json"), line)
    return log["selected"]


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", type=Path, default=Path("experiments/samples.json"))
    parser.add_argument("--from-work", type=Path, required=True)
    parser.add_argument("--output", type=Path, default=Path("experiments/primary-preview"))
    parser.add_argument("--parent", required=True, help="an existing primary search")
    parser.add_argument("--floor", type=float, default=MARGIN)
    parser.add_argument("--outline", type=float, help="correct sampled paint deficits before ranking, in metres")
    parser.add_argument("--ratios", type=float, nargs="+", default=RATIOS)
    parser.add_argument("name")
    args = parser.parse_args()
    choice = build(args.manifest, args.from_work, args.parent, args.output, args.name, args.floor, args.ratios, args.outline)
    if choice:
        print(f'Predicted {choice["nominal_s"]:.3f} s, support {choice["predicted_overlap_m"]:.3f} m, '
              f'approach ratio {choice["ratio"]:.3f}')
