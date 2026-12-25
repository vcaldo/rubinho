"""Run or report the frozen cohort one source and one independent start at a time."""
import argparse
import csv
import json
from pathlib import Path
import statistics
import sys
import time
from types import SimpleNamespace

from bench import ai as ai_lap
from beamng import lab, mcp
from beamng import outlap
from shared import telemetry
from beamng import vehicle_config
from tracks import interlagos as track
from . import __main__ as cli
from . import archive, bench, control, evidence, export, generate, guide, limits, optimize

SCHEMA = "rubinho.cohort/1"
SOURCE_FIELDS = {"source", "source_sha256"}
VEHICLE_FIELDS = {"vehicle", "configuration", "parts", "tuning", "autoClutch", "vehicle_setup"}
MAX_REFERENCE = 12  # independent starts before declaring a source's reference inconclusive
MAX_VALIDATION = 12  # independent starts in each alternating series
COLUMNS = (
    "id", "group", "driver", "vehicle", "configuration", "source", "outcome", "reason",
    "reference_attempts", "reference_median_s", "reference_eligible", "screening_threshold_s",
    "candidate", "series",
    "base_s", "candidate_s", "seconds_saved", "gain_pct", "target_met", "base_eligible",
    "candidate_eligible", "validation_exits", "validation_uncertain", "validation_failures",
    "search_attempts", "screened_line", "screened_s", "screened_gain_pct",
    "rolling_laps_with_exits", "rolling_laps_uncertain", "all_exits", "all_failures",
    "best_exit_s", "best_exit_gain_pct", "best_exit_stage",
    "reference_policy", "reference_with_limits", "validation_reference_with_limits",
)


def freeze(path, data):
    if path.exists():
        if bench.read(path) != data:
            raise ValueError(f"Frozen campaign data differs at {path}")
    else:
        path.parent.mkdir(parents=True, exist_ok=True)
        telemetry.write_json(path, data)


def fixed_protocol(protocol):
    return {key: value for key, value in protocol.items() if key not in SOURCE_FIELDS}


def shared_protocol(protocol):
    return {key: value for key, value in fixed_protocol(protocol).items() if key not in VEHICLE_FIELDS}


def matches_conditions(protocol, conditions):
    # Historical workspaces froze one car across the cohort.
    return (fixed_protocol(protocol) if "vehicle" in conditions else shared_protocol(protocol)) == conditions


def vehicle_choice(args):
    return dict(use_current=getattr(args, "use_current_vehicle", False),
                legacy_config=getattr(args, "legacy_vehicle_config", None),
                historical=getattr(args, "historical_fixed_vehicle", False))


@telemetry.vehicle_session()
def preflight(args, source, directory=None):
    _, original = ai_lap.load_lap(source)
    client, check = ai_lap.connect(args.port)
    if check["level"].lower() != bench.LEVEL:
        raise ValueError("Load Gheo Interlagos in single player")
    check = bench.prepare(client, original, **vehicle_choice(args))
    protocol = bench.protocol(client, check, source, getattr(args, "short_start", None))
    if directory is not None:
        conditions = directory / "game-conditions.json"
        if not matches_conditions(protocol, bench.read(conditions)):
            raise ValueError(f"Frozen campaign data differs at {conditions}")
    return protocol


def persist_state(work, **updates):
    path = work / "campaign-state.json"
    old = bench.read(path) if path.exists() else {}
    work.mkdir(parents=True, exist_ok=True)
    telemetry.write_json(path, dict(old, updated=bench.timestamp(), **updates))


def start(ctx, course, stage, key, rows):
    before = len(rows)
    try:
        cli.measure(ctx, course, stage, key, rows)
    except (OSError, ValueError, ai_lap.McpError):
        if len(rows) != before + 1 or rows[-1]["status"] != "failed":
            raise
        # The independent start already consumed this turn. Its error stays in the journal.
        print(f"Recorded failed start {rows[-1]['id']}", flush=True)


