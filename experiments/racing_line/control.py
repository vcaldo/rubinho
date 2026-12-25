"""Verify the sole geometry difference in the two control groups."""
import json
import math
import statistics

from bench import ai as ai_lap
from beamng import outlap
from . import bench, evidence, geometry, profile

SEAM_SPLITS = (-2, -1, 0, 1)  # 100 m reference bins spanning 4200 m through 200 m
CHART_DISTANCE = range(-150, 251, 2)  # m relative to the timing gate on the reference


def heading_change(points, i):
    a = geometry.xy(points[i]) - geometry.xy(points[i - 1])
    b = geometry.xy(points[i + 1]) - geometry.xy(points[i])
    return math.degrees(math.atan2(geometry.cross(a, b), geometry.dot(a, b)))


def check_script(points, record):
    text = ai_lap.lua_points(points)
    if record["script_sha256"] != bench.digest(text.encode()):
        raise ValueError(f"Unexpected script in {record['id']}")
    if "target_sha256" in record:
        target = json.dumps(ai_lap.target_line(points), separators=(",", ":"), allow_nan=False)
        if record["target_sha256"] != bench.digest(target.encode()):
            raise ValueError(f"Unexpected saved target in {record['id']}")


def geometry_report(original):
    raw = ai_lap.script_from_lap(original)
    smooth = ai_lap.smooth_seam(raw)
    shifts = [abs(geometry.xy(a) - geometry.xy(b)) for a, b in zip(raw, smooth, strict=True)]
    if raw[0] != smooth[0] or any(a["z"] != b["z"] for a, b in zip(raw, smooth)):
        raise ValueError("Seam control changed placement or height")
    changes = [i for i, d in enumerate(shifts) if d > 0]
    sent = [[dict(zip("xyz", point)) for point in ai_lap.target_line(sequence)] for sequence in (raw, smooth)]
    return dict(points=len(raw), moved=len(changes), max_shift_m=max(shifts),
                changed_indices=changes, raw_turns_deg=[heading_change(raw, i) for i in (-1, 0)],
                seam_turns_deg=[heading_change(smooth, i) for i in (-1, 0)],
                sent_raw_turns_deg=[heading_change(sent[0], i) for i in (-1, 0)],
                sent_seam_turns_deg=[heading_change(sent[1], i) for i in (-1, 0)])


def verify(folder, source, rows):
    """Check the hashed Lua serialization and saved XYZ for every recorded attempt."""
    spec = bench.read(folder / "protocol.json")
    if bench.digest(source.read_bytes()) != spec["source_sha256"]:
        raise ValueError("Source recording changed")
    raw = ai_lap.script_from_lap(ai_lap.load_lap(source)[1])
    scripts = {"base": raw}
    for r in rows:
        key = r["line"]
        if key not in scripts:
            if key == "seam":
                scripts[key] = ai_lap.smooth_seam(raw)
            else:
                data = bench.read(folder / "lines" / (key + ".json"))
                if data["source_sha256"] != spec["source_sha256"]:
                    raise ValueError(f"Wrong source in {key}")
                scripts[key] = ai_lap.script_from_lap(data)
        check_script(scripts[key], r)
        if "outlap" in r and r["outlap"] != outlap.plan(scripts[key], spec["settings"].get("short_start_m")):
            raise ValueError(f"Unexpected placement in {r['id']}")
    evidence.check_series(rows)


def measurements(folder, source, rows):
    verify(folder, source, rows)
    result = geometry_report(ai_lap.load_lap(source)[1])
    result.update(evidence.control(rows))
    for key, stage in (("base", "reference"), ("seam", "seam-control")):
        samples = []
        for r in rows:
            if r["stage"] != stage or not evidence.eligible(r):
                continue
            lap = profile.measured(folder, r)
            splits = evidence.rolling(r)["splits_s"]
            values = [splits[i] for i in SEAM_SPLITS]
            samples.append(dict(id=r["id"], rolling_s=r["rolling_lap_s"],
                                stored_hz=round((len(lap["path"]) - 1) / r["rolling_lap_s"], 2),
                                run_damage=r["damage"], run_peak_kmh=r["top_speed_kmh"],
                                min_support_m=evidence.rolling(r)["min_support_m"],
                                start_kmh=round(lap["path"][0]["v"] * 3.6, 3),
                                finish_kmh=round(lap["path"][-1]["v"] * 3.6, 3),
                                seam_window_s=round(sum(values), 4) if None not in values else None))
        if samples:
            result[key + "_runs"] = samples
            for name in ("start_kmh", "finish_kmh", "seam_window_s"):
                values = [s[name] for s in samples if s[name] is not None]
                result[key + "_median_" + name] = statistics.median(values) if values else None
    return result


