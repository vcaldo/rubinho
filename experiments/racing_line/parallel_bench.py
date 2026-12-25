"""Run independent, alternating line comparisons on the PC and the Steam Deck."""

import argparse
import csv
import json
import shlex
import subprocess
import sys
import uuid
import zipfile
from pathlib import Path

from bench import ai as ai_lap
from shared import telemetry
from tracks import interlagos as track
from . import bench, evidence, geometry


ROOT = Path(__file__).resolve().parents[2]
DECK = "deck@192.168.1.206"
DECK_MOD = ("~/.local/share/Steam/steamapps/compatdata/284160/pfx/drive_c/users/"
            "steamuser/AppData/Local/BeamNG/BeamNG.drive/current/mods/Gheo_Interlagos.zip")
KEY = Path.home() / ".ssh/rubinho_deck_ed25519"
CANCEL = Path("cancel")


def snapshot_code(bundle, worker_file, *, overrides=None):
    tracked = subprocess.check_output(
        ["git", "ls-files", "-z", "--", "*.py", "*.lua", "tracks/interlagos.json"],
        cwd=ROOT, text=True,
    )
    paths = {Path(name) for name in tracked.split("\0") if name}
    paths.add(Path(worker_file).resolve().relative_to(ROOT))
    for path in sorted(paths):
        if path.parent.as_posix() in ("bench", "beamng", "shared", "tracks", "dashboard",
                                      "experiments", "experiments/racing_line"):
            name = path.as_posix()
            if overrides and name in overrides:
                bundle.writestr(name, overrides[name])
            else:
                bundle.write(ROOT / path, name)


def snapshot(archive, args):
    source, candidate = args.source, args.candidate
    with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED) as bundle:
        snapshot_code(bundle, __file__)
        bundle.write(source, f"source/{source.name}")
        bundle.write(candidate, "candidate/line.json")
        bundle.writestr("job.json", json.dumps({
            "source": f"source/{source.name}",
            "candidate": "candidate/line.json",
            "candidate_name": candidate.name,
            "legacy_config": args.legacy_vehicle_config,
            "pairs": args.pairs,
            "mods": {"pc": str(args.pc_mod.resolve()), "deck": args.deck_mod},
            "revision": subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip(),
        }, indent=2))


def preflight(source, candidate, mod, machine, prepare, legacy_config):
    original = ai_lap.load_lap(source)[1]
    variant = ai_lap.load_lap(candidate)[1]
    if variant.get("schema") != "rubinho.line/1":
        raise ValueError("The candidate must be a Rubinho line made from the supplied source")
    ai_lap.original_recording(variant, candidate, source)
    course = track.load_track(mod)
    if not course.sections:
        raise ValueError(f"Missing or incompatible Gheo Interlagos calibration: {mod}")
    geometry.check_lap(original, course)
    client, check = ai_lap.connect(ai_lap.DEFAULT_PORT)
    bench.settle(client)
    ai_lap.smooth_seam(ai_lap.prepare_lap(original, check))
    ai_lap.prepare_lap(variant, check)
    quality = client.lua('return tostring(settings.getValue("GraphicOverallQuality"))')
    if machine == "deck" and quality != "Low":
        raise ValueError(f"Set the Deck graphics preset to Low (currently {quality})")
    if prepare:
        check = bench.prepare(client, original, legacy_config=legacy_config)
        telemetry.write_json(Path("results/protocol.json"), bench.protocol(client, check, source))
    return dict(game=check["game"], level=check["level"], graphics=quality,
                track_sha256=bench.digest(mod.read_bytes()))


