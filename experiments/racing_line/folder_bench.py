"""Screen and validate new racing lines for a folder of human laps on two benches."""

import argparse
import csv
import json
import shutil
import subprocess
import sys
import uuid
import zipfile
from pathlib import Path
from types import SimpleNamespace

from bench import ai as ai_lap
from beamng import outlap
from shared import telemetry
from beamng import vehicle_config
from tracks import interlagos as track
from . import __main__ as cli
from . import bench, campaign, control, evidence, export, generate, guide, limits, pace, parallel_bench, solver

MACHINES = ("pc", "deck")
SHORT_START = 1080  # m along each target before the timing gate
SERIES = "folder"
RECIPES = {
    "smooth": (solver.Recipe(), None),
    "pace": (solver.Recipe(reserve=1.15), pace.Pace(bending=4)),
}
SUMMARY_FIELDS = (
    "source", "machine", "status", "reason", "human_s", "reference_line", "reference_note", "reference_s", "candidate",
    "screened_s", "validation_reference_s", "validation_candidate_s", "gain_pct",
    "target_met", "candidate_file", "best_line", "guide", "results",
    "reference_policy", "reference_with_limits", "validation_reference_with_limits",
    "resumed_from", "reused_references", "resume_note",
)
COLLECTOR_FILES = ("bench/ai.py", "beamng/lab.py", "beamng/mcp.py", "beamng/lapLab.lua",
                   "beamng/outlap.py", "beamng/beamlap.py", "beamng/vehicle_config.py",
                   "shared/telemetry.py", "shared/catalog.py", "shared/projection.py",
                   "tracks/interlagos.py", "tracks/interlagos.json")


def source_name(path):
    return path.name.removesuffix("_share.zip") + ".json" if path.suffix == ".zip" else path.name


def source_bytes(path):
    if path.suffix == ".zip":
        with zipfile.ZipFile(path) as share:
            return share.read(source_name(path))
    return path.read_bytes()


def sources(folder):
    laps = {}
    # Prefer the loose recording when both copies from the desktop app are present.
    for path in sorted(folder.glob("*.json")) + sorted(folder.glob("*_share.zip")):
        name = source_name(path)
        if name in laps:
            continue
        try:
            data = json.loads(source_bytes(path))
        except (ValueError, UnicodeError, KeyError, zipfile.BadZipFile) as error:
            raise ValueError(f"Cannot read {path.name}: {error}") from error
        if (isinstance(data, dict) and data.get("schema") == telemetry.SCHEMA
                and data.get("source") == "human" and data.get("start") == "rolling"):
            laps[name] = path
    if not laps:
        raise ValueError(f"No rolling Rubinho human recordings in {folder}")
    return [laps[name] for name in sorted(laps)]


def share_config(path, data):
    lap = json.loads(data)
    if not lap.get("vehicle_config_path") or not lap.get("vehicle_config_sha256"):
        return None
    name = vehicle_config.config_path(lap["vehicle"], lap["vehicle_config_path"])
    share_path = path if path.suffix == ".zip" else path.with_name(path.stem + "_share.zip")
    if not share_path.is_file():
        return None
    with zipfile.ZipFile(share_path) as share:
        if share.read(source_name(path)) != data:
            raise ValueError(f"Recording differs from its share ZIP: {path.name}")
        pc = share.read(name)
    if bench.digest(pc) != lap["vehicle_config_sha256"]:
        raise ValueError(f"Shared vehicle configuration differs from the recording: {name}")
    return name, pc


