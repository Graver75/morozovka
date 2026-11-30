"""Садик между соседними подъездами: трава в меше и низкий внешний бордюр.

Не узкая ниша у стены. Газон идёт от утопленного фасада в двор, до кромки
у асфальта, и обходит бок лестницы. Ступени в клумбу не входят. Кусты —
объекты карты, не этот меш.
"""

from __future__ import annotations

import math

from morozovka.geo import triangulate
from morozovka.mesh import Mesh, _quad, _quad_tri
from morozovka.panel_part import PanelPart
from morozovka.panel_porch import CONCRETE

BED_GRASS = (72, 118, 62, 255)
TEX_BED = "b0048_bed"
GRASS_Z = 0.05
_CURB_Z = 0.22
_CURB_THICK = 0.18
_CURB_SLICE = 0.40
_INSET = 0.16
_BUSH_INSET = 1.15
# Лицо подъезда — линия внешних углов заворотов. Лестница выходит на 2.21 м
# при ширине 2.5 м. Дальше носа ступеней бока сходятся: кромка у асфальта
# короче промежутка между лестницами, клумба — трапеция.
_STAIR_HALF = 1.25
_STAIR_FRONT = 2.21
_YARD = 4.40
_OUTER_FRAC = 0.50
# 647 занят домом b0033: клиент подменяет модель, и куст рисуется куском здания.
# Свободны 3409 grassplant и 3532 triadbush. zmin — низ сетки в её осях.
BUSH_KINDS = (
    {"model": 3409, "name": "grassplant", "zmin": -0.163},
    {"model": 3532, "name": "triadbush", "zmin": -0.682},
)
_PLANTS = (
    (0, 0.22, 0.70),
    (1, 0.50, 0.85),
    (0, 0.78, 0.75),
)


def bed_slots(ring: list[tuple[float, float]], roles: list[str | None]) -> list[list[tuple[float, float]]]:
    """Газон между соседними лестницами, до кромки в дворе. Пустой список — клумб нет.

    Замыкающая сторона — внешний бордюр. Узкая ниша между заворотами слишком мала.
    """
    clusters = _clusters(roles)
    count = len(ring)
    slots: list[list[tuple[float, float]]] = []
    if count < 4 or len(clusters) < 2:
        return slots
    centroid = (
        sum(point[0] for point in ring) / count,
        sum(point[1] for point in ring) / count,
    )
    for index, cluster in enumerate(clusters):
        nxt = clusters[(index + 1) % len(clusters)]
        between = _gap(cluster[-1], nxt[0], count)
        if len(between) < 2:
            continue
        if any(roles[edge] in ("blank", "entrance", "porch") for edge in between):
            continue
        if any(_edge_length(ring, edge) >= 40.0 for edge in between):
            continue
        wall = [ring[between[0]]]
        for edge in between:
            wall.append(ring[(edge + 1) % count])
        if len(wall) < 4:
            continue
        mouth = _distance(wall[0], wall[-1])
        if mouth < 1.5 or mouth > 20.0 or _area(wall) < 0.4:
            continue
        left = _stair_side(ring, cluster, gap_at_end=True, centroid=centroid)
        right = _stair_side(ring, nxt, gap_at_end=False, centroid=centroid)
        if left is None or right is None:
            continue
        face_l, outer_l = left
        face_r, outer_r = right
        nose_l = _between(face_l, outer_l, _STAIR_FRONT / _YARD)
        nose_r = _between(face_r, outer_r, _STAIR_FRONT / _YARD)
        mid = ((outer_l[0] + outer_r[0]) * 0.5, (outer_l[1] + outer_r[1]) * 0.5)
        outer_l = _between(mid, outer_l, _OUTER_FRAC)
        outer_r = _between(mid, outer_r, _OUTER_FRAC)
        pts = [outer_l, nose_l, face_l, *wall, face_r, nose_r, outer_r]
        if _distance(outer_l, outer_r) < 1.5 or _area(pts) < 2.0:
            continue
        slots.append(pts)
    return slots


def bed_part(ring: list[tuple[float, float]], roles: list[str | None]) -> PanelPart:
    """Трава без коробки и нарезанный бордюр. Без коробок у ниши часть не отдаёт."""
    slots = bed_slots(ring, roles)
    if len(slots) < 4:
        raise RuntimeError(f"мало ниш между подъездами: {len(slots)}")
    mesh = Mesh()
    boxes: list[tuple[float, float, float, float, float, float]] = []
    for pts in slots:
        curb = _curb(mesh, pts)
        if len(curb) < 8:
            raise RuntimeError(f"у ниши нет рамки бордюра: коробок {len(curb)}")
        boxes.extend(curb)
        _grass(mesh, pts)
    if not any(color == BED_GRASS for color in mesh.colors):
        raise RuntimeError("в нишах нет травы")
    if not any(color == CONCRETE for color in mesh.colors):
        raise RuntimeError("у бордюра нет бетона цоколя")
    return PanelPart(mesh=mesh, boxes=boxes, textures=[TEX_BED, "b0048_base4"])


