local txdCache = {}
local replaced = {}

local function loadModel(id, dffPath, colPath, txdPath, lod)
    if colPath and fileExists(colPath) then
        local col = engineLoadCOL(colPath)
        if col then
            engineReplaceCOL(col, id)
        end
    end
    if txdPath and fileExists(txdPath) then
        local txd = txdCache[txdPath]
        if txd == nil then
            txd = engineLoadTXD(txdPath) or false
            txdCache[txdPath] = txd
        end
        if txd then
            engineImportTXD(txd, id)
        end
    end
    if dffPath and fileExists(dffPath) then
        local dff = engineLoadDFF(dffPath, 0)
        if dff then
            engineReplaceModel(dff, id)
        end
    end
    engineSetModelLODDistance(id, lod or 300)
end

local function pathsFor(stem)
    local dirs = {"models/buildings/", "models/ground/"}
    for i = 1, #dirs do
        local dir = dirs[i]
        local dff = dir .. stem .. ".dff"
        if fileExists(dff) then
            local col = dir .. stem .. ".col"
            local txd = dir .. stem .. ".txd"
            if not fileExists(txd) then
                local shared = dir .. "shared.txd"
                if fileExists(shared) then
                    txd = shared
                else
                    txd = nil
                end
            end
            if not fileExists(col) then
                col = nil
            end
            return dff, col, txd
        end
    end
end

addEventHandler("onClientResourceStart", resourceRoot, function()
    setOcclusionsEnabled(false)
    local objects = getElementsByType("object", resourceRoot)
    for i = 1, #objects do
        local obj = objects[i]
        local stem = (getElementID(obj) or ""):match("%(([%w_]+)%)")
        local id = getElementModel(obj)
        if stem and id and not replaced[id] then
            local dff, col, txd = pathsFor(stem)
            if dff then
                replaced[id] = true
                loadModel(id, dff, col, txd, 300)
            end
        end
    end
    if engineRestreamWorld then
        engineRestreamWorld()
    end
end)

-- Пешеходы и водители: только застримленные. Сервер маршрут уже записал и остановился.
local steer = {}
local active = {}

local function angleDelta(from, to)
    return (to - from + 180) % 360 - 180
end

local function headingTo(x, y, tx, ty)
    local dx, dy = tx - x, ty - y
    if dx * dx + dy * dy < 1e-4 then
        return nil
    end
    local rot = math.deg(math.atan2(-dx, dy))
    if rot < 0 then
        rot = rot + 360
    end
    return rot
end

local function releasePed(ped)
    if not isElement(ped) or not isElementStreamedIn(ped) then
        return
    end
    setPedControlState(ped, "walk", false)
    setPedControlState(ped, "forwards", false)
    setPedControlState(ped, "accelerate", false)
    setPedControlState(ped, "vehicle_left", false)
    setPedControlState(ped, "vehicle_right", false)
end

local function pointXY(points, index)
    local p = points[index]
    if type(p) ~= "table" then
        return nil
    end
    local x, y = tonumber(p[1]), tonumber(p[2])
    if not x or not y then
        return nil
    end
    return x, y
end

local function nextPoint(points, index, x, y, radius)
    local n = #points
    local guard = 0
    local reach = radius * radius
    while guard < n do
        local px, py = pointXY(points, index)
        if px then
            local dx, dy = px - x, py - y
            if dx * dx + dy * dy > reach then
                return index, px, py
            end
        end
        index = index % n + 1
        guard = guard + 1
    end
    local px, py = pointXY(points, index)
    return index, px, py
end

local function aheadIndex(points, x, y, rot)
    local rad = math.rad(rot or 0)
    local fx, fy = -math.sin(rad), math.cos(rad)
    local best, bestD, found = 1, 1e12, false
    for i = 1, #points do
        local px, py = pointXY(points, i)
        if px then
            local dx, dy = px - x, py - y
            if dx * fx + dy * fy > 0 then
                local d = dx * dx + dy * dy
                if d < bestD then
                    best, bestD, found = i, d, true
                end
            end
        end
    end
    if found then
        return best
    end
    bestD = 1e12
    for i = 1, #points do
        local px, py = pointXY(points, i)
        if px then
            local dx, dy = px - x, py - y
            local d = dx * dx + dy * dy
            if d < bestD then
                best, bestD = i, d
            end
        end
    end
    return best
end

local function walkPed(ped, points)
    local x, y = getElementPosition(ped)
    local _, _, rot = getElementRotation(ped)
    local state = steer[ped]
    if not state then
        state = {index = aheadIndex(points, x, y, rot)}
        steer[ped] = state
    end
    local index, tx, ty = nextPoint(points, state.index, x, y, 1.6)
    state.index = index
    if tx then
        local want = headingTo(x, y, tx, ty)
        if want and math.abs(angleDelta(rot, want)) > 8 then
            setElementRotation(ped, 0, 0, want)
        end
    end
    setPedControlState(ped, "walk", true)
    setPedControlState(ped, "forwards", true)
end

local function drivePed(ped, points)
    local vehicle = getPedOccupiedVehicle(ped)
    if not vehicle or getPedOccupiedVehicleSeat(ped) ~= 0 or not isElementStreamedIn(vehicle) then
        return false
    end
    local x, y = getElementPosition(vehicle)
    local _, _, rot = getElementRotation(vehicle)
    local state = steer[ped]
    if not state then
        state = {index = aheadIndex(points, x, y, rot)}
        steer[ped] = state
    end
    local index, tx, ty = nextPoint(points, state.index, x, y, 7)
    state.index = index
    local delta = 0
    if tx then
        local want = headingTo(x, y, tx, ty)
        if want then
            delta = angleDelta(rot, want)
        end
    end
    setPedControlState(ped, "accelerate", true)
    setPedControlState(ped, "vehicle_left", delta > 12)
    setPedControlState(ped, "vehicle_right", delta < -12)
    return true
end

addEventHandler("onClientPreRender", root, function()
    local peds = getElementsByType("ped", resourceRoot, true)
    local seen = {}
    for i = 1, #peds do
        local ped = peds[i]
        if isElement(ped) and isElementStreamedIn(ped) and not isPedDead(ped) then
            local ai = getElementData(ped, "morozovka:ai")
            if type(ai) == "table" and type(ai.points) == "table" and #ai.points >= 2 then
                local held = false
                if ai.kind == "drive" then
                    held = drivePed(ped, ai.points) and true or false
                else
                    walkPed(ped, ai.points)
                    held = true
                end
                if held then
                    seen[ped] = true
                end
            end
        end
    end
    for ped in pairs(active) do
        if not seen[ped] then
            releasePed(ped)
            if not isElement(ped) then
                steer[ped] = nil
            end
        end
    end
    active = seen
end)

addEventHandler("onClientElementDestroy", root, function()
    steer[source] = nil
    active[source] = nil
end)

addEventHandler("onClientResourceStop", resourceRoot, function()
    for ped in pairs(active) do
        releasePed(ped)
    end
end)
