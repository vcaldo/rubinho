"""Variable-distance geometry and contact projections on synthetic closed paths."""
import math
import unittest
from types import SimpleNamespace

from bench import ai as ai_lap
from experiments.racing_line import direct, geometry, power, response, spacing, variants


class SpacingTests(unittest.TestCase):
    def test_limit_for_speed_sagitta_and_long_straights(self):
        cadence = spacing.Schedule(0.4, 0.125)
        self.assertAlmostEqual(cadence.spacing(20, 0.001), 8)
        self.assertAlmostEqual(cadence.spacing(30, 0.04), 5)
        self.assertAlmostEqual(cadence.spacing(30, -0.04), 5)
        self.assertEqual(cadence.spacing(50, 0), spacing.MAXIMUM)
        self.assertEqual(cadence.spacing(3, 0.10), spacing.MINIMUM)
        with self.assertRaises(ValueError):
            spacing.Schedule(0.2, 0).spacing(20, 0)
        with self.assertRaises(ValueError):
            spacing.Schedule(0.2, 0.1, maximum=24).spacing(20, 0)

    def test_constant_density_wrap_and_phase(self):
        uniform = spacing.locations([0, 7, 17, 26, 35, 44], [5] * 5)
        self.assertEqual(len(uniform), 9)
        self.assertEqual(uniform[0], 0)
        for a, b in zip(uniform, uniform[1:] + [44]):
            self.assertAlmostEqual(b - a, 44 / 9)
        for grid, desired in (([0, 1, 2], [1, 1]), ([0, 1, 2, 2, 3], [1] * 4),
                              ([0, 4, 8, 12, 16], [1, 2, 3, 0])):
            with self.assertRaises(ValueError):
                spacing.locations(grid, desired)

    def test_circle_preserves_initial_pose_and_strips_extra_fields(self):
        points = [complex(math.cos(i * math.tau / 64), math.sin(i * math.tau / 64)) * 40 for i in range(64)]
        first = dict(x=40, y=0, z=5, dir=dict(x=0, y=1, z=0), up=dict(x=0, y=0, z=1),
                     t=0, v=35, gear=3, throttle=1)
        shape = spacing.Curve(points, [5] * 64, first, power.Engine({}))
        data = shape.sample(spacing.Schedule(0.4, 0.2))
        self.assertEqual(data[0], {k: first[k] for k in ("x", "y", "z", "dir", "up")})
        self.assertTrue(all(set(q) == set("xyz") and q["z"] == 5 for q in data[1:]))
        self.assertEqual(ai_lap.script_from_lap({"path": data}), data)
        self.assertLess(max(abs(abs(geometry.xy(p)) - 40) for p in data), 0.001)
        with self.assertRaises(ValueError):
            spacing.Curve(points, [5] * 64, dict(first, x=39), power.Engine({}))

    def test_estimated_support_uses_opposite_loaded_edge(self):
        row = geometry.Station(0j, 1j, 0, 0, 50, -6, 6, "paving", "paving", False)
        target = SimpleNamespace(length=100, section=lambda a, b: [dict(x=-1, y=5), dict(x=1, y=5)])
        feedback = response.Tracking(0.6, 0.1, 1.2, 0.45)
        margin, where = variants.projected_support([row], [feedback], target)
        self.assertEqual(where, 50)
        self.assertAlmostEqual(margin, 6 - 5 - 0.6 + 0.45 - 0.15)

    def test_move_preserves_height_and_gate_and_stays_inside_support(self):
        points = [dict(x=i, y=0, z=3 + i / 10) for i in range(100)]
        grid = list(range(101))
        normal = [1j] * len(points)
        moved = direct.shift(points, grid, normal, 50, 20, -0.5)
        self.assertEqual(points[:31], moved[:31])
        self.assertEqual(points[70:], moved[70:])
        self.assertEqual(moved[50]["y"], -0.5)
        self.assertEqual([p["z"] for p in points], [p["z"] for p in moved])
        self.assertEqual(points[50]["y"], 0)
        with self.assertRaises(ValueError):
            direct.shift(points, grid, normal, 20, 7, 0.2)

    def test_forecast_requires_savings_and_checks_all_scenarios(self):
        base = direct.Forecast(126, 125.8, 127.1, 125.3)
        self.assertTrue(direct.Forecast(125.91, 125.66, 127.11, 125.2).admissible(base))
        self.assertFalse(direct.Forecast(125.999, 125.7, 127.09, 125.29).admissible(base))
        self.assertFalse(direct.Forecast(125.8, 125.2, 127.2, 125.2).admissible(base))


if __name__ == "__main__":
    unittest.main()
