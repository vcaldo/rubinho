"""Index the fastest validated geometry for each driver without pooling study outcomes."""
import argparse
import csv
import os
import statistics
from collections import defaultdict
from pathlib import Path

from bench import ai as ai_lap
from . import archive, bench, campaign, confirmation, control, evidence, explore, followup, kerb, ledger, profile

FIELDS = (
    "id", "group", "driver", "vehicle", "configuration", "outcome", "study", "series", "candidate", "base_s",
    "candidate_s", "seconds_saved", "gain_pct", "target_met", "base_eligible", "candidate_eligible",
    "validation_exits", "validation_uncertain", "validation_failures", "starts", "all_exits", "all_failures",
    "eligible_rolling", "rolling_laps_with_exits", "uncertain_rolling", "reference_attempts",
    "reference_eligible", "reference_median_s", "best_exit_s", "best_exit_gain_pct", "best_exit_stage",
    "screening_threshold_s", "geometry", "geometry_sha256", "guide", "braking_sheet", "reason",
)
STUDY_FIELDS = ("study", "stage", "line", "confirmed", "attempts", "base_eligible", "candidate_eligible",
                "base_s", "candidate_s", "seconds_saved", "gain_pct", "threshold_s", "met", "base_clean_s",
                "candidate_clean_s", "ids", "attempts_csv")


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
    result = defaultdict(lambda: dict(starts=0, all_exits=0, all_failures=0, uncertain_rolling=0,
                                      eligible_rolling=0, rolling_laps_with_exits=0))
    with (folder / "unique-starts.csv").open(newline="", encoding="utf-8") as file:
        for record in csv.DictReader(file):
            fields = result[record["sample"]]
            fields["starts"] += 1
            fields["all_exits"] += sum(int(record[k]) for k in ("standing_exits", "rolling_exits", "partial_exits"))
            fields["rolling_laps_with_exits"] += int(record["rolling_exits"]) > 0
            fields["eligible_rolling"] += record["eligible"] == "True"
            fields["all_failures"] += record["status"] != "finished"
            fields["uncertain_rolling"] += record["rolling_uncertain"] == "True"
    return result


def after_confirmation(rows):
    """Keep the original holdout separate from later, independently validated searches."""
    fixed = [i for i, row in enumerate(rows) if row["study"] == confirmation.NAME]
    if len(fixed) != 1:
        raise ValueError("Expected one fixed primary confirmation")
    eligible = rows[fixed[0]:]
    if any(not x["study"].startswith("primary-") for x in eligible):
        raise ValueError("Unexpected alternative after confirmation")
    return best(eligible)


def selection(entry, alternatives, counts, final=False):
    rows = []
    for study, folder in alternatives:
        item = campaign.report_row(dict(entry, work=folder.as_posix()))
        rows.append(dict(item, study=study, folder=folder))
    if final:
        if entry["group"] != "primary":
            raise ValueError("The fixed confirmation only applies to the primary recording")
        selected = after_confirmation(rows)
    else:
        selected = best(rows)
    result = {k: selected[k] for k in FIELDS if k in selected}
    if not entry["eligible"]:
        result.pop("study", None)
        return result
    result.update(counts)
    outside = [r for r in rows if r.get("best_exit_gain_pct") is not None]
    if outside:
        fastest = max(outside, key=lambda r: r["best_exit_gain_pct"])
        result.update(best_exit_s=fastest["best_exit_s"], best_exit_gain_pct=fastest["best_exit_gain_pct"],
                      best_exit_stage=fastest["study"] + "/" + fastest["best_exit_stage"])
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
    kerb.check(bench.read(path), ai_lap.load_lap(source)[1], archive.calibration(folder))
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


