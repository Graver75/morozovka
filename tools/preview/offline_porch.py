"""Офлайн-снимок b0048 с земли у подъездов. В игру и в браузер не входит.

Из корня проекта:

    $env:PYTHONPATH = (Get-Location).Path
    .\\.venv\\Scripts\\python.exe tools\\preview\\offline_porch.py

Пишет tools/live-map/shots/b0048-porch.png.
DFF только читается. Если рядом лежит dff.lock, берётся уже записанный файл,
склейка не ждётся. Кусты и лампа 3785 читаются из gta3.img в память процесса.
13450 не рисуется: ступени уже в меше. Байты архива никуда не пишутся.
"""

from __future__ import annotations

import math
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
LIVE = ROOT / "tools" / "live-map"
if str(LIVE) not in sys.path:
    sys.path.insert(0, str(LIVE))

import server as live  # noqa: E402
from PIL import Image, ImageDraw  # noqa: E402

REL = "models/buildings/b0048.dff"
OUT = LIVE / "shots" / "b0048-porch.png"
WIDTH = 1280
HEIGHT = 720
HFOV = 74.0
NEAR = 0.25
EYE_Z = 1.75
# Низ стены выше середины, чтобы кромка газона и бордюр не схлопывались в нитку.
GROUND_Y = 0.40

# Вершины дома после покраски белые. Тон здесь — от имени текстуры.
TONES = {
    "b0048_bed": (86, 150, 64),
    "b0048_base4": (198, 196, 188),
    "b0048_mosaic_g7": (58, 118, 70),
    "b0048_mosaic_w5": (162, 164, 158),
    "b0048_blank": (55, 82, 52),
    "b0048_seam": (62, 78, 68),
    "b0048_canopy": (206, 204, 196),
    "b0048_doorgta": (86, 58, 44),
    "b0048_pipe": (198, 154, 46),
    "b0048_win3b": (156, 190, 202),
    "b0048_win2b": (156, 190, 202),
    "b0048_grille": (54, 62, 56),
    "b0048_aca": (186, 192, 196),
    "b0048_acc": (206, 210, 214),
    "bld_roof": (96, 98, 100),
    "b0048_lamp": (214, 216, 210),
}
BUSH_FLAT = (70, 138, 58)
LAMP_FLAT = (220, 220, 210)
WALL_FLAT = (168, 170, 164)
BG = (14, 18, 14)


def tone(name: str) -> tuple[int, int, int]:
    key = name.lower()
    found = TONES.get(key)
    if found:
        return found
    if "bed" in key or "grass" in key:
        return TONES["b0048_bed"]
    if "base" in key or "plinth" in key:
        return TONES["b0048_base4"]
    if "white" in key or "mosaic_w" in key:
        return TONES["b0048_mosaic_w5"]
    if "mosaic" in key or "blank" in key:
        return TONES["b0048_mosaic_g7"]
    if "win" in key:
        return TONES["b0048_win3b"]
    if "door" in key:
        return TONES["b0048_doorgta"]
    if "pipe" in key:
        return TONES["b0048_pipe"]
    if "roof" in key:
        return TONES["bld_roof"]
    return WALL_FLAT


def scale(rgb: tuple[int, int, int], factor: float) -> tuple[int, int, int]:
    return tuple(max(0, min(255, int(channel * factor))) for channel in rgb)  # type: ignore[return-value]


def lit(rgb: tuple[int, int, int], nx: float, ny: float, nz: float, light: tuple[float, float, float]) -> tuple[int, int, int]:
    length = math.hypot(nx, ny, nz)
    if length < 1e-8:
        return scale(rgb, 0.86)
    ndot = abs(nx * light[0] + ny * light[1] + nz * light[2]) / length
    return scale(rgb, 0.60 + 0.40 * ndot)


def foliage(red: int, green: int, blue: int) -> tuple[int, int, int]:
    """Серый предраскрас куста GTA переводится в зелёный, яркость листа сохраняется."""
    raw = (red + green + blue) / (3 * 255)
    if raw < 0:
        raw = 0.0
    elif raw > 1:
        raw = 1.0
    bright = 0.42 + 0.78 * raw
    return scale((58, 168, 52), bright)


