-- The installer prepends the shared lab, GP calibration, setup and render helpers.
local DIR = '/settings/rubinho/laps/'
local SHARE = '/settings/rubinho/publish.json'
local RADIUS = 45 -- m around each ordered GP checkpoint
local MAX_TIME = 1800 -- simulation seconds, bound unattended trace memory
local attempt

local function sharing()
  local pref = jsonReadFile(SHARE)
  return type(pref) == 'table' and pref.enabled == true
end

local function saveSetup(a, car)
  local model = car:getJBeamFilename()
  local data = core_vehicle_manager.getVehicleData(a.vehicle)
  a.configuration = data.config.partConfigFilename
  local setup = jsonDecode(snapshot(a.vehicle, model, 'Rubinho_' .. a.id))
  local pc = readFile(setup.path)
  assert(setup.model == model and hashStringSHA256(pc) == setup.sha256)
  local config = jsonDecode(pc)
  local sources = jsonDecode(inventory())
  for slot, part in pairs(sources.parts) do assert(config.parts[slot] == part) end
  for slot, part in pairs(config.parts) do assert(sources.parts[slot] == part) end
  for _, mod in pairs(sources.mods) do mod.path = nil end
  local info = readFile((setup.path:gsub('([^/]+)%.pc$', 'info_%1.json')))
  -- Preserve the exact bytes even if a setup is edited before import.
  a.setup = {path = setup.path, hash = setup.sha256, tuning = setup.tuning,
    model_label = sources.model_label, config_label = sources.config_label,
    pc = pc, info = info, mods = sources.mods, unknown = sources.unknown}
end

local function startNative(driver)
  local car = getPlayerVehicle(0)
  local now = os.date('%Y%m%d_%H%M%S')
  FS:directoryCreate(DIR, true)
  local id
  repeat
    id = now .. string.format('_%06d', math.random(0, 999999))
  until not FS:fileExists(DIR .. id .. '.json')
  local a = {id = id, vehicle = car:getID(), model = car:getJBeamFilename(),
    lab = newLab(), driver = driver, publish = sharing()}
  local ok, err = pcall(saveSetup, a, car)
  if not ok then log('W', 'rubinhoRecorder', tostring(err)) end
  local gate = nativeSpec.gate
  a.lab.setHumanGate(gate.x, gate.y, gate.z, gate.dir.x, gate.dir.y, nativeSpec.length)
  assert(a.lab.arm(1, nil, {id = id, checkpoints = nativeSpec.checkpoints, radius = RADIUS}) == 'ok')
  attempt = a
end

