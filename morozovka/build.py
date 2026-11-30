"""Сборка карты и сервера из профиля места и снимка OSM."""

from __future__ import annotations

import json
import shutil
from pathlib import Path

from rwfury.img import Img

from morozovka.gamemode import render_gamemode
from morozovka.mesh import build_layout, grass_mesh, layout_pieces
from morozovka.osm_parse import import_osm
from morozovka.rw import _sphere, write_col, write_dff, write_txd
from morozovka.scm import build_script, sanny_source

ROOT = Path(__file__).resolve().parents[1]
REQUIRED = (
    "name",
    "place",
    "lat0",
    "lon0",
    "anchor",
    "tile_m",
    "grove",
    "draw_distance",
    "stream_radius",
    "server_model_base",
    "server_base_object",
    "singleplayer_model_base",
    "model_prefix",
    "attribution",
)


def load_site(root: Path = ROOT) -> dict:
    site = json.loads((root / "data" / "site.json").read_text(encoding="utf-8"))
    missing = [key for key in REQUIRED if key not in site]
    if missing:
        raise SystemExit("в data/site.json не хватает: " + ", ".join(missing))
    prefix = str(site["model_prefix"])
    if not prefix.isascii() or not prefix.replace("_", "").isalnum() or len(prefix) > 8:
        raise SystemExit("model_prefix: до 8 латинских букв, сейчас " + prefix)
    return site


def import_town(source: Path, root: Path = ROOT) -> dict:
    destination = root / "data" / "town.json"
    town = import_osm(source, destination)
    print(
        f"снимок: зданий {len(town['buildings'])}, дорог {len(town['roads'])}, воды {len(town['water'])}"
    )
    return town


