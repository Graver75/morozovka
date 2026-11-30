"""Земля посёлка для MTA: трава, полотно дорог и вода плитками по 150 м.

Запуск: python -m morozovka mta-ground
Сетка в локальных метрах от lat0/lon0. Верх травы и коллизии — местный z=0.
Объект ставится на z=20, без якоря 500 и без масштаба.
Текстуры лежат в models/ground/shared.txd. Этот модуль txd не собирает.
"""

from __future__ import annotations

import io
import json
import math
from pathlib import Path

from rwfury.col import Col, ColBounds, ColBox, ColFace, ColModel, ColSurface
from rwfury.dff import Dff
from rwfury.dff_parts.models import (
    BinMeshPLG,
    BinMeshSplit,
    CollisionData,
    DffAtomic,
    DffFrame,
    DffGeometry,
    DffMaterial,
    MorphTarget,
)
from rwfury.rwbinary import (
    GEO_MODULATE_COLOR,
    GEO_NORMALS,
    GEO_POSITIONS,
    GEO_PRELIT,
    GEO_TEXTURED,
    RwBinaryWriter,
)

from morozovka.build import ROOT, load_site
from morozovka.geo import clip_rect, subdivide, to_local, triangulate
from morozovka.mesh import WATER

PLACEMENT_Z = 20.0
GRASS_Z = 0.0
WATER_Z = -0.06
COLLISION_BOTTOM = -1.0
COLLISION_PAD = 0.35
GRASS_STEP = 10.0
ROAD_STEP = 12.0
LIP = 0.25
LIP_Z = -0.01
# Номера моделей в картах не назначаются здесь. Диапазон 12800–14428 дырявый.
# Лог 04:58 отверг всю землю 14077–14382. Живые плитки g0307–g0352 — это 14383–14428.
# Отвергнутые g0001–g0306 лежат в COL как 2294–2599. Следующий экспорт читает эти id из col.
# 1086, 1087, 1382, 1385 и 1396–1406 — не объекты. maps/ground.map этот модуль не пишет.
REJECTED_MODELS = set(range(14077, 14383)) | {1086, 1087, 1382, 1385} | set(range(1396, 1407))
# GRASS_SHORT_LUSH. Не гравий и не металл: игрок стоит на траве.
GRASS_MATERIAL = 8
RW_VERSION = 0x1803FFFF
GEO_FLAGS = GEO_POSITIONS | GEO_TEXTURED | GEO_PRELIT | GEO_NORMALS | GEO_MODULATE_COLOR
WHITE = (255, 255, 255, 255)
UP = (0.0, 0.0, 1.0)
# Имена уже лежат в shared.txd. Повтор асфальта и травы — около 4 м.
TEX_ASPHALT = "gnd_asphalt"
TEX_CURB = "gnd_curb"
TEX_GRASS = "gnd_grass"
TEX_TUFT = "gnd_tuft"
TEX_LINE = "gnd_line"
UV_REPEAT = 4.0
CURB_REPEAT = 2.0
LINE_CLASSES = {"primary", "secondary", "tertiary", "residential"}
# Tar_1line256HV: штрих идёт вдоль верхнего края кадра, ниже асфальт.
# U — вдоль дороги и повторяется. Высота текстуры (V) равна одной полосе.
LANE = 3.2
LINE_V = 3.5 / 256.0
TUFT_STEP = 6.0
TUFT_CLEAR = 0.35
TUFT_WIDTH = 0.6
TUFT_HEIGHT = 0.4
TUFT_Z = 0.01
TEXTURES = {TEX_ASPHALT, TEX_CURB, TEX_GRASS, TEX_TUFT, TEX_LINE}

# Полная ширина асфальта, не половина. Тег width из OSM, иначе полосы × 3.2 м,
# иначе эти числа. Уже класса лента не становится.
CLASS_WIDTH = {
    "motorway": 14.0,
    "motorway_link": 12.0,
    "trunk": 14.0,
    "trunk_link": 12.0,
    "primary": 14.0,
    "primary_link": 12.0,
    "secondary": 12.0,
    "secondary_link": 10.0,
    "tertiary": 10.0,
    "tertiary_link": 8.0,
    "unclassified": 10.0,
    "residential": 10.0,
    "living_street": 8.0,
    "service": 6.0,
    "busway": 6.0,
    "track": 5.0,
    "cycleway": 2.8,
    "pedestrian": 3.2,
    "footway": 3.0,
    "path": 2.5,
    "bridleway": 2.8,
    "steps": 2.5,
}
# Выше ранг — верхнее полотно. Одинаковый ранг — одна поверхность, без второй копии.
CLASS_RANK = {
    "steps": 1,
    "path": 1,
    "bridleway": 1,
    "cycleway": 1,
    "footway": 1,
    "pedestrian": 1,
    "track": 2,
    "busway": 3,
    "service": 3,
    "living_street": 4,
    "unclassified": 4,
    "residential": 4,
    "tertiary_link": 5,
    "tertiary": 5,
    "secondary_link": 6,
    "secondary": 6,
    "primary_link": 7,
    "primary": 7,
    "trunk_link": 7,
    "trunk": 7,
    "motorway_link": 7,
    "motorway": 7,
}
# Несколько сантиметров между классами, чтобы общая кромка не мерцала.
# Трава остаётся на 0. Коллизия COL округляет к 1/128 м, эти ступени не сливаются.
CLASS_Z = {
    "steps": 0.02,
    "path": 0.02,
    "bridleway": 0.02,
    "cycleway": 0.02,
    "footway": 0.02,
    "pedestrian": 0.02,
    "track": 0.03,
    "busway": 0.04,
    "service": 0.04,
    "living_street": 0.05,
    "unclassified": 0.05,
    "residential": 0.05,
    "tertiary_link": 0.06,
    "tertiary": 0.06,
    "secondary_link": 0.07,
    "secondary": 0.07,
    "primary_link": 0.08,
    "primary": 0.08,
    "trunk_link": 0.08,
    "trunk": 0.08,
    "motorway_link": 0.08,
    "motorway": 0.08,
}
CARRIAGEWAYS = {
    "motorway",
    "motorway_link",
    "trunk",
    "trunk_link",
    "primary",
    "primary_link",
    "secondary",
    "secondary_link",
    "tertiary",
    "tertiary_link",
    "unclassified",
    "residential",
    "living_street",
    "service",
    "busway",
}
# Узкая тёмная кромка снаружи полотна. Высота кромки — пара сантиметров, не скат через чужую дорогу.
SHOULDER = 0.28
PATH_SHOULDER = 0.12
CURB_DROP = 0.02
# Нижний класс обрезается внутри следа верхнего, плюс небольшой зазор, чтобы полигоны не лежали друг на друге.
CLIP_MARGIN = 0.08
# Тот же ранг: одна лента идёт сквозь перекрёсток, вторая обрывается у её кромки.
SAME_MARGIN = 0.02
# Шов плитки принадлежит одной клетке. Зазор меньше сантиметра, площади не повторяются.
TILE_SEAM = 0.004
CELL = 36.0
HARD_SURFACES = {"asphalt", "paved"}
CONCRETE_SURFACES = {"concrete", "concrete:plates"}
STONE_SURFACES = {"paving_stones", "sett", "cobblestone", "unhewn_cobblestone"}
SOFT_SURFACES = {
    "ground",
    "dirt",
    "earth",
    "sand",
    "mud",
    "grass",
    "grass_paver",
    "unpaved",
    "compacted",
    "fine_gravel",
    "gravel",
    "pebblestone",
    "tartan",
    "wood",
}
# Коллизия: 1 асфальт, 4 плитка, 6 гравий. 8 — трава, её держит бокс площадки.
MAT_TARMAC = 1
MAT_PAVEMENT = 4
MAT_GRAVEL = 6


