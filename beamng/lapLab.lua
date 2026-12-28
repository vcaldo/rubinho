-- lapLab.lua: lap lab for the BeamNG AI (GE extension)
-- Install to: <user folder>/lua/ge/extensions/lapLab.lua
-- Load:       extensions.load('lapLab')
--
-- What it does:
--   * builds the lap route from the track's waypoints (a Hirochi preset) or from recorded points (setScript),
--     and draws it on screen
--   * places the car before the finish line
--   * starts the AI (ai.driveUsingPath) with the parameters you pass
--   * times each lap (simulation time) and records the car's trajectory

local M = {}

-- Full lap of Hirochi Raceway (quickrace/fullcircuit1.json)
local WAYPOINTS = {'hr_start', 'quickrace_wp1', 'quickrace_wp2', 'quickrace_wp3', 'quickrace_wp4', 'hr_start'}
local GATE_HALF_WIDTH = 17.5   -- m, half the finish line across a recorded lap (there is no road node to take it from)
local MIN_LAP_FRACTION = 0.5   -- a crossing before this part of the lap is driven is the car leaving the line, not a lap
-- Every run uses this mode, so results do not depend on the player's setting. Changing it changes how runs are measured.
local GEARBOX = 'realistic'
local JUMP_DISTANCE = 8      -- m of unexplained motion between samples
local START_RADIUS = 12      -- m from the script start after the AI places the car
local START_SPEED = 15       -- m/s, reject the placement impulse before a standing start
local START_TIMEOUT = 5      -- simulation s for preparation or a missing callback
local TRACE_PERIOD = 0.02    -- s, target interval for saved samples (also keep every crossing)
local RESULT_HOLD = 5        -- real seconds to read a completed lap
local HUMAN_POLL_LIMIT = 15  -- real seconds before an unattended desktop run is released

local route = {}        -- route points (vec3)
local routeLen = 0
local showRoute = true
local gate              -- finish line: {pos, normal, halfWidth}

local run = nil         -- state of the current run
local results = {}      -- history of runs
local humanPlacement

local green  = ColorF(0.1, 1, 0.2, 1)
local yellow = ColorF(1, 0.85, 0, 1)

---------------------------------------------------------------- lap clock
-- Transient HUD, independent of the saved Freeroam app layout.
local CREATE_CLOCK = [[
  (() => {
    if (document.getElementById('rubinho-clock')) return;
    const clock = document.createElement('div');
    clock.id = 'rubinho-clock';
    clock.style.cssText = 'position:fixed;top:2%;left:50%;transform:translateX(-50%);' +
      'z-index:10000;pointer-events:none;background:rgba(12,15,20,.84);color:white;' +
      'font:bold 32px/1.2 Consolas,monospace;padding:5px 16px;border-radius:6px;white-space:nowrap';
    document.body.appendChild(clock);
    const warning = document.createElement('div');
    warning.id = 'rubinho-track-limits';
    warning.hidden = true;
    warning.textContent = 'TRACK LIMITS EXCEEDED';
    warning.style.cssText = 'position:fixed;top:2%;left:2%;z-index:10000;pointer-events:none;' +
      'background:#ffda25;color:#151515;font:bold min(2.2vw,24px)/1.4 Arial,sans-serif;' +
      'padding:7px 14px;border-radius:6px;letter-spacing:1px';
    document.body.appendChild(warning);
  })();
]]
local displayed, hold = nil, 0
local displayedLap, highlighted = nil, false

local function highlightClock(warning)
  if highlighted == warning then return end
  be:executeJS("document.getElementById('rubinho-track-limits').hidden=" .. tostring(not warning) ..
    ";document.getElementById('rubinho-clock').style.color='" .. (warning and '#ffda25' or 'white') .. "'")
  highlighted = warning
end

local function displayTime(seconds, lap)
  if not seconds then
    if displayed then
      be:executeJS("document.getElementById('rubinho-clock')?.remove();" ..
        "document.getElementById('rubinho-track-limits')?.remove()")
    end
    displayed, displayedLap, highlighted, hold = nil, nil, false, 0
    return
  end
  -- Allow for subtraction noise at half-centiseconds. Replies have ns precision.
  local cs = math.floor(seconds * 100 + 0.5 + 1e-8)
  if cs == displayed and lap == displayedLap then return end
  local value = string.format('%d:%02d.%02d', math.floor(cs / 6000), math.floor(cs / 100) % 60, cs % 100)
  -- A concurrent native finish can remove the overlay before the bench's last frame.
  local update = "if (document.getElementById('rubinho-clock')) " ..
    "document.getElementById('rubinho-clock').textContent='" .. value .. "'"
  be:executeJS((displayed and '' or CREATE_CLOCK) .. update)
  displayed, displayedLap = cs, lap
  highlightClock(run.human and run.warnings[lap] or false)
