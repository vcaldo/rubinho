"""Adapt primary geometry sectors to actual independent starts with a small Gaussian process."""
import argparse
import math
from dataclasses import asdict, dataclass
from pathlib import Path

from bench import ai as ai_lap
from . import approach, bench, campaign, evidence, explore, generate, geometry as geo
from . import horizon, kerb, mesh, preview, profile, relay, residual, rollout, scout, solver, stride

VERSION = "interlagos-primary-arena-1"
DEFAULT_GROUP = "arena"  # prefix for these primary candidates
PARENT_FLOOR = .095  # m measured support to use as an anchor
MAX_SHIFT = 1.65  # m from the original polygon
MIN_RESERVE = .088  # m for the coarse projection
ROBUST = .19  # cost fraction assigned to the least favorable scenario
SEED = 59471  # first random seed
ROUNDS = 8  # initial online generations
TESTS = 6  # maximum starts in one generation
DRAWS = 27  # offline children of each sector per iteration
ITERATIONS = 18  # rounds of offline mutations
ADJUSTED = .75  # transfer-price correction for the measured clock
SCALES = (.07,.10,.12,.04,.10,.07,.045,.12)  # s of prior deviation by sector
NOISE = (.028,.033,.049,.015,.04,.025,.018,.052)  # s observation noise
MIX = .38  # weight of the simulated time in the prior mean
DIVERSE = (.16,.09,.04,.02,.008,.001)  # m minimum RMS separation to relax in steps
EXPLORATION = (.0,.45,.95,1.95,1.25,2.50)  # standard deviations subtracted from the mean
DISTANCE = (.11,.42)  # m widths for short and long shape kernels
CORRELATION = .067  # s for differences of simulation changes
PREFILTER = 45  # promising alternatives per arc before verification
RETRIES = 12  # extra alternatives if a line does not verify


def signature(arc):
    return bench.digest(ai_lap.lua_points([p.xyz for p in arc.nodes]).encode())


def covariance(a,b):
    # The descriptor has x, y and a small multiple of the knot interval at each probe.
    distance = math.dist(a.features,b.features)/math.sqrt(stride.POINTS)
    dt = math.dist(a.models,b.models)/math.sqrt(3.)
    def similarity(length):
        u = math.sqrt(3.)*distance/length
        return (1.+u)*math.exp(-u)
    shape = .56*similarity(DISTANCE[0])+.44*similarity(DISTANCE[1])
    return shape*(.68+.32*math.exp(-.5*(dt/CORRELATION)**2))


def projected(x, values, inverse):
    k = [covariance(x,p) for p in values]
    return [residual.dot(row,k[:len(row)]) for row in inverse]


def prior(arc):
    return MIX*mesh.score(arc.models,[0.]*3,ROBUST)


@dataclass(frozen=True)
class Estimate:
    time: float  # s predicted change from the parent
    deviation: float  # s posterior standard deviation before observation error
    values: tuple  # dimensionless L inverse times covariances


