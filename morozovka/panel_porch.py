"""Подъезд Хесина 21: площадка, створки, козырёк, фонарь и жёлтая труба."""

from __future__ import annotations

import math

from morozovka.mesh import Mesh, _quad

# Цвета с фото. Коричневый створок уже занят дверью — тот же кортеж.
CONCRETE = (176, 172, 164, 255)
CANOPY = (210, 208, 200, 255)
LAMP = (190, 192, 196, 255)
DOOR = (64, 46, 38, 255)
STILE = (240, 242, 236, 255)
PIPE = (196, 150, 42, 255)
# Оцинковка / светлый металл поручня с фото, не чёрная ограда.
RAIL = (158, 162, 166, 255)
# Два вида блоков: A — козырёк/корпус, C — с вентилятором (текстуры GTA).
AC_A = (198, 202, 206, 255)
AC_C = (220, 224, 228, 255)
AC = AC_C

# Подъезд под рост педа SA (~1.8 м). След дома и карта 1:1 м — ширину квартала не раздуваем.
_LANDING_Z = 0.55
_LANDING_WIDTH = 2.50
_LANDING_DEPTH = 0.95
_STEP_TREAD = 0.42
_STEP_COUNT = 3
_CANOPY_Z = 2.95
_CANOPY_THICK = 0.14
# Вынос плиты наружу — закрывает площадку и верх ступени.
_CANOPY_DEPTH = 2.20
# Белая стойка между узкой левой и широкой правой створкой.
DOOR_JAMB = 0.08
_DOOR_STILE = 0.14
_DOOR_NARROW_SHARE = 0.38
_DOOR_Z0 = 0.05
# Верх двери выше головы педа на площадке (площадка 0.55 + ~1.8 + запас).
_DOOR_Z1 = 2.70
# Лист чуть впереди стены: изнанка квада на 0.03 м не ложится в плоскость фасада.
_DOOR_OUT = 0.06
_PIPE_Z = 3.55
_PIPE_OUT = 0.16
_PIPE_SIZE = 0.12
# Спуск трубы не до земли — до пояса, как на фото.
_DROP_Z = 0.85
_PIPE_STEP = 8.0
# Стык кусков и угол фасада: небольшой нахлёст, чтобы линия не рвалась.
_PIPE_JOINT = 0.20
_RAIL_HEIGHT = 0.90
_RAIL_THICK = 0.045


# Имена в shared.txd. Часть их объявляет, в архив пишет склейка.
ENTRANCE_TEXTURES = (
    "b0048_base4",
    "b0048_canopy",
    "b0048_doorgta",
    "b0048_seam",
    "b0048_mosaic_w5",
)


def entrance_part(x1, y1, x2, y2, length, center, outward, width: float = 2.60):
    """Подъезд отдельным куском: меш для «Модели» и коробки площадки с перилами."""
    from morozovka.panel_part import PanelPart

    mesh = Mesh()
    add_entrance(mesh, x1, y1, x2, y2, length, center, outward, width)
    if not mesh.indices:
        return PanelPart(mesh, [], ())
    return PanelPart(
        mesh,
        entrance_collision_boxes(x1, y1, x2, y2, length, center, outward),
        ENTRANCE_TEXTURES,
    )


def add_entrance(mesh, x1, y1, x2, y2, length, center, outward, width: float = 2.60) -> None:
    """Площадка+ступени и козырёк в меше (живая карта читает DFF). Створки 38/56. center — вдоль ребра."""
    frame = _frame(x1, y1, x2, y2, length, outward)
    if frame is None:
        return
    span = float(width)
    # Ступени и перила в DFF — для панели «Модель». Твёрдость даёт COL дома, не объект 13450.
    _add_stairs(mesh, frame, center)
    _add_rails(mesh, frame, center)
    _add_canopy(mesh, frame, center, span)
    _add_doors(mesh, frame, center, span)


