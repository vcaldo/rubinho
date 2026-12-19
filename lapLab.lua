-- lapLab.lua: lap lab for the BeamNG AI (GE extension)
-- Install to: <user folder>/lua/ge/extensions/lapLab.lua
-- Load:       extensions.load('lapLab')
--
-- What it does:
--   * builds the lap route from the track's waypoints and draws it on screen
--   * places the car before the finish line
--   * starts the AI (ai.driveUsingPath) with the parameters you pass
--   * times each lap (simulation time) and records the car's trajectory

local M = {}

-- Full lap of Hirochi Raceway (quickrace/fullcircuit1.json)
local WAYPOINTS = {'hr_start', 'quickrace_wp1', 'quickrace_wp2', 'quickrace_wp3', 'quickrace_wp4', 'hr_start'}
local GATE_HALF_WIDTH = 17.5   -- m, half the finish line across a recorded lap (there is no road node to take it from)
local MIN_LAP_FRACTION = 0.5   -- a crossing before this part of the lap is driven is the car leaving the line, not a lap

local route = {}        -- route points (vec3)
local routeLen = 0
local showRoute = true
local gate              -- finish line: {pos, normal, halfWidth}

local run = nil         -- state of the current run
local results = {}      -- history of runs

local green  = ColorF(0.1, 1, 0.2, 1)
local yellow = ColorF(1, 0.85, 0, 1)
local blue   = ColorF(0.2, 0.6, 1, 1)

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