def install_config(ctx, entry):
    if "setup_error" in entry:
        raise ValueError(entry["setup_error"])
    if "setup" not in entry:
        return
    # The configured track ZIP normally resides under the active user folder's mods/.
    if ctx.mod.parent.name != "mods":
        print("Using the vehicle setup already installed in the active BeamNG user folder.", flush=True)
        return
    lap = bench.read(ctx.lap)
    name = vehicle_config.config_path(lap["vehicle"], lap["vehicle_config_path"])
    pc = ctx.lap.with_name("setup.pc").read_bytes()
    if name != entry["setup"] or bench.digest(pc) != lap["vehicle_config_sha256"]:
        raise ValueError("Shared vehicle configuration changed in the job snapshot")
    user = ctx.mod.parent.parent.resolve()
    target = user / name
    if not target.resolve().is_relative_to(user):
        raise ValueError("Vehicle configuration path leaves the BeamNG user folder")
    if target.exists():
        if target.read_bytes() != pc:
            raise ValueError(f"Existing vehicle configuration differs: {target}")
        return
    target.parent.mkdir(parents=True, exist_ok=True)
    with target.open("xb") as file:
        file.write(pc)
    print(f"Installed shared vehicle configuration: {name}", flush=True)


def previous_job(args):
    previous = getattr(args, "resume", None)
    if previous is None:
        return None, {}, {}
    if not previous.is_absolute():
        previous = args.folder / "bench-results" / previous
    previous = previous.resolve()
    job = bench.read(previous / "pc/job.json")
    if job["short_start"] != SHORT_START or job["legacy_config"] != args.legacy_vehicle_config:
        raise ValueError("The previous batch used a different approach or vehicle selection")
    overrides = {}
    with zipfile.ZipFile(previous / "source.zip") as original:
        for name in COLLECTOR_FILES:
            if name not in original.namelist():
                raise ValueError(f"Cannot reuse references after collector change: {name}")
            saved, current = original.read(name), (parallel_bench.ROOT / name).read_bytes()
            if saved.replace(b"\r\n", b"\n") != current.replace(b"\r\n", b"\n"):
                raise ValueError(f"Cannot reuse references after collector change: {name}")
            if saved != current:
                overrides[name] = saved
    entries = {entry["name"]: (machine, entry) for machine in MACHINES for entry in job["entries"][machine]}
    return previous, entries, overrides


def package_references(bundle, previous, old_entry, machine, entry_id, data):
    """Select the first three eligible historical reference starts in original order."""
    work = previous / machine / "results" / old_entry["id"]
    source = previous / "pc" / old_entry["source"]
    if (not work.resolve().is_relative_to((previous / machine / "results").resolve())
            or not source.resolve().is_relative_to((previous / "pc/source").resolve())):
        raise ValueError("Invalid reference paths in the previous batch")
    if source.read_bytes() != data:
        raise ValueError(f"Recording changed since the previous batch: {source.name}")
    protocol = work / "protocol.json"
    if not protocol.exists():
        return 0
    spec = bench.read(protocol)
    if spec["source_sha256"] != bench.digest(data) or spec["settings"] != bench.settings(SHORT_START):
        raise ValueError(f"Incompatible previous reference: {source.name}")
    selected = []
    for row in evidence.records(work):
        if row["stage"] != "reference":
            continue
        trial = dict(row, reference_policy=bench.REFERENCE_POLICY, reference_target=True)
        if evidence.eligible(trial):
            selected.append(row)
        if len(selected) == evidence.MIN_RUNS:
            break
    if not selected:
        return 0
    control.verify(work, source, selected)
    prefix = f"reuse/{entry_id}"
    bundle.write(protocol, f"{prefix}/protocol.json")
    bundle.write(previous / machine / "results/station.json", f"{prefix}/station.json")
    for row in selected:
        raw = work / "raw" / row["id"]
        if not (raw / "attempt.json").is_file():
            raise ValueError(f"Missing original reference files at {raw}")
        for path in sorted(raw.rglob("*.json")):
            if path.is_symlink() or not path.resolve().is_relative_to(raw.resolve()):
                raise ValueError(f"Invalid previous reference file: {path}")
            bundle.write(path, f"{prefix}/raw/{row['id']}/{path.relative_to(raw).as_posix()}")
    return len(selected)


