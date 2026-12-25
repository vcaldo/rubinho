"""Numerical checks of the coupled controller and vehicle speed approximation."""
import math
import unittest
from dataclasses import replace

from experiments.racing_line import geometry as geo, planning, solver


def example(n=42):
    rows = []
    for i in range(n):
        q = complex(math.cos(i*math.tau/n), math.sin(i*math.tau/n))
        rows.append(geo.Station(q*84, -q, 0., 0., i*math.tau*84/n, -5., 5., "paving", "kerb", False))
    first = dict(x=84., y=0., z=0., dir=dict(x=0., y=1., z=0.))
    recipe = solver.Recipe(0.2)
    model = planning.Model(rows, first, recipe, planning.Config())
    state = model.initial(solver.smooth(rows, first, recipe))
    for i, j in enumerate(model.order):
        state[j+1] = 7 + 0.6*math.cos(2*math.tau*i/n)
        state[j+2] = 10 + 0.7*math.sin(math.tau*i/n)
    return model, state


class PlannerTests(unittest.TestCase):
    def test_seed_follows_quadratic_ceiling(self):
        model, x = example()
        model.settings = replace(model.settings, seeded=True)
        q = model.ceiling(x)
        settings = model.settings
        shape = model.shape(model.line(x), False)
        for i, (k, ds, _, _) in enumerate(shape):
            nxt = (i+1) % len(q)
            curvature = (1-settings.forward)*k + settings.forward*shape[nxt][0]
            lateral = 2*curvature*q[i]
            brake = settings.brake_scale*max(0, q[i]-q[nxt])/ds
            self.assertLessEqual(math.hypot(lateral, brake), settings.planner/settings.grip)
        z = model.seed(list(x), model.car, model.pairs(x))
        self.assertTrue(math.isfinite(model.evaluate(z, .001)[0]))
        self.assertEqual(model.line(z), model.line(x))

    def test_derivatives_including_wrap_and_profile(self):
        for count in (42, 43):
            model, x = example(count)
            mat = planning.System(len(x))
            cost, duration = model.evaluate(x, .007, mat)
            self.assertTrue(math.isfinite(cost))
            self.assertGreater(duration, 0)
            for i, original in enumerate(x):
                if i%3 == 0 and not model.car.free[model.order.index(i)]:
                    continue
                x[i] = original + .00001
                high = model.evaluate(x, .007)[0]
                x[i] = original - .00001
                low = model.evaluate(x, .007)[0]
                x[i] = original
                self.assertAlmostEqual((high-low)/.00002, mat.g[i], places=6)
            self.assertLess(sum(v*g for v, g in zip(mat.direction(), mat.g)), 0)

    def test_stationary_plan_cannot_be_below_vehicle(self):
        model, x = example()
        x[2] = x[1] * 0.99
        self.assertEqual(model.evaluate(x, 0), (math.inf, None))
        x[2] = model.limit
        self.assertEqual(model.evaluate(x, 0), (math.inf, None))

    def test_solver_descends_and_preserves_gate(self):
        model, x = example()
        start = model.line(x)[0]
        before = model.evaluate(x, 0)[1]
        optimum, log = model.optimize(x)
        self.assertEqual(start, model.line(optimum)[0])
        self.assertLess(log[-1]["time_s"], before)
        self.assertTrue(all(u > v for u, v in zip(optimum[2::3], optimum[1::3])))


if __name__ == "__main__":
    unittest.main()
