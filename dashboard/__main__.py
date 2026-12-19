"""Serve the read-only dashboard on the loopback interface."""
import argparse
import json
import sqlite3
from contextlib import nullcontext
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from .catalog import ROOT, analyse, candidates, read_lap, summary
from .demo import demo
from .feed import Feed
from .track import DEFAULT_MOD, load_track

PORT = 8765  # local HTTP port
STATIC = {"/": ("index.html", "text/html"), "/style.css": ("style.css", "text/css"),
          "/app.js": ("app.js", "text/javascript"), "/live.js": ("live.js", "text/javascript"),
          "/signals.js": ("signals.js", "text/javascript"),
          "/leaderboard.js": ("leaderboard.js", "text/javascript")}


def handler(track, root=ROOT, demo_path=None):
    feed = Feed(track, root, demo_path)

    class Dashboard(BaseHTTPRequestHandler):
        def log_request(self, *args):
            if not self.path.startswith("/api/live"):
                super().log_request(*args)

        def send(self, body, mime, filename=None):
            self.send_response(200)
            self.send_header("Content-Type", mime + "; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Content-Length", str(len(body)))
            if filename:
                self.send_header("Content-Disposition", f'attachment; filename="{filename}"')
            self.end_headers()
            self.wfile.write(body)

        def json(self, data):
            self.send(json.dumps(data, allow_nan=False, separators=(",", ":")).encode(), "application/json")

        def do_GET(self):
            url = urlsplit(self.path)
            params = parse_qs(url.query)
            if url.path in STATIC:
                name, mime = STATIC[url.path]
                return self.send(Path(__file__).with_name(name).read_bytes(), mime)
            if url.path == "/api/map":
                return self.json(track.as_dict())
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
            files = {path.relative_to(root).as_posix(): path for path in candidates(root)}
            if url.path == "/api/laps":
                laps, skipped = [], []
                for key, path in sorted(files.items(), reverse=True):
                    try:
                        item = summary(read_lap(path), key)
                        if item["source"] == "ai":
                            run = path.parent.with_suffix(".json")
                            if run.is_file() and run.resolve().is_relative_to(root):
                                item["label"] = json.loads(run.read_text(encoding="utf-8")).get("label")
                        laps.append(item)
                    except (ValueError, KeyError, TypeError, OSError, AttributeError, IndexError):
                        skipped.append(key)
                return self.json(dict(laps=laps, skipped=skipped))
            key = params.get("id", [""])[0]
            if url.path not in ("/api/lap", "/download") or key not in files:
                return self.send_error(404)
            path = files[key]
            try:
                if url.path == "/download":
                    return self.send(path.read_bytes(), "application/json", path.name)
                threshold = int(params.get("threshold", [4])[0])
                data = read_lap(path)
                view = analyse(data, track, threshold)
                target = path.with_name("target.json")
                if data["source"] == "ai" and target.is_file() and target.resolve().is_relative_to(root):
                    view["target"] = json.loads(target.read_text(encoding="utf-8"))
                self.json(view)
            except (ValueError, KeyError, TypeError, OSError, AttributeError, IndexError):
                self.send_error(400, "Invalid telemetry or threshold")

    return Dashboard


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=PORT)
    parser.add_argument("--mod", type=Path, default=DEFAULT_MOD)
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
