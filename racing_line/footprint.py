"""Build a self-contained, measured wheel diagram for each initial seam reference."""
import argparse
import html
import math
from pathlib import Path
from string import Template

from dashboard.catalog import MAX_GAP
from dashboard.track import MARGIN
from . import archive, bench, control, evidence, excursions, geometry as geo, limits, profile, response

TEMPLATE = Path(__file__).with_suffix(".html")
SPAN = 38  # m along the calibration either side of the illustrated frame
HALF_WIDTH = 15  # m, minimum horizontal field of view
SCALE = 330  # drawing units from the center of the diagram to its side
MATERIALS = {"paving": "#263438", "grass": "#203f34", "gravel": "#635440", "kerb": "#80483d"}


def pick(root, rows, events):
    """Show one inspectable instant, preserving the complete counts in the source table."""
    references = {r["id"]: r for r in rows if r["stage"] == "reference"}
    finished = {key: next(lap for lap in row["laps"] if lap["start"] == "rolling")
                for key, row in references.items() if any(p["start"] == "rolling" for p in row["laps"])}
    if not finished:
        return None
    exits = [e for e in events if e["id"] in finished and e["start"] == "rolling" and e["time_s"] is not None]
    if exits:
        deepest = max(exits, key=lambda e: e["all_tyres_beyond_m"])
        ident, clock = deepest["id"], deepest["deepest_s"]
    else:
        uncertain = [(k, e["start_s"]) for k, lap in finished.items() for e in lap["events"]
                     if e["kind"] == "unresolved"]
        if uncertain:
            ident, clock = uncertain[0]
        else:
            ident = min(finished, key=lambda k: finished[k]["min_support_m"] if
                        finished[k]["min_support_m"] is not None else math.inf)
            clock = None
    source = references[ident]
    points = excursions.points(root, source, finished[ident])
    if clock is not None:
        p = next(p for p in points if p["t"] == clock)
    else:
        track = archive.calibration(root)

        def support(point):
            found = track.locate(point["x"], point["y"])
            value = limits.frame(track, point, found[0] if found else None)[2]
            return value if value is not None else math.inf

        p = min(points, key=support)
    return source, points, p


def fragments(points, origin, extent, close=False):
    """Keep polygon order in the drawing. Projection can jump at the inside of a tight turn."""
    fragment = []
    for p, q in zip(points, points[1:] + (points[:1] if close else [])):
        a, b = geo.xy(p), geo.xy(q)
        outside = (min(a.real, b.real) > origin.real + extent or max(a.real, b.real) < origin.real - extent
                   or min(a.imag, b.imag) > origin.imag + extent or max(a.imag, b.imag) < origin.imag - extent)
        gap = "t" in p and "t" in q and not 0 < q["t"] - p["t"] <= MAX_GAP
        if outside or gap:
            if fragment:
                yield fragment
                fragment = []
        else:
            if not fragment:
                fragment.append(a)
            fragment.append(b)
    if fragment:
        yield fragment


def nearby_sections(course, station):
    selected = []
    for section, segment in zip(course.sections, course.segments, strict=True):
        ds = math.remainder(segment[5] - station, course.length)
        if abs(ds) < SPAN:
            a, b, x, y, known = section
            selected.append((ds, complex(a, b), complex(x, y), known))
    return sorted(selected, key=lambda item: item[0])


