"""Public sharing and persistent retries for Rubinho recordings."""
import argparse
import hashlib
import json
import logging
from logging.handlers import RotatingFileHandler
from types import SimpleNamespace
import threading
import time
from http.client import HTTPException
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import quote, urlsplit
from urllib.request import Request, urlopen

from beamng import lap_photo
from manager.recorder_https import open_verified
from shared import packages, recording

DEFAULT_SERVER = "https://rubinho.dibre.fun"
CONFIG = Path.home() / ".rubinho" / "sharing.json"
TIMEOUT = 15  # seconds per network operation
RETRY = (1, 3)  # seconds between manual attempts
RESCAN = 60  # seconds between background retries
MAX_SIZE = 24 * 1024**2  # bytes per recording


LOG_FILE = Path.home() / ".rubinho" / "recorder.log"
LOG_SIZE = 2 * 1024**2  # bytes per log
LOG_COPIES = 3  # previous logs
LOG = logging.getLogger("rubinho")
LOG.addHandler(logging.NullHandler())
TRANSFER = threading.Lock()


def start_log(path=LOG_FILE):
    path.parent.mkdir(parents=True, exist_ok=True)
    handler = RotatingFileHandler(path, maxBytes=LOG_SIZE, backupCount=LOG_COPIES, encoding="utf-8")
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
    LOG.setLevel(logging.INFO)
    LOG.addHandler(handler)
    return handler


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


def send(file, args, published=None, *, raw=None, raise_busy=False):
    """True for accepted, False for rejected, None for a transient failure."""
    photo = png = None
    phase = "upload"
    state = "pending"
    try:
        LOG.info("Uploading %s to %s", file.name, args.server)
        if raw is None:
            with file.open("rb") as source:
                raw = source.read(MAX_SIZE + 1)
        if len(raw) > MAX_SIZE:
            LOG.error("%s exceeds 24 MiB", file.name)
            print(f"{file.name}: exceeds 24 MiB", flush=True)
            return False
        package = file.name.endswith("_share.zip")
        content = "application/zip" if package else "application/json"
        author = quote(args.author, safe="")
        headers = {"Content-Type": content, "X-Author": author}
        photo, png = lap_photo.read(file, raw)
        if photo:
            headers["X-Rubinho-Photo"] = f"{photo['view']}/{photo['sha256']}" if png else "failed"
        request = Request(args.server + "/api/laps", data=raw, headers=headers)
        with open_verified(urlopen, request, TIMEOUT, 8192) as response:
            result = json.loads(response.read(8192))
            if type(result["duplicate"]) is not bool or type(result["lap"]["id"]) is not int:
                raise ValueError("Invalid archive reply")
        status = "already shared" if result["duplicate"] else "uploaded"
        print(f"{file.name}: {status} (#{result['lap']['id']})", flush=True)
        LOG.info("%s %s, lap #%s", file.name, status, result["lap"]["id"])
        if published:
            published(result["lap"]["id"])
        if png:
            phase = "photo upload"
            key = result["lap"]["id"]
            if result["lap"].get("photo") not in ("pending", "external", "current"):
                print(f"{file.name}: archive did not accept a photo. Local copy kept.", flush=True)
                LOG.warning("%s archive did not accept a photo", file.name)
                state = "rejected"
                return False
            request = Request(f"{args.server}/api/laps/{key}/photo", data=png,
                              headers={"Content-Type": "image/png", "X-Author": author})
            with open_verified(urlopen, request, TIMEOUT, 4096) as response:
                if json.loads(response.read(4096))["photo"] != photo["view"]:
                    raise ValueError("Invalid photo reply")
            state = "uploaded"
            LOG.info("%s photo uploaded, lap #%s", file.name, key)
            print(f"{file.name}: photo uploaded (#{key})", flush=True)
        return True
    except HTTPError as error:
        LOG.error("%s %s HTTP %s %s", file.name, phase, error.code, error.reason)
        error.close()
        if raise_busy and error.code == 429:
            raise
        print(f"{file.name}: {phase} HTTP {error.code}", flush=True)
        if error.code >= 500 or error.code in (408, 429):
            return None
        state = "rejected"
        return False
    except (OSError, HTTPException, ValueError, KeyError, TypeError, RecursionError) as error:
        LOG.error("%s %s failed: %s: %s", file.name, phase, type(error).__name__, error)
        print(f"{file.name}: {phase} failed ({error})", flush=True)
        return None
    finally:
        if png:
            try:
                lap_photo.write_status(file, dict(photo, upload=state))
            except OSError:
                LOG.exception("Could not save photo upload status for %s", file.name)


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
            if file.name.endswith("_share.zip") or file.name.startswith("human_native_"):
                marker.write_text(self.args.author, encoding="utf-8")
            else:
                marker.touch()
            self.notify(f"Queued {file.name} for upload.")
            self.wake.set()
            return True
        except OSError as error:
            self.notify(f"Could not queue {file.name}. Local recording kept.")
            LOG.exception("Could not queue %s", file.name)
            print(f"Could not queue {file.name} ({error}). Use --upload later.", flush=True)

    def drain(self):
        for marker in self.pending.glob(self.prefix + "*"):
            if not marker.name.endswith((".json", "_share.zip")):
                continue
            file = self.args.dir / marker.name
            with TRANSFER:
                if marker.is_file():
                    self.deliver(marker, file)

    def deliver(self, marker, file):
        self.notify(f"Uploading {file.name}…")
        published = []
        result = send(file, self.args, published.append)
        part = "Photo upload" if published else "Upload"
        if result is not None:
            # A permanent rejection needs manual correction. Keep the original.
            marker.unlink(missing_ok=True)
        if result:
            self.notify(f"Published {file.name} at {self.args.server}/laps/{published[0]}")
        elif result is None:
            self.notify(f"{part} pending for {file.name}. Retrying automatically.")
        else:
            self.notify(f"{part} rejected for {file.name}. Local recording kept.")

    def run(self):
        while True:
            self.wake.clear()
            try:
                self.drain()
            except OSError as error:
                self.notify("Upload queue unavailable. Retrying automatically.")
                LOG.exception("Upload queue unavailable")
                print(f"Upload queue unavailable ({error})", flush=True)
            self.wake.wait(RESCAN)


