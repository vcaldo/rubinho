"""Time the BeamNG AI over a recorded lap, driving it through the game's MCP server.

    python ai_lap.py                # the AI drives the recorded line, choosing its own speeds

The default input is the fastest Rubinho JSON in laps/. Use --lap for a specific Rubinho JSON or a
BeamLap export from Gheo Interlagos. The script sends
lapLab.lua to the running game. By default lap 1 includes launch and lap 2 is rolling.
With --short-start the first forward crossing starts timing and every timed lap is rolling.
The AI has at least one extra lap to avoid early braking. Results go to ai_runs/.

Only the lap's points are sent, not its speeds: the AI brakes and accelerates as it would anywhere
else. The finish line stays across the lap's first point, with
a simulation clock. MotionSim recordings use wall time. The car's gearbox is put in "realistic" for
the run, whatever mode the player had, and the player's mode is back when the AI stops.

Needs: BeamNG in single player on the level where the lap was recorded, with a car, and
Options > Advanced > Enable MCP server turned on. BeamMP disables the MCP server while you are
connected to a server. Nothing to install.
"""
import argparse
import hashlib
import math
import sys
import time
import uuid
from contextlib import nullcontext
from datetime import datetime
from pathlib import Path

from beamng import outlap
from beamng.lab import (HERE, LAPLAB, LAPS_DIR, PREFLIGHT, REQUEST_TIMEOUT, RUN_TIMEOUT,
                        SCRIPT_SPACING, SET_SCRIPT, STATE, STOP, connect, format_time, install,
                        install_extension, load_lap, lua_points, prepare_lap, script_from_lap, wait_for_laps)
from beamng.mcp import DEFAULT_PORT, McpClient, McpError, lua_string
from dashboard.live import Session
from shared import telemetry
from tracks.interlagos import LEVEL

DEFAULT_LAPS = 2                # laps timed; the last one is the rolling lap that counts
DEFAULT_AGGRESSION = 0.9        # AI aggression, 0.3 (calm) to 1 (limit of traction)
SEAM_LENGTH = 60.0              # approach to smooth before the finish line (m)
SEAM_MAX_ANGLE = 5.0            # largest approach heading difference from the exit on a straight (degrees)
SEAM_MAX_SHIFT = 2.0            # largest lateral correction allowed on the straight (m)
SEAM_RADIUS_LENGTH = 60.0       # distance along the route on each side of the finish line (m)

START = """
return extensions.lapLab.start({{laps = {laps}, aggression = {aggression}, racing = {racing}, label = {label},
                                startIndex = {index}, startToken = {token}}})
"""


def original_recording(line, line_path, source=None):
    """Resolve optimized geometry by its original file's content fingerprint."""
    if line.get("schema") != "rubinho.line/1":
        if source is not None:
            raise McpError("--source-lap requires optimized Rubinho geometry")
        return line
    name = line.get("source_file")
    if not isinstance(name, str) or not name or Path(name).name != name or name in (".", ".."):
        raise McpError("optimized line has an invalid source filename")
    paths = [source] if source is not None else [
        Path(line_path).parent / name, HERE / "human_runs" / name, LAPS_DIR / name,
        HERE / "experiments" / "beamlap" / "inputs" / name,
    ]
    for path in paths:
        path = Path(path)
        if path.is_file() and hashlib.sha256(path.read_bytes()).hexdigest() == line.get("source_sha256"):
            original = load_lap(path)[1]
            if original.get("schema") == "rubinho.line/1":
                raise McpError("the line source must be a recording")
            return original
    raise McpError(f"cannot verify original recording {name}; pass its unchanged file with --source-lap")


