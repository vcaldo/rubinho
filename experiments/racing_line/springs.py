"""Approximate how BeamNG relaxes and subdivides a geometric script before planning speed."""
import argparse
import statistics
from pathlib import Path

from . import bench, campaign, control, evidence, geometry as geo, headroom, power, preview, profile

VERSION = "interlagos-springs-1"
TRIALS = (0, 4, 16, 50, 145, 360)  # relaxation iterations on the entire loop
PRE_STEPS = 16  # iterations before subdividing long chords
POST_STEPS = 8  # iterations on expanded geometry
PARENT_LIMIT = 0.35  # m maximum lateral displacement from the submitted script
NEW_LIMIT = 0.10  # m maximum lateral correction after splitting
FORCE_LIMIT = 0.10  # m per synthetic planner iteration


def relax(points, steps, cap):
    """Use a fixed frame and equal iteration count. This omits the moving horizon."""
    if steps < 0 or cap < 0:
        raise ValueError("Check relaxation budget")
    if not steps:
        return points
    initial = current = list(map(geo.xy, points))
    normals = [1j * t for t in geo.tangents(initial)]
    offsets = [0.0] * len(points)
    previous = [0.0] * len(points)
    for _ in range(steps):
        tangent = [(q - p) / abs(q - p) for p, q in zip(current, current[1:] + current[:1])]
        changes = [t - tangent[i - 1] for i, t in enumerate(tangent)]
        forces = [v * abs(v) for v in changes]
        for i, (left, here, right) in enumerate(zip(forces[-1:] + forces[:-1], forces, forces[1:] + forces[:1])):
            delta = geo.dot(2 * here - left - right, normals[i])
            if delta * previous[i] < 0:
                delta = 0.0
            previous[i] = delta
            step = min(FORCE_LIMIT, max(-FORCE_LIMIT, delta))
            offsets[i] = min(cap, max(-cap, offsets[i] + step))
        current = [p + n * d for p, n, d in zip(initial, normals, offsets)]
    return [dict(p, x=q.real, y=q.imag) for p, q in zip(points, current)]


def subdivide(points, limits):
    if len(points) != len(limits) or min(limits) <= 0:
        raise ValueError("Each chord needs a positive length threshold")
    expanded = []
    for p, q, bound in zip(points, points[1:] + points[:1], limits, strict=True):
        expanded.append(p)
        if abs(geo.xy(q) - geo.xy(p)) > bound:
            expanded.append({k: (p[k] + q[k]) / 2 for k in "xyz"})
    return expanded


def internal(points, engine, steps=PRE_STEPS, split=True):
    adjusted = relax(points, steps, PARENT_LIMIT)
    if not split:
        return adjusted
    grid = geo.distances(list(map(geo.xy, adjusted)))
    limits = preview.limits(grid, headroom.predict(adjusted, engine).speed)
    adjusted = subdivide(adjusted, limits)
    if steps:
        adjusted = relax(adjusted, POST_STEPS, NEW_LIMIT)
    return adjusted


def compare(points, engine, steps=PRE_STEPS, split=True):
    estimated = internal(points, engine, steps, split)
    return dict(estimated_s=headroom.predict(estimated, engine).time_s, estimated_points=len(estimated))


def source_data(root):
    entry = next(r for r in bench.read(root / "samples.json")["samples"] if r["group"] == "primary")
    source = Path(entry["input"])
    initial = Path(entry["work"])
    if bench.digest(source.read_bytes()) != entry["input_sha256"]:
        raise ValueError("Primary recording changed")
    rows = [r for r in evidence.records(initial) if r["stage"] == "reference"]
    control.verify(initial, source, rows)
    calibration = profile.representative(rows, "seam")
    engine = power.Engine.from_lap(profile.measured(initial, calibration)["path"])
    return source, initial, calibration, engine


def screens(folder, source):
    rows = [r for r in evidence.records(folder) if r["stage"] in ("reference", "search")]
    control.verify(folder, source, rows)
    for row in rows:
        if row["stage"] == "search" and row["status"] == "finished":
            data = bench.read(folder / "lines" / (row["line"] + ".json"))
            yield row, data["path"]


