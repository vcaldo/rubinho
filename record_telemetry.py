"""Record human laps between forward crossings of the Gheo Interlagos GP timing line."""
import argparse
import math
import sys
import time
from contextlib import nullcontext
from datetime import datetime
from pathlib import Path

import ai_lap
import outlap
import telemetry
from dashboard import track
from dashboard.live import Session
from dashboard.track import GP_GATE, GP_LENGTH, GP_REFERENCE
from vehicle_config import save_vehicle_config

SPAWN_TOLERANCE = 4.0  # m, reject a safe teleport displaced by obstacles
SPAWN_SPEED = 0.5  # m/s, allow suspension settling
SPAWN_SETTLE = 0.6  # wall seconds before checking the placement reset
SPAWN_DOT = 0.95  # minimum forward alignment, dimensionless


def start_point(distance, points=None):
    if points is None:
        return outlap.gp_guide(distance)
    plan = outlap.plan(points, distance)
    return dict(plan["point"], dir=plan["dir"], distance_m=plan["distance_m"])


def show_start(distance, reference):
    """Print a manual placement guide without contacting the simulator."""
    points = ai_lap.script_from_lap(ai_lap.load_lap(reference)[1]) if reference is not None else None
    point = start_point(distance, points)
    direction = point["dir"]
    print(f"Manual start {point['distance_m']:.1f} m before the line. "
          f"XY ({point['x']:.2f}, {point['y']:.2f}), "
          f"forward XY ({direction['x']:.3f}, {direction['y']:.3f}).")


def spawn_start(client, check, point):
    """Move only the current player car. BeamNG settles the vehicle on the surface."""
    x, y = point["x"], point["y"]
    dx, dy = point["dir"]["x"], point["dir"]["y"]
    z = point.get("z")
    if z is None:
        course = track.load_track()
        if not course.sections or not course.road:
            raise ValueError("Install the calibrated Gheo Interlagos mod for automatic placement")
        # Road links run backwards. Use only a nearby elevation for the ground search.
        z = min(course.road, key=lambda p: math.hypot(p[0] - x, p[1] - y))[2]
    pose = f"""
local veh = getPlayerVehicle(0)
if not veh or veh:getID() ~= {check['vehicle_id']:d} then return 'player vehicle changed' end
if simTimeAuthority.getPause() then return 'unpause the game' end
if veh:getVelocity():length() > {SPAWN_SPEED} then return 'stop the car first' end
local pos, dir = vec3({x:.6f}, {y:.6f}, {z:.6f}), vec3({dx:.8f}, {dy:.8f}, 0)
dir:normalize()
"""
    answer = client.lua(pose + """
spawn.safeTeleport(veh, pos, quatFromDir(dir), false, nil, false)
return 'ok'
""")
    if answer != "ok":
        raise ai_lap.McpError(f"Could not position car: {answer}")
    time.sleep(SPAWN_SETTLE)
    answer = client.lua(pose + f"""
if veh:getPosition():distance(pos) > {SPAWN_TOLERANCE} then return 'outside start area' end
if veh:getDirectionVector():dot(dir) < {SPAWN_DOT} then return 'unexpected heading' end
return 'ok'
""")
    if answer != "ok":
        raise ai_lap.McpError(f"Car moved but placement was not confirmed: {answer}. Recorder off.")
    print(f"Positioned {point['distance_m']:.1f} m before the line.", flush=True)


