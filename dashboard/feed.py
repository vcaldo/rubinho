"""Incremental, read-only view of the latest local recorder session."""
import json
import sqlite3
import threading
import time
from contextlib import closing

from shared.catalog import EventLog, Trajectory
from tracks import registry
from .live import cache_path

STALE_SECONDS = 2.0  # s without recorder signal


class Feed:
    def __init__(self, track, root, demo_path=None):
        self.path = demo_path or cache_path(root)
        self.track = track
        self.lock = threading.Lock()
        self.key = None

    def read(self, session="", stream=-1, after=0, threshold=4, history=-1, filter_changed=False):
        if threshold not in range(1, 5) or after < 0:
            raise ValueError("Invalid live cursor")
        if not self.path.exists():
            return {"status": "idle"}
        with self.lock:
            with closing(sqlite3.connect(self.path.as_uri() + "?mode=ro", uri=True, timeout=.2)) as db:
                # Read one consistent state, even if a lap changes during the query.
                db.execute("BEGIN")
                row = db.execute("SELECT session, state FROM preview").fetchone()
                if not row:
                    return {"status": "idle"}
                current, raw = row
                state = json.loads(raw)
                key = current, state["stream"]
                if key != self.key:
                    self.key = key
                    course = next((c for c in registry.COURSES if c.LEVEL == state["level"].lower()
                                   and c.LAYOUT == state.get("layout", "gp")), None)
                    road = registry.calibration(course) if course and course is not registry.DEFAULT else self.track
                    self.path_view = Trajectory(road, state["level"])
                    self.logs = {}
                if session != current:
                    state["target"] = json.loads(db.execute("SELECT target FROM preview").fetchone()[0])
                if session != current or history != state["historyVersion"]:
                    state["history"] = json.loads(db.execute("SELECT history FROM preview").fetchone()[0])
                points = self.path_view.points
                rows = db.execute("SELECT point FROM frames WHERE seq >= ? ORDER BY seq", (len(points),)).fetchall()
            for raw, in rows:
                self.path_view.add(json.loads(raw))
            if (session, stream) != key or after > len(points):
                after = 0
            if threshold not in self.logs:
                self.logs[threshold] = EventLog(threshold)
            log = self.logs[threshold]
            log.extend(points)
            stale = (state["status"] in ("waiting", "recording")
                     and time.time() - state["signal"] > STALE_SECONDS)
            return dict(state, first=after, points=points[after:], stale=stale,
                        events=log.since(0 if filter_changed else after))
