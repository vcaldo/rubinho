"""Record human laps between forward crossings of the Gheo Interlagos GP timing line."""
import argparse
import sys
from contextlib import nullcontext
from datetime import datetime
from pathlib import Path

import ai_lap
import telemetry
from dashboard.live import Session
from vehicle_config import save_vehicle_config


# Gheo GP time trial, race.race.json, startNode 5. The gate uses the horizontal normal.
GP_REFERENCE = "001-InterlagosGPTT/startNode/5"
GP_GATE = dict(x=-479.49047851562, y=-272.35830688477, z=137.07734680176,  # m
               dir=dict(x=0.24682676589758, y=-0.96859176951995, z=0.030108664114353))
GP_LENGTH = 4309.945  # m along dashboard/interlagos.json, for the minimum lap distance


def record(args):
    if args.reference is not None:
        name, lap = ai_lap.load_lap(args.reference)
    client, check = ai_lap.connect(args.port, args.request_timeout)
    if check["level"].lower() != "gheo_interlagos":
        raise ai_lap.McpError("load Gheo Interlagos in single player")
    if args.reference is None:
        name, gate = GP_REFERENCE, GP_GATE
        ai_lap.install_extension(client)
        direction = gate["dir"]
        answer = client.lua(f"return extensions.lapLab.setHumanGate({gate['x']}, {gate['y']}, "
                            f"{gate['z']}, {direction['x']}, {direction['y']}, {GP_LENGTH})")
        if answer != "ok":
            raise ai_lap.McpError(f"could not set GP gate: {answer}")
    else:
        points = ai_lap.prepare_lap(lap, check)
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
            data.update(vehicle, lap=index + 1)
            args.dir.mkdir(parents=True, exist_ok=True)
            suffix = f"_lap_{index + 1:03d}" if index else ""
            file = args.dir / (run_id + suffix + ".json")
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
    parser.add_argument("--dir", type=Path, default=ai_lap.HERE / "human_runs")
    parser.add_argument("--port", type=int, default=ai_lap.DEFAULT_PORT)
    parser.add_argument("--timeout", type=float, default=ai_lap.RUN_TIMEOUT)
    parser.add_argument("--request-timeout", type=float, default=ai_lap.REQUEST_TIMEOUT)
    try:
        args = parser.parse_args()
        if args.laps is not None and args.laps < 1:
            parser.error('--laps must be positive')
        record(args)
    except (ai_lap.McpError, ValueError, OSError) as error:
        sys.exit(f"error: {error}")
    except KeyboardInterrupt:
        sys.exit("\nStopped. Saved laps kept.")


if __name__ == "__main__":
    main()
