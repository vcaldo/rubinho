"""Resolve navigation from the actual recording, including old share links."""
import html
import re
from functools import lru_cache
from urllib.parse import parse_qs, urlencode

from tracks import registry


def select(url, db=None):
    query = parse_qs(url.query, keep_blank_values=True, max_num_fields=16)
    if db is not None:
        key = (url.path.split("/")[-1] if url.path.startswith("/laps/") else
               query.get("ids" if url.path == "/analyze" else "compare", [""])[0].split(",")[0])
        if re.fullmatch(r"[0-9]{1,18}", key):
            row = db.execute("SELECT level,layout FROM laps WHERE id=?", (key,)).fetchone()
            if row:
                return registry.resolve(*row)
    track, = query.get("track", [registry.DEFAULT.SLUG])
    layout, = query.get("layout", [registry.DEFAULT.LAYOUT])
    for course in registry.COURSES:
        if track in (course.SLUG, course.LEVEL) and layout == course.LAYOUT:
            return course
    raise ValueError("Unsupported track or layout")


def query(course):
    return urlencode(dict(track=course.SLUG, layout=course.LAYOUT))


def page(template, selected):
    options = []
    sources = {}
    for course in registry.COURSES:
        label = html.escape(registry.metadata(course)["label"])
        active = " selected" if course is selected else ""
        options.append(f'<option value="{html.escape(query(course))}"{active}>{label}</option>')
        url = html.escape(course.DISTRIBUTION)
        name = html.escape(f"{course.NAME} ({course.MAP_VERSION})")
        sources[url] = f'<a href="{url}" target="_blank" rel="noopener">{name} ↗</a>'
    return (template.replace(b"<!-- courses -->", "".join(options).encode())
            .replace(b"<!-- map links -->", " · ".join(sources.values()).encode())
            .replace(b"<!-- course -->", html.escape(registry.metadata(selected)["label"]).encode())
            .replace(b"COURSE_QUERY", html.escape(query(selected)).encode()))


@lru_cache(maxsize=len(registry.COURSES))
def outline(course):
    """Turn the same reference used for timing into a small, aspect-correct hero map."""
    track = registry.calibration(course)
    points = [(p[0], -p[1]) for p in track.segments]
    x, y = zip(*points)
    cx, cy = (max(x) + min(x)) / 2, (max(y) + min(y)) / 2
    wide = max(x) - min(x) >= max(y) - min(y)
    if not wide:
        points = [(-v, u) for u, v in points]
        cx, cy = -cy, cx
        x, y = y, x
    scale = min(404 / (max(x) - min(x)), 249 / (max(y) - min(y)))

    def project(p):
        return 225 + (p[0] - cx) * scale, 147.5 + (p[1] - cy) * scale

    path = " ".join(f"{u:.1f},{v:.1f}" for u, v in map(project, points[::3]))
    start, _ = track.locate(course.GP_GATE["x"], course.GP_GATE["y"])
    a, b = project(points[start])
    return f"""<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 450 295">
<defs><path id="line" d="M{path}Z" stroke-linejoin="round" fill="none"/></defs>
<use href="#line" stroke="#55ffb4" stroke-opacity=".06" stroke-width="26"/>
<use href="#line" stroke="#55ffb4" stroke-opacity=".15" stroke-width="12"/>
<use href="#line" stroke="#69fabb" stroke-width="4"/>
<circle cx="{a:.1f}" cy="{b:.1f}" r="7" stroke="#10221f" stroke-width="3" fill="white"/>
</svg>""".encode()
