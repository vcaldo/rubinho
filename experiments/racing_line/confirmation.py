"""Confirm the fixed primary winner with fresh alternating starts after all selection."""
import argparse
from pathlib import Path
from types import SimpleNamespace

from bench import ai as ai_lap
from . import archive, bench, campaign, control, evidence, followup, generate, guide, ledger

STUDIES = ("interlagos", "response/primary", "primary-dev", "primary-preview", "primary-blend",
           "primary-polish")  # completed selection studies in tie-breaking order
NAME = "primary-confirm"
SERIES = "confirm-1"
STAGE = "validation-" + SERIES
VERSION = "interlagos-primary-confirmation-1"


def rules(manifest):
    return dict(version=VERSION, manifest_sha256=bench.digest(manifest.read_bytes()), studies=list(STUDIES),
                rank="Lowest confirmed candidate median. Ties follow study order, then series name.",
                procedure="Freeze the winner. Compare it with seam in new alternating pairs, seam first. "
                          "Keep this result regardless of its direction. No reselection or pooling.",
                minimum_per_line=evidence.MIN_RUNS, max_starts=campaign.MAX_VALIDATION,
                target_ratio=evidence.TARGET, stage=STAGE)


def rank(comparisons):
    """Consider only qualifying series. Earlier studies win exact ties."""
    candidates = [r for r in comparisons if r.get("confirmed")]
    if not candidates:
        raise ValueError("No complete validation available for confirmation")
    return min(candidates, key=lambda r: (r["candidate_s"], STUDIES.index(r["work"]), r["stage"]))


def primary(manifest):
    row = next(e for e in bench.read(manifest)["samples"] if e["group"] == "primary")
    source = Path(row["input"])
    if (not row["eligible"] or bench.digest(source.read_bytes()) != row["input_sha256"]
            or Path(row["work"]).resolve() != (manifest.parent / STUDIES[0]).resolve()):
        raise ValueError("Check the fixed primary recording and initial work directory")
    return dict(row, parent_work=row["work"], work=(manifest.parent / NAME).as_posix())


def selection(manifest):
    entry = primary(manifest)
    source = Path(entry["input"])
    root = manifest.parent
    common = bench.read(root / "game-conditions.json")
    initial = bench.read(Path(entry["parent_work"]) / "protocol.json")
    if not campaign.matches_conditions(initial, common):
        raise ValueError("Check the initial primary game conditions")
    reference = bench.read(Path(entry["parent_work"]) / "reference.json")
    comparisons = []
    observed = set()
    for study in STUDIES:
        work = root / study
        state = work / "campaign-state.json"
        if not state.exists() or bench.read(state)["phase"] not in ("complete", "blocked"):
            raise ValueError(f"Finish {study} before choosing a line")
        rows = evidence.records(work)
        control.verify(work, source, rows)
        if (campaign.fixed_protocol(bench.read(work / "protocol.json")) != campaign.fixed_protocol(initial)
                or evidence.reference(rows) != reference or reference["line"] != "seam"):
            raise ValueError(f"Check initial primary reference and protocol in {study}")
        for row in rows:
            if row["stage"] == "reference":
                continue
            if row["id"] in observed:
                raise ValueError("Search and validation IDs must be unique")
            observed.add(row["id"])
        for series in ledger.check_comparisons(rows):
            comparisons.append(dict(work=study, **series))
    winner = rank(comparisons)
    line = winner["line"]
    path = root / winner["work"] / "lines" / (line + ".json")
    data = bench.read(path)
    generate.geometry_check(data, ai_lap.load_lap(source)[1], archive.calibration(path.parent.parent))
    return dict(version=VERSION, input_sha256=entry["input_sha256"], comparisons=comparisons,
                reference_ids=reference["ids"], selected_work=winner["work"], selected_stage=winner["stage"],
                line=line, file=path.as_posix(), file_sha256=bench.digest(path.read_bytes()),
                script_sha256=bench.digest(ai_lap.lua_points(data["path"]).encode())), observed