def worker(phase, machine):
    job = bench.read(Path("job.json"))
    source, candidate = Path(job["source"]), Path(job["candidate"])
    mod = Path(job["mods"][machine]).expanduser()
    legacy = job["legacy_config"]
    results = Path("results")
    results.mkdir(exist_ok=True)
    if phase in ("check", "prepare"):
        info = preflight(source, candidate, mod, machine, phase == "prepare", legacy)
        telemetry.write_json(results / "station.json", info)
        return 0

    failed = False
    for pair in range(1 if machine == "pc" else 2, job["pairs"] + 1, 2):
        for name, line in (("reference", None), ("candidate", candidate)):
            if CANCEL.exists():
                return 130
            stage = f"{pair:03d}-{name}"
            try:
                bench.run(results, source, line, stage, smooth_seam=line is None,
                          legacy_config=legacy, mod=mod, cancel=CANCEL)
            except KeyboardInterrupt:
                return 130
            except Exception as error:
                print(f"{stage} failed: {error}", file=sys.stderr, flush=True)
                failed = True
                if not any(bench.read(path).get("stage") == stage for path in results.glob("raw/*/attempt.json")):
                    return 1
    return int(failed)


class Deck:
    def __init__(self, host, identity, job_id):
        self.host = host
        self.path = f"rubinho-bench/jobs/{job_id}"
        self.options = ["-o", "BatchMode=yes", "-o", "StrictHostKeyChecking=yes",
                        "-o", "IdentitiesOnly=yes", "-o", "ConnectTimeout=10",
                        "-o", "ServerAliveInterval=15", "-o", "ServerAliveCountMax=3", "-i", str(identity)]

    def command(self, *args):
        return ["ssh", *self.options, self.host, f"cd {shlex.quote(self.path)} && {shlex.join(args)}"]

    def upload(self, archive):
        subprocess.run(["ssh", *self.options, self.host,
                        f"mkdir -p rubinho-bench/jobs && mkdir {shlex.quote(self.path)}"], check=True)
        subprocess.run(["scp", *self.options, str(archive), f"{self.host}:{self.path}/source.zip"], check=True)
        subprocess.run(self.command("python3", "-m", "zipfile", "-e", "source.zip", "."), check=True)

    def fetch(self, target):
        subprocess.run(["scp", *self.options, "-r", f"{self.host}:{self.path}/results", str(target)], check=True)


def compare_stations(local, remote, check_only):
    a, b = [bench.read(folder / "results/station.json") for folder in (local, remote)]
    for key in ("game", "level", "track_sha256"):
        if a[key] != b[key]:
            raise ValueError(f"Bench conditions differ in {key}: {a[key]} / {b[key]}")
    if not check_only:
        a_spec, b_spec = [bench.read(folder / "results/protocol.json") for folder in (local, remote)]
        changed = sorted(k for k in a_spec.keys() | b_spec.keys() if a_spec.get(k) != b_spec.get(k))
        if changed:
            raise ValueError("Bench protocols differ in " + ", ".join(changed))
    print(f"Matched {a['game']} on {a['level']} (PC {a['graphics']}, Deck {b['graphics']}).", flush=True)


def report(folder, mod):
    course = track.load_track(mod)
    rows = []
    pairs = {}
    for machine in ("pc", "deck"):
        directory = folder / machine / "results"
        for path in sorted(directory.glob("raw/*/attempt.json")):
            result = evidence.summarize(path.parent, course)
            pair, line = result["stage"].split("-", 1)
            rolling = evidence.rolling(result)
            accepted = evidence.eligible(result)
            rows.append(dict(machine=machine, pair=int(pair), line=line, status=result["status"],
                             rolling_s=result["rolling_lap_s"], top_speed_kmh=result["top_speed_kmh"],
                             damage=result["damage"], wall_s=result.get("wall_s"), eligible=accepted,
                             reasons=", ".join(rolling.get("reasons", [])), error=result.get("error", ""),
                             contact_policy=(result.get("contact_policy") or {}).get("version", "strict"),
                             warnings=", ".join(rolling.get("warnings", [])),
                             reference_policy=result.get("reference_policy", "strict"),
                             rolling_track_valid=rolling.get("valid"),
                             reference_limit_override=evidence.reference_limit_exception(result),
                             attempt=result["id"]))
            if accepted:
                pairs.setdefault((machine, int(pair)), {})[line] = result["rolling_lap_s"]
    if not rows:
        return
    with (folder / "comparison.csv").open("w", newline="", encoding="utf-8") as file:
        writer = csv.DictWriter(file, fieldnames=rows[0].keys())
        writer.writeheader()
        writer.writerows(sorted(rows, key=lambda row: row["pair"]))
    with (folder / "pairs.csv").open("w", newline="", encoding="utf-8") as file:
        writer = csv.writer(file)
        writer.writerow(["machine", "pair", "reference_s", "candidate_s", "gain_s"])
        for (machine, pair), laps in sorted(pairs.items(), key=lambda item: item[0][1]):
            if laps.keys() == {"reference", "candidate"}:
                writer.writerow([machine, pair, laps["reference"], laps["candidate"],
                                 round(laps["reference"] - laps["candidate"], 3)])


