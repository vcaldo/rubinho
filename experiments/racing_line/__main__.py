"""Reproduce a geometry experiment. Reference, seam-control, test and validate drive the car."""
import argparse
import re
import sys
from pathlib import Path

from bench import ai as ai_lap
from beamng import vehicle_config
from beamng import outlap
from shared import telemetry
from tracks import interlagos as track
from . import archive, bench, control, evidence, export, generate, guide, kerb, pace, solver

MAX_ATTEMPTS = 12  # starts per measurement series before requiring investigation


def name(value):
    if not re.fullmatch(r"[a-z][a-z0-9_-]{0,60}", value) or value in ("base", "seam"):
        raise argparse.ArgumentTypeError("Use a short lowercase name other than base or seam")
    return value


def parser():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--work", type=Path, required=True, help="directory for this experiment")
    p.add_argument("--lap", type=Path, help="original Rubinho JSON or offline BeamLap input")
    p.add_argument("--port", type=int, default=ai_lap.DEFAULT_PORT)
    vehicle_config.vehicle_options(p)
    outlap.option(p)
    modes = p.add_subparsers(dest="action", required=True)
    baseline = modes.add_parser("reference", help="measure three eligible reference laps with --smooth-seam")
    baseline.add_argument("--original", action="store_true", help="use the raw line for a separate seam comparison")
    modes.add_parser("seam-control", help="repeat the original lap with only --smooth-seam enabled")
    verify = modes.add_parser("verify", help="check script and target hashes against the original and generated lines")
    verify.add_argument("--audit", action="store_true", help="recompute the archived tyre classifications")
    modes.add_parser("pack", help="compress all raw attempts into portable ZIPs")
    build = modes.add_parser("generate", help="write one geometry-only target offline")
    build.add_argument("name", type=name)
    build.add_argument("--reserve", type=float, default=solver.Recipe.reserve, help="stripe reserve in m")
    build.add_argument("--tension", type=float, default=solver.Recipe.tension, help="length weight in 1/m^2")
    build.add_argument("--spacing", type=float, default=solver.Recipe.spacing, help="script spacing in m")
    build.add_argument("--memory", type=float, default=solver.Recipe.memory, help="human weight in 1/m^4")
    build.add_argument("--pace", action="store_true", help="optimize the offline time model")
    build.add_argument("--grip", type=float, default=pace.Pace.grip, help="offline lateral limit in g")
    build.add_argument("--brake", type=float, default=pace.Pace.brake, help="offline longitudinal limit in g")
    build.add_argument("--power", type=float, default=pace.Pace.power, help="offline acceleration factor")
    build.add_argument("--bending", type=float, default=pace.Pace.bending, help="bending cost in s m")
    test = modes.add_parser("test", help="measure each named target once")
    test.add_argument("names", type=name, nargs="+")
    validate = modes.add_parser("validate", help="alternate independent base and candidate starts")
    validate.add_argument("name", type=name)
    validate.add_argument("--series", type=name, default="final", help="name for this comparison")
    reference = modes.add_parser("guide", help="build the offline map from complete validation evidence")
    reference.add_argument("name", type=name)
    reference.add_argument("--series", type=name, default="final")
    report = modes.add_parser("report", help="compare indexed attempts without BeamNG")
    report.add_argument("--csv", action="store_true", help="also export attempts.csv and events.csv")
    return p


def line_path(args, key):
    return args.work / "lines" / f"{key}.json"


def freeze(directory, rows):
    base = evidence.reference(rows)
    target = directory / "reference.json"
    if target.exists() and bench.read(target) != base:
        raise ValueError("Reference runs changed")
    if not target.exists():
        telemetry.write_json(target, base)
    return base


def freeze_control(directory, rows):
    selected = evidence.control(rows)
    target = directory / "control.json"
    if target.exists() and bench.read(target) != selected:
        raise ValueError("Seam control runs changed")
    if "adopted" in selected and not target.exists():
        telemetry.write_json(target, selected)
    return selected


