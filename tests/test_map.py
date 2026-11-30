import struct
import unittest
from pathlib import Path

from morozovka.build import ROOT, load_site
from morozovka.geo import signed_area, to_local, to_wgs, triangulate
from morozovka.mesh import Mesh, height_of, layout_pieces
from morozovka.rw import _distance, _sphere, write_col, write_dff, write_txd
from rwfury.dff import Dff
from morozovka.scm import build_script

ROOT_DIR = Path(ROOT)


class GeoTests(unittest.TestCase):
    def test_roundtrip(self):
        lat, lon = to_wgs(120.0, -80.0, 59.9739296, 31.0403667)
        x, y = to_local(lat, lon, 59.9739296, 31.0403667)
        self.assertAlmostEqual(x, 120.0, places=4)
        self.assertAlmostEqual(y, -80.0, places=4)

    def test_square_is_two_triangles(self):
        ring = [(0, 0), (10, 0), (10, 10), (0, 10)]
        triangles = triangulate(ring)
        self.assertEqual(len(triangles), 2)
        self.assertAlmostEqual(signed_area(ring), 100.0)


class HeightTests(unittest.TestCase):
    def test_sources(self):
        self.assertEqual(height_of({"height": "12.5", "kind": "yes"})[1], "tag")
        self.assertEqual(height_of({"levels": "4", "kind": "yes"})[1], "levels")
        self.assertEqual(height_of({"kind": "house"}), (6.0, "default"))


class ModelTests(unittest.TestCase):
    def test_white_texture_and_box_model(self):
        self.assertTrue(write_txd("moro_white"))
        mesh = Mesh()
        color = (200, 190, 170, 255)
        for corner in ((-1, -1, 0), (1, -1, 0), (1, 1, 0), (-1, 1, 0)):
            mesh.add((*corner,), (0, 0, 1), (0, 0), color)
        mesh.tri(0, 1, 2)
        mesh.tri(0, 2, 3)
        collision = write_col("moro_00", 20000, [(-1, -1, -1, 1, 1, 0)])
        data = write_dff("moro_00", mesh, collision, "moro_white")
        self.assertIn(b"COL3", data)
        self.assertEqual(len(Dff.from_bytes(data).atomics), 1)

    def test_sphere_encloses_wide_mesh(self):
        positions = [(-80.0, -80.0, 0.0), (80.0, 80.0, 12.0)]
        center_x, center_y, center_z, radius = _sphere(positions)
        self.assertGreater(radius, 100.0)
        for point in positions:
            self.assertLessEqual(
                _distance((center_x, center_y, center_z), point),
                radius + 1e-4,
            )

    def test_pieces_keep_a_small_enclosing_sphere(self):
        layout = {
            "buildings": [
                {
                    "x": 10.0,
                    "y": 10.0,
                    "height": 6.0,
                    "kind": "house",
                    "ring": [[5.0, 5.0], [15.0, 5.0], [15.0, 15.0], [5.0, 15.0]],
                }
            ],
            "roads": [
                {
                    "highway": "residential",
                    "width": 6.0,
                    "points": [[0.0, 10.0], [40.0, 10.0]],
                },
                {
                    "highway": "track",
                    "width": 3.0,
                    "points": [[8.0, 0.0], [8.0, 30.0]],
                },
            ],
            "water": [],
            "tiles": [{"ix": 0, "iy": 0, "cx": 75.0, "cy": 75.0, "name": "moro_00"}],
        }
        pieces = layout_pieces(layout, 150.0)
        self.assertEqual(pieces["cells_n"], 10)
        self.assertGreaterEqual(len(pieces["uniques"]), 1)
        for piece in pieces["uniques"]:
            sphere = _sphere(piece["mesh"].positions)
            self.assertGreater(sphere[3], 1.0)
            self.assertLess(sphere[3], 30.0)
            for point in piece["mesh"].positions:
                self.assertLessEqual(_distance(sphere[:3], point), sphere[3] + 1e-3)


class ScriptTests(unittest.TestCase):
    def test_keys_and_grove(self):
        spawn = {
            "x": 10.0,
            "y": 20.0,
            "angle": 90.0,
            "vehicles": [
                {"model": 462, "x": 1.0, "y": 2.0, "angle": 10.0},
                {"model": 462, "x": 3.0, "y": 4.0, "angle": 10.0},
                {"model": 404, "x": 5.0, "y": 6.0, "angle": 10.0},
            ],
        }
        script = build_script(spawn, 500.0)
        self.assertIn(struct.pack("<i", 116), script)
        self.assertIn(struct.pack("<i", 117), script)
        self.assertIn(struct.pack("<f", 2495.0), script)
        self.assertIn(struct.pack("<f", -1668.0), script)


class ProfileTests(unittest.TestCase):
    def test_site_loads(self):
        site = load_site(ROOT_DIR)
        self.assertEqual(site["name"], "Морозовка")
        self.assertLessEqual(len(site["model_prefix"]), 8)

    def test_generated_server_uses_negative_models(self):
        source = (ROOT_DIR / "server" / "gamemodes" / "morozovka.pwn").read_text(encoding="utf-8")
        self.assertIn("AddSimpleModel(-1, 19379, -2000,", source)
        self.assertIn("main()", source)
        catalog = (ROOT_DIR / "data" / "catalog.json").read_text(encoding="utf-8")
        self.assertIn('"height_source"', catalog)


if __name__ == "__main__":
    unittest.main()
