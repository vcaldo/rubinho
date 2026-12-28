"""Bounded public views of immutable human recordings."""
import gzip
import hashlib
import json
import sqlite3
import threading
import time
from contextlib import closing
from pathlib import Path

from shared import catalog, eligibility, projection, telemetry
from tracks import registry
from shared.telemetry import finite

MAX_POINTS = 54000  # samples per lap
MAX_WHEELS = 8  # wheels per sample
MAX_DISTANCE = 25000  # m per recording
MAX_BYTES = 64 * 1024**2  # uncompressed bytes per response
BRAKE = .1  # fraction of applied pedal travel
THROTTLE = .9  # fraction of applied pedal travel
VERSION = hashlib.sha256(b"".join(p.read_bytes() for p in (
    *(c.REFERENCE for c in registry.COURSES), *(Path(c.__file__) for c in registry.COURSES),
    Path(__file__), Path(catalog.__file__), Path(registry.__file__), Path(eligibility.__file__),
    Path(projection.__file__), Path(telemetry.__file__)))).hexdigest()
TRACK = registry.calibration(registry.DEFAULT)
compute = threading.Lock()
requests = threading.BoundedSemaphore(5)


def initialize(db):
    db.execute("""CREATE TABLE IF NOT EXISTS analyses (
        lap_id INTEGER PRIMARY KEY, version TEXT NOT NULL, validity TEXT NOT NULL,
        splits TEXT NOT NULL, payload BLOB)""")
    if "eligible" not in {r[1] for r in db.execute("PRAGMA table_info(analyses)")}:
        with db:
            db.execute("BEGIN")
            db.execute("ALTER TABLE analyses ADD COLUMN eligible INTEGER NOT NULL DEFAULT 0")
            db.execute("ALTER TABLE analyses ADD COLUMN reason TEXT")


def corner_stats(points, duration, course):
    track = registry.calibration(course)
    length = track.length
    gates = [a for a, *_ in course.SECTORS] + [length]
    times = catalog.crossings_at(points, length, gates)
    result = []
    for a, end, number, name in course.SECTORS:
        b = min(end, length)
        stop = b % length
        elapsed = (times[stop] - times[a]) % duration if a in times and stop in times else None
        samples = sorted((p for p in points if p["s"] is not None and a <= p["s"] < b),
                         key=lambda p: p["s"])
        prefix = "T" if course in (registry.interlagos, registry.spa) else "S"
        row = dict(name=f"{prefix}{number} · {name}", start=a, end=b, time=elapsed)
        result.append(row)
        if not samples:
            continue
        slow = min(samples, key=lambda p: p["v"])
        row.update(minimum=slow["v"], slow=slow["s"], gear=slow["gear"])
        if a in times:
            row["entry"] = samples[0]["v"]
        if stop in times:
            row["exit"] = samples[-1]["v"]
        for p in samples:
            if p.get("brake", 0) >= BRAKE:
                row.setdefault("brake", p["s"])
            if p["s"] >= slow["s"] and p.get("throttle", 0) >= THROTTLE:
                row.setdefault("power", p["s"])
        # Approximate the geometric apex by the strongest bend of the reference.
        def bend(i):
            segments = track.segments
            u, v = segments[i - 5], segments[(i + 5) % len(segments)]
            return 1 - u[2] * v[2] - u[3] * v[3]

        apex = max((i for i, seg in enumerate(track.segments) if a <= seg[-1] < b), key=bend)
        station = track.segments[apex][-1]
        near = min(samples, key=lambda p: abs(p["s"] - station))
        if abs(near["s"] - station) < 3 and bend(apex) > .005:
            row.update(apex=near["v"], apex_m=near["s"])
    return result


