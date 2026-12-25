"""Recheck the frozen inputs and make a single chronological list of unique starts."""
import argparse
import csv
import json
import statistics
from pathlib import Path

from bench import ai as ai_lap
from shared import telemetry
from . import archive, bench, campaign, control, evidence, export, followup, geometry

FIELDS = ("id", "sample", "study", "stage", "line", "status", "standing_s", "rolling_s", "eligible",
          "standing_exits", "rolling_exits", "partial_exits", "rolling_uncertain", "reason",
          "minimum_support_m", "location_m", "damage", "top_speed_kmh", "source_sha256", "script_sha256",
          "rolling_sha256", "archive_sha256")


def verify_inputs(manifest):
    """Check all public selections against the immutable, sanitized geometry inventory."""
    directory = manifest.parent
    audit = bench.read(directory / "input-audit.json")
    original = bench.read(manifest)
    if audit["manifest_sha256"] != bench.digest(manifest.read_bytes()) or audit["rule"] != original["selection_rule"]:
        raise ValueError("The selection differs from the original audit")
    inventory = {r["id"]: r for r in audit["inputs"]}
    drivers, signatures = set(), set()
    for entry in original["samples"]:
        detail = inventory[entry["id"]]
        source = Path(entry["input"])
        if not (bench.digest(source.read_bytes()) == entry["input_sha256"] == detail["input_sha256"]):
            raise ValueError(f"Different recording at {entry['id']}")
        _, lap = ai_lap.load_lap(source)
        first = lap["path"][0]
        if detail["first"] != {k: first[k] for k in ("x", "y", "z", "dir", "up")}:
            raise ValueError("Changed placement or initial orientation")
        xyz = [[p[k] for k in "xyz"] for p in lap["path"]]
        digest = bench.digest(json.dumps(xyz, separators=(",", ":"), allow_nan=False).encode())
        if digest != detail["xyz_sha256"] or len(xyz) != detail["sample_count"]:
            raise ValueError("Unexpected trajectory fingerprint")
        if detail["eligible"] != entry["eligible"]:
            raise ValueError("Changed sample selection")
        try:
            seam = ai_lap.smooth_seam(ai_lap.script_from_lap(lap))
        except ai_lap.McpError as exc:
            if entry["eligible"] or detail.get("reason") != str(exc):
                raise ValueError("Changed seam eligibility") from exc
            continue
        if not entry["eligible"]:
            raise ValueError("Unexpected exclusion in this campaign")
        if (ai_lap.script_gate(seam) != entry["gate"]
                or any(seam[0][k] != v for k, v in detail["first"].items())):
            raise ValueError("The correction changed the starting gate")
        script = bench.digest(ai_lap.lua_points(seam).encode())
        if script != detail["seam_script_sha256"]:
            raise ValueError("Changed seam script")
        driver = entry["driver"].casefold()
        signature = bench.digest(json.dumps(ai_lap.target_line(seam)).encode())
        if driver in drivers or signature in signatures or signature != entry["geometry_sha256"]:
            raise ValueError("Duplicate driver, duplicate line or changed target")
        drivers.add(driver)
        signatures.add(signature)
    return dict(manifest_sha256=audit["manifest_sha256"], eligible=len(drivers),
                public_rows=len(audit["inventory"]), archived_inputs=len(original["samples"]),
                aliases=len(inventory) - len(original["samples"]))


def check_comparisons(rows):
    """Recalculate eligible medians and the unrounded threshold from alternating starts."""
    if any(r["stage"] == "seam-control" or r["line"] == "base" for r in rows):
        raise ValueError("This study compares against the seam-only reference")
    refs = [r for r in rows if r["stage"] == "reference"]
    if any(r["line"] != "seam" for r in refs) or refs != rows[:len(refs)]:
        raise ValueError("Mixed reference stages")
    if len(refs) != len(rows):
        if len(evidence.times(refs, "seam")) != evidence.MIN_RUNS:
            raise ValueError("Tests require a frozen reference")
    results = []
    for stage in dict.fromkeys(r["stage"] for r in rows if r["stage"].startswith("validation-")):
        series = [r for r in rows if r["stage"] == stage]
        if series[0]["line"] != "seam":
            raise ValueError("A fresh baseline must start each validation")
        if len(series) < 2:
            continue
        name = series[1]["line"]
        result = evidence.validation(rows, name, stage)
        groups = [evidence.times(series[i::2], key) for i, key in enumerate(("seam", name))]
        if len(series) % 2 == 0 and min(map(len, groups)) >= evidence.MIN_RUNS:
            a, b = map(statistics.median, groups)
            if (not result["confirmed"] or (a, b) != (result["base_s"], result["candidate_s"])
                    or result["gain_pct"] != 100 * (a - b) / a or result["met"] != (b <= a * evidence.TARGET)):
                raise ValueError("Validation differs from the independent recalculation")
        elif result["confirmed"]:
            raise ValueError("Unexpected confirmation of an incomplete comparison")
        results.append(result)
    return results


