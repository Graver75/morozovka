-- Десять машин с водителями. Создаются один раз на старте ресурса.
-- Улица Мира (primary), Рабочего Батальона / Чекалова (secondary)
-- и короткий проезд перед длинным фасадом Хесина 21.
-- Полотно около z=20.15. Центр кузова — z=21.4, не меньше 1.2 м над полотном.
-- Сервер ставит машину и пишет маршрут. Едет клиент, без setElementPosition.
-- Уничтоженную машину заново не создаём.

local ROAD_Z = 21.4
local END_MARGIN = 14

-- Игрок и припаркованный Infernus. Сюда машины не ставим.
local BLOCKED = {
    {191.59, -365.44, 4},
    {190.99, -390.28, 6},
}

local routes = {
    {
        name = "улица Мира",
        kind = "primary",
        lane = 2.6,
        half = 6.4,
        points = {
            {-1.7, 787.9}, {-27.0, 756.8}, {-52.4, 726.0}, {-78.0, 695.2},
            {-103.6, 664.5}, {-129.1, 633.7}, {-154.8, 603.0}, {-180.6, 572.4},
            {-206.2, 541.8}, {-231.9, 511.1}, {-257.6, 480.4}, {-283.3, 449.8},
            {-309.0, 419.1}, {-334.7, 388.5}, {-360.4, 357.8}, {-386.0, 327.1},
            {-411.7, 296.5}, {-437.4, 265.8}, {-463.1, 235.1}, {-488.8, 204.5},
            {-514.5, 173.8}, {-540.1, 143.1}, {-565.8, 112.5}, {-591.5, 81.8},
            {-617.2, 51.1}, {-642.9, 20.5}, {-668.5, -10.2}, {-694.0, -41.0},
            {-719.6, -71.8}, {-745.1, -102.6}, {-771.9, -132.3}, {-797.7, -162.8},
            {-823.4, -193.5}, {-849.2, -224.0}, {-875.2, -254.5}, {-900.9, -285.2},
            {-926.6, -315.8}, {-952.4, -346.3}, {-977.8, -377.3}, {-1003.0, -408.3},
            {-1028.7, -439.0}, {-1054.5, -469.5}, {-1080.6, -499.9}, {-1106.4, -530.4},
            {-1132.3, -560.9}, {-1158.1, -591.4}, {-1183.9, -622.0}, {-1209.7, -652.6},
            {-1235.5, -683.1}, {-1261.3, -713.7}, {-1287.1, -744.3}, {-1313.0, -774.8},
            {-1338.9, -805.3}, {-1364.7, -835.8}, {-1390.6, -866.3}, {-1416.5, -896.8},
            {-1442.3, -927.3}, {-1468.2, -957.8}, {-1494.0, -988.4}, {-1519.9, -1018.9},
        },
    },
    {
        name = "улица Рабочего Батальона",
        kind = "secondary",
        lane = 2.4,
        half = 5.4,
        points = {
            {-1734.4, -32.2}, {-1694.5, -34.4}, {-1654.6, -36.4}, {-1614.7, -39.3},
            {-1574.8, -42.2}, {-1534.9, -44.8}, {-1494.9, -47.5}, {-1455.0, -50.1},
            {-1415.1, -52.1}, {-1375.1, -54.1}, {-1335.2, -56.2}, {-1295.2, -58.4},
            {-1255.3, -60.8}, {-1215.4, -63.2}, {-1175.5, -65.7}, {-1135.5, -68.1},
            {-1095.6, -70.7}, {-1055.7, -73.2}, {-1016.0, -71.2}, {-982.6, -49.9},
            {-953.9, -22.2}, {-939.3, 14.4}, {-932.0, 53.7}, {-925.0, 93.1},
            {-918.0, 132.5}, {-911.0, 171.8}, {-903.9, 211.2},
        },
    },
    {
        name = "проезд у Хесина 21",
        kind = "residential",
        lane = 0,
        half = 3.0,
        margin = 6,
        points = {
            {199.80, -383.67}, {192.90, -377.89}, {186.00, -372.11},
            {179.10, -366.33}, {172.21, -360.55},
        },
    },
}

local fleet = {
    {route = 1, model = 445, skin = 7, color = {225, 225, 225}, fraction = 0.12, dir = 1},
    {route = 1, model = 426, skin = 10, color = {32, 32, 32}, fraction = 0.36, dir = -1},
    {route = 1, model = 420, skin = 12, color = {240, 210, 40}, fraction = 0.58, dir = 1},
    {route = 1, model = 560, skin = 14, color = {36, 72, 150}, fraction = 0.82, dir = -1},
    {route = 2, model = 405, skin = 19, color = {170, 36, 36}, fraction = 0.15, dir = 1},
    {route = 2, model = 421, skin = 21, color = {28, 96, 48}, fraction = 0.38, dir = -1},
    {route = 2, model = 507, skin = 15, color = {150, 150, 158}, fraction = 0.62, dir = 1},
    {route = 2, model = 551, skin = 9, color = {92, 58, 36}, fraction = 0.84, dir = -1},
    {route = 3, model = 529, skin = 26, color = {210, 210, 214}, fraction = 0.22, dir = 1},
    {route = 3, model = 540, skin = 27, color = {48, 72, 96}, fraction = 0.68, dir = -1},
}

local cars = {}