def add_yellow_pipe(
    mesh,
    x1,
    y1,
    x2,
    y2,
    outward,
    drop_at: float | list[float] | None = None,
    *,
    horizontal: bool = True,
    pad_start: float = 0.0,
    pad_end: float = 0.0,
) -> None:
    """Труба вдоль отрезка. drop_at — метр(ы) вдоль исходного отрезка, вертикаль до пояса.

    Куски по _PIPE_STEP стыкуются с нахлёстом. pad_start/pad_end удлиняют концы,
    чтобы соседний отрезок на углу фасада сходился с этим.
    """
    span = math.hypot(float(x2) - float(x1), float(y2) - float(y1))
    frame = _frame(x1, y1, x2, y2, span, outward)
    if frame is None:
        return
    half = _PIPE_SIZE * 0.5
    o0 = _PIPE_OUT - half
    o1 = _PIPE_OUT + half
    z0 = _PIPE_Z - half
    z1 = _PIPE_Z + half
    if horizontal:
        run = frame
        if pad_start > 0.0 or pad_end > 0.0:
            run = _Frame(
                frame.x1 - frame.ax * pad_start,
                frame.y1 - frame.ay * pad_start,
                frame.ax,
                frame.ay,
                frame.ox,
                frame.oy,
                frame.length + pad_start + pad_end,
            )
        cursor = 0.0
        while cursor < run.length - 1e-6:
            end = min(run.length, cursor + _PIPE_STEP)
            draw_end = end
            if end < run.length - 1e-4:
                draw_end = min(run.length, end + _PIPE_JOINT)
            _box(
                mesh,
                run,
                cursor,
                draw_end,
                o0,
                o1,
                z0,
                z1,
                PIPE,
                top=True,
                bottom=True,
                outer=True,
                inner=True,
                left=cursor <= 1e-6,
                right=draw_end >= run.length - 1e-6,
            )
            if end >= run.length - 1e-6:
                break
            cursor = end
    if drop_at is None:
        return
    stations = [float(drop_at)] if isinstance(drop_at, (int, float)) else [float(s) for s in drop_at]
    for station in stations:
        if station < half or station > frame.length - half:
            continue
        _box(
            mesh,
            frame,
            station - half,
            station + half,
            o0,
            o1,
            _DROP_Z,
            z0,
            PIPE,
            bottom=True,
            outer=True,
            inner=True,
            left=True,
            right=True,
        )


def add_ac(
    mesh,
    x1,
    y1,
    x2,
    y2,
    length,
    along: float,
    outward,
    z0: float,
    kind: str = "c",
) -> None:
    """Наружный блок у подоконника. kind a≈1617 (шире/тоньше), c≈3804 (куб с решёткой)."""
    frame = _frame(x1, y1, x2, y2, length, outward)
    if frame is None:
        return
    if kind == "a":
        half_w, depth, tall, color = 0.55, 0.28, 0.48, AC_A
    else:
        half_w, depth, tall, color = 0.45, 0.38, 0.55, AC_C
    out0 = 0.02
    out1 = out0 + depth
    z1 = float(z0) + tall
    s0 = float(along) - half_w
    s1 = float(along) + half_w
    if s1 < 0.02 or s0 > frame.length - 0.02:
        return
    s0 = max(0.0, s0)
    s1 = min(frame.length, s1)
    _box(
        mesh,
        frame,
        s0,
        s1,
        out0,
        out1,
        z0,
        z1,
        color,
        top=True,
        bottom=True,
        outer=True,
        left=True,
        right=True,
    )
    # Лицо блока — UV 0..1 под текстуру вентилятора/корпуса.
    _face(
        mesh,
        frame.at(s0, out1, z0),
        frame.at(s1, out1, z0),
        frame.at(s1, out1, z1),
        frame.at(s0, out1, z1),
        color,
        (frame.ox, frame.oy, 0.0),
    )


class _Frame:
    def __init__(self, x1, y1, ax, ay, ox, oy, length):
        self.x1 = x1
        self.y1 = y1
        self.ax = ax
        self.ay = ay
        self.ox = ox
        self.oy = oy
        self.length = length

    def at(self, along: float, out: float, z: float) -> tuple[float, float, float]:
        return (
            self.x1 + self.ax * along + self.ox * out,
            self.y1 + self.ay * along + self.oy * out,
            z,
        )


