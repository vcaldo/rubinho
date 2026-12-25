"""Check the derived corner and exit details independently of the official clocks."""
import unittest
from unittest.mock import patch

from shared.projection import MARGIN, Track
from experiments.racing_line import diagnose, evidence, excursions, limits


class SectorTests(unittest.TestCase):
    def test_exit_depth_and_span_are_aggregated_once_per_affected_lap(self):
        events = [dict(id=k, all_tyres_beyond_m=m, sample_span_m=d)
                  for k, m, d in (("a", 0.6, 12), ("a", 1.8, 41), ("b", 1.0, 7))]
        self.assertEqual(excursions.repeated_extents(events),
                         dict(least_peak_m=1.0, median_peak_m=1.4, median_sample_span_m=30))
        self.assertIsNone(excursions.repeated_extents([])["median_peak_m"])

    def test_target_offset_uses_actual_chord_across_a_large_station_jump(self):
        course = Track([[i, -5, i, 5, 1] for i in range(165)])
        points = [dict(x=80, y=2), dict(x=102, y=4), dict(x=110, y=1)]
        self.assertAlmostEqual(excursions.target_offset(course, points, 81 + 3j, 1j, 81), 2 / 22 - 1)
        self.assertIsNone(excursions.target_offset(course, points, 50 + 0j, 1j, 50))

    def test_reference_summary_separates_uncertainty_and_incomplete_attempts(self):
        source = dict(id="sample", work="mock")
        laps = [dict(start="standing"), dict(start="rolling", valid=False, reasons=["unresolved"])]
        completed = dict(id="1", stage="reference", line="seam", status="finished",
                         rolling_lap_s=130, laps=laps)
        incomplete = dict(completed, id="2", rolling_lap_s=None, status="failed", laps=[])
        with patch.object(evidence, "records", return_value=[completed, incomplete]):
            row = excursions.reference_row(source, [])
            self.assertEqual(row["uncertain_only"], 1)
            self.assertEqual(row["eligible"], 0)
            self.assertEqual(row["failures"], 1)
            self.assertEqual(row["with_exit"], 0)
            self.assertEqual(row["fastest_clock_s"], 130)
            self.assertIsNone(row["deepest_m"])
            laps[1]["reasons"].append("exit")
            with self.assertRaisesRegex(ValueError, "extent"):
                excursions.reference_row(source, [])

    def test_gate_timing_crosses_wrap_and_keeps_total(self):
        points = [((3 + i) % 40, i / 10) for i in range(41)]
        times = diagnose.durations(points, 40, 4, [0, 10, 25])
        for a, b in zip(times, [1.0, 1.5, 1.5], strict=True):
            self.assertAlmostEqual(a, b)
        self.assertAlmostEqual(sum(times), 4.0)
        with self.assertRaisesRegex(ValueError, "Missing sector crossing"):
            diagnose.durations(points[:20], 40, 4, [0, 10, 25])

    def test_depth_refers_to_inside_edge_of_least_outside_tyre(self):
        track = Track([[i, -5, i, 5, 1] for i in range(25)])

        def sample(x, y, t):
            return dict(x=x, y=y, t=t,
                        wheels={name: dict(x=x, y=y + (i % 2), surface="ASPHALT", width=0.2, load=1.0)
                                for i, name in enumerate(limits.WHEELS)})

        result = excursions.extent(track, [sample(7, 5.6, 1), sample(8, 6, 1.1)])
        self.assertEqual(result["all_tyres_beyond_m"], 0.9)
        self.assertEqual(result["outermost_tyre_beyond_m"], 1.9)
        self.assertAlmostEqual(result["excess_over_margin_m"], 0.9 - MARGIN)
        self.assertEqual(result["deepest_s"], 1.1)
        self.assertEqual(result["sample_span_m"], 1.077)
        with self.assertRaisesRegex(ValueError, "Wheel evidence"):
            excursions.extent(track, [sample(7, 5.3, 1)])

    def test_summary_displays_regression_and_full_observed_range(self):
        baseline, candidate = [99, 100, 101], [100.5, 101.5, 102]
        result = evidence.compare(baseline, candidate)
        result.update(line="candidate", base_clean_s=baseline, candidate_clean_s=candidate)
        text = diagnose.summary(dict(validation=result, sector_medians=[]))
        self.assertIn("lost **1.500 s**", text)
        self.assertIn("-3.000 to +0.500 s", text)
        self.assertIn("90.000000 s", text)