def smooth_seam(points):
    """Align the closing segment with the exit on a finish straight, keeping the start and all heights."""
    # Measure distance back along the first segment and lateral offset from its extension.
    first, second = points[:2]
    dx, dy = first["x"] - second["x"], first["y"] - second["y"]
    length = math.hypot(dx, dy)
    dx, dy = dx / length, dy / length

    def project(point):
        x, y = point["x"] - first["x"], point["y"] - first["y"]
        return x * dx + y * dy, y * dx - x * dy

    distance, offset = project(points[-1])
    end = distance
    if not 0 < end < SEAM_LENGTH:
        raise McpError("--smooth-seam needs a final point just before the line")

    tail = []
    for i in range(len(points) - 2, 1, -1):
        back, side = project(points[i])
        angle = math.atan2(side - offset, back - distance)
        if abs(math.degrees(angle)) > SEAM_MAX_ANGLE:
            raise McpError("--smooth-seam needs a straight approach to the finish")
        if distance >= SEAM_LENGTH:
            # The segment just outside the window gives the incoming tangent.
            slope = (side - offset) / (back - distance)
            break
        tail.append((distance, offset))
        distance, offset = back, side
    else:
        raise McpError("the recorded lap is too short for --smooth-seam")

    span = distance - end
    result = points.copy()
    # Cubic Hermite interpolation from zero offset and slope at the last point
    # to the recorded offset and slope at the first untouched point upstream.
    for i, (back, side) in enumerate(tail, 1):
        t = (back - end) / span
        target = t * t * ((3 - 2 * t) * offset + (t - 1) * span * slope)
        shift = target - side
        if abs(shift) > SEAM_MAX_SHIFT:
            raise McpError(f"--smooth-seam would move a point by more than {SEAM_MAX_SHIFT:g} m")
        p = points[-i]
        result[-i] = dict(p, x=p["x"] - dy * shift, y=p["y"] + dx * shift)
    return result


def seam_radius_scales(points, peak):
    """Taper the radius multiplier to 1 along both sides of the closed route."""
    def xyz(p):
        return p["x"], p["y"], p["z"]

    scales = {0: peak}
    for indices in (range(1, len(points)), range(len(points) - 1, 0, -1)):
        previous = points[0]
        distance = 0.0
        for i in indices:
            distance += math.dist(xyz(previous), xyz(points[i]))
            if distance >= SEAM_RADIUS_LENGTH:
                break
            # Smoothstep has zero slope at the line and at the edge of the window.
            t = 1 - distance / SEAM_RADIUS_LENGTH
            scale = 1 + (peak - 1) * (t * t * (3 - 2 * t))
            scales[i] = max(scales.get(i, 1), scale)  # shorter arc if the two windows overlap
            previous = points[i]
    return scales


@telemetry.vehicle_session()
def run(args):
    from beamng.vehicle_config import prepare_vehicle

    lap_name, lap = load_lap(args.lap)
    source = original_recording(lap, args.lap, getattr(args, "source_lap", None))
    client, check = connect(args.port, args.request_timeout)
    points = prepare_lap(lap, check)
    if args.smooth_seam:
        points = smooth_seam(points)
    if args.short_start is not None and check["level"].lower() != LEVEL:
        raise McpError("Short starts require Gheo Interlagos")
    placement = outlap.plan(points, args.short_start)
    scales = seam_radius_scales(points, args.seam_radius_scale) if args.seam_radius_scale else None
    check = prepare_vehicle(client, source, use_current=getattr(args, "use_current_vehicle", False),
                            legacy_config=getattr(args, "legacy_vehicle_config", None))
    route = install(client, points, scales, check)
    session = nullcontext() if getattr(args, "no_live", False) else Session(
        "ai", check=check, gate=script_gate(points), target=target_line(points), total=args.laps,
        short_start=args.short_start is not None)
    with session as preview:
        drive(args, client, check, points, route, scales, lap, lap_name, preview, placement)


def script_gate(points):
    gate = dict(zip("xyz", target_line(points[:1])[0]))
    if "dir" in points[0] and "up" in points[0]:
        gate["dir"] = points[0]["dir"]
    return gate


