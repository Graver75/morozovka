-- Хесина 21, длинный фасад: игрок у входа, лицом к проезду. Infernus — один раз на старте.
local spawnX, spawnY, spawnZ, spawnRot = 191.59, -365.44, 23, 220
local infernusX, infernusY, infernusZ, infernusRot = 190.99, -390.28, 21, 94

-- Обычные пешеходы, без сюжетных моделей. Создаются один раз на старте ресурса.
-- Дальше их ведёт клиент (setPedControlState), сервер позицию не трогает.
local PED_SKINS = {7, 10, 14, 15, 17, 18, 19, 20, 21, 22, 23, 24, 25, 28, 29, 30, 11, 12, 13, 16}
-- Земля на z=20, спавн игрока на z=23. Полотно около z=20.15.
-- Ступни на z=21.2, чтобы пед стоял на дороге, а не в ней.
-- Короткие отрезки только primary/secondary, 2 м от оси, внутри контура посёлка.
local PED_Z = 21.2
local pedRoutes = {
    -- улица Мира, primary
    {points = {{116.07, 925.70}, {108.37, 916.49}, {100.67, 907.29}, {92.98, 898.08}}},
    {points = {{-40.38, 743.66}, {-48.00, 734.39}, {-55.66, 725.17}, {-63.34, 715.94}}},
    {points = {{-193.61, 553.74}, {-201.31, 544.54}, {-209.02, 535.34}, {-216.72, 526.14}}},
    {points = {{-350.78, 372.33}, {-358.49, 363.13}, {-366.20, 353.93}, {-373.90, 344.73}}},
    {points = {{-501.82, 185.77}, {-509.53, 176.57}, {-517.23, 167.37}, {-524.93, 158.17}}},
    {points = {{-658.97, 4.33}, {-666.66, -4.90}, {-674.32, -14.13}, {-681.99, -23.36}}},
    {points = {{-813.32, -184.62}, {-821.05, -193.81}, {-828.79, -202.98}, {-836.53, -212.15}}},
    {points = {{-970.95, -365.69}, {-978.51, -375.01}, {-986.07, -384.32}, {-993.63, -393.64}}},
    -- улица Скворцова, secondary
    {points = {{-836.80, 210.46}, {-830.90, 199.77}, {-825.90, 188.64}, {-822.09, 177.26}}},
    {points = {{-802.18, 66.88}, {-799.95, 55.09}, {-797.72, 43.30}, {-795.48, 31.51}}},
    {points = {{-771.26, -77.90}, {-769.10, -89.72}, {-767.00, -101.53}, {-764.90, -113.35}}},
    -- улица Чекалова, secondary
    {points = {{-957.77, -30.11}, {-950.17, -20.83}, {-943.70, -10.34}, {-939.90, 1.49}}},
    {points = {{-931.30, 69.21}, {-929.20, 81.02}, {-927.09, 92.83}, {-924.98, 104.65}}},
    {points = {{-909.12, 170.91}, {-907.14, 182.75}, {-905.16, 194.59}, {-902.91, 206.30}}},
    -- улица Рабочего Батальона, secondary, восточный кусок у Чекалова
    {points = {{-1629.73, -36.12}, {-1617.76, -37.02}, {-1605.79, -37.93}, {-1593.83, -38.84}}},
    {points = {{-1007.02, -69.88}, {-996.48, -63.39}, {-987.06, -55.95}, {-977.72, -48.28}}},
    -- Проезжая часть перед длинным фасадом Хесина 21, в пределах 40 м от двери.
    -- Полотно около z=20.15. Ступни на PED_Z, выше полотна.
    {points = {{199.75, -379.06}, {195.15, -375.21}, {190.55, -371.35}, {185.95, -367.50}}},
    {points = {{195.15, -375.21}, {190.55, -371.35}, {185.95, -367.50}, {181.35, -363.64}}},
    {points = {{190.55, -371.35}, {185.95, -367.50}, {181.35, -363.64}, {176.75, -359.79}}},
    {points = {{185.95, -367.50}, {181.35, -363.64}, {176.75, -359.79}, {172.15, -355.94}}},
}

local walkersSpawned = false

local function faceAngle(x1, y1, x2, y2)
    local angle = -math.deg(math.atan2(x2 - x1, y2 - y1))
    if angle < 0 then
        angle = angle + 360
    end
    return angle
end

