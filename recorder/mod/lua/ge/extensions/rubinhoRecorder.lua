-- The installer prepends the shared lab, GP calibration, setup and render helpers.
local DIR = '/settings/rubinho/laps/'
local SHARE = '/settings/rubinho/publish.json'
local MAX_TIME = 1800 -- simulation seconds, bound unattended trace memory
local COURSE_POLL = 1 -- real seconds between idle layout checks
local attempt
local continuous = false
local detail, shownCourse, shownProblem
local courseAge = 0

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

local function newId()
  local now = os.date('%Y%m%d_%H%M%S')
  FS:directoryCreate(DIR, true)
  local id
  repeat
    id = now .. string.format('_%06d', math.random(0, 999999))
  until not FS:fileExists(DIR .. id .. '.json')
  return id
end

local function armNative(a)
  local course, gate = a.course, a.course.gate
  a.lab = newLab()
  a.saved, a.since = 0, 0
  a.lab.setHumanGate(gate.x, gate.y, gate.z, gate.dir.x, gate.dir.y, course.length, course.halfWidth)
  local options = {id = a.id, checkpoints = course.checkpoints, radius = course.radius,
    invalid = function(frame) return courseRules.invalid(course, frame) end}
  assert(a.lab.arm(continuous and 0 or 1, nil, options) == 'ok')
end

local function prepareNative(a, car)
  local ok, err = pcall(saveSetup, a, car)
  if not ok then log('W', 'rubinhoRecorder', tostring(err)) end
  armNative(a)
end

local function startNative(driver, course, place)
  local car = getPlayerVehicle(0)
  local a = {id = newId(), vehicle = car:getID(), model = car:getJBeamFilename(),
    course = course, driver = driver, publish = sharing(), count = 0}
  a.key = a.id
  if place then
    local p = course.shortStart
    a.pos, a.dir = vec3(p.x, p.y, p.z), vec3(p.dir.x, p.dir.y, 0)
    a.dir:normalize()
    a.settle = nativeSpec.spawn.settle
    -- Let the placement reset finish before subscribing to lap samples.
    spawn.safeTeleport(car, vec3(a.pos), quatFromDir(a.dir), false, nil, false)
  else
    prepareNative(a, car)
  end
  attempt = a
end

local function settleNative(a, dtReal)
  local car = getPlayerVehicle(0)
  if a.switched or not car or car:getID() ~= a.vehicle or car:getJBeamFilename() ~= a.model then
    return 'Car changed'
  end
  if simTimeAuthority.getPause() then return end
  a.settle = a.settle - dtReal
  if a.settle > 0 then return end
  local limits = nativeSpec.spawn
  if car:getVelocity():length() > limits.speed then return 'Hold the brake and retry' end
  if car:getPosition():distance(a.pos) > limits.tolerance then return 'Outside start area' end
  if car:getDirectionVector():dot(a.dir) < limits.dot then return 'Unexpected heading' end
  prepareNative(a, car)
end