def drive(args, client, check, points, route, scales, lap, lap_name, preview, placement=None):
    from beamng.vehicle_config import assert_current

    line = "the recorded line with a smoothed seam" if args.smooth_seam else "the recorded line"
    if scales:
        line += f", peak seam radius {args.seam_radius_scale:g}x over {SEAM_RADIUS_LENGTH:g} m each side"
    print(f"{check['vehicle']} on {check['level']}: {len(points)} points, {route['length']:.0f} m, {line} "
          f"(recorded lap {lap['info']['distance_m']:.0f} m, {lap_name}).\n"
          f"AI aggression {args.aggression:g}, racing {'on' if args.racing else 'off'}.")

    short = placement and placement["mode"] == "short"
    if short:
        print(f"Experimental short start {placement['distance_m']:.1f} m before the gate.")
    guarded = "vehicle_setup" in check
    token = lua_string(uuid.uuid4().hex) if guarded else "nil"
    start = START.format(laps=args.laps, aggression=args.aggression, label=lua_string(args.label), token=token,
                         index=placement["index"] if short else "nil",
                         racing="true" if args.racing else "false")
    if guarded:
        start = assert_current(check) + start
    started = time.monotonic()
    queued = False
    try:
        if (answer := client.lua(start)) != "ok":
            raise McpError(f"could not start the AI: {answer}")
        queued = True
        state = wait_for_laps(client, args.laps, args.timeout, preview=preview)
    finally:
        # The AI is on one extra lap when the last timed lap ends (or the run failed): brake the car.
        try:
            if queued or not guarded:
                client.lua(STOP)
            else:
                client.lua("local lab = extensions.lapLab\n"
                           "local state = lab and lab.state()\n"
                           f"if state and state.startToken == {token} then {STOP} end")
        except McpError as error:
            print(f"\nwarning: could not stop the AI: {error}", file=sys.stderr)

    laps = state["laps"]
    if len(laps) != args.laps or state.get("shortStart") != (placement["index"] if short else None):
        raise McpError("Unexpected lap count or start protocol")
    result = {
        "date": datetime.now().isoformat(timespec="seconds"),
        "label": args.label,
        "mode": "lap",                  # kept so that files from the removed road mode (no `mode` field) stay distinguishable
        "level": check["level"],
        "vehicle": check["vehicle"],
        "configuration": check.get("configuration"),
        "lap_file": lap_name,
        "recorded_lap_s": lap["info"]["time_s"],
        "gearbox": state["gearbox"],
        "settings": {"laps": args.laps, "aggression": args.aggression, "racing": args.racing},
        "laps_s": [round(t, 3) for t in laps],
        "rolling_lap_s": round(laps[-1], 3),
        "script_points": len(points),
        "route_length_m": round(route["length"], 1),
        "top_speed_kmh": round(state["topSpeed"] * 3.6, 1),
        "damage": round(state["damage"], 1),
        "outlap": placement,
        "entry": state.get("entry"),
    }
    if guarded:
        result["vehicle_setup"] = check["vehicle_setup"]
    if lap.get("schema") == "rubinho.line/1":
        result.update(source_file=lap["source_file"], source_sha256=lap["source_sha256"])
    if "released" in state:
        result["launch"] = {key: state.get(key) for key in ("resetAt", "modeChange", "released")}
    if args.smooth_seam:
        result["settings"]["smooth_seam"] = True
    if short:
        result["settings"]["short_start_m"] = placement["requested_m"]
    if scales:
        result["settings"]["seam_radius_scale"] = args.seam_radius_scale
        result["settings"]["seam_radius_length_m"] = SEAM_RADIUS_LENGTH
    args.dir.mkdir(parents=True, exist_ok=True)
    run_id = datetime.now().strftime("ai_%Y%m%d_%H%M%S_%f")
    file = args.dir / (run_id + ".json")
    if file.exists():
        raise FileExistsError(file)
    trace = telemetry.read_trace(client, state)
    if not trace or any(p.get("gearbox") != "realistic" for p in trace):
        raise McpError("missing samples or unverified realistic gearbox")
    if preview:
        preview.ingest(state, 1, trace)
    directory = args.dir / run_id
    directory.mkdir()
    result["target"] = f"{run_id}/target.json"
    telemetry.write_json(directory / "target.json", target_line(points))
    if short:
        result["approach"] = f"{run_id}/approach.json"
        telemetry.write_json(directory / "approach.json", trace[:state["cuts"][0]])
    result["telemetry"] = []
    result["measurement"] = telemetry.SCHEMA
    for data in telemetry.split_laps(trace, state, check, "ai", run_id, lap_name, points[0]):
        name = f"lap_{data['lap']:03}.json"
        data["outlap"] = placement
        if guarded:
            data["vehicle_setup"] = check["vehicle_setup"]
        if data["start"] == "rolling":
            data["entry"] = outlap.crossing(data["path"][0])
        telemetry.write_json(directory / name, data)
        if preview:
            preview.saved(directory / name, data["lap"])
        result["telemetry"].append(f"{run_id}/{name}")
    result["wall_s"] = round(time.monotonic() - started, 3)
    telemetry.write_json(file, result)
    print(f"\nRolling lap {format_time(laps[-1])}   top {result['top_speed_kmh']:.0f} km/h   "
          f"damage {result['damage']:g}   -> {file.name}")


