"""Replay the bundled AI runoff example through the same preview as a real run."""
import json
import tempfile
import threading
import time
from contextlib import contextmanager
from pathlib import Path

from shared.catalog import ROOT, read_lap
from .live import Session

EXAMPLE = ROOT / "ai_runs" / "ai_20261219_183913_142034"
RATE = 4  # simulation seconds per wall second
HOLD = 10  # s to inspect the finish before starting another run


def replay(path, stop):
    files = sorted(EXAMPLE.glob("lap_*.json"))
    laps = [read_lap(file) for file in files]
    target = json.loads((EXAMPLE / "target.json").read_bytes())
    frames, cuts, times = [], [], []
    for lap in laps:
        start = sum(times)
        points = lap["path"][1:] if frames else lap["path"]
        frames.extend(dict(p, t=start + p["t"]) for p in points)
        cuts.append(len(frames))
        times.append(lap["info"]["time_s"])
    while not stop.is_set():
        with Session("ai", check=laps[0], gate=laps[0]["gate"], target=target,
                     total=len(laps), demo_path=path) as session:
            start = time.monotonic()
            end = 0
            while end < len(frames) and not stop.wait(.1):
                now = RATE * (time.monotonic() - start)
                while end < len(frames) and frames[end]["t"] <= now:
                    end += 1
                done = sum(cut <= end for cut in cuts)
                first = session.first
                session.ingest(dict(cuts=cuts[:done], laps=times[:done]), first, frames[first-1:end])
            if not stop.is_set():
                for i, file in enumerate(files, 1):
                    session.saved(file, i)
        stop.wait(HOLD)


@contextmanager
def demo():
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "demo.sqlite3"
        stop = threading.Event()
        worker = threading.Thread(target=replay, args=(path, stop), daemon=True)
        worker.start()
        try:
            yield path
        finally:
            stop.set()
            worker.join()
