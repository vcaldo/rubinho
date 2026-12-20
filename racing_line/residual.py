"""Correct sector clocks from the primary search with local kernel regression."""
import argparse
import bisect
import math
import statistics
from dataclasses import asdict, dataclass
from pathlib import Path

from . import archive, bench, brake_fit, campaign, explore, horizon, relay, rollout, stride

VERSION = "interlagos-primary-residual-1"
STEP = 7.5  # m between feature samples in the reference coordinate
LEFT = 38.  # m context before timing interval
RIGHT = 24.  # m beyond end gate
SCALE = (0.45, 0.45, 3.2, 0.70, 0.34, 3., 0.25, 1.)  # m, m, m, m/s, m/s, m/s, demand, m/s
FAMILIES = {  # relative kernel weights by feature
    "positions": (1., 1., 0.5, 0., 0., 0., 0., 0.),
    "controller": (0., 0., 0., 1., 1., 0.2, 0.6, 0.6),
    "mixed": (1., 1., 0.45, 1., 0.65, 0.25, 0.4, 0.35),
    "speed": (0.15, 0.25, 0., 1., 0.25, 0., 0., 0.),
}
LENGTHS = (0.28, 0.75, 1.8, 4.)  # feature-space correlation lengths
NUGGETS = (0.005, 0.04, 0.24, 1.)  # diagonal regularization as a fraction of kernel variance
SLOPES = (0., .35, .70, 1.)  # fraction of prior time variation retained
PROBES = brake_fit.PROBES + tuple(stride.STOPPING)  # fixed, precomputed scripts
WEIGHTS = (.5, .3, .2)  # weights of the three offline scenarios


def dot(a, b):
    # sumprod is optional on Python versions before 3.12.
    if hasattr(math, "sumprod"):
        return math.sumprod(a, b)
    return sum(x*y for x,y in zip(a,b,strict=True))


def solve_factor(matrix):
    """L with L L' = K + nugget I. Also form L inverse for the small training set."""
    n = len(matrix)
    lower = []
    inv = []
    for i, row in enumerate(matrix):
        v = []
        for j in range(i):
            v.append((row[j]-dot(v,lower[j][:-1]))/lower[j][-1])
        diag = row[i]-dot(v,v)
        if diag <= 0.:
            raise ValueError("Non-positive kernel pivot")
        d = math.sqrt(diag)
        lower.append(v+[d])
        inverse = [0.]*i
        for a,b in zip(v,inv,strict=True):
            for j,u in enumerate(b):
                inverse[j] -= a*u/d
        inv.append(inverse+[1./d])
    if n < 2:
        raise ValueError("Kernel needs multiple training cases")
    return inv


class Factor:
    def __init__(self, matrix):
        self.inv = solve_factor(matrix)
        unit = self.alpha([1.]*len(matrix))
        total = sum(unit)
        self.mean = [u/total for u in unit]
        self.leverage = [sum(a[i]**2 for a in self.inv[i:])-u*u/total for i,u in enumerate(unit)]

    def alpha(self, y):
        projected = [dot(row,y[:len(row)]) for row in self.inv]
        a = [0.]*len(y)
        for coeff,row in zip(projected,self.inv,strict=True):
            for i,b in enumerate(row):
                a[i] += coeff*b
        return a

    def fit(self, target):
        b = dot(self.mean,target)
        alpha = self.alpha([y-b for y in target])
        # Exact leave-one-out errors, accounting for the fitted constant.
        loo = [-a/h for a,h in zip(alpha,self.leverage,strict=True)]
        return dict(offset=b,coefficients=alpha),loo


def kernel(distances, family, length):
    pattern = FAMILIES[family]
    squared = dot(distances,pattern)/sum(pattern)
    r = math.sqrt(3*max(0.,squared))/length
    return (1.+r)*math.exp(-r)


@dataclass
class Interval:
    fields: list
    prior: float
    central: float

    def __post_init__(self):
        self.norms = [dot(t,t) for t in self.fields]

    def distance(self, other):
        return [(a+b-2*dot(x,y))/len(x) for a,b,x,y in
                zip(self.norms,other.norms,self.fields,other.fields,strict=True)]


