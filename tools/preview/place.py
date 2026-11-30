"""Где объект стоит на карте. Высота читается из placements, не из адреса."""

from __future__ import annotations

import json
from pathlib import Path


def load(root: Path) -> dict[str, dict]:
    table: dict[str, dict] = {}
    resources = root / "mta" / "resources"
    if not resources.is_dir():
        return table
    for folder in sorted(path for path in resources.iterdir() if path.is_dir()):
        place_dir = folder / "placements"
        if not place_dir.is_dir():
            continue
        for path in sorted(place_dir.glob("*.json")):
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
                rel = str(row.get("file") or "").replace("\\", "/")
                try:
                    item = {
                        "x": float(row["x"]),
                        "y": float(row["y"]),
                        "z": float(row["z"]),
                        "rx": float(row.get("rx") or 0),
                        "ry": float(row.get("ry") or 0),
                        "rz": float(row.get("rz") or 0),
                        "file": rel,
                        "source": str(path),
                    }
                except (KeyError, TypeError, ValueError):
                    continue
                table[rel] = item
                table[Path(rel).stem.lower()] = item
    return table


def mesh_rel(token: str) -> str:
    text = token.strip().replace("\\", "/")
    lower = text.lower()
    mark = lower.rfind("models/")
    if mark >= 0:
        return text[mark:]
    stem = Path(text).name
    if stem.lower().endswith(".dff"):
        stem = stem[:-4]
    folder = "buildings" if stem[:1].lower() == "b" else "ground"
    return f"models/{folder}/{stem.lower()}.dff"


def of_file(path: Path, table: dict[str, dict]) -> dict | None:
    text = path.resolve().as_posix()
    mark = text.lower().rfind("/models/")
    if mark >= 0:
        found = table.get(text[mark + 1 :])
        if found:
            return found
    return table.get(path.stem.lower())


def of_token(token: str, table: dict[str, dict]) -> dict | None:
    rel = mesh_rel(token)
    return table.get(rel) or table.get(Path(rel).stem.lower())


def nearest(tokens: list[str], table: dict[str, dict], x: float, y: float) -> dict | None:
    grounds = []
    others = []
    for token in tokens:
        item = of_token(token, table)
        if not item:
            continue
        kind = Path(item["file"]).stem.lower()
        (grounds if kind.startswith("g") else others).append(item)
    pool = grounds or others
    best = None
    best_d = None
    for item in pool:
        dist = (item["x"] - x) ** 2 + (item["y"] - y) ** 2
        if best_d is None or dist < best_d:
            best = item
            best_d = dist
    return best