def clusters(points: list[tuple[float, float, float]], radius: float) -> list[tuple[float, float, float]]:
    groups: list[list[tuple[float, float, float]]] = []
    limit = radius * radius
    for point in points:
        for group in groups:
            anchor = group[0]
            if (point[0] - anchor[0]) ** 2 + (point[1] - anchor[1]) ** 2 <= limit:
                group.append(point)
                break
        else:
            groups.append([point])
    centers = []
    for group in groups:
        count = len(group)
        centers.append(
            (
                sum(item[0] for item in group) / count,
                sum(item[1] for item in group) / count,
                sum(item[2] for item in group) / count,
            )
        )
    return centers


def _centroids(positions, indices, materials, name: str) -> list[tuple[float, float, float]]:
    found = []
    for tri in range(len(materials)):
        if materials[tri] != name:
            continue
        sx = sy = sz = 0.0
        for slot in range(3):
            index = indices[tri * 3 + slot]
            sx += positions[index * 3]
            sy += positions[index * 3 + 1]
            sz += positions[index * 3 + 2]
        found.append((sx / 3, sy / 3, sz / 3))
    return found


def _project_y(eye, look, point) -> float:
    forward, right, up = basis(eye, look)
    tan_h = math.tan(math.radians(HFOV) * 0.5)
    tan_v = tan_h * HEIGHT / WIDTH
    hit = project(point[0], point[1], point[2], eye, forward, right, up, tan_h, tan_v)
    if hit is None:
        return float(HEIGHT)
    return hit[1]


def _look_at_ground(eye, ground, target_y: float) -> float:
    """Высота точки взгляда, при которой низ стены садится на target_y."""
    lo, hi = 0.3, 14.0
    for _ in range(20):
        mid = (lo + hi) * 0.5
        py = _project_y(eye, (ground[0], ground[1], mid), ground)
        # Взгляд выше — точка у земли уезжает вниз по кадру.
        if py < target_y:
            lo = mid
        else:
            hi = mid
    return (lo + hi) * 0.5


def entrance_view(positions, indices, materials, house_verts: int) -> dict:
    """Камера с земли в средний просвет между подъездами. В кадр входят обе лестницы."""
    doors = clusters(_centroids(positions, indices, materials, "b0048_doorgta"), 3.5)
    beds = _centroids(positions, indices, materials, "b0048_bed")
    if len(doors) < 2:
        raise SystemExit("в DFF не разобрать подъезды")
    count = max(1, house_verts)
    vx = sum(positions[index * 3] for index in range(count)) / count
    vy = sum(positions[index * 3 + 1] for index in range(count)) / count
    ends = _farthest(doors)
    axis = (ends[1][0] - ends[0][0], ends[1][1] - ends[0][1])
    span = math.hypot(axis[0], axis[1]) or 1.0
    along = (axis[0] / span, axis[1] / span)
    door_x = sum(item[0] for item in doors) / len(doors)
    door_y = sum(item[1] for item in doors) / len(doors)
    outward = (door_x - vx, door_y - vy)
    outward = (
        outward[0] - along[0] * (outward[0] * along[0] + outward[1] * along[1]),
        outward[1] - along[1] * (outward[0] * along[0] + outward[1] * along[1]),
    )
    length = math.hypot(outward[0], outward[1]) or 1.0
    outward = (outward[0] / length, outward[1] / length)
    ordered = sorted(doors, key=lambda item: _along(item, doors[0], along))
    gap = len(ordered) // 2 - 1
    left_door, right_door = ordered[gap], ordered[gap + 1]
    niche = (
        (left_door[0] + right_door[0]) * 0.5,
        (left_door[1] + right_door[1]) * 0.5,
        0.2,
    )
    gap_m = math.hypot(right_door[0] - left_door[0], right_door[1] - left_door[1])
    # Лестница ближе к камере, чем дверь, поэтому край считается на её выносе.
    edge = gap_m * 0.5 + 1.45
    stair_out = 2.5
    dist = edge / (math.tan(math.radians(HFOV) * 0.5) * 0.90) + stair_out
    half = edge + stair_out
    eye = (niche[0] + outward[0] * dist, niche[1] + outward[1] * dist, EYE_Z)
    ground = (niche[0], niche[1], 0.06)
    look_z = _look_at_ground(eye, ground, GROUND_Y * HEIGHT)
    look = (niche[0], niche[1], look_z)
    return {
        "eye": eye,
        "look": look,
        "niche": niche,
        "outward": outward,
        "along": along,
        "keep": half + 6.0,
        "dist": dist,
        "beds": len(beds),
        "doors": len(doors),
        "gap_m": gap_m,
    }


