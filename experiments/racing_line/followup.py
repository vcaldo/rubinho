"""Repeat a frozen set of controller-response tests in an isolated journal per driver."""
import argparse
import sys
from dataclasses import asdict, dataclass
from pathlib import Path
from types import SimpleNamespace

from bench import ai as ai_lap
from tracks import interlagos as track
from . import archive, bench, campaign, control, evidence, guide, headroom, optimize, profile, refine, response

VERSION = "interlagos-response-v2"
SERIES = "response-2"
MODULES = ("followup", "refine", "response", "headroom", "power", "profile", "generate", "geometry",
           "pace", "solver", "limits", "evidence", "optimize")


@dataclass(frozen=True)
class Proposal:
    name: str
    parent: str
    preset: str
    version: str


PROPOSALS = (
    Proposal("width-seam", "seam", "refined", refine.VERSION),
    Proposal("power-coarse", "smooth-coarse", "late", refine.GEAR_VERSION),
    Proposal("exit-pace", "pace", "refined", headroom.VERSION),
)


def specification(manifest):
    """Freeze parameters and eligible parent stages before any external results are used."""
    return dict(
        version=VERSION, cohort_sha256=bench.digest(manifest.read_bytes()),
        source_inputs="Same source only, initial seam reference and first completed v1 search for the named parent",
        calibration="Eligible seam nearest initial median, tied by earliest ID. Also the fallback for a missing parent.",
        reference="Reuse each frozen set of initial reference IDs exactly once. No reference retries after v1.",
        search="One independent start per non-duplicate proposal passing the geometry checks, in listed order",
        search_starts_max=len(PROPOSALS), selection="Lowest eligible new rolling time, tied by earliest ID",
        validation="One winner, fresh alternating pairs starting with seam. Never use a v1 validation time.",
        validation_starts_max=campaign.MAX_VALIDATION, target_ratio=evidence.TARGET,
        required_per_line=evidence.MIN_RUNS,
        proposals=[dict(**asdict(p), parameters=asdict(refine.PRESETS[p.preset])) for p in PROPOSALS],
        initial_model=asdict(response.Dynamics()), conservative_model=asdict(refine.CONSERVATIVE),
        headroom=headroom.HEADROOM, residual_loss=headroom.RESIDUAL_LOSS,
        widths_m=list(refine.BUMP_WIDTHS), amplitudes_m=list(refine.BUMP_SIZES),
        spacing_m=list(refine.SPACINGS), conservative_weight=refine.ROBUST_WEIGHT,
        roughness_cost=refine.REGULARIZER, long_chord_cost=refine.SPACING_COST,
        optimizer_sha256={k: bench.digest(Path(__file__).with_name(k + ".py").read_bytes()) for k in MODULES})


def load_cohort(path):
    manifest = bench.read(path)
    samples = manifest["samples"]
    if manifest.get("schema") != campaign.SCHEMA:
        raise ValueError("Invalid sample manifest")
    if len([s for s in samples if s["group"] == "primary" and s["eligible"]]) != 1:
        raise ValueError("Exactly one primary source is required")
    root = path.parent / "response"
    entries = []
    for row in samples:
        work = root / row["id"]
        if work.parent != root or row["id"] in (".", "..") or work.resolve() == Path(row["work"]).resolve():
            raise ValueError("Follow-up folders must be separate and directly under the response directory")
        entries.append(dict(row, parent_work=row["work"], work=work.as_posix()))
    for key in ("id", "work", "parent_work", "input_sha256"):
        values = [str(e[key]).casefold() for e in entries if e["eligible"]]
        if len(set(values)) != len(values):
            raise ValueError(f"Duplicated source field {key}")
    return root, entries


def parent_for(rows, requested, calibration):
    """An exit can inform the footprint correction, but a failed start has no complete lap."""
    return next((r for r in rows if r["stage"] == "search" and r["line"] == requested
                 and r["status"] == "finished"), calibration)


