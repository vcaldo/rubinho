"""Evaluate different counts of vertices within fixed sectors of one primary recording."""
import argparse
import bisect
import math
import random
from collections import Counter
from dataclasses import asdict, dataclass, replace
from pathlib import Path

from bench import ai as ai_lap
from . import approach, bench, brake_fit, campaign, density, drive_fit, explore, generate, geometry as geo
from . import horizon, kerb, mesh, preview, profile, rollout, scout, solver, spacing

VERSION = "interlagos-primary-stride-1"
V_STOP = "interlagos-primary-stride-2"
WIDTHS = (0.15, 0.28, 0.40, 0.56, 0.74, 1.2, 1.8, 2.6, 4.2)  # m chord sag sample
RATIOS = (0.94, 1.05, 1.20, 1.42, 1.60, 1.80, 1.91, 2.1, 2.4, 2.9, 3.8, 5.)  # approach fractions
MINIMUM = 3.35  # m lower bound on spacing prescribed before rounding
LONG = 68.  # m maximum chord spacing only for the offline sensitivity test
MAXIMUM = 23.8  # m maximum desired spacing before count and phase adjustment
GATE = 35.  # m of geometry reserved at the timing gate
BAND = 0.018  # m gap to the nominal support threshold during fine checks
SEED = 68731  # fixed start for all random choices


def shift(curve, s):
    p = geo.cubic(curve.grid, curve.xy, curve.tangent, s)
    return dict(x=round(p.real,3), y=round(p.imag,3), z=round(geo.interpolate(curve.grid,curve.z,s),3))


def lengths(curve, ratio, sag, limit):
    return [max(MINIMUM, min(limit, ratio*t, math.sqrt(8*sag/max(abs(k),1.e-6))))
            for t,k in zip(curve.bound,curve.curvature,strict=True)]


def sensitivity(manifest, tag):
    """Measure the behavior of very long chords offline before allowing a new search family."""
    root = manifest.parent
    _, work = explore.setup(manifest,tag)
    _, course, engine, points, path, source = approach.context(manifest, work, scout.PARENT)
    motor, setting = drive_fit.load(root)
    scenarios = mesh.simulations(setting)
    curve = preview.Curve(points,engine,course,profile.Profile(course,path))
    curve.tangent = density.derivatives(curve.xy)
    candidates = [(None,None,points)]
    for ratio in RATIOS:
        for sag in WIDTHS:
            grid = spacing.locations(curve.grid,lengths(curve,ratio,sag,LONG))
            candidates.append((ratio,sag,[points[0].copy()]+[shift(curve,s) for s in grid[1:]]))
    with horizon.binary() as exe:
        routes = [dict(route=horizon.route(p)) for _,_,p in candidates]
        forecasts = rollout.predict(exe,motor,scenarios,routes)
    parent = [r[0]["estimated_s"] for r in forecasts]
    log = dict(version=VERSION,parent=source,settings=[asdict(x) for x in scenarios],
               policy="Simulation only. No path exported.",trials=[])
    for j,(ratio,sag,pts) in enumerate(candidates):
        times = [r[j]["estimated_s"] for r in forecasts]
        log["trials"].append(dict(fraction=ratio,sag_m=sag,nodes=len(pts),times_s=times,
                                   cost_s=mesh.score(times,parent,0.25),
                                   planner_nodes=[r[j]["knots"] for r in forecasts]))
    for ratio in RATIOS:
        trials = [r for r in log["trials"] if r["fraction"]==ratio]
        print(ratio, round(min(r["cost_s"] for r in trials),3), round(max(r["cost_s"] for r in trials),3))
    campaign.freeze(work/"offline"/"stride-pilot.json",log)


@dataclass(frozen=True)
class Search:
    seed: int
    parent: str = "grip-flow"
    support: float = 0.145  # m desired projected overlap in the plan
    cap: float = 1.65  # m largest lateral move off the original spline
    force: float = 1.  # scale on lateral disturbances
    iterations: int = 72  # evolutionary rounds
    batch: int = 42  # samples per arc in one round
    hinge: float = 0.25  # weight on the worst predicted change
    fast: bool = True  # prefer measures close to the split threshold