def target_line(points):
    """Keep the geometry sent to the AI for overlay, without any recorded speed."""
    return [[round(p[k], 3) for k in "xyz"] for p in points]


def aggression_value(text):
    value = float(text)
    if not 0.3 <= value <= 1:
        raise argparse.ArgumentTypeError("must be between 0.3 and 1")
    return value


def seam_radius_value(text):
    value = float(text)
    if not math.isfinite(value) or value <= 1:
        raise argparse.ArgumentTypeError("must be a finite multiplier greater than 1")
    return value


def main():
    from beamng.vehicle_config import vehicle_options

    parser = argparse.ArgumentParser(description="Time the BeamNG AI on a recorded circuit through MCP.")
    parser.add_argument("--no-live", action="store_true", help="disable the dashboard preview")
    parser.add_argument("--lap", type=Path, help="Rubinho JSON or offline .beamlap lap (default: fastest JSON in laps/)")
    parser.add_argument("--source-lap", type=Path, help="original recording for an optimized line")
    vehicle_options(parser)
    parser.add_argument("--smooth-seam", action="store_true",
                        help=f"smooth the last {SEAM_LENGTH:g} m into the first segment on a finish straight")
    parser.add_argument("--seam-radius-scale", type=seam_radius_value, metavar="FACTOR",
                        help=f"multiply the AI point radius at the line (>1), tapering over {SEAM_RADIUS_LENGTH:g} m each side")
    parser.add_argument("--port", type=int, default=DEFAULT_PORT, help="the game's MCP port")
    outlap.option(parser)
    parser.add_argument("--laps", type=int, help="timed laps (default 2, or 1 rolling with --short-start)")
    parser.add_argument("--aggression", type=aggression_value, default=DEFAULT_AGGRESSION,
                        help="AI aggression, 0.3 (calm) to 1 (limit of traction)")
    parser.add_argument("--no-racing", dest="racing", action="store_false", help="turn the AI's racing mode off")
    parser.add_argument("--label", default="", help="note saved with the result")
    parser.add_argument("--dir", type=Path, default=HERE / "ai_runs", help="where results are saved")
    parser.add_argument("--timeout", type=float, default=RUN_TIMEOUT, help="give up after this many seconds")
    parser.add_argument("--request-timeout", type=float, default=REQUEST_TIMEOUT,
                        help="seconds to wait for each answer from the game")
    args = parser.parse_args()
    minimum = DEFAULT_LAPS if args.short_start is None else 1
    if args.laps is None:
        args.laps = minimum
    if args.laps < 1:
        parser.error("--laps must be positive")
    if args.laps < minimum:
        parser.error("--laps must be at least 2, or there is no rolling lap")
    try:
        run(args)
    except (McpError, ValueError, OSError) as error:
        sys.exit(f"error: {error}")
    except KeyboardInterrupt:
        sys.exit("\nstopped")


if __name__ == "__main__":
    main()
