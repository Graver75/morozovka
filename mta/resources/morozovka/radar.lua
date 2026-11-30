-- North-up plan of the ground tiles. The image is that same rectangle:
-- x -1950..1350 left to right, y 1050..-1350 top to bottom (north up).
local MIN_X, MAX_X = -1950, 1350
local MIN_Y, MAX_Y = -1350, 1050
local SPAN_X = MAX_X - MIN_X
local SPAN_Y = MAX_Y - MIN_Y

local mapTex
local mapShader
local arrowTex
local readySent = false
local bigMap = false
local f11Down = false
-- 1 shows the whole 3300 m. The circle is only ~180 px, so that scale paints
-- nearby paths onto grass. Stay close enough that one pixel is a few metres.
local zoom = 14
local ZOOM_MIN = 5
local ZOOM_MAX = 40
local hinted = false

local SHADER = [[
texture gTexture;
sampler Sampler0 = sampler_state
{
    Texture = (gTexture);
    MinFilter = Linear;
    MagFilter = Linear;
    AddressU = Clamp;
    AddressV = Clamp;
};
float4 rect;
float4 view;
float4 Pixel(float2 uv : TEXCOORD0) : COLOR0
{
    float2 d = uv - float2(0.5, 0.5);
    if (dot(d, d) > 0.25)
        return float4(0.0, 0.0, 0.0, 0.0);
    float2 mapUv = (uv - rect.xy) / rect.zw;
    mapUv = clamp(mapUv, 0.0, 1.0);
    float2 texUv = view.xy + mapUv * view.zw;
    return tex2D(Sampler0, texUv);
}
technique tec
{
    pass P0
    {
        PixelShader = compile ps_2_0 Pixel();
    }
}
]]

local function hideDefaultRadar()
    setPlayerHudComponentVisible("radar", false)
end

local function showHint()
    if hinted then
        return
    end
    hinted = true
    outputChatBox("Колесо — масштаб радара. F11 — карта.", 255, 255, 255)
end

local function adjustZoom(direction)
    local step = 1.2
    local nextZoom = zoom * step
    if direction < 0 then
        nextZoom = zoom / step
    end
    if nextZoom < ZOOM_MIN then
        nextZoom = ZOOM_MIN
    end
    if nextZoom > ZOOM_MAX then
        nextZoom = ZOOM_MAX
    end
    zoom = nextZoom
end

local function radarDisc()
    local sx, sy = guiGetScreenSize()
    local mulX = sx / 640
    local mulY = sy / 448
    local size = 94 * mulY
    local x = 40 * mulX
    local y = sy - (40 * mulY) - size
    return x, y, size
end

local function imageRect(x, y, size)
    -- Cover the disc. The circle mask is the only clip; the plan is not letterboxed inside it.
    local aspect = SPAN_X / SPAN_Y
    local mapW, mapH
    if aspect >= 1 then
        mapH = size
        mapW = size * aspect
    else
        mapW = size
        mapH = size / aspect
    end
    local grow = (size + 2) / size
    mapW = mapW * grow
    mapH = mapH * grow
    local mapX = x + (size - mapW) * 0.5
    local mapY = y + (size - mapH) * 0.5
    return mapX, mapY, mapW, mapH
end

local function viewWindow(px, py)
    local viewW = SPAN_X / zoom
    local viewH = SPAN_Y / zoom
    local left = px - viewW * 0.5
    local top = py + viewH * 0.5
    if left < MIN_X then
        left = MIN_X
    end
    if left + viewW > MAX_X then
        left = MAX_X - viewW
    end
    if top > MAX_Y then
        top = MAX_Y
    end
    if top - viewH < MIN_Y then
        top = MIN_Y + viewH
    end
    local u0 = (left - MIN_X) / SPAN_X
    local v0 = (MAX_Y - top) / SPAN_Y
    return left, top, viewW, viewH, u0, v0, viewW / SPAN_X, viewH / SPAN_Y
end

local function pointOnMap(wx, wy, left, top, viewW, viewH, mapX, mapY, mapW, mapH)
    local u = (wx - left) / viewW
    local v = (top - wy) / viewH
    if u < 0 then u = 0 elseif u > 1 then u = 1 end
    if v < 0 then v = 0 elseif v > 1 then v = 1 end
    return mapX + u * mapW, mapY + v * mapH
end

local function cameraHeading()
    local cx, cy, _, lx, ly = getCameraMatrix()
    return math.deg(math.atan2(lx - cx, ly - cy))
end

local function notifyReady()
    if readySent then
        return
    end
    readySent = true
    triggerServerEvent("morozovka:radarReady", localPlayer)
end

local function drawRing(cx, cy, radius)
    local steps = 48
    local prevX, prevY
    for i = 0, steps do
        local a = (i / steps) * math.pi * 2
        local px = cx + math.cos(a) * radius
        local py = cy + math.sin(a) * radius
        if prevX then
            dxDrawLine(prevX, prevY, px, py, tocolor(0, 0, 0, 220), 2)
        end
        prevX, prevY = px, py
    end
end

