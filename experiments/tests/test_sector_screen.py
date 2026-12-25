import unittest
from types import SimpleNamespace
from unittest.mock import patch

from experiments.racing_line import sector_screen


class WindowTests(unittest.TestCase):
    def setUp(self):
        self.course = SimpleNamespace(length=4300., locate=lambda x, y: (0, x),
                                      sections=[(0, -5, 0, 5, 0)])
        self.path = [dict(x=s, y=0, t=s*0.04, gear=3 if 1350 <= s <= 1390 else 4, v=25)
                     for s in range(4300)]

    @patch("experiments.racing_line.sector_screen.limits.frame", return_value=({}, 0, 0.9, False, {}))
    def test_overlap_with_uncounted_neutral(self, _contact):
        self.path[1350]["gear"] = 0
        result = {r["zone"]: r for r in sector_screen.windows(self.course, self.path)}
        lake = result["T4-5"]
        self.assertAlmostEqual(lake["elapsed_s"], (1810-1130)*0.04)
        self.assertAlmostEqual(lake["elapsed_s"], lake["to_exit_s"]+lake["after_exit_s"])
        self.assertEqual(lake["lowest_gear"], 3)
        self.assertEqual(result["T10"]["lowest_gear"], 4)
        self.assertAlmostEqual(lake["min_support_m"], 0.9)

    @patch("experiments.racing_line.sector_screen.limits.frame", return_value=({}, 0, None, False, {}))
    def test_lost_gate(self, _contact):
        with self.assertRaisesRegex(ValueError, "sector crossing"):
            list(sector_screen.windows(self.course, self.path[400:]))