local function measure(points)
    local cum = {0}
    for i = 1, #points - 1 do
        local dx = points[i + 1][1] - points[i][1]
        local dy = points[i + 1][2] - points[i][2]
        cum[i + 1] = cum[i] + math.sqrt(dx * dx + dy * dy)
    end
    return cum, cum[#cum]
end

local function heading(dx, dy)
    local rot = math.deg(math.atan2(-dx, dy))
    if rot < 0 then
        rot = rot + 360
    end
    return rot
end

local function pointAlong(route, dist)
    local points = route.points
    local cum = route.cum
    if dist < 0 then
        dist = 0
    elseif dist > route.length then
        dist = route.length
    end
    local index = 1
    while index < #points - 1 and cum[index + 1] < dist do
        index = index + 1
    end
    local span = cum[index + 1] - cum[index]
    local t = 0
    if span > 0.001 then
        t = (dist - cum[index]) / span
    end
    local ax, ay = points[index][1], points[index][2]
    local bx, by = points[index + 1][1], points[index + 1][2]
    return ax + (bx - ax) * t, ay + (by - ay) * t, bx - ax, by - ay
end

local function lanePoint(route, dist, dir)
    local x, y, dx, dy = pointAlong(route, dist)
    local len = math.sqrt(dx * dx + dy * dy)
    if len < 0.001 then
        return x, y, 0
    end
    dx, dy = dx / len, dy / len
    if dir < 0 then
        dx, dy = -dx, -dy
    end
    local rx, ry = dy * route.lane, -dx * route.lane
    return x + rx, y + ry, heading(dx, dy)
end

local function project(route, x, y)
    local best = 1e12
    local along = 0
    local points = route.points
    local cum = route.cum
    for i = 1, #points - 1 do
        local ax, ay = points[i][1], points[i][2]
        local bx, by = points[i + 1][1], points[i + 1][2]
        local dx, dy = bx - ax, by - ay
        local span = dx * dx + dy * dy
        local t = 0
        if span > 1e-6 then
            t = ((x - ax) * dx + (y - ay) * dy) / span
            if t < 0 then
                t = 0
            elseif t > 1 then
                t = 1
            end
        end
        local px = ax + dx * t
        local py = ay + dy * t
        local miss = (px - x) * (px - x) + (py - y) * (py - y)
        if miss < best then
            best = miss
            along = cum[i] + math.sqrt(span) * t
        end
    end
    return along, math.sqrt(best)
end

local function blocked(x, y)
    for i = 1, #BLOCKED do
        local spot = BLOCKED[i]
        local dx = x - spot[1]
        local dy = y - spot[2]
        if dx * dx + dy * dy < spot[3] * spot[3] then
            return true
        end
    end
    return false
end

local function appendLane(path, route, dir)
    local margin = route.margin or END_MARGIN
    local lastX, lastY
    local from, to, step
    if dir >= 0 then
        from, to, step = 1, #route.points, 1
    else
        from, to, step = #route.points, 1, -1
    end
    for i = from, to, step do
        local dist = route.cum[i]
        if dist < margin then
            dist = margin
        elseif dist > route.length - margin then
            dist = route.length - margin
        end
        local x, y = lanePoint(route, dist, dir)
        if not lastX or (x - lastX) * (x - lastX) + (y - lastY) * (y - lastY) > 1 then
            path[#path + 1] = {x, y}
            lastX, lastY = x, y
        end
    end
end

local function drivePath(route, dir)
    local path = {}
    appendLane(path, route, dir)
    appendLane(path, route, -dir)
    return path
end

local function prepareRoutes()
    for i = 1, #routes do
        local route = routes[i]
        route.cum, route.length = measure(route.points)
    end
end

local function spawnOne(spec)
    local route = routes[spec.route]
    local margin = route.margin or END_MARGIN
    local span = route.length - margin * 2
    local dist = margin + span * spec.fraction
    local z = ROAD_Z
    local x, y, rot = lanePoint(route, dist, spec.dir)
    if blocked(x, y) then
        dist = margin + span * ((spec.fraction + 0.2) % 1)
        x, y, rot = lanePoint(route, dist, spec.dir)
        if blocked(x, y) then
            return
        end
    end
    local vehicle = createVehicle(spec.model, x, y, z, 0, 0, rot)
    local ped = createPed(spec.skin, x, y, z, rot)
    if not vehicle or not ped then
        if isElement(vehicle) then
            destroyElement(vehicle)
        end
        if isElement(ped) then
            destroyElement(ped)
        end
        return
    end
    setElementInterior(vehicle, 0)
    setElementDimension(vehicle, 0)
    setElementInterior(ped, 0)
    setElementDimension(ped, 0)
    setElementFrozen(vehicle, false)
    setElementFrozen(ped, false)
    setVehicleEngineState(vehicle, true)
    local color = spec.color
    setVehicleColor(vehicle, color[1], color[2], color[3], color[1], color[2], color[3])
    warpPedIntoVehicle(ped, vehicle, 0)
    setElementData(ped, "morozovka:ai", {kind = "drive", points = drivePath(route, spec.dir)})
    cars[#cars + 1] = {vehicle = vehicle, ped = ped}
end

local function spawnTraffic()
    if #cars > 0 then
        return
    end
    prepareRoutes()
    for i = 1, #fleet do
        spawnOne(fleet[i])
    end
    outputServerLog(string.format("morozovka: traffic %d cars with drivers", #cars))
end

local function clearTraffic()
    for i = 1, #cars do
        local car = cars[i]
        if isElement(car.ped) then
            destroyElement(car.ped)
        end
        if isElement(car.vehicle) then
            destroyElement(car.vehicle)
        end
    end
    cars = {}
end

addEventHandler("onResourceStart", resourceRoot, spawnTraffic)
addEventHandler("onResourceStop", resourceRoot, clearTraffic)