DESIGNS = {
    "stride-shape": Search(SEED),
    "stride-hard": Search(11799, "grip-entry", support=0.15, hinge=0.42),
    "stride-rapid": Search(94711, "mesh-flow", support=0.098, force=1.35),
    "stride-guard": Search(83516, "grip-entry-wide", support=0.21, fast=False),
}
STOPPING = {
    "stop-base": Search(141179, "grip-flow", iterations=96, batch=52),
    "stop-rapid": Search(31719, "mesh-flow", support=0.11, iterations=132, batch=50, force=1.30),
    "stop-safe": Search(73119, "grip-entry-wide", support=0.215, hinge=0.48, iterations=112, batch=50),
    "stop-turn": Search(44013, "mesh-turn", support=0.093, fast=False, iterations=112, batch=48),
}
DESIGNS.update(STOPPING)


def settings(root, name):
    """Preserve the previous studies and compare a stopping-aware search."""
    if name in STOPPING:
        motor,p = brake_fit.load(root)
        # A faster speed response and a less responsive scenario flank the central forecast.
        return motor, [p, replace(p,fps=30,threshold=.994,width=.35,braking=1.20,
                                  power=.98,look=1.95,response=.26,rise=.19,shift=.155),
                       replace(p,fps=45,threshold=.975,width=.29,feedback=1.35,braking=1.08,
                               power=.925,look=1.25,response=.34,rise=.28,shift=.19)]
    motor,p = drive_fit.load(root)
    return motor,[p,replace(p,fps=30,threshold=1.,width=.35,response=.28),
                  replace(p,fps=47,threshold=.985,width=.31,look=1.5,response=.34,feedback=1.)]


COUNT_RANGE = (0.50, 1.34)  # interval length relative to the predicted limit in local resampling
KEEP = 14  # diverse survivors per local population
EDGE = 0.02  # minimum separation in the diversity metric
SPREAD = 0.24  # scale of density variation vs changing signed curvature
SKEW = 0.65  # nodes of sampling phase near the middle of an interval
POINTS = 15  # diagnostic geometry samples per arc
ATTEMPTS = 24  # possible retries on infeasible moves
SELECT = 8  # individual finalists to check for each sector


@dataclass
class Proposal:
    nodes: list
    score: float = 0.
    models: tuple = ()
    generation: int = 0
    features: tuple = ()

    def save(self):
        return dict(moves=[[p.s,p.offset] for p in self.nodes], generation=self.generation,
                    differences_s=list(self.models), score_s=self.score)


def interpolate(nodes, spacing, value):
    k = max(1,min(len(nodes)-1,bisect.bisect_left(spacing,value)))
    a,b = nodes[k-1:k+1]
    u = (value-a.s)/(b.s-a.s)
    return a.xy+(b.xy-a.xy)*u, b.s-a.s


def describe(nodes):
    """Sample phase and physical location on a common grid even when counts differ."""
    grid = [p.s for p in nodes]
    result = []
    for j in range(1,POINTS+1):
        p,d = interpolate(nodes,grid,grid[0]+(grid[-1]-grid[0])*j/(POINTS+1))
        result.extend((p.real,p.imag,0.055*d))
    return tuple(result)


def varied(ranked):
    keep = []
    distances = [math.inf]*len(ranked)
    for radius in (0.32, 0.18, 0.09, 0.04, EDGE):
        for i,c in enumerate(ranked):
            if distances[i] < radius:
                continue
            keep.append(c)
            if len(keep) == KEEP:
                return keep
            for j,q in enumerate(ranked):
                distances[j] = min(distances[j],math.dist(q.features,c.features)/math.sqrt(POINTS))
    return keep


