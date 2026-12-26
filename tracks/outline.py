"""Shared calibrated circuit drawing for the website and installer."""
from functools import lru_cache

from tracks import registry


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
