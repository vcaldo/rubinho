"""Recorder-side preview. A slow reader never holds up a recorder."""
import hashlib
import json
import math
import sqlite3
import tempfile
import threading
import time
import uuid
from contextlib import closing
from pathlib import Path

from tracks.interlagos import LEVEL
from shared import telemetry
from shared.catalog import ARCHIVE, ROOT

WRITE_PERIOD = .08  # s between cache commits
MAX_POINTS = 100_000  # samples per preview, above 900 s at 50 Hz
MAX_HISTORY = 200  # completed laps retained in the session list


def cache_path(root):
    key = hashlib.sha256(str(root.resolve()).casefold().encode()).hexdigest()[:20]
    return Path(tempfile.gettempdir()) / f"rubinho-live-{key}.sqlite3"


class Publisher:
    """One replaceable snapshot, with an append-only list shared up to a fixed length."""

    def __init__(self, path, session, target):
        self.path, self.session, self.target = path, session, target
        # Windows can give consecutive processes the same wall-clock tick.
        self.started = time.time_ns(), time.perf_counter_ns()
        self.stream, self.saved, self.previous = None, 0, None
        self.pending = None
        self.lock = threading.Lock()
        self.stop = threading.Event()
        self.worker = threading.Thread(target=self._write, daemon=True)
        self.worker.start()

    def submit(self, state, points, history):
        with self.lock:
            self.pending = state, points, len(points), history

    def close(self):
        self.stop.set()
        self.worker.join(timeout=1)

    def _write(self):
        try:
            with closing(sqlite3.connect(self.path, timeout=.4)) as db:
                try:
                    db.execute("PRAGMA journal_mode=WAL")
                except sqlite3.OperationalError:
                    # Two first-time writers may try to switch journal mode together.
                    time.sleep(min(WRITE_PERIOD, .1))
                    db.execute("PRAGMA journal_mode=WAL")
                db.execute("PRAGMA synchronous=NORMAL")
                db.execute("CREATE TABLE IF NOT EXISTS preview "
                           "(session TEXT, started INTEGER, tick INTEGER, state TEXT, target TEXT, history TEXT)")
                db.execute("CREATE TABLE IF NOT EXISTS frames (seq INTEGER PRIMARY KEY, point TEXT)")
                while True:
                    closing_now = self.stop.wait(WRITE_PERIOD)
                    with self.lock:
                        item, self.pending = self.pending, None
                    if item and not self._commit(db, *item):
                        return
                    if closing_now:
                        return
        except (sqlite3.Error, OSError, TypeError, ValueError):
            # The cache is disposable. A disconnected preview will age out in the UI.
            return

    def _commit(self, db, state, points, size, history):
        with db:
            if self.stream is None:
                # A delayed first flush must not overwrite a newer recorder.
                db.execute("BEGIN IMMEDIATE")
                owner = db.execute("SELECT started, tick FROM preview").fetchone()
                if owner and owner > self.started:
                    return False
                db.execute("DELETE FROM preview")
                db.execute("INSERT INTO preview VALUES (?, ?, ?, NULL, ?, NULL)",
                           (self.session, *self.started, json.dumps(self.target)))
            if not db.execute("UPDATE preview SET state=? WHERE session=?",
                              (json.dumps(state, allow_nan=False), self.session)).rowcount:
                return False
            if self.previous is not history:
                db.execute("UPDATE preview SET history=?", (json.dumps(history),))
                self.previous = history
            if self.stream != state["stream"]:
                db.execute("DELETE FROM frames")
                self.stream, self.saved = state["stream"], 0
            db.executemany("INSERT INTO frames VALUES (?, ?)",
                           ((i, json.dumps(points[i], allow_nan=False)) for i in range(self.saved, size)))
            self.saved = size
        return True


