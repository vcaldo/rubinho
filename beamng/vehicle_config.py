"""Save, select and verify single-car configurations through BeamNG's MCP server."""
import json
import re
import time
import uuid
from datetime import datetime

from beamng import mcp
from shared import telemetry

STOPPED_SPEED = 0.1  # m/s
LOAD_TIMEOUT = 30  # wall seconds
POLL_INTERVAL = 0.25  # wall seconds
STABLE_TIME = 0.75  # wall seconds
TUNING_TOLERANCE = 1e-8  # relative tolerance, absolute near zero
HISTORICAL_CONFIG = "vehicles/sunburst2/rally_am_asphalt.pc"
TRANSMISSIONS = {"manualGearbox", "sequentialGearbox", "dctGearbox"}

READ_PC = """
local function readPC(path)
  local file = io.open(path, 'rb')
  if not file then error("configuration cannot be read: " .. path) end
  local data = file:read('*a')
  file:close()
  return hashStringSHA256(data), jsonDecode(data)
end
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


SAVE_CONFIG = READ_PC + """
local veh = getPlayerVehicle(0)
local parts = extensions.core_vehicle_partmgmt
if not veh or veh:getID() ~= expectedId or veh:getJBeamFilename() ~= expectedModel then
  error("player vehicle changed before saving")
end
if not parts or parts.getConfigVehicleId() ~= veh:getID() then
  error("configuration target is not the player's car")
end
if (MPCoreNetwork and MPCoreNetwork.isMPSession()) or veh:getField("protected", 0) == "1" then
  error("use an unprotected car in single player")
end

local dir = "vehicles/" .. expectedModel .. "/"
local function configs()
  local files = {}
  for _, file in ipairs(FS:findFiles(dir, "*.pc", 0, true, false)) do
    files[file:gsub("^/", "")] = true
  end
  return files
end
local before = configs()

-- BeamNG changes the active display name even when saving a new file.
local config = assert(parts.getConfig(), "no active vehicle configuration")
local active = core_vehicle_manager.getVehicleData(expectedId)
local tuning = {}
for key, var in pairs(assert(active and active.vdata and active.vdata.variables, "no active tuning data")) do
  tuning[key] = var.val
end
local selected = parts.partsTreeToPartsMap(config.partsTree)
local function matches(a, b)
  for k, v in pairs(a) do if b[k] ~= v then return false end end
  for k in pairs(b) do if a[k] == nil then return false end end
  return true
end

local function sameSetup(pc)
  if type(pc) ~= "table" or pc.format ~= 2 or pc.model ~= expectedModel or
     pc.mainPartName ~= config.partsTree.chosenPartName or
     type(pc.parts) ~= "table" or not matches(selected, pc.parts) then return false end
  local vars = pc.vars or {}
  if type(vars) ~= "table" then return false end
  if backup then return matches(config.vars or {}, vars) end
  -- Saves contain overrides only. Resolve omitted values against this parts tree.
  for key, var in pairs(active.vdata.variables) do
    local value = vars[key]
    if value == nil then value = var.default end
    if type(value) ~= "number" or type(var.val) ~= "number" or
       not (math.abs(value - var.val) <= tolerance * math.max(1, math.abs(var.val))) then
      return false
    end
  end
  for key, value in pairs(vars) do
    if type(value) ~= "number" or (not tuning[key] and value ~= (config.vars or {})[key]) then
      return false
    end
  end
  return true
end

