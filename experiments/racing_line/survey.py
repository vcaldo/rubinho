"""Measure seam-to-paint distances for the frozen public board, entirely offline after download."""
import argparse
import csv
import json
import math
from collections import Counter
from pathlib import Path

from bench import ai as ai_lap
from tracks import interlagos as track
from . import bench, campaign, geometry, limits, samples

STEP = 1.0  # m maximum between checks on a submitted XY chord
VERSION = "board-paint-1"
RULE = ("Audit every public replay in the two-page inventory, separately from the five-driver study. "
        "Check the actual seam polygon at <=1 m spacing, including closure. Report the worst signed "
        "distance to mapped paint and to the estimated common pit corridor. Count each geometry once. "
        "Do not replace an input, alter a reference or infer wheel eligibility from these positions.")
COLUMNS = (
    "rank", "replay", "driver", "car", "human_time", "url", "input", "input_sha256", "in_original_cohort",
    "samples", "seam_sha256", "seam_points", "closure_m", "max_segment_m", "worst_paint_m", "at_m",
    "outside_paint_m", "worst_pit_m", "outside_pit_m", "unresolved_m", "outcome", "reason",
)


def clearance(course, polygon):
    worst, pit, missing = (math.inf, None), math.inf, 0.0
    outside = outside_pit = 0.0
    for a, b in zip(polygon, polygon[1:] + polygon[:1]):
        length = abs(b - a)
        count = max(1, math.ceil(length / STEP))
        for i in range(count):
            p = a + (b - a) * (i / count)
            found = course.locate(p.real, p.imag)
            if not found:
                missing += length / count
                continue
            index, station = found
            margin = course.clearance(p.real, p.imag, index)
            if margin is None:
                margin = limits.pit_clearance(course, p.real, p.imag, index)
                if margin is None:
                    missing += length / count
                else:
                    pit = min(pit, margin)
                    if margin < 0:
                        outside_pit += length / count
            else:
                worst = min(worst, (margin, station))
                if margin < 0:
                    outside += length / count
    return dict(worst_paint_m=worst[0] if math.isfinite(worst[0]) else None, at_m=worst[1],
                worst_pit_m=pit if math.isfinite(pit) else None, outside_paint_m=outside,
                outside_pit_m=outside_pit, unresolved_m=missing)


def assess(row, path, course, seen):
    """Fingerprint the public input even when the importer or the seam rule rejects it."""
    row.update(input=path.as_posix(), input_sha256=bench.digest(path.read_bytes()))
    try:
        _, lap = ai_lap.load_lap(path)
        path3 = [tuple(p[k] for k in "xyz") for p in lap["path"]]
        lengths = [math.dist(a, b) for a, b in zip(path3, path3[1:] + path3[:1])]
        row.update(samples=len(path3), closure_m=lengths[-1], max_segment_m=max(lengths))
        geometry.corridor(lap, course)
        points = ai_lap.smooth_seam(ai_lap.script_from_lap(lap))
    except (ValueError, ai_lap.McpError) as exc:
        row.update(outcome="rejected", reason=str(exc))
        return
    line = ai_lap.target_line(points)
    signature = bench.digest(json.dumps(line).encode())
    row.update(seam_sha256=signature, seam_points=len(line))
    if signature in seen:
        row.update(outcome="duplicate", reason=f"Same submitted polygon as replay {seen[signature]}")
        return
    seen[signature] = row["replay"]
    result = clearance(course, [complex(x, y) for x, y, _ in line])
    row.update(result)
    if result["outside_paint_m"] or result["outside_pit_m"]:
        row["outcome"] = "crosses edge"
    elif result["unresolved_m"] or result["worst_paint_m"] is None:
        row["outcome"] = "unknown"
    else:
        row["outcome"] = "inside"


