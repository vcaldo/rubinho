"""Offline search for a wider, controller-aware line from a measured parent."""
import argparse
import math
from dataclasses import asdict, dataclass, replace
from pathlib import Path

from bench import ai as ai_lap
from shared import telemetry
from . import __main__ as cli
from . import archive, bench, control, evidence, generate, geometry as geo, headroom, pace, power, profile, response, solver

VERSION = "primary-width-1"
GEAR_VERSION = "width-power-2"
SPACINGS = (3.15, 3.35, 4.25, 5.2, 6.7, 8.0, 9.5, 11.0)  # m between proposed script points
CONSERVATIVE = response.Dynamics(lateral=0.86, braking=0.86, power=81, filter_m=1.6, preview=False)
ROBUST_WEIGHT = 0.35  # fraction on no-preview model
SPACING_COST = 0.002  # s/m² for the excess length of chords beyond 6 m
MAX_MOVES = 3  # passes over compact lateral perturbations
BUMP_WIDTHS = (64.0, 40.0, 24.0)  # m, half widths of three passes
BUMP_SIZES = (0.50, 0.24, 0.10)  # m, target amplitudes before enforcing the bounds
MIN_STEP = 0.025  # m, skip small motions on nearly active constraints
MIN_GAIN = 0.001  # s minimum score decrease per accepted move
REGULARIZER = 12.0  # s m², price of squared changes in curvature


@dataclass(frozen=True)
class Search:
    reserve: float = 0.48  # m nominal target clearance before surface penalties
    support: float = 0.8  # m translated tyre support before scatter allowance
    grip: float = 0.90  # g, power model lateral budget
    braking: float = 0.90  # g, power model braking budget
    power: float = 1.0  # relative power envelope
    bending: float = 4.0  # s m integrated bending price
    moves: int = 0  # number of perturbation passes


PRESETS = {
    "wide": Search(),
    "refined": Search(moves=3),
    "late": Search(0.38, 0.6, 0.92, 0.85, 0.88, 2.0, 3),
    "stable": Search(0.72, 1.1, 0.86, 0.85, 1.05, 9.0, 2),
}


def evaluate(points, engine=None, use_headroom=False):
    regular = headroom.predict(points, engine) if use_headroom else response.predict(points, engine=engine)
    conservative = response.predict(points, CONSERVATIVE)
    k = conservative.curvature
    roughness = sum((v - k[i - 1])**2 for i, v in enumerate(k))
    cost = ((1 - ROBUST_WEIGHT) * regular.time_s + ROBUST_WEIGHT * conservative.time_s
            + REGULARIZER * roughness)
    return dict(cost_s=cost, expected_s=regular.time_s, conservative_s=conservative.time_s,
                roughness_cost_s=REGULARIZER * roughness)


def bump(rows, low, high, offsets, center, width, size):
    """Keep the offset, slope and second derivative continuous at the support boundaries."""
    start = max(2, center - width + 1)
    stop = min(len(rows) - 1, center + width)
    if start != center - width + 1 or stop != center + width:
        return None
    basis = [(1 - ((i - center) / width)**2)**3 for i in range(start, stop)]
    change = abs(size)
    for i, h in enumerate(basis, start):
        slack = high[i] - offsets[i] if size > 0 else offsets[i] - low[i]
        change = min(change, slack / h)
        if change < MIN_STEP:
            return None
    proposal = offsets[:]
    for i, h in enumerate(basis, start):
        proposal[i] += math.copysign(change, size) * h
    return proposal


