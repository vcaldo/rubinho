"""Independent runs through Rubinho's existing measurement and launch code."""
import hashlib
import json
import time
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace

from bench import ai as ai_lap
from beamng import lab, mcp, outlap
from shared import telemetry
from beamng import vehicle_config
from tracks import interlagos as track
from . import limits

LEVEL = track.LEVEL
SETTLE_SPEED = 0.1  # m/s before the next placement
SETTLE_TIMEOUT = 120  # real seconds for the game's stop mode on a slope
CALIBRATION = track.REFERENCE
SETTINGS = dict(laps=2, aggression=0.9, racing=True)
REFERENCE_POLICY = "rubinho.reference/2"

CONDITIONS = """
local cfg = core_vehicle_manager.getPlayerVehicleData().config
local parts = {}
local function collect(node)
  if node.path then parts[node.path] = node.chosenPartName or '' end
  for _, child in pairs(node.children or {}) do collect(child) end
end
collect(cfg.partsTree)
local env = core_environment.getState()
env.cloudWeatherOffsetKm = nil
return jsonEncode({
  parts = parts, tuning = cfg.vars, environment = env,
  precipitation = core_environment.getPrecipitation() or false,
  autoClutch = settings.getValue('autoClutch', true),
  -- The Lua smoother's last value can be stale after an ordinary pause/unpause.
  simulationSpeed = be:getSimulationTimeScale()
})
"""
MOVEMENT = "return jsonEncode({paused=simTimeAuthority.getPause(), speed=getPlayerVehicle(0):getVelocity():length()})"


def digest(data):
    return hashlib.sha256(data).hexdigest()


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def timestamp():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def settings(short_start):
    if short_start is None:
        return dict(SETTINGS)
    return dict(SETTINGS, laps=1, short_start_m=short_start)


def reference_stage(stage):
    return (stage == "reference" or stage.startswith("validation-")
            or stage.endswith("-reference"))


def check_conditions(conditions):
    if not conditions.get("parts"):
        raise ValueError("Load a car on Gheo Interlagos in single player")
    if conditions["environment"].get("play"):
        raise ValueError("Use static time of day")
    if conditions["simulationSpeed"] != 1:
        raise ValueError(f"Use normal simulation speed (currently {conditions['simulationSpeed']:.3g}x)")


def protocol(client, check, source, short_start=None):
    fixed = {k: check[k] for k in ("game", "vehicle", "configuration", "level")}
    if "vehicle_setup" in check:
        fixed.update(vehicle_setup=check["vehicle_setup"], configuration=check["vehicle_setup"]["path"])
    conditions = client.lua_json(CONDITIONS)
    if fixed["level"].lower() != LEVEL:
        raise ValueError("Load a car on Gheo Interlagos in single player")
    check_conditions(conditions)
    return dict(**fixed, **conditions, settings=settings(short_start), source=source.name,
                start_mode="short" if short_start is not None else "full",
                source_sha256=digest(source.read_bytes()), measurement=telemetry.SCHEMA,
                contact_policy=limits.CONTACT_POLICY,
                reference_policy=REFERENCE_POLICY,
                placement_sha256=digest(Path(outlap.__file__).read_bytes()),
                lap_lab_sha256=digest(ai_lap.LAPLAB.read_bytes()),
                lab_sha256=digest(Path(lab.__file__).read_bytes()),
                mcp_sha256=digest(Path(mcp.__file__).read_bytes()),
                calibration_sha256=digest(CALIBRATION.read_bytes()))


def check_protocol(directory, spec):
    path = directory / "protocol.json"
    if not path.exists():
        telemetry.write_json(path, spec)
    original = read(path)
    changes = [k for k in original.keys() | spec.keys() if original.get(k) != spec.get(k)]
    if changes:
        raise ValueError("Experiment conditions changed: " + ", ".join(sorted(changes)))


def settle(client):
    deadline = time.monotonic() + SETTLE_TIMEOUT
    while True:
        movement = client.lua_json(MOVEMENT)
        if movement["paused"]:
            raise ValueError("The simulation is paused")
        if movement["speed"] < SETTLE_SPEED:
            # A brief zero can be the start of rolling backwards on the finish straight.
            time.sleep(1)
            again = client.lua_json(MOVEMENT)
            if not again["paused"] and again["speed"] < SETTLE_SPEED:
                return
        if time.monotonic() > deadline:
            raise ValueError("Wait for the car to stop before running")
        time.sleep(0.5)


class Journal:
    """Checkpoint completed cuts from the driver's existing polls, without extra game calls."""
    def __init__(self, client, meta, record, cancel=None):
        self.client, self.meta, self.record = client, meta, record
        self.saved = 0
        self.cancel = cancel

    def lua(self, code):
        return self.client.lua(code)

    def lua_json(self, code):
        if code == ai_lap.STATE and self.cancel is not None and self.cancel.exists():
            raise KeyboardInterrupt
        result = self.client.lua_json(code)
        if (code == ai_lap.STATE and isinstance(result, dict) and result.get("label") == self.record["id"]
                and (len(result.get("cuts") or []) > self.saved or result.get("status") != "running")):
            self.saved = len(result.get("cuts") or [])
            self.record["state"] = result
            telemetry.write_json(self.meta, self.record)
        return result