def merge(parent, changes):
    """Keep anchors identical and translate unchanged clock indices across variable counts."""
    ordered = sorted(changes.items(),key=lambda x:x[0].left)
    nodes,mapping = [],{}
    at = 0
    for span, trial in ordered:
        if (span.left < at or parent[span.left] != trial.nodes[0] or parent[span.right] != trial.nodes[-1]):
            raise ValueError("Invalid variable sector join")
        for j in range(at,span.left+1):
            mapping[j] = len(nodes)
            nodes.append(parent[j])
        nodes.extend(trial.nodes[1:-1])
        at = span.right
    for j in range(at,len(parent)):
        mapping[j] = len(nodes)
        nodes.append(parent[j])
    times = {s:(mapping[s.start],mapping[s.end]) for s in changes
             if s.start in mapping and s.end in mapping}
    return [p.xyz for p in nodes], times


class Group:
    def __init__(self, track, span, options, index, curve):
        self.track = track
        self.span = span
        self.spec = options
        self.curve = curve
        self.rng = random.Random(options.seed+2357*index)
        start = track.start.nodes[span.left:span.right+1]
        self.parent = Proposal(start,features=describe(start))
        self.top = [self.parent]
        self.stats = Counter()
        self.progress = []

    def resample(self, nodes):
        # Integrate reciprocal local interval. The rounded count and phase both matter.
        rng = self.rng
        grid = self.track.grid
        lo,hi = nodes[0].s, nodes[-1].s
        a,b = bisect.bisect_left(grid,lo), bisect.bisect_right(grid,hi)
        ratio = rng.uniform(.83,.988) if self.spec.fast and rng.random()<.77 else rng.uniform(*COUNT_RANGE)
        sag = rng.uniform(.12,.48)
        weight = rng.uniform(-SPREAD,SPREAD)
        speed = self.curve.bound
        curvature = self.curve.curvature
        gaps = []
        for i in range(a,b):
            k1 = abs(curvature[i-1])
            k2 = abs(curvature[(i+1)%len(curvature)])
            factor = 1.+weight*(k2-k1)/(0.007+k2+k1)
            desired = min(ratio*speed[i],math.sqrt(8*sag/max(abs(curvature[i]),1.e-6)))
            gaps.append(max(MINIMUM,min(MAXIMUM,desired*factor)))
        integration = [0.]
        for k in range(1,len(gaps)):
            step = 2*(grid[a+k]-grid[a+k-1])/(gaps[k-1]+gaps[k])
            integration.append(integration[-1]+step)
        n = max(4, round(integration[-1]))
        phase = rng.uniform(-SKEW,SKEW)
        out = [nodes[0]]
        for k in range(1,n):
            u = (k+phase*math.sin(math.pi*k/n))/n*integration[-1]
            j = bisect.bisect_left(integration,u)
            x = (u-integration[j-1])/(integration[j]-integration[j-1])
            v = grid[a+j-1]*(1.-x)+grid[a+j]*x
            out.append(self.track.node(v,mesh.sample(nodes,v)))
        out.append(nodes[-1])
        return out

    def change(self, nodes, frac):
        rng = self.rng
        j = rng.randrange(1,len(nodes)-1)
        if rng.random()<0.45:
            width = rng.choice((1,2,3,4,5,7,10))
            lo,hi = max(0,j-width),min(len(nodes)-1,j+width)
            left,right = nodes[lo],nodes[hi]
            count = max(1,hi-lo+rng.choice((-2,-1,-1,0,0,1,1,2)))
            if (right.s-left.s)/count < mesh.MIN_STEP:
                return None
            phase = rng.uniform(-.48,.48)*(1.-.7*frac)
            wave = rng.uniform(-.34,.34)*(1.-.5*frac)
            out = nodes[:lo+1]
            for i in range(1,count):
                t = i/count
                y = t+(phase*math.sin(t*math.pi)+0.5*wave*math.sin(t*2*math.pi))/math.pi
                v = left.s+(right.s-left.s)*y
                out.append(self.track.node(v,mesh.sample(nodes[lo:hi+1],v)))
            return out+nodes[hi:]
        center = nodes[j].s
        width = min(rng.choice(scout.WIDTHS),center-nodes[0].s,nodes[-1].s-center)
        scale = (1.-.83*frac)*self.spec.force
        dy = min(0.75,.008*width)*rng.uniform(.09,1.)*rng.choice((-1,1))*scale
        slide = rng.uniform(-3.,3.)*scale if rng.random()<0.27 else 0.
        tilt = rng.random()<.25
        kernel = []
        for p in nodes[1:-1]:
            x = (p.s-center)/width
            kernel.append((1.-x*x)**3*(4*x if tilt else 1.) if abs(x)<1. else 0.)
        return scout.displace(nodes,kernel,dy,slide,self.track.node)

    def try_move(self, step):
        rng = self.rng
        frac = (step-1)/self.spec.iterations
        for _ in range(ATTEMPTS):
            pick = rng.random()
            if pick < .09:
                parent = self.parent
            elif pick < .5:
                parent = self.top[0]
            else:
                parent = self.top[int(rng.random()**1.5*len(self.top))]
            if step < 3 or rng.random() < 0.30*(1.-frac):
                group = self.resample(parent.nodes)
            else:
                group = self.change(parent.nodes,frac)
            if not group or len(group)<4:
                self.stats["count"] += 1
                continue
            reason = self.track.allowed(group)
            if reason or group==parent.nodes:
                self.stats[reason or "same"] += 1
                continue
            return Proposal(group,generation=step,features=describe(group))
        self.stats["no move"] += 1
        return Proposal(self.parent.nodes,generation=step,features=self.parent.features)


