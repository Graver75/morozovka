"""Запись DFF, COL и белой текстуры, которые читает GTA San Andreas."""

from __future__ import annotations

import io
import struct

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
    RW_STRUCT,
    RW_TEXTURE_DICTIONARY,
    RW_TEXTURE_NATIVE,
    RwBinaryWriter,
)
from rwfury.txd import D3DFMT_X8R8G8B8, RASTER_888, Txd

from morozovka.mesh import Mesh

RW_VERSION = 0x1803FFFF
MAX_VERTS = 48000
GEO_FLAGS = GEO_POSITIONS | GEO_TEXTURED | GEO_PRELIT | GEO_NORMALS | GEO_MODULATE_COLOR


def _native_rgba(name: str, rgba: bytes, width: int, height: int) -> bytes:
    if len(rgba) != width * height * 4:
        raise RuntimeError(f"{name}: rgba {len(rgba)} не {width}x{height}")
    pixels = bytearray()
    for index in range(0, len(rgba), 4):
        red, green, blue, _alpha = rgba[index : index + 4]
        pixels += bytes((blue, green, red, 255))
    body = struct.pack("<I", 9)
    body += struct.pack("<I", 0x1102)
    body += name.encode("ascii").ljust(32, b"\x00")
    body += b"\x00" * 32
    body += struct.pack("<II", RASTER_888, D3DFMT_X8R8G8B8)
    body += struct.pack("<HH", width, height)
    body += struct.pack("<BBBB", 32, 1, 4, 0)
    body += struct.pack("<I", len(pixels))
    body += pixels
    return _chunk(RW_TEXTURE_NATIVE, _chunk(RW_STRUCT, body))


def _texture_top(texture) -> bytes:
    raw = texture.to_rgba()
    mips = raw[0] if isinstance(raw, tuple) else raw
    top = mips[0]
    if not isinstance(top, (bytes, bytearray)):
        raise RuntimeError(f"{texture.name}: нет верхнего уровня")
    return bytes(top)


def _iter_chunks(data: bytes):
    offset = 0
    while offset + 12 <= len(data):
        chunk_id, size, version = struct.unpack_from("<III", data, offset)
        end = offset + 12 + size
        if end > len(data):
            raise RuntimeError("обрезанный кусок txd")
        yield chunk_id, data[offset:end], data[offset + 12 : end]
        offset = end
    if offset != len(data):
        raise RuntimeError("txd не разобран до конца")


def merge_txd(
    existing: bytes,
    extra: list[tuple[str, int, int, bytes]],
    replace: frozenset[str] | set[str] | None = None,
) -> bytes:
    """Дописать картинки. Старые куски копируются; имена из replace подменяются."""
    parsed = Txd.from_bytes(existing)
    old = {texture.name: _texture_top(texture) for texture in parsed.textures}
    dictionary = next(_iter_chunks(existing))
    if dictionary[0] != RW_TEXTURE_DICTIONARY:
        raise RuntimeError("это не txd")
    parts = list(_iter_chunks(dictionary[2]))
    if not parts or parts[0][0] != RW_STRUCT:
        raise RuntimeError("в txd нет списка")
    natives = [raw for chunk_id, raw, _payload in parts[1:]]
    if len(natives) != len(parsed.textures):
        raise RuntimeError("число текстур не сходится")
    have = set(old)
    index_of = {texture.name: index for index, texture in enumerate(parsed.textures)}
    force = frozenset(replace or ())
    added = []
    replaced = []
    for name, width, height, rgba in extra:
        native = _native_rgba(name, rgba, width, height)
        if name in have:
            if name not in force:
                continue
            natives[index_of[name]] = native
            replaced.append((name, width, height, rgba))
            continue
        natives.append(native)
        added.append((name, width, height, rgba))
    listing = _chunk(RW_STRUCT, struct.pack("<HH", len(natives), 2)) + b"".join(natives)
    data = _chunk(RW_TEXTURE_DICTIONARY, listing)
    check = Txd.from_bytes(data)
    seen = {texture.name: texture for texture in check.textures}
    if set(old) - set(seen):
        raise RuntimeError("из txd пропала старая текстура")
    for name, rgba in old.items():
        if name in force:
            continue
        if _texture_top(seen[name]) != rgba:
            raise RuntimeError(f"{name}: пиксели после дописи другие")
    for name, width, height, rgba in added + replaced:
        texture = seen[name]
        if texture.width != width or texture.height != height or _texture_top(texture) != rgba:
            raise RuntimeError(f"{name}: новая картинка не читается")
    return data


