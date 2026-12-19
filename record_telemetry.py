"""Record one human lap between forward crossings of an existing lap's gate."""
import argparse
import sys
from contextlib import nullcontext
from datetime import datetime
from pathlib import Path

import ai_lap
import telemetry
from dashboard.live import Session
from vehicle_config import save_vehicle_config


def record(args):
    name, lap = ai_lap.load_lap(args.reference)
    client, check = ai_lap.connect(args.port, args.request_timeout)
    if check["level"].lower() != "gheo_interlagos":
        raise ai_lap.McpError("load Gheo Interlagos in single player")
    points = ai_lap.prepare_lap(lap, check)
    ai_lap.install(client, points)
    vehicle = save_vehicle_config(client, check)
    session = nullcontext() if getattr(args, "no_live", False) else Session(
        "human", check=check, gate=ai_lap.script_gate(points), total=1)
    with session as preview:
        capture(args, name, client, check, points, preview, vehicle)


def capture(args, name, client, check, points, preview, vehicle):
    answer = client.lua(f"""
if be:getPlayerVehicleID(0) ~= {check['vehicle_id']:d} then return 'player vehicle changed' end
extensions.lapLab.setShowRoute(true)
return extensions.lapLab.arm()
""")
    if answer != "ok":
        raise ai_lap.McpError(f"could not arm recorder: {answer}")
    print(f"Drive across the yellow line twice ({name}). Ctrl+C cancels.", flush=True)
    try:
        state = ai_lap.wait_for_laps(client, 1, args.timeout, human=True, preview=preview)
    finally:
        client.lua(ai_lap.STOP)
    run_id = datetime.now().strftime("human_%Y%m%d_%H%M%S_%f")
    trace = telemetry.read_trace(client, state)
    if preview:
        preview.ingest(state, 1, trace)
    data, = telemetry.split_laps(trace, state, check, "human", run_id, name, points[0])
    data.update(vehicle)
    args.dir.mkdir(parents=True, exist_ok=True)
    file = args.dir / (run_id + ".json")
    telemetry.write_json(file, data)
    if preview:
        preview.saved(file, 1)
    print(f"Saved {file}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--no-live", action="store_true", help="disable the dashboard preview")
    parser.add_argument("--reference", type=Path, help="timing gate (default: fastest lap in laps/)")
    parser.add_argument("--dir", type=Path, default=ai_lap.HERE / "human_runs")
    parser.add_argument("--port", type=int, default=ai_lap.DEFAULT_PORT)
    parser.add_argument("--timeout", type=float, default=ai_lap.RUN_TIMEOUT)
    parser.add_argument("--request-timeout", type=float, default=ai_lap.REQUEST_TIMEOUT)
    try:
        record(parser.parse_args())
    except (ai_lap.McpError, ValueError, OSError) as error:
        sys.exit(f"error: {error}")
    except KeyboardInterrupt:
        sys.exit("\nCancelled.")


if __name__ == "__main__":
    main()
