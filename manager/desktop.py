"""Optional MCP short starts and safe cleanup of previously generated setups."""
import hashlib
import json
import re
import tempfile
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path, PurePosixPath
from types import SimpleNamespace
from zipfile import ZIP_DEFLATED, ZipFile

import record_telemetry
from beamng import lab, lap_photo
from beamng.vehicle_config import PART_SOURCES, config_path
from installer import track
from shared import telemetry
from shared.storage import linked, publish_new
from tracks import registry

REQUEST_TIMEOUT = 4  # wall seconds per game request
STAGES = {
    "positioning": "Keep the car stopped. Rubinho is moving it to the short start.",
    "setup": "Keep holding the brake while Rubinho checks the position and saves your setup.",
    "ready": "Ready to drive. Check ignition and gear, then cross the yellow line to start the clock.",
    "timing": "Lap in progress. Drive the circuit and cross the yellow line again to finish.",
    "saving": "Lap complete. Saving the recording and its share ZIP…",
}


class Cancelled(Exception):
    pass


SETUP_NAME = re.compile(r"Rubinho_(?:backup_)?[0-9]{8}_[0-9]{6}_[0-9]{6}")


def setup_pair(pc):
    """Recognize legacy saves by both BeamNG labels and the generated filename."""
    model = pc.parent
    info = pc.with_name(f"info_{pc.stem}.json")
    try:
        for path in (model.parent, model, pc, info):
            if linked(path):
                return None
        raw, companion = pc.read_bytes(), info.read_bytes()
        data, meta = json.loads(raw), json.loads(companion)
        if not isinstance(data, dict) or not isinstance(meta, dict):
            return None
        label = data.get("Configuration")
        if (isinstance(label, str) and SETUP_NAME.fullmatch(label)
                and pc.stem.lower() == label.lower() and meta.get("Configuration") == label
                and data.get("model") == model.name and data.get("format") == 2
                and isinstance(data.get("parts"), dict) and data["parts"]):
            return (pc, hashlib.sha256(raw).digest()), (info, hashlib.sha256(companion).digest())
    except (OSError, ValueError, RecursionError):
        return None


def saved_setups(folder):
    vehicles = folder / "vehicles"
    if not vehicles.is_dir() or linked(vehicles):
        return []
    pairs = []
    for model in vehicles.iterdir():
        if linked(model) or not model.is_dir():
            continue
        for pc in model.glob("*.pc"):
            if pc.stem.lower().startswith("rubinho_"):
                pair = setup_pair(pc)
                if pair:
                    pairs.append(pair)
    return pairs


def remove_setups(pairs):
    removed = 0
    for pair in pairs:
        # Never expand a confirmed selection or delete a later edit.
        if setup_pair(pair[0][0]) != pair:
            continue
        for path, _ in pair:
            try:
                path.unlink()
                removed += 1
            except OSError:
                break
    return removed


def driver_names(author, history):
    if not isinstance(history, list):
        history = []
    return list(dict.fromkeys(value.strip() for value in [author, *history]
                              if isinstance(value, str) and 0 < len(value.strip()) <= 80
                              and value.strip().isprintable()))


