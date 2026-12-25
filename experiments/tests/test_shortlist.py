"""Exercise the reserved primary slot without opening BeamNG or reading real outcomes."""
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from experiments.racing_line import shortlist


def attempt(name, ident, clock, overlap, stage="search", ok=True):
    return dict(line=name, id=ident, rolling_lap_s=clock, stage=stage, status="finished",
                laps=[{}, dict(start="rolling", valid=ok, min_support_m=overlap)])


class ShortlistTests(unittest.TestCase):
    def test_selects_eligible_screen_ignoring_all_reference_and_validation_clocks(self):
        rows = [attempt("seam", "00", 1, 1, "reference"),
                attempt("a", "01", 100, .2199), attempt("b", "02", 101, .8, ok=False),
                attempt("c", "04", 120, .50), attempt("d", "03", 120, .22),
                attempt("a", "05", 80, 1, "validation-blend-1")]
        selected = shortlist.parent(rows, ["a", "b", "c", "d"], .22)
        self.assertEqual(selected["id"], "03")
        self.assertIsNone(shortlist.parent(rows, ["a", "b", "c", "d"], .51))
        with self.assertRaisesRegex(ValueError, "Complete"):
            shortlist.parent(rows[:-2], ["a", "b", "c", "d"], .22)

    def test_reserve_freezes_original_logs_and_ranks_only_the_two_alternatives(self):
        def fake(work, name):
            return dict(name=name, score_s=100 if name == "polish-dense" else 140, log_sha256="hash")
        with tempfile.TemporaryDirectory() as here, patch.object(shortlist, "result", fake):
            work = Path(here)
            saved = shortlist.reserve(work)
            self.assertEqual(shortlist.reserve(work), saved)
            self.assertEqual([r["name"] for r in saved["retained"]], [*shortlist.FIXED, "polish-dense"])
            with patch.object(shortlist, "result", side_effect=lambda w, n: dict(fake(w, n), log_sha256="changed")):
                with self.assertRaisesRegex(ValueError, "Frozen"):
                    shortlist.reserve(work)

    def test_must_reserve_before_access_to_parent_or_simulator(self):
        with tempfile.TemporaryDirectory() as here:
            with self.assertRaisesRegex(ValueError, "Reserve"):
                shortlist.fill(Path(here) / "samples.json")
