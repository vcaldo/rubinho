-- lapRec.lua: automatic lap recorder (BeamNG GE extension)
-- Install to: <user folder>/lua/ge/extensions/lapRec.lua
-- Use:        extensions.load('lapRec'); lapRec.arm()
-- Each time the car crosses the line, the previous lap is saved to /lapLab/laps/

local M = {}

local START_NODE = 'hr_start'   -- finish line of Hirochi Raceway
local MIN_LAP = 1000            -- m: crossing the line before this does not count as a lap
local STEP = 1.0                -- m between recorded points
local DIR = '/lapLab/laps/'

local gate
local armed = false
local st = {}                   -- recording state: cur, last, lastSide, vehId
local saved = {}

local function say(msg)
  guihooks.trigger('Message', {ttl = 8, msg = msg, category = 'lapRec', icon = 'timer'})
  log('I', 'lapRec', msg)
end

local function r3(x) return math.floor(x * 1000 + 0.5) / 1000 end

-- line perpendicular to the straight: the direction comes from the farthest neighbor, which is on the straight itself
local function setupGate()
  local mp = map.getMap()
  local n = mp and mp.nodes and mp.nodes[START_NODE]
  if not n then return false end
  local far, farD
  for name, nd in pairs(mp.nodes) do
    if n.links[name] or (nd.links and nd.links[START_NODE]) then
      local d = nd.pos:distance(n.pos)
      if not farD or d > farD then far, farD = nd, d end
    end
  end
  if not far then return false end
  local normal = (n.pos - far.pos):z0()
  normal:normalize()
  gate = {pos = vec3(n.pos), normal = normal, halfWidth = n.radius * 1.7}
  return true
end

local function saveLap(c)
  local veh = getPlayerVehicle(0)
  FS:directoryCreate(DIR, true)
  local file = string.format('%slap_%s.json', DIR, os.date('%Y%m%d_%H%M%S'))
  local ok = jsonWriteFile(file, {
    level = getCurrentLevelIdentifier and getCurrentLevelIdentifier() or nil,
    vehicle = veh and veh.JBeam or nil,
    time = r3(c.time), length = r3(c.len), sense = c.sense, damage = r3(c.damage), points = c.points,
  }, false)
  saved[#saved + 1] = {file = file, time = c.time, len = c.len, damage = c.damage, ok = ok}
  say(string.format('Lap %d: %.2f s (%.0f m)%s', #saved, c.time, c.len, ok and ' - saved' or ' - ERROR while saving'))
end

-- one recording step; onLap(lap) is called when a lap is completed
local function step(s, p, d, v, dt, dmg, onLap)
  local c = s.cur
  if s.last then
    local moved = p:distance(s.last)
    if moved > 10 + v * dt * 3 then      -- reset or teleport: the lap does not count
      s.cur, s.last, s.lastSide = nil, vec3(p), nil
      return c and 'voided' or nil
    end
    if c then
      c.len, c.t = c.len + moved, c.t + dt
      c.damage = math.max(c.damage, dmg - c.damage0)
    end
  end

  local rel = p - gate.pos
  local side = rel:dot(gate.normal)
  local lateral = (rel - gate.normal * side):z0():length()
  if s.lastSide and (s.lastSide < 0) ~= (side < 0) and lateral < gate.halfWidth then
    local sense = side >= 0 and 1 or -1
    local a, b = math.abs(s.lastSide), math.abs(side)
    local after = dt * b / math.max(a + b, 1e-9)   -- part of the frame after the line
    if c and c.len >= MIN_LAP and c.sense == sense then
      c.time = c.t - after
      onLap(c)
    end
    c = {t = after, len = 0, sense = sense, damage = 0, damage0 = dmg, points = {}}
    s.cur = c
  end

  if c then
    local lp = c.points[#c.points]
    if not lp or vec3(lp.x, lp.y, lp.z):distance(p) >= STEP then
      c.points[#c.points + 1] = {x = r3(p.x), y = r3(p.y), z = r3(p.z), dx = r3(d.x), dy = r3(d.y), v = r3(v), t = r3(c.t)}
    end
  end
  s.last, s.lastSide = vec3(p), side
end

local function onUpdate(dtReal, dtSim)
  if not armed or not gate then return end
  local side = gate.normal:cross(vec3(0, 0, 1)) * gate.halfWidth
  local up = vec3(0, 0, 0.3)
  debugDrawer:drawLine(gate.pos - side + up, gate.pos + side + up, ColorF(1, 0.85, 0, 1))
  if dtSim <= 0 then return end

  local veh = getPlayerVehicle(0)
  if not veh then return end
  local id = veh:getID()
  if st.vehId ~= id then st = {vehId = id} end
  local o = map.objects[id]
  local had = st.cur ~= nil
  local res = step(st, vec3(veh:getPosition()), veh:getDirectionVector(), veh:getVelocity():length(), dtSim, o and o.damage or 0, saveLap)
  if res == 'voided' then say('Lap voided: the car was moved') end
  if not had and st.cur then say('Recording the lap') end
end

function M.arm()
  if not setupGate() then return 'finish line not found on this map' end
  st, armed = {}, true
  return 'armed'
end

function M.disarm() armed = false; st = {}; return 'disarmed' end

function M.status()
  local out = {armed and 'armed' or 'disarmed'}
  if st.cur then out[#out + 1] = string.format('lap in progress: %.1f s, %.0f m, %d points', st.cur.t, st.cur.len, #st.cur.points) end
  for i, l in ipairs(saved) do out[#out + 1] = string.format('lap %d: %.2f s, %.0f m, damage %.0f, %s', i, l.time, l.len, l.damage, l.file) end
  return table.concat(out, '\n')
end

-- simulated lap on a circle tangent to the line; does not touch the car or write a file
function M.selfTest()
  if not gate and not setupGate() then return 'no line' end
  local R, v, dt = 300, 50, 1 / 60
  local left = vec3(0, 0, 1):cross(gate.normal)
  local center = gate.pos + left * R
  local s, laps = {}, {}
  for i = 0, math.floor((2 * math.pi + 0.2) * R / (v * dt)) do
    local a = -0.1 + i * v * dt / R
    local p = center - left * (R * math.cos(a)) + gate.normal * (R * math.sin(a))
    step(s, p, gate.normal, v, dt, 0, function(c) laps[#laps + 1] = c end)
  end
  local voided = step(s, gate.pos + vec3(500, 0, 0), gate.normal, v, dt, 0, function() end)
  local l = laps[1]
  return string.format('laps=%d | time=%.3f (expected %.3f) | length=%.1f (expected %.1f) | points=%d | teleport=%s',
    #laps, l and l.time or -1, 2 * math.pi * R / v, l and l.len or -1, 2 * math.pi * R, l and #l.points or 0, tostring(voided))
end

M.onUpdate = onUpdate
M.onClientEndMission = function() armed = false; gate = nil; st = {} end

return M