def local_search(exe, motor, scenarios, parent, groups, options, correction=None):
    first = rollout.predict(exe,motor,scenarios,[dict(route=horizon.route([p.xyz for p in parent]))],rollout.TRACE)
    baseline = [r[0] for r in first]
    if correction:
        correction.start(horizon.route([p.xyz for p in parent]),baseline,groups)
    for step in range(1,options.iterations+1):
        for phase in (groups[::2],groups[1::2]):
            trials = {g.span:[g.try_move(step) for _ in range(options.batch)] for g in phase}
            cases = []
            clocks = []
            for j in range(options.batch):
                pts,mapping = merge(parent,{g.span:trials[g.span][j] for g in phase})
                if len(mapping)!=len(phase):
                    raise ValueError("An edited arc contains another timing point")
                clocks.append(mapping)
                cases.append(dict(route=horizon.route(pts)))
            results = rollout.predict(exe,motor,scenarios,cases,rollout.TRACE)
            if correction:
                correction.prepare(cases,results)
            for g in phase:
                span = g.span
                initial = [span.times(r) for r in baseline]
                for j,trial in enumerate(trials[span]):
                    a,b = clocks[j][span]
                    values = [pred[j]["samples"][b][0]-pred[j]["samples"][a][0] for pred in results]
                    trial.models = tuple(v-u for u,v in zip(initial,values,strict=True))
                    trial.score = mesh.score(values,initial,options.hinge)
                    if correction:
                        trial.score += correction.sector(j,span)
                ranked = sorted(g.top+trials[span],key=lambda t:t.score)
                g.top = varied(ranked)
                g.progress.append(dict(best_s=g.top[0].score,worst_s=ranked[-1].score,retained=len(g.top)))
        if step%12 == 0:
            print("Generation",step,*(round(g.top[0].score,3) for g in groups))
    return [r["estimated_s"] for r in baseline]


