"""Rebuild per-attempt evidence from saved files and compare independent starts."""
import math
import statistics

from shared import telemetry
from shared import catalog
from . import bench, limits

MIN_RUNS = 3  # independent starts per line
TARGET = 0.90  # maximum candidate/base median ratio for the 10% goal
TARGET_LABEL = f"{100 * (1 - TARGET):.0f}%"


def partial_lap(path, number, start):
    trace = bench.read(path)
    points = [telemetry.sample(p, trace[0]["t"], i == 0) for i, p in enumerate(trace)]
    return dict(level=bench.LEVEL, path=points, lap=number, start=start,
                info=dict(time_s=points[-1]["t"],
                          distance_m=round(sum(map(telemetry.distance, points, points[1:])), 2)))


def imported_reference(attempt, meta):
    """Re-audit an unchanged original attempt under the new workspace's policy."""
    manifest_path = attempt / "reference-import.json"
    if not manifest_path.exists():
        return meta
    manifest = bench.read(manifest_path)
    original = attempt / "original-protocol.json"
    updated = attempt / "reference-protocol.json"
    original_spec, updated_spec = bench.read(original), bench.read(updated)
    if (meta["status"] != "finished" or meta["stage"] != "reference"
            or meta["line"] not in ("base", "seam")
            or bench.digest((attempt / "attempt.json").read_bytes()) != manifest["attempt_sha256"]
            or bench.digest(original.read_bytes()) != meta["protocol_sha256"]
            or dict(original_spec, contact_policy=updated_spec.get("contact_policy"),
                    reference_policy=updated_spec.get("reference_policy")) != updated_spec):
        raise ValueError(f"Invalid imported reference evidence at {attempt.name}")
    return dict(meta, protocol_sha256=bench.digest(updated.read_bytes()),
                contact_policy=updated_spec["contact_policy"], reference_policy=updated_spec["reference_policy"],
                reference_target=True, imported_reference=manifest)


def summarize(attempt, track):
    """Keep exits on every measured segment, including interrupted attempts."""
    meta = imported_reference(attempt, bench.read(attempt / "attempt.json"))
    record = dict(meta)
    policy = meta.get("contact_policy")
    placement = meta.get("outlap", {})
    short = placement.get("mode") == "short"
    starts = ["rolling"] if short else ["standing", "rolling"]
    approach = attempt / "approach.json"
    if "summary" in meta:
        original = bench.read(attempt / meta["summary"])
        expected = bench.settings(placement["requested_m"] if short else None)
        if meta["line"] == "seam":
            expected["smooth_seam"] = True
        if (original["label"] != meta["id"] or original["settings"] != expected
                or original.get("outlap") != meta.get("outlap")):
            raise ValueError(f"Summary does not match attempt {attempt.name}")
        if short:
            approach = attempt / original["approach"]
        if placement:
            record["entry"] = original["entry"]
        files = [attempt / f for f in original["telemetry"]]
        record.update({k: original[k] for k in (
            "laps_s", "rolling_lap_s", "top_speed_kmh", "damage", "launch", "gearbox",
            "route_length_m", "script_points", "lap_file")})
        record["target_sha256"] = bench.digest((attempt / original["target"]).read_bytes())
    else:
        state = meta.get("state", {})
        times = [round(t, 3) for t in (state.get("laps") or [])]
        if state.get("entry"):
            record["entry"] = state["entry"]
        record.update(laps_s=times, rolling_lap_s=times[-1] if len(times) == len(starts) else None,
                      top_speed_kmh=round(state["topSpeed"] * 3.6, 1) if "topSpeed" in state else None,
                      damage=state.get("damage"))
        files = sorted((p for p in attempt.iterdir() if p.name.startswith("lap_") and p.name.endswith(".json")),
                       key=lambda p: p.name)
    record["laps"] = []
    for path in files:
        lap = catalog.read_lap(path)
        if lap["source"] != "ai" or lap["clock"] != "simulation":
            raise ValueError("Measured AI simulation telemetry is required")
        if lap["start"] == "rolling" and record.get("entry"):
            if any(abs(lap["path"][0][k] - record["entry"][k]) > .000051 for k in "xyzv"):
                raise ValueError("Entry and rolling start disagree")
        result = limits.audit(track, lap, policy=policy)
        result["sha256"] = bench.digest(path.read_bytes())
        record["laps"].append(result)
    if approach.exists():
        segment = partial_lap(approach, None, "approach")
        audit = limits.audit(track, segment, partial=True, policy=policy)
        audit["sha256"] = bench.digest(approach.read_bytes())
        record["approach"] = audit
        if record.get("entry") and any(abs(segment["path"][-1][k] - record["entry"][k]) > .000051
                                       for k in "xyzv"):
            raise ValueError("Approach and entry disagree")
    if (attempt / "partial.json").exists():
        partial = partial_lap(attempt / "partial.json", len(files) + 1, starts[len(files)])
        record["partial"] = limits.audit(track, partial, partial=True, policy=policy)
    if record["status"] == "finished":
        if ([lap["start"] for lap in record["laps"]] != starts
                or (short and ("approach" not in record or not record.get("entry")))
                or record["gearbox"] != "realistic" or len(record["laps_s"]) != len(starts)
                or record["rolling_lap_s"] != record["laps_s"][-1]
                or any(abs(lap["time_s"] - reported) > 0.000501
                       for lap, reported in zip(record["laps"], record["laps_s"]))):
            raise ValueError(f"Inconsistent measurements at {attempt.name}")
    return record