def _along(point, origin, axis) -> float:
    return (point[0] - origin[0]) * axis[0] + (point[1] - origin[1]) * axis[1]


def _farthest(points):
    best = -1.0
    pair = (points[0], points[-1])
    for index, left in enumerate(points):
        for right in points[index + 1 :]:
            dist = (left[0] - right[0]) ** 2 + (left[1] - right[1]) ** 2
            if dist > best:
                best = dist
                pair = (left, right)
    return pair


def basis(eye, look):
    fx, fy, fz = look[0] - eye[0], look[1] - eye[1], look[2] - eye[2]
    flen = math.hypot(fx, fy, fz) or 1.0
    forward = (fx / flen, fy / flen, fz / flen)
    rx, ry, rz = forward[1], -forward[0], 0.0
    rlen = math.hypot(rx, ry, rz) or 1.0
    right = (rx / rlen, ry / rlen, rz / rlen)
    up = (
        forward[1] * right[2] - forward[2] * right[1],
        forward[2] * right[0] - forward[0] * right[2],
        forward[0] * right[1] - forward[1] * right[0],
    )
    if up[2] < 0:
        right = (-right[0], -right[1], -right[2])
        up = (-up[0], -up[1], -up[2])
    return forward, right, up


def _cross(ax, ay, az, bx, by, bz):
    return (ay * bz - az * by, az * bx - ax * bz, ax * by - ay * bx)


def _clip_axis(points, limit, axis, keep_small):
    if not points:
        return []
    output = []
    px, py = points[-1]
    prev = px if axis == 0 else py
    prev_in = prev <= limit if keep_small else prev >= limit
    for x, y in points:
        cur = x if axis == 0 else y
        cur_in = cur <= limit if keep_small else cur >= limit
        if cur_in != prev_in and cur != prev:
            t = (limit - prev) / (cur - prev)
            output.append((px + (x - px) * t, py + (y - py) * t))
        if cur_in:
            output.append((x, y))
        px, py, prev, prev_in = x, y, cur, cur_in
    return output


def clip_screen(poly):
    margin = 32
    poly = _clip_axis(poly, WIDTH + margin, 0, True)
    poly = _clip_axis(poly, -margin, 0, False)
    poly = _clip_axis(poly, HEIGHT + margin, 1, True)
    poly = _clip_axis(poly, -margin, 1, False)
    return poly


def project(x, y, z, eye, forward, right, up, tan_h, tan_v):
    dx, dy, dz = x - eye[0], y - eye[1], z - eye[2]
    depth = dx * forward[0] + dy * forward[1] + dz * forward[2]
    if depth < NEAR:
        return None
    sx = dx * right[0] + dy * right[1] + dz * right[2]
    sy = dx * up[0] + dy * up[1] + dz * up[2]
    px = (0.5 + 0.5 * (sx / depth) / tan_h) * WIDTH
    py = (0.5 - 0.5 * (sy / depth) / tan_v) * HEIGHT
    return px, py, depth


def _sample(tex: tuple[int, int, bytes], u: float, v: float) -> tuple[int, int, int]:
    width, height, data = tex
    u = u - math.floor(u)
    v = v - math.floor(v)
    x = min(width - 1, int(u * width))
    y = min(height - 1, int(v * height))
    index = (y * width + x) * 4
    return data[index], data[index + 1], data[index + 2]


def _shade(nx: float, ny: float, nz: float, light: tuple[float, float, float]) -> float:
    length = math.hypot(nx, ny, nz)
    if length < 1e-8:
        return 0.86
    ndot = abs(nx * light[0] + ny * light[1] + nz * light[2]) / length
    return 0.60 + 0.40 * ndot


