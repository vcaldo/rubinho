"""Create a printable brake-point sheet from the same validation lap as the interactive map."""
import argparse
import csv
import html
import math
from pathlib import Path
from string import Template

from dashboard.catalog import MAX_GAP
from . import archive, control, evidence, profile

TEMPLATE = Path(__file__).with_suffix(".html")
JOIN = 0.25  # s between brake samples, merging brief pedal releases
BRAKE_TIME = 0.55  # s of applied braking to show an episode
LOOKAHEAD = 2.75  # s after the last brake sample to look for minimum speed
POWER_TIME = 0.30  # s of continuous throttle above the threshold
MATCH = 35  # m maximum brake-onset change across validation starts
SCALE = 0.40  # SVG units per metre on the course overview
PAD = 26  # SVG units for markers near the edge


def episodes(path):
    """Use measured samples, keeping short release gaps out of the brake duty."""
    pulses = []
    for i, p in enumerate(path):
        if i and not 0 < p["t"] - path[i - 1]["t"] <= MAX_GAP:
            raise ValueError("A brake sheet requires continuous telemetry")
        if p["brake"] >= profile.BRAKE:
            if not pulses or p["t"] - path[pulses[-1][-1]]["t"] > JOIN:
                pulses.append([])
            pulses[-1].append(i)
    pulses = [indices for indices in pulses
              if sum(path[i + 1]["t"] - path[i]["t"] for i in indices if i + 1 < len(path)) >= BRAKE_TIME]
    for j, indices in enumerate(pulses):
        begin, end = indices[0], indices[-1]
        stop = pulses[j + 1][0] if j + 1 < len(pulses) else len(path)
        # A speed minimum can occur well after the brakes release on a long bend.
        low = min((i for i in range(end, stop) if path[i]["t"] - path[end]["t"] <= LOOKAHEAD),
                  key=lambda i: path[i]["v"])
        throttle = None
        for i in range(low, stop):
            if path[i]["throttle"] < profile.THROTTLE:
                throttle = None
            elif throttle is None:
                throttle = i
            elif path[i]["t"] - path[throttle]["t"] >= POWER_TIME:
                break
        else:
            throttle = None
        yield begin, end, low, throttle, max(path[i]["brake"] for i in indices)


def measure(course, path, ident):
    def station(index):
        if index is None:
            return None
        point = path[index]
        return course.locate(point["x"], point["y"])[1]

    for start, last, low, full, peak in episodes(path):
        s = station(low)
        number, name = next((num, name) for a, b, num, name in profile.SECTORS if a <= s < b)
        first, slow = path[start], path[low]
        yield dict(id=ident, turn=number, name=name, brake_m=station(start), release_m=station(last),
                   low_m=s, power_m=station(full), entry_kmh=first["v"] * 3.6, low_kmh=slow["v"] * 3.6,
                   entry_gear=first["gear"], low_gear=slow["gear"], peak_brake_pct=peak * 100,
                   brake_x=first["x"], brake_y=first["y"], brake_s=first["t"], low_s=slow["t"])


def comparable(selected, histories, length):
    """Count only unique nearby episodes in the same turn to describe repeatability."""
    for item in selected:
        near = []
        for runs in histories:
            matches = [r for r in runs if r["turn"] == item["turn"] and
                       abs(math.remainder(r["brake_m"] - item["brake_m"], length)) <= MATCH]
            if len(matches) == 1:
                near.append(matches[0])
        yield dict(item, repeats=len(near), total=len(histories),
                   earliest_m=min((p["brake_m"] for p in near), default=None),
                   latest_m=max((p["brake_m"] for p in near), default=None))


