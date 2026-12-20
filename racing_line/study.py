"""Resume a preselected primary-only set of lines with the existing campaign protocol."""
from pathlib import Path
from types import SimpleNamespace

from . import archive, bench, campaign, control, evidence, followup, guide, optimize


def check_order(rows, keys, series, rejected=()):
    """Validate all earlier starts before spending another turn on a resumed study."""
    stages = ("reference", "search")
    screens = [r["line"] for r in rows if r["stage"] == "search"]
    available = [k for k in keys if k not in rejected]
    if set(rejected) - set(keys) or screens != available[:len(screens)]:
        raise ValueError("Unexpected search order or repeated screen")
    validation = [r for r in rows if r["stage"] not in stages]
    order = [r["stage"] for r in rows if r["stage"] in stages]
    if order != sorted(order) or rows[len(order):] != validation:
        raise ValueError("Unexpected transition between stages")
    if not validation:
        return
    if screens != available:
        raise ValueError("A validation started before all planned screens were accounted for")
    ranked = [r["line"] for r in optimize.rank(rows)]
    planned = [f"validation-{series}-{i + 1}" for i in range(len(ranked))]
    used = list(dict.fromkeys(r["stage"] for r in validation))
    if used != planned[:len(used)] or any(s not in planned for s in used):
        raise ValueError("Unexpected validation series")
    groups = []
    for number, name in enumerate(used):
        attempts = [r for r in validation if r["stage"] == name]
        groups += attempts
        result = evidence.validation(rows, ranked[number], name)
        if len(attempts) > campaign.MAX_VALIDATION:
            raise ValueError("Exceeded the validation budget")
        if number + 1 < len(used) and (len(attempts) != campaign.MAX_VALIDATION or result["confirmed"]):
            raise ValueError("Premature change of finalist")
    if validation != groups:
        raise ValueError("Interleaved validation series")


def drive(entry, course, port, manifest, keys, series):
    """Inherit only the initial screening reference, then drive each new geometry once."""
    initial = Path(entry["parent_work"])
    ctx = SimpleNamespace(work=Path(entry["work"]), lap=Path(entry["input"]), port=port)
    if entry["group"] != "primary" or initial.resolve() == ctx.work.resolve():
        raise ValueError("Use an independent primary study folder")
    if bench.read(initial / "campaign-state.json")["phase"] != "complete":
        raise ValueError("Complete the primary v1 comparison first")
    if not keys or len(set(keys)) != len(keys) or set(keys) & {"seam", "base"}:
        raise ValueError("Supply distinct candidate names")
    state = ctx.work / "campaign-state.json"
    search = ctx.work / "search.json"
    decisions = bench.read(search) if search.exists() else {}
    rejected = [k for k, v in decisions.items() if v["status"] == "rejected"]
    if state.exists() and bench.read(state)["phase"] == "complete":
        rows = evidence.records(ctx.work)
        control.verify(ctx.work, ctx.lap, rows)
        check_order(rows, keys, series, rejected)
        print("Primary comparison already complete")
        return
    ctx.expected_protocol = campaign.fixed_protocol(campaign.preflight(ctx, ctx.lap, manifest.parent))
    followup.initial_evidence(entry, ctx.expected_protocol)
    rows = evidence.index(ctx.work, course)
    control.verify(ctx.work, ctx.lap, rows)
    check_order(rows, keys, series, rejected)
    if not any(r["stage"].startswith("validation-") for r in rows):
        campaign.persist_state(ctx.work, phase="search")
    for key in keys:
        campaign.screen(ctx, course, rows, key,
                        lambda k=key: bench.read(ctx.work / "lines" / (k + ".json")), decisions)
    rejected = [k for k, v in decisions.items() if v["status"] == "rejected"]
    ranked = [r["line"] for r in optimize.rank(rows)]
    campaign.freeze(ctx.work / "finalists.json", ranked)
    campaign.persist_state(ctx.work, phase="validation")
    for number, name in enumerate(ranked, 1):
        result = campaign.validate(ctx, course, rows, name, f"{series}-{number}")
        if not result["confirmed"]:
            continue
        check_order(rows, keys, series, rejected)
        control.verify(ctx.work, ctx.lap, rows)
        campaign.pack_and_export(ctx.work, rows)
        campaign.freeze(ctx.work / "best-line.json", bench.read(ctx.work / "lines" / (name + ".json")))
        guide.build(ctx.work, ctx.lap, course, name, result["stage"])
        campaign.persist_state(ctx.work, phase="complete", best=result, geometry="best-line.json")
        print(result)
        return
    campaign.pack_and_export(ctx.work, rows)
    campaign.persist_state(ctx.work, phase="blocked", reason="No eligible development comparison")