def bed_bush_spots(ring: list[tuple[float, float]], roles: list[str | None]) -> list[dict]:
    """Три куста на клумбу, вдоль внешней кромки. Между пересборками не ездят."""
    spots: list[dict] = []
    for pts in bed_slots(ring, roles):
        outer_l, outer_r = pts[0], pts[-1]
        cx = sum(point[0] for point in pts) / len(pts)
        cy = sum(point[1] for point in pts) / len(pts)
        ux, uy = outer_r[0] - outer_l[0], outer_r[1] - outer_l[1]
        length = math.hypot(ux, uy) or 1.0
        ux, uy = ux / length, uy / length
        for kind_index, frac, scale in _PLANTS:
            x = outer_l[0] + (outer_r[0] - outer_l[0]) * frac
            y = outer_l[1] + (outer_r[1] - outer_l[1]) * frac
            dx, dy = cx - x, cy - y
            inward = math.hypot(dx, dy) or 1.0
            kind = BUSH_KINDS[kind_index]
            spots.append(
                {
                    "model": kind["model"],
                    "name": kind["name"],
                    "scale": scale,
                    "zmin": kind["zmin"],
                    "x": x + dx / inward * _BUSH_INSET,
                    "y": y + dy / inward * _BUSH_INSET,
                    "rz": math.degrees(math.atan2(-ux, uy)),
                }
            )
    if len(spots) < 4:
        raise RuntimeError(f"мало кустов у подъездов: {len(spots)}")
    return spots


def _between(
    a: tuple[float, float],
    b: tuple[float, float],
    t: float,
) -> tuple[float, float]:
    return (a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t)


def _stair_side(
    ring: list[tuple[float, float]],
    cluster: list[int],
    gap_at_end: bool,
    centroid: tuple[float, float],
) -> tuple[tuple[float, float], tuple[float, float]] | None:
    """Точка у внутреннего бока лестницы на лице подъезда и та же точка на кромке двора."""
    count = len(ring)
    start = ring[cluster[0]]
    end = ring[(cluster[-1] + 1) % count]
    dx, dy = end[0] - start[0], end[1] - start[1]
    length = math.hypot(dx, dy)
    if length < 2.0:
        return None
    ux, uy = dx / length, dy / length
    px, py = dy / length, -dx / length
    mx, my = (start[0] + end[0]) * 0.5, (start[1] + end[1]) * 0.5
    if px * (mx - centroid[0]) + py * (my - centroid[1]) < 0.0:
        px, py = -px, -py
    reach = min(_STAIR_HALF, length * 0.5 - 0.2)
    if gap_at_end:
        face = (mx + ux * reach, my + uy * reach)
    else:
        face = (mx - ux * reach, my - uy * reach)
    outer = (face[0] + px * _YARD, face[1] + py * _YARD)
    return face, outer


def _clusters(roles: list[str | None]) -> list[list[int]]:
    clusters: list[list[int]] = []
    current: list[int] = []
    for index, role in enumerate(roles):
        if role == "porch":
            current.append(index)
        elif current:
            clusters.append(current)
            current = []
    if current:
        clusters.append(current)
    return clusters


def _gap(after: int, before: int, count: int) -> list[int]:
    cursor = (after + 1) % count
    found: list[int] = []
    guard = 0
    while cursor != before and guard < count:
        found.append(cursor)
        cursor = (cursor + 1) % count
        guard += 1
    return found


def _edge_length(ring: list[tuple[float, float]], index: int) -> float:
    count = len(ring)
    return _distance(ring[index], ring[(index + 1) % count])


def _distance(a: tuple[float, float], b: tuple[float, float]) -> float:
    return math.hypot(b[0] - a[0], b[1] - a[1])


def _area(pts: list[tuple[float, float]]) -> float:
    acc = 0.0
    count = len(pts)
    for index, (x, y) in enumerate(pts):
        x2, y2 = pts[(index + 1) % count]
        acc += x * y2 - x2 * y
    return abs(acc) * 0.5


def _shrink(pts: list[tuple[float, float]], dist: float) -> list[tuple[float, float]] | None:
    cx = sum(point[0] for point in pts) / len(pts)
    cy = sum(point[1] for point in pts) / len(pts)
    shrunk: list[tuple[float, float]] = []
    for x, y in pts:
        dx, dy = cx - x, cy - y
        length = math.hypot(dx, dy)
        if length < dist + 0.05:
            return None
        shrunk.append((x + dx / length * dist, y + dy / length * dist))
    return shrunk