def describe(sample, study, row, archive_hash):
    standing, rolling = evidence.standing(row), evidence.rolling(row)
    reasons = rolling.get("reasons", [])
    return dict(id=row["id"], sample=sample["id"], study=study, stage=row["stage"], line=row["line"],
                status=row["status"], standing_s=row["laps_s"][0] if standing else None, rolling_s=row["rolling_lap_s"],
                eligible=evidence.eligible(row), standing_exits=export.count(standing, "exit"),
                rolling_exits=export.count(rolling, "exit"),
                partial_exits=sum(export.count(row.get(k, {}), "exit") for k in ("partial", "approach")),
                rolling_uncertain=bool(set(reasons) - {"exit"}), reason=row.get("error") or ", ".join(reasons),
                minimum_support_m=rolling.get("min_support_m"), location_m=rolling.get("min_support_at_m"),
                damage=row["damage"], top_speed_kmh=row["top_speed_kmh"], source_sha256=sample["input_sha256"],
                script_sha256=row["script_sha256"], rolling_sha256=rolling.get("sha256"), archive_sha256=archive_hash)


def add(ledger, sample, study, row, archive_hash):
    ident = row["id"]
    record = describe(sample, study, row, archive_hash)
    if ident not in ledger:
        ledger[ident] = record
        return True
    previous = ledger[ident]
    if (previous["study"] == study or row["stage"] != "reference"
            or previous != dict(record, study=previous["study"])):
        raise ValueError(f"Conflicting duplicate start {ident}")
    return False


def inspect(sample, study, common, ledger, packed):
    folder, source = Path(sample["work"]), Path(sample["input"])
    if not (folder / "protocol.json").exists():
        return dict(sample=sample["id"], study=study, indexed=0, unique=0)
    if not campaign.matches_conditions(bench.read(folder / "protocol.json"), common):
        raise ValueError(f"Unexpected game conditions in {folder}")
    rows = evidence.records(folder)
    course = archive.calibration(folder)
    control.verify(folder, source, rows)
    geometry.check_lap(ai_lap.load_lap(source)[1], course)
    if (folder / "reference.json").exists() and bench.read(folder / "reference.json") != evidence.reference(rows):
        raise ValueError(f"Changed reference in {folder}")
    results = check_comparisons(rows)
    count = 0
    for row in rows:
        path = folder / "evidence" / (row["id"] + ".zip")
        digest = bench.digest(path.read_bytes()) if path.exists() else None
        if not add(ledger, sample, study, row, digest):
            continue
        if packed:
            with archive.attempt(folder, row, packed=True) as original:
                if evidence.summarize(original, course) != row:
                    raise ValueError(f"Evidence mismatch for {row['id']}")
        count += 1
    return dict(sample=sample["id"], study=study, indexed=len(rows), unique=count, comparisons=results)


def report(manifest, packed=False, extra=()):
    root = manifest.parent
    checks = verify_inputs(manifest)
    common = bench.read(root / "game-conditions.json")
    entries = bench.read(manifest)["samples"]
    primary = next(e for e in entries if e["group"] == "primary")
    studies = [("v1", entries)]
    if (root / "response" / "plan.json").exists():
        studies.append(("v2", followup.load_cohort(manifest)[1]))
    for folder in extra:
        studies.append((folder.name, [dict(primary, work=str(folder))]))
    ledger, summaries = {}, []
    for study, samples in studies:
        for sample in samples:
            if not sample["eligible"]:
                continue
            check = inspect(sample, study, common, ledger, packed)
            if check["indexed"]:
                summaries.append(check)
                print(f"{sample['id']} {study} {check['unique']} distinct starts added", flush=True)
    rows = [ledger[key] for key in sorted(ledger)]
    totals = dict(starts=len(rows), completed_laps=sum(int(r[field] is not None) for r in rows
                                                        for field in ("standing_s", "rolling_s")),
                  eligible_rolling=sum(r["eligible"] for r in rows),
                  failures=sum(r["status"] != "finished" for r in rows),
                  exits=sum(r["standing_exits"] + r["rolling_exits"] + r["partial_exits"] for r in rows),
                  uncertain_rolling=sum(r["rolling_uncertain"] for r in rows))
    with (root / "unique-starts.csv").open("w", newline="", encoding="utf-8") as file:
        writer = csv.DictWriter(file, FIELDS, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)
    telemetry.write_json(root / "integrity.json", dict(inputs=checks, studies=summaries, total=totals,
                                                       recomputed_from_zips=packed))
    return totals


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", type=Path, default=Path("experiments/samples.json"))
    parser.add_argument("--audit", action="store_true", help="recalculate every unique start from its ZIP")
    parser.add_argument("--extra-primary", action="append", type=Path, default=[])
    args = parser.parse_args()
    print(report(args.manifest, args.audit, args.extra_primary))
