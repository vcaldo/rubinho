"""Serve the read-only dashboard on the loopback interface."""
import argparse
import json
import secrets
import sqlite3
from contextlib import nullcontext
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, quote, urlsplit

from beamng import lap_photo
from installer.track import default_mod
from shared import eligibility
from shared.catalog import (ROOT, analyse, archive_file, candidates, folder_candidates,
                      has_track_exit, read_lap, summary)
from .demo import demo
from .feed import Feed
from tracks import registry
from tracks.interlagos import load_track

PORT = 8765  # local HTTP port
STATIC = {"/": ("index.html", "text/html"), "/style.css": ("style.css", "text/css"),
          "/app.js": ("app.js", "text/javascript"), "/live.js": ("live.js", "text/javascript"),
          "/viewer.js": ("viewer.js", "text/javascript"),
          "/signals.js": ("signals.js", "text/javascript"),
          "/leaderboard.js": ("leaderboard.js", "text/javascript")}
LAP_ERRORS = (ValueError, KeyError, TypeError, OSError, AttributeError, IndexError)


def folder_lap(path, source):
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict) or not {"info", "path"} <= data.keys():
        return None
    legacy = "schema" not in data and "source" not in data
    if legacy:
        if source != "human" or not isinstance(data["info"], dict) or "top_speed_kmh" not in data["info"]:
            return None
    elif data.get("source") != source:
        return None
    lap = read_lap(path, data=data, legacy=legacy)
    return lap if lap["source"] == source else None