def primary_series(folder, primary, choices):
    """Keep the original paired comparison visible for every finalist in the ledger."""
    data = bench.read(folder / "integrity.json")
    paths = dict(choices)
    series = []
    for study in data["studies"]:
        if study["sample"] != primary:
            continue
        for result in study["comparisons"]:
            file = paths[study["study"]] / "attempts.csv"
            row = dict(study=study["study"], attempts=len(result["ids"]),
                       base_eligible=len(result["base_clean_s"]), candidate_eligible=len(result["candidate_clean_s"]),
                       attempts_csv=Path(os.path.relpath(file, folder)).as_posix(), **result)
            if result["confirmed"]:
                row["seconds_saved"] = result["base_s"] - result["candidate_s"]
            for key in ("base_clean_s", "candidate_clean_s", "ids"):
                row[key] = " ".join(map(str, row[key]))
            series.append(row)
    with (folder / "primary-studies.csv").open("w", newline="", encoding="utf-8") as file:
        writer = csv.DictWriter(file, STUDY_FIELDS, lineterminator="\n", extrasaction="ignore")
        writer.writeheader()
        writer.writerows(series)
    return series


def external_summary(rows):
    group = [r for r in rows if r["group"] == "external"]
    gains = [r["gain_pct"] for r in group if r.get("gain_pct") is not None]
    measured = (f"{sum(v > 0 for v in gains)} of {len(gains)} completed comparisons improved, "
                f"{sum(v == 0 for v in gains)} tied and {sum(v < 0 for v in gains)} regressed. "
                f"{sum(r.get('target_met') is True for r in group)} reached {evidence.TARGET_LABEL}. "
                f"The median gain was {statistics.median(gains):.3f}%.") if gains else (
        f"No external comparison was completed. No improvement or {evidence.TARGET_LABEL} result could be confirmed. "
        "The external median is undefined.")
    counts = {key: sum(r["outcome"] == key for r in group) for key in ("excluded", "inconclusive", "pending")}
    return (f"{measured} "
            f"{counts['inconclusive']} comparisons were inconclusive and {counts['pending']} remain pending. "
            f"The manifest excludes {counts['excluded']} additional recordings before testing. "
            "Each completed source gets one vote. Different original cars limit what human times can tell us.")


