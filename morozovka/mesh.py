"""Коробки зданий и ленты улиц, разрезанные на плитки."""

from __future__ import annotations

import math

from morozovka.geo import clip_rect, signed_area, subdivide, to_local, to_wgs, triangulate

HEIGHTS = {
    "apartments": 12.0,
    "residential": 8.0,
    "house": 6.0,
    "detached": 6.0,
    "semidetached_house": 6.0,
    "terrace": 6.0,
    "industrial": 8.0,
    "warehouse": 8.0,
    "retail": 5.0,
    "commercial": 6.0,
    "office": 8.0,
    "church": 14.0,
    "chapel": 10.0,
    "kindergarten": 6.0,
    "school": 8.0,
    "sports_centre": 7.0,
    "garages": 3.0,
    "garage": 3.0,
    "shed": 3.0,
    "kiosk": 3.0,
    "roof": 3.0,
    "service": 4.0,
    "pavilion": 3.0,
    "yes": 6.0,
}
COLORS = {
    "apartments": (176, 168, 154, 255),
    "residential": (186, 176, 160, 255),
    "house": (198, 184, 160, 255),
    "detached": (198, 184, 160, 255),
    "industrial": (150, 148, 142, 255),
    "warehouse": (150, 148, 142, 255),
    "retail": (176, 154, 132, 255),
    "commercial": (176, 154, 132, 255),
    "church": (210, 204, 190, 255),
    "chapel": (210, 204, 190, 255),
    "kindergarten": (196, 186, 150, 255),
    "school": (186, 178, 154, 255),
    "garages": (140, 138, 132, 255),
    "garage": (140, 138, 132, 255),
    "shed": (150, 140, 124, 255),
    "yes": (184, 176, 164, 255),
}
ROAD_WIDTH = {
    "primary": 9.0,
    "secondary": 8.0,
    "tertiary": 7.0,
    "unclassified": 6.0,
    "residential": 6.0,
    "living_street": 5.0,
    "service": 3.5,
    "track": 3.0,
    "cycleway": 2.2,
    "footway": 1.8,
    "path": 1.6,
    "pedestrian": 4.0,
    "steps": 1.6,
}
ROAD_COLOR = {
    "primary": (74, 74, 72, 255),
    "secondary": (84, 84, 82, 255),
    "tertiary": (96, 96, 94, 255),
    "unclassified": (102, 102, 98, 255),
    "residential": (108, 106, 100, 255),
    "living_street": (118, 114, 104, 255),
    "service": (132, 124, 110, 255),
    "track": (146, 122, 84, 255),
    "footway": (176, 154, 116, 255),
    "path": (168, 142, 102, 255),
    "steps": (160, 148, 128, 255),
    "pedestrian": (170, 150, 118, 255),
    "cycleway": (126, 138, 122, 255),
}
# Верх ленты. Трава на 0.03, верх сетки 18754 на -0.05. Ниже 0.4 м, но выше травы.
ROAD_LIFT = {
    "primary": 0.30,
    "secondary": 0.30,
    "tertiary": 0.30,
    "unclassified": 0.31,
    "residential": 0.31,
    "living_street": 0.32,
    "service": 0.33,
    "track": 0.34,
    "cycleway": 0.35,
    "pedestrian": 0.35,
    "footway": 0.36,
    "path": 0.36,
    "steps": 0.37,
}
MIN_RIBBON_WIDTH = {
    "service": 5.0,
    "track": 4.5,
    "cycleway": 3.2,
    "pedestrian": 5.0,
    "footway": 4.0,
    "path": 3.6,
    "steps": 3.0,
}
GROUND = (78, 118, 62, 255)
WATER = (72, 112, 128, 255)
LABELS = {
    "apartments": "многоэтажка",
    "residential": "дом",
    "house": "дом",
    "detached": "дом",
    "industrial": "цех",
    "warehouse": "склад",
    "retail": "магазин",
    "commercial": "магазин",
    "office": "контора",
    "church": "церковь",
    "chapel": "часовня",
    "kindergarten": "садик",
    "school": "школа",
    "sports_centre": "спорт",
    "garages": "гаражи",
    "garage": "гараж",
    "shed": "сарай",
    "kiosk": "киоск",
    "roof": "навес",
    "service": "служба",
    "pavilion": "павильон",
    "yes": "здание",
}