local function finishNative(a, state)
  local trace = a.lab.readTrace(1, state.samples)
  local start, length, peak = trace[1].t, 0, 0
  for i, p in ipairs(trace) do
    if i > 1 then
      local last = trace[i - 1]
      length = length + math.sqrt((p.x-last.x)^2 + (p.y-last.y)^2 + (p.z-last.z)^2)
      p.dir, p.up = nil, nil
    end
    p.t = p.t - start
    peak = math.max(peak, p.v)
  end
  local lap = {
    schema = nativeSpec.schema, source = 'human', run_id = 'human_native_' .. a.id, lap = 1,
    vehicle = a.model, configuration = a.configuration, game = beamng_version,
    level = 'gheo_interlagos', driver = a.driver, transmission = trace[1].transmission,
    clock = 'simulation', start = 'rolling', units = nativeSpec.units,
    reference = nativeSpec.reference, gate = nativeSpec.gate, path = trace,
    info = {time_s = state.laps[1], distance_m = length, top_speed_kmh = peak * 3.6, points = #trace}
  }
  local base = DIR .. a.id
  if a.setup then
    lap.vehicle_config_path = a.setup.path
    lap.vehicle_config_sha256 = a.setup.hash
    lap.vehicle_config_effective_tuning = a.setup.tuning
    pcall(jsonWriteFile, base .. '.setup', a.setup, false, nil, true)
  end
  if a.publish then pcall(jsonWriteFile, base .. '.publish', {enabled = true}, false, nil, true) end
  assert(jsonWriteFile(base .. '.json', lap, false, nil, true), 'Could not save lap')
  local ok, err = pcall(photograph, a.vehicle, a.id)
  if not ok then log('W', 'rubinhoRecorder', tostring(err)) end
end

local function stopNative()
  if attempt then
    local lab = attempt.lab
    attempt = nil
    lab.onExtensionUnloaded()
  end
end


local M = {}
local TIMEOUT = 3 -- real seconds without the recorder
local SETTINGS = '/settings/rubinhoRecorder.json'
local MAX_NAME = 80 -- characters, same limit as the archive
local owner, pending, age
local status, publish = 'offline', false
local editable = {localSave = true, failed = true, discarded = true, offline = true, idle = true, saved = true, cancelled = true, name = true, error = true}
local labels = {
  offline = 'Native recorder ready',
  localSave = 'Lap saved. Open Rubinho to import',
  discarded = 'Attempt discarded',
  failed = 'Recorder error. Check beamng.log',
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
  if not owner and not attempt then publish = sharing() end
  shownDriver = attempt and attempt.driver or driver()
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
  if MPCoreNetwork and MPCoreNetwork.isMPSession() then return message('Single player only') end
  if action ~= 'cancel' then
    if (getCurrentLevelIdentifier() or ''):lower() ~= 'gheo_interlagos' or not getPlayerVehicle(0) then
      return message('Load Gheo Interlagos and choose a car')
    end
    if simTimeAuthority.getPause() then return message('Unpause first') end
    if action == 'record' and pending then return end
  end
  if not owner then
    if attempt and action == 'record' then return end
    stopNative()
    if action == 'cancel' then
      status = 'cancelled'
    else
      local ok, err = pcall(startNative, cleanName(driver()) or '')
      if not ok then log('E', 'rubinhoRecorder', tostring(err)) end
      status = ok and 'ready' or 'failed'
      publish = ok and attempt.publish or false
    end
    refresh()
    return message(labels[status])
  end
  pending = {action = action, vehicle = be:getPlayerVehicleID(0)}
end

-- Only one companion can consume controls. Expire unclaimed presses on disconnect.
local function poll(id, nextStatus, sharing)
  if attempt then return {driver = attempt.driver, native = true} end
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
  stopNative()
  owner, pending, age = nil, nil, nil
  status, publish = 'offline', false
  refresh()
end

local function tickNative(dtReal, dtSim)
  local a = attempt
  if (MPCoreNetwork and MPCoreNetwork.isMPSession()) or
      (getCurrentLevelIdentifier() or ''):lower() ~= 'gheo_interlagos' then
    return 'discarded'
  end
  a.lab.onUpdate(dtReal, dtSim)
  local state = a.lab.state()
  if state.status == 'finished' then
    finishNative(a, state)
    return 'localSave'
  end
  if state.status ~= 'running' or state.t > MAX_TIME then return 'discarded' end
  return state.cuts[1] and 'timing' or 'ready'
end

local function onUpdate(dtReal, dtSim)
  if attempt then
    local ok, nextStatus = pcall(tickNative, dtReal, dtSim)
    if not ok then
      log('E', 'rubinhoRecorder', tostring(nextStatus))
      nextStatus = 'failed'
    end
    if status ~= nextStatus then
      status = nextStatus
      if editable[status] then stopNative() end
      refresh()
      message(labels[status])
    end
    return
  end
  if not owner then return end
  age = age + dtReal
  if age > TIMEOUT then disconnect() end
end

M.accept = function(id, ...)
  if attempt and attempt.id == id then attempt.lab.accept(...) end
end
M.onVehicleResetted = function(id)
  if attempt then attempt.lab.onVehicleResetted(id) end
end
M.onVehicleSwitched = function(...)
  if attempt then attempt.lab.onVehicleSwitched(...) end
end
M.onExtensionUnloaded = stopNative
M.isRecording = function() return attempt ~= nil end
M.command = command
M.setDriver = setDriver
M.refresh = refresh
M.poll = poll
M.onUpdate = onUpdate
M.onClientEndMission = disconnect
return M