local function drawArrow(bx, by, blip)
    if arrowTex then
        dxDrawImage(bx - blip * 0.5, by - blip * 0.5, blip, blip, arrowTex, cameraHeading(), 0, 0, tocolor(255, 255, 255, 255))
    else
        dxDrawRectangle(bx - 3, by - 3, 6, 6, tocolor(255, 255, 255, 255))
    end
end

local function drawBigMap()
    local sx, sy = guiGetScreenSize()
    dxDrawRectangle(0, 0, sx, sy, tocolor(18, 28, 16, 255))
    local margin = 36
    local maxW = sx - margin * 2
    local maxH = sy - margin * 2
    local aspect = SPAN_X / SPAN_Y
    local mapW = maxW
    local mapH = mapW / aspect
    if mapH > maxH then
        mapH = maxH
        mapW = mapH * aspect
    end
    local mapX = (sx - mapW) * 0.5
    local mapY = (sy - mapH) * 0.5
    dxDrawImage(mapX, mapY, mapW, mapH, mapTex)
    dxDrawText("N", mapX, mapY + 6, mapX + mapW, mapY + 28, tocolor(255, 255, 255, 230), 1.2, "default-bold", "center", "top")
    local px, py = getElementPosition(localPlayer)
    local bx, by = pointOnMap(px, py, MIN_X, MAX_Y, SPAN_X, SPAN_Y, mapX, mapY, mapW, mapH)
    drawArrow(bx, by, math.max(22, mapH * 0.035))
end

local function drawRadar()
    if not mapTex then
        return
    end
    hideDefaultRadar()
    if bigMap then
        drawBigMap()
        return
    end
    local x, y, size = radarDisc()
    if size < 8 then
        return
    end
    local mapX, mapY, mapW, mapH = imageRect(x, y, size)
    local px, py = getElementPosition(localPlayer)
    local left, top, viewW, viewH, u0, v0, uSpan, vSpan = viewWindow(px, py)
    if mapShader then
        dxSetShaderValue(mapShader, "rect", (mapX - x) / size, (mapY - y) / size, mapW / size, mapH / size)
        dxSetShaderValue(mapShader, "view", u0, v0, uSpan, vSpan)
        dxDrawImage(x, y, size, size, mapShader)
    else
        local texW, texH = dxGetMaterialSize(mapTex)
        dxDrawImageSection(mapX, mapY, mapW, mapH, u0 * texW, v0 * texH, uSpan * texW, vSpan * texH, mapTex)
    end
    local cx = x + size * 0.5
    local cy = y + size * 0.5
    drawRing(cx, cy, size * 0.5 - 1)
    dxDrawText("N", x, y + size * 0.02, x + size, y + size * 0.16, tocolor(255, 255, 255, 230), 1, "default-bold", "center", "top")
    local bx, by = pointOnMap(px, py, left, top, viewW, viewH, mapX, mapY, mapW, mapH)
    drawArrow(bx, by, math.max(12, size * 0.09))
end

local function onKey(button, press)
    if button == "F11" then
        cancelEvent()
        if press then
            if not f11Down then
                f11Down = true
                bigMap = not bigMap
            end
        else
            f11Down = false
        end
        return
    end
    if button == "escape" and bigMap then
        cancelEvent()
        if press then
            bigMap = false
        end
        return
    end
    if not press then
        return
    end
    if isChatBoxInputActive() or isConsoleActive() then
        return
    end
    if button == "mouse_wheel_up" then
        adjustZoom(1)
    elseif button == "mouse_wheel_down" then
        adjustZoom(-1)
    end
end

addEventHandler("onClientResourceStart", resourceRoot, function()
    hideDefaultRadar()
    if fileExists("radar/map.png") then
        mapTex = dxCreateTexture("radar/map.png", "argb", true, "clamp")
    end
    if fileExists("radar/arrow.png") then
        arrowTex = dxCreateTexture("radar/arrow.png", "argb", true, "clamp")
    end
    if mapTex then
        mapShader = dxCreateShader(SHADER)
        if mapShader then
            dxSetShaderValue(mapShader, "gTexture", mapTex)
            dxSetShaderValue(mapShader, "view", 0, 0, 1, 1)
        else
            outputDebugString("morozovka radar: circle shader failed, drawing the plan as a rectangle", 2)
        end
        showHint()
        notifyReady()
    else
        outputDebugString("morozovka radar: radar/map.png did not load", 1)
        outputChatBox("Морозовка: карта радара не загрузилась", 255, 80, 80)
    end
end)

addEventHandler("onClientRender", root, drawRadar)
addEventHandler("onClientKey", root, onKey, true, "high")
addEventHandler("onClientRestore", root, hideDefaultRadar)
addEventHandler("onClientPlayerSpawn", localPlayer, hideDefaultRadar)

addEventHandler("onClientResourceStop", resourceRoot, function()
    setPlayerHudComponentVisible("radar", true)
    bigMap = false
    if mapShader then
        destroyElement(mapShader)
    end
    if mapTex then
        destroyElement(mapTex)
    end
    if arrowTex then
        destroyElement(arrowTex)
    end
end)

setTimer(function()
    if mapTex then
        hideDefaultRadar()
    end
end, 400, 0)