end

local function warnTrackLimits(token, lap)
  if not run or not run.human or run.opts.startToken ~= token then return end
  if run.status ~= 'running' and run.status ~= 'finished' then return end
  if lap < 1 or lap > #run.cuts then return end
  run.warnings[lap] = true
  if displayedLap == lap then
    highlightClock(true)
  elseif hold > 0 and lap == #run.laps + 1 and run.status == 'running' then
    -- A new exit takes priority over the previous lap's result.
    hold = 0
    displayTime(run.t - run.lapStart, lap)
  end
  return 'ok'
end

local function updateClock(dtReal)
  if run and run.status ~= 'running' and run.status ~= 'finished' then
    displayTime(nil)
    return
  end
  -- The MCP client can stop the car and clear run during the final hold.
  if hold > 0 then
    hold = hold - dtReal
    if hold > 0 then return end
  end
  if run and run.status == 'running' and run.lapStart then
    displayTime(run.t - run.lapStart, #run.laps + 1)
  else
    displayTime(nil)
  end
end

---------------------------------------------------------------- route
local function buildRoute(wps)
  wps = wps or WAYPOINTS
  local m = map.getMap()
  route, routeLen = {}, 0
  for i = 1, #wps - 1 do
    local p = map.getPath(wps[i], wps[i + 1])
    for j = (i == 1 and 1 or 2), #p do
      route[#route + 1] = vec3(m.nodes[p[j]].pos)
    end
  end
  for i = 1, #route - 1 do routeLen = routeLen + route[i]:distance(route[i + 1]) end

  -- finish line at the first waypoint, perpendicular to the route
  local n = m.nodes[wps[1]]
  local dir = (route[2] - route[1]):z0()
  dir:normalize()
  gate = {pos = vec3(n.pos), normal = dir, halfWidth = n.radius * 2.5}
  return #route, routeLen
end

-- Shortest path that does NOT make a U-turn: state = (current node, previous node);
-- forbids turning more than maxTurnDeg at a single node and makes narrow roads cost more.
local function pathNoUturn(from, to, prev, maxTurnDeg, minRadius)
  local nodes = map.getMap().nodes
  local cosMax = math.cos(math.rad(maxTurnDeg or 100))
  local function key(n, p) return n .. '|' .. (p or '') end
  local startKey = key(from, prev)
  local dist, info, open = {[startKey] = 0}, {[startKey] = {node = from, prev = prev}}, {[startKey] = true}
  while true do
    local bestK, bestD
    for k in pairs(open) do
      if not bestD or dist[k] < bestD then bestK, bestD = k, dist[k] end
    end
    if not bestK then return nil end
    open[bestK] = nil
    local u, p = info[bestK].node, info[bestK].prev
    if u == to and bestK ~= startKey then
      local path, k = {}, bestK
      while k do table.insert(path, 1, info[k].node); k = info[k].parentKey end
      return path, bestD
    end
    local nu = nodes[u]
    for v, l in pairs(nu.links) do
      local nv = nodes[v]
      local ok = v ~= p
      if ok and p then
        local a = (nu.pos - nodes[p].pos):z0()
        local b = (nv.pos - nu.pos):z0()
        ok = a:dot(b) >= cosMax * a:length() * b:length()
      end
      if ok then
        local len = nu.pos:distance(nv.pos)
        local cost = len / math.max(l.drivability or 1, 0.1)
        if math.min(nu.radius, nv.radius) < (minRadius or 4.5) then cost = cost * 5 end
        local k2 = key(v, u)
        local d2 = bestD + cost
        if not dist[k2] or d2 < dist[k2] then
          dist[k2] = d2
          info[k2] = {node = v, prev = u, parentKey = bestK}
          open[k2] = true
        end
      end
    end
  end
end

local routeNodes = nil   -- names of the route nodes (for ai.driveUsingPath{path=...})
local scriptPoints = nil -- recorded points the AI drives as given (for ai.driveUsingPath{script=...}); see setScript

local function buildRouteNoUturn(wps, maxTurnDeg, minRadius)
  wps = wps or WAYPOINTS
  local nodes = map.getMap().nodes
  local arrivePrev = nil
  local full
  for pass = 1, 2 do   -- 2nd pass: the start respects the direction in which the previous lap arrived
    full = {wps[1]}
    local prev = arrivePrev
    for i = 1, #wps - 1 do
      local p = pathNoUturn(wps[i], wps[i + 1], prev, maxTurnDeg, minRadius)
      if not p then return nil, 'no path ' .. wps[i] .. ' -> ' .. wps[i + 1] end
      for j = 2, #p do full[#full + 1] = p[j] end
      prev = p[#p - 1]
    end
    arrivePrev = prev
  end
  routeNodes, scriptPoints = full, nil
  route, routeLen = {}, 0
  for i, n in ipairs(full) do route[i] = vec3(nodes[n].pos) end
  for i = 1, #route - 1 do routeLen = routeLen + route[i]:distance(route[i + 1]) end
  local n = nodes[wps[1]]
  local dir = (route[2] - route[1]):z0(); dir:normalize()
  gate = {pos = vec3(n.pos), normal = dir, halfWidth = n.radius * 2.5}
  return #route, routeLen
end

-- Route from recorded points, for the AI to drive as given: the recorded line only. The AI chooses its own speeds,
-- so the points carry none (a v on a point would force the AI to that speed there). points = one lap, in driving
-- order, as {x, y, z} with an optional radiusScale. The first one may carry dir and up, which the game
-- uses to put the car on it. The finish line is across the first
-- point, along its dir. Returns the number of points and the length of the lap in m, or nil and the reason.
local function setScript(points)
  if type(points) ~= 'table' or #points < 3 then return nil, 'a lap needs at least 3 points' end
  scriptPoints, routeNodes = points, nil
  route, routeLen = {}, 0
  for i, p in ipairs(points) do route[i] = vec3(p.x, p.y, p.z) end
  for i = 1, #route - 1 do routeLen = routeLen + route[i]:distance(route[i + 1]) end
  routeLen = routeLen + route[#route]:distance(route[1])   -- the lap closes back on its first point
  local dir
  if points[1].dir then
    dir = vec3(points[1].dir.x, points[1].dir.y, 0)
  else
    local k = 2
    while k < #route and route[1]:distance(route[k]) < 10 do k = k + 1 end
    dir = (route[k] - route[1]):z0()
  end
  dir:normalize()
  gate = {pos = vec3(route[1]), normal = dir, halfWidth = GATE_HALF_WIDTH}
  return #route, routeLen
end

---------------------------------------------------------------- car
-- backDist m before the finish line, measured along the route (a loop, so its end is the line): the car
-- stands on the road and faces along it even where the road bends
local function placeAtStart(backDist)
  local veh = getPlayerVehicle(0)
  if not veh or not gate then return 'no car or route' end
  local pos, dir, left = vec3(gate.pos), gate.normal, backDist or 25
  for i = #route, 2, -1 do
    local a, b = route[i - 1], route[i]
    local len = a:distance(b)
    dir = (b - a):z0(); dir:normalize()
    if left <= len then pos = b - (b - a) * (left / len); break end
    left = left - len
    pos = vec3(a)
  end
  local up = vec3(0, 0, 1)
  local rot = quatFromDir(dir:cross(up):cross(up), up)  -- same convention as ai.lua
  veh:resetBrokenFlexMesh()
  vehicleSetPositionRotation(veh:getID(), pos.x, pos.y, pos.z + 0.5, rot.x, rot.y, rot.z, rot.w)
  return 'ok'
end

local function driveCommand(args)
  if not (scriptPoints and scriptPoints[1].radiusScale) then
    return 'ai.driveUsingPath(' .. serialize(args) .. ')'
  end
  -- The vehicle VM knows the default radius. The loop reuses point 1 and ignores the closing duplicate.
  return 'local args = ' .. serialize(args) .. '\n' .. [[
    local width = obj:getInitialWidth()
    for _, point in ipairs(args.script) do
      if point.radiusScale then
        point.r = width * point.radiusScale
        point.radiusScale = nil
      end
    end
    ai.driveUsingPath(args)
  ]]
end

local function begin(veh, opts, human)
  displayTime(nil)
  run = {
    label = opts.label or '', opts = opts, vehId = veh:getID(), human = human,
    t = 0, lapDist = 0, laps = {}, maxDamage = 0, maxSpeed = 0,
    trace = {}, offset = 0, cuts = {}, warnings = {}, status = 'running', placing = not human and scriptPoints ~= nil,
  }
  if run.placing then
    run.placement = route[opts.startIndex or 1]
    if not opts.startIndex then run.lapStart = 0 end
  end
  updateClock(0)
  return 'ok'
end

-- Human timing needs a line and distance filter, without an AI route.
local function setHumanGate(x, y, z, dx, dy, length, halfWidth)
  local normal = vec3(dx, dy, 0)
  normal:normalize()
  scriptPoints, routeNodes, route, routeLen = nil, nil, {}, length
  gate = {pos = vec3(x, y, z), normal = normal, halfWidth = halfWidth or GATE_HALF_WIDTH}
  return 'ok'
end

local function arm(laps, token, native)
  local veh = getPlayerVehicle(0)
  if not veh or not gate then return 'no car or route' end
  if token then
    if not humanPlacement or humanPlacement.token ~= token or humanPlacement.id ~= veh:getID() then
      return 'car reset or changed after placement'
    end
    humanPlacement = nil
  end
  return begin(veh, {laps = laps or 1, startToken = token, native = native}, true)
end

---------------------------------------------------------------- launch (vehicle VM)
-- Keep the phase next to the controls. Several sample requests can be in flight
-- when GE first sees a reply, including the one that releases the throttle.
local LAUNCH = [[
  local m = controller.mainController
  ai.saveGearboxMode()
  local previous = input.allowedInputSources.throttle
  input.allowedInputSources.throttle = {lapLab = true}
  input.event('throttle', 0, 'FILTER_AI', nil, nil, nil, 'lapLab')
  local function release()
    input.allowedInputSources.throttle = previous
  end

  local phase, selected = 'placement', false
  local keyBeforeStart, failure
  local upshift, downshift = 0.94, 0.48 -- fractions of redline, leave room for the next ratio
  local function shift(e, box)
    local engine = powertrain.getDevice('mainEngine')
    local gear = box.gearIndex
    if not engine or not engine.maxRPM or not e.rpm then return end
    if gear < 1 or e.isShifting or (e.clutch or 1) > 0.1 then return end
    local revs = e.rpm / engine.maxRPM
    if revs >= upshift and gear < box.maxGearIndex and (e.throttle or 0) > 0 then
      m.shiftToGearIndex(gear + 1)
    elseif revs < downshift and gear > 1 and revs * box.gearRatios[gear - 1] / box.gearRatio < upshift then
      m.shiftToGearIndex(gear - 1)
    end
  end

  local function step(placed, frame, box)
    local e = electrics.values
    local manual = box and box.type == 'manualGearbox'
    local dct = box and box.type == 'dctGearbox'
    local sequential = box and box.type == 'sequentialGearbox'
    local assistedClutch = manual or sequential
    if phase == 'placement' then
      if not placed then return end
      phase = 'mode'
      if not m then return 'missing controller' end
      if not (assistedClutch or dct) then return 'unsupported gearbox' end
      if m.gearboxBehavior ~= requested then
        frame.modeBefore = m.gearboxBehavior
        m.setGearboxMode(requested)
        return
      end
    end
    if m.gearboxBehavior ~= requested then return 'gearbox changed' end
    if phase == 'driving' then
      if assistedClutch or dct then
        if e.engineRunning ~= 1 then return 'engine stopped' end
        if assistedClutch then shift(e, box) end
      end
      return
    end
    if assistedClutch or dct then
      if assistedClutch and not settings.getValue('autoClutch', true, playerInfo.persona) then
        return manual and 'manual requires clutch assist' or 'sequential requires clutch assist'
      end
      -- engineRunning excludes cranking. RPM and the key alone can be stale during reset.
      if e.engineRunning ~= 1 or (e.rpm or 0) <= 0 or e.ignitionLevel ~= 2 then
        if selected then return 'engine stopped during engagement' end
        phase = 'ignition'
        if not keyBeforeStart and e.ignitionLevel ~= 3 then
          keyBeforeStart = e.ignitionLevel
          electrics.setIgnitionLevel(3)
        end
        return
      end
      phase = 'engagement'
      if not selected then
        selected = true
        if dct or box.gearIndex ~= 1 then
          m.shiftToGearIndex(dct and 2 or 1) -- D on the DCT H-shifter
          return
        end
      end
      if sequential and box.gearIndex ~= 1 and not e.isShifting then
        m.shiftToGearIndex(1) -- the controller permits one step at a time
        return
      end
      if e.gearIndex ~= 1 or e.isShifting then return end
      if dct and e.gear ~= 'D' then return end
      if assistedClutch and (box.gearIndex ~= 1 or (e.clutch or 0) < 0.9) then return end
    end
    release()
    phase = 'driving'
  end

  rubinhoLaunch = {
    update = function(placed, frame, box)
      failure = failure or step(placed, frame, box)
      frame.failure, frame.phase = failure, phase
    end,
    cancel = function()
      if phase ~= 'driving' then
        if keyBeforeStart and electrics.values.ignitionLevel == 3 then electrics.setIgnitionLevel(keyBeforeStart) end
        release()
      end
    end
  }
]]

-- opts: { laps=2, aggression=0.9, racing=true, label='...', params={turnForceCoef=4, ...} }
-- startIndex rotates only the AI loop. The original gate still opens and closes rolling laps.
local function start(opts)
  opts = opts or {}
  if run then return 'stop the previous run first' end
  local veh = getPlayerVehicle(0)
  if not veh then return 'no car' end
  if #route == 0 then buildRouteNoUturn() end

  local args = {
    -- one lap more than timed: the AI brakes to a stop at the end of its route, and the last timed lap
    -- has to end at racing speed
    noOfLaps = (opts.laps or 2) + 1,
    aggression = opts.aggression or 0.3,
    avoidCars = 'off',
  }
  if scriptPoints then
    local script = {}
    local index = opts.startIndex or 1
    if opts.startIndex then
      if index < 2 or index > #route or index % 1 ~= 0 then return 'invalid start index' end
      -- A fraction of the first loop precedes timing. Leave at least one full loop after timing.
      args.noOfLaps = args.noOfLaps + 1
    end
    for i = 1, #scriptPoints do
      local p = scriptPoints[(index + i - 2) % #scriptPoints + 1]
      script[i] = {x = p.x, y = p.y, z = p.z, radiusScale = p.radiusScale}
    end
    local first = script[1]
    if opts.startIndex then
      local dir = route[index % #route + 1] - route[index - 1]
      if dir:z0():length() == 0 then return 'invalid start direction' end
      dir:normalize()
      local up = dir:cross(vec3(0, 0, 1)):cross(dir)
      up:normalize()
      first.dir = {x = dir.x, y = dir.y, z = dir.z}
      first.up = {x = up.x, y = up.y, z = up.z}
    else
      first.dir, first.up = scriptPoints[1].dir, scriptPoints[1].up
    end
    script[#script + 1] = {x = first.x, y = first.y, z = first.z}
    args.script = script
  -- explicit node-by-node route (no U-turns) or, if requested, only the checkpoints (the game's default behavior)
  elseif routeNodes and not opts.useCheckpoints then args.path = routeNodes else args.wpTargetList = WAYPOINTS end
  for k, v in pairs(opts.params or {}) do args[k] = v end

  veh:queueLuaCommand("local requested = '" .. GEARBOX .. "'\n" .. LAUNCH)
  veh:queueLuaCommand('ai.setRacing(' .. tostring(opts.racing == true) .. ')')
  if opts.params then veh:queueLuaCommand('ai.setParameters(' .. serialize(opts.params) .. ')') end
  veh:queueLuaCommand(driveCommand(args))
  return begin(veh, opts, false)
end

-- mode: 'disabled' (default) hands the car back at once; 'stop' makes the AI brake to a standstill first
local function stop(mode)
  if run and run.status ~= 'finished' then displayTime(nil) end
  showRoute = false
  local veh = run and getObjectByID(run.vehId)
  if veh and not run.human then
    -- stop restores the saved mode once stationary. During preparation disable immediately.
    local park = mode == 'stop' and run.phase ~= 'driving'
    local command = park and 'disabled' or mode or 'disabled'
    veh:queueLuaCommand("if rubinhoLaunch then rubinhoLaunch.cancel(); rubinhoLaunch = nil end\n" ..
      "ai.setMode(" .. string.format("%q", command) .. ")")
    -- Disabling the AI clears its parking brake input, even during cranking.
    if park then veh:queueLuaCommand("input.event('parkingbrake', 1, 'FILTER_AI', nil, nil, nil, 'ai')") end
  end
  -- Keep failures available to the journal after cleanup, including pre-gate damage and exits.
  if run and run.status ~= 'finished' then
    if run.status == 'running' then run.status = 'stopped' end
    results[#results + 1] = run
  end
  run = nil
  return 'ok'
end

---------------------------------------------------------------- loop
-- Sample everything in the same vehicle VM call. The reply can arrive in a later GE
-- frame, so tag it with the original simulation clock, never its arrival time.
local SAMPLE = [[
  local controller = controller.mainController
  local gearbox = powertrain.getDevice('gearbox')
  local p, d, u = obj:getPosition(), obj:getDirectionVector(), obj:getDirectionVectorUp()
  local function xyz(a) return {x = a.x, y = a.y, z = a.z} end
  local function finite(n)
    if type(n) == 'number' and n > -math.huge and n < math.huge then return n end
  end
  local frame = xyz(p)
  frame.v = obj:getVelocity():length()
  frame.dir, frame.up = xyz(d), xyz(u)
  local e = electrics.values
  local function axis(n, low)
    if finite(n) then return math.max(low, math.min(1, n)) end
  end
  local function active(has, value)
    if has == false or has == 0 then return end
    if value == true or value == 1 then return 1 end
    if value == false or value == 0 then return 0 end
  end
  local function g(n)
    if finite(n) then return -n / 9.80665 end
  end
  frame.transmission = gearbox and gearbox.type
  frame.rpm, frame.gear = finite(e.rpm), finite(e.gearIndex)
  for _, name in ipairs({'throttle', 'brake', 'clutch', 'parkingbrake'}) do
    frame[name] = axis(e[name], 0)
  end
  frame.steeringApplied = axis(e.steering_input, -1)
  -- Electrics also initializes steering to zero on vehicles without a steering hydro.
  for _, h in pairs(hydros and hydros.hydros or {}) do
    if h.inputSource == 'steering_input' and finite(e.steering) then
      frame.steeringDeg = -e.steering -- match the input sign, positive right
      break
    end
  end
  frame.absActive = active(e.hasABS, e.absActive)
  frame.tcsActive = active(e.hasTCS, e.tcsActive)
  if obj.getRollPitchYawAngularVelocity then
    local _, _, yaw = obj:getRollPitchYawAngularVelocity()
    frame.yawRate = finite(yaw)
  end
  -- BeamNG's smoothed vehicle axes in m/s?. Z includes gravity.
  if sensors then
    frame.gLong, frame.gLat, frame.gVert = g(sensors.gy2), g(sensors.gx2), g(sensors.gz2)
  end
  if placed == nil then
    -- Keep accepted driver events before smoothing and assists.
    local state = input and input.state or {}
    for _, name in ipairs({'throttle', 'brake', 'clutch', 'parkingbrake', 'steering'}) do
      frame[name .. 'Input'] = axis(state[name] and state[name].val, name == 'steering' and -1 or 0)
    end
  else
    frame.selector = e.gear
    frame.ignition, frame.engineRunning = finite(e.ignitionLevel), finite(e.engineRunning)
    if rubinhoLaunch then
      rubinhoLaunch.update(placed, frame, gearbox)
    else
      frame.failure = 'missing launch controller'
    end
  end
  frame.gearbox = controller and controller.gearboxBehavior
  frame.wheels = {}
  local right = d:cross(u)
  local materials = particles.getMaterialsParticlesTable()
  for _, w in pairs(wheels.wheels) do
    local first, second = obj:getNodePosition(w.node1), obj:getNodePosition(w.node2)
    local wheel = xyz(p + (first + second) * 0.5)
    local axle = second - first
    local across, along = axle:dot(right), axle:dot(d)
    -- Orient the axle to the right, independent of node order. The wheel heads perpendicular to it.
    if not w.isBroken and finite(across) and finite(along) and across ~= 0 then
      wheel.steerDeg = math.deg(math.atan(-along / across))
    end
    wheel.width = finite(w.tireWidth)
    local a, b = finite(w.contactMaterialID1), finite(w.contactMaterialID2)
    if a and b then wheel.ids = {a, b} end
    wheel.load = finite(w.downForceRaw)
    wheel.wheelSpeed = finite(w.wheelSpeed)
    if a == 4 then a, b = b, a end
    if b == 4 and w.hasTire and not w.isBroken and wheel.load and wheel.load > 0 and materials[a] then
      wheel.surface = materials[a].name
    end
    frame.wheels[w.name] = wheel
  end
  obj:queueGameEngineLua(receiver ..
    obj:getID() .. ',' .. stamp .. ',' .. serialize(frame) .. ') end')
]]

local function updateRun(dtSim)
  if showRoute then
    for i = 1, #route - 1 do
      debugDrawer:drawLine(route[i] + vec3(0, 0, 0.4), route[i + 1] + vec3(0, 0, 0.4), green)
    end
    if gate then
      local side = gate.normal:cross(vec3(0, 0, 1)) * gate.halfWidth
      debugDrawer:drawLine(gate.pos - side + vec3(0, 0, 0.5), gate.pos + side + vec3(0, 0, 0.5), yellow)
    end
  end

  if not run or run.status ~= 'running' then return end
  local veh = getObjectByID(run.vehId)
  if not veh or not getPlayerVehicle(0) or veh:getID() ~= getPlayerVehicle(0):getID() then run.status = 'car changed'; return end
  if dtSim <= 0 then return end
  run.t = run.t + dtSim
  if run.t - (run.lastReply or 0) > START_TIMEOUT then run.status = 'no samples'; return end
  if not run.human and not run.released and run.t > START_TIMEOUT then
    run.status = run.placing and 'placement failed' or 'preparation timeout'
    return
  end
  local o = map.objects[run.vehId]
  if o and o.damage then run.maxDamage = math.max(run.maxDamage, o.damage) end
  local placed = run.human and 'nil' or tostring(not run.placing)
  local receiver = 'if extensions.lapLab then extensions.lapLab.accept('
  if run.opts.native then
    -- Late replies from a cancelled attempt must never enter a new one.
    receiver = string.format('if extensions.rubinhoRecorder then extensions.rubinhoRecorder.accept(%q,',
      run.opts.native.id)
  end
  veh:queueLuaCommand(string.format("local stamp, placed, receiver = '%.9f', %s, %q\n",
    run.t, placed, receiver) .. SAMPLE)
end

local function onUpdate(dtReal, dtSim)
  if run and run.human and run.opts.startToken and run.status == 'running' then
    -- Release an abandoned desktop recording even when simulation is paused.
    run.sincePoll = (run.sincePoll or 0) + dtReal
    if run.sincePoll > HUMAN_POLL_LIMIT then stop() end
  end
  updateRun(dtSim)
  updateClock(dtReal)
end

local function accept(id, t, frame)
  if not run or run.status ~= 'running' or id ~= run.vehId or t <= (run.lastReply or 0) then return end
  run.lastReply, run.gearbox = t, frame.gearbox
  local pos, vel = vec3(frame.x, frame.y, frame.z), frame.v
  if not run.human then
    run.phase = frame.phase
    run.car = {gear = frame.gear, selector = frame.selector, ignition = frame.ignition, rpm = frame.rpm,
      engineRunning = frame.engineRunning, throttle = frame.throttle, brake = frame.brake, clutch = frame.clutch, v = vel}
    if frame.modeBefore then run.modeChange = {t = t, from = frame.modeBefore, to = frame.gearbox} end
    if frame.failure then run.status = frame.failure; return end
    if run.phase == 'driving' and not run.released then run.released = t end
  end
  if run.placing then
    -- A car already near the gate can satisfy both limits before the queued reset.
    if not run.resetAt or t <= run.resetAt then return end
    if pos:distance(run.placement) > START_RADIUS or vel > START_SPEED then return end
    run.placing = false
  end
  -- Queued frames can still predate the post-reset mode check.
  if run.phase == 'placement' then return end
  local dt = t - (run.lastTime or 0)
  if not run.human and run.gearbox ~= GEARBOX then run.status = 'gearbox changed'; return end
  if run.lastPos and pos:distance(run.lastPos) > JUMP_DISTANCE + 2 * run.lastSpeed * dt then
    run.status = 'teleport'
    return
  end
  run.lastPos, run.lastTime, run.lastSpeed = pos, t, vel
  if run.lapStart or not run.human then run.maxSpeed = math.max(run.maxSpeed, vel) end
  if run.lapStart then run.lapDist = run.lapDist + vel * dt end

  -- crossed the finish line?
  local rel = pos - gate.pos
  local side = rel:dot(gate.normal)
  local lateral = (rel - gate.normal * side):z0():length()
  local crossed = run.lastSide and run.lastSide < 0 and side >= 0 and lateral < gate.halfWidth
      and (not run.lapStart or run.lapDist >= MIN_LAP_FRACTION * routeLen)
  local native = run.opts.native
  if native and run.lapStart then
    local nextIndex = run.nextCheckpoint or 1
    local point = native.checkpoints[nextIndex]
    if point and (pos.x - point[1])^2 + (pos.y - point[2])^2 < native.radius^2 then
      run.nextCheckpoint = nextIndex + 1
    elseif point then
      for i = nextIndex + 1, #native.checkpoints do
        local later = native.checkpoints[i]
        if (pos.x - later[1])^2 + (pos.y - later[2])^2 < native.radius^2 then
          run.status = 'Checkpoint out of order'
          return
        end
      end
    end
    if lateral < gate.halfWidth and (run.lastSide >= 0) ~= (side >= 0) then
      if side < 0 or not crossed or point then
        run.status = 'incomplete or reversed lap'
        return
      end
    end
  end
  if crossed or ((run.lapStart or run.opts.startIndex) and t >= (run.nextSample or 0)) then
    if native and native.invalid then
      local reason = native.invalid(frame)
      -- Keep the start gate strict (including pit lane crossings). Only a
      -- timed native Continuous lap can carry an exit through to the finish.
      if reason == 'Track exit' and run.opts.laps == 0 and run.lapStart then
        warnTrackLimits(run.opts.startToken, #run.laps + 1)
      elseif reason then
        run.status = reason
        return
      end
    end
    frame.t = t
    run.trace[#run.trace + 1] = frame
    run.nextSample = math.max(t, (run.nextSample or t) + TRACE_PERIOD)
  end
  if crossed then
    if not run.entry then
      run.entry = {x = frame.x, y = frame.y, z = frame.z, v = vel, t = t, damage = run.maxDamage}
    end
    run.cuts[#run.cuts + 1] = run.offset + #run.trace
    if run.lapStart then
      run.laps[#run.laps + 1] = t - run.lapStart
      if native and run.warnings[#run.laps] then
        -- Do not carry the yellow warning into the next timed lap.
        hold = 0
        displayTime(0, #run.laps + 1)
      else
        displayTime(run.laps[#run.laps], #run.laps)
        hold = RESULT_HOLD
      end
      if run.opts.laps ~= 0 and #run.laps >= (run.opts.laps or 2) then
        -- the last timed lap is done; the AI is still on its extra lap
        run.status = 'finished'
        results[#results + 1] = run
      end
    else
      displayTime(0, 1)
    end
    run.lapStart, run.lapDist, run.nextCheckpoint = t, 0, nil
  end
  run.lastSide = side
end

---------------------------------------------------------------- queries
local function summary(r)
  r = r or run or results[#results]
  if not r then return 'no runs' end
  local laps = {}
  for i, l in ipairs(r.laps) do laps[i] = string.format('%.2f', l) end
  return string.format('[%s] %s | t=%.1fs | laps: %s | top speed=%.0f km/h | damage=%.0f',
    r.label, r.status, r.t, table.concat(laps, ', '), r.maxSpeed * 3.6, r.maxDamage)
end

-- machine-readable snapshot of the current (or last) run, for external drivers such as ai_lap.py
local function state()
  local r = run or results[#results]
  if not r then return nil end
  local veh = getObjectByID(r.vehId)
  return {
    label = r.label, status = r.status, t = r.t, laps = r.laps, gearbox = r.gearbox,
    phase = r.phase, car = r.car, resetAt = r.resetAt, modeChange = r.modeChange, released = r.released,
    cuts = r.cuts, samples = r.offset + #r.trace, lastTime = r.lastTime,
    warnings = r.opts.native and r.warnings or nil,
    shortStart = r.opts.startIndex, startToken = r.opts.startToken, entry = r.entry,
    speed = veh and veh:getVelocity():length() or 0, topSpeed = r.maxSpeed, damage = r.maxDamage,
  }
end

local function history()
  local out = {}
  for i, r in ipairs(results) do out[i] = summary(r) end
  return table.concat(out, '\n')
end

local function saveTrace(path)
  local r = run or results[#results]
  if not r then return 'nothing to save' end
  jsonWriteFile(path or '/lapLab/trace.json', {label = r.label, laps = r.laps, trace = r.trace}, true)
  return 'ok'
end

local function readTrace(first, count)
  local r = run or results[#results]
  local out = {}
  first = first - r.offset
  for i = first, math.min(first + count - 1, #r.trace) do out[#out + 1] = r.trace[i] end
  return out
end

-- Keep absolute sample indices for polling and retain the shared crossing.
local function discardBefore(first)
  if not run or not run.human or first <= run.offset or first > (run.cuts[#run.cuts] or 0) then
    return 'invalid cut'
  end
  local remaining = {}
  for i = first - run.offset, #run.trace do remaining[#remaining + 1] = run.trace[i] end
  run.trace, run.offset = remaining, first - 1
  return 'ok'
end

local function onVehicleResetted(id)
  if humanPlacement and humanPlacement.id == id then humanPlacement = nil end
  if not run or run.status ~= 'running' or run.vehId ~= id then return end
  if run.placing and not run.resetAt then
    run.resetAt = run.t
  else
    run.status = 'reset'
    displayTime(nil)
  end
end

local function onVehicleSwitched(oldId, newId, player)
  if player ~= 0 or oldId == newId then return end
  humanPlacement = nil
  if run and run.human and run.status == 'running' then run.status = 'car changed' end
end

M.onExtensionUnloaded = function()
  if run then stop('stop') end
  displayTime(nil)
end
M.onUpdate = onUpdate
M.onVehicleResetted = onVehicleResetted
M.onVehicleSwitched = onVehicleSwitched
M.setHumanGate = setHumanGate
M.arm = arm
M.warnTrackLimits = warnTrackLimits
M.confirmHumanPlacement = function(token, id)
  humanPlacement = {token = token, id = id}
  return 'ok'
end
M.humanState = function(token)
  if run and run.human and run.opts.startToken == token then
    run.sincePoll = 0
    return state()
  end
end
M.stopHuman = function(token)
  if humanPlacement and humanPlacement.token == token then humanPlacement = nil end
  if run and run.human and run.opts.startToken == token then return stop() end
end
M.discardBefore = discardBefore
M.accept = accept
M.readTrace = readTrace
M.buildRoute = buildRoute
M.buildRouteNoUturn = buildRouteNoUturn
M.setScript = setScript
M.getRouteNodes = function() return routeNodes end
M.placeAtStart = placeAtStart
M.start = start
M.stop = stop
M.summary = summary
M.history = history
M.state = state
M.saveTrace = saveTrace
M.setShowRoute = function(v) showRoute = v end
M.getRoute = function() return route, routeLen end

return M
