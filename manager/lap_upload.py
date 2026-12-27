"""Public sharing and persistent retries for Rubinho recordings."""
import argparse
import gzip
import hashlib
import json
import logging
import re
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
from shared import packages, recording, storage
from tracks import registry

DEFAULT_SERVER = "https://rubinho.dibre.fun"
CONFIG = storage.USER.config / "sharing.json"
TIMEOUT = 15  # seconds per network operation
RETRY = (1, 3)  # seconds between manual attempts
RESCAN = 60  # seconds between background retries
MAX_SIZE = 24 * 1024**2  # bytes per HTTP request, including compressed recordings


LOG_FILE = storage.USER.log
LOG_SIZE = 2 * 1024**2  # bytes per log
LOG_COPIES = 3  # previous logs
LOG_LINE = 1024  # characters per event
LOG = logging.getLogger("rubinho")
LOG.addHandler(logging.NullHandler())
LOG.propagate = False
TRANSFER = threading.Lock()


class DiagnosticLog(RotatingFileHandler):
    """Keep local paths, query strings and tracebacks out of support logs."""
    failed = False

    def format(self, record):
        message = record.getMessage().replace(str(Path.home()), "~")
        message = re.sub(r"https?://\S+", "[server]", message)
        message = re.sub(r"(?i)(?:authorization|token|password|x-author)[:=]\s*\S+", "[private]", message)
        if record.exc_info:
            message += " (" + record.exc_info[0].__name__ + ")"
        timestamp = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(record.created))
        return f"{timestamp} {record.levelname} {' '.join(message.split())[:LOG_LINE]}"

    def handleError(self, record):
        # A full disk or a log viewer holding a rotated file must never stop capture.
        self.failed = True


def start_log(path=LOG_FILE):
    path.parent.mkdir(parents=True, exist_ok=True)
    handler = DiagnosticLog(path, maxBytes=LOG_SIZE, backupCount=LOG_COPIES, encoding="utf-8")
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
        saved = storage.read_settings(CONFIG, storage.USER.legacy / "sharing.json")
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
        lap_photo.atomic(CONFIG, json.dumps(dict(author=args.author, server=args.server,
                                                 auto_upload=args.auto_upload)).encode())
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


def local_bytes(file):
    """Keep JSON-only laps readable up to the same limit as the JSON in a share ZIP."""
    limit = MAX_SIZE if file.name.endswith("_share.zip") else packages.MAX_LAP
    with file.open("rb") as stream:
        raw = stream.read(limit + 1)
    if len(raw) > limit:
        raise ValueError(f"File exceeds {limit // 1024**2} MiB")
    return raw


def send(file, args, published=None, *, raw=None, raise_busy=False, resume=None, permitted=None):
    """True for accepted, False for rejected, None for a transient failure."""
    photo = png = None
    phase = "upload"
    state = "pending"
    try:
        LOG.info("Uploading %s", file.name)
        if raw is None:
            try:
                raw = local_bytes(file)
            except ValueError as error:
                LOG.error("%s: %s", file.name, error)
                print(f"{file.name}: {error}", flush=True)
                return False
        package = file.name.endswith("_share.zip")
        content = "application/zip" if package else "application/json"
        author = quote(args.author, safe="")
        headers = {"Content-Type": content, "X-Author": author}
        photo, png = lap_photo.read(file, raw)
        if photo:
            headers["X-Rubinho-Photo"] = f"{photo['view']}/{photo['sha256']}" if png else "failed"
        if resume is not None:
            result = dict(duplicate=True, lap=resume)
        else:
            # Only compress on the wire. Photos and receipts refer to the unchanged JSON.
            body = raw
            if not package and MAX_SIZE < len(raw) <= packages.MAX_LAP:
                body = gzip.compress(raw, compresslevel=3, mtime=0)
                headers["Content-Encoding"] = "gzip"
            if len(body) > MAX_SIZE:
                LOG.error("%s exceeds 24 MiB on upload", file.name)
                print(f"{file.name}: upload exceeds 24 MiB", flush=True)
                return False
            if permitted and not permitted():
                return None
            request = Request(args.server + "/api/laps", data=body, headers=headers)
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
            if permitted and not permitted():
                return None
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
        LOG.error("%s %s HTTP %s", file.name, phase, error.code)
        error.close()
        if raise_busy and error.code == 429:
            raise
        print(f"{file.name}: {phase} HTTP {error.code}", flush=True)
        if error.code >= 500 or error.code in (408, 429):
            return None
        state = "rejected"
        return False
    except (OSError, HTTPException, ValueError, KeyError, TypeError, RecursionError) as error:
        LOG.error("%s %s failed: %s", file.name, phase, type(error).__name__)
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
            content = self.args.author if file.name.endswith("_share.zip") or file.name.startswith("human_") else ""
            lap_photo.atomic(marker, content.encode())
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