def export_mta_ground(root: Path = ROOT) -> dict:
    site = load_site(root)
    town_path = root / "data" / "town.json"
    if not town_path.exists():
        raise SystemExit("нет data/town.json, сначала: python -m morozovka import <файл.osm>")
    town = json.loads(town_path.read_text(encoding="utf-8"))
    lat0 = float(site["lat0"])
    lon0 = float(site["lon0"])
    tile = float(site["tile_m"])
    if tile < 50.0 or tile > 400.0:
        raise SystemExit(f"tile_m={tile} — для земли MTA нужна плитка около 150 м")
    bbox = _bbox_local(site, lat0, lon0)
    tiles = _tiles(bbox, tile)
    road_tags = _load_road_tags(root)
    roads, tufts, road_segments = _roads(town, lat0, lon0, tiles, tile, bbox, road_tags)
    water = _water(town, lat0, lon0)
    ground_dir = root / "mta" / "resources" / "morozovka" / "models" / "ground"
    map_path = root / "mta" / "resources" / "morozovka" / "maps" / "ground.map"
    json_path = root / "mta" / "resources" / "morozovka" / "placements" / "ground.json"
    ground_dir.mkdir(parents=True, exist_ok=True)
    map_path.parent.mkdir(parents=True, exist_ok=True)
    json_path.parent.mkdir(parents=True, exist_ok=True)

    placements = []
    water_tiles = 0
    drawn_segments = 0
    road_faces_total = 0
    tuft_total = 0
    line_tris = 0
    line_path = None
    tuft_path = None
    if road_segments[1] == 0:
        raise SystemExit("в снимке нет отрезков дорог внутри bbox")
    half = tile * 0.5
    stored_ids = [_stored_model_id(ground_dir / f"g{index:04d}.col") for index in range(1, len(tiles) + 1)]
    for index, tile_info in enumerate(tiles, start=1):
        mesh = _TexMesh()
        key = (tile_info["ix"], tile_info["iy"])
        segments = roads.get(key, [])
        drawn_segments += len(segments)
        water_here = _tile_water(water, tile_info, tile)
        _add_grass(mesh, half, tile, water_here, tile_info["cx"], tile_info["cy"])
        for pond in water_here:
            if _add_water(mesh, pond, tile_info["cx"], tile_info["cy"]):
                water_tiles += 1
        road_faces: list[tuple] = []
        tile_line = 0
        for piece in segments:
            made = _add_piece(mesh, road_faces, piece, tile_info["cx"], tile_info["cy"])
            if piece["texture"] == TEX_LINE:
                tile_line += made
        road_faces_total += len(road_faces)
        tile_tuft = 0
        for world_x, world_y, yaw in tufts.get(key, ()):
            if _in_ponds(water, world_x, world_y):
                continue
            _add_tuft(mesh, world_x - tile_info["cx"], world_y - tile_info["cy"], yaw)
            tuft_total += 1
            tile_tuft += 1
        if not mesh.faces:
            _add_up_quad(
                mesh,
                [(-half, -half, GRASS_Z), (half, -half, GRASS_Z), (half, half, GRASS_Z), (-half, half, GRASS_Z)],
                TEX_GRASS,
                tile_info["cx"],
                tile_info["cy"],
            )
        name = f"g{index:04d}"
        model_id = stored_ids[index - 1]
        box = (
            -half - COLLISION_PAD,
            -half - COLLISION_PAD,
            COLLISION_BOTTOM,
            half + COLLISION_PAD,
            half + COLLISION_PAD,
            GRASS_Z,
        )
        collision = _ground_col(name, model_id, box, road_faces)
        dff = _write_ground_dff(name, mesh, collision)
        (ground_dir / f"{name}.dff").write_bytes(dff)
        (ground_dir / f"{name}.col").write_bytes(collision)
        placements.append(
            {
                "file": f"models/ground/{name}.dff",
                "col": f"models/ground/{name}.col",
                "txd": "models/ground/shared.txd",
                "x": round(tile_info["cx"], 2),
                "y": round(tile_info["cy"], 2),
                "z": PLACEMENT_Z,
                "rx": 0,
                "ry": 0,
                "rz": 0,
                "lod": 600,
                "model": model_id,
            }
        )
        if tile_line > line_tris:
            line_tris = tile_line
            line_path = ground_dir / f"{name}.dff"
        if tuft_path is None and tile_tuft:
            tuft_path = ground_dir / f"{name}.dff"
        if index == 1 or index % 40 == 0 or index == len(tiles):
            print(f"плитка {index}/{len(tiles)} {name}", flush=True)

    if road_faces_total == 0:
        raise RuntimeError("на плитках нет полотна дороги")
    if line_tris == 0:
        raise RuntimeError("нет осевой полосы gnd_line")
    if tuft_total == 0:
        raise RuntimeError("на плитке нет карточек травы")
    written = {Path(item["file"]).stem for item in placements}
    for pattern in ("g*.dff", "g*.col"):
        for stale in ground_dir.glob(pattern):
            if stale.stem not in written:
                stale.unlink()
    json_path.write_text(json.dumps(placements, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    # maps/ground.map не пишем: id объектов чинит другая правка, генератор их не выдаёт.
    _check_outputs(ground_dir, placements, bbox, tile, water_tiles, line_path, tuft_path)
    summary = {
        "tiles": len(placements),
        "road_ways": road_segments[0],
        "road_segments": road_segments[1],
        "road_segments_drawn": drawn_segments,
        "road_faces": road_faces_total,
        "tufts": tuft_total,
        "water_polygons": len(water),
        "water_tiles": water_tiles,
        "water_included": water_tiles > 0,
        "grass_z": GRASS_Z,
        "water_z": WATER_Z,
        "deck_z": {name: CLASS_Z[name] for name in (
            "path", "footway", "track", "service", "residential", "tertiary", "secondary", "primary",
        )},
        "curb_drop": CURB_DROP,
        "shoulder": SHOULDER,
        "widths": dict(CLASS_WIDTH),
        "placement_z": PLACEMENT_Z,
        "json": str(json_path),
        "map": str(map_path),
        "models": str(ground_dir),
        "bbox_local": bbox,
        "coverage": _coverage(placements, tile),
    }
    print(
        f"плиток {summary['tiles']}, дорог OSM {summary['road_ways']}, "
        f"отрезков {summary['road_segments']}, нарисовано {summary['road_segments_drawn']}, "
        f"вода {'да' if summary['water_included'] else 'нет'} ({summary['water_polygons']} полигонов)"
    )
    print(
        f"трава z={GRASS_Z}, вода z={WATER_Z}, кромка на {CURB_DROP} м ниже своего полотна, "
        f"бордюр {SHOULDER} м"
    )
    print(
        "ширина полотна: "
        f"primary {CLASS_WIDTH['primary']}, secondary {CLASS_WIDTH['secondary']}, "
        f"tertiary {CLASS_WIDTH['tertiary']}, residential {CLASS_WIDTH['residential']}, "
        f"service {CLASS_WIDTH['service']}, track {CLASS_WIDTH['track']}, "
        f"footway {CLASS_WIDTH['footway']}, path {CLASS_WIDTH['path']}"
    )
    print(
        "z полотна: "
        f"path/footway {CLASS_Z['footway']}, track {CLASS_Z['track']}, "
        f"service {CLASS_Z['service']}, residential {CLASS_Z['residential']}, "
        f"tertiary {CLASS_Z['tertiary']}, secondary {CLASS_Z['secondary']}, "
        f"primary {CLASS_Z['primary']}"
    )
    print(
        f"текстуры {TEX_ASPHALT}, {TEX_CURB}, {TEX_GRASS}, {TEX_TUFT}, {TEX_LINE}; "
        f"карточек травы {summary['tufts']}"
    )
    print(f"покрытие x {summary['coverage']['min_x']:.1f}..{summary['coverage']['max_x']:.1f} "
          f"y {summary['coverage']['min_y']:.1f}..{summary['coverage']['max_y']:.1f}")
    print(f"bbox    x {bbox['min_x']:.1f}..{bbox['max_x']:.1f} y {bbox['min_y']:.1f}..{bbox['max_y']:.1f}")
    return summary


def _bbox_local(site: dict, lat0: float, lon0: float) -> dict:
    box = site["bbox"]
    corners = (
        to_local(box["south"], box["west"], lat0, lon0),
        to_local(box["south"], box["east"], lat0, lon0),
        to_local(box["north"], box["west"], lat0, lon0),
        to_local(box["north"], box["east"], lat0, lon0),
    )
    xs = [point[0] for point in corners]
    ys = [point[1] for point in corners]
    return {"min_x": min(xs), "max_x": max(xs), "min_y": min(ys), "max_y": max(ys)}


def _tiles(bbox: dict, tile: float) -> list[dict]:
    ix0 = math.floor(bbox["min_x"] / tile)
    ix1 = math.floor((bbox["max_x"] - 1e-6) / tile)
    iy0 = math.floor(bbox["min_y"] / tile)
    iy1 = math.floor((bbox["max_y"] - 1e-6) / tile)
    tiles = []
    for iy in range(iy0, iy1 + 1):
        for ix in range(ix0, ix1 + 1):
            tiles.append(
                {
                    "ix": ix,
                    "iy": iy,
                    "cx": (ix + 0.5) * tile,
                    "cy": (iy + 0.5) * tile,
                }
            )
    if not tiles:
        raise SystemExit("bbox посёлка не попал ни в одну плитку")
    return tiles


def _load_road_tags(root: Path) -> dict[int, dict]:
    path = root / "data" / "road_tags.json"
    if not path.exists():
        return {}
    raw = json.loads(path.read_text(encoding="utf-8"))
    tags = {}
    for key, value in raw.items():
        if not isinstance(value, dict):
            continue
        try:
            tags[int(key)] = value
        except (TypeError, ValueError):
            continue
    return tags


def _leading_number(text: str) -> float | None:
    number = ""
    for char in text:
        if char.isdigit() or (char == "." and "." not in number):
            number += char
        elif number:
            break
    if not number or number == ".":
        return None
    return float(number)


def _parse_meters(value) -> float | None:
    """Метры из тега width. Уже 2.5 м на этой камере снова линия, такой тег не берём."""
    if value is None:
        return None
    text = str(value).strip().lower().replace(",", ".")
    meters = _leading_number(text)
    if meters is None:
        return None
    if "ft" in text or "foot" in text or "feet" in text:
        meters *= 0.3048
    if meters < 2.5 or meters > 30.0:
        return None
    return meters


def _parse_lanes_width(value) -> float | None:
    if value is None:
        return None
    text = str(value).split(";")[0].split("|")[0].strip().replace(",", ".")
    lanes = _leading_number(text)
    if lanes is None or lanes < 1.0 or lanes > 8.0:
        return None
    return lanes * 3.2


def _road_width(highway: str, tag: dict) -> float:
    floor = CLASS_WIDTH.get(highway, 4.0)
    tagged = _parse_meters(tag.get("width"))
    if tagged is None:
        tagged = _parse_lanes_width(tag.get("lanes"))
    if tagged is None:
        return floor
    return max(floor, tagged)


def _surface_material(highway: str, surface) -> int:
    """Материал коллизии. Цвет полотна задаёт текстура, не вершина."""
    name = str(surface or "").strip().lower()
    if name in HARD_SURFACES or name in CONCRETE_SURFACES:
        return MAT_TARMAC
    if name in STONE_SURFACES:
        return MAT_PAVEMENT
    if name in SOFT_SURFACES:
        return MAT_GRAVEL
    if highway in CARRIAGEWAYS:
        return MAT_TARMAC
    if highway in {"footway", "pedestrian", "cycleway", "steps"}:
        return MAT_PAVEMENT
    return MAT_GRAVEL


def _miter_frame(points: list[tuple[float, float]]):
    perps = []
    for start, end in zip(points, points[1:]):
        dx = end[0] - start[0]
        dy = end[1] - start[1]
        length = math.hypot(dx, dy) or 1.0
        perps.append((-dy / length, dx / length))
    frame = []
    last = len(points) - 1
    for index, (x, y) in enumerate(points):
        if index == 0:
            nx, ny = perps[0]
            scale = 1.0
        elif index == last:
            nx, ny = perps[-1]
            scale = 1.0
        else:
            ax, ay = perps[index - 1]
            bx, by = perps[index]
            nx, ny = ax + bx, ay + by
            norm = math.hypot(nx, ny) or 1.0
            nx, ny = nx / norm, ny / norm
            dot = ax * nx + ay * ny
            scale = 1.0 / max(0.5, abs(dot))
        frame.append((x, y, nx, ny, scale))
    return frame


def _side(point, distance: float, sign: float) -> tuple[float, float]:
    x, y, nx, ny, scale = point
    reach = distance * scale * sign
    return (x + nx * reach, y + ny * reach)


def _xy_at(point, z: float) -> tuple[float, float, float]:
    return (point[0], point[1], z)


def _signed_area(poly) -> float:
    area = 0.0
    count = len(poly)
    for index in range(count):
        x1, y1 = poly[index][0], poly[index][1]
        x2, y2 = poly[(index + 1) % count][0], poly[(index + 1) % count][1]
        area += x1 * y2 - x2 * y1
    return area * 0.5


def _ccw(poly):
    if len(poly) < 3:
        return list(poly)
    if _signed_area(poly) < 0.0:
        return list(reversed(poly))
    return list(poly)


def _clean_poly(poly, limit: float = 0.004):
    if not poly:
        return []
    cleaned = [poly[0]]
    for point in poly[1:]:
        if math.hypot(point[0] - cleaned[-1][0], point[1] - cleaned[-1][1]) >= limit:
            cleaned.append(point)
    if len(cleaned) >= 2 and math.hypot(cleaned[0][0] - cleaned[-1][0], cleaned[0][1] - cleaned[-1][1]) < limit:
        cleaned.pop()
    return cleaned


def _bbox_of(poly) -> tuple[float, float, float, float]:
    xs = [point[0] for point in poly]
    ys = [point[1] for point in poly]
    return min(xs), min(ys), max(xs), max(ys)


def _bbox_hit(a, b, pad: float = 0.0) -> bool:
    return not (a[2] < b[0] - pad or a[0] > b[2] + pad or a[3] < b[1] - pad or a[1] > b[3] + pad)


def _left(ax: float, ay: float, bx: float, by: float, px: float, py: float) -> float:
    return (bx - ax) * (py - ay) - (by - ay) * (px - ax)


def _point_in_poly(x: float, y: float, poly) -> bool:
    count = len(poly)
    if count < 3:
        return False
    for index in range(count):
        ax, ay = poly[index][0], poly[index][1]
        bx, by = poly[(index + 1) % count][0], poly[(index + 1) % count][1]
        if _left(ax, ay, bx, by, x, y) < -1e-6:
            return False
    return True


def _edge_hit(px, py, pz, qx, qy, qz, ax, ay, bx, by):
    den = (qx - px) * (by - ay) - (qy - py) * (bx - ax)
    if abs(den) < 1e-12:
        return None
    t = ((ax - px) * (by - ay) - (ay - py) * (bx - ax)) / den
    if t < -1e-5 or t > 1.0 + 1e-5:
        return None
    t = max(0.0, min(1.0, t))
    return (px + t * (qx - px), py + t * (qy - py), pz + t * (qz - pz))


def _clip_halfplane(poly, ax: float, ay: float, bx: float, by: float):
    """Оставляет часть слева от направленного ребра a -> b."""
    if len(poly) < 3:
        return []
    output = []
    previous = poly[-1]
    previous_in = _left(ax, ay, bx, by, previous[0], previous[1]) >= -1e-7
    for current in poly:
        current_in = _left(ax, ay, bx, by, current[0], current[1]) >= -1e-7
        if current_in:
            if not previous_in:
                hit = _edge_hit(previous[0], previous[1], previous[2], current[0], current[1], current[2], ax, ay, bx, by)
                if hit is not None:
                    output.append(hit)
            output.append(current)
        elif previous_in:
            hit = _edge_hit(previous[0], previous[1], previous[2], current[0], current[1], current[2], ax, ay, bx, by)
            if hit is not None:
                output.append(hit)
        previous = current
        previous_in = current_in
    return _clean_poly(output)


def _offset_ccw(poly, margin: float):
    if margin <= 1e-6 or len(poly) < 3:
        return list(poly)
    count = len(poly)
    lines = []
    for index in range(count):
        ax, ay = poly[index][0], poly[index][1]
        bx, by = poly[(index + 1) % count][0], poly[(index + 1) % count][1]
        dx, dy = bx - ax, by - ay
        length = math.hypot(dx, dy) or 1.0
        nx, ny = dy / length, -dx / length
        lines.append((ax + nx * margin, ay + ny * margin, bx + nx * margin, by + ny * margin))
    verts = []
    for index in range(count):
        ax, ay, bx, by = lines[(index - 1) % count]
        cx, cy, dx, dy = lines[index]
        den = (bx - ax) * (dy - cy) - (by - ay) * (dx - cx)
        if abs(den) < 1e-12:
            return list(poly)
        t = ((cx - ax) * (dy - cy) - (cy - ay) * (dx - cx)) / den
        verts.append((ax + t * (bx - ax), ay + t * (by - ay), poly[index][2]))
    if _signed_area(verts) <= 0.0:
        return list(poly)
    return verts


def _subtract_convex(subject, cutter):
    """subject минус выпуклый cutter. Куски не перекрывают друг друга."""
    subject = _clean_poly(subject)
    cutter = _ccw(_clean_poly(cutter))
    if len(subject) < 3 or len(cutter) < 3:
        return [subject] if len(subject) >= 3 else []
    if not _bbox_hit(_bbox_of(subject), _bbox_of(cutter), 0.02):
        return [subject]
    pieces = []
    guard = []
    count = len(cutter)
    for index in range(count):
        ax, ay = cutter[index][0], cutter[index][1]
        bx, by = cutter[(index + 1) % count][0], cutter[(index + 1) % count][1]
        piece = _clip_halfplane(subject, bx, by, ax, ay)
        for edge in guard:
            if len(piece) < 3:
                break
            piece = _clip_halfplane(piece, edge[0], edge[1], edge[2], edge[3])
        if abs(_signed_area(piece)) >= 0.04:
            pieces.append(_ccw(piece))
        guard.append((ax, ay, bx, by))
    return pieces


def _grid_add(grid: dict, poly, payload) -> None:
    min_x, min_y, max_x, max_y = _bbox_of(poly)
    ix0 = math.floor(min_x / CELL)
    ix1 = math.floor(max_x / CELL)
    iy0 = math.floor(min_y / CELL)
    iy1 = math.floor(max_y / CELL)
    for iy in range(iy0, iy1 + 1):
        for ix in range(ix0, ix1 + 1):
            grid.setdefault((ix, iy), []).append(payload)


def _grid_query(grid: dict, poly):
    min_x, min_y, max_x, max_y = _bbox_of(poly)
    ix0 = math.floor((min_x - 2.0) / CELL)
    ix1 = math.floor((max_x + 2.0) / CELL)
    iy0 = math.floor((min_y - 2.0) / CELL)
    iy1 = math.floor((max_y + 2.0) / CELL)
    found = []
    seen = set()
    for iy in range(iy0, iy1 + 1):
        for ix in range(ix0, ix1 + 1):
            for payload in grid.get((ix, iy), ()):
                marker = payload["id"]
                if marker in seen:
                    continue
                seen.add(marker)
                found.append(payload)
    return found


def _cut_pieces(poly, obstacles):
    pieces = [_ccw(poly)]
    for obstacle in obstacles:
        nxt = []
        for piece in pieces:
            if len(piece) < 3:
                continue
            if not _bbox_hit(_bbox_of(piece), obstacle["bbox"], 0.05):
                nxt.append(piece)
                continue
            nxt.extend(_subtract_convex(piece, obstacle["poly"]))
        pieces = nxt
        if not pieces:
            break
    return [piece for piece in pieces if abs(_signed_area(piece)) >= 0.04]


def _clip_rect(poly, x0: float, y0: float, x1: float, y1: float):
    # Обход против часовой: низ, право, верх, лево. Слева от ребра — внутренность.
    piece = poly
    piece = _clip_halfplane(piece, x0, y0, x1, y0)
    piece = _clip_halfplane(piece, x1, y0, x1, y1)
    piece = _clip_halfplane(piece, x1, y1, x0, y1)
    piece = _clip_halfplane(piece, x0, y1, x0, y0)
    return piece


def _split_tiles(poly, tile: float, valid: set, ix1: int, iy1: int):
    if len(poly) < 3:
        return []
    min_x, min_y, max_x, max_y = _bbox_of(poly)
    sx0 = math.floor(min_x / tile)
    sx1 = math.floor(max_x / tile)
    sy0 = math.floor(min_y / tile)
    sy1 = math.floor(max_y / tile)
    parts = []
    for iy in range(sy0, sy1 + 1):
        for ix in range(sx0, sx1 + 1):
            if (ix, iy) not in valid:
                continue
            x0 = ix * tile
            y0 = iy * tile
            x1 = (ix + 1) * tile - (TILE_SEAM if ix < ix1 else 0.0)
            y1 = (iy + 1) * tile - (TILE_SEAM if iy < iy1 else 0.0)
            if x1 <= x0 or y1 <= y0:
                continue
            frag = _clip_rect(poly, x0, y0, x1, y1)
            if abs(_signed_area(frag)) < 0.04:
                continue
            parts.append(((ix, iy), _ccw(frag)))
    return parts


def _roads(town: dict, lat0: float, lon0: float, tiles: list[dict], tile: float, bbox: dict, tags: dict):
    valid = {(item["ix"], item["iy"]) for item in tiles}
    index = {key: [] for key in valid}
    ix1 = max(item["ix"] for item in tiles)
    iy1 = max(item["iy"] for item in tiles)
    ribbons = []
    cutters = []
    edges = []
    grid: dict = {}
    ways = 0
    for order, source in enumerate(town.get("roads", [])):
        raw = [to_local(lat, lon, lat0, lon0) for lat, lon in source["points"]]
        points = subdivide(raw, ROAD_STEP)
        spaced = []
        for point in points:
            if spaced and math.hypot(point[0] - spaced[-1][0], point[1] - spaced[-1][1]) < 0.35:
                continue
            spaced.append(point)
        if len(spaced) < 2:
            continue
        ways += 1
        highway = source.get("highway") or "residential"
        try:
            tag = tags.get(int(source.get("osm_id") or 0), {})
        except (TypeError, ValueError):
            tag = {}
        width = _road_width(highway, tag)
        material = _surface_material(highway, tag.get("surface"))
        rank = CLASS_RANK.get(highway, 4)
        deck_z = CLASS_Z.get(highway, 0.05)
        curb_z = max(0.01, deck_z - CURB_DROP)
        half = width * 0.5
        shoulder = PATH_SHOULDER if rank <= 1 else SHOULDER
        frame = _miter_frame(spaced)
        chain = 0.0
        for start, end in zip(frame, frame[1:]):
            span = math.hypot(end[0] - start[0], end[1] - start[1])
            chain_here = chain
            chain += span
            if span < 0.35:
                continue
            dir_x = (end[0] - start[0]) / span
            dir_y = (end[1] - start[1]) / span
            perp_x, perp_y = -dir_y, dir_x
            road_frame = (start[0], start[1], dir_x, dir_y, perp_x, perp_y, chain_here)
            flat = _ccw((
                _xy_at(_side(start, half, 1.0), deck_z),
                _xy_at(_side(end, half, 1.0), deck_z),
                _xy_at(_side(end, half, -1.0), deck_z),
                _xy_at(_side(start, half, -1.0), deck_z),
            ))
            if abs(_signed_area(flat)) < 0.08:
                continue
            line_half = LANE * 0.5
            parts = []
            if highway in LINE_CLASSES and half > line_half + 0.2:
                parts.append(("line", _ccw((
                    _xy_at(_side(start, line_half, 1.0), deck_z),
                    _xy_at(_side(end, line_half, 1.0), deck_z),
                    _xy_at(_side(end, line_half, -1.0), deck_z),
                    _xy_at(_side(start, line_half, -1.0), deck_z),
                ))))
                for sign in (1.0, -1.0):
                    parts.append(("asphalt", _ccw((
                        _xy_at(_side(start, line_half, sign), deck_z),
                        _xy_at(_side(end, line_half, sign), deck_z),
                        _xy_at(_side(end, half, sign), deck_z),
                        _xy_at(_side(start, half, sign), deck_z),
                    ))))
            else:
                parts.append(("asphalt", flat))
            curbs = (
                _ccw((
                    _xy_at(_side(start, half, 1.0), curb_z),
                    _xy_at(_side(end, half, 1.0), curb_z),
                    _xy_at(_side(end, half + shoulder, 1.0), curb_z),
                    _xy_at(_side(start, half + shoulder, 1.0), curb_z),
                )),
                _ccw((
                    _xy_at(_side(start, half, -1.0), curb_z),
                    _xy_at(_side(end, half, -1.0), curb_z),
                    _xy_at(_side(end, half + shoulder, -1.0), curb_z),
                    _xy_at(_side(start, half + shoulder, -1.0), curb_z),
                )),
            )
            ribbons.append(
                {
                    "way": order,
                    "rank": rank,
                    "flat": flat,
                    "parts": parts,
                    "curbs": curbs,
                    "frame": road_frame,
                    "material": material,
                }
            )
            if highway in CARRIAGEWAYS:
                edges.append((start[0], start[1], end[0], end[1], perp_x, perp_y, half + shoulder + TUFT_CLEAR, span))
            cutter = {
                "id": len(cutters),
                "way": order,
                "rank": rank,
                "flat": flat,
                "bbox": _bbox_of(flat),
                "shoulder": shoulder,
            }
            cutters.append(cutter)
            _grid_add(grid, flat, cutter)
    expanded: dict = {}

    def obstacle(cutter, margin: float):
        key = (cutter["id"], margin)
        found = expanded.get(key)
        if found is None:
            poly = _offset_ccw(cutter["flat"], margin) if margin > 0.0 else cutter["flat"]
            found = {"poly": poly, "bbox": _bbox_of(poly)}
            expanded[key] = found
        return found

    tufts: dict = {key: [] for key in valid}

    def on_asphalt(x: float, y: float) -> bool:
        ix = math.floor(x / CELL)
        iy = math.floor(y / CELL)
        for cutter in grid.get((ix, iy), ()):
            if _point_in_poly(x, y, cutter["flat"]):
                return True
        return False

    for sx, sy, ex, ey, perp_x, perp_y, reach, span in edges:
        yaw = math.atan2(ey - sy, ex - sx)
        dist = TUFT_STEP * 0.5
        while dist < span - 0.2:
            t = dist / span
            cx = sx + (ex - sx) * t
            cy = sy + (ey - sy) * t
            for sign in (1.0, -1.0):
                wx = cx + perp_x * reach * sign
                wy = cy + perp_y * reach * sign
                ix = math.floor(wx / tile)
                iy = math.floor(wy / tile)
                if (ix, iy) not in valid:
                    continue
                inner_x = wx - perp_x * sign * (TUFT_WIDTH * 0.5)
                inner_y = wy - perp_y * sign * (TUFT_WIDTH * 0.5)
                if on_asphalt(wx, wy) or on_asphalt(inner_x, inner_y):
                    continue
                tufts[(ix, iy)].append((wx, wy, yaw))
            dist += TUFT_STEP

    pieces = 0
    for ribbon in ribbons:
        higher = []
        decks = []
        for cutter in _grid_query(grid, ribbon["flat"]):
            if cutter["way"] == ribbon["way"]:
                continue
            if cutter["rank"] > ribbon["rank"] or (cutter["rank"] == ribbon["rank"] and cutter["way"] < ribbon["way"]):
                margin = SAME_MARGIN if cutter["rank"] == ribbon["rank"] else CLIP_MARGIN
                higher.append(obstacle(cutter, margin))
            decks.append(obstacle(cutter, cutter["shoulder"] + 0.02))
        for kind, part in ribbon["parts"]:
            if abs(_signed_area(part)) < 0.04:
                continue
            texture = TEX_LINE if kind == "line" else TEX_ASPHALT
            for poly in _cut_pieces(part, higher):
                for key, frag in _split_tiles(poly, tile, valid, ix1, iy1):
                    pieces += 1
                    index[key].append(
                        {
                            "poly": frag,
                            "texture": texture,
                            "material": ribbon["material"],
                            "frame": ribbon["frame"],
                        }
                    )
        for curb in ribbon["curbs"]:
            if abs(_signed_area(curb)) < 0.04:
                continue
            for poly in _cut_pieces(curb, decks):
                for key, frag in _split_tiles(poly, tile, valid, ix1, iy1):
                    pieces += 1
                    index[key].append(
                        {
                            "poly": frag,
                            "texture": TEX_CURB,
                            "material": ribbon["material"],
                            "frame": ribbon["frame"],
                        }
                    )
    return index, tufts, (ways, pieces)


def _water(town: dict, lat0: float, lon0: float) -> list[list[tuple[float, float]]]:
    ponds = []
    for source in town.get("water", []):
        raw = [to_local(lat, lon, lat0, lon0) for lat, lon in source["points"]]
        ring = []
        for point in raw:
            if ring and math.hypot(point[0] - ring[-1][0], point[1] - ring[-1][1]) < 0.05:
                continue
            ring.append(point)
        if len(ring) >= 2 and math.hypot(ring[0][0] - ring[-1][0], ring[0][1] - ring[-1][1]) < 0.05:
            ring.pop()
        if len(ring) >= 3:
            ponds.append(ring)
    return ponds


def _tile_water(ponds: list[list[tuple[float, float]]], tile_info: dict, tile: float) -> list[list[tuple[float, float]]]:
    half = tile * 0.5
    xmin, xmax = tile_info["cx"] - half, tile_info["cx"] + half
    ymin, ymax = tile_info["cy"] - half, tile_info["cy"] + half
    local = []
    for ring in ponds:
        xs = [point[0] for point in ring]
        ys = [point[1] for point in ring]
        if max(xs) < xmin or min(xs) > xmax or max(ys) < ymin or min(ys) > ymax:
            continue
        clipped = clip_rect(ring, xmin, ymin, xmax, ymax)
        shifted = [(point[0] - tile_info["cx"], point[1] - tile_info["cy"]) for point in clipped]
        if len(shifted) >= 3:
            local.append(shifted)
    return local


def _inside(x: float, y: float, ring: list[tuple[float, float]]) -> bool:
    inside = False
    count = len(ring)
    previous = count - 1
    for current in range(count):
        x1, y1 = ring[current]
        x2, y2 = ring[previous]
        if (y1 > y) != (y2 > y):
            cross = (x2 - x1) * (y - y1) / ((y2 - y1) or 1e-12) + x1
            if x < cross:
                inside = not inside
        previous = current
    return inside


class _TexMesh:
    def __init__(self) -> None:
        self.positions: list[tuple[float, float, float]] = []
        self.normals: list[tuple[float, float, float]] = []
        self.uvs: list[tuple[float, float]] = []
        self.colors: list[tuple[int, int, int, int]] = []
        self.faces: list[tuple] = []

    def add(self, position, normal, uv) -> int:
        self.positions.append(position)
        self.normals.append(normal)
        self.uvs.append(uv)
        self.colors.append(WHITE)
        return len(self.positions) - 1

    def tri(self, a: int, b: int, c: int, texture: str, mat_color=WHITE) -> None:
        self.faces.append((a, b, c, texture, mat_color))


def _face_normal(a, b, c) -> tuple[float, float, float]:
    ux, uy, uz = b[0] - a[0], b[1] - a[1], b[2] - a[2]
    vx, vy, vz = c[0] - a[0], c[1] - a[1], c[2] - a[2]
    nx = uy * vz - uz * vy
    ny = uz * vx - ux * vz
    nz = ux * vy - uy * vx
    length = math.sqrt(nx * nx + ny * ny + nz * nz) or 1.0
    return (nx / length, ny / length, nz / length)


def _add_up_quad(mesh: _TexMesh, corners, texture: str, origin_x: float, origin_y: float, repeat: float = UV_REPEAT) -> None:
    a, b, c, d = corners
    if (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0]) < 0.0:
        b, d = d, b
    points = (a, b, c, d)
    uvs = [((point[0] + origin_x) / repeat, (point[1] + origin_y) / repeat) for point in points]
    indices = [mesh.add(point, UP, uv) for point, uv in zip(points, uvs)]
    mesh.tri(indices[0], indices[1], indices[2], texture)
    mesh.tri(indices[0], indices[2], indices[3], texture)


def _add_card(mesh: _TexMesh, a, b, c, d, texture: str) -> None:
    """Вертикальная карточка с обеих сторон. V=0 — верх текстуры."""
    normal = _face_normal(a, b, c)
    front = ((0.0, 1.0), (1.0, 1.0), (1.0, 0.0), (0.0, 0.0))
    indices = [mesh.add(point, normal, uv) for point, uv in zip((a, b, c, d), front)]
    mesh.tri(indices[0], indices[1], indices[2], texture)
    mesh.tri(indices[0], indices[2], indices[3], texture)
    back = (-normal[0], -normal[1], -normal[2])
    mirrored = ((1.0, 1.0), (0.0, 1.0), (0.0, 0.0), (1.0, 0.0))
    other = [mesh.add(point, back, uv) for point, uv in zip((a, b, c, d), mirrored)]
    mesh.tri(other[0], other[2], other[1], texture)
    mesh.tri(other[0], other[3], other[2], texture)


def _add_grass(mesh: _TexMesh, half: float, tile: float, water_local, origin_x: float, origin_y: float) -> None:
    steps = max(1, int(round(tile / GRASS_STEP)))
    step = tile / steps
    cursor_x = -half
    for _col in range(steps):
        next_x = cursor_x + step
        cursor_y = -half
        for _row in range(steps):
            next_y = cursor_y + step
            center_x = (cursor_x + next_x) * 0.5
            center_y = (cursor_y + next_y) * 0.5
            if not any(_inside(center_x, center_y, ring) for ring in water_local):
                _add_up_quad(
                    mesh,
                    [
                        (cursor_x, cursor_y, GRASS_Z),
                        (next_x, cursor_y, GRASS_Z),
                        (next_x, next_y, GRASS_Z),
                        (cursor_x, next_y, GRASS_Z),
                    ],
                    TEX_GRASS,
                    origin_x,
                    origin_y,
                )
            cursor_y = next_y
        cursor_x = next_x
    _add_up_quad(
        mesh,
        [
            (half, -half, LIP_Z),
            (half + LIP, -half, LIP_Z),
            (half + LIP, half, LIP_Z),
            (half, half, LIP_Z),
        ],
        TEX_GRASS,
        origin_x,
        origin_y,
    )
    _add_up_quad(
        mesh,
        [
            (-half, half, LIP_Z),
            (half, half, LIP_Z),
            (half, half + LIP, LIP_Z),
            (-half, half + LIP, LIP_Z),
        ],
        TEX_GRASS,
        origin_x,
        origin_y,
    )


def _road_uv(piece: dict, point) -> tuple[float, float]:
    ax, ay, dir_x, dir_y, perp_x, perp_y, chain = piece["frame"]
    offset_x = point[0] - ax
    offset_y = point[1] - ay
    along = chain + offset_x * dir_x + offset_y * dir_y
    lateral = offset_x * perp_x + offset_y * perp_y
    if piece["texture"] == TEX_LINE:
        return (along / LANE, LINE_V + lateral / LANE)
    return (along / CURB_REPEAT, lateral / CURB_REPEAT)


def _add_piece(mesh: _TexMesh, faces: list, piece: dict, origin_x: float, origin_y: float) -> int:
    poly = piece["poly"]
    if len(poly) < 3 or abs(_signed_area(poly)) < 0.04:
        return 0
    order = list(range(len(poly)))
    if _signed_area(poly) < 0.0:
        order.reverse()
    local = []
    uvs = []
    for index in order:
        point = poly[index]
        local.append((point[0] - origin_x, point[1] - origin_y, point[2]))
        if piece["texture"] == TEX_ASPHALT:
            uvs.append((point[0] / UV_REPEAT, point[1] / UV_REPEAT))
        else:
            uvs.append(_road_uv(piece, point))
    indices = [mesh.add(point, UP, uv) for point, uv in zip(local, uvs)]
    made = 0
    for index in range(1, len(indices) - 1):
        mesh.tri(indices[0], indices[index], indices[index + 1], piece["texture"])
        faces.append((local[0], local[index], local[index + 1], piece["material"]))
        made += 1
    return made


def _add_tuft(mesh: _TexMesh, x: float, y: float, yaw: float) -> None:
    along = (math.cos(yaw), math.sin(yaw))
    across = (-along[1], along[0])
    z0 = TUFT_Z
    z1 = TUFT_Z + TUFT_HEIGHT
    half = TUFT_WIDTH * 0.5
    for axis_x, axis_y in (along, across):
        a = (x - axis_x * half, y - axis_y * half, z0)
        b = (x + axis_x * half, y + axis_y * half, z0)
        c = (x + axis_x * half, y + axis_y * half, z1)
        d = (x - axis_x * half, y - axis_y * half, z1)
        _add_card(mesh, a, b, c, d, TEX_TUFT)


def _add_water(mesh: _TexMesh, ring, origin_x: float, origin_y: float) -> bool:
    triangles = triangulate(ring)
    if not triangles:
        return False
    for a, b, c in triangles:
        corners = ((a[0], a[1], WATER_Z), (b[0], b[1], WATER_Z), (c[0], c[1], WATER_Z))
        indices = []
        for point in corners:
            uv = ((point[0] + origin_x) / UV_REPEAT, (point[1] + origin_y) / UV_REPEAT)
            indices.append(mesh.add(point, UP, uv))
        mesh.tri(indices[0], indices[1], indices[2], TEX_ASPHALT, WATER)
    return True


def _in_ponds(ponds, x: float, y: float) -> bool:
    return any(_inside(x, y, ring) for ring in ponds)


def _write_ground_dff(name: str, mesh: _TexMesh, collision: bytes) -> bytes:
    if not mesh.faces:
        raise RuntimeError(f"{name}: пустая плитка")
    if len(mesh.positions) > 65000:
        raise RuntimeError(f"{name}: слишком много вершин {len(mesh.positions)}")
    if any(color[:3] != (255, 255, 255) for color in mesh.colors):
        raise RuntimeError(f"{name}: вершина не белая")
    order: list[tuple] = []
    index_of: dict[tuple, int] = {}
    for _a, _b, _c, texture, mat_color in mesh.faces:
        if texture not in TEXTURES:
            raise RuntimeError(f"{name}: неизвестная текстура {texture}")
        key = (texture, mat_color)
        if key not in index_of:
            index_of[key] = len(order)
            order.append(key)
    triangles = []
    splits: dict[int, list[int]] = {index: [] for index in range(len(order))}
    for a, b, c, texture, mat_color in mesh.faces:
        material = index_of[(texture, mat_color)]
        triangles.append((a, b, c, material))
        splits[material].extend((a, b, c))
    positions = mesh.positions
    xs = [point[0] for point in positions]
    ys = [point[1] for point in positions]
    zs = [point[2] for point in positions]
    center = ((min(xs) + max(xs)) * 0.5, (min(ys) + max(ys)) * 0.5, (min(zs) + max(zs)) * 0.5)
    radius = max(math.dist(center, point) for point in positions) + 1.0
    sphere = (center[0], center[1], center[2], radius)
    dff = Dff()
    dff.rw_version = RW_VERSION
    dff.frames.append(
        DffFrame(
            name=name + "\x00",
            rotation_matrix=(1, 0, 0, 0, 1, 0, 0, 0, 1),
            position=(0, 0, 0),
            parent=-1,
        )
    )
    geometry = DffGeometry(
        flags=GEO_FLAGS,
        num_uv_sets=1,
        vertices=positions,
        normals=mesh.normals,
        triangles=triangles,
        texcoord_sets=[mesh.uvs],
        vertex_colors=list(mesh.colors),
        materials=[
            DffMaterial(color=color, texture_name=texture, ambient=1.0, diffuse=1.0, specular=0.0)
            for texture, color in order
        ],
        bounding_sphere=sphere,
        morph_targets=[MorphTarget(bounding_sphere=sphere, vertices=positions, normals=mesh.normals)],
        bin_mesh=BinMeshPLG(
            flags=0,
            splits=[
                BinMeshSplit(material_index=index, indices=splits[index])
                for index in range(len(order))
                if splits[index]
            ],
        ),
    )
    dff.atomics.append(DffAtomic(frame_index=0, geometry_index=0, flags=5))
    dff.geometries.append(geometry)
    dff.collision = CollisionData(raw=collision)
    buffer = io.BytesIO()
    dff._write(RwBinaryWriter(buffer))
    data = buffer.getvalue()
    loaded = Dff.from_bytes(data)
    if len(loaded.geometries) != 1 or len(loaded.geometries[0].vertices) != len(positions):
        raise RuntimeError(f"{name}: геометрия не читается обратно")
    if {mat.texture_name for mat in loaded.geometries[0].materials} - TEXTURES:
        raise RuntimeError(f"{name}: в материале чужое имя текстуры")
    return data


def _stored_model_id(path: Path) -> int:
    """Номер уже записан в col. Дырявые id не подменяем и карту не трогаем."""
    if not path.exists():
        raise SystemExit(f"{path.name}: нет col, новый номер модели не назначаю")
    loaded = Col.from_bytes(path.read_bytes())
    if not loaded.models:
        raise SystemExit(f"{path.name}: в col нет модели, номер не назначаю")
    model_id = int(loaded.models[0].model_id)
    if model_id in REJECTED_MODELS:
        raise SystemExit(f"{path.name}: id {model_id} сервер не принимает, заголовок и карта не меняются")
    return model_id


def _ground_col(name: str, model_id: int, box: tuple[float, float, float, float, float, float], road_faces: list) -> bytes:
    model = ColModel(name=name[:21], model_id=model_id, version=3)
    surface = ColSurface(material=GRASS_MATERIAL)
    model.boxes.append(ColBox(min=(box[0], box[1], box[2]), max=(box[3], box[4], box[5]), surface=surface))
    xs = [box[0], box[3]]
    ys = [box[1], box[4]]
    zs = [box[2], box[5]]
    for tri in road_faces:
        a, b, c, material = tri
        base = len(model.vertices)
        if base + 3 > 65535:
            raise RuntimeError(f"{name}: слишком много вершин коллизии дороги")
        model.vertices.extend((a, b, c))
        model.faces.append(ColFace(a=base, b=base + 1, c=base + 2, material=int(material), light=0))
        for point in (a, b, c):
            xs.append(point[0])
            ys.append(point[1])
            zs.append(point[2])
    min_point = (min(xs), min(ys), min(zs))
    max_point = (max(xs), max(ys), max(zs))
    center = tuple((a + b) * 0.5 for a, b in zip(min_point, max_point))
    radius = max(
        math.dist(center, corner)
        for corner in (
            (min_point[0], min_point[1], min_point[2]),
            (min_point[0], min_point[1], max_point[2]),
            (min_point[0], max_point[1], min_point[2]),
            (min_point[0], max_point[1], max_point[2]),
            (max_point[0], min_point[1], min_point[2]),
            (max_point[0], min_point[1], max_point[2]),
            (max_point[0], max_point[1], min_point[2]),
            (max_point[0], max_point[1], max_point[2]),
        )
    )
    model.bounds = ColBounds(center=center, radius=radius, min=min_point, max=max_point)
    archive = Col()
    archive.models.append(model)
    data = archive.to_bytes()
    if not data.startswith(b"COL3"):
        raise RuntimeError(f"{name}: коллизия записалась не как COL3")
    loaded = Col.from_bytes(data)
    if not loaded.models or not loaded.models[0].boxes:
        raise RuntimeError(f"{name}: в COL нет бокса")
    grass = loaded.models[0].boxes[0]
    if abs(grass.max[2] - GRASS_Z) > 1e-4:
        raise RuntimeError(f"{name}: верх травы {grass.max[2]}, нужен {GRASS_Z}")
    if grass.surface.material != GRASS_MATERIAL:
        raise RuntimeError(f"{name}: материал коллизии не трава")
    if road_faces:
        if len(loaded.models[0].faces) != len(road_faces):
            raise RuntimeError(f"{name}: грани дороги не прочитались")
        deck = max(point[2] for point in loaded.models[0].vertices)
        if deck < 0.015 or deck > CLASS_Z["primary"] + 0.01:
            raise RuntimeError(f"{name}: верх дороги {deck}, нужен диапазон классов")
        if loaded.models[0].bounds.max[2] + 1e-3 < deck - 0.005:
            raise RuntimeError(f"{name}: сфера коллизии ниже полотна")
    return data


def _coord(value: float) -> str:
    text = f"{value:.2f}".rstrip("0").rstrip(".")
    return text if text not in {"", "-"} else "0"


def _map_xml(placements: list[dict]) -> str:
    """Форма строки как в green.map. export_mta_ground этот файл не пишет."""
    lines = ['<map edf:definitions="editor_main">']
    for item in placements:
        name = Path(item["file"]).stem
        lines.append(
            "    <object "
            f'id="object ({name}) (1)" '
            'breakable="false" '
            'interior="0" '
            'alpha="255" '
            'dimension="0" '
            f'model="{item["model"]}" '
            'scale="1" '
            'doublesided="false" '
            'collisions="true" '
            'frozen="true" '
            f'posX="{_coord(item["x"])}" '
            f'posY="{_coord(item["y"])}" '
            f'posZ="{_coord(item["z"])}" '
            'rotX="0" rotY="0" rotZ="0">'
            "</object>"
        )
    lines.append("</map>")
    return "\n".join(lines) + "\n"


def _coverage(placements: list[dict], tile: float) -> dict:
    half = tile * 0.5
    return {
        "min_x": min(item["x"] for item in placements) - half,
        "max_x": max(item["x"] for item in placements) + half,
        "min_y": min(item["y"] for item in placements) - half,
        "max_y": max(item["y"] for item in placements) + half,
    }


def _check_outputs(
    ground_dir: Path,
    placements: list[dict],
    bbox: dict,
    tile: float,
    water_tiles: int,
    line_path: Path | None,
    tuft_path: Path | None,
) -> None:
    cover = _coverage(placements, tile)
    if cover["min_x"] > bbox["min_x"] + 0.01 or cover["max_x"] < bbox["max_x"] - 0.01:
        raise RuntimeError(f"плитки не закрывают bbox по X: {cover} vs {bbox}")
    if cover["min_y"] > bbox["min_y"] + 0.01 or cover["max_y"] < bbox["max_y"] - 0.01:
        raise RuntimeError(f"плитки не закрывают bbox по Y: {cover} vs {bbox}")
    if any(item["z"] != PLACEMENT_Z for item in placements):
        raise RuntimeError("высота постановки земли должна быть 20")
    if any(item["model"] in REJECTED_MODELS for item in placements):
        raise RuntimeError("в постановке отвергнутый id модели")
    sample = placements[0]
    dff = Dff.from_bytes((ground_dir / Path(sample["file"]).name).read_bytes())
    if len(dff.atomics) != 1:
        raise RuntimeError("у плитки должен быть один atomic")
    geometry = dff.geometries[0]
    if not geometry.vertex_colors or any(color[:3] != (255, 255, 255) for color in geometry.vertex_colors):
        raise RuntimeError("вершины плитки не белые")
    tops = [point[2] for point in geometry.vertices if abs(point[2] - GRASS_Z) < 1e-4]
    if not tops:
        raise RuntimeError("нет вершин травы на z=0")
    if TEX_GRASS not in {mat.texture_name for mat in geometry.materials}:
        raise RuntimeError("на плитке нет текстуры травы")
    if line_path is None or tuft_path is None:
        raise RuntimeError("нет образца штриха или пучка")
    _check_line(line_path)
    _check_tuft(tuft_path)
    if water_tiles == 0:
        raise RuntimeError("вода из снимка не попала ни на одну плитку")


def _check_line(path: Path) -> None:
    geometry = Dff.from_bytes(path.read_bytes()).geometries[0]
    names = [mat.texture_name for mat in geometry.materials]
    if TEX_LINE not in names:
        raise RuntimeError("в меше нет gnd_line")
    if any(color[:3] != (255, 255, 255) for color in geometry.vertex_colors):
        raise RuntimeError("вершины штриха не белые")
    material = names.index(TEX_LINE)
    uvs = geometry.texcoord_sets[0]
    used = []
    for a, b, c, index in geometry.triangles:
        if index == material:
            used.extend((uvs[a], uvs[b], uvs[c]))
    across = [uv[1] for uv in used]
    along = [uv[0] for uv in used]
    if max(across) - min(across) < 0.4:
        raise RuntimeError("ширина текстуры штриха не покрывает полосу")
    if max(along) - min(along) < 0.5:
        raise RuntimeError("штрих не повторяется вдоль дороги")


def _check_tuft(path: Path) -> None:
    geometry = Dff.from_bytes(path.read_bytes()).geometries[0]
    names = [mat.texture_name for mat in geometry.materials]
    if TEX_TUFT not in names:
        raise RuntimeError("в меше нет gnd_tuft")
    material = names.index(TEX_TUFT)
    seen = set()
    for a, b, c, index in geometry.triangles:
        if index != material:
            continue
        seen.update((a, b, c))
    zs = [geometry.vertices[index][2] for index in seen]
    if min(zs) < TUFT_Z - 1e-4 or min(zs) > TUFT_Z + 0.02:
        raise RuntimeError(f"низ пучка {min(zs)}, нужен {TUFT_Z}")
    if abs(max(zs) - (TUFT_Z + TUFT_HEIGHT)) > 0.02:
        raise RuntimeError(f"верх пучка {max(zs)}")


def main() -> None:
    export_mta_ground(ROOT)


if __name__ == "__main__":
    main()