def fields(course, route, predictions):
    """Interpolate shape and simulated speeds. No signal from this measured lap enters the features."""
    n = len(route)//4
    if n < 4 or any(len(p["samples"])!=n for p in predictions):
        raise ValueError("Check projected geometry")
    grid = []
    for i in range(n):
        x,y = route[4*i:4*i+2]
        found = course.locate(x,y)
        if found is None:
            raise ValueError("Missing position")
        grid.append((found[1], i))
    # Tiny projection reversals near a pit branch lie away from the timing sections.
    grid.sort()
    stations = [s for s,_ in grid]
    gates = brake_fit.map_to_gates(stations)
    clocks = []
    for p in predictions:
        reordered = dict(p,samples=[p["samples"][idx] for _,idx in grid])
        clocks.append(brake_fit.clock(reordered,gates))

    def sample(s):
        s %= course.length
        j = bisect.bisect_right(stations,s)
        a,i = grid[j-1]
        b,k = grid[j%n]
        d = (b-a)%course.length
        f = ((s-a)%course.length)/d
        g = 1.-f
        x,y = (g*route[4*i+z]+f*route[4*k+z] for z in range(2))
        speeds = []
        for p in predictions:
            speeds.append(g*p["samples"][i][1]+f*p["samples"][k][1])
        a,b = predictions[0]["samples"][i],predictions[0]["samples"][k]
        target = min(55.,g*a[2]+f*b[2])
        demand = min(1.3, max(-1.3, (g*a[3]+f*b[3])*speeds[0]**2/(.9*9.81)))
        return (x,y,d,speeds[0],max(speeds)-min(speeds),target,demand,min(6.,target-speeds[0]))

    out = []
    for j,(a,b) in enumerate(zip(relay.GATES,relay.GATES[1:]+relay.GATES[:1])):
        length = (b-a)%course.length+LEFT+RIGHT
        count = int(math.ceil(length/STEP))
        rows = [sample(a-LEFT+i*length/count) for i in range(count+1)]
        channels = [[value/z for value in feature] for feature,z in zip(zip(*rows),SCALE,strict=True)]
        out.append(Interval(channels,dot([c[j] for c in clocks],WEIGHTS),clocks[0][j]))
    return out


def represent(exe, motor, scenarios, course, cases):
    runs = rollout.predict(exe,motor,scenarios,cases,rollout.TRACE)
    return [fields(course,c["route"],list(sets)) for c,sets in zip(cases,zip(*runs,strict=True),strict=True)]


def error_summary(errors):
    """Keep both summed and uncompensated per-sector errors."""
    lap = [sum(row) for row in errors]
    mae = statistics.mean(abs(v) for v in lap)
    bias = statistics.mean(lap)
    sector = [statistics.mean(abs(v) for v in col) for col in zip(*errors,strict=True)]
    return dict(mae_s=mae,bias_s=bias,by_sector_s=sector,sum_s=sum(sector),loss_s=sum(sector)+.6*mae)


def evaluate(truth, predicted):
    return error_summary([[a-b for a,b in zip(p,r,strict=True)]
                          for r,p in zip(truth,predicted,strict=True)])


def fit(cases, features, verbose=True):
    n = len(cases)
    real = [c["actual"] for c in cases]
    priors = [[f.prior for f in row] for row in features]
    central = [[f.central for f in row] for row in features]
    means = [statistics.mean(b-a for a,b in zip(p,r,strict=True))
             for p,r in zip(zip(*priors),zip(*real),strict=True)]
    previous = evaluate(real,central)
    blend = evaluate(real,priors)
    if verbose:
        print("Central", round(previous["mae_s"],4),round(previous["sum_s"],4))
        print("Blend", round(blend["mae_s"],4),round(blend["sum_s"],4))
    distances = []
    for column in zip(*features,strict=True):
        distances.append([[f.distance(g) for g in column] for f in column])
    grid = []
    winner = None
    for family in FAMILIES:
        for length in LENGTHS:
            matrices = [[[kernel(dist,family,length) for dist in row] for row in sector]
                        for sector in distances]
            for nugget in NUGGETS:
                factors = [Factor([[v+nugget*(i==j) for j,v in enumerate(row)]
                                   for i,row in enumerate(m)]) for m in matrices]
                for slope in SLOPES:
                    pairs = [k.fit([b-slope*a for a,b in zip(p,r,strict=True)])
                             for k,p,r in zip(factors,zip(*priors),zip(*real),strict=True)]
                    error = [list(row) for row in zip(*(loo for _,loo in pairs),strict=True)]
                    metrics = error_summary(error)
                    specification = dict(family=family,length=length,nugget=nugget,slope=slope)
                    grid.append(dict(settings=specification,**metrics))
                    if winner is None or metrics["loss_s"] < winner["metrics"]["loss_s"]:
                        winner = dict(settings=specification,metrics=metrics,values=[a for a,_ in pairs],
                                      cross_errors=error)
        if verbose:
            print("After",family,winner["settings"],round(winner["metrics"]["mae_s"],4),
                  round(winner["metrics"]["sum_s"],4))
    return dict(n=n,central=previous,blend=blend,offsets=means,grid=grid,selected=winner)


