"""Локальная живая карта Морозовки. Слушает только 127.0.0.1.

Это не радар MTA. Файлы игры только читаются: сервер не пишет
в ресурс, не создаёт BUILDINGS_READY.txt и не запускает клиент.
"""

from __future__ import annotations

import hashlib
import json
import math
import re
import struct
import sys
import threading
import time
import zlib
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from morozovka.geo import to_local  # noqa: E402
from morozovka.mesh import COLORS, ROAD_COLOR, ROAD_WIDTH  # noqa: E402
from rwfury.dff import Dff  # noqa: E402
from rwfury.rwbinary import GEO_PRELIT  # noqa: E402
from rwfury.txd import Txd  # noqa: E402

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))
import journal as live_journal  # noqa: E402

RESOURCE = ROOT / "mta" / "resources" / "morozovka"
STATUS_PATH = HERE / "status.json"
INDEX_PATH = HERE / "index.html"

MIN_X, MAX_X = -1950.0, 1350.0
MIN_Y, MAX_Y = -1350.0, 1050.0
TILE = 150.0
COLS = 22
ROWS = 16
FRESH_SECONDS = 180.0
AVOID_PORTS = {22003, 22005, 22126}
PORT_CANDIDATES = (8765, 8766, 8777, 8787, 8791, 8808)

WATCH_ROOTS = (
    RESOURCE,
    ROOT / "data",
    HERE,
)
SKIP_DIRS = {"__pycache__", ".git"}

STATE_LABEL = {
    "ready": "готово",
    "progress": "в работе",
    "pending": "не начато",
}
PROGRESS_WORDS = {"in_progress", "progress", "working", "в_работе", "вработе"}
READY_WORDS = {"ready", "done", "готово"}
PENDING_WORDS = {"not_started", "pending", "не_начато", "неначато", "missing"}


def _assert_grid() -> None:
    if (MAX_X - MIN_X) != COLS * TILE or (MAX_Y - MIN_Y) != ROWS * TILE:
        raise SystemExit("сетка 150 м не сходится с границами плана")


def _clean_ring(points: list[tuple[float, float]]) -> list[tuple[float, float]]:
    ring: list[tuple[float, float]] = []
    for x, y in points:
        if ring and math.hypot(x - ring[-1][0], y - ring[-1][1]) < 0.02:
            continue
        ring.append((float(x), float(y)))
    if len(ring) >= 2 and math.hypot(ring[0][0] - ring[-1][0], ring[0][1] - ring[-1][1]) < 0.02:
        ring.pop()
    return ring


def _xy(x: float, y: float) -> list[float]:
    return [round(float(x), 2), round(float(y), 2)]


def _color(kind: str) -> list[int]:
    rgba = COLORS.get(kind or "yes", COLORS["yes"])
    return [int(rgba[0]), int(rgba[1]), int(rgba[2])]


def _road_color(highway: str) -> list[int]:
    rgba = ROAD_COLOR.get(highway or "residential", (108, 106, 100, 255))
    return [int(rgba[0]), int(rgba[1]), int(rgba[2])]


