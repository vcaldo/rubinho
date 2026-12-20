"""Locate potential time lost to partial power on one measured primary path."""
import argparse
import bisect
import math
from dataclasses import dataclass
from pathlib import Path

from . import archive, brake_fit, campaign, evidence, explore, geometry as geo, profile

VERSION = "interlagos-primary-opening-1"
GRAVITY = 9.81  # m/s²
WINDOW = .24  # s on either side of the observed position for curvature
MINIMUM = 1.e-7  # s or m, ignore a degenerate crossing frame
BRAKE = .04  # applied fraction
FULL = .96  # applied fraction
CLUTCH = .05  # disengaged fraction
MAX_SPEED = 50.  # m/s assumed limit in the diagnostic
RISE = .12  # s minimum delay before full response after braking
LATERAL = (.875, .9, .925, .95, 1.)  # g, purely diagnostic grip scan
PROBES = ("grip-flow", "mesh-flow", "grip-entry", "mesh-sweep")  # measured adaptive parents


def curved(a,p,b):
    u,v = p-a,b-p
    return 2.*geo.cross(u,v)/max(MINIMUM,abs(u)*abs(v)*abs(u+v))


@dataclass
class Segment:
    dt: float
    d: float
    grade: float
    k: float
    gear: int
    partial: bool
    braking: bool
    s: float


def observe(course, path):
    times = [p["t"] for p in path]
    if times[0] != 0. or any(q<p for p,q in zip(times,times[1:])):
        raise ValueError("Check measured clock order")
    xy = [geo.xy(p) for p in path]
    last_brake = -1.
    segments = []
    for i,(p,q) in enumerate(zip(path,path[1:])):
        dt = q["t"]-p["t"]
        d = dt*(p["v"]+q["v"])/2.
        if dt > .12 or min(p["v"],q["v"]) < 1:
            raise ValueError("Only a complete moving trace is supported")
        start = max(0,bisect.bisect_right(times,times[i]-WINDOW)-1)
        end = min(len(path)-1,bisect.bisect_left(times,times[i]+WINDOW))
        curvature = abs(curved(xy[start],xy[i],xy[end]))
        if p["brake"] >= BRAKE:
            last_brake = p["t"]
        steady = 2 <= p["gear"] == q["gear"] <= 5 and max(p["clutch"],q["clutch"]) <= CLUTCH
        partial = steady and p["throttle"] < FULL and p["t"]-last_brake > RISE
        grade = GRAVITY*(q["z"]-p["z"])/d if d > MINIMUM else 0.
        s = course.locate(p["x"],p["y"])[1]
        segments.append(Segment(dt,d,grade,curvature,p["gear"],partial,p["brake"]>=BRAKE,s))
    return segments


def available(grip, energy, curvature):
    return math.sqrt(max(0.,grip*grip-(energy*curvature)**2))


def allowance(before, after, segment, grip):
    """Permit earlier deceleration to a fixed speed, retaining the observed floor."""
    if segment.braking or segment.d < MINIMUM:
        return before
    cap = min(MAX_SPEED**2,grip/max(MINIMUM,segment.k))
    low,high = before,max(before,cap)
    # Backward step, allowing either the observed speed or a physically reachable excess.
    for _ in range(22):
        mid = .5*(low+high)
        maximum = after+2*segment.d*(available(grip,mid,segment.k)+segment.grade)
        if mid <= maximum:
            low = mid
        else:
            high = mid
    return low


def trace(path,segments,motor,settings,coefficient,window=None):
    """What if extra in-gear thrust were available only inside the chosen interval?"""
    actual = [p["v"]**2 for p in path]
    cap = actual.copy()
    grip = coefficient*GRAVITY
    for i in reversed(range(len(segments))):
        cap[i] = allowance(actual[i],cap[i+1],segments[i],grip)
    speed = [path[0]["v"]]
    total = added = 0.
    extra = []
    for i,seg in enumerate(segments):
        new = speed[-1]**2
        diff = 0.
        if seg.d > MINIMUM and not seg.braking:
            observed = (actual[i+1]-actual[i])/(2*seg.d)
            lateral = available(grip,new,seg.k)-seg.grade
            ax = min(observed,lateral)
            if seg.partial and (window is None or window[0] <= seg.s < window[1]):
                f = motor.lookup(seg.gear,speed[-1],0.)
                fraction = min(1.,seg.k*new/(.9*GRAVITY))
                drive = settings.power*f*(1-settings.loss*fraction*fraction)-seg.grade
                ax = max(ax,min(drive,lateral))
            # Carry excess speed on the measured full-power stretches with a small drag increment.
            ax -= .095*(speed[-1]-path[i]["v"])
            predicted = min(cap[i+1],new+2*seg.d*ax)
            diff = max(0.,min(predicted-actual[i+1],2*seg.d*(ax-observed)))
            w = math.sqrt(max(actual[i+1],predicted))
        else:
            w = path[i+1]["v"]
        speed.append(w)
        dt = 2*seg.d/(speed[i]+w)
        total += dt
        if diff > 1.e-8:
            added += seg.dt
        extra.append(diff/2)
    result = dict(saved_s=path[-1]["t"]-total,greater_thrust_s=added,
                  peak_difference_mps=max(v-p["v"] for v,p in zip(speed,path,strict=True)))
    if window is not None:
        i = max(range(len(extra)),key=extra.__getitem__)
        result["largest_impulse_m"] = segments[i].s if extra[i] > 0 else None
    return result


def estimate(root):
    folder = root/explore.NAME
    course = archive.calibration(root/"interlagos")
    engine,param = brake_fit.load(root)
    rows = {r["line"]:r for r in evidence.records(folder) if r["stage"]=="search" and evidence.eligible(r)}
    report = []
    for name in PROBES:
        r = rows[name]
        path = profile.measured(folder,r)["path"]
        segments = observe(course,path)
        scan = [dict(coefficient=c, **trace(path,segments,engine,param,c)) for c in LATERAL]
        sectors = [dict(turns=label,start_m=a,end_m=b,**trace(path,segments,engine,param,.90,(a,b)))
                   for a,b,label,_ in profile.SECTORS]
        report.append(dict(name=name,id=r["id"],measured_s=path[-1]["t"],rolling=evidence.rolling(r)["sha256"],
                           scan=scan,sectors=sectors))
        print(name,"sensitivity",*[round(item["saved_s"],3) for item in scan])
        print("At 0.90 g",*[round(item["saved_s"],3) for item in sectors])
    campaign.freeze(folder/"offline"/"opening.json",
                    dict(version=VERSION,cases=report,scope="Offline sensitivity only"))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root",type=Path,default=explore.DEFAULT.parent)
    estimate(parser.parse_args().root)
