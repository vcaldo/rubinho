"""Keep the board-wide geometry survey separate from actual wheel decisions."""
import unittest
from pathlib import Path
from unittest.mock import patch

from tracks.interlagos import Track
from experiments.racing_line import survey


class SurveyTests(unittest.TestCase):
    def test_both_chords_and_signed_distance(self):
        course = Track([[i, -5, i, 5, 1] for i in range(90)])
        data = survey.clearance(course, [20 + 6j, 60 + 6j])
        self.assertEqual(data["worst_paint_m"], -1)
        self.assertEqual(data["outside_paint_m"], 80)
        self.assertIsNone(data["worst_pit_m"])
        self.assertEqual(data["unresolved_m"], 0)
        data = survey.clearance(course, [20 + 3j, 60 + 3j])
        self.assertEqual(data["worst_paint_m"], 2)
        self.assertEqual(data["outside_paint_m"], 0)

    def test_estimated_edges_and_missing_projection_do_not_count_as_paint(self):
        course = Track([[i, -5, i, 5, 0] for i in range(90)])
        data = survey.clearance(course, [20 + 6j, 60 + 6j])
        self.assertIsNone(data["worst_paint_m"])
        self.assertEqual(data["worst_pit_m"], -1)
        self.assertEqual(data["outside_pit_m"], 80)
        data = survey.clearance(course, [20 + 50j, 60 + 50j])
        self.assertEqual(data["unresolved_m"], 80)

    def test_no_geometry_after_load_error(self):
        row = dict(replay=5)
        with patch.object(survey.ai_lap, "load_lap", side_effect=ValueError("Invalid input")):
            survey.assess(row, Path(__file__), None, {})
        self.assertEqual(row["outcome"], "rejected")
        self.assertEqual(row["reason"], "Invalid input")
        self.assertNotIn("seam_sha256", row)
        self.assertEqual(len(row["input_sha256"]), 64)
