"""Команды: import, build, nearest, mark, mta-buildings, mta-ground."""

from __future__ import annotations

import argparse
from pathlib import Path

from morozovka.build import ROOT, build, import_town, mark, nearest
from morozovka.mta_buildings import export_mta_buildings
from morozovka.mta_ground import export_mta_ground


def main() -> None:
    parser = argparse.ArgumentParser(prog="morozovka")
    sub = parser.add_subparsers(dest="command", required=True)
    import_parser = sub.add_parser("import", help="прочитать выгрузку OSM в data/town.json")
    import_parser.add_argument("source", type=Path)
    sub.add_parser("build", help="собрать модели, сервер и одиночный пакет")
    sub.add_parser("mta-buildings", help="выгрузить все здания как модели MTA")
    near = sub.add_parser("nearest", help="ближайшее здание к широте и долготе")
    near.add_argument("lat", type=float)
    near.add_argument("lon", type=float)
    marked = sub.add_parser("mark", help="привязать кадр к номеру здания")
    marked.add_argument("building")
    marked.add_argument("--note", default="")
    marked.add_argument("--photo", required=True)
    sub.add_parser("mta-ground", help="собрать траву, дороги и воду для MTA")
    args = parser.parse_args()
    if args.command == "import":
        import_town(args.source, ROOT)
    elif args.command == "build":
        build(ROOT)
    elif args.command == "mta-buildings":
        export_mta_buildings(ROOT)
    elif args.command == "mta-ground":
        export_mta_ground(ROOT)
    elif args.command == "nearest":
        nearest(args.lat, args.lon, ROOT)
    elif args.command == "mark":
        mark(args.building, args.note, args.photo, ROOT)


if __name__ == "__main__":
    main()
