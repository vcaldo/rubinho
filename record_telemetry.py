"""Record human laps between forward crossings of a supported timing line."""
import argparse
import math
import sys
import time
from bisect import bisect_right
from contextlib import ExitStack, nullcontext, suppress
from datetime import datetime
from pathlib import Path

from beamng import lab
from beamng import outlap
from beamng.outlap import SPAWN_DOT, SPAWN_SETTLE, SPAWN_SPEED, SPAWN_TOLERANCE
from shared import telemetry
from shared import catalog
from tracks import interlagos as track, registry
from recorder import native
from installer.track import default_mod
from dashboard.live import Session
from beamng.vehicle_config import save_vehicle_config


class TrackWarnings:
    """Inspect the same immutable batches as Live, even with dashboard publishing off."""

    def __init__(self, client, course, token, preview):
        self.client, self.course, self.token = client, course, token
        self.preview = preview
        self.first = 1
        self.warned = 0

    def ingest(self, state, first, batch):
        cuts = state.get("cuts") or []
        for i in range(max(first, self.first), first + len(batch)):
            lap = bisect_right(cuts, i)
            if not lap:
                continue
            # A crossing is the last sample of one lap and the first of the next.
            start = lap - 1 if lap > 1 and cuts[lap - 1] == i else lap
            end = min(lap, len(cuts) - 1) if state["status"] == "finished" else lap
            if end <= self.warned:
                continue
            try:
                point = telemetry.sample(batch[i - first], 0, False)
                if not catalog.has_track_exit(dict(level=self.course.level or track.LEVEL,
                                                   path=[point]), self.course):
                    continue
            except (KeyError, TypeError, AttributeError, ValueError):
                continue
            for number in range(max(start, self.warned + 1), end + 1):
                # A failed HUD update must not interrupt timing or saving.
                with suppress(lab.McpError, OSError):
                    self.client.lua(f"return extensions.lapLab.warnTrackLimits({self.token}, {number})")
                    self.warned = number
        self.first = max(self.first, first + len(batch))
        if self.preview:
            self.preview.ingest(state, first, batch)
            self.first = self.preview.first

    def saved(self, file, number):
        if self.preview:
            self.preview.saved(file, number)


def start_point(distance, points=None, profile=track):
    if points is None:
        return outlap.gp_guide(distance, profile)
    plan = outlap.plan(points, distance)
    return dict(plan["point"], dir=plan["dir"], distance_m=plan["distance_m"])


def show_start(distance, reference):
    """Print a manual placement guide without contacting the simulator."""
    points = lab.script_from_lap(lab.load_lap(reference)[1]) if reference is not None else None
    point = start_point(distance, points)
    direction = point["dir"]
    print(f"Manual start {point['distance_m']:.1f} m before the line. "
          f"XY ({point['x']:.2f}, {point['y']:.2f}), "
          f"forward XY ({direction['x']:.3f}, {direction['y']:.3f}).")


def spawn_start(client, check, point, desktop=None, guard=""):
    """Move only the current player car. BeamNG settles the vehicle on the surface."""
    x, y = point["x"], point["y"]
    dx, dy = point["dir"]["x"], point["dir"]["y"]
    z = point.get("z")
    if z is None:
        mod = getattr(desktop, "mod", None)
        course = track.load_track(mod or default_mod())
        if not course.sections or not course.road:
            raise ValueError("Install the calibrated Gheo Interlagos mod for automatic placement")
        # Road links run backwards. Use only a nearby elevation for the ground search.
        z = min(course.road, key=lambda p: math.hypot(p[0] - x, p[1] - y))[2]
    pose = f"""
local veh = getPlayerVehicle(0)
if not veh or veh:getID() ~= {check['vehicle_id']:d} then return 'player vehicle changed' end
if simTimeAuthority.getPause() then return 'unpause the game' end
local pos, dir = vec3({x:.6f}, {y:.6f}, {z:.6f}), vec3({dx:.8f}, {dy:.8f}, 0)
dir:normalize()
"""
    stopped = f"if veh:getVelocity():length() > {SPAWN_SPEED} then return 'stop the car first' end\n"
    verify = pose + stopped + f"""
if veh:getPosition():distance(pos) > {SPAWN_TOLERANCE} then return 'outside start area' end
if veh:getDirectionVector():dot(dir) < {SPAWN_DOT} then return 'unexpected heading' end
"""
    if desktop:
        desktop.checkpoint()
    # Only an explicit restart of an active lap can reset a moving car.
    if not desktop or not desktop.restart:
        pose += stopped
    answer = client.lua(guard + pose + """
spawn.safeTeleport(veh, pos, quatFromDir(dir), false, nil, false)
return 'ok'
""")
    if answer != "ok":
        raise lab.McpError(f"Could not position car: {answer}")
    time.sleep(SPAWN_SETTLE)
    confirm = "return 'ok'"
    if desktop:
        desktop.checkpoint()
        confirm = f"return extensions.lapLab.confirmHumanPlacement({desktop.token}, veh:getID())"
    answer = client.lua(verify + confirm)
    if answer != "ok":
        raise lab.McpError(f"Car moved but placement was not confirmed: {answer}. Recorder off.")
    print(f"Positioned {point['distance_m']:.1f} m before the line.", flush=True)
    return verify


