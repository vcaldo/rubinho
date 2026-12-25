"""Change the line to open up a bend where the parent was slow to regain power."""
import argparse
import bisect
from dataclasses import asdict, dataclass
from pathlib import Path

from . import evidence, explore, mesh, opening, profile, relay, stride

VERSION = "interlagos-primary-release-1"
WIDTH = .085  # s minimum spacing of pedal probes
LOWEST = .05  # minimum pedal fraction for a powered observation
LIFT = .985  # fraction of pedal above which little improvement remains
SKIP = 38.  # m reserved either side of placement for the diagnostics
CAP = 4.  # m/s² limit on one predicted acceleration change


@dataclass(frozen=True)
class Search(stride.Search):
    strength: float = .85  # relative weight on early throttle sensitivity
    shift: float = 0.  # s advance for the planned speed response
    prior_speed: float = 1.  # weight on parent speed when estimating demand
    guard: float = .18  # cost weight on adverse scenario


DESIGNS = {
    "release-base": Search(28337,"grip-flow",iterations=64,batch=36),
    "release-rapid": Search(69311,"mesh-flow",support=.11,strength=1.5,shift=.11,prior_speed=.65),
    "release-safe": Search(71529,"grip-entry-wide",support=.20,strength=.62,shift=.07,hinge=.34),
    "release-turn": Search(71697,"mesh-turn",support=.09,strength=1.95,shift=.04,force=1.25,fast=False),
}


@dataclass(frozen=True)
class Sample:
    sector: int
    s: float  # m on the common coordinate of the input
    v: float  # m/s
    power: float  # m/s² at full throttle
    pedal: float
    weight: float  # product of interval and credit, s³/m


def probes(course,path,motor,p,advance):
    costs = relay.price(path)
    values = []
    last = -WIDTH
    since = -1.
    for i,point in enumerate(path[:-1]):
        t = point["t"]
        if point["brake"] >= opening.BRAKE:
            since = t
        if t-last < WIDTH:
            continue
        dt = min(.15,t-last)
        last = t
        gear = point["gear"]
        if not (2 <= gear <= 5 and point["clutch"]<=opening.CLUTCH and
                t-since >= opening.RISE and LOWEST <= point["throttle"] < LIFT):
            continue
        s = course.locate(point["x"],point["y"])[1]
        s -= point["v"]*advance
        if not SKIP < s < course.length-SKIP:
            continue
        index = (bisect.bisect_right(relay.GATES,s)-1)%len(relay.GATES)
        lateral = min(1.,abs(point["gLat"])/.9)
        drive = motor.lookup(gear,point["v"],0.)*p.power*(1-p.loss*lateral**2)
        if drive > 0.:
            values.append(Sample(index,s,point["v"],drive,point["throttle"],costs[i]*dt))
    if not values:
        raise ValueError("Check power calibration and measured pedal signals")
    return values


def changeset(probe,initial,next_request):
    """Reward an increase in demand only up to the unused fraction of engine output."""
    def demand(signal):
        return min(probe.power,max(0.,signal))
    change = demand(next_request)-demand(initial)
    low = -min(CAP,probe.power*probe.pedal)
    high = min(CAP,probe.power*(1.-probe.pedal))
    return -probe.weight*max(low,min(change,high))


class Correction:
    version = VERSION

    def __init__(self, specification, path):
        self.spec = specification
        self.path = path

    def configure(self,root,course):
        self.course = course
        motor,self.scenarios = stride.settings(root, "stop-base")
        self.probes = probes(course,self.path,motor,self.scenarios[0],self.spec.shift)
        return motor,self.scenarios

    def estimate(self,route,results):
        items = [self.course.locate(x,y)[1] for x,y in zip(route[::4],route[1::4],strict=True)]
        if any(b<a for a,b in zip(items,items[1:])):
            pairs = sorted((s,i) for i,s in enumerate(items))
            order = [k for _,k in pairs]
            items = [s for s,_ in pairs]
        else:
            order = range(len(items))
        result = []
        mix = self.spec.prior_speed
        for probe in self.probes:
            j = bisect.bisect_right(items,probe.s)
            if not 0 < j < len(order):
                raise ValueError("Measured power sample outside proposed path")
            f = (probe.s-items[j-1])/(items[j]-items[j-1])
            row = []
            for p,pred in zip(self.scenarios,results,strict=True):
                a,b = pred["samples"][order[j-1]],pred["samples"][order[j]]
                request = a[2]+f*(b[2]-a[2])
                v = probe.v*mix+(1.-mix)*(a[1]+f*(b[1]-a[1]))
                row.append(p.grip*opening.GRAVITY*(1.-v/max(1.,request))/p.response)
            result.append(row)
        return result

    def start(self,route,results,groups):
        self.base = self.estimate(route,results)
        self.index = {g.span:i for i,g in enumerate(groups)}
        self.prior = dict(samples=[asdict(v) for v in self.probes],initial=self.base)

    def changes(self,route,results):
        estimates = self.estimate(route,results)
        output = [[0.]*len(self.scenarios) for _ in self.index]
        for probe,s,t in zip(self.probes,self.base,estimates,strict=True):
            for i,(before,after) in enumerate(zip(s,t,strict=True)):
                output[probe.sector][i] += changeset(probe,before,after)
        return output

    def prepare(self,cases,results):
        self.batch = [self.changes(c["route"],y) for c,y in zip(cases,zip(*results,strict=True),strict=True)]

    def cost(self,changes):
        return self.spec.strength*mesh.score(changes,[0.]*3,self.spec.guard)

    def sector(self,j,span):
        return self.cost(self.batch[j][self.index[span]])

    def total(self,route,results,trial):
        trial["release_s"] = changes = self.changes(route,results)
        return sum(self.cost(part) for part in changes)


def run(manifest, tag, name):
    _,folder = explore.setup(manifest,tag)
    spec = DESIGNS[name]
    rows = [r for r in evidence.records(folder) if r["stage"]=="search" and r["line"]==spec.parent]
    r, = rows
    if not evidence.eligible(r):
        raise ValueError("Expected an eligible primary search parent")
    path = profile.measured(folder,r)["path"]
    stride.screen(name,manifest,tag,Correction(spec,path))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest",type=Path,default=explore.DEFAULT)
    parser.add_argument("--tag",default=explore.SERIES)
    parser.add_argument("names",nargs="+",choices=DESIGNS)
    args = parser.parse_args()
    for name in args.names:
        run(args.manifest,args.tag,name)
