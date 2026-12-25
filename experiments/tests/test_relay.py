"""Fixed-station entry speed corrections only redistribute a measured sector clock."""
import math
import unittest

from experiments.racing_line import relay


def point(t, **kw):
    return dict(t=t, v=20., throttle=kw.get("throttle", 1.), brake=kw.get("brake", 0.))


class RelayTests(unittest.TestCase):
    def test_constant_speed_has_the_analytic_credit(self):
        for inputs, rate in [({}, relay.FADE), ({"throttle":0.8}, relay.RESPONSE/20.),
                             ({"brake":0.4}, relay.BRAKE)]:
            path = [point(i*0.02, **inputs) for i in range(6001)]
            values = relay.price(path)
            self.assertAlmostEqual(values[0], 1./rate/20., places=8)
        with self.assertRaises(ValueError):
            relay.price([point(1.), point(0.)])
        with self.assertRaises(ValueError):
            relay.price([point(0.), point(10.)])

    def test_velocity_credit_is_conserved_at_all_boundaries(self):
        base = [dict(velocity=20., credit=0.052, duration_s=5.) for _ in range(8)]
        measured = [dict(velocity=20.+float(j==0), duration_s=4.95) for j in range(8)]
        relay.adjust(measured, base)
        self.assertAlmostEqual(measured[0]["adjusted_s"], 0.002)
        self.assertAlmostEqual(measured[-1]["adjusted_s"], -0.102)
        self.assertAlmostEqual(math.fsum(x["raw_s"] for x in measured),
                               math.fsum(x["adjusted_s"] for x in measured))

    def test_interpolation(self):
        self.assertEqual(relay.interpolate(1., 3., [[0., 2.], [1., 5.]], 0, [2.]), (0, [1., 3.]))
        for a,b in [(4., 1.), (1., 21.), (2., 4.), (0., 1.)]:
            self.assertIsNone(relay.interpolate(a, b, [[0., 2.]], 0, [2.]))

    def test_guard_prefers_the_soft_free_alternative_and_skips_ineligible_trials(self):
        def case(name, score, pick, soft=0.):
            metrics = [dict(minimum_m=0.2, soft_s=soft, adjusted_s=score, raw_s=score, forecast_s=score)
                       for _ in relay.GATES]
            return dict(line=name, metrics=metrics, selections=[pick]*len(relay.GATES))
        cases = [case("first", -0.01, 2), case("second", -0.02, 3, 0.005), dict(line="rejected")]
        self.assertEqual(relay.recommend(cases, "guard"), [2]*len(relay.GATES))
        for mode in ("transfer", "clock", "blend"):
            self.assertEqual(relay.recommend(cases, mode), [3]*len(relay.GATES))