def pending_items(folder, server, authors=(), *, unrecognized=None):
    """Recover pending desktop packages even if the driver changed since capture."""
    root = folder / ".rubinho-pending"
    try:
        if storage.linked(root):
            raise OSError("Linked upload queue")
        queues = sorted(root.iterdir())
    except FileNotFoundError:
        return
    for queue in queues:
        if storage.linked(queue) or not queue.is_dir():
            continue
        for marker in sorted(queue.iterdir()):
            if not marker.name.startswith("human_") or not marker.name.endswith(("_share.zip", ".json")):
                continue
            try:
                if storage.linked(marker) or not marker.is_file():
                    raise ValueError("Invalid pending item")
                with marker.open(encoding="utf-8") as stream:
                    saved = stream.read(81)
            except FileNotFoundError:
                continue  # Another completed upload may have just removed it.
            except (OSError, ValueError):
                if unrecognized is not None:
                    unrecognized.append(marker)
                continue
            for author in (saved,) if saved else authors:
                if author.strip() and author.isprintable() and len(author) <= 80:
                    key = hashlib.sha256(json.dumps([server, author]).encode()).hexdigest()
                    if queue.name == key:
                        yield marker, author
                        break
            else:
                if unrecognized is not None:
                    unrecognized.append(marker)


def pending_drivers(folder, server):
    for _, author in pending_items(folder, server):
        yield author


def folder_files(folder):
    """Prefer a share package over its matching JSON. Never traverse the queue."""
    files = [p for p in folder.iterdir() if not p.is_symlink() and p.is_file()]
    archives = sorted(p for p in files if p.name.endswith("_share.zip"))
    paired = {p.with_name(p.name.removesuffix("_share.zip") + ".json") for p in archives}
    return archives + sorted(p for p in files if p.name.endswith(".json")
                             and p.name.startswith(("human_", "lap_")) and p not in paired)


def read_recording(file):
    if storage.linked(file) or not file.is_file():
        raise ValueError("Select an original recording")
    raw = local_bytes(file)
    if file.name.endswith("_share.zip"):
        _, data, _, _ = packages.read_package(raw, recording.parse)
    else:
        data = recording.parse(raw)
    return raw, data, recording.validate(data)[0]


def receipt(file, raw, server):
    """Keep publication history separate from mutable photo status and the delivery queue."""
    digest = hashlib.sha256(server.encode() + b"\0")
    digest.update(raw)
    return file.parent / ".rubinho-published" / digest.hexdigest()


def published_id(file, raw, server):
    proof = receipt(file, raw, server)
    try:
        if not storage.linked(proof.parent) and not storage.linked(proof):
            with proof.open("rb") as stream:
                value = stream.read(21)
            if 0 < len(value) <= 20 and value.isdigit() and int(value) > 0:
                return int(value)
    except OSError:
        pass


def remember(file, raw, server, key):
    # A missing receipt never stops delivery or bypasses a server check on retry.
    proof = receipt(file, raw, server)
    try:
        proof.parent.mkdir(exist_ok=True)
        if not storage.linked(proof.parent):
            lap_photo.atomic(proof, str(key).encode())
    except OSError:
        LOG.warning("%s published. Cannot save its public ID", file.name)


def checked_upload(file, server, fallback, *, queued=False, permitted=None):
    """Reconcile a retry with the server, including a lost reply after a successful POST."""
    raw, data, fingerprint = read_recording(file)
    package = file.name.endswith("_share.zip")
    author = data.get("driver", fallback)
    if not isinstance(author, str) or not author.strip() or len(author) > 80 or not author.isprintable():
        raise ValueError("Missing or invalid driver name")
    if queued and author.strip() != fallback:
        raise ValueError("The driver no longer matches the queued recording")
    args = SimpleNamespace(server=server, author=author.strip(), dir=file.parent)
    marker = Outbox(args).pending / file.name
    with TRANSFER:
        if (queued and not marker.is_file()) or (permitted and not permitted()):
            return "paused", None
        LOG.info("Checking %s", file.name)
        url = server + "/api/laps/check/" + fingerprint
        with open_verified(urlopen, url, TIMEOUT, 4096) as response:
            existing = json.loads(response.read(4096))["lap"]
        complete = existing is not None and (not package or existing["has_setup"])
        if existing is not None and type(existing["id"]) is not int:
            raise ValueError("Invalid archive reply")
        # A trajectory fingerprint predates layout metadata. Never bind a retry to another circuit.
        if existing and "layout" in existing:
            course = registry.identify(data)
            if (existing.get("level"), existing["layout"]) != (course.LEVEL, course.LAYOUT):
                raise ValueError("The archived lap belongs to a different layout")
        if complete and existing.get("photo") != "pending":
            LOG.info("%s already published as lap #%s", file.name, existing["id"])
            status = "skipped"
            key = existing["id"]
            info, _ = lap_photo.read(file, raw, pixels=False)
            if info and info.get("upload") == "pending" and existing.get("photo") == info["view"]:
                lap_photo.write_status(file, dict(info, upload="uploaded"))
        else:
            # The server can attach a missing setup to the original lap atomically.
            published = []
            if complete and not lap_photo.read(file, raw)[1]:
                raise ValueError("Restore the pending finish photo")
            result = send(file, args, published.append, raw=raw, raise_busy=True,
                          resume=existing if complete else None, permitted=permitted)
            if not result:
                return ("retry" if result is None else "failed"), published[0] if published else None
            key = published[0]
            status = "uploaded"
        remember(file, raw, server, key)
        marker.unlink(missing_ok=True)
        return status, key


def publish_one(file, server, fallback):
    status, _ = checked_upload(file, server, fallback)
    return status if status in ("skipped", "uploaded") else "failed"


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
            reason = "TimeoutError: timed out" if isinstance(error, TimeoutError) else type(error).__name__
            LOG.error("%s check failed (%s)", file.name, reason)
            status = "failed"
        counts[status] += 1
    summary = "{uploaded} uploaded, {skipped} already online, {failed} failed.".format(**counts)
    LOG.info("Folder upload: %s", summary)
    return summary
