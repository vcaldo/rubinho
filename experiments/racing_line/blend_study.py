"""Select, freeze and drive new primary lines assembled from compatible spatial blocks."""
import argparse
import itertools
from pathlib import Path

from bench import ai as ai_lap
from . import approach, archive, bench, blend, campaign, evidence, generate, geometry as geo, solver, study

SERIES = "blend"
SCALES = (1.0, 0.78)  # fractions of the harmonic mean of the adjoining chords
PILOT = ("exit-pace", "direct-power", "reference-shape")
MATCH_COST = 0.04  # s per (m/s)² of entry speed mismatch
SPREAD = 0.08  # s allowed above the best coarse score when seeking another block pattern
CODE = ("blend", "blend_study", "study", "diagnose", "approach", "direct", "headroom", "power", "response")
# Name, minimum parent tyre overlap in m, forecast weight and source restriction.
FAMILIES = (
    ("blend-observed", 0.15, 0.0, False),
    ("blend-guarded", 0.40, 0.0, False),
    ("blend-model", 0.20, 0.30, False),
    ("blend-preview", 0.15, 0.0, True),
)


def load(manifest, work, pilot=False):
    primary = next(e for e in bench.read(manifest)["samples"] if e["group"] == "primary")
    root, initial = manifest.parent, Path(primary["work"])
    folders = [root / "response" / primary["id"], root / "primary-dev"]
    if not pilot:
        folders.append(root / "primary-preview")
    if work.resolve() in {p.resolve() for p in (root, initial, *folders)}:
        raise ValueError("Use a separate study folder")
    parents, skipped = {}, {}
    for folder in folders:
        rows = [r for r in evidence.records(folder) if r["stage"] == "search"]
        if not pilot and folder == folders[-1]:
            expected = [r["line"] for r in bench.read(folder / "preview-plan.json")["screens"]]
            if [r["line"] for r in rows] != expected:
                raise ValueError("Complete the planned preview screens first")
        for r in rows:
            key = r["line"]
            if pilot and key not in PILOT:
                continue
            if key in parents or key in skipped:
                raise ValueError("Repeated parent name in different studies")
            if not evidence.eligible(r):
                skipped[key] = dict(id=r["id"], reason="No eligible rolling lap")
                continue
            source, course, engine, points, path, info = approach.context(manifest, folder, key)
            if info["id"] != r["id"] or source != Path(primary["input"]):
                raise ValueError("Source or screen mismatch")
            parents[key] = blend.Parent(course, engine, points, path, info)
    if not set(PILOT).issubset(parents):
        raise ValueError("Need the completed v2 and v3 pilot parents")
    return dict(primary, parent_work=primary["work"], work=work.as_posix()), course, engine, parents, skipped


def recipes(parents, reserve, weight, preview_only):
    available = []
    for i in range(len(blend.GATES)):
        choices = [name for name, parent in parents.items() if parent.blocks[i]["min_support_m"] >= reserve
                   and (not preview_only or name.startswith("preview-"))]
        available.append(choices)
    ranked = []
    for keys in itertools.product(*available):
        if len(set(keys)) < 2:
            continue
        total = 0.0
        for i, key in enumerate(keys):
            row = parents[key].blocks[i]
            delta = row["entry_mps"] - parents[keys[i - 1]].blocks[i]["entry_mps"]
            total += ((1 - weight) * row["measured_s"] + weight * row["expected_s"] + MATCH_COST * delta**2)
        ranked.append((total, list(keys)))
    return sorted(ranked)


def patterns(parents):
    """Keep the original pilot pair. Search for complementary choices in all eligible screens."""
    tried = []
    for name, final in (("blend-pilot", "reference-shape"), ("blend-power", "direct-power")):
        keys = ["direct-power", "exit-pace", final, "exit-pace"]
        tried.append(keys)
        yield name, dict(keys=keys)
    for name, reserve, weight, preview in FAMILIES:
        options = recipes(parents, reserve, weight, preview)
        near = [(time, keys) for time, keys in options if time <= options[0][0] + SPREAD]
        unused = [(t, k) for t, k in near if k not in tried]
        spec = dict(reserve_m=reserve, weight=weight, preview_only=preview, options=len(options),
                    shortlist=[dict(score_s=t, keys=k, repeated=k in tried) for t, k in near])
        if unused:
            total, keys = unused[0]
            tried.append(keys)
            yield name, dict(spec, keys=keys, block_score_s=total)
        else:
            yield name, dict(spec, rejected="No new block pattern within the selection window")