class Response:
    """One local GP per sector. Only previous eligible drive results train it."""

    def __init__(self,index,observations):
        self.scale = SCALES[index]
        self.ratio = NOISE[index]/self.scale
        self.examples = [p for p,t in observations]
        self.measured = {signature(p) for p,t in observations}
        if not self.examples:
            raise ValueError("A measured parent is required")
        gram = [[covariance(a,b)+self.ratio**2*(i==j) for j,b in enumerate(self.examples)]
                for i,a in enumerate(self.examples)]
        self.inverse = ([[1./math.sqrt(gram[0][0])]] if len(gram)==1 else residual.solve_factor(gram))
        y = [t-prior(p) for p,t in observations]
        self.alpha = [residual.dot(row,y[:len(row)]) for row in self.inverse]

    def predict(self,arc):
        r = projected(arc,self.examples,self.inverse)
        return Estimate(prior(arc)+residual.dot(r,self.alpha),
                        self.scale*math.sqrt(max(0.,1.-residual.dot(r,r))),tuple(r))

    def choose(self,pool,amount):
        """Sequential variance reduction. No hypothetical time is added to the training set."""
        candidates = [p for p in pool if signature(p) not in self.measured]
        estimates = [self.predict(p) for p in candidates]
        selected = []
        columns = [[] for _ in estimates]
        remaining = list(range(len(estimates)))
        while remaining and len(selected)<amount:
            step = len(selected)
            confidence = EXPLORATION[step%len(EXPLORATION)]
            keys = None
            for radius in DIVERSE:
                keys = [i for i in remaining if all(
                    math.dist(candidates[i].features,p.features) >= radius*math.sqrt(stride.POINTS)
                    for p,_ in selected)]
                if keys:
                    break
            if not keys:
                break

            def variance(i):
                return max(0.,(estimates[i].deviation/self.scale)**2-residual.dot(columns[i],columns[i]))

            def rank(i):
                return estimates[i].time-confidence*self.scale*math.sqrt(variance(i))

            chosen = min(keys,key=rank)
            est,arc = estimates[chosen],candidates[chosen]
            selected.append((arc,dict(predicted_s=est.time,std_s=est.deviation,acquisition_s=rank(chosen),
                                      exploration=confidence)))
            remaining.remove(chosen)
            pivot = math.sqrt(variance(chosen)+self.ratio**2)
            for i in remaining:
                cov = covariance(candidates[i],arc)-residual.dot(est.values,estimates[i].values)
                columns[i].append((cov-residual.dot(columns[i],columns[chosen]))/pivot)
        return selected


def restore(base,group,entry):
    """Rebuild the exact original shared anchors and any unchanged interior knots."""
    initial = group.parent.nodes
    known = {p.s:p for p in initial}
    nodes = [(known[s] if s in known and dy==0. else base.node(s,dy)) for s,dy in entry["moves"]]
    if nodes[0] != initial[0] or nodes[-1] != initial[-1] or base.allowed(nodes):
        raise ValueError("Unusable sector representation")
    curve = stride.Proposal(nodes,entry["score_s"],tuple(entry["differences_s"]),
                            entry["generation"],stride.describe(nodes))
    if signature(curve)!=entry["signature"]:
        raise ValueError("Sector geometry differs from the original trial")
    return curve


def time_change(item):
    return ADJUSTED*item["adjusted_s"]+(1.-ADJUSTED)*item["raw_s"]


def retain(population,limit):
    found = set()
    out = []
    for item in population:
        sig = signature(item)
        if sig not in found:
            found.add(sig)
            out.append(item)
            if len(out)==limit:
                break
    return out


class Region(stride.Group):
    def __init__(self, track, span, options, index, curve):
        super().__init__(track,span,options,index,curve)
        self.index = index
        self.parent.models = (0.,0.,0.)
        self.history = [(self.parent,0.)]
        self.pool = []

    def learn(self):
        self.gp = Response(self.index,self.history)
        earlier = sorted(self.history,key=lambda r:r[1])
        self.elite = retain([p for p,y in earlier],8)
        self.top = list(self.elite)

    def alternative(self,step):
        # Recombine two observed strong variants in the same fixed coordinate.
        if len(self.elite)>1 and self.rng.random()<.30:
            a,b = self.rng.sample(self.elite,2)
            ratio = self.rng.choice((.2,.4,.65,.85,1.18,1.4,-.23,-.52))
            nodes = [a.nodes[0]]
            for p in a.nodes[1:-1]:
                y = p.offset + ratio*(mesh.sample(b.nodes,p.s)-p.offset)
                nodes.append(self.track.node(p.s,y))
            nodes.append(a.nodes[-1])
            if not self.track.allowed(nodes):
                return stride.Proposal(nodes,generation=step,features=stride.describe(nodes))
        return self.try_move(step)

    def score(self,arc,confidence):
        stats = self.gp.predict(arc)
        return stats.time-confidence*stats.deviation

    def update(self,step,trials):
        # Rotate the exploration weight. Later generations refine the predicted winners.
        beta = (0.,1.4,.65,2.2,.0,.35)[(step-1)%6]
        for x in trials:
            x.score = self.score(x,beta)
        self.pool.extend(trials)
        pool = sorted(self.top+trials,key=lambda p:self.score(p,beta))
        self.top = stride.varied(pool)
        self.progress.append(dict(best_s=self.score(self.top[0],0.),beta=beta,
                                  cost_s=self.score(self.top[0],beta)))

    def nominees(self):
        # Keep varied shapes near three acquisition optima before exact greedy diversification.
        unique = retain(self.pool,len(self.pool))
        promising = []
        for beta in (0.,1.,2.):
            promising.extend(sorted(unique,key=lambda p:self.score(p,beta))[:PREFILTER])
        picks = self.gp.choose(retain(promising,len(promising)),TESTS+RETRIES)
        return picks