def render(folder, rows, repeat, series=()):
    links = "[First-pass comparison](comparison.md)"
    if repeat:
        links += " · [Repeat comparison](response/comparison.md)"
    if (folder / "primary-screens.md").exists():
        links += " · [Screen times and tyre margins](primary-screens.md)"
    if any(row["study"] == confirmation.NAME for row in series):
        links = "[Open the overview](overview.html) · " + links
        explanation = (
            "The primary row reports a fresh confirmation of the [fixed geometry](primary-confirm/choice.json). "
            "We picked the lowest validated candidate median across six primary studies, then repeated the "
            "comparison without reselection. None of the selection clocks enter this row. The individual "
            "comparisons below show both steps. External sources retain their original reference outcomes.")
        if series[-1]["study"] != confirmation.NAME:
            explanation = (
                "The first six primary studies selected the [original fixed geometry](primary-confirm/choice.json). "
                "Its independent confirmation remains visible below. We then continued the primary search for "
                f"the revised {evidence.TARGET_LABEL} goal. The headline selects the fastest candidate median "
                "among that confirmation and the new validations. It always keeps the baseline from the same "
                "alternating series. Comparing several series can favor a lucky measurement. Initial screening "
                "clocks and the first six selection results are excluded from this choice. External samples and "
                "their reference outcomes are unchanged.")
    else:
        explanation = (
            "This index answers which measured geometry to drive. It chooses the lowest eligible candidate "
            "median for each source and keeps the baseline from the same alternating series. Selection across "
            "studies can favor a lucky measurement. Use the individual study comparisons above to judge transfer.")
    text = [
        "# Gheo Interlagos · Validated lines", "", links + " · [CSV](validated.csv) · [All starts](unique-starts.csv)",
        "", "[Reference eligibility](reference-limits.md) · [Wheel positions](reference-map.html) · "
        "[Using the driving reference](racing_line/DRIVING.md)",
        "",
        explanation,
        "",
        "B and C are the seam and candidate medians in simulation seconds. Eligible B/C counts refer to that "
        "series. Rolling exits count rolling laps with at least one confirmed departure. Events count every "
        "departure on standing, rolling and partial laps. Both counts and failures span the source history. "
        "A shared reference start counts once.",
        "",
        f"| Source | Driver | Original car | Study | B | C | Saved | Gain | Eligible B/C | Rolling exits | Events | Failures | Outcome | {evidence.TARGET_LABEL} | Geometry |",
        "| --- | --- | --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | --- | --- | --- |",
    ]

    def link(label, path):
        return f"[{label}]({Path(os.path.relpath(path, folder)).as_posix()})"

    for r in rows:
        vehicle = " ".join(filter(None, (r.get("vehicle"), r.get("configuration"))))
        cells = [r["id"], r.get("driver", "—"), vehicle, r.get("study", "—")]
        cells += [f"{r[k]:.3f}" if k in r else "—" for k in ("base_s", "candidate_s", "seconds_saved")]
        cells += [f"{r['gain_pct']:.3f}%" if "gain_pct" in r else "—",
                  f"{r['base_eligible']}/{r['candidate_eligible']}" if "base_eligible" in r else "—",
                  str(r.get("rolling_laps_with_exits", "—")),
                  str(r.get("all_exits", "—")), str(r.get("all_failures", "—")), r["outcome"],
                  ("Yes" if r["target_met"] else "No") if "target_met" in r else "—",
                  link(r["candidate"], r["geometry"]) if "geometry" in r else "—"]
        text.append("| " + " | ".join(x.replace("|", r"\|") for x in cells) + " |")
    for r in rows:
        if r.get("best_exit_gain_pct") is not None:
            text += ["", f"**{r['id']}** recorded {r['best_exit_s']:.3f} s with an exit in "
                     f"`{r['best_exit_stage']}` ({r['best_exit_gain_pct']:+.3f}% against its own reference). "
                     "That lap is excluded from the comparison."]
        if r.get("guide"):
            reference = link("Open the measured driving guide", r["guide"])
            if r.get("braking_sheet"):
                reference += " · " + link("Printable braking points", r["braking_sheet"])
            text += ["", reference]
            if r["group"] == "primary":
                work = Path(r["geometry"]).parent
                suffix = r["series"].removeprefix("validation-")
                choices = (("Section gains", f"sectors-{suffix}.md"), ("Timing and control data", f"sectors-{suffix}.csv"),
                           ("Validation clocks", f"validation/{suffix}.json"), ("Tyre evidence", "tyres.csv"),
                           ("Speed budget", "speed-budget.json"),
                           ("Motion bounds", "envelope.json"))
                reports = [link(label, work / path) for label, path in choices if (work / path).is_file()]
                if reports:
                    text += ["", " · ".join(reports)]
                text += ["", "To drive the selected geometry again, use the same car and level in single player. "
                         "Start in the repository root with the simulation running and the car stopped.",
                         "", "```powershell", f'python -B ai_lap.py --lap "{r["geometry"]}" --aggression 0.9 --no-live',
                         "```"]
    if series:
        text += ["", "## Primary comparisons", "",
                 "Each row uses only fresh alternating starts from one series. The [series CSV](primary-studies.csv) "
                 "preserves the unrounded threshold, clocks and start IDs. The study links lead to the attempt logs.",
                 "", f"| Study | Candidate | Eligible B/C | B (s) | C (s) | Saved (s) | Gain | {evidence.TARGET_LABEL} cutoff (s) |",
                 "| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |"]
        for row in series:
            cells = [f"[{row['study']}]({row['attempts_csv']})", row["line"],
                     f"{row['base_eligible']}/{row['candidate_eligible']}"]
            if row["confirmed"]:
                cells.extend(f"{row[k]:.3f}" for k in ("base_s", "candidate_s", "seconds_saved"))
                cells.extend((f"{row['gain_pct']:.3f}%", f"{row['threshold_s']:.6f}"))
            else:
                cells.extend(("—", "—", "—", "inconclusive", "—"))
            text.append("| " + " | ".join(cells) + " |")
    text += ["", "## External recordings", "", external_summary(rows), ""]
    for r in rows:
        if r.get("reason"):
            text.append(f"- **{r['id']}**. {r['reason']}")
    return "\n".join(text) + "\n"