def snapshot(archive, args, laps):
    previous, old_entries, overrides = previous_job(args)
    jobs = {machine: [] for machine in MACHINES}
    with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED) as bundle:
        parallel_bench.snapshot_code(bundle, __file__, overrides=overrides)
        bundle.write(guide.TEMPLATE, "experiments/racing_line/guide.html")
        for i, lap in enumerate(laps):
            name = source_name(lap)
            data = source_bytes(lap)
            entry = dict(id=f"{i + 1:04d}", name=name, source=f"source/{i + 1:04d}/{name}")
            try:
                config = share_config(lap, data)
            except (OSError, ValueError, KeyError, ai_lap.McpError, zipfile.BadZipFile) as error:
                entry["setup_error"] = str(error)
            else:
                if config:
                    entry["setup"], pc = config
                    bundle.writestr(f"source/{entry['id']}/setup.pc", pc)
            machine = MACHINES[i % len(MACHINES)]
            if name in old_entries:
                machine, old_entry = old_entries[name]
                count = package_references(bundle, previous, old_entry, machine, entry["id"], data)
                entry.update(resumed_from=previous.name, reuse_count=count)
            jobs[machine].append(entry)
            bundle.writestr(entry["source"], data)
        bundle.writestr("job.json", json.dumps(dict(
            entries=jobs, short_start=SHORT_START, legacy_config=args.legacy_vehicle_config,
            mods={"pc": str(args.pc_mod.resolve()), "deck": args.deck_mod},
        ), indent=2))


def check_station(machine, mod, *, resume=False):
    course = track.load_track(mod)
    if not course.sections:
        raise ValueError(f"Missing or incompatible Gheo Interlagos calibration: {mod}")
    client, check = ai_lap.connect(ai_lap.DEFAULT_PORT)
    if check["level"].lower() != bench.LEVEL:
        raise ValueError("Load Gheo Interlagos in single player")
    bench.settle(client)
    bench.check_conditions(client.lua_json(bench.CONDITIONS))
    quality = client.lua('return tostring(settings.getValue("GraphicOverallQuality"))')
    if machine == "deck" and quality != "Low":
        raise ValueError(f"Set the Deck graphics preset to Low (currently {quality})")
    station = Path("results/station.json")
    current = dict(
        game=check["game"], level=check["level"], graphics=quality,
        track_sha256=bench.digest(mod.read_bytes()),
    )
    if resume and station.exists():
        previous = bench.read(station)
        if any(previous[key] != current[key] for key in ("game", "level", "track_sha256")):
            raise ValueError("Station game or track changed; use a fresh batch")
    else:
        telemetry.write_json(station, current)


def check_cancel():
    if parallel_bench.CANCEL.exists():
        raise KeyboardInterrupt


def reference_line(original, distance):
    points = ai_lap.script_from_lap(original)
    try:
        outlap.plan(ai_lap.smooth_seam(points), distance)
    except (ValueError, ai_lap.McpError) as error:
        outlap.plan(points, distance)
        return "base", str(error)
    return "seam", ""


def reuse_references(ctx, course, key, summary, rows):
    entry = ctx.entry
    if "resumed_from" not in entry:
        return
    summary.update(resumed_from=entry["resumed_from"], reused_references=0,
                   resume_note=entry.get("resume_note", ""))
    if not entry["reuse_count"]:
        return
    reuse = Path("reuse") / entry["id"]
    prior = bench.read(reuse / "protocol.json")
    old_station = bench.read(reuse / "station.json")
    station = bench.read(Path("results/station.json"))
    if old_station["track_sha256"] != station["track_sha256"]:
        summary["resume_note"] = "Track ZIP changed; measuring a fresh baseline"
        print(summary["resume_note"], flush=True)
        return
    expected = dict(prior, contact_policy=limits.CONTACT_POLICY, reference_policy=bench.REFERENCE_POLICY)
    if any(bench.read(path)["line"] != key for path in reuse.glob("raw/*/attempt.json")):
        summary["resume_note"] = "Reference geometry changed; measuring a fresh baseline"
        print(summary["resume_note"], flush=True)
        return
    spec = campaign.preflight(ctx, ctx.lap)
    if spec != expected:
        differences = sorted(k for k in spec.keys() | expected.keys() if spec.get(k) != expected.get(k))
        summary["resume_note"] = "Reference conditions changed; measuring a fresh baseline: " + ", ".join(differences)
        print(summary["resume_note"], flush=True)
        return
    bench.check_protocol(ctx.work, spec)
    protocol = ctx.work / "protocol.json"
    raw = ctx.work / "raw"
    raw.mkdir()
    for path in sorted((reuse / "raw").iterdir()):
        check_cancel()
        attempt = raw / path.name
        shutil.copytree(path, attempt)
        if not (attempt / "original-protocol.json").exists():
            shutil.copyfile(reuse / "protocol.json", attempt / "original-protocol.json")
        shutil.copyfile(protocol, attempt / "reference-protocol.json")
        telemetry.write_json(attempt / "reference-import.json", dict(
            job=entry["resumed_from"], machine=ctx.machine,
            attempt_sha256=bench.digest((attempt / "attempt.json").read_bytes())))
    rows[:] = evidence.index(ctx.work, course)
    control.verify(ctx.work, ctx.lap, rows)
    summary["reused_references"] = sum(evidence.eligible(row) for row in rows)
    print(f"Reused {summary['reused_references']} reference lap(s) from {entry['resumed_from']}", flush=True)


