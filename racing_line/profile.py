"""Distance alignment for line diagnosis and the offline driver's reference."""
import bisect
import math
import statistics
from pathlib import Path

from dashboard.catalog import read_lap
from . import archive, bench, evidence

SECTORS = (
    (0, 360, "1", "First left"),
    (360, 460, "2", "Right switchback"),
    (460, 1200, "3", "Long left and back straight"),
    (1200, 1450, "4", "Downhill left"),
    (1450, 1800, "5", "Lake exit"),
    (1800, 2180, "6–7", "Double right"),
    (2180, 2340, "8", "Tight right"),
    (2340, 2530, "9", "Long left"),
    (2530, 2800, "10", "Right hairpin"),
    (2800, 3050, "11", "Downhill sweep"),
    (3050, 3290, "12", "Uphill exit"),
    (3290, 3800, "13–14", "Climb"),
    (3800, 4310, "15", "Finish straight"),
)  # m along the dashboard reference, informal corner groups
BRAKE = 0.1  # fraction of applied pedal travel
THROTTLE = 0.9  # fraction of applied pedal travel


def representative(rows, line):
    """Choose one measured lap nearest the median. Never splice a driver reference."""
    valid = [r for r in rows if r["line"] == line and evidence.eligible(r)]
    if not valid:
        raise ValueError(f"No eligible measurements for {line}")
    median = statistics.median(r["rolling_lap_s"] for r in valid)
    return min(valid, key=lambda r: (abs(r["rolling_lap_s"] - median), r["id"]))


def measured(folder, row, number=None):
    if number is None:
        number = evidence.rolling(row)["lap"]
    with archive.attempt(folder, row) as attempt:
        path = attempt / Path(row["summary"]).stem / f"lap_{number:03d}.json"
        if bench.digest(path.read_bytes()) != row["laps"][number - 1]["sha256"]:
            raise ValueError(f"Telemetry changed for {row['id']}")
        return read_lap(path)


class Profile:
    """Nearest sample lookup by common circuit distance, including wraparound."""
    def __init__(self, track, points):
        samples = []
        for p in points:
            found = track.locate(p["x"], p["y"])
            if found is None:
                continue
            i, s = found
            a, b, c, d, _ = track.sections[i]
            width = math.hypot(c - a, d - b)
            right = ((p["x"] - a) * (c - a) + (p["y"] - b) * (d - b)) / width
            samples.append(dict(p, s=s, lateral=right - width / 2, right=right, left=width - right))
        if not samples:
            raise ValueError("No matching positions")
        self.samples = sorted(samples, key=lambda p: p["s"])
        self.s = [p["s"] for p in self.samples]
        self.length = track.length

    def at(self, s):
        s %= self.length
        i = bisect.bisect_left(self.s, s)
        j = i % len(self.s)
        left, right = (s - self.s[i - 1]) % self.length, (self.s[j] - s) % self.length
        return self.samples[i - 1 if left < right else j]

    def section(self, start, end):
        return self.samples[bisect.bisect_left(self.s, start):bisect.bisect_left(self.s, end)]

    def corners(self):
        for start, end, number, name in SECTORS:
            samples = self.section(start, end)
            slow = min(samples, key=lambda p: p["v"])
            braking = next((p for p in samples if p.get("brake", 0) >= BRAKE), None)
            throttle = next((p for p in samples if p["s"] >= slow["s"] and p.get("throttle", 0) >= THROTTLE), None)
            yield dict(start=start, end=end, number=number, name=name,
                       slow_m=round(slow["s"]), speed_kmh=round(slow["v"] * 3.6, 1),
                       gear=slow.get("gear"), brake_m=round(braking["s"]) if braking else None,
                       power_m=round(throttle["s"]) if throttle else None)