def screen(name,manifest,tag,correction=None):
    """Check all final arcs individually and retest the best complete combinations."""
    spec = correction.spec if correction else DESIGNS[name]
    _,work = explore.setup(manifest,tag)
    source,course,_,points,path,info = approach.context(manifest,work,spec.parent)
    if not info["eligible"]:
        raise ValueError("Check primary source eligibility")
    original = ai_lap.load_lap(source)[1]
    if correction:
        motor,scenarios = correction.configure(manifest.parent,course)
        version = correction.version
    else:
        motor,scenarios = settings(manifest.parent,name)
        version = V_STOP if name in STOPPING else VERSION
    params = scenarios[0]
    fp = approach.Footprint(course,points,path)
    base = mesh.Mesh(mesh.Recipe(spec.seed,spec.parent,cap=spec.cap,support=spec.support),course,points,fp,params)
    curve = preview.Curve(points,motor,course,profile.Profile(course,path))
    spans = scout.segments([course.locate(q.real,q.imag)[1] for q in base.position])
    if base.grid[spans[0].left] < GATE or base.grid[-1]-base.grid[spans[-1].right] < GATE:
        raise ValueError("Protect the original placement")
    groups = [Group(base,s,spec,i,curve) for i,s in enumerate(spans)]
    parent = base.start.nodes
    log = dict(version=version,parent=info,settings=asdict(spec),scenarios=[asdict(x) for x in scenarios],
               tested=spec.batch*spec.iterations*2,arcs=[],trials=[],selected=None)

    def verify(changes):
        pts,_ = merge(parent,changes)
        margin,s,_ = fp.worst(pts)
        if margin < spec.support-BAND:
            raise ValueError("Projected support below local reserve")
        grid = geo.distances(list(map(geo.xy,pts)))
        recipe = solver.Recipe(reserve=0.,spacing=grid[-1]/len(pts))
        return kerb.line_data(source,original,pts,course,recipe,margin,s,mesh=True)

    print("Searching", name, spec.parent)
    chosen = None
    with horizon.binary() as exe:
        log["baseline_s"] = local_search(exe,motor,scenarios,parent,groups,spec,correction)
        if correction:
            log["response"] = correction.prior
        for group in groups:
            artifact = dict(span=asdict(group.span),progress=group.progress,rejected=dict(group.stats),pool=[])
            log["arcs"].append(artifact)
            finalists = []
            for item in group.top[:SELECT]:
                data = item.save()
                artifact["pool"].append(data)
                try:
                    line = verify({group.span:item})
                    data["support_m"] = line["kerb_target"]["overlap_m"]
                    finalists.append(item)
                except (ai_lap.McpError,ValueError) as err:
                    data["rejected"] = str(err)
            group.top = finalists or [group.parent]

        def predict(picks):
            trial = dict(picks=picks)
            log["trials"].append(trial)
            try:
                line = verify({g.span:g.top[i] for i,g in zip(picks,groups,strict=True)})
                if line["path"] == points:
                    raise ValueError("No change")
            except (ai_lap.McpError,ValueError) as err:
                trial["rejected"] = str(err)
                return None
            route = horizon.route(line["path"])
            forecasts = rollout.predict(exe,motor,scenarios,[dict(route=route)],rollout.TRACE if correction else 0)
            times = [f[0]["estimated_s"] for f in forecasts]
            trial.update(model_s=times,cost_s=mesh.score(times,log["baseline_s"],spec.hinge),
                         count=len(line["path"]),support_m=line["kerb_target"]["overlap_m"])
            if correction:
                trial["cost_s"] += correction.total(route,[r[0] for r in forecasts],trial)
            return line
        # Boundary speeds and shift times couple neighboring arcs. Test each swap on the full lap.
        picks = [0]*len(groups)
        current = predict(picks)
        if current is not None:
            chosen = current
            log["selected"] = log["trials"][-1]
        for j,g in enumerate(groups):
            for i in range(1,len(g.top)):
                proposal = picks.copy()
                proposal[j] = i
                data = predict(proposal)
                last = log["trials"][-1]
                if data and (chosen is None or last["cost_s"] < log["selected"]["cost_s"]):
                    picks,chosen,log["selected"] = proposal,data,last
    campaign.freeze(work/"offline"/(name+".json"),log)
    if chosen:
        chosen["stride"] = dict(version=version,parent=info,settings=asdict(spec),selected=log["selected"])
        generate.save(work/"lines"/(name+".json"),chosen)
        print("Change",round(log["selected"]["cost_s"],3), "s")
    else:
        print("No selectable path")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest",type=Path,default=explore.DEFAULT)
    parser.add_argument("--tag",default=explore.SERIES)
    parser.add_argument("names",nargs="+",choices=["pilot",*DESIGNS])
    args = parser.parse_args()
    for name in args.names:
        if name=="pilot":
            sensitivity(args.manifest,args.tag)
        else:
            screen(name,args.manifest,args.tag)