def _frame(x1, y1, x2, y2, length, outward) -> _Frame | None:
    span = float(length)
    if span < 1e-4:
        return None
    ox = float(outward[0])
    oy = float(outward[1])
    scale = math.hypot(ox, oy)
    if scale < 1e-8:
        return None
    return _Frame(
        float(x1),
        float(y1),
        (float(x2) - float(x1)) / span,
        (float(y2) - float(y1)) / span,
        ox / scale,
        oy / scale,
        span,
    )


def _face(mesh: Mesh, a, b, c, d, color, direction: tuple[float, float, float]) -> None:
    """Лицевая сторона смотрит в direction. a,b — одно ребро, d,c — противоположное.

    Углы не меняются местами: U идёт вдоль a→b, V — к противоположному ребру.
    Если обход смотрит не в direction, flip только разворачивает нормаль и
    треугольники. Обмен b и d клал картинку набок (U вдоль высоты).
    """
    ux, uy, uz = b[0] - a[0], b[1] - a[1], b[2] - a[2]
    vx, vy, vz = c[0] - a[0], c[1] - a[1], c[2] - a[2]
    nx = uy * vz - uz * vy
    ny = uz * vx - ux * vz
    nz = ux * vy - uy * vx
    flip = nx * direction[0] + ny * direction[1] + nz * direction[2] < 0.0
    _quad(mesh, [a, b, c, d], color, flip=flip)


def _box(
    mesh: Mesh,
    frame: _Frame,
    s0: float,
    s1: float,
    o0: float,
    o1: float,
    z0: float,
    z1: float,
    color,
    *,
    top: bool = False,
    bottom: bool = False,
    outer: bool = False,
    inner: bool = False,
    left: bool = False,
    right: bool = False,
) -> None:
    if s1 - s0 < 1e-4 or o1 - o0 < 1e-4 or z1 - z0 < 1e-4:
        return
    at = frame.at
    if top:
        _face(
            mesh,
            at(s0, o0, z1),
            at(s1, o0, z1),
            at(s1, o1, z1),
            at(s0, o1, z1),
            color,
            (0.0, 0.0, 1.0),
        )
    if bottom:
        _face(
            mesh,
            at(s0, o0, z0),
            at(s1, o0, z0),
            at(s1, o1, z0),
            at(s0, o1, z0),
            color,
            (0.0, 0.0, -1.0),
        )
    if outer:
        _face(
            mesh,
            at(s0, o1, z0),
            at(s1, o1, z0),
            at(s1, o1, z1),
            at(s0, o1, z1),
            color,
            (frame.ox, frame.oy, 0.0),
        )
    if inner:
        _face(
            mesh,
            at(s0, o0, z0),
            at(s1, o0, z0),
            at(s1, o0, z1),
            at(s0, o0, z1),
            color,
            (-frame.ox, -frame.oy, 0.0),
        )
    if left:
        _face(
            mesh,
            at(s0, o0, z0),
            at(s0, o1, z0),
            at(s0, o1, z1),
            at(s0, o0, z1),
            color,
            (-frame.ax, -frame.ay, 0.0),
        )
    if right:
        _face(
            mesh,
            at(s1, o0, z0),
            at(s1, o1, z0),
            at(s1, o1, z1),
            at(s1, o0, z1),
            color,
            (frame.ax, frame.ay, 0.0),
        )


