"""Adaptive screens have independent IDs and a sealed plan ahead of fresh validation."""
import math
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from experiments.racing_line import bench, campaign, explore, intervals


class IntervalTests(unittest.TestCase):
    def test_close_only_on_full_periods(self):
        grid = list(range(0, 1001, 5))
        limits = [8 + 5 * math.sin(i / 30) ** 2 for i in grid[:-1]]
        for values, ratio in intervals.PATTERNS.values():
            positions = intervals.knots(grid, limits, values, ratio)
            self.assertEqual(len(positions) % len(values), 0)
            self.assertEqual(positions[0], 0)
            lengths = [q - p for p, q in zip(positions, positions[1:] + [grid[-1]])]
            self.assertGreater(min(lengths), 3.1)
            self.assertLess(max(lengths), 16.1)
            for i, d in enumerate(lengths):
                if not values[i % len(values)]:
                    self.assertAlmostEqual(d, intervals.SHORT)

    def test_reject_broken_patterns(self):
        for weights in ((), (0, 0), (1.01, 0.1), (-0.1, 0.3)):
            with self.assertRaises(ValueError):
                intervals.knots([0, 10, 20, 30], [7, 7, 7], weights, 1)


class AdaptiveTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        self.manifest = root / "manifest.json"
        source = root / "source.json"
        source.write_bytes(b"{}")
        self.work = root / "primary-explore"
        self.entry = dict(group="primary", eligible=True, input_sha256=bench.digest(source.read_bytes()),
                          input=str(source), work=str(root / "interlagos"))
        campaign.freeze(self.manifest, dict(samples=[self.entry]))
        self.rows = []
        self.scripts = {"one": "a", "two": "b", "repeat": "a"}
        self.enterContext(patch.object(explore.archive, "calibration"))
        self.enterContext(patch.object(explore.evidence, "records", return_value=self.rows))
        self.enterContext(patch.object(explore, "fingerprint", side_effect=lambda w, k, s, c:
                                       dict(line=k, script_sha256=self.scripts[k])))

    def plan(self, *keys):
        return explore.waves(self.manifest, names=keys)[2]

    def test_open_search_audit_allows_unmeasured_candidates_but_no_validation(self):
        self.plan("one","two")
        campaign.freeze(self.work/"protocol.json",{})
        campaign.freeze(self.work/"campaign-state.json",dict(phase="search"))
        campaign.freeze(self.work.parent/"interlagos"/"reference.json",dict(line="seam"))
        candidate = self.work/"lines"/"one.json"
        campaign.freeze(candidate,dict(schema="test"))
        decision = dict(status="ready",script_sha256="a",file_sha256=bench.digest(candidate.read_bytes()))
        campaign.freeze(self.work/"search.json",dict(one=decision))
        with patch.object(explore.control,"verify"), \
                patch.object(explore.evidence,"reference",return_value=dict(line="seam")):
            with self.assertRaisesRegex(ValueError,"No measured"):
                explore.verify_paused(self.manifest,"explore")
            self.rows.append(dict(line="one",script_sha256="a",id="10",stage="search"))
            self.assertEqual(explore.verify_paused(self.manifest,"explore"),self.work)
            (self.work/"raw"/"10").mkdir(parents=True)
            self.assertEqual(explore.verify_paused(self.manifest,"explore"),self.work)
            (self.work/"raw"/"interrupted").mkdir()
            with self.assertRaisesRegex(ValueError,"interrupted"):
                explore.verify_paused(self.manifest,"explore")
            campaign.freeze(self.work/"sealed.json",{})
            with self.assertRaisesRegex(ValueError,"precede validation"):
                explore.verify_paused(self.manifest,"explore")

    def test_order_and_seal(self):
        self.assertEqual(self.plan("one"), ["one"])
        self.assertEqual(self.plan(), ["one"])
        with self.assertRaisesRegex(ValueError, "earlier waves"):
            self.plan("two")
        campaign.freeze(self.work / "protocol.json", {})
        self.rows.append(dict(line="one", script_sha256="a", id="10", stage="search"))
        with self.assertRaisesRegex(ValueError, "Duplicate"):
            self.plan("repeat")
        self.assertEqual(self.plan("two"), ["one", "two"])
        self.rows.append(dict(line="two", script_sha256="b", id="11", stage="search"))
        with patch.object(explore.study, "drive") as runner:
            explore.run(self.manifest, 0, finish=True)
            self.assertEqual(runner.call_args.args[-2], ["one", "two"])
            explore.run(self.manifest, 0)
            self.assertEqual(runner.call_count, 2)
        with self.assertRaisesRegex(ValueError, "closed"):
            self.plan("one")
        self.rows[0]["id"] = "0"
        with self.assertRaisesRegex(ValueError, "earlier measured"):
            self.plan()

    def test_independent_tags_and_changed_scripts(self):
        with self.assertRaises(ValueError):
            explore.setup(self.manifest, "../interlagos")
        with self.assertRaises(ValueError):
            explore.setup(self.manifest, "confirm")
        self.plan("one")
        self.scripts["one"] = "changed"
        with self.assertRaisesRegex(ValueError, "Geometry changed"):
            self.plan()
        self.assertEqual(explore.waves(self.manifest, "next", ["one"])[2], ["one"])

    def test_no_searching_after_validation(self):
        self.plan("one")
        campaign.freeze(self.work / "protocol.json", {})
        self.rows.append(dict(line="seam", script_sha256="seam", id="10", stage="validation-explore-1"))
        with self.assertRaisesRegex(ValueError, "amend"):
            self.plan("two")


if __name__ == "__main__":
    unittest.main()