def chart(folder, source, rows, course):
    """Plot observed speed and brake response either side of the unchanged timing gate."""
    first = ai_lap.load_lap(source)[1]["path"][0]
    origin = course.locate(first["x"], first["y"])[1]
    output = ['''<svg xmlns="http://www.w3.org/2000/svg" width="1000" height="510" viewBox="0 0 1000 510"
 role="img" aria-labelledby="title description">
<title id="title">Gheo Interlagos · Isolating the join on the finish straight</title>
<desc id="description">Median rolling speed and applied brake position versus signed distance from the timing gate. Each line uses one sample per run at each distance.</desc>
<style>
text{font-family:Segoe UI,Arial,sans-serif;fill:#d7e0e1;font-size:14px}
.axis{fill:#abbcbd;font-size:13px;font-variant-numeric:tabular-nums}
.head{font-size:23px;fill:white;font-weight:600}
</style>
<rect width="1000" height="510" rx="14" fill="#141e21"/>
<text x="34" y="41" class="head">Braking on the finish straight</text>
<text x="34" y="69">Rolling laps · medians of the nearest measured samples at each distance</text>
<text x="34" y="106">Speed, km/h</text><text x="34" y="340">Applied brake, %</text>''']

    def x(s):
        return 84 + 2.15 * (s + 150)

    for s in range(-150, 251, 50):
        color = "#c5d3d5" if s == 0 else "#304146"
        output.append(f'<path d="M{x(s)} 120 V435" stroke="{color}" stroke-dasharray="4 4"/>')
        output.append(f'<text x="{x(s)}" y="457" class="axis" text-anchor="middle">{s:+d}</text>')
    for value, y in ([(v, 300 - (v - 60) * 1.4) for v in (60, 90, 120, 150, 180)]
                     + [(v, 435 - 0.8 * v) for v in (0, 50, 100)]):
        output.append(f'<path d="M84 {y} H944" stroke="#304146"/>')
        output.append(f'<text x="66" y="{y+5}" class="axis" text-anchor="end">{value}</text>')
    output.append(f'<text x="{x(0)}" y="106" text-anchor="middle">Timing gate</text>')
    for i, (stage, label, colour) in enumerate((("reference", "Original", "#ffac73"),
                                               ("seam-control", "Seam only", "#76f6c2"))):
        profiles = [profile.Profile(course, profile.measured(folder, r)["path"])
                    for r in rows if r["stage"] == stage and evidence.eligible(r)]
        if len(profiles) < evidence.MIN_RUNS:
            raise ValueError(f"Missing control laps for {label}")
        pos = 653 + i * 143
        dash = 'stroke-dasharray="8 5"' if i == 0 else ""
        output.append(f'<path d="M{pos} 37 h30" stroke="{colour}" stroke-width="3" {dash}/>')
        output.append(f'<text x="{pos+37}" y="42">{label} ({len(profiles)})</text>')
        samples = [[p.at(origin + d) for p in profiles] for d in CHART_DISTANCE]
        for field in ("v", "brake"):
            coords = []
            for d, group in zip(CHART_DISTANCE, samples):
                v = statistics.median(sample[field] for sample in group)
                y = 300 - (3.6 * v - 60) * 1.4 if field == "v" else 435 - 80 * v
                coords.append(f"{x(d):.1f},{y:.1f}")
            output.append(f'<polyline points="{" ".join(coords)}" fill="none" stroke="{colour}"'
                          f' stroke-width="3" stroke-linejoin="round" {dash}/>')
    output.append('<text x="514" y="489" text-anchor="middle">Reference distance from the gate, m</text></svg>')
    (folder / "seam.svg").write_text("\n".join(output), encoding="utf-8", newline="\n")
