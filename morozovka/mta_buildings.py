"""Все здания снимка OSM как модели MTA: пол на z=0, постановка на z=20."""

from __future__ import annotations

import io
import json
import math
import os
from collections import Counter
from pathlib import Path

from rwfury.col import Col, ColBounds, ColBox, ColModel, ColSurface
from rwfury.dff import Dff
from rwfury.dff_parts.models import DffAtomic, DffFrame
from rwfury.rwbinary import GEO_PRELIT, RwBinaryWriter

from morozovka.build import ROOT, load_site
from morozovka.geo import to_local, triangulate
from morozovka.mesh import COLORS, Mesh, _quad, _quad_tri, height_of
from morozovka.panel_grille import grille_rgba
from morozovka.panel_porch import (
    AC,
    AC_A,
    AC_C,
    CANOPY,
    CONCRETE,
    DOOR_JAMB,
    LAMP,
    PIPE,
    RAIL,
    STILE,
    add_ac,
    add_yellow_pipe,
    entrance_part,
    _PIPE_JOINT,
)
from morozovka.panel_beds import BED_GRASS, GRASS_Z, TEX_BED, bed_bush_spots, bed_part
from morozovka.panel_part import PanelPart, glue_parts
from morozovka.rw import RW_VERSION, _chunks, _geometry, merge_txd, write_txd

# Уже существующие id объектов SA, тот же приём, что в архивах Liberty City:
# engineReplaceModel на id вроде 12825, 13017, 13675, без engineRequestModel.
# Диапазон ниже 18630, где эти карты ещё считают модели мира настоящими.
MODEL_BASE = 12800
MODEL_LIMIT = 18630
# Общая земля другого агента. Старый якорь site.json (z=500) сюда не прибавляется.
PLACEMENT_Z = 20.0
LOD = 300
TEXTURE = "shared"
# Один повтор текстуры на 3 м: высокая стена кладёт картинку несколько раз, не растягивает.
UV_REPEAT_M = 3.0
# Мозаика: от мелких ~4 см ×1.3 → квадрат ≈ 5.4 см (шаг UV ≈0.87 м).
MOSAIC_UV_REPEAT_M = (2.0 / 3.0) * 1.3
# Зелёная g7 с пропусками: та же клетка 8px, карта 512 → 64 клетки, шаг ≈3.47 м.
MOSAIC_SPARSE_UV_M = (8.0 / 3.0) * 1.3
# Сток в shared.txd под этими именами: панель concretewall22_256 как bld_wall,
# кирпич des_brick1, ворота ws_garagedoor3_white, плоская кровля sw_flatroof01,
# черепица des_shingles, тёмное стекло ws_carshowwin1.
# Хесина 21 одна. Свои картинки: тёмная панель, белая полоса, глухой торец,
# тройное окно b0048_win3 и узкое окно лестницы b0048_win2.
# Шалфей ws_green_wall1 слишком светлый. Пиксели bld_wall не перекрашивать.
TEX_WALL = "bld_wall"
TEX_BRICK = "bld_brick"
TEX_GARAGE = "bld_garage"
TEX_ROOF = "bld_roof"
TEX_TILES = "bld_tiles"
TEX_GLASS = "bld_glass"
TEX_PANEL = "b0048_panel"
TEX_PANEL_WHITE = "b0048_white"
TEX_PANEL_BLANK = "b0048_blank"
TEX_PANEL_SEAM = "b0048_seam"
TEX_PANEL_DOOR = "b0048_door"
# merge_txd не затирает старый b0048_door — створки смотрят на GTA sw_cafedoor1.
TEX_PANEL_DOOR_GTA = "b0048_doorgta"
TEX_PANEL_PLINTH = "b0048_plinth"
TEX_PANEL_ENDWIN = "b0048_endwin"
TEX_AC_A = "b0048_aca"
TEX_AC_C = "b0048_acc"
TEX_WIN3 = "b0048_win3"
TEX_WIN2 = "b0048_win2"
# Новые имена: merge_txd не заменяет уже лежащие b0048_panel / win3 / win2.
TEX_WIN3B = "b0048_win3b"
TEX_WIN2B = "b0048_win2b"
TEX_PANEL_TILE = "b0048_tile"
# Мозаика со светло-серым швом. merge_txd не затирает старые — берём свежие имена.
TEX_MOSAIC_G = "b0048_mosaic_g"
TEX_MOSAIC_W = "b0048_mosaic_w"
TEX_MOSAIC_G2 = "b0048_mosaic_g2"
TEX_MOSAIC_W2 = "b0048_mosaic_w2"
TEX_MOSAIC_G3 = "b0048_mosaic_g3"
TEX_MOSAIC_W3 = "b0048_mosaic_w3"
TEX_MOSAIC_G4 = "b0048_mosaic_g4"
TEX_MOSAIC_W4 = "b0048_mosaic_w4"
TEX_MOSAIC_G5 = "b0048_mosaic_g5"
TEX_MOSAIC_W5 = "b0048_mosaic_w5"
TEX_MOSAIC_G6 = "b0048_mosaic_g6"
TEX_MOSAIC_G7 = "b0048_mosaic_g7"
TEX_GRILLE = "b0048_grille"
TEX_BASE = "b0048_base"
# merge_txd не затирает старый b0048_base — цоколь на апрув base-4.
TEX_BASE4 = "b0048_base4"
TEX_PIPE = "b0048_pipe"
TEX_CANOPY = "b0048_canopy"
TEX_LAMP = "b0048_lamp"
PANEL_TEXTURES = (
    TEX_PANEL,
    TEX_PANEL_WHITE,
    TEX_PANEL_BLANK,
    TEX_PANEL_SEAM,
    TEX_PANEL_DOOR,
    TEX_PANEL_DOOR_GTA,
    TEX_PANEL_PLINTH,
    TEX_PANEL_ENDWIN,
    TEX_AC_A,
    TEX_AC_C,
    TEX_WIN3,
    TEX_WIN2,
    TEX_WIN3B,
    TEX_WIN2B,
    TEX_PANEL_TILE,
    TEX_MOSAIC_G,
    TEX_MOSAIC_W,
    TEX_MOSAIC_G2,
    TEX_MOSAIC_W2,
    TEX_MOSAIC_G3,
    TEX_MOSAIC_W3,
    TEX_MOSAIC_G4,
    TEX_MOSAIC_W4,
    TEX_MOSAIC_G5,
    TEX_MOSAIC_W5,
    TEX_MOSAIC_G6,
    TEX_MOSAIC_G7,
    TEX_GRILLE,
    TEX_BASE,
    TEX_BASE4,
    TEX_PIPE,
    TEX_CANOPY,
    TEX_LAMP,
    TEX_BED,
)
PICKS = ROOT / "tools" / "live-map" / "picks"
VERTEX_WHITE = (255, 255, 255, 255)
APARTMENT_KINDS = frozenset({"apartments", "industrial", "warehouse", "office"})
GARAGE_KINDS = frozenset({"garage", "garages"})
WALL_STEP = 1.25
WALL_THICK = 0.4
ROOF_THICK = 0.4


def export_mta_buildings(root: Path = ROOT) -> dict:
    site = load_site(root)
    town_path = root / "data" / "town.json"
    if not town_path.exists():
        raise SystemExit("нет data/town.json, сначала: python -m morozovka import <файл.osm>")
    town = json.loads(town_path.read_text(encoding="utf-8"))
    sources = town["buildings"]
    lat0 = float(site["lat0"])
    lon0 = float(site["lon0"])

    resource = root / "mta" / "resources" / "morozovka"
    models = resource / "models" / "buildings"
    models.mkdir(parents=True, exist_ok=True)
    txd_path = models / "shared.txd"
    if not txd_path.exists():
        txd_path.write_bytes(write_txd(TEXTURE))

    placements: list[dict] = []
    skipped = 0
    heights: dict[float, int] = {}
    for source in sources:
        made = _export_one(source, lat0, lon0, models, len(placements) + 1)
        if made is None:
            skipped += 1
            continue
        placements.append(made["placement"])
        heights[made["height"]] = heights.get(made["height"], 0) + 1
        if len(placements) == 1:
            _check_sample(models / "b0001.dff", models / "b0001.col")
        if len(placements) % 250 == 0:
            print(f"зданий записано {len(placements)}")

    if not placements:
        raise SystemExit("ни одно здание не получило сетку")
    last_id = MODEL_BASE + len(placements) - 1
    if last_id > MODEL_LIMIT:
        raise SystemExit(f"модель {last_id} выше предела GTA {MODEL_LIMIT}")

    _drop_stale(models, len(placements))
    placement_path = resource / "placements" / "buildings.json"
    placement_path.parent.mkdir(parents=True, exist_ok=True)
    placement_path.write_text(_placements_text(placements), encoding="utf-8", newline="\n")
    map_path = resource / "maps" / "buildings.map"
    map_path.parent.mkdir(parents=True, exist_ok=True)
    map_text = render_buildings_map(placements)
    map_path.write_text(map_text, encoding="utf-8", newline="\n")

    loaded = json.loads(placement_path.read_text(encoding="utf-8"))
    if len(loaded) != len(placements):
        raise SystemExit("buildings.json не совпал с числом моделей")
    sample_dff = models / "b0001.dff"
    sample_col = models / "b0001.col"
    _check_sample(sample_dff, sample_col)
    object_lines = [line.strip() for line in map_text.splitlines() if line.strip().startswith("<object ")]
    print(f"зданий записано {len(placements)}, пропущено {skipped}, в снимке {len(sources)}")
    print(f"постановка z={PLACEMENT_Z:.1f}, пол модели z=0, без якоря 500 и без масштаба")
    print(f"модели {MODEL_BASE}..{last_id} → b0001..b{len(placements):04d}")
    print(f"json {placement_path.relative_to(root)} длина {len(loaded)}")
    print(f"dff {sample_dff.stat().st_size} байт, col {sample_col.stat().st_size} байт, txd {txd_path.stat().st_size} байт")
    print("высоты " + ", ".join(f"{height:g}м×{count}" for height, count in sorted(heights.items())))
    for line in object_lines[:3]:
        print(line)
    return {
        "written": len(placements),
        "skipped": skipped,
        "source": len(sources),
        "model_base": MODEL_BASE,
        "model_last": last_id,
        "placement_z": PLACEMENT_Z,
        "dff_bytes": sample_dff.stat().st_size,
        "col_bytes": sample_col.stat().st_size,
        "txd_bytes": txd_path.stat().st_size,
        "map_lines": object_lines[:3],
    }


def render_buildings_map(placements: list[dict]) -> str:
    """Как green.map и la_map_mapping.map: корень editor_main и тот же порядок атрибутов."""
    lines = ['<map edf:definitions="editor_main">']
    for index, item in enumerate(placements, start=1):
        model = MODEL_BASE + index - 1
        name = f"b{index:04d}"
        lines.append(
            f'    <object id="object ({name}) ({index})" '
            f'breakable="false" interior="0" alpha="255" dimension="0" '
            f'model="{model}" scale="1" doublesided="false" collisions="true" frozen="true" '
            f'posX="{_coord(item["x"])}" posY="{_coord(item["y"])}" posZ="{_coord(PLACEMENT_Z)}" '
            f'rotX="0" rotY="0" rotZ="0"></object>'
        )
    lines.append("</map>")
    return "\n".join(lines) + "\n"


def _coord(value: float) -> str:
    text = f"{float(value):.4f}".rstrip("0").rstrip(".")
    if text in {"", "-0"}:
        return "0"
    return text


def _export_one(source: dict, lat0: float, lon0: float, models: Path, index: int) -> dict | None:
    world = [to_local(float(lat), float(lon), lat0, lon0) for lat, lon in source["ring"]]
    ring = _clean_ring(world)
    if len(ring) < 3:
        return None
    ox = round(sum(point[0] for point in ring) / len(ring), 4)
    oy = round(sum(point[1] for point in ring) / len(ring), 4)
    local = [(point[0] - ox, point[1] - oy) for point in ring]
    height, _source_name = height_of(source)
    kind = source.get("kind") or "yes"
    color = COLORS.get(kind, COLORS["yes"])
    roof = (min(255, color[0] + 18), min(255, color[1] + 16), min(255, color[2] + 12), 255)
    mesh, boxes = _building_mesh(local, height, color, roof)
    if mesh is None or not boxes:
        return None
    name = f"b{index:04d}"
    model_id = MODEL_BASE + index - 1
    collision = _write_boxes_col(name, model_id, boxes)
    dff = _write_plain_dff(name, mesh, kind)
    (models / f"{name}.dff").write_bytes(dff)
    (models / f"{name}.col").write_bytes(collision)
    return {
        "height": round(height, 2),
        "placement": {
            "file": f"models/buildings/{name}.dff",
            "col": f"models/buildings/{name}.col",
            "txd": "models/buildings/shared.txd",
            "x": ox,
            "y": oy,
            "z": PLACEMENT_Z,
            "rx": 0,
            "ry": 0,
            "rz": 0,
            "lod": LOD,
        },
    }


