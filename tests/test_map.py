import struct
import unittest
from pathlib import Path

from rwfury.dff import Dff
from rwfury.rwbinary import GEO_PRELIT

from morozovka.build import ROOT, load_site
from morozovka.geo import signed_area, to_local, to_wgs, triangulate
from morozovka.mesh import Mesh, height_of
from morozovka.rw import write_col, write_dff, write_txd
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

    def test_floor_sphere_keeps_camera_outside_and_grass_inside(self):
        mesh = Mesh()
        grass = (78, 118, 62, 255)
        corners = ((-75.0, -75.0, 0.03), (75.0, -75.0, 0.03), (75.0, 75.0, 0.16), (-75.0, 75.0, 0.03))
        for corner in corners:
            mesh.add(corner, (0.0, 0.0, 1.0), (0.0, 0.0), grass)
        mesh.add((10.0, -20.0, 12.0), (0.0, 0.0, 1.0), (0.0, 0.0), (186, 176, 160, 255))
        mesh.tri(0, 1, 2)
        mesh.tri(0, 2, 3)
        mesh.tri(0, 1, 4)
        collision = write_col("moro_00", 20000, [(-75.0, -75.0, -8.0, 75.0, 75.0, 0.0)])
        data = write_dff("moro_00", mesh, collision, "moro_white")
        loaded = Dff.from_bytes(data)
        self.assertEqual(len(loaded.atomics), 1)
        geometry = loaded.geometries[0]
        self.assertTrue(geometry.flags & GEO_PRELIT)
        self.assertIn(grass, geometry.vertex_colors)
        cx, cy, cz, radius = geometry.bounding_sphere
        self.assertLess(cz + radius, 0.9)

        def outside(x: float, y: float, z: float) -> bool:
            return (x - cx) ** 2 + (y - cy) ** 2 + (z - cz) ** 2 > radius ** 2

        def inside(x: float, y: float, z: float) -> bool:
            return (x - cx) ** 2 + (y - cy) ** 2 + (z - cz) ** 2 <= radius ** 2 + 1e-4

        for x in (-70.0, 0.0, 70.0):
            for y in (-70.0, 0.0, 70.0):
                self.assertTrue(outside(x, y, 1.2), (x, y, cx, cy, cz, radius))
                self.assertTrue(inside(x, y, 0.03), (x, y, cx, cy, cz, radius))
        self.assertTrue(inside(70.0, 70.0, 0.16))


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