def run_lap(ctx, course, summary, rows):
    original = ai_lap.load_lap(ctx.lap)[1]
    summary["human_s"] = original["info"]["time_s"]
    key, note = reference_line(original, ctx.short_start)
    summary.update(reference_line=key, reference_note=note)
    if note:
        print(f"Using the original recorded reference: {note}", flush=True)
    generated = []
    rejected = {}
    for name, (recipe, model) in RECIPES.items():
        check_cancel()
        try:
            line = generate.build(ctx.lap, course, recipe, model)
            outlap.plan(ai_lap.script_from_lap(line), ctx.short_start)
            generate.save(cli.line_path(ctx, name), line)
        except ValueError as error:
            rejected[name] = str(error)
        else:
            generated.append(name)
    if rejected:
        telemetry.write_json(ctx.work / "rejected-lines.json", rejected)
    if not generated:
        raise ValueError("Neither candidate met the geometry checks. See rejected-lines.json.")
    check_cancel()
    if not (ctx.work / "protocol.json").exists():
        reuse_references(ctx, course, key, summary, rows)
    elif rows and "resumed_from" in ctx.entry:
        summary.update(resumed_from=ctx.entry["resumed_from"],
                       reused_references=sum(evidence.eligible(row) and bool(row.get("imported_reference"))
                                             for row in rows))
    campaign.reference(ctx, course, rows, key)
    reference = evidence.reference(rows)
    summary.update(reference_s=reference["median_s"],
                   reference_policy=reference.get("reference_policy"),
                   reference_with_limits=reference.get("reference_with_limits", 0))
    validation_started = any(row["stage"].startswith("validation-") for row in rows)
    for name in generated:
        check_cancel()
        if not any(row["stage"] == "search" and row["line"] == name
                   and (row["status"] == "finished" or validation_started)
                   for row in rows):
            campaign.start(ctx, course, "search", name, rows)
    screened = [row for row in rows if row["stage"] == "search" and evidence.eligible(row)]
    if not screened:
        raise ValueError("Neither candidate produced an eligible rolling lap")
    best = None
    for rank, row in enumerate(sorted(screened, key=lambda row: row["rolling_lap_s"]), 1):
        check_cancel()
        name = row["line"]
        result = campaign.validate(ctx, course, rows, name, f"{SERIES}-{rank}")
        if result["confirmed"] and (best is None or result["gain_pct"] > best[0]["gain_pct"]):
            best = result, row
        if best and best[0]["gain_pct"] > 0:
            break
    if best is None:
        raise ValueError("Insufficient eligible rolling laps to validate the candidates")
    result, row = best
    name = row["line"]
    control.verify(ctx.work, ctx.lap, rows)
    summary.update(candidate=name, screened_s=row["rolling_lap_s"],
                   candidate_file=f"lines/{name}.json")
    summary.update(validation_reference_s=result["base_s"], validation_candidate_s=result["candidate_s"],
                   validation_reference_with_limits=result.get("base_with_track_limits", 0),
                   gain_pct=result["gain_pct"], target_met=result["met"])
    if result["gain_pct"] > 0:
        campaign.freeze(ctx.work / "best-line.json", bench.read(cli.line_path(ctx, name)))
        summary["best_line"] = "best-line.json"
    else:
        summary["status"] = "no_gain"
    check_cancel()
    guide.build(ctx.work, ctx.lap, course, name, result["stage"], include_details=True)
    summary["guide"] = "drive.html"