def _building_mesh(ring, height: float, color, roof):
    mesh = Mesh()
    boxes: list[tuple[float, float, float, float, float, float]] = []
    for (x1, y1), (x2, y2) in zip(ring, ring[1:] + ring[:1]):
        if not _add_wall(mesh, x1, y1, x2, y2, height, color):
            continue
        boxes.extend(_wall_boxes(x1, y1, x2, y2, height))
    for a, b, c in triangulate(ring):
        _quad_tri(mesh, (a[0], a[1], height), (b[0], b[1], height), (c[0], c[1], height), roof)
        box = _roof_box(a, b, c, height)
        if box is not None:
            boxes.append(box)
    if not mesh.indices:
        return None, []
    floor = min(point[2] for point in mesh.positions)
    if floor < -0.02:
        raise RuntimeError(f"пол сетки на {floor}, нужен 0")
    if not any(abs(box[2]) < 1e-6 for box in boxes):
        return None, []
    return mesh, boxes


def _add_wall(mesh: Mesh, x1: float, y1: float, x2: float, y2: float, height: float, color) -> bool:
    length = math.hypot(x2 - x1, y2 - y1)
    if length < 0.05:
        return False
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
            [(ax, ay, 0.0), (bx, by, 0.0), (bx, by, height), (ax, ay, height)],
            color,
        )
    return True


def _wall_boxes(x1: float, y1: float, x2: float, y2: float, height: float):
    dx = x2 - x1
    dy = y2 - y1
    length = math.hypot(dx, dy)
    if length < 0.05:
        return []
    if abs(dx) < 0.05 or abs(dy) < 0.05:
        return [_thick_box(x1, y1, x2, y2, 0.0, height)]
    steps = max(1, math.ceil(length / WALL_STEP))
    boxes = []
    for step in range(steps):
        t0 = step / steps
        t1 = (step + 1) / steps
        boxes.append(
            _thick_box(
                x1 + dx * t0,
                y1 + dy * t0,
                x1 + dx * t1,
                y1 + dy * t1,
                0.0,
                height,
            )
        )
    return boxes


def _thick_box(x1: float, y1: float, x2: float, y2: float, z0: float, z1: float, thick: float = WALL_THICK):
    dx = x2 - x1
    dy = y2 - y1
    length = math.hypot(dx, dy) or 1.0
    nx = -dy / length * thick * 0.5
    ny = dx / length * thick * 0.5
    ex = dx / length * 0.08
    ey = dy / length * 0.08
    xs = (x1 - ex + nx, x1 - ex - nx, x2 + ex + nx, x2 + ex - nx)
    ys = (y1 - ey + ny, y1 - ey - ny, y2 + ey + ny, y2 + ey - ny)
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


def _roof_box(a, b, c, height: float):
    xs = (a[0], b[0], c[0])
    ys = (a[1], b[1], c[1])
    xa, xb = min(xs), max(xs)
    ya, yb = min(ys), max(ys)
    if xb - xa < 0.05 and yb - ya < 0.05:
        return None
    if xb - xa < 0.2:
        mid = (xa + xb) * 0.5
        xa, xb = mid - 0.1, mid + 0.1
    if yb - ya < 0.2:
        mid = (ya + yb) * 0.5
        ya, yb = mid - 0.1, mid + 0.1
    z0 = max(0.0, height - ROOF_THICK)
    return (xa, ya, z0, xb, yb, height)


def _write_boxes_col(name: str, model_id: int, boxes: list[tuple[float, float, float, float, float, float]]) -> bytes:
    model = ColModel(name=name[:21], model_id=model_id, version=1)
    surface = ColSurface(material=0)
    for box in boxes:
        model.boxes.append(ColBox(min=(box[0], box[1], box[2]), max=(box[3], box[4], box[5]), surface=surface))
    xs0 = [box[0] for box in boxes]
    ys0 = [box[1] for box in boxes]
    zs0 = [box[2] for box in boxes]
    xs1 = [box[3] for box in boxes]
    ys1 = [box[4] for box in boxes]
    zs1 = [box[5] for box in boxes]
    min_point = (min(xs0), min(ys0), min(zs0))
    max_point = (max(xs1), max(ys1), max(zs1))
    center = tuple((a + b) * 0.5 for a, b in zip(min_point, max_point))
    radius = max(math.dist(center, corner) for corner in _corners(min_point, max_point))
    model.bounds = ColBounds(center=center, radius=radius, min=min_point, max=max_point)
    archive = Col()
    archive.models.append(model)
    data = archive.to_bytes()
    if not data.startswith(b"COLL"):
        raise RuntimeError(f"{name}: COL не COL1")
    loaded = Col.from_bytes(data)
    if not loaded.models or len(loaded.models[0].boxes) != len(boxes):
        raise RuntimeError(f"{name}: коллизия не читается")
    if not any(abs(box.min[2]) < 1e-4 for box in loaded.models[0].boxes):
        raise RuntimeError(f"{name}: пол коллизии не на z=0")
    return data


def _corners(min_point, max_point):
    for x in (min_point[0], max_point[0]):
        for y in (min_point[1], max_point[1]):
            for z in (min_point[2], max_point[2]):
                yield (x, y, z)


def _face_is_level(normal) -> bool:
    return abs(normal[2]) >= 0.7


def _wall_tangent(normal) -> tuple[float, float]:
    length = math.hypot(normal[0], normal[1]) or 1.0
    tx, ty = -normal[1] / length, normal[0] / length
    if tx < -1e-8 or (abs(tx) <= 1e-8 and ty < 0.0):
        tx, ty = -tx, -ty
    return tx, ty


def _tile_building_uvs(mesh: Mesh) -> None:
    """Повтор около 3 м: u вдоль стены, v по высоте, на крыше — план.

    Проём и створка уже 0..1 с _quad. Шаг 3 м их не затирает.
    Мозаика — шаг 1 м, чтобы квадратики читались мелкими.
    """
    # Козырёк и проёмы: UV 0..1 с _quad. Цоколь тайлится как стена.
    keep = (PANEL_WINDOW, PANEL_WIN2, PANEL_GRILLE, PANEL_DOOR, CANOPY, AC_A, AC_C, AC)
    for index, (pos, normal, color) in enumerate(zip(mesh.positions, mesh.normals, mesh.colors)):
        if color in keep:
            continue
        if color in (PANEL_GREEN, PANEL_RIM):
            repeat = MOSAIC_SPARSE_UV_M
        elif color in MOSAIC_COLORS:
            repeat = MOSAIC_UV_REPEAT_M
        else:
            repeat = UV_REPEAT_M
        if _face_is_level(normal):
            mesh.uvs[index] = (pos[0] / repeat, pos[1] / repeat)
            continue
        tx, ty = _wall_tangent(normal)
        mesh.uvs[index] = ((pos[0] * tx + pos[1] * ty) / repeat, pos[2] / repeat)


def _known_roof_colors() -> frozenset:
    cached = getattr(_known_roof_colors, "_cache", None)
    if cached is not None:
        return cached
    roofs = {
        (min(255, color[0] + 18), min(255, color[1] + 16), min(255, color[2] + 12), 255)
        for color in COLORS.values()
    }
    roofs.add(PANEL_ROOF)
    walls = set(COLORS.values())
    walls.update(
        (
            PANEL_GREEN,
            PANEL_BLANK,
            PANEL_SEAM,
            PANEL_WHITE,
            PANEL_REVEAL,
            PANEL_DOOR,
            PANEL_PLINTH,
            PANEL_RIM,
            PANEL_WINDOW,
            PANEL_WIN2,
            PANEL_GRILLE,
            CONCRETE,
            CANOPY,
            LAMP,
            STILE,
            PIPE,
            RAIL,
            AC,
            AC_A,
            AC_C,
            BED_GRASS,
        )
    )
    overlap = roofs & walls
    if overlap:
        raise RuntimeError(f"цвет крыши совпал со стеной: {overlap}")
    cached = frozenset(roofs)
    _known_roof_colors._cache = cached
    return cached


def _wall_and_roof(kind: str, panel: bool = False) -> tuple[str, str]:
    """Стена и крыша по виду из OSM. Хесина 21 — зелёная мозаика и плоская кровля."""
    if panel:
        return TEX_MOSAIC_G7, TEX_ROOF
    if kind in APARTMENT_KINDS:
        return TEX_WALL, TEX_ROOF
    if kind in GARAGE_KINDS:
        return TEX_GARAGE, TEX_ROOF
    return TEX_BRICK, TEX_TILES


def _panel_texture_name(color: tuple) -> str | None:
    return {
        PANEL_GREEN: TEX_MOSAIC_G7,
        PANEL_RIM: TEX_MOSAIC_G7,
        PANEL_WHITE: TEX_MOSAIC_W5,
        PANEL_REVEAL: TEX_MOSAIC_W5,
        PANEL_BLANK: TEX_PANEL_BLANK,
        PANEL_SEAM: TEX_PANEL_SEAM,
        PANEL_DOOR: TEX_PANEL_DOOR_GTA,
        PANEL_PLINTH: TEX_BASE4,
        PANEL_END_WINDOW: TEX_PANEL_ENDWIN,
        CONCRETE: TEX_BASE4,
        CANOPY: TEX_CANOPY,
        LAMP: TEX_LAMP,
        STILE: TEX_MOSAIC_W5,
        PIPE: TEX_PIPE,
        RAIL: TEX_PANEL_SEAM,
        AC: TEX_AC_C,
        AC_A: TEX_AC_A,
        AC_C: TEX_AC_C,
        BED_GRASS: TEX_BED,
    }.get(color)


def _paint_building_materials(geometry, wall: str, roof: str, panel: bool = False) -> None:
    """Имена из shared.txd. Вершины белые: тон задаёт картинка."""
    roofs = _known_roof_colors()
    color_of: dict[int, tuple] = {}
    for a, _b, _c, material in geometry.triangles:
        color_of.setdefault(material, geometry.vertex_colors[a])
    for index, material in enumerate(geometry.materials):
        color = color_of.get(index)
        named = _panel_texture_name(color) if panel else None
        if panel and color == PANEL_WINDOW:
            material.texture_name = TEX_WIN3B
        elif panel and color == PANEL_WIN2:
            material.texture_name = TEX_WIN2B
        elif panel and color == PANEL_GRILLE:
            material.texture_name = TEX_GRILLE
        elif color == PANEL_WINDOW:
            material.texture_name = TEX_GLASS
        elif color in roofs:
            material.texture_name = roof
        elif named:
            material.texture_name = named
        else:
            material.texture_name = wall
        material.color = (255, 255, 255, 255)
        material.ambient = 1.0
        material.diffuse = 1.0
        material.specular = 0.0
    geometry.vertex_colors = [VERTEX_WHITE for _color in geometry.vertex_colors]


def _check_tiled_uv(name: str, geometry) -> None:
    uvs = geometry.texcoord_sets[0]
    glazed = {
        TEX_WIN3,
        TEX_WIN2,
        TEX_WIN3B,
        TEX_WIN2B,
        TEX_GRILLE,
        TEX_PANEL_DOOR_GTA,
        TEX_PANEL_DOOR,
        TEX_CANOPY,
        TEX_AC_A,
        TEX_AC_C,
    }
    mosaic_tex = {
        TEX_MOSAIC_G,
        TEX_MOSAIC_W,
        TEX_MOSAIC_G2,
        TEX_MOSAIC_W2,
        TEX_MOSAIC_G3,
        TEX_MOSAIC_W3,
        TEX_MOSAIC_G4,
        TEX_MOSAIC_W4,
        TEX_MOSAIC_G5,
        TEX_MOSAIC_W5,
        TEX_MOSAIC_G6,
        TEX_MOSAIC_G7,
    }
    skip: set[int] = set()
    repeat_of: dict[int, float] = {}
    for a, b, c, material in geometry.triangles:
        tex = geometry.materials[material].texture_name
        if tex in glazed:
            skip.update((a, b, c))
            continue
        if tex == TEX_MOSAIC_G7:
            repeat = MOSAIC_SPARSE_UV_M
        elif tex in mosaic_tex:
            repeat = MOSAIC_UV_REPEAT_M
        else:
            repeat = UV_REPEAT_M
        for index in (a, b, c):
            repeat_of[index] = repeat
    for index, (pos, normal, uv) in enumerate(zip(geometry.vertices, geometry.normals, uvs)):
        if index in skip or _face_is_level(normal):
            continue
        repeat = repeat_of.get(index, UV_REPEAT_M)
        if abs(uv[1] - pos[2] / repeat) > 1e-3:
            raise RuntimeError(f"{name}: UV стены не {repeat:g} м")


