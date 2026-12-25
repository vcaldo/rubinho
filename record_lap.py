"""Record BeamNG laps in Python, with no mod and no F11 editor.

Saves the active vehicle via MCP, then reads MotionSim (UDP 127.0.0.1:4444).

    python -B record_lap.py
    python -B record_lap.py --no-vehicle-save    # MotionSim only

Just drive. When you pass the same point on the track again, the lap is complete and is
saved to a file in laps/. Ctrl+C stops.

Each file holds info and path with position in meters, time in seconds since the start
of the lap and speed in m/s. By default it also links to the session's vehicle save.
The finish photo is saved alongside the lap and follows the same sharing settings.
"""
import argparse
import json
import math
import socket
import struct
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import nullcontext
from functools import partial
from pathlib import Path

from beamng import lab
from beamng import lap_photo
from manager import lap_upload
from shared import telemetry
from dashboard.live import Session
from beamng.vehicle_config import save_vehicle_config

# char format[4] = "BNG1" + 21 floats (lua/vehicle/protocols/motionSim.lua)
PACKET = struct.Struct("<4s21f")

POINT_SPACING = 1.0     # minimum distance between recorded points (m)
MATCH_RADIUS = 15.0     # how close the car must pass to an earlier point to close a lap (m)
PAUSE_GAP = 0.3         # no packets for longer than this = game paused (s)
JUMP_DISTANCE = 8.0     # unexplained movement larger than this = reset/teleport (m)
CELL_SIZE = MATCH_RADIUS    # size of the grid cells used to find nearby points


def parse_packet(data):
    if len(data) != PACKET.size:
        return None
    f = PACKET.unpack(data)
    if f[0] != b"BNG1" or not all(math.isfinite(n) for n in f[1:]):
        return None
    return {"pos": f[1:4], "v": math.sqrt(f[4] ** 2 + f[5] ** 2 + f[6] ** 2), "up": f[10:13]}