@telemetry.vehicle_session()
def record(args, spawn_distance=None, desktop=None):
    if args.reference is not None:
        name, lap = lab.load_lap(args.reference)
    client, check = lab.connect(args.port, args.request_timeout)
    level = check["level"].lower()
    if desktop:
        profile = desktop.profile
    elif args.reference is not None:
        profile = track
    else:
        layout = "gp"
        if any(c.LEVEL == level and getattr(c, "CHOICE", False) for c in registry.COURSES):
            layout = client.lua("local r=extensions.rubinhoRecorder; return r and r.state().layout or ''")
            if not layout:
                raise lab.McpError("Choose a layout in the Rubinho HUD")
        profile = registry.resolve(level, layout)
    check = dict(check, layout=profile.LAYOUT)
    if check["level"].lower() != profile.LEVEL:
        raise lab.McpError(f"Load {profile.NAME} in single player")
    points = lab.prepare_lap(lap, check) if args.reference is not None else None
    with ExitStack() as cleanup:
        if desktop:
            desktop.checkpoint()
            if desktop.vehicle_id is not None and check["vehicle_id"] != desktop.vehicle_id:
                raise lab.McpError("player vehicle changed")
            desktop.vehicle_id = check["vehicle_id"]
            cleanup.callback(stop_desktop, client, desktop.token)
            lab.install_extension(client)
        record_session(args, spawn_distance, client, check, points,
                       name if args.reference is not None else profile.GP_REFERENCE, desktop, profile)


def stop_desktop(client, token):
    # A lost reply can follow an arm. Stop only the run owned by this attempt.
    with suppress(lab.McpError, ValueError, OSError):
        client.lua(f"if extensions.lapLab then return extensions.lapLab.stopHuman({token}) end")


def record_session(args, spawn_distance, client, check, points, name, desktop, profile):
    verify = ""
    guard = native.layout_guard(profile) if args.reference is None else ""
    if spawn_distance is not None:
        if desktop:
            desktop.status("positioning")
        verify = spawn_start(client, check, start_point(spawn_distance, points, profile), desktop, guard)
        guard = ""
        if args.laps is None:
            print("Recorder off. Use --laps to record after placement.")
            return
    if args.reference is None:
        gate = profile.GP_GATE
        if not desktop:
            lab.install_extension(client)
        direction = gate["dir"]
        answer = client.lua(guard + f"return extensions.lapLab.setHumanGate({gate['x']}, {gate['y']}, "
                            f"{gate['z']}, {direction['x']}, {direction['y']}, "
                            f"{profile.GP_LENGTH}, {profile.GATE_HALF_WIDTH})")
        if answer != "ok":
            raise lab.McpError(f"could not set timing gate: {answer}")
    else:
        lab.install(client, points)
        gate = {k: points[0][k] for k in ("x", "y", "z", "dir") if k in points[0]}
    if desktop:
        desktop.checkpoint()
        desktop.status("setup")
    vehicle = save_vehicle_config(client, check)
    if desktop:
        desktop.vehicle_saved(client, vehicle)
    session = nullcontext() if getattr(args, "no_live", False) else Session(
        "human", check=check, gate=gate, total=args.laps)
    with session as preview:
        if desktop:
            capture(args, name, client, check, gate, preview, vehicle, desktop=desktop, verify=verify)
        else:
            capture(args, name, client, check, gate, preview, vehicle)


