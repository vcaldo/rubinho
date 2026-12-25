local hud, message, paused, multiplayer, name, saved, failWrite
function jsonReadFile(path)
  if path == "/settings/rubinho/publish.json" then return end
  assert(path == "/settings/rubinhoRecorder.json")
  return saved
end
function jsonWriteFile(path, value, _, _, atomic)
  assert(path == "/settings/rubinhoRecorder.json" and atomic)
  if failWrite then return false end
  saved = value
  return true
end
guihooks = {trigger = function(event, state)
  assert(event == "RubinhoStatus")
  hud = state
end}
ui_message = function(text) message = text end
OnlineServiceProvider = {playerName = "Online"}
extensions = {core_playerPersonas = {
  getNumberForPlayer = function(player) assert(player == 0); return 1 end,
  getDefaultDisplayName = function() return "Player 1" end,
  get = function() return {displayName = name} end
}}
simTimeAuthority = {getPause = function() return paused end}
MPCoreNetwork = {isMPSession = function() return multiplayer end}
be = {getPlayerVehicleID = function() return 7 end}
function getPlayerVehicle() return {} end
function getCurrentLevelIdentifier() return "Gheo_Interlagos" end

nativeSpec = {level = "gheo_interlagos", name = "Gheo Interlagos"}
local source = "recorder/mod/lua/ge/extensions/rubinhoRecorder.lua"
local mod = dofile(source)
local function poll() return mod.poll("one", "idle", false) end
assert(not poll().action)
name = "Player 1"
assert(poll().driver == "Online")
name = "Local"
mod.command("record")
assert(not mod.poll("two", "ready", true).action)
local press = poll()
assert(press.driver == "Local" and press.vehicle == 7 and press.action == "record")
assert(not poll().action and not hud.publish)
mod.command("restart")
assert(mod.poll("one", "timing", true).action == "restart")
assert(hud.status == "timing" and hud.publish)
mod.command("restart")
mod.command("cancel")
assert(poll().action == "cancel")
paused = true
mod.command("record")
assert(not poll().action)
paused, multiplayer = false, true
mod.command("restart")
assert(not poll().action)
multiplayer = false
mod.command("record")
mod.onUpdate(4)
assert(hud.status == "offline" and not mod.poll("two", "idle", false).action)

assert(mod.setDriver("  José O'Neil  ") == "ok" and hud.custom)
assert(saved.driver == "José O'Neil" and hud.driver == saved.driver)
mod = dofile(source)
assert(poll().driver == saved.driver and hud.editable)
mod.command("record")
assert(mod.setDriver("Too late") ~= "ok")
assert(poll().driver == saved.driver)
mod.poll("one", "timing", true)
assert(not hud.editable and mod.setDriver("") ~= "ok")
assert(poll().driver == "José O'Neil")
assert(mod.setDriver(string.rep("á", 80)) == "ok")
assert(mod.setDriver(string.rep("á", 81)) ~= "ok")
assert(mod.setDriver("Bad\nname") ~= "ok")
failWrite = true
assert(mod.setDriver("New") ~= "ok" and poll().driver == string.rep("á", 80))
failWrite = false
assert(mod.setDriver("") == "ok" and not hud.custom and poll().driver == "Local")
mod = dofile(source)
name = "Updated"
assert(poll().driver == "Updated" and hud.driver == "Updated")