def reference(ctx, course, rows, key="seam"):
    if any(r["line"] != key for r in rows if r["stage"] == "reference"):
        raise ValueError("This campaign needs a separate reference for its selected geometry")
    while len(evidence.times([r for r in rows if r["stage"] == "reference"], key)) < evidence.MIN_RUNS:
        if len(rows) >= MAX_REFERENCE or any(r["stage"] != "reference" for r in rows):
            raise ValueError("Insufficient eligible rolling laps within the reference start budget")
        start(ctx, course, "reference", key, rows)
    result = cli.freeze(ctx.work, rows)
    print(f"{ctx.work.name} {key} reference {result['median_s']:.3f} s, "
          f"screening threshold {result['threshold_s']:.6f} s", flush=True)


def screen(ctx, course, rows, key, build, decisions):
    if key not in decisions:
        path = cli.line_path(ctx, key)
        try:
            line = build()
            generate.save(path, line)
            points = ai_lap.script_from_lap(line)
            script_hash = bench.digest(ai_lap.lua_points(points).encode())
            if any(r["line"] != key and r["script_sha256"] == script_hash for r in rows):
                raise ValueError("Duplicate submitted geometry")
            if line["source_sha256"] != bench.digest(ctx.lap.read_bytes()):
                raise ValueError("Candidate belongs to a different source")
            decisions[key] = dict(status="ready", script_sha256=script_hash,
                                  file_sha256=bench.digest(path.read_bytes()),
                                  recipe=line["recipe"], model=line.get("pace"),
                                  proxy_s=line.get("proxy_s"), tracking=line.get("tracking"),
                                  painted_clearance_m=line["minimum_stripe_m"])
        except (ValueError, ai_lap.McpError) as error:
            decisions[key] = dict(status="rejected", reason=str(error))
        telemetry.write_json(ctx.work / "search.json", decisions)
    decision = decisions[key]
    if decision["status"] == "rejected":
        print(f"Rejected {ctx.work.name}/{key}: {decision['reason']}", flush=True)
        return
    if bench.digest(cli.line_path(ctx, key).read_bytes()) != decision["file_sha256"]:
        raise ValueError(f"Candidate changed after screening was scheduled: {key}")
    trial = next((r for r in rows if r["stage"] == "search" and r["line"] == key), None)
    if trial is None:
        start(ctx, course, "search", key, rows)
        trial = rows[-1]
    diagnostic = ctx.work / "diagnostics" / f"{key}.json"
    if trial["status"] == "finished" and not diagnostic.exists():
        diagnostic.parent.mkdir(exist_ok=True)
        telemetry.write_json(diagnostic, optimize.diagnose(ctx.work, ctx.lap, course, rows, trial))


def validate(ctx, course, rows, candidate, series):
    stage = "validation-" + series
    result = evidence.validation(rows, candidate, stage)
    while not result["confirmed"] and len(result["ids"]) < MAX_VALIDATION:
        start(ctx, course, stage, candidate if len(result["ids"]) % 2 else result["base"], rows)
        result = evidence.validation(rows, candidate, stage)
    series_path = ctx.work / "validation" / (series + ".json")
    series_path.parent.mkdir(exist_ok=True)
    telemetry.write_json(series_path, result)
    return result


def pack_and_export(work, rows):
    for row in rows:
        archive.pack(work, row)
    export.export(work, rows)