def _add_stairs(mesh: Mesh, frame: _Frame, center: float) -> None:
    """Площадка у стены и три ступени наружу под рост педа."""
    half = _LANDING_WIDTH * 0.5
    s0 = center - half
    s1 = center + half
    rise = _LANDING_Z / float(_STEP_COUNT + 1)
    stairs = []
    for index in range(_STEP_COUNT + 1):
        if index == 0:
            o0, o1 = 0.0, _LANDING_DEPTH
        else:
            o0 = _LANDING_DEPTH + (index - 1) * _STEP_TREAD
            o1 = o0 + _STEP_TREAD
        stairs.append((o0, o1, _LANDING_Z - index * rise))
    for index, (o0, o1, top) in enumerate(stairs):
        tread = stairs[index + 1][2] if index + 1 < len(stairs) else 0.0
        _box(mesh, frame, s0, s1, o0, o1, 0.0, top, CONCRETE, left=True, right=True)
        _box(mesh, frame, s0, s1, o0, o1, tread, top, CONCRETE, top=True, outer=True)


def _slant_rail(
    mesh: Mesh,
    frame: _Frame,
    s0: float,
    s1: float,
    o0: float,
    z0: float,
    o1: float,
    z1: float,
    thick: float,
) -> None:
    """Труба по диагонали out/z — короткие боксы вдоль склона."""
    half = thick * 0.5
    span = math.hypot(o1 - o0, z1 - z0)
    steps = max(5, int(span / 0.10))
    for index in range(steps):
        t0 = index / steps
        t1 = (index + 1) / steps
        oa = o0 + (o1 - o0) * t0
        ob = o0 + (o1 - o0) * t1
        za = z0 + (z1 - z0) * t0
        zb = z0 + (z1 - z0) * t1
        o_lo = min(oa, ob)
        o_hi = max(oa, ob)
        if o_hi - o_lo < thick * 0.35:
            mid = 0.5 * (o_lo + o_hi)
            o_lo = mid - thick * 0.35
            o_hi = mid + thick * 0.35
        _box(
            mesh,
            frame,
            s0,
            s1,
            o_lo,
            o_hi,
            min(za, zb) - half,
            max(za, zb) + half,
            RAIL,
            top=True,
            bottom=True,
            outer=True,
            inner=True,
            left=True,
            right=True,
        )


def _add_rails(mesh: Mesh, frame: _Frame, center: float) -> None:
    """Одно трубчатое перило справа (с улицы на дверь): наклон по ступеням, загиб вниз, одна стойка."""
    half = _LANDING_WIDTH * 0.5
    thick = _RAIL_THICK
    # Меньшая координата вдоль ребра = правая сторона, если стоять снаружи лицом к двери.
    s0 = center - half - thick
    s1 = s0 + thick
    outer = _LANDING_DEPTH + _STEP_COUNT * _STEP_TREAD
    o_wall = 0.05
    o_end = outer - 0.04
    z_wall = _LANDING_Z + _RAIL_HEIGHT
    z_end = _RAIL_HEIGHT
    # Крепление у стены.
    _box(
        mesh,
        frame,
        s0,
        s1,
        0.0,
        o_wall + 0.10,
        z_wall - thick * 0.5,
        z_wall + thick * 0.5,
        RAIL,
        top=True,
        bottom=True,
        outer=True,
        left=True,
        right=True,
    )
    # Поручень вдоль спуска.
    _slant_rail(mesh, frame, s0, s1, o_wall, z_wall, o_end, z_end, thick)
    # Загиб вниз у низа ступеней.
    _slant_rail(mesh, frame, s0, s1, o_end, z_end, o_end + 0.05, z_end - 0.30, thick)
    # Одна стойка у края.
    post = o_end - 0.02
    _box(
        mesh,
        frame,
        s0,
        s1,
        post - thick * 0.5,
        post + thick * 0.5,
        0.02,
        z_end,
        RAIL,
        top=True,
        outer=True,
        inner=True,
        left=True,
        right=True,
    )


# Диагональ фасада ~50°: длинный AABB накрывает двор. Режем на куски короче 0.4 м.
_COL_SLICE = 0.40
# Труба перил 4.5 см. Коробка тоньше 0.2 м педа не держит — как минимум у стен.
_RAIL_COL_THICK = 0.24