def recover(client, check, attempt, label, reference, gate, record):
    """Keep completed cuts and the unfinished trace even when drive() failed."""
    state = client.lua_json(ai_lap.STATE)
    if not isinstance(state, dict) or state.get("label") != label:
        return
    record["state"] = state
    if not state["samples"]:
        return
    trace = telemetry.read_trace(client, state)
    cuts = state.get("cuts") or []
    if state.get("shortStart"):
        telemetry.write_json(attempt / "approach.json", trace[:cuts[0]] if cuts else trace)
        if not cuts:
            return
    end = cuts[-1] if cuts else 0
    if end and state.get("laps"):
        for lap in telemetry.split_laps(trace[:end], state, check, "ai", label, reference, gate):
            telemetry.write_json(attempt / f"lap_{lap['lap']:03}.json", lap)
    if end < len(trace):
        telemetry.write_json(attempt / "partial.json", trace[max(end - 1, 0):])


def prepare(client, original, *, use_current=False, legacy_config=None, historical=False):
    settle(client)
    check_conditions(client.lua_json(CONDITIONS))
    return vehicle_config.prepare_vehicle(client, original, use_current=use_current,
                                          legacy_config=legacy_config, historical=historical)


@telemetry.vehicle_session()
def run(directory, source, candidate, stage, port=ai_lap.DEFAULT_PORT, *,
        smooth_seam=False, expected_protocol=None, short_start=None,
        use_current=False, legacy_config=None, historical=False, mod=None, cancel=None):
    """Use one separate directory per start so errors cannot overwrite prior evidence."""
    name, lap = ai_lap.load_lap(candidate or source)
    original = ai_lap.original_recording(lap, candidate, source if candidate else None)
    client, check = ai_lap.connect(port)
    if check["level"].lower() != LEVEL:
        raise ValueError("Load Gheo Interlagos in single player")
    points = ai_lap.prepare_lap(lap, check)
    if smooth_seam:
        if candidate is not None:
            raise ValueError("The seam control must use the original recording")
        # Exactly the same post-thinning operation as ai_lap.py --smooth-seam.
        points = ai_lap.smooth_seam(points)
    course = track.load_track() if mod is None else track.load_track(mod)
    if not course.sections:
        raise ValueError("Missing or incompatible Gheo Interlagos calibration")
    if not candidate:
        from .geometry import check_lap
        check_lap(lap, course)
    placement = outlap.plan(points, short_start)
    directory.mkdir(parents=True, exist_ok=True)
    check = prepare(client, original, use_current=use_current,
                    legacy_config=legacy_config, historical=historical)
    spec = protocol(client, check, source, short_start)
    if expected_protocol is not None:
        conditions = {k: v for k, v in spec.items() if k not in ("source", "source_sha256")}
        changes = sorted(k for k in conditions.keys() | expected_protocol.keys()
                         if conditions.get(k) != expected_protocol.get(k))
        if changes:
            raise ValueError("Frozen source conditions changed in " + ", ".join(changes))
    check_protocol(directory, spec)
    started = time.monotonic()
    label = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S_%fZ")
    attempt = directory / "raw" / label
    attempt.mkdir(parents=True)
    record = dict(id=label, stage=stage, line=candidate.stem if candidate else ("seam" if smooth_seam else "base"),
                  script_sha256=digest(ai_lap.lua_points(points).encode()),
                  protocol_sha256=digest((directory / "protocol.json").read_bytes()),
                  contact_policy=spec["contact_policy"],
                  reference_policy=spec["reference_policy"],
                  reference_target=candidate is None and reference_stage(stage),
                  vehicle_id=check["vehicle_id"], vehicle_setup=check["vehicle_setup"],
                  started=timestamp(), status="pending", outlap=placement)
    meta = attempt / "attempt.json"
    telemetry.write_json(meta, record)
    print(f"{label} {stage} {name}", flush=True)
    args = SimpleNamespace(**spec["settings"], dir=attempt, label=label, smooth_seam=smooth_seam,
                           timeout=ai_lap.RUN_TIMEOUT)
    try:
        route = ai_lap.install(client, points, check=check)
        ai_lap.drive(args, Journal(client, meta, record, cancel), check, points, route, None, lap, name, None, placement)
        summary, = attempt.glob("ai_*.json")
        end = client.lua_json(vehicle_config.SNAPSHOT)
        if (end.get("vehicle_id") != check["vehicle_id"] or end.get("setup") != check["setup"]
                or protocol(client, dict(end, vehicle_setup=check["vehicle_setup"]), source, short_start) != spec):
            raise ValueError("Conditions changed during run")
        record.pop("state", None)
        record.update(status="finished", summary=summary.name)
    except (Exception, KeyboardInterrupt) as error:
        record.update(status="failed", error=str(error) or type(error).__name__)
        telemetry.write_json(meta, record)
        try:
            recover(client, check, attempt, label, name, points[0], record)
        except Exception as secondary:
            record["recovery_error"] = str(secondary)
        raise
    finally:
        record.update(ended=timestamp(), wall_s=round(time.monotonic() - started, 3))
        telemetry.write_json(meta, record)
    return attempt
