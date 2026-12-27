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

nativeSpec = {courses = {{level = "gheo_interlagos", label = "Gheo Interlagos · GP",
  groups = {}, signatures = {}}}}
courseRules = dofile("recorder/course.lua")
local source = "recorder/mod/lua/ge/extensions/rubinhoRecorder.lua"
local mod = dofile(source)
local course = nativeSpec.courses[1]
local hide = true
scenetree = {findObject = function() return {isHidden = function() return hide end} end}
course.groups = {"gp", "alternative"}
course.signatures = {["levels/demo/info.json"] = "release"}
FS = {hashFileSHA1 = function() return "changed" end}
mod.command("record")
assert(hud.label == "Unsupported map version" and not mod.isRecording())
FS.hashFileSHA1 = function() return "release" end
courseRules.reset()
hide = false
mod.command("record")
assert(hud.label == "Unsupported track or layout" and not mod.isRecording())
hide = true
course.mission = "gameplay/missions/gp/race.race.json"
gameplay_missions_missionManager = {getForegroundMissionId = function() return "bike" end}
assert(not courseRules.current())
gameplay_missions_missionManager.getForegroundMissionId = function() return "GP" end
assert(courseRules.current() == course)
gameplay_missions_missionManager = nil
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
assert(mod.setContinuous(true) == "ok" and hud.continuous)
assert(dofile(source).state().continuous)
assert(mod.setContinuous(false) == "ok" and not hud.continuous)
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

-- A single level can expose two independent finish lines in Freeroam.
function getCurrentLevelIdentifier() return "ring" end
gameplay_missions_missionManager = nil
local gp = {level = "ring", layout = "gp", label = "GP", groups = {"Arena", "Nord", "Sprint"},
  choice = true, signatures = {}, mission = "gameplay/missions/gp/race.race.json"}
local nord = {level = "ring", layout = "nordschleife", label = "Nordschleife",
  groups = {"Nord", "Arena", "Sprint"}, choice = true, signatures = {},
  mission = "gameplay/missions/nord/race.race.json"}
nativeSpec.courses = {gp, nord}
local visible
scenetree.findObject = function(group)
  return {isHidden = function() return visible ~= group end}
end
mod.refresh()
assert(not hud.course and #hud.choices == 2 and hud.label == "Choose a layout")
assert(mod.chooseLayout("sprint") == "Unsupported layout")
assert(mod.chooseLayout("gp") == "ok" and mod.state().layout == "gp")
assert(mod.chooseLayout("nordschleife") == "ok" and poll().layout == "nordschleife")
visible = "Sprint"
assert(mod.state().reason == "Unsupported track or layout")
visible = "Arena"
assert(not mod.state().layout and mod.chooseLayout("gp") == "ok")
visible = nil
mod.onClientEndMission()
assert(not mod.state().layout)