def local_map(course, index, station, point, measured, target):
    """Project the world onto a square view with reference progress pointing up."""
    x, y, nx, ny, _, start = course.segments[index]
    forward = complex(nx, ny)
    origin = complex(x, y) + forward * math.remainder(station - start, course.length)
    x, y = origin.real, origin.imag
    hubs = [geo.xy(w) for w in point.get("wheels", {}).values() if "x" in w and "y" in w
            and abs(geo.xy(w) - geo.xy(point)) < limits.MAX_HUB_DISTANCE]
    size = max(HALF_WIDTH, max([abs(p - origin) for p in [geo.xy(point), *hubs]]) + 4)
    factor = SCALE / size

    def project(p):
        return (SCALE - factor * geo.dot(p - origin, 1j * forward),
                SCALE - factor * geo.dot(p - origin, forward))

    def path(seq):
        return "M" + " ".join(f"{a:.1f},{b:.1f}" for a, b in map(project, seq))

    sections = nearby_sections(course, station)
    shapes = ['<svg viewBox="0 0 660 660" role="img" aria-label="Wheel positions at the selected frame">',
              '<rect width="660" height="660" fill="#141e21"/>']
    # Preserve the parity rule used by Terrain. A disjoint bounding box contributes no fill.
    extent = math.sqrt(2) * size
    for kind, color in MATERIALS.items():
        loops = []
        for loop in course.outlines.get(kind, []):
            if (max(p[0] for p in loop) < x - extent or min(p[0] for p in loop) > x + extent
                    or max(p[1] for p in loop) < y - extent or min(p[1] for p in loop) > y + extent):
                continue
            loops.append(path([complex(*q) for q in loop]) + "Z")
        if loops:
            shapes.append(f'<path fill="{color}" fill-rule="evenodd" d="{"".join(loops)}"/>')
    strip = [row[1] for row in sections] + [row[2] for row in reversed(sections)]
    shapes.append(f'<path fill="#344348" d="{path(strip)}Z"/>')
    for edge in (1, 2):
        for a, b in zip(sections, sections[1:]):
            dash = "" if a[3] and b[3] else ' stroke-dasharray="6 4"'
            shapes.append(f'<path fill="none" stroke="#f4f3e7" stroke-width="2.8"{dash} '
                          f'd="{path([a[edge], b[edge]])}"/>')
    planned = "".join(map(path, fragments(target, origin, extent, close=True)))
    driven = "".join(map(path, fragments(measured, origin, extent)))
    if planned:
        shapes.append(f'<path fill="none" stroke="#ffd28c" stroke-dasharray="12 7" stroke-width="3.2" d="{planned}"/>')
    if driven:
        shapes.append(f'<path fill="none" stroke="#71e6bf" stroke-width="3" d="{driven}"/>')
    px, py = project(geo.xy(point))
    shapes.append(f'<circle cx="{px:.1f}" cy="{py:.1f}" r="5" fill="#71e6bf" stroke="#122023" stroke-width="2"/>')
    markers = []
    values = []
    for key in limits.WHEELS:
        w = point.get("wheels", {}).get(key, {})
        if ("x" not in w or "y" not in w or w.get("width", 0) <= 0
                or abs(geo.xy(w) - geo.xy(point)) >= limits.MAX_HUB_DISTANCE):
            values.append((key, "Unknown", None, None))
            continue
        hub = geo.xy(w)
        a, b = project(hub)
        margin = course.clearance(w["x"], w["y"], index)
        contact = margin + w["width"] / 2 if margin is not None else None
        load = w.get("load", 0)
        values.append((key, w.get("surface", "unknown"), load, contact))
        color = ("#90a0a6" if load <= 0 else "#ffd28c" if contact is None else
                 "#ff7974" if contact < -MARGIN else "#eac966" if contact < 0 else "#e6f4f1")
        # A marker identifies a measured hub. Its screen radius is not a tyre width.
        pos = a + (-13 if key.endswith("L") else 13)
        anchor = "end" if key.endswith("L") else "start"
        markers.append(f'<circle cx="{a:.1f}" cy="{b:.1f}" r="6.3" fill="{color}" stroke="#142025" stroke-width="2"/>'
                       f'<text x="{pos:.1f}" y="{b+5:.1f}" text-anchor="{anchor}" class="hub">{key}</text>')
    shapes += markers
    end = 24 + 5 * factor
    shapes += [f'<path d="M24 625v6H{end:.1f}v-6" fill="none" stroke="#eef3ef" stroke-width="2"/>',
               '<text x="24" y="615" class="hub">5 m</text>',
               '<path d="M622 60V26m-8 9 8-10 8 10" stroke="#e5eeec" stroke-width="2" fill="none"/>',
               '<text x="600" y="37" text-anchor="end" class="hub">Travel</text></svg>']
    return "".join(shapes), values


