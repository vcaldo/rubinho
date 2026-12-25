"""Install the BeamNG controls and relay them through the existing local MCP server."""
import json
import tempfile
import threading
import uuid
from pathlib import Path
from zipfile import BadZipFile, ZIP_DEFLATED, ZipFile

import ai_lap
import lap_photo
import telemetry
import vehicle_config
from dashboard import track

SOURCE = Path(__file__).resolve().parent / "recorder" / "mod"
NAME = "RubinhoRecorder.zip"
FILES = (
    "lua/ge/extensions/rubinhoRecorder.lua",
    "lua/ge/extensions/core/input/actions/rubinho.json",
    "ui/modules/apps/RubinhoRecorder/app.json",
    "ui/modules/apps/RubinhoRecorder/app.js",
)
MARKER = b"Rubinho Lap Recorder"
POLL = 0.15  # seconds between control checks
RETRY = 2  # seconds between connection attempts
TIMEOUT = 2  # seconds per MCP request
POLL_LUA = """
if not FS:fileExists('/lua/ge/extensions/rubinhoRecorder.lua') then return 'null' end
if not extensions.rubinhoRecorder then extensions.load('rubinhoRecorder') end
return jsonEncode(extensions.rubinhoRecorder.poll({owner}, {status}, {sharing}))
"""


PART_SOURCES = """
local v = getPlayerVehicle(0)
local d = core_vehicle_manager.getVehicleData(v:getID())
local jbeam = require('jbeam/io')
local parts = core_vehicle_partmgmt.partsTreeToPartsMap(d.config.partsTree)
local mods, unknown = {}, {}
local function inspect(part)
  if part == '' then return end
  local _, file = jbeam.getPart(d.ioCtx, part)
  local origin = file and FS:getOriginArchivePathRelative(file)
  if origin and origin:lower():match('^/?content/vehicles/') then return end
  local mod = file and core_modmanager.getModFromPath(file)
  if not mod then unknown[part] = true; return end
  local meta = mod.modData or {}
  local name = mod.filename or mod.modname
  if not name then unknown[part] = true; return end
  name = name:match('[^/]+$')
  mods[name] = mods[name] or {title = tostring(meta.title or name),
    version = meta.version_string and tostring(meta.version_string),
    resource_id = tonumber(meta.resource_id), parts = {}, path = mod.fullpath}
  table.insert(mods[name].parts, part)
end
local function check(part)
  if part and not pcall(inspect, part) then unknown[part] = true end
end
check(d.config.partsTree.chosenPartName)
for _, part in pairs(parts) do check(part) end
local result = {parts = parts, mods = mods, unknown = unknown}
-- Display names may be localization keys. Keep the stable model and path separately.
pcall(function()
  local dir = 'vehicles/' .. v:getJBeamFilename() .. '/'
  local model = jsonReadFile(dir .. 'info.json')
  if model and model.Name then
    result.model_label = ((model.Brand or '') .. ' ' .. translateLanguage(model.Name, model.Name)):match('^%s*(.*)')
  end
  local base = (d.config.partConfigFilename or ''):match('([^/]+)%.pc$')
  local info = base and jsonReadFile(dir .. 'info_' .. base .. '.json')
  if info and info.Configuration then
    result.config_label = translateLanguage(info.Configuration, info.Configuration)
  end
end)
return jsonEncode(result)
"""


def native_source():
    """Bundle the same measurement, setup and render code used by the desktop."""
    sections = json.loads(track.REFERENCE.read_bytes())["sections"]
    checks = []
    for i in range(1, 12):
        a, b, c, d, _ = sections[len(sections) * i // 12]
        checks.append([(a + c) / 2, (b + d) / 2])
    settings = dict(gate=track.GP_GATE, length=track.GP_LENGTH, reference=track.GP_REFERENCE,
                    units=telemetry.HUMAN_UNITS, schema=telemetry.SCHEMA, checkpoints=checks)
    render = lap_photo.RENDER.replace("%(vehicle)d", "vehicle").replace("'rubinho_%(name)s'", "'rubinho_' .. id")
    return f"""
local nativeSpec = jsonDecode([=[{json.dumps(settings)}]=])
local function newLab()
{ai_lap.LAPLAB.read_text(encoding="utf-8")}
end
local function snapshot(expectedId, expectedModel, name)
local backup, tolerance = false, {vehicle_config.TUNING_TOLERANCE}
{vehicle_config.SAVE_CONFIG}
end
local function inventory()
{PART_SOURCES}
end
local function photograph(vehicle, id)
{render}
end
""".encode()


def install(folder):
    if not folder.is_dir() or folder.name.lower() == "mods":
        raise ValueError("Select the active BeamNG user folder, one level above mods.")
    files = {name: (SOURCE / name).read_bytes() for name in FILES}
    files[FILES[0]] = native_source() + files[FILES[0]]
    mods = folder / "mods"
    mods.mkdir(exist_ok=True)
    target = mods / NAME
    update = target.exists()
    if update:
        try:
            with ZipFile(target) as old:
                if old.comment != MARKER:
                    raise ValueError(f"Different mod at {target}. Move it before installing.")
                if set(old.namelist()) == set(files) and all(old.read(k) == v for k, v in files.items()):
                    return "Rubinho recorder already installed."
        except BadZipFile as error:
            raise ValueError(f"Invalid ZIP at {target}. Move it before installing.") from error
    with tempfile.TemporaryDirectory(dir=folder, prefix=".rubinho-") as stage:
        archive = Path(stage) / NAME
        with ZipFile(archive, "w", ZIP_DEFLATED) as package:
            package.comment = MARKER
            for name, content in files.items():
                package.writestr(name, content)
        if update:
            archive.replace(target)
        else:
            archive.rename(target)
    return "Rubinho recorder installed. Restart BeamNG and search Controls for Rubinho."


class Controls:
    """Keep MCP timeouts off the Tk thread. The window serializes all attempts."""

    def __init__(self, notify):
        self.notify = notify
        self.owner = uuid.uuid4().hex
        self.state = ("idle", False)
        self.stop = threading.Event()
        self.enabled = threading.Event()

    def run(self):
        client = None
        previous = None
        while not self.stop.is_set():
            result = None
            if self.enabled.is_set():
                try:
                    if client is None:
                        client = ai_lap.McpClient(f"http://127.0.0.1:{ai_lap.DEFAULT_PORT}/mcp", TIMEOUT)
                        client.connect()
                    status, sharing = self.state
                    result = client.lua_json(POLL_LUA.format(
                        owner=ai_lap.lua_string(self.owner), status=ai_lap.lua_string(status),
                        sharing=json.dumps(sharing)))
                except (ai_lap.McpError, OSError, ValueError, KeyError, TypeError):
                    client = None
            if not isinstance(result, dict) or "driver" not in result:
                result = None
            if result != previous:
                self.notify(("controls", result))
            # Identical consecutive button presses are still separate events.
            previous = result if result is None else {"driver": result["driver"]}
            self.stop.wait(POLL if result else RETRY)
