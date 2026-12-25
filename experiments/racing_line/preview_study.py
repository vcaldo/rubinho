"""Freeze and optionally run a primary-only comparison of approach-based spacing."""
import argparse
from dataclasses import asdict
from pathlib import Path

from bench import ai as ai_lap
from . import approach, archive, bench, campaign, direct, evidence, generate, preview, profile, study

SERIES = "preview"
CODE = ("preview", "approach", "preview_study", "study", "spacing", "direct", "headroom", "power", "response")


def verify_proposal(manifest, work, name, seen):
    if not name.replace("-", "").isalnum() or name in ("seam", "base"):
        raise ValueError("Check proposal name")
    path = work / "lines" / f"{name}.json"
    data = bench.read(path)
    details = bench.read(work / "offline" / f"{name}.json")
    parent = details["parent"]
    source, course, engine, target, measured, info = approach.context(manifest, Path(parent["work"]), parent["line"])
    key = bench.digest(source.read_bytes())
    expected = approach.OUTLINE_VERSION if "outline_m" in details else approach.VERSION
    if not (data["source_sha256"] == details["source_sha256"] == key and
            data["approach"]["version"] == details["version"] == expected and
            data["approach"].get("outline_m") == details.get("outline_m") and
            data["approach"]["floor_m"] == details["floor_m"] and
            data["approach"]["parent"] == parent == info):
        raise ValueError(f"Different source, method or parent for {name}")
    viable = [r for r in details["alternatives"] if "rejected" not in r]
    if not viable:
        raise ValueError("Proposal has no passing schedule")
    selection = min(viable, key=lambda a: a["score_s"])
    if selection != details["selected"] or selection != data["approach"]["selected"]:
        raise ValueError("Selected schedule differs from the frozen alternatives")
    actual = profile.Profile(course, measured)
    curve = preview.Curve(target, engine, course, actual)
    knots = curve.sample(selection["ratio"], selection["sagitta_m"])
    footprint = approach.Footprint(course, target, measured)
    points, minimum, where, changes = footprint.protect(knots, details["floor_m"], details.get("outline_m"))
    signature = bench.digest(ai_lap.lua_points(points).encode())
    if signature in seen:
        raise ValueError(f"Duplicate script in {name}")
    seen.add(signature)
    paint = generate.geometry_check({"path": points}, ai_lap.load_lap(source)[1], course)
    exposure = preview.describe(course, engine, points, actual)
    if (paint < direct.PAINT or minimum < details["floor_m"] or
            max(exposure["max_ratio"], exposure["from_trace_max_ratio"]) > approach.HARD_RATIO):
        raise ValueError(f"Geometry no longer meets the screening constraints for {name}")
    if (points != data["path"] or selection != dict(
            ratio=selection["ratio"], sagitta_m=selection["sagitta_m"], changes=changes, points=len(points),
            predicted_overlap_m=minimum, minimum_at_m=where, paint_m=paint, exposure=exposure,
            **asdict(direct.forecast(points, engine)))):
        raise ValueError(f"Reconstructed geometry or score differs for {name}")
    return dict(line=name, version=expected, parent_id=parent["id"], script_sha256=signature,
                file_sha256=bench.digest(path.read_bytes()),
                search_sha256=bench.digest((work / "offline" / f"{name}.json").read_bytes()),
                score_s=selection["score_s"], expected_s=selection["nominal_s"], predicted_overlap_m=minimum,
                max_ratio=max(exposure["max_ratio"], exposure["from_trace_max_ratio"]))


def prepare(manifest, work, keys):
    primary = next(e for e in bench.read(manifest)["samples"] if e["group"] == "primary")
    initial = Path(primary["work"])
    if not keys or work.resolve() in (initial.resolve(), manifest.parent.resolve()):
        raise ValueError("Use a new folder for the study and provide the list of screens")
    seen = set()
    for folder in (initial, manifest.parent / "response" / primary["id"], manifest.parent / "primary-dev"):
        if work.resolve() == folder.resolve():
            raise ValueError("Do not reuse a previous campaign folder")
        seen.update(r["script_sha256"] for r in evidence.records(folder))
    candidates = [verify_proposal(manifest, work, key, seen) for key in keys]
    plan = work / "preview-plan.json"
    stamp = bench.read(plan)["created_utc"] if plan.exists() else bench.timestamp()
    campaign.freeze(plan, dict(version=approach.VERSION, created_utc=stamp, source_sha256=primary["input_sha256"],
                               manifest_sha256=bench.digest(manifest.read_bytes()), screens=candidates,
                               selection="One independent screen per named line. Rank eligible times, then start IDs.",
                               validation="Fresh pairs with seam first. Move to the next rank only if inconclusive.",
                               starts_per_series_max=campaign.MAX_VALIDATION,
                               required_per_line=evidence.MIN_RUNS, target_ratio=evidence.TARGET,
                               code_sha256={f: bench.digest(Path(__file__).with_name(f + ".py").read_bytes())
                                            for f in CODE}))
    return dict(primary, parent_work=primary["work"], work=work.as_posix())


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", type=Path, default=Path("experiments/samples.json"))
    parser.add_argument("--work", type=Path, default=Path("experiments/primary-preview"))
    parser.add_argument("--port", type=int, default=ai_lap.DEFAULT_PORT)
    parser.add_argument("action", choices=("plan", "run"))
    parser.add_argument("names", nargs="*")
    args = parser.parse_args()
    if args.action == "run":
        if args.names:
            parser.error("Use the existing list of frozen screens")
        args.names = [r["line"] for r in bench.read(args.work / "preview-plan.json")["screens"]]
    entry = prepare(args.manifest, args.work, args.names)
    if args.action == "run":
        study.drive(entry, archive.calibration(Path(entry["parent_work"])), args.port, args.manifest, args.names, SERIES)
    else:
        print(f"Frozen {len(args.names)} screens for {entry['id']}")