class Estimator:
    def __init__(self, examples, result):
        self.rows = list(zip(*examples,strict=True))
        self.base = result["offsets"]
        winner = result["selected"]
        self.settings = winner["settings"]
        self.fit = winner["values"]

    def predict(self, features):
        out = []
        closest = []
        for row,model,x in zip(self.rows,self.fit,features,strict=True):
            params = self.settings
            k = [kernel(x.distance(t),params["family"],params["length"]) for t in row]
            closest.append(max(k))
            out.append(params["slope"]*x.prior+model["offset"]+dot(k,model["coefficients"]))
        return dict(local=out,nearness=closest,blend=[f.prior for f in features],
                    central=[f.central for f in features],
                    shifted=[m+f.prior for m,f in zip(self.base,features,strict=True)])


def train(root, last):
    data = root/explore.NAME/"offline"
    course = archive.calibration(root/"interlagos")
    engine,scenarios = stride.settings(root, "stop-base")
    cases = brake_fit.dataset(root,last=last)
    print("Training on",len(cases),"eligible primary screens")
    with horizon.binary() as exe:
        features = represent(exe,engine,scenarios,course,cases)
    result = fit(cases,features)
    info = [dict(id=c["id"],line=c["line"],script=c["script_sha256"],rolling=c["telemetry_sha256"],
                 actual=c["actual"]) for c in cases]
    result.update(version=VERSION,last=last,inputs=info,training=[[asdict(r) for r in x] for x in features],
                  calibration=bench.digest((data/"brake-fit.json").read_bytes()),
                  scenarios=[asdict(c) for c in scenarios])
    campaign.freeze(data/f"residual-fit-{last:03d}.json",result)


def load(root,last=brake_fit.LAST):
    data = root/explore.NAME/"offline"
    result = bench.read(data/f"residual-fit-{last:03d}.json")
    if result["version"] != VERSION or result["calibration"] != bench.digest((data/"brake-fit.json").read_bytes()):
        raise ValueError("Check local residual model")
    engine,scenarios = stride.settings(root, "stop-base")
    if [asdict(c) for c in scenarios] != result["scenarios"]:
        raise ValueError("Check local scenarios")
    training = [[Interval(**r) for r in x] for x in result["training"]]
    return engine,scenarios,Estimator(training,result)


def estimate(root,training,cases):
    course = archive.calibration(root/"interlagos")
    motor,scenarios,model = load(root,training)
    with horizon.binary() as exe:
        rows = represent(exe,motor,scenarios,course,cases)
    return [model.predict(row) for row in rows]


def check(root,training,first,last):
    if first <= training or last < first:
        raise ValueError("Check wave order")
    cases = brake_fit.dataset(root,(),first,last)
    forecasts = estimate(root,training,cases)
    truth = [c["actual"] for c in cases]
    results = {}
    for key in ("central","blend","shifted","local"):
        summary = evaluate(truth,[r[key] for r in forecasts])
        results[key] = summary
        print(key,"MAE",round(summary["mae_s"],4),"bias",round(summary["bias_s"],4),
              "sum of individual MAEs",round(summary["sum_s"],4))
    output = [dict(id=c["id"],line=c["line"],actual=c["actual"],script=c["script_sha256"],
                   rolling=c["telemetry_sha256"],**y) for c,y in zip(cases,forecasts,strict=True)]
    campaign.freeze(root/explore.NAME/"offline"/f"residual-{training:03d}-{first:03d}-{last:03d}.json",
                    dict(version=VERSION,training=training,first=first,last=last,metrics=results,cases=output))


def advance(root,training):
    files = [root/explore.NAME/"lines"/(p+".json") for p in PROBES]
    examples = [dict(route=horizon.route(bench.read(f)["path"])) for f in files]
    forecasts = estimate(root,training,examples)
    output = []
    for name,file,y in zip(PROBES,files,forecasts,strict=True):
        output.append(dict(name=name,file_sha256=bench.digest(file.read_bytes()),**y))
        print(name,*[round(sum(y[k]),3) for k in ("central","blend","shifted","local")],
              round(min(y["nearness"]),3))
    data = root/explore.NAME/"offline"
    campaign.freeze(data/f"residual-forecasts-{training:03d}.json",
                    dict(version=VERSION,training=training,model_sha256=bench.digest(
                         (data/f"residual-fit-{training:03d}.json").read_bytes()),forecasts=output))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root",type=Path,default=explore.DEFAULT.parent)
    parser.add_argument("action",choices=("fit","predict","check"))
    parser.add_argument("--training",type=int,default=brake_fit.LAST)
    parser.add_argument("--first",type=int,default=9)
    parser.add_argument("--last",type=int,default=10)
    args = parser.parse_args()
    if args.action == "fit":
        train(args.root,args.training)
    elif args.action == "check":
        check(args.root,args.training,args.first,args.last)
    else:
        advance(args.root,args.training)
