"""Explore power, steering smoothness and point spacing on the primary input only."""
import argparse
import math
from dataclasses import asdict, dataclass
from pathlib import Path
from types import SimpleNamespace

import ai_lap
from . import archive, bench, campaign, control, evidence, generate, geometry as geo, headroom
from . import followup, guide, optimize, pace, power, profile, refine, response, solver, spacing

VERSION = "interlagos-primary-v3"
SCHEDULES = (
    spacing.Schedule(0.20, 0.08), spacing.Schedule(0.30, 0.16),
    spacing.Schedule(0.38, 0.17), spacing.Schedule(0.45, 0.24),
    spacing.Schedule(0.48, 0.28), spacing.Schedule(0.53, 0.36),
)
SCATTER = 1.5  # margin in multiples of the local tracking residual
SUPPORT = 0.42  # m desired projected overlap in a screened target
RISK = 3.0  # s/m² penalty for a deficit in projected overlap


@dataclass(frozen=True)
class Shape:
    reserve: float = 0.48  # m before terrain correction
    support: float = 0.80  # m of anticipated lateral contact before scatter
    grip: float = 0.90  # g available laterally
    brake: float = 0.90  # g in the longitudinal constraint
    power: float = 1.0  # scale on the analytical specific power envelope
    bending: float = 4.0  # s m per integrated curvature squared
    headroom: float = headroom.HEADROOM  # fraction of normalized acceleration
    moves: int = 0  # local shape refinement passes


SHAPES = {
    "reference-shape": Shape(moves=3),
    "less-bending": Shape(0.41, 0.66, 0.90, 0.90, 1.0, 0.7),
    "higher-power": Shape(0.42, 0.65, 0.90, 0.90, 1.14, 2),
    "lower-power": Shape(0.42, 0.65, 0.90, 0.90, 0.88, 2),
    "low-headroom": Shape(0.42, 0.65, 0.90, 0.90, 1.1, 2, 0.23),
    "high-headroom": Shape(0.42, 0.65, 0.90, 0.90, 1.1, 2, 0.46),
    "early-open": Shape(0.35, 0.55, 0.90, 0.86, 0.93, 2, 0.43),
    "medium-open": Shape(0.37, 0.55, 0.90, 0.86, 1.06, 2, 0.37),
    "fast-entry": Shape(0.36, 0.55, 0.93, 0.95, 1.12, 1, 0.29),
    "short-route": Shape(0.30, 0.45, 0.86, 0.88, 1.08, 0.8, 0.36),
    "smooth-exit": Shape(0.39, 0.60, 0.90, 0.90, 1.05, 8, 0.36),
}
SCREENS = ("reference-shape", "higher-power", "low-headroom", "direct-regular", "direct-power", "direct-low")


def projected_support(stations, feedback, target):
    """Project the previous footprint onto a new target for ranking only."""
    lowest = (math.inf, None)
    for row, t in zip(stations, feedback, strict=True):
        if row.pit:
            continue
        position = response.intersection(row, target) + t.offset
        left = row.left - position + t.right
        right = position - row.right + t.left
        lowest = min(lowest, (min(left, right) - SCATTER * t.scatter, row.s))
    return lowest


