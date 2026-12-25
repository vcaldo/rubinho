"""Freeze the local search shortlist and fill its reserved slot from blend screens."""
import argparse
from pathlib import Path

from bench import ai as ai_lap
from . import bench, campaign, control, evidence, polish, polish_study

VERSION = "interlagos-primary-v6-shortlist"
FIXED = ("polish-exit", "polish-protected", "polish-inset", "polish-high")
ADDITIONAL = ("polish-low", "polish-dense")
FINAL = "polish-blend"


def result(work, name):
    item = work / "offline" / f"{name}.json"
    row = bench.read(item)
    return dict(name=name, score_s=row["final"]["cost_s"], predicted_support_m=row["predicted_overlap_m"],
                parent=row["parent"]["line"], source_sha256=row["source_sha256"],
                log_sha256=bench.digest(item.read_bytes()))


def reserve(work):
    path = work / "selection.json"
    created = bench.read(path)["created_utc"] if path.exists() else bench.timestamp()
    other = sorted([result(work, name) for name in ADDITIONAL], key=lambda r: (r["score_s"], r["name"]))
    record = dict(version=VERSION, created_utc=created, retained=[result(work, s) for s in FIXED] + other[:1],
                  rejected=[dict(**other[1], reason="Higher two-model cost than the other additional guarded proposal")],
                  final_parent_rule="Use the fastest eligible primary-blend search clock with observed support at least "
                                    "0.22 m. Break ties by start ID. Exclude validation. Skip this slot if none qualifies "
                                    "or no distinct admissible change is found.",
                  final_slot=FINAL, final_parameters=dict(mix=polish.MIX, floor_m=polish.LOWER, guarded=False),
                  search_rule="One independent screen per retained script, ranked by eligible rolling time then start ID.",
                  comparison="Fresh seam-first pairs to three eligible rolling starts per side. At most six complete "
                             "pairs per finalist. Try another ranked line only if inconclusive.")
    campaign.freeze(path, record)
    return record


def parent(rows, names, threshold):
    screens = [r for r in rows if r["stage"] == "search"]
    if [r["line"] for r in screens] != names:
        raise ValueError("Complete the planned block screens first")
    eligible = [r for r in screens if evidence.eligible(r) and evidence.rolling(r).get("min_support_m") is not None
                and evidence.rolling(r)["min_support_m"] >= threshold]
    return min(eligible, key=lambda r: (r["rolling_lap_s"], r["id"]), default=None)


def signature(path):
    return bench.digest(ai_lap.lua_points(bench.read(path)["path"]).encode())


def fill(manifest):
    root = manifest.parent
    work, blend = root / "primary-polish", root / "primary-blend"
    if not (work / "selection.json").exists():
        raise ValueError("Reserve the shortlist before filling it")
    reserved = reserve(work)
    settings = reserved["final_parameters"]
    entry = next(s for s in bench.read(manifest)["samples"] if s["group"] == "primary")
    rows = [r for r in evidence.records(blend) if r["stage"] in ("reference", "search")]
    control.verify(blend, Path(entry["input"]), rows)
    decisions = bench.read(blend / "search.json")
    planned = [r["line"] for r in bench.read(blend / "blend-plan.json")["screens"]]
    available = [k for k in planned if decisions.get(k, {}).get("status") != "rejected"]
    selected = parent(rows, available, settings["floor_m"])
    keys = [r["name"] for r in reserved["retained"]]
    info = work / "offline" / (FINAL + ".json")
    line = work / "lines" / (FINAL + ".json")
    if selected is not None:
        print("Selected", selected["line"], selected["id"], selected["rolling_lap_s"], flush=True)
        if not info.exists() or not line.exists():
            polish.build(manifest, blend, selected["line"], work, FINAL, settings["mix"],
                         settings["floor_m"], guarded=settings["guarded"])
        log = bench.read(info)
        if (log["parent"]["id"] != selected["id"] or log["floor_m"] != settings["floor_m"]
                or log["mix"] != settings["mix"] or log["version"] != polish.VERSION):
            raise ValueError("The reserved slot differs from the frozen rule")
        if line.exists():
            existing = {r["script_sha256"] for folder in (
                Path(entry["work"]), root / "response" / entry["id"], root / "primary-dev",
                root / "primary-preview", blend) for r in evidence.records(folder)}
            existing.update(signature(work / "lines" / (key + ".json")) for key in keys)
            if signature(line) not in existing:
                keys.append(FINAL)
            else:
                print("Skipping duplicate final script")
    elif line.exists() or info.exists():
        raise ValueError("No parent qualifies for the reserved slot")
    polish_study.prepare(manifest, work, keys)
    return keys


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", type=Path, default=Path("experiments/samples.json"))
    parser.add_argument("action", choices=("reserve", "fill"))
    args = parser.parse_args()
    if args.action == "reserve":
        print([r["name"] for r in reserve(args.manifest.parent / "primary-polish")["retained"]])
    else:
        print("Frozen", fill(args.manifest))