def _grass(mesh: Mesh, pts: list[tuple[float, float]]) -> None:
    inner = _shrink(pts, _INSET)
    if inner is None or _area(inner) < 0.2:
        raise RuntimeError("трава не помещается в нишу")
    triangles = triangulate(inner)
    if not triangles:
        raise RuntimeError("трава ниши не разрезалась")
    for a, b, c in triangles:
        _quad_tri(
            mesh,
            (a[0], a[1], GRASS_Z),
            (b[0], b[1], GRASS_Z),
            (c[0], c[1], GRASS_Z),
            BED_GRASS,
        )


def _curb(
    mesh: Mesh,
    pts: list[tuple[float, float]],
) -> list[tuple[float, float, float, float, float, float]]:
    """Рамка трапеции: два сходящихся бока и короткая кромка у асфальта."""
    edges = ((pts[0], pts[1]), (pts[-2], pts[-1]), (pts[-1], pts[0]))
    boxes: list[tuple[float, float, float, float, float, float]] = []
    for start, end in edges:
        boxes.extend(_curb_edge(mesh, pts, start, end))
    return boxes


def _curb_edge(
    mesh: Mesh,
    pts: list[tuple[float, float]],
    start: tuple[float, float],
    end: tuple[float, float],
) -> list[tuple[float, float, float, float, float, float]]:
    """Один бок короткими кусками: длинный ящик на диагонали накрывает двор."""
    length = _distance(start, end)
    if length < 0.2:
        return []
    ux, uy = (end[0] - start[0]) / length, (end[1] - start[1]) / length
    cx = sum(point[0] for point in pts) / len(pts)
    cy = sum(point[1] for point in pts) / len(pts)
    mx, my = (start[0] + end[0]) * 0.5, (start[1] + end[1]) * 0.5
    ix, iy = cx - mx, cy - my
    inward = math.hypot(ix, iy) or 1.0
    ix, iy = ix / inward, iy / inward
    slices = max(1, math.ceil(length / _CURB_SLICE))
    step = length / slices
    boxes: list[tuple[float, float, float, float, float, float]] = []
    for index in range(slices):
        t0 = index * step
        t1 = (index + 1) * step
        o0 = (start[0] + ux * t0, start[1] + uy * t0)
        o1 = (start[0] + ux * t1, start[1] + uy * t1)
        i0 = (o0[0] + ix * _CURB_THICK, o0[1] + iy * _CURB_THICK)
        i1 = (o1[0] + ix * _CURB_THICK, o1[1] + iy * _CURB_THICK)
        _quad(
            mesh,
            (
                (o0[0], o0[1], _CURB_Z),
                (o1[0], o1[1], _CURB_Z),
                (i1[0], i1[1], _CURB_Z),
                (i0[0], i0[1], _CURB_Z),
            ),
            CONCRETE,
        )
        _quad(
            mesh,
            (
                (o0[0], o0[1], 0.0),
                (o1[0], o1[1], 0.0),
                (o1[0], o1[1], _CURB_Z),
                (o0[0], o0[1], _CURB_Z),
            ),
            CONCRETE,
        )
        _quad(
            mesh,
            (
                (i1[0], i1[1], 0.0),
                (i0[0], i0[1], 0.0),
                (i0[0], i0[1], _CURB_Z),
                (i1[0], i1[1], _CURB_Z),
            ),
            CONCRETE,
        )
        xs = (o0[0], o1[0], i0[0], i1[0])
        ys = (o0[1], o1[1], i0[1], i1[1])
        box = (min(xs), min(ys), 0.0, max(xs), max(ys), _CURB_Z)
        if math.hypot(box[3] - box[0], box[4] - box[1]) > 1.2:
            raise RuntimeError("коробка бордюра накрывает двор")
        boxes.append(box)
    return boxes


def _along(
    pts: list[tuple[float, float]],
    frac: float,
) -> tuple[float, float, float, float] | None:
    lengths = [_distance(a, b) for a, b in zip(pts, pts[1:])]
    total = sum(lengths)
    if total < 0.2:
        return None
    target = min(max(frac, 0.0), 1.0) * total
    walked = 0.0
    for (a, b), length in zip(zip(pts, pts[1:]), lengths):
        if length < 1e-6:
            continue
        if walked + length >= target - 1e-6:
            t = (target - walked) / length
            return (
                a[0] + (b[0] - a[0]) * t,
                a[1] + (b[1] - a[1]) * t,
                (b[0] - a[0]) / length,
                (b[1] - a[1]) / length,
            )
        walked += length
    return None
