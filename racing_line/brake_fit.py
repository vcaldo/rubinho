"""Fit speed and local timing together, avoiding simulated gains from under-braking."""
import argparse
import bisect
import statistics
from dataclasses import asdict, replace
from pathlib import Path

from . import archive, bench, campaign, confirmation, diagnose, drive_fit, evidence, explore
from . import horizon, profile, relay, rollout

VERSION = "interlagos-primary-stopping-1"
PROBES = ("stride-shape", "stride-hard", "stride-rapid", "stride-guard")  # held-out geometry names
LAST = 8  # final adaptive wave in the calibration data
LOW = 0.12  # braking fraction for the conditional speed error
SWEEPS = 3  # maximum parameter sweeps
SETTINGS = {  # numerical simulation only, units as in horizon.Settings
    "braking": (.92,.95,.98,1.00,1.025,1.05,1.10,1.24,1.50),
    "fall": (.02,.04,.06,.085,.11,.14),
    "look": (.25,.60,.95,1.3,1.65,1.9,2.1,2.45,2.8),
    "response": (.23,.255,.28,.31,.34,.37),
    "rise": (.09,.13,.17,.21,.25,.29,.33),
    "power": (.920,.94,.955,.97,.985,1.00,1.02,1.04),
    "shift": (.08,.11,.13,.15,.17,.20,.25),
    "loss": (.09,.12,.15,.18,.21,.24,.27),
    "width": (.23,.25,.28,.31,.34,.37,.40),
    "feedback": (0.,.70,1.30,1.90,2.70,4.0),
    "threshold": (.97,.985,1.,1.015,1.025,1.04),
    "fps": (24,27,29,30,31,34,40,47),
}


def map_to_gates(stations, gates=relay.GATES):
    out = []
    for s in gates:
        k = bisect.bisect_left(stations,s)
        if not (0 < k < len(stations) and stations[k]>stations[k-1]):
            raise ValueError(f"Uncovered local clock at {s} m")
        out.append((k-1, (s-stations[k-1])/(stations[k]-stations[k-1])))
    return out


def clock(trace, crossings):
    pts = trace["samples"]
    t = [pts[i][0]+f*(pts[i+1][0]-pts[i][0]) for i,f in crossings]
    total = trace["estimated_s"]
    answer = [(b-a)%total for a,b in zip(t,t[1:]+t[:1])]
    if abs(sum(answer)-total)>0.0001:
        raise ValueError("Check controller times")
    return answer


def dataset(root, folders=confirmation.STUDIES, first=1, last=LAST):
    """Reuse the verified primary screen inventory, with an explicit training cutoff."""
    course = archive.calibration(root/"interlagos")
    folder = root/explore.NAME
    names = [s["line"] for i in range(first,last+1) for s in
             bench.read(folder/"waves"/f"{i:03d}.json")["scripts"]]
    groups = []
    if folders:
        if tuple(folders)!=tuple(confirmation.STUDIES):
            raise ValueError("Expected the six primary screening studies")
        groups.append(horizon.training(root)[2])
    if names:
        groups.append(horizon.training(root,names)[2])
    output = []
    records = {}
    for series in groups:
        for c in series:
            work = c["work"]
            if work not in records:
                records[work] = {r["id"]:r for r in evidence.records(root/work) if r["stage"]=="search"}
            record = records[work][c["id"]]
            if not evidence.eligible(record):
                continue
            path = profile.measured(root/work,record)["path"]
            xyz = c["route"]
            s = [course.locate(xyz[j],xyz[j+1])[1] for j in range(0,len(xyz),4)]
            actual = profile.Profile(course,path)
            t = [(course.locate(p["x"],p["y"])[1],p["t"]) for p in path]
            c.update(actual=diagnose.durations(t,course.length,path[-1]["t"],relay.GATES),
                     gates=map_to_gates(s),brake=[j for j,x in enumerate(s) if actual.at(x)["brake"]>=LOW])
            output.append(c)
    if not output:
        raise ValueError("No complete eligible primary measurements")
    return output