class LapRecorder:
    """Takes car positions and returns a lap each time the car completes the circuit."""

    def __init__(self, min_lap=500.0):
        self.min_lap = min_lap
        self.clear()

    def clear(self):
        self.points = []            # each point: x, y, z, t, v, up, d (distance), dx, dy
        self.grid = {}
        self.finish_line = None     # (x, y, dx, dy), found on the first lap
        self.clock = 0.0
        self.last_time = None
        self.last_pos = None

    def add(self, packet, now):
        """Return (event, lap). event: None, "jump" or "lap"."""
        pos, v = packet["pos"], packet["v"]
        if self.last_time is not None:
            dt = now - self.last_time
            moved = math.dist(pos, self.last_pos)
            if moved > JUMP_DISTANCE + 2.0 * v * min(dt, PAUSE_GAP):
                self.clear()
                self.last_time, self.last_pos = now, pos
                return "jump", None
            if dt <= PAUSE_GAP:     # time spent with the game paused does not count
                self.clock += dt
        self.last_time, self.last_pos = now, pos

        if not self.points:
            self.points.append(dict(x=pos[0], y=pos[1], z=pos[2], t=self.clock, v=v,
                                    up=packet["up"], d=0.0, dx=0.0, dy=0.0))
            return None, None
        prev = self.points[-1]
        step = math.dist(pos, (prev["x"], prev["y"], prev["z"]))
        if step < POINT_SPACING:
            return None, None
        flat_step = math.hypot(pos[0] - prev["x"], pos[1] - prev["y"]) or 1e-9
        point = dict(x=pos[0], y=pos[1], z=pos[2], t=self.clock, v=v, up=packet["up"],
                     d=prev["d"] + step,
                     dx=(pos[0] - prev["x"]) / flat_step, dy=(pos[1] - prev["y"]) / flat_step)
        if len(self.points) == 1:
            prev["dx"], prev["dy"] = point["dx"], point["dy"]
            self._add_to_grid(0)
        self.points.append(point)
        if self.finish_line is None:
            self._add_to_grid(len(self.points) - 1)

        if self.finish_line is None:
            i = self._find_same_place(point)
            if i is None:
                return None, None
            # put the line slightly ahead of the car, so it still crosses it on this lap
            target = self.points[i]["d"] + 2 * MATCH_RADIUS
            while self.points[i]["d"] < target:
                i += 1
            start = self.points[i]
            self.finish_line = (start["x"], start["y"], start["dx"], start["dy"])
            self.points = self.points[i:]
            self.grid = {}
        if self.points[-1]["d"] - self.points[0]["d"] < self.min_lap:
            return None, None
        return self._check_finish_line()

    def _add_to_grid(self, i):
        point = self.points[i]
        cell = (int(point["x"] // CELL_SIZE), int(point["y"] // CELL_SIZE))
        self.grid.setdefault(cell, []).append(i)

    def _find_same_place(self, point):
        """Closest earlier point, in the same direction and at least min_lap behind."""
        cx, cy = int(point["x"] // CELL_SIZE), int(point["y"] // CELL_SIZE)
        found, closest = None, MATCH_RADIUS
        for gx in (cx - 1, cx, cx + 1):
            for gy in (cy - 1, cy, cy + 1):
                for i in self.grid.get((gx, gy), ()):
                    old = self.points[i]
                    if point["d"] - old["d"] < self.min_lap or abs(point["z"] - old["z"]) > 5:
                        continue
                    if point["dx"] * old["dx"] + point["dy"] * old["dy"] < 0.7:
                        continue
                    distance = math.hypot(point["x"] - old["x"], point["y"] - old["y"])
                    if distance < closest:
                        found, closest = i, distance
        return found

    def _check_finish_line(self):
        line_x, line_y, dx, dy = self.finish_line
        a, b = self.points[-2], self.points[-1]
        side_a = (a["x"] - line_x) * dx + (a["y"] - line_y) * dy
        side_b = (b["x"] - line_x) * dx + (b["y"] - line_y) * dy
        if not (side_a < 0 <= side_b):
            return None, None
        ratio = -side_a / (side_b - side_a)
        cross = {k: a[k] + (b[k] - a[k]) * ratio for k in ("x", "y", "z", "t", "v", "d")}
        if abs((cross["x"] - line_x) * -dy + (cross["y"] - line_y) * dx) > 2 * MATCH_RADIUS:
            return None, None       # crossed the line's extension, away from the track
        cross.update(dx=b["dx"], dy=b["dy"], up=b["up"])
        lap = self._build_lap(self.points[:-1] + [cross])
        self.points = [cross, b]
        return "lap", lap

    def _build_lap(self, points):
        t0 = points[0]["t"]
        path = [{"x": round(p["x"], 3), "y": round(p["y"], 3), "z": round(p["z"], 3),
                 "t": round(p["t"] - t0, 4), "v": round(p["v"], 3)} for p in points]
        # the game's AI uses dir/up from the first point to place the car
        path[0]["dir"] = {"x": points[0]["dx"], "y": points[0]["dy"], "z": 0.0}
        path[0]["up"] = dict(zip("xyz", points[0]["up"]))
        return {"info": {"time_s": round(points[-1]["t"] - t0, 3),
                         "distance_m": round(points[-1]["d"] - points[0]["d"], 1),
                         "top_speed_kmh": round(max(p["v"] for p in points) * 3.6, 1),
                         "points": len(path)},
                "path": path}


def format_time(seconds):
    return f"{int(seconds // 60)}:{seconds % 60:06.3f}"


def main():
    parser = argparse.ArgumentParser(description="Record BeamNG laps from the MotionSim output.")
    parser.add_argument("--no-live", action="store_true", help="disable the dashboard preview")
    parser.add_argument("--port", type=int, default=4444, help="UDP port set in the game")
    parser.add_argument("--mcp-port", type=int, default=lab.DEFAULT_PORT, help="the game's MCP port")
    parser.add_argument("--no-vehicle-save", action="store_true", help="use MotionSim alone without MCP")
    parser.add_argument("--no-photo", action="store_true", help="skip the finish photo")
    parser.add_argument("--dir", type=Path, default=Path(__file__).resolve().parent / "laps",
                        help="where to save the laps")
    parser.add_argument("--min-lap", type=float, default=500.0,
                        help="shortest lap accepted, in meters")
    lap_upload.options(parser)
    args = parser.parse_args()

    try:
        if lap_upload.configure(args):
            return
        with telemetry.vehicle_session():
            record(args)
    except (ValueError, OSError) as error:
        sys.exit(f"error: {error}")


def record(args):
    # Bind only after the save so no packets queue up during the MCP request.
    vehicle = None
    if not args.no_vehicle_save:
        try:
            client, check = lab.connect(args.mcp_port)
            vehicle = save_vehicle_config(client, check)
        except (lab.McpError, ValueError, OSError) as error:
            sys.exit(f"error: {error}\nUse --no-vehicle-save to record without MCP.")
        except KeyboardInterrupt:
            sys.exit("\nCancelled.")

    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.bind(("127.0.0.1", args.port))
    sock.settimeout(0.5)
    args.dir.mkdir(parents=True, exist_ok=True)
    recorder = LapRecorder(args.min_lap)
    print(f"Waiting for the game on port {args.port}. Ctrl+C stops.", flush=True)
    session = nullcontext() if args.no_live else Session("motionsim", check=vehicle)
    with sock, session as preview, ThreadPoolExecutor(max_workers=1) as worker:
        outbox = lap_upload.Outbox(args) if args.auto_upload else None
        if outbox:
            outbox.start()
        photo = None
        if not args.no_vehicle_save and not args.no_photo:
            photo = partial(worker.submit, lap_photo.finish, args.mcp_port, check["vehicle_id"])
        capture(sock, recorder, args.dir, preview, vehicle, outbox, photo)


def capture(sock, recorder, directory, preview, vehicle=None, outbox=None, photo=None):
    connected, best = False, None
    try:
        while True:
            try:
                data, _ = sock.recvfrom(2048)
            except socket.timeout:
                continue
            packet = parse_packet(data)
            if packet is None:
                continue
            if not connected:
                connected = True
                print("Receiving data from the car. Go drive.", flush=True)
            event, lap = recorder.add(packet, time.perf_counter())
            file = None
            if event == "jump":
                print("Car reset or teleported: lap discarded.", flush=True)
            elif event == "lap":
                requested = time.monotonic()
                if vehicle:
                    lap.update(vehicle)
                info = lap["info"]
                file = directory / time.strftime("lap_%Y%m%d_%H%M%S.json")
                base = file
                suffix = 1
                while any(file.with_suffix(ext).exists() for ext in (".json", ".photo", ".photo.png")):
                    file = base.with_name(f"{base.stem}_{suffix}.json")
                    suffix += 1
                file.write_text(json.dumps(lap), encoding="utf-8")
                if photo:
                    photo(file, requested, outbox)
                elif outbox:
                    outbox.enqueue(file)
                mark = ""
                if best is None or info["time_s"] < best:
                    best, mark = info["time_s"], "  << best"
                print(f"Lap {format_time(info['time_s'])}  {info['distance_m']:.0f} m  "
                      f"top {info['top_speed_kmh']:.0f} km/h  -> {file.name}{mark}", flush=True)
            if preview:
                preview.motion_sample(recorder, event, lap, file, packet)
    except KeyboardInterrupt:
        if preview:
            preview.stop_motion()
        print("\nStopped.")


if __name__ == "__main__":
    main()