class Experiment:
    def __init__(self, work, source, course, parent, calibration):
        self.source, self.course = source, course
        self.original = ai_lap.load_lap(source)[1]
        self.first = self.original["path"][0]
        self.stations = geo.corridor(self.original, self.course)
        if not (evidence.eligible(parent) and parent["stage"] == "search"
                and evidence.eligible(calibration) and calibration["line"] == "seam"
                and calibration["stage"] == "reference" and
                parent["protocol_sha256"] == calibration["protocol_sha256"]):
            raise ValueError("Choose one eligible search start and the same source's seam calibration")
        self.fit = dict(version=VERSION, source_sha256=bench.digest(source.read_bytes()),
                        parent_id=parent["id"], parent=parent["line"], power_id=calibration["id"],
                        parent_sha256=parent["laps"][1]["sha256"], power_sha256=calibration["laps"][1]["sha256"])
        target = profile.Profile(course, response.target(work, source, parent))
        actual = profile.Profile(course, profile.measured(work, parent)["path"])
        self.feedback = response.tracking(self.stations, target, actual)
        self.engine = power.Engine.from_lap(profile.measured(work, calibration)["path"])

    def optimize(self, shape):
        recipe = solver.Recipe(reserve=shape.reserve)
        settings = pace.Pace(shape.grip, shape.brake, shape.power, shape.bending)
        guarded = response.guarded(self.stations, self.feedback, recipe, shape.support)
        initial = solver.smooth(guarded, self.first, recipe)
        model = headroom.Model(guarded, self.first, recipe, settings, shape.headroom)
        state = model.optimize(model.initial(initial))
        path, moves = refine.improve(guarded, self.first, model.line(state), recipe,
                                     shape.moves, self.engine, True)
        return path, dict(parameters=asdict(shape), objective_time_s=model.evaluate(state, 0)[1], moves=moves)

    def estimate(self, points):
        paint = generate.geometry_check({"path": points}, self.original, self.course)
        target = profile.Profile(self.course, points)
        minimum, station = projected_support(self.stations, self.feedback, target)
        score = refine.evaluate(points, self.engine, True)
        risk = RISK * max(0, SUPPORT - minimum)**2
        return dict(**score, points=len(points), predicted_support_m=minimum, minimum_at_m=station,
                    paint_m=paint, score_s=score["cost_s"] + risk, risk_s=risk,
                    script_sha256=bench.digest(ai_lap.lua_points(points).encode()))

    def choose(self, path, schedules=SCHEDULES):
        curve = spacing.Curve(path, [r.height for r in self.stations], self.first, self.engine)
        best, chosen, proposals = math.inf, None, []
        for schedule in schedules:
            current = dict(schedule=asdict(schedule))
            try:
                points = curve.sample(schedule)
                current.update(self.estimate(points))
                if current["score_s"] < best:
                    chosen, best = (points, current), current["score_s"]
            except (ValueError, ai_lap.McpError) as error:
                current["rejected"] = str(error)
            proposals.append(current)
        return chosen, proposals

    def export(self, points, extra, reserve):
        length = geo.distances(list(map(geo.xy, points)))[-1]
        recipe = solver.Recipe(reserve=reserve, spacing=length / len(points))
        line = generate.line_data(self.source, self.original, points, self.course, recipe)
        line.update(development=dict(**self.fit, **extra))
        return line

    def search(self, folder, name, shape):
        log = folder / "offline" / (name + ".json")
        destination = folder / "lines" / (name + ".json")
        if log.exists():
            history = bench.read(log)
            if (history["parameters"] != asdict(shape) or history["fit"] != self.fit
                    or history["schedules"] != list(map(asdict, SCHEDULES))):
                raise ValueError("Use a new folder for changed hypotheses or parents")
            if history["selected"] is None:
                return None
            if destination.exists():
                points = bench.read(destination)["path"]
                if self.estimate(points) != {k: v for k, v in history["selected"].items() if k != "schedule"}:
                    raise ValueError("Offline proposal no longer matches the recorded geometry or model")
                return history["selected"]
        path, details = self.optimize(shape)
        chosen, proposals = self.choose(path)
        selected = chosen[1] if chosen else None
        campaign.freeze(log, dict(**details, fit=self.fit, schedules=list(map(asdict, SCHEDULES)),
                                  candidates=proposals, selected=selected))
        if chosen:
            data = self.export(chosen[0], dict(shape=name, parameters=asdict(shape), chosen=selected), shape.reserve)
            generate.save(destination, data)
        return selected


def prepare(work, source, name):
    rows = evidence.records(work)
    if evidence.reference(rows)["line"] != "seam":
        raise ValueError("An initial seam reference is required")
    control.verify(work, source, rows)
    refs = [r for r in rows if r["stage"] == "reference"]
    parent = next((r for r in rows if r["stage"] == "search" and r["line"] == name), None)
    if parent is None:
        raise ValueError("No matching search parent in this work directory")
    return Experiment(work, source, archive.calibration(work), parent, profile.representative(refs, "seam"))