def improve(stations, first, path, recipe, count, engine=None, use_headroom=False):
    """Deterministic bounded coordinate descent on compact lateral shape functions."""
    if not 0 <= count <= MAX_MOVES:
        raise ValueError("Invalid pass count")
    if not count:
        return path, []
    low, high = solver.bounds(stations, first, recipe)
    offsets = [geo.dot(q - row.center, row.normal) for q, row in zip(path, stations, strict=True)]

    def score(values):
        points = [dict(x=p.real, y=p.imag, z=r.height)
                  for p, r in zip(solver.xy_line(stations, values), stations)]
        return evaluate(points, engine, use_headroom)["cost_s"]

    cost = score(offsets)
    history = []
    for arm, size in zip(BUMP_WIDTHS[:count], BUMP_SIZES[:count]):
        width = round(arm / geo.GRID_STEP)
        step = max(1, width // 2)
        decisions = []
        for center in range(width + 1, len(stations) - width, step):
            best, chosen = cost, offsets
            scores = []
            for direction in (1, -1):
                proposal = bump(stations, low, high, offsets, center, width, size * direction)
                trial = score(proposal) if proposal else None
                scores.append(trial)
                if trial is not None and trial < cost - MIN_GAIN and trial < best:
                    best, chosen = trial, proposal
            shift = chosen[center] - offsets[center]
            decisions.append(dict(i=center, station_m=stations[center].s, prior_s=cost,
                                  left_s=scores[0], right_s=scores[1], shift_m=shift))
            cost, offsets = best, chosen
        history.append(dict(half_width_m=arm, amplitude_m=size, decisions=decisions, cost_s=cost))
    return solver.xy_line(stations, offsets), history


def choose(path, stations, first, original, course, engine=None, use_headroom=False):
    """Score only full targets passing the normal prelaunch geometry checks."""
    records, winner, best = [], None, math.inf
    for spacing in SPACINGS:
        record = dict(spacing_m=spacing)
        try:
            points = generate.resample(path, stations, first, spacing)
            clearance = generate.geometry_check({"path": points}, original, course)
            metrics = evaluate(points, engine, use_headroom)
            cost = metrics["cost_s"] + SPACING_COST * max(0.0, spacing - 6)**2
            record.update(metrics, score_s=cost, points=len(points), minimum_clearance_m=clearance,
                          script_sha256=bench.digest(ai_lap.lua_points(points).encode()))
            if cost < best:
                winner, best = (spacing, points), cost
        except (ai_lap.McpError, ValueError) as error:
            record["rejected"] = str(error)
        records.append(record)
    return winner, records


def build(work, source, course, parent, settings, calibration=None, use_headroom=False):
    if use_headroom and calibration is None:
        raise ValueError("The controller headroom model requires a power calibration")
    original = ai_lap.load_lap(source)[1]
    measured = profile.Profile(course, profile.measured(work, parent)["path"])
    requested = profile.Profile(course, response.target(work, source, parent))
    stations = geo.corridor(original, course)
    feedback = response.tracking(stations, requested, measured)
    recipe = solver.Recipe(reserve=settings.reserve)
    model = pace.Pace(settings.grip, settings.braking, settings.power, settings.bending)
    band = response.guarded(stations, feedback, recipe, settings.support)
    first = original["path"][0]
    smooth = solver.smooth(band, first, recipe)
    cls = headroom.Model if use_headroom else pace.Model
    dynamics = cls(band, first, recipe, model)
    state = dynamics.optimize(dynamics.initial(smooth))
    warm = dynamics.line(state)
    engine = None
    if calibration is not None:
        if (calibration["line"] != "seam" or calibration["stage"] != "reference"
                or not evidence.eligible(calibration)):
            raise ValueError("Fit the power curve on the eligible seam reference")
        engine = power.Engine.from_lap(profile.measured(work, calibration)["path"])
    path, history = improve(band, first, warm, recipe, settings.moves, engine, use_headroom)
    winner, records = choose(path, stations, first, original, course, engine, use_headroom)
    version = headroom.VERSION if use_headroom else GEAR_VERSION if engine else VERSION
    picked = dict(version=version, response=response.VERSION, parameters=asdict(settings),
                  parent_line=parent["line"], parent_id=parent["id"],
                  parent_lap_sha256=evidence.rolling(parent)["sha256"], warm_s=dynamics.evaluate(state, 0)[1],
                  changed_bounds=sum(a != b for a, b in zip(band, stations)))
    if engine:
        picked.update(power_calibration_id=calibration["id"],
                      calibration_sha256=evidence.rolling(calibration)["sha256"])
    if use_headroom:
        picked.update(headroom=headroom.HEADROOM, residual_loss=headroom.RESIDUAL_LOSS)
    log = dict(**picked, candidates=records, moves=history,
               tracking=[dict(s_m=r.s, **asdict(t)) for r, t in zip(stations, feedback)])
    if engine:
        log["engine"] = {**asdict(engine), "axes": {str(k): [list(pair) for pair in v]
                                                   for k, v in engine.axes.items()}}
    if not winner:
        return None, log
    spacing, points = winner
    line = generate.line_data(source, original, points, course, replace(recipe, spacing=spacing))
    expected = next(r["expected_s"] for r in records if r["spacing_m"] == spacing)
    line.update(pace=asdict(model), refinement=picked, proxy_s=round(expected, 4))
    log["selected_spacing_m"] = spacing
    return line, log


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--work", type=Path, required=True)
    parser.add_argument("--lap", type=Path, required=True)
    parser.add_argument("--parent", required=True, help="measured search or seam reference ID")
    parser.add_argument("--preset", choices=PRESETS, required=True)
    parser.add_argument("--gears", action="store_true", help="fit the median reference's in-gear response")
    parser.add_argument("--headroom", action="store_true", help="include in-gear fit and acceleration headroom")
    parser.add_argument("name", type=cli.name)
    args = parser.parse_args()
    rows = evidence.records(args.work)
    baseline = evidence.reference(rows)
    control.verify(args.work, args.lap, rows)
    parent = next((r for r in rows if r["id"] == args.parent), None)
    if (baseline["line"] != "seam" or not parent or parent["stage"] not in ("reference", "search")
            or parent["status"] != "finished"):
        parser.error("Choose a finished parent in this seam campaign before validation")
    course = archive.calibration(args.work)
    folder = args.work / "response"
    folder.mkdir(exist_ok=True)
    history = folder / (args.name + ".json")
    calibration = None
    if args.gears or args.headroom:
        calibration = profile.representative([r for r in rows if r["stage"] == "reference"], "seam")
    line, log = build(args.work, args.lap, course, parent, PRESETS[args.preset], calibration, args.headroom)
    log.update(preset=args.preset, name=args.name, source_sha256=bench.digest(args.lap.read_bytes()))
    if history.exists() and bench.read(history) != log:
        parser.error("Use a fresh name for changed parameters or results")
    if not history.exists():
        telemetry.write_json(history, log)
    if not line:
        parser.error("No resampled geometry passed. See the candidate log")
    if any(r["line"] != args.name and r["script_sha256"] == bench.digest(ai_lap.lua_points(line["path"]).encode())
           for r in rows):
        parser.error("Duplicate measured geometry")
    generate.save(cli.line_path(args, args.name), line)
    print(f"Selected spacing {line['recipe']['spacing']} m, proxy {line['proxy_s']} s")


if __name__ == "__main__":
    main()