class Session:
    def __init__(self, origin, *, root=ROOT, check=None, gate=None, target=None, total=None, demo_path=None,
                 short_start=False):
        self.root = root
        self.motion = origin == "motionsim"
        self.ai = origin == "ai"
        self.standing = self.ai and not short_start
        self.total = total
        self.history = []
        self.points = []
        self.last_lap = None
        self.first = 1  # next one-based GE trace index
        self.start = 0 if self.standing else None
        self.last_stamp = None
        self.trace_stamp = None
        self.motion_index = 0
        self.count = 0
        self.generation = 0
        check = check or {}
        self.state = dict(session=uuid.uuid4().hex, origin=origin, source="ai" if self.ai else "human",
                          clock="wall" if self.motion else "simulation", level=check.get("level", LEVEL),
                          layout=check.get("layout", "gp"),
                          vehicle=check.get("vehicle", "Unknown"), configuration=check.get("configuration"),
                          gate=gate, lap=1, total=total, start="standing" if self.standing else None,
                          status="waiting", elapsed=0, signal=time.time(), provisional=self.motion,
                          historyVersion=0, demo=bool(demo_path), cursor=None)
        self.publisher = None
        try:
            self.publisher = Publisher(demo_path or cache_path(root), self.state["session"], target)
        except (OSError, RuntimeError):
            pass
        self.publish()

    def __enter__(self):
        return self

    def __exit__(self, kind, error, traceback):
        if kind or self.state["status"] not in ("finished", "cancelled"):
            reason = "Stopped" if not error or isinstance(error, KeyboardInterrupt) else str(error)[:160]
            self.publish(status="cancelled", reason=reason)
        if self.publisher:
            self.publisher.close()

    def publish(self, **changes):
        self.state.update(changes, stream=self.generation, size=len(self.points))
        if self.publisher:
            self.publisher.submit(self.state.copy(), self.points, self.history)

    def reset(self):
        self.generation += 1
        self.points = []
        self.motion_index = 0
        self.state["cursor"] = None
        self.state.pop("limited", None)

    def complete(self, duration, start, file=None):
        self.count += 1
        lap = dict(lap=self.count, time=duration, start=start, file=self.key(file) if file else None)
        self.history = [*self.history, lap][-MAX_HISTORY:]
        self.state["historyVersion"] += 1

    def key(self, file):
        try:
            path = file.resolve().relative_to(self.root)
        except (ValueError, OSError):
            return None
        if any(len(path.parts) == len(Path(pattern).parts) and path.match(pattern) for pattern in ARCHIVE):
            return path.as_posix()

    def saved(self, file, lap):
        self.history = [dict(h, file=self.key(file)) if h["lap"] == lap else h for h in self.history]
        self.publish(historyVersion=self.state["historyVersion"] + 1)

    def motion_sample(self, recorder, event, lap=None, file=None, packet=None):
        """Mirror the retained one-metre samples, including the recorder's own seam."""
        self.state["signal"] = time.time()
        if event == "jump":
            self.reset()
            self.last_lap = None
            self.publish(status="cancelled", reason="Reset or teleport", elapsed=0,
                         gate=None, start=None, provisional=True)
            return
        retained = recorder.points
        provisional = recorder.finish_line is None
        if event == "lap":
            self.complete(lap["info"]["time_s"], self.state["start"], file)
            self.last_lap = lap
            self.state.pop("reason", None)
        if event == "lap" or provisional != self.state["provisional"]:
            self.reset()
        first = retained[0]
        if not provisional and not self.state["gate"]:
            x, y, dx, dy = recorder.finish_line
            self.state["gate"] = dict(x=x, y=y, dir=dict(x=dx, y=dy))
        for i in range(self.motion_index, min(len(retained), MAX_POINTS)):
            p = retained[i]
            # An interpolated crossing can land exactly on the next recorded point.
            if i == 1 and p["d"] == first["d"] and p["t"] == first["t"]:
                continue
            self.points.append(dict(x=p["x"], y=p["y"], z=p["z"], t=p["t"] - first["t"], v=p["v"]))
        self.motion_index = len(retained)
        # Between retained points the last packet is a transient cursor. In particular,
        # a stationary car can report zero speed without adding another metre.
        cursor = None
        last = retained[-1]
        if packet and recorder.clock > last["t"] and len(retained) <= MAX_POINTS:
            x, y, _ = packet["pos"]
            step = math.dist(packet["pos"], (last["x"], last["y"], last["z"]))
            cursor = dict(x=x, y=y, t=recorder.clock - first["t"], v=packet["v"] * 3.6,
                          d=last["d"] - first["d"] + step, wheels={})
        self.publish(status="recording", provisional=provisional, lap=self.count + 1,
                     start=None if provisional else "rolling", elapsed=recorder.clock - first["t"], cursor=cursor,
                     limited=len(retained) > MAX_POINTS)

    def stop_motion(self):
        if self.last_lap:
            self.reset()
            self.points = self.last_lap["path"][:MAX_POINTS]
            self.publish(status="finished", lap=self.count, elapsed=self.history[-1]["time"],
                         limited=len(self.last_lap["path"]) > MAX_POINTS)
        else:
            self.publish(status="cancelled", reason="Stopped before the finish")

    def ingest(self, state, first, batch):
        """Consume immutable GE samples. The inclusive cut belongs to both timed laps."""
        stamp = state.get("lastTime")
        if self.state["status"] == "waiting" and stamp is not None and stamp != self.last_stamp:
            self.last_stamp = stamp
            self.state["signal"] = time.time()
        cuts = state.get("cuts") or []
        times = state.get("laps") or []
        if self.ai and not self.standing and self.start is None:
            # The AI approach stays in GE for the wheel audit, outside the live lap.
            self.first = cuts[0] if cuts else state["samples"] + 1
        if first > self.first or len(cuts) < len(times) + (0 if self.standing else 1):
            self.publish()
            return  # retry from the missing index on the next poll
        for frame in batch[self.first - first:]:
            if self.total is not None and self.count >= self.total:
                break
            if self.start is None and cuts[0] != self.first:
                break
            try:
                if self.trace_stamp is not None and frame["t"] <= self.trace_stamp:
                    break
                start = frame["t"] if self.start is None else self.start
                point = telemetry.sample(frame, start, not self.points)
            except (KeyError, TypeError, AttributeError, ValueError):
                # Retry a malformed preview from its index. The final trace is read independently.
                break
            self.trace_stamp = frame["t"]
            if self.start is None:
                self.start = frame["t"]
                self.state["start"] = "rolling"
            if len(self.points) < MAX_POINTS:
                self.points.append(point)
            else:
                self.state["limited"] = True
            self.state.update(status="recording", elapsed=frame["t"] - self.start, signal=time.time())
            cut = self.count + (0 if self.standing else 1)
            if self.count < len(times) and self.first == cuts[cut]:
                self.complete(times[self.count], self.state["start"])
                if self.count == self.total:
                    self.state.update(status="finished", elapsed=times[self.count - 1])
                else:
                    self.reset()
                    self.start = frame["t"]
                    self.points.append(telemetry.sample(frame, self.start, True))
                    self.state.update(lap=self.count + 1, start="rolling", elapsed=0)
            self.first += 1
        self.publish()