def _raster(image, depth, verts, color_at) -> None:
    """Три вершины (x, y, z, ...). Ближний пиксель перекрывает дальний."""
    xs = [vert[0] for vert in verts]
    ys = [vert[1] for vert in verts]
    min_x = max(0, int(min(xs)))
    max_x = min(WIDTH - 1, int(max(xs)) + 1)
    min_y = max(0, int(min(ys)))
    max_y = min(HEIGHT - 1, int(max(ys)) + 1)
    if max_x < min_x or max_y < min_y:
        return
    x0, y0, z0 = verts[0][0], verts[0][1], verts[0][2]
    x1, y1, z1 = verts[1][0], verts[1][1], verts[1][2]
    x2, y2, z2 = verts[2][0], verts[2][1], verts[2][2]
    den = (y1 - y2) * (x0 - x2) + (x2 - x1) * (y0 - y2)
    if abs(den) < 1e-4:
        return
    pixels = image.load()
    for y in range(min_y, max_y + 1):
        for x in range(min_x, max_x + 1):
            w0 = ((y1 - y2) * (x - x2) + (x2 - x1) * (y - y2)) / den
            w1 = ((y2 - y0) * (x - x2) + (x0 - x2) * (y - y2)) / den
            w2 = 1.0 - w0 - w1
            if w0 < -0.001 or w1 < -0.001 or w2 < -0.001:
                continue
            z = w0 * z0 + w1 * z1 + w2 * z2
            slot = y * WIDTH + x
            if z >= depth[slot]:
                continue
            color = color_at(w0, w1, w2)
            if color is None:
                continue
            depth[slot] = z
            pixels[x, y] = color


def _bed_texture() -> tuple[int, int, bytes]:
    from rwfury import Txd

    path = live.RESOURCE / "models" / "buildings" / "shared.txd"
    txd = Txd.from_bytes(path.read_bytes())
    for texture in txd.textures:
        label = str(getattr(texture, "name", "") or "").split("\x00", 1)[0]
        if label.lower() != "b0048_bed":
            continue
        raw = texture.to_rgba()
        mips = raw[0] if isinstance(raw, tuple) else raw
        return int(texture.width), int(texture.height), bytes(mips[0])
    raise SystemExit("в shared.txd нет b0048_bed")


def _label(texture) -> str:
    return str(getattr(texture, "name", "") or "").split("\x00", 1)[0]


def _img_texture(img, txd_name: str, tex_name: str, cache: dict) -> tuple[int, int, bytes] | None:
    from rwfury import Txd

    key = (txd_name, tex_name.lower())
    if key in cache:
        return cache[key]
    txd = Txd.from_bytes(img.read(txd_name + ".txd"))
    found = None
    for texture in txd.textures:
        if _label(texture).lower() != tex_name.lower():
            continue
        raw = texture.to_rgba()
        mips = raw[0] if isinstance(raw, tuple) else raw
        found = (int(texture.width), int(texture.height), bytes(mips[0]))
        break
    cache[key] = found
    return found


