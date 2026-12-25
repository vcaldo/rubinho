"""Export an open list of geometry points. lapLab closes the loop for the game."""
from dataclasses import asdict

from bench import ai as ai_lap
from shared import telemetry
from . import bench, geometry as geo, limits, pace, solver

SCHEMA = "rubinho.line/1"
MAX_SPACING = 16.0  # m, reject large shortcuts between nodes


def resample(path, rows, first, spacing):
    if not ai_lap.SCRIPT_SPACING + 0.05 <= spacing <= MAX_SPACING:
        raise ValueError(f"Choose spacing between {ai_lap.SCRIPT_SPACING + 0.05} and {MAX_SPACING} m")
    grid, directions = geo.distances(path), geo.tangents(path)
    heights = [r.height for r in rows]
    heights[0] = first["z"]
    count = round(grid[-1] / spacing)
    points = [{k: first[k] for k in ("x", "y", "z", "dir", "up")}]
    for i in range(1, count):
        s = grid[-1] * i / count
        p = geo.cubic(grid, path, directions, s)
        points.append(dict(x=round(p.real, 3), y=round(p.imag, 3),
                           z=round(geo.interpolate(grid, heights, s), 3)))
    if len(ai_lap.script_from_lap({"path": points})) != count:
        raise ValueError("Script points would be dropped. Increase the spacing slightly")
    return points


def geometry_check(data, original, track):
    """Fail before launch if the candidate changes the gate, direction or circuit."""
    points = data["path"]
    if not points or len(ai_lap.script_from_lap(data)) != len(points):
        raise ValueError("Invalid candidate spacing")
    if any(points[0].get(k) != original["path"][0].get(k) for k in ("x", "y", "z", "dir", "up")):
        raise ValueError("The original placement and gate must be preserved")
    progress, minimum = 0.0, float("inf")
    prev = None
    for i, p in enumerate(points):
        if (set(p) != ({"x", "y", "z", "dir", "up"} if i == 0 else set("xyz"))
                or not all(telemetry.finite(p[k]) for k in "xyz")):
            raise ValueError("Expected finite geometry only")
        a, b = geo.xy(p), geo.xy(points[(i + 1) % len(points)])
        if abs(b - a) > MAX_SPACING + 0.1:
            raise ValueError("Excessive chord length")
        # Inspect the actual polygon, including the closing chord, between script points.
        n = int(abs(b - a)) + 1
        for j in range(n):
            point = a + (b - a) * (j / n)
            found = track.locate(point.real, point.imag)
            if found is None:
                raise ValueError("Unprojectable candidate")
            index, s = found
            if geo.dot(b - a, complex(*track.segments[index][2:4])) <= 0:
                raise ValueError("A candidate reversed direction")
            if prev is None:
                first = s
            else:
                ds = s - prev
                progress += ds - round(ds / track.length) * track.length
            prev = s
            margin = track.clearance(point.real, point.imag, index)
            if margin is None:
                margin = limits.pit_clearance(track, point.real, point.imag, index)
                if margin is None or margin <= 0:
                    raise ValueError(f"Unverified target near the pits at {s:.1f} m")
                continue
            if margin is not None:
                minimum = min(minimum, margin)
                if margin < 0:
                    raise ValueError(f"Target beyond a painted edge at {s:.1f} m")
    ds = first - prev
    progress += ds - round(ds / track.length) * track.length
    if abs(progress - track.length) > 0.1:
        raise ValueError("The candidate must complete one circuit")
    return round(minimum, 3)


def build(source, track, recipe=solver.Recipe(), model=None):
    _, original = ai_lap.load_lap(source)
    rows = geo.corridor(original, track)
    first = original["path"][0]
    path = solver.smooth(rows, first, recipe)
    if model is not None:
        approximation = pace.Model(rows, first, recipe, model)
        variables = approximation.optimize(approximation.initial(path))
        path = approximation.line(variables)
    points = resample(path, rows, first, recipe.spacing)
    result = line_data(source, original, points, track, recipe)
    if model is not None:
        result["pace"] = asdict(model)
        result["proxy_s"] = round(approximation.evaluate(variables, 0)[1], 4)
    return result


def line_data(source, original, points, track, recipe):
    # ai_lap expects the recorded lap's metadata. Only path describes the new target.
    result = dict(schema=SCHEMA, level=bench.LEVEL, source_file=source.name,
                  source_sha256=bench.digest(source.read_bytes()), recipe=asdict(recipe),
                  info={k: original["info"][k] for k in ("distance_m", "time_s")}, path=points)
    result["minimum_stripe_m"] = geometry_check(result, original, track)
    result["length_m"] = round(sum(map(telemetry.distance, points, points[1:] + points[:1])), 3)
    return result


def save(path, data):
    if path.exists() and bench.read(path) != data:
        raise ValueError(f"Use a new name. Refusing to replace {path.name}")
    path.parent.mkdir(parents=True, exist_ok=True)
    telemetry.write_json(path, data)
    print(f"{path.name} {len(data['path'])} points, {data['length_m']:.1f} m,"
          f" min painted clearance {data['minimum_stripe_m']:.2f} m")
