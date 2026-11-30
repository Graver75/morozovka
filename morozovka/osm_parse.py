"""Чтение выгрузки OpenStreetMap и запись короткого снимка посёлка."""

from __future__ import annotations

import json
import xml.etree.ElementTree as ET
from pathlib import Path

SKIP_BUILDINGS = {"proposed", "construction"}
SKIP_ROADS = {"proposed", "construction", "corridor", "platform", "bus_stop", "elevator", "raceway"}
WATER_LINES = {"river", "canal", "stream"}


def _clean_ring(points: list[tuple[float, float]]) -> list[tuple[float, float]]:
    cleaned: list[tuple[float, float]] = []
    for lat, lon in points:
        pair = (round(lat, 7), round(lon, 7))
        if cleaned and cleaned[-1] == pair:
            continue
        cleaned.append(pair)
    if len(cleaned) >= 2 and cleaned[0] == cleaned[-1]:
        cleaned.pop()
    return cleaned


def parse_osm(path: Path) -> dict:
    nodes: dict[int, tuple[float, float]] = {}
    buildings = []
    roads = []
    water = []
    for _event, element in ET.iterparse(path, events=("end",)):
        if element.tag == "node":
            nodes[int(element.attrib["id"])] = (
                float(element.attrib["lat"]),
                float(element.attrib["lon"]),
            )
            element.clear()
            continue
        if element.tag != "way":
            continue
        way_id = int(element.attrib["id"])
        tags = {
            tag.attrib["k"]: tag.attrib["v"]
            for tag in element.findall("tag")
            if "k" in tag.attrib and "v" in tag.attrib
        }
        points = []
        for node in element.findall("nd"):
            found = nodes.get(int(node.attrib["ref"]))
            if found is not None:
                points.append(found)
        ring = _clean_ring(points)
        element.clear()
        if "building" in tags and tags["building"] not in SKIP_BUILDINGS and len(ring) >= 3:
            buildings.append(
                {
                    "osm_id": way_id,
                    "kind": tags["building"],
                    "name": tags.get("name", ""),
                    "street": tags.get("addr:street", ""),
                    "number": tags.get("addr:housenumber", ""),
                    "levels": tags.get("building:levels", ""),
                    "height": tags.get("height") or tags.get("building:height") or "",
                    "ring": [[lat, lon] for lat, lon in ring],
                }
            )
        elif "highway" in tags and tags["highway"] not in SKIP_ROADS and len(ring) >= 2:
            roads.append(
                {
                    "osm_id": way_id,
                    "highway": tags["highway"],
                    "name": tags.get("name", ""),
                    "points": [[lat, lon] for lat, lon in ring],
                }
            )
        elif tags.get("natural") == "water" and len(ring) >= 3:
            water.append(
                {
                    "osm_id": way_id,
                    "closed": True,
                    "points": [[lat, lon] for lat, lon in ring],
                }
            )
        elif tags.get("waterway") in WATER_LINES and len(ring) >= 2:
            water.append(
                {
                    "osm_id": way_id,
                    "closed": False,
                    "kind": tags["waterway"],
                    "points": [[lat, lon] for lat, lon in ring],
                }
            )
    return {"buildings": buildings, "roads": roads, "water": water}


def import_osm(source: Path, destination: Path) -> dict:
    town = parse_osm(source)
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(json.dumps(town, ensure_ascii=False), encoding="utf-8")
    return town