local function finishNative(a, state)
  local n, course = a.saved + 1, a.course
  local first, last = state.cuts[n], state.cuts[n+1]
  local trace = a.lab.readTrace(first, last-first+1)
  -- The next lap owns the unmodified crossing, including its time and orientation.
  local boundary = {}
  for k, v in pairs(trace[#trace]) do boundary[k] = v end
  trace[#trace] = boundary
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
    schema = nativeSpec.schema, source = 'human', run_id = 'human_native_' .. a.key, lap = a.count + 1,
    vehicle = a.model, configuration = a.configuration, game = beamng_version,
    level = course.level, layout = course.layout, map_version = course.map_version,
    driver = a.driver, transmission = trace[1].transmission,
    clock = 'simulation', start = trace[1].v >= nativeSpec.rolling and 'rolling' or 'standing', units = nativeSpec.units,
    reference = course.reference, gate = course.gate, path = trace,
    track_exit = state.warnings[n],
    info = {time_s = state.laps[n], distance_m = length, top_speed_kmh = peak * 3.6, points = #trace}
  }
  local base = DIR .. a.key
  if a.setup then
    lap.vehicle_config_path = a.setup.path
    lap.vehicle_config_sha256 = a.setup.hash
    lap.vehicle_config_effective_tuning = a.setup.tuning
    pcall(jsonWriteFile, base .. '.setup', a.setup, false, nil, true)
  end
  if a.publish then pcall(jsonWriteFile, base .. '.publish', {enabled = true}, false, nil, true) end
  assert(jsonWriteFile(base .. '.json', lap, false, nil, true), 'Could not save lap')
  local ok, err = pcall(photograph, a.vehicle, a.key, course.gate)
  if not ok then log('W', 'rubinhoRecorder', tostring(err)) end
  a.saved, a.count, a.since = n, a.count + 1, state.t
  if continuous then
    a.lab.discardBefore(last)
    a.key = newId()
  end
end

local function saveCompleted(a, state)
  while a.saved < #state.laps do finishNative(a, state) end
end

-- The timer belongs to the discarded lab. Keep the reason visible in its place
-- while the replacement lab waits for a new forward crossing, even without the app.
local function discardNotice(a, reason)
  if a.notice == reason then return end
  a.notice = reason
  if not reason then
    be:executeJS("document.getElementById('rubinho-discard')?.remove()")
    return
  end
  local title = reason == 'Track exit' and 'TRACK LIMITS EXCEEDED' or reason:upper()
  be:executeJS([[
    (() => {
      let notice = document.getElementById('rubinho-discard');
      if (!notice) {
        notice = document.createElement('div');
        notice.id = 'rubinho-discard';
        notice.style.cssText = 'position:fixed;top:2%;left:50%;transform:translateX(-50%);' +
          'z-index:10000;pointer-events:none;background:#ffda25;color:#151515;' +
          'font:bold min(2.2vw,24px)/1.4 Arial,sans-serif;padding:7px 14px;border-radius:6px;white-space:nowrap';
        document.body.appendChild(notice);
      }
      notice.textContent = ]] .. string.format('%q', title) .. [[;
    })()
  ]])
end

local function stopNative()
  if attempt then
    discardNotice(attempt)
    local lab = attempt.lab
    attempt = nil
    if lab then lab.onExtensionUnloaded() end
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
  timing = 'Recording lap',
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
continuous = type(saved) == 'table' and saved.continuous == true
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
  if not attempt and (not owner or continuous) then publish = sharing() end
  shownDriver = attempt and attempt.driver or driver()
  local course, problem, choices = courseRules.current()
  shownCourse, shownProblem = course, problem
  local label = continuous and (status == 'idle' or status == 'offline')
      and 'Stop and hold the brake' or labels[status]
  guihooks.trigger('RubinhoStatus', {
    status = status, label = problem or detail or label, publish = publish,
    saved = continuous and attempt and attempt.count or nil,
    course = course and course.label, choices = choices, continuous = continuous,
    driver = shownDriver, custom = custom ~= '', editable = editable[status] == true
  })
end

local function setDriver(value)
  if not editable[status] or pending then return 'Finish the attempt first' end
  local name = cleanName(value)
  if not name then return 'Use up to 80 printable characters' end
  if not jsonWriteFile(SETTINGS, {driver = name, continuous = continuous}, false, nil, true) then
    return 'Could not save driver name'
  end
  custom = name
  refresh()
  return 'ok'
end

local function setContinuous(enabled)
  if not editable[status] or pending or attempt then return 'Finish the attempt first' end
  if not jsonWriteFile(SETTINGS, {driver = custom, continuous = enabled == true}, false, nil, true) then
    return 'Could not save preference'
  end
  continuous = enabled == true
  refresh()
  return 'ok'
end

local function message(label)
  ui_message('Rubinho: ' .. label, 4, 'rubinhoRecorder')
end

local function command(action)
  if action ~= 'record' and action ~= 'restart' and action ~= 'cancel' then return end
  if MPCoreNetwork and MPCoreNetwork.isMPSession() then return message('Single player only') end
  local course, problem = courseRules.current()
  local native = not owner or attempt or (continuous and editable[status])
  local place = continuous or action == 'restart'
  if action ~= 'cancel' then
    if not course then refresh(); return message(problem) end
    local car = getPlayerVehicle(0)
    if not car then return message('Choose a car') end
    if simTimeAuthority.getPause() then return message('Unpause first') end
    if action == 'record' and (pending or attempt) then return end
    if native and place then
      if attempt then
        if not attempt.lab then return end
        if attempt.vehicle ~= car:getID() or attempt.course ~= course then return message('Car or track changed') end
      elseif car:getVelocity():length() > nativeSpec.spawn.speed then
        return message('Stop the car first')
      end
    end
  end
  detail = nil
  if native then
    owner, pending, age = nil, nil, nil
    -- A finish can arrive from the vehicle VM just before Stop or Restart.
    if attempt and attempt.lab and continuous then
      local ok, err = pcall(saveCompleted, attempt, attempt.lab.state())
      if not ok then
        log('E', 'rubinhoRecorder', tostring(err))
        stopNative()
        status = 'failed'
        refresh()
        return message(labels[status])
      end
    end
    stopNative()
    if action == 'cancel' then
      status = 'cancelled'
      if continuous then detail = 'Recording stopped' end
    else
      local ok, err = pcall(startNative, cleanName(driver()) or '', course, place)
      if not ok then log('E', 'rubinhoRecorder', tostring(err)) end
      status = ok and (place and 'positioning' or 'ready') or 'failed'
      publish = ok and attempt.publish or false
    end
    refresh()
    return message(detail or labels[status])
  end
  pending = {action = action, vehicle = be:getPlayerVehicleID(0)}
end

-- Only one companion can consume controls. Expire unclaimed presses on disconnect.
local function poll(id, nextStatus, sharing)
  if attempt then
    return {driver = attempt.driver, native = true, level = attempt.course.level, layout = attempt.course.layout}
  end
  if owner and owner ~= id then return {} end
  owner, age = id, 0
  if continuous then sharing = publish end
  local currentDriver = driver()
  if nextStatus ~= status or sharing ~= publish or shownDriver ~= currentDriver then
    local previous = status
    detail = nil
    status, publish = nextStatus, sharing
    refresh()
    if previous ~= status and status ~= 'idle' and status ~= 'busy' then message(labels[status]) end
  end
  local result = pending or {}
  pending = nil
  result.driver = currentDriver
  local course, problem = courseRules.current()
  if course then result.level, result.layout = course.level, course.layout end
  result.problem = problem
  return result
end

local function disconnect()
  stopNative()
  owner, pending, age = nil, nil, nil
  status, publish = 'offline', false
  detail = nil
  refresh()
end

local function tickNative(dtReal, dtSim)
  local a = attempt
  if (MPCoreNetwork and MPCoreNetwork.isMPSession()) or courseRules.current() ~= a.course then
    detail = 'Track or layout changed'
    return 'discarded'
  end
  if not a.lab then
    detail = settleNative(a, dtReal)
    if detail then return 'discarded' end
    return a.lab and 'ready' or 'positioning'
  end
  a.lab.onUpdate(dtReal, dtSim)
  local state = a.lab.state()
  if #state.laps > a.saved then
    saveCompleted(a, state)
    if not continuous then return 'localSave' end
    refresh()
    local suffix = state.warnings[a.saved] and ' · Track limits' or ''
    message('Lap ' .. a.count .. ' saved' .. suffix)
  end
  if state.status ~= 'running' or state.t - a.since > MAX_TIME then
    detail = state.status == 'running' and 'Attempt timed out' or state.status
    if continuous and state.status ~= 'car changed' and state.status ~= 'no samples'
        and getPlayerVehicle(0) and be:getPlayerVehicleID(0) == a.vehicle then
      a.lab.onExtensionUnloaded()
      a.id = newId()
      armNative(a)
      discardNotice(a, detail)
      detail = detail .. ' · Cross again'
      return 'ready'
    end
    return 'discarded'
  end
  if state.cuts[1] and detail then
    discardNotice(a)
    detail = nil
  end
  return state.cuts[1] and 'timing' or 'ready'
end

local function onUpdate(dtReal, dtSim)
  if attempt then
    local oldDetail = detail
    local ok, nextStatus = pcall(tickNative, dtReal, dtSim)
    if not ok then
      log('E', 'rubinhoRecorder', tostring(nextStatus))
      nextStatus = 'failed'
    end
    if status ~= nextStatus or detail ~= oldDetail then
      status = nextStatus
      if editable[status] then stopNative() end
      refresh()
      message(detail or labels[status])
    end
    return
  end
  courseAge = courseAge + dtReal
  if courseAge >= COURSE_POLL then
    courseAge = 0
    local course, problem = courseRules.current()
    if shownCourse ~= course or shownProblem ~= problem
        or (continuous and sharing() ~= publish) then refresh() end
  end
  if not owner then return end
  age = age + dtReal
  if age > TIMEOUT then disconnect() end
end

M.accept = function(id, ...)
  if attempt and attempt.lab and attempt.id == id then attempt.lab.accept(...) end
end
M.onVehicleResetted = function(id)
  if attempt and attempt.lab then attempt.lab.onVehicleResetted(id) end
end
M.onVehicleSwitched = function(oldId, newId, player)
  if not attempt then return end
  if attempt.lab then
    attempt.lab.onVehicleSwitched(oldId, newId, player)
  elseif player == 0 and oldId ~= newId then
    attempt.switched = true
  end
end
M.onExtensionUnloaded = stopNative
M.isRecording = function() return attempt ~= nil end
M.state = function()
  local course, problem = courseRules.current()
  return {status = status, reason = problem or detail, continuous = continuous,
    level = course and course.level, layout = course and course.layout,
    saved = attempt and attempt.count, timing = attempt and attempt.lab and attempt.lab.state()}
end
M.command = command
M.chooseLayout = function(layout)
  if not editable[status] or pending or attempt then return 'Finish the attempt first' end
  if not courseRules.choose(layout) then return 'Unsupported layout' end
  refresh()
  return shownProblem or 'ok'
end
M.setDriver = setDriver
M.setContinuous = setContinuous
M.refresh = refresh
M.poll = poll
M.onUpdate = onUpdate
M.onClientEndMission = function()
  disconnect()
  courseRules.reset()
end
return M
