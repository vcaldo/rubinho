-- The desktop recorder owns placement, lapLab and the upload queue.
local M = {}
local TIMEOUT = 3 -- real seconds without the recorder
local owner, pending, age
local status, publish = 'offline', false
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
  name = 'Set a driver name in Rubinho'
}

local function driver()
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
  guihooks.trigger('RubinhoStatus', {status = status, label = labels[status], publish = publish})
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
  if nextStatus ~= status or sharing ~= publish then
    local previous = status
    status, publish = nextStatus, sharing
    refresh()
    if previous ~= status and status ~= 'idle' and status ~= 'busy' then message(labels[status]) end
  end
  local result = pending or {}
  pending = nil
  result.driver = driver()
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
M.refresh = refresh
M.poll = poll
M.onUpdate = onUpdate
M.onClientEndMission = disconnect
return M