def run(args):
    job_id = uuid.uuid4().hex[:12]
    folder = args.output.resolve() / job_id
    local, remote = folder / "pc", folder / "deck"
    local.mkdir(parents=True)
    remote.mkdir()
    deck = Deck(args.deck, args.identity.expanduser().resolve(), job_id)
    print(f"Local job: {folder}\nDeck job: ~/{deck.path}", flush=True)
    archive = folder / "source.zip"
    snapshot(archive, args)
    with zipfile.ZipFile(archive) as bundle:
        bundle.extractall(local)
    deck.upload(archive)
    pc_cmd = [sys.executable, "-B", "-u", "-m", __spec__.name, "--worker"]
    deck_cmd = ["python3", "-B", "-u", "-m", __spec__.name, "--worker"]
    phase = "check" if args.check else "prepare"
    subprocess.run([*pc_cmd, phase, "pc"], cwd=local, check=True)
    subprocess.run(deck.command(*deck_cmd, phase, "deck"), check=True)
    deck.fetch(remote)
    compare_stations(local, remote, args.check)
    if args.check:
        return 0

    # Keep both children running while waiting. The cancel files let each game brake cleanly.
    flags = {"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP} if sys.platform == "win32" else {
        "start_new_session": True}
    print(f"Running {args.pairs} pairs. Follow pc.log and deck.log in the local job folder.", flush=True)
    with (folder / "pc.log").open("w") as pc_log, (folder / "deck.log").open("w") as deck_log:
        processes = []
        try:
            processes.append(subprocess.Popen([*pc_cmd, "drive", "pc"], cwd=local,
                                              stdout=pc_log, stderr=subprocess.STDOUT, **flags))
            processes.append(subprocess.Popen(deck.command(*deck_cmd, "drive", "deck"),
                                              stdout=deck_log, stderr=subprocess.STDOUT, **flags))
            codes = [process.wait() for process in processes]
        except (KeyboardInterrupt, OSError):
            (local / CANCEL).touch()
            subprocess.run(deck.command("touch", str(CANCEL)), check=False)
            for process in processes:
                process.wait()
            codes = [130]
    deck.fetch(remote)
    report(folder, args.pc_mod)
    print(f"Results: {folder}", flush=True)
    return max(codes)


def main():
    if sys.argv[1:2] == ["--worker"]:
        return worker(*sys.argv[2:])
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--candidate", type=Path, required=True)
    parser.add_argument("--pairs", type=int, default=4, help="total pairs across both benches (at least 2)")
    parser.add_argument("--check", action="store_true", help="verify both stations without starting the AI")
    parser.add_argument("--deck", default=DECK)
    parser.add_argument("--identity", type=Path, default=KEY)
    parser.add_argument("--pc-mod", type=Path, default=track.DEFAULT_MOD)
    parser.add_argument("--deck-mod", default=DECK_MOD)
    parser.add_argument("--output", type=Path, default=ROOT / "experiments/parallel-benches")
    parser.add_argument("--legacy-vehicle-config")
    args = parser.parse_args()
    if args.pairs < 2:
        parser.error("--pairs must be at least 2")
    try:
        return run(args)
    except (OSError, ValueError, subprocess.CalledProcessError) as error:
        sys.exit(f"error: {error}")


if __name__ == "__main__":
    sys.exit(main())
