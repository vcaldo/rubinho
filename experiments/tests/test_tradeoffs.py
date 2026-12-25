"""Section minima are a descriptive check on the primary search, never a confirmation."""
import unittest
from pathlib import Path
from unittest.mock import patch

from experiments.racing_line import confirmation, explore, tradeoffs


def row(ident, *times):
    return dict(id=ident, line="screen-" + ident, rolling_s=sum(times), parts=times)


class TradeoffTests(unittest.TestCase):
    def test_only_verified_extensions_are_added_to_the_six_study_library(self):
        manifest = Path("example/samples.json")
        study = manifest.parent / "primary-adaptive"
        with patch.object(explore, "verify_extension", return_value=study) as verify, \
                patch.object(tradeoffs, "collect", side_effect=LookupError) as collect:
            with self.assertRaises(ValueError):
                tradeoffs.report(manifest, ["adaptive", "adaptive"])
            verify.assert_not_called()
            with self.assertRaises(LookupError):
                tradeoffs.report(manifest, ["adaptive"])
            verify.assert_called_once_with(manifest, "adaptive")
            collect.assert_called_once_with(manifest, (*confirmation.STUDIES, "primary-adaptive"))

    def test_partition_covers_whole_lap_without_a_short_tail(self):
        for name, gates in tradeoffs.partitions(4310).items():
            if name == "turns":
                self.assertEqual(len(gates), 13)
                continue
            self.assertEqual(gates[0], 0)
            for left, right in zip(gates, gates[1:] + [4310]):
                self.assertAlmostEqual(right - left, 4310 / len(gates))

    def test_switches_include_the_join_and_duration_matches_the_fastest_segments(self):
        result = tradeoffs.minima([row("b", 20, 6, 8), row("a", 9, 6, 10)], [0, 100, 200], "parts")
        self.assertEqual(result["sum_s"], 23)
        self.assertEqual(result["saved_s"], 2)
        self.assertEqual(result["switches"], 2)
        self.assertEqual([r["fastest_id"] for r in result["segments"]], ["a", "a", "b"])
        self.assertEqual(result["segments"][-1]["end_m"], 0)

    def test_one_best_clock_cannot_gain_and_partial_partitions_fail(self):
        self.assertEqual(tradeoffs.minima([row("a", 1, 2)], [0, 100], "parts")["saved_s"], 0)
        for group in ([], [row("a", 2)], [row("a", 2, 3), row("b", 2, 3, 5)]):
            with self.assertRaises(ValueError):
                tradeoffs.minima(group, [0, 100], "parts")
