-- Run the real GE and vehicle chunks against a delayed, single-vehicle queue.
local compile = loadstring or load
local function vector(x, y, z)
  if type(x) == 'table' then return vector(x.x, x.y, x.z) end
  local a = {x=x, y=y, z=z}
  function a:normalize() end
  function a:distance() return 0 end
  function a:z0() return self end
  function a:length() return 0 end
  function a:dot() return self.x end -- gate at the origin facing +x
  function a:cross() return a end
  return setmetatable(a, {__sub=function() return a end, __mul=function() return a end})
end
vec3, ColorF = vector, vector
map = {objects={}}
wheels = {wheels={}}
particles = {getMaterialsParticlesTable=function() return {} end}
playerInfo = {}
local script, lastFrame
function serialize(data)
  if data.script then script = data; return 'routeArgs' end
  lastFrame = data
  return 'lastSample'
end

local queue, events, saved, box, e, m, assist, original
local function log(event) events[#events + 1] = event end
local function expect(expected)
  assert(table.concat(events, ',') == expected, table.concat(events, ',') .. ' expected ' .. expected)
end
obj = {}
function getPlayerVehicle() return obj end
function getObjectByID() return obj end
function obj:getID() return 1 end
function obj:getPosition() return vector(0, 0, 0) end
obj.getDirectionVector, obj.getDirectionVectorUp, obj.getVelocity = obj.getPosition, obj.getPosition, obj.getPosition
function obj:queueLuaCommand(code) queue[#queue+1] = code end
function obj:queueGameEngineLua(code)
  lastSample = lastFrame
  assert(compile(code))()
end
local function drain()
  for _, code in ipairs(queue) do assert(compile(code))() end
  queue = {}
end

settings = {getValue=function() return assist end}
powertrain = {getDevice=function(name)
  if name == 'gearbox' then return box end
  return {maxRPM=7500}
end}
ai = {
  saveGearboxMode=function() saved = m.gearboxBehavior; log('save') end,
  setRacing=function() end,
  driveUsingPath=function()
    assert(saved and input.allowedInputSources.throttle.lapLab)
    assert(script.noOfLaps == 3 and not script.script[1].v)
    log('drive')
  end,
  setMode=function(mode)
    assert(input.allowedInputSources.throttle == original)
    log(mode)
    m.gearboxBehavior = saved -- BeamNG restores this on disable or once stopped
  end
}

local lab = dofile('beamng/lapLab.lua')
local clock, discard, writes = nil, nil, 0
local warning = false
be = {}
function be:executeJS(js)
  writes = writes + 1
  if js:find('rubinho-discard', 1, true) then
    discard = js:match('notice.textContent = "([^"]+)"')
    assert(discard or js:find('remove()', 1, true))
    return
  end
  local color = js:match("style.color='([^']+)'")
  if color then
    warning = color == '#ffda25'
    assert(js:find('.hidden=' .. tostring(not warning), 1, true))
    return
  end
  clock = js:match("textContent='([%d:.]+)'")
  assert(clock or js:find('remove()', 1, true))
  if not clock then
    assert(js:find('rubinho-track-limits', 1, true))
    warning = false
  end
end
extensions = {lapLab=lab}
lab.setShowRoute(false)
lab.setScript({{x=0,y=0,z=0,dir={x=1,y=0}}, {x=2,y=0,z=0}, {x=1,y=1,z=0}})
local function sample(dt)
  lab.onUpdate(dt or .02, dt or .02)
  drain()
  return lab.state()
end
local function start(mode, kind, opts)
  queue, events, saved, assist = {}, {}, nil, true
  original = {ai=true}
  input = {allowedInputSources={throttle=original}, event=function(name, value)
    if name == 'parkingbrake' then
      assert(events[#events] == 'disabled' and value == 1)
      input.parked = true
      return
    end
    assert(value == 0)
    log('hold')
  end}
  box = {type=kind or 'manualGearbox', gearIndex=0, maxGearIndex=6, gearRatios={3,2}, gearRatio=2}
  e = {gearIndex=0, clutch=1, ignitionLevel=2, rpm=1100, engineRunning=1, throttle=0}
  electrics = {values=e, setIgnitionLevel=function(key) log('key' .. key); e.ignitionLevel=key end}
  m = {gearboxBehavior=mode,
    setGearboxMode=function(nextMode) log(nextMode); m.gearboxBehavior=nextMode end,
    shiftToGearIndex=function(index) log('gear' .. index) end}
  controller = {mainController=m}
  assert(lab.start(opts or {laps=2}) == 'ok')
  if opts and opts.startIndex then assert(not clock) else assert(clock == '0:00.00') end
  expect('')
  assert(sample().phase == 'placement')
  expect('save,hold,drive')
end
local function place(mode)
  lab.onVehicleResetted(1)
  m.gearboxBehavior = mode
  assert(sample().phase == 'placement')
  return sample()
end
local function stop(mode)
  lab.stop('stop')
  drain()
  assert(m.gearboxBehavior == mode and not rubinhoLaunch)
  if events[#events] == 'disabled' then assert(input.parked) end
end

start('realistic')
assert(place('realistic').phase == 'engagement')
e.gearIndex, box.gearIndex, e.clutch = 1, 1, 0
assert(sample().phase == 'engagement')
e.clutch = 1
assert(sample().phase == 'driving')
assert(input.allowedInputSources.throttle == original)
e.clutch, e.rpm, e.throttle = 0, 7300, 1
sample()
e.gearIndex, box.gearIndex, e.rpm = 2, 2, 3000
sample()
m.gearboxBehavior = 'arcade'
assert(sample().status == 'gearbox changed')
expect('save,hold,drive,gear1,gear2,gear1')
stop('realistic')

start('arcade')
e.ignitionLevel, e.engineRunning, e.rpm = 0, 0, 0
assert(place('arcade').phase == 'mode')
sample()
e.ignitionLevel, e.rpm = 2, 800
assert(sample().phase == 'ignition')
expect('save,hold,drive,realistic,key3')
e.engineRunning = 1
sample()
e.gearIndex, box.gearIndex = 1, 1
assert(sample().phase == 'driving')
sample()
stop('arcade')
expect('save,hold,drive,realistic,key3,gear1,stop')

start('realistic')
e.engineRunning, e.rpm = 0, 0
place('arcade')
sample()
assert(sample(4.99).status == 'preparation timeout')
stop('realistic')
expect('save,hold,drive,realistic,key3,key2,disabled')

start('arcade')
place('arcade')
sample()
assert(sample(4.99).status == 'preparation timeout')
assert(lab.state().phase == 'engagement')
stop('arcade')

start('realistic')
place('realistic')
e.engineRunning = 0
assert(sample().status == 'engine stopped during engagement')
stop('realistic')

start('arcade')
assist = false
place('arcade')
assert(sample().status == 'manual requires clutch assist')
stop('arcade')

start('realistic')
stop('realistic')
expect('save,hold,drive,disabled')

start('arcade', 'dctGearbox')
place('arcade')
sample()
e.gearIndex, e.gear = 1, 'N'
assert(sample().phase == 'engagement')
e.gear = 'D'
assert(sample().phase == 'driving')
stop('arcade')
expect('save,hold,drive,realistic,gear2,stop')

start('realistic', 'sequentialGearbox')
assert(place('realistic').phase == 'engagement')
e.gearIndex, box.gearIndex, e.clutch = 1, 1, 0
assert(sample().phase == 'engagement')
e.clutch = 1
assert(sample().phase == 'driving')
e.clutch, e.rpm, e.throttle = 0, 7700, 1
sample()
stop('realistic')
expect('save,hold,drive,gear1,gear2,stop')

start('realistic')
assert(sample(4.99).status == 'placement failed')
stop('realistic')

start('realistic')
place('arcade')
-- Two requests can already be in the queue when GE hears about the release.
e.gearIndex, box.gearIndex = 1, 1
lab.onUpdate(.02, .02)
lab.onUpdate(.02, .02)
drain()
assert(lab.state().phase == 'driving')
m.gearboxBehavior = 'arcade'
assert(sample().status == 'gearbox changed')
stop('realistic')
expect('save,hold,drive,realistic,stop')

start('arcade')
place('arcade')
sample()
lab.onExtensionUnloaded()
drain()
assert(m.gearboxBehavior == 'arcade' and not rubinhoLaunch)
expect('save,hold,drive,realistic,gear1,disabled')

start('realistic')
place('realistic')
e.gearIndex, box.gearIndex = 1, 1
assert(sample().phase == 'driving')
e.engineRunning = 0
assert(sample().status == 'engine stopped')
stop('realistic')

-- Supply the GE replies directly so simulation and wall time can diverge.
local function tick(real, sim, x)
  lab.onUpdate(real, sim)
  queue = {}
  lab.accept(1, lab.state().t, {x=x, y=0, z=0, v=5, gearbox='realistic', phase='driving'})
end
local function timedStart()
  start('realistic')
  place('realistic')
  tick(.94, .94, -1)
  assert(clock == '0:01.00')
end

timedStart()
local before = writes
tick(2, 0, -1)
assert(writes == before)
tick(2, .5, -1)
assert(clock == '0:01.50')
for i = 1, 14 do tick(4, 4, -1) end
tick(2.499, 2.499, -1)
assert(clock == '1:00.00')
for i = 1, 16 do tick(4, 4, -1) end
tick(3.896, 3.896, 1)
assert(math.abs(lab.state().laps[1] - 127.895) < 1e-9 and clock == '2:07.90')
tick(3, 3, -1)
assert(clock == '2:07.90')
tick(2, 2, -1)
assert(clock == '0:05.00')
tick(1, 1, 1)
assert(lab.state().status == 'finished' and clock == '0:06.00')
stop('realistic')
lab.onUpdate(4.99, 0)
assert(clock == '0:06.00')
lab.onUpdate(.02, 0)
assert(not clock)

timedStart()
tick(1, 1, 1)
stop('realistic')
assert(not clock)
timedStart()
lab.onVehicleResetted(1)
lab.onUpdate(.01, 0)
assert(not clock)
stop('realistic')

assert(lab.arm() == 'ok')
tick(1, 1, -1)
assert(not clock)
tick(1, 1, 1)
assert(clock == '0:00.00')
tick(1, 1, -1)
tick(1, 1, 1)
lab.stop()
assert(clock == '0:02.00')
assert(lab.arm() == 'ok' and not clock)
lab.stop()

assert(lab.arm(0) == 'ok')
tick(1, 1, -1)
tick(1, 1, 1)
assert(not lab.warnTrackLimits('other', 1) and not warning)
assert(lab.warnTrackLimits(nil, 1) == 'ok' and warning)
for i = 1, 2 do
  tick(1, 1, -1)
  tick(1, 1, 1)
  local s = lab.state()
  assert(s.status == 'running' and s.laps[i] == 2)
  local cut = s.cuts[i + 1]
  assert(cut == s.samples and cut == 2 * i + 1)
  assert(lab.discardBefore(cut) == 'ok')
  assert(lab.readTrace(cut, 1)[1].t == s.t)
end
lab.stop()
assert(not warning and not clock)

assert(lab.arm(0) == 'ok')
tick(1, 1, -1)
tick(1, 1, 1)
tick(1, 1, -1)
tick(1, 1, 1)
assert(lab.warnTrackLimits(nil, 1) == 'ok' and warning)
tick(5.1, 0, 1)
assert(not warning and clock == '0:00.00')
lab.stop()

-- Exercise the GP gate without route points. Use actual XY geometry here.
local mt = {}
mt.__index = mt
function vec3(x, y, z)
  if type(x) == 'table' then return vec3(x.x, x.y, x.z) end
  return setmetatable({x=x, y=y, z=z}, mt)
end
function mt.__sub(a, b) return vec3(a.x-b.x, a.y-b.y, a.z-b.z) end
function mt.__mul(a, b) return vec3(a.x*b, a.y*b, a.z*b) end
function mt:dot(b) return self.x*b.x + self.y*b.y + self.z*b.z end
function mt:length() return math.sqrt(self:dot(self)) end
function mt:normalize()
  local n = self:length()
  self.x, self.y, self.z = self.x/n, self.y/n, self.z/n
end
function mt:distance(b) return (self-b):length() end
function mt:z0() return vec3(self.x, self.y, 0) end
local x, y = -479.49047851562, -272.35830688477
assert(lab.setHumanGate(x, y, 137.077, .246826766, -.96859177, 4309.945) == 'ok')
assert(#lab.getRoute() == 0)
local function pass(t, side, lateral)
  lab.accept(1, t, {x=x+.25*side+lateral, y=y-side, z=137, v=20})
end
assert(lab.arm(1) == 'ok')
pass(1, 1, 0)
pass(2, -1, 0)
pass(3, 1, 20)
assert(lab.state().samples == 0)
pass(4, -1, 0)
pass(5, 1, 0)
assert(lab.state().samples == 1)
pass(6, -1, 0)
pass(7, 1, 0)
assert(#lab.state().laps == 0)
pass(114, -1, 0)
pass(115, 1, 0)
assert(lab.state().status == 'finished' and lab.state().laps[1] == 110)
lab.stop()

local function nativeLap()
  assert(lab.arm(1, nil, {id='attempt', radius=5, checkpoints={{x+27,y+12}}}) == 'ok')
  pass(1, 1, 0)
  pass(2, -1, 0)
  assert(lab.state().samples == 0)
  pass(3, 1, 0)
  assert(lab.state().samples == 1)
end
nativeLap()
pass(4, -1, 0)
assert(lab.state().status == 'incomplete or reversed lap')
nativeLap()
lab.onVehicleResetted(1)
assert(lab.state().status == 'reset')
nativeLap()
pass(3.1, 1, 50)
assert(lab.state().status == 'teleport')
nativeLap()
pass(100, -12, 40)
pass(116, -1, 0)
pass(117, 1, 0)
assert(lab.state().status == 'incomplete or reversed lap')
nativeLap()
pass(100, -12, 30)
pass(116, -1, 0)
pass(117, 1, 0)
assert(lab.state().status == 'finished' and lab.state().laps[1] == 114)
lab.stop()

-- A forwarded native crossing owns both sides of the seam. Every lap must visit
-- the same stations in order. A pit-lane crossing cannot start timing.
local rules = {id='session', radius=5, checkpoints={{x+27,y+12},{x+48.5,y+22}}}
local function continuous()
  assert(lab.arm(0, nil, rules) == 'ok')
  pass(1, -8, 24)
  pass(2, 1, 24)
  assert(#lab.state().cuts == 0)
  pass(3, -1, 0)
  pass(4, 1, 0)
  assert(#lab.state().cuts == 1 and #lab.state().laps == 0)
end
continuous()
pass(104, -22, 54)
assert(lab.state().status == 'Checkpoint out of order')
continuous()
for n = 1, 2 do
  local t = 4+(n-1)*114
  pass(t+60, -12, 30)
  pass(t+100, -22, 54)
  pass(t+113, -1, 0)
  pass(t+114, 1, 0)
  local state = lab.state()
  assert(state.status == 'running' and #state.laps == n and state.laps[n] == 114)
  assert(#state.cuts == n+1)
  lab.discardBefore(state.cuts[n+1])
end
pass(342, -12, 40)
pass(345, -1, 0)
pass(346, 1, 0)
assert(lab.state().status == 'incomplete or reversed lap' and #lab.state().laps == 2)
continuous()
rules.invalid = function() return 'Track exit' end
pass(5, 1, 5)
assert(lab.state().status == 'running' and lab.state().warnings[1] and warning)
rules.invalid = function() return 'Off course' end
pass(6, 1, 6)
assert(lab.state().status == 'Off course' and #lab.state().laps == 0)
lab.stop()
assert(not warning and not clock)
rules.invalid = function() return 'Track exit' end
assert(lab.arm(0, nil, rules) == 'ok')
pass(1, -1, 0)
pass(2, 1, 0)
assert(lab.state().status == 'Track exit' and #lab.state().cuts == 0)
rules.invalid = nil
assert(lab.arm(1, nil, rules) == 'ok')
pass(1, -1, 0)
pass(2, 1, 0)
rules.invalid = function() return 'Track exit' end
pass(3, 1, 5)
assert(lab.state().status == 'Track exit' and #lab.state().laps == 0)
lab.stop()

-- Run the HUD commands against the same gate and lab, with an in-memory inbox.
do
  local course = {gate={x=x, y=y, z=137, dir={x=.246826766, y=-.96859177}},
    shortStart={x=10, y=20, z=30, dir={x=0, y=-1}},
    length=4309.945, checkpoints=rules.checkpoints, radius=rules.radius}
  courseRules = {current=function() return course end, invalid=function() end}
  nativeSpec = {rolling=.5, spawn={speed=.5, settle=.6, tolerance=4, dot=.95}}
  local moves, speed, pos, dir = 0, 0
  local oldVelocity = obj.getVelocity
  function obj:getVelocity() return vec3(speed,0,0) end
  function obj:getPosition() return pos end
  function obj:getDirectionVector() return dir end
  function quatFromDir(direction) return direction end
  spawn = {safeTeleport=function(car, target, heading, reset, _, traffic)
    assert(car == obj and reset == false and traffic == false)
    assert(target:distance(vec3(10,20,30)) == 0 and heading:dot(vec3(0,-1,0)) == 1)
    moves, pos, dir, speed = moves+1, target, heading, 0
  end}
  function newLab() return lab end
  function obj:getJBeamFilename() return 'car' end
  function _G.log(level, _, text) assert(level == 'W', text) end
  local files, laps, photos, hud = {}, {}, {}
  local sharing = true
  FS = {directoryCreate=function() end, fileExists=function(_, path) return files[path] end}
  function jsonReadFile(path)
    if path == '/settings/rubinho/publish.json' then return {enabled=sharing} end
    return files[path]
  end
  function jsonWriteFile(path, value)
    files[path] = value
    if value.run_id then laps[#laps+1] = value end
    return true
  end
  function photograph(_, key) photos[key] = true end
  guihooks = {trigger=function(_, data) hud = data end}
  local notice
  function ui_message(text) notice = text end
  function be:getPlayerVehicleID() return obj:getID() end
  simTimeAuthority = {getPause=function() return false end}
  local mod = dofile('recorder/mod/lua/ge/extensions/rubinhoRecorder.lua')
  assert(not mod.state().continuous)
  assert(mod.setDriver('Test') == 'ok')
  mod.poll('manager', 'idle', true)
  assert(mod.setContinuous(true) == 'ok')
  local function open(action)
    mod.command(action or 'record')
    if hud.continuous or action == 'restart' then
      assert(hud.status == 'positioning' and not mod.state().timing)
      mod.onVehicleResetted(1)
      mod.onUpdate(.3, .3)
      assert(hud.status == 'positioning')
      mod.onUpdate(.31, .31)
    end
    assert(mod.isRecording() and hud.status == 'ready' and hud.publish == sharing)
    pass(1, -1, 0)
    pass(2, 1, 0)
    mod.onUpdate(0, 2)
    assert(hud.status == 'timing' and not hud.editable)
  end
  local function finish(t)
    pass(t+60, -12, 30)
    pass(t+100, -22, 54)
    pass(t+113, -1, 0)
    pass(t+114, 1, 0)
  end
  speed = 10
  mod.command('record')
  mod.command('restart')
  assert(moves == 0 and not mod.isRecording())
  speed = 0
  open()
  speed = 20
  mod.command('record')
  assert(moves == 1)
  open('restart')
  assert(moves == 2)
  assert(#laps == 0 and mod.setContinuous(false) ~= 'ok')
  for i = 1, 3 do
    if i == 2 then
      courseRules.invalid = function() return 'Track exit' end
      pass(120, 1, 5)
      mod.onUpdate(0, 4)
      assert(hud.status == 'timing' and warning and not discard and clock == '0:04.00')
      courseRules.invalid = function() end
      mod.onUpdate(1, 1)
      assert(warning and clock == '0:05.00' and hud.saved == 1)
    end
    finish(2+(i-1)*114)
    mod.onUpdate(0, i == 2 and 109 or 114)
    assert(mod.poll('manager', 'idle', true).native and hud.saved == i)
    local lap = laps[i]
    assert((lap.track_exit == true) == (i == 2))
    if i == 2 then
      assert(not warning and clock == '0:00.00' and notice:find('Track limits'))
      assert(lap.path[2].t == 4 and hud.status == 'timing')
    end
    local key = lap.run_id:match('^human_native_(.+)$')
    local base = '/settings/rubinho/laps/' .. key
    assert(files[base .. '.json'] == lap and files[base .. '.publish'].enabled and photos[key])
    assert(lap.lap == i and lap.path[1].t == 0 and lap.path[#lap.path].t == 114)
    if i > 1 then assert(lap.run_id ~= laps[i-1].run_id) end
  end
  -- A reset still discards a flagged lap and waits for a new crossing.
  courseRules.invalid = function() return 'Track exit' end
  pass(404, -12, 30)
  mod.onUpdate(0, 60)
  assert(hud.status == 'timing' and hud.saved == 3 and warning and clock == '1:00.00')
  mod.onVehicleResetted(1)
  mod.onUpdate(0, .1)
  assert(discard == 'RESET' and not clock and not warning)
  courseRules.invalid = function() end
  pass(1, -1, 0)
  pass(2, 1, 0)
  mod.onUpdate(0, 2)
  assert(hud.status == 'timing' and hud.label == 'Recording lap' and hud.saved == 3 and not discard)
  courseRules.invalid = function() return 'Track exit' end
  pass(3, 1, 5)
  assert(warning)
  mod.command('cancel')
  assert(not mod.isRecording() and #laps == 3 and moves == 2 and not discard and not warning and not clock)
  courseRules.invalid = function() end
  local markers = 0
  for path in pairs(files) do if path:match('%.publish$') then markers = markers+1 end end
  assert(markers == 3)

  open()
  finish(2)
  mod.command('cancel') -- Stop before the next GE update.
  assert(not mod.isRecording() and #laps == 4)
  for _, failure in ipairs({'position','heading','speed','switch','cancel'}) do
    speed = 0
    mod.command('record')
    assert(hud.status == 'positioning')
    if failure == 'position' then pos = vec3(15,20,30)
    elseif failure == 'heading' then dir = vec3(0,1,0)
    elseif failure == 'speed' then speed = 2
    elseif failure == 'switch' then mod.onVehicleSwitched(1,2,0)
    else mod.command('cancel') end
    mod.onUpdate(1,1)
    assert(not mod.isRecording() and #laps == 4)
  end
  local before = moves
  assert(mod.setContinuous(false) == 'ok')
  open()
  finish(2)
  mod.onUpdate(0, 114)
  assert(not mod.isRecording() and #laps == 5 and hud.status == 'localSave' and moves == before)
  -- Fresh extension with no desktop poll and publishing disabled.
  sharing = false
  mod = dofile('recorder/mod/lua/ge/extensions/rubinhoRecorder.lua')
  assert(mod.setDriver('Offline') == 'ok')
  speed = 10
  mod.command('restart')
  assert(not mod.isRecording() and moves == before)
  speed = 0
  open('restart')
  assert(moves == before + 1 and not hud.continuous)
  mod.command('cancel')
  speed = 20
  open()
  assert(moves == before + 1)
  open('restart')
  assert(moves == before + 2 and not hud.continuous)
  finish(2)
  mod.onUpdate(0, 114)
  assert(not mod.isRecording() and #laps == 6 and hud.status == 'localSave')
  local key = laps[6].run_id:match('^human_native_(.+)$')
  local base = '/settings/rubinho/laps/' .. key
  assert(files[base .. '.json'] == laps[6] and photos[key] and not files[base .. '.publish'])
  assert(laps[6].driver == 'Offline' and laps[6].path[#laps[6].path].t == 114)
  obj.getVelocity = oldVelocity
  queue = {}
end

-- Use the actual queued vehicle sampler for human frames, including a delayed crossing.
function mt.__add(a, b) return vec3(a.x+b.x, a.y+b.y, a.z+b.z) end
function mt:cross(b)
  return vec3(self.y*b.z-self.z*b.y, self.z*b.x-self.x*b.z, self.x*b.y-self.y*b.x)
end
local side = -1
function obj:getPosition() return vec3(x, y-side, 137) end
function obj:getDirectionVector() return vec3(0, -1, 0) end
function obj:getDirectionVectorUp() return vec3(0, 0, 1) end
function obj:getNodePosition(id) return vec3(-id, id, 0) end
function obj:getRollPitchYawAngularVelocity() return 0, 0, -.2 end
wheels.wheels = {{name='FL', node1=0, node2=1, wheelSpeed=0, downForceRaw=100, tireWidth=.2,
  hasTire=true, contactMaterialID1=10, contactMaterialID2=4}}
particles.getMaterialsParticlesTable = function() return {[10]={name='ASPHALT'}} end
input.state = {throttle={val=0}, brake={val=.6}, steering={val=-.3}, parkingbrake={val=1}}
hydros = {hydros={{inputSource='steering_input'}}}
sensors = {gx2=9.80665, gy2=-4.903325, gz2=-9.80665}
e.gearIndex, e.rpm, e.clutch, e.brake, e.throttle = 0, 0, 1, .4, .1
e.steering, e.steering_input, e.absActive, e.tcsActive = 45, -.2, false, true
e.parkingbrake = 0
local readings, driver = e, input.state
assert(lab.arm(1) == 'ok')
sample(.02)
side = 1
lab.onUpdate(1, .02)
lab.onUpdate(1, .02)
drain()
local p = lab.readTrace(1, 1)[1]
assert(p.t == .04 and p.wheels.FL.wheelSpeed == 0 and p.rpm == 0 and p.gear == 0)
assert(p.throttleInput == 0 and p.throttle == .1 and p.brakeInput == .6 and p.brake == .4)
assert(p.clutchInput == nil and p.clutch == 1 and p.parkingbrakeInput == 1)
assert(p.steeringInput == -.3 and p.steeringApplied == -.2 and p.steeringDeg == -45)
assert(p.gLong == .5 and p.gLat == -1 and p.gVert == 1 and p.yawRate == -.2)
assert(p.absActive == 0 and p.tcsActive == 1)
assert(p.parkingbrake == 0 and p.wheels.FL.steerDeg == 45 and p.wheels.FL.surface == 'ASPHALT')
lab.stop()

-- Feed identical vehicle readings to the queued AI sampler, through normal launch.
lab.setScript({{x=x,y=y,z=137,dir={x=0,y=-1}}, {x=x,y=y-2,z=137}, {x=x+1,y=y-1,z=137}})
start('realistic', 'dctGearbox')
assert(place('realistic').phase == 'engagement')
e.gearIndex, e.gear = 1, 'D'
assert(sample(.04).phase == 'driving')
for k, value in pairs(readings) do e[k] = value end
e.engineRunning, e.gear = 1, 'D'
input.state = driver
-- Mirror the axle nodes to verify that their order does not affect the sign.
local wheel = wheels.wheels[1]
wheel.node1, wheel.node2 = wheel.node2, wheel.node1
sample(.04)
local actual = lab.readTrace(lab.state().samples, 1)[1]
for _, key in ipairs({'x', 'y', 'z', 'v', 'gear', 'rpm', 'throttle', 'brake', 'clutch', 'parkingbrake',
  'steeringApplied', 'steeringDeg', 'gLong', 'gLat', 'gVert', 'yawRate', 'absActive', 'tcsActive'}) do
  assert(actual[key] == p[key], key)
end
for _, key in ipairs({'x', 'y', 'z', 'width', 'load', 'surface', 'wheelSpeed', 'steerDeg'}) do
  assert(actual.wheels.FL[key] == p.wheels.FL[key], key)
end
assert(actual.phase and actual.selector == 'D' and actual.ignition == 2 and actual.engineRunning == 1)
assert(not actual.steeringInput and not actual.parkingbrakeInput and not actual.throttleInput)
sensors.gx2, sensors.gy2, sensors.gz2 = -9.80665, 9.80665, 0/0
e.hasABS, e.tcsActive, e.rpm = 0, nil, math.huge
hydros, input.state.steering.val, wheels.wheels[1].wheelSpeed = nil, -math.huge, 0/0
sample(.04)
assert(lastSample.gLong == -1 and lastSample.gLat == 1 and lastSample.gVert == nil)
assert(not lastSample.steeringDeg and not lastSample.steeringInput and not lastSample.rpm)
assert(not lastSample.absActive and not lastSample.tcsActive and not lastSample.wheels.FL.wheelSpeed)
stop('realistic')

-- A rotated loop must place at the tail and time at the original gate.
local line = {{x=0,y=0,z=0,dir={x=1,y=0,z=0},up={x=0,y=0,z=1}},
  {x=20,y=0,z=0}, {x=20,y=30,z=0}, {x=-25,y=30,z=0},
  {x=-25,y=0,z=0}, {x=-20,y=0,z=0}, {x=-10,y=0,z=0}}
lab.setScript(line)
local px = 0
function obj:getPosition() return vec3(px, 0, 0) end
function obj:getVelocity() return vec3(0, 0, 0) end
local function short(laps)
  px = 0
  ai.driveUsingPath = function()
    assert(input.allowedInputSources.throttle.lapLab)
    assert(script.noOfLaps == laps + 2 and #script.script == #line + 1)
    for i, point in ipairs(script.script) do
      local expected = line[(i + 4) % #line + 1]
      assert(point.x == expected.x and point.y == expected.y and not point.v and not point.t)
      if i == 1 then
        assert(point.dir.x == 1 and point.up.z == 1)
      else
        assert(not point.dir and not point.up)
      end
    end
    log('drive')
  end
  start('realistic', 'dctGearbox', {laps=laps, startIndex=6})
  lab.onVehicleResetted(1)
  assert(sample().phase == 'placement' and sample().phase == 'placement')
  px = -20
  assert(sample().phase == 'placement' and sample().phase == 'engagement')
  e.gearIndex, e.gear = 1, 'D'
  assert(sample().phase == 'driving')
  assert(lab.state().shortStart == 6 and not clock)
end
local function drive(dt, pos, speed)
  lab.onUpdate(dt, dt)
  queue = {}
  lab.accept(1, lab.state().t, {x=pos, y=0, z=0, v=speed, gearbox='realistic', phase='driving'})
end
for laps = 1, 2 do
  short(laps)
  map.objects[1] = {damage=4}
  drive(.1, -14, 30)
  map.objects[1].damage = 0
  drive(.4, -1, 20)
  drive(.1, 1, 15)
  local opened = lab.state()
  assert(opened.entry.v == 15 and opened.entry.damage == 4 and #opened.laps == 0)
  assert(#opened.cuts == 1 and opened.cuts[1] > 1 and clock == '0:00.00')
  for i = 1, laps do
    drive(.1, -1, 15)
    drive(.1, 1, 15)
    assert(#lab.state().laps == i - 1)
    drive(3, 5, 15)
    drive(2, -1, 15)
    assert(#lab.state().laps == i - 1) -- reverse crossing
    drive(.1, 1, 15)
    assert(math.abs(lab.state().laps[i] - 5.3) < 1e-8)
  end
  local done = lab.state()
  assert(done.status == 'finished' and #done.cuts == laps + 1)
  assert(done.damage == 4 and done.topSpeed == 30)
  stop('realistic')
end
short(1)
drive(.1, 100, 1)
stop('realistic')
assert(lab.state().status == 'teleport' and #lab.state().laps == 0)
short(1)
lab.onVehicleResetted(1)
stop('realistic')
assert(lab.state().status == 'reset' and #lab.state().laps == 0)
assert(lab.arm(1) == 'ok')
drive(.1, -1, 10)
drive(.1, 1, 10)
drive(.1, 100, 0)
assert(lab.state().status == 'teleport' and #lab.state().laps == 0)
lab.stop()