def write_txd(name: str = "moro_white") -> bytes:
    width = height = 8
    pixels = b"\xff\xff\xff\xff" * (width * height)
    body = struct.pack("<I", 9)
    body += struct.pack("<I", 0x1102)
    body += name.encode("ascii").ljust(32, b"\x00")
    body += b"\x00" * 32
    body += struct.pack("<II", RASTER_888, D3DFMT_X8R8G8B8)
    body += struct.pack("<HH", width, height)
    body += struct.pack("<BBBB", 32, 1, 4, 0)
    body += struct.pack("<I", len(pixels))
    body += pixels
    native = _chunk(RW_STRUCT, body) 
    native = _chunk(RW_TEXTURE_NATIVE, native)
    listing = _chunk(RW_STRUCT, struct.pack("<HH", 1, 2)) + native
    data = _chunk(RW_TEXTURE_DICTIONARY, listing)
    parsed = Txd.from_bytes(data)
    if len(parsed.textures) != 1 or parsed.textures[0].name != name:
        raise RuntimeError("белая текстура не читается обратно")
    return data


def _chunk(chunk_id: int, payload: bytes) -> bytes:
    return struct.pack("<III", chunk_id, len(payload), RW_VERSION) + payload


def write_col(name: str, model_id: int, boxes: list[tuple[float, float, float, float, float, float]]) -> bytes:
    model = ColModel(name=name[:21], model_id=model_id, version=3)
    surface = ColSurface(material=5)
    for box in boxes:
        model.boxes.append(
            ColBox(
                min=(box[0], box[1], box[2]),
                max=(box[3], box[4], box[5]),
                surface=surface,
            )
        )
        _add_box_faces(model, box)
    xs0 = [box[0] for box in boxes]
    ys0 = [box[1] for box in boxes]
    zs0 = [box[2] for box in boxes]
    xs1 = [box[3] for box in boxes]
    ys1 = [box[4] for box in boxes]
    zs1 = [box[5] for box in boxes]
    min_point = (min(xs0), min(ys0), min(zs0))
    max_point = (max(xs1), max(ys1), max(zs1))
    center = tuple((a + b) * 0.5 for a, b in zip(min_point, max_point))
    radius = max(
        _distance(center, corner)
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
    return archive.to_bytes()


def _add_box_faces(model: ColModel, box: tuple[float, float, float, float, float, float]) -> None:
    x0, y0, z0, x1, y1, z1 = box
    base = len(model.vertices)
    model.vertices.extend(
        (
            (x0, y0, z0),
            (x1, y0, z0),
            (x1, y1, z0),
            (x0, y1, z0),
            (x0, y0, z1),
            (x1, y0, z1),
            (x1, y1, z1),
            (x0, y1, z1),
        )
    )
    for a, b, c, d in (
        (0, 1, 2, 3),
        (4, 7, 6, 5),
        (0, 4, 5, 1),
        (1, 5, 6, 2),
        (2, 6, 7, 3),
        (3, 7, 4, 0),
    ):
        model.faces.append(ColFace(base + a, base + b, base + c, 5, 0))
        model.faces.append(ColFace(base + a, base + c, base + d, 5, 0))


def _distance(a, b) -> float:
    return ((a[0] - b[0]) ** 2 + (a[1] - b[1]) ** 2 + (a[2] - b[2]) ** 2) ** 0.5


def write_dff(name: str, mesh: Mesh, collision: bytes, texture: str = "moro_white") -> bytes:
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
    chunks = _chunks(mesh)
    if len(chunks) != 1:
        raise RuntimeError(f"{name}: в модели должна быть одна геометрия, получилось {len(chunks)}")
    geometry = _geometry(chunks[0], texture)
    dff.atomics.append(DffAtomic(frame_index=0, geometry_index=0, flags=5))
    dff.geometries.append(geometry)
    dff.collision = CollisionData(raw=collision)
    buffer = io.BytesIO()
    dff._write(RwBinaryWriter(buffer))
    data = buffer.getvalue()
    _check_roundtrip(name, dff, data)
    return data


def _chunks(mesh: Mesh) -> list[dict]:
    chunks = []
    mapping: dict[int, int] = {}
    positions: list[tuple[float, float, float]] = []
    normals: list[tuple[float, float, float]] = []
    uvs: list[tuple[float, float]] = []
    colors: list[tuple[int, int, int, int]] = []
    triangles: list[tuple[int, int, int, tuple[int, int, int, int]]] = []

    def flush() -> None:
        nonlocal mapping, positions, normals, uvs, colors, triangles
        if triangles:
            chunks.append(
                {
                    "positions": positions,
                    "normals": normals,
                    "uvs": uvs,
                    "colors": colors,
                    "triangles": triangles,
                }
            )
        mapping = {}
        positions, normals, uvs, colors, triangles = [], [], [], [], []

    indices = mesh.indices
    for cursor in range(0, len(indices), 3):
        corners = indices[cursor : cursor + 3]
        extra = sum(1 for index in corners if index not in mapping)
        if positions and len(positions) + extra > MAX_VERTS:
            flush()
        local = []
        for index in corners:
            if index not in mapping:
                mapping[index] = len(positions)
                positions.append(mesh.positions[index])
                normals.append(mesh.normals[index])
                uvs.append(mesh.uvs[index])
                colors.append(mesh.colors[index])
            local.append(mapping[index])
        triangles.append((local[0], local[1], local[2], colors[local[0]]))
    flush()
    if not chunks:
        raise RuntimeError("пустая сетка плитки")
    return chunks


def _geometry(chunk: dict, texture: str) -> DffGeometry:
    palette: list[tuple[int, int, int, int]] = []
    for _a, _b, _c, color in chunk["triangles"]:
        if color not in palette:
            palette.append(color)
    triangles = []
    splits: dict[int, list[int]] = {index: [] for index in range(len(palette))}
    for a, b, c, color in chunk["triangles"]:
        material = palette.index(color)
        triangles.append((a, b, c, material))
        splits[material].extend((a, b, c))
    positions = chunk["positions"]
    sphere = _sphere(positions)
    geometry = DffGeometry(
        flags=GEO_FLAGS,
        num_uv_sets=1,
        vertices=positions,
        normals=chunk["normals"],
        triangles=triangles,
        texcoord_sets=[chunk["uvs"]],
        vertex_colors=list(chunk["colors"]),
        materials=[
            DffMaterial(color=(255, 255, 255, 255), texture_name=texture, ambient=1.0, diffuse=1.0, specular=0.0)
            for _color in palette
        ],
        bounding_sphere=sphere,
        morph_targets=[
            MorphTarget(bounding_sphere=sphere, vertices=positions, normals=chunk["normals"])
        ],
        bin_mesh=BinMeshPLG(
            flags=0,
            splits=[
                BinMeshSplit(material_index=index, indices=splits[index])
                for index in range(len(palette))
                if splits[index]
            ],
        ),
    )
    return geometry


def _sphere(positions: list[tuple[float, float, float]]) -> tuple[float, float, float, float]:
    xs = [point[0] for point in positions]
    ys = [point[1] for point in positions]
    zs = [point[2] for point in positions]
    center = ((min(xs) + max(xs)) * 0.5, (min(ys) + max(ys)) * 0.5, (min(zs) + max(zs)) * 0.5)
    radius = max(_distance(center, point) for point in positions)
    # Сферу не урезаем: обрубок выкидывает дома, когда камера отворачивается.
    # Метр запаса, чтобы ребро клетки не срезалось. Сами клетки мелкие, камера в них не тонет.
    return (center[0], center[1], center[2], radius + 1.0)


def _check_roundtrip(name: str, source: Dff, data: bytes) -> None:
    loaded = Dff.from_bytes(data)
    if len(loaded.geometries) != len(source.geometries):
        raise RuntimeError(f"{name}: геометрия не читается обратно")
    for original, restored in zip(source.geometries, loaded.geometries):
        if len(restored.vertices) != len(original.vertices):
            raise RuntimeError(f"{name}: число вершин разъехалось")
        if len(restored.triangles) != len(original.triangles):
            raise RuntimeError(f"{name}: число треугольников разъехалось")
    collision = loaded.collision.parse() if loaded.collision else None
    if collision is None or not collision.boxes:
        raise RuntimeError(f"{name}: коллизия не встроена в модель")