-- Route from an explicit list of node names, for tracks without known waypoints: ai_lap.py derives the list
-- from a recorded lap. Must be a loop (first node == last node). The finish line sits on the first node.
-- Returns the number of points and the length in m, or nil and the reason.
local function setRoute(names)
  local nodes = map.getMap().nodes
  if type(names) ~= 'table' or #names < 3 or names[1] ~= names[#names] then
    return nil, 'the route must be a loop: at least 3 nodes, first == last'
  end
  for _, name in ipairs(names) do
    if not nodes[name] then return nil, 'unknown node ' .. tostring(name) end
  end
  routeNodes, scriptPoints = names, nil
  route, routeLen = {}, 0
  for i, name in ipairs(names) do route[i] = vec3(nodes[name].pos) end
  for i = 1, #route - 1 do routeLen = routeLen + route[i]:distance(route[i + 1]) end
  -- line across the road, halfway between the directions in and out, so a bend at the node does not skew it
  local out = (route[2] - route[1]):z0(); out:normalize()
  local into = (route[1] - route[#route - 1]):z0(); into:normalize()
  local dir = out + into; dir:normalize()
  gate = {pos = vec3(route[1]), normal = dir, halfWidth = math.max(nodes[names[1]].radius * 2.5, 8)}
  return #route, routeLen
end

-- Route from recorded points, for the AI to drive as given: the recorded line only. The AI chooses its own speeds,
-- so the points carry none (a v on a point would force the AI to that speed there). points = one lap, in driving
-- order, as {x, y, z}; the first one may also carry dir and up (the car's forward and up directions), which the game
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

-- opts: { laps=2, aggression=0.9, racing=true, label='...', params={turnForceCoef=4, ...} }
-- laps = number of laps timed. The car starts behind the line, so lap 1 begins almost from standstill and
-- every later lap is a rolling lap. The AI is given one lap more than that (see noOfLaps below); when the
-- last timed lap ends the run is 'finished' but the AI is still driving: call stop('stop') to brake the car.
local function start(opts)
  opts = opts or {}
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
    -- the AI loops a script whose last point is its first one. The game puts the car on the first point itself,
    -- standing still, so lap 1 is a standing start
    local script = {}
    for i, point in ipairs(scriptPoints) do script[i] = point end
    local first = scriptPoints[1]
    script[#script + 1] = {x = first.x, y = first.y, z = first.z}
    args.script = script
  -- explicit node-by-node route (no U-turns) or, if requested, only the checkpoints (the game's default behavior)
  elseif routeNodes and not opts.useCheckpoints then args.path = routeNodes else args.wpTargetList = WAYPOINTS end
  for k, v in pairs(opts.params or {}) do args[k] = v end

  veh:queueLuaCommand('ai.setRacing(' .. tostring(opts.racing == true) .. ')')
  if opts.params then veh:queueLuaCommand('ai.setParameters(' .. serialize(opts.params) .. ')') end
  veh:queueLuaCommand('ai.driveUsingPath(' .. serialize(args) .. ')')
  if args.script then
    -- driveUsingPath{script=...} sets the AI mode without going through the game's setMode, which is what puts the
    -- gearbox in 'arcade' (automatic shifting) for every other route. Without this a manual car stays in the gear it
    -- started in. The game restores the saved mode itself when the AI stops.
    veh:queueLuaCommand("if controller.mainController then ai.saveGearboxMode(); controller.mainController.setGearboxMode('arcade') end")
  end

  run = {
    label = opts.label or '', opts = opts, vehId = veh:getID(),
    t = 0, lapStart = scriptPoints and 0 or nil, lapDist = 0, lastSide = nil, laps = {}, maxDamage = 0, maxSpeed = 0,
    trace = {}, traceTimer = 0, status = 'running',
  }
  return 'ok'
end

-- mode: 'disabled' (default) hands the car back at once; 'stop' makes the AI brake to a standstill first
local function stop(mode)
  local veh = getPlayerVehicle(0)
  if veh then veh:queueLuaCommand('ai.setMode("' .. (mode or 'disabled') .. '")') end
  if run and run.status == 'running' then run.status = 'stopped'; results[#results + 1] = run end
  run = nil
  return 'ok'
end

---------------------------------------------------------------- loop
local function onUpdate(dtReal, dtSim)
  if showRoute and #route > 1 then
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
  if not veh then return end

  run.t = run.t + dtSim
  local pos = veh:getPosition()
  local vel = veh:getVelocity():length()
  run.maxSpeed = math.max(run.maxSpeed, vel)
  run.lapDist = run.lapDist + vel * dtSim   -- from speed, not position, so a teleport does not count
  local o = map.objects[run.vehId]
  if o and o.damage then run.maxDamage = math.max(run.maxDamage, o.damage) end

  -- trajectory (10 Hz), drawn in blue
  run.traceTimer = run.traceTimer + dtSim
  if run.traceTimer >= 0.1 then
    run.traceTimer = 0
    run.trace[#run.trace + 1] = {x = pos.x, y = pos.y, z = pos.z, v = vel, t = run.t}
  end
  for i = math.max(1, #run.trace - 600), #run.trace - 1 do
    local a, b = run.trace[i], run.trace[i + 1]
    debugDrawer:drawLine(vec3(a.x, a.y, a.z + 0.6), vec3(b.x, b.y, b.z + 0.6), blue)
  end

  -- crossed the finish line?
  local rel = pos - gate.pos
  local side = rel:dot(gate.normal)
  local lateral = (rel - gate.normal * side):z0():length()
  if run.lastSide and run.lastSide < 0 and side >= 0 and lateral < gate.halfWidth
      and (not run.lapStart or run.lapDist >= MIN_LAP_FRACTION * routeLen) then
    if run.lapStart then
      run.laps[#run.laps + 1] = run.t - run.lapStart
      guihooks.trigger('Message', {ttl = 6, msg = string.format('Lap %d: %.2f s', #run.laps, run.laps[#run.laps]), category = 'lapLab', icon = 'timer'})
      if #run.laps >= (run.opts.laps or 2) then
        -- the last timed lap is done; the AI is still on its extra lap
        run.status = 'finished'
        results[#results + 1] = run
      end
    end
    run.lapStart, run.lapDist = run.t, 0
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
    label = r.label, status = r.status, t = r.t, laps = r.laps,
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

M.onUpdate = onUpdate
M.buildRoute = buildRoute
M.buildRouteNoUturn = buildRouteNoUturn
M.setRoute = setRoute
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