def index(directory, track):
    """Reconcile the raw journal, including older attempts made before a process died."""
    runs = directory / "runs"
    runs.mkdir(exist_ok=True)
    for path in sorted(directory.glob("raw/*/attempt.json")):
        target = runs / (path.parent.name + ".json")
        stamp = max(p.stat().st_mtime_ns for p in (path, path.parent / "reference-import.json",
                    path.parent / "original-protocol.json", path.parent / "reference-protocol.json") if p.exists())
        if not target.exists() or stamp > target.stat().st_mtime_ns:
            record = summarize(path.parent, track)
            telemetry.write_json(target, record)
            print(describe(record), flush=True)
    return records(directory)


def records(directory):
    protocol_hash = bench.digest((directory / "protocol.json").read_bytes())
    spec = bench.read(directory / "protocol.json")
    distance = spec.get("settings", {}).get("short_start_m")
    rows = []
    for path in sorted(directory.glob("runs/*.json")):
        row = bench.read(path)
        if (row["protocol_sha256"] != protocol_hash or path.stem != row["id"]
                or row.get("contact_policy") != spec.get("contact_policy")
                or row.get("reference_policy") != spec.get("reference_policy")
                or row.get("outlap", {}).get("requested_m") != distance
                or row.get("outlap", {}).get("mode", "full") != spec.get("start_mode", "full")):
            raise ValueError(f"Inconsistent journal at {path.name}")
        rows.append(row)
    return rows


def rolling(row):
    """The final measured rolling cut is the result. Partial attempts may have none."""
    return next((lap for lap in reversed(row["laps"]) if lap.get("start") == "rolling"), {})


def standing(row):
    return next((lap for lap in row["laps"] if lap.get("start") == "standing"), {})


def completed_rolling(row):
    """Require one complete timed rolling result per independent start."""
    expected = 1 if row.get("outlap", {}).get("mode") == "short" else 2
    return (row["status"] == "finished" and len(row["laps"]) == expected
            and row["laps"][-1].get("start") == "rolling"
            and row["rolling_lap_s"] is not None and math.isfinite(row["rolling_lap_s"])
            and row["rolling_lap_s"] > 0)


def reference_limit_exception(row):
    """Retain a complete original-line time despite track-limit events."""
    if (row.get("reference_policy") != bench.REFERENCE_POLICY
            or row.get("reference_target") is not True
            or not bench.reference_stage(row["stage"])
            or row["line"] not in ("base", "seam") or not completed_rolling(row)):
        return False
    lap = rolling(row)
    reasons = set(lap.get("reasons", ()))
    return not lap["valid"] and bool(reasons) and reasons <= {"exit", "unresolved"}


def eligible(row):
    if not completed_rolling(row):
        return False
    return rolling(row)["valid"] or reference_limit_exception(row)


def describe(row):
    text = f"{row['id']} {row['stage']} {row['line']} {row['laps_s']}"
    if row["status"] != "finished":
        return f"{text} {row['status']} {row.get('error', '')}"
    lap = rolling(row)
    if reference_limit_exception(row):
        outcome = "reference accepted with track-limit events: " + ", ".join(lap["reasons"])
    elif eligible(row):
        outcome = "eligible with warnings: " + ", ".join(lap["warnings"]) if lap.get("warnings") else "clean"
    else:
        outcome = ", ".join(lap["reasons"])
    return (f"{text} {outcome}, min support {lap['min_support_m']} m"
            f" at {lap['min_support_at_m']} m, damage {row['damage']}")