def errors(cases, predictions):
    result = []
    for c,r in zip(cases,predictions,strict=True):
        segments = clock(r,c["gates"])
        delta = [v-u for u,v in zip(c["actual"],segments,strict=True)]
        difference = [v[1]-u for u,v in zip(c["observed"],r["samples"],strict=True)]
        braking = [difference[i] for i in c["brake"]]
        result.append(dict(id=c["id"],line=c["line"],script=c["script_sha256"],telemetry=c["telemetry_sha256"],
                           real_s=c["time_s"],estimated_s=r["estimated_s"],delta_s=r["estimated_s"]-c["time_s"],
                           sectors_s=delta,speed_mae=sum(map(abs,difference))/len(difference),
                           stopping_mae=sum(map(abs,braking))/len(braking)))
    return result


def summarize(rows):
    a = statistics.mean(abs(v["delta_s"]) for v in rows)
    b = statistics.mean(v["delta_s"] for v in rows)
    sectors = list(zip(*(x["sectors_s"] for x in rows),strict=True))
    medians = [statistics.median(c) for c in sectors]
    centered = sum(sum(abs(x-m) for x in c)/len(c) for m,c in zip(medians,sectors,strict=True))
    absolute = sum(sum(abs(x) for x in c)/len(c) for c in sectors)
    braking = statistics.mean(r["stopping_mae"] for r in rows)
    speed = statistics.mean(r["speed_mae"] for r in rows)
    loss = .36*a+.40*centered+.15*absolute+.4*speed+.6*braking
    return dict(loss=loss,mae_s=a,bias_s=b,median_bias_s=medians,centered_s=centered,
                absolute_s=absolute,speed_mae=speed,braking_mae=braking)


def predict(exe,motor,values,cases):
    pred = rollout.predict(exe,motor,values,cases,rollout.TRACE)
    return [errors(cases, forecasts) for forecasts in pred]


def fit(root):
    motor, start = drive_fit.load(root)
    cases = dataset(root)
    print("Training",len(cases))
    engine_file = root/explore.NAME/"offline"/"drive-fit.json"
    log = dict(version=VERSION, prior_sha256=bench.digest(engine_file.read_bytes()), steps=[])
    # Ensure useful grip remains in the braking phase. The original controller model
    # reduced it by up to 50% when entering at the steady cornering limit.
    fitted = replace(start,braking=1.10)
    with horizon.binary() as exe:
        old, revised = predict(exe,motor,[start,fitted],cases)
        log.update(previous=summarize(old), prior=old, one_change=summarize(revised))
        print("Prior",log["previous"])
        print("Brake only",log["one_change"])
        for t in range(SWEEPS):
            previous = fitted
            for key, values in SETTINGS.items():
                menu = list(dict.fromkeys([fitted]+[replace(fitted,**{key:x}) for x in values]))
                results = [summarize(r) for r in predict(exe,motor,menu,cases)]
                chosen = min(range(len(results)),key=lambda i:results[i]["loss"])
                fitted = menu[chosen]
                log["steps"].append(dict(round=t,key=key,choices=[getattr(s,key) for s in menu],
                                         scores=results,selected=chosen))
            print("Pass",t+1,fitted,round(results[chosen]["loss"],4))
            if previous == fitted:
                break
        final, = predict(exe,motor,[fitted],cases)
    log.update(selected=asdict(fitted),updated=summarize(final),measured=final)
    campaign.freeze(root/explore.NAME/"offline"/"brake-fit.json",log)
    print("Final",log["updated"])


def load(root):
    folder = root/explore.NAME/"offline"
    data = bench.read(folder/"brake-fit.json")
    if data["version"] != VERSION or data["prior_sha256"] != bench.digest((folder/"drive-fit.json").read_bytes()):
        raise ValueError("Check original response calibration")
    return drive_fit.load(root)[0],horizon.Settings(**data["selected"])


