-- The desktop recorder owns placement, lapLab and the upload queue.
local M = {}
local TIMEOUT = 3 -- real seconds without the recorder
local SETTINGS = '/settings/rubinhoRecorder.json'
local MAX_NAME = 80 -- characters, same limit as the archive
local owner, pending, age
local status, publish = 'offline', false
local editable = {offline = true, idle = true, saved = true, cancelled = true, name = true, error = true}
local labels = {
  offline = 'Open Rubinho and enable MCP',
  idle = 'Ready • Stop and hold the brake',
  connecting = 'Connecting • Hold the brake',
  positioning = 'Positioning • Hold the brake',
  setup = 'Checking setup • Hold the brake',
  ready = 'Drive across the yellow line',
  timing = 'Recording GP lap',
  saving = 'Saving lap',
  stopping = 'Cancelling',
  restarting = 'Restarting • Hold the brake',
  cancelled = 'Cancelled',
  saved = 'Lap saved',
  error = 'Check the Rubinho window',
  busy = 'Recorder busy',
  name = 'Choose a driver name'
}

local function cleanName(value)
  if type(value) ~= 'string' then return end
  local name = value:match('^%s*(.-)%s*$')
  -- Count UTF-8 leading bytes, so accents do not reduce the name limit.
  local _, length = name:gsub('[^\128-\191]', '')
  if length <= MAX_NAME and not name:find('%c') then return name end
end

local saved = jsonReadFile(SETTINGS)
local custom = type(saved) == 'table' and cleanName(saved.driver) or ''
local shownDriver

local function driver()
  if custom ~= '' then return custom end
  local profiles = extensions.core_playerPersonas
  if profiles then
    local number = profiles.getNumberForPlayer(0)
    local profile = profiles.get(number)
    local name = profile and profile.displayName
    if type(name) == 'string' and name:find('%S') and name ~= profiles.getDefaultDisplayName(number) then
      return name
    end
  end
  return OnlineServiceProvider and OnlineServiceProvider.playerName or ''
end

local function refresh()
  shownDriver = driver()
  guihooks.trigger('RubinhoStatus', {
    status = status, label = labels[status], publish = publish,
    driver = shownDriver, custom = custom ~= '', editable = editable[status] == true
  })
end

local function setDriver(value)
  if not editable[status] or pending then return 'Finish the attempt first' end
  local name = cleanName(value)
  if not name then return 'Use up to 80 printable characters' end
  if not jsonWriteFile(SETTINGS, {driver = name}, false, nil, true) then
    return 'Could not save driver name'
  end
  custom = name
  refresh()
  return 'ok'
end

local function message(label)
  ui_message('Rubinho: ' .. label, 4, 'rubinhoRecorder')
end

local function command(action)
  if action ~= 'record' and action ~= 'restart' and action ~= 'cancel' then return end
  if not owner then return message(labels.offline) end
  if MPCoreNetwork and MPCoreNetwork.isMPSession() then return message('Single player only') end
  if action ~= 'cancel' then
    if (getCurrentLevelIdentifier() or ''):lower() ~= 'gheo_interlagos' or not getPlayerVehicle(0) then
      return message('Load Gheo Interlagos and choose a car')
    end
    if simTimeAuthority.getPause() then return message('Unpause first') end
    if action == 'record' and pending then return end
  end
  pending = {action = action, vehicle = be:getPlayerVehicleID(0)}
end

-- Only one companion can consume controls. Expire unclaimed presses on disconnect.
local function poll(id, nextStatus, sharing)
  if owner and owner ~= id then return {} end
  owner, age = id, 0
  local currentDriver = driver()
  if nextStatus ~= status or sharing ~= publish or shownDriver ~= currentDriver then
    local previous = status
    status, publish = nextStatus, sharing
    refresh()
    if previous ~= status and status ~= 'idle' and status ~= 'busy' then message(labels[status]) end
  end
  local result = pending or {}
  pending = nil
  result.driver = currentDriver
  return result
end

local function disconnect()
  owner, pending, age = nil, nil, nil
  status, publish = 'offline', false
  refresh()
end

local function onUpdate(dtReal)
  if not owner then return end
  age = age + dtReal
  if age > TIMEOUT then disconnect() end
end

M.command = command
M.setDriver = setDriver
M.refresh = refresh
M.poll = poll
M.onUpdate = onUpdate
M.onClientEndMission = disconnect
return M
