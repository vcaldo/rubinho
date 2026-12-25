"""The original simulator clock and the separate resolution interval have different roles."""
import unittest

from experiments.racing_line import resolution


def lap(kind, dt, duration):
    points = [dict(x=.1, y=0, z=0, t=0), dict(x=-1, y=0, z=0, t=duration-dt),
              dict(x=.1, y=0, z=0, t=duration)]
    gate = dict(x=0, y=0, dir=dict(x=1, y=0))
    return dict(gate=gate, path=points, start=kind, run_id="a")


class ResolutionTests(unittest.TestCase):
    def test_start_and_end_intervals_have_opposite_effects(self):
        standing, rolling = lap("standing", .02, 110), lap("rolling", .04, 100)
        low, high = resolution.bracket(standing, rolling, 100)
        self.assertAlmostEqual(low, 99.9595)
        self.assertAlmostEqual(high, 100.0205)
        self.assertEqual(rolling["path"][-1]["t"], 100)

    def test_require_the_original_cut_and_a_forward_crossing(self):
        standing, rolling = lap("standing", .02, 110), lap("rolling", .04, 100)
        for changed in [dict(rolling, run_id="b"), dict(rolling, start="standing"),
                        lap("rolling", .5, 100), lap("rolling", .02, 98)]:
            with self.assertRaises(ValueError):
                resolution.bracket(standing, changed, 100)
        rolling["path"][-2]["x"] = .01
        with self.assertRaises(ValueError):
            resolution.bracket(standing, rolling, 100)

    def test_interval_medians_allow_different_orderings(self):
        base = [(100, 103), (99, 101), (99, 104)]
        candidate = [(64, 65), (65, 67), (63, 66)]
        out = resolution.interval(base, candidate)
        self.assertEqual((out["base_low_s"], out["base_high_s"]), (99, 103))
        self.assertEqual((out["candidate_low_s"], out["candidate_high_s"]), (64, 66))
        self.assertAlmostEqual(out["gain_low_pct"], 100 * (1 - 66 / 99))
        self.assertAlmostEqual(out["gain_high_pct"], 100 * (1 - 64 / 103))
        with self.assertRaises(ValueError):
            resolution.interval(base, candidate[:2])