def times(rows, line):
    return [r["rolling_lap_s"] for r in rows if r["line"] == line and eligible(r)]


def compare(base, candidate):
    a, b = statistics.median(base), statistics.median(candidate)
    return dict(base_s=a, candidate_s=b, gain_pct=100 * (a - b) / a,
                threshold_s=TARGET * a, met=b <= TARGET * a)


def check_series(rows):
    if len({r["id"] for r in rows}) != len(rows):
        raise ValueError("Each start must be independent")
    if len({(r["protocol_sha256"], r.get("outlap", {}).get("requested_m")) for r in rows}) > 1:
        raise ValueError("Mixed protocols")
    for line in {r["line"] for r in rows}:
        if len({r["script_sha256"] for r in rows if r["line"] == line}) > 1:
            raise ValueError(f"Geometry changed for {line}")


def reference(rows):
    check_series(rows)
    series = [r for r in rows if r["stage"] == "reference"]
    line = series[0]["line"] if series else "seam"
    values = times(series, line)
    if len(values) < MIN_RUNS:
        raise ValueError("Measure three eligible independent base runs first")
    if line not in ("base", "seam") or any(r["line"] != line for r in series) or rows[:len(series)] != series:
        raise ValueError("A single reference geometry must precede all candidates")
    median = statistics.median(values)
    result = dict(line=line, ids=[r["id"] for r in series], clean_s=values, median_s=median,
                  threshold_s=TARGET * median)
    if any(r.get("reference_policy") == bench.REFERENCE_POLICY for r in series):
        result.update(reference_policy=bench.REFERENCE_POLICY,
                      reference_with_limits=sum(reference_limit_exception(r) for r in series))
    return result


def control(rows):
    """Keep the original reference immutable. Qualify seam-only runs separately."""
    raw = reference(rows)
    series = [r for r in rows if r["stage"] == "seam-control"]
    if not series:
        return dict(line=raw["line"], median_s=raw["median_s"], threshold_s=TARGET * raw["median_s"])
    if raw["line"] != "base":
        raise ValueError("A seam comparison needs an unmodified reference")
    clean = times(series, "seam")
    if len(clean) < MIN_RUNS or any(r["line"] != "seam" for r in series):
        raise ValueError("Finish the seam-only control with three clean independent starts")
    original = raw["clean_s"]
    delta = raw["median_s"] - statistics.median(clean)
    spread = max(max(group) - min(group) for group in (original, clean))
    # Practical repeatability criterion fixed before observing the seam-only times.
    adopt = max(clean) < min(original) and delta > spread
    median = statistics.median(clean) if adopt else raw["median_s"]
    return dict(line="seam" if adopt else "base", median_s=median, threshold_s=TARGET * median,
                original_median_s=raw["median_s"], seam_median_s=statistics.median(clean),
                seam_clean_s=clean, seam_ids=[r["id"] for r in series],
                seam_gain_s=round(delta, 6), seam_gain_pct=100 * delta / raw["median_s"],
                largest_range_s=round(spread, 6), adopted=adopt)


def validation(rows, line, stage):
    """Include all attempts in order. Never substitute search runs or the initial base."""
    base = control(rows)["line"]
    series = [r for r in rows if r["stage"] == stage]
    if not stage.startswith("validation-") or line in ("base", "seam"):
        raise ValueError("Choose a validation series and a candidate")
    if any(r["line"] != (line if i % 2 else base) for i, r in enumerate(series)):
        raise ValueError("Validation must alternate base and candidate")
    a, b = times(series, base), times(series, line)
    result = dict(line=line, base=base, stage=stage, ids=[r["id"] for r in series], base_clean_s=a,
                  candidate_clean_s=b, confirmed=False)
    if any(r.get("reference_policy") == bench.REFERENCE_POLICY for r in rows):
        result.update(reference_policy=bench.REFERENCE_POLICY,
                      base_with_track_limits=sum(reference_limit_exception(r) for r in series))
    if min(len(a), len(b)) >= MIN_RUNS and len(series) % 2 == 0:
        result.update(confirmed=True, **compare(a, b))
    return result
