"""Keep the selected geometry independent of the final comparison."""
import unittest
from pathlib import Path
from unittest.mock import patch

from experiments.racing_line import confirmation, results


def row(i):
    reference = i < 3
    seam = reference or i % 2 == 1
    return dict(id=str(i), stage="reference" if reference else confirmation.STAGE,
                line="seam" if seam else "winner", protocol_sha256="settings",
                script_sha256="seam" if seam else "fixed", status="finished",
                laps=[{}, dict(start="rolling", valid=True)],
                rolling_lap_s=100 if seam else 91)


class ConfirmationTests(unittest.TestCase):
    def setUp(self):
        self.rows = [row(i) for i in range(9)]
        self.choice = dict(reference_ids=["0", "1", "2"], line="winner", script_sha256="fixed")

    def test_select_by_time_before_looking_at_the_repeat(self):
        slow = dict(work="interlagos", candidate_s=83, confirmed=True, stage="validation-one")
        fast = dict(slow, work="primary-preview", candidate_s=80)
        tie = dict(fast, work="primary-polish")
        incomplete = dict(slow, confirmed=False, candidate_s=79)
        self.assertIs(confirmation.rank([incomplete, slow, tie, fast]), fast)
        with self.assertRaises(ValueError):
            confirmation.rank([incomplete])

    def test_only_new_pairs_confirm_and_resume_after_a_missing_turn(self):
        for size in range(3, 9):
            self.assertFalse(confirmation.check(self.rows[:size], self.choice, set())["confirmed"])
        result = confirmation.check(self.rows, self.choice, set())
        self.assertTrue(result["confirmed"])
        self.assertFalse(result["met"])
        self.assertEqual(result["gain_pct"], 9)
        self.rows[4]["laps"][1]["valid"] = False
        self.assertFalse(confirmation.check(self.rows, self.choice, set())["confirmed"])
        repeated = confirmation.check(self.rows + [row(9), row(10)], self.choice, set())
        self.assertEqual(len(repeated["base_clean_s"]), 4)
        self.assertEqual(len(repeated["candidate_clean_s"]), 3)
        self.assertTrue(repeated["confirmed"])

    def test_refuse_old_measurements_changed_geometry_and_extra_starts(self):
        with self.assertRaisesRegex(ValueError, "fresh"):
            confirmation.check(self.rows, self.choice, {"7"})
        with self.assertRaisesRegex(ValueError, "frozen script"):
            confirmation.check(self.rows, dict(self.choice, script_sha256="different"), set())
        with self.assertRaisesRegex(ValueError, "after the first"):
            confirmation.check(self.rows + [row(9)], self.choice, set())
        with self.assertRaisesRegex(ValueError, "fresh"):
            confirmation.check([*self.rows[:3], dict(row(3), stage="search")], self.choice, set())

    def test_failed_repeat_is_never_replaced_by_a_successful_selection(self):
        entry = dict(eligible=True, group="primary")
        studies = [("v1", Path("a")), (confirmation.NAME, Path("b"))]
        with patch("experiments.racing_line.campaign.report_row", side_effect=[
            dict(candidate_s=94., outcome="improved"), dict(outcome="inconclusive")]):
            result = results.selection(entry, studies, {}, final=True)
        self.assertEqual(result["outcome"], "inconclusive")
        self.assertNotIn("candidate_s", result)
        with self.assertRaisesRegex(ValueError, "--confirmation"):
            results.index(Path("unused/samples.json"), [Path("unused") / confirmation.NAME])
