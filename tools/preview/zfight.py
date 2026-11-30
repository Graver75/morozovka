"""Пары дорожных треугольников с разных поверхностей, которые лежат друг на друге.

Строка: имена мешей, площадь м², Δz м, центр x,y,z.
Центр — точка look для кадра. Файлы только читаются.
"""

from __future__ import annotations

import math
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
LIVE = ROOT / "tools" / "live-map"
if str(LIVE) not in sys.path:
    sys.path.insert(0, str(LIVE))

from morozovka.mesh import GROUND, WATER  # noqa: E402
import server as live  # noqa: E402

from place import load as load_placements  # noqa: E402
from place import of_file  # noqa: E402

GRASS = GROUND[:3]
POND = WATER[:3]
MIN_AREA = 0.0001
DZ_LIMIT = 0.05
CELL = 8.0


def _paths(args: list[str]) -> list[Path]:
    found: list[Path] = []
    missing: list[str] = []
    for arg in args:
        raw = Path(arg)
        candidates = [raw]
        if not raw.is_absolute():
            candidates.append(Path.cwd() / raw)
            candidates.append(ROOT / raw)
        chosen = next((item for item in candidates if item.exists()), None)
        if chosen is None:
            stem = Path(arg).name
            if stem.lower().endswith(".dff"):
                stem = stem[:-4]
            hits = list((ROOT / "mta" / "resources").glob(f"*/models/ground/{stem.lower()}.dff"))
            if len(hits) == 1:
                found.append(hits[0])
            else:
                missing.append(arg)
            continue
        if chosen.is_dir():
            files = sorted(chosen.glob("g*.dff"))
            if not files:
                print(f"skip {chosen}: no ground dff", flush=True)
            found.extend(files)
            continue
        found.append(chosen)
    for name in missing:
        print(f"skip {name}: no file", flush=True)
    unique: list[Path] = []
    seen: set[Path] = set()
    for path in found:
        resolved = path.resolve()
        if resolved in seen:
            continue
        seen.add(resolved)
        unique.append(resolved)
    return unique


def _road_triangles(path: Path, place: dict) -> list[dict]:
    data = path.read_bytes()
    rel = place["file"]
    payload = live._mesh_from_bytes(data, rel, {"buildings": []}, 0, len(data))
    positions = payload["positions"]
    indices = payload["indices"]
    colors = payload["colors"]
    if not colors or len(colors) != len(positions):
        raise ValueError("no prelit colors")
    ox, oy, oz = place["x"], place["y"], place["z"]
    tris = []
    name = path.name
    for cursor in range(0, len(indices), 3):
        verts = []
        rgb = None
        same = True
        for slot in range(3):
            index = indices[cursor + slot]
            point = (
                positions[index * 3] + ox,
                positions[index * 3 + 1] + oy,
                positions[index * 3 + 2] + oz,
            )
            color = (
                int(colors[index * 3]),
                int(colors[index * 3 + 1]),
                int(colors[index * 3 + 2]),
            )
            if color == GRASS or color == POND:
                same = False
                break
            if rgb is None:
                rgb = color
            elif color != rgb:
                same = False
                break
            verts.append(point)
        if not same or rgb is None:
            continue
        area = abs(_signed(verts))
        if area < 1e-4:
            continue
        mean_z = (verts[0][2] + verts[1][2] + verts[2][2]) / 3
        tris.append(
            {
                "name": name,
                "surface": (name, rgb, round(mean_z, 2)),
                "pts": tuple(verts),
                "minx": min(p[0] for p in verts),
                "maxx": max(p[0] for p in verts),
                "miny": min(p[1] for p in verts),
                "maxy": max(p[1] for p in verts),
            }
        )
    return tris


def _signed(pts) -> float:
    area = 0.0
    count = len(pts)
    for index in range(count):
        x1, y1 = pts[index][0], pts[index][1]
        x2, y2 = pts[(index + 1) % count][0], pts[(index + 1) % count][1]
        area += x1 * y2 - x2 * y1
    return area * 0.5


def _ccw(pts):
    if _signed(pts) < 0:
        return (pts[0], pts[2], pts[1])
    return pts


def _left(ax, ay, bx, by, px, py) -> float:
    return (bx - ax) * (py - ay) - (by - ay) * (px - ax)


def _hit(ax, ay, bx, by, cx, cy, dx, dy):
    den = (bx - ax) * (dy - cy) - (by - ay) * (dx - cx)
    if abs(den) < 1e-12:
        return ((ax + bx) * 0.5, (ay + by) * 0.5)
    t = ((cx - ax) * (dy - cy) - (cy - ay) * (dx - cx)) / den
    return (ax + t * (bx - ax), ay + t * (by - ay))