def _bush_world(payload) -> list[tuple]:
    """Кусты с UV и листвой из gta3.img. Байты архива остаются в памяти."""
    from rwfury import Dff, Img

    txd_of = {760: "badlands", 647: "gta_proc_bush"}
    placement = payload.get("placement") or {}
    raw = live._props_bytes(REL)
    if not raw or not placement:
        return []
    img = Img.from_file(str(live._GTA_IMG))
    cache: dict = {}
    meshes: dict[int, tuple] = {}
    px = float(placement["x"])
    py = float(placement["y"])
    pz = float(placement["z"])
    brz = float(placement.get("rz") or 0)
    turn = math.radians(-brz)
    tc, ts = math.cos(turn), math.sin(turn)
    found = []
    for obj in live._map_objects(raw.decode("utf-8", errors="replace")):
        model = obj["model"]
        if model not in txd_of:
            continue
        dx, dy, dz = obj["x"] - px, obj["y"] - py, obj["z"] - pz
        if math.hypot(dx, dy) > live._PROP_NEAR:
            continue
        if model not in meshes:
            dff = Dff.from_bytes(img.read(live._prop_name(model) + ".dff"))
            geometry = dff.geometries[0]
            coords = list(geometry.texcoord_sets[0])
            names = [
                str(getattr(material, "texture_name", "") or "").split("\x00", 1)[0]
                for material in geometry.materials
            ]
            vertices = list(geometry.vertices)
            if dff.atomics:
                linear = live._frame_world(dff.frames, int(dff.atomics[0].frame_index), {}, set())
                vertices = [
                    live._transform_point(linear, float(vertex[0]), float(vertex[1]), float(vertex[2]))
                    for vertex in vertices
                ]
            triangles = live._triangle_indices(geometry, len(vertices))
            meshes[model] = (vertices, coords, names, triangles)
        vertices, coords, names, triangles = meshes[model]
        ox = dx * tc - dy * ts
        oy = dx * ts + dy * tc
        spin = math.radians(obj["rz"] - brz)
        c, s = math.cos(spin), math.sin(spin)
        scale = float(obj["scale"])
        for a, b, c_index, material in triangles:
            tex_name = names[material] if 0 <= material < len(names) else (names[0] if names else "")
            tex = _img_texture(img, txd_of[model], tex_name, cache) if tex_name else None
            if tex is None:
                continue
            tri = []
            for index in (a, b, c_index):
                x, y, z = vertices[index]
                x, y, z = x * scale, y * scale, z * scale
                wx = x * c - y * s + ox
                wy = x * s + y * c + oy
                wz = z + dz
                u, v = coords[index]
                tri.append((wx, wy, wz, float(u), float(v)))
            found.append((tri, tex))
    return found


def _avg(colors, a, b, c):
    red = green = blue = 0
    for index in (a, b, c):
        red += int(colors[index * 3])
        green += int(colors[index * 3 + 1])
        blue += int(colors[index * 3 + 2])
    return red // 3, green // 3, blue // 3