def live_plan(args, study):
    """Keep the live subset distinct from the larger pool of rejected calculations."""
    manifest = bench.read(args.manifest)
    primary = next(e for e in manifest["samples"] if e["group"] == "primary")
    if (args.lap.resolve() != Path(primary["input"]).resolve() or args.work.resolve() != Path(primary["work"]).resolve()
            or study.fit["source_sha256"] != primary["input_sha256"]):
        raise ValueError("This supplemental study is for the primary input only")
    candidates = []
    seen = set()
    for key in SCREENS:
        path = args.output / "lines" / (key + ".json")
        data = bench.read(path)
        if (data["source_sha256"] != primary["input_sha256"]
                or data["development"]["parent_id"] != study.fit["parent_id"]):
            raise ValueError(f"Different source or parent in {key}")
        generation = study.estimate(data["path"])
        if generation != {k: v for k, v in data["development"]["chosen"].items() if k != "schedule"}:
            raise ValueError(f"Saved forecast changed for {key}")
        if generation["script_sha256"] in seen:
            raise ValueError("Duplicate development submission")
        seen.add(generation["script_sha256"])
        candidates.append(dict(line=key, sha256=bench.digest(path.read_bytes()), **generation))
    plan = args.output / "development-plan.json"
    created = bench.read(plan)["created_utc"] if plan.exists() else bench.timestamp()
    campaign.freeze(plan, dict(version=VERSION, created_utc=created, fit=study.fit, screens=candidates,
                               selection="Three paired shape and direct variants. Rank eligible screens by time, then ID.",
                               validation="Fresh alternating pairs. Screen and comparison are independent.",
                               starts_per_series_max=campaign.MAX_VALIDATION))
    return dict(primary, parent_work=primary["work"], work=args.output.as_posix())


def drive(args, study, entry):
    """An explicit command is required. Replaying a completed screen consumes no new start."""
    previous = bench.read(args.work / "campaign-state.json")
    if previous["phase"] != "complete":
        raise ValueError("Complete the primary v1 comparison first")
    ctx = SimpleNamespace(work=args.output, lap=args.lap, port=args.port)
    state = ctx.work / "campaign-state.json"
    common = campaign.fixed_protocol(campaign.preflight(args, args.lap, args.manifest.parent))
    ctx.expected_protocol = common
    followup.initial_evidence(entry, common)
    rows = evidence.index(ctx.work, study.course)
    control.verify(ctx.work, args.lap, rows)
    if state.exists() and bench.read(state)["phase"] == "complete":
        print("Initial development series already complete")
        return
    campaign.persist_state(ctx.work, phase="search")
    search = ctx.work / "search.json"
    decisions = bench.read(search) if search.exists() else {}
    for key in SCREENS:
        campaign.screen(ctx, study.course, rows, key,
                        lambda k=key: bench.read(ctx.work / "lines" / (k + ".json")), decisions)
    ranked = [r["line"] for r in optimize.rank(rows) if r["line"] in SCREENS]
    campaign.freeze(ctx.work / "finalists.json", ranked)
    campaign.persist_state(ctx.work, phase="validation")
    for number, name in enumerate(ranked, 1):
        result = campaign.validate(ctx, study.course, rows, name, f"development-{number}")
        if not result["confirmed"]:
            continue
        control.verify(ctx.work, args.lap, rows)
        campaign.pack_and_export(ctx.work, rows)
        campaign.freeze(ctx.work / "best-line.json", bench.read(ctx.work / "lines" / (name + ".json")))
        guide.build(ctx.work, args.lap, study.course, name, result["stage"])
        campaign.persist_state(ctx.work, phase="complete", best=result, geometry="best-line.json")
        print(result)
        return
    campaign.pack_and_export(ctx.work, rows)
    campaign.persist_state(ctx.work, phase="blocked", reason="No eligible development comparison")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--work", type=Path, required=True, help="directory with the source's measured parent")
    parser.add_argument("--lap", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True, help="new, separate primary study")
    parser.add_argument("--parent", default="pace")
    parser.add_argument("--only", choices=SHAPES)
    parser.add_argument("--manifest", type=Path, default=Path("experiments/samples.json"))
    parser.add_argument("--port", type=int, default=ai_lap.DEFAULT_PORT)
    parser.add_argument("action", choices=("generate", "plan", "run"), nargs="?", default="generate")
    args = parser.parse_args()
    if args.output.resolve() == args.work.resolve():
        parser.error("Use a separate primary development directory")
    study = prepare(args.work, args.lap, args.parent)
    if args.action != "generate":
        if args.only:
            parser.error("--only is for offline generation")
        if args.action == "run" and not (args.output / "development-plan.json").exists():
            parser.error("Freeze the development plan first")
        entry = live_plan(args, study)
        if args.action == "run":
            drive(args, study, entry)
        else:
            print(f"Recorded {len(SCREENS)} screens for {entry['id']}")
        return
    for name, shape in SHAPES.items():
        if args.only and args.only != name:
            continue
        selected = study.search(args.output, name, shape)
        if selected:
            print(f"{name} expected {selected['expected_s']:.3f} s, score {selected['score_s']:.3f} s, "
                  f"projected overlap {selected['predicted_support_m']:.3f} m", flush=True)
        else:
            print(f"{name} rejected at every spacing", flush=True)


if __name__ == "__main__":
    main()
