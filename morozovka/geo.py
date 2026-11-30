"""Метры посёлка и разложение полигонов на треугольники."""

from __future__ import annotations

import math

M_PER_DEG_LAT = 110540.0


def m_per_deg_lon(lat: float) -> float:
    return 111320.0 * math.cos(math.radians(lat))


def to_local(lat: float, lon: float, lat0: float, lon0: float) -> tuple[float, float]:
    x = (lon - lon0) * m_per_deg_lon(lat0)
    y = (lat - lat0) * M_PER_DEG_LAT
    return x, y


def to_wgs(x: float, y: float, lat0: float, lon0: float) -> tuple[float, float]:
    lat = lat0 + y / M_PER_DEG_LAT
    lon = lon0 + x / m_per_deg_lon(lat0)
    return lat, lon


def signed_area(ring: list[tuple[float, float]]) -> float:
    area = 0.0
    count = len(ring)
    for index in range(count):
        x1, y1 = ring[index]
        x2, y2 = ring[(index + 1) % count]
        area += x1 * y2 - x2 * y1
    return area * 0.5


def _cross(ax: float, ay: float, bx: float, by: float) -> float:
    return ax * by - ay * bx


def _point_in_tri(
    point: tuple[float, float],
    a: tuple[float, float],
    b: tuple[float, float],
    c: tuple[float, float],
) -> bool:
    px, py = point
    c1 = _cross(b[0] - a[0], b[1] - a[1], px - a[0], py - a[1])
    c2 = _cross(c[0] - b[0], c[1] - b[1], px - b[0], py - b[1])
    c3 = _cross(a[0] - c[0], a[1] - c[1], px - c[0], py - c[1])
    has_neg = c1 < -1e-8 or c2 < -1e-8 or c3 < -1e-8
    has_pos = c1 > 1e-8 or c2 > 1e-8 or c3 > 1e-8
    return not (has_neg and has_pos)


def triangulate(ring: list[tuple[float, float]]) -> list[tuple[tuple[float, float], tuple[float, float], tuple[float, float]]]:
    """Треугольники против часовой, если смотреть сверху."""
    polygon = [(float(x), float(y)) for x, y in ring]
    if len(polygon) < 3:
        return []
    if signed_area(polygon) < 0:
        polygon.reverse()
    indices = list(range(len(polygon)))
    triangles: list[tuple[tuple[float, float], tuple[float, float], tuple[float, float]]] = []
    guard = 0
    while len(indices) > 3 and guard < 10000:
        guard += 1
        ear = None
        count = len(indices)
        for cursor in range(count):
            i0 = indices[(cursor - 1) % count]
            i1 = indices[cursor]
            i2 = indices[(cursor + 1) % count]
            a, b, c = polygon[i0], polygon[i1], polygon[i2]
            if _cross(b[0] - a[0], b[1] - a[1], c[0] - b[0], c[1] - b[1]) <= 1e-8:
                continue
            if any(
                _point_in_tri(polygon[other], a, b, c)
                for other in indices
                if other not in (i0, i1, i2)
            ):
                continue
            ear = cursor
            break
        if ear is None:
            break
        count = len(indices)
        i0 = indices[(ear - 1) % count]
        i1 = indices[ear]
        i2 = indices[(ear + 1) % count]
        triangles.append((polygon[i0], polygon[i1], polygon[i2]))
        del indices[ear]
    if len(indices) == 3:
        triangles.append((polygon[indices[0]], polygon[indices[1]], polygon[indices[2]]))
    elif len(indices) > 3:
        origin = polygon[indices[0]]
        for cursor in range(1, len(indices) - 1):
            triangles.append((origin, polygon[indices[cursor]], polygon[indices[cursor + 1]]))
    return triangles


def clip_rect(
    ring: list[tuple[float, float]],
    xmin: float,
    ymin: float,
    xmax: float,
    ymax: float,
) -> list[tuple[float, float]]:
    """Обрезка полигона прямоугольником, Сазерленд–Ходжман."""

    def clip(poly: list[tuple[float, float]], inside, intersect):
        if not poly:
            return []
        output: list[tuple[float, float]] = []
        previous = poly[-1]
        previous_inside = inside(previous)
        for current in poly:
            current_inside = inside(current)
            if current_inside:
                if not previous_inside:
                    output.append(intersect(previous, current))
                output.append(current)
            elif previous_inside:
                output.append(intersect(previous, current))
            previous = current
            previous_inside = current_inside
        return output

    def cross_x(a, b, x):
        dx = b[0] - a[0]
        if abs(dx) < 1e-9:
            return (x, a[1])
        t = (x - a[0]) / dx
        return (x, a[1] + t * (b[1] - a[1]))

    def cross_y(a, b, y):
        dy = b[1] - a[1]
        if abs(dy) < 1e-9:
            return (a[0], y)
        t = (y - a[1]) / dy
        return (a[0] + t * (b[0] - a[0]), y)

    polygon = clip(ring, lambda p: p[0] >= xmin, lambda a, b: cross_x(a, b, xmin))
    polygon = clip(polygon, lambda p: p[0] <= xmax, lambda a, b: cross_x(a, b, xmax))
    polygon = clip(polygon, lambda p: p[1] >= ymin, lambda a, b: cross_y(a, b, ymin))
    polygon = clip(polygon, lambda p: p[1] <= ymax, lambda a, b: cross_y(a, b, ymax))
    return polygon


def subdivide(points: list[tuple[float, float]], step: float) -> list[tuple[float, float]]:
    if len(points) < 2:
        return points[:]
    output = [points[0]]
    for start, end in zip(points, points[1:]):
        distance = math.hypot(end[0] - start[0], end[1] - start[1])
        pieces = max(1, int(distance // step))
        for piece in range(1, pieces + 1):
            t = piece / pieces
            output.append(
                (
                    start[0] + (end[0] - start[0]) * t,
                    start[1] + (end[1] - start[1]) * t,
                )
            )
    return output