local function pingpong(points)
    local path = {}
    for i = 1, #points do
        path[#path + 1] = points[i]
    end
    for i = #points - 1, 2, -1 do
        path[#path + 1] = points[i]
    end
    return path
end

local function createWalkers()
    if walkersSpawned then
        return
    end
    walkersSpawned = true
    local count = 0
    for i = 1, #pedRoutes do
        local route = pedRoutes[i]
        local path = pingpong(route.points)
        local origin = path[1]
        local nxt = path[2]
        local ped = createPed(PED_SKINS[i], origin[1], origin[2], PED_Z, faceAngle(origin[1], origin[2], nxt[1], nxt[2]), true)
        if ped then
            setElementInterior(ped, 0)
            setElementDimension(ped, 0)
            setElementFrozen(ped, false)
            setElementData(ped, "morozovka:ai", {kind = "walk", points = path})
            count = count + 1
        end
    end
    outputServerLog(string.format("morozovka: pedestrians %d", count))
end

local function readJson(path)
    if not fileExists(path) then
        return {}
    end
    local handle = fileOpen(path)
    if not handle then
        return {}
    end
    local raw = fileRead(handle, fileGetSize(handle))
    fileClose(handle)
    local data = fromJSON(raw)
    if type(data) ~= "table" then
        return {}
    end
    return data
end

local function clearWorld()
    for i = 321, 18630 do
        removeWorldModel(i, 3500, 0, 0, 20)
    end
end

local function setupWater()
    setWaterLevel(-10000)
    createWater(-3000, -3000, 0, 3000, -3000, 0, -3000, 3000, 0, 3000, 3000, 0)
    setWaveHeight(0)
end

local function setupWorld()
    setGameType("morozovka")
    setMapName("Посёлок имени Морозова")
    setTime(12, 0)
    setMinuteDuration(0)
    setWeather(0)
    setGravity(0.008)
    setGameSpeed(1)
end

local function spawnVillage(player)
    if not isElement(player) then
        return
    end
    spawnPlayer(player, spawnX, spawnY, spawnZ, spawnRot, 0, 0, 0)
    setElementFrozen(player, false)
    setElementInterior(player, 0)
    setElementDimension(player, 0)
    fadeCamera(player, true)
    setCameraTarget(player, player)
    outputChatBox("Посёлок имени Морозова", player, 255, 255, 255)
end

local function countPlacements()
    local objects = getElementsByType("object", resourceRoot)
    local linked, seen = 0, {}
    for i = 1, #objects do
        local obj = objects[i]
        local stem = (getElementID(obj) or ""):match("%(([%w_]+)%)")
        local id = getElementModel(obj)
        if stem and id and not seen[id] then
            if fileExists("models/buildings/" .. stem .. ".dff") or fileExists("models/ground/" .. stem .. ".dff") then
                seen[id] = true
                linked = linked + 1
            end
        end
    end
    local jsonRows = #readJson("placements/buildings.json") + #readJson("placements/ground.json")
    return #objects, linked, jsonRows
end

addEventHandler("onResourceStart", resourceRoot, function()
    clearWorld()
    setupWater()
    setupWorld()
    createVehicle(411, infernusX, infernusY, infernusZ, 0, 0, infernusRot)
    createWalkers()
    local objects, linked, jsonRows = countPlacements()
    outputServerLog(string.format(
        "morozovka: started, map objects %d, models linked %d, json rows %d, spawn %.2f %.2f %.2f",
        objects, linked, jsonRows, spawnX, spawnY, spawnZ
    ))
    local players = getElementsByType("player")
    for i = 1, #players do
        spawnVillage(players[i])
    end
end)

addEventHandler("onPlayerResourceStart", root, function(started)
    if started ~= resource then
        return
    end
    spawnVillage(source)
end)

addEventHandler("onPlayerWasted", root, function()
    local player = source
    setTimer(function()
        if isElement(player) then
            spawnVillage(player)
        end
    end, 1000, 1)
end)

setTimer(function()
    local players = getElementsByType("player")
    for i = 1, #players do
        local player = players[i]
        if isElement(player) and not isPedDead(player) then
            local _, _, z = getElementPosition(player)
            if z < 5 then
                setElementPosition(player, spawnX, spawnY, spawnZ)
                setElementVelocity(player, 0, 0, 0)
                setElementInterior(player, 0)
                setElementDimension(player, 0)
                setCameraTarget(player, player)
            end
        end
    end
end, 1000, 0)

addEvent("morozovka:radarReady", true)
addEventHandler("morozovka:radarReady", root, function()
    outputServerLog("morozovka: radar client started")
end)
