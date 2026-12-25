"""Synthetic checks of the conditional gate inequalities, independent of lap times."""
import math
import unittest

from experiments.racing_line import envelope
from experiments.racing_line.envelope import Gate, Envelope


class EnvelopeTests(unittest.TestCase):
    def test_window_crossings_are_ordered_and_bounded(self):
        gates = [Gate(0, 0j, 1j, 2), Gate(40, 40 + 0j, 1j, 2)]
        path = [dict(t=0, x=-5, y=1), dict(t=5, x=45, y=1)]
        self.assertEqual(envelope.crossings(gates, path), [(0.5, 1j), (4.5, 40 + 1j)])
        self.assertIsNone(envelope.crossings(gates[::-1], path))
        self.assertIsNone(envelope.crossings(gates, [dict(p, y=3) for p in path]))
        check = Envelope(gates).check(path)
        self.assertEqual(check["peak_window_speed_mps"], 10)
        self.assertEqual(check["peak_window_acceleration_mps2"], 0)

    def test_straight_and_parallel_intervals_never_double_count(self):
        gates = [Gate(i, complex(i, 0), 1j, 8) for i in range(0, 801, 40)]
        model = Envelope(gates)
        bound, arcs = model.solve(40, 1)
        self.assertEqual(bound, 20)
        self.assertEqual(sum(r.length for r in arcs), 800)
        self.assertTrue(all(a.end <= b.start for a, b in zip(arcs, arcs[1:])))
        self.assertIsNone(model.required(40, 19.99))
        self.assertLess(model.required(40, 20), 1e-8)
        with self.assertRaises(ValueError):
            model.solve(0, 1)

    def test_velocity_reversal_attains_the_acceleration_bound(self):
        # x = 5 t² on [-3, 3]. The velocities on the two windows differ by 30 m/s.
        a = Gate(0, 45 + 0j, -1j, 5)
        b = Gate(45, 0j, 1j, 5)
        c = Gate(90, 45 + 0j, 1j, 5)
        model = Envelope([a, b, c])
        self.assertAlmostEqual(envelope.bend(a, b, c), 6 * math.sqrt(10))
        self.assertAlmostEqual(model.solve(50, 10)[0], 6)
        self.assertAlmostEqual(model.required(50, 6), 10)
        self.assertEqual(model.partition(50, 10)["intervals"][0]["via_m"], 45)

    def test_gate_width_is_favorable_to_the_driver(self):
        def arc(width):
            turn = [Gate(0, -50, 1j, width), Gate(50, 0, (1j - 1) / math.sqrt(2), width),
                    Gate(100, 50j, -1, width)]
            return envelope.bend(*turn)

        self.assertGreater(arc(0), arc(5))
        self.assertEqual(arc(100), 0)

    def test_subdivision_bounds_survive_a_reversal(self):
        chain = [Gate(45 * i, complex(45 * (i % 2), 0), 1j, 2) for i in range(5)]
        model = Envelope(chain)
        distances = model.speed_distances()
        self.assertEqual(distances[0, 4], 180)
        self.assertEqual(distances[1, 3], 90)
        # Two disjoint six-second reversals. Dropping either one saves at most 4.2 s.
        pair = model.exceptions(distances, 50, 10, 7.7, (4.2,))
        self.assertEqual(pair["necessary_disjoint_windows"], 2)
        self.assertAlmostEqual(pair["capped_bound_s"], 12)
        self.assertEqual(model.exceptions(distances, 50, 10, 7.8, (4.2,))["necessary_disjoint_windows"], 1)
        self.assertEqual(model.exceptions(distances, 50, 10, 12)["necessary_disjoint_windows"], 0)
        self.assertTrue(model.exceptions(distances, 50, 10, 3.5)["speed_alone"])
        intervals = pair["intervals"]
        self.assertTrue(all(u["end_m"] <= v["start_m"] for u, v in zip(intervals, intervals[1:])))
        self.assertAlmostEqual(sum(r["capped_s"] for r in intervals), 12)
        for r in intervals:
            self.assertLessEqual(r["capped_s"] - r["speed_floor_s"], 4.2 + 1e-10)
        with self.assertRaises(ValueError):
            model.exceptions(distances, 50, 10, 4, (0,))

    def test_long_turns_do_not_depend_on_the_speed_assumption(self):
        gates = [Gate(0, 300 + 0j, -1j, 1), Gate(300, 0j, 1j, 1), Gate(600, 300 + 0j, 1j, 1)]
        self.assertEqual(Envelope(gates).solve(math.inf, 15)[0], 0)
        larger = Envelope(gates, max_span=800)
        time = larger.solve(math.inf, 15)[0]
        self.assertGreater(time, 0)
        self.assertAlmostEqual(larger.solve(math.inf, 60)[0], time / 2)
        self.assertAlmostEqual((larger.solve(math.inf, 1)[0] / time)**2, 15)
        self.assertIsNone(larger.partition(math.inf, 15)["speed_mps"])

    def test_circle_bounds_stay_below_known_motion(self):
        radius, speed = 80, 32
        gates = [Gate(i * math.pi * radius / 8, radius * complex(math.cos(i * math.pi / 8),
                                                                math.sin(i * math.pi / 8)),
                      -complex(math.cos(i * math.pi / 8), math.sin(i * math.pi / 8)), 1.0)
                 for i in range(17)]
        result = Envelope(gates).solve(speed, speed**2 / radius)[0]
        self.assertGreater(result, 0.75 * math.tau * radius / speed)
        self.assertLess(result, math.tau * radius / speed)
