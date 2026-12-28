-- Project native samples using the same closed sections as shared/projection.py.
local M = {}
local CELL = 16 -- m per spatial index cell
local RANGE = 30 -- m maximum distance from a reference segment
local HEIGHT = 4 -- m from the surface, allowing for the vehicle reference point
local WHEELS = {'FL', 'FR', 'RL', 'RR'}
local verified = {}
local selected

---------------------------------------------------------------- layout
local function active(course)
  local manager = gameplay_missions_missionManager
  local id = manager and manager.getForegroundMissionId and manager.getForegroundMissionId()
  if id and course.mission:lower() ~= 'gameplay/missions/' .. id:lower() .. '/race.race.json' then
    return false
  end
  -- In Freeroam all optional barrier groups are initially hidden.
  for i, name in ipairs(course.groups) do
    local group = scenetree.findObject(name)
    if not group or (i > 1 and not group:isHidden()) then return false end
  end
  return true
end

function M.choose(layout)
  local level = (getCurrentLevelIdentifier() or ''):lower()
  for _, course in ipairs(nativeSpec.courses) do
    if course.level == level and course.choice and course.layout == layout then
      selected = course
      return true
    end
  end
end

function M.current()
  local level = (getCurrentLevelIdentifier() or ''):lower()
  local choices = {}
  local current
  for _, course in ipairs(nativeSpec.courses) do
    if level == course.level and active(course) then
      if verified[course] == nil then
        verified[course] = true
        for path, digest in pairs(course.signatures) do
          if FS:hashFileSHA1('/' .. path) ~= digest then
            verified[course] = false
            break
          end
        end
      end
      if not verified[course] then return nil, 'Unsupported map version' end
      if not course.choice then return course end
      choices[#choices+1] = {label = course.label, layout = course.layout}
      if selected == course then current = course end
    end
  end
  if current then return current, nil, choices end
  if #choices > 0 then return nil, 'Choose a layout', choices end
  return nil, 'Unsupported track or layout'
end

function M.reset()
  verified, selected = {}, nil
end

---------------------------------------------------------------- limits
local function build(course)
  local cells, segments = {}, {}
  local rows = course.sections
  for i, a in ipairs(rows) do
    local b = rows[i % #rows + 1]
    local x, y = (a[1]+a[3])/2, (a[2]+a[4])/2
    local dx, dy = (b[1]+b[3])/2-x, (b[2]+b[4])/2-y
    local len = math.sqrt(dx*dx+dy*dy)
    segments[i] = {x, y, dx/len, dy/len, len}
    local cx, cy = math.floor(x/CELL), math.floor(y/CELL)
    cells[cx] = cells[cx] or {}
    local cell = cells[cx][cy] or {}
    cells[cx][cy] = cell
    cell[#cell+1] = i
  end
  course.cells, course.segments = cells, segments
end

local function locate(course, x, y, z)
  if not course.cells then build(course) end
  local cx, cy = math.floor(x/CELL), math.floor(y/CELL)
  local best, index = RANGE*RANGE
  for i = cx-2, cx+2 do
    local row = course.cells[i]
    if row then
      for j = cy-2, cy+2 do
        if row[j] then
          for _, k in ipairs(row[j]) do
            local s = course.segments[k]
            local u, v = x-s[1], y-s[2]
            local along = u*s[3]+v*s[4]
            if along >= -course.endMargin and along <= s[5]+course.endMargin then
              along = math.max(0, math.min(along, s[5]))
              local dist = (u-along*s[3])^2 + (v-along*s[4])^2
              if course.stacked then
                local dz = z-course.heights[k]
                dist = math.abs(dz) <= HEIGHT and dist+dz*dz or math.huge
              end
              if dist < best then best, index = dist, k end
            end
          end
        end
      end
    end
  end
  return index
end

local function outside(course, index, p, w)
  if not w or not w.x or not w.y or (w.width or 0) <= 0 or (w.load or 0) <= 0
      or (w.x-p.x)^2 + (w.y-p.y)^2 >= 25 then return false end
  local rows, clearance = course.sections, math.huge
  for edge = 1, 3, 2 do
    local best, side = math.huge
    for j = index-course.edgeSearch, index+course.edgeSearch do
      local a, b = rows[(j-1) % #rows + 1], rows[j % #rows + 1]
      local dx, dy = b[edge]-a[edge], b[edge+1]-a[edge+1]
      local x, y = w.x-a[edge], w.y-a[edge+1]
      local len2 = dx*dx+dy*dy
      if len2 >= 0.001 then
        local f = math.max(0, math.min(1, (x*dx+y*dy)/len2))
        local d = (x-dx*f)^2+(y-dy*f)^2
        if d < best then
          best, side = d, nil
          if a[5] == 1 and b[5] == 1 and math.abs(j-index) < course.edgeSearch then
            side = (dx*y-dy*x) * (edge == 1 and 1 or -1) / math.sqrt(len2)
          end
        end
      end
    end
    if not side then return false end
    clearance = math.min(clearance, side)
  end
  return clearance < -(w.width/2 + course.margin)
end

function M.invalid(course, frame)
  local index = locate(course, frame.x, frame.y, frame.z)
  if not index or (course.heights[index] and math.abs(frame.z-course.heights[index]) > HEIGHT) then
    return 'Off course'
  end
  for _, name in ipairs(WHEELS) do
    if not outside(course, index, frame, frame.wheels[name]) then return end
  end
  return 'Track exit'
end

return M
