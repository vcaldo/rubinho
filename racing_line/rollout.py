"""Calibrate an optional offline controller approximation on primary search laps only."""
import argparse
import contextlib
import os
import statistics
import subprocess
import tempfile
from dataclasses import asdict, astuple, dataclass, replace
from pathlib import Path

from . import archive, bench, campaign, confirmation, explore, geometry as geo
from . import evidence, headroom, preview, profile, springs

VERSION = "interlagos-rollout-1"
SOURCE = Path(__file__).with_name("forecast.rs")
PROBES = ("interval-pair", "interval-long", "shoulder-opening", "shoulder-early", "shoulder-inset", "shoulder-radius")
ROUNDS = 3  # coordinate sweeps
WEIGHT = 0.45  # s per m/s of mean absolute speed error
TRACE = 1  # return one row of timing and speed data per original point
ERROR = 2  # return speed error summaries against observed primary search speeds


@dataclass(frozen=True)
class Settings:
    pre: int = 16  # path relaxation iterations
    post: int = 8  # relaxation iterations after the estimated split
    radius: float = 0.35  # m maximum lateral relaxation
    split: float = 1.0  # multiplier on estimated split threshold
    spread: float = 1.6  # m of curvature averaging on either side
    preview: float = 1.0  # fraction of the longer turn stencil
    friction: float = 0.90  # g planning coefficient
    power: float = 1.0  # fraction of the reference engine table
    response: float = 0.31  # fractional speed error needed for full demand
    delay: float = 0.17  # s on a rising reference
    lag: float = 0.10  # s on a falling reference
    brake: float = 0.98  # g maximum braking
    drag: float = 0.08  # fraction of drive lost at high lateral demand
    shift: float = 0.20  # s of equivalent drive interruption
    look: float = 1.8  # m ahead on the speed curve


VALUES = {
    "pre": (2, 5, 9, 12, 16, 24, 40, 70, 120, 200),
    "post": (0, 3, 5, 8, 15, 25, 50),
    "split": (0.96, 0.98, 0.99, 1.0, 1.015, 1.035),
    "spread": (0.0, 0.6, 1.2, 1.6, 2.2, 3.0),
    "preview": (0.5, 0.7, 0.85, 1.0),
    "look": (-1.0, 0.0, 1.0, 1.8, 2.4, 3.2, 4.0),
    "lag": (0.04, 0.07, 0.10, 0.14, 0.18),
    "delay": (0.05, 0.10, 0.13, 0.17, 0.20, 0.25),
    "response": (0.20, 0.235, 0.25, 0.28, 0.31, 0.35, 0.38, 0.42),
    "power": (0.96, 0.98, 0.99, 1.0, 1.01, 1.02, 1.04, 1.06),
    "brake": (0.92, 0.95, 0.98, 1.01, 1.04, 1.10),
    "shift": (0.14, 0.16, 0.18, 0.20, 0.22, 0.24),
    "drag": (0.02, 0.04, 0.06, 0.08, 0.10, 0.12, 0.15),
    "radius": (0.26, 0.32, 0.35, 0.39, 0.43),
}


@contextlib.contextmanager
def binary(source=SOURCE, test=False):
    """Compile our local model to a temporary directory. There are no external crates."""
    with tempfile.TemporaryDirectory() as tmp:
        exe = Path(tmp) / ("model.exe" if os.name == "nt" else "model")
        args = ["rustc", "--edition=2021", "-O", str(source), "-o", str(exe)]
        if test:
            args.append("--test")
        subprocess.run(args, check=True)
        yield exe


def table(engine):
    return [engine.lookup(g, v, 0.0) for g in range(6) for v in range(61)]


def route(points, engine):
    """The fourth column is a subdivision length obtained from an offline forecast."""
    grid = geo.distances(list(map(geo.xy, points)))
    bounds = preview.limits(grid, headroom.predict(points, engine).speed)
    return [a for p, h in zip(points, bounds, strict=True) for a in (p["x"], p["y"], p["z"], h)]