def analyse(data, row):
    points = data["path"]
    if not 0.01 <= row["distance_m"] <= MAX_DISTANCE:
        raise ValueError
    if len(points) > MAX_POINTS or sum(len(p.get("wheels", {})) for p in points) > MAX_POINTS * 4:
        raise ValueError
    for p in points:
        if max(abs(p[k]) for k in "xyztv") > 100000:
            raise ValueError
        wheels = p.get("wheels", {})
        if len(wheels) > MAX_WHEELS:
            raise ValueError
        for w in wheels.values():
            if not isinstance(w, dict):
                raise ValueError
            for key in ("x", "y", "width", "load"):
                if key in w and not finite(w[key]):
                    w.pop(key)
            if not isinstance(w.get("surface"), str) or len(w["surface"]) > 80:
                w.pop("surface", None)
        if not finite(p.get("gear")):
            p.pop("gear", None)
        if not isinstance(p.get("gearbox"), str):
            p.pop("gearbox", None)
    course = registry.identify(data)
    if (course is not registry.resolve(row["level"], row["layout"])
            or data.get("map_version") != row["map_version"]):
        raise ValueError("Mismatched archive layout or map version")
    data["level"] = course.LEVEL
    view = catalog.analyse(data, registry.calibration(course))
    samples = view["points"]
    view["exits"] = {n: [e for e in catalog.find_events(samples, n) if e["kind"] == "exit"]
                     for n in (1, 2, 3)}
    # The native warning survives rounding and calibration changes. Never let
    # a missing or negative flag override evidence in the recorded samples.
    outside = data.get("track_exit") is True or any(e["kind"] == "exit" for e in view["events"])
    # A single definitely inside tyre rules out a four-wheel exit at this sample.
    covered = (all(t is not None for t in view["splits"])
               and all(b["t"] - a["t"] <= catalog.MAX_GAP for a, b in zip(samples, samples[1:]))
               and all(any(p["wheels"].get(k, {}).get("limit") == "inside"
                           for k in catalog.WHEELS) for p in samples))
    validity = "exit" if outside else "clear" if covered else "unknown"
    reason = eligibility.reason(data, course, samples, outside)
    gate = data.get("gate")
    if (not isinstance(gate, dict) or not all(finite(gate.get(k)) for k in "xy")
            or not isinstance(gate.get("dir"), dict) or not all(finite(gate["dir"].get(k)) for k in "xy")):
        view["gate"] = points[0]
    view["finish"] = ("Session line" if row["clock"] == "wall" else
                      f"{registry.layout_name(course)} line" if data.get("reference") == course.GP_REFERENCE else "Recorded line")
    view.update(dict(row), track_name=course.NAME, layout_name=registry.layout_name(course),
                eligible=reason is None, reason=reason,
                vehicle=row["vehicle"] or "Unknown",
                configuration=data.get("vehicle_config_path"), validity=validity, track_exit=outside,
                wheels=any(p["wheels"] for p in samples), minimum=min(p["v"] for p in samples),
                average=row["distance_m"] * 3.6 / row["time_s"],
                corners=corner_stats(samples, row["time_s"], course))
    return view


def cached(db, key, column):
    return db.execute(f"SELECT {column} FROM analyses WHERE lap_id=? AND version=?", (key, VERSION)).fetchone()


def fetch(db, key, summary=False):
    column = "splits" if summary else "payload"
    hit = cached(db, key, column)
    if hit:
        return hit[0]
    with compute:
        hit = cached(db, key, column)
        if hit:
            return hit[0]
        row = db.execute("""SELECT id,author,vehicle,clock,time_s,distance_m,top_speed_kmh,points AS count,
                            level,layout,map_version,start
                            FROM laps WHERE id=?""", (key,)).fetchone()
        if not row:
            raise KeyError
        try:
            if row["count"] > MAX_POINTS:
                raise ValueError
            # Release the original before building the full wheel and chart data.
            data = json.loads(db.execute("SELECT original FROM laps WHERE id=?", (key,)).fetchone()[0])
            view = analyse(data, row)
            del data
            validity, splits = view["validity"], view["splits"]
            eligible, reason = view["eligible"], view["reason"]
            encoded = json.dumps(view, separators=(",", ":"), allow_nan=False).encode()
            del view
            if len(encoded) > MAX_BYTES:
                raise ValueError
            payload = gzip.compress(encoded, compresslevel=2)
        except (ValueError, KeyError, TypeError, RecursionError, OverflowError, AttributeError):
            payload, validity, splits = None, "unknown", []
            eligible, reason = False, "Unsupported recording"
        with db:
            db.execute("""INSERT OR REPLACE INTO analyses
                       (lap_id, version, validity, splits, payload, eligible, reason) VALUES (?,?,?,?,?,?,?)""",
                       (key, VERSION, validity, json.dumps(splits), payload, eligible, reason))
        return json.dumps(splits) if summary else payload


def warm(path):
    """Process one missing entry at a time outside library requests."""
    with closing(sqlite3.connect(path)) as db:
        db.row_factory = sqlite3.Row
        while True:
            try:
                row = db.execute("""SELECT id FROM laps LEFT JOIN analyses
                    ON lap_id=id AND version=? WHERE lap_id IS NULL ORDER BY id DESC LIMIT 1""",
                                 (VERSION,)).fetchone()
                if row:
                    fetch(db, row[0])
                    continue
            except sqlite3.Error:
                db.rollback()
            time.sleep(5)


def compare(db, ids):
    rows = []
    layout = None
    for key in ids:
        row = db.execute("SELECT clock,start,level,layout FROM laps WHERE id=?", (key,)).fetchone()
        if not row:
            raise KeyError
        if layout is not None and layout != row[2:]:
            raise ValueError("Choose laps on the same layout")
        layout = row[2:]
        splits = json.loads(fetch(db, key, summary=True))
        if not splits:
            raise ValueError
        rows.append((row[:2], splits))
    clock, reference = rows[0]
    deltas = []
    for source, splits in rows:
        total = 0
        series = [0] if source == clock else []
        if series:
            for a, b in zip(reference, splits):
                if a is None or b is None:
                    break
                total += b - a
                series.append(round(total, 4))
        deltas.append(series)
    return dict(ids=ids, delta_s=deltas, section=catalog.SECTION)
