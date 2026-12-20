"""Index the fastest validated geometry for each driver without pooling study outcomes."""
import argparse
import csv
import os
from collections import defaultdict
from pathlib import Path

import ai_lap
from . import archive, bench, campaign, control, evidence, followup, generate, ledger, profile

FIELDS = (
    "id", "group", "driver", "vehicle", "configuration", "outcome", "study", "series", "candidate", "base_s",
    "candidate_s", "seconds_saved", "gain_pct", "target_met", "base_eligible", "candidate_eligible",
    "validation_exits", "validation_uncertain", "validation_failures", "starts", "all_exits", "all_failures",
    "uncertain_rolling", "geometry", "geometry_sha256", "guide", "braking_sheet", "reason",
)


def best(rows):
    """Absolute candidate median determines reuse. Compare gains only within one study."""
    confirmed = [r for r in rows if r.get("candidate_s") is not None]
    if confirmed:
        return min(confirmed, key=lambda x: x["candidate_s"])
    blocked = [r for r in rows if r["outcome"] == "inconclusive"]
    return blocked[0] if blocked else rows[0]


def report_unavailable(manifest):
    """Resolve repeats that cannot inherit a reference, without opening a game connection."""
    root, entries = followup.load_cohort(manifest)
    spec = bench.read(root / "plan.json")
    if spec != dict(created_utc=spec["created_utc"], **followup.specification(manifest)):
        raise ValueError("The frozen repeat plan has changed")
    for entry in entries:
        if not entry["eligible"] or entry["group"] != "external":
            continue
        old, work = Path(entry["parent_work"]), Path(entry["work"])
        if (work / "campaign-state.json").exists() or (work / "protocol.json").exists():
            continue
        original = old / "campaign-state.json"
        if (not original.exists() or bench.read(original)["phase"] != "blocked"
                or (old / "reference.json").exists()):
            continue
        source = Path(entry["input"])
        starts = evidence.records(old)
        if (bench.digest(source.read_bytes()) != entry["input_sha256"] or len(starts) != campaign.MAX_REFERENCE
                or any(r["stage"] != "reference" or r["line"] != "seam" for r in starts)):
            raise ValueError(f"Check the original reference budget and source for {entry['id']}")
        control.verify(old, source, starts)
        passed = len(evidence.times(starts, "seam"))
        if passed >= evidence.MIN_RUNS:
            raise ValueError("An eligible reference must be frozen before reporting the repeat")
        campaign.persist_state(work, phase="blocked", reason=(
            f"No initial seam reference. {passed} of {len(starts)} original rolling attempts eligible. "
            "The repeat permits no new reference attempts."), parent_ids=[r["id"] for r in starts])
    campaign.report(entries, root)


def totals(folder):
    result = defaultdict(lambda: dict(starts=0, all_exits=0, all_failures=0, uncertain_rolling=0))
    with (folder / "unique-starts.csv").open(newline="", encoding="utf-8") as file:
        for record in csv.DictReader(file):
            fields = result[record["sample"]]
            fields["starts"] += 1
            fields["all_exits"] += sum(int(record[k]) for k in ("standing_exits", "rolling_exits", "partial_exits"))
            fields["all_failures"] += record["status"] != "finished"
            fields["uncertain_rolling"] += record["rolling_uncertain"] == "True"
    return result


def selection(entry, alternatives, counts):
    rows = []
    for study, folder in alternatives:
        item = campaign.report_row(dict(entry, work=folder.as_posix()))
        rows.append(dict(item, study=study, folder=folder))
    selected = best(rows)
    result = {k: selected[k] for k in FIELDS if k in selected}
    if not entry["eligible"]:
        result.pop("study", None)
        return result
    result.update(counts)
    if "candidate_s" not in selected:
        result.pop("study", None)
        return result
    folder, source = selected["folder"], Path(entry["input"])
    attempts = evidence.records(folder)
    control.verify(folder, source, attempts)
    comparison = next(x for x in ledger.check_comparisons(attempts) if x["stage"] == result["series"])
    if not comparison["confirmed"] or comparison["candidate_s"] != result["candidate_s"]:
        raise ValueError("An index entry must have a verified comparison")
    target = folder / "lines" / (result["candidate"] + ".json")
    path = folder / "best-line.json"
    if not path.exists() or bench.read(path) != bench.read(target):
        path = target
    generate.geometry_check(bench.read(path), ai_lap.load_lap(source)[1], archive.calibration(folder))
    result.update(geometry=path.as_posix(), geometry_sha256=bench.digest(path.read_bytes()))
    guide = folder / "drive.html"
    if guide.is_file():
        html = guide.read_text(encoding="utf-8")
        if all(ident in html for ident in comparison["ids"]):
            result["guide"] = guide.as_posix()
            sheet = folder / "braking.html"
            rep = profile.representative([r for r in attempts if r["stage"] == result["series"]], result["candidate"])
            if sheet.exists() and rep["id"] in sheet.read_text(encoding="utf-8"):
                result["braking_sheet"] = sheet.as_posix()
    return result


