"""Identify available acceleration and controller lag from primary screening telemetry."""
import argparse
import bisect
import math
import statistics
from collections import defaultdict
from dataclasses import asdict, replace
from pathlib import Path

from . import bench, campaign, confirmation, evidence, explore, horizon, power, profile, rollout, scout

VERSION = "interlagos-primary-drive-1"
G = 9.81  # m/s²
WINDOW = 0.225  # s across a local kinetic energy measurement
STRIDE = 0.105  # s minimum distance between measurement starts
MAX_LAG = 0.23  # s, minimum stable-gear history
LAGS = (0., 0.035, 0.07, 0.10, 0.14, 0.18, 0.22)  # s between pedal and response
LOW = 0.60  # minimum fraction of applied throttle for estimating drive
SPEED_LIMIT = 49.25  # m/s, omit limiter contact
TOLERANCE = 0.28  # m/s² robust regression transition
STEP = 2.0  # m/s per speed interval
SMOOTH = 12.0  # endpoint-equivalent observations penalizing second differences
PRIORS = 4.0  # equivalent observations per original speed knot
LATERAL = 0.90  # g planning lateral acceleration
REGIONS = {2:(13., 23.), 3:(15., 31.), 4:(19., 41.), 5:(23., 51.)}  # m/s in gear
LEARN = ("power", "loss", "rise", "fall", "response", "braking", "shift", "look")
ROUNDS = 3  # coordinate-descent sweeps
PROBES = tuple(f"scout-{i:02d}" for i in range(1, scout.PROBES+1))


def signal(t, path, times, key):
    j = bisect.bisect_right(times, t)
    if not 0 < j < len(path):
        raise ValueError("Incomplete pedal history")
    f = (t-times[j-1])/(times[j]-times[j-1])
    return path[j-1][key]*(1-f)+path[j][key]*f


def windows(path):
    """Estimate drive at many steady-gear windows including second gear below full throttle."""
    times = [p["t"] for p in path]
    start = times[0]+MAX_LAG+0.001
    for i, p in enumerate(path):
        t = p["t"]
        if t < start:
            continue
        gear = p["gear"]
        j = bisect.bisect_left(times, t+WINDOW)
        if gear not in REGIONS or j+1>=len(path):
            continue
        early = bisect.bisect_right(times, t-MAX_LAG)-1
        if early<0 or any(r["gear"]!=gear or r["clutch"]>0.035 or r["brake"]>0.02 or r["v"]>SPEED_LIMIT
                          for r in path[early:j+1]):
            continue
        end = path[j]
        dt = end["t"]-t
        if dt > WINDOW+0.06 or dt <= 0.:
            continue
        speed = (p["v"]+end["v"])/2
        distance = speed*dt
        drive = (end["v"]-p["v"])/dt+G*(end["z"]-p["z"])/distance
        lat = statistics.mean((r["gLat"]/LATERAL)**2 for r in path[i:j+1])
        pedals = tuple(sum(signal(t+dt*r-lag, path, times, "throttle") for r in (0., .25, .50, .75, .99999))/5.
                       for lag in LAGS)
        if min(pedals)<LOW or not 1.0<speed<SPEED_LIMIT:
            continue
        start = t+STRIDE
        yield gear, speed, drive, lat, pedals


def records(root, cases):
    data = defaultdict(list)
    by_dir = {}
    for c in cases:
        folder = c["work"]
        if folder not in by_dir:
            by_dir[folder] = {r["id"]:r for r in evidence.records(root/folder)
                              if r["stage"]=="search" and evidence.eligible(r)}
        row = by_dir[folder][c["id"]]
        if c["telemetry_sha256"] != evidence.rolling(row)["sha256"]:
            raise ValueError("Mismatched primary telemetry")
        for gear, *w in windows(profile.measured(root/folder, row)["path"]):
            data[gear].append(w)
    return data