def _write_plain_dff(name: str, mesh: Mesh, kind: str, panel: bool = False) -> bytes:
    wall, roof = _wall_and_roof(kind, panel)
    _tile_building_uvs(mesh)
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
    geometry = _geometry(_single_chunk(mesh), wall)
    _paint_building_materials(geometry, wall, roof, panel=panel)
    if not (geometry.flags & GEO_PRELIT) or not geometry.vertex_colors:
        raise RuntimeError(f"{name}: нет предраскраски")
    if any(color != VERTEX_WHITE for color in geometry.vertex_colors):
        raise RuntimeError(f"{name}: цвет вершины не белый")
    names = {material.texture_name for material in geometry.materials}
    allowed = {wall, roof, TEX_GLASS}
    if panel:
        allowed.update(PANEL_TEXTURES)
    if wall not in names or roof not in names or not names <= allowed:
        raise RuntimeError(f"{name}: материал не стена, крыша или стекло")
    if panel and (TEX_WIN3B not in names or TEX_WIN2B not in names or TEX_GRILLE not in names):
        raise RuntimeError(f"{name}: у панели нет широкого окна, лестницы или решётки")
    if panel and TEX_PANEL_DOOR_GTA not in names:
        raise RuntimeError(f"{name}: у панели нет створок двери")
    if not panel and TEX_GLASS in names:
        raise RuntimeError(f"{name}: стекло на доме без окон")
    _check_tiled_uv(name, geometry)
    dff.atomics.append(DffAtomic(frame_index=0, geometry_index=0, flags=5))
    dff.geometries.append(geometry)
    buffer = io.BytesIO()
    dff._write(RwBinaryWriter(buffer))
    return buffer.getvalue()


def _single_chunk(mesh: Mesh) -> dict:
    parts = _chunks(mesh)
    if len(parts) == 1:
        return parts[0]
    positions: list[tuple[float, float, float]] = []
    normals: list[tuple[float, float, float]] = []
    uvs: list[tuple[float, float]] = []
    colors: list[tuple[int, int, int, int]] = []
    triangles = []
    for part in parts:
        base = len(positions)
        positions.extend(part["positions"])
        normals.extend(part["normals"])
        uvs.extend(part["uvs"])
        colors.extend(part["colors"])
        for a, b, c, color in part["triangles"]:
            triangles.append((a + base, b + base, c + base, color))
    if len(positions) > 65000:
        raise RuntimeError(f"слишком много вершин: {len(positions)}")
    return {
        "positions": positions,
        "normals": normals,
        "uvs": uvs,
        "colors": colors,
        "triangles": triangles,
    }


def _check_sample(dff_path: Path, col_path: Path) -> None:
    dff_data = dff_path.read_bytes()
    col_data = col_path.read_bytes()
    if len(dff_data) < 500 or len(col_data) < 80:
        raise RuntimeError("образец DFF или COL слишком маленький")
    loaded = Dff.from_bytes(dff_data)
    if len(loaded.atomics) != 1 or len(loaded.geometries) != 1:
        raise RuntimeError("образец DFF не из одного атома")
    geometry = loaded.geometries[0]
    if not (geometry.flags & GEO_PRELIT) or not geometry.vertex_colors:
        raise RuntimeError("образец DFF без предраскраски")
    if geometry.materials and (
        geometry.materials[0].ambient < 0.99 or geometry.materials[0].color[:3] != (255, 255, 255)
    ):
        raise RuntimeError("материал образца не белый")
    col = Col.from_bytes(col_data)
    if not col.models or not col.models[0].boxes:
        raise RuntimeError("образец COL без коробок")


def _placements_text(placements: list[dict]) -> str:
    lines = ["["]
    for index, item in enumerate(placements):
        suffix = "," if index < len(placements) - 1 else ""
        lines.append(json.dumps(item, ensure_ascii=False) + suffix)
    lines.append("]")
    return "\n".join(lines) + "\n"


def _clean_ring(points: list[tuple[float, float]]) -> list[tuple[float, float]]:
    ring: list[tuple[float, float]] = []
    for x, y in points:
        if ring and math.hypot(x - ring[-1][0], y - ring[-1][1]) < 0.02:
            continue
        ring.append((float(x), float(y)))
    if len(ring) >= 2 and math.hypot(ring[0][0] - ring[-1][0], ring[0][1] - ring[-1][1]) < 0.02:
        ring.pop()
    return ring


def _drop_stale(models: Path, count: int) -> None:
    keep = {f"b{index:04d}" for index in range(1, count + 1)}
    for path in models.iterdir():
        if path.suffix.lower() not in {".dff", ".col"}:
            continue
        if path.stem not in keep:
            path.unlink()


# Улица Хесина, 21. OSM 44168328, серия 121ЛО: пять этажей, плоская крыша.
# Стена 5 × 3,6 м = 18 м. Подъезд посередине каждого выступа.
PANEL_OSM_ID = 44168328
PANEL_LEVELS = 5
PANEL_STOREY = 3.6
PANEL_PARAPET = 0.55
PANEL_GREEN = (52, 122, 72, 255)
PANEL_BLANK = (34, 84, 52, 255)
PANEL_SEAM = (26, 64, 40, 255)
PANEL_WHITE = (240, 242, 236, 255)
PANEL_WINDOW = (42, 62, 76, 255)
PANEL_WIN2 = (36, 58, 84, 255)
PANEL_END_WINDOW = (48, 74, 90, 255)
PANEL_REVEAL = (176, 184, 174, 255)
PANEL_DOOR = (64, 46, 38, 255)
PANEL_PLINTH = (38, 48, 42, 255)
PANEL_ROOF = (196, 198, 192, 255)
PANEL_RIM = (40, 96, 58, 255)
PANEL_GLASS_INSET = 0.10
# Цоколь 1,0 м. Подоконник на 0,40 м выше бетона, стекло той же высоты 1,40 м.
PANEL_GLASS_SILL = 1.40
PANEL_GLASS_HEAD = 2.80
PANEL_RECESS = 0.12
PANEL_PLINTH_Z = 1.0
# По фото белая полоса шире зелёного простенка примерно в два с половиной раза, не щель.
PANEL_BAY_SHARE = 0.70
# Белая колонка подъезда 2,6 м. Зелень по бокам отдаёт место, след дома не растёт.
# Над дверью четыре окна уже тройных, по центру колонки. Створки 40/60 почти на всю колонку.
PANEL_COLUMN_HALF = 1.30
PANEL_STAIR_GLASS_HALF = 0.60
PANEL_DOOR_TOP = 2.70
PANEL_GRILLE = (24, 44, 56, 255)
# Зелёные поля и белые полосы окон/подъезда — мелкая мозаика, шаг UV короче обычных стен.
MOSAIC_COLORS = frozenset(
    {
        PANEL_GREEN,
        PANEL_RIM,
        PANEL_WHITE,
        PANEL_REVEAL,
        STILE,
    }
)


def glue_panel_house(root: Path = ROOT, osm_id: int = PANEL_OSM_ID) -> dict:
    """Одна склейка частей в b0048: DFF и COL вместе. Вторая склейка упирается в dff.lock."""
    return _glue_panel_house(root, osm_id)


def replace_panel_house(root: Path = ROOT, osm_id: int = PANEL_OSM_ID) -> dict:
    """Переписать DFF и COL одного дома. Постановку и номер модели не трогает."""
    return glue_panel_house(root, osm_id)


def _glue_panel_house(root: Path, osm_id: int) -> dict:
    site = load_site(root)
    town = json.loads((root / "data" / "town.json").read_text(encoding="utf-8"))
    source = next((item for item in town["buildings"] if item.get("osm_id") == osm_id), None)
    if source is None:
        raise SystemExit(f"в снимке нет здания {osm_id}")
    levels = str(source.get("levels") or "").strip()
    if levels != str(PANEL_LEVELS):
        raise SystemExit(f"у {osm_id} этажи {levels!r}, ждали {PANEL_LEVELS}")
    lat0 = float(site["lat0"])
    lon0 = float(site["lon0"])
    world = [to_local(float(lat), float(lon), lat0, lon0) for lat, lon in source["ring"]]
    ring = _clean_ring(world)
    ox = round(sum(point[0] for point in ring) / len(ring), 4)
    oy = round(sum(point[1] for point in ring) / len(ring), 4)
    local = [(point[0] - ox, point[1] - oy) for point in ring]
    resource = root / "mta" / "resources" / "morozovka"
    placements = json.loads((resource / "placements" / "buildings.json").read_text(encoding="utf-8"))
    placement = next(
        (
            item
            for item in placements
            if abs(float(item["x"]) - ox) < 0.02 and abs(float(item["y"]) - oy) < 0.02
        ),
        None,
    )
    if placement is None:
        raise SystemExit(f"нет постановки для {osm_id} на {ox}, {oy}")
    dff_path = resource / placement["file"]
    col_path = resource / placement["col"]
    if dff_path.name != "b0048.dff" or col_path.name != "b0048.col":
        raise SystemExit(f"ожидались b0048, нашлось {dff_path.name} и {col_path.name}")
    previous = Col.from_bytes(col_path.read_bytes())
    model_id = int(previous.models[0].model_id)
    # Один подробный проход: черновой меш без окон не проходит запись DFF.
    lock = _hold_dff_lock(dff_path.parent)
    try:
        mesh, boxes, textures = _panel_mesh(local, detailed=True)
        _require_declared_textures(mesh, textures)
        ensure_panel_textures(dff_path.parent / "shared.txd")
        _store_building_pair(dff_path, col_path, mesh, boxes, model_id)
        saved = _panel_report(dff_path, col_path, ox, oy, osm_id)
        saved["stage"] = "detail"
        print(
            f"b0048 detail: z {saved['z0']:.2f}..{saved['z1']:.2f}, "
            f"вершин {saved['vertices']}, коробок {saved['boxes']}"
        )
        return saved
    finally:
        lock.unlink(missing_ok=True)


def _store_building_pair(dff_path: Path, col_path: Path, mesh: Mesh, boxes, model_id: int) -> None:
    dff = _write_plain_dff(dff_path.stem, mesh, "apartments", panel=True)
    collision = _write_boxes_col(dff_path.stem, model_id, boxes)
    if b"\xff\xd8\xff" in dff or b"JFIF" in dff or b"Exif" in dff:
        raise RuntimeError(f"{dff_path.name}: в DFF попала картинка")
    Dff.from_bytes(dff)
    Col.from_bytes(collision)
    _atomic_bytes(dff_path, dff)
    _atomic_bytes(col_path, collision)


def _atomic_bytes(path: Path, data: bytes) -> None:
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_bytes(data)
    os.replace(temporary, path)


def _hold_dff_lock(directory: Path) -> Path:
    """Один писатель DFF/COL/TXD. Второй glue или refresh получает отказ."""
    path = directory / "dff.lock"
    try:
        fd = os.open(str(path), os.O_CREAT | os.O_EXCL | os.O_WRONLY)
    except FileExistsError as exc:
        raise RuntimeError("склейка уже идёт: dff.lock") from exc
    os.write(fd, str(os.getpid()).encode())
    os.close(fd)
    return path


def _require_declared_textures(mesh: Mesh, textures: list[str]) -> None:
    painted = {
        name
        for color in set(mesh.colors)
        if (name := _panel_texture_name(color))
    }
    missing = [name for name in textures if name not in painted]
    if missing:
        raise RuntimeError(f"часть объявила текстуры, которых нет на меше: {missing}")


def _panel_report(dff_path: Path, col_path: Path, ox: float, oy: float, osm_id: int) -> dict:
    loaded = Dff.from_bytes(dff_path.read_bytes())
    geometry = loaded.geometries[0]
    zs = [vertex[2] for vertex in geometry.vertices]
    return {
        "osm_id": osm_id,
        "file": dff_path.name,
        "col": col_path.name,
        "model_id": int(Col.from_bytes(col_path.read_bytes()).models[0].model_id),
        "x": ox,
        "y": oy,
        "vertices": len(geometry.vertices),
        "z0": min(zs),
        "z1": max(zs),
        "boxes": len(Col.from_bytes(col_path.read_bytes()).models[0].boxes),
        "wall_m": PANEL_LEVELS * PANEL_STOREY,
        "parapet_m": PANEL_PARAPET,
    }


def _reflex_vertices(ring: list[tuple[float, float]]) -> list[bool]:
    """Внутренний угол: грань, которая в него упирается, впуклая."""
    count = len(ring)
    area = 0.0
    for index in range(count):
        x1, y1 = ring[index]
        x2, y2 = ring[(index + 1) % count]
        area += x1 * y2 - x2 * y1
    sign = 1.0 if area > 0.0 else -1.0
    reflex: list[bool] = []
    for index in range(count):
        ax, ay = ring[(index - 1) % count]
        bx, by = ring[index]
        cx, cy = ring[(index + 1) % count]
        cross = (bx - ax) * (cy - by) - (by - ay) * (cx - bx)
        reflex.append(cross * sign < -1e-4)
    return reflex