def run_source(ctx, course, recipes, entry):
    original = ai_lap.load_lap(ctx.lap)[1]
    if bench.digest(ctx.lap.read_bytes()) != entry["input_sha256"]:
        raise ValueError("Input differs from the frozen sample fingerprint")
    spec = ctx.work / "protocol.json"
    rows = evidence.index(ctx.work, course) if spec.exists() else []
    if spec.exists() and fixed_protocol(bench.read(spec)) != ctx.expected_protocol:
        raise ValueError("Existing source conditions differ from this campaign")
    freeze(ctx.work / "optimizer.json", json.loads(json.dumps(optimize.specification(recipes))))
    persist_state(ctx.work, phase="reference", reason=None)
    reference(ctx, course, rows)
    control.verify(ctx.work, ctx.lap, rows)
    persist_state(ctx.work, phase="search")
    search = ctx.work / "search.json"
    decisions = bench.read(search) if search.exists() else {}
    for key in recipes:
        recipe, model = optimize.RECIPES[key]
        screen(ctx, course, rows, key, lambda: generate.build(ctx.lap, course, recipe, model), decisions)
    candidates = optimize.rank(rows) or optimize.rank(rows, clean=False)
    if candidates:
        # Removing the refinement from the parents makes the decision identical on resume.
        parent = next((r for r in candidates if r["line"] != optimize.REFINEMENT), None)
        if parent:
            screen(ctx, course, rows, optimize.REFINEMENT,
                   lambda: optimize.refine(ctx.work, ctx.lap, course, parent, original), decisions)
    ordered = list(dict.fromkeys(r["line"] for r in optimize.rank(rows)))
    if not ordered:
        raise ValueError("No screened candidate produced an eligible rolling lap")
    if entry["group"] == "external":
        ordered = ordered[:1]
    freeze(ctx.work / "finalists.json", ordered)
    persist_state(ctx.work, phase="validation")
    best = None
    for i, candidate in enumerate(ordered, 1):
        result = validate(ctx, course, rows, candidate, f"final-{i}")
        if result["confirmed"]:
            best = result
            break
    if best is None:
        raise ValueError("Insufficient eligible rolling laps in alternating validation")
    control.verify(ctx.work, ctx.lap, rows)
    pack_and_export(ctx.work, rows)
    artifact = ctx.work / "best-line.json"
    geometry = bench.read(ctx.work / "lines" / f"{best['line']}.json")
    freeze(artifact, geometry)
    if entry["group"] == "primary":
        guide.build(ctx.work, ctx.lap, archive.calibration(ctx.work), best["line"], best["stage"])
    persist_state(ctx.work, phase="complete", best=best, geometry=artifact.name)
    print(f"{ctx.work.name}: {best['base_s']:.3f} -> {best['candidate_s']:.3f} s, "
          f"{best['gain_pct']:.3f}%, target met: {best['met']}", flush=True)


def exit_count(rows):
    return sum(export.count(lap, "exit") for row in rows
               for lap in (*row["laps"], row.get("partial", {}), row.get("approach", {})))


def fail_count(rows):
    return sum(r["status"] != "finished" for r in rows)


def report_row(entry):
    summary = {k: entry[k] for k in ("id", "group", "driver", "source")}
    summary.update(vehicle=entry.get("vehicle"), configuration=entry.get("configuration"))
    if not entry["eligible"]:
        return dict(summary, outcome="excluded", reason=entry["reason"])
    work = Path(entry["work"])
    state = bench.read(work / "campaign-state.json") if (work / "campaign-state.json").exists() else {}
    protocol = work / "protocol.json"
    if protocol.exists():
        spec = bench.read(protocol)
        if "vehicle_setup" in spec:
            summary.update(vehicle=spec["vehicle"], configuration=spec["configuration"])
    rows = evidence.records(work) if protocol.exists() else []
    reference_rows = [r for r in rows if r["stage"] == "reference"]
    refs = evidence.times(reference_rows, "seam")
    search = [r for r in rows if r["stage"] == "search"]
    rfile = work / "reference.json"
    baseline = bench.read(rfile) if rfile.exists() else {}
    summary.update(outcome="inconclusive" if state.get("phase") == "blocked" else "pending",
                   reason=state.get("reason"),
                   reference_attempts=len(reference_rows), reference_median_s=baseline.get("median_s"),
                   reference_eligible=len(refs),
                   reference_policy=baseline.get("reference_policy"),
                   reference_with_limits=baseline.get("reference_with_limits"),
                   rolling_laps_with_exits=sum(bool(export.count(evidence.rolling(r), "exit")) for r in rows),
                   rolling_laps_uncertain=sum(bool(set(evidence.rolling(r).get("reasons", ())) - {"exit"})
                                              for r in rows),
                   screening_threshold_s=baseline.get("threshold_s"), search_attempts=len(search),
                   all_exits=exit_count(rows), all_failures=fail_count(rows))
    screened = optimize.rank(rows)
    if screened and baseline:
        best = screened[0]
        summary.update(screened_line=best["line"], screened_s=best["rolling_lap_s"],
                       screened_gain_pct=100 * (baseline["median_s"] - best["rolling_lap_s"]) / baseline["median_s"])
    results = []
    for stage in sorted({r["stage"] for r in rows if r["stage"].startswith("validation-")}):
        names = [r["line"] for r in rows if r["stage"] == stage and r["line"] != "seam"]
        if names:
            results.append(evidence.validation(rows, names[0], stage))
    confirmed = [r for r in results if r["confirmed"]]
    result = min(confirmed, key=lambda r: (r["candidate_s"], r["stage"])) if confirmed else (
        max(results, key=lambda r: len(r["ids"])) if results else None)
    if result is None and state.get("phase") == "blocked" and summary["reason"] is None:
        summary["reason"] = "Source ended without an alternating comparison"
    if result:
        validation = [r for r in rows if r["stage"] == result["stage"]]
        summary.update(candidate=result["line"], series=result["stage"],
                       base_eligible=len(result["base_clean_s"]), candidate_eligible=len(result["candidate_clean_s"]),
                       validation_reference_with_limits=result.get("base_with_track_limits"),
                       validation_exits=sum(export.count(evidence.rolling(r), "exit") for r in validation),
                       validation_uncertain=sum(bool(set(evidence.rolling(r).get("reasons", ())) - {"exit"})
                                                for r in validation),
                       validation_failures=fail_count(validation))
        if result["confirmed"]:
            gain = result["gain_pct"]
            summary.update(outcome="improved" if gain > 0 else "regressed" if gain < 0 else "tied",
                           base_s=result["base_s"], candidate_s=result["candidate_s"],
                           seconds_saved=result["base_s"] - result["candidate_s"],
                           gain_pct=gain, target_met=result["met"])
    outside = []
    for row in rows:
        stage, value = row["stage"], row["rolling_lap_s"]
        if row["line"] == "seam" or not value or not export.count(evidence.rolling(row), "exit"):
            continue
        if stage == "search":
            denominator = summary["reference_median_s"]
        else:
            denominator = next((r["base_s"] for r in confirmed if r["stage"] == stage), None)
        if denominator is not None:
            outside.append((100 * (denominator - value) / denominator, value, stage))
    if outside:
        gain, value, stage = max(outside)
        summary.update(best_exit_s=value, best_exit_gain_pct=gain, best_exit_stage=stage)
    return summary