def _clip(subject, ax, ay, bx, by):
    if not subject:
        return []
    out = []
    sx, sy = subject[-1]
    inside = _left(ax, ay, bx, by, sx, sy) >= -1e-7
    for px, py in subject:
        now = _left(ax, ay, bx, by, px, py) >= -1e-7
        if now:
            if not inside:
                out.append(_hit(sx, sy, px, py, ax, ay, bx, by))
            out.append((px, py))
        elif inside:
            out.append(_hit(sx, sy, px, py, ax, ay, bx, by))
        sx, sy, inside = px, py, now
    return out


def _overlap(a, b):
    left = [(p[0], p[1]) for p in _ccw(a)]
    right = _ccw(b)
    for index in range(3):
        ax, ay = right[index][0], right[index][1]
        bx, by = right[(index + 1) % 3][0], right[(index + 1) % 3][1]
        left = _clip(left, ax, ay, bx, by)
        if len(left) < 3:
            return 0.0, None
    area = abs(_signed([(x, y, 0.0) for x, y in left]))
    if area <= 0:
        return 0.0, None
    cx = sum(point[0] for point in left) / len(left)
    cy = sum(point[1] for point in left) / len(left)
    return area, (cx, cy)


def _plane_z(pts, x: float, y: float) -> float:
    x1, y1, z1 = pts[0]
    x2, y2, z2 = pts[1]
    x3, y3, z3 = pts[2]
    ux, uy, uz = x2 - x1, y2 - y1, z2 - z1
    vx, vy, vz = x3 - x1, y3 - y1, z3 - z1
    nz = ux * vy - uy * vx
    if abs(nz) < 1e-8:
        return (z1 + z2 + z3) / 3
    nx = uy * vz - uz * vy
    ny = uz * vx - ux * vz
    return z1 - (nx * (x - x1) + ny * (y - y1)) / nz


def _pairs(tris: list[dict]) -> list[tuple]:
    buckets: dict[tuple[int, int], list[int]] = {}
    for index, tri in enumerate(tris):
        ix0 = math.floor(tri["minx"] / CELL)
        ix1 = math.floor(tri["maxx"] / CELL)
        iy0 = math.floor(tri["miny"] / CELL)
        iy1 = math.floor(tri["maxy"] / CELL)
        for ix in range(ix0, ix1 + 1):
            for iy in range(iy0, iy1 + 1):
                buckets.setdefault((ix, iy), []).append(index)
    seen: set[tuple[int, int]] = set()
    rows = []
    for indexes in buckets.values():
        count = len(indexes)
        for i in range(count):
            for j in range(i + 1, count):
                a, b = indexes[i], indexes[j]
                if a > b:
                    a, b = b, a
                if (a, b) in seen:
                    continue
                seen.add((a, b))
                left, right = tris[a], tris[b]
                if left["surface"] == right["surface"]:
                    continue
                if left["maxx"] < right["minx"] or right["maxx"] < left["minx"]:
                    continue
                if left["maxy"] < right["miny"] or right["maxy"] < left["miny"]:
                    continue
                area, center = _overlap(left["pts"], right["pts"])
                if center is None or area < MIN_AREA:
                    continue
                z0 = _plane_z(left["pts"], center[0], center[1])
                z1 = _plane_z(right["pts"], center[0], center[1])
                dz = abs(z0 - z1)
                if dz >= DZ_LIMIT:
                    continue
                rows.append((area, dz, (center[0], center[1], (z0 + z1) * 0.5), left["name"], right["name"]))
    rows.sort(key=lambda row: (-row[0], row[3], row[4], row[2]))
    return rows


def main(argv: list[str]) -> int:
    if not argv:
        print("usage: zfight.py ground.dff ... | folder", flush=True)
        return 2
    table = load_placements(ROOT)
    tris: list[dict] = []
    for path in _paths(argv):
        place = of_file(path, table)
        if place is None:
            print(f"skip {path.name}: no placement", flush=True)
            continue
        try:
            found = _road_triangles(path, place)
        except Exception as exc:  # noqa: BLE001
            print(f"skip {path.name}: half-written ({type(exc).__name__}: {exc})", flush=True)
            continue
        if not found:
            print(f"skip {path.name}: no road triangles", flush=True)
            continue
        tris.extend(found)
    rows = _pairs(tris)
    for area, dz, center, left, right in rows:
        print(
            f"{left} {right} {area:.3f} {dz:.3f} {center[0]:.2f},{center[1]:.2f},{center[2]:.2f}",
            flush=True,
        )
    print(f"pairs {len(rows)}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