def _panel_mesh(ring: list[tuple[float, float]], detailed: bool = True):
    mesh = Mesh()
    boxes: list[tuple[float, float, float, float, float, float]] = []
    axis = _long_axis(ring)
    roles = _panel_roles(ring, axis)
    reflex = _reflex_vertices(ring)
    wall_top = PANEL_LEVELS * PANEL_STOREY
    top = wall_top + PANEL_PARAPET
    outward = _outward_normals(ring)
    edges = list(zip(ring, ring[1:] + ring[:1]))
    drawn: set[int] = set()
    parts: list[PanelPart] = []
    for index, ((x1, y1), (x2, y2)) in enumerate(edges):
        kind = roles[index]
        if kind is None or index in drawn:
            continue
        end = index
        if kind == "porch":
            while end + 1 < len(edges) and roles[end + 1] == "porch":
                end += 1
            x2, y2 = edges[end][1]
        concave = reflex[index] or reflex[(end + 1) % len(ring)]
        _panel_wall(mesh, x1, y1, x2, y2, kind, outward[index], detailed, concave, parts)
        for cursor in range(index, end + 1):
            drawn.add(cursor)
            left, right = edges[cursor]
            boxes.extend(_boxes_along(left[0], left[1], right[0], right[1], 0.0, wall_top))
            boxes.extend(_boxes_along(left[0], left[1], right[0], right[1], wall_top, top))
    porch_boxes, textures = glue_parts(mesh, parts)
    boxes.extend(porch_boxes)
    for a, b, c in triangulate(ring):
        _quad_tri(mesh, (a[0], a[1], wall_top), (b[0], b[1], wall_top), (c[0], c[1], wall_top), PANEL_ROOF)
        box = _roof_box(a, b, c, wall_top)
        if box is not None:
            boxes.append(box)
    if not mesh.indices:
        raise RuntimeError("панель без сетки")
    floor = min(point[2] for point in mesh.positions)
    if floor < -0.02:
        raise RuntimeError(f"пол сетки на {floor}, нужен 0")
    if abs(max(point[2] for point in mesh.positions) - top) > 0.02:
        raise RuntimeError("верх сетки не на парапете")
    if abs(wall_top - PANEL_LEVELS * PANEL_STOREY) > 0.01 or not 17.0 <= wall_top <= 18.02:
        raise RuntimeError("стены не 17–18 м")
    if not any(abs(box[2]) < 1e-6 for box in boxes):
        raise RuntimeError("пол коллизии не на z=0")
    if detailed and not _has_five_window_rows(mesh):
        raise RuntimeError("на фасаде не пять рядов окон")
    detail_parts = [_pipe_part(ring, roles, outward), _ac_part(ring, roles, outward)] if detailed else []
    if detailed:
        detail_parts.append(bed_part(ring, roles))
    extra_boxes, extra_textures = glue_parts(mesh, detail_parts)
    boxes.extend(extra_boxes)
    textures.extend(name for name in extra_textures if name not in textures)
    if detailed:
        _require_porch_collision(boxes)
        _require_declared_textures(mesh, textures)
    return mesh, boxes, textures


