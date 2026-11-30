"""Стекло окон Хесина 21. Рисунок свой, не снимок и не старая текстура."""

from __future__ import annotations

import math

_DOUBLE = 128
_FRAME = 3
_BAR = 4
# Узкое окно: горбылёк ниже середины, как на прежнем кадре.
_UPPER = (_FRAME, 77)
_RAIL = (77, 81)
_LOWER = (81, _DOUBLE - _FRAME)
_VBAR = (
    (214, 222, 214),
    (176, 186, 178),
    (142, 152, 146),
    (92, 102, 96),
)
_HBAR = (
    (232, 236, 228),
    (204, 214, 206),
    (162, 172, 164),
    (96, 106, 100),
)


def triple_rgba() -> tuple[int, int, bytes]:
    """256, 160, RGBA. Первая строка буфера — верх окна (голова)."""
    width, height = 256, 160
    frame, bar = 5, 6
    # Одна перемычка выше середины: фрамуга около трети, низ около двух третей.
    upper = (frame, 53)
    rail = (53, 59)
    lower = (59, height - frame)
    return _window(
        3,
        width,
        height,
        frame,
        bar,
        upper,
        rail,
        lower,
        _wide_bar(_VBAR, bar),
        _wide_bar(_HBAR, bar),
        sheen=False,
    )


def double_rgba() -> tuple[int, int, bytes]:
    """128, 128, RGBA. Первая строка буфера — верх окна."""
    return _window(
        2,
        _DOUBLE,
        _DOUBLE,
        _FRAME,
        _BAR,
        _UPPER,
        _RAIL,
        _LOWER,
        _VBAR,
        _HBAR,
        sheen=True,
    )


def _window(
    sections: int,
    width: int,
    height: int,
    frame: int,
    bar: int,
    upper: tuple[int, int],
    rail: tuple[int, int],
    lower: tuple[int, int],
    vertical_tones: tuple[tuple[int, int, int], ...],
    horizontal_tones: tuple[tuple[int, int, int], ...],
    sheen: bool,
) -> tuple[int, int, bytes]:
    buf = bytearray(width * height * 4)
    spans = _pane_spans(sections, width, frame, bar)
    for index, (x0, x1) in enumerate(spans):
        _paint_pane(buf, width, x0, upper[0], x1, upper[1], index, sections, True, sheen)
        _paint_pane(buf, width, x0, lower[0], x1, lower[1], index, sections, False, sheen)
    for x0, x1 in _gaps(spans):
        _vertical_bar(buf, width, x0, x1, upper[0], lower[1], vertical_tones)
    _horizontal_bar(buf, width, frame, width - frame, rail[0], rail[1], horizontal_tones)
    _frame(buf, width, height, frame)
    return width, height, bytes(buf)


def _wide_bar(
    tones: tuple[tuple[int, int, int], ...],
    width: int,
) -> tuple[tuple[int, int, int], ...]:
    if width == len(tones):
        return tones
    last = len(tones) - 1
    picked = []
    for index in range(width):
        source = round(index * last / (width - 1))
        picked.append(tones[source])
    return tuple(picked)


def _pane_spans(sections: int, width: int, frame: int, bar: int) -> list[tuple[int, int]]:
    inner = width - 2 * frame
    bars = sections - 1
    pane = (inner - bars * bar) // sections
    spans = []
    x = frame
    for index in range(sections):
        spans.append((x, x + pane))
        x += pane
        if index < bars:
            x += bar
    return spans


def _gaps(spans: list[tuple[int, int]]) -> list[tuple[int, int]]:
    return [(left[1], right[0]) for left, right in zip(spans, spans[1:])]


def _paint_pane(
    buf: bytearray,
    width: int,
    x0: int,
    y0: int,
    x1: int,
    y1: int,
    index: int,
    sections: int,
    upper: bool,
    sheen: bool,
) -> None:
    pane_width = x1 - x0
    pane_height = y1 - y0
    for y in range(y0, y1):
        fy = (y - y0 + 0.5) / pane_height
        for x in range(x0, x1):
            fx = (x - x0 + 0.5) / pane_width
            _put(buf, width, x, y, _glass(x, y, fx, fy, index, sections, upper, sheen))


