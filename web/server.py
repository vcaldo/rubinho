"""Public Rubinho archive. Run behind the TLS proxy."""
import gzip
import hashlib
import json
import math
import os
import re
import shutil
import sqlite3
import threading
import time
from contextlib import closing
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlsplit

if __package__:
    from . import analysis, packages
else:
    import sys
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from web import analysis, packages

ROOT = Path(__file__).parent
DB = Path(os.environ.get("RUBINHO_DB", "laps.sqlite3"))
INSTALLER = Path("/downloads/Rubinho-Setup.exe")
MAX_SIZE = 24 * 1024**2  # bytes per recording
RESERVE = 5 * 1024**3  # free bytes reserved for other stacks
PAGE = 50  # laps per page
UPLOAD_LIMIT = 60  # requests per IP per minute
COLUMNS = "id,author,uploaded_at,time_s,distance_m,top_speed_kmh,points,clock,vehicle,has_setup"
uploads = threading.BoundedSemaphore(1)
rates = {}
rate_lock = threading.Lock()


def initialize():
    with closing(sqlite3.connect(DB)) as db:
        analysis.initialize(db)
        db.execute("""CREATE TABLE IF NOT EXISTS laps (
            id INTEGER PRIMARY KEY AUTOINCREMENT, fingerprint TEXT UNIQUE NOT NULL,
            author TEXT NOT NULL, uploaded_at TEXT DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
            time_s REAL, distance_m REAL, top_speed_kmh REAL, points INTEGER,
            original BLOB NOT NULL)""")
        if "clock" not in {row[1] for row in db.execute("PRAGMA table_info(laps)")}:
            db.execute("ALTER TABLE laps ADD COLUMN clock TEXT NOT NULL DEFAULT 'wall'")
        db.execute("""CREATE TABLE IF NOT EXISTS setups (
            lap_id INTEGER PRIMARY KEY REFERENCES laps(id), pc BLOB NOT NULL,
            package BLOB NOT NULL, filename TEXT NOT NULL)""")
        if "vehicle" not in {row[1] for row in db.execute("PRAGMA table_info(laps)")}:
            with db:
                db.execute("BEGIN")
                db.execute("ALTER TABLE laps ADD COLUMN vehicle TEXT")
                db.execute("ALTER TABLE laps ADD COLUMN has_setup INTEGER NOT NULL DEFAULT 0")
                for key, raw in db.execute("SELECT id,original FROM laps"):
                    db.execute("UPDATE laps SET vehicle=? WHERE id=?", (json.loads(raw).get("vehicle"), key))
        if "details" not in {row[1] for row in db.execute("PRAGMA table_info(laps)")}:
            with db:
                db.execute("BEGIN")
                db.execute("ALTER TABLE laps ADD COLUMN details TEXT")
                for key, raw in db.execute("SELECT id,original FROM laps"):
                    details = packages.describe(json.loads(raw))
                    db.execute("UPDATE laps SET details=? WHERE id=?", (json.dumps(details), key))


def unique_object(pairs):
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError
    return obj


def number(value):
    if type(value) not in (int, float) or not math.isfinite(value):
        raise ValueError
    return float(value) or 0.0


def parse(raw):
    return json.loads(raw.decode("utf-8-sig"), object_pairs_hook=unique_object,
                      parse_constant=number, parse_float=lambda s: number(float(s)))


