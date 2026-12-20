"""An offline control experiment on constant-radius turns under the primary calibration."""
import argparse
import math
import random
import statistics
from pathlib import Path

from . import campaign, explore, horizon, mesh, rollout, springs

VERSION = "interlagos-primary-circle-1"
RADII = (28, 48, 100, 147)  # m representative radii for this sensitivity check
PERIODS = (2, 3, 4, 5, 6)  # chords per repeated angular pattern
AMPLITUDES = (0., 0.07, 0.15, 0.28, 0.40, 0.50)  # m of radial movement
DRAWS = 260  # candidate patterns per period and radius
SEED = 741  # deterministic Python RNG
ACCEL = 0.9*9.81  # m/s² planning coefficient
MAX_LENGTH = 23.  # m before period rounding
MIN_LENGTH = 3.55  # m before period rounding


def example(radius, steps, offsets):
    """Use a second revolution to separate the stationary turn from the approach."""
    v = math.sqrt(ACCEL*radius)
    count = max(3, round(math.tau*radius/(sum(steps)*v*0.5)))
    angle = 0.
    points = []
    for _ in range(count):
        for d, r in zip(steps, offsets, strict=True):
            theta = angle/sum(steps)*math.tau/count
            points.append(dict(x=(radius+r)*math.cos(theta), y=(radius+r)*math.sin(theta), z=0.))
            angle += d
    length = sum(math.hypot(a["x"]-b["x"], a["y"]-b["y"]) for a, b in zip(points, points[1:]+points[:1]))
    return dict(route=horizon.route(points*2), n=len(points), length=length, speed=math.sqrt(length*ACCEL/math.tau))


def draws(radius, rng):
    h = 0.5*math.sqrt(ACCEL*radius)
    for period in PERIODS:
        for _ in range(DRAWS):
            steps = [rng.uniform(max(0.4, MIN_LENGTH/h), min(MAX_LENGTH/h, 1.35)) for _ in range(period)]
            amp = rng.choice(AMPLITUDES)
            yield steps, [rng.uniform(-amp, amp) for _ in range(period)]


def inspect(root):
    engine = springs.source_data(root)[-1]
    scenarios = mesh.simulations(horizon.load(root))
    rng = random.Random(SEED)
    log = dict(version=VERSION, seed=SEED, trials=[])
    with horizon.binary() as exe:
        for radius in RADII:
            inputs = list(draws(radius, rng))
            cases = [example(radius, *v) for v in inputs]
            result = rollout.predict(exe, engine, scenarios, cases, rollout.TRACE)
            trials = []
            for j, case in enumerate(cases):
                elapsed = [t[j]["estimated_s"]-t[j]["samples"][case["n"]][0] for t in result]
                ratios = [case["length"]/t/case["speed"] for t in elapsed]
                trials.append(dict(radius_m=radius, pattern=inputs[j][0], offsets_m=inputs[j][1],
                                   clock_s=elapsed, knots=case["n"], length_m=case["length"], ratios=ratios,
                                   mean_ratio=statistics.mean(ratios)))
            print(radius, len(trials), max(t["mean_ratio"] for t in trials), max(t["ratios"][0] for t in trials))
            log["trials"].extend(trials)
    campaign.freeze(root / explore.NAME / "offline" / "circle-screen.json", log)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=explore.DEFAULT.parent)
    inspect(parser.parse_args().root)