def worker(phase, machine):
    job = bench.read(Path("job.json"))
    mod = Path(job["mods"][machine]).expanduser()
    results = Path("results")
    results.mkdir(exist_ok=True)
    if phase == "check":
        check_station(machine, mod)
        return 0
    resume = phase == "resume-drive"
    if resume:
        check_station(machine, mod, resume=True)

    course = track.load_track(mod)
    failed = False
    for entry in job["entries"][machine]:
        if parallel_bench.CANCEL.exists():
            return 130
        work = results / entry["id"]
        work.mkdir(exist_ok=resume)
        previous = work / "summary.json"
        prior = bench.read(previous) if resume and previous.exists() else {}
        if prior.get("status") in ("finished", "no_gain"):
            print(f"{machine}: {entry['name']} already complete", flush=True)
            continue
        if prior:
            history = work / "resume-history.json"
            previous_runs = bench.read(history) if history.exists() else []
            telemetry.write_json(history, previous_runs + [dict(resumed_at=bench.timestamp(), summary=prior)])
        print(f"{machine}: {entry['name']}", flush=True)
        prior.pop("reason", None)
        summary = dict(prior, source=entry["name"], machine=machine, status="finished",
                       results=f"{machine}/{work.as_posix()}")
        ctx = SimpleNamespace(work=work, lap=Path(entry["source"]), mod=mod,
                              port=ai_lap.DEFAULT_PORT, short_start=job["short_start"],
                              legacy_vehicle_config=job["legacy_config"], cancel=parallel_bench.CANCEL,
                              entry=entry, machine=machine)
        rows = []
        try:
            if resume and (work / "protocol.json").exists():
                rows[:] = evidence.index(work, course)
                control.verify(work, ctx.lap, rows)
            install_config(ctx, entry)
            run_lap(ctx, course, summary, rows)
        except KeyboardInterrupt:
            summary.update(status="cancelled", reason="Cancelled")
        except (OSError, ValueError, KeyError, TypeError, ai_lap.McpError) as error:
            summary.update(status="failed", reason=str(error))
            print(f"{entry['name']}: {error}", file=sys.stderr, flush=True)
        finally:
            telemetry.write_json(work / "summary.json", summary)
            export.export(work, rows)
        if summary["status"] == "cancelled":
            return 130
        failed |= summary["status"] == "failed"
    return int(failed)


def report(folder, jobs):
    files = ("summary.csv", "attempts.csv", "events.csv")
    with ((folder / files[0]).open("w", newline="", encoding="utf-8") as summary,
          (folder / files[1]).open("w", newline="", encoding="utf-8") as attempts,
          (folder / files[2]).open("w", newline="", encoding="utf-8") as events):
        index = csv.DictWriter(summary, fieldnames=SUMMARY_FIELDS)
        index.writeheader()
        tables = [
            csv.writer(attempts), csv.writer(events),
        ]
        for writer, fields in zip(tables, (export.ATTEMPT_FIELDS, export.EVENT_FIELDS)):
            writer.writerow(("source", "machine", *fields))
        ordered = sorted((entry["id"], machine, entry["name"])
                         for machine in MACHINES for entry in jobs[machine])
        for entry_id, machine, source in ordered:
            relative = Path(machine) / "results" / entry_id
            work = folder / relative
            path = work / "summary.json"
            index.writerow(bench.read(path) if path.exists() else
                           dict(source=source, machine=machine, status="missing", results=relative.as_posix()))
            for writer, filename in zip(tables, files[1:]):
                path = work / filename
                if path.exists():
                    with path.open(newline="", encoding="utf-8") as file:
                        reader = csv.reader(file)
                        next(reader, None)
                        writer.writerows((source, machine, *row) for row in reader)


