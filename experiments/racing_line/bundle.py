"""Make local portable copies of the final driving aids and audited Interlagos evidence."""
import argparse
import csv
import math
import re
import subprocess
import tempfile
import zipfile
from pathlib import Path

from . import bench, confirmation, evidence, explore, ledger, overview

ROOT = Path("experiments")
MANIFEST = ROOT / "samples.json"
DRIVING = ("drive.html", "braking.html", "corners.csv", "braking.csv", "best-line.json", "tyres.csv")
JOURNALS = ("lines", "runs", "offline", "diagnostics", "validation", "response", "waves")
COMPARISON = ("comparison.csv", "comparison.json", "comparison.md", "excursions.csv")
INDEX = {
    ROOT: (*COMPARISON, "game-conditions.json", "input-audit.json", "integrity.json", "optimizer-plan.json", "overview.html",
           "primary-studies.csv", "primary-screens.md", "primary-screens.csv", "section-minima.csv",
           "reference-limits.csv", "reference-limits.md", "reference-map.html",
           "samples.json", "timing-resolution.csv", "unique-starts.csv", "validated.csv", "validated.md"),
    ROOT / "board-survey": ("plan.json", "inputs.json", "survey.md", "survey.csv"),
    ROOT / "response": (*COMPARISON, "plan.json"),
    ROOT / "primary-joint": ("pilot.json",),
}
REPORTS = {
    "attempts.csv", "best-line.json", "braking.csv", "braking.html", "campaign-state.json", "corners.csv",
    "drive.html", "envelope-screening.json", "envelope.json", "events.csv", "exception-bounds.json",
    "excursions.csv", "exposure.csv", "finalists.json", "headroom.json", "inherited.json", "optimizer.json",
    "predictions.csv", "protocol.json", "reference.json", "search.json", "speed-budget.json", "tyres.csv",
    "development-plan.json", "preview-plan.json", "prior.json", "spring-prior.json", "spring-errors.json",
    "blend-plan.json", "density-direct-power.json", "density-exit-pace.json", "phase-diagnostic.json",
    "pilot.json", "polish-plan.json", "selection.json", "sparse-preview-inset-high.json", "rules.json",
    "choice.json", "ideal-pilot.json", "rollout-fit.json", "rollout-check.json", "rollout-predictions.json",
    "sealed.json", "policy.json",
}
CHECKS = "SHA256SUMS.txt"
GIT_FILES = (Path(".gitignore"), Path(".gitattributes"), ROOT / ".gitignore", ROOT / "interlagos" / ".gitignore")


def public_input(row):
    """Only numeric trace rows from fingerprinted public replay IDs are portable."""
    file = Path(row["input"])
    ident = int(row["replay"])
    if file not in {ROOT / kind / "inputs" / f"replay-{ident}.beamlap" for kind in ("beamlap", "board-survey")}:
        raise ValueError("Unexpected public input path")
    data = bench.read(file)
    trace = data.get("trace", {})
    if (bench.digest(file.read_bytes()) != row["input_sha256"]
            or set(data) != {"direction", "course", "lapTime", "trace"}
            or data["direction"] != "forward" or data["course"] != {"levelId": "gheo_interlagos", "closed": True}
            or set(trace) != {"hz", "samples"} or not isinstance(trace["samples"], list)
            or trace["hz"] != 10 or not trace["samples"]
            or type(data["lapTime"]) not in (int, float) or not 0 < data["lapTime"] < math.inf
            or any(not isinstance(p, list) or len(p) != 8 or not all(type(v) in (int, float)
                   and math.isfinite(v) for v in p) for p in trace["samples"])):
        raise ValueError(f"Unexpected public replay format or fingerprint {ident}")
    return file


def verify_files(items):
    seen = {CHECKS.lower(), "start-here.txt"}
    for key, file in items.items():
        relative = Path(key)
        if (relative.anchor or relative.as_posix() != key or "\\" in key or ":" in key
                or ".." in relative.parts or relative.name.lower() == "resume.md" or key.lower() in seen
                or file.anchor or ".." in file.parts or file.name.lower() == "resume.md"
                or not file.is_file() or file.resolve() != Path.cwd() / file or file.is_symlink()):
            raise ValueError(f"Invalid evidence path {key}")
        seen.add(key.lower())


def campaigns():
    """Return completed extensions and at most one trailing search-only study."""
    records = bench.read(ROOT / "integrity.json")["studies"]
    studies = [s["study"] for s in records]
    if studies.count(confirmation.NAME) != 1:
        raise ValueError("Include the original confirmation before exporting the campaign")
    extra = records[studies.index(confirmation.NAME)+1:]
    completed,paused = [],[]
    for entry in extra:
        name = entry["study"]
        if (paused or name in (*confirmation.STUDIES,confirmation.NAME,*completed)
                or not re.fullmatch(r"primary-[a-z][a-z0-9-]*",name)):
            raise ValueError("Unexpected post-confirmation evidence folder")
        if explore.allowed_folder(ROOT,Path(name)):
            completed.append(name)
        elif (entry.get("comparisons")==[] and (ROOT/name/"policy.json").is_file()
                and bench.read(ROOT/name/"campaign-state.json")["phase"]=="search"):
            paused.append(name)
        else:
            raise ValueError("Unknown post-confirmation study state")
    return completed,paused


