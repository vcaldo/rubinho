"""Reproduce a geometry experiment. Only reference, test and validate drive the car."""
import argparse
import re
import sys
from pathlib import Path

import ai_lap
import telemetry
from dashboard import track
from . import bench, evidence, generate, pace, solver

MAX_ATTEMPTS = 12  # starts per measurement series before requiring investigation


def name(value):
    if not re.fullmatch(r"[a-z][a-z0-9_-]{0,60}", value) or value == "base":
        raise argparse.ArgumentTypeError("Use a short lowercase name other than base")
    return value


def parser():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--work", type=Path, required=True, help="directory for this experiment")
    p.add_argument("--lap", type=Path, help="original human JSON (required except for report)")
    p.add_argument("--port", type=int, default=ai_lap.DEFAULT_PORT)
    modes = p.add_subparsers(dest="action", required=True)
    modes.add_parser("reference", help="measure the original line until three clean rolling laps")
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
    modes.add_parser("report", help="recompute the comparison from indexed attempts without BeamNG")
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


def verify_line(args, key, course, rows):
    path = line_path(args, key)
    line = bench.read(path)
    if line.get("schema") != generate.SCHEMA or line["source_sha256"] != bench.digest(args.lap.read_bytes()):
        raise ValueError(f"{key} does not belong to this source lap")
    generate.geometry_check(line, bench.read(args.lap), course)
    fingerprint = bench.digest(ai_lap.lua_points(line["path"]).encode())
    if any((row["script_sha256"] == fingerprint) != (row["line"] == key) for row in rows):
        raise ValueError("Do not rename, duplicate or replace measured geometry")
    return path


def measure(args, course, stage, key, rows):
    path = None if key == "base" else verify_line(args, key, course, rows)
    try:
        bench.run(args.work, args.lap, path, stage, args.port)
    finally:
        if (args.work / "protocol.json").exists():
            rows[:] = evidence.index(args.work, course)


def show(rows):
    for row in rows:
        print(evidence.describe(row))
    base = evidence.reference(rows)
    print(f"Reference: {base['median_s']:.3f} s from {base['clean_s']}")
    for stage in sorted({r["stage"] for r in rows if r["stage"].startswith("validation-")}):
        keys = [r["line"] for r in rows if r["stage"] == stage and r["line"] != "base"]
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
        show(evidence.records(args.work))
        return
    if not args.lap:
        raise ValueError("Specify --lap with the original human recording")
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
    rows = evidence.index(args.work, course) if existing else []
    if args.action == "reference":
        while len(evidence.times([r for r in rows if r["stage"] == "reference"], "base")) < evidence.MIN_RUNS:
            if len(rows) >= MAX_ATTEMPTS or any(r["stage"] != "reference" for r in rows):
                raise ValueError("Review failed or incomplete reference runs")
            measure(args, course, "reference", "base", rows)
        print(f"Reference median: {freeze(args.work, rows)['median_s']:.3f} s")
        return
    freeze(args.work, rows)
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
                raise ValueError("Insufficient clean validation laps. Review the attempts")
            measure(args, course, stage, args.name if n % 2 else "base", rows)


if __name__ == "__main__":
    try:
        execute(parser().parse_args())
    except (OSError, ValueError, ai_lap.McpError) as error:
        sys.exit(f"error: {error}")
    except KeyboardInterrupt:
        sys.exit("stopped")