def index(manifest, extra, audit=False, final=False, extensions=(), paused=None):
    folder = manifest.parent
    work = folder / confirmation.NAME
    if any(p.resolve() == work.resolve() for p in extra):
        raise ValueError("Use --confirmation to include the final primary comparison")
    if extensions and (not final or len(set(extensions)) != len(extensions)):
        raise ValueError("Use --confirmation and one --extension per distinct later study")
    if final:
        if extra:
            raise ValueError("--confirmation already includes all six selection studies")
        chosen, prior_ids = confirmation.prepare(manifest)
        checked = confirmation.check(evidence.records(work), chosen, prior_ids)
        state = bench.read(work / "campaign-state.json")
        if state["phase"] != ("complete" if checked["confirmed"] else "blocked"):
            raise ValueError("Finish the confirmation series before indexing it")
        extra = [folder / name for name in confirmation.STUDIES[2:]] + [work]
        extra.extend(explore.verify_extension(manifest, tag) for tag in extensions)
    if paused and (not final or paused in extensions):
        raise ValueError("Add one separate paused search to the confirmed results")
    pending = [explore.verify_paused(manifest,paused)] if paused else []
    ledger.report(manifest, audit, [*extra,*pending])
    counts = totals(folder)
    entries = bench.read(manifest)["samples"]
    repeat = (folder / "response" / "comparison.json").exists()
    second = {r["id"]: Path(r["work"]) for r in followup.load_cohort(manifest)[1]} if repeat else {}
    output, series = [], []
    for entry in entries:
        choices = [("v1", Path(entry["work"]))]
        if repeat:
            choices.append(("v2", second[entry["id"]]))
        if entry["group"] == "primary":
            choices.extend((work.name, work) for work in extra)
            series = primary_series(folder, entry["id"], choices)
        output.append(selection(entry, choices, counts[entry["id"]], final and entry["group"] == "primary"))
    with (folder / "validated.csv").open("w", newline="", encoding="utf-8") as file:
        writer = csv.DictWriter(file, FIELDS, lineterminator="\n")
        writer.writeheader()
        writer.writerows(output)
    (folder / "validated.md").write_text(render(folder, output, repeat, series), encoding="utf-8", newline="\n")
    return output


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", type=Path, default=Path("experiments/samples.json"))
    parser.add_argument("--extra-primary", action="append", type=Path, default=[])
    parser.add_argument("--audit", action="store_true", help="recompute all indexed starts from packed evidence")
    parser.add_argument("--confirmation", action="store_true",
                        help="include all primary studies and report the fresh fixed-line confirmation")
    parser.add_argument("--extension", action="append", default=[],
                        help="include a completed post-confirmation search by tag, in study order")
    parser.add_argument("--paused",help="audit a paused adaptive search by tag, excluding it from selection")
    parser.add_argument("--report-unavailable", action="store_true",
                        help="report blocked repeats when the original reference budget is exhausted")
    opts = parser.parse_args()
    if opts.report_unavailable:
        report_unavailable(opts.manifest)
    for qualified in index(opts.manifest, opts.extra_primary, opts.audit, opts.confirmation, opts.extension, opts.paused):
        print(f"{qualified['id']} {qualified['outcome']} {qualified.get('geometry', '')}")