def schedules(course, original, engine, parents, keys):
    trials, lines = [], []
    for widths in blend.RANGES:
        for scale in SCALES:
            data = dict(keys=keys, widths=list(widths), scale=scale)
            trials.append(data)
            try:
                points, metrics = blend.assess(course, original, engine, parents, keys, widths, scale)
                data.update(metrics)
                lines.append((metrics["corrected_s"], len(trials) - 1, points))
            except (ValueError, ai_lap.McpError) as error:
                data["rejected"] = str(error)
    return trials, min(lines) if lines else None


def prepare(manifest, work, pilot=False):
    entry, course, engine, parents, skipped = load(manifest, work, pilot)
    source = Path(entry["input"])
    original = ai_lap.load_lap(source)[1]
    records = {name: dict(**p.info, blocks=p.blocks) for name, p in parents.items()}
    plan = work / ("pilot.json" if pilot else "blend-plan.json")
    stamp = bench.read(plan)["created_utc"] if plan.exists() else bench.timestamp()
    complete = dict(created_utc=stamp, version=blend.VERSION, parents=records)
    if pilot:
        complete["trials"] = []
        for _, spec in itertools.islice(patterns(parents), 2):
            trials, _ = schedules(course, original, engine, parents, spec["keys"])
            complete["trials"].extend(trials)
        campaign.freeze(plan, complete)
        print(f"Checked {len(complete['trials'])} offline pilot schedules")
        return
    seen = {p.info["script_sha256"] for p in parents.values()}
    seen.update(r["script_sha256"] for r in evidence.records(Path(entry["parent_work"])))
    screens, alternatives = [], {}
    for name, spec in patterns(parents):
        if "rejected" in spec:
            alternatives[name] = spec
            continue
        keys = spec["keys"]
        trials, selected = schedules(course, original, engine, parents, keys)
        log = dict(spec, trials=trials, selected=selected[1] if selected else None)
        path = work / "offline" / (name + ".json")
        campaign.freeze(path, log)
        alternatives[name] = dict(search_sha256=bench.digest(path.read_bytes()))
        if selected is None:
            alternatives[name]["rejected"] = "No eligible connector schedule"
            continue
        _, index, points = selected
        signature = bench.digest(ai_lap.lua_points(points).encode())
        if signature in seen:
            alternatives[name]["rejected"] = "Duplicate submitted script"
            continue
        seen.add(signature)
        gap = geo.distances(list(map(geo.xy, points)))[-1] / len(points)
        data = generate.line_data(source, original, points, course, solver.Recipe(spacing=gap))
        data["blend"] = dict(version=blend.VERSION, parent_ids=[parents[k].info["id"] for k in keys],
                             gates_m=list(blend.GATES), selected=trials[index])
        path = work / "lines" / (name + ".json")
        generate.save(path, data)
        screens.append(dict(line=name, keys=keys, script_sha256=signature, file_sha256=bench.digest(path.read_bytes()),
                            corrected_s=trials[index]["corrected_s"], min_support_m=trials[index]["min_support_m"]))
    if not screens:
        raise ValueError("No compatible combination survived")
    complete.update(source_sha256=entry["input_sha256"], manifest_sha256=bench.digest(manifest.read_bytes()),
                    pilot_sha256=bench.digest((work / "pilot.json").read_bytes()),
                    skipped_parents=skipped, alternatives=alternatives, screens=screens,
                    selection="One independent screen per named line. Rank eligible clocks, then start IDs.",
                    validation="Fresh seam-first pairs. Move to the next rank only if inconclusive.",
                    starts_per_series_max=campaign.MAX_VALIDATION,
                    required_per_line=evidence.MIN_RUNS, target_ratio=evidence.TARGET,
                    code_sha256={f: bench.digest(Path(__file__).with_name(f + ".py").read_bytes()) for f in CODE})
    campaign.freeze(plan, complete)
    print(f"Checked {len(screens)} submitted combinations")
    return entry, [row["line"] for row in screens]


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", type=Path, default=Path("experiments/samples.json"))
    parser.add_argument("--work", type=Path, default=Path("experiments/primary-blend"))
    parser.add_argument("--port", type=int, default=ai_lap.DEFAULT_PORT)
    parser.add_argument("action", choices=("pilot", "plan", "run"))
    args = parser.parse_args()
    if args.action == "run" and not (args.work / "blend-plan.json").is_file():
        parser.error("Freeze a plan before using the simulator")
    checked = prepare(args.manifest, args.work, pilot=args.action == "pilot")
    if args.action == "run":
        entry, keys = checked
        study.drive(entry, archive.calibration(Path(entry["parent_work"])), args.port, args.manifest, keys, SERIES)