def capture(args, name, client, check, gate, preview, vehicle, *, desktop=None, verify=""):
    profile = registry.resolve(check["level"].lower(), check.get("layout", "gp"))
    course = (track.load_track(getattr(desktop, "mod", None) or default_mod())
              if profile is track else registry.calibration(profile))
    if course.sections:
        preview = TrackWarnings(client, course, desktop.token if desktop else "nil", preview)
    token = f", {desktop.token}" if desktop else ""
    checkpoint = desktop.checkpoint if desktop else None
    if checkpoint:
        checkpoint()
    answer = client.lua(verify + f"""
if be:getPlayerVehicleID(0) ~= {check['vehicle_id']:d} then return 'player vehicle changed' end
local result = extensions.lapLab.arm({args.laps or 0:d}{token})
if result == 'ok' then extensions.lapLab.setShowRoute(true) end
return result
""")
    if answer != "ok":
        raise lab.McpError(f"could not arm recorder: {answer}")
    saved = 0
    run_id = datetime.now().strftime("human_%Y%m%d_%H%M%S_%f")

    def save_completed(state):
        nonlocal saved
        for index in range(saved, len(state["laps"])):
            first, last = state["cuts"][index:index + 2]
            trace = telemetry.read_trace(client, state, first, last, checkpoint=checkpoint)
            lap = dict(cuts=[1, len(trace)], laps=[state["laps"][index]])
            data, = telemetry.split_laps(trace, lap, check, "human", run_id, name, gate)
            if name == profile.GP_REFERENCE:
                data.update(level=profile.LEVEL, layout=profile.LAYOUT, map_version=profile.MAP_VERSION,
                            start="rolling" if trace[0]["v"] >= registry.ROLLING else "standing")
            data.update(vehicle, lap=index + 1, entry=outlap.crossing(trace[0]))
            args.dir.mkdir(parents=True, exist_ok=True)
            suffix = f"_lap_{index + 1:03d}" if index else ""
            file = args.dir / (run_id + suffix + ".json")
            if file.exists():
                raise FileExistsError(file)
            if desktop:
                desktop.publish(file, data)
            else:
                telemetry.write_json(file, data)
            saved += 1
            print(f"Saved {file}", flush=True)
            if preview:
                preview.ingest(state, first, trace)
                preview.saved(file, saved)
            if state["status"] == "running":
                client.lua(f"return extensions.lapLab.discardBefore({last})")

    try:
        print(f"Cross the yellow line to start ({name}). Ctrl+C stops recording.", flush=True)
        options = {}
        if desktop:
            desktop.checkpoint()
            desktop.status("ready")
            options.update(on_state=desktop.observe, state_call=f"humanState({desktop.token})")
        lab.wait_for_laps(client, args.laps, args.timeout, human=True, preview=preview,
                             on_laps=save_completed, **options)
    finally:
        if not desktop:
            client.lua(lab.STOP)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--laps", type=int, help="stop after N laps (default: until Ctrl+C)")
    parser.add_argument("--no-live", action="store_true", help="disable the dashboard preview")
    parser.add_argument("--reference", type=Path, help="use a recorded lap's gate instead of the layout's timing line")
    start = parser.add_mutually_exclusive_group()
    start.add_argument("--show-start", type=outlap.metres, metavar="METRES",
                       help="print a manual start position and direction offline, then exit")
    start.add_argument("--spawn-start", type=outlap.metres, metavar="METRES",
                       help="reset and place the stopped player car, then exit unless --laps is given")
    parser.add_argument("--dir", type=Path, default=lab.HERE / "human_runs")
    parser.add_argument("--port", type=int, default=lab.DEFAULT_PORT)
    parser.add_argument("--timeout", type=float, default=lab.RUN_TIMEOUT)
    parser.add_argument("--request-timeout", type=float, default=lab.REQUEST_TIMEOUT)
    try:
        args = parser.parse_args()
        if args.laps is not None and args.laps < 1:
            parser.error('--laps must be positive')
        if args.show_start is not None:
            show_start(args.show_start, args.reference)
        else:
            record(args, args.spawn_start)
    except (lab.McpError, ValueError, OSError) as error:
        sys.exit(f"error: {error}")
    except KeyboardInterrupt:
        sys.exit("\nStopped. Saved laps kept.")


if __name__ == "__main__":
    main()