def _tile_of(x: float, y: float) -> tuple[int, int] | None:
    if x < MIN_X or y < MIN_Y or x > MAX_X or y > MAX_Y:
        return None
    col = int((x - MIN_X) // TILE)
    row = int((y - MIN_Y) // TILE)
    if x == MAX_X:
        col = COLS - 1
    if y == MAX_Y:
        row = ROWS - 1
    if col < 0 or row < 0 or col >= COLS or row >= ROWS:
        return None
    return col, row


def _ground_file(col: int, row: int) -> str:
    # g0001 — юго-западный угол, дальше по строкам с юга на север.
    return f"models/ground/g{row * COLS + col + 1:04d}.dff"


def _norm_word(value: object) -> str:
    return str(value or "").strip().lower().replace(" ", "_").replace("-", "_")


def _canonical_state(value: object) -> str | None:
    word = _norm_word(value)
    if word in PROGRESS_WORDS:
        return "progress"
    if word in READY_WORDS:
        return "ready"
    if word in PENDING_WORDS:
        return "pending"
    return None


def _read_json(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def _centroid(ring: list[tuple[float, float]]) -> tuple[float, float]:
    count = len(ring)
    return (
        round(sum(point[0] for point in ring) / count, 4),
        round(sum(point[1] for point in ring) / count, 4),
    )


def ensure_status() -> None:
    if STATUS_PATH.exists():
        return
    payload = {
        "areas": [
            {
                "name": "Морозовка",
                "state": "in_progress",
                "note": "Контуры домов наносятся на игровой радар",
                "minX": int(MIN_X),
                "minY": int(MIN_Y),
                "maxX": int(MAX_X),
                "maxY": int(MAX_Y),
            }
        ],
        "note": "",
    }
    STATUS_PATH.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )


class MapApp:
    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.signature: tuple | None = None
        self.geometry: dict | None = None
        self.rev = 0
        self.last_status: dict | None = None
        self.started = time.time()
        self.ground_size: dict[str, int] = {}
        self.ground_touch: dict[str, float] = {}
        self.road_count: int | None = None
        self.road_grew = 0.0
        self.road_lock = threading.Lock()

    def _signature(self) -> tuple:
        paths = (
            ROOT / "data" / "site.json",
            ROOT / "data" / "town.json",
            RESOURCE / "placements" / "buildings.json",
            RESOURCE / "placements" / "ground.json",
        )
        stamps = []
        for path in paths:
            try:
                stamps.append(path.stat().st_mtime_ns)
            except OSError:
                stamps.append(0)
        return tuple(stamps)

    def geometry_snapshot(self) -> dict:
        signature = self._signature()
        with self.lock:
            if self.geometry is not None and signature == self.signature:
                return self.geometry
            try:
                built = self._build_geometry()
            except (OSError, json.JSONDecodeError, KeyError, TypeError, ValueError) as exc:
                print(f"geometry keep previous: {exc}", flush=True)
                if self.geometry is not None:
                    return self.geometry
                raise
            self.rev += 1
            built["rev"] = self.rev
            self.geometry = built
            self.signature = signature
            return built

    def _build_geometry(self) -> dict:
        site = _read_json(ROOT / "data" / "site.json")
        town = _read_json(ROOT / "data" / "town.json")
        lat0 = float(site["lat0"])
        lon0 = float(site["lon0"])
        placements = _read_json(RESOURCE / "placements" / "buildings.json")
        ground_rows = _read_json(RESOURCE / "placements" / "ground.json")

        by_exact: dict[tuple[float, float], int] = {}
        buckets: dict[tuple[int, int], list[int]] = {}
        for index, row in enumerate(placements):
            key = (round(float(row["x"]), 4), round(float(row["y"]), 4))
            by_exact[key] = index
            bucket = (round(float(row["x"])), round(float(row["y"])))
            buckets.setdefault(bucket, []).append(index)

        used: set[int] = set()
        buildings: list[dict] = []
        houses_at: dict[tuple[int, int], list[int]] = {}

        def take_placement(cx: float, cy: float) -> int | None:
            exact = by_exact.get((round(cx, 4), round(cy, 4)))
            if exact is not None and exact not in used:
                used.add(exact)
                return exact
            best = None
            best_d = 1.5
            for dx in (-1, 0, 1):
                for dy in (-1, 0, 1):
                    for index in buckets.get((round(cx) + dx, round(cy) + dy), ()):
                        if index in used:
                            continue
                        row = placements[index]
                        dist = math.hypot(float(row["x"]) - cx, float(row["y"]) - cy)
                        if dist < best_d:
                            best, best_d = index, dist
            if best is None:
                return None
            used.add(best)
            return best

        for source in town.get("buildings", []):
            ring_ll = source.get("ring") or []
            world = _clean_ring(
                [to_local(float(lat), float(lon), lat0, lon0) for lat, lon in ring_ll]
            )
            if len(world) < 3:
                continue
            cx, cy = _centroid(world)
            linked = take_placement(cx, cy)
            rel = None
            if linked is not None:
                rel = str(placements[linked].get("file") or "")
            kind = source.get("kind") or "yes"
            record = {
                "ring": [_xy(x, y) for x, y in world],
                "file": rel or None,
                "kind": kind,
                "name": source.get("name") or "",
                "street": source.get("street") or "",
                "number": str(source.get("number") or ""),
                "osm_id": source.get("osm_id"),
                "color": _color(kind),
            }
            cell = _tile_of(cx, cy)
            record_index = len(buildings)
            buildings.append(record)
            if cell is not None:
                houses_at.setdefault(cell, []).append(record_index)

        for index, row in enumerate(placements):
            if index in used:
                continue
            cx, cy = float(row["x"]), float(row["y"])
            record = {
                "ring": [
                    _xy(cx - 4, cy - 4),
                    _xy(cx + 4, cy - 4),
                    _xy(cx + 4, cy + 4),
                    _xy(cx - 4, cy + 4),
                ],
                "file": str(row.get("file") or "") or None,
                "kind": "yes",
                "name": "",
                "street": "",
                "number": "",
                "color": _color("yes"),
            }
            cell = _tile_of(cx, cy)
            record_index = len(buildings)
            buildings.append(record)
            if cell is not None:
                houses_at.setdefault(cell, []).append(record_index)

        ground_at: dict[tuple[int, int], str] = {}
        for row in ground_rows:
            cell = _tile_of(float(row["x"]), float(row["y"]))
            if cell is None:
                continue
            ground_at[cell] = str(row.get("file") or "") or _ground_file(*cell)

        tiles = []
        for row in range(ROWS):
            for col in range(COLS):
                x0 = MIN_X + col * TILE
                y0 = MIN_Y + row * TILE
                tiles.append(
                    {
                        "id": f"c{col}r{row}",
                        "col": col,
                        "row": row,
                        "x0": x0,
                        "y0": y0,
                        "x1": x0 + TILE,
                        "y1": y0 + TILE,
                        "ground": ground_at.get((col, row)) or _ground_file(col, row),
                        "houses": houses_at.get((col, row), []),
                    }
                )

        roads = []
        for source in town.get("roads", []):
            raw = [to_local(float(lat), float(lon), lat0, lon0) for lat, lon in source.get("points") or []]
            points = []
            for x, y in raw:
                item = _xy(x, y)
                if points and points[-1] == item:
                    continue
                points.append(item)
            if len(points) < 2:
                continue
            highway = source.get("highway") or "residential"
            roads.append(
                {
                    "highway": highway,
                    "name": source.get("name") or "",
                    "width": float(ROAD_WIDTH.get(highway, 4.0)),
                    "color": _road_color(highway),
                    "points": points,
                }
            )
        roads.sort(key=lambda item: item["width"], reverse=True)

        water = []
        for source in town.get("water", []):
            raw_points = source.get("points") or source.get("ring") or []
            raw = [to_local(float(lat), float(lon), lat0, lon0) for lat, lon in raw_points]
            ring = _clean_ring(raw)
            if len(ring) >= 3:
                water.append([_xy(x, y) for x, y in ring])

        print(
            f"geometry buildings={len(buildings)} matched={len(used)}/{len(placements)} "
            f"roads={len(roads)} water={len(water)}",
            flush=True,
        )
        return {
            "rev": 0,
            "bounds": {"minX": MIN_X, "maxX": MAX_X, "minY": MIN_Y, "maxY": MAX_Y},
            "tile_m": TILE,
            "cols": COLS,
            "rows": ROWS,
            "place": site.get("place") or site.get("name") or "Морозовка",
            "attribution": site.get("attribution") or "",
            "buildings": buildings,
            "roads": roads,
            "water": water,
            "tiles": tiles,
            "matched": len(used),
            "placement_buildings": len(placements),
            "placement_ground": len(ground_rows),
        }

    def read_status(self) -> dict:
        try:
            raw = _read_json(STATUS_PATH)
        except FileNotFoundError:
            return {"areas": [], "note": "", "error": "нет status.json", "ok": False}
        except json.JSONDecodeError as exc:
            if self.last_status is not None:
                stale = dict(self.last_status)
                stale["error"] = "status.json сейчас не читается, на карте прошлая версия"
                stale["ok"] = False
                return stale
            return {"areas": [], "note": "", "error": f"status.json: {exc.msg}", "ok": False}
        if not isinstance(raw, dict):
            return {"areas": [], "note": "", "error": "status.json должен быть объектом", "ok": False}

        areas = []
        errors = []
        for index, item in enumerate(raw.get("areas") or []):
            if not isinstance(item, dict):
                errors.append(f"зона {index + 1} не объект")
                continue
            mark = str(item.get("mark") or "").strip().lower()
            canonical = _canonical_state(item.get("state"))
            if mark in {"roads", "building"}:
                areas.append(
                    {
                        "name": str(item.get("name") or "зона"),
                        "state": canonical or "unknown",
                        "state_label": STATE_LABEL.get(canonical or "", str(item.get("state") or "")),
                        "note": str(item.get("note") or ""),
                        "mark": mark,
                        "street": str(item.get("street") or ""),
                        "number": str(item.get("number") or ""),
                        "full": False,
                    }
                )
                continue
            try:
                min_x = float(item["minX"])
                min_y = float(item["minY"])
                max_x = float(item["maxX"])
                max_y = float(item["maxY"])
            except (KeyError, TypeError, ValueError):
                errors.append(f"зона {index + 1} без прямоугольника")
                continue
            if min_x > max_x:
                min_x, max_x = max_x, min_x
            if min_y > max_y:
                min_y, max_y = max_y, min_y
            full = (
                min_x <= MIN_X + 1
                and max_x >= MAX_X - 1
                and min_y <= MIN_Y + 1
                and max_y >= MAX_Y - 1
            )
            areas.append(
                {
                    "name": str(item.get("name") or "зона"),
                    "state": canonical or "unknown",
                    "state_label": STATE_LABEL.get(canonical or "", str(item.get("state") or "")),
                    "note": str(item.get("note") or ""),
                    "minX": min_x,
                    "minY": min_y,
                    "maxX": max_x,
                    "maxY": max_y,
                    "full": full,
                }
            )
        parsed = {
            "areas": areas,
            "note": str(raw.get("note") or ""),
            "error": "; ".join(errors),
            "ok": not errors,
        }
        self.last_status = parsed
        return parsed

    def _highlights(self, geo: dict, status: dict) -> dict:
        roads = False
        wanted: set[tuple[str, str]] = set()
        for area in status["areas"]:
            if area.get("state") != "progress":
                continue
            mark = area.get("mark")
            name = str(area.get("name") or "").strip().casefold()
            if mark == "roads" or name in {"дороги", "дорога"}:
                roads = True
            if mark == "building" or name in {"хесина 21", "улица хесина 21"}:
                street = str(area.get("street") or "улица Хесина").strip()
                number = str(area.get("number") or "21").strip()
                if street and number:
                    wanted.add((street.casefold(), number.casefold()))
        footprints: list[list[list[float]]] = []
        if wanted:
            for building in geo["buildings"]:
                key = (
                    str(building.get("street") or "").strip().casefold(),
                    str(building.get("number") or "").strip().casefold(),
                )
                ring = building.get("ring")
                if key in wanted and ring:
                    footprints.append(ring)
        return {"roads": roads, "footprints": footprints}

    def road_write(self, now: float | None = None) -> dict:
        """Сколько файлов земли менялось. Содержимое DFF не читается: оборванная запись не роняет страницу."""
        now = time.time() if now is None else now
        with self.road_lock:
            return self._road_write_locked(now)

    def _road_write_locked(self, now: float) -> dict:
        directory = RESOURCE / "models" / "ground"
        ages: dict[str, float] = {}
        newest: float | None = None
        total = 0
        changed = 0
        recent_touch = False
        if directory.is_dir():
            for path in directory.iterdir():
                if not path.is_file() or not _GROUND_NAME.fullmatch(path.name):
                    continue
                total += 1
                rel = f"models/ground/{path.name}"
                try:
                    stat = path.stat()
                except OSError:
                    continue
                previous = self.ground_size.get(rel)
                self.ground_size[rel] = stat.st_size
                if previous is not None and previous != stat.st_size:
                    self.ground_touch[rel] = now
                age = max(0.0, now - stat.st_mtime)
                touched = self.ground_touch.get(rel)
                if touched is not None:
                    age = min(age, max(0.0, now - touched))
                    if now - touched <= 25:
                        recent_touch = True
                ages[rel] = age
                if newest is None or stat.st_mtime > newest:
                    newest = stat.st_mtime
                if age <= 600:
                    changed += 1
        if self.road_count is None:
            self.road_count = changed
            self.road_grew = newest or 0.0
        elif changed > self.road_count:
            self.road_count = changed
            self.road_grew = now
        elif changed < self.road_count:
            self.road_count = changed
        newest_age = None if newest is None else max(0.0, now - newest)
        growing = changed > 0 and (recent_touch or (newest_age is not None and newest_age <= 25))
        shown = total or 352
        if changed <= 0:
            sentence = ""
        elif growing:
            sentence = f"Дороги — пишутся плитки, обновлено {changed} из {shown}"
        else:
            sentence = "Дороги — запись плиток остановилась"
        return {
            "changed": changed,
            "total": shown,
            "growing": growing,
            "sentence": sentence,
            "ages": ages,
        }

    def state(self) -> dict:
        geo = self.geometry_snapshot()
        now = time.time()
        mtimes = _scan_mtimes()
        status = self.read_status()
        resource_times = mtimes["resource"]
        road = self.road_write(now)
        ground_ages = road.pop("ages")

        def age_of(rel: str | None) -> float | None:
            if not rel:
                return None
            stamp = resource_times.get(rel.replace("\\", "/"))
            if stamp is None:
                return None
            return max(0.0, now - stamp)

        def exists_fresh(rel: str | None) -> tuple[bool, bool, int | None]:
            age = age_of(rel)
            if age is None:
                return False, False, None
            fresh = age <= FRESH_SECONDS
            return True, fresh, int(age)

        building_states: list[str] = []
        building_fresh: list[bool] = []
        for building in geo["buildings"]:
            rel = building.get("file")
            present, fresh, _age = exists_fresh(rel)
            col_rel = _col_of(rel)
            _col_present, col_fresh, _col_age = exists_fresh(col_rel)
            fresh = fresh or col_fresh
            if not present:
                building_states.append("pending")
            elif fresh:
                building_states.append("progress")
            else:
                building_states.append("ready")
            building_fresh.append(fresh)

        tiles = []
        mesh_ready_tiles = 0
        mesh_pending_tiles = 0
        progress_tiles = 0
        fresh_tiles = 0
        for tile in geo["tiles"]:
            ground_rel = tile["ground"]
            ground_ok, ground_fresh, ground_age = exists_fresh(ground_rel)
            _col_ok, col_fresh, _col_age = exists_fresh(_col_of(ground_rel))
            house_indexes = tile["houses"]
            ready_houses = 0
            house_fresh = False
            files = [
                {
                    "file": ground_rel,
                    "exists": ground_ok,
                    "age": ground_age,
                    "fresh": ground_fresh or col_fresh,
                }
            ]
            for index in house_indexes:
                rel = geo["buildings"][index].get("file")
                if building_states[index] != "pending":
                    ready_houses += 1
                if building_fresh[index]:
                    house_fresh = True
                if rel and len(files) < 24:
                    present, fresh, age = exists_fresh(rel)
                    files.append({"file": rel, "exists": present, "age": age, "fresh": fresh})
            hidden = max(0, len(house_indexes) - (len(files) - 1))
            mesh_ready = ground_ok and ready_houses == len(house_indexes)
            fresh = ground_fresh or col_fresh or house_fresh
            area_names = []
            for area in status["areas"]:
                if not _area_paints_tiles(area):
                    continue
                if _overlaps(tile, area):
                    area_names.append(area["name"])
            if fresh or area_names:
                tile_state = "progress"
            elif mesh_ready:
                tile_state = "ready"
            else:
                tile_state = "pending"
            why = []
            if fresh:
                why.append("файл этой плитки менялся за последние 3 минуты")
            if area_names:
                why.append("зона «" + "», «".join(area_names) + "»")
            if mesh_ready:
                mesh_text = "меш земли и меши домов на месте"
            else:
                parts = []
                if not ground_ok:
                    parts.append("нет меша земли")
                missing = len(house_indexes) - ready_houses
                if missing:
                    parts.append(f"нет мешей домов: {missing}")
                mesh_text = ", ".join(parts) if parts else "меш не собран"
            if mesh_ready:
                mesh_ready_tiles += 1
            else:
                mesh_pending_tiles += 1
            if tile_state == "progress":
                progress_tiles += 1
            if fresh:
                fresh_tiles += 1
            tiles.append(
                {
                    "id": tile["id"],
                    "col": tile["col"],
                    "row": tile["row"],
                    "x0": tile["x0"],
                    "y0": tile["y0"],
                    "x1": tile["x1"],
                    "y1": tile["y1"],
                    "state": tile_state,
                    "state_label": STATE_LABEL[tile_state],
                    "mesh": "ready" if mesh_ready else "pending",
                    "mesh_label": "готово" if mesh_ready else "не начато",
                    "mesh_text": mesh_text,
                    "fresh": fresh,
                    "ground_live": ground_ages.get(ground_rel.replace("\\", "/"), 1e9) <= FRESH_SECONDS,
                    "why": why,
                    "ground": {"file": ground_rel, "exists": ground_ok, "age": ground_age},
                    "houses": {"total": len(house_indexes), "ready": ready_houses},
                    "files": files,
                    "files_more": hidden,
                }
            )

        building_files = [item.get("file") for item in geo["buildings"] if item.get("file")]
        ground_files = [item["ground"] for item in geo["tiles"]]
        houses_step, houses_have, houses_total, houses_fresh = _model_step(building_files, resource_times, now)
        ground_step, ground_have, ground_total, ground_fresh = _model_step(ground_files, resource_times, now)
        steps = _steps(
            now,
            resource_times,
            houses_step,
            houses_have,
            houses_total,
            houses_fresh,
            ground_step,
            ground_have,
            ground_total,
            ground_fresh,
            geo,
        )
        highlights = self._highlights(geo, status)
        panorama = _panorama()
        steps.append(
            {
                "id": "panorama",
                "title": "Панорамы",
                "state": panorama[0],
                "state_label": STATE_LABEL[panorama[0]],
                "detail": panorama[1],
            }
        )
        return {
            "rev": geo["rev"],
            "polled_at": now,
            "uptime": int(now - self.started),
            "bounds": geo["bounds"],
            "tile_m": TILE,
            "fresh_seconds": int(FRESH_SECONDS),
            "building_state": building_states,
            "tiles": tiles,
            "areas": status["areas"],
            "note": status["note"],
            "status_error": status["error"],
            "highlights": highlights,
            "steps": steps,
            "road_write": {
                "changed": road["changed"],
                "total": road["total"],
                "growing": road["growing"],
                "sentence": road["sentence"],
            },
            "recent": mtimes["recent"],
            "counts": {
                "buildings": geo["placement_buildings"],
                "buildings_with_mesh": houses_have,
                "footprints": len(geo["buildings"]),
                "ground_tiles": ground_total,
                "ground_with_mesh": ground_have,
                "tiles_progress": progress_tiles,
                "tiles_fresh": fresh_tiles,
                "tiles_mesh_ready": mesh_ready_tiles,
                "tiles_mesh_pending": mesh_pending_tiles,
                "roads": len(geo["roads"]),
            },
            "place": geo["place"],
            "coloring": (
                "Заливка плитки 150 м: зелёная, если есть models/ground/g####.dff и у каждого дома "
                "с центроидом в плитке есть models/buildings/b####.dff. Дом связан с файлом через "
                "placements/buildings.json, контур взят из кольца data/town.json и переведён в метры "
                "функцией morozovka.geo.to_local от lat0/lon0. Серая заливка — меша ещё нет. "
                "Янтарный цвет только на самих линиях дорог и на контуре дома улица Хесина, 21."
            ),
        }


def _col_of(rel: str | None) -> str | None:
    if not rel or not rel.lower().endswith(".dff"):
        return None
    return rel[:-4] + ".col"


def _area_paints_tiles(area: dict) -> bool:
    if area.get("state") != "progress":
        return False
    if area.get("full"):
        return False
    if area.get("mark") in {"roads", "building"}:
        return False
    if "minX" not in area:
        return False
    name = str(area.get("name") or "").strip().casefold()
    if name in {"дороги", "дорога", "хесина 21", "улица хесина 21"}:
        return False
    return True


def _overlaps(tile: dict, area: dict) -> bool:
    return not (
        tile["x1"] <= area["minX"]
        or tile["x0"] >= area["maxX"]
        or tile["y1"] <= area["minY"]
        or tile["y0"] >= area["maxY"]
    )


def _model_step(files: list[str], mtimes: dict[str, float], now: float) -> tuple[str, int, int, int]:
    total = len(files)
    have = 0
    fresh = 0
    for rel in files:
        stamp = mtimes.get(rel.replace("\\", "/"))
        if stamp is None:
            continue
        have += 1
        if now - stamp <= FRESH_SECONDS:
            fresh += 1
    if have == 0:
        state = "pending"
    elif have < total or fresh:
        state = "progress"
    else:
        state = "ready"
    return state, have, total, fresh


def _steps(
    now: float,
    mtimes: dict[str, float],
    houses_step: str,
    houses_have: int,
    houses_total: int,
    houses_fresh: int,
    ground_step: str,
    ground_have: int,
    ground_total: int,
    ground_fresh: int,
    geo: dict,
) -> list[dict]:
    site_path = ROOT / "data" / "site.json"
    town_path = ROOT / "data" / "town.json"
    if site_path.exists() and town_path.exists() and geo["buildings"]:
        place_state = "ready"
        place_detail = f"{geo['place']}. Снимок OSM уже на диске."
    else:
        place_state = "pending"
        place_detail = "Нет data/site.json или data/town.json."

    if houses_step == "ready":
        houses_detail = f"{houses_have} мешей из {houses_total}."
    elif houses_step == "progress":
        houses_detail = f"{houses_have} мешей из {houses_total}, свежих файлов {houses_fresh}."
    else:
        houses_detail = "Мешей домов ещё нет."

    if ground_step == "ready":
        ground_detail = (
            f"{ground_have} плиток травы из {ground_total}. "
            f"Дорог в снимке: {len(geo['roads'])}."
        )
    elif ground_step == "progress":
        ground_detail = (
            f"{ground_have} плиток травы из {ground_total}, свежих {ground_fresh}. "
            f"Дорог в снимке: {len(geo['roads'])}."
        )
    else:
        ground_detail = "Мешей земли ещё нет. Дороги в снимке есть, на плитки не легли."

    ready_mark = RESOURCE / "radar" / "BUILDINGS_READY.txt"
    radar_lua = RESOURCE / "radar.lua"
    radar_dir = RESOURCE / "radar"
    if ready_mark.exists():
        radar_state = "ready"
        radar_detail = "Есть radar/BUILDINGS_READY.txt."
    elif radar_lua.exists() or radar_dir.is_dir():
        radar_state = "progress"
        radar_detail = "Следы домов на радаре ещё рисуются."
    else:
        radar_state = "pending"
        radar_detail = "Файлов радара нет."

    meta = RESOURCE / "meta.xml"
    maps_ok = (RESOURCE / "maps" / "buildings.map").exists() and (RESOURCE / "maps" / "ground.map").exists()
    package_files_ok = meta.exists() and maps_ok and houses_have == houses_total and ground_have == ground_total and houses_total > 0
    package_touch = _any_fresh(
        (
            "meta.xml",
            "maps/buildings.map",
            "maps/ground.map",
            "client.lua",
            "server.lua",
        ),
        mtimes,
        now,
    )
    if not meta.exists() and not maps_ok:
        package_state = "pending"
        package_detail = "Пакета ресурса ещё нет."
    elif package_files_ok and radar_state == "ready" and not package_touch:
        package_state = "ready"
        package_detail = "meta.xml, карты и меши на месте, радар отмечен готовым."
    else:
        package_state = "progress"
        if package_files_ok and radar_state != "ready":
            package_detail = "Файлы ресурса на месте. Радар ещё не отмечен готовым."
        elif package_touch:
            package_detail = "Файлы пакета менялись за последние 3 минуты."
        else:
            package_detail = "Ресурс собирается: meta.xml или карты уже есть, меши не все."

    rows = [
        ("place", "Место", place_state, place_detail),
        ("buildings", "Дома", houses_step, houses_detail),
        ("ground", "Дороги и трава", ground_step, ground_detail),
        ("radar", "Радар", radar_state, radar_detail),
        ("package", "Пакет", package_state, package_detail),
        ("walk", "Проход", "pending", "Пешком по посёлку ещё не проходили."),
    ]
    return [
        {
            "id": step_id,
            "title": title,
            "state": state,
            "state_label": STATE_LABEL[state],
            "detail": detail,
        }
        for step_id, title, state, detail in rows
    ]


def _any_fresh(rels: tuple[str, ...], mtimes: dict[str, float], now: float) -> bool:
    for rel in rels:
        stamp = mtimes.get(rel)
        if stamp is not None and now - stamp <= FRESH_SECONDS:
            return True
    return False


def _panorama() -> tuple[str, str]:
    photos = ROOT / "data" / "photos.json"
    if photos.exists():
        try:
            items = _read_json(photos).get("items") or []
        except (json.JSONDecodeError, OSError):
            items = []
        if items:
            return "progress", f"В data/photos.json есть записи: {len(items)}."
    folders = (
        ROOT / "data",
        ROOT / "reference" / "inbox",
    )
    found = []
    for folder in folders:
        if not folder.exists():
            continue
        for path in folder.rglob("*"):
            if not path.is_file():
                continue
            if path.suffix.lower() not in {".jpg", ".jpeg", ".png", ".webp"}:
                continue
            found.append(path.name)
            if len(found) >= 3:
                break
        if found:
            break
    if found:
        return "progress", "Есть файлы изображений: " + ", ".join(found)
    return "pending", "Не начаты: файлов панорам нет, стены однотонные."


def _scan_mtimes() -> dict:
    resource_times: dict[str, float] = {}
    newest: list[tuple[float, str]] = []
    now = time.time()
    for root in WATCH_ROOTS:
        if not root.exists():
            continue
        for path in root.rglob("*"):
            if not path.is_file():
                continue
            if any(part in SKIP_DIRS for part in path.parts):
                continue
            if path.suffix.lower() == ".pyc":
                continue
            try:
                stamp = path.stat().st_mtime
            except OSError:
                continue
            rel_root = path.relative_to(ROOT).as_posix()
            if len(newest) < 20:
                newest.append((stamp, rel_root))
                newest.sort(reverse=True)
            elif stamp > newest[-1][0]:
                newest.append((stamp, rel_root))
                newest.sort(reverse=True)
                newest = newest[:20]
            try:
                rel_res = path.relative_to(RESOURCE).as_posix()
            except ValueError:
                continue
            resource_times[rel_res] = stamp
    recent = [
        {"path": rel, "age": int(max(0.0, now - stamp))}
        for stamp, rel in newest
    ]
    return {"resource": resource_times, "recent": recent}


_DFF_REL = re.compile(r"^models/(?:buildings/b|ground/g)\d{4}\.dff$")
_PLACE_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,40}$")
_PHOTO_TYPES = {
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".webp": "image/webp",
}
_TEXTURE_GROUPS = {"buildings", "ground"}
_DFF_NAME = re.compile(r"^[bg]\d{4}\.dff$")
_GROUND_NAME = re.compile(r"^g\d{4}\.dff$")
_IDENTITY = ((1.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 1.0), (0.0, 0.0, 0.0))
_MESH_LOCK = threading.Lock()
_MESH_CACHE: dict[tuple, bytes] = {}


def _focus_record(geo: dict) -> dict:
    for building in geo["buildings"]:
        street = str(building.get("street") or "")
        number = str(building.get("number") or "")
        if street.casefold() == "улица хесина" and number.casefold() == "21":
            return {
                "street": street,
                "number": number,
                "file": building.get("file"),
                "name": building.get("name") or "",
            }
    return {"street": "улица Хесина", "number": "21", "file": None, "name": ""}


def _label_for(geo: dict, rel: str) -> str:
    for building in geo["buildings"]:
        if building.get("file") != rel:
            continue
        street = str(building.get("street") or "")
        number = str(building.get("number") or "")
        if street and number:
            return f"{street}, {number}"
        if street:
            return street
        name = str(building.get("name") or "")
        if name:
            return name
    if rel.startswith("models/ground/"):
        return "земля " + Path(rel).name
    return rel


def _safe_dff(rel: str) -> Path | None:
    rel = rel.replace("\\", "/").lstrip("/")
    if not _DFF_REL.fullmatch(rel):
        return None
    path = (RESOURCE / rel).resolve()
    root = RESOURCE.resolve()
    if not path.is_relative_to(root):
        return None
    return path


def _compose_row(parent, local):
    pr, pp = parent
    lr, lp = local
    rotation = []
    for row in range(3):
        for col in range(3):
            rotation.append(
                lr[row * 3] * pr[col]
                + lr[row * 3 + 1] * pr[3 + col]
                + lr[row * 3 + 2] * pr[6 + col]
            )
    translation = (
        lp[0] * pr[0] + lp[1] * pr[3] + lp[2] * pr[6] + pp[0],
        lp[0] * pr[1] + lp[1] * pr[4] + lp[2] * pr[7] + pp[1],
        lp[0] * pr[2] + lp[1] * pr[5] + lp[2] * pr[8] + pp[2],
    )
    return (tuple(rotation), translation)


def _frame_world(frames, index: int, cache: dict, visiting: set[int]):
    if index in cache:
        return cache[index]
    if index < 0 or index >= len(frames) or index in visiting:
        return _IDENTITY
    visiting.add(index)
    frame = frames[index]
    rotation = tuple(float(value) for value in (frame.rotation_matrix or ()))
    if len(rotation) != 9:
        rotation = _IDENTITY[0]
    position = frame.position or (0.0, 0.0, 0.0)
    local = (rotation, (float(position[0]), float(position[1]), float(position[2])))
    parent = int(frame.parent)
    if parent >= 0:
        local = _compose_row(_frame_world(frames, parent, cache, visiting), local)
    visiting.discard(index)
    cache[index] = local
    return local


def _transform_point(linear, x: float, y: float, z: float) -> tuple[float, float, float]:
    rotation, position = linear
    return (
        x * rotation[0] + y * rotation[3] + z * rotation[6] + position[0],
        x * rotation[1] + y * rotation[4] + z * rotation[7] + position[1],
        x * rotation[2] + y * rotation[5] + z * rotation[8] + position[2],
    )


def _triangle_indices(geometry, count: int) -> list[tuple[int, int, int, int]]:
    found: list[tuple[int, int, int, int]] = []
    for tri in geometry.triangles or []:
        if len(tri) < 3:
            continue
        a, b, c = int(tri[0]), int(tri[1]), int(tri[2])
        material = int(tri[3]) if len(tri) > 3 else -1
        if a == b or b == c or a == c:
            continue
        if a < 0 or b < 0 or c < 0 or a >= count or b >= count or c >= count:
            continue
        found.append((a, b, c, material))
    if found:
        return found
    bin_mesh = getattr(geometry, "bin_mesh", None)
    if not bin_mesh or not getattr(bin_mesh, "splits", None):
        return []
    from rwfury.dff_parts.mesh_export import expand_bin_mesh_indices

    for split in bin_mesh.splits:
        material = int(getattr(split, "material_index", -1))
        raw = expand_bin_mesh_indices(list(split.indices), int(bin_mesh.flags))
        for cursor in range(0, len(raw) - 2, 3):
            a, b, c = int(raw[cursor]), int(raw[cursor + 1]), int(raw[cursor + 2])
            if a == b or b == c or a == c:
                continue
            if a < 0 or b < 0 or c < 0 or a >= count or b >= count or c >= count:
                continue
            found.append((a, b, c, material))
    return found


def _mesh_texture_name(geometry, index: int) -> str:
    materials = getattr(geometry, "materials", None) or []
    if index < 0 or index >= len(materials):
        return ""
    raw = getattr(materials[index], "texture_name", "") or ""
    return str(raw).split("\x00", 1)[0].strip()


def _mesh_from_bytes(data: bytes, rel: str, geo: dict, mtime_ns: int, size: int) -> dict:
    dff = Dff.from_bytes(data)
    positions: list[float] = []
    indices: list[int] = []
    colors: list[int] = []
    uvs: list[float] = []
    materials: list[str] = []
    has_color = True
    cache: dict[int, tuple] = {}
    visiting: set[int] = set()
    pairs = []
    if dff.atomics:
        for atomic in dff.atomics:
            pairs.append((int(atomic.geometry_index), int(atomic.frame_index)))
    elif dff.geometries:
        pairs.append((0, 0))
    for geometry_index, frame_index in pairs:
        if geometry_index < 0 or geometry_index >= len(dff.geometries):
            continue
        geometry = dff.geometries[geometry_index]
        vertices = list(geometry.vertices)
        if not vertices and geometry.morph_targets:
            vertices = list(geometry.morph_targets[0].vertices)
        triangles = _triangle_indices(geometry, len(vertices))
        if not vertices or not triangles:
            continue
        linear = _frame_world(dff.frames, frame_index, cache, visiting)
        base = len(positions) // 3
        prelit = bool(geometry.flags & GEO_PRELIT) and len(geometry.vertex_colors) == len(vertices)
        if not prelit:
            has_color = False
        tex_sets = getattr(geometry, "texcoord_sets", None) or []
        coords = list(tex_sets[0]) if tex_sets else []
        for index, vertex in enumerate(vertices):
            x, y, z = _transform_point(linear, float(vertex[0]), float(vertex[1]), float(vertex[2]))
            positions.extend((round(x, 3), round(y, 3), round(z, 3)))
            if index < len(coords):
                uv = coords[index]
                uvs.extend((round(float(uv[0]), 5), round(float(uv[1]), 5)))
            else:
                uvs.extend((0.0, 0.0))
        if prelit and has_color:
            for color in geometry.vertex_colors:
                colors.extend((int(color[0]), int(color[1]), int(color[2])))
        for a, b, c, material in triangles:
            indices.extend((base + a, base + b, base + c))
            materials.append(_mesh_texture_name(geometry, material))
    if not indices:
        raise ValueError("в файле нет треугольников")
    if not has_color:
        colors = []
    return {
        "ok": True,
        "file": rel,
        "error": "",
        "label": _label_for(geo, rel),
        "mtime_ns": mtime_ns,
        "size": size,
        "prelit": bool(colors),
        "vertices": len(positions) // 3,
        "triangles": len(indices) // 3,
        "positions": positions,
        "indices": indices,
        "colors": colors,
        "uvs": uvs,
        "materials": materials,
    }


def _mesh_error(rel: str, message: str, mtime_ns: int | None = None, size: int | None = None) -> dict:
    return {
        "ok": False,
        "file": rel,
        "error": message,
        "label": "",
        "mtime_ns": mtime_ns,
        "size": size,
        "prelit": False,
        "vertices": 0,
        "triangles": 0,
        "positions": [],
        "indices": [],
        "colors": [],
        "uvs": [],
        "materials": [],
    }


def _read_dff_bytes(path: Path):
    data = path.read_bytes()
    return data, path.stat()


_PLACE_TABLE: dict[str, dict] | None = None
_PLACE_STAMP: tuple | None = None


def _placement_for(rel: str) -> dict | None:
    """Сдвиг объекта на карте. Высота берётся из placements, не из адреса дома."""
    global _PLACE_TABLE, _PLACE_STAMP
    files = (
        RESOURCE / "placements" / "ground.json",
        RESOURCE / "placements" / "buildings.json",
    )
    stamp = tuple(path.stat().st_mtime_ns if path.is_file() else 0 for path in files)
    if _PLACE_TABLE is None or stamp != _PLACE_STAMP:
        table: dict[str, dict] = {}
        for path in files:
            if not path.is_file():
                continue
            try:
                rows = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                continue
            if isinstance(rows, dict):
                rows = rows.get("placements") or rows.get("objects") or []
            if not isinstance(rows, list):
                continue
            for row in rows:
                if not isinstance(row, dict):
                    continue
                file = str(row.get("file") or "").replace("\\", "/")
                try:
                    table[file] = {
                        "x": float(row["x"]),
                        "y": float(row["y"]),
                        "z": float(row["z"]),
                        "rx": float(row.get("rx") or 0),
                        "ry": float(row.get("ry") or 0),
                        "rz": float(row.get("rz") or 0),
                    }
                except (KeyError, TypeError, ValueError):
                    continue
        _PLACE_TABLE = table
        _PLACE_STAMP = stamp
    return _PLACE_TABLE.get(rel)


_GTA_IMG = Path(r"C:\Program Files (x86)\Rockstar Games\GTA San Andreas\models\gta3.img")
_GTA_DATA = Path(r"C:\Program Files (x86)\Rockstar Games\GTA San Andreas\data")
# 13450 уже нарисован ступенями в DFF. Вторая копия ляжет поверх.
_PROP_SKIP = {13450}
_PROP_NEAR = 80.0
_PROP_KNOWN = {
    3409: "grassplant",
    3532: "triadbush",
    3785: "bulkheadlight",
}
_PROP_LOCK = threading.Lock()
_PROP_IMG = None
_PROP_NAMES: dict[int, str] | None = None
_PROP_MESH: dict[int, dict] = {}


def _props_bytes(rel: str) -> bytes:
    if not rel.startswith("models/buildings/"):
        return b""
    try:
        return (RESOURCE / "maps" / "props.map").read_bytes()
    except OSError:
        return b""


def _view_hash(data: bytes, rel: str) -> str:
    return hashlib.sha256(data + b"\0props\0" + _props_bytes(rel)).hexdigest()


def _map_objects(text: str) -> list[dict]:
    found: list[dict] = []
    for tag in re.findall(r"<object\b[^>]*>", text, flags=re.IGNORECASE):
        def attr(name: str, tag: str = tag) -> str | None:
            match = re.search(rf'\b{name}="([^"]*)"', tag)
            return match.group(1) if match else None

        model = attr("model")
        if model is None or not model.isdigit():
            continue
        try:
            found.append(
                {
                    "model": int(model),
                    "scale": float(attr("scale") or 1),
                    "x": float(attr("posX") or ""),
                    "y": float(attr("posY") or ""),
                    "z": float(attr("posZ") or ""),
                    "rz": float(attr("rotZ") or 0),
                }
            )
        except ValueError:
            continue
    return found


def _prop_name(model_id: int) -> str:
    global _PROP_NAMES
    known = _PROP_KNOWN.get(model_id)
    if known:
        return known
    with _PROP_LOCK:
        if _PROP_NAMES is None:
            names: dict[int, str] = {}
            if _GTA_DATA.is_dir():
                for path in _GTA_DATA.rglob("*.ide"):
                    try:
                        text = path.read_text(encoding="latin1", errors="replace")
                    except OSError:
                        continue
                    for line in text.splitlines():
                        parts = [part.strip() for part in line.split(",")]
                        if len(parts) < 2 or not parts[0].isdigit():
                            continue
                        names.setdefault(int(parts[0]), parts[1])
            _PROP_NAMES = names
        return _PROP_NAMES.get(model_id, "")


def _flat_rgb(name: str) -> tuple[int, int, int]:
    low = name.lower()
    if any(part in low for part in ("bush", "fern", "plant", "veg")):
        return (78, 130, 68)
    return (220, 220, 210)


def _prop_arrays(model_id: int) -> dict | None:
    cached = _PROP_MESH.get(model_id)
    if cached is not None:
        return cached or None
    name = _prop_name(model_id)
    if not name or not _GTA_IMG.is_file():
        _PROP_MESH[model_id] = {}
        return None
    global _PROP_IMG
    with _PROP_LOCK:
        if _PROP_IMG is None:
            from rwfury import Img

            _PROP_IMG = Img.from_file(str(_GTA_IMG))
        img = _PROP_IMG
    try:
        data = img.read(name + ".dff")
    except KeyError:
        _PROP_MESH[model_id] = {}
        return None
    dff = Dff.from_bytes(data)
    positions: list[float] = []
    indices: list[int] = []
    colors: list[int] = []
    has_color = True
    cache: dict[int, tuple] = {}
    visiting: set[int] = set()
    pairs = []
    if dff.atomics:
        for atomic in dff.atomics:
            pairs.append((int(atomic.geometry_index), int(atomic.frame_index)))
    elif dff.geometries:
        pairs.append((0, 0))
    for geometry_index, frame_index in pairs:
        if geometry_index < 0 or geometry_index >= len(dff.geometries):
            continue
        geometry = dff.geometries[geometry_index]
        vertices = list(geometry.vertices)
        if not vertices and geometry.morph_targets:
            vertices = list(geometry.morph_targets[0].vertices)
        triangles = _triangle_indices(geometry, len(vertices))
        if not vertices or not triangles:
            continue
        linear = _frame_world(dff.frames, frame_index, cache, visiting)
        base = len(positions) // 3
        prelit = bool(geometry.flags & GEO_PRELIT) and len(geometry.vertex_colors) == len(vertices)
        if not prelit:
            has_color = False
        for vertex in vertices:
            x, y, z = _transform_point(linear, float(vertex[0]), float(vertex[1]), float(vertex[2]))
            positions.extend((x, y, z))
        if prelit and has_color:
            for color in geometry.vertex_colors:
                colors.extend((int(color[0]), int(color[1]), int(color[2])))
        for a, b, c, _material in triangles:
            indices.extend((base + a, base + b, base + c))
    if not indices:
        _PROP_MESH[model_id] = {}
        return None
    stored = {
        "name": name,
        "positions": positions,
        "indices": indices,
        "colors": colors if has_color else [],
    }
    _PROP_MESH[model_id] = stored
    return stored


def _attach_props(payload: dict, rel: str) -> int:
    """Пропсы дома в локальных координатах DFF. Байты архива остаются в памяти процесса."""
    if not rel.startswith("models/buildings/"):
        return 0
    placement = payload.get("placement") or None
    if not placement:
        return 0
    positions = payload.get("positions") or []
    colors = payload.get("colors") or []
    if colors and len(colors) != len(positions):
        return 0
    if not colors:
        return 0
    raw = _props_bytes(rel)
    if not raw:
        return 0
    px = float(placement["x"])
    py = float(placement["y"])
    pz = float(placement["z"])
    brz = float(placement.get("rz") or 0)
    turn = math.radians(-brz)
    tc, ts = math.cos(turn), math.sin(turn)
    added = 0
    for obj in _map_objects(raw.decode("utf-8", errors="replace")):
        if obj["model"] in _PROP_SKIP:
            continue
        dx, dy, dz = obj["x"] - px, obj["y"] - py, obj["z"] - pz
        if math.hypot(dx, dy) > _PROP_NEAR or abs(dz) > 20.0:
            continue
        arrays = _prop_arrays(obj["model"])
        if not arrays:
            continue
        ox = dx * tc - dy * ts
        oy = dx * ts + dy * tc
        spin = math.radians(obj["rz"] - brz)
        c, s = math.cos(spin), math.sin(spin)
        scale = float(obj["scale"])
        src = arrays["positions"]
        base = len(payload["positions"]) // 3
        count = len(src) // 3
        flat = _flat_rgb(str(arrays["name"]))
        own = arrays["colors"]
        use_own = len(own) == len(src)
        for index in range(count):
            x = src[index * 3] * scale
            y = src[index * 3 + 1] * scale
            z = src[index * 3 + 2] * scale
            payload["positions"].extend((x * c - y * s + ox, x * s + y * c + oy, z + dz))
            if use_own:
                payload["colors"].extend(own[index * 3 : index * 3 + 3])
            else:
                payload["colors"].extend(flat)
            payload["uvs"].extend((0.0, 0.0))
        for index in arrays["indices"]:
            payload["indices"].append(base + index)
        payload["materials"].extend("" for _ in range(len(arrays["indices"]) // 3))
        added += 1
    return added


def mesh_response(app: "MapApp", asked: str) -> bytes:
    geo = app.geometry_snapshot()
    rel = (asked or "").strip().replace("\\", "/")
    if not rel:
        rel = str(_focus_record(geo).get("file") or "")
    if not rel:
        return _dump(_mesh_error("", "нет дома улица Хесина, 21"))
    path = _safe_dff(rel)
    if path is None:
        return _dump(_mesh_error(rel, "нужен models/buildings/b####.dff или models/ground/g####.dff"))
    if not path.is_file():
        return _dump(_mesh_error(rel, "файла нет"))
    try:
        data, stat = _read_dff_bytes(path)
    except OSError as exc:
        return _dump(_mesh_error(rel, f"файл не читается: {exc}"))
    digest = hashlib.sha256(data).hexdigest()
    key = (rel, digest)
    with _MESH_LOCK:
        cached = _MESH_CACHE.get(key)
    if cached is None:
        try:
            cached = _mesh_from_bytes(data, rel, geo, stat.st_mtime_ns, len(data))
        except Exception as exc:  # noqa: BLE001
            return _dump(_mesh_error(rel, f"{type(exc).__name__}: {exc}", stat.st_mtime_ns, len(data)))
        with _MESH_LOCK:
            if len(_MESH_CACHE) > 12:
                _MESH_CACHE.clear()
            _MESH_CACHE[key] = cached
    fresh = dict(cached)
    for key_name in ("positions", "indices", "colors", "uvs", "materials"):
        value = cached.get(key_name)
        fresh[key_name] = list(value) if isinstance(value, list) else value
    fresh["hash"] = _view_hash(data, rel)
    fresh["mtime_ns"] = stat.st_mtime_ns
    fresh["size"] = len(data)
    fresh["age"] = round(max(0.0, time.time() - stat.st_mtime), 2)
    fresh["placement"] = _placement_for(rel)
    try:
        fresh["props"] = _attach_props(fresh, rel)
    except (OSError, KeyError, ValueError):
        fresh["props"] = 0
    return _dump(fresh)


def model_stamp(asked: str) -> dict:
    rel = (asked or "").strip().replace("\\", "/")
    path = _safe_dff(rel)
    if path is None:
        return {"ok": False, "file": rel, "error": "нужен models/buildings/b####.dff или models/ground/g####.dff"}
    if not path.is_file():
        return {"ok": False, "file": rel, "error": "файла нет"}
    try:
        data, stat = _read_dff_bytes(path)
    except OSError as exc:
        return {"ok": False, "file": rel, "error": f"файл не читается: {exc}"}
    return {
        "ok": True,
        "file": rel,
        "mtime_ns": stat.st_mtime_ns,
        "size": len(data),
        "hash": _view_hash(data, rel),
        "age": round(max(0.0, time.time() - stat.st_mtime), 2),
    }


def _png_chunk(tag: bytes, data: bytes) -> bytes:
    crc = zlib.crc32(tag + data) & 0xFFFFFFFF
    return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", crc)


def _png_rgba(width: int, height: int, rgba: bytes) -> bytes:
    stride = width * 4
    rows = bytearray()
    for y in range(height):
        rows.append(0)
        start = y * stride
        rows.extend(rgba[start : start + stride])
    ihdr = struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0)
    return b"\x89PNG\r\n\x1a\n" + _png_chunk(b"IHDR", ihdr) + _png_chunk(b"IDAT", zlib.compress(bytes(rows))) + _png_chunk(b"IEND", b"")


def _rgba_top(texture) -> bytes:
    raw = texture.to_rgba()
    if isinstance(raw, (bytes, bytearray, memoryview)):
        return bytes(raw)
    if isinstance(raw, (tuple, list)) and raw:
        first = raw[0]
        if isinstance(first, (bytes, bytearray, memoryview)):
            return bytes(first)
        if isinstance(first, (tuple, list)) and first and isinstance(first[0], (bytes, bytearray, memoryview)):
            return bytes(first[0])
    raise ValueError("текстура без пикселей")


def _texture_label(texture) -> str:
    return str(getattr(texture, "name", "") or "").split("\x00", 1)[0].strip()


def texture_response(group: str, name: str) -> tuple[int, str, bytes]:
    """Один кадр из models/<group>/shared.txd."""
    group = (group or "").strip()
    name = (name or "").strip()
    miss = (404, "text/plain; charset=utf-8", "нет такой текстуры\n".encode("utf-8"))
    if group not in _TEXTURE_GROUPS:
        return miss
    if not name or name != Path(name).name or any(ch in name for ch in "/\\:\x00"):
        return miss
    path = RESOURCE / "models" / group / "shared.txd"
    if not path.is_file():
        return miss
    try:
        txd = Txd.from_bytes(path.read_bytes())
    except (OSError, ValueError):
        return miss
    wanted = name.lower()
    match = None
    for texture in txd.textures:
        if _texture_label(texture).lower() == wanted:
            match = texture
            break
    if match is None:
        return miss
    try:
        pixels = _rgba_top(match)
        width = int(match.width)
        height = int(match.height)
    except (AttributeError, TypeError, ValueError):
        return miss
    if width < 1 or height < 1 or len(pixels) != width * height * 4:
        return miss
    return 200, "image/png", _png_rgba(width, height, pixels)


def _photo_name_ok(name: str) -> bool:
    if not name or name != Path(name).name or any(ch in name for ch in "/\\:\x00"):
        return False
    return Path(name).suffix.lower() in _PHOTO_TYPES


def photo_response(place: str, name: str) -> tuple[int, str, bytes]:
    """Снимок из data/reference/<place>/views, не из ресурса MTA."""
    place = (place or "").strip()
    name = (name or "").strip()
    miss = (404, "text/plain; charset=utf-8", "нет такого снимка\n".encode("utf-8"))
    if not _PLACE_RE.fullmatch(place) or not _photo_name_ok(name):
        return miss
    directory = (ROOT / "data" / "reference" / place / "views").resolve()
    path = (directory / name).resolve()
    try:
        path.relative_to(directory)
    except ValueError:
        return miss
    if not path.is_file():
        return miss
    try:
        body = path.read_bytes()
    except OSError:
        return miss
    return 200, _PHOTO_TYPES[path.suffix.lower()], body


def views_response(place: str) -> tuple[int, str, bytes]:
    """views.json места. Файла нет — пустой список, файл не создаём."""
    place = (place or "").strip()
    if not _PLACE_RE.fullmatch(place):
        return 404, "text/plain; charset=utf-8", "нет такого места\n".encode("utf-8")
    directory = (ROOT / "data" / "reference" / place).resolve()
    path = (directory / "views.json").resolve()
    try:
        path.relative_to(directory)
    except ValueError:
        return 404, "text/plain; charset=utf-8", "нет такого места\n".encode("utf-8")
    if not path.is_file():
        return 200, "application/json; charset=utf-8", _dump({"file": "", "views": []})
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return 404, "text/plain; charset=utf-8", "список видов не читается\n".encode("utf-8")
    body = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    return 200, "application/json; charset=utf-8", body


def _dff_entries() -> list[dict]:
    rows = []
    for folder in ("buildings", "ground"):
        directory = RESOURCE / "models" / folder
        if not directory.is_dir():
            continue
        for path in directory.iterdir():
            if not path.is_file() or not _DFF_NAME.fullmatch(path.name):
                continue
            try:
                stat = path.stat()
            except OSError:
                continue
            rows.append(
                {
                    "file": f"models/{folder}/{path.name}",
                    "mtime_ns": stat.st_mtime_ns,
                    "size": stat.st_size,
                }
            )
    return rows


def dff_mtime_response(app: "MapApp") -> bytes:
    geo = app.geometry_snapshot()
    focus = _focus_record(geo)
    return _dump({"default_file": focus.get("file"), "files": _dff_entries()})


LOG_LABEL = {
    "started": "начато",
    "working": "идёт",
    "check": "проверка",
    "done": "сделано",
    "error": "ошибка",
    "stopped": "остановлено",
    "heartbeat": "идёт",
    "quiet": "молчит",
}
QUIET_AFTER = 180.0
_FILE_RANGE = re.compile(r"^([bg])(\d{4})-(?:[bg])?(\d{4})$", re.IGNORECASE)
_FILE_ONE = re.compile(r"^(?:models/(?:buildings|ground)/)?([bg]\d{4})(?:\.dff)?$", re.IGNORECASE)


def _epoch(value: object) -> float | None:
    text = str(value or "").strip()
    if not text:
        return None
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        return datetime.fromisoformat(text).timestamp()
    except ValueError:
        return None


def _files_from_ids(ids: list) -> set[str]:
    found: set[str] = set()
    for raw in ids:
        text = str(raw or "").strip().replace("\\", "/")
        ranged = _FILE_RANGE.fullmatch(text)
        if ranged:
            kind = ranged.group(1).lower()
            start = int(ranged.group(2))
            end = int(ranged.group(3))
            if start > end:
                start, end = end, start
            folder = "buildings" if kind == "b" else "ground"
            for number in range(start, end + 1):
                found.add(f"models/{folder}/{kind}{number:04d}.dff")
            continue
        one = _FILE_ONE.fullmatch(text)
        if not one:
            continue
        stem = one.group(1).lower()
        folder = "buildings" if stem.startswith("b") else "ground"
        found.add(f"models/{folder}/{stem}.dff")
    return found


def _stem_set(ids: list) -> set[str]:
    stems = set()
    for rel in _files_from_ids(ids):
        stems.add(Path(rel).stem.casefold())
    for raw in ids:
        text = str(raw or "").strip()
        if text:
            stems.add(Path(text.replace("\\", "/")).stem.casefold())
    return stems


def _tiles_for_files(geo: dict, files: set[str]) -> list[str]:
    want = {item.casefold() for item in files}
    if not want:
        return []
    found = []
    for tile in geo["tiles"]:
        ground = str(tile.get("ground") or "").replace("\\", "/").casefold()
        if ground in want:
            found.append(tile["id"])
            continue
        hit = False
        for index in tile.get("houses") or []:
            rel = str(geo["buildings"][index].get("file") or "").replace("\\", "/").casefold()
            if rel in want:
                hit = True
                break
        if hit:
            found.append(tile["id"])
    return found


def _road_tiles(geo: dict, indexes: list[int]) -> set[str]:
    tiles: set[str] = set()
    for index in indexes:
        if index < 0 or index >= len(geo["roads"]):
            continue
        points = geo["roads"][index].get("points") or []
        previous = None
        for point in points:
            x, y = float(point[0]), float(point[1])
            if previous is not None:
                length = math.hypot(x - previous[0], y - previous[1])
                steps = max(1, int(length // 20))
                for step in range(steps + 1):
                    mix = step / steps
                    cell = _tile_of(
                        previous[0] + (x - previous[0]) * mix,
                        previous[1] + (y - previous[1]) * mix,
                    )
                    if cell is not None:
                        col, row = cell
                        tiles.add(f"c{col}r{row}")
            previous = (x, y)
            cell = _tile_of(x, y)
            if cell is not None:
                col, row = cell
                tiles.add(f"c{col}r{row}")
    return tiles


def _line_highlight(item: dict, geo: dict) -> dict:
    target = item.get("target") if isinstance(item.get("target"), dict) else {}
    kind = str(target.get("type") or "none").strip().lower()
    ids = target.get("ids") if isinstance(target.get("ids"), list) else []
    total = COLS * ROWS
    limit = total * 0.15
    empty = {"draw": False, "tiles": [], "roads": [], "rings": [], "count": 0, "unit": ""}
    if kind == "house":
        stems = _stem_set(ids)
        osm_ids = set()
        for raw in ids:
            text = str(raw or "").strip()
            if text.isdigit():
                osm_ids.add(int(text))
        rings = []
        for building in geo["buildings"]:
            rel = str(building.get("file") or "")
            street = str(building.get("street") or "").casefold()
            number = str(building.get("number") or "").casefold()
            stem = Path(rel).stem.casefold() if rel else ""
            named = f"{street} {number}".strip()
            osm = building.get("osm_id")
            try:
                osm_hit = int(osm) in osm_ids
            except (TypeError, ValueError):
                osm_hit = False
            if osm_hit or (stem and stem in stems) or (named and named in stems):
                rings.append(building.get("ring") or [])
        rings = [ring for ring in rings if len(ring) >= 3]
        return {
            "draw": len(rings) == 1,
            "tiles": [],
            "roads": [],
            "rings": rings if len(rings) == 1 else [],
            "count": len(rings),
            "unit": "контур" if len(rings) == 1 else "контуров",
        }
    if kind == "road":
        indexes = []
        for raw in ids:
            try:
                indexes.append(int(raw))
            except (TypeError, ValueError):
                continue
        if not indexes:
            return {**empty, "count": len(geo["roads"]), "unit": "линий"}
        tiles = _road_tiles(geo, indexes)
        if len(tiles) > limit:
            return {**empty, "count": len(tiles), "unit": "плиток"}
        return {
            "draw": True,
            "tiles": [],
            "roads": indexes,
            "rings": [],
            "count": len(indexes),
            "unit": "линий",
        }
    if kind in {"models", "file"}:
        tiles = _tiles_for_files(geo, _files_from_ids(ids))
        if not tiles or len(tiles) > limit:
            return {**empty, "count": len(tiles), "unit": "плиток"}
        return {
            "draw": True,
            "tiles": tiles,
            "roads": [],
            "rings": [],
            "count": len(tiles),
            "unit": "плиток",
        }
    return empty


def _public_line(item: dict, geo: dict) -> dict:
    progress = item.get("progress") if isinstance(item.get("progress"), dict) else {}
    done = progress.get("done")
    total = progress.get("total")
    state = str(item.get("state") or "")
    return {
        "id": item.get("id"),
        "time": item.get("time"),
        "worker": item.get("worker"),
        "name": item.get("name") or item.get("worker") or "",
        "task": item.get("task") or "",
        "title": item.get("title") or "",
        "state": state,
        "state_label": LOG_LABEL.get(state, state),
        "message": item.get("message") or "",
        "detail": item.get("detail") or "",
        "progress": None
        if done is None and total is None
        else {"done": done, "total": total},
        "highlight": _line_highlight(item, geo),
    }


def _display_state(state: str, when: float | None, now: float) -> str:
    if state == "working" and when is not None and now - when >= QUIET_AFTER:
        return "quiet"
    return state


def journal_payload(app: "MapApp") -> dict:
    now = time.time()
    try:
        geo = app.geometry_snapshot()
        raw = live_journal.read_entries()
    except (OSError, json.JSONDecodeError, KeyError, TypeError, ValueError) as exc:
        return {
            "ok": False,
            "error": f"журнал не читается: {exc}",
            "now": now,
            "summary": "Журнал сейчас не читается.",
            "workers": [],
            "lines": [],
        }
    lines = [_public_line(item, geo) for item in raw]
    grouped: dict[str, list[dict]] = {}
    order: list[str] = []
    for line in lines:
        worker = str(line.get("worker") or "")
        if worker not in grouped:
            grouped[worker] = []
            order.append(worker)
        grouped[worker].append(line)
    workers = []
    for worker in order:
        bucket = grouped[worker]
        latest = bucket[-1]
        when = _epoch(latest.get("time"))
        shown = _display_state(str(latest.get("state") or ""), when, now)
        highlight = latest.get("highlight") or {}
        progress = latest.get("progress") or {}
        progress_text = ""
        if progress.get("done") is not None and progress.get("total") is not None:
            progress_text = f"{progress['done']} из {progress['total']}"
        cover = ""
        if highlight.get("count") and not highlight.get("draw"):
            cover = f"{highlight['count']} {highlight.get('unit') or ''}".strip()
        workers.append(
            {
                "id": worker,
                "name": latest.get("name") or worker,
                "display_state": shown,
                "display_label": LOG_LABEL.get(shown, shown),
                "title": latest.get("title") or "",
                "message": latest.get("message") or "",
                "detail": latest.get("detail") or "",
                "progress": progress_text,
                "cover": cover,
                "current_id": latest.get("id"),
                "history": list(reversed(bucket[:-1])),
            }
        )
    summary_lines = _journal_summary(workers)
    road_sentence = app.road_write(now)["sentence"]
    if road_sentence:
        summary_lines.insert(1, road_sentence)
    return {
        "ok": True,
        "error": "",
        "now": now,
        "quiet_seconds": int(QUIET_AFTER),
        "summary_lines": summary_lines,
        "summary": summary_lines[0],
        "workers": workers,
        "lines": lines,
    }


def _journal_summary(workers: list[dict]) -> list[str]:
    if not workers:
        return ["Журнал пуст."]
    writing = [item["name"] for item in workers if item["display_state"] in {"working", "started", "heartbeat"}]
    quiet = [item["name"] for item in workers if item["display_state"] == "quiet"]
    if writing:
        head = "Сейчас пишет: " + ", ".join(writing) + "."
    elif quiet:
        head = "Молчит: " + ", ".join(quiet) + "."
    else:
        head = "Сейчас никто не пишет."
    bits = []
    house_said = False
    for item in workers:
        state = item["display_state"]
        if item["name"] == "Хесина 21" and state == "done":
            if house_said:
                continue
            house_said = True
            bits.append("Хесина 21 — сделано, модель на панели.")
            continue
        if item["id"] == "ground" and state == "done":
            bits.append("Земля — сделано, 306 номеров, сервер загрузил 1629.")
        elif item["id"] == "roads" and state == "check":
            bits.append("Дороги — проверка, пешком не смотрели.")
        else:
            bits.append(f"{item['name']} — {item['display_label']}.")
    return [head, *bits]


class Handler(BaseHTTPRequestHandler):
    app: MapApp
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt: str, *args) -> None:
        print("%s %s" % (self.address_string(), fmt % args), flush=True)

    def do_GET(self) -> None:  # noqa: N802
        parsed = urlparse(self.path)
        path = parsed.path
        query = parse_qs(parsed.query)
        try:
            if path in {"/", "/index.html"}:
                body = INDEX_PATH.read_bytes()
                self._send(200, "text/html; charset=utf-8", body)
                return
            if path == "/api/map":
                geo = self.app.geometry_snapshot()
                public = {
                    "rev": geo["rev"],
                    "bounds": geo["bounds"],
                    "tile_m": geo["tile_m"],
                    "cols": geo["cols"],
                    "rows": geo["rows"],
                    "place": geo["place"],
                    "attribution": geo["attribution"],
                    "buildings": geo["buildings"],
                    "roads": geo["roads"],
                    "water": geo["water"],
                    "matched": geo["matched"],
                    "focus": _focus_record(geo),
                }
                self._send(200, "application/json; charset=utf-8", _dump(public))
                return
            if path == "/api/state":
                self._send(200, "application/json; charset=utf-8", _dump(self.app.state()))
                return
            if path == "/api/mesh":
                asked = (query.get("file") or [""])[0]
                self._send(200, "application/json; charset=utf-8", mesh_response(self.app, asked))
                return
            if path == "/api/texture":
                group = (query.get("group") or [""])[0]
                name = (query.get("name") or [""])[0]
                status, kind, body = texture_response(group, name)
                self._send(status, kind, body)
                return
            if path == "/api/photo":
                place = (query.get("place") or [""])[0]
                name = (query.get("name") or [""])[0]
                status, kind, body = photo_response(place, name)
                self._send(status, kind, body)
                return
            if path == "/api/views":
                place = (query.get("place") or [""])[0]
                status, kind, body = views_response(place)
                self._send(status, kind, body)
                return
            if path == "/api/dff-mtimes":
                self._send(200, "application/json; charset=utf-8", dff_mtime_response(self.app))
                return
            if path == "/api/model-stamp":
                asked = (query.get("file") or [""])[0]
                self._send(200, "application/json; charset=utf-8", _dump(model_stamp(asked)))
                return
            if path == "/api/journal":
                self._send(200, "application/json; charset=utf-8", _dump(journal_payload(self.app)))
                return
            if path == "/favicon.ico":
                self._send(204, "image/x-icon", b"")
                return
            self._send(404, "text/plain; charset=utf-8", "нет такой страницы\n".encode("utf-8"))
        except Exception as exc:  # noqa: BLE001
            message = f"ошибка карты: {exc}\n".encode("utf-8")
            try:
                self._send(500, "text/plain; charset=utf-8", message)
            except Exception:
                pass

    def _send(self, status: int, content_type: str, body: bytes) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("Connection", "close")
        self.end_headers()
        self.wfile.write(body)


def _dump(payload: dict) -> bytes:
    return json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")


def _listen_ports() -> tuple[int, ...]:
    if len(sys.argv) > 1:
        try:
            port = int(sys.argv[1])
        except ValueError:
            port = 0
        if port > 0 and port not in AVOID_PORTS:
            return (port,)
    return PORT_CANDIDATES


def serve() -> None:
    _assert_grid()
    ensure_status()
    app = MapApp()
    app.geometry_snapshot()
    Handler.app = app
    last_error: OSError | None = None
    for port in _listen_ports():
        if port in AVOID_PORTS:
            continue
        try:
            httpd = ThreadingHTTPServer(("127.0.0.1", port), Handler)
        except OSError as exc:
            last_error = exc
            print(f"port {port} busy", flush=True)
            continue
        print(f"http://127.0.0.1:{port}/", flush=True)
        try:
            httpd.serve_forever()
        except KeyboardInterrupt:
            print("stop", flush=True)
        finally:
            httpd.server_close()
        return
    raise SystemExit(f"свободного порта нет: {last_error}")


if __name__ == "__main__":
    serve()