def build_batch(payload, view) -> tuple[list, dict]:
    positions = payload["positions"]
    indices = payload["indices"]
    materials = payload["materials"]
    colors = payload["colors"]
    eye = view["eye"]
    forward, right, up = basis(eye, view["look"])
    if up[2] < 0.2:
        raise SystemExit("камера легла на бок")
    outward = view["outward"]
    light_x = outward[0] * 0.55 + 0.0
    light_y = outward[1] * 0.55
    light_z = 0.95
    light_len = math.hypot(light_x, light_y, light_z) or 1.0
    light = (light_x / light_len, light_y / light_len, light_z / light_len)
    tan_h = math.tan(math.radians(HFOV) * 0.5)
    tan_v = tan_h * HEIGHT / WIDTH
    niche = view["niche"]
    keep = view["keep"]
    keep2 = keep * keep
    house_tris = view["house_tris"]
    uvs = payload["uvs"]
    batch = []
    stats = {"bed": 0, "base": 0, "bush": 0, "lamp": 0, "drawn": 0, "house": 0, "grass": [], "curb": []}

    def accept(x, y):
        return (x - niche[0]) ** 2 + (y - niche[1]) ** 2 <= keep2

    for tri in range(len(materials)):
        a = indices[tri * 3]
        b = indices[tri * 3 + 1]
        c = indices[tri * 3 + 2]
        ax, ay, az = positions[a * 3], positions[a * 3 + 1], positions[a * 3 + 2]
        bx, by, bz = positions[b * 3], positions[b * 3 + 1], positions[b * 3 + 2]
        cx, cy, cz = positions[c * 3], positions[c * 3 + 1], positions[c * 3 + 2]
        if not (accept(ax, ay) or accept(bx, by) or accept(cx, cy)):
            continue
        pa = project(ax, ay, az, eye, forward, right, up, tan_h, tan_v)
        pb = project(bx, by, bz, eye, forward, right, up, tan_h, tan_v)
        pc = project(cx, cy, cz, eye, forward, right, up, tan_h, tan_v)
        if pa is None or pb is None or pc is None:
            continue
        area = (pb[0] - pa[0]) * (pc[1] - pa[1]) - (pc[0] - pa[0]) * (pb[1] - pa[1])
        if abs(area) < 0.12:
            continue
        xs = (pa[0], pb[0], pc[0])
        ys = (pa[1], pb[1], pc[1])
        if max(xs) < 0 or max(ys) < 0 or min(xs) >= WIDTH or min(ys) >= HEIGHT:
            continue
        name = materials[tri] if tri < house_tris else ""
        nx, ny, nz = _cross(bx - ax, by - ay, bz - az, cx - ax, cy - ay, cz - az)
        shade = _shade(nx, ny, nz, light)
        if name == "b0048_bed":
            stats["grass"].append(
                (
                    (
                        (pa[0], pa[1], pa[2], uvs[a * 2], uvs[a * 2 + 1]),
                        (pb[0], pb[1], pb[2], uvs[b * 2], uvs[b * 2 + 1]),
                        (pc[0], pc[1], pc[2], uvs[c * 2], uvs[c * 2 + 1]),
                    ),
                    shade,
                )
            )
            stats["bed"] += 1
            continue
        if not name:
            cz_mid = (az + bz + cz) / 3
            if cz_mid < 1.5:
                stats["bush"] += 1
                continue
        if name:
            rgb = (232, 228, 216) if name == "b0048_base4" and max(az, bz, cz) <= 0.17 else tone(name)
            kind = "base" if name == "b0048_base4" else ""
        else:
            if colors and len(colors) == len(positions):
                rgb = _avg(colors, a, b, c)
            else:
                rgb = LAMP_FLAT
            kind = "lamp"
        rgb = lit(rgb, nx, ny, nz, light)
        poly = [(pa[0], pa[1]), (pb[0], pb[1]), (pc[0], pc[1])]
        if min(xs) < -32 or min(ys) < -32 or max(xs) > WIDTH + 32 or max(ys) > HEIGHT + 32:
            poly = clip_screen(poly)
            if len(poly) < 3:
                continue
        depth = (pa[2] + pb[2] + pc[2]) / 3
        if name == "b0048_base4" and max(az, bz, cz) <= 0.17:
            stats["curb"].append(((pa[0], pa[1], pa[2]), (pb[0], pb[1], pb[2]), (pc[0], pc[1], pc[2]), rgb))
        batch.append((depth, poly, rgb))
        stats["drawn"] += 1
        if kind:
            stats[kind] += 1
        elif name:
            stats["house"] += 1
    batch.sort(key=lambda item: item[0], reverse=True)
    return batch, stats


def _project_bush(tri, view):
    eye = view["eye"]
    forward, right, up = basis(eye, view["look"])
    tan_h = math.tan(math.radians(HFOV) * 0.5)
    tan_v = tan_h * HEIGHT / WIDTH
    screen = []
    for x, y, z, u, v in tri:
        hit = project(x, y, z, eye, forward, right, up, tan_h, tan_v)
        if hit is None:
            return None
        screen.append((hit[0], hit[1], hit[2], u, v))
    return screen


def _cover_garden(image, stats, bushes, bed_tex) -> None:
    depth = [1.0e9] * (WIDTH * HEIGHT)
    for verts, shade in stats["grass"]:
        def color_at(w0, w1, w2, verts=verts, shade=shade):
            u = w0 * verts[0][3] + w1 * verts[1][3] + w2 * verts[2][3]
            v = w0 * verts[0][4] + w1 * verts[1][4] + w2 * verts[2][4]
            red, green, blue = _sample(bed_tex, u, v)
            return (
                max(0, min(255, int(red * shade))),
                max(0, min(255, int(green * shade))),
                max(0, min(255, int(blue * shade))),
            )

        _raster(image, depth, verts, color_at)
    for a, b, c, rgb in stats["curb"]:
        _raster(image, depth, (a, b, c), lambda _w0, _w1, _w2, rgb=rgb: rgb)
    for tri, tex in bushes:
        def leaf(w0, w1, w2, tri=tri, tex=tex):
            u = w0 * tri[0][3] + w1 * tri[1][3] + w2 * tri[2][3]
            v = w0 * tri[0][4] + w1 * tri[1][4] + w2 * tri[2][4]
            red, green, blue = _sample(tex, u, v)
            if red + green + blue < 24:
                return None
            return red, green, blue

        _raster(image, depth, tri, leaf)