def initial(work, rows, through):
    """Choose one eligible adaptive screen without using any subsequent outcome."""
    earlier = [s for k in range(1,through+1) for s in
               bench.read(work/"waves"/f"{k:03d}.json")["scripts"]]
    if not earlier or [s["line"] for s in earlier]!=[r["line"] for r in rows[:len(earlier)]]:
        raise ValueError("Finish the requested waves before choosing a parent")
    eligible = []
    for s,r in zip(earlier,rows,strict=False):
        if r["script_sha256"]!=s["script_sha256"]:
            raise ValueError("Inconsistent anchor inventory")
        if (evidence.eligible(r) and evidence.rolling(r)["min_support_m"] >= PARENT_FLOOR
                and s["paint_m"] >= -kerb.LIMIT):
            eligible.append(r)
    if not eligible:
        raise ValueError("No suitable primary anchor")
    parent = min(eligible,key=lambda r:(r["rolling_lap_s"],r["id"]))
    return parent["line"],{s["script_sha256"] for s in earlier}


def history(folder):
    if not (folder/"protocol.json").is_file():
        if any((folder/"runs").glob("*.json")):
            raise ValueError("Missing protocol for an existing journal")
        return []
    return [r for r in evidence.records(folder) if r["stage"]=="search"]


class Experiment:
    def __init__(self,manifest,tag,prefix,through,number,pilot=False,anchor=None):
        _, self.folder = explore.setup(manifest,tag)
        self.number,self.prefix,self.pilot = number,prefix,pilot
        origin = explore.setup(manifest,anchor)[1] if anchor else self.folder
        self.rows = history(self.folder)
        name,self.seen = initial(origin,history(origin),through)
        self.source,self.course,_,self.points,path,info = approach.context(manifest,origin,name)
        if not info["eligible"]:
            raise ValueError("Missing eligible anchor")
        self.original = ai_lap.load_lap(self.source)[1]
        self.motor,self.scenarios = stride.settings(manifest.parent,"stop-base")
        self.fp = approach.Footprint(self.course,self.points,path)
        self.options = stride.Search(SEED+number*167,name,support=MIN_RESERVE,cap=MAX_SHIFT,
                                     batch=12 if pilot else DRAWS,iterations=4 if pilot else ITERATIONS,
                                     force=1.5 if number%2==1 else 1.,fast=number%3!=0,hinge=ROBUST)
        spec = mesh.Recipe(self.options.seed,name,cap=MAX_SHIFT,support=MIN_RESERVE)
        self.base = mesh.Mesh(spec,self.course,self.points,self.fp,self.scenarios[0])
        v = profile.Profile(self.course,path)
        curve = preview.Curve(self.points,self.motor,self.course,v)
        spans = scout.segments([self.course.locate(x.real,x.imag)[1] for x in self.base.position])
        self.groups = [Region(self.base,s,self.options,i,curve) for i,s in enumerate(spans)]
        self.reference = relay.report(self.course,path)
        relay.adjust(self.reference,self.reference)
        self.log = dict(version=VERSION,parent=info,through=through,number=number,prefix=prefix,
                        search=asdict(self.options),scenarios=[asdict(c) for c in self.scenarios],
                        pilot=pilot,measurements=[],previous=[],regions=[],trials=[],selected={})
        self.cache = {name:[g.parent for g in self.groups]}
        self.clocks = {name:self.reference}

    def logpath(self,num):
        return self.folder/"offline"/f"{self.prefix}-{num:02d}.json"

    def previous(self):
        for k in range(1,self.number):
            file = self.logpath(k)
            log = bench.read(file)
            if (log["version"]!=VERSION or log["number"]!=k or log["parent"]!=self.log["parent"]
                    or log["pilot"] or log["previous"]!=self.log["previous"]):
                raise ValueError("Check prior generation")
            for name,trial in log["selected"].items():
                row, = [r for r in self.rows if r["line"]==name]
                if row["script_sha256"] != trial["script_sha256"]:
                    raise ValueError("Check previous script")
                self.seen.add(row["script_sha256"])
                rec = dict(line=name,id=row["id"],eligible=evidence.eligible(row),
                           rolling_s=row.get("rolling_lap_s"))
                self.log["measurements"].append(rec)
                if not rec["eligible"]:
                    continue
                shapes = [restore(self.base,g,item) for g,item in zip(self.groups,trial["arcs"],strict=True)]
                points,_ = stride.merge(self.base.start.nodes,{g.span:v for g,v in zip(self.groups,shapes)})
                if bench.digest(ai_lap.lua_points(points).encode()) != row["script_sha256"]:
                    raise ValueError("Previous lap reconstruction differs")
                report = relay.report(self.course,profile.measured(self.folder,row)["path"])
                relay.adjust(report,self.reference)
                rec.update(rolling_sha256=evidence.rolling(row)["sha256"],sectors=report)
                self.cache[name],self.clocks[name] = shapes,report
                for g,p,summary in zip(self.groups,shapes,report,strict=True):
                    g.history.append((p,time_change(summary)))
            self.log["previous"].append(bench.digest(file.read_bytes()))
        for g in self.groups:
            g.learn()

    def screen(self,exe):
        opts = self.options
        parent = self.base.start.nodes
        first = rollout.predict(exe,self.motor,self.scenarios,[dict(route=horizon.route(self.points))],rollout.TRACE)
        prediction = [p[0] for p in first]
        self.log["baseline_s"] = [p["estimated_s"] for p in prediction]
        for step in range(1,opts.iterations+1):
            for phase in (self.groups[::2],self.groups[1::2]):
                trials = {g.span:[g.alternative(step) for _ in range(opts.batch)] for g in phase}
                frames = []
                samples = []
                for i in range(opts.batch):
                    points,clocks = stride.merge(parent,{s:t[i] for s,t in trials.items()})
                    samples.append(dict(route=horizon.route(points)))
                    frames.append(clocks)
                forecasts = rollout.predict(exe,self.motor,self.scenarios,samples,rollout.TRACE)
                for g in phase:
                    base = [g.span.times(p) for p in prediction]
                    for j,t in enumerate(trials[g.span]):
                        a,b = frames[j][g.span]
                        t.models = tuple(x[j]["samples"][b][0]-x[j]["samples"][a][0]-ref
                                         for x,ref in zip(forecasts,base,strict=True))
                    g.update(step,trials[g.span])
            if step%6==0:
                print("Search pass",step,*[round(g.progress[-1]["best_s"],3) for g in self.groups])

    def verify(self,choices):
        points,_ = stride.merge(self.base.start.nodes,choices)
        low,station,_ = self.fp.worst(points)
        if low < MIN_RESERVE-stride.BAND:
            raise ValueError("Check projected contact")
        grid = geo.distances(list(map(geo.xy,points)))
        recipe = solver.Recipe(reserve=0.,spacing=grid[-1]/len(points))
        return kerb.line_data(self.source,self.original,points,self.course,recipe,low,station,mesh=True)

    def select(self,g):
        record = dict(span=asdict(g.span),progress=g.progress,stats=dict(g.stats),
                      previous=len(g.history),tested=len(g.pool),choices=[])
        self.log["regions"].append(record)
        selected = []
        for candidate,score in g.nominees():
            item = dict(signature=signature(candidate),**score,**candidate.save())
            record["choices"].append(item)
            try:
                line = self.verify({g.span:candidate})
            except (ValueError,ai_lap.McpError) as err:
                item["rejected"] = str(err)
                continue
            item["overlap_m"] = line["kerb_target"]["overlap_m"]
            selected.append(candidate)
            if len(selected)==TESTS:
                break
        if not selected:
            selected = [g.elite[0]]
        return selected

    def combination(self,mode):
        def cost(name,i):
            s = self.clocks[name][i]
            if mode=="posterior":
                return self.groups[i].gp.predict(self.cache[name][i]).time
            if mode=="clock":
                return s["raw_s"]
            if mode=="guard":
                return time_change(s)+.13*s["soft_s"]+max(0.,.20-s["minimum_m"])
            return time_change(s)
        names = [min(self.cache,key=lambda n:cost(n,i)) for i in range(len(self.groups))]
        return names,[self.cache[n][i] for i,n in enumerate(names)]

    def test(self,name,arcs,parents=None):
        log = dict(line=name,origins=parents,arcs=[dict(signature=signature(p),**p.save()) for p in arcs])
        self.log["trials"].append(log)
        try:
            line = self.verify({g.span:p for g,p in zip(self.groups,arcs,strict=True)})
            key = bench.digest(ai_lap.lua_points(line["path"]).encode())
            if key in self.seen:
                raise ValueError("Repeated script")
        except (ValueError,ai_lap.McpError) as err:
            log["rejected"] = str(err)
            return
        self.seen.add(key)
        log.update(script_sha256=key,overlap_m=line["kerb_target"]["overlap_m"],
                   expected_s=sum(g.gp.predict(p).time for g,p in zip(self.groups,arcs,strict=True)))
        line["arena"] = dict(version=VERSION,parent=self.log["parent"],generation=self.number,trial=name,
                             predicted_change_s=log["expected_s"])
        self.log["selected"][name] = log
        self.accepted[name] = line

    def propose(self,final):
        self.previous()
        print("Parent",self.options.parent,"previous measurements",len(self.log["measurements"]))
        self.accepted = {}
        self.log["final"] = final
        key = f"{self.prefix}-{self.number:02d}"
        if self.number>1:
            modes = ("transfer","clock","guard","posterior") if final else ("transfer",)
            for mode in modes:
                names,arcs = self.combination(mode)
                self.test(key+"-"+mode,arcs,names)
        if not final:
            with horizon.binary() as exe:
                self.screen(exe)
            regions = [self.select(g) for g in self.groups]
            for j in range(max(map(len,regions))):
                self.test(f"{key}-{j+1:02d}",[group[j%len(group)] for group in regions])
        for item in self.log["trials"]:
            print(item["line"],item.get("rejected") or round(item["expected_s"],4))
        return self.accepted

    def save(self):
        campaign.freeze(self.logpath(self.number),self.log)
        if not self.pilot:
            for name,line in self.accepted.items():
                generate.save(self.folder/"lines"/(name+".json"),line)