def check(root, first, last):
    motor, prior = drive_fit.load(root)
    cfg = load(root)[1]
    cases = dataset(root,(),first,last)
    with horizon.binary() as exe:
        old, revised = predict(exe,motor,[prior,cfg],cases)
    log = dict(version=VERSION, first=first,last=last,previous=summarize(old),prior=old,
               updated=summarize(revised),measured=revised)
    campaign.freeze(root/explore.NAME/"offline"/f"brake-check-{first:03d}-{last:03d}.json",log)
    print("Prior",log["previous"])
    print("Later",log["updated"])


def advance(root):
    folder = root/explore.NAME
    files = [folder/"lines"/(p+".json") for p in PROBES]
    examples = [dict(route=horizon.route(bench.read(f)["path"])) for f in files]
    motor, old = drive_fit.load(root)
    new = load(root)[1]
    with horizon.binary() as exe:
        prior, revised = rollout.predict(exe, motor, [old, new], examples)
    rows = []
    for name,file,a,b in zip(PROBES,files,prior,revised,strict=True):
        rows.append(dict(name=name,file_sha256=bench.digest(file.read_bytes()),
                         previous_s=a["estimated_s"],fitted_s=b["estimated_s"]))
        print(name, round(a["estimated_s"],3), round(b["estimated_s"],3))
    campaign.freeze(folder/"offline"/"brake-forecasts.json",
                    dict(version=VERSION,calibration_sha256=bench.digest((folder/"offline"/"brake-fit.json").read_bytes()),
                         forecasts=rows))


def compare(folder, forecasts, rows):
    """Report errors on completed clocks. Include the independent eligibility flag."""
    by_name = {}
    for r in rows:
        if r["stage"]=="search":
            if r["line"] in by_name:
                raise ValueError("Check repeated search case")
            by_name[r["line"]] = r
    comparisons = []
    for v in forecasts:
        name = v["name"]
        p = folder/"lines"/(name+".json")
        if v["file_sha256"]!=bench.digest(p.read_bytes()):
            raise ValueError("The forecast does not cover this geometry")
        r = by_name[name]
        actual = r.get("rolling_lap_s")
        if actual is None:
            raise ValueError("Missing complete rolling clock")
        comparisons.append(dict(name=name,id=r["id"],eligible=evidence.eligible(r),clock_s=actual,
                                previous_error_s=v["previous_s"]-actual,fitted_error_s=v["fitted_s"]-actual))
    return dict(cases=comparisons,**{k:statistics.mean(abs(r[k+"_error_s"]) for r in comparisons)
                                     for k in ("previous","fitted")})


def report(root, name):
    folder = root/explore.NAME
    log = bench.read(folder/"offline"/(name+"-forecasts.json"))
    if log["calibration_sha256"]!=bench.digest((folder/"offline"/(name+"-fit.json")).read_bytes()):
        raise ValueError("Calibration changed after forecasts")
    output = compare(folder, log["forecasts"], evidence.records(folder))
    output.update(version=VERSION,source=log["version"])
    campaign.freeze(folder/"offline"/(name+"-assessment.json"),output)
    print("Completed",len(output["cases"]),"old MAE",output["previous"],"new MAE",output["fitted"])


if __name__=="__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--root",type=Path,default=explore.DEFAULT.parent)
    p.add_argument("--first",type=int,default=9)
    p.add_argument("--last",type=int,default=10)
    p.add_argument("action",choices=("fit","check","predict","assess-drive","assess-brake"))
    args = p.parse_args()
    if args.action == "check":
        check(args.root,args.first,args.last)
    elif args.action == "predict":
        advance(args.root)
    elif args.action.startswith("assess-"):
        report(args.root,args.action.split("-")[1])
    else:
        fit(args.root)