def extensions():
    completed,paused = campaigns()
    return completed+paused


def study_flags():
    completed,paused = campaigns()
    return "".join(f' {option} {name.removeprefix("primary-")}'
                   for option,names in (("--extension",completed),("--paused",paused)) for name in names)


def winner():
    with (ROOT / "validated.csv").open(newline="", encoding="utf-8") as file:
        primary = next(row for row in csv.DictReader(file) if row["group"] == "primary")
    chosen, earlier = confirmation.prepare(MANIFEST)
    fixed = ROOT / confirmation.NAME
    result = confirmation.check(evidence.records(fixed), chosen, earlier)
    if result["confirmed"] and chosen["file_sha256"] != bench.digest((fixed / "best-line.json").read_bytes()):
        raise ValueError("Original confirmation geometry changed")
    entries = [(fixed, result)]
    completed,paused = campaigns()
    for name in paused:
        explore.verify_paused(MANIFEST,name.removeprefix("primary-"))
    for name in completed:
        work = explore.verify_extension(MANIFEST, name.removeprefix("primary-"))
        entries.extend((work, c) for c in ledger.check_comparisons(evidence.records(work)))
    folder, series = min((pair for pair in entries if pair[1]["confirmed"]), key=lambda pair: pair[1]["candidate_s"])
    if (primary["study"] != folder.name or primary["candidate"] != series["line"]
            or primary["series"] != series["stage"]
            or primary["geometry_sha256"] != bench.digest((folder / "best-line.json").read_bytes())
            or (series["base_s"], series["candidate_s"]) != (float(primary["base_s"]), float(primary["candidate_s"]))):
        raise ValueError("Create the confirmed result index first")
    return folder, series


def reference(selected=None):
    folder, facts = selected or winner()
    suffix = facts["stage"].removeprefix("validation-")
    page, alternative = overview.render(ROOT)
    if page.encode("utf-8") != (ROOT / "overview.html").read_bytes():
        raise ValueError("Rebuild the overview from the confirmed series")
    driving = (*DRIVING, f"sectors-{suffix}.csv", f"sectors-{suffix}.md", f"validation/{suffix}.json")
    files = {f"{folder.name}/{p}": folder / p for p in driving}
    for item in ("overview.html", "validated.csv", "primary-studies.csv", "reference-limits.csv",
                 "reference-map.html", "timing-resolution.csv", "unique-starts.csv", "excursions.csv"):
        files[item] = ROOT / item
    if alternative:
        for item in ("best-line.json", "drive.html", "tyres.csv"):
            files[f"{alternative}/{item}"] = ROOT / alternative / item
    verify_files(files)
    return files


def study_files(manifest=MANIFEST):
    """Select published project paths and recorded study files. Never crawl a game user folder."""
    cohort = bench.read(manifest)
    primary = next(row for row in cohort["samples"] if row["group"] == "primary")
    published = subprocess.check_output([
        "git", "ls-files", "-z", "--", ":(top,glob)*.py", ":(top,glob)*.lua", "dashboard", "bench", "beamng", "shared", "tracks",
        "experiments/racing_line", "experiments/tests", "experiments/__init__.py", "experiments/README.md",
        "experiments/BENCHES.md", "tests", "manager", "recorder", "installer/*.py",
        "README.md", "LAUNCH.md", "AGENTS.md", "TODO.md", primary["input"]
    ]).decode("utf-8").split("\0")
    files = {Path(p) for p in published if p}
    if any(p.suffix not in {".json", ".py", ".lua", ".md", ".html", ".js", ".css", ".cjs", ".rs"} for p in files):
        raise ValueError("Check unexpected project files before bundling")
    files.update(Path(p) for p in (primary["input"], manifest))
    files.update(GIT_FILES)
    survey = bench.read(ROOT / "board-survey" / "inputs.json")
    files.update(public_input(r) for r in survey["rows"])
    for row in cohort["samples"]:
        if row["group"] == "external" and Path(row["input"]) not in files:
            raise ValueError("Only audited public samples are supported")
    for folder, reports in INDEX.items():
        files.update(folder / name for name in reports)
    for name in ("samples-before-priority-fix.json", "goal-change.json"):
        retained = ROOT / name
        if retained.is_file():
            files.add(retained)
    with (ROOT / "unique-starts.csv").open(newline="", encoding="utf-8") as file:
        ledger_rows = list(csv.DictReader(file))
    expected = {r["id"]: r["archive_sha256"] for r in ledger_rows}
    if len(expected) != len(ledger_rows):
        raise ValueError("Duplicate start ID in the ledger")
    folders = [ROOT / study for study in (*confirmation.STUDIES, confirmation.NAME, *extensions())]
    for row in cohort["samples"]:
        if row["eligible"] and row["group"] == "external":
            folders.extend((Path(row["work"]), ROOT / "response" / row["id"]))
    seen = set()
    for folder in folders:
        reports = REPORTS.copy()
        for series in (folder / "validation").glob("*.json"):
            reports.update(f"sectors-{series.stem}.{suffix}" for suffix in ("json", "csv", "md"))
        files.update(folder / name for name in reports if (folder / name).is_file())
        files.update(folder.glob("sector-screen-[0-9][0-9][0-9].csv"))
        for part in JOURNALS:
            files.update(p for p in (folder / part).glob("*.json") if p.is_file())
        if not (folder / "protocol.json").exists():
            continue
        for row in evidence.records(folder):
            archive = folder / "evidence" / (row["id"] + ".zip")
            if expected.get(row["id"]) != bench.digest(archive.read_bytes()):
                raise ValueError(f"Unverified archive for {row['id']}")
            seen.add(row["id"])
            files.add(archive)
    if set(expected) != seen:
        raise ValueError("The journal differs from the unique-start ledger")
    indexed = {f.as_posix(): f for f in files}
    verify_files(indexed)
    return indexed