local prefix = backup and "Rubinho_backup_" or "Rubinho_"
local pattern = "^" .. prefix .. "%d%d%d%d%d%d%d%d_%d%d%d%d%d%d_%d%d%d%d%d%d$"
for file in pairs(before) do
  local base = file:sub(#dir + 1, -4)
  if file:sub(1, #dir) == dir and base:lower():match(pattern:lower()) then
    local ok, hash, pc = pcall(readPC, file)
    local label = prefix .. base:sub(#prefix + 1)
    if ok and sameSetup(pc) and pc.Configuration == label then
      local infoPath = dir .. "info_" .. base .. ".json"
      local valid, _, info = pcall(readPC, infoPath)
      if not FS:fileExists(infoPath) or (valid and type(info) == "table" and info.Configuration == label) then
        return jsonEncode({model = expectedModel, path = file, sha256 = hash, tuning = tuning, reused = true})
      end
    end
  end
end

local previousName = config.Configuration
local ok, result = pcall(parts.saveNewLocalConfig, name, {
  generateThumbnail = false, saveLicenseplate = backup,
})
config.Configuration = previousName
if not ok then error(result) end
local path
if result == nil and extensions.MPVehicleGE then
  -- In single player BeamMP can discard the return value even after a successful save.
  for file in pairs(configs()) do
    if not before[file] then
      if path then error("ambiguous vehicle save: multiple new files") end
      path = file
    end
  end
elseif type(result) == "table" and result.success == true and result.configSaved == true then
  local base = result.fileName
  if type(base) ~= "string" or not base:match("^[%w_-]+$") then
    error("invalid configuration filename returned by BeamNG")
  end
  path = dir .. base .. ".pc"
else
  local reason = type(result) == "table" and result.reason
  error("vehicle save failed: " .. tostring(reason or "no confirmation"))
end
if not path or before[path] or not FS:fileExists(path) then
  error("new vehicle configuration not found")
end
local sha256, pc = readPC(path)
if type(pc) ~= "table" or type(pc.parts) ~= "table" then
  error("unreadable vehicle configuration: " .. path)
end
if pc.Configuration ~= name then error("wrong configuration name in " .. path) end
if backup then
  if not matches(selected, pc.parts) or
     not matches(config.vars or {}, pc.vars or {}) then
    error("backup does not match the active parts or tuning: " .. path)
  end
end
return jsonEncode({model = pc.model, path = path, sha256 = sha256, tuning = tuning})
"""

GUARD = """
local lab = extensions.lapLab
local recorder = extensions.lapRec
local state = lab and lab.state()
if MPCoreNetwork and MPCoreNetwork.isMPSession() then error("use single player") end
if (state and state.status == 'running') or
   (recorder and recorder.status():match('^armed')) then
  error("stop the active recording or test first")
end
if simTimeAuthority.getPause() then error("unpause the game") end
local veh = getPlayerVehicle(0)
if veh and veh:getField("protected", 0) == "1" then error("the player vehicle is protected") end
"""

EFFECTIVE = """
local function effectiveSetup(data)
  local cfg = data and data.config
  local variables = data and data.vdata and data.vdata.variables
  if not cfg or not cfg.partsTree or not variables then return end
  local tuning, defaults = {}, {}
  for key, var in pairs(variables) do
    tuning[key], defaults[key] = var.val, var.default
  end
  return {
    parts = core_vehicle_partmgmt.partsTreeToPartsMap(cfg.partsTree),
    main_part = cfg.partsTree.chosenPartName,
    tuning = tuning, defaults = defaults,
  }
end
"""

SNAPSHOT = GUARD + EFFECTIVE + """
if not veh then return jsonEncode({}) end
local data = core_vehicle_manager.getVehicleData(veh:getID())
local setup = effectiveSetup(data)
local pos = veh:getPosition()
return jsonEncode({
  vehicle_id = veh:getID(), vehicle = veh:getJBeamFilename(),
  game = beamng_version, level = getCurrentLevelIdentifier(),
  configuration = veh:getField('partConfig', ''),
  loaded_config = data and data.config and data.config.partConfigFilename,
  speed = veh:getVelocity():length(), pos = {x = pos.x, y = pos.y, z = pos.z},
  setup = setup,
})
"""

INSPECT = READ_PC + """
assert(core_vehicles and core_vehicles.replaceVehicle, "BeamNG cannot replace the player vehicle")
if not FS:fileExists(path) then error("missing vehicle configuration: " .. path) end
local hash, pc = readPC(path)
if type(pc) ~= "table" or pc.format ~= 2 or type(pc.parts) ~= "table" or
   (pc.model ~= model and not (historical and pc.model == nil)) or
   (pc.vars ~= nil and type(pc.vars) ~= "table") then
  error("invalid single-vehicle configuration for " .. model .. ": " .. path)
end
if not next(pc.parts) then error("empty parts list: " .. path) end
for slot, part in pairs(pc.parts) do
  if type(slot) ~= 'string' or type(part) ~= 'string' then error("invalid part in " .. path) end
end
for name, value in pairs(pc.vars or {}) do
  if type(name) ~= 'string' or type(value) ~= 'number' or value ~= value or math.abs(value) == math.huge then
    error("invalid tuning in " .. path)
  end
end
if not next(core_vehicles.getModel(model) or {}) then error("vehicle model unavailable: " .. model) end

-- Resolve the file with the same model and common libraries that the spawner uses.
local dirs = {'/vehicles/' .. model .. '/', '/vehicles/common/'}
local io = require('jbeam/io')
local available = io.getAvailableParts({preloadedDirs = dirs})
for _, part in pairs(pc.parts) do
  if part ~= '' and not available[part] then error("vehicle part unavailable: " .. part .. " in " .. path) end
end
local resolved = require('jbeam/loader').loadJbeamOnlyConfig(dirs, deepcopy(pc))
if not resolved or not resolved.partsTree then error("vehicle setup could not resolve: " .. path) end
if pc.mainPartName and resolved.partsTree.chosenPartName ~= pc.mainPartName then
  error("main vehicle part could not resolve: " .. pc.mainPartName)
end
local parts = core_vehicle_partmgmt.partsTreeToPartsMap(resolved.partsTree)
if not historical then
  -- Rubinho saves the complete selected tree, including explicitly empty slots.
  for slot, part in pairs(pc.parts) do
    if parts[slot] ~= part then error("incompatible part in " .. slot .. ": " .. part) end
  end
  for slot in pairs(parts) do
    if pc.parts[slot] == nil then error("slot missing from saved configuration: " .. slot) end
  end
end
return jsonEncode({
  sha256 = hash, parts = parts, main_part = resolved.partsTree.chosenPartName, tuning = pc.vars or {},
})
"""

ASSERT_CURRENT = GUARD + EFFECTIVE + """
if not veh or veh:getID() ~= expectedId or veh:getJBeamFilename() ~= expectedModel then
  error("player vehicle changed")
end
if veh:getVelocity():length() >= stoppedSpeed then error("stop the player vehicle first") end
local live = effectiveSetup(core_vehicle_manager.getVehicleData(expectedId))
local function equal(a, b)
  for k, v in pairs(a) do
    local other = b[k]
    if type(v) == 'number' and type(other) == 'number' then
      if math.abs(other - v) > tuningTolerance * math.max(1, math.abs(v)) then return false end
    elseif other ~= v then
      return false
    end
  end
  for k in pairs(b) do if a[k] == nil then return false end end
  return true
end
if not live or live.main_part ~= expected.main_part or not equal(live.parts, expected.parts) or
   not equal(live.tuning, expected.tuning) then
  error("player setup changed after verification")
end
"""

REPLACE = READ_PC + """
if readPC(path) ~= expectedHash then error("saved configuration changed before replacement: " .. path) end
if not core_vehicles.replaceVehicle(model, {config = path, keepOtherVehRotation = true}, veh) then
  error("BeamNG could not replace the player vehicle: " .. path)
end
return 'ok'
"""

PROBE = """
local veh = getPlayerVehicle(0)
if not veh or veh:getID() ~= expectedId then error("player vehicle changed before transmission check") end
rubinhoVehicleProbe = nil
veh:queueLuaCommand(command)
return 'ok'
"""
PROBE_RESULT = "return jsonEncode(rubinhoVehicleProbe or {})"
VEHICLE_PROBE = """
local box = powertrain.getDevice('gearbox')
local engine = powertrain.getDevice('mainEngine')
local controller = controller.mainController
local result = {
  token = %s, transmission = box and box.type, engine = engine and engine.type,
  ai_mode = ai.mode, auto_clutch = settings.getValue('autoClutch', true, playerInfo.persona),
  can_launch = controller and controller.setGearboxMode ~= nil and controller.shiftToGearIndex ~= nil,
}
obj:queueGameEngineLua('rubinhoVehicleProbe = ' .. serialize(result))
"""


def save_vehicle_config(client, check, prefix="Rubinho"):
    """Return only the metadata for the file verified in the game's virtual filesystem."""
    model = check["vehicle"]
    if not isinstance(check.get("vehicle_id"), int) or model in (".", "..") or "/" in model or "\\" in model:
        raise mcp.McpError("cannot identify the player's vehicle")
    name = datetime.now().strftime(prefix + "_%Y%m%d_%H%M%S_%f")
    args = (f"local expectedId, expectedModel, name = {check['vehicle_id']:d}, "
            f"{mcp.lua_string(model)}, '{name}'\n"
            f"local tolerance = {TUNING_TOLERANCE}\n"
            f"local backup = {str(prefix == 'Rubinho_backup').lower()}\n")
    # A timeout can follow a successful write. Never retry this request.
    result = client.lua_json(args + SAVE_CONFIG)
    if not isinstance(result, dict) or result.get("model") != model:
        raise mcp.McpError(f"saved configuration does not match the player's {model}")
    path = result.get("path")
    if not isinstance(path, str) or not re.fullmatch(rf"vehicles/{re.escape(model)}/[\w-]+\.pc", path):
        raise mcp.McpError("invalid vehicle configuration path from BeamNG")
    sha256 = result.get("sha256")
    if not isinstance(sha256, str) or not re.fullmatch(r"[a-f0-9]{64}", sha256):
        raise mcp.McpError(f"could not fingerprint vehicle configuration: {path}")
    tuning = result.get("tuning")
    if not isinstance(tuning, dict) or not all(telemetry.finite(value) for value in tuning.values()):
        raise mcp.McpError(f"could not read effective vehicle tuning: {path}")
    action = "Reused" if result.get("reused") else "Saved"
    print(f"{action} vehicle configuration: {path}", flush=True)
    return {"vehicle": model, "vehicle_config_path": path, "vehicle_config_sha256": sha256,
            "vehicle_config_effective_tuning": tuning}


def assert_current(check):
    observed = check["setup"]
    expected = json.dumps({k: observed.get(k) for k in ("parts", "main_part", "tuning")}, allow_nan=False)
    return (f"local expectedId, expectedModel, stoppedSpeed = {check['vehicle_id']:d}, "
            f"{mcp.lua_string(check['vehicle'])}, {STOPPED_SPEED}\n"
            f"local tuningTolerance = {TUNING_TOLERANCE}\n"
            f"local expected = jsonDecode({mcp.lua_string(expected)})\n" + ASSERT_CURRENT)


def config_path(model, path):
    if (not isinstance(model, str) or not re.fullmatch(r"[a-zA-Z0-9_-]+", model)
            or not isinstance(path, str)
            or not re.fullmatch(rf"/?vehicles/{re.escape(model)}/[a-zA-Z0-9_-]+\.pc", path)):
        raise mcp.McpError(f"invalid vehicle configuration path for {model!r}: {path!r}")
    return path.lstrip("/")


def setup_difference(active, wanted):
    for key in ("parts", "main_part"):
        if active.get(key) != wanted.get(key):
            return "selected parts differ"
    applied = active["tuning"]
    defaults = active["defaults"]
    for name in sorted(applied.keys() | wanted["tuning"].keys()):
        desired = wanted["tuning"].get(name, defaults.get(name))
        if name not in applied or not isinstance(desired, (int, float)):
            return f"tuning variable unavailable: {name}"
        if abs(applied[name] - desired) > TUNING_TOLERANCE * max(1, abs(desired)):
            return f"effective tuning differs: {name} (expected {desired}, got {applied[name]})"
    return None


def verify_recorded_tuning(applied, recorded):
    if applied.keys() != recorded.keys():
        raise mcp.McpError("available tuning variables differ from the recording")
    for name, value in recorded.items():
        if abs(applied[name] - value) > TUNING_TOLERANCE * max(1, abs(value)):
            raise mcp.McpError(
                f"effective tuning differs from the recording: {name} (expected {value}, got {applied[name]})")


def probe_controller(client, check):
    token = uuid.uuid4().hex
    command = VEHICLE_PROBE % mcp.lua_string(token)
    client.lua(f"local expectedId = {check['vehicle_id']:d}\n"
               f"local command = {mcp.lua_string(command)}\n" + PROBE)
    deadline = time.monotonic() + LOAD_TIMEOUT
    while time.monotonic() < deadline:
        result = client.lua_json(PROBE_RESULT)
        if result.get("token") == token:
            if result.get("ai_mode") != "disabled":
                raise mcp.McpError("stop the player vehicle's AI before preparing a run")
            return result
        time.sleep(POLL_INTERVAL)
    raise mcp.McpError("timed out waiting for the player vehicle's controller")


def transmission(client, check):
    result = probe_controller(client, check)
    box = result.get("transmission")
    if box not in TRANSMISSIONS or not result.get("engine") or not result.get("can_launch"):
        raise mcp.McpError(f"unsupported transmission or controller for {check['vehicle']}: {box}")
    if box in {"manualGearbox", "sequentialGearbox"} and not result.get("auto_clutch"):
        raise mcp.McpError(f"enable clutch assist for {box}")
    return box


def wait_for_setup(client, model, wanted, path, level):
    deadline = time.monotonic() + LOAD_TIMEOUT
    since, last_id = None, None
    reason = "player vehicle is still loading"
    while time.monotonic() < deadline:
        check = client.lua_json(SNAPSHOT)
        now = time.monotonic()
        if check.get("level", level) != level:
            raise mcp.McpError("level changed during vehicle replacement")
        if check.get("vehicle") == model and check.get("setup"):
            reason = setup_difference(check["setup"], wanted)
            if reason is None and (check.get("loaded_config") or "").lstrip("/") != path:
                reason = "BeamNG loaded a different configuration file"
            if reason is None and check["speed"] < STOPPED_SPEED:
                if since is None or check["vehicle_id"] != last_id:
                    since, last_id = now, check["vehicle_id"]
                if now - since >= STABLE_TIME:
                    return check
            else:
                reason = reason or "player vehicle is still moving"
                since = None
        else:
            since = None
            reason = "player vehicle is still loading"
        time.sleep(POLL_INTERVAL)
    raise mcp.McpError(f"could not verify {path} within {LOAD_TIMEOUT:g} s: {reason}")


def prepare_vehicle(client, lap, *, use_current=False, legacy_config=None, historical=False):
    """Return a fresh player snapshot and the setup identity used by all AI entry points."""
    path = lap.get("vehicle_config_path")
    recorded_hash = lap.get("vehicle_config_sha256")
    selection = "recorded"
    if historical:
        path, model, recorded_hash = HISTORICAL_CONFIG, "sunburst2", None
        selection = "historical_fixed"
    elif "vehicle_config_path" in lap:
        model = lap.get("vehicle")
        path = config_path(model, path)
    elif legacy_config:
        path = legacy_config
        _, _, remainder = path.lstrip("/").partition("/")
        model = remainder.partition("/")[0]
        selection = "explicit_config"
    elif use_current:
        selection = "explicit_current"
        model = None
    else:
        raise mcp.McpError("This lap has no saved vehicle setup. Select a car and pass --use-current-vehicle "
                              "or choose --legacy-vehicle-config PATH")

    check = client.lua_json(SNAPSHOT)
    if not check.get("setup"):
        raise mcp.McpError("wait for the player vehicle to finish loading")
    if check["speed"] >= STOPPED_SPEED:
        raise mcp.McpError("stop the player vehicle before preparing a run")
    if lap.get("level") and lap["level"].lower() != check["level"].lower():
        raise mcp.McpError(f"load the recording's level: {lap['level']}")

    wanted = None
    recorded_tuning = None
    replaced = False
    if path:
        path = config_path(model, path)
        args = f"local model, path = {mcp.lua_string(model)}, {mcp.lua_string(path)}\n"
        # A factory file can specify only overrides. Recorder saves are complete.
        wanted = client.lua_json(args + f"local historical = {str(selection != 'recorded').lower()}\n" + INSPECT)
        if recorded_hash is not None and wanted["sha256"] != recorded_hash:
            raise mcp.McpError(f"saved configuration content changed since recording: {path}")
        if selection == "recorded" and "vehicle_config_effective_tuning" in lap:
            recorded_tuning = lap["vehicle_config_effective_tuning"]
            if not isinstance(recorded_tuning, dict) or not all(map(telemetry.finite, recorded_tuning.values())):
                raise mcp.McpError(f"invalid recording-time tuning for {path}")
            # Saved .pc files may retain overrides for parts no longer installed.
            # The effective recording still has to match every active variable after loading.
            wanted = dict(wanted, tuning={name: value for name, value in wanted["tuning"].items()
                                         if name in recorded_tuning})
        if check["vehicle"] != model or setup_difference(check["setup"], wanted):
            # Always preserve the outgoing setup. Its displayed filename can refer to an older revision.
            probe_controller(client, check)
            save_vehicle_config(client, check, prefix="Rubinho_backup")
            answer = client.lua(assert_current(check) + args +
                                f"local expectedHash = {mcp.lua_string(wanted['sha256'])}\n" + REPLACE)
            if answer != "ok":
                raise mcp.McpError(f"vehicle replacement failed: {answer}")
            check = wait_for_setup(client, model, wanted, path, check["level"])
            replaced = True

    if recorded_tuning is not None:
        verify_recorded_tuning(check["setup"]["tuning"], recorded_tuning)
    box = transmission(client, check)
    client.lua(assert_current(check) + "return 'ok'")
    check["vehicle_setup"] = dict(
        selection=selection, model=check["vehicle"], path=path, sha256=wanted and wanted["sha256"],
        recording_hash_verified=selection == "recorded" and recorded_hash is not None,
        recording_tuning_verified=recorded_tuning is not None,
        transmission=box, effective={k: v for k, v in check["setup"].items() if k != "defaults"},
    )
    print(f"Verified vehicle setup: {check['vehicle']} ({path or selection}, "
          f"{'replaced' if replaced else 'reused'}, {box}).", flush=True)
    if selection == "recorded" and recorded_hash is None:
        print("Recording has no original fingerprint. Verified against the current .pc.", flush=True)
    return check


def vehicle_options(parser):
    options = parser.add_mutually_exclusive_group()
    options.add_argument("--use-current-vehicle", action="store_true",
                         help="explicitly use the current setup for a lap without a saved .pc")
    options.add_argument("--legacy-vehicle-config", metavar="PATH",
                         help="BeamNG virtual .pc path for a lap without a saved setup")