def save_seam_comparison(directory, source, course, rows):
    print(freeze_control(directory, rows))
    telemetry.write_json(directory / "seam_analysis.json", control.measurements(directory, source, rows))
    control.chart(directory, source, rows, course)


def verify_line(args, key, course, rows):
    path = line_path(args, key)
    line = bench.read(path)
    if line.get("schema") != generate.SCHEMA or line["source_sha256"] != bench.digest(args.lap.read_bytes()):
        raise ValueError(f"{key} does not belong to this source lap")
    kerb.check(line, ai_lap.load_lap(args.lap)[1], course)
    fingerprint = bench.digest(ai_lap.lua_points(line["path"]).encode())
    if any((row["script_sha256"] == fingerprint) != (row["line"] == key) for row in rows):
        raise ValueError("Do not rename, duplicate or replace measured geometry")
    return path


def measure(args, course, stage, key, rows):
    cancel = getattr(args, "cancel", None)
    if cancel is not None and cancel.exists():
        raise KeyboardInterrupt
    path = None if key in ("base", "seam") else verify_line(args, key, course, rows)
    try:
        bench.run(args.work, args.lap, path, stage, args.port, smooth_seam=key == "seam",
                  short_start=getattr(args, "short_start", None),
                  expected_protocol=getattr(args, "expected_protocol", None),
                  use_current=getattr(args, "use_current_vehicle", False),
                  legacy_config=getattr(args, "legacy_vehicle_config", None),
                  historical=getattr(args, "historical_fixed_vehicle", False),
                  cancel=cancel,
                  mod=getattr(args, "mod", None))
    finally:
        if (args.work / "protocol.json").exists():
            rows[:] = evidence.index(args.work, course)


def show(rows):
    for row in rows:
        print(evidence.describe(row))
    try:
        base = evidence.reference(rows)
    except ValueError:
        print("Reference incomplete. See the attempt statuses above.")
        return
    print(f"Reference ({base['line']}): {base['median_s']:.3f} s from {base['clean_s']}")
    selected = evidence.control(rows)
    print(f"Screening threshold ({selected['line']}): {selected['threshold_s']:.6f} s")
    if "adopted" in selected:
        print(f"Seam only: {selected['seam_median_s']:.3f} s from {selected['seam_clean_s']},"
              f" gain {selected['seam_gain_pct']:.3f}%")
        print(f"Selected control: {selected['line']}, screening threshold {selected['threshold_s']:.6f} s")
    for stage in sorted({r["stage"] for r in rows if r["stage"].startswith("validation-")}):
        keys = [r["line"] for r in rows if r["stage"] == stage and r["line"] != selected["line"]]
        if not keys:
            print(f"{stage} incomplete")
            continue
        comparison = evidence.validation(rows, keys[0], stage)
        if comparison["confirmed"]:
            print(f"{stage} {keys[0]}: {comparison['base_s']:.3f} -> {comparison['candidate_s']:.3f} s,"
                  f" gain {comparison['gain_pct']:.3f}%, target met: {comparison['met']}")
        else:
            print(f"{stage} {keys[0]} incomplete")