def _glass(
    x: int,
    y: int,
    fx: float,
    fy: float,
    index: int,
    sections: int,
    upper: bool,
    sheen: bool,
) -> tuple[int, int, int]:
    if upper:
        red = 30 + 10 * fy
        green = 46 + 12 * fy
        blue = 58 + 6 * fy
    else:
        red = 28 + 5 * (1.0 - fy)
        green = 40 + 7 * (1.0 - fy)
        blue = 46 + 4 * (1.0 - fy)
        belly = math.sin(math.pi * fx) * math.sin(math.pi * fy)
        red += 7 * belly
        green += 9 * belly
        blue += 6 * belly
    if upper and sheen:
        across = math.sin(math.pi * fx)
        center = 0.66 + index * 0.025
        band = math.exp(-((fy - center) ** 2) / 0.018) * (0.5 + 0.5 * across)
        gleam = math.exp(-((fx - 0.36) ** 2) / 0.045 - ((fy - 0.26) ** 2) / 0.035)
        red, green, blue = _mix(red, green, blue, 76, 114, 104, 0.74 * band)
        red, green, blue = _mix(red, green, blue, 96, 128, 122, 0.34 * gleam)
    elif upper:
        gleam = math.exp(-((fx - 0.36) ** 2) / 0.05 - ((fy - 0.32) ** 2) / 0.08)
        red, green, blue = _mix(red, green, blue, 90, 122, 116, 0.42 * gleam)
    elif fy < 0.18:
        lift = 1.0 - fy / 0.18
        red, green, blue = _mix(red, green, blue, 48, 66, 70, 0.22 * lift)
    if fx > 0.93:
        fall = (fx - 0.93) / 0.07
        red -= 7 * fall
        green -= 6 * fall
        blue -= 4 * fall
    cloud = _grain(x + 30, y + 17, 15)
    fine = _grain(x, y, 4)
    red += cloud * 9 + fine * 4
    green += cloud * 11 + fine * 4
    blue += cloud * 7 + fine * 3
    if sections == 3 and index == 1:
        red += 2
        green += 3
        blue += 2
    elif index == sections - 1:
        red -= 2
        blue += 2
    return _clamp(red), _clamp(green), _clamp(blue)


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


def _grain(x: int, y: int, cell: int = 5) -> float:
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


def _vertical_bar(
    buf: bytearray,
    width: int,
    x0: int,
    x1: int,
    y0: int,
    y1: int,
    tones: tuple[tuple[int, int, int], ...],
) -> None:
    for y in range(y0, y1):
        for offset, x in enumerate(range(x0, x1)):
            _put(buf, width, x, y, tones[min(offset, len(tones) - 1)])


def _horizontal_bar(
    buf: bytearray,
    width: int,
    x0: int,
    x1: int,
    y0: int,
    y1: int,
    tones: tuple[tuple[int, int, int], ...],
) -> None:
    for offset, y in enumerate(range(y0, y1)):
        tone = tones[min(offset, len(tones) - 1)]
        for x in range(x0, x1):
            _put(buf, width, x, y, tone)


def _frame(buf: bytearray, width: int, height: int, frame: int) -> None:
    if frame == 3:
        _frame_double(buf, width, height)
        return
    top = (
        (168, 176, 170),
        (190, 198, 192),
        (214, 220, 212),
        (186, 196, 188),
        (150, 160, 154),
    )
    bottom = (
        (150, 160, 154),
        (176, 186, 180),
        (186, 194, 188),
        (156, 166, 160),
        (124, 134, 128),
    )
    side = (
        (168, 176, 170),
        (196, 204, 198),
        (214, 220, 212),
        (170, 180, 174),
        (124, 134, 128),
    )
    for x in range(width):
        for offset, color in enumerate(top):
            _put(buf, width, x, offset, color)
        for offset, color in enumerate(bottom):
            _put(buf, width, x, height - frame + offset, color)
    for y in range(frame, height - frame):
        for offset, color in enumerate(side):
            _put(buf, width, offset, y, color)
            _put(buf, width, width - frame + offset, y, side[-1 - offset])


def _frame_double(buf: bytearray, width: int, height: int) -> None:
    outer = (168, 176, 170)
    face = (214, 220, 212)
    lip = (150, 160, 154)
    shadow = (124, 134, 128)
    for x in range(width):
        _put(buf, width, x, 0, outer)
        _put(buf, width, x, 1, face)
        _put(buf, width, x, 2, lip)
        _put(buf, width, x, height - 3, lip)
        _put(buf, width, x, height - 2, (186, 194, 188))
        _put(buf, width, x, height - 1, shadow)
    for y in range(_FRAME, height - _FRAME):
        _put(buf, width, 0, y, outer)
        _put(buf, width, 1, y, face)
        _put(buf, width, 2, y, lip)
        _put(buf, width, width - 3, y, lip)
        _put(buf, width, width - 2, y, (176, 186, 180))
        _put(buf, width, width - 1, y, shadow)


def _put(buf: bytearray, width: int, x: int, y: int, color: tuple[int, int, int]) -> None:
    index = (y * width + x) * 4
    buf[index] = color[0]
    buf[index + 1] = color[1]
    buf[index + 2] = color[2]
    buf[index + 3] = 255


def _clamp(value: float) -> int:
    return max(0, min(255, int(round(value))))