def validate(raw):
    lap = parse(raw) if isinstance(raw, bytes) else raw
    info, path = lap["info"], lap["path"]
    if set(info) != {"time_s", "distance_m", "top_speed_kmh", "points"}:
        raise ValueError
    setup = set(lap) - {"info", "path"}
    simulation = lap.get("schema") == "rubinho.telemetry/1"
    if simulation:
        if (lap["source"] != "human" or lap["clock"] != "simulation"
                or not isinstance(lap["level"], str) or lap["level"].lower() != "gheo_interlagos"
                or lap["start"] != "rolling"):
            raise ValueError
        setup -= {"schema", "source", "clock", "level", "start", "run_id", "lap", "game",
                  "configuration", "transmission", "units", "reference", "gate", "entry", "driver",
                  "vehicle_dependencies"}
        packages.dependencies(lap)
    if setup:
        legacy = {"vehicle", "vehicle_config_path"}
        if setup not in (legacy, legacy | {"vehicle_config_sha256", "vehicle_config_effective_tuning"}):
            raise ValueError
        model = lap["vehicle"]
        if not isinstance(model, str) or not model or model in (".", "..") or "/" in model or "\\" in model:
            raise ValueError
        if not re.fullmatch(rf"vehicles/{re.escape(model)}/[\w-]+\.pc", lap["vehicle_config_path"]):
            raise ValueError
    if "vehicle_config_sha256" in setup:
        if not re.fullmatch("[a-f0-9]{64}", lap["vehicle_config_sha256"]):
            raise ValueError
        tuning = lap["vehicle_config_effective_tuning"]
        if not isinstance(tuning, dict):
            raise ValueError
        for value in tuning.values():
            number(value)
    if not isinstance(path, list) or len(path) < 2:
        raise ValueError
    if type(info["points"]) is not int or info["points"] != len(path):
        raise ValueError
    duration, length, peak = (number(info[k]) for k in ("time_s", "distance_m", "top_speed_kmh"))
    first = path[0]
    for key in ("dir", "up"):
        if set(first[key]) != set("xyz"):
            raise ValueError
        for axis in "xyz":
            number(first[key][axis])
    digest = hashlib.sha256()
    previous = None
    distance = speed = last = 0.0
    for i, point in enumerate(path):
        if simulation:
            if not isinstance(point["wheels"], dict):
                raise ValueError
        elif set(point) != ({"x", "y", "z", "t", "v"} if i else {"x", "y", "z", "t", "v", "dir", "up"}):
            raise ValueError
        x, y, z, t, v = (number(point[k]) for k in "xyztv")
        if t < last or (not i and t != 0) or v < 0:
            raise ValueError
        if previous is not None:
            distance += math.dist(previous, (x, y, z))
        previous, last, speed = (x, y, z), t, max(speed, v)
        digest.update(repr((x, y, z, t, v)).encode())
    # Account for rounding of individual coordinates and the summary.
    if (duration <= 0 or length <= 0 or peak < 0 or distance <= 0
            or abs(last - duration) > .00056 or abs(speed * 3.6 - peak) > .052
            or abs(distance - length) > .051 + .00174 * len(path)):
        raise ValueError
    return digest.hexdigest(), duration, length, peak, len(path), "simulation" if simulation else "wall"


def save(db, author, raw, package=False):
    pc = None
    if package:
        raw, data, pc, bundle = packages.read_package(raw, parse)
    else:
        data = parse(raw)
    fingerprint, *stats = validate(data)
    if "driver" in data and data["driver"] != author:
        raise ValueError
    with db:
        cursor = db.execute("""INSERT INTO laps
            (fingerprint,author,time_s,distance_m,top_speed_kmh,points,clock,original,vehicle)
            VALUES (?,?,?,?,?,?,?,?,?) ON CONFLICT(fingerprint) DO NOTHING""",
                            (fingerprint, author, *stats, raw, data.get("vehicle")))
        created = cursor.rowcount == 1
        if created:
            key = cursor.lastrowid
        if package:
            key, owner, present = db.execute(
                "SELECT id,author,has_setup FROM laps WHERE fingerprint=?", (fingerprint,)).fetchone()
            if not created:
                previous = db.execute("SELECT original FROM laps WHERE id=?", (key,)).fetchone()[0]
                if owner != author or previous != raw:
                    return 409, None
            if not present:
                filename = Path(data["vehicle_config_path"]).name
                db.execute("INSERT INTO setups VALUES (?,?,?,?)", (key, pc, bundle, filename))
                db.execute("UPDATE laps SET has_setup=1 WHERE id=?", (key,))
        if created or package:
            details = json.dumps(packages.describe(data, pc))
            db.execute("UPDATE laps SET details=? WHERE id=?", (details, key))
        row = db.execute(f"SELECT {COLUMNS} FROM laps WHERE fingerprint=?", (fingerprint,)).fetchone()
    return (201 if created else 200), dict(row)


