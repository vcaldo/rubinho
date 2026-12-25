"""The second study must be resumable without reusing a comparison or another source."""
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from experiments.racing_line import bench, campaign, followup


def record(stage, line, status="finished"):
    return dict(stage=stage, line=line, status=status)


class FollowupTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.manifest = self.root / "samples.json"
        self.primary = dict(id="primary", eligible=True, group="primary", work="a", input_sha256="hash_a")
        self.extra = dict(id="replay-1", eligible=True, group="external", work="b", input_sha256="hash_b")

    def cohort(self, other):
        self.manifest.write_text(json.dumps(dict(schema=campaign.SCHEMA, samples=[self.primary, other])))
        return followup.load_cohort(self.manifest)

    def test_isolated_directories_and_inputs(self):
        root, entries = self.cohort(self.extra)
        self.assertEqual(root, self.root / "response")
        self.assertEqual([e["parent_work"] for e in entries], ["a", "b"])
        self.assertEqual(Path(entries[1]["work"]), root / "replay-1")
        for changed in [dict(work="a"), dict(id="Primary"), dict(input_sha256="hash_a"), dict(id="../elsewhere")]:
            with self.assertRaises(ValueError):
                self.cohort(dict(self.extra, **changed))

    def test_frozen_plan_rejects_drift(self):
        root, _ = self.cohort(self.extra)
        plan = followup.specification(self.manifest)
        destination = root / "plan.json"
        campaign.freeze(destination, plan)
        campaign.freeze(destination, followup.specification(self.manifest))
        self.assertEqual(plan["search_starts_max"], 3)
        self.assertEqual(plan["target_ratio"], 0.90)
        with patch.object(followup.refine, "ROBUST_WEIGHT", 0.50), self.assertRaises(ValueError):
            campaign.freeze(destination, followup.specification(self.manifest))

    def test_parent_never_uses_validation(self):
        seam = record("reference", "seam")
        rows = [seam, record("validation-final-1", "pace"), record("search", "pace", "failed")]
        self.assertIs(followup.parent_for(rows, "pace", seam), seam)
        fresh = record("search", "pace")
        self.assertIs(followup.parent_for(rows + [fresh], "pace", seam), fresh)

    def test_inheritance_does_not_replace_bytes(self):
        old = self.root / "old.zip"
        new = self.root / "evidence" / "new.zip"
        old.write_bytes(b"same bytes\n")
        self.assertEqual(followup.inherit_file(old, new), bench.digest(old.read_bytes()))
        followup.inherit_file(old, new)
        old.write_bytes(b"changed")
        with self.assertRaises(ValueError):
            followup.inherit_file(old, new)
        self.assertEqual(new.read_bytes(), b"same bytes\n")

    def test_one_screen_per_recipe_in_order_even_on_resume(self):
        start = record("reference", "seam")
        a, b, c = [record("search", p.name) for p in followup.PROPOSALS]
        finish = record("validation-" + followup.SERIES, "seam")
        followup.verify_stages([start, a, b, c, finish])
        followup.verify_stages([start, a, c, finish])
        for series in [[b, a], [start, a, a], [a, finish, c], [record("validation-final-1", "pace")]]:
            with self.assertRaises(ValueError):
                followup.verify_stages(series)

    def test_different_input_and_missing_reference_never_drive(self):
        lap = self.root / "example.beamlap"
        lap.write_bytes(b"sanitized placeholder")
        item = dict(self.primary, input=lap, parent_work=self.root / "old")
        with self.assertRaisesRegex(ValueError, "Source differs"):
            followup.initial_evidence(item, {})
        item["input_sha256"] = bench.digest(lap.read_bytes())
        with self.assertRaisesRegex(ValueError, "No frozen seam reference"):
            followup.initial_evidence(item, {})

    def test_resume_validation_preserves_failures_exits_and_extra_baseline(self):
        def append(rows, stage, line, state="clean"):
            rows.append(dict(id=str(len(rows)), line=line, stage=stage, protocol_sha256="same",
                             script_sha256=line, rolling_lap_s=130 if line == "seam" else 129,
                             status="failed" if state == "failure" else "finished",
                             laps=[{}, dict(start="rolling", valid=state == "clean")]))

        rows = []
        for _ in range(3):
            append(rows, "reference", "seam")
        stage = "validation-" + followup.SERIES
        append(rows, stage, "seam")
        append(rows, stage, "exit-pace", "failure")
        append(rows, stage, "seam")
        ctx = SimpleNamespace(work=self.root)
        starts = []

        def complete(context, course, current, line, journal):
            starts.append(line)
            append(journal, current, line, "exit" if len(starts) == 1 else "clean")

        with patch.object(campaign, "start", side_effect=complete):
            result = campaign.validate(ctx, None, rows, "exit-pace", followup.SERIES)
            repeated = campaign.validate(ctx, None, rows, "exit-pace", followup.SERIES)
        self.assertEqual(starts, ["exit-pace"] + ["seam", "exit-pace"] * 3)
        self.assertEqual(result, repeated)
        self.assertEqual(result["ids"], list(map(str, range(3, 13))))
        self.assertEqual(result["base_clean_s"], [130] * 5)
        self.assertEqual(result["candidate_clean_s"], [129] * 3)
        self.assertTrue(result["confirmed"])
        self.assertFalse(result["met"])


if __name__ == "__main__":
    unittest.main()