def solve(a, b):
    """A small regularized positive definite normal system, one per gear."""
    x = b.copy()
    for i, row in enumerate(a):
        if row[i] <= 0:
            raise ValueError("Singular drive calibration")
        for j in range(i+1, len(a)):
            f = a[j][i]/row[i]
            x[j] -= f*x[i]
            for k in range(i+1, len(a)):
                a[j][k] -= f*row[k]
    for i in range(len(x)-1, -1, -1):
        x[i] = (x[i]-sum(a[i][j]*x[j] for j in range(i+1, len(x))))/a[i][i]
    return x


def weights(grid, speed):
    j = max(1, min(len(grid)-1, bisect.bisect_left(grid, speed)))
    f = max(0., min(1., (speed-grid[j-1])/(grid[j]-grid[j-1])))
    return [(j-1, 1.-f), (j, f)]


def linear(values, row):
    return sum(values[j]*w for j, w in row)


def objective(samples, gear, prior, lag):
    """Fit a full-throttle map with local partial-pedal slope and lateral loss."""
    lo, hi = REGIONS[gear]
    grid = [lo+STEP*i for i in range(round((hi-lo)/STEP)+1)]
    n = len(grid)
    initial = [prior.lookup(gear, speed, 0.) for speed in grid]
    # The last coefficients approximate drive lost to throttle and cornering.
    initial += [statistics.mean(initial), 0.30]
    xy = [(weights(grid, v)+[(n, pedals[lag]-1.), (n+1, -lat)], accel)
          for v, accel, lat, pedals in samples]
    if not xy:
        raise ValueError(f"No usable drive observations in gear {gear}")
    state = initial
    for step in range(5):
        h = [[0.]*(n+2) for _ in state]
        rhs = [0.]*len(h)

        def add(row, y, w):
            for i, a in row:
                rhs[i] += w*a*y
                for j, b in row:
                    h[i][j] += w*a*b

        for i, coeff in enumerate(initial):
            add([(i, 1.)], coeff, PRIORS if i<n else 12.)
        for i in range(1, n-1):
            add([(i-1, 1.), (i, -2.), (i+1, 1.)], 0., SMOOTH)
        for row, y in xy:
            error = abs(linear(state, row)-y)
            add(row, y, 1. if not step or error <= TOLERANCE else TOLERANCE/error)
        state = solve([v.copy() for v in h], rhs)
        if state[-1] < 0.:
            # Keep lateral loading from creating drive in sparsely sampled gears.
            state = solve([v[:-1] for v in h[:-1]], rhs[:-1])+[0.]
    errors = [abs(linear(state, row)-y) for row,y in xy]
    return dict(count=len(xy), median=statistics.median(errors), mae=statistics.mean(errors),
                axis=[list(x) for x in zip(grid, state[:n], strict=True)], pedal=state[n], lateral=state[n+1])


def calibrate(data, prior):
    options = []
    for i, seconds in enumerate(LAGS):
        by_gear = {str(gear):objective(data[gear], gear, prior, i) for gear in REGIONS}
        cost = statistics.mean(m["mae"] for m in by_gear.values())
        options.append(dict(delay_s=seconds, gears=by_gear, cost=cost))
    chosen = min(options, key=lambda x:x["cost"])
    return options, chosen


def engine(chosen):
    axes = {int(g):row["axis"] for g,row in chosen["gears"].items()}
    if set(axes)!=set(REGIONS) or any(not 0.0<v<8. for a in axes.values() for _,v in a):
        raise ValueError("Invalid measured acceleration table")
    return power.Engine(axes)