def allowed(ip):
    minute = int(time.monotonic() // 60)
    with rate_lock:
        if rates.get("minute") != minute:
            rates.clear()
            rates["minute"] = minute
        rates[ip] = rates.get(ip, 0) + 1
        return rates[ip] <= UPLOAD_LIMIT


class Handler(BaseHTTPRequestHandler):
    timeout = 20  # seconds per socket operation

    def reply(self, status, data, mime="application/json", filename=None, compressed=False):
        if not isinstance(data, bytes):
            data = json.dumps(data).encode()
        if compressed and not re.search(r"\bgzip\b(?!\s*;\s*q=0(?:\.0*)?(?:,|$))", self.headers.get("Accept-Encoding", "")):
            data = gzip.decompress(data)
            compressed = False
        self.send_response(status)
        if compressed:
            self.send_header("Content-Encoding", "gzip")
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Security-Policy", "default-src 'self'; frame-ancestors 'none'; base-uri 'none'")
        if filename:
            self.send_header("Content-Disposition", f'attachment; filename="{filename}"')
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(data)

    def attachment(self, path):
        try:
            file = path.open("rb")
        except FileNotFoundError:
            return self.reply(404, {"error":"Installer unavailable"})
        with file:
            self.send_response(200)
            self.send_header("Content-Type", "application/octet-stream")
            self.send_header("Content-Disposition", f'attachment; filename="{path.name}"')
            self.send_header("Content-Length", str(os.fstat(file.fileno()).st_size))
            self.send_header("X-Content-Type-Options", "nosniff")
            self.end_headers()
            if self.command != "HEAD":
                shutil.copyfileobj(file, self.wfile, length=256 * 1024)

    def telemetry(self, db, url):
        if not analysis.requests.acquire(False):
            return self.reply(429, {"error": "Busy. Try again shortly."})
        try:
            if url.path == "/api/track":
                return self.reply(200, analysis.TRACK.as_dict())
            if url.path == "/api/leaderboard":
                before = int(parse_qs(url.query).get("before", [2**63-1])[0])
                # The container has no writable temporary directory for window sorts.
                db.execute("PRAGMA temp_store=MEMORY")
                rows = db.execute(f"""WITH ranked AS (
                    SELECT {COLUMNS},
                        rank() OVER (PARTITION BY clock ORDER BY time_s) AS position,
                        time_s - min(time_s) OVER (PARTITION BY clock) AS gap_s,
                        time_s = min(time_s) OVER (PARTITION BY clock,author) AS driver_best
                    FROM laps)
                    SELECT ranked.*, validity,
                        substr(coalesce(json_extract(details,'$.configuration'),json_extract(details,'$.path')),1,200)
                        AS configuration, json_extract(details,'$.sha256') AS setup_hash
                    FROM ranked JOIN laps USING(id) LEFT JOIN analyses ON id=lap_id AND version=?
                    WHERE id < ? ORDER BY id DESC LIMIT ?""", (analysis.VERSION, before, PAGE + 1)).fetchall()
                return self.reply(200, dict(laps=list(map(dict, rows[:PAGE])),
                                            next_before=rows[PAGE-1]["id"] if len(rows)>PAGE else None))
            if url.path == "/api/compare":
                value = parse_qs(url.query, max_num_fields=1).get("ids", [""])[0]
                if not re.fullmatch(r"[1-9]\d{0,17}(,[1-9]\d{0,17}){1,3}", value, re.ASCII):
                    raise ValueError
                ids = list(map(int, value.split(",")))
                if len(set(ids)) != len(ids):
                    raise ValueError
                return self.reply(200, analysis.compare(db, ids))
            payload = analysis.fetch(db, int(url.path.split("/")[3]))
            if not payload:
                return self.reply(422, {"error": "Unsupported recording or analysis limit exceeded"})
            return self.reply(200, payload, compressed=True)
        except KeyError:
            return self.reply(404, {"error": "Recording not found"})
        finally:
            analysis.requests.release()

    def dispatch(self):
        try:
            url = urlsplit(self.path)
            if self.command in ("HEAD", "GET") and url.path == "/downloads/Rubinho-Setup.exe":
                return self.attachment(INSTALLER)
            if self.command in ("HEAD", "GET") and url.path == "/downloads/latest.json":
                manifest = INSTALLER.with_name("latest.json")
                if manifest.is_file():
                    return self.reply(200, manifest.read_bytes())
                return self.reply(404, {"error":"No release available"})
            if self.command in ("HEAD", "GET") and url.path == "/downloads/Rubinho-Recorder.exe":
                return self.attachment(INSTALLER.with_name("Rubinho-Recorder.exe"))
            mod = re.fullmatch(r"/downloads/mods/([0-9a-f]{64})\.(zip|txt)", url.path)
            if mod and self.command in ("HEAD", "GET"):
                archive = packages.mod_file(mod[1])
                if archive:
                    return self.attachment(archive.with_suffix("." + mod[2]))
            with closing(sqlite3.connect(DB)) as db:
                db.row_factory = sqlite3.Row
                if self.command == "POST":
                    if url.path == "/api/laps":
                        return self.upload(db)
                elif (url.path in ("/api/track", "/api/compare", "/api/leaderboard")
                      or re.fullmatch(r"/api/laps/[1-9][0-9]{0,17}/analysis", url.path)):
                    return self.telemetry(db, url)
                elif url.path in ("/", "/leaderboard", "/analyze") or re.fullmatch(r"/laps/[0-9]+", url.path):
                    name = "lap" if url.path.startswith("/laps/") else "analyze" if url.path == "/analyze" else "index"
                    template = (ROOT / f"{name}.html").read_bytes()
                    if name == "analyze":
                        shared = (analysis.DASH / "index.html").read_bytes()
                        viewer = b"".join(shared.split(b"<!-- viewer -->")[1].split(b"<!-- local -->")[::2])
                        template = template.replace(b"<!-- viewer -->", viewer)
                    page = template.replace(b"<!-- header -->", (ROOT / "header.html").read_bytes())
                    return self.reply(200, page, "text/html; charset=utf-8")
                elif url.path in ("/viewer.js", "/signals.js", "/viewer.css"):
                    file = analysis.DASH / ("style.css" if url.path == "/viewer.css" else url.path[1:])
                    return self.reply(200, file.read_bytes(), "text/css" if file.suffix == ".css" else "text/javascript")
                elif url.path in ("/app.js", "/analyze.js", "/analyze.css", "/lap.js", "/style.css",
                                  "/site.js", "/track.svg", "/mark.svg"):
                    file = ROOT / url.path[1:]
                    mime = {".html":"text/html; charset=utf-8", ".css":"text/css",
                            ".js":"text/javascript", ".svg":"image/svg+xml"}[file.suffix]
                    return self.reply(200, file.read_bytes(), mime)
                elif url.path == "/api/laps":
                    before = int(parse_qs(url.query).get("before", [2**63-1])[0])
                    rows = db.execute(f"SELECT {COLUMNS} FROM laps WHERE id < ? ORDER BY id DESC LIMIT ?",
                                      (before, PAGE + 1)).fetchall()
                    total = db.execute("SELECT COUNT(*) FROM laps").fetchone()[0]
                    return self.reply(200, dict(total=total, laps=list(map(dict, rows[:PAGE])),
                                                next_before=rows[PAGE-1]["id"] if len(rows)>PAGE else None))
                elif match := re.fullmatch(r"/api/laps/([0-9]+)(/download|/setup|/package)?", url.path):
                    key = int(match[1])
                    if match[2] in ("/setup", "/package"):
                        field = "pc" if match[2] == "/setup" else "package"
                        row = db.execute(f"SELECT {field},filename FROM setups WHERE lap_id=?", (key,)).fetchone()
                        if not row:
                            return self.reply(404, {"error":"No setup for this lap"})
                        if field == "pc":
                            return self.reply(200, row[0], "application/octet-stream", row[1])
                        return self.reply(200, row[0], "application/zip", f"lap_{key}_share.zip")
                    fields = "original" if match[2] else COLUMNS
                    row = db.execute(f"SELECT {fields} FROM laps WHERE id=?", (key,)).fetchone()
                    if row and match[2]:
                        return self.reply(200, row[0], filename=f"lap_{key}.json")
                    if row:
                        details = json.loads(db.execute("SELECT details FROM laps WHERE id=?", (key,)).fetchone()[0])
                        packages.dependencies({"vehicle_dependencies": details["dependencies"]})
                        return self.reply(200, dict(row, setup=details))
            self.reply(404, {"error":"Not found"})
        except (ValueError, KeyError, TypeError, RecursionError, OverflowError):
            self.reply(400, {"error":"Invalid request or inconsistent Rubinho data"})
        except sqlite3.Error:
            self.reply(503, {"error":"Storage unavailable"})

    do_GET = do_HEAD = do_POST = dispatch

    def upload(self, db):
        content = self.headers.get_content_type()
        if content not in ("application/json", "application/zip"):
            return self.reply(415, {"error":"Expected application/json or application/zip"})
        size = int(self.headers.get("Content-Length", 0))
        if size > MAX_SIZE:
            return self.reply(413, {"error":"24 MiB limit exceeded"})
        author = unquote(self.headers.get("X-Author", ""), errors="strict").strip()
        if not author or len(author) > 80 or not author.isprintable():
            return self.reply(400, {"error":"Enter a printable author name (1-80 characters)"})
        if size <= 0 or self.headers.get("Transfer-Encoding"):
            raise ValueError
        if not allowed(self.headers.get("X-Real-IP", self.client_address[0])) or not uploads.acquire(False):
            return self.reply(429, {"error":"Busy. Try again shortly."})
        try:
            if shutil.disk_usage(DB.parent).free < RESERVE:
                return self.reply(503, {"error":"Storage full"})
            raw = self.rfile.read(size)
            if len(raw) != size:
                raise ValueError
            status, row = save(db, author, raw, content == "application/zip")
            if status == 409:
                return self.reply(409, {"error":"A different submission already owns this lap"})
            self.reply(status, dict(lap=row, duplicate=status == 200))
        finally:
            uploads.release()


if __name__ == "__main__":
    initialize()
    threading.Thread(target=analysis.warm, args=(DB,), daemon=True).start()
    ThreadingHTTPServer(("0.0.0.0", 8080), Handler).serve_forever()
