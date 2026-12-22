"""Public sharing and persistent retries for Rubinho recordings."""
import argparse
import hashlib
import json
import threading
import time
from http.client import HTTPException
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import quote, urlsplit
from urllib.request import Request, urlopen

DEFAULT_SERVER = "https://rubinho.dibre.fun"
CONFIG = Path.home() / ".rubinho" / "sharing.json"
TIMEOUT = 15  # seconds per network operation
RETRY = (1, 3)  # seconds between manual attempts
RESCAN = 60  # seconds between background retries
MAX_SIZE = 24 * 1024**2  # bytes per recording


def options(parser):
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--upload", type=Path, help="publish a saved lap and exit")
    mode.add_argument("--upload-dir", type=Path, help="publish all JSON files in a folder and exit")
    mode.add_argument("--configure", action="store_true", help="save sharing settings and exit")
    parser.add_argument("--author", help="public author name")
    parser.add_argument("--server", help="archive base URL")
    parser.add_argument("--auto-upload", action=argparse.BooleanOptionalAction, default=None,
                        help="publish completed laps in the background")


def configure(args):
    try:
        saved = json.loads(CONFIG.read_text(encoding="utf-8")) if CONFIG.exists() else {}
        if not isinstance(saved, dict):
            raise ValueError
        for key, default in (("server", DEFAULT_SERVER), ("author", ""), ("auto_upload", False)):
            if getattr(args, key) is None:
                setattr(args, key, saved.get(key, default))
        args.author = args.author.strip()
        args.server = args.server.rstrip("/")
        url = urlsplit(args.server)
        if (url.scheme not in ("http", "https") or not url.hostname or url.username
                or url.query or url.fragment or not isinstance(args.auto_upload, bool)):
            raise ValueError
        _ = url.port
    except (AttributeError, OSError, ValueError) as error:
        raise ValueError(f"Check --server and settings in {CONFIG}") from error
    if args.auto_upload or args.upload or args.upload_dir or args.configure:
        if not args.author or not args.author.isprintable() or len(args.author) > 80:
            raise ValueError("Provide --author with 1-80 printable characters to share laps.")
    if args.configure:
        CONFIG.parent.mkdir(parents=True, exist_ok=True)
        tmp = CONFIG.with_suffix(".tmp")
        tmp.write_text(json.dumps(dict(author=args.author, server=args.server,
                                       auto_upload=args.auto_upload)), encoding="utf-8")
        tmp.replace(CONFIG)
        print(f"Settings saved to {CONFIG}. Auto-upload: {args.auto_upload}")
        return True
    if args.upload or args.upload_dir:
        if args.upload_dir and not args.upload_dir.is_dir():
            raise ValueError("Upload folder not found.")
        files = [args.upload] if args.upload else sorted(
            p for p in args.upload_dir.iterdir() if p.is_file() and p.suffix.lower() == ".json")
        if not files:
            raise ValueError("No JSON files found.")
        failed = 0
        for file in files:
            for attempt in range(len(RETRY) + 1):
                result = send(file, args)
                if result is not None or attempt == len(RETRY):
                    break
                time.sleep(RETRY[attempt])
            if not result:
                failed += 1
        if failed:
            raise ValueError(f"{failed} upload(s) failed. Files kept locally. Run again to retry.")
        return True
    return False


def send(file, args, published=None):
    """True for accepted, False for rejected, None for a transient failure."""
    try:
        with file.open("rb") as source:
            raw = source.read(MAX_SIZE + 1)
        if len(raw) > MAX_SIZE:
            print(f"{file.name}: exceeds 24 MiB", flush=True)
            return False
        package = file.name.endswith("_share.zip")
        content = "application/zip" if package else "application/json"
        request = Request(args.server + "/api/laps", data=raw,
                          headers={"Content-Type": content, "X-Author": quote(args.author, safe="")})
        with urlopen(request, timeout=TIMEOUT) as response:
            result = json.loads(response.read(8192))
            if type(result["duplicate"]) is not bool or not isinstance(result["lap"]["id"], int):
                raise ValueError("Invalid archive reply")
        status = "already shared" if result["duplicate"] else "uploaded"
        print(f"{file.name}: {status} (#{result['lap']['id']})", flush=True)
        if published:
            published(result["lap"]["id"])
        return True
    except HTTPError as error:
        error.close()
        print(f"{file.name}: HTTP {error.code}", flush=True)
        return None if error.code >= 500 or error.code in (408, 429) else False
    except (OSError, HTTPException, ValueError, KeyError, TypeError, RecursionError) as error:
        print(f"{file.name}: upload failed ({error})", flush=True)
        return None


class Outbox:
    """Only retry files explicitly queued for this destination and author."""

    def __init__(self, args, notify=None, prefix="lap_"):
        self.args = args
        self.notify = notify or (lambda message: None)
        self.prefix = prefix
        key = hashlib.sha256(json.dumps([args.server, args.author]).encode()).hexdigest()
        self.pending = args.dir / ".rubinho-pending" / key
        self.wake = threading.Event()

    def start(self):
        print(f"Auto-upload enabled for {self.args.server}", flush=True)
        threading.Thread(target=self.run, daemon=True).start()

    def enqueue(self, file):
        try:
            self.pending.mkdir(parents=True, exist_ok=True)
            marker = self.pending / file.name
            if file.name.endswith("_share.zip"):
                marker.write_text(self.args.author, encoding="utf-8")
            else:
                marker.touch()
            self.notify(f"Queued {file.name} for upload.")
            self.wake.set()
        except OSError as error:
            self.notify(f"Could not queue {file.name}. Local recording kept.")
            print(f"Could not queue {file.name} ({error}). Use --upload later.", flush=True)

    def drain(self):
        for marker in self.pending.glob(self.prefix + "*"):
            if not marker.name.endswith((".json", "_share.zip")):
                continue
            file = self.args.dir / marker.name
            self.notify(f"Uploading {file.name}…")
            result = send(file, self.args, lambda key: self.notify(
                f"Published {file.name} at {self.args.server}/laps/{key}"))
            if result is not None:
                # A permanent rejection needs manual correction. Keep the original.
                marker.unlink(missing_ok=True)
            if result is None:
                self.notify(f"Upload pending for {file.name}. Retrying automatically.")
            elif not result:
                self.notify(f"Upload rejected for {file.name}. Local recording kept.")

    def run(self):
        while True:
            self.wake.clear()
            try:
                self.drain()
            except OSError as error:
                self.notify("Upload queue unavailable. Retrying automatically.")
                print(f"Upload queue unavailable ({error})", flush=True)
            self.wake.wait(RESCAN)


def pending_drivers(folder, server):
    """Recover pending desktop packages even if the driver changed since capture."""
    for marker in (folder / ".rubinho-pending").glob("*/human_*_share.zip"):
        try:
            with marker.open(encoding="utf-8") as stream:
                author = stream.read(81)
        except (ValueError, OSError):
            continue
        if author.strip() and author.isprintable() and len(author) <= 80:
            key = hashlib.sha256(json.dumps([server, author]).encode()).hexdigest()
            if marker.parent.name == key:
                yield author