def inherit_file(old, new):
    # Keep bytes unchanged so even the protocol and ZIP hashes can be rechecked.
    data = old.read_bytes()
    if new.exists():
        if new.read_bytes() != data:
            raise ValueError(f"Journal conflict at {new}")
    else:
        new.parent.mkdir(exist_ok=True, parents=True)
        with new.open("xb") as file:
            file.write(data)
    return bench.digest(data)


def initial_evidence(entry, common):
    old, work = Path(entry["parent_work"]), Path(entry["work"])
    source = Path(entry["input"])
    if bench.digest(source.read_bytes()) != entry["input_sha256"]:
        raise ValueError("Source differs from the frozen cohort")
    if not (old / "reference.json").exists():
        raise ValueError("No frozen seam reference in the initial campaign")
    if campaign.fixed_protocol(bench.read(old / "protocol.json")) != common:
        raise ValueError("The initial reference used different conditions")
    # Keep later comparisons out of the parent pool, even when resuming.
    rows = [r for r in evidence.records(old) if r["stage"] in ("reference", "search")]
    control.verify(old, source, rows)
    frozen = evidence.reference(rows)
    if frozen["line"] != "seam" or frozen != bench.read(old / "reference.json"):
        raise ValueError("Frozen screening reference changed")
    hashes = {}
    files = ["protocol.json", "reference.json"]
    for ident in frozen["ids"]:
        files.extend((f"runs/{ident}.json", f"evidence/{ident}.zip"))
    for name in files:
        hashes[name] = inherit_file(old / name, work / name)
    campaign.freeze(work / "inherited.json", dict(
        source=entry["id"], work=entry["parent_work"], reference_ids=frozen["ids"],
        note="Same screening attempts as v1. Count these IDs once across the two studies.", sha256=hashes))
    return rows


def prepare_inherited(ctx, entry, root):
    prior = bench.read(Path(entry["parent_work"]) / "protocol.json")
    setup = prior.get("vehicle_setup")
    if setup is None:
        raise ValueError("Use the original collector for historical evidence without a verified vehicle setup")
    ctx.historical_fixed_vehicle = setup["selection"] == "historical_fixed"
    ctx.use_current_vehicle = setup["selection"] == "explicit_current"
    if setup["selection"] == "explicit_config":
        ctx.legacy_vehicle_config = setup["path"]
    ctx.short_start = prior["settings"].get("short_start_m")
    ctx.expected_protocol = campaign.fixed_protocol(campaign.preflight(ctx, ctx.lap, root))
    return initial_evidence(entry, ctx.expected_protocol)


def proposal_data(ctx, course, old, parents, proposal):
    refs = [r for r in parents if r["stage"] == "reference"]
    calibration = profile.representative(refs, "seam")
    parent = parent_for(parents, proposal.parent, calibration)
    engine = None if proposal.version == refine.VERSION else calibration
    line, log = refine.build(old, ctx.lap, course, parent, refine.PRESETS[proposal.preset], engine,
                             proposal.version == headroom.VERSION)
    log.update(preset=proposal.preset, name=proposal.name, source_sha256=bench.digest(ctx.lap.read_bytes()))
    campaign.freeze(ctx.work / "response" / (proposal.name + ".json"), log)
    if line is None:
        raise ValueError("No spacing met geometry checks")
    signature = bench.digest(ai_lap.lua_points(line["path"]).encode())
    if any(r["script_sha256"] == signature for r in parents):
        raise ValueError("Geometry already submitted in v1")
    return line


def verify_stages(rows):
    names = [p.name for p in PROPOSALS]
    search = [r["line"] for r in rows if r["stage"] == "search"]
    if search != [name for name in names if name in search]:
        raise ValueError("Unexpected follow-up screen order or repetition")
    allowed = ("reference", "search", "validation-" + SERIES)
    stages = [allowed.index(r["stage"]) for r in rows]
    if stages != sorted(stages):
        raise ValueError("A follow-up cannot return to search after validation starts")