def _porch_pipe_drops(
    ring: list[tuple[float, float]],
    roles: list[str | None],
    lengths: list[float],
) -> dict[int, list[float]]:
    """Спуск трубы у каждого подъезда: рядом с дверью на фасаде выступа."""
    edges = list(zip(ring, ring[1:] + ring[:1]))
    drops: dict[int, list[float]] = {}
    for cluster in _porch_clusters(roles):
        x1, y1 = edges[cluster[0]][0]
        x2, y2 = edges[cluster[-1]][1]
        span = math.hypot(x2 - x1, y2 - y1)
        if span < 1e-4:
            continue
        bays = _white_bays(span)
        if not bays:
            continue
        start, end = bays[len(bays) // 2]
        mid = (start + end) * 0.5
        bay_start = max(0.0, mid - PANEL_COLUMN_HALF)
        # Вертикаль у левого края белой колонки подъезда, как на фото.
        target = max(0.12, bay_start - 0.12)
        cursor = 0.0
        for edge_index in cluster:
            edge_len = lengths[edge_index]
            if cursor - 1e-6 <= target <= cursor + edge_len + 1e-6:
                local = max(0.12, min(edge_len - 0.12, target - cursor))
                drops.setdefault(edge_index, []).append(local)
                break
            cursor += edge_len
    return drops


def _back_facade_index(roles: list[str | None], lengths: list[float]) -> int | None:
    """Длинный ровный фасад без выступов — задняя стена, трубы на ней нет."""
    facades = [index for index, role in enumerate(roles) if role == "facade"]
    if not facades:
        return None
    back = max(facades, key=lambda index: lengths[index])
    if lengths[back] < 40.0:
        return None
    return back


def _index_runs(indices: list[int], count: int) -> list[list[int]]:
    chosen = set(indices)
    if not chosen or count <= 0:
        return []
    starts = [index for index in indices if (index - 1) % count not in chosen]
    if not starts:
        start = indices[0]
        run: list[int] = []
        cursor = start
        for _ in range(count):
            if cursor not in chosen:
                break
            run.append(cursor)
            cursor = (cursor + 1) % count
        return [run] if run else []
    runs: list[list[int]] = []
    seen: set[int] = set()
    for start in starts:
        if start in seen:
            continue
        run = []
        cursor = start
        while cursor in chosen and cursor not in seen:
            seen.add(cursor)
            run.append(cursor)
            cursor = (cursor + 1) % count
        if run:
            runs.append(run)
    return runs


def _project_on_line(
    px: float,
    py: float,
    x1: float,
    y1: float,
    x2: float,
    y2: float,
) -> tuple[float, float]:
    dx = x2 - x1
    dy = y2 - y1
    length2 = dx * dx + dy * dy
    if length2 < 1e-8:
        return x1, y1
    t = ((px - x1) * dx + (py - y1) * dy) / length2
    return x1 + dx * t, y1 + dy * t


def _pipe_outward(
    x1: float,
    y1: float,
    x2: float,
    y2: float,
    hint: tuple[float, float],
) -> tuple[float, float]:
    dx = x2 - x1
    dy = y2 - y1
    length = math.hypot(dx, dy) or 1.0
    px, py = -dy / length, dx / length
    if px * hint[0] + py * hint[1] < 0.0:
        px, py = -px, -py
    return (px, py)


def _outer_pipe_segments(
    edges: list[tuple[tuple[float, float], tuple[float, float]]],
    roles: list[str | None],
    outward: list[tuple[float, float]],
    run: list[int],
) -> list[tuple[float, float, float, float, tuple[float, float]]]:
    """Отрезки трубы в плоскости наружных выступов: утопленные рёбра перекрыты прямой."""
    pieces: list[tuple[str, list[int]]] = []
    for index in run:
        kind = "porch" if roles[index] == "porch" else "gap"
        if pieces and pieces[-1][0] == kind:
            pieces[-1][1].append(index)
        else:
            pieces.append((kind, [index]))
    porches = [idxs for kind, idxs in pieces if kind == "porch"]
    if not porches:
        return []
    hint_x = 0.0
    hint_y = 0.0
    for idxs in porches:
        for index in idxs:
            hint_x += outward[index][0]
            hint_y += outward[index][1]
    scale = math.hypot(hint_x, hint_y) or 1.0
    hint = (hint_x / scale, hint_y / scale)

    def span(idxs: list[int]) -> tuple[float, float, float, float]:
        x1, y1 = edges[idxs[0]][0]
        x2, y2 = edges[idxs[-1]][1]
        return x1, y1, x2, y2

    outer = [span(idxs) for idxs in porches]
    raw: list[tuple[float, float, float, float]] = []
    if pieces[0][0] == "gap":
        px, py = edges[pieces[0][1][0]][0]
        x1, y1, x2, y2 = outer[0]
        qx, qy = _project_on_line(px, py, x1, y1, x2, y2)
        raw.append((qx, qy, x1, y1))
    for index, segment in enumerate(outer):
        if index > 0:
            previous = outer[index - 1]
            raw.append((previous[2], previous[3], segment[0], segment[1]))
        raw.append(segment)
    if pieces[-1][0] == "gap":
        px, py = edges[pieces[-1][1][-1]][1]
        x1, y1, x2, y2 = outer[-1]
        qx, qy = _project_on_line(px, py, x1, y1, x2, y2)
        raw.append((x2, y2, qx, qy))
    segments = []
    for x1, y1, x2, y2 in raw:
        if math.hypot(x2 - x1, y2 - y1) < 0.05:
            continue
        segments.append((x1, y1, x2, y2, _pipe_outward(x1, y1, x2, y2, hint)))
    return segments


def _add_panel_pipes(
    mesh: Mesh,
    ring: list[tuple[float, float]],
    roles: list[str | None],
    outward: list[tuple[float, float]],
) -> None:
    """Одна жёлтая линия по стороне подъездов, в плоскости выступов. Задний фасад без трубы."""
    edges = list(zip(ring, ring[1:] + ring[:1]))
    lengths = [math.hypot(b[0] - a[0], b[1] - a[1]) for a, b in edges]
    back = _back_facade_index(roles, lengths)
    front = [
        index
        for index, kind in enumerate(roles)
        if kind in ("facade", "porch", "return") and index != back
    ]
    drops = _porch_pipe_drops(ring, roles, lengths)
    for run in _index_runs(front, len(edges)):
        segments = _outer_pipe_segments(edges, roles, outward, run)
        last = len(segments) - 1
        for index, (x1, y1, x2, y2, normal) in enumerate(segments):
            add_yellow_pipe(
                mesh,
                x1,
                y1,
                x2,
                y2,
                normal,
                pad_start=_PIPE_JOINT if index > 0 else 0.0,
                pad_end=_PIPE_JOINT if index < last else 0.0,
            )
    for index, stations in drops.items():
        if roles[index] != "porch" or index == back:
            continue
        (x1, y1), (x2, y2) = edges[index]
        add_yellow_pipe(
            mesh,
            x1,
            y1,
            x2,
            y2,
            outward[index],
            drop_at=stations,
            horizontal=False,
        )


def _stable_frac(*parts: float) -> float:
    """Детерминированная доля 0..1 от координат — стабильна между пересборками."""
    n = 2166136261
    for part in parts:
        n ^= int(round(float(part) * 1000.0)) + 0x9E3779B9
        n = (n * 16777619) & 0xFFFFFFFF
    return (n % 10000) / 10000.0


def _add_panel_acs(
    mesh: Mesh,
    ring: list[tuple[float, float]],
    roles: list[str | None],
    outward: list[tuple[float, float]],
) -> None:
    """Редкие (~22%) блоки A/C в меше — панель «Модель» props не рисует."""
    edges = list(zip(ring, ring[1:] + ring[:1]))
    for index, ((x1, y1), (x2, y2)) in enumerate(edges):
        kind = roles[index]
        if kind not in ("facade", "porch"):
            continue
        length = math.hypot(x2 - x1, y2 - y1)
        if length < 3.0:
            continue
        bays = _white_bays(length)
        doors = {len(bays) // 2} if kind == "porch" and bays else set()
        slots: list[float] = []
        for bay_i, (_start, end) in enumerate(bays):
            if bay_i in doors:
                continue
            slots.append(end + 0.48)
        for along in slots:
            if along < 0.55 or along > length - 0.55:
                continue
            for storey in (0, 1):
                if _stable_frac(x1, y1, along, storey) > 0.22:
                    continue
                ac_kind = "a" if _stable_frac(x1, y1, along, storey, 7.0) < 0.5 else "c"
                z0 = storey * PANEL_STOREY + PANEL_GLASS_SILL + 0.04
                add_ac(mesh, x1, y1, x2, y2, length, along, outward[index], z0, ac_kind)


def _pipe_part(
    ring: list[tuple[float, float]],
    roles: list[str | None],
    outward: list[tuple[float, float]],
) -> PanelPart:
    """Труба — рисунок на стене, без коробок: пед в неё не входит."""
    mesh = Mesh()
    _add_panel_pipes(mesh, ring, roles, outward)
    textures = (TEX_PIPE,) if mesh.indices else ()
    return PanelPart(mesh, [], textures)


def _ac_part(
    ring: list[tuple[float, float]],
    roles: list[str | None],
    outward: list[tuple[float, float]],
) -> PanelPart:
    """Кондиционеры — рисунок. Коробки не нужны, пока в блок нельзя упереться."""
    mesh = Mesh()
    _add_panel_acs(mesh, ring, roles, outward)
    textures: list[str] = []
    colors = set(mesh.colors)
    if AC_A in colors:
        textures.append(TEX_AC_A)
    if AC_C in colors:
        textures.append(TEX_AC_C)
    return PanelPart(mesh, [], tuple(textures))


def _has_five_window_rows(mesh: Mesh) -> bool:
    heights = sorted(
        position[2]
        for position, color in zip(mesh.positions, mesh.colors)
        if color in (PANEL_WINDOW, PANEL_WIN2, PANEL_GRILLE)
    )
    if not heights:
        return False
    bands = [[heights[0]]]
    for height in heights[1:]:
        if height - bands[-1][-1] > 1.5:
            bands.append([height])
        else:
            bands[-1].append(height)
    if len(bands) != PANEL_LEVELS:
        return False
    centers = [sum(band) / len(band) for band in bands]
    return all(abs((centers[index + 1] - centers[index]) - PANEL_STOREY) < 0.08 for index in range(len(centers) - 1))


def _long_axis(ring: list[tuple[float, float]]) -> tuple[float, float]:
    best = 0.0
    axis = (1.0, 0.0)
    for (x1, y1), (x2, y2) in zip(ring, ring[1:] + ring[:1]):
        length = math.hypot(x2 - x1, y2 - y1)
        if length > best:
            best = length
            axis = ((x2 - x1) / length, (y2 - y1) / length)
    return axis


def _panel_roles(ring: list[tuple[float, float]], axis: tuple[float, float]) -> list[str | None]:
    roles: list[str | None] = []
    ends: list[int] = []
    edges = list(zip(ring, ring[1:] + ring[:1]))
    for index, ((x1, y1), (x2, y2)) in enumerate(edges):
        kind = _edge_kind(x1, y1, x2, y2, axis)
        roles.append(kind)
        if kind == "end":
            ends.append(index)
    if ends:
        blank = max(ends, key=lambda index: _northwest_score(*edges[index][0], *edges[index][1]))
        for index in ends:
            roles[index] = "blank" if index == blank else "entrance"
    _mark_porches(ring, roles)
    return roles


def _mark_porches(ring: list[tuple[float, float]], roles: list[str | None]) -> None:
    """Подъезд посередине каждого выступа на дальней стороне."""
    edges = list(zip(ring, ring[1:] + ring[:1]))
    lengths = [math.hypot(b[0] - a[0], b[1] - a[1]) for a, b in edges]
    longest = max(range(len(edges)), key=lambda index: lengths[index])
    (x1, y1), (x2, y2) = edges[longest]
    length = lengths[longest]
    if length < 40.0:
        return
    ux, uy = (x2 - x1) / length, (y2 - y1) / length
    nx, ny = -uy, ux
    measured = []
    for index, ((left_x, left_y), (right_x, right_y)) in enumerate(edges):
        if roles[index] != "facade" or index == longest:
            continue
        mid_x = (left_x + right_x) * 0.5
        mid_y = (left_y + right_y) * 0.5
        distance = (mid_x - x1) * nx + (mid_y - y1) * ny
        along = (mid_x - x1) * ux + (mid_y - y1) * uy
        measured.append((index, distance, along))
    if len(measured) < 4:
        return
    outer = min(item[1] for item in measured)
    protruding = [(index, along) for index, distance, along in measured if distance < outer + 0.55]
    protruding.sort()
    clusters: list[list[tuple[int, float]]] = []
    for index, along in protruding:
        if clusters and index - clusters[-1][-1][0] == 1:
            clusters[-1].append((index, along))
        else:
            clusters.append([(index, along)])
    for cluster in clusters:
        for edge_index, _along in cluster:
            roles[edge_index] = "porch"


def _northwest_score(x1: float, y1: float, x2: float, y2: float) -> float:
    return -((x1 + x2) * 0.5) + (y1 + y2) * 0.5


def _edge_kind(x1: float, y1: float, x2: float, y2: float, axis: tuple[float, float]) -> str | None:
    dx = x2 - x1
    dy = y2 - y1
    length = math.hypot(dx, dy)
    if length < 0.05:
        return None
    along = abs(dx * axis[0] + dy * axis[1])
    across = abs(dx * -axis[1] + dy * axis[0])
    if length < 2.2:
        return "return"
    if across > along and length > 8.0:
        return "end"
    return "facade"


def _outward_normals(ring: list[tuple[float, float]]) -> list[tuple[float, float]]:
    cx = sum(point[0] for point in ring) / len(ring)
    cy = sum(point[1] for point in ring) / len(ring)
    normals = []
    for (x1, y1), (x2, y2) in zip(ring, ring[1:] + ring[:1]):
        dx = x2 - x1
        dy = y2 - y1
        length = math.hypot(dx, dy) or 1.0
        px, py = dy / length, -dx / length
        mx, my = (x1 + x2) * 0.5, (y1 + y2) * 0.5
        if px * (mx - cx) + py * (my - cy) < 0:
            px, py = -px, -py
        normals.append((px, py))
    return normals


def _require_porch_collision(boxes: list[tuple[float, float, float, float, float, float]]) -> None:
    """Площадка и проступи от земли, перила выше пояса. Без них пед проходит сквозь DFF."""
    treads = [box for box in boxes if box[2] < 0.001 and box[5] <= 0.57]
    rails = [box for box in boxes if box[2] < 0.001 and 0.85 <= box[5] <= 1.70]
    if len(treads) < 32 or len(rails) < 8:
        raise RuntimeError(f"коллизия подъезда: ступеней {len(treads)}, перил {len(rails)}")


def _panel_wall(
    mesh: Mesh,
    x1: float,
    y1: float,
    x2: float,
    y2: float,
    kind: str,
    outward: tuple[float, float],
    detailed: bool,
    concave: bool = False,
    parts: list | None = None,
) -> None:
    length = math.hypot(x2 - x1, y2 - y1)
    wall_top = PANEL_LEVELS * PANEL_STOREY
    if kind == "blank":
        _blank_end(mesh, x1, y1, x2, y2, wall_top, outward, detailed)
        return
    if kind == "return":
        # Короткие торцевые завороты — сплошная зелень, без мозаичной сетки.
        _span(mesh, x1, y1, x2, y2, 0.0, 1.0, 0.0, PANEL_PLINTH_Z, PANEL_PLINTH)
        _span(mesh, x1, y1, x2, y2, 0.0, 1.0, PANEL_PLINTH_Z, wall_top, PANEL_BLANK)
        _span(mesh, x1, y1, x2, y2, 0.0, 1.0, wall_top, wall_top + PANEL_PARAPET, PANEL_BLANK)
        return
    # Торец «entrance»: окна только если ровно одна колонка, иначе глухая сплошная зелень.
    if kind == "entrance":
        bays = _white_bays(length)
        if len(bays) != 1:
            _solid_column(mesh, x1, y1, x2, y2, length, 0.0, length, wall_top, PANEL_BLANK)
            return
        field = PANEL_BLANK
        pier = PANEL_BLANK
        start, end = bays[0]
        _solid_column(mesh, x1, y1, x2, y2, length, 0.0, start, wall_top, pier)
        if detailed:
            _framed_bay(mesh, x1, y1, x2, y2, length, start, end, outward, False, field, parts)
        else:
            _solid_column(mesh, x1, y1, x2, y2, length, start, end, wall_top, field)
        _solid_column(mesh, x1, y1, x2, y2, length, end, length, wall_top, pier)
        return
    # Впуклые грани — зелёные, окна остаются. Выступы с дверями не глушим.
    green_field = kind == "facade" and concave and length < 40.0
    field = PANEL_GREEN if green_field else PANEL_WHITE
    bays = _white_bays(length)
    doors = {len(bays) // 2} if kind == "porch" and bays else set()
    cursor = 0.0
    for index, (start, end) in enumerate(bays):
        bay_start, bay_end = start, end
        if detailed and index in doors:
            mid = (start + end) * 0.5
            bay_start = max(cursor, mid - PANEL_COLUMN_HALF)
            bay_end = min(length, mid + PANEL_COLUMN_HALF)
            if index + 1 < len(bays):
                bay_end = min(bay_end, bays[index + 1][0])
        _solid_column(mesh, x1, y1, x2, y2, length, cursor, bay_start, wall_top, PANEL_GREEN)
        if detailed:
            _framed_bay(
                mesh, x1, y1, x2, y2, length, bay_start, bay_end, outward, index in doors, field, parts
            )
        else:
            _solid_column(mesh, x1, y1, x2, y2, length, bay_start, bay_end, wall_top, field)
        cursor = bay_end
    _solid_column(mesh, x1, y1, x2, y2, length, cursor, length, wall_top, PANEL_GREEN)


def _solid_column(
    mesh: Mesh,
    x1: float,
    y1: float,
    x2: float,
    y2: float,
    length: float,
    start: float,
    end: float,
    wall_top: float,
    color,
) -> None:
    if end - start < 0.04:
        return
    _band(mesh, x1, y1, x2, y2, length, start, end, 0.0, PANEL_PLINTH_Z, PANEL_PLINTH)
    _band(mesh, x1, y1, x2, y2, length, start, end, PANEL_PLINTH_Z, wall_top, color)
    _band(mesh, x1, y1, x2, y2, length, start, end, wall_top, wall_top + PANEL_PARAPET, color)


def _blank_end(
    mesh: Mesh,
    x1: float,
    y1: float,
    x2: float,
    y2: float,
    wall_top: float,
    outward: tuple[float, float],
    detailed: bool,
) -> None:
    """Торец с одной колонкой окон: сплошная зелень (не мозаика) и пять тройных окон по центру."""
    color = PANEL_BLANK
    length = math.hypot(x2 - x1, y2 - y1)
    top = wall_top + PANEL_PARAPET
    _span(mesh, x1, y1, x2, y2, 0.0, 1.0, 0.0, PANEL_PLINTH_Z, PANEL_PLINTH)
    if not detailed or length < 4.0:
        _span(mesh, x1, y1, x2, y2, 0.0, 1.0, PANEL_PLINTH_Z, wall_top, color)
        _span(mesh, x1, y1, x2, y2, 0.0, 1.0, wall_top, top, color)
        return
    opening = 2.45
    left = (length - opening) * 0.5
    right = left + opening
    glass_left = left + PANEL_GLASS_INSET
    glass_right = right - PANEL_GLASS_INSET
    _span(mesh, x1, y1, x2, y2, 0.0, left / length, PANEL_PLINTH_Z, wall_top, color)
    _span(mesh, x1, y1, x2, y2, right / length, 1.0, PANEL_PLINTH_Z, wall_top, color)
    for storey in range(PANEL_LEVELS):
        z0 = storey * PANEL_STOREY
        band = max(z0, PANEL_PLINTH_Z)
        sill = z0 + PANEL_GLASS_SILL
        head = z0 + PANEL_GLASS_HEAD
        z1 = z0 + PANEL_STOREY
        _span(mesh, x1, y1, x2, y2, left / length, right / length, band, sill, color)
        _span(mesh, x1, y1, x2, y2, left / length, glass_left / length, sill, head, color)
        _span(mesh, x1, y1, x2, y2, glass_right / length, right / length, sill, head, color)
        _span(mesh, x1, y1, x2, y2, left / length, right / length, head, z1, color)
        _recess(
            mesh, x1, y1, x2, y2, length,
            glass_left, glass_right, sill, head,
            outward, PANEL_WINDOW, color,
        )
    _span(mesh, x1, y1, x2, y2, 0.0, 1.0, wall_top, top, color)


def _band(mesh, x1, y1, x2, y2, length, a, b, z0, z1, color) -> None:
    if b - a < 0.04 or z1 - z0 < 0.02 or length < 0.05:
        return
    _span(mesh, x1, y1, x2, y2, a / length, b / length, z0, z1, color)


def _white_strip(
    mesh: Mesh,
    x1: float,
    y1: float,
    x2: float,
    y2: float,
    length: float,
    start: float,
    end: float,
    outward: tuple[float, float],
    glass_start: float,
    glass_end: float,
    upper,
    door: bool,
    field=PANEL_WHITE,
    hole_start: float | None = None,
    hole_end: float | None = None,
) -> None:
    """Полоса на всю высоту проёма. Бетон только до цоколя, между ним и стеклом стена."""
    wall_top = PANEL_LEVELS * PANEL_STOREY
    hole_a = glass_start if hole_start is None else hole_start
    hole_b = glass_end if hole_end is None else hole_end
    if door:
        _band(mesh, x1, y1, x2, y2, length, start, hole_a, 0.0, PANEL_PLINTH_Z, PANEL_PLINTH)
        _band(mesh, x1, y1, x2, y2, length, hole_b, end, 0.0, PANEL_PLINTH_Z, PANEL_PLINTH)
    else:
        _band(mesh, x1, y1, x2, y2, length, start, end, 0.0, PANEL_PLINTH_Z, PANEL_PLINTH)
    for storey in range(PANEL_LEVELS):
        z0 = storey * PANEL_STOREY
        sill = z0 + PANEL_GLASS_SILL
        head = z0 + PANEL_GLASS_HEAD
        z1 = z0 + PANEL_STOREY
        if door and storey == 0:
            _band(mesh, x1, y1, x2, y2, length, start, hole_a, PANEL_PLINTH_Z, z1, PANEL_WHITE)
            _band(mesh, x1, y1, x2, y2, length, hole_b, end, PANEL_PLINTH_Z, z1, PANEL_WHITE)
            _band(mesh, x1, y1, x2, y2, length, hole_a, hole_b, PANEL_DOOR_TOP, z1, PANEL_WHITE)
            continue
        low = z0 if storey else PANEL_PLINTH_Z
        if sill > low + 0.02:
            _band(mesh, x1, y1, x2, y2, length, start, end, low, sill, field)
        _band(mesh, x1, y1, x2, y2, length, start, glass_start, sill, head, field)
        _band(mesh, x1, y1, x2, y2, length, glass_end, end, sill, head, field)
        if z1 > head + 0.02:
            _band(mesh, x1, y1, x2, y2, length, start, end, head, z1, field)
        glass = PANEL_GRILLE if storey == 0 else upper
        _recess(
            mesh, x1, y1, x2, y2, length,
            glass_start, glass_end, sill, head,
            outward, glass,
        )
    _band(mesh, x1, y1, x2, y2, length, start, end, wall_top, wall_top + PANEL_PARAPET, field)


def _entrance_block(
    mesh: Mesh,
    x1: float,
    y1: float,
    x2: float,
    y2: float,
    length: float,
    start: float,
    end: float,
    outward: tuple[float, float],
    parts: list | None = None,
) -> None:
    """Подъезд — отдельная часть. Сборщик вклеивает её меш и коробки в дом."""
    center = (start + end) * 0.5
    part = entrance_part(x1, y1, x2, y2, length, center, outward, end - start)
    if parts is not None:
        parts.append(part)
        return
    mesh.extend(part.mesh)


def _framed_bay(
    mesh: Mesh,
    x1: float,
    y1: float,
    x2: float,
    y2: float,
    length: float,
    start: float,
    end: float,
    outward: tuple[float, float],
    door: bool,
    field=PANEL_WHITE,
    parts: list | None = None,
) -> None:
    wall_top = PANEL_LEVELS * PANEL_STOREY
    if door:
        mid = (start + end) * 0.5
        if end - start < 2.0:
            _solid_column(mesh, x1, y1, x2, y2, length, start, end, wall_top, PANEL_GREEN)
            return
        glass_start = mid - PANEL_STAIR_GLASS_HALF
        glass_end = mid + PANEL_STAIR_GLASS_HALF
        hole_start = start + DOOR_JAMB
        hole_end = end - DOOR_JAMB
        _white_strip(
            mesh, x1, y1, x2, y2, length,
            start, end, outward,
            glass_start, glass_end, PANEL_WIN2, True, PANEL_WHITE,
            hole_start, hole_end,
        )
        _entrance_block(mesh, x1, y1, x2, y2, length, start, end, outward, parts)
        return
    glass_start = start + PANEL_GLASS_INSET
    glass_end = end - PANEL_GLASS_INSET
    if glass_end - glass_start < 0.5:
        _solid_column(mesh, x1, y1, x2, y2, length, start, end, wall_top, PANEL_GREEN)
        return
    _white_strip(
        mesh, x1, y1, x2, y2, length,
        start, end, outward,
        glass_start, glass_end, PANEL_WINDOW, False, field,
    )


def _recess(
    mesh: Mesh,
    x1: float,
    y1: float,
    x2: float,
    y2: float,
    length: float,
    start: float,
    end: float,
    z0: float,
    z1: float,
    outward: tuple[float, float],
    color,
    reveal=PANEL_REVEAL,
) -> None:
    if end - start < 0.4 or z1 - z0 < 0.3:
        return
    ox, oy = outward
    depth = PANEL_RECESS
    ax = x1 + (x2 - x1) * (start / length) - ox * depth
    ay = y1 + (y2 - y1) * (start / length) - oy * depth
    bx = x1 + (x2 - x1) * (end / length) - ox * depth
    by = y1 + (y2 - y1) * (end / length) - oy * depth
    outer_a = (ax + ox * depth, ay + oy * depth, z0)
    outer_b = (bx + ox * depth, by + oy * depth, z0)
    outer_c = (bx + ox * depth, by + oy * depth, z1)
    outer_d = (ax + ox * depth, ay + oy * depth, z1)
    inner_a = (ax, ay, z0)
    inner_b = (bx, by, z0)
    inner_c = (bx, by, z1)
    inner_d = (ax, ay, z1)
    _quad(mesh, [inner_a, inner_b, inner_c, inner_d], color)
    _quad(mesh, [outer_a, inner_a, inner_d, outer_d], reveal)
    _quad(mesh, [outer_b, outer_c, inner_c, inner_b], reveal)
    _quad(mesh, [outer_a, outer_b, inner_b, inner_a], reveal)
    _quad(mesh, [outer_d, inner_d, inner_c, outer_c], reveal)


def _white_bays(length: float) -> list[tuple[float, float]]:
    if length < 2.5:
        return []
    count = max(1, round(length / 3.3))
    pitch = length / count
    opening = min(2.45, pitch * PANEL_BAY_SHARE)
    if opening < 1.15:
        return []
    bays = []
    for index in range(count):
        center = (index + 0.5) * pitch
        bays.append((center - opening * 0.5, center + opening * 0.5))
    return bays


def _street_door_bays(bays: list[tuple[float, float]]) -> set[int]:
    """Один вход на десяток белых полос: так читается длинный фасад на снимках."""
    count = len(bays)
    if count < 8:
        return set()
    groups = max(2, round(count / 11))
    chosen: set[int] = set()
    for group in range(groups):
        index = round((group + 0.5) * count / groups)
        chosen.add(min(count - 2, max(1, index)))
    return chosen


def _span(
    mesh: Mesh,
    x1: float,
    y1: float,
    x2: float,
    y2: float,
    t0: float,
    t1: float,
    z0: float,
    z1: float,
    color,
) -> None:
    if t1 - t0 < 1e-4 or z1 - z0 < 0.02:
        return
    ax = x1 + (x2 - x1) * t0
    ay = y1 + (y2 - y1) * t0
    bx = x1 + (x2 - x1) * t1
    by = y1 + (y2 - y1) * t1
    if math.hypot(bx - ax, by - ay) < 0.04:
        return
    _quad(mesh, [(ax, ay, z0), (bx, by, z0), (bx, by, z1), (ax, ay, z1)], color)


def _boxes_along(x1: float, y1: float, x2: float, y2: float, z0: float, z1: float):
    dx = x2 - x1
    dy = y2 - y1
    length = math.hypot(dx, dy)
    if length < 0.05:
        return []
    if abs(dx) < 0.05 or abs(dy) < 0.05:
        return [_thick_box(x1, y1, x2, y2, z0, z1)]
    steps = max(1, math.ceil(length / WALL_STEP))
    boxes = []
    for step in range(steps):
        t0 = step / steps
        t1 = (step + 1) / steps
        boxes.append(
            _thick_box(
                x1 + dx * t0,
                y1 + dy * t0,
                x1 + dx * t1,
                y1 + dy * t1,
                z0,
                z1,
            )
        )
    return boxes


def _extent(points) -> tuple[float, float, float, float, float, float]:
    xs = [point[0] for point in points]
    ys = [point[1] for point in points]
    zs = [point[2] for point in points]
    return (min(xs), min(ys), min(zs), max(xs), max(ys), max(zs))


def _same_extent(left, right, tol: float = 0.01) -> bool:
    return all(abs(a - b) <= tol for a, b in zip(left, right))


def _on_edge(edge, point, limit: float, inner: bool) -> bool:
    (x1, y1), (x2, y2) = edge
    dx, dy = x2 - x1, y2 - y1
    length2 = dx * dx + dy * dy
    if length2 < 1e-8:
        return False
    t = ((point[0] - x1) * dx + (point[1] - y1) * dy) / length2
    if inner:
        if t < 0.08 or t > 0.92:
            return False
    elif t < -0.02 or t > 1.02:
        return False
    px = x1 + dx * t
    py = y1 + dy * t
    return math.hypot(point[0] - px, point[1] - py) <= limit


def _porch_clusters(roles: list[str | None]) -> list[list[int]]:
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


def _along_t(start: tuple[float, float], end: tuple[float, float], point: tuple[float, float]) -> float:
    dx = end[0] - start[0]
    dy = end[1] - start[1]
    length2 = dx * dx + dy * dy
    if length2 < 1e-8:
        return 0.0
    return ((point[0] - start[0]) * dx + (point[1] - start[1]) * dy) / length2


def _check_panel_doors(ring, mesh: Mesh) -> None:
    """Дверь посередине каждого выступа. Ровный фасад и глухой торец без дверей."""
    roles = _panel_roles(ring, _long_axis(ring))
    edges = list(zip(ring, ring[1:] + ring[:1]))
    blank = []
    long = []
    for edge, role in zip(edges, roles):
        length = math.hypot(edge[1][0] - edge[0][0], edge[1][1] - edge[0][1])
        if role == "blank":
            blank.append(edge)
        elif role == "facade" and length >= 40.0:
            long.append(edge)
    clusters = _porch_clusters(roles)
    if len(blank) != 1 or len(long) != 1 or len(clusters) < 4:
        raise RuntimeError("у панели не один глухой торец, не один ровный фасад или нет выступов")
    if sum(color == PANEL_DOOR for color in mesh.colors) != 16 * len(clusters):
        raise RuntimeError("не на каждом выступе пара створок")
    doors = [pos for pos, color in zip(mesh.positions, mesh.colors) if color == PANEL_DOOR]
    windows = [pos for pos, color in zip(mesh.positions, mesh.colors) if color == PANEL_WINDOW]
    if not doors or any(_on_edge(long[0], pos, 0.5, False) for pos in doors):
        raise RuntimeError("двери остались на ровном фасаде")
    for cluster in clusters:
        span_start = edges[cluster[0]][0]
        span_end = edges[cluster[-1]][1]
        points = [pos for pos in doors if any(_on_edge(edges[index], pos, 0.6, False) for index in cluster)]
        if len(points) < 16:
            raise RuntimeError("на выступе нет двери")
        center = (
            sum(point[0] for point in points) / len(points),
            sum(point[1] for point in points) / len(points),
        )
        if not 0.32 <= _along_t(span_start, span_end, center) <= 0.68:
            raise RuntimeError("дверь не посередине выступа")
    if any(_on_edge(blank[0], pos, 0.6, True) for pos in doors):
        raise RuntimeError("глухой торец получил дверь")
    end_windows = [pos for pos in windows if _on_edge(blank[0], pos, 0.8, True)]
    if len(end_windows) < 8 * PANEL_LEVELS:
        raise RuntimeError("на глухом торце нет столбика окон")
    end_center = (
        sum(pos[0] for pos in end_windows) / len(end_windows),
        sum(pos[1] for pos in end_windows) / len(end_windows),
    )
    if not 0.42 <= _along_t(blank[0][0], blank[0][1], end_center) <= 0.58:
        raise RuntimeError("окна торца не посередине")
    if not _has_five_window_rows(mesh):
        raise RuntimeError("на фасаде не пять рядов окон")


def _grass_rgba(size: int = 128) -> bytes:
    """Пятна и травинки. Не снимок с карты."""
    data = bytearray(size * size * 4)
    for y in range(size):
        for x in range(size):
            speck = (x * 17 + y * 47) ^ ((x * y) >> 1)
            blade = (x * 3 + y) % 5 == 0 or (x + y * 2) % 11 == 0
            red = 58 + (speck & 31)
            green = 108 + ((speck >> 3) & 47)
            blue = 42 + ((speck >> 6) & 15)
            if blade:
                red = max(0, red - 14)
                green = min(255, green + 36)
                blue = max(0, blue - 8)
            if (x // 9 + y // 13) & 1:
                green = max(0, green - 10)
            index = (y * size + x) * 4
            data[index] = red
            data[index + 1] = green
            data[index + 2] = blue
            data[index + 3] = 255
    return bytes(data)


def _solid_rgba(width: int, height: int, color: tuple[int, int, int], kind: str = "") -> bytes:
    red, green, blue = color
    data = bytearray()
    for y in range(height):
        for x in range(width):
            shift = 0
            if kind == "panel" and x % 16 in (0, 1):
                shift = -16
            elif kind == "blank" and y % 32 == 0:
                shift = -10
            data += bytes(
                (
                    max(0, min(255, red + shift)),
                    max(0, min(255, green + shift)),
                    max(0, min(255, blue + shift)),
                    255,
                )
            )
    return bytes(data)


def _green_tile_rgba() -> tuple[int, int, bytes]:
    """Старая тёмно-зелёная плитка с тёмным швом. Оставляем в TXD как b0048_tile."""
    size = 256
    cell = 8
    buf = bytearray(size * size * 4)
    for y in range(size):
        iy = y % cell
        cy = y // cell
        for x in range(size):
            ix = x % cell
            cx = x // cell
            shift = ((cx * 5 + cy * 3) % 7) - 3
            if ix == 0 or iy == 0:
                red, green, blue = 14, 26, 18
            else:
                red = 36 + shift
                green = 74 + shift * 2
                blue = 46 + shift
                if ix == 1 or iy == 1:
                    red -= 6
                    green -= 8
                    blue -= 4
            index = (y * size + x) * 4
            buf[index] = max(0, min(255, red))
            buf[index + 1] = max(0, min(255, green))
            buf[index + 2] = max(0, min(255, blue))
            buf[index + 3] = 255
    return size, size, bytes(buf)


def _mosaic_cell_hash(cx: int, cy: int) -> int:
    """Перемешивание без мелкой периодичности по сетке клеток."""
    value = (cx * 374761393 + cy * 668265263) ^ (cx * cy * 1274126177)
    value = (value ^ (value >> 13)) * 1274126177
    return value & 0xFFFFFFFF


def _mosaic_rgba(kind: str, *, missing: bool = False) -> tuple[int, int, bytes]:
    """Мозаика: клетка всегда 8px (≈6 см при шаге UV). Без missing — 128×128.

    missing=True — карта 512×512 (64×64 клетки), ~0.5% пропусков, UV 4 м без мелкого повтора.
    """
    cell = 8
    if missing:
        size = 512
        miss_per_mille = 5
    else:
        size = 128
        miss_per_mille = 0
    # Зелёный шов ~210. У серой полосы шов ниже, темнее плитки.
    seam = (210, 211, 208)
    mortar = (170, 168, 160)
    buf = bytearray(size * size * 4)
    for y in range(size):
        iy = y % cell
        cy = y // cell
        for x in range(size):
            ix = x % cell
            cx = x // cell
            if ix == 0 or iy == 0:
                # У серой плитки шов темнее, иначе сетка на светлой полосе пропадает.
                red, green, blue = seam if kind == "green" else (88, 90, 86)
            elif kind == "green":
                if miss_per_mille and _mosaic_cell_hash(cx, cy) % 1000 < miss_per_mille:
                    red, green, blue = mortar
                else:
                    # Ещё темнее: база ~ (55, 82, 52), вариация в тёмную, не шалфей.
                    shift = (_mosaic_cell_hash(cx, cy) % 11) - 7
                    red = max(48, min(60, 55 + shift))
                    green = max(72, min(88, 82 + shift))
                    blue = max(46, min(58, 52 + shift // 2))
            else:
                # Средне-серая керамика ~118. Тон 160+ на панели читается белым.
                shift = ((cx * 13 + cy * 29) ^ (cy * 5 + cx)) % 11 - 5
                red = max(108, min(128, 118 + shift))
                green = max(110, min(130, 120 + shift))
                blue = max(106, min(126, 116 + shift // 2))
            index = (y * size + x) * 4
            buf[index] = max(0, min(255, red))
            buf[index + 1] = max(0, min(255, green))
            buf[index + 2] = max(0, min(255, blue))
            buf[index + 3] = 255
    return size, size, bytes(buf)


def write_mosaic_picks() -> None:
    """Превью mosaic-green.png / mosaic-white.png в picks."""
    from PIL import Image

    PICKS.mkdir(parents=True, exist_ok=True)
    for file_name, kind in (("mosaic-green.png", "green"), ("mosaic-white.png", "white")):
        width, height, rgba = _mosaic_rgba(kind)
        Image.frombytes("RGBA", (width, height), rgba).save(PICKS / file_name)


def _pick_rgba(name: str, size: tuple[int, int] | None = None, *, gain: float = 1.0) -> tuple[int, int, bytes]:
    """PNG из picks → RGBA. size — необязательный ресайз под проём.

    gain меньше 1 затемняет пиксели при упаковке и не пишет исходный PNG.
    """
    from PIL import Image

    image = Image.open(PICKS / name).convert("RGBA")
    if size is not None and image.size != size:
        image = image.resize(size, Image.Resampling.LANCZOS)
    # TXD RASTER_888 без альфы: полупрозрачные пиксели после roundtrip ломают merge_txd.
    pixels = bytearray()
    scale = gain != 1.0
    for red, green, blue, _alpha in image.getdata():
        if scale:
            red = max(0, min(255, int(round(red * gain))))
            green = max(0, min(255, int(round(green * gain))))
            blue = max(0, min(255, int(round(blue * gain))))
        pixels.extend((red, green, blue, 255))
    width, height = image.size
    return width, height, bytes(pixels)


def ensure_panel_textures(path: Path) -> None:
    """Дописать картинки Хесина 21. Старые текстуры и их пиксели не менять."""
    from morozovka.panel_glass import double_rgba, triple_rgba

    write_mosaic_picks()
    size = 64
    extra = [
        (TEX_PANEL, size, size, _solid_rgba(size, size, (68, 92, 66), "panel")),
        (TEX_PANEL_WHITE, size, size, _solid_rgba(size, size, (232, 234, 228))),
        # Сплошная зелень торцов — тон как у мозаики g7, без сетки квадратиков.
        (TEX_PANEL_BLANK, size, size, _solid_rgba(size, size, (55, 82, 52), "blank")),
        (TEX_PANEL_SEAM, size, size, _solid_rgba(size, size, (30, 50, 36))),
        (TEX_PANEL_DOOR, size, size, _solid_rgba(size, size, (72, 52, 42))),
        (TEX_PANEL_PLINTH, size, size, _solid_rgba(size, size, (54, 58, 50))),
        (TEX_PANEL_ENDWIN, size, size, _solid_rgba(size, size, (186, 206, 214))),
        (TEX_WIN3, *triple_rgba()),
        (TEX_WIN2, *double_rgba()),
        (TEX_PANEL_TILE, *_green_tile_rgba()),
        (TEX_GRILLE, *grille_rgba()),
        (TEX_BASE, size, size, _solid_rgba(size, size, (188, 186, 178))),
        (TEX_LAMP, 32, 32, _solid_rgba(32, 32, (190, 192, 196))),
        # Новые имена поверх занятых заглушек: дверь GTA, окна с апрува.
        (TEX_PANEL_DOOR_GTA, *_pick_rgba("approve-door-gta.png")),
        (TEX_AC_A, *_pick_rgba("approve-ac-a.png", (128, 128))),
        (TEX_AC_C, *_pick_rgba("approve-ac-c.png", (128, 128))),
        (TEX_WIN3B, *_pick_rgba("approve-win1-crop.png")),
        # 256×140 ≈ проём лестницы 1.2×1.4 м; исходник шире — сжимаем по ширине.
        (TEX_WIN2B, *_pick_rgba("approve-win2-stair.png", (256, 140))),
        # Старые mosaic остаются. g7 — зелень с редкими дырками, w5 — серая полоса, оба в replace.
        (TEX_MOSAIC_G, *_pick_rgba("mosaic-green.png")),
        (TEX_MOSAIC_W, *_pick_rgba("mosaic-white.png")),
        (TEX_MOSAIC_G5, *_mosaic_rgba("green")),
        (TEX_MOSAIC_W5, *_mosaic_rgba("white")),
        (TEX_MOSAIC_G6, *_mosaic_rgba("green")),
        (TEX_MOSAIC_G7, *_mosaic_rgba("green", missing=True)),
        # Одна запись на имя в replace: stub+pick в одном extra ломает verify размера.
        (TEX_PIPE, *_pick_rgba("approve-pipe.png")),
        # Цоколь и ступени: base-4 светлый, ×0.62 при упаковке. PNG в picks не затираем.
        (TEX_BASE4, *_pick_rgba("base-4.png", gain=0.62)),
        (TEX_CANOPY, *_pick_rgba("canopy-3.png")),
        (TEX_BED, 128, 128, _grass_rgba(128)),
    ]
    path.write_bytes(
        merge_txd(
            path.read_bytes(),
            extra,
            replace={
                TEX_PIPE,
                TEX_CANOPY,
                TEX_MOSAIC_G7,
                TEX_MOSAIC_W5,
                TEX_BASE4,
                TEX_PANEL_BLANK,
                TEX_AC_A,
                TEX_AC_C,
                TEX_BED,
            },
        )
    )


def refresh_panel_dff(root: Path = ROOT) -> dict:
    """Только b0048.dff. Карту, COL, TXD и остальные дома не переписывает."""
    site = load_site(root)
    town = json.loads((root / "data" / "town.json").read_text(encoding="utf-8"))
    source = next((item for item in town["buildings"] if item.get("osm_id") == PANEL_OSM_ID), None)
    if source is None:
        raise SystemExit(f"в снимке нет здания {PANEL_OSM_ID}")
    lat0 = float(site["lat0"])
    lon0 = float(site["lon0"])
    resource = root / "mta" / "resources" / "morozovka"
    models = resource / "models" / "buildings"
    map_path = resource / "maps" / "buildings.map"
    txd_path = models / "shared.txd"
    dff_path = models / "b0048.dff"
    col_path = models / "b0048.col"
    other = models / "b0001.dff"
    world = [to_local(float(lat), float(lon), lat0, lon0) for lat, lon in source["ring"]]
    ring = _clean_ring(world)
    ox = round(sum(point[0] for point in ring) / len(ring), 4)
    oy = round(sum(point[1] for point in ring) / len(ring), 4)
    local = [(point[0] - ox, point[1] - oy) for point in ring]
    mesh, _boxes, _textures = _panel_mesh(local, detailed=True)
    _check_panel_doors(local, mesh)
    previous = Dff.from_bytes(dff_path.read_bytes())
    old_extent = _extent(previous.geometries[0].vertices)
    new_extent = _extent(mesh.positions)
    expected_top = PANEL_LEVELS * PANEL_STOREY + PANEL_PARAPET
    if abs(new_extent[2]) > 0.02 or abs(new_extent[5] - expected_top) > 0.02:
        raise RuntimeError("b0048.dff: высота сдвинулась")
    if any(abs(old_extent[index] - new_extent[index]) > 2.8 for index in (0, 1, 3, 4)):
        raise RuntimeError("b0048.dff: след дома сдвинулся")
    dff_bytes = _write_plain_dff(dff_path.stem, mesh, "apartments", panel=True)

    def _commit(txd_snapshot: bytes) -> None:
        map_before = map_path.read_bytes()
        col_before = col_path.read_bytes()
        other_before = other.read_bytes()
        _atomic_bytes(dff_path, dff_bytes)
        if map_path.read_bytes() != map_before:
            raise RuntimeError("buildings.map изменился")
        if txd_path.read_bytes() != txd_snapshot:
            raise RuntimeError("shared.txd изменился")
        if col_path.read_bytes() != col_before:
            raise RuntimeError("b0048.col изменился")
        if other.read_bytes() != other_before:
            raise RuntimeError("b0001.dff изменился")

    lock = _hold_dff_lock(dff_path.parent)
    try:
        ensure_panel_textures(txd_path)
        txd_before = txd_path.read_bytes()
        try:
            _commit(txd_before)
        except RuntimeError as exc:
            if "shared.txd изменился" not in str(exc):
                raise
            # Параллельная запись в TXD: ensure снова, снимок после ensure, один retry.
            ensure_panel_textures(txd_path)
            _commit(txd_path.read_bytes())
    finally:
        lock.unlink(missing_ok=True)

    _check_painted_dff(dff_path, TEX_MOSAIC_G7, TEX_ROOF, glass=True, panel=True)
    names = {material.texture_name for material in Dff.from_bytes(dff_path.read_bytes()).geometries[0].materials}
    missing = [
        name
        for name in (
            TEX_MOSAIC_G7,
            TEX_MOSAIC_W5,
            TEX_PANEL_DOOR_GTA,
            TEX_GRILLE,
            TEX_WIN3B,
            TEX_WIN2B,
            TEX_PIPE,
            TEX_BASE4,
            TEX_CANOPY,
        )
        if name not in names
    ]
    if TEX_WALL in names or missing:
        raise RuntimeError(f"b0048.dff: стена не разобрана, нет {missing}")
    print(
        f"b0048.dff мозаика {TEX_MOSAIC_G7}/{TEX_MOSAIC_W5}, труба {TEX_PIPE}, "
        f"цоколь {TEX_BASE4}, козырёк {TEX_CANOPY}, "
        f"дверь {TEX_PANEL_DOOR_GTA}, окна {TEX_WIN3B}/{TEX_WIN2B}"
    )
    return {
        "file": dff_path.name,
        "wall": TEX_MOSAIC_G7,
        "white": TEX_MOSAIC_W5,
        "pipe": TEX_PIPE,
        "plinth": TEX_BASE4,
        "canopy": TEX_CANOPY,
    }


# Труба в b0048.dff (add_yellow_pipe). Объекты 3675 больше не ставим — иначе дубль в игре.
PIPE_MODEL = 3675
# CE_apartStairs: нативный габарит ~43×10×4.7 м — жмём под площадку ~2.2 м.
STAIR_MODEL = 13450
STAIR_NATIVE_X = 43.341
STAIR_NATIVE_Y = 9.963
STAIR_NATIVE_Z_MIN = -2.343
STAIR_WIDTH_M = 2.5
# bulkheadlight ~0.21×0.36×0.60 м — scale 1 уже в бюджете 0.2–0.6 м.
LAMP_MODEL = 3785
LAMP_SCALE = 1.0
LAMP_NATIVE_Z_MAX = 0.302
# Под плитой козырька (panel_porch._CANOPY_Z / _CANOPY_DEPTH).
LAMP_CANOPY_Z = 2.95
LAMP_OUT = 1.05
def write_panel_pipe_props(root: Path = ROOT) -> dict:
    """Очистить props.map: газовая труба Хесина 21 живёт в меше b0048, не в 3675."""
    resource = root / "mta" / "resources" / "morozovka"
    path = resource / "maps" / "props.map"
    path.write_text('<map edf:definitions="editor_main">\n</map>\n', encoding="utf-8")
    print("props.map: сегменты 3675 убраны, труба в b0048.dff")
    return {"file": "props.map", "pipes": 0, "model": PIPE_MODEL}


def _panel_entrance_locals(ring: list[tuple[float, float]]) -> list[dict]:
    """Центры подъездов в локали дома: ступени и лампа под козырьком."""
    roles = _panel_roles(ring, _long_axis(ring))
    outward = _outward_normals(ring)
    edges = list(zip(ring, ring[1:] + ring[:1]))
    spots: list[dict] = []
    for cluster in _porch_clusters(roles):
        x1, y1 = edges[cluster[0]][0]
        x2, y2 = edges[cluster[-1]][1]
        length = math.hypot(x2 - x1, y2 - y1)
        if length < 1e-4:
            continue
        ax, ay = (x2 - x1) / length, (y2 - y1) / length
        ox, oy = outward[cluster[0]]
        bays = _white_bays(length)
        if not bays:
            continue
        start, end = bays[len(bays) // 2]
        mid = (start + end) * 0.5
        bay_start = max(0.0, mid - PANEL_COLUMN_HALF)
        bay_end = min(length, mid + PANEL_COLUMN_HALF)
        center = (bay_start + bay_end) * 0.5
        wall_x = x1 + ax * center
        wall_y = y1 + ay * center
        stair_scale = STAIR_WIDTH_M / STAIR_NATIVE_X
        stair_out = stair_scale * STAIR_NATIVE_Y * 0.5
        rz = math.degrees(math.atan2(-ox, oy))
        spots.append(
            {
                "stair_x": wall_x + ox * stair_out,
                "stair_y": wall_y + oy * stair_out,
                "lamp_x": wall_x + ox * LAMP_OUT,
                "lamp_y": wall_y + oy * LAMP_OUT,
                "rz": rz,
                "stair_scale": stair_scale,
            }
        )
    return spots


def write_panel_stair_props(root: Path = ROOT) -> dict:
    """Ступени 13450, лампа 3785 и кусты садиков. Один писатель, иначе следующий затрёт клумбы."""
    site = load_site(root)
    town = json.loads((root / "data" / "town.json").read_text(encoding="utf-8"))
    source = next((item for item in town["buildings"] if item.get("osm_id") == PANEL_OSM_ID), None)
    if source is None:
        raise SystemExit(f"в снимке нет здания {PANEL_OSM_ID}")
    lat0 = float(site["lat0"])
    lon0 = float(site["lon0"])
    world = [to_local(float(lat), float(lon), lat0, lon0) for lat, lon in source["ring"]]
    ring = _clean_ring(world)
    ox = round(sum(point[0] for point in ring) / len(ring), 4)
    oy = round(sum(point[1] for point in ring) / len(ring), 4)
    local = [(point[0] - ox, point[1] - oy) for point in ring]
    spots = _panel_entrance_locals(local)
    if len(spots) < 4:
        raise RuntimeError(f"мало подъездов для ступеней: {len(spots)}")
    bushes = bed_bush_spots(local, _panel_roles(local, _long_axis(local)))
    resource = root / "mta" / "resources" / "morozovka"
    path = resource / "maps" / "props.map"
    lines = ['<map edf:definitions="editor_main">']
    for index, spot in enumerate(spots, start=1):
        stair_scale = float(spot["stair_scale"])
        stair_z = PLACEMENT_Z - stair_scale * STAIR_NATIVE_Z_MIN
        lines.append(
            "    <object "
            f'id="object (CE_apartStairs) ({index})" breakable="false" interior="0" '
            f'alpha="255" dimension="0" model="{STAIR_MODEL}" scale="{stair_scale:.6f}" '
            'doublesided="false" collisions="false" frozen="true" '
            f'posX="{ox + spot["stair_x"]:.4f}" posY="{oy + spot["stair_y"]:.4f}" posZ="{stair_z:.4f}" '
            f'rotX="0" rotY="0" rotZ="{spot["rz"]:.4f}"></object>'
        )
        lamp_z = PLACEMENT_Z + LAMP_CANOPY_Z - LAMP_SCALE * LAMP_NATIVE_Z_MAX
        lines.append(
            "    <object "
            f'id="object (bulkheadlight) ({index})" breakable="false" interior="0" '
            f'alpha="255" dimension="0" model="{LAMP_MODEL}" scale="{LAMP_SCALE:.6f}" '
            'doublesided="false" collisions="true" frozen="true" '
            f'posX="{ox + spot["lamp_x"]:.4f}" posY="{oy + spot["lamp_y"]:.4f}" posZ="{lamp_z:.4f}" '
            f'rotX="0" rotY="0" rotZ="{spot["rz"]:.4f}"></object>'
        )
    for index, bush in enumerate(bushes, start=1):
        bush_z = PLACEMENT_Z + GRASS_Z - float(bush["scale"]) * float(bush["zmin"])
        lines.append(
            "    <object "
            f'id="object ({bush["name"]}) ({index})" breakable="false" interior="0" '
            f'alpha="255" dimension="0" model="{bush["model"]}" scale="{float(bush["scale"]):.6f}" '
            'doublesided="false" collisions="true" frozen="true" '
            f'posX="{ox + bush["x"]:.4f}" posY="{oy + bush["y"]:.4f}" posZ="{bush_z:.4f}" '
            f'rotX="0" rotY="0" rotZ="{bush["rz"]:.4f}"></object>'
        )
    lines.append("</map>")
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(
        f"props.map: {len(spots)}×{STAIR_MODEL} stairs scale={spots[0]['stair_scale']:.4f}, "
        f"{len(spots)}×{LAMP_MODEL} lamps, {len(bushes)} bushes"
    )
    return {
        "file": "props.map",
        "stairs": len(spots),
        "stair_model": STAIR_MODEL,
        "stair_scale": spots[0]["stair_scale"],
        "lamps": len(spots),
        "lamp_model": LAMP_MODEL,
        "lamp_scale": LAMP_SCALE,
        "bushes": len(bushes),
        "acs": 0,
    }


def refresh_building_dffs(root: Path = ROOT) -> dict:
    """Переписать только DFF: текстуры, UV и цвет вершин. Карту, COL и TXD не трогать."""
    site = load_site(root)
    town = json.loads((root / "data" / "town.json").read_text(encoding="utf-8"))
    lat0 = float(site["lat0"])
    lon0 = float(site["lon0"])
    resource = root / "mta" / "resources" / "morozovka"
    models = resource / "models" / "buildings"
    map_path = resource / "maps" / "buildings.map"
    txd_path = models / "shared.txd"
    panel_col = models / "b0048.col"
    map_before = map_path.read_bytes()
    txd_before = txd_path.read_bytes()
    col_before = panel_col.read_bytes()
    placements = json.loads((resource / "placements" / "buildings.json").read_text(encoding="utf-8"))
    by_pos = {(round(float(item["x"]), 4), round(float(item["y"]), 4)): item for item in placements}
    written = 0
    sample_kind = "yes"
    for source in town["buildings"]:
        world = [to_local(float(lat), float(lon), lat0, lon0) for lat, lon in source["ring"]]
        ring = _clean_ring(world)
        if len(ring) < 3:
            continue
        ox = round(sum(point[0] for point in ring) / len(ring), 4)
        oy = round(sum(point[1] for point in ring) / len(ring), 4)
        local = [(point[0] - ox, point[1] - oy) for point in ring]
        panel = source.get("osm_id") == PANEL_OSM_ID
        kind = source.get("kind") or "yes"
        if panel:
            mesh, _boxes, _textures = _panel_mesh(local, detailed=True)
            _check_panel_doors(local, mesh)
        else:
            height, _source_name = height_of(source)
            color = COLORS.get(kind, COLORS["yes"])
            roof = (min(255, color[0] + 18), min(255, color[1] + 16), min(255, color[2] + 12), 255)
            mesh, boxes = _building_mesh(local, height, color, roof)
            if mesh is None or not boxes:
                raise RuntimeError(f"нет сетки у {ox}, {oy}")
        item = by_pos.get((ox, oy))
        if item is None:
            raise RuntimeError(f"нет постановки для {ox}, {oy}")
        dff_path = resource / item["file"]
        if panel and dff_path.name != "b0048.dff":
            raise RuntimeError(f"Хесина 21 не b0048, а {dff_path.name}")
        previous = Dff.from_bytes(dff_path.read_bytes())
        old_vertices = previous.geometries[0].vertices
        if panel:
            old_extent = _extent(old_vertices)
            new_extent = _extent(mesh.positions)
            if abs(old_extent[2] - new_extent[2]) > 0.02 or abs(old_extent[5] - new_extent[5]) > 0.02:
                raise RuntimeError(f"{dff_path.name}: высота сдвинулась")
            if any(abs(old_extent[index] - new_extent[index]) > 0.35 for index in (0, 1, 3, 4)):
                raise RuntimeError(f"{dff_path.name}: след дома сдвинулся")
        else:
            if len(old_vertices) != len(mesh.positions):
                raise RuntimeError(f"{dff_path.name}: число вершин разъехалось")
            if not _same_extent(_extent(old_vertices), _extent(mesh.positions)):
                raise RuntimeError(f"{dff_path.name}: габарит сдвинулся")
        _atomic_bytes(dff_path, _write_plain_dff(dff_path.stem, mesh, kind, panel=panel))
        if dff_path.name == "b0001.dff":
            sample_kind = kind
        written += 1
        if written % 250 == 0:
            print(f"dff переписано {written}")
    if map_path.read_bytes() != map_before:
        raise RuntimeError("buildings.map изменился")
    if txd_path.read_bytes() != txd_before:
        raise RuntimeError("shared.txd изменился")
    if panel_col.read_bytes() != col_before:
        raise RuntimeError("b0048.col изменился")
    sample_wall, sample_roof = _wall_and_roof(sample_kind)
    _check_painted_dff(models / "b0001.dff", sample_wall, sample_roof, glass=False)
    _check_painted_dff(models / "b0048.dff", TEX_MOSAIC_G7, TEX_ROOF, glass=True, panel=True)
    print(f"dff {written}, uv {UV_REPEAT_M:g} м, карта и txd не тронуты")
    return {"written": written, "uv_m": UV_REPEAT_M}


def _check_painted_dff(path: Path, wall: str, roof: str, glass: bool, panel: bool = False) -> None:
    geometry = Dff.from_bytes(path.read_bytes()).geometries[0]
    names = {material.texture_name for material in geometry.materials}
    allowed = {wall, roof, TEX_GLASS}
    if panel:
        allowed.update(PANEL_TEXTURES)
    if wall not in names or roof not in names or not names <= allowed:
        raise RuntimeError(f"{path.name}: текстуры {sorted(names)}")
    if panel:
        if TEX_WIN3B not in names or TEX_WIN2B not in names or TEX_GRILLE not in names:
            raise RuntimeError(f"{path.name}: нет широкого окна, лестницы или решётки")
        if TEX_PANEL_DOOR_GTA not in names:
            raise RuntimeError(f"{path.name}: нет створок двери")
    elif glass and TEX_GLASS not in names:
        raise RuntimeError(f"{path.name}: нет стекла")
    if not glass and TEX_GLASS in names:
        raise RuntimeError(f"{path.name}: стекло на доме без окон")
    if any(color != VERTEX_WHITE for color in geometry.vertex_colors):
        raise RuntimeError(f"{path.name}: вершина не белая")
    tall = [
        uv[1]
        for pos, normal, uv in zip(geometry.vertices, geometry.normals, geometry.texcoord_sets[0])
        if not _face_is_level(normal) and pos[2] > 4.0
    ]
    if not tall or max(tall) < 4.0 / UV_REPEAT_M - 0.05:
        raise RuntimeError(f"{path.name}: высокая стена не тайлится")