@telemetry.vehicle_session()
def record(args, spawn_distance=None):
    if args.reference is not None:
        name, lap = ai_lap.load_lap(args.reference)
    client, check = ai_lap.connect(args.port, args.request_timeout)
    if check["level"].lower() != "gheo_interlagos":
        raise ai_lap.McpError("load Gheo Interlagos in single player")
    points = ai_lap.prepare_lap(lap, check) if args.reference is not None else None
    if spawn_distance is not None:
        spawn_start(client, check, start_point(spawn_distance, points))
        if args.laps is None:
            print("Recorder off. Use --laps to record after placement.")
            return
    if args.reference is None:
        name, gate = GP_REFERENCE, GP_GATE
        ai_lap.install_extension(client)
        direction = gate["dir"]
        answer = client.lua(f"return extensions.lapLab.setHumanGate({gate['x']}, {gate['y']}, "
                            f"{gate['z']}, {direction['x']}, {direction['y']}, {GP_LENGTH})")
        if answer != "ok":
            raise ai_lap.McpError(f"could not set GP gate: {answer}")
    else:
        ai_lap.install(client, points)
        gate = {k: points[0][k] for k in ("x", "y", "z", "dir") if k in points[0]}
    vehicle = save_vehicle_config(client, check)
    session = nullcontext() if getattr(args, "no_live", False) else Session(
        "human", check=check, gate=gate, total=args.laps)
    with session as preview:
        capture(args, name, client, check, gate, preview, vehicle)


def capture(args, name, client, check, gate, preview, vehicle):
    answer = client.lua(f"""
if be:getPlayerVehicleID(0) ~= {check['vehicle_id']:d} then return 'player vehicle changed' end
extensions.lapLab.setShowRoute(true)
return extensions.lapLab.arm({args.laps or 0:d})
""")
    if answer != "ok":
        raise ai_lap.McpError(f"could not arm recorder: {answer}")
    saved = 0
    run_id = datetime.now().strftime("human_%Y%m%d_%H%M%S_%f")

    def save_completed(state):
        nonlocal saved
        for index in range(saved, len(state["laps"])):
            first, last = state["cuts"][index:index + 2]
            trace = telemetry.read_trace(client, state, first, last)
            lap = dict(cuts=[1, len(trace)], laps=[state["laps"][index]])
            data, = telemetry.split_laps(trace, lap, check, "human", run_id, name, gate)
            data.update(vehicle, lap=index + 1, entry=outlap.crossing(trace[0]))
            args.dir.mkdir(parents=True, exist_ok=True)
            suffix = f"_lap_{index + 1:03d}" if index else ""
            file = args.dir / (run_id + suffix + ".json")
            if file.exists():
                raise FileExistsError(file)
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
        ai_lap.wait_for_laps(client, args.laps, args.timeout, human=True, preview=preview,
                             on_laps=save_completed)
    finally:
        client.lua(ai_lap.STOP)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--laps", type=int, help="stop after N laps (default: until Ctrl+C)")
    parser.add_argument("--no-live", action="store_true", help="disable the dashboard preview")
    parser.add_argument("--reference", type=Path, help="use a recorded lap's gate instead of the GP timing line")
    start = parser.add_mutually_exclusive_group()
    start.add_argument("--show-start", type=outlap.metres, metavar="METRES",
                       help="print a manual start position and direction offline, then exit")
    start.add_argument("--spawn-start", type=outlap.metres, metavar="METRES",
                       help="reset and place the stopped player car, then exit unless --laps is given")
    parser.add_argument("--dir", type=Path, default=ai_lap.HERE / "human_runs")
    parser.add_argument("--port", type=int, default=ai_lap.DEFAULT_PORT)
    parser.add_argument("--timeout", type=float, default=ai_lap.RUN_TIMEOUT)
    parser.add_argument("--request-timeout", type=float, default=ai_lap.REQUEST_TIMEOUT)
    try:
        args = parser.parse_args()
        if args.laps is not None and args.laps < 1:
            parser.error('--laps must be positive')
        if args.show_start is not None:
            show_start(args.show_start, args.reference)
        else:
            record(args, args.spawn_start)
    except (ai_lap.McpError, ValueError, OSError) as error:
        sys.exit(f"error: {error}")
    except KeyboardInterrupt:
        sys.exit("\nStopped. Saved laps kept.")


if __name__ == "__main__":
    main()
