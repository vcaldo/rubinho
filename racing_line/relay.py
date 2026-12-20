"""Recombine measured primary sectors after correcting the clock for entry and exit speeds."""
import argparse
import bisect
import math
from pathlib import Path

from dashboard.catalog import MAX_GAP
from . import bench, campaign, diagnose, evidence, explore, horizon, limits, profile, scout

VERSION = "interlagos-primary-relay-1"
GATES = (57., 452., 1110., 1775., 2155., 2575., 2818., 3075.)  # m along reference
FADE = 0.095  # inverse seconds of speed difference decay at full throttle
BRAKE = 8.  # inverse seconds during closed-loop braking
RESPONSE = 4*0.9*9.81  # m/s² slope of requested positive acceleration vs relative speed
SAFE = 0.170  # m desired supporting margin in the conservative variant


def price(path):
    """Propagate the remaining time saved by one additional m/s, at fixed road stations."""
    shadow = 0.
    result = [0.]*len(path)
    for _ in range(2):
        result[-1] = shadow
        for i in range(len(path)-2, -1, -1):
            p, q = path[i:i+2]
            dt = q["t"]-p["t"]
            v, w = p["v"], q["v"]
            if not (0 <= dt <= MAX_GAP and v > 1 and w > 1):
                raise ValueError("Check continuity on a moving rolling trace")
            # At full throttle the acceleration curve has a small local slope.
            # Near a desired speed the governor closes the gap much more quickly.
            rate = BRAKE if p["brake"] >= 0.1 else FADE if p["throttle"] >= 0.9 else RESPONSE/v
            retained = math.exp(-rate*dt)
            shadow = -math.expm1(-rate*dt)/(rate*v) + shadow*retained*v/w
            result[i] = shadow
    return result


def interpolate(a, b, values, n, gates):
    if not 0 < b-a < 20:
        return None
    j = bisect.bisect_right(gates, a)
    if j == len(gates) or gates[j] > b:
        return None
    f = (gates[j]-a)/(b-a)
    return j, [series[n]+f*(series[n+1]-series[n]) for series in values]


def report(course, path, gates=GATES):
    stations = [course.locate(p["x"], p["y"]) for p in path]
    duration = path[-1]["t"]
    seconds = diagnose.durations([(s, p["t"]) for (_, s), p in zip(stations, path, strict=True)],
                                 course.length, duration, gates)
    measurements = [dict(duration_s=t, minimum_m=math.inf, soft_s=0., brake_s=0., throttle_s=0.,
                         min_m_s=math.inf) for t in seconds]
    signals = [price(path), [p["v"] for p in path]]
    for i, ((index, s), p) in enumerate(zip(stations, path, strict=True)):
        k = bisect.bisect_right(gates, s)-1
        entry = measurements[k]
        contact, _, overlap, _, _ = limits.frame(course, p, index)
        if overlap is None:
            raise ValueError("Unsupported wheel evidence")
        entry["minimum_m"] = min(overlap, entry["minimum_m"])
        entry["min_m_s"] = min(entry["min_m_s"], p["v"])
        if i+1 == len(path):
            continue
        dt = path[i+1]["t"]-p["t"]
        entry["soft_s"] += dt*("soft" in contact)
        entry["brake_s"] += dt*(p["brake"] >= 0.1)
        entry["throttle_s"] += dt*(p["throttle"] >= 0.9)
        hit = interpolate(s, stations[i+1][1], signals, i, gates)
        if hit is not None and "credit" not in measurements[hit[0]]:
            j, (c, v) = hit
            measurements[j].update(credit=c, velocity=v)
    if not all("credit" in e and math.isfinite(e["minimum_m"]) for e in measurements):
        raise ValueError("Missing sector observations")
    return measurements


def adjust(entries, baseline):
    """Align the clocks to the same entry speed and charge each boundary exactly once."""
    adjustments = [ref["credit"]*(p["velocity"]-ref["velocity"])
                   for p, ref in zip(entries, baseline, strict=True)]
    for i, (entry, ref) in enumerate(zip(entries, baseline, strict=True)):
        raw = entry["duration_s"]-ref["duration_s"]
        entry.update(raw_s=raw, adjusted_s=raw+adjustments[i]-adjustments[(i+1) % len(entries)])


