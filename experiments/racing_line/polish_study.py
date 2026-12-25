"""Verify every accepted move of the local primary refinements and run the fixed shortlist."""
import argparse
from dataclasses import asdict
from pathlib import Path

from bench import ai as ai_lap
from . import approach, archive, bench, campaign, direct, evidence, generate, geometry as geo, polish, profile, study

SERIES = "polish"
CODE = ("polish", "polish_study", "springs", "preview", "approach", "study", "spacing",
        "direct", "headroom", "power", "response")


def replay(parent, log):
    """Apply the original moves to the measured parent's knots, including changing curve frames."""
    points = parent
    value = polish.Score(**log["initial"])
    for step, sweep in zip(polish.PASSES, log["passes"], strict=True):
        kind, width, amplitude = step
        if step != (sweep["kind"], sweep["width_m"], sweep["amplitude_m"]):
            raise ValueError("Unexpected search parameters")
        current = list(map(geo.xy, points))
        grid = geo.distances(current)
        normals = [1j * t for t in geo.tangents(current)]
        count, center = 0, direct.PROTECTED + width
        for move in sweep["moves"]:
            if (center >= grid[-1] - width - direct.PROTECTED or center != move["center_m"]
                    or [t["delta_m"] for t in move["trials"]] != [amplitude, -amplitude]):
                raise ValueError("Unexpected displacement schedule")
            options = [t for t in move["trials"] if "rejected" not in t]
            best = min(options, key=lambda t: (t["cost_s"], t["delta_m"])) if options else None
            delta = move["accepted_m"]
            if delta != (best["delta_m"] if best else 0):
                raise ValueError("The chosen move differs from its log")
            if delta:
                new = polish.Score(**{k: best[k] for k in asdict(value)})
                if not new.admissible(value):
                    raise ValueError("An accepted displacement exceeded the cost budget")
                count += 1
                value = new
                points = (polish.slide(points, center, width, delta) if kind == "slide" else
                          direct.shift(points, grid, normals, center, width, delta))
            center += width / 2
        if (center < grid[-1] - width - direct.PROTECTED or count != sweep["accepted"]
                or asdict(value) != sweep["final"]):
            raise ValueError("Incomplete or inconsistent refinement pass")
    return points


def verify(manifest, work, name, seen, allowed):
    if not name.replace("-", "").isalnum() or name in ("seam", "base"):
        raise ValueError("Check proposal name")
    path = work / "lines" / f"{name}.json"
    record = work / "offline" / f"{name}.json"
    line, log = bench.read(path), bench.read(record)
    info = log["parent"]
    directory = Path(info["work"])
    if directory.resolve() not in allowed:
        raise ValueError("Use a primary preview or blend screen")
    source, course, engine, parent, measured, data = approach.context(manifest, directory, info["line"])
    key = bench.digest(source.read_bytes())
    version = log["version"]
    if (version not in (polish.VERSION, polish.GUARDED) or info != data or not info["eligible"]
            or not 0 < log["mix"] < 1 or not 0.1 <= log["floor_m"] <= 0.6):
        raise ValueError("Unknown algorithm or parent")
    points = replay(parent, log)
    value = polish.score(points, engine, log["mix"])
    footprint = approach.Footprint(course, parent, measured)
    original_margin = footprint.worst(parent)[0]
    if original_margin != log["minimum_parent_m"] or original_margin < log["floor_m"]:
        raise ValueError("Parent support does not meet the recorded proposal constraints")
    overlap, at = polish.mobility(course, points, footprint, log["floor_m"])
    paint = generate.geometry_check({"path": points}, ai_lap.load_lap(source)[1], course)
    initial = polish.score(parent, engine, log["mix"])
    if version == polish.GUARDED:
        trace = profile.Profile(course, measured)
        polish.check_splits(course, engine, parent, trace, initial)
        params = polish.check_splits(course, engine, points, trace, value)
        if params != log["exposure"]:
            raise ValueError("Guarded forecast differs")
    expected = dict(version=version, parent=info, mix=log["mix"], floor_m=log["floor_m"],
                    source_sha256=key, score=asdict(value), predicted_overlap_m=overlap)
    if (points != line["path"] or log["source_sha256"] != key or line["source_sha256"] != key
            or line["polish"] != expected or paint < direct.PAINT or log["predicted_overlap_m"] != overlap
            or log["minimum_at_m"] != at or log["final"] != asdict(value)
            or log["initial"] != asdict(initial)):
        raise ValueError("Different source, reconstruction, forecast or support")
    signature = bench.digest(ai_lap.lua_points(points).encode())
    if signature in seen:
        raise ValueError("A local proposal duplicates a prior script")
    seen.add(signature)
    return dict(line=name, parent_id=info["id"], script_sha256=signature, file_sha256=bench.digest(path.read_bytes()),
                search_sha256=bench.digest(record.read_bytes()), version=version, mix=log["mix"],
                floor_m=log["floor_m"], best=asdict(value), predicted_overlap_m=overlap, paint_m=paint)


def prepare(manifest, work, keys):
    primary = next(e for e in bench.read(manifest)["samples"] if e["group"] == "primary")
    root, initial = manifest.parent, Path(primary["work"])
    parents = {p.resolve() for p in (root / "primary-preview", root / "primary-blend")}
    folders = [initial, root / "response" / primary["id"], root / "primary-dev", *sorted(parents)]
    if not keys or work.resolve() in {p.resolve() for p in [root, *folders]}:
        raise ValueError("Supply names and a new primary study folder")
    seen = {r["script_sha256"] for d in folders if (d / "protocol.json").is_file() for r in evidence.records(d)}
    screens = [verify(manifest, work, key, seen, parents) for key in keys]
    plan = work / "polish-plan.json"
    stamp = bench.read(plan)["created_utc"] if plan.exists() else bench.timestamp()
    campaign.freeze(plan, dict(version=polish.VERSION, created_utc=stamp, source_sha256=primary["input_sha256"],
                               manifest_sha256=bench.digest(manifest.read_bytes()), screens=screens,
                               selection="One independent screen per named line. Rank eligible clocks, then start IDs.",
                               validation="Fresh seam-first pairs. Move to the next rank only if inconclusive.",
                               starts_per_series_max=campaign.MAX_VALIDATION,
                               required_per_line=evidence.MIN_RUNS, target_ratio=evidence.TARGET,
                               code_sha256={f: bench.digest(Path(__file__).with_name(f + ".py").read_bytes())
                                            for f in CODE}))
    return dict(primary, parent_work=primary["work"], work=work.as_posix())


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", type=Path, default=Path("experiments/samples.json"))
    parser.add_argument("--work", type=Path, default=Path("experiments/primary-polish"))
    parser.add_argument("--port", type=int, default=ai_lap.DEFAULT_PORT)
    parser.add_argument("action", choices=("plan", "run"))
    parser.add_argument("names", nargs="*")
    args = parser.parse_args()
    if args.action == "run":
        if args.names:
            parser.error("Use only the frozen screens")
        args.names = [r["line"] for r in bench.read(args.work / "polish-plan.json")["screens"]]
    entry = prepare(args.manifest, args.work, args.names)
    if args.action == "run":
        study.drive(entry, archive.calibration(Path(entry["parent_work"])), args.port, args.manifest, args.names, SERIES)
    else:
        print(f"Frozen {len(args.names)} screens for {entry['id']}")
