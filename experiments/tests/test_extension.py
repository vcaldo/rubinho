"""An adaptive study adds fresh validated series without reusing selection clocks."""
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from experiments.racing_line import apex, bundle, campaign, confirmation, explore, results


class ExtensionTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.work = self.root / explore.NAME

    def test_only_new_validations_compete_with_fixed_holdout(self):
        early = dict(study="v1", candidate_s=99.)
        fixed = dict(study=confirmation.NAME, candidate_s=112.)
        later = dict(study=explore.NAME, candidate_s=111.)
        self.assertIs(results.after_confirmation([early, fixed, later]), later)
        later["candidate_s"] = fixed["candidate_s"]
        self.assertIs(results.after_confirmation([early, fixed, later]), fixed)
        with self.assertRaises(ValueError):
            results.after_confirmation([early, later])
        with self.assertRaises(ValueError):
            results.after_confirmation([early, fixed, fixed])

    def test_check_new_study_names_and_order_before_indexing(self):
        source = self.root / "samples.json"
        with self.assertRaisesRegex(ValueError, "distinct"):
            results.index(source, [], extensions=["explore"])
        with self.assertRaisesRegex(ValueError, "distinct"):
            results.index(source, [], final=True, extensions=["explore", "explore"])
        campaign.freeze(self.work / "policy.json", {})
        self.assertFalse(explore.allowed_folder(self.root, self.work.relative_to(self.root)))
        campaign.freeze(self.work / "sealed.json", {})
        self.assertTrue(explore.allowed_folder(self.root, self.work.relative_to(self.root)))
        self.assertFalse(explore.allowed_folder(self.root, self.work))
        self.assertFalse(explore.allowed_folder(self.root, Path("../primary-explore")))
        campaign.freeze(self.root / "integrity.json", dict(studies=[dict(study=k) for k in
                        ["v1", confirmation.NAME, explore.NAME]]))
        with patch.object(bundle, "ROOT", self.root):
            self.assertEqual(bundle.extensions(), [explore.NAME])

    def test_reject_broken_adaptive_seal(self):
        entry = dict(work=self.work.as_posix())
        campaign.freeze(self.work / "waves" / "001.json", {"scripts": ["one"]})
        campaign.freeze(self.work / "sealed.json", dict(order=["one"], waves=["not a digest"]))
        with patch.object(explore, "waves", return_value=(entry, None, ["one"])):
            with self.assertRaisesRegex(ValueError, "seal"):
                explore.verify_extension(self.root / "samples.json", "explore")


class CompensationTests(unittest.TestCase):
    def test_limit_within_window_on_same_side_only(self):
        def row(s, h, direction):
            return SimpleNamespace(s=s, overlap=h, side=direction), None
        fp = SimpleNamespace(bounds=[row(250, .12, 1), row(500, .64, 1), row(510, .11, -1), row(570, .35, 1)])
        self.assertAlmostEqual(apex.amplitude(fp, 500, 90, 1, .2), .64-.2-apex.EXTRA)
        self.assertEqual(apex.amplitude(fp, 500, 90, -1, .2), 0.)
        self.assertLessEqual(apex.amplitude(fp, 1000, 90, -1, .2), apex.MAXIMUM)

    def test_overextension_has_no_proposal(self):
        fp = SimpleNamespace(bounds=[(SimpleNamespace(s=s, overlap=.18, side=1), None) for s in range(400, 800)])
        self.assertEqual(list(apex.proposals(fp, "Sol", apex.Recipe(earliest=.8))), [])