def overview(course, rows):
    left, top = min(p[0] for p in course.segments), max(p[1] for p in course.segments)
    width = 2 * PAD + SCALE * (max(p[0] for p in course.segments) - left)
    height = 2 * PAD + SCALE * (top - min(p[1] for p in course.segments))

    def project(x, y):
        return PAD + SCALE * (x - left), PAD + SCALE * (top - y)

    pts = " ".join(f"{a:.1f},{b:.1f}" for a, b in (project(*p[:2]) for p in course.segments))
    parts = [f'<svg viewBox="0 0 {width:.1f} {height:.1f}" role="img" aria-label="Brake onsets around the circuit">',
             f'<path d="M{pts}Z" stroke="#64797a" stroke-width="5.5" stroke-linejoin="round" fill="none"/>']
    # Plot the calibrated station so each marker sits on the schematic centerline.
    for i, row in enumerate(rows):
        node = min(course.segments, key=lambda p: abs(p[-1] - row["brake_m"]))
        x, y = project(*node[:2])
        parts.append(f'<g transform="translate({x:.1f} {y:.1f})"><title>Turn {row["turn"]}, '
                     f'{row["brake_m"]:.1f} m</title><circle r="11.5" fill="#b74321" stroke="#fff" stroke-width="2"/>'
                     f'<text y="4.3" text-anchor="middle" fill="#fff">{i + 1}</text></g>')
    x, y = project(*course.segments[0][:2])
    parts.append(f'<g transform="translate({x:.1f} {y:.1f})"><path d="M-9 -3L9 3" stroke="#102c31" '
                 f'stroke-width="3"/><text x="15" y="6" fill="#123d44">0 m</text></g></svg>')
    return "".join(parts)


def render(course, rows, result, ident):
    cards, table = [], []

    def gear(g):
        return "N" if g == 0 else str(g)

    for i, p in enumerate(rows, 1):
        turn = f'T{p["turn"]}'
        power = "—" if p["power_m"] is None else f'{p["power_m"]:,.0f} m'
        spread = "—" if p["earliest_m"] is None else f'{p["earliest_m"]:,.1f}–{p["latest_m"]:,.1f}'
        cards.append(f'<li><b>{i}</b><span><strong>{turn}</strong> · {p["name"]}'
                     f'<small>{p["entry_kmh"]:.0f} → {p["low_kmh"]:.0f} km/h'
                     f' &nbsp; Gear {gear(p["entry_gear"])} → {gear(p["low_gear"])}</small></span>'
                     f'<span><strong>{p["brake_m"]:,.0f} m</strong><small>Power {power}</small></span></li>')
        table.append(f'<tr><th scope="row">{turn}</th><td>{p["brake_m"]:,.1f}</td>'
                     f'<td>{p["release_m"]:,.1f}</td><td>{p["low_m"]:,.1f}</td>'
                     f'<td>{p["peak_brake_pct"]:.0f}%</td><td>{spread}</td>'
                     f'<td>{p["repeats"]}/{p["total"]}</td></tr>')
    return Template(TEMPLATE.read_text(encoding="utf-8")).substitute(
        diagram=overview(course, rows), cards="".join(cards), table="".join(table), ident=html.escape(ident),
        line=html.escape(result["line"]), baseline=f'{result["base_s"]:.3f}', candidate=f'{result["candidate_s"]:.3f}')


def build(work, source, series):
    records = evidence.records(work)
    control.verify(work, source, records)
    course = archive.calibration(work)
    stage = "validation-" + series
    candidates = [r for r in records if r["stage"] == stage and r["line"] != "seam" and evidence.eligible(r)]
    if not candidates or not (result := evidence.validation(records, candidates[0]["line"], stage))["confirmed"]:
        raise ValueError("Choose a confirmed alternating validation against seam")
    selected = profile.representative(candidates, result["line"])
    histories = {r["id"]: list(measure(course, profile.measured(work, r)["path"], r["id"])) for r in candidates}
    rows = list(comparable(histories[selected["id"]], list(histories.values()), course.length))
    if not rows:
        raise ValueError("No substantial braking episodes on the selected lap")
    page = render(course, rows, result, selected["id"])
    with (work / "braking.csv").open("w", encoding="utf-8", newline="") as file:
        writer = csv.DictWriter(file, rows[0].keys(), lineterminator="\n")
        writer.writeheader()
        for row in rows:
            writer.writerow({key: round(value, 4) if isinstance(value, float) else value
                             for key, value in row.items()})
    (work / "braking.html").write_text(page, encoding="utf-8", newline="\n")
    print(f'{len(rows)} brake points from {selected["id"]} in {work}')


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--work", type=Path, required=True)
    parser.add_argument("--lap", type=Path, required=True)
    parser.add_argument("--series", required=True)
    args = parser.parse_args()
    build(args.work, args.lap, args.series)