def build(root: Path = ROOT) -> dict:
    site = load_site(root)
    town_path = root / "data" / "town.json"
    if not town_path.exists():
        raise SystemExit("нет data/town.json, сначала: python3 -m morozovka import <файл.osm>")
    town = json.loads(town_path.read_text(encoding="utf-8"))
    layout = build_layout(town, site)
    prefix = site["model_prefix"]
    anchor = site["anchor"]
    ground = float(anchor[2])
    single_base = int(site["singleplayer_model_base"])
    server_base = int(site["server_model_base"])

    models = root / "server" / "models"
    if models.exists():
        for old in models.glob(f"{prefix}_*.dff"):
            old.unlink()
    models.mkdir(parents=True, exist_ok=True)
    txd_name = f"{prefix}tex.txd"
    txd = write_txd(f"{prefix}_white")
    (models / txd_name).write_bytes(txd)

    img_entries = {txd_name: txd}
    combined = bytearray()
    ide = ["objs"]
    ipl = ["inst"]
    tile_m = float(site["tile_m"])
    pieces = layout_pieces(layout, tile_m)
    half = pieces["cell_m"] * 0.5
    grass = grass_mesh(half)
    grass_boxes = [(-half, -half, -1.0, half, half, 0.0)]
    models_out = []

    def store(index: int, mesh, boxes) -> int:
        model_name = f"{prefix}_{index:04d}"
        collision = write_col(model_name, 0, boxes)
        dff = write_dff(model_name, mesh, collision, f"{prefix}_white")
        (models / f"{model_name}.dff").write_bytes(dff)
        img_entries[f"{model_name}.dff"] = dff
        combined_col = write_col(model_name, single_base + index, boxes)
        combined.extend(combined_col)
        ide.append(f"{single_base + index}, {model_name}, {prefix}tex, {int(site['draw_distance'])}, 0")
        server_model = server_base - index
        models_out.append({"id": server_model, "file": f"{model_name}.dff", "single": single_base + index, "name": model_name})
        return server_model

    grass_model = store(0, grass, grass_boxes)
    widest = 0.0
    for index, piece in enumerate(pieces["uniques"], start=1):
        piece["model"] = store(index, piece["mesh"], piece["boxes"])
        piece["single"] = single_base + index
        widest = max(widest, _sphere(piece["mesh"].positions)[3])
        ipl.append(
            f"{piece['single']}, {prefix}_{index:04d}, 0, {piece['x']:.4f}, {piece['y']:.4f}, {ground:.4f}, 0, 0, 0, 1, -1"
        )
    for tile in layout["tiles"]:
        tile["server_model"] = grass_model
        tile["single_model"] = single_base
        for row in range(pieces["cells_n"]):
            for col in range(pieces["cells_n"]):
                ix = tile["ix"] * pieces["cells_n"] + col
                iy = tile["iy"] * pieces["cells_n"] + row
                x = (ix + 0.5) * pieces["cell_m"]
                y = (iy + 0.5) * pieces["cell_m"]
                ipl.append(
                    f"{single_base}, {prefix}_0000, 0, {x:.4f}, {y:.4f}, {ground:.4f}, 0, 0, 0, 1, -1"
                )
    grass_radius = _sphere(grass.positions)[3]
    print(
        f"клеток {len(layout['tiles']) * pieces['cells_n'] ** 2}, моделей дорог и домов {len(pieces['uniques'])}, "
        f"сфера травы {grass_radius:.1f}, сфера кусков до {widest:.1f}"
    )
    pieces["grass_model"] = grass_model
    pieces["models"] = models_out
    ide.append("end")
    ipl.append("end")
    img_entries[f"{prefix}.col"] = bytes(combined)

    (root / "server" / "gamemodes").mkdir(parents=True, exist_ok=True)
    (root / "server" / "gamemodes" / "morozovka.pwn").write_text(
        render_gamemode(site, layout, pieces), encoding="utf-8"
    )
    (root / "server" / "config.json").write_text(
        json.dumps(server_config(site), ensure_ascii=False, indent=4) + "\n", encoding="utf-8"
    )

    catalog = catalog_of(site, layout)
    (root / "data" / "catalog.json").write_text(
        json.dumps(catalog, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    (root / "reference").mkdir(parents=True, exist_ok=True)
    (root / "reference" / "plan.svg").write_text(plan_svg(layout), encoding="utf-8")

    dist = root / "dist" / site["name"]
    if dist.exists():
        shutil.rmtree(dist)
    maps = dist / "data" / "maps" / "morozovka"
    maps.mkdir(parents=True)
    (maps / "morozovka.ide").write_text("\n".join(ide) + "\n", encoding="utf-8")
    (maps / "morozovka.ipl").write_text("\n".join(ipl) + "\n", encoding="utf-8")
    Img.create_v2(img_entries, str(maps / "morozovka.img"))
    (dist / "gta.dat").write_text(
        "\n".join(
            [
                "IDE data/maps/morozovka/morozovka.ide",
                "IPL data/maps/morozovka/morozovka.ipl",
                "IMG data/maps/morozovka/morozovka.img",
                "",
            ]
        ),
        encoding="utf-8",
    )
    script = build_script(layout["spawn"], ground)
    (root / "cleo").mkdir(parents=True, exist_ok=True)
    (root / "cleo" / "morozovka.cs").write_bytes(script)
    (root / "cleo" / "morozovka.txt").write_text(
        sanny_source(layout["spawn"], ground, site["name"]), encoding="utf-8"
    )
    (dist / "cleo").mkdir(parents=True, exist_ok=True)
    (dist / "cleo" / "morozovka.cs").write_bytes(script)

    defaults = sum(1 for item in layout["buildings"] if item["height_source"] == "default")
    print(f"плиток {len(layout['tiles'])}, зданий {len(layout['buildings'])}, высот по типу {defaults}")
    warn_photos(root, layout)
    return catalog


def warn_photos(root: Path, layout: dict) -> None:
    path = root / "data" / "photos.json"
    if not path.exists():
        return
    photos = json.loads(path.read_text(encoding="utf-8"))
    known = {item["id"] for item in layout["buildings"]}
    for item in photos.get("items", []):
        if item.get("id") not in known:
            print(f"кадр {item.get('photo', '')} ссылается на неизвестный номер {item.get('id')}")


def catalog_of(site: dict, layout: dict) -> dict:
    by_source = {"tag": 0, "levels": 0, "default": 0}
    buildings = []
    for item in layout["buildings"]:
        by_source[item["height_source"]] = by_source.get(item["height_source"], 0) + 1
        buildings.append(
            {
                "id": item["id"],
                "kind": item["kind"],
                "label": item["label"],
                "name": item["name"],
                "street": item["street"],
                "number": item["number"],
                "height": item["height"],
                "height_source": item["height_source"],
                "x": item["x"],
                "y": item["y"],
            }
        )
    return {
        "name": site["name"],
        "place": site["place"],
        "attribution": site["attribution"],
        "heights": by_source,
        "spawn": layout["spawn"],
        "streets": layout["streets"],
        "tiles": [
            {
                "name": tile["name"],
                "cx": round(tile["cx"], 2),
                "cy": round(tile["cy"], 2),
                "server_model": tile["server_model"],
                "single_model": tile["single_model"],
            }
            for tile in layout["tiles"]
        ],
        "buildings": buildings,
    }


def server_config(site: dict) -> dict:
    return {
        "announce": False,
        "artwork": {
            "cdn": "",
            "enable": True,
            "models_path": "models",
            "port": 7777,
            "web_server_bind": "",
        },
        "chat_input_filter": True,
        "enable_query": True,
        "game": {
            "allow_interior_weapons": True,
            "chat_radius": 200.0,
            "death_drop_amount": 0,
            "gravity": 0.008,
            "map": site["place"],
            "mode": site["name"],
            "nametag_draw_radius": 70.0,
            "player_marker_mode": 1,
            "time": 10,
            "use_chat_radius": False,
            "use_entry_exit_markers": True,
            "use_nametags": True,
            "use_player_ped_anims": True,
            "use_zone_names": False,
            "vehicle_respawn_time": 10000,
            "weather": 1,
        },
        "logging": {"enable": True, "file": "log.txt", "log_chat": True, "use_timestamp": True},
        "max_players": 32,
        "name": site["name"],
        "network": {
            "allow_037_clients": True,
            "bind": "",
            "port": 7777,
            "stream_radius": float(site["stream_radius"]),
            "stream_rate": 1000,
        },
        "password": "",
        "pawn": {"legacy_plugins": [], "main_scripts": ["morozovka"], "side_scripts": []},
        "rcon": {"allow_teleport": False, "enable": False, "password": "morozovka-off"},
        "sleep": 5.0,
        "use_dyn_ticks": True,
    }


def plan_svg(layout: dict) -> str:
    xs = [item["x"] for item in layout["buildings"]] or [0]
    ys = [item["y"] for item in layout["buildings"]] or [0]
    min_x, max_x = min(xs) - 40, max(xs) + 40
    min_y, max_y = min(ys) - 40, max(ys) + 40
    width = max_x - min_x
    height = max_y - min_y
    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width:.1f} {height:.1f}">',
        '<rect width="100%" height="100%" fill="#d5d0c4"/>',
    ]
    for road in layout["roads"]:
        points = " ".join(f"{x - min_x:.1f},{max_y - y:.1f}" for x, y in road["points"])
        parts.append(f'<polyline points="{points}" fill="none" stroke="#6e6e6a" stroke-width="{road["width"]:.1f}"/>')
    for building in layout["buildings"]:
        points = " ".join(f"{x - min_x:.1f},{max_y - y:.1f}" for x, y in building["ring"])
        parts.append(f'<polygon points="{points}" fill="#c3b7a4" stroke="#8d8272" stroke-width="0.6"/>')
    spawn = layout["spawn"]
    parts.append(
        f'<circle cx="{spawn["x"] - min_x:.1f}" cy="{max_y - spawn["y"]:.1f}" r="8" fill="#c4552a"/>'
    )
    parts.append("</svg>")
    return "\n".join(parts) + "\n"