def write(target, files, intro):
    """Save exact bytes, fail on a changed existing bundle and verify every member."""
    verify_files(files)
    expected = {k: bench.digest(v.read_bytes()) for k, v in files.items()}
    text = intro.encode("utf-8")
    expected["START-HERE.txt"] = bench.digest(text)
    checks = "".join(f"{h}  {k}\n" for k, h in sorted(expected.items())).encode("utf-8")
    expected[CHECKS] = bench.digest(checks)
    target.parent.mkdir(parents=True, exist_ok=True)
    if target.exists():
        check(target, expected)
    else:
        with tempfile.TemporaryDirectory(dir=target.parent) as temp:
            draft = Path(temp) / target.name
            with zipfile.ZipFile(draft, "x") as archive:
                for name in sorted(files):
                    mode = zipfile.ZIP_STORED if name.endswith(".zip") else zipfile.ZIP_DEFLATED
                    archive.writestr(zipfile.ZipInfo(name), files[name].read_bytes(), compress_type=mode)
                archive.writestr(zipfile.ZipInfo("START-HERE.txt"), text)
                archive.writestr(zipfile.ZipInfo(CHECKS), checks)
            check(draft, expected)
            draft.rename(target)
    print(f"{target} verified {len(expected)} members, {target.stat().st_size:,} bytes")


def check(target, expected):
    with zipfile.ZipFile(target) as archive:
        if sorted(archive.namelist()) != sorted(expected):
            raise ValueError("Different bundle already exists. Choose a new output directory")
        for key, digest in expected.items():
            if bench.digest(archive.read(key)) != digest:
                raise ValueError(f"Bundle member differs for {key}. Choose a new output directory")


def bundle(output, full=False):
    audit = bench.read(ROOT / "integrity.json")
    if not audit["recomputed_from_zips"] or audit["inputs"] != ledger.verify_inputs(MANIFEST):
        raise ValueError("Run experiments.racing_line.results --confirmation --audit first")
    chosen, facts = winner()
    files = reference((chosen, facts))
    flags = study_flags()
    intro = (f"Gheo Interlagos GP | Sunburst Rally Asphalt (M)\n\n"
             f"Selected geometry   {facts['line']}\n"
             f"Seam median         {facts['base_s']:.3f} s\n"
             f"Candidate median    {facts['candidate_s']:.3f} s\n"
             f"Measured saving     {facts['base_s']-facts['candidate_s']:.3f} s ({facts['gain_pct']:.3f}%)\n"
             f"{evidence.TARGET_LABEL} cutoff          {facts['threshold_s']:.6f} s\n\n")
    write(output / "Interlagos-reference.zip", files, intro + (
        "Extract first. Open overview.html in a browser and select a turn. Play follows one\n"
        f"measured rolling lap. The {chosen.name} folder contains the selected line,\n"
        "driving map and printable braking sheet. Any alternate line has its own folder.\n"
        "The comparison uses fresh alternating starts. The geometry contains no speeds.\n"
        "The CSV paths refer to the full study workspace.\n\n"
        "With the same vehicle and assists stopped in single player, from Rubinho's root\n"
        "replace the example file path with the extracted geometry path and run\n\n"
        'python -B ai_lap.py --lap "C:/path/to/best-line.json" --aggression 0.9 --no-live\n'))
    if full:
        write(output / "Interlagos-study.zip", study_files(), intro + (
            "Local study snapshot including the primary human recording. Keep it private.\n"
            "Only sanitized numeric traces are included for the public replays.\n"
            "Extract to an unused directory. Start with experiments/overview.html,\n"
            "experiments/validated.md and experiments/racing_line/REPRODUCE.md.\n\n"
            "Offline verification from the extracted directory with Python 3.12\n\n"
            f"python -B -m experiments.racing_line.results --manifest experiments/samples.json --confirmation{flags} --audit\n"
            "python -B -m unittest discover -s tests -v\n"))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=ROOT / "exports")
    parser.add_argument("--full", action="store_true", help="also save the full audited study for local use")
    args = parser.parse_args()
    bundle(args.output, args.full)
