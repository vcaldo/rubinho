"""Independent controller-response checks on synthetic paths."""
import math
import unittest
from dataclasses import replace
from types import SimpleNamespace

from experiments.racing_line import geometry, headroom, pace, power, refine, response, solver


def circle(radius=35, n=60):
    return [dict(x=radius * math.cos(i * math.tau / n), y=radius * math.sin(i * math.tau / n), z=0.0)
            for i in range(n)]


class ResponseTests(unittest.TestCase):
    def test_constant_radius_respects_lateral_acceleration_and_wrap(self):
        points = circle()
        result = response.predict(points)
        v = math.sqrt(35 * 0.9 * response.GRAVITY)
        self.assertAlmostEqual(min(result.speed), v, places=5)
        self.assertAlmostEqual(max(result.speed), v, places=5)
        self.assertAlmostEqual(result.time_s, sum(result.durations))
        self.assertAlmostEqual(result.time_s, 60 * 70 * math.sin(math.pi / 60) / v, places=5)
        self.assertTrue(all(set(p) == set("xyz") for p in points))
        self.assertEqual(max(response.predict(circle(radius=1000)).speed), response.MAX_SPEED)

    def test_rotating_uneven_path_preserves_time(self):
        points = [dict(p, y=p["y"] * 0.4) for p in circle()]
        points[12]["x"] += 0.5
        a, b = [response.predict(p) for p in (points, points[13:] + points[:13])]
        self.assertAlmostEqual(a.time_s, b.time_s, places=9)
        self.assertAlmostEqual(a.speed[13], b.speed[0], places=9)
        with self.assertRaises(ValueError):
            response.predict(points + points[:1])
        with self.assertRaises(ValueError):
            response.predict(points, response.Dynamics(braking=0))

    def test_guard_accounts_for_displacement_sign_and_support(self):
        row = geometry.Station(0j, 1j, 0, 0, 50, -6, 6, "paving", "paving", False)
        base = [row] * 6
        base[4] = replace(row, pit=True)
        tracking = [response.Tracking(1.0, 0.0, 1.0, 0.6)] * len(base)
        tracking[3] = replace(tracking[3], offset=-1.0)
        recipe = solver.Recipe(reserve=0.4)
        safe = response.guarded(base, tracking, recipe, 0.8)
        self.assertAlmostEqual(safe[2].left - recipe.reserve, 4.8)
        self.assertEqual(safe[2].right, -6)
        self.assertAlmostEqual(safe[3].right + recipe.reserve, -5.2)
        self.assertEqual(safe[3].left, 6)
        for i in [0, 1, 4, 5]:
            self.assertIs(safe[i], base[i])

    def test_no_soft_missing_or_unloaded_tyre_support(self):
        w = dict(x=0, y=0.8, surface="ASPHALT", load=1.0, width=0.2)
        point = dict(x=0, y=0, wheels=dict(FL=w, FR=dict(w, y=-0.9, load=0),
                                          RL=dict(w, y=0.9, surface="GRASS"), RR=dict(w, y=-8)))
        left, right = response.contact_reach(point, 1j)
        self.assertAlmostEqual(left, 0.9)
        self.assertAlmostEqual(right, -0.7)
        self.assertEqual(response.contact_reach(dict(x=0, y=0), 1j), (0.0, 0.0))

    def test_perpendicular_intersection_of_sparse_requested_path(self):
        row = SimpleNamespace(center=0j, normal=1j, s=60)
        profile = SimpleNamespace(length=100, section=lambda a, b: [dict(x=-1, y=1), dict(x=4, y=3)])
        self.assertAlmostEqual(response.intersection(row, profile), 1.4)

    def test_bump_respects_an_active_bound_and_seam(self):
        x = [0.0] * 25
        upper = [1.0] * 25
        lower = [-1.0] * 25
        upper[10] = 0.1
        raised = refine.bump(x, lower, upper, x, 11, 6, 0.5)
        self.assertAlmostEqual(raised[10], 0.1)
        self.assertTrue(all(a <= p <= b for a, p, b in zip(lower, raised, upper)))
        self.assertTrue(all(v == 0 for v in x))
        self.assertIsNone(refine.bump(x, lower, upper, x, 2, 6, -0.5))
        self.assertIsNone(refine.bump(x, lower, upper, x, 11, 6, 0.001))

    def test_empirical_cost_never_changes_script_points(self):
        path = circle()
        calculation = refine.evaluate(path)
        self.assertGreater(calculation["conservative_s"], calculation["expected_s"])
        self.assertAlmostEqual(calculation["roughness_cost_s"], 0)
        self.assertEqual(path, circle())

    def test_acceleration_fit_uses_full_throttle_and_removes_grade(self):
        samples = [dict(t=i * 0.02, v=25, z=0.02 * i * 2.5, throttle=1,
                        brake=0, clutch=0, gear=3, gLat=0) for i in range(40)]
        engine = power.Engine.from_lap(samples)
        self.assertAlmostEqual(engine.lookup(3, 25, 0), 0.981)
        self.assertEqual(engine.lookup(4, 25, 2), 2)
        for field in [dict(throttle=0.5), dict(clutch=1), dict(brake=0.6), dict(gLat=1.1)]:
            self.assertFalse(power.Engine.from_lap([dict(s, **field) for s in samples]).axes)

    def test_shift_cut_is_local_to_one_prediction(self):
        engine = power.Engine({3: [(23, 3.2), (25, 3.0)], 4: [(31, 2.1)]})
        first = engine.start()
        self.assertEqual(first(32, 3.2, 1, 0), 0)
        self.assertAlmostEqual(first(32, 3.2, 1, 0), 0)
        self.assertAlmostEqual(first(32, 3.2, 1, 0), 2.1)
        self.assertAlmostEqual(engine.start()(24, 3, 1, 0), 3.1)
        shape = [dict(p, y=p["y"] * 0.55) for p in circle()]
        self.assertEqual(response.predict(shape, engine=engine), response.predict(shape, engine=engine))

    def test_controller_slack_gradient_including_wrap(self):
        radius = 35
        path = list(map(geometry.xy, circle(radius)))
        n = len(path)
        rows = [geometry.Station(z, -z / radius, 0, 0, i, -4, 4, "paving", "paving", False)
                for i, z in enumerate(path)]
        model = headroom.Model(rows, dict(x=radius, y=0, dir=dict(x=0, y=1)), solver.Recipe(), pace.Pace())
        x = model.initial(path)
        x[7] += 0.26
        x[10] += 0.06
        system = pace.System(len(x))
        value, original = model.evaluate(x, .01, system)
        self.assertTrue(math.isfinite(value))
        for i in [1, 3, 5, 6, 7, 9, 10, 11, 12, 118, 119]:
            delta = 1e-5
            x[i] += delta
            plus = model.evaluate(x, .01)[0]
            x[i] -= 2 * delta
            minus = model.evaluate(x, .01)[0]
            x[i] += delta
            self.assertAlmostEqual(system.g[i], (plus - minus) / (2 * delta), places=5)
        result = model.optimize(x)
        self.assertLess(model.evaluate(result, 0)[1], original)
        self.assertEqual(model.line(result)[0], path[0])

    def test_partial_throttle_calibration_checks_gear_and_acceleration(self):
        points = [dict(t=i * 0.02, v=20 + i * 0.04, gLat=-0.71, throttle=0.6, gear=3)
                  for i in range(13)]
        a = 0.9 * response.GRAVITY
        values = list(headroom.ratios(points, lambda p: a / 22**2))
        self.assertEqual(len(values), 1)
        self.assertAlmostEqual(values[0], a * (1 - 20.24 / 22) / 2)
        for field in [dict(throttle=1), dict(gLat=0), dict(gear=2)]:
            changed = points[:]
            changed[6] = dict(changed[6], **field)
            self.assertFalse(list(headroom.ratios(changed, lambda p: 0.02)))
        points[12]["v"] = points[0]["v"]
        self.assertFalse(list(headroom.ratios(points, lambda p: 0.02)))