def report(samples, output):
    rows = [report_row(entry) for entry in samples]
    completed = [r for r in rows if r["group"] == "external" and r.get("gain_pct") is not None]
    group = dict(completed=len(completed), improved=sum(r["gain_pct"] > 0 for r in completed),
                 target_met=sum(r["target_met"] for r in completed),
                 median_gain_pct=statistics.median(r["gain_pct"] for r in completed) if completed else None,
                 excluded=sum(r["outcome"] == "excluded" for r in rows),
                 inconclusive=sum(r["group"] == "external" and r["outcome"] == "inconclusive" for r in rows),
                 pending=sum(r["group"] == "external" and r["outcome"] == "pending" for r in rows))
    with (output / "comparison.csv").open("w", newline="", encoding="utf-8") as file:
        csv_rows = csv.DictWriter(file, COLUMNS, lineterminator="\n")
        csv_rows.writeheader()
        csv_rows.writerows(rows)
    telemetry.write_json(output / "comparison.json", dict(rows=rows, external=group))
    lines = ["# Gheo Interlagos geometry campaign", "",
             "Times are in seconds. Validation counts refer to the displayed series. "
             "All exits count detected events across all starts and laps.", "",
             f"| Source | Original car | B | C | Saved | Gain | Eligible B/C | All exits | All failures | Outcome | {evidence.TARGET_LABEL} |",
             "| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | --- | --- |"]
    for row in rows:
        cells = [row["id"], " ".join(filter(None, (row.get("vehicle"), row.get("configuration"))))]
        cells += [f"{row[key]:.3f}" if key in row else "—" for key in
                  ("base_s", "candidate_s", "seconds_saved", "gain_pct")]
        cells += [f"{row['base_eligible']}/{row['candidate_eligible']}" if "base_eligible" in row else "—",
                  str(row.get("all_exits", "-")), str(row.get("all_failures", "-")), row["outcome"],
                  ("Yes" if row["target_met"] else "No") if "target_met" in row else "-"]
        lines.append("| " + " | ".join(c.replace("|", r"\|") for c in cells) + " |")
    referenced = [row for row in rows if row.get("reference_attempts")]
    if referenced:
        lines += ["", "## Screening references", "",
                  f"| Source | Starts | Eligible rolling laps | Seam median (s) | {evidence.TARGET_LABEL} threshold (s) |",
                  "| --- | ---: | ---: | ---: | ---: |"]
        for r in referenced:
            median_s = f"{r['reference_median_s']:.3f}" if r["reference_median_s"] is not None else "-"
            cutoff = f"{r['screening_threshold_s']:.6f}" if r["screening_threshold_s"] is not None else "-"
            lines.append(f"| {r['id']} | {r['reference_attempts']} | {r['reference_eligible']} | {median_s} | {cutoff} |")
    screens = [row for row in rows if "screened_s" in row]
    if screens:
        lines += ["", "## Fastest eligible screens", "",
                  "| Source | Line | Rolling time (s) | Screening gain (%) |",
                  "| --- | --- | ---: | ---: |"]
        lines += [f"| {r['id']} | {r['screened_line']} | {r['screened_s']:.3f} | "
                  f"{r['screened_gain_pct']:.3f} |" for r in screens]
    lines += ["", f"External comparisons improved {group['improved']} of {group['completed']}. "
              f"{group['target_met']} met {evidence.TARGET_LABEL}. Excluded inputs {group['excluded']}, "
              f"inconclusive comparisons {group['inconclusive']}, pending {group['pending']}.",
              f"Median external gain: {group['median_gain_pct']:.3f}%." if completed else
              "The external median requires a completed comparison."]
    for row in rows:
        if row.get("reason"):
            lines.append(f"- {row['id']}. {row['reason']}")
    (output / "comparison.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("\n".join(lines), flush=True)


def plan_for(manifest_path, short_start=None, selection=None):
    """Compute the exact v1 run settings and file hashes without contacting BeamNG."""
    module_dir = Path(__file__).parent
    files = ("optimize.py", "generate.py", "geometry.py", "pace.py", "solver.py", "limits.py", "evidence.py",
             "bench.py", "campaign.py", "__main__.py", "profile.py")
    return json.loads(json.dumps(
        dict(primary=optimize.specification(optimize.PRIMARY), external=optimize.specification(optimize.EXTERNAL),
             source_manifest_sha256=bench.digest(manifest_path.read_bytes()),
             vehicle_selection=selection or vehicle_choice(None),
             vehicle_selector_sha256=bench.digest(Path(vehicle_config.__file__).read_bytes()),
             settings=bench.settings(short_start),
             contact_policy=limits.CONTACT_POLICY,
             reference_policy=bench.REFERENCE_POLICY,
             placement_sha256=bench.digest(Path(outlap.__file__).read_bytes()),
             lap_lab_sha256=bench.digest(ai_lap.LAPLAB.read_bytes()),
             optimizer_sources={name: bench.digest((module_dir / name).read_bytes()) for name in files},
             telemetry_sha256=bench.digest(Path(telemetry.__file__).read_bytes()),
             ai_driver_sha256=bench.digest(Path(ai_lap.__file__).read_bytes()),
             lab_sha256=bench.digest(Path(lab.__file__).read_bytes()),
             mcp_sha256=bench.digest(Path(mcp.__file__).read_bytes()),
             reference_starts_max=MAX_REFERENCE, validation_starts_max=MAX_VALIDATION)))


def verify_plan(path, directory=None, short_start=None, selection=None):
    if bench.read((directory or path.parent) / "optimizer-plan.json") != plan_for(path, short_start, selection):
        raise ValueError("Check the original optimizer, collector and manifest before resuming")


def workspace(path, manifest, short_start, output=None):
    """Keep archived manifest paths read-only when launching a new protocol."""
    if output is None and short_start is None:
        return path.parent, manifest
    directory = output or path.parent / "short-start" / str(float(short_start))
    if directory.resolve() == path.parent.resolve():
        raise ValueError("Choose a fresh campaign output directory")
    entries = []
    for entry in manifest["samples"]:
        key = entry["id"]
        if not key or Path(key).name != key or key == "..":
            raise ValueError("Invalid sample ID")
        entries.append(dict(entry, work=(directory / key).as_posix()))
    return directory, dict(manifest, samples=entries)


def run(args, manifest, directory):
    plan = plan_for(args.manifest, args.short_start, vehicle_choice(args))
    freeze(directory / "optimizer-plan.json", plan)
    course = track.load_track()
    if not course.sections:
        raise ValueError(f"Missing or incompatible track mod at {track.DEFAULT_MOD}")
    for entry in manifest["samples"]:
        if not entry["eligible"] or args.only not in ("all", entry["group"], entry["id"]):
            continue
        ctx = SimpleNamespace(work=Path(entry["work"]), lap=Path(entry["input"]), port=args.port,
                              short_start=args.short_start, **vars_for_vehicle(args))
        started = time.monotonic()
        if bench.digest(ctx.lap.read_bytes()) != entry["input_sha256"]:
            raise ValueError("Input differs from the frozen sample fingerprint")
        spec = preflight(ctx, ctx.lap)
        ctx.expected_protocol = fixed_protocol(spec)
        shared = (ctx.expected_protocol if ctx.historical_fixed_vehicle else
                  shared_protocol(spec))
        freeze(directory / "game-conditions.json", shared)
        ctx.work.mkdir(parents=True, exist_ok=True)
        bench.check_protocol(ctx.work, spec)
        state = ctx.work / "campaign-state.json"
        if state.exists() and bench.read(state).get("phase") == "complete":
            continue
        try:
            recipes = optimize.PRIMARY if entry["group"] == "primary" else optimize.EXTERNAL
            run_source(ctx, course, recipes, entry)
        except (OSError, ValueError, ai_lap.McpError) as error:
            persist_state(ctx.work, phase="blocked", reason=str(error))
            print(f"{entry['id']} blocked: {error}", flush=True)
            if (ctx.work / "protocol.json").exists():
                rows = evidence.records(ctx.work)
                if rows:
                    pack_and_export(ctx.work, rows)
            # If the shared simulator is unavailable, stop before assigning failures to other sources.
            ai_lap.connect(args.port)
        finally:
            print(f"{entry['id']} session elapsed: {time.monotonic() - started:.0f} wall seconds", flush=True)
            report(manifest["samples"], directory)


def vars_for_vehicle(args):
    return {key: getattr(args, key, None) for key in
            ("use_current_vehicle", "legacy_vehicle_config", "historical_fixed_vehicle")}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", type=Path, default=Path("experiments/samples.json"))
    parser.add_argument("--port", type=int, default=ai_lap.DEFAULT_PORT)
    outlap.option(parser)
    parser.add_argument("--legacy-vehicle-config", metavar="PATH",
                        help="explicit BeamNG .pc for sources without a saved setup")
    parser.add_argument("--historical-fixed-vehicle", action="store_true",
                        help="use the Sunburst Rally Asphalt manual for every source in a separate workspace")
    parser.add_argument("--output", type=Path, help="separate root for a new campaign or its resume")
    parser.add_argument("--only", default="all", help="all, primary, external, or a sample ID")
    parser.add_argument("action", choices=("run", "report", "check-plan"))
    args = parser.parse_args()
    if args.historical_fixed_vehicle and args.legacy_vehicle_config:
        parser.error("--historical-fixed-vehicle cannot be combined with a legacy vehicle override")
    if args.historical_fixed_vehicle and args.action == "run" and args.output is None:
        parser.error("--historical-fixed-vehicle requires a separate --output")
    manifest = bench.read(args.manifest)
    if manifest["schema"] != SCHEMA:
        raise ValueError("Unknown cohort schema")
    entries = manifest["samples"]
    for key in ("id", "work"):
        if len({e[key] for e in entries}) != len(entries):
            raise ValueError(f"Sample {key} must be unique")
    if args.only not in ("all", "primary", "external", *(e["id"] for e in entries)):
        raise ValueError(f"Unknown sample {args.only}")
    directory, manifest = workspace(args.manifest, manifest, args.short_start, args.output)
    entries = manifest["samples"]
    if args.output or args.short_start is not None:
        if (directory / "optimizer-plan.json").exists():
            if args.action != "report":
                verify_plan(args.manifest, directory, args.short_start, vehicle_choice(args))
        elif args.action != "run" or (directory.exists() and any(directory.iterdir())):
            raise ValueError("Use an empty directory for a new campaign or resume a matching plan")
    if args.action == "check-plan":
        verify_plan(args.manifest, directory, args.short_start, vehicle_choice(args))
        print("Verified the original optimizer, collector and cohort plan")
    elif args.action == "report":
        report(entries, directory)
    else:
        run(args, manifest, directory)


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, ai_lap.McpError) as error:
        sys.exit(f"error: {error}")
    except KeyboardInterrupt:
        sys.exit("stopped")