def handler(track, root=ROOT, demo_path=None):
    root = root.resolve()
    feed = Feed(track, root, demo_path)
    tokens, folders = {}, {}
    exits = {}

    def reference(course):
        return track if course is registry.DEFAULT else registry.calibration(course)

    class Dashboard(BaseHTTPRequestHandler):
        def log_request(self, *args):
            if not self.path.startswith("/api/live"):
                super().log_request(*args)

        def send(self, body, mime, filename=None, status=200):
            self.send_response(status)
            self.send_header("Content-Type", mime if mime == "image/png" else mime + "; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Content-Length", str(len(body)))
            if filename:
                self.send_header("Content-Disposition", f"attachment; filename*=UTF-8''{quote(filename, safe='')}")
            self.end_headers()
            self.wfile.write(body)

        def json(self, data, status=200):
            self.send(json.dumps(data, allow_nan=False, separators=(",", ":")).encode(),
                      "application/json", status=status)

        def list_laps(self, selected):
            skip_ai = "ai" in selected and selected["ai"] is None
            files = [(path.relative_to(root).as_posix(), path, None, root)
                     for path in candidates(root, selected)]
            for source, folder in selected.items():
                if folder is None:
                    continue
                token = tokens.setdefault((source, folder), secrets.token_urlsafe())
                folders[token] = (source, folder)
                files.extend((f"folders/{token}/{path.relative_to(folder).as_posix()}", path, source, folder)
                             for path in folder_candidates(folder))
            laps, skipped = [], []
            for key, path, source, boundary in sorted(files, reverse=True):
                try:
                    stat = path.stat()
                    stamp = (stat.st_mtime_ns, stat.st_size)
                    data = folder_lap(path, source) if source else read_lap(path)
                    if data is None or (skip_ai and data["source"] == "ai"):
                        continue
                    course = registry.identify(data)
                    road = reference(course)
                    item = dict(summary(data, key), course=registry.metadata(course)["label"])
                    previous, flagged, reason = exits.get(path, (None, False, None))
                    if previous != stamp:
                        flagged = data.get("track_exit") is True
                        if "layout" in data:
                            view = analyse(data, registry.calibration(course))
                            flagged = flagged or any(e["kind"] == "exit" for e in view["events"])
                            reason = eligibility.reason(data, course, view["points"], flagged)
                        else:
                            # Older Interlagos files may be opened without the map installed.
                            limits = road if road.sections else registry.calibration(course)
                            flagged = flagged or (item["wheels"] and has_track_exit(data, limits))
                            reason = "Track exit" if flagged else None
                        exits[path] = stamp, flagged, reason
                    item.update(track_exit=flagged, reason=reason)
                    if source:
                        item["file"] = path.relative_to(boundary).as_posix()
                    if item["source"] == "ai":
                        run = path.parent.parent / (path.parent.name + ".json")
                        if archive_file(run, boundary):
                            try:
                                item["label"] = json.loads(run.read_text(encoding="utf-8")).get("label")
                            except LAP_ERRORS:
                                pass
                    laps.append(item)
                except LAP_ERRORS:
                    skipped.append(path.relative_to(boundary).as_posix())
            self.json(dict(laps=laps, skipped=skipped,
                           courses=[registry.metadata(c) for c in registry.COURSES]))

        def do_POST(self):
            if self.path != "/api/laps":
                return self.send_error(404)
            host = self.headers.get("Host", "")
            port = self.server.server_port
            if host.lower() not in (f"127.0.0.1:{port}", f"localhost:{port}"):
                return self.send_error(403)
            # Browser forms cannot submit JSON across origins without a CORS preflight.
            if self.headers.get_content_type() != "application/json":
                return self.send_error(415)
            try:
                size = int(self.headers.get("Content-Length", 0))
                if not 0 < size <= 64 * 1024:
                    raise ValueError
                values = json.loads(self.rfile.read(size))
                if not isinstance(values, dict) or values.keys() - {"human", "ai"}:
                    raise ValueError
                if any(not isinstance(value, str) and not (key == "ai" and value is False)
                       for key, value in values.items()):
                    raise ValueError
            except ValueError:
                return self.json({"error": "Invalid folder selection."}, status=400)
            selected = {}
            for source, value in values.items():
                if value is False:
                    selected[source] = None
                    continue
                if not value:
                    continue
                try:
                    folder = (root / Path(value).expanduser()).resolve(strict=True)
                    if not folder.is_dir():
                        raise ValueError
                    next(folder.iterdir(), None)
                except (OSError, RuntimeError, ValueError):
                    label = "AI" if source == "ai" else "Human"
                    return self.json({"error": f"{label} folder could not be opened."}, status=400)
                selected[source] = folder
            self.list_laps(selected)

        def do_GET(self):
            url = urlsplit(self.path)
            params = parse_qs(url.query)
            if url.path in STATIC:
                name, mime = STATIC[url.path]
                return self.send(Path(__file__).with_name(name).read_bytes(), mime)
            if url.path == "/api/map":
                try:
                    level = params.get("level", [registry.DEFAULT.LEVEL])[0]
                    course = registry.resolve(level.lower(), params.get("layout", ["gp"])[0])
                except ValueError:
                    return self.send_error(400, "Unsupported track or layout")
                return self.json(dict(reference(course).as_dict(), **registry.metadata(course),
                                      gateHalfWidth=course.GATE_HALF_WIDTH))
            if url.path == "/api/live":
                try:
                    query = {key: values[0] for key, values in params.items()}
                    data = feed.read(query.get("session"), int(query.get("stream", -1)),
                                     int(query.get("after", 0)), int(query.get("threshold", 4)),
                                     int(query.get("history", -1)), query.get("refilter") == "1")
                except ValueError:
                    return self.send_error(400, "Invalid live cursor")
                except (sqlite3.Error, OSError):
                    return self.send_error(503, "Live data unavailable")
                return self.json(data)
            if url.path == "/api/laps":
                return self.list_laps({})
            key = params.get("id", [""])[0]
            if url.path not in ("/api/lap", "/download", "/api/photo"):
                return self.send_error(404)
            source, boundary = None, root
            if key.startswith("folders/"):
                token, _, relative = key.removeprefix("folders/").partition("/")
                if token not in folders or any(c in relative for c in ("\\", ":")):
                    return self.send_error(404)
                if any(part in ("", ".", "..") for part in relative.split("/")):
                    return self.send_error(404)
                source, boundary = folders[token]
                path = boundary / relative
                if path.suffix.lower() != ".json" or not archive_file(path, boundary):
                    return self.send_error(404)
            else:
                path = next((p for p in candidates(root) if p.relative_to(root).as_posix() == key), None)
                if path is None:
                    return self.send_error(404)
            try:
                data = folder_lap(path, source) if source else None
                if source and data is None:
                    return self.send_error(404)
                if url.path == "/download":
                    return self.send(path.read_bytes(), "application/json", path.name)
                threshold = int(params.get("threshold", [4])[0])
                if data is None:
                    data = read_lap(path)
                photo, png = lap_photo.read(path, pixels=url.path == "/api/photo")
                if url.path == "/api/photo":
                    if not png:
                        return self.send_error(404)
                    return self.send(png, "image/png")
                view = analyse(data, reference(registry.identify(data)), threshold)
                if photo:
                    view["photo"] = dict(view=photo["view"], upload=photo.get("upload"))
                target = path.with_name("target.json")
                if data["source"] == "ai" and archive_file(target, boundary):
                    view["target"] = json.loads(target.read_text(encoding="utf-8"))
                self.json(view)
            except LAP_ERRORS:
                self.send_error(400, "Invalid telemetry or threshold")

    return Dashboard


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=PORT)
    parser.add_argument("--mod", type=Path, default=default_mod())
    parser.add_argument("--demo", action="store_true", help="replay the bundled AI example in Live")
    args = parser.parse_args()
    with demo() if args.demo else nullcontext() as path, ThreadingHTTPServer(
            ("127.0.0.1", args.port), handler(load_track(args.mod), demo_path=path)) as server:
        print(f"Rubinho at http://127.0.0.1:{server.server_port}/  Ctrl+C stops.", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    main()