def prepare(manifest, write=False):
    work = manifest.parent / NAME
    if bench.read(work / "rules.json") != rules(manifest):
        raise ValueError("The fixed selection rule differs from this campaign")
    chosen, prior_ids = selection(manifest)
    record = work / "choice.json"
    target = work / "lines" / (chosen["line"] + ".json")
    if write:
        if not record.exists() and (work / "protocol.json").exists():
            raise ValueError("An existing confirmation needs its original selection")
        campaign.freeze(record, chosen)
        followup.inherit_file(Path(chosen["file"]), target)
    if bench.read(record) != chosen or bench.digest(target.read_bytes()) != chosen["file_sha256"]:
        raise ValueError("The selection or confirmation geometry changed")
    return chosen, prior_ids


def check(rows, choice, prior_ids):
    if evidence.reference(rows)["ids"] != choice["reference_ids"]:
        raise ValueError("Confirmation needs the original three reference starts")
    after = [r for r in rows if r["stage"] != "reference"]
    if (len(after) > campaign.MAX_VALIDATION or
            any(r["stage"] != STAGE or r["id"] in prior_ids for r in after)):
        raise ValueError("Confirmation accepts fresh alternating starts only")
    for row in after:
        if row["line"] == choice["line"] and row["script_sha256"] != choice["script_sha256"]:
            raise ValueError("The frozen script differs from the submitted line")
    result = evidence.validation(rows, choice["line"], STAGE)
    refs = len(rows) - len(after)
    if any(evidence.validation(rows[:end], choice["line"], STAGE)["confirmed"]
           for end in range(refs + 2, len(rows), 2)):
        raise ValueError("Starts after the first qualifying pair")
    return result


def run(manifest, port):
    entry = primary(manifest)
    ctx = SimpleNamespace(work=Path(entry["work"]), lap=Path(entry["input"]), port=port)
    choice, prior_ids = prepare(manifest)
    line = choice["line"]
    course = archive.calibration(Path(entry["parent_work"]))
    state = ctx.work / "campaign-state.json"
    if state.exists() and bench.read(state)["phase"] in ("complete", "blocked"):
        rows = evidence.records(ctx.work)
        control.verify(ctx.work, ctx.lap, rows)
        print(check(rows, choice, prior_ids))
        return
    followup.prepare_inherited(ctx, entry, manifest.parent)
    rows = evidence.index(ctx.work, course)
    control.verify(ctx.work, ctx.lap, rows)
    check(rows, choice, prior_ids)
    campaign.persist_state(ctx.work, phase="validation")
    result = campaign.validate(ctx, course, rows, line, SERIES)
    control.verify(ctx.work, ctx.lap, rows)
    if result != check(rows, choice, prior_ids):
        raise ValueError("Confirmation has changed")
    campaign.pack_and_export(ctx.work, rows)
    if result["confirmed"]:
        followup.inherit_file(Path(choice["file"]), ctx.work / "best-line.json")
        guide.build(ctx.work, ctx.lap, course, line, STAGE)
        campaign.persist_state(ctx.work, phase="complete", best=result, geometry="best-line.json")
    else:
        campaign.persist_state(ctx.work, phase="blocked", reason="Insufficient eligible confirmation laps")
    print(result)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", type=Path, default=Path("experiments/samples.json"))
    parser.add_argument("--port", type=int, default=ai_lap.DEFAULT_PORT)
    parser.add_argument("action", choices=("rules", "pick", "run"))
    args = parser.parse_args()
    if args.action == "rules":
        campaign.freeze(args.manifest.parent / NAME / "rules.json", rules(args.manifest))
    elif args.action == "pick":
        choice, _ = prepare(args.manifest, write=True)
        print("Fixed geometry", choice["file"], choice["script_sha256"])
    else:
        run(args.manifest, args.port)