def run(args):
    laps = sources(args.folder)
    job_id = uuid.uuid4().hex[:12]
    folder = args.folder.resolve() / "bench-results" / job_id
    local, remote = folder / "pc", folder / "deck"
    local.mkdir(parents=True)
    remote.mkdir()
    deck = parallel_bench.Deck(args.deck, args.identity.expanduser().resolve(), job_id)
    archive = folder / "source.zip"
    snapshot(archive, args, laps)
    with zipfile.ZipFile(archive) as bundle:
        bundle.extractall(local)
    jobs = bench.read(local / "job.json")["entries"]
    print(f"PC: {len(jobs['pc'])} lap(s). Deck: {len(jobs['deck'])} lap(s).", flush=True)
    print(f"Results: {folder}\nDeck job: ~/{deck.path}", flush=True)
    deck.upload(archive)
    pc_cmd = [sys.executable, "-B", "-u", "-m", __spec__.name, "--worker"]
    deck_cmd = ["python3", "-B", "-u", "-m", __spec__.name, "--worker"]
    pc_check = subprocess.run([*pc_cmd, "check", "pc"], cwd=local).returncode
    deck_check = subprocess.run(deck.command(*deck_cmd, "check", "deck")).returncode
    deck.fetch(remote)
    if pc_check or deck_check:
        report(folder, jobs)
        raise ValueError("Station check failed. See the messages above before starting the batch.")
    print("Both stations are ready.", flush=True)
    if args.check:
        return 0

    flags = ({"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP} if sys.platform == "win32"
             else {"start_new_session": True})
    processes = []
    codes = [1]
    try:
        for machine, command, cwd in (
            ("pc", [*pc_cmd, "drive", "pc"], local),
            ("deck", deck.command(*deck_cmd, "drive", "deck"), None),
        ):
            with (folder / f"{machine}.log").open("w", encoding="utf-8") as log:
                processes.append(subprocess.Popen(command, cwd=cwd, stdout=log,
                                                  stderr=subprocess.STDOUT, **flags))
        codes = [process.wait() for process in processes]
    except (KeyboardInterrupt, OSError) as error:
        (local / parallel_bench.CANCEL).touch()
        codes = [130] if isinstance(error, KeyboardInterrupt) else [1]
        try:
            subprocess.run(deck.command("touch", str(parallel_bench.CANCEL)), check=True)
        except (OSError, subprocess.CalledProcessError) as error:
            print(f"Could not request cancellation on the Deck: {error}", file=sys.stderr)
        for process in processes:
            process.wait()
    finally:
        try:
            deck.fetch(remote)
        finally:
            report(folder, jobs)
    print(f"Summary: {folder / 'summary.csv'}", flush=True)
    return max(codes)


def main():
    if sys.argv[1:2] == ["--worker"]:
        phase, machine = sys.argv[2:]
        try:
            return worker(phase, machine)
        except (OSError, ValueError, ai_lap.McpError) as error:
            sys.exit(f"{machine}: {error}")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path, help="directory containing human lap JSON files or share ZIPs")
    parser.add_argument("--check", action="store_true", help="verify the stations without driving")
    parser.add_argument("--resume", type=Path, help="previous batch ID or directory from which to reuse reference laps")
    parser.add_argument("--deck", default=parallel_bench.DECK)
    parser.add_argument("--identity", type=Path, default=parallel_bench.KEY)
    parser.add_argument("--pc-mod", type=Path, default=track.DEFAULT_MOD)
    parser.add_argument("--deck-mod", default=parallel_bench.DECK_MOD)
    parser.add_argument("--legacy-vehicle-config")
    args = parser.parse_args()
    if not args.folder.is_dir():
        parser.error("folder must be an existing directory")
    try:
        return run(args)
    except (OSError, ValueError, ai_lap.McpError, subprocess.CalledProcessError) as error:
        sys.exit(f"error: {error}")


if __name__ == "__main__":
    sys.exit(main())