def report(rows, out):
    with (out / "survey.csv").open("w", encoding="utf-8", newline="") as file:
        writer = csv.DictWriter(file, COLUMNS, lineterminator="\n")
        writer.writeheader()
        for row in rows:
            writer.writerow({k: round(v, 6) if isinstance(v, float) else v for k, v in row.items()})
    counts = Counter(r["outcome"] for r in rows)
    text = [
        "# Public board geometry survey", "",
        f"Examined {len(rows)} public replays from the [two-page inventory](../input-audit.json). "
        "The original [sample manifest](../samples.json) and all its outcomes remain unchanged. "
        "This supplementary survey uses no AI measurements. It cannot admit or disqualify a rolling lap.",
        "",
        f"The importer, forward corridor or seam check rejected {counts['rejected']} inputs. "
        f"There were {counts['duplicate']} duplicate polygons. Among distinct compatible polygons, "
        f"{counts['crosses edge']} crossed a mapped or estimated edge, {counts['inside']} stayed inside "
        f"at the sampled resolution and {counts['unknown']} had insufficient coverage.",
        "",
        "| Driver | Replays | Compatible distinct | Inside | Largest minimum clearance (m) | Replay |",
        "| --- | ---: | ---: | ---: | ---: | --- |",
    ]
    for driver in dict.fromkeys(r["driver"] for r in rows):
        entries = [r for r in rows if r["driver"] == driver]
        valid = [r for r in entries if r["outcome"] not in ("duplicate", "rejected")]
        known = [r for r in valid if r["worst_paint_m"] is not None and not r["unresolved_m"]]

        def margin(r):
            return min(r["worst_paint_m"], r["worst_pit_m"] if r["worst_pit_m"] is not None else math.inf)

        value, link = "—", "—"
        if known:
            best = max(known, key=margin)
            value = f"{margin(best):.3f}"
            link = f'[{best["replay"]}]({best["url"]})'
        text.append(f"| {driver} | {len(entries)} | {len(valid)} | "
                    f"{sum(r['outcome'] == 'inside' for r in valid)} | {value} | {link} |")
    text += ["", "Each row uses the public samples in their original order and units. Only the existing "
             "thinning, seam correction and submission rounding are applied. The program checks the chords "
             "at intervals no longer than 1 m, including the closing chord. Outside lengths use the sign at "
             "the beginning of each interval. Near ambiguous pit edges the common-corridor estimate is "
             "reported separately in the [full CSV](survey.csv).", "",
             "A polygon outside the paint can still yield a supported wheel. Conversely a polygon entirely "
             "inside can produce an exit. Only measured wheel evidence from the fixed game controls can "
             "establish eligibility. Comparisons among these original cars do not establish driver skill."]
    (out / "survey.md").write_text("\n".join(text) + "\n", encoding="utf-8", newline="\n")
    print(dict(counts))


def run(root, download):
    inventory = root / "input-audit.json"
    manifest = root / "samples.json"
    original = bench.read(manifest)
    audit = bench.read(inventory)
    if audit["manifest_sha256"] != bench.digest(manifest.read_bytes()):
        raise ValueError("The original manifest has changed")
    course = track.load_track()
    if not course.sections:
        raise ValueError("Install the calibrated Interlagos track")
    out = root / "board-survey"
    out.mkdir(exist_ok=True)
    spec = out / "plan.json"
    stamp = bench.read(spec)["created_utc"] if spec.exists() else bench.timestamp()
    campaign.freeze(spec, dict(version=VERSION, created_utc=stamp, rule=RULE, step_m=STEP,
                               inventory_sha256=bench.digest(inventory.read_bytes()),
                               manifest_sha256=audit["manifest_sha256"],
                               ids=[r["replay"] for r in audit["inventory"]]))
    inputs = {e["replay_id"]: e for e in original["samples"] if "replay_id" in e}
    seen, rows = {}, []
    for item in audit["inventory"]:
        num = item["replay"]
        old = inputs.get(num)
        path = Path(old["input"]) if old else out / "inputs" / f"replay-{num}.beamlap"
        row = dict(rank=item["rank"], replay=num, driver=item["driver"], car=item["car"],
                   human_time=item["time"], url=f"{samples.SITE}/replay/{num}",
                   in_original_cohort=bool(old and old["eligible"]))
        if not path.exists():
            if not download:
                raise ValueError(f"Missing replay {num}. Use --download to retrieve public samples")
            detail = samples.replay(num, path)
            if detail["driver"]["name"] != row["driver"]:
                raise ValueError(f"Different driver on replay {num}")
        if old and old["input_sha256"] != bench.digest(path.read_bytes()):
            raise ValueError(f"Input mismatch for {num}")
        assess(row, path, course, seen)
        rows.append(row)
        print(f'{num} {row["outcome"]}', flush=True)
    campaign.freeze(out / "inputs.json", dict(rows=rows))
    report(rows, out)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path("experiments"))
    parser.add_argument("--download", action="store_true", help="retrieve missing public replays by inventory ID")
    opts = parser.parse_args()
    run(opts.root, opts.download)
