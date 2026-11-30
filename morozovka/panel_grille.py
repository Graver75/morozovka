"""Нижнее окно Хесина 21: широкая тройная рама и бледная ромбовидная решётка.

Рисунок свой, не снимок. Первая строка буфера — верх окна.
"""

from __future__ import annotations

import math

WIDTH = 256
HEIGHT = 160
_FRAME = 5
_BAR = 6
# Фрамуга низкая, нижние стёкла выше. Перемычка на трети высоты, через все створки.
_UPPER = (_FRAME, 53)
_RAIL = (53, 59)
_LOWER = (59, HEIGHT - _FRAME)
_ACROSS = 3
_UP_ROWS = 2
_DOWN_ROWS = 4
_ROD = 0.58
_SOFT = 0.3


def grille_rgba() -> tuple[int, int, bytes]:
    """256, 160, RGBA. Первая строка буфера — верх окна."""
    buf = bytearray(WIDTH * HEIGHT * 4)
    spans = _pane_spans()
    for index, (x0, x1) in enumerate(spans):
        _paint_pane(buf, x0, _UPPER[0], x1, _UPPER[1], index, _UP_ROWS)
        _paint_pane(buf, x0, _LOWER[0], x1, _LOWER[1], index, _DOWN_ROWS)
    for x0, x1 in _gaps(spans):
        _vertical_bar(buf, x0, x1, _UPPER[0], _LOWER[1])
    _horizontal_bar(buf, _FRAME, WIDTH - _FRAME, _RAIL[0], _RAIL[1])
    _frame(buf)
    return WIDTH, HEIGHT, bytes(buf)


def _pane_spans() -> list[tuple[int, int]]:
    inner = WIDTH - 2 * _FRAME
    bars = 2
    pane = (inner - bars * _BAR) // 3
    spans = []
    x = _FRAME
    for index in range(3):
        spans.append((x, x + pane))
        x += pane
        if index < bars:
            x += _BAR
    return spans


def _gaps(spans: list[tuple[int, int]]) -> list[tuple[int, int]]:
    return [(left[1], right[0]) for left, right in zip(spans, spans[1:])]


def _paint_pane(
    buf: bytearray,
    x0: int,
    y0: int,
    x1: int,
    y1: int,
    index: int,
    rows: int,
) -> None:
    width = x1 - x0
    height = y1 - y0
    hx = (width / _ACROSS) * 0.5
    hy = (height / rows) * 0.5
    for y in range(y0, y1):
        oy = y + 0.5 - y0
        fy = oy / height
        for x in range(x0, x1):
            ox = x + 0.5 - x0
            fx = ox / width
            color = _glass(x, y, fx, fy, index)
            dist = _rod_distance(ox, oy, hx, hy)
            outer = _ROD + _SOFT
            if dist < outer:
                cover = min(1.0, (outer - dist) / (2.0 * _SOFT))
                bar = _rod_color(dist)
                color = _mix(color[0], color[1], color[2], bar[0], bar[1], bar[2], cover * 0.72)
            _put(buf, x, y, color)


def _rod_distance(ox: float, oy: float, hx: float, hy: float) -> float:
    scale = math.hypot(1.0 / hx, 1.0 / hy)
    forward = ox / hx + oy / hy
    backward = ox / hx - oy / hy
    return min(_to_odd(forward), _to_odd(backward)) / scale


def _to_odd(value: float) -> float:
    shifted = (value - 1.0) * 0.5
    nearest = round(shifted)
    return abs(value - (2.0 * nearest + 1.0))


def _rod_color(dist: float) -> tuple[float, float, float]:
    blend = min(1.0, dist / _ROD) if _ROD else 1.0
    return _mix(196, 200, 198, 184, 190, 192, blend)


