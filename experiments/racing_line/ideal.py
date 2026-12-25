"""Separate ideal time and simulated driver response without sending a speed profile."""
import argparse
from dataclasses import replace
from pathlib import Path

from bench import ai as ai_lap
from . import approach, campaign, explore, geometry as geo, headroom, pace, preview, profile
from . import response, rollout, solver, widen

# g lateral, g longitudinal, power multiplier, speed response, wheel reserve in m and extended bound.
PILOT = (
    (0.90, 0.90, 1.08, 0.33, 0.20, False), (0.90, 0.90, 1.08, 0.20, 0.20, False),
    (0.90, 0.90, 1.08, 0.0, 0.20, False), (0.90, 0.99, 1.08, 0.0, 0.20, False),
    (0.90, 0.99, 1.08, 0.0, 0.20, True), (0.95, 0.99, 1.08, 0.0, 0.20, True),
    (0.95, 0.99, 1.08, 0.25, 0.20, False), (1.0, 1.0, 1.09, 0.25, 0.21, False),
    (1.0, 1.08, 1.12, 0.25, 0.20, True), (0.88, 0.9, 1.02, 0.37, 0.45, False),
)


def solution(rows, feedback, first, settings):
    lateral, brake, power, head, reserve, wide = settings
    target = widen.corridor(rows, feedback, widen.Option(support=reserve, scatter=0.4))
    if wide:
        target = [replace(row, right=row.right-1-solver.EDGE[row.outside_right],
                          left=row.left+1+solver.EDGE[row.outside_left]) if not row.pit else row for row in rows]
    recipe = solver.Recipe(reserve=0.0)
    model = headroom.Model(target, first, recipe, pace.Pace(lateral, brake, power, 0.45), head)
    state = model.optimize(model.initial(solver.smooth(target, first, recipe)))
    path = model.line(state)
    xyz = [dict(x=p.real, y=p.imag, z=row.height) for p, row in zip(path, target, strict=True)]
    xyz[0] = {k: first[k] for k in ("x", "y", "z", "dir", "up")}
    return model, state, xyz


def evaluate(manifest):
    root = manifest.parent
    source, course, engine, points, path, parent = approach.context(manifest, root / widen.STUDY, widen.PARENT)
    real = profile.Profile(course, path)
    original = ai_lap.load_lap(source)[1]
    rows = geo.corridor(original, course)
    feedback = response.tracking(rows, profile.Profile(course, points), real)
    fitted = rollout.load(root)
    cases = []
    with rollout.binary() as exe:
        for inputs in PILOT:
            model, state, xyz = solution(rows, feedback, original["path"][0], inputs)
            curve = preview.Curve(xyz, engine, course, real)
            points = curve.sample(0.91, 0.28)
            raw = rollout.route(points, engine)
            simulated = rollout.predict(exe, engine, [fitted], [dict(route=raw)], rollout.TRACE)[0][0]
            outline = approach.worst_outline(course, points)
            ideal = model.evaluate(state, 0)[1]
            record = dict(settings=list(inputs), ideal_s=ideal, estimated_s=simulated["estimated_s"],
                          length_m=curve.grid[-1], margin_m=outline[0], location_m=outline[1],
                          status="Offline sensitivity only. No target is exported to the game.")
            print("Ideal %.4f, controller %.4f, clearance %.3f" % (ideal, simulated["estimated_s"], outline[0]))
            cases.append(record)
    campaign.freeze(root / explore.NAME / "ideal-pilot.json",
                    dict(parent=parent, purpose="Sensitivity study. No eligibility or physical bound.", cases=cases))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", type=Path, default=explore.DEFAULT)
    evaluate(parser.parse_args().manifest)
