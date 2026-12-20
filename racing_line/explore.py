"""Resume adaptive, primary-only geometry screens and seal the list before validation."""
import argparse
import re
from pathlib import Path
from types import SimpleNamespace

import ai_lap
from . import archive, bench, campaign, confirmation, control, evidence, followup, generate, kerb, optimize, study

NAME = "primary-explore"
SERIES = "explore"
VERSION = "interlagos-primary-adaptive-1"
DEFAULT = Path("experiments/samples.json")


def setup(manifest, tag=SERIES):
    if not re.fullmatch(r"[a-z][a-z0-9-]*", tag) or tag in ("confirm", "preview", "dev", "polish", "blend"):
        raise ValueError("Use a new primary study name")
    entry = confirmation.primary(manifest)
    work = manifest.parent / ("primary-" + tag)
    entry["work"] = work.as_posix()
    return entry, work


def policy(manifest):
    return dict(version=VERSION, manifest_sha256=bench.digest(manifest.read_bytes()),
                primary_sha256=confirmation.primary(manifest)["input_sha256"],
                target_ratio=evidence.TARGET, reference="Original three initial seam starts, counted once",
                search="Adaptive primary work only. Freeze ordered waves before driving. One start per new script.",
                validation="Close search before validation. Fastest eligible screen, earliest ID breaks ties. "
                "Alternate seam first. Finish at pair boundary after three eligible rolling starts per line. "
                "Only advance to the next eligible screen if the previous comparison is inconclusive.",
                minimum_per_line=evidence.MIN_RUNS, max_validation_per_line=campaign.MAX_VALIDATION)


def fingerprint(work, key, source, course):
    if not re.fullmatch(r"[a-z][a-z0-9-]*", key) or key in ("base", "seam"):
        raise ValueError("Use a unique candidate name")
    file = work / "lines" / (key + ".json")
    line = bench.read(file)
    if line["schema"] != generate.SCHEMA or line["source_sha256"] != bench.digest(source.read_bytes()):
        raise ValueError("Line source or schema changed")
    paint = kerb.check(line, ai_lap.load_lap(source)[1], course)
    if paint != line["minimum_stripe_m"]:
        raise ValueError("Line clearance changed")
    script = ai_lap.lua_points(ai_lap.script_from_lap(line))
    return dict(line=key, script_sha256=bench.digest(script.encode()),
                file_sha256=bench.digest(file.read_bytes()), paint_m=paint)


def waves(manifest, tag=SERIES, names=()):
    entry, work = setup(manifest, tag)
    source = Path(entry["input"])
    course = archive.calibration(Path(entry["parent_work"]))
    directory = work / "waves"
    frozen = work / "policy.json"
    if names:
        if (work / "finalists.json").exists() or (work / "sealed.json").exists():
            raise ValueError("Search is closed")
        campaign.freeze(frozen, policy(manifest))
    if bench.read(frozen) != policy(manifest):
        raise ValueError("Adaptive policy changed")
    visited = set()
    fingerprint_by_key = {}
    order = []
    digests = []
    records = evidence.records(work) if (work / "protocol.json").exists() else []
    searches = [r for r in records if r["stage"] == "search"]
    for number, p in enumerate(sorted(directory.glob("*.json")), 1):
        wave = bench.read(p)
        if p.name != f"{number:03d}.json" or wave["previous"] != digests:
            raise ValueError("Out-of-order adaptive wave")
        if wave["prior"] != [r["id"] for r in searches[:len(order)]]:
            raise ValueError("Wrong set of earlier measured starts")
        for item in wave["scripts"]:
            key = item["line"]
            if key in order or item["script_sha256"] in visited:
                raise ValueError("Duplicate adaptive entry")
            if fingerprint(work, key, source, course) != item:
                raise ValueError(f"Geometry changed for {key}")
            visited.add(item["script_sha256"])
            fingerprint_by_key[key] = item["script_sha256"]
            order.append(key)
        digests.append(bench.digest(p.read_bytes()))
    if names:
        if any(r["stage"] not in ("search", "reference") for r in records):
            raise ValueError("Cannot amend a validation")
        if [r["line"] for r in searches] != order:
            raise ValueError("Complete earlier waves before adding more")
        entries = []
        for key in names:
            item = fingerprint(work, key, source, course)
            if key in order or item["script_sha256"] in visited:
                raise ValueError("Duplicate proposal")
            visited.add(item["script_sha256"])
            order.append(key)
            entries.append(item)
        campaign.freeze(directory / f"{len(digests)+1:03d}.json",
                        dict(previous=digests, prior=[r["id"] for r in searches], scripts=entries))
    if not order:
        raise ValueError("First prepare and freeze at least one candidate")
    for row in searches:
        if row["script_sha256"] != fingerprint_by_key.get(row["line"]):
            raise ValueError("Measured script differs from plan")
    return entry, course, order


def seal_for(work, order):
    return dict(order=order, waves=[bench.digest(p.read_bytes()) for p in sorted((work / "waves").glob("*.json"))])