def pending_drivers(folder, server):
    """Recover pending desktop packages even if the driver changed since capture."""
    for marker in (folder / ".rubinho-pending").glob("*/human_*"):
        if not marker.name.endswith(("_share.zip", ".json")):
            continue
        try:
            with marker.open(encoding="utf-8") as stream:
                author = stream.read(81)
        except (ValueError, OSError):
            continue
        if author.strip() and author.isprintable() and len(author) <= 80:
            key = hashlib.sha256(json.dumps([server, author]).encode()).hexdigest()
            if marker.parent.name == key:
                yield author


def folder_files(folder):
    """Prefer a share package over its matching JSON. Never traverse the queue."""
    files = [p for p in folder.iterdir() if not p.is_symlink() and p.is_file()]
    archives = sorted(p for p in files if p.name.endswith("_share.zip"))
    paired = {p.with_name(p.name.removesuffix("_share.zip") + ".json") for p in archives}
    return archives + sorted(p for p in files if p.name.endswith(".json")
                             and p.name.startswith(("human_", "lap_")) and p not in paired)


def publish_one(file, server, fallback):
    with file.open("rb") as stream:
        raw = stream.read(MAX_SIZE + 1)
    if len(raw) > MAX_SIZE:
        raise ValueError("File exceeds 24 MiB")
    package = file.name.endswith("_share.zip")
    if package:
        _, data, _, _ = packages.read_package(raw, recording.parse)
    else:
        data = recording.parse(raw)
    fingerprint = recording.validate(data)[0]
    author = data.get("driver", fallback)
    if not isinstance(author, str) or not author.strip() or len(author) > 80 or not author.isprintable():
        raise ValueError("Missing or invalid driver name")
    args = SimpleNamespace(server=server, author=author.strip(), dir=file.parent)
    marker = Outbox(args).pending / file.name
    with TRANSFER:
        LOG.info("Checking %s on %s", file.name, server)
        url = server + "/api/laps/check/" + fingerprint
        with open_verified(urlopen, url, TIMEOUT, 4096) as response:
            existing = json.loads(response.read(4096))["lap"]
        if (existing is not None and (not package or existing["has_setup"])
                and existing.get("photo") != "pending"):
            LOG.info("%s already published as lap #%s", file.name, existing["id"])
            status = "skipped"
        else:
            # The server can attach a missing setup to the original lap atomically.
            result = send(file, args, raw=raw, raise_busy=True)
            if not result:
                return "failed"
            status = "uploaded"
        try:
            marker.unlink(missing_ok=True)
        except OSError:
            LOG.exception("Could not clear pending marker for %s", file.name)
        return status


def publish_folder(files, fallback, notify, server=DEFAULT_SERVER):
    counts = dict(uploaded=0, skipped=0, failed=0)
    for index, file in enumerate(files, 1):
        notify(f"Checking {index}/{len(files)}: {file.name}")
        try:
            try:
                status = publish_one(file, server, fallback)
            except HTTPError as error:
                if error.code != 429:
                    raise
                notify(f"Server busy. Retrying {file.name} in {RESCAN} seconds.")
                time.sleep(RESCAN)
                status = publish_one(file, server, fallback)
        except (OSError, HTTPException, ValueError, KeyError, TypeError, AttributeError,
                OverflowError, RecursionError, IndexError) as error:
            LOG.error("%s check failed: %s: %s", file.name, type(error).__name__, error)
            status = "failed"
        counts[status] += 1
    summary = "{uploaded} uploaded, {skipped} already online, {failed} failed.".format(**counts)
    LOG.info("Folder upload: %s", summary)
    return summary