def predict(exe, engine, settings, examples, mode=0):
    """Keep model arrays in the offline process, separate from the XYZ-only game interface."""
    if mode not in (0, TRACE, ERROR) or not settings or not examples:
        raise ValueError("Check settings, training data and prediction mode")
    raw = table(engine) + [mode, len(settings)] + [v for s in settings for v in astuple(s)]
    for ex in examples:
        n = len(ex["route"]) // 4
        if n <= 8 or n * 4 != len(ex["route"]) or mode == ERROR and n != len(ex["observed"]):
            raise ValueError("Inconsistent offline route")
        raw += [n] + ex["route"]
        if mode == ERROR:
            raw += ex["observed"]
    text = " ".join(map(str, raw))
    values = subprocess.check_output([str(exe)], text=True, input=text).splitlines()
    if len(values) != len(settings) * len(examples):
        raise ValueError("Incomplete forecasts")
    out = [[] for _ in settings]
    for i, line in enumerate(values):
        clock, count, *rest = map(float, line.split())
        result = dict(estimated_s=clock, knots=int(count))
        if mode == ERROR:
            result.update(speed_mae=rest[0], speed_bias=rest[1], speed_rms=rest[2])
        elif mode == TRACE:
            if len(rest) != len(examples[i // len(settings)]["route"]):
                raise ValueError("Invalid trace length")
            result["samples"] = [rest[j:j+4] for j in range(0, len(rest), 4)]
        out[i % len(settings)].append(result)
    return out


def examples(root, folders, probes=()):
    source, initial, calibration, engine = springs.source_data(root)
    course = archive.calibration(initial)
    cases = []
    for folder in folders:
        work = root / folder
        for row, points in springs.screens(work, source):
            if probes and row["line"] not in probes:
                continue
            actual = profile.Profile(course, profile.measured(work, row)["path"])
            cases.append(dict(id=row["id"], work=folder, line=row["line"], time_s=row["rolling_lap_s"],
                              script_sha256=row["script_sha256"], telemetry_sha256=evidence.rolling(row)["sha256"],
                              route=route(points, engine), observed=preview.measured_speed(course, points, actual),
                              static_s=headroom.predict(points, engine).time_s,
                              relaxed_s=springs.compare(points, engine)["estimated_s"]))
    return engine, calibration["id"], cases


def stats(cases, results):
    errors = [r["estimated_s"] - c["time_s"] for c, r in zip(cases, results, strict=True)]
    mae = statistics.mean(abs(v) for v in errors)
    speed = statistics.mean(r["speed_mae"] for r in results)
    return dict(cost=mae + WEIGHT * speed, mae_s=mae, bias_s=statistics.mean(errors), speed_mae=speed,
                speed_rms=statistics.mean(r["speed_rms"] for r in results))


def report(cases, results):
    out = stats(cases, results)
    out.update(static_mae_s=statistics.mean(abs(c["time_s"]-c["static_s"]) for c in cases),
               relaxed_mae_s=statistics.mean(abs(c["time_s"]-c["relaxed_s"]) for c in cases))
    out["measurements"] = [dict(**{k: v for k, v in c.items() if k not in ("observed", "route")}, **r)
                           for c, r in zip(cases, results, strict=True)]
    return out

def fit(root):
    engine, ref, cases = examples(root, confirmation.STUDIES)
    settings = Settings()
    log = dict(version=VERSION, reference=ref, source_sha256=bench.digest(SOURCE.read_bytes()),
               search_sha256=bench.digest(Path(__file__).read_bytes()), steps=[])
    with binary() as exe:
        initial = predict(exe, engine, [settings], cases, ERROR)[0]
        log["initial"] = stats(cases, initial)
        print("Initial", log["initial"])
        for turn in range(ROUNDS):
            before = settings
            for key, values in VALUES.items():
                options = list(dict.fromkeys([settings] + [replace(settings, **{key: v}) for v in values]))
                results = predict(exe, engine, options, cases, ERROR)
                scores = [stats(cases, r) for r in results]
                idx = min(range(len(options)), key=lambda j: scores[j]["cost"])
                settings = options[idx]
                log["steps"].append(dict(round=turn, key=key, choices=[getattr(s, key) for s in options],
                                         scores=scores, selected=idx))
            print("Fitted", turn, settings, scores[idx])
            if before == settings:
                break
        final = predict(exe, engine, [settings], cases, ERROR)[0]
    log.update(selected=asdict(settings), fit=report(cases, final))
    campaign.freeze(root / explore.NAME / "rollout-fit.json", log)
    return log


def load(root):
    data = bench.read(root / explore.NAME / "rollout-fit.json")
    if data["version"] != VERSION or data["source_sha256"] != bench.digest(SOURCE.read_bytes()):
        raise ValueError("Check controller model source")
    return Settings(**data["selected"])


def check(root):
    engine, ref, cases = examples(root, [explore.NAME], PROBES)
    if {c["line"] for c in cases} != set(PROBES):
        raise ValueError("Finish the six adaptive probes before scoring")
    settings = load(root)
    with binary() as exe:
        results = predict(exe, engine, [settings], cases, ERROR)[0]
    out = report(cases, results)
    print({k: v for k, v in out.items() if k != "measurements"})
    for c in out["measurements"]:
        print(c["line"], c["time_s"], c["estimated_s"], c["speed_mae"])
    campaign.freeze(root / explore.NAME / "rollout-check.json",
                    dict(reference=ref, version=VERSION, settings=asdict(settings), report=out))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=explore.DEFAULT.parent)
    parser.add_argument("action", choices=("fit", "check", "test"))
    args = parser.parse_args()
    if args.action == "test":
        with binary(test=True) as tests:
            subprocess.run([str(tests)], check=True)
    elif args.action == "fit":
        fit(args.root)
    else:
        check(args.root)