def entrance_collision_boxes(
    x1, y1, x2, y2, length, center, outward
) -> list[tuple[float, float, float, float, float, float]]:
    """Площадка, три проступи и одно перило — те же метры, что меш, но коробки COL."""
    frame = _frame(x1, y1, x2, y2, length, outward)
    if frame is None:
        return []
    boxes: list[tuple[float, float, float, float, float, float]] = []
    boxes.extend(_stair_col_boxes(frame, float(center)))
    boxes.extend(_rail_col_boxes(frame, float(center)))
    return boxes


def _solid_aabb(
    frame: _Frame,
    s0: float,
    s1: float,
    o0: float,
    o1: float,
    z0: float,
    z1: float,
) -> tuple[float, float, float, float, float, float]:
    xs = []
    ys = []
    for along in (s0, s1):
        for out in (o0, o1):
            x, y, _z = frame.at(along, out, 0.0)
            xs.append(x)
            ys.append(y)
    xa, xb = min(xs), max(xs)
    ya, yb = min(ys), max(ys)
    if xb - xa < 0.2:
        mid = (xa + xb) * 0.5
        xa, xb = mid - 0.1, mid + 0.1
    if yb - ya < 0.2:
        mid = (ya + yb) * 0.5
        ya, yb = mid - 0.1, mid + 0.1
    if z1 < z0:
        z0, z1 = z1, z0
    if z1 - z0 < 0.05:
        z1 = z0 + 0.05
    return (xa, ya, z0, xb, yb, z1)


def _sliced_boxes(
    frame: _Frame,
    s0: float,
    s1: float,
    o0: float,
    o1: float,
    z0: float,
    z1: float,
) -> list[tuple[float, float, float, float, float, float]]:
    if s1 - s0 < 1e-4 or o1 - o0 < 1e-4 or abs(z1 - z0) < 1e-4:
        return []
    s_steps = max(1, math.ceil((s1 - s0) / _COL_SLICE))
    o_steps = max(1, math.ceil((o1 - o0) / _COL_SLICE))
    boxes = []
    for s_index in range(s_steps):
        sa = s0 + (s1 - s0) * s_index / s_steps
        sb = s0 + (s1 - s0) * (s_index + 1) / s_steps
        for o_index in range(o_steps):
            oa = o0 + (o1 - o0) * o_index / o_steps
            ob = o0 + (o1 - o0) * (o_index + 1) / o_steps
            boxes.append(_solid_aabb(frame, sa, sb, oa, ob, z0, z1))
    return boxes


def _stair_col_boxes(frame: _Frame, center: float) -> list[tuple[float, float, float, float, float, float]]:
    """Те же площадка и три проступи, что _add_stairs: объём от земли до верха ступени."""
    half = _LANDING_WIDTH * 0.5
    s0 = center - half
    s1 = center + half
    rise = _LANDING_Z / float(_STEP_COUNT + 1)
    boxes: list[tuple[float, float, float, float, float, float]] = []
    for index in range(_STEP_COUNT + 1):
        if index == 0:
            o0, o1 = 0.0, _LANDING_DEPTH
        else:
            o0 = _LANDING_DEPTH + (index - 1) * _STEP_TREAD
            o1 = o0 + _STEP_TREAD
        top = _LANDING_Z - index * rise
        boxes.extend(_sliced_boxes(frame, s0, s1, o0, o1, 0.0, top))
    return boxes


def _rail_col_boxes(frame: _Frame, center: float) -> list[tuple[float, float, float, float, float, float]]:
    """Одна сторона, по линии меша. От земли до поручня, иначе пед проходит под трубой."""
    half = _LANDING_WIDTH * 0.5
    visual_mid = center - half - _RAIL_THICK * 0.5
    thick = _RAIL_COL_THICK
    s0 = visual_mid - thick * 0.5
    s1 = visual_mid + thick * 0.5
    outer = _LANDING_DEPTH + _STEP_COUNT * _STEP_TREAD
    o_wall = 0.05
    o_end = outer - 0.04
    z_wall = _LANDING_Z + _RAIL_HEIGHT
    z_end = _RAIL_HEIGHT
    boxes: list[tuple[float, float, float, float, float, float]] = []
    boxes.extend(_sliced_boxes(frame, s0, s1, 0.0, o_wall + 0.10, 0.0, z_wall + _RAIL_THICK))
    boxes.extend(_slant_col_boxes(frame, s0, s1, o_wall, z_wall, o_end, z_end))
    boxes.extend(_slant_col_boxes(frame, s0, s1, o_end, z_end, o_end + 0.05, z_end - 0.30))
    post = o_end - 0.02
    boxes.extend(
        _sliced_boxes(
            frame,
            s0,
            s1,
            post - thick * 0.5,
            post + thick * 0.5,
            0.0,
            z_end,
        )
    )
    return boxes


