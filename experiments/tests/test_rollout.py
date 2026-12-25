"""Exercise the optional offline model without requiring game access or external data."""
import math
import shutil
import unittest
from dataclasses import replace
from unittest.mock import patch

from experiments.racing_line import connections, power, rollout


class RolloutTests(unittest.TestCase):
    def setUp(self):
        self.engine = power.Engine({3: [(12.0, 3.2)], 4: [(20.0, 2.4)], 5: [(35.0, 1.8)]})
        self.circle = [dict(x=100.0 * math.cos(i*math.tau/100), y=100.0*math.sin(i*math.tau/100), z=0.0)
                       for i in range(100)]

    def test_model_input_and_predictive_score(self):
        route = rollout.route(self.circle, self.engine)
        self.assertEqual(len(route), 400)
        self.assertTrue(all(b >= 6 for b in route[3::4]))
        self.assertEqual(len(rollout.table(self.engine)), 366)
        score = rollout.stats([dict(time_s=105), dict(time_s=106)], [
            dict(estimated_s=108, speed_mae=0.2, speed_rms=0.4),
            dict(estimated_s=105, speed_mae=0.4, speed_rms=0.8)])
        self.assertAlmostEqual(score["cost"], 2 + 0.3 * rollout.WEIGHT)
        self.assertAlmostEqual(score["bias_s"], 1)

    def test_reject_incomplete_route(self):
        with patch.object(rollout.subprocess, "check_output") as run:
            with self.assertRaises(ValueError):
                rollout.predict(None, self.engine, [rollout.Settings()], [dict(route=[0]*35)])
            run.assert_not_called()

    @unittest.skipUnless(shutil.which("rustc"), "Optional Rust compiler unavailable")
    def test_native_shapes_and_modes_agree(self):
        ex = dict(route=rollout.route(self.circle, self.engine), observed=[29.0]*100)
        configs = [rollout.Settings(), replace(rollout.Settings(), pre=3, split=0.35)]
        with rollout.binary() as exe:
            fast, full, errors = [rollout.predict(exe, self.engine, configs, [ex], m) for m in (0, 1, 2)]
        for a, b, c in zip(fast, full, errors):
            self.assertEqual(a[0]["estimated_s"], b[0]["estimated_s"])
            self.assertEqual(a[0]["estimated_s"], c[0]["estimated_s"])
            self.assertEqual(len(b[0]["samples"]), 100)
            self.assertAlmostEqual(c[0]["speed_mae"], sum(abs(r[1]-29) for r in b[0]["samples"])/100, places=5)
        self.assertGreater(fast[1][0]["knots"], fast[0][0]["knots"])

    def test_no_overlapping_connectors(self):
        for choices in [("only", "only"), ("one", "two", "three")]:
            with self.assertRaises(ValueError):
                connections.join({}, choices, [10, 20], [5, 5])
        with self.assertRaises(ValueError):
            connections.join({}, ("a", "b"), [20, 10], [5, 5])


if __name__ == "__main__":
    unittest.main()