def height_of(building: dict) -> tuple[float, str]:
    raw = str(building.get("height") or "").replace(",", ".").strip()
    if raw:
        try:
            return max(2.5, min(48.0, float(raw.split()[0]))), "tag"
        except ValueError:
            pass
    levels = str(building.get("levels") or "").strip()
    if levels:
        try:
            return max(2.5, min(48.0, float(levels.split(";")[0]) * 3.1)), "levels"
        except ValueError:
            pass
    return HEIGHTS.get(building.get("kind", "yes"), 6.0), "default"


def _longest_edge(ring: list[tuple[float, float]]) -> float:
    return max(
        math.hypot(b[0] - a[0], b[1] - a[1]) for a, b in zip(ring, ring[1:] + ring[:1])
    )


def build_layout(town: dict, site: dict) -> dict:
    lat0 = site["lat0"]
    lon0 = site["lon0"]
    tile = float(site["tile_m"])
    buildings = []
    for source in town["buildings"]:
        ring = [to_local(lat, lon, lat0, lon0) for lat, lon in source["ring"]]
        area = abs(signed_area(ring))
        if area < 8.0 or _longest_edge(ring) > 400.0:
            continue
        centroid_x = sum(x for x, _y in ring) / len(ring)
        centroid_y = sum(y for _x, y in ring) / len(ring)
        kind = source.get("kind") or "yes"
        height, height_source = height_of(source)
        buildings.append(
            {
                "id": f"b{len(buildings) + 1}",
                "osm_id": source["osm_id"],
                "kind": kind,
                "label": LABELS.get(kind, "здание"),
                "name": source.get("name", ""),
                "street": source.get("street", ""),
                "number": source.get("number", ""),
                "height": round(height, 2),
                "height_source": height_source,
                "x": round(centroid_x, 2),
                "y": round(centroid_y, 2),
                "ring": [[round(x, 2), round(y, 2)] for x, y in ring],
            }
        )
    roads = []
    streets: dict[str, list[tuple[float, float]]] = {}
    for source in town["roads"]:
        points = [to_local(lat, lon, lat0, lon0) for lat, lon in source["points"]]
        points = subdivide(points, 20.0)
        if len(points) < 2:
            continue
        highway = source.get("highway") or "residential"
        name = source.get("name") or ""
        if name:
            streets.setdefault(name, []).append(points[len(points) // 2])
        roads.append(
            {
                "highway": highway,
                "name": name,
                "width": ROAD_WIDTH.get(highway, 4.0),
                "points": [[round(x, 2), round(y, 2)] for x, y in points],
            }
        )
    water = []
    for source in town["water"]:
        points = [to_local(lat, lon, lat0, lon0) for lat, lon in source["points"]]
        if source.get("closed"):
            water.append({"closed": True, "points": [[round(x, 2), round(y, 2)] for x, y in points]})
            continue
        ribbon = _ribbon(points, 12.0 if source.get("kind") == "canal" else 6.0)
        if len(ribbon) >= 3:
            water.append({"closed": True, "points": [[round(x, 2), round(y, 2)] for x, y in ribbon]})
    xs = [item["x"] for item in buildings]
    ys = [item["y"] for item in buildings]
    if not xs:
        raise RuntimeError("в снимке нет зданий, из которых можно собрать посёлок")
    ix0 = math.floor(min(xs) / tile)
    ix1 = math.floor(max(xs) / tile)
    iy0 = math.floor(min(ys) / tile)
    iy1 = math.floor(max(ys) / tile)
    tiles = []
    for ix in range(ix0, ix1 + 1):
        for iy in range(iy0, iy1 + 1):
            tiles.append(
                {
                    "name": f"moro_{len(tiles):02d}",
                    "ix": ix,
                    "iy": iy,
                    "cx": (ix + 0.5) * tile,
                    "cy": (iy + 0.5) * tile,
                }
            )
    spawn = _spawn(buildings, roads, site)
    street_points = [
        {"name": name, "x": round(sum(p[0] for p in pts) / len(pts), 2), "y": round(sum(p[1] for p in pts) / len(pts), 2)}
        for name, pts in sorted(streets.items())
    ]
    return {
        "buildings": buildings,
        "roads": roads,
        "water": water,
        "tiles": tiles,
        "streets": street_points,
        "spawn": spawn,
    }


def _boxes(buildings: list[dict]) -> list[tuple[float, float, float, float]]:
    boxes = []
    for building in buildings:
        xs = [point[0] for point in building["ring"]]
        ys = [point[1] for point in building["ring"]]
        boxes.append((min(xs), min(ys), max(xs), max(ys)))
    return boxes


def _covered(x: float, y: float, boxes: list[tuple[float, float, float, float]], margin: float) -> bool:
    return any(
        x0 - margin <= x <= x1 + margin and y0 - margin <= y <= y1 + margin
        for x0, y0, x1, y1 in boxes
    )


def _spawn(buildings: list[dict], roads: list[dict], site: dict) -> dict:
    lat0, lon0 = site["lat0"], site["lon0"]
    boxes = _boxes(buildings)
    best = None
    best_score = 1e18
    for road in roads:
        if road["highway"] not in {"residential", "living_street", "unclassified", "tertiary", "secondary", "primary"}:
            continue
        points = road["points"]
        for index in range(len(points) - 1):
            x, y = points[index]
            x2, y2 = points[index + 1]
            if (x, y) == (x2, y2):
                continue
            angle = math.degrees(math.atan2(x2 - x, y2 - y))
            placed = _place(x, y, angle)
            if _covered(placed["x"], placed["y"], boxes, 5.0):
                continue
            if any(_covered(vehicle["x"], vehicle["y"], boxes, 3.0) for vehicle in placed["vehicles"]):
                continue
            score = math.hypot(x, y)
            if score < best_score:
                best_score = score
                best = placed
    if best is None:
        best = _place(0.0, 0.0, 0.0)
    lat, lon = to_wgs(best["x"], best["y"], lat0, lon0)
    best["lat"] = round(lat, 6)
    best["lon"] = round(lon, 6)
    return best


def _place(x: float, y: float, angle: float) -> dict:
    radians = math.radians(angle)
    forward = (math.sin(radians), math.cos(radians))
    right = (math.cos(radians), -math.sin(radians))
    return {
        "x": round(x + right[0] * 6.0, 2),
        "y": round(y + right[1] * 6.0, 2),
        "angle": round(angle, 1),
        "vehicles": [
            {"model": 462, "x": round(x, 2), "y": round(y, 2), "angle": round(angle, 1)},
            {
                "model": 462,
                "x": round(x + forward[0] * 7.0, 2),
                "y": round(y + forward[1] * 7.0, 2),
                "angle": round(angle, 1),
            },
            {
                "model": 404,
                "x": round(x - forward[0] * 8.0, 2),
                "y": round(y - forward[1] * 8.0, 2),
                "angle": round(angle, 1),
            },
        ],
    }


def _ribbon_width(road: dict) -> float:
    highway = str(road.get("highway") or "")
    try:
        width = float(road.get("width") or 0.0)
    except (TypeError, ValueError):
        width = 0.0
    floor = MIN_RIBBON_WIDTH.get(highway, 0.0)
    if width < 2.5:
        floor = max(floor, 3.5)
    return max(width, floor)


def _ribbon(points: list[tuple[float, float]], width: float) -> list[tuple[float, float]]:
    if len(points) < 2:
        return []
    left = []
    right = []
    for index, (x, y) in enumerate(points):
        if index == 0:
            dx, dy = points[1][0] - x, points[1][1] - y
        elif index == len(points) - 1:
            dx, dy = x - points[index - 1][0], y - points[index - 1][1]
        else:
            dx = points[index + 1][0] - points[index - 1][0]
            dy = points[index + 1][1] - points[index - 1][1]
        length = math.hypot(dx, dy) or 1.0
        nx, ny = -dy / length * width * 0.5, dx / length * width * 0.5
        left.append((x + nx, y + ny))
        right.append((x - nx, y - ny))
    return left + list(reversed(right))


class Mesh:
    def __init__(self) -> None:
        self.positions: list[tuple[float, float, float]] = []
        self.normals: list[tuple[float, float, float]] = []
        self.uvs: list[tuple[float, float]] = []
        self.colors: list[tuple[int, int, int, int]] = []
        self.indices: list[int] = []

    def add(self, position, normal, uv, color) -> int:
        self.positions.append(position)
        self.normals.append(normal)
        self.uvs.append(uv)
        self.colors.append(color)
        return len(self.positions) - 1

    def tri(self, a: int, b: int, c: int) -> None:
        self.indices.extend((a, b, c))

    def extend(self, other: Mesh) -> None:
        """Дописать чужой кусок. Индексы сдвигаются, дом остаётся одной сеткой."""
        base = len(self.positions)
        self.positions.extend(other.positions)
        self.normals.extend(other.normals)
        self.uvs.extend(other.uvs)
        self.colors.extend(other.colors)
        self.indices.extend(index + base for index in other.indices)


def _shift(point, normal, distance: float):
    return (
        point[0] + normal[0] * distance,
        point[1] + normal[1] * distance,
        point[2] + normal[2] * distance,
    )


# Низ стены совпадает с верхом площадки 18754 (её ставят на ground-0.55, верх на ground-0.05).
WALK_Z = -0.05
# Клетка 15 м на плитке 150 м: своя сфера около 15 м, камера в ней не тонет, как в сфере всей плитки.
CELL_DIV = 10
MAX_PIECE_RADIUS = 24.0


def _wall(mesh: Mesh, x1: float, y1: float, x2: float, y2: float, height: float, color) -> None:
    length = math.hypot(x2 - x1, y2 - y1)
    steps = max(1, math.ceil(length / 8.0))
    for step in range(steps):
        t0 = step / steps
        t1 = (step + 1) / steps
        ax = x1 + (x2 - x1) * t0
        ay = y1 + (y2 - y1) * t0
        bx = x1 + (x2 - x1) * t1
        by = y1 + (y2 - y1) * t1
        _quad(
            mesh,
            [(ax, ay, WALK_Z), (bx, by, WALK_Z), (bx, by, height), (ax, ay, height)],
            color,
        )


def _quad(mesh: Mesh, corners, color, *, flip: bool = False) -> None:
    """Четыре угла по обходу. UV: (0,0), (1,0), (1,1), (0,1).

    flip оставляет те же UV на тех же углах и только разворачивает нормаль
    и порядок треугольников. Без flip вызов как раньше.
    """
    a, b, c, d = corners
    normal = _normal(a, b, c)
    if flip:
        normal = _scale(normal, -1.0)
    i0 = mesh.add(a, normal, (0.0, 0.0), color)
    i1 = mesh.add(b, normal, (1.0, 0.0), color)
    i2 = mesh.add(c, normal, (1.0, 1.0), color)
    i3 = mesh.add(d, normal, (0.0, 1.0), color)
    if flip:
        mesh.tri(i0, i2, i1)
        mesh.tri(i0, i3, i2)
    else:
        mesh.tri(i0, i1, i2)
        mesh.tri(i0, i2, i3)
    back = _scale(normal, -1.0)
    ba, bb, bc, bd = (_shift(corner, normal, -0.03) for corner in (a, b, c, d))
    j0 = mesh.add(ba, back, (0.0, 0.0), color)
    j1 = mesh.add(bb, back, (1.0, 0.0), color)
    j2 = mesh.add(bc, back, (1.0, 1.0), color)
    j3 = mesh.add(bd, back, (0.0, 1.0), color)
    if flip:
        mesh.tri(j0, j1, j2)
        mesh.tri(j0, j2, j3)
    else:
        mesh.tri(j0, j2, j1)
        mesh.tri(j0, j3, j2)


def _deck(mesh: Mesh, corners, color) -> None:
    """Плашка с верхом вверх. Кожа на 0.03 м ниже и не накрывает ленту."""
    a, b, c, d = corners
    if _normal(a, b, c)[2] < 0.0:
        a, b, c, d = a, d, c, b
    up = (0.0, 0.0, 1.0)
    down = (0.0, 0.0, -1.0)
    i0 = mesh.add(a, up, (0.0, 0.0), color)
    i1 = mesh.add(b, up, (1.0, 0.0), color)
    i2 = mesh.add(c, up, (1.0, 1.0), color)
    i3 = mesh.add(d, up, (0.0, 1.0), color)
    mesh.tri(i0, i1, i2)
    mesh.tri(i0, i2, i3)
    ba = (a[0], a[1], a[2] - 0.03)
    bb = (b[0], b[1], b[2] - 0.03)
    bc = (c[0], c[1], c[2] - 0.03)
    bd = (d[0], d[1], d[2] - 0.03)
    j0 = mesh.add(ba, down, (0.0, 0.0), color)
    j1 = mesh.add(bb, down, (1.0, 0.0), color)
    j2 = mesh.add(bc, down, (1.0, 1.0), color)
    j3 = mesh.add(bd, down, (0.0, 1.0), color)
    mesh.tri(j0, j2, j1)
    mesh.tri(j0, j3, j2)


def _scale(normal, factor: float):
    return (normal[0] * factor, normal[1] * factor, normal[2] * factor)


def _normal(a, b, c) -> tuple[float, float, float]:
    ux, uy, uz = b[0] - a[0], b[1] - a[1], b[2] - a[2]
    vx, vy, vz = c[0] - a[0], c[1] - a[1], c[2] - a[2]
    nx = uy * vz - uz * vy
    ny = uz * vx - ux * vz
    nz = ux * vy - uy * vx
    length = math.sqrt(nx * nx + ny * ny + nz * nz) or 1.0
    return nx / length, ny / length, nz / length


def tile_mesh(layout: dict, tile: dict, tile_m: float) -> tuple[Mesh, list[tuple[float, float, float, float, float, float]]]:
    half = tile_m * 0.5
    cx, cy = tile["cx"], tile["cy"]
    xmin, xmax = cx - half, cx + half
    ymin, ymax = cy - half, cy + half
    mesh = Mesh()
    boxes: list[tuple[float, float, float, float, float, float]] = []
    pad = 0.3
    step = 40.0
    cursor_x = -half - pad
    while cursor_x < half + pad:
        cursor_y = -half - pad
        next_x = min(cursor_x + step, half + pad)
        while cursor_y < half + pad:
            next_y = min(cursor_y + step, half + pad)
            boxes.append((cursor_x, cursor_y, -8.0, next_x, next_y, 0.0))
            cursor_y = next_y
        cursor_x = next_x
    ground = GROUND
    # Один квадрат на всю плитку пропадает у камеры: движок выкидывает слишком большой треугольник.
    cell = 10.0
    cursor_x = -half
    while cursor_x < half - 1e-4:
        next_x = min(cursor_x + cell, half)
        cursor_y = -half
        while cursor_y < half - 1e-4:
            next_y = min(cursor_y + cell, half)
            _quad(
                mesh,
                [
                    (cursor_x, cursor_y, 0.03),
                    (next_x, cursor_y, 0.03),
                    (next_x, next_y, 0.03),
                    (cursor_x, next_y, 0.03),
                ],
                ground,
            )
            cursor_y = next_y
        cursor_x = next_x
    for building in layout["buildings"]:
        ring = building["ring"]
        if math.floor(building["x"] / tile_m) != tile["ix"] or math.floor(building["y"] / tile_m) != tile["iy"]:
            continue
        local = [(x - cx, y - cy) for x, y in ring]
        color = COLORS.get(building["kind"], COLORS["yes"])
        height = building["height"]
        for (x1, y1), (x2, y2) in zip(local, local[1:] + local[:1]):
            _wall(mesh, x1, y1, x2, y2, height, color)
        roof = (min(255, color[0] + 18), min(255, color[1] + 16), min(255, color[2] + 12), 255)
        for a, b, c in triangulate(local):
            _quad_tri(mesh, (*a, height), (*b, height), (*c, height), roof)
        xs = [x for x, _y in local]
        ys = [y for _x, y in local]
        boxes.append(_solid(min(xs), min(ys), 0.05, max(xs), max(ys), height))
    for pond in layout["water"]:
        local = clip_rect([(x, y) for x, y in pond["points"]], xmin, ymin, xmax, ymax)
        local = [(x - cx, y - cy) for x, y in local]
        if len(local) < 3:
            continue
        for a, b, c in triangulate(local):
            _quad_tri(mesh, (*a, 0.12), (*b, 0.12), (*c, 0.12), WATER)
    for road in layout["roads"]:
        points = road["points"]
        color = ROAD_COLOR.get(road["highway"], (108, 106, 100, 255))
        lift = ROAD_LIFT.get(road["highway"], 0.30)
        width = _ribbon_width(road)
        for start, end in zip(points, points[1:]):
            mid = ((start[0] + end[0]) * 0.5, (start[1] + end[1]) * 0.5)
            if math.floor(mid[0] / tile_m) != tile["ix"] or math.floor(mid[1] / tile_m) != tile["iy"]:
                continue
            span = math.hypot(end[0] - start[0], end[1] - start[1])
            pieces = max(1, math.ceil(span / 12.0))
            for piece in range(pieces):
                t0 = piece / pieces
                t1 = (piece + 1) / pieces
                a = (start[0] + (end[0] - start[0]) * t0, start[1] + (end[1] - start[1]) * t0)
                b = (start[0] + (end[0] - start[0]) * t1, start[1] + (end[1] - start[1]) * t1)
                ribbon = _ribbon([a, b], width)
                local = [(x - cx, y - cy, lift) for x, y in ribbon]
                if len(local) == 4:
                    _deck(mesh, local, color)
    return mesh, boxes


def _solid(x0: float, y0: float, z0: float, x1: float, y1: float, z1: float) -> tuple[float, float, float, float, float, float]:
    if x1 - x0 < 0.4:
        mid = (x0 + x1) * 0.5
        x0, x1 = mid - 0.2, mid + 0.2
    if y1 - y0 < 0.4:
        mid = (y0 + y1) * 0.5
        y0, y1 = mid - 0.2, mid + 0.2
    return (x0, y0, z0, x1, y1, z1)


def _quad_tri(mesh: Mesh, a, b, c, color) -> None:
    normal = _normal(a, b, c)
    i0 = mesh.add(a, normal, (0.0, 0.0), color)
    i1 = mesh.add(b, normal, (1.0, 0.0), color)
    i2 = mesh.add(c, normal, (1.0, 1.0), color)
    mesh.tri(i0, i1, i2)
    back = _scale(normal, -1.0)
    ba, bb, bc = (_shift(corner, normal, -0.03) for corner in (a, b, c))
    j0 = mesh.add(ba, back, (0.0, 0.0), color)
    j1 = mesh.add(bb, back, (1.0, 0.0), color)
    j2 = mesh.add(bc, back, (1.0, 1.0), color)
    mesh.tri(j0, j2, j1)


def grass_mesh(half: float) -> Mesh:
    mesh = Mesh()
    _add_grass(mesh, half, 5.0)
    return mesh


def _add_grass(mesh: Mesh, half: float, step: float) -> None:
    z = 0.03
    cursor_x = -half
    while cursor_x < half - 1e-6:
        next_x = min(cursor_x + step, half)
        cursor_y = -half
        while cursor_y < half - 1e-6:
            next_y = min(cursor_y + step, half)
            _quad(
                mesh,
                [
                    (cursor_x, cursor_y, z),
                    (next_x, cursor_y, z),
                    (next_x, next_y, z),
                    (cursor_x, next_y, z),
                ],
                GROUND,
            )
            cursor_y = next_y
        cursor_x = next_x


def _clip_segment(
    x1: float, y1: float, x2: float, y2: float, xmin: float, ymin: float, xmax: float, ymax: float
):
    dx = x2 - x1
    dy = y2 - y1
    t0, t1 = 0.0, 1.0
    for edge, delta in ((-dx, x1 - xmin), (dx, xmax - x1), (-dy, y1 - ymin), (dy, ymax - y1)):
        if abs(edge) < 1e-12:
            if delta < 0:
                return None
            continue
        t = delta / edge
        if edge < 0:
            if t > t1:
                return None
            if t > t0:
                t0 = t
        else:
            if t < t0:
                return None
            if t < t1:
                t1 = t
    if t1 - t0 < 1e-5:
        return None
    return (x1 + t0 * dx, y1 + t0 * dy, x1 + t1 * dx, y1 + t1 * dy)


def _add_polygon(mesh: Mesh, ring, z: float, color, origin_x: float, origin_y: float) -> bool:
    local = [(x - origin_x, y - origin_y) for x, y in ring]
    if len(local) < 3:
        return False
    added = False
    for a, b, c in triangulate(local):
        _quad_tri(mesh, (*a, z), (*b, z), (*c, z), color)
        added = True
    return added


def _overlap_keys(xmin: float, ymin: float, xmax: float, ymax: float, cell_m: float, existing: set):
    ix0 = math.floor(xmin / cell_m)
    iy0 = math.floor(ymin / cell_m)
    ix1 = math.floor((xmax - 1e-6) / cell_m)
    iy1 = math.floor((ymax - 1e-6) / cell_m)
    for ix in range(ix0, ix1 + 1):
        for iy in range(iy0, iy1 + 1):
            if (ix, iy) in existing:
                yield ix, iy


def _copy_tri(source: Mesh, dest: Mesh, a: int, b: int, c: int) -> None:
    ids = []
    for index in (a, b, c):
        ids.append(dest.add(source.positions[index], source.normals[index], source.uvs[index], source.colors[index]))
    dest.tri(*ids)


def _recenter(mesh: Mesh) -> tuple[Mesh, float, float]:
    xs = [point[0] for point in mesh.positions]
    ys = [point[1] for point in mesh.positions]
    ox = (min(xs) + max(xs)) * 0.5
    oy = (min(ys) + max(ys)) * 0.5
    mesh.positions = [(point[0] - ox, point[1] - oy, point[2]) for point in mesh.positions]
    return mesh, ox, oy


def _mesh_radius(mesh: Mesh) -> float:
    xs = [point[0] for point in mesh.positions]
    ys = [point[1] for point in mesh.positions]
    zs = [point[2] for point in mesh.positions]
    center = ((min(xs) + max(xs)) * 0.5, (min(ys) + max(ys)) * 0.5, (min(zs) + max(zs)) * 0.5)
    return max(math.dist(center, point) for point in mesh.positions)


def _bounds_box(mesh: Mesh) -> tuple[float, float, float, float, float, float]:
    xs = [point[0] for point in mesh.positions]
    ys = [point[1] for point in mesh.positions]
    zs = [point[2] for point in mesh.positions]
    z0, z1 = min(zs), max(zs)
    if z1 - z0 < 0.2:
        z0 -= 0.1
        z1 += 0.1
    return (min(xs), min(ys), z0, max(xs), max(ys), z1)


def _explode(mesh: Mesh, world_x: float, world_y: float, depth: int = 0) -> list[dict]:
    if not mesh.indices:
        return []
    if _mesh_radius(mesh) <= MAX_PIECE_RADIUS or depth >= 4 or len(mesh.indices) <= 3:
        mesh, ox, oy = _recenter(mesh)
        return [{"x": world_x + ox, "y": world_y + oy, "mesh": mesh, "boxes": [_bounds_box(mesh)]}]
    groups = [Mesh() for _ in range(4)]
    indices = mesh.indices
    for cursor in range(0, len(indices), 3):
        a, b, c = indices[cursor], indices[cursor + 1], indices[cursor + 2]
        cx = (mesh.positions[a][0] + mesh.positions[b][0] + mesh.positions[c][0]) / 3.0
        cy = (mesh.positions[a][1] + mesh.positions[b][1] + mesh.positions[c][1]) / 3.0
        group = (0 if cx < 0.0 else 1) + (0 if cy < 0.0 else 2)
        _copy_tri(mesh, groups[group], a, b, c)
    pieces = []
    for group in groups:
        pieces.extend(_explode(group, world_x, world_y, depth + 1))
    return pieces


def layout_pieces(layout: dict, tile_m: float) -> dict:
    """Трава — одна модель на все клетки. Дороги и дома — отдельные модели со своей сферой."""
    cells_n = CELL_DIV
    cell_m = tile_m / cells_n
    cells: dict[tuple[int, int], dict] = {}
    for tile in layout["tiles"]:
        for row in range(cells_n):
            for col in range(cells_n):
                ix = tile["ix"] * cells_n + col
                iy = tile["iy"] * cells_n + row
                cells[(ix, iy)] = {
                    "x": (ix + 0.5) * cell_m,
                    "y": (iy + 0.5) * cell_m,
                    "mesh": Mesh(),
                    "extra": False,
                }
    existing = set(cells)
    for building in layout["buildings"]:
        ring = [(point[0], point[1]) for point in building["ring"]]
        if len(ring) < 3:
            continue
        xs = [point[0] for point in ring]
        ys = [point[1] for point in ring]
        color = COLORS.get(building["kind"], COLORS["yes"])
        roof = (min(255, color[0] + 18), min(255, color[1] + 16), min(255, color[2] + 12), 255)
        height = building["height"]
        edges = list(zip(ring, ring[1:] + ring[:1]))
        roof_tris = triangulate(ring)
        for ix, iy in _overlap_keys(min(xs), min(ys), max(xs), max(ys), cell_m, existing):
            cell = cells[(ix, iy)]
            xmin, ymin = ix * cell_m, iy * cell_m
            xmax, ymax = xmin + cell_m, ymin + cell_m
            for (x1, y1), (x2, y2) in edges:
                clipped = _clip_segment(x1, y1, x2, y2, xmin, ymin, xmax, ymax)
                if clipped is None:
                    continue
                _wall(
                    cell["mesh"],
                    clipped[0] - cell["x"],
                    clipped[1] - cell["y"],
                    clipped[2] - cell["x"],
                    clipped[3] - cell["y"],
                    height,
                    color,
                )
                cell["extra"] = True
            for a, b, c in roof_tris:
                clipped = clip_rect([a, b, c], xmin, ymin, xmax, ymax)
                if _add_polygon(cell["mesh"], clipped, height, roof, cell["x"], cell["y"]):
                    cell["extra"] = True
    for road in layout["roads"]:
        points = road["points"]
        color = ROAD_COLOR.get(road["highway"], (108, 106, 100, 255))
        lift = ROAD_LIFT.get(road["highway"], 0.08)
        for start, end in zip(points, points[1:]):
            span = math.hypot(end[0] - start[0], end[1] - start[1])
            pieces = max(1, math.ceil(span / 12.0))
            for piece in range(pieces):
                t0 = piece / pieces
                t1 = (piece + 1) / pieces
                a = (start[0] + (end[0] - start[0]) * t0, start[1] + (end[1] - start[1]) * t0)
                b = (start[0] + (end[0] - start[0]) * t1, start[1] + (end[1] - start[1]) * t1)
                ribbon = _ribbon([a, b], road["width"])
                if len(ribbon) < 3:
                    continue
                rxs = [point[0] for point in ribbon]
                rys = [point[1] for point in ribbon]
                for ix, iy in _overlap_keys(min(rxs), min(rys), max(rxs), max(rys), cell_m, existing):
                    cell = cells[(ix, iy)]
                    xmin, ymin = ix * cell_m, iy * cell_m
                    clipped = clip_rect(ribbon, xmin, ymin, xmin + cell_m, ymin + cell_m)
                    if _add_polygon(cell["mesh"], clipped, lift, color, cell["x"], cell["y"]):
                        cell["extra"] = True
    for pond in layout["water"]:
        ring = [(point[0], point[1]) for point in pond["points"]]
        if len(ring) < 3:
            continue
        xs = [point[0] for point in ring]
        ys = [point[1] for point in ring]
        for ix, iy in _overlap_keys(min(xs), min(ys), max(xs), max(ys), cell_m, existing):
            cell = cells[(ix, iy)]
            xmin, ymin = ix * cell_m, iy * cell_m
            clipped = clip_rect(ring, xmin, ymin, xmin + cell_m, ymin + cell_m)
            if _add_polygon(cell["mesh"], clipped, 0.12, WATER, cell["x"], cell["y"]):
                cell["extra"] = True
    uniques = []
    for cell in cells.values():
        if not cell["extra"]:
            continue
        uniques.extend(_explode(cell["mesh"], cell["x"], cell["y"]))
    return {
        "cells_n": cells_n,
        "cell_m": cell_m,
        "half": tile_m * 0.5,
        "uniques": uniques,
    }
