"""Refine the actual rounded submission against several offline response assumptions."""
import argparse
from bisect import bisect_left, bisect_right
from dataclasses import asdict, dataclass, replace
from pathlib import Path

from bench import ai as ai_lap
from . import __main__ as cli
from . import bench, campaign, generate, geometry as geo, headroom, profile, response, variants

VERSION = "interlagos-primary-v3.1"
PASSES = ((92, 0.60), (60, 0.35), (38, 0.18), (26, 0.08))  # m, support radius and maximum offset
PROTECTED = 20  # m kept fixed on each side of the timing gate
MIN_GAIN = 0.002  # s minimum reduction in the combined score
MAX_LOSS = 0.020  # s maximum predicted regression in any individual scenario
ROUGHNESS = 100.0  # s m², price of changing absolute curvature between adjacent chords
DEFAULT_FLOOR = 0.32  # m minimum overlap expected after translation
PAINT = 0.01  # m minimum sampled clearance for the requested polyline
LOW = response.Dynamics(lateral=0.875, braking=0.87, filter_m=3.0, preview=False, headroom=0.27)
HIGH = response.Dynamics(lateral=0.925, braking=0.94, filter_m=2.1, headroom=0.39)


@dataclass(frozen=True)
class Forecast:
    score_s: float
    nominal_s: float
    low_s: float
    high_s: float

    def admissible(self, old):
        return (self.score_s <= old.score_s - MIN_GAIN and max(self.nominal_s - old.nominal_s,
                self.low_s - old.low_s, self.high_s - old.high_s) <= MAX_LOSS)


def forecast(points, engine):
    center = headroom.predict(points, engine)
    lower = response.predict(points, LOW, engine=replace(engine, loss=0.12, shift=0.235))
    upper = response.predict(points, HIGH, engine=replace(engine, loss=0.09, shift=0.18))
    k = lower.curvature
    regularizer = ROUGHNESS * sum((value - k[i - 1])**2 for i, value in enumerate(k))
    cost = 0.5 * center.time_s + 0.25 * (lower.time_s + upper.time_s) + regularizer
    return Forecast(cost, center.time_s, lower.time_s, upper.time_s)


def shift(points, grid, normals, center, width, distance):
    """Use a fixed frame for the whole search. Preserve the gate and all heights."""
    if center - width < PROTECTED or center + width > grid[-1] - PROTECTED or width <= 0:
        raise ValueError("Move overlaps the protected gate or has invalid width")
    result = points[:]
    for i in range(bisect_right(grid, center - width), bisect_left(grid, center + width)):
        weight = (1 - ((grid[i] - center) / width)**2)**3
        p = geo.xy(points[i]) + normals[i] * distance * weight
        result[i] = dict(points[i], x=round(p.real, 3), y=round(p.imag, 3))
    return result


def screen(study, proposal, floor):
    paint = generate.geometry_check({"path": proposal}, study.original, study.course)
    if paint < PAINT:
        raise ValueError("Insufficient sampled paint clearance")
    if floor is not None:
        measured = profile.Profile(study.course, proposal)
        contact, where = variants.projected_support(study.stations, study.feedback, measured)
        if contact < floor:
            raise ValueError(f"Predicted overlap {contact:.4f} m at {where:.1f} m below {floor:.3f} m")


def optimize(study, seed, floor):
    if floor is not None and not 0.2 <= floor <= 1.5:
        raise ValueError("Use a projected support floor between 0.2 and 1.5 m")
    points = seed["path"]
    screen(study, points, floor)
    path = list(map(geo.xy, points))
    grid = geo.distances(path)
    normals = [1j * t for t in geo.tangents(path)]
    score = forecast(points, study.engine)
    log = dict(version=VERSION, fit=study.fit, initial=asdict(score), floor_m=floor, passes=[])
    for width, amplitude in PASSES:
        center = width + PROTECTED
        moves, accepted = [], 0
        while center < grid[-1] - width - PROTECTED:
            best, chosen, offset = score, points, 0
            attempts = []
            for delta in (amplitude, -amplitude):
                proposal = shift(points, grid, normals, center, width, delta)
                trial = forecast(proposal, study.engine)
                record = dict(offset_m=delta, **asdict(trial))
                attempts.append(record)
                if not trial.admissible(score) or trial.score_s >= best.score_s:
                    record["rejected"] = "score"
                    continue
                try:
                    screen(study, proposal, floor)
                except (ai_lap.McpError, ValueError) as error:
                    record["rejected"] = str(error)
                    continue
                best, chosen, offset = trial, proposal, delta
            moves.append(dict(center_m=center, trials=attempts, accepted_m=offset))
            if offset:
                points, score = chosen, best
                accepted += 1
            center += width / 2
        log["passes"].append(dict(width_m=width, amplitude_m=amplitude, moves=moves, accepted=accepted,
                                  forecast=asdict(score)))
        print(f"{width} m pass, {accepted} moves, nominal {score.nominal_s:.4f} s", flush=True)
    stats = study.estimate(points)
    log.update(selected=stats, final=asdict(score))
    if floor is None:
        log["rejected"] = "Exploratory calculation without the footprint constraint. Do not submit."
        return None, log
    return points, log


def build(study, folder, seed, name, floor):
    destination = folder / "offline" / (name + ".json")
    ancestor = folder / "lines" / (seed + ".json")
    initial = bench.read(ancestor)
    if (initial["source_sha256"] != study.fit["source_sha256"]
            or initial["development"]["parent_id"] != study.fit["parent_id"]):
        raise ValueError("Seed and tracking measurements must agree")
    fingerprint = bench.digest(ancestor.read_bytes())
    points, details = optimize(study, initial, floor)
    details.update(seed=seed, seed_sha256=fingerprint)
    campaign.freeze(destination, details)
    if points is None:
        print(details["rejected"])
        return
    if points == initial["path"]:
        raise ValueError("No direct improvement was accepted")
    extra = dict(method=VERSION, seed=seed, seed_sha256=fingerprint, floor_m=floor, forecast=details["final"],
                 chosen=details["selected"])
    result = study.export(points, extra, initial["recipe"]["reserve"])
    generate.save(folder / "lines" / (name + ".json"), result)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--work", type=Path, required=True)
    parser.add_argument("--lap", type=Path, required=True)
    parser.add_argument("--folder", type=Path, required=True)
    parser.add_argument("--parent", type=cli.name, default="pace")
    parser.add_argument("--seed", type=cli.name, required=True)
    parser.add_argument("--floor", type=float, default=DEFAULT_FLOOR)
    parser.add_argument("--unconstrained-diagnostic", action="store_true", help="log only, never export a line")
    parser.add_argument("name", type=cli.name)
    args = parser.parse_args()
    if args.folder.resolve() == args.work.resolve() or args.name == args.seed:
        parser.error("Use a separate development directory and a fresh name")
    study = variants.prepare(args.work, args.lap, args.parent)
    build(study, args.folder, args.seed, args.name, None if args.unconstrained_diagnostic else args.floor)
