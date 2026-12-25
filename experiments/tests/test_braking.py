"""The printable guide describes the applied pedals of one actual validation lap."""
import unittest
import xml.etree.ElementTree as ET

from tracks.interlagos import Track
from experiments.racing_line import braking


class BrakingTests(unittest.TestCase):
    def setUp(self):
        self.course = Track([[i, -5, i, 5, 1] for i in range(201)])
        self.path = [dict(t=i * 0.05, x=i + 1, y=0, brake=0.1 if 3 <= i <= 18 and i != 10 else 0,
                          throttle=0.9 if 26 <= i <= 28 or 34 <= i <= 44 else 0.2,
                          v=20 + abs(i - 25) * 0.2, gear=3 if i < 10 else 2) for i in range(60)]

    def test_merge_release_and_require_sustained_power(self):
        episode, = braking.episodes(self.path)
        self.assertEqual(episode, (3, 18, 25, 34, 0.1))
        row, = braking.measure(self.course, self.path, "A")
        self.assertEqual(row["low_kmh"], 72)
        self.assertEqual(row["brake_m"], 4)
        self.assertEqual(row["power_m"], 35)
        self.assertEqual(row["entry_gear"], 3)
        self.assertEqual(row["low_gear"], 2)

    def test_short_taps_missing_power_and_discontinuous_records(self):
        self.assertEqual(list(braking.episodes(self.path[:14])), [])
        episode, = braking.episodes(self.path[:38])
        self.assertIsNone(episode[3])
        with self.assertRaisesRegex(ValueError, "continuous"):
            list(braking.episodes(self.path[:5] + self.path[10:]))

    def test_range_skips_ambiguous_nearby_brake_markers(self):
        a, = braking.measure(self.course, self.path, "A")
        b = dict(a, id="B", brake_m=16)
        wrong = dict(a, id="C", turn="2")
        d = dict(a, id="D", brake_m=40)
        values, = braking.comparable([a], [[a], [b], [wrong], [d], [a, b]], self.course.length)
        self.assertEqual((values["earliest_m"], values["latest_m"]), (4, 16))
        self.assertEqual((values["repeats"], values["total"]), (2, 5))
        diagram = ET.fromstring(braking.overview(self.course, [values]))
        self.assertEqual(len(diagram.findall(".//circle")), 1)
        result = dict(line="line&2", base_s=131.6, candidate_s=128.1)
        page = braking.render(self.course, [values], result, "A")
        self.assertIn("line&amp;2", page)
        self.assertIn("131.600", page)
        self.assertIn("2/5", page)
        self.assertNotIn("$diagram", page)
