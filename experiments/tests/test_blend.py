"""Spatial crossover must preserve the timing gate, driver and measured eligibility."""
import math
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from tracks.interlagos import Track
from experiments.racing_line import approach, blend, blend_study, generate, geometry, spacing_checks


def circle(radius, n=1080):
    return [radius * complex(math.cos(2 * math.pi * i / n), math.sin(2 * math.pi * i / n)) for i in range(n)]


def path(radius, n=500):
    points = [dict(x=p.real, y=p.imag, z=10 + p.imag / 100) for p in circle(radius, n)]
    points[0].update(dir=dict(x=0, y=1, z=0), up=dict(x=0, y=0, z=1))
    return points


def blocks(times, supports=(1, 1, 1, 1), speeds=(20, 20, 20, 20)):
    return SimpleNamespace(blocks=[
        dict(measured_s=t, expected_s=34.0, min_support_m=m, entry_mps=v)
        for t, m, v in zip(times, supports, speeds, strict=True)])


class BlendTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.course = Track([[a.real, a.imag, b.real, b.imag, 1] for a, b in zip(circle(690), circle(680))])

    def setUp(self):
        self.parents = {name: SimpleNamespace(curve=blend.Curve(self.course, points))
                        for name, points in (("one", path(685)), ("two", path(686, 400)))}

    def test_quintic_and_split_wrap(self):
        self.assertEqual([blend.fade(t) for t in (0, 0.5, 1)], [0, 0.5, 1])
        self.assertLess(blend.fade(1e-4), 1.1e-11)
        self.assertAlmostEqual(blend.fade(0.65), 1 - blend.fade(0.35))
        with self.assertRaises(ValueError):
            blend.fade(-0.02)
        self.assertEqual(blend.block(0), 3)
        self.assertEqual(blend.block(4299), 3)
        self.assertEqual(blend.block(2140), 1)
        plan = SimpleNamespace(time_s=43, durations=[1] * 43)
        times = blend.model_splits(list(range(50, 4300, 100)), plan, 4300)
        for t, expected in zip(times, (11.8, 8.8, 11.2, 11.2), strict=True):
            self.assertAlmostEqual(t, expected)
        with self.assertRaisesRegex(ValueError, "Missing crossing"):
            blend.model_splits([0, 100], SimpleNamespace(durations=[1, 1]), 4300)

    def test_transition_preserves_gate_and_only_emits_geometry(self):
        points, joins = blend.connect(self.parents, ["two", "one", "one", "one"], blend.RANGES[0], 1)
        a = self.parents["one"].curve
        self.assertEqual(len(joins), 2)
        self.assertEqual(points[:65], a.points[:65])
        self.assertEqual(points[-100:], a.points[-100:])
        self.assertTrue(all(set(p) == set("xyz") for p in points[1:]))
        self.assertTrue(all(684.99 < abs(geometry.xy(p)) < 686.01 for p in points))
        self.assertGreater(generate.geometry_check({"path": points}, {"path": a.points}, self.course), 3)
        with self.assertRaisesRegex(ValueError, "distinct"):
            blend.connect(self.parents, ["one"] * 4, blend.RANGES[0], 1)
        with self.assertRaisesRegex(ValueError, "protected"):
            blend.transition(a, a, 10, 52)

    def test_order_and_parent_eligibility_checked(self):
        with self.assertRaisesRegex(ValueError, "strictly ordered"):
            blend.Curve(self.course, path(685)[::-1])
        with self.assertRaisesRegex(ValueError, "clean"):
            blend.Parent(self.course, None, [], [], dict(eligible=False))

    def test_spacing_trials_preserve_unselected_zones_and_placement(self):
        source = self.parents["one"].curve
        unchanged = [None] * len(spacing_checks.DENSITY_ZONES)
        self.assertEqual(spacing_checks.uniform(source, unchanged), source.points)
        settings = unchanged[:]
        settings[2] = 4.5
        trial = spacing_checks.uniform(source, settings)
        self.assertGreater(len(trial), len(source.points))
        self.assertEqual(trial[:180], source.points[:180])
        self.assertEqual(trial[-200:], source.points[-200:])
        shifted = spacing_checks.shift(source, {2: 0.6})
        self.assertEqual(shifted[:180], source.points[:180])
        self.assertNotEqual(shifted[230], source.points[230])
        self.assertEqual(shifted[-200:], source.points[-200:])
        with self.assertRaises(ValueError):
            spacing_checks.uniform(source, [2] * len(unchanged))

    def test_near_a_join_both_footprints_must_pass(self):
        keys = ["two", "one", "one", "one"]
        points, joins = blend.connect(self.parents, keys, blend.RANGES[0], 1)
        for name, s, support in (("one", 965, 0.1), ("two", 970, 0.7)):
            b = approach.Bound(s, 0j, 1j, 1, support)
            self.parents[name].footprint = SimpleNamespace(bounds=[(b, support)])
        with patch.object(approach, "intersection", return_value=0):
            self.assertEqual(blend.projected_support(self.course, self.parents, keys, points, joins),
                             (0.1, 965, "one"))
            self.assertEqual(blend.projected_support(self.course, self.parents, keys, points, []),
                             (0.7, 970, "two"))


class SelectionTests(unittest.TestCase):
    def test_reject_weak_parent_blocks_and_charge_for_speed_mismatch(self):
        parents = {"first": blocks([29, 34, 30, 34], speeds=[20, 24, 20, 20]),
                   "second": blocks([31, 33.65, 34, 31]),
                   "preview-risky": blocks([28, 29, 29, 30], supports=[0.1] * 4)}
        ranked = blend_study.recipes(parents, 0.2, 0, False)
        self.assertEqual(ranked[0][1], ["first", "first", "first", "second"])
        self.assertFalse(any("preview-risky" in keys for _, keys in ranked))
        self.assertEqual(blend_study.recipes(parents, 0.2, 0, True), [])
        estimate = blend.estimate(parents, ranked[0][1], SimpleNamespace(nominal_s=136.4))
        self.assertAlmostEqual(estimate["corrected_s"], 124.4)

    def test_do_not_screen_repeated_patterns(self):
        parents = {k: blocks([33 + k.count("r"), 31, 30, 32]) for k in blend_study.PILOT}
        plans = dict(blend_study.patterns(parents))
        keys = [tuple(r["keys"]) for r in plans.values() if "keys" in r]
        self.assertEqual(len(keys), len(set(keys)))
        self.assertIn("rejected", plans["blend-preview"])