def article(entry):
    root, source = Path(entry["work"]), Path(entry["input"])
    rows = evidence.records(root)
    control.verify(root, source, rows)
    refs = [r for r in rows if r["stage"] == "reference"]
    ident = html.escape(entry["id"], quote=True)
    label = html.escape(" · ".join(filter(None, (entry.get("vehicle"), entry.get("configuration")))))
    eligible = sum(evidence.eligible(row) for row in refs)
    title = (f'<article id="{ident}"><h2>{ident} <small>{label}</small></h2>'
             f'<p class="meta">{eligible} eligible rolling laps from {len(refs)} reference starts.</p>')
    events = list(excursions.excursions(entry["id"], root))
    picked = pick(root, refs, events)
    if picked is None:
        return title + "<p>No completed rolling trace is available.</p></article>"
    row, measured, p = picked
    course = archive.calibration(root)
    found = course.locate(p["x"], p["y"])
    if not found:
        return title + "<p>The selected frame has no reliable projection.</p></article>"
    index, station = found
    hits, outside, overlap, pit, _ = limits.frame(course, p, index)
    requested = response.target(root, source, row)
    drawing, wheels = local_map(course, index, station, p, measured, requested)
    group = next((f"Turn {n} · {name}" for a, b, n, name in profile.SECTORS if a <= station < b), "Gate")
    amount = "Unavailable" if overlap is None else f"{overlap:+.3f} m"
    if "exit" in hits:
        kind, caption = "exit", "Deepest rolling exit"
    elif "unresolved" in hits:
        kind, caption = "unknown", "First unresolved frame"
    else:
        kind, caption = "clean", "Smallest measured support"
    details = [f'<div class="summary"><p class="{kind} tag">{caption}</p><h3>{group}</h3>',
               '<dl>', f'<dt>Station</dt><dd>{station:,.1f} m</dd>',
               f'<dt>Elapsed</dt><dd>{p["t"]:.3f} s</dd>', f'<dt>Speed</dt><dd>{p["v"]*3.6:.1f} km/h</dd>',
               f'<dt>Tyres beyond tolerance</dt><dd>{outside} / 4</dd>',
               f'<dt>Best supporting contact</dt><dd>{amount}</dd></dl>',
               '<table><thead><tr><th>Hub</th><th>Surface</th><th>Load (N)</th><th>Edge (m)</th></tr></thead><tbody>']
    for name, material, load, margin in wheels:
        force = f"{load:,.0f}" if load is not None else "—"
        edge = "—" if margin is None else f"{margin:+.3f}"
        details.append(f"<tr><td>{name}</td><td>{html.escape(material)}</td><td>{force}</td><td>{edge}</td></tr>")
    details.append("</tbody></table>")
    if pit:
        details.append("<p>Dashed edges indicate ambiguous pit geometry. Here the support test requires a whole "
                       "loaded asphalt tyre inside the common corridor, with the extra 0.35 m reserve.</p>")
    details.append(f'<p>Rolling clock {row["rolling_lap_s"]:.3f} s. '
                   f'{"Eligible" if evidence.eligible(row) else "Ineligible"}.</p>'
                   f'<code>{html.escape(row["id"])}</code></div>')
    return title + '<div class="frame">' + drawing + "".join(details) + "</div></article>"


def build(manifest):
    entries = [e for e in bench.read(manifest)["samples"] if e["eligible"]
               and (Path(e["work"]) / "protocol.json").exists()]
    nav = "".join(f'<a href="#{html.escape(e["id"], quote=True)}">{html.escape(e["id"])}</a>' for e in entries)
    template = Template(TEMPLATE.read_text(encoding="utf-8"))
    report = template.substitute(nav=nav, articles="\n".join(map(article, entries)))
    target = manifest.parent / "reference-map.html"
    target.write_text(report, encoding="utf-8", newline="\n")
    print(f"Rendered {len(entries)} reference entries in {target}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", type=Path, default=Path("experiments/samples.json"))
    build(parser.parse_args().manifest)