def cost(row, mode):
    if mode == "clock":
        return row["raw_s"]
    if mode == "transfer":
        return row["adjusted_s"]
    if mode == "blend":
        return 0.58*row["adjusted_s"]+0.18*row["raw_s"]+0.24*row["forecast_s"]
    if mode == "guard":
        return (row["minimum_m"] < SAFE or row["soft_s"] > 0., row["minimum_m"] < 0.095,
                row["adjusted_s"]+0.12*row["soft_s"]+max(0., SAFE-row["minimum_m"]))
    raise ValueError("Check relay selection")


def recommend(cases, mode):
    choices = []
    for j in range(len(GATES)):
        measured = [c for c in cases if "metrics" in c]
        best = min(measured, key=lambda x: (cost(x["metrics"][j], mode), x["line"]))
        choices.append(best["selections"][j])
    return choices


def check_run(study, bank, row, name):
    """A relay index must reconstruct the exact path that produced its split times."""
    data = bench.read(study.work / "lines" / (name+".json"))
    meta = data.get("sectors", {})
    if meta.get("version") != scout.VERSION or meta.get("parent") != study.info:
        raise ValueError("Unexpected local search parent")
    picks = meta["selections"]
    if any(type(j) is not int or not 0 <= j < scout.PROBES for j in picks):
        raise ValueError("Unexpected trial index")
    arcs = {s:study.decode(s, item["bank"][j]) for s, item, j in
            zip(study.spans, bank["sectors"], picks, strict=True)}
    if (scout.join(study.base.start.nodes, arcs) != data["path"] or row["script_sha256"] !=
            explore.fingerprint(study.work, name, study.source, study.course)["script_sha256"]):
        raise ValueError("Local search trial geometry changed")
    return picks


def collect(study, bank):
    names = [scout.PARENT]+[f"scout-{j:02d}" for j in range(1, scout.PROBES+1)]
    history = evidence.records(study.work)
    cases = []
    for name in names:
        rows = [r for r in history if r["stage"]=="search" and r["line"]==name]
        if len(rows) != 1:
            raise ValueError("Complete the sector screen before recombination")
        row, = rows
        picks = [None]*len(GATES) if name==scout.PARENT else check_run(study, bank, row, name)
        rec = dict(line=name, id=row["id"], eligible=evidence.eligible(row), selections=picks,
                   rolling_s=row.get("rolling_lap_s"))
        if rec["eligible"]:
            metrics = report(study.course, profile.measured(study.work, row)["path"])
            adjust(metrics, cases[0]["metrics"] if cases else metrics)
            for m, j, sector in zip(metrics, picks, bank["sectors"], strict=True):
                m["forecast_s"] = sector["bank"][j]["score_s"] if j is not None else 0.
            rec.update(metrics=metrics, rolling_sha256=evidence.rolling(row)["sha256"])
        cases.append(rec)
    return cases


def build(manifest, tag):
    study = scout.Study(manifest, tag)
    file = study.work / "offline" / "scout-library.json"
    bank = bench.read(file)
    if bank["parent"] != study.info or bank["version"] != scout.VERSION:
        raise ValueError("Check original sector library")
    cases = collect(study, bank)
    candidates, skipped = {}, {}
    for mode in ("clock", "transfer", "guard", "blend"):
        name = "relay-"+mode
        indices = recommend(cases, mode)
        duplicate = [r["line"] for r in cases if r["selections"]==indices]
        duplicate.extend(key for key, x in candidates.items() if x==indices)
        if duplicate:
            skipped[name] = dict(selections=indices, duplicate=duplicate[0])
        else:
            candidates[name] = indices
    report_path = study.work / "offline" / "relay-selection.json"
    campaign.freeze(report_path, dict(version=VERSION, library_sha256=bench.digest(file.read_bytes()),
                                      gates_m=list(GATES), cases=cases, selected=candidates, rejected=skipped))
    print(candidates)
    if candidates:
        with horizon.binary() as exe:
            study.drive_set(exe, bank, list(candidates.values()), list(candidates))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", type=Path, default=explore.DEFAULT)
    parser.add_argument("--tag", default=explore.SERIES)
    args = parser.parse_args()
    build(args.manifest, args.tag)