def _glass(
    x: int,
    y: int,
    fx: float,
    fy: float,
    index: int,
) -> tuple[float, float, float]:
    lift = 1.0 - fy
    red = 168 + 8 * lift
    green = 180 + 7 * lift
    blue = 194 + 6 * lift
    gleam = math.exp(-((fx - 0.38) ** 2) / 0.08 - ((fy - 0.28) ** 2) / 0.1)
    red, green, blue = _mix(red, green, blue, 188, 198, 208, 0.18 * gleam)
    cloud = _grain(x + 13, y + 5, 16)
    fine = _grain(x, y, 5)
    red += cloud * 5 + fine * 2
    green += cloud * 5 + fine * 2
    blue += cloud * 4 + fine * 2
    if index == 1:
        red += 1
        green += 2
        blue += 2
    elif index == 2:
        red -= 1
        blue += 2
    return red, green, blue


def _mix(
    red: float,
    green: float,
    blue: float,
    target_red: float,
    target_green: float,
    target_blue: float,
    amount: float,
) -> tuple[float, float, float]:
    return (
        red + (target_red - red) * amount,
        green + (target_green - green) * amount,
        blue + (target_blue - blue) * amount,
    )


def _grain(x: int, y: int, cell: int) -> float:
    x0, y0 = x // cell, y // cell
    fx = (x % cell) / cell
    fy = (y % cell) / cell
    fx = fx * fx * (3.0 - 2.0 * fx)
    fy = fy * fy * (3.0 - 2.0 * fy)
    top = _cell(x0, y0) * (1.0 - fx) + _cell(x0 + 1, y0) * fx
    bottom = _cell(x0, y0 + 1) * (1.0 - fx) + _cell(x0 + 1, y0 + 1) * fx
    return top * (1.0 - fy) + bottom * fy - 0.5


def _cell(x: int, y: int) -> float:
    value = (x * 374761393 + y * 668265263) & 0xFFFFFFFF
    value = ((value ^ (value >> 13)) * 1274126177) & 0xFFFFFFFF
    return (value & 1023) / 1023.0


def _vertical_bar(buf: bytearray, x0: int, x1: int, y0: int, y1: int) -> None:
    tones = (
        (206, 210, 208),
        (200, 204, 202),
        (194, 198, 196),
        (188, 192, 190),
        (182, 186, 186),
        (176, 182, 184),
    )
    for y in range(y0, y1):
        for offset, x in enumerate(range(x0, x1)):
            _put(buf, x, y, tones[min(offset, len(tones) - 1)])


def _horizontal_bar(buf: bytearray, x0: int, x1: int, y0: int, y1: int) -> None:
    tones = (
        (208, 212, 210),
        (202, 206, 204),
        (196, 200, 198),
        (190, 194, 192),
        (184, 188, 188),
        (176, 182, 184),
    )
    for offset, y in enumerate(range(y0, y1)):
        tone = tones[min(offset, len(tones) - 1)]
        for x in range(x0, x1):
            _put(buf, x, y, tone)


def _frame(buf: bytearray) -> None:
    top = (
        (188, 192, 190),
        (208, 212, 210),
        (202, 206, 204),
        (194, 198, 196),
        (180, 186, 186),
    )
    bottom = (
        (180, 186, 186),
        (192, 196, 194),
        (198, 202, 200),
        (188, 192, 190),
        (174, 180, 182),
    )
    left = (
        (188, 192, 190),
        (206, 210, 208),
        (198, 202, 200),
        (188, 192, 190),
        (178, 184, 184),
    )
    right = (
        (178, 184, 184),
        (190, 194, 192),
        (196, 200, 198),
        (186, 190, 188),
        (172, 178, 180),
    )
    for y in range(HEIGHT):
        for offset, color in enumerate(left):
            _put(buf, offset, y, color)
        for offset, color in enumerate(right):
            _put(buf, WIDTH - _FRAME + offset, y, color)
    for x in range(WIDTH):
        for offset, color in enumerate(top):
            _put(buf, x, offset, color)
        for offset, color in enumerate(bottom):
            _put(buf, x, HEIGHT - _FRAME + offset, color)


def _put(buf: bytearray, x: int, y: int, color: tuple[float, float, float]) -> None:
    index = (y * WIDTH + x) * 4
    buf[index] = _clamp(color[0])
    buf[index + 1] = _clamp(color[1])
    buf[index + 2] = _clamp(color[2])
    buf[index + 3] = 255


def _clamp(value: float) -> int:
    return max(0, min(255, int(round(value))))
