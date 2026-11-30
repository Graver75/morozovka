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
    for chunk in _chunks(mesh):
        geometry = _geometry(chunk, texture)
        dff.atomics.append(DffAtomic(frame_index=0, geometry_index=len(dff.geometries), flags=5))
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


# Верх сферы в локальных координатах плитки. Камера на высоте игрока (~1.5 м
# над полом) остаётся снаружи: San Andreas не рисует модель, пока камера внутри
# сферы. Пол (трава 0.03, дороги до 0.16) при этом внутри, иначе плитка под
# ногами не попадает в проверку видимости. Обрезка радиуса до 28 м прятала
# траву у центра плитки и оставляла металлическую сетку 18754.
SPHERE_CROWN = 0.55


def _sphere(positions: list[tuple[float, float, float]]) -> tuple[float, float, float, float]:
    xs = [point[0] for point in positions]
    ys = [point[1] for point in positions]
    cx = (min(xs) + max(xs)) * 0.5
    cy = (min(ys) + max(ys)) * 0.5
    crown = SPHERE_CROWN
    radius = 0.0
    for x, y, z in positions:
        # Крыша выше кроны не должна поднимать сферу до камеры. Накрываем пол под ней.
        sample_z = z if z <= crown - 0.2 else 0.03
        gap = crown - sample_z
        reach = ((x - cx) ** 2 + (y - cy) ** 2 + (sample_z - crown) ** 2) / (2.0 * gap)
        if reach > radius:
            radius = reach
    # Запас на запись float32, чтобы углы плитки не выпали из сферы.
    radius += 1.0
    return (cx, cy, crown - radius, radius)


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
