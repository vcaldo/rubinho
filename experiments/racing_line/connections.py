"""Join measured primary screens at matched headings and verify the submitted connectors."""
import argparse
import bisect
import math
from dataclasses import asdict, dataclass
from pathlib import Path

from bench import ai as ai_lap
from . import approach, blend, campaign, diagnose, direct, explore, generate, geometry as geo
from . import kerb, profile, rollout, solver, springs

VERSION = "interlagos-primary-connect-2"
DEFAULT_GATES = (890, 1860, 2540, 3110, 4160)  # m along the common reference
CUSHION = 14  # m before and after each transition requiring evidence from both parents
SUPPORT = 0.065  # m of translated measured overlap
SCHEDULES = (
    (90, 50, 42, 64, 86), (122, 74, 65, 92, 82), (74, 48, 37, 71, 66),
    (110, 53, 68, 46, 77), (76, 80, 57, 57, 99),
)
A = "shoulder-opening"
B = "shoulder-early"
C = "shoulder-radius"
D = "shoulder-inset"
P = "polish-protected"
TRIALS = {
    "join-mid": (P, A, A, P, A),
    "join-climb": (P, A, B, P, A),
    "join-short": (P, A, P, P, A),
    "join-inset": (P, D, A, P, A),
    "join-radius": (P, C, A, P, A),
    "join-wide": (P, A, C, P, C),
    "join-first": (P, A, A, P, D),
    "join-flow": (P, A, B, P, D),
    "join-safe": (P, D, P, P, D),
    "join-apex": (P, D, D, P, D),
    "join-drive": (P, C, C, P, D),
}


@dataclass
class Source:
    curve: blend.Curve
    footprint: approach.Footprint
    measured: profile.Profile
    data: dict


def parents(manifest, tag, names):
    _, work = explore.setup(manifest, tag)
    cases = {}
    for key in sorted(set(names)):
        folder = manifest.parent / "primary-polish" if key == P else work
        source, course, engine, points, path, data = approach.context(manifest, folder, key)
        if not data["eligible"]:
            raise ValueError(f"{key} needs an eligible measured search")
        cases[key] = Source(blend.Curve(course, points), approach.Footprint(course, points, path),
                            profile.Profile(course, path), data)
    return source, course, engine, cases


def join(cases, assignment, gates, widths):
    if (len(assignment) != len(gates) or len(widths) != len(gates) or len(set(assignment)) < 2
            or sorted(set(gates)) != list(gates)):
        raise ValueError("Check connector gates and inputs")
    previous = cases[assignment[-1]].curve
    points, joins, pos = [], [], 0
    for i, gate in enumerate(gates):
        if assignment[i] == assignment[i-1]:
            continue
        new = cases[assignment[i]].curve
        gap = blend.transition(previous, new, gate, widths[i])
        if gap.left < pos:
            raise ValueError("Overlapping transitions")
        points.extend(previous.points[pos:gap.left+1])
        points.extend(gap.inside)
        joins.append(dict(start_m=gap.start_m, end_m=gap.end_m, before=assignment[i-1], after=assignment[i]))
        previous, pos = new, gap.right
    points.extend(previous.points[pos:])
    return points, joins


def verify(course, cases, assignment, gates, points, joins):
    target = profile.Profile(course, points)
    worst = (math.inf, None, None)
    for name in sorted(set(assignment)):
        active = [(j["start_m"] - CUSHION, j["end_m"] + CUSHION) for j in joins if name in (j["before"], j["after"])]
        for row, ceiling in cases[name].footprint.bounds:
            if assignment[bisect.bisect_right(gates, row.s)-1] != name and not any(a <= row.s <= b for a, b in active):
                continue
            worst = min(worst, (ceiling - row.side * approach.intersection(target, row), row.s, name))
    if not math.isfinite(worst[0]) or worst[0] < SUPPORT:
        raise ValueError(f"Projected support {worst[0]:.4f} m at {worst[1]} m")
    return worst


def observed(cases, assignment, gates, length):
    clocks, speeds = [], []
    for i, key in enumerate(assignment):
        case = cases[key]
        samples = sorted(case.measured.samples, key=lambda p: p["t"])
        deltas = diagnose.durations([(p["s"], p["t"]) for p in samples], length,
                                    case.data["rolling_s"], gates)
        clocks.append(deltas[i])
        speeds.append(case.measured.at(gates[i])["v"] - cases[assignment[i-1]].measured.at(gates[i])["v"])
    return dict(times_s=clocks, sum_s=sum(clocks), entry_deltas_mps=speeds)


def build(manifest, tag, names):
    _, work = explore.setup(manifest, tag)
    source, course, engine, cases = parents(manifest, tag, [k for name in names for k in TRIALS[name]])
    original = ai_lap.load_lap(source)[1]
    settings = rollout.load(manifest.parent)
    gates = DEFAULT_GATES
    with rollout.binary() as exe:
        for name in names:
            keys = TRIALS[name]
            obs = observed(cases, keys, gates, course.length)
            log = dict(version=VERSION, parents=[cases[k].data for k in keys], gates=list(gates), observed=obs,
                       rollout=asdict(settings), proposals=[], selected=None)
            best = None
            for widths in SCHEDULES:
                item = dict(widths=list(widths))
                log["proposals"].append(item)
                try:
                    path, joins = join(cases, keys, gates, widths)
                    low, station, parent = verify(course, cases, keys, gates, path, joins)
                    ds = geo.distances(list(map(geo.xy, path)))[-1]
                    data = kerb.line_data(source, original, path, course, solver.Recipe(spacing=ds/len(path)), low, station)
                    raw = direct.forecast(path, engine)
                    relaxed = springs.compare(path, engine)
                    trace = rollout.predict(exe, engine, [settings], [dict(route=rollout.route(path, engine))])[0][0]
                    cost = 0.25 * raw.score_s + 0.25 * relaxed["estimated_s"] + 0.5 * trace["estimated_s"]
                    item.update(joins=joins, low_m=low, at_m=station, parent=parent, cost=cost,
                                direct=asdict(raw), relaxed=relaxed, model=trace)
                    if best is None or cost < log["selected"]["cost"]:
                        log["selected"] = item
                        best = data
                except (ValueError, ai_lap.McpError) as error:
                    item["rejected"] = str(error)
            campaign.freeze(work / "offline" / (name + ".json"), log)
            if best is not None:
                best["connection"] = dict(version=VERSION, parents=log["parents"], choice=log["selected"])
                generate.save(work / "lines" / (name + ".json"), best)
                print(f"{name} split sum {obs['sum_s']:.3f}, model {log['selected']['model']['estimated_s']:.3f}")
            else:
                print(name, "declined", [p.get("rejected") for p in log["proposals"]])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", type=Path, default=explore.DEFAULT)
    parser.add_argument("--tag", default=explore.SERIES)
    parser.add_argument("names", nargs="+", choices=TRIALS)
    args = parser.parse_args()
    build(args.manifest, args.tag, args.names)