def verify_extension(manifest, tag):
    """Audit the immutable waves, seal and first complete comparison without contacting the game."""
    entry, _, order = waves(manifest, tag)
    work = Path(entry["work"])
    if bench.read(work / "sealed.json") != seal_for(work, order):
        raise ValueError("Adaptive search seal does not match the ordered waves")
    rows = evidence.records(work)
    control.verify(work, Path(entry["input"]), rows)
    if evidence.reference(rows) != bench.read(Path(entry["parent_work"]) / "reference.json"):
        raise ValueError("Primary screening reference changed")
    study.check_order(rows, order, tag)
    ranked = [r["line"] for r in optimize.rank(rows)]
    if bench.read(work / "finalists.json") != ranked or [r["line"] for r in rows if r["stage"]=="search"] != order:
        raise ValueError("Inconsistent adaptive screen history or ranking")
    state = bench.read(work / "campaign-state.json")
    for i, line in enumerate(ranked, 1):
        stage = f"validation-{tag}-{i}"
        result = evidence.validation(rows, line, stage)
        if result["confirmed"]:
            if (state["phase"] != "complete" or state["best"] != result
                    or bench.read(work / "best-line.json") != bench.read(work / "lines" / (line+".json"))):
                raise ValueError("Selected script or alternating clocks changed")
            return work
        if sum(r["stage"] == stage for r in rows) != campaign.MAX_VALIDATION:
            raise ValueError("Finish the primary extension before including it")
    if state["phase"] != "blocked":
        raise ValueError("Incomplete adaptive study")
    return work


def verify_paused(manifest, tag):
    """Include a stopped search in the attempt ledger without selecting a validation result."""
    entry, _, order = waves(manifest, tag)
    work = Path(entry["work"])
    if any((work/file).exists() for file in ("sealed.json","finalists.json","best-line.json")):
        raise ValueError("A paused search must precede validation")
    rows = evidence.records(work)
    if bench.read(work/"campaign-state.json")["phase"]!="search" or any(
            r["stage"] not in ("reference","search") for r in rows):
        raise ValueError("Expected an open search at a start boundary")
    control.verify(work,Path(entry["input"]),rows)
    if evidence.reference(rows)!=bench.read(Path(entry["parent_work"])/"reference.json"):
        raise ValueError("Changed initial reference")
    study.check_order(rows,order,tag)
    screens = [r for r in rows if r["stage"]=="search"]
    if not screens:
        raise ValueError("No measured screening starts")
    original_ids = {d.name for d in (work/"raw").iterdir() if d.is_dir()} if (work/"raw").exists() else set()
    if original_ids-{r["id"] for r in rows}:
        raise ValueError("Recover the interrupted attempt before reporting the search")
    decisions = bench.read(work/"search.json")
    for r in screens:
        decision = decisions[r["line"]]
        line = work/"lines"/(r["line"]+".json")
        if (decision["status"]!="ready" or decision["script_sha256"]!=r["script_sha256"]
                or decision["file_sha256"]!=bench.digest(line.read_bytes())):
            raise ValueError("Paused decision and measured line differ")
    return work


def allowed_folder(root, folder):
    """Check CSV paths before opening measured reports or adding them to a bundle."""
    name = folder.as_posix()
    if name in (*confirmation.STUDIES, confirmation.NAME):
        return True
    return (re.fullmatch(r"primary-[a-z][a-z0-9-]*", name) is not None
            and (root / name / "sealed.json").is_file() and (root / name / "policy.json").is_file())


def run(manifest, port, tag=SERIES, finish=False):
    entry, course, order = waves(manifest, tag)
    work = Path(entry["work"])
    ctx = SimpleNamespace(work=work, lap=Path(entry["input"]), port=port)
    seal = work / "sealed.json"
    if finish or seal.exists():
        campaign.freeze(seal, seal_for(work, order))
        return study.drive(entry, course, port, manifest, order, tag)
    ctx.expected_protocol = campaign.fixed_protocol(campaign.preflight(ctx, ctx.lap, manifest.parent))
    followup.initial_evidence(entry, ctx.expected_protocol)
    rows = evidence.index(work, course)
    control.verify(work, ctx.lap, rows)
    decisions = bench.read(work / "search.json") if (work / "search.json").exists() else {}
    study.check_order(rows, order, tag)
    if any(r["stage"] not in ("reference", "search") for r in rows):
        raise ValueError("Cannot reopen a validation")
    campaign.persist_state(work, phase="search")
    for key in order:
        if (not any(r["line"] == key for r in rows)
                or not (work / "diagnostics" / (key + ".json")).exists()):
            campaign.screen(ctx, course, rows, key,
                            lambda k=key: bench.read(work / "lines" / (k + ".json")), decisions)
    study.check_order(rows, order, tag)
    control.verify(work, ctx.lap, rows)
    campaign.pack_and_export(work, rows)
    print(f"Finished {len(order)} scheduled screens. Search remains open.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", type=Path, default=DEFAULT)
    parser.add_argument("--tag", default=SERIES)
    parser.add_argument("--port", type=int, default=ai_lap.DEFAULT_PORT)
    parser.add_argument("action", choices=("plan", "check", "run"))
    parser.add_argument("--finish", action="store_true", help="Seal the search and start or resume fresh validation")
    parser.add_argument("names", nargs="*")
    args = parser.parse_args()
    if args.action == "run":
        if args.names:
            parser.error("Plan names first")
        run(args.manifest, args.port, args.tag, args.finish)
    else:
        if bool(args.names) != (args.action == "plan") or args.finish:
            parser.error("Specify new names only for plan. Use --finish only with run.")
        print(waves(args.manifest, args.tag, args.names)[2])
