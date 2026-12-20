"""Build a self-contained HTML reference from one real validation lap."""
import csv
import json
from pathlib import Path

import ai_lap
from . import bench, evidence, profile

TEMPLATE = Path(__file__).with_name("guide.html")
REFERENCE_STEP = 1  # m between samples of the speed chart
SCALE = 100  # centimetres per metre for compact map coordinates


def points(path):
    return [[round(p["x"] * SCALE), round(p["y"] * SCALE)] for p in path]


def pedal(point, name):
    return round(point[name] * 100) if name in point else None


def payload(track, source, candidate, measured, base, result):
    recorded = profile.Profile(track, measured["path"])
    control = profile.Profile(track, base["path"])
    samples = []
    for s in range(0, round(track.length), REFERENCE_STEP):
        p, b = recorded.at(s), control.at(s)
        samples.append([round(p["x"] * SCALE), round(p["y"] * SCALE), round(p["v"] * 3.6, 1),
                        round(b["v"] * 3.6, 1), p.get("gear"), pedal(p, "brake"), pedal(p, "throttle"),
                        round(p["lateral"], 2), b.get("gear"), pedal(b, "brake"), pedal(b, "throttle")])
    return dict(sections=track.sections, outlines=track.outlines, scale=SCALE,
                source=points(source["path"]), target=points(candidate["path"]),
                driven=points(measured["path"]), baseline=points(base["path"]), samples=samples, turns=list(recorded.corners()),
                time=measured["info"]["time_s"], id=measured["run_id"], base_id=base["run_id"],
                vehicle=measured["configuration"], comparison=result)


def build(folder, source, course, key, series):
    rows = evidence.records(folder)
    result = evidence.validation(rows, key, series)
    if not result["confirmed"]:
        raise ValueError("Complete the alternating validation first")
    group = [r for r in rows if r["stage"] == series]
    chosen = profile.representative(group, key)
    measured = profile.measured(folder, chosen)
    base = profile.measured(folder, profile.representative(group, result["base"]))
    candidate = bench.read(folder / "lines" / f"{key}.json")
    if bench.digest(source.read_bytes()) != candidate["source_sha256"]:
        raise ValueError("Wrong human source for the driver's reference")
    data = payload(course, ai_lap.load_lap(source)[1], candidate, measured, base, result)
    text = json.dumps(data, separators=(",", ":"), allow_nan=False).replace("<", "\\u003c")
    html = TEMPLATE.read_text(encoding="utf-8").replace("__RUBINHO_DATA__", text)
    (folder / "drive.html").write_text(html, encoding="utf-8", newline="\n")
    with (folder / "corners.csv").open("w", newline="", encoding="utf-8") as file:
        writer = csv.DictWriter(file, data["turns"][0].keys(), lineterminator="\n")
        writer.writeheader()
        writer.writerows(data["turns"])
    print(f"Driver reference from {measured['run_id']} saved in {folder}")
