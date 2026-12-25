"""Local changes leave the looping gate and the eligibility calculation untouched."""
import copy
import io
import unittest
from contextlib import redirect_stdout
from dataclasses import asdict
from pathlib import Path
from unittest.mock import patch

from experiments.racing_line import approach, geometry, polish, polish_study, power
from test_preview import car, path, ring
from tracks.interlagos import Track


class LocalSearchTests(unittest.TestCase):
    def setUp(self):
        self.course = Track([[a.real, a.imag, b.real, b.imag, 1] for a, b in zip(ring(85), ring(75))])
        self.points = path()
        self.points[0].update(dir=dict(x=0, y=1, z=0), up=dict(x=0, y=0, z=1))

    def test_slide_shifts_along_the_curve_and_keeps_count(self):
        saved = copy.deepcopy(self.points)
        proposal = polish.slide(self.points, 128, 40, 2)
        self.assertEqual(self.points, saved)
        self.assertEqual(proposal[:12], saved[:12])
        self.assertEqual(proposal[40:], saved[40:])
        self.assertEqual(len(proposal), len(saved))
        self.assertLess(proposal[24]["x"], saved[24]["x"] - 1.8)
        self.assertAlmostEqual(abs(geometry.xy(proposal[24])), 80, places=2)
        self.assertTrue(all(set(p) == set("xyz") for p in proposal[1:]))
        with self.assertRaises(ValueError):
            polish.slide(self.points, 42, 30, 1)

    def test_empty_update_cannot_qualify(self):
        score = polish.score(self.points, power.Engine({}), 0.5)
        self.assertFalse(score.admissible(score))
        fitted = approach.Footprint(self.course, self.points, [car(90, 4.9)])
        output, log = polish.attempt(self.course, {"path": self.points}, power.Engine({}), fitted,
                                     self.points, score, 0.5, 0.1)
        self.assertIsNone(output)
        self.assertEqual(log["rejected"], "cost")
        self.assertFalse(polish.Score(95, 98, 101, 100, 0).admissible(polish.Score(100, 100, 100, 100, 0)))

    def test_reject_footprint_changes_before_using_observations_far_from_parent(self):
        sample = car(90, 4.9)
        fit = approach.Footprint(self.course, self.points, [sample])
        minimum, station = polish.mobility(self.course, self.points, fit, 0.1)
        self.assertAlmostEqual(minimum, 0.2, places=3)
        self.assertAlmostEqual(station, self.course.locate(sample["x"], sample["y"])[1])
        with self.assertRaisesRegex(ValueError, "wheel"):
            polish.mobility(self.course, path(radius=79.5), fit, 0.1)
        with self.assertRaisesRegex(ValueError, "far"):
            polish.mobility(self.course, path(radius=82), fit, 0.1)

    def test_ineligible_screen_cannot_train_a_child(self):
        with patch.object(approach, "context", return_value=(None, None, None, None, None, dict(eligible=False))):
            with self.assertRaisesRegex(ValueError, "eligible"):
                polish.build(Path("manifest"), Path("parent"), "pilot", Path("test"), "child")

    def test_guard_checks_both_approach_estimates_and_relaxation(self):
        trial = polish.Score(100, 100, 100, 100, 0)
        for nominal, measured in [(1.02, 0.9), (0.9, 0.991)]:
            data = dict(max_ratio=nominal, from_trace_max_ratio=measured)
            with patch.object(polish.preview, "describe", return_value=data):
                with self.assertRaisesRegex(ValueError, "split"):
                    polish.check_splits(None, None, None, None, trial)
        ok = dict(max_ratio=0.98, from_trace_max_ratio=0.98)
        with patch.object(polish.preview, "describe", return_value=ok):
            self.assertEqual(polish.check_splits(None, None, None, None, trial), ok)
            with self.assertRaisesRegex(ValueError, "split"):
                polish.check_splits(None, None, None, None, polish.Score(100, 100, 100, 100, 1))

    def test_reconstruct_both_move_types_and_detect_changed_logs(self):
        def accepted(course, original, engine, footprint, points, old, *args):
            t = old.cost_s - 0.01
            result = polish.Score(t, t, t, t, 0)
            return result, asdict(result)

        steps = (("offset", 84, 0.1), ("slide", 64, 0.2))
        with (patch.object(polish, "PASSES", steps), patch.object(polish, "attempt", accepted),
              patch.object(polish, "score", return_value=polish.Score(100, 100, 100, 100, 0)),
              redirect_stdout(io.StringIO())):
            points, log = polish.search(self.course, {}, None, self.points, [car(90)], 0.5, 0.4, steps)
            self.assertNotEqual(points, self.points)
            self.assertEqual(polish_study.replay(self.points, log), points)
            broken = copy.deepcopy(log)
            broken["passes"][1]["moves"][0]["accepted_m"] = 0
            with self.assertRaisesRegex(ValueError, "chosen move"):
                polish_study.replay(self.points, broken)
            log["passes"][0]["moves"].pop()
            with self.assertRaisesRegex(ValueError, "Incomplete"):
                polish_study.replay(self.points, log)