def error_summary(errors):
    if not errors:
        raise ValueError("Need at least one measured screen")
    return dict(n=len(errors), mae_s=statistics.mean(map(abs, errors)),
                bias_s=statistics.mean(errors), max_error_s=max(map(abs, errors)))


def train(root):
    source, initial, calibration, engine = source_data(root)
    examples = []
    for folder in (initial, root / "response" / "primary", root / "primary-dev"):
        examples.extend(screens(folder, source))
    variants = []
    for steps in TRIALS:
        for split in (False, True):
            errors = [compare(p, engine, steps, split)["estimated_s"] - r["rolling_lap_s"] for r, p in examples]
            variants.append(dict(steps=steps, split=split, errors_s=errors, **error_summary(errors)))
    choice = min(variants, key=lambda r: r["mae_s"])
    if choice["steps"] != PRE_STEPS or not choice["split"]:
        raise ValueError("The fixed hypothesis disagrees with this training run")
    return dict(calibration_id=calibration["id"],
                examples=[dict(id=r["id"], script_sha256=r["script_sha256"], line=r["line"],
                               rolling_s=r["rolling_lap_s"]) for r, _ in examples],
                settings=variants, selected=choice)


def report(root, freeze=False, extras=()):
    work = root / "primary-preview"
    prior = work / "spring-prior.json"
    if freeze:
        if extras or (work / "protocol.json").exists() and not prior.exists():
            raise ValueError("Freeze the forecast before starting new measurements")
        training = train(root)
        print(f"Fit {training['selected']['n']} screens. Mean absolute error {training['selected']['mae_s']:.3f} s")
    else:
        training = bench.read(prior)["training"]
    source, _, calibration, engine = source_data(root)
    code = bench.digest(Path(__file__).read_bytes())
    common = dict(version=VERSION, code_sha256=code, vehicle_ai_sha256=preview.AI_SHA256,
                  source_sha256=bench.digest(source.read_bytes()), calibration_id=calibration["id"])
    if freeze:
        expected = []
        for candidate in bench.read(work / "preview-plan.json")["screens"]:
            path = work / "lines" / (candidate["line"] + ".json")
            if bench.digest(path.read_bytes()) != candidate["file_sha256"]:
                raise ValueError("Preview input changed")
            points = bench.read(path)["path"]
            expected.append(dict(line=candidate["line"], script_sha256=candidate["script_sha256"],
                                 original_s=headroom.predict(points, engine).time_s, **compare(points, engine)))
        stamp = bench.read(prior)["created_utc"] if prior.exists() else bench.timestamp()
        campaign.freeze(prior, dict(**common, created_utc=stamp, training=training, forecasts=expected))
        for r in expected:
            print(f"{r['line']}  original {r['original_s']:.3f}, revised {r['estimated_s']:.3f} s")
        return
    original = bench.read(prior)
    if any(original[k] != v for k, v in common.items()):
        raise ValueError("Check the original prediction inputs")
    projected = {r["line"]: r for r in original["forecasts"]}
    for folder in (work, *extras):
        outcomes = []
        for row, points in screens(folder, source):
            result = dict(line=row["line"], script_sha256=row["script_sha256"],
                          original_s=headroom.predict(points, engine).time_s, **compare(points, engine))
            if folder == work and projected.get(row["line"]) != result:
                raise ValueError("Forecast or preview input changed")
            outcomes.append(dict(**result, observed_s=row["rolling_lap_s"], eligible=evidence.eligible(row),
                                 id=row["id"]))
        if folder == work and {r["line"] for r in outcomes} != set(projected):
            raise ValueError("Complete the measurement of all forecast lines first")
        summary = {k: error_summary([r[k] - r["observed_s"] for r in outcomes])
                   for k in ("original_s", "estimated_s")}
        campaign.freeze(folder / "spring-errors.json",
                        dict(**common, forecast_frozen=folder == work, results=outcomes, summary=summary))
        print(f"{folder.name}  mean absolute error {summary['original_s']['mae_s']:.3f} s "
              f"before and {summary['estimated_s']['mae_s']:.3f} s after relaxation")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path("experiments"))
    parser.add_argument("--freeze", action="store_true")
    parser.add_argument("--extra", type=Path, action="append", default=[])
    args = parser.parse_args()
    report(args.root, args.freeze, args.extra)
