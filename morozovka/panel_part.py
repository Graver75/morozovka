"""Кусок панельного дома: своя сетка, свои коробки, имена своих текстур.

Сборщик склеивает куски в один DFF и один COL. Отдельный файл модели на часть не пишется.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from morozovka.mesh import Mesh

Box = tuple[float, float, float, float, float, float]


@dataclass
class PanelPart:
    mesh: Mesh = field(default_factory=Mesh)
    boxes: list[Box] = field(default_factory=list)
    textures: tuple[str, ...] = ()


def glue_parts(mesh: Mesh, parts: list[PanelPart]) -> tuple[list[Box], list[str]]:
    """Перенести куски в общую сетку. Коробки и имена текстур возвращаются сборщику."""
    boxes: list[Box] = []
    textures: list[str] = []
    for part in parts:
        if part.mesh.indices:
            mesh.extend(part.mesh)
        boxes.extend(part.boxes)
        for name in part.textures:
            if name not in textures:
                textures.append(name)
    return boxes, textures
