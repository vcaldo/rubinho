"""Evaluate the moving-window approximation using the same fixed power calibration."""
import argparse
import contextlib
import subprocess
import tempfile
from dataclasses import asdict, dataclass, replace
from pathlib import Path

from . import bench, campaign, confirmation, explore, rollout

VERSION = "interlagos-horizon-1"
SOURCE = Path(__file__).with_suffix(".rs")
SWEEPS = 2  # coordinate sweeps
SCENARIOS = {  # menu of offline sensitivity values per setting
    "fps": (24, 30, 32, 35, 40, 50, 60),
    "width": (0.25, 0.30, 0.35, 0.37, 0.39, 0.43),
    "feedback": (0.0, 0.5, 1., 1.5, 2., 3., 4.),
    "threshold": (0.965, 0.99, 1.0, 1.01, 1.025),
    "look": (0., 0.5, 1., 1.5, 1.9, 2.3, 2.75, 3.),
    "fall": (0.04, 0.07, 0.10, 0.14, 0.18),
    "rise": (0.05, 0.12, 0.16, 0.21, 0.25, 0.30),
    "response": (0.235, 0.25, 0.28, 0.31, 0.35, 0.38, 0.42),
    "power": (0.955, 0.97, 0.98, 0.99, 1., 1.01, 1.02, 1.04, 1.07),
    "braking": (0.91, 0.94, 0.96, 0.99, 1.02, 1.05, 1.10),
    "shift": (0.12, 0.14, 0.16, 0.18, 0.20, 0.22, 0.24),
    "loss": (0.02, 0.04, 0.06, 0.08, 0.10, 0.12, 0.16),
}


@dataclass(frozen=True)
class Settings:
    # Preserve the 15-scalar interface of rollout.predict and its physical units.
    fps: int = 30  # Hz of the offline simulation
    reserved: int = 0  # unused slot
    width: float = 0.37  # m of motion during planner relaxation
    threshold: float = 1.0  # multiplier on the dynamic split distance
    feedback: float = 2.0  # per-second weight on transverse error
    prior: float = 0.0  # fraction of a parent tracking offset
    grip: float = 0.90  # g planning coefficient
    power: float = 0.98  # factor on the measured engine table
    response: float = 0.31  # fractional speed error with full requested acceleration
    rise: float = 0.25  # s effective delay for rising request
    fall: float = 0.04  # s for falling request
    braking: float = 0.92  # g maximum deceleration
    loss: float = 0.12  # fraction of drive lost at high lateral demand
    shift: float = 0.14  # s of equivalent interrupted acceleration per upshift
    look: float = 1.0  # m between the driver reference and the observed point


@contextlib.contextmanager
def binary(test=False):
    # Reuse the fixed model's vector operations, IO and acceleration limits without modifying it.
    base = rollout.SOURCE.read_text(encoding="utf-8")
    main = base[:base.index("fn forecast(")] + SOURCE.read_text(encoding="utf-8") + "\n" + base[base.index("fn read_all()"):]
    with tempfile.TemporaryDirectory() as tmp:
        file = Path(tmp) / "controller.rs"
        file.write_text("#![allow(dead_code)]\n"+main, encoding="utf-8")
        with rollout.binary(file, test) as exe:
            yield exe


def route(points, bias=None):
    if bias is None:
        bias = [0.]*len(points)
    return [v for p, d in zip(points, bias, strict=True) for v in (p["x"], p["y"], p["z"], d)]


def sources():
    return {f.name: bench.digest(f.read_bytes()) for f in (SOURCE, rollout.SOURCE, Path(__file__))}


def training(root, names=()):
    engine, ref, cases = rollout.examples(root, [explore.NAME] if names else confirmation.STUDIES, names)
    if names and {c["line"] for c in cases} != set(names):
        raise ValueError("Check completed primary screens")
    for case in cases:
        for i in range(3, len(case["route"]), 4):
            case["route"][i] = 0.
    return engine, ref, cases


def fit(root):
    engine, ref, cases = training(root)
    settings = Settings()
    log = dict(version=VERSION, reference=ref, sha256=sources(), steps=[])
    with binary() as exe:
        initial = rollout.predict(exe, engine, [settings], cases, rollout.ERROR)[0]
        log["initial"] = rollout.report(cases, initial)
        print("Initial", rollout.stats(cases, initial))
        for turn in range(SWEEPS):
            before = settings
            for key, values in SCENARIOS.items():
                options = list(dict.fromkeys([settings] + [replace(settings, **{key: v}) for v in values]))
                results = rollout.predict(exe, engine, options, cases, rollout.ERROR)
                scores = [rollout.stats(cases, r) for r in results]
                idx = min(range(len(options)), key=lambda j: scores[j]["cost"])
                settings = options[idx]
                log["steps"].append(dict(round=turn, key=key, choices=[getattr(s, key) for s in options],
                                         scores=scores, selected=idx))
                print("Pass", turn, key, getattr(settings, key), scores[idx]["cost"])
            if before == settings:
                break
        final = rollout.predict(exe, engine, [settings], cases, rollout.ERROR)[0]
    print("Final", settings, rollout.stats(cases, final))
    log.update(selected=asdict(settings), fit=rollout.report(cases, final))
    campaign.freeze(root / explore.NAME / "offline" / "horizon-fit.json", log)
    return log


def load(root):
    data = bench.read(root / explore.NAME / "offline" / "horizon-fit.json")
    if data["version"] != VERSION or data["sha256"] != sources():
        raise ValueError("Unexpected moving-window model version")
    return Settings(**data["selected"])


def check(root, wave):
    work = root / explore.NAME
    if wave <= 0:
        raise ValueError("Select a completed adaptive wave")
    names = [s["line"] for i in range(1, wave+1) for s in
             bench.read(work / "waves" / f"{i:03d}.json")["scripts"]]
    engine, ref, cases = training(root, names)
    with binary() as exe:
        settings = load(root)
        results = rollout.predict(exe, engine, [settings], cases, rollout.ERROR)[0]
    print(rollout.stats(cases, results))
    out = rollout.report(cases, results)
    for c in out["measurements"]:
        print(c["line"], c["time_s"], c["estimated_s"], c["speed_mae"])
    campaign.freeze(work / "offline" / f"horizon-check-{wave:03d}.json",
                    dict(reference=ref, version=VERSION, settings=asdict(settings), report=out))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=explore.DEFAULT.parent)
    parser.add_argument("action", choices=("fit", "check", "test"))
    parser.add_argument("--wave", type=int, default=5)
    args = parser.parse_args()
    if args.action == "test":
        with binary(test=True) as tests:
            subprocess.run([str(tests)], check=True)
    elif args.action == "fit":
        fit(args.root)
    else:
        check(args.root, args.wave)
