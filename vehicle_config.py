"""Save the player's active BeamNG configuration once per human recording session."""
import re
from datetime import datetime

import ai_lap


SAVE_CONFIG = """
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
local previousName = config.Configuration
local ok, result = pcall(parts.saveNewLocalConfig, name, {generateThumbnail = false})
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
local pc = jsonReadFile(path)
if type(pc) ~= "table" or type(pc.parts) ~= "table" then
  error("unreadable vehicle configuration: " .. path)
end
if pc.Configuration ~= name then error("wrong configuration name in " .. path) end
return jsonEncode({model = pc.model, path = path})
"""


def save_vehicle_config(client, check):
    """Return only the metadata for the file verified in the game's virtual filesystem."""
    model = check["vehicle"]
    if not isinstance(check.get("vehicle_id"), int) or model in (".", "..") or "/" in model or "\\" in model:
        raise ai_lap.McpError("cannot identify the player's vehicle")
    name = datetime.now().strftime("Rubinho_%Y%m%d_%H%M%S_%f")
    args = (f"local expectedId, expectedModel, name = {check['vehicle_id']:d}, "
            f"{ai_lap.lua_string(model)}, '{name}'\n")
    # A timeout can follow a successful write. Never retry this request.
    result = client.lua_json(args + SAVE_CONFIG)
    if not isinstance(result, dict) or result.get("model") != model:
        raise ai_lap.McpError(f"saved configuration does not match the player's {model}")
    path = result.get("path")
    if not isinstance(path, str) or not re.fullmatch(rf"vehicles/{re.escape(model)}/[\w-]+\.pc", path):
        raise ai_lap.McpError("invalid vehicle configuration path from BeamNG")
    print(f"Saved vehicle configuration: {path}", flush=True)
    return {"vehicle": model, "vehicle_config_path": path}