def train(root):
    old, ref, cases = horizon.training(root)
    observations = records(root, cases)
    print("Steady-gear windows", {k:len(v) for k,v in observations.items()})
    options, chosen = calibrate(observations, old)
    print("Estimated pedal lag", chosen["delay_s"], "s")
    fitted = engine(chosen)
    settings = horizon.load(root)
    log = dict(version=VERSION, reference=ref, sha256=horizon.sources(), steps=[],
               delay_fit=options, selected_engine=chosen)
    with horizon.binary() as exe:
        original = rollout.predict(exe, old, [settings], cases, rollout.ERROR)[0]
        log["previous"] = rollout.stats(cases, original)
        for turn in range(ROUNDS):
            before = settings
            for key in LEARN:
                trial = [replace(settings, **{key:v}) for v in horizon.SCENARIOS[key]]
                menu = list(dict.fromkeys([settings]+trial))
                results = rollout.predict(exe, fitted, menu, cases, rollout.ERROR)
                errors = [rollout.stats(cases, r) for r in results]
                idx = min(range(len(menu)), key=lambda j:errors[j]["cost"])
                log["steps"].append(dict(round=turn, parameter=key, selected=idx,
                                         choices=[getattr(s,key) for s in menu], costs=errors))
                settings = menu[idx]
            print("Round", turn+1, errors[idx])
            if settings == before:
                break
        final = rollout.predict(exe, fitted, [settings], cases, rollout.ERROR)[0]
    log.update(selected=asdict(settings), fit=rollout.report(cases, final))
    print("Final", settings)
    campaign.freeze(root/explore.NAME/"offline"/"drive-fit.json", log)
    return log


def load(root):
    data = bench.read(root/explore.NAME/"offline"/"drive-fit.json")
    if data["version"] != VERSION or data["sha256"] != horizon.sources():
        raise ValueError("Check drive model and moving-window solver")
    return engine(data["selected_engine"]), horizon.Settings(**data["selected"])


def check(root, wave):
    work = root/explore.NAME
    names = [s["line"] for i in range(1, wave+1) for s in
             bench.read(work/"waves"/f"{i:03d}.json")["scripts"]]
    old, ref, cases = horizon.training(root,names)
    fitted, settings = load(root)
    with horizon.binary() as exe:
        initial = rollout.predict(exe, old, [horizon.load(root)], cases, rollout.ERROR)[0]
        updated = rollout.predict(exe, fitted, [settings], cases, rollout.ERROR)[0]
    for label, results in (("original", initial), ("measured", updated)):
        print(label, rollout.stats(cases, results))
    campaign.freeze(work/"offline"/f"drive-check-{wave:03d}.json",
                    dict(reference=ref, version=VERSION, previous=rollout.report(cases,initial),
                         updated=rollout.report(cases,updated)))


def predict(root):
    work = root/explore.NAME
    files = [work/"lines"/(p+".json") for p in PROBES]
    examples = [dict(route=horizon.route(bench.read(f)["path"])) for f in files]
    motor, settings = load(root)
    old = rollout.springs.source_data(root)[-1]
    with horizon.binary() as exe:
        first = rollout.predict(exe, old, [horizon.load(root)], examples)[0]
        new = rollout.predict(exe, motor, [settings], examples)[0]
    forecasts = []
    for name,p,a,b in zip(PROBES,files,first,new,strict=True):
        forecasts.append(dict(name=name, file_sha256=bench.digest(p.read_bytes()),
                              previous_s=a["estimated_s"], fitted_s=b["estimated_s"]))
        print(name, round(a["estimated_s"],3), round(b["estimated_s"],3))
    campaign.freeze(work/"offline"/"drive-forecasts.json",
                    dict(version=VERSION, calibration_sha256=bench.digest((work/"offline"/"drive-fit.json").read_bytes()),
                         forecasts=forecasts))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=explore.DEFAULT.parent)
    parser.add_argument("action", choices=("fit", "check", "predict"))
    parser.add_argument("--wave", type=int, default=8)
    opts = parser.parse_args()
    if opts.action == "fit":
        train(opts.root)
    elif opts.action == "check":
        check(opts.root, opts.wave)
    else:
        predict(opts.root)
