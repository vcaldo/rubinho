"""Derivative checks for the exact submitted-chord curvature model."""
import math
import unittest

from experiments.racing_line import chord, geometry as geo


def circle(n=43):
    rows = []
    for i in range(n):
        pos = complex(math.cos(i*math.tau/n), math.sin(i*math.tau/n))
        rows.append(geo.Station(pos*75, -pos, 0., 0., i*math.tau*75/n, -4., 4., "paving", "paving", False))
    first = dict(x=75., y=0., z=0., dir=dict(x=0., y=1., z=0.))
    return rows, first


class ChordTests(unittest.TestCase):
    def test_both_estimates_are_exact_on_a_circle(self):
        rows, _ = circle()
        points = [r.center for r in rows]
        for direction in (1, -1):
            for i in range(len(rows)):
                for reach in (1, 2):
                    k = chord.turn(points[::direction], rows, None, None, i, reach, False)[0]
                    self.assertAlmostEqual(k, direction/75., places=11)

    def test_full_jacobian_including_angle_change_and_seam(self):
        for n in (33, 34):
            rows, first = circle(n)
            model = chord.Model(rows, first, chord.Recipe(both=n==34, mix=0.72, smooth=0.25))
            x = model.initial([p.center for p in rows])
            for i,j in enumerate(model.order):
                if model.car.free[i]:
                    x[j] = 0.3*math.sin(0.7*i)
                x[j+1] = 7+0.2*math.cos(1.7*i)
                x[j+2] = 10+0.2*math.sin(0.5*i)
            sys = chord.System(len(x))
            cost, _ = model.evaluate(x, .008, sys)
            self.assertTrue(math.isfinite(cost))
            for i, orig in enumerate(x):
                if i%3==0 and not model.car.free[model.order.index(i)]:
                    continue
                x[i] = orig+0.00001
                plus = model.evaluate(x, .008)[0]
                x[i] = orig-0.00001
                minus = model.evaluate(x, .008)[0]
                x[i] = orig
                self.assertAlmostEqual((plus-minus)/0.00002, sys.g[i], places=6)
            self.assertLess(sum(a*b for a,b in zip(sys.g, sys.direction())), 0.)

    def test_discrete_solve_preserves_first_point_and_only_exports_positions(self):
        rows, first = circle()
        solver = chord.Model(rows, first, chord.Recipe())
        points = [dict(x=p.center.real, y=p.center.imag, z=p.height) for p in rows]
        points[0] = first
        path, log = solver.solve()
        self.assertTrue(all(0 < step["ideal_s"] < 100. for step in log))
        saved = chord.export(points, path, 0.85)
        self.assertEqual(len(saved), len(points))
        self.assertEqual(saved[0], first)
        self.assertTrue(all(set(p)==set("xyz") for p in saved[1:]))