class Attempt:
    def __init__(self, notify, folder, mod=None, outbox=None, driver=None, *, vehicle_id=None,
                 restart=False, profile=registry.DEFAULT, user=None):
        self.profile = profile
        self.user = user
        self.vehicle_id = vehicle_id
        self.restart = restart
        self.driver = driver
        self.dependencies = {}
        self.mod = mod
        self.outbox = outbox
        self.notify = notify
        self.folder = folder
        self.cancel = threading.Event()
        self.token = lab.lua_string(uuid.uuid4().hex)
        self.files = {}
        self.stage = None
        self.result = None
        self.photo = None

    def checkpoint(self):
        if self.cancel.is_set():
            raise Cancelled

    def status(self, stage):
        if stage != self.stage:
            self.stage = stage
            self.notify(("status", STAGES[stage]))

    def observe(self, state):
        self.checkpoint()
        if state["status"] == "finished":
            # Start while the recorder fetches the completed trace on its own connection.
            if state.get("laps") and self.photo is None:
                self.photo = self.worker.submit(lap_photo.take, lab.DEFAULT_PORT, self.vehicle_id,
                                                time.monotonic(), self.profile.GP_GATE, self.user)
            self.status("saving")
        elif state["status"] == "running" and state.get("cuts"):
            self.status("timing")

    def vehicle_saved(self, client, vehicle):
        self.checkpoint()
        name = config_path(vehicle["vehicle"], vehicle["vehicle_config_path"])
        path = PurePosixPath(name)
        companion = str(path.with_name(f"info_{path.stem}.json"))
        # Hex carries the original bytes through the game's JSON text reply.
        assets = client.lua_json(f"""
local function readHex(path)
  local file = io.open(path, 'rb')
  if not file then return nil end
  local data = file:read('*a')
  file:close()
  return (data:gsub('.', function(byte) return ('%02x'):format(byte:byte()) end))
end
return jsonEncode({{pc = readHex({lab.lua_string(name)}),
                   info = readHex({lab.lua_string(companion)})}})
""")
        pc = bytes.fromhex(assets.get("pc") or "")
        if hashlib.sha256(pc).hexdigest() != vehicle["vehicle_config_sha256"]:
            raise ValueError("BeamNG's car setup file could not be verified for sharing")
        self.files[name] = pc
        if assets.get("info"):
            self.files[companion] = bytes.fromhex(assets["info"])
        sources = client.lua_json(PART_SOURCES)
        if sources["parts"] != json.loads(pc)["parts"]:
            raise ValueError("Saved parts differ from the active vehicle.")
        for filename, mod in (sources["mods"] or {}).items():
            path = mod.pop("path", "")
            mod["parts"] = sorted(set(mod["parts"]))
            # Only identify local archives. Never upload their contents or local paths.
            if self.mod and path.lower().startswith("/mods/") and path.lower().endswith(".zip"):
                try:
                    archive = (self.mod.parent / path[6:]).resolve()
                    if archive.is_relative_to(self.mod.parent.resolve()) and archive.name == filename:
                        with archive.open("rb") as stream:
                            mod["sha256"] = hashlib.file_digest(stream, "sha256").hexdigest()
                except OSError:
                    pass
        self.dependencies = dict(mods=sources["mods"] or {}, unresolved=sorted(sources["unknown"]))
        for key in ("model_label", "config_label"):
            if sources.get(key):
                self.dependencies[key] = sources[key]

    def publish(self, file, data):
        if self.driver:
            data.update(driver=self.driver, vehicle_dependencies=self.dependencies)
        share = file.with_name(f"{file.stem}_share.zip")
        with tempfile.TemporaryDirectory(prefix=".rubinho-", dir=file.parent) as temp:
            staged = Path(temp)
            telemetry.write_json(staged / file.name, data)
            with ZipFile(staged / share.name, "w", ZIP_DEFLATED) as archive:
                archive.write(staged / file.name, file.name)
                for name, content in self.files.items():
                    archive.writestr(name, content)
            self.checkpoint()
            publish_new(staged / share.name, share)
            try:
                publish_new(staged / file.name, file)
            except OSError:
                share.unlink()
                raise
        duration = lab.format_time(data["info"]["time_s"])
        self.result = f"Lap saved · {duration} · Setup included"
        if self.photo:
            view = lap_photo.save(file, self.photo.result(), share)
            self.result += " · Photo saved" if view != "failed" else " · No photo"
        if self.outbox and not self.outbox.enqueue(share):
            self.result += ". Upload queue unavailable. Upload from Recordings."

    def run(self):
        try:
            if self.user:
                try:
                    self.mod = track.check(self.user, self.profile)
                except (OSError, ValueError) as error:
                    self.notify(("done", f"Check Tracks and retry. {error}"))
                    return
            self.folder.mkdir(parents=True, exist_ok=True)
            with tempfile.TemporaryFile(dir=self.folder):
                pass
            args = SimpleNamespace(reference=None, laps=1, no_live=True, port=lab.DEFAULT_PORT,
                                   request_timeout=REQUEST_TIMEOUT,
                                   timeout=getattr(self.profile, "DESKTOP_TIMEOUT", lab.RUN_TIMEOUT),
                                   dir=self.folder)
            self.checkpoint()
            with ThreadPoolExecutor(max_workers=1) as self.worker:
                record_telemetry.record(args, self.profile.SHORT_START, desktop=self)
            message = self.result
        except Cancelled:
            message = "Recording cancelled. Stop the car before trying again."
        except (lab.McpError, ValueError, OSError) as error:
            message = retry_message(error)
        except Exception as error:
            message = f"Recording stopped. Restart Rubinho and try again.\n\n{error}"
        self.notify(("done", message))


def retry_message(error):
    detail = str(error)
    if "MCP server" in detail or "did not answer" in detail:
        action = "Open the selected track in single player, enable the MCP server and unpause."
    elif "calibrated Gheo" in detail:
        action = "Check the map and your BeamNG user folder. Check the release in Tracks."
    elif "active" in detail or "other Rubinho" in detail:
        action = "Close the other recorder or finish the AI test, then try again."
    elif isinstance(error, OSError):
        action = "Check that the recordings folder is writable and the drive has free space."
    else:
        action = "Load the selected track, choose your car, unpause and hold the brake before retrying."
    return f"{action}\n\n{detail}"
