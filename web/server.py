"""Public Rubinho archive. Run behind the TLS proxy."""
import gzip
import hashlib
import json
import os
import re
import shutil
import sqlite3
import threading
import time
import zlib
from contextlib import closing
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlsplit

if __package__:
    from . import analysis, courses, downloads
else:
    import sys
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from web import analysis, courses, downloads

from shared import packages, photos, release
from shared.recording import parse, validate
from tracks import registry

ROOT = Path(__file__).parent
DASH = ROOT.resolve().parent / "dashboard"
DB = Path(os.environ.get("RUBINHO_DB", "laps.sqlite3"))
INSTALLER = Path("/downloads/Rubinho-Setup.exe")
MAX_SIZE = 24 * 1024**2  # bytes per HTTP request
RESERVE = 5 * 1024**3  # free bytes reserved for other stacks
PAGE = 50  # laps per page
UPLOAD_LIMIT = 60  # requests per IP per minute
COLUMNS = ("id,author,uploaded_at,time_s,distance_m,top_speed_kmh,points,clock,vehicle,has_setup,"
           "level,layout,map_version,start")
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
        db.execute("""CREATE TABLE IF NOT EXISTS photos (
            lap_id INTEGER PRIMARY KEY REFERENCES laps(id), view TEXT NOT NULL,
            digest TEXT, png BLOB)""")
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
                    details = downloads.describe(json.loads(raw))
                    db.execute("UPDATE laps SET details=? WHERE id=?", (json.dumps(details), key))
        if "layout" not in {row[1] for row in db.execute("PRAGMA table_info(laps)")}:
            # Interlagos was the only accepted course before this migration.
            with db:
                db.execute("BEGIN")
                db.execute("ALTER TABLE laps ADD COLUMN level TEXT")
                db.execute("ALTER TABLE laps ADD COLUMN layout TEXT")
                db.execute("ALTER TABLE laps ADD COLUMN map_version TEXT")
                db.execute("ALTER TABLE laps ADD COLUMN start TEXT")
                db.execute("""UPDATE laps SET level=?,layout=?,
                           start=CASE clock WHEN 'simulation' THEN 'rolling' ELSE 'recorded' END""",
                           (registry.DEFAULT.LEVEL, registry.DEFAULT.LAYOUT))
                db.execute("CREATE INDEX lap_course ON laps(level, layout, id)")


def photo_status(db, key):
    row = db.execute("SELECT view, digest IS NOT NULL AND png IS NULL FROM photos WHERE lap_id=?",
                     (key,)).fetchone()
    return ("pending" if row[1] else row[0]) if row else None


def save(db, author, raw, package=False, photo=None):
    pc = None
    if package:
        raw, data, pc, bundle = packages.read_package(raw, parse)
    else:
        data = parse(raw)
    fingerprint, *stats = validate(data)
    course = registry.identify(data)
    if "driver" in data and data["driver"] != author:
        raise ValueError
    with db:
        cursor = db.execute("""INSERT INTO laps
            (fingerprint,author,time_s,distance_m,top_speed_kmh,points,clock,original,vehicle,
             level,layout,map_version,start)
            VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?) ON CONFLICT(fingerprint) DO NOTHING""",
                            (fingerprint, author, *stats, raw, data.get("vehicle"), course.LEVEL,
                             course.LAYOUT, data.get("map_version"), data.get("start", "recorded")))
        created = cursor.rowcount == 1
        if not created:
            existing = db.execute("SELECT level,layout FROM laps WHERE fingerprint=?", (fingerprint,)).fetchone()
            if tuple(existing) != (course.LEVEL, course.LAYOUT):
                return 409, None
        if created:
            key = cursor.lastrowid
            # Only the original submission may reserve a photo. A public lap ID
            # and self-reported author are insufficient to attach arbitrary bytes.
            if photo:
                view, _, digest = photo.partition("/")
                db.execute("INSERT INTO photos (lap_id,view,digest) VALUES (?,?,?)",
                           (key, view, digest or None))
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
            details = json.dumps(downloads.describe(data, pc))
            db.execute("UPDATE laps SET details=? WHERE id=?", (details, key))
        row = db.execute(f"SELECT {COLUMNS} FROM laps WHERE fingerprint=?", (fingerprint,)).fetchone()
    return (201 if created else 200), dict(row, photo=photo_status(db, row["id"]))