def run_source(entry, course, port, conditions_root):
    old, work = Path(entry["parent_work"]), Path(entry["work"])
    ctx = SimpleNamespace(work=work, lap=Path(entry["input"]), port=port)
    parents = prepare_inherited(ctx, entry, conditions_root)
    rows = evidence.index(work, course)
    verify_stages(rows)
    control.verify(work, ctx.lap, rows)
    if evidence.reference(rows) != bench.read(work / "reference.json"):
        raise ValueError("Additional reference starts are outside this plan")
    campaign.persist_state(work, phase="search", reason=None)
    search = work / "search.json"
    decisions = bench.read(search) if search.exists() else {}
    for proposal in PROPOSALS:
        campaign.screen(ctx, course, rows, proposal.name,
                        lambda p=proposal: proposal_data(ctx, course, old, parents, p), decisions)
    ordered = optimize.rank(rows)
    if not ordered:
        raise ValueError("No follow-up proposal produced an eligible rolling lap")
    winner = ordered[0]["line"]
    campaign.freeze(work / "finalists.json", [winner])
    campaign.persist_state(work, phase="validation")
    result = campaign.validate(ctx, course, rows, winner, SERIES)
    if not result["confirmed"]:
        raise ValueError("Not enough eligible alternating laps within the follow-up budget")
    verify_stages(rows)
    control.verify(work, ctx.lap, rows)
    campaign.pack_and_export(work, rows)
    geometry = bench.read(work / "lines" / (winner + ".json"))
    campaign.freeze(work / "best-line.json", geometry)
    if entry["group"] == "primary":
        guide.build(work, ctx.lap, archive.calibration(work), winner, result["stage"])
    campaign.persist_state(work, phase="complete", best=result, geometry="best-line.json")
    print(f"{entry['id']} {winner} {result['base_s']:.3f} -> {result['candidate_s']:.3f} s, "
          f"{result['gain_pct']:.3f}%", flush=True)


def run(args, root, entries):
    course = track.load_track()
    if not course.sections:
        raise ValueError("Install the matching Gheo Interlagos track")
    for entry in entries:
        if not entry["eligible"] or args.only not in ("all", entry["group"], entry["id"]):
            continue
        old, work = Path(entry["parent_work"]), Path(entry["work"])
        state = work / "campaign-state.json"
        if state.exists() and bench.read(state)["phase"] == "complete":
            continue
        prior = old / "campaign-state.json"
        if not prior.exists() or bench.read(prior)["phase"] not in ("complete", "blocked"):
            print(f"{entry['id']} is still active in v1", flush=True)
            continue
        try:
            run_source(entry, course, args.port, args.manifest.parent)
        except (ValueError, ai_lap.McpError, OSError) as exc:
            campaign.persist_state(work, phase="blocked", reason=str(exc))
            print(f"{entry['id']} blocked: {exc}", flush=True)
            if (work / "protocol.json").exists():
                campaign.pack_and_export(work, evidence.records(work))
            ai_lap.connect(args.port)
        finally:
            campaign.report(entries, root)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", type=Path, default=Path("experiments/samples.json"))
    parser.add_argument("--only", default="all")
    parser.add_argument("--port", type=int, default=ai_lap.DEFAULT_PORT)
    parser.add_argument("action", choices=("plan", "run", "report"))
    args = parser.parse_args()
    root, entries = load_cohort(args.manifest)
    if args.only not in ("all", "primary", "external", *(e["id"] for e in entries)):
        raise ValueError(f"Unknown sample {args.only}")
    if args.action == "report":
        root.mkdir(exist_ok=True)
        campaign.report(entries, root)
        return
    plan = root / "plan.json"
    if args.action == "run" and not plan.exists():
        raise ValueError("Freeze the plan first")
    created = bench.read(plan)["created_utc"] if plan.exists() else bench.timestamp()
    campaign.freeze(plan, dict(created_utc=created, **specification(args.manifest)))
    if args.action == "plan":
        print(f"Frozen {VERSION} at {plan}")
    else:
        run(args, root, entries)


if __name__ == "__main__":
    try:
        main()
    except (ValueError, OSError, ai_lap.McpError) as error:
        sys.exit(f"error: {error}")
    except KeyboardInterrupt:
        sys.exit("stopped")
