"""The offline planner forecast cannot mutate an AI input or evaluate a different recording."""
import copy
import math
import unittest

from experiments.racing_line import geometry, power, springs


def ring():
    points = [dict(x=80 * math.cos(j * math.pi / 30), y=80 * math.sin(j * math.pi / 30), z=3)
              for j in range(60)]
    points[0].update(dir=dict(x=0, y=1, z=0), up=dict(x=0, y=0, z=1))
    return points


class RelaxationTests(unittest.TestCase):
    def test_isolated_kink_moves_inward_and_respects_the_cap(self):
        points = ring()
        points[0]["x"] += 1
        before = copy.deepcopy(points)
        internal = springs.relax(points, 100, 0.15)
        self.assertLess(internal[0]["x"], points[0]["x"])
        self.assertTrue(all(abs(geometry.xy(a) - geometry.xy(b)) <= 0.1500001
                            for a, b in zip(internal, points, strict=True)))
        self.assertEqual(points, before)
        self.assertEqual(internal[0]["dir"], points[0]["dir"])
        self.assertEqual(springs.relax(points, 0, 0.1), before)
        with self.assertRaises(ValueError):
            springs.relax(points, -1, 0.1)

    def test_threshold_split_includes_closing_chord(self):
        points = ring()
        split = springs.subdivide(points, [10] * 59 + [6])
        self.assertEqual(split[:-1], points)
        self.assertEqual(set(split[-1]), set("xyz"))
        self.assertAlmostEqual(split[-1]["x"], (points[0]["x"] + points[-1]["x"]) / 2)
        with self.assertRaises(ValueError):
            springs.subdivide(points, [10, 0])

    def test_interval_comparison_is_identical_on_a_regular_ring(self):
        points = ring()
        expected = springs.compare(points, power.Engine({}), 0, False)
        adjusted = springs.compare(points, power.Engine({}))
        self.assertEqual(expected["estimated_points"], adjusted["estimated_points"])
        self.assertAlmostEqual(expected["estimated_s"], adjusted["estimated_s"], places=3)

    def test_training_error_uses_whole_lap_observations(self):
        result = springs.error_summary([0.6, -0.2, 0.1])
        self.assertAlmostEqual(result["mae_s"], 0.3)
        self.assertAlmostEqual(result["bias_s"], 1 / 6)
        self.assertAlmostEqual(result["max_error_s"], 0.6)
        with self.assertRaises(ValueError):
            springs.error_summary([])