def render(folder, rows, repeat):
    links = "[First-pass comparison](comparison.md)"
    if repeat:
        links += " · [Repeat comparison](response/comparison.md)"
    text = [
        "# Gheo Interlagos · Validated lines", "", links + " · [CSV](validated.csv) · [All starts](unique-starts.csv)",
        "", "[Reference eligibility](reference-limits.md) · [Wheel positions](reference-map.html)",
        "",
        "This index answers which measured geometry to drive. It chooses the lowest eligible candidate "
        "median for each source and keeps the baseline from the same alternating series. Selection across "
        "studies can favor a lucky measurement. Use the individual study comparisons above to judge transfer.",
        "",
        "All medians are simulation seconds. Counts show eligible baseline and candidate laps in that series. "
        "Exits and failed starts cover the full source history, counting each shared reference once.",
        "",
        "| Source | Original car | Study | B | C | Saved | Gain | Eligible B/C | Exits | Failures | Outcome | 35% | Geometry |",
        "| --- | --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | --- | --- | --- |",
    ]

    def link(label, path):
        return f"[{label}]({Path(os.path.relpath(path, folder)).as_posix()})"

    for r in rows:
        vehicle = " ".join(filter(None, (r.get("vehicle"), r.get("configuration"))))
        cells = [r["id"], vehicle, r.get("study", "—")]
        cells += [f"{r[k]:.3f}" if k in r else "—" for k in ("base_s", "candidate_s", "seconds_saved")]
        cells += [f"{r['gain_pct']:.3f}%" if "gain_pct" in r else "—",
                  f"{r['base_eligible']}/{r['candidate_eligible']}" if "base_eligible" in r else "—",
                  str(r.get("all_exits", "—")), str(r.get("all_failures", "—")), r["outcome"],
                  ("Yes" if r["target_met"] else "No") if "target_met" in r else "—",
                  link(r["candidate"], r["geometry"]) if "geometry" in r else "—"]
        text.append("| " + " | ".join(x.replace("|", r"\|") for x in cells) + " |")
    for r in rows:
        if r.get("guide"):
            reference = link("Open the measured driving guide", r["guide"])
            if r.get("braking_sheet"):
                reference += " · " + link("Printable braking points", r["braking_sheet"])
            text += ["", reference]
        if r.get("reason"):
            text += ["", f"**{r['id']}**. {r['reason']}"]
    return "\n".join(text) + "\n"


def index(manifest, extra, audit=False):
    folder = manifest.parent
    ledger.report(manifest, audit, extra)
    counts = totals(folder)
    entries = bench.read(manifest)["samples"]
    repeat = (folder / "response" / "comparison.json").exists()
    second = {r["id"]: Path(r["work"]) for r in followup.load_cohort(manifest)[1]} if repeat else {}
    output = []
    for entry in entries:
        choices = [("v1", Path(entry["work"]))]
        if repeat:
            choices.append(("v2", second[entry["id"]]))
        if entry["group"] == "primary":
            choices.extend((work.name, work) for work in extra)
        output.append(selection(entry, choices, counts[entry["id"]]))
    with (folder / "validated.csv").open("w", newline="", encoding="utf-8") as file:
        writer = csv.DictWriter(file, FIELDS, lineterminator="\n")
        writer.writeheader()
        writer.writerows(output)
    (folder / "validated.md").write_text(render(folder, output, repeat), encoding="utf-8", newline="\n")
    return output


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", type=Path, default=Path("experiments/samples.json"))
    parser.add_argument("--extra-primary", action="append", type=Path, default=[])
    parser.add_argument("--audit", action="store_true", help="recompute all indexed starts from packed evidence")
    parser.add_argument("--report-unavailable", action="store_true",
                        help="report blocked repeats when the original reference budget is exhausted")
    opts = parser.parse_args()
    if opts.report_unavailable:
        report_unavailable(opts.manifest)
    for qualified in index(opts.manifest, opts.extra_primary, opts.audit):
        print(f"{qualified['id']} {qualified['outcome']} {qualified.get('geometry', '')}")