def batch(manifest, tag, prefix, through, number, *, pilot=False, final=False, anchor=None):
    if (not prefix.isascii() or not prefix.isalpha() or not prefix.islower()
            or min(through,number)<1 or number>99 or final and number==1):
        raise ValueError("Check the study name, cutoff and round")
    study = Experiment(manifest,tag,prefix,through,number,pilot,anchor)
    names = list(study.propose(final))
    study.save()
    print("Selected"," ".join(names))
    return names


def drive(manifest, tag, prefix, through, stop, port, combine=False, anchor=None):
    """Continue missing starts and prepare each new batch only after its predecessors."""
    _,folder = explore.setup(manifest,tag)
    if not 1 <= stop <= 98 or through < 1:
        raise ValueError("Check measurement budget")
    if not prefix.isalpha() or not prefix.isascii() or not prefix.islower():
        raise ValueError("Use lowercase letters for the group")
    origin = explore.setup(manifest,anchor)[1] if anchor else folder
    offset = 0 if origin!=folder else through
    order = []
    if offset or any((folder/"waves").glob("*.json")):
        _,_,order = explore.waves(manifest,tag)
    if (folder/"sealed.json").exists():
        raise ValueError("Use explore run to resume validation")
    limit = bench.read(origin/"reference.json")["threshold_s"]
    for number in range(1,stop+1+int(combine)):
        final = number>stop
        path = folder/"offline"/f"{prefix}-{number:02d}.json"
        wave = folder/"waves"/f"{offset+number:03d}.json"
        if path.exists() and wave.exists():
            log = bench.read(path)
            names = list(log["selected"])
            if (log["through"]!=through or log["number"]!=number or log["prefix"]!=prefix or log["pilot"]
                    or log["version"]!=VERSION or log["final"]!=final
                    or origin!=folder and log["parent"]["work"]!=origin.as_posix()):
                raise ValueError("Check existing online generation")
            items = bench.read(wave)["scripts"]
            if [(s["line"],s["script_sha256"]) for s in items]!=[
                    (n,log["selected"][n]["script_sha256"]) for n in names]:
                raise ValueError("Conflicting wave in this generation")
        else:
            if len(list((folder/"waves").glob("*.json")))!=offset+number-1:
                raise ValueError("Another study followed the cutoff")
            names = batch(manifest,tag,prefix,through,number,final=final,anchor=anchor)
            if not names:
                if final:
                    print("All final combinations already measured")
                    return
                raise ValueError("No new online geometries")
            _,_,order = explore.waves(manifest,tag,names)
        records = history(folder)
        if ([r["line"] for r in records]!=order or
                not all((folder/"diagnostics"/(n+".json")).is_file() and
                        (folder/"evidence"/(r["id"]+".zip")).is_file()
                        for n,r in zip(order,records,strict=True))):
            explore.run(manifest,port,tag)
            records = [r for r in evidence.records(folder) if r["stage"]=="search"]
        if [r["line"] for r in records]!=order:
            raise ValueError("Incomplete wave")
        eligible = [r for r in records if r["line"] in names and evidence.eligible(r)]
        print("Completed generation",number,len(eligible),"eligible out of",len(names))
        if eligible and min(r["rolling_lap_s"] for r in eligible)<=limit:
            print("Reached the screening threshold. Validate with explore run --finish.")
            return


if __name__=="__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest",type=Path,default=explore.DEFAULT)
    parser.add_argument("--tag",default=explore.SERIES)
    parser.add_argument("--prefix",default=DEFAULT_GROUP)
    parser.add_argument("--anchor-tag",help="read the initial search parent from a separate adaptive study")
    parser.add_argument("--through",type=int,required=True)
    parser.add_argument("--round",type=int,default=1)
    parser.add_argument("--port",type=int,default=ai_lap.DEFAULT_PORT)
    parser.add_argument("--drive",action="store_true",help="run live starts, resuming at the first missing attempt")
    parser.add_argument("--until",type=int,default=ROUNDS)
    parser.add_argument("--pilot",action="store_true")
    parser.add_argument("--final",action="store_true")
    args = parser.parse_args()
    if args.drive:
        if args.pilot or args.round!=1:
            parser.error("Use --drive with --until instead of --pilot or a specific generation")
        drive(args.manifest,args.tag,args.prefix,args.through,args.until,args.port,args.final,args.anchor_tag)
    else:
        batch(args.manifest,args.tag,args.prefix,args.through,args.round,pilot=args.pilot,
              final=args.final,anchor=args.anchor_tag)