def attach(db, key, author, raw):
    photos.validate(raw)
    digest = hashlib.sha256(raw).hexdigest()
    with db:
        row = db.execute("""SELECT view,png IS NULL FROM photos JOIN laps ON id=lap_id
                            WHERE lap_id=? AND author=? AND digest=?""", (key, author, digest)).fetchone()
        if not row:
            return None
        if row[1]:
            db.execute("UPDATE photos SET png=? WHERE lap_id=? AND png IS NULL", (raw, key))
    return row[0]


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

    def log_request(self, code="-", size="-"):
        # Keep the unlisted URL out of routine support logs.
        if getattr(self, "path", "").startswith("/maps/"):
            return self.log_message('"%s /maps/[unlisted]" %s %s', self.command, code, size)
        super().log_request(code, size)

    def attachment(self, path, *, course=False):
        try:
            file = path.open("rb")
        except FileNotFoundError:
            return self.reply(404, {"error": "Not found" if course else "Installer unavailable"})
        with file:
            size = os.fstat(file.fileno()).st_size
            interval = None
            if course and self.command == "GET" and "If-Range" not in self.headers:
                try:
                    interval = downloads.byte_range(self.headers.get("Range", ""), size)
                except ValueError:
                    self.send_response(416)
                    self.send_header("Content-Range", f"bytes */{size}")
                    self.send_header("Content-Length", "0")
                    self.end_headers()
                    return
            start, end = interval or (0, size - 1)
            self.send_response(206 if interval else 200)
            if course:
                self.send_header("X-Robots-Tag", "noindex, nofollow, noarchive")
                self.send_header("Cache-Control", "private, no-store")
                self.send_header("Accept-Ranges", "bytes")
                if interval:
                    self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
            self.send_header("Content-Type", "application/zip" if course else "application/octet-stream")
            self.send_header("Content-Disposition", f'attachment; filename="{path.name}"')
            self.send_header("Content-Length", str(end - start + 1))
            self.send_header("X-Content-Type-Options", "nosniff")
            self.end_headers()
            if self.command != "HEAD":
                try:
                    if interval:
                        self.connection.sendfile(file, offset=start, count=end - start + 1)
                    else:
                        shutil.copyfileobj(file, self.wfile, length=256 * 1024)
                except (ConnectionError, TimeoutError):
                    self.close_connection = True

    def telemetry(self, db, url):
        if not analysis.requests.acquire(False):
            return self.reply(429, {"error": "Busy. Try again shortly."})
        try:
            if url.path == "/api/track":
                return self.reply(200, registry.viewer_data(courses.select(url)))
            if url.path == "/api/leaderboard":
                course = courses.select(url)
                query = parse_qs(url.query, keep_blank_values=True)
                before = int(query.get("before", [0])[0])
                include_exits = query.get("include_exits") == ["1"]
                # The container has no writable temporary directory for window sorts.
                db.execute("PRAGMA temp_store=MEMORY")
                rows = db.execute(f"""WITH ranked AS (
                    SELECT {COLUMNS}, validity, eligible,
                        rank() OVER (PARTITION BY clock,start ORDER BY time_s) AS position,
                        time_s - min(time_s) OVER (PARTITION BY clock,start) AS gap_s,
                        time_s = min(time_s) OVER (PARTITION BY clock,start,author) AS driver_best,
                        row_number() OVER (ORDER BY clock,start,time_s,id) AS ordinal,
                        substr(coalesce(json_extract(details,'$.configuration'),json_extract(details,'$.path')),1,200)
                        AS configuration, json_extract(details,'$.sha256') AS setup_hash
                    FROM laps JOIN analyses ON id=lap_id AND version=?
                    WHERE level=? AND layout=? AND (
                        (eligible=1 AND validity!='exit') OR
                        (? AND validity='exit' AND reason='Track exit')))
                    SELECT * FROM ranked WHERE ordinal > COALESCE(
                        (SELECT ordinal FROM ranked WHERE id=?), 0)
                    ORDER BY ordinal LIMIT ?""",
                    (analysis.VERSION, course.LEVEL, course.LAYOUT, include_exits, before, PAGE + 1)).fetchall()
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
            if url.path.startswith("/maps/"):
                if self.command in ("HEAD", "GET"):
                    path = downloads.map_file(url.path)
                    if path:
                        return self.attachment(path, course=True)
                return self.reply(404, {"error": "Not found"})
            if self.command in ("HEAD", "GET") and url.path in (
                    "/downloads/Rubinho-Setup.exe", f"/downloads/{release.LINUX_ARCHIVE}",
                    f"/downloads/{release.WINDOWS_PORTABLE}"):
                package = INSTALLER.with_name(url.path.rsplit("/", 1)[-1])
                if not downloads.package_info(package):
                    return self.reply(404, {"error": "Installer unavailable"})
                return self.attachment(package)
            if self.command in ("HEAD", "GET") and url.path == "/downloads/latest.json":
                manifest = INSTALLER.with_name("latest.json")
                if manifest.is_file():
                    return self.reply(200, manifest.read_bytes())
                return self.reply(404, {"error":"No release available"})
            if self.command in ("HEAD", "GET") and url.path == "/downloads/Rubinho-Recorder.exe":
                return self.attachment(INSTALLER.with_name("Rubinho-Recorder.exe"))
            mod = re.fullmatch(r"/downloads/mods/([0-9a-f]{64})\.(zip|txt)", url.path)
            if mod and self.command in ("HEAD", "GET"):
                archive = downloads.mod_file(mod[1])
                if archive:
                    return self.attachment(archive.with_suffix("." + mod[2]))
            with closing(sqlite3.connect(DB)) as db:
                db.row_factory = sqlite3.Row
                if self.command == "POST":
                    if url.path == "/api/laps":
                        return self.upload(db)
                    if match := re.fullmatch(r"/api/laps/([1-9][0-9]{0,17})/photo", url.path):
                        return self.upload(db, int(match[1]))
                elif match := re.fullmatch(r"/api/laps/check/([a-f0-9]{64})", url.path):
                    row = db.execute("SELECT id,has_setup,level,layout FROM laps WHERE fingerprint=?",
                                     (match[1],)).fetchone()
                    lap = dict(row, photo=photo_status(db, row["id"])) if row else None
                    return self.reply(200, {"lap": lap})
                elif url.path == "/api/tracks":
                    return self.reply(200, [dict(registry.metadata(c), track=c.SLUG) for c in registry.COURSES])
                elif url.path == "/track.svg":
                    return self.reply(200, courses.outline(courses.select(url)), "image/svg+xml")
                elif (url.path in ("/api/track", "/api/compare", "/api/leaderboard")
                      or re.fullmatch(r"/api/laps/[1-9][0-9]{0,17}/analysis", url.path)):
                    return self.telemetry(db, url)
                elif url.path in ("/", "/leaderboard", "/analyze") or re.fullmatch(r"/laps/[0-9]+", url.path):
                    name = "lap" if url.path.startswith("/laps/") else "analyze" if url.path == "/analyze" else "index"
                    template = (ROOT / f"{name}.html").read_bytes()
                    if name == "analyze":
                        shared = (DASH / "index.html").read_bytes()
                        viewer = b"".join(shared.split(b"<!-- viewer -->")[1].split(b"<!-- local -->")[::2])
                        template = template.replace(b"<!-- viewer -->", viewer)
                    header = downloads.installer_links((ROOT / "header.html").read_bytes(), INSTALLER)
                    page = template.replace(b"<!-- header -->", header)
                    return self.reply(200, courses.page(page, courses.select(url, db)), "text/html; charset=utf-8")
                elif url.path in ("/viewer.js", "/signals.js", "/viewer.css"):
                    file = DASH / ("style.css" if url.path == "/viewer.css" else url.path[1:])
                    return self.reply(200, file.read_bytes(), "text/css" if file.suffix == ".css" else "text/javascript")
                elif url.path in ("/app.js", "/analyze.js", "/analyze.css", "/lap.js", "/style.css",
                                  "/sections.js", "/actions.js", "/site.js", "/mark.svg"):
                    file = ROOT / url.path[1:]
                    mime = {".html":"text/html; charset=utf-8", ".css":"text/css",
                            ".js":"text/javascript", ".svg":"image/svg+xml"}[file.suffix]
                    return self.reply(200, file.read_bytes(), mime)
                elif url.path == "/api/laps":
                    course = courses.select(url)
                    before = int(parse_qs(url.query).get("before", [2**63-1])[0])
                    rows = db.execute(f"""SELECT {COLUMNS},validity,eligible,reason,
                                      EXISTS(SELECT 1 FROM photos WHERE lap_id=id AND png IS NOT NULL) AS has_photo
                                      FROM laps LEFT JOIN analyses ON id=lap_id AND version=?
                                      WHERE level=? AND layout=? AND id < ? ORDER BY id DESC LIMIT ?""",
                                      (analysis.VERSION, course.LEVEL, course.LAYOUT, before, PAGE + 1)).fetchall()
                    total = db.execute("SELECT COUNT(*) FROM laps WHERE level=? AND layout=?",
                                       (course.LEVEL, course.LAYOUT)).fetchone()[0]
                    return self.reply(200, dict(total=total, laps=list(map(dict, rows[:PAGE])),
                                                next_before=rows[PAGE-1]["id"] if len(rows)>PAGE else None))
                elif match := re.fullmatch(r"/api/laps/([0-9]+)(/download|/setup|/package|/configuration|/photo)?", url.path):
                    key = int(match[1])
                    if match[2] == "/photo":
                        row = db.execute("SELECT png FROM photos WHERE lap_id=?", (key,)).fetchone()
                        if not row or not row[0]:
                            return self.reply(404, {"error":"No photo for this lap"})
                        return self.reply(200, row[0], "image/png")
                    if match[2] in ("/setup", "/package", "/configuration"):
                        field = "pc" if match[2] == "/setup" else "package"
                        row = db.execute(f"SELECT {field},filename FROM setups WHERE lap_id=?", (key,)).fetchone()
                        if not row:
                            return self.reply(404, {"error":"No setup for this lap"})
                        if field == "pc":
                            return self.reply(200, row[0], "application/octet-stream", row[1])
                        if match[2] == "/configuration":
                            return self.reply(200, downloads.configuration_zip(*row), "application/zip",
                                              f"lap_{key}_configuration.zip")
                        return self.reply(200, row[0], "application/zip", f"lap_{key}_share.zip")
                    fields = "original" if match[2] else COLUMNS
                    row = db.execute(f"SELECT {fields} FROM laps WHERE id=?", (key,)).fetchone()
                    if row and match[2]:
                        return self.reply(200, row[0], filename=f"lap_{key}.json")
                    if row:
                        course = registry.resolve(row["level"], row["layout"])
                        result = analysis.cached(db, key, "validity,eligible,reason")
                        details = json.loads(db.execute("SELECT details FROM laps WHERE id=?", (key,)).fetchone()[0])
                        downloads.link_mods(details["dependencies"])
                        return self.reply(200, dict(row, setup=details, photo=photo_status(db, key),
                                                   track_name=course.NAME, track=course.SLUG,
                                                   layout_name=registry.layout_name(course),
                                                   validity=result and result["validity"],
                                                   eligible=result and bool(result["eligible"]),
                                                   reason=result and result["reason"]))
            self.reply(404, {"error":"Not found"})
        except registry.UnsupportedCourse as error:
            self.reply(400, {"error": str(error)})
        except (ValueError, KeyError, TypeError, RecursionError, OverflowError):
            self.reply(400, {"error":"Invalid request or inconsistent Rubinho data"})
        except sqlite3.Error:
            self.reply(503, {"error":"Storage unavailable"})

    do_GET = do_HEAD = do_POST = dispatch

    def upload(self, db, photo_id=None):
        content = self.headers.get_content_type()
        encoding = ",".join(self.headers.get_all("Content-Encoding", ["identity"])).strip().lower()
        if encoding != "identity" and (encoding != "gzip" or content != "application/json"):
            return self.reply(415, {"error":"Unsupported content encoding"})
        photo = self.headers.get("X-Rubinho-Photo")
        if photo_id:
            if content != "image/png":
                return self.reply(415, {"error":"Expected image/png"})
        elif content not in ("application/json", "application/zip"):
            return self.reply(415, {"error":"Expected application/json or application/zip"})
        elif photo is not None and not re.fullmatch(r"failed|(?:external|current)/[0-9a-f]{64}", photo):
            raise ValueError
        size = int(self.headers.get("Content-Length", 0))
        if photo_id and size > photos.LIMIT:
            return self.reply(413, {"error":"Photo too large"})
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
            if encoding == "gzip":
                # Bound expansion even if the declared length is small. Accept one complete member.
                stream = zlib.decompressobj(16 + zlib.MAX_WBITS)
                try:
                    raw = stream.decompress(raw, packages.MAX_LAP + 1)
                except zlib.error as error:
                    raise ValueError("Invalid gzip recording") from error
                if len(raw) > packages.MAX_LAP:
                    return self.reply(413, {"error":"Expanded lap exceeds 64 MiB"})
                if not stream.eof or stream.unused_data:
                    raise ValueError
            if photo_id:
                view = attach(db, photo_id, author, raw)
                status = 200 if view else 409
                result = {"photo": view} if view else {"error": "Photo does not match the original submission"}
            else:
                status, row = save(db, author, raw, content == "application/zip", photo)
                result = ({"error": "A different submission already owns this lap"} if status == 409
                          else dict(lap=row, duplicate=status == 200))
            del raw
        finally:
            uploads.release()
        # A client may send the photo as soon as it receives the lap ID.
        self.reply(status, result)


if __name__ == "__main__":
    initialize()
    threading.Thread(target=analysis.warm, args=(DB,), daemon=True).start()
    ThreadingHTTPServer(("0.0.0.0", 8080), Handler).serve_forever()
