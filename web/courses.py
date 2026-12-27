"""Resolve navigation from the actual recording, including old share links."""
import html
import re
from urllib.parse import parse_qs, urlencode

from tracks import registry
from tracks.outline import outline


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
    if "layout" not in query and sum(track in (c.SLUG, c.LEVEL) for c in registry.COURSES) > 1:
        raise registry.UnsupportedCourse("Choose a layout")
    layout, = query.get("layout", [registry.DEFAULT.LAYOUT])
    for course in registry.COURSES:
        if track in (course.SLUG, course.LEVEL) and layout == course.LAYOUT:
            return course
    raise registry.UnsupportedCourse("Unsupported track or layout")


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