def _slant_col_boxes(
    frame: _Frame,
    s0: float,
    s1: float,
    o0: float,
    z0: float,
    o1: float,
    z1: float,
) -> list[tuple[float, float, float, float, float, float]]:
    span = math.hypot(o1 - o0, z1 - z0)
    steps = max(1, math.ceil(span / 0.28))
    boxes: list[tuple[float, float, float, float, float, float]] = []
    for index in range(steps):
        t0 = index / steps
        t1 = (index + 1) / steps
        oa = o0 + (o1 - o0) * t0
        ob = o0 + (o1 - o0) * t1
        za = z0 + (z1 - z0) * t0
        zb = z0 + (z1 - z0) * t1
        boxes.extend(
            _sliced_boxes(frame, s0, s1, min(oa, ob), max(oa, ob), 0.0, max(za, zb) + _RAIL_THICK)
        )
    return boxes


def _add_canopy(mesh: Mesh, frame: _Frame, center: float, width: float) -> None:
    """Тонкая плита на всю белую колонку, вынос закрывает площадку."""
    half = float(width) * 0.5
    _box(
        mesh,
        frame,
        center - half,
        center + half,
        0.0,
        _CANOPY_DEPTH,
        _CANOPY_Z,
        _CANOPY_Z + _CANOPY_THICK,
        CANOPY,
        top=True,
        bottom=True,
        outer=True,
        left=True,
        right=True,
    )


def _add_lamp(mesh: Mesh, frame: _Frame, center: float) -> None:
    """Короткий кронштейн у края козырька и небольшая голова под плитой."""
    arm_z0 = _CANOPY_Z - 0.20
    head_z0 = _CANOPY_Z - 0.35
    _box(
        mesh,
        frame,
        center - 0.04,
        center + 0.04,
        0.90,
        1.15,
        arm_z0,
        _CANOPY_Z,
        LAMP,
        outer=True,
        inner=True,
        left=True,
        right=True,
    )
    _box(
        mesh,
        frame,
        center - 0.16,
        center + 0.16,
        0.88,
        1.15,
        head_z0,
        arm_z0,
        LAMP,
        top=True,
        bottom=True,
        outer=True,
        inner=True,
        left=True,
        right=True,
    )


def _add_doors(mesh: Mesh, frame: _Frame, center: float, width: float) -> None:
    """Узкая створка слева, широкая справа, между ними светлая стойка. Пара по центру колонки."""
    half = float(width) * 0.5
    opening0 = center - half + DOOR_JAMB
    opening1 = center + half - DOOR_JAMB
    span = opening1 - opening0
    narrow = span * _DOOR_NARROW_SHARE
    # Большая координата вдоль ребра — левая сторона, если стоять снаружи лицом к двери.
    stile1 = opening1 - narrow
    stile0 = stile1 - _DOOR_STILE
    z0, z1 = _DOOR_Z0, _DOOR_Z1
    direction = (frame.ox, frame.oy, 0.0)
    leaves = (
        (opening0, stile0, DOOR),
        (stile1, opening1, DOOR),
        (stile0, stile1, STILE),
    )
    for s0, s1, color in leaves:
        _face(
            mesh,
            frame.at(s0, _DOOR_OUT, z0),
            frame.at(s1, _DOOR_OUT, z0),
            frame.at(s1, _DOOR_OUT, z1),
            frame.at(s0, _DOOR_OUT, z1),
            color,
            direction,
        )
