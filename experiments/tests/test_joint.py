"""Directional checks for the offline response sensitivity study."""
import unittest
from types import SimpleNamespace
from unittest import mock

from experiments.racing_line import joint


class JointTests(unittest.TestCase):
    def test_derivative_keeps_gate_and_original_xyz(self):
        points = [dict(x=i, y=0, z=2) for i in range(7)]
        snapshot = [p.copy() for p in points]
        normals = [1j] * len(points)
        active = [False] + [True] * 6

        def forecast(trial, engine):
            return SimpleNamespace(time_s=sum((p["x"] + p["y"]) ** 2 for p in trial))

        with mock.patch.object(joint.headroom, "predict", forecast):
            gradient = joint.derivative(points, normals, .03, None, active)
        self.assertEqual(points, snapshot)
        for i, g in enumerate(gradient):
            self.assertAlmostEqual(g, 2 * i)

    def test_periodic_smoothing_damps_oscillations_and_descends(self):
        gradient = [(1 if i % 2 else -1) + .4 for i in range(16)]
        steps = [10., 8., 7., 8.] * 4
        free = [True] * 16
        raw = joint.descent(gradient, steps, 0, free)
        filtered = joint.descent(gradient, steps, 12, free)
        self.assertLess(max(filtered) - min(filtered), .1 * (max(raw) - min(raw)))
        self.assertLess(sum(g * d for g, d in zip(gradient, filtered)), 0)
        self.assertAlmostEqual(filtered[0], filtered[12])
        self.assertAlmostEqual(sum(filtered), sum(raw))
        with self.assertRaises(ValueError):
            joint.descent(gradient, [0] * 16, 8, free)

    def test_left_and_right_constraints_hold_only_outward_moves(self):
        gradient = [1, -1, 1, -1, 1, -1, 1]
        free = [False] + [True] * 6
        offsets = [0., .3, -.3, -.3, .3, 0., 0.]
        result = joint.active_direction(gradient, [10] * 7, 0, free, offsets, [(.3, .3)] * 7)
        self.assertEqual(result[:3], [0., 0., 0.])
        self.assertGreater(result[3], 0.)
        self.assertLess(result[4], 0.)
        self.assertEqual(free.count(True), 6)