def mark(building_id: str, note: str, photo: str, root: Path = ROOT) -> None:
    catalog_path = root / "data" / "catalog.json"
    if catalog_path.exists():
        catalog = json.loads(catalog_path.read_text(encoding="utf-8"))
        known = {item["id"] for item in catalog["buildings"]}
        if building_id not in known:
            raise SystemExit(f"номера {building_id} нет в каталоге")
    path = root / "data" / "photos.json"
    photos = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {"items": []}
    photos.setdefault("items", []).append({"id": building_id, "note": note, "photo": photo})
    path.write_text(json.dumps(photos, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"кадр записан к {building_id}")


def nearest(lat: float, lon: float, root: Path = ROOT) -> None:
    site = load_site(root)
    catalog = json.loads((root / "data" / "catalog.json").read_text(encoding="utf-8"))
    from morozovka.geo import to_local
    import math

    x, y = to_local(lat, lon, site["lat0"], site["lon0"])
    best = None
    best_distance = 1e18
    for item in catalog["buildings"]:
        distance = math.hypot(item["x"] - x, item["y"] - y)
        if distance < best_distance:
            best = item
            best_distance = distance
    if best is None:
        raise SystemExit("в каталоге нет зданий")
    print(f"{best['id']}  {best['label']}  {best['street']}  {best_distance:.0f} м  высота {best['height_source']}")
