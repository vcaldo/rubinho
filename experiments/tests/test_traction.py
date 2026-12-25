import unittest

from experiments.racing_line import traction


class ShiftTests(unittest.TestCase):
    def test_interacting_opposite_corrections(self):
        bounds = [traction.Constraint(203, 1, 0.3, "soft"),
                  traction.Constraint(262, -1, 0.18, "support"),
                  traction.Constraint(205, 1, 0.17, "soft")]
        moves, _ = traction.solve(bounds, 60., 4200.)
        self.assertEqual(len(moves), 2)
        for b in bounds:
            shift = traction.offset(b.s, moves, 60., 4200.)
            self.assertGreaterEqual(b.direction*shift, b.lower-traction.EPS)
        self.assertLess(abs(traction.offset(950, moves, 60., 4200.)), 1e-8)

    def test_wrap_and_feasible_zero(self):
        bounds = [traction.Constraint(20, 1, -0.5, "support")]
        self.assertEqual(traction.solve(bounds, 60., 4200.), ([], 0))
        bounds.append(traction.Constraint(4190, 1, 0.4, "soft"))
        moves, _ = traction.solve(bounds, 60., 4200.)
        self.assertAlmostEqual(traction.offset(0., moves, 60., 4200.),
                               traction.offset(4180., moves, 60., 4200.))

    def test_bad_constraints_rejected(self):
        with self.assertRaises(ValueError):
            traction.solve([traction.Constraint(260, 0, 1., "failed")], 70., 4290.)
        with self.assertRaisesRegex(ValueError, "Conflicting"):
            traction.solve([traction.Constraint(270, s, 0.1, "failed") for s in (-1, 1)], 70., 4290.)

    def test_depth_and_missing_mapping(self):
        class Map:
            def at(self, point):
                return {"grass"} if point.real > 12 else set()

        self.assertAlmostEqual(traction.depth(Map(), 12.30+0j, 1+0j, -0.6), 9*traction.STEP)
        self.assertAlmostEqual(traction.depth(Map(), 9.95+0j, 1+0j, -0.23), 0.23)
        with self.assertRaisesRegex(ValueError, "nearby"):
            traction.depth(Map(), 17.+0j, 1+0j, -0.23)
