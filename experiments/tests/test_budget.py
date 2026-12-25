"""Cross-check the distance certificate apart from any driving model."""
import math
import unittest

from experiments.racing_line import budget, envelope


def gate(i, p, radius=0, left=1j):
    return envelope.Gate(i, p, left, radius)


class BudgetTests(unittest.TestCase):
    def test_reflection_and_clamped_segment(self):
        for radius, height in ((3, 0), (0.5, 1.5)):
            gates = [gate(0, -3+2j), gate(1, 0j, radius), gate(2, 3+2j)]
            result = budget.shortest(gates)
            expected = 2 * math.hypot(3, height)
            self.assertLessEqual(result["lower_m"], expected + 1e-10)
            self.assertAlmostEqual(result["feasible_m"], expected, places=4)
            self.assertAlmostEqual(result["lower_m"], expected, places=4)
            restored = [g.center + g.left * u for g, u in zip(gates, result["offsets_m"])]
            self.assertEqual(budget.certificate(gates, restored), (result["lower_m"], result["feasible_m"]))

    def test_loose_certificate_still_bounds_every_polygon(self):
        gates = [gate(0, 0j, 1), gate(1, 1+2j, 1), gate(2, 2+0j, 1)]
        lower, upper = budget.certificate(gates, [g.center for g in gates])
        self.assertLessEqual(lower, 2)
        self.assertGreater(upper, 2)
        self.assertAlmostEqual(budget.shortest(gates)["lower_m"], 2, places=4)
        with self.assertRaises(ValueError):
            budget.shortest(gates[:1])
        with self.assertRaises(ValueError):
            budget.shortest([gates[0], gate(1, 1+0j, 3, 2j)])

    def test_distinct_speed_bands_and_missing_gate(self):
        gates = [gate(i, complex(i, 0), 5) for i in (0, 10, 50)]
        frames = [dict(t=t, x=x, y=0) for t, x in ((0, 0), (1, 10), (2, 50), (3, 90))]
        values = budget.measure(gates, frames)
        self.assertEqual(values["elapsed_s"], 2)
        self.assertEqual(values["length_m"], 50)
        self.assertEqual(values["max_adjacent_mps"], 40)
        self.assertEqual(values["below_s"]["120"], 1)
        self.assertFalse(budget.measure(gates, frames[:-1])["all_gates"])
        self.assertEqual(budget.budgets(50, 2, 40, [36]), {"36": 1})
        self.assertIsNone(budget.budgets(81, 2, 40))
        with self.assertRaises(ValueError):
            budget.budgets(30, 2, 40, [144])