def execute(args):
    if args.action == "report":
        rows = evidence.records(args.work) if (args.work / "protocol.json").exists() else []
        show(rows)
        if args.csv:
            args.work.mkdir(parents=True, exist_ok=True)
            export.export(args.work, rows)
        return
    if not args.lap:
        raise ValueError("Specify --lap with the original human recording")
    if args.action in ("verify", "pack", "guide"):
        rows = evidence.records(args.work)
        control.verify(args.work, args.lap, rows)
        print(f"Verified the input geometry for {len(rows)} attempts")
        if args.action == "guide":
            guide.build(args.work, args.lap, archive.calibration(args.work),
                        args.name, "validation-" + args.series)
            return
        if args.action == "pack" or args.audit:
            course = archive.calibration(args.work)
            for row in rows:
                if args.action == "pack":
                    archive.pack(args.work, row)
                with archive.attempt(args.work, row, packed=True) as path:
                    if evidence.summarize(path, course) != row:
                        raise ValueError(f"Evidence mismatch for {row['id']}")
                print(f"Verified measurements {row['id']}")
        return
    course = track.load_track()
    if not course.sections:
        raise ValueError(f"Missing or incompatible track mod at {track.DEFAULT_MOD}")
    existing = (args.work / "protocol.json").exists()
    if existing and bench.read(args.work / "protocol.json")["source_sha256"] != bench.digest(args.lap.read_bytes()):
        raise ValueError("Use a separate work directory for another source lap")
    if args.action == "generate":
        recipe = solver.Recipe(reserve=args.reserve, tension=args.tension,
                               spacing=args.spacing, memory=args.memory)
        if not (0.25 <= recipe.reserve <= 3 and 0 <= recipe.tension <= 0.1 and 0 < recipe.memory <= 0.01):
            raise ValueError("Check reserve (0.25..3), tension (0..0.1) and memory (0..0.01)")
        model = None
        if args.pace:
            if not (0.5 <= args.grip <= 1.5 and 0.5 <= args.brake <= 1.5 and 0.5 <= args.power <= 1.5
                    and 0 <= args.bending <= 100):
                raise ValueError("Check the offline acceleration and bending parameters")
            model = pace.Pace(args.grip, args.brake, args.power, args.bending)
        generate.save(line_path(args, args.name), generate.build(args.lap, course, recipe, model))
        return
    if existing and bench.read(args.work / "protocol.json")["settings"] != bench.settings(args.short_start):
        raise ValueError("Use a separate work directory for another start protocol")
    rows = evidence.index(args.work, course) if existing else []
    if args.action == "reference":
        key = "base" if args.original else "seam"
        if any(r["line"] != key for r in rows if r["stage"] == "reference"):
            raise ValueError("Use a new work directory to change the reference geometry")
        while len(evidence.times([r for r in rows if r["stage"] == "reference"], key)) < evidence.MIN_RUNS:
            if len(rows) >= MAX_ATTEMPTS or any(r["stage"] != "reference" for r in rows):
                raise ValueError("Review failed or incomplete reference runs")
            measure(args, course, "reference", key, rows)
        reference = freeze(args.work, rows)
        print(f"Reference median: {reference['median_s']:.3f} s, "
              f"screening threshold: {reference['threshold_s']:.6f} s", flush=True)
        return
    baseline = freeze(args.work, rows)
    control.verify(args.work, args.lap, rows)
    if args.action == "seam-control":
        if baseline["line"] == "seam":
            raise ValueError("The reference already uses --smooth-seam")
        while True:
            series = [r for r in rows if r["stage"] == "seam-control"]
            if len(evidence.times(series, "seam")) >= evidence.MIN_RUNS:
                save_seam_comparison(args.work, args.lap, course, rows)
                return
            if any(r["stage"].startswith("validation-") for r in rows):
                raise ValueError("Do not change the control after validation has started")
            if len(series) >= MAX_ATTEMPTS:
                raise ValueError("Review failed or incomplete seam control runs")
            measure(args, course, "seam-control", "seam", rows)
    selected = freeze_control(args.work, rows)
    if args.action == "test":
        for key in args.names:
            measure(args, course, "search", key, rows)
    elif args.action == "validate":
        stage = "validation-" + args.series
        verify_line(args, args.name, course, rows)
        while True:
            status = evidence.validation(rows, args.name, stage)
            if status["confirmed"]:
                print(status)
                return
            n = len(status["ids"])
            if n >= MAX_ATTEMPTS:
                raise ValueError("Insufficient eligible validation laps. Review the attempts")
            measure(args, course, stage, args.name if n % 2 else selected["line"], rows)


if __name__ == "__main__":
    try:
        execute(parser().parse_args())
    except (OSError, ValueError, ai_lap.McpError) as error:
        sys.exit(f"error: {error}")
    except KeyboardInterrupt:
        sys.exit("stopped")
