"""Attribute a candidate's optimistic auxiliary clock to offline model assumptions."""
import argparse
import math
from dataclasses import asdict, replace
from pathlib import Path

from . import approach, campaign, chord, explore, horizon, kerb, relay, rollout

RECIPE = "chord-brake"


class Trace(chord.Model):
    """Retain the final solution for diagnostics. Never place either speed in the exported path."""

    def line(self, state):
        self.last = state
        return super().line(state)


def times(path, speeds):
    total = [0.]
    for i, v in enumerate(speeds):
        j = (i+1)%len(path)
        total.append(total[-1]+0.5*abs(path[j]-path[i])*(1/v+1/speeds[j]))
    return total


def clock(trace):
    return [p[0] for p in trace["samples"]]+[trace["estimated_s"]]


def sectors(t, bounds):
    return [(t[b]-t[a])%t[-1] for a, b in zip(bounds, bounds[1:]+bounds[:1])]


def inspect(manifest, tag):
    _, work = explore.setup(manifest, tag)
    spec = chord.DESIGNS[RECIPE]
    _, course, motor, points, path, source = approach.context(manifest, work, spec.parent)
    if not source["eligible"]:
        raise ValueError("Check source eligibility")
    fp = approach.Footprint(course, points, path)
    fp.course = kerb.Target(course)
    cfg = horizon.load(manifest.parent)
    model = Trace(chord.corridor(course, points, fp, spec, cfg), points[0], spec)
    line, _ = model.solve()
    speed = [math.sqrt(2*model.car.a*model.last[j+1]) for j in model.order]
    raw = chord.export(points, line, 1.)
    opt, _, _, corrections = fp.protect(raw, spec.grace, 0.)
    stations = [course.locate(p["x"], p["y"])[1] for p in points]
    gates = [min(range(len(points)), key=lambda i: abs(stations[i]-s)) for s in relay.GATES]
    reference = times(line, speed)
    by_gate = sectors(reference, gates)
    result = dict(line=RECIPE, design=asdict(spec), parent=source, corrections=corrections,
                  gates_m=[stations[i] for i in gates], ideal_s=reference[-1], local_s=by_gate, cases=[])
    settings = dict(fitted=cfg, response=replace(cfg, response=spec.response, braking=spec.braking),
                    power=replace(cfg, power=1.15, loss=0.1, shift=0.09), relaxation=replace(cfg, width=0.),
                    placement=replace(cfg, look=0.), delay=replace(cfg, rise=.025, fall=.015),
                    split=replace(cfg, threshold=2.))
    with horizon.binary() as exe:
        controls = [dict(route=horizon.route(p)) for p in (points, raw, opt)]
        predictions = rollout.predict(exe, motor, list(settings.values()), controls, rollout.TRACE)
    for (name, value), (parent, plain, test) in zip(settings.items(), predictions, strict=True):
        deltas = [a-b for a, b in zip(sectors(clock(test), gates), by_gate, strict=True)]
        result["cases"].append(dict(name=name, settings=asdict(value), original_s=parent["estimated_s"],
                                    raw_s=plain["estimated_s"], corrected_s=test["estimated_s"],
                                    residual_s=deltas))
        print(name, round(test["estimated_s"], 3), round(test["estimated_s"]-reference[-1], 3))
    campaign.freeze(work/"offline"/"chord-sensitivity.json", result)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", type=Path, default=explore.DEFAULT)
    parser.add_argument("--tag", default=explore.SERIES)
    args = parser.parse_args()
    inspect(args.manifest, args.tag)
