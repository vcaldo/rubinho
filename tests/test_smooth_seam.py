"""Offline geometry checks for the two recorded Interlagos laps."""
import copy
import math
import unittest

from bench import ai as ai_lap


def turn(points, i):
    """Heading change in degrees, including the closing segment at index 0."""
    def heading(j):
        x, y = points[j]
        a, b = points[j - 1]
        return math.atan2(y - b, x - a)

    return abs(math.degrees(math.remainder(heading(i + 1) - heading(i), math.tau)))


class SmoothSeamTests(unittest.TestCase):
    def test_recorded_laps(self):
        for name, count, tail, max_shift in [
            ("lap_20261219_143312.json", 1248, 16, 0.43),
            ("lap_20261219_143104.json", 1259, 15, 1.51),
        ]:
            with self.subTest(lap=name):
                if not (ai_lap.LAPS_DIR / name).is_file():
                    self.skipTest(f"Optional historical lap missing: {name}")
                _, lap = ai_lap.load_lap(ai_lap.LAPS_DIR / name)
                original = copy.deepcopy(lap)
                points = ai_lap.script_from_lap(lap)
                result = ai_lap.smooth_seam(points)
                self.assertEqual(lap, original)
                self.assertEqual(points, ai_lap.script_from_lap(original))
                self.assertEqual(len(result), count)
                self.assertEqual(result[:-tail], points[:-tail])
                self.assertEqual([p["z"] for p in result], [p["z"] for p in points])
                script = ai_lap.lua_points(result)
                self.assertNotIn("v=", script)
                self.assertNotIn("t=", script)

                # Check both ends of the edit at the millimeter precision sent to Lua.
                xy = [(round(p["x"], 3), round(p["y"], 3)) for p in result]
                for i in range(-tail, 0):
                    self.assertLess(math.dist(xy[i], (points[i]["x"], points[i]["y"])), max_shift)
                    self.assertGreaterEqual(math.dist(xy[i], xy[i + 1]), ai_lap.SCRIPT_SPACING)
                self.assertLess(turn(xy, 0), 0.02)
                self.assertLess(max(turn(xy, i) for i in range(-tail - 1, 2)), 0.35)

    def test_rejects_a_bend_or_a_large_offset(self):
        points = [{"x": x, "y": 0} for x in [0, 3, *range(-75, 0, 3)]]
        points[-5]["y"] = 1
        with self.assertRaises(ai_lap.McpError):
            ai_lap.smooth_seam(points)
        for point in points[2:]:
            point["y"] = 3
        with self.assertRaises(ai_lap.McpError):
            ai_lap.smooth_seam(points)