def paint(batch) -> Image.Image:
    image = Image.new("RGB", (WIDTH, HEIGHT), BG)
    draw = ImageDraw.Draw(image)
    for _depth, poly, rgb in batch:
        draw.polygon(poly, fill=rgb)
    return image


def load_payload() -> tuple:
    path = live.RESOURCE / "models" / "buildings" / "b0048.dff"
    lock = path.parent / "dff.lock"
    if lock.exists():
        print("dff.lock есть, читаю записанный DFF, склейку не жду", flush=True)
    if not path.is_file():
        raise SystemExit(f"нет {path}")
    data = path.read_bytes()
    payload = live._mesh_from_bytes(data, REL, {"buildings": []}, 0, len(data))
    house_tris = len(payload["materials"])
    house_verts = len(payload["positions"]) // 3
    if len(payload["colors"]) != len(payload["positions"]):
        payload["colors"] = [255, 255, 255] * (len(payload["positions"]) // 3)
    payload["placement"] = live._placement_for(REL)
    if not payload["placement"]:
        raise SystemExit("нет постановки b0048")
    added = live._attach_props(payload, REL)
    return payload, house_tris, house_verts, added


def count_skip(placement) -> int:
    raw = live._props_bytes(REL)
    if not raw:
        return 0
    skipped = 0
    px, py = float(placement["x"]), float(placement["y"])
    for obj in live._map_objects(raw.decode("utf-8", errors="replace")):
        if obj["model"] not in live._PROP_SKIP:
            continue
        if math.hypot(obj["x"] - px, obj["y"] - py) <= live._PROP_NEAR:
            skipped += 1
    return skipped


def main() -> None:
    started = time.perf_counter()
    payload, house_tris, house_verts, added = load_payload()
    skipped = count_skip(payload["placement"])
    view = entrance_view(payload["positions"], payload["indices"], payload["materials"], house_verts)
    view["house_tris"] = house_tris
    batch, stats = build_batch(payload, view)
    image = paint(batch)
    bushes = []
    for tri, tex in _bush_world(payload):
        screen = _project_bush(tri, view)
        if screen is not None:
            bushes.append((screen, tex))
    _cover_garden(image, stats, bushes, _bed_texture())
    OUT.parent.mkdir(parents=True, exist_ok=True)
    image.save(OUT, format="PNG", compress_level=3)
    raw = image.tobytes()
    colored = 0
    content_top = HEIGHT
    content_bottom = 0
    for y in range(0, HEIGHT, 2):
        row = y * WIDTH * 3
        hit = False
        for x in range(0, WIDTH * 3, 24):
            i = row + x
            if raw[i] + raw[i + 1] + raw[i + 2] > 48:
                colored += 1
                hit = True
        if hit:
            content_top = min(content_top, y)
            content_bottom = y
    eye, look = view["eye"], view["look"]
    print(
        f"png {OUT}",
        flush=True,
    )
    print(
        f"камера eye {eye[0]:.2f},{eye[1]:.2f},{eye[2]:.2f} "
        f"look {look[0]:.2f},{look[1]:.2f},{look[2]:.2f} "
        f"дистанция {view['dist']:.1f} м fov {HFOV:.0f}",
        flush=True,
    )
    print(
        f"подъездов {view['doors']}, просвет {view['gap_m']:.1f} м, "
        f"пропсов {added}, пропущено 13450: {skipped}",
        flush=True,
    )
    print(
        f"треугольники кадр {stats['drawn']}: трава {stats['bed']}, "
        f"цоколь {stats['base']}, кусты {stats['bush']}, лампа {stats['lamp']}, "
        f"стены {stats['house']}",
        flush=True,
    )
    print(
        f"фасад y {content_top}..{content_bottom} из {HEIGHT}, "
        f"{time.perf_counter() - started:.1f} с",
        flush=True,
    )
    if colored < 80 or stats["bed"] < 1 or stats["bush"] < 1:
        raise SystemExit("в кадре нет травы или кустов")


if __name__ == "__main__":
    main()
