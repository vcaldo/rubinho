"""Independent accounting of the current experiment and repeated screening references."""
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from experiments.racing_line import bench, campaign, followup, ledger, results


def row(i, line, time, stage="reference", valid=True):
    return dict(id=str(i), stage=stage, line=line, status="finished", rolling_lap_s=time,
                laps_s=[150, time], top_speed_kmh=180, damage=0, script_sha256=line, protocol_sha256="fixed",
                laps=[dict(start="standing"), dict(start="rolling", valid=valid, sha256="telemetry")])


class LedgerTests(unittest.TestCase):
    def setUp(self):
        self.sample = dict(id="driver-a", input_sha256="a")
        self.base = [row(i, "seam", t) for i, t in enumerate([130, 131, 135])]

    def test_inheritance_counted_once_only_with_same_fingerprint(self):
        out = {}
        self.assertTrue(ledger.add(out, self.sample, "v1", self.base[0], "zip"))
        self.assertFalse(ledger.add(out, self.sample, "v2", self.base[0], "zip"))
        self.assertEqual(len(out), 1)
        with self.assertRaises(ValueError):
            ledger.add(out, self.sample, "v3", self.base[0], "different")
        with self.assertRaises(ValueError):
            ledger.add(out, dict(self.sample, id="driver-b"), "v2", self.base[0], "zip")
        race = row(10, "new", 89, "validation-test")
        ledger.add(out, self.sample, "v1", race, "same")
        with self.assertRaises(ValueError):
            ledger.add(out, self.sample, "v2", race, "same")

    def test_validation_does_not_depend_on_screening_times_or_exits(self):
        rows = self.base + [row(3, "new", 50, "search")]
        for i, time in enumerate([100, 90.01, 100, 30, 101, 90, 99, 90.01]):
            rows.append(row(i + 4, "new" if i % 2 else "seam", time, "validation-test", valid=i != 3))
        result, = ledger.check_comparisons(rows)
        self.assertEqual(result["base_s"], 100)
        self.assertEqual(result["candidate_s"], 90.01)
        self.assertFalse(result["met"])
        self.assertTrue(result["confirmed"])
        self.assertFalse(ledger.check_comparisons(rows[:-1])[0]["confirmed"])
        with self.assertRaises(ValueError):
            ledger.check_comparisons(rows[1:])

    def test_mixed_stages_and_original_rejected(self):
        for other in [row(5, "base", 100), row(5, "seam", 100, "seam-control"),
                      row(5, "other", 100, "validation-test")]:
            with self.assertRaises(ValueError):
                ledger.check_comparisons(self.base + [other])

    def test_unknown_track_contact_is_distinct_from_an_exit(self):
        start = self.base[0]
        start["laps"][1].update(valid=False, reasons=["unresolved"], events=[dict(kind="unresolved")])
        start["partial"] = dict(events=[dict(kind="exit")])
        record = ledger.describe(self.sample, "v1", start, "archive")
        self.assertTrue(record["rolling_uncertain"])
        self.assertEqual(record["partial_exits"], 1)
        self.assertEqual(record["rolling_exits"], 0)
        self.assertFalse(record["eligible"])

    def test_select_lowest_validated_time_and_preserve_its_baseline(self):
        faster_gain = dict(base_s=147.0, candidate_s=130, gain_pct=11.56, outcome="improved")
        faster_lap = dict(base_s=137.0, candidate_s=128, gain_pct=6.57, outcome="improved")
        incomplete = dict(screened_s=94, outcome="inconclusive")
        self.assertIs(results.best([incomplete, faster_gain, faster_lap]), faster_lap)
        self.assertIs(results.best([incomplete, dict(outcome="pending")]), incomplete)

    def test_one_departing_lap_can_have_multiple_events_and_uncertain_frames(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "unique-starts.csv").write_text(
                "sample,standing_exits,rolling_exits,partial_exits,status,eligible,rolling_uncertain\n"
                "chosen,2,3,0,finished,False,True\nchosen,0,0,0,finished,True,False\n"
                "chosen,0,0,1,failed,False,False\n", encoding="utf-8")
            fields = results.totals(root)["chosen"]
            self.assertEqual(fields, dict(starts=3, eligible_rolling=1, rolling_laps_with_exits=1,
                                          all_exits=6, uncertain_rolling=1, all_failures=1))

    def test_invalid_gain_remains_separate_even_in_another_version(self):
        entries = [dict(id="a", group="external", outcome="inconclusive"),
                   dict(id="a", group="external", outcome="inconclusive",
                        best_exit_s=60, best_exit_gain_pct=40, best_exit_stage="search")]
        with patch.object(campaign, "report_row", side_effect=entries):
            selection = results.selection(dict(eligible=True), [("one", Path("one")), ("two", Path("two"))], {})
        self.assertEqual(selection["best_exit_stage"], "two/search")
        self.assertNotIn("gain_pct", selection)
        report = results.render(Path("."), [selection], True)
        self.assertIn("with an exit", report)
        self.assertIn("median is undefined", report)

    def test_external_gain_counts_sources_once_without_the_primary_or_exclusions(self):
        samples = [dict(group="external", outcome=status) for status in ("excluded", "inconclusive")]
        samples.append(dict(group="primary", outcome="improved", gain_pct=45.0, target_met=True))
        missing = results.external_summary(samples)
        self.assertIn("median is undefined", missing)
        samples.extend(dict(group="external", gain_pct=gain, outcome="complete", target_met=gain >= 10)
                       for gain in (-12, 0, 3, 10))
        summary = results.external_summary(samples)
        self.assertIn("2 of 4", summary)
        self.assertIn("1 reached 10%", summary)
        self.assertIn("1.500%", summary)

    def test_series_table_keeps_shared_baseline_and_search_outside_the_clocks(self):
        rows = self.base + [row(3, "new", 70, "search")]
        for i, t in enumerate([99, 80, 100, 79, 101, 80]):
            rows.append(row(i+4, "new" if i % 2 else "seam", t, "validation-test"))
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            data = dict(sample="main", study="primary", comparisons=ledger.check_comparisons(rows))
            campaign.freeze(root / "integrity.json", dict(studies=[data]))
            saved, = results.primary_series(root, "main", [("primary", root / "example")])
            self.assertEqual(saved["ids"], "4 5 6 7 8 9")
            self.assertEqual(saved["base_clean_s"], "99 100 101")
            self.assertEqual(saved["candidate_clean_s"], "80 79 80")
            self.assertEqual(saved["seconds_saved"], 20)
            self.assertIn("example/attempts.csv", (root / "primary-studies.csv").read_text(encoding="utf-8"))

    def test_repeat_without_any_available_reference_has_no_new_starts(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source, old, work = root / "input", root / "initial", root / "repeat"
            source.write_bytes(b"sample")
            entry = dict(id="sample", eligible=True, group="external", work=str(work), parent_work=str(old),
                         input=str(source), input_sha256=bench.digest(source.read_bytes()))
            campaign.freeze(root / "plan.json", {"created_utc": "test"})
            campaign.persist_state(old, phase="blocked")
            starts = [row(i, "seam", 130, valid=False) for i in range(campaign.MAX_REFERENCE)]
            with patch.object(followup, "load_cohort", return_value=(root, [entry])), \
                    patch.object(followup, "specification", return_value={}), \
                    patch.object(results.evidence, "records", return_value=starts), \
                    patch.object(results.control, "verify"), patch.object(campaign, "report"):
                manifest = root / "samples.json"
                for r in starts[:3]:
                    r["laps"][1]["valid"] = True
                with self.assertRaisesRegex(ValueError, "must be frozen"):
                    results.report_unavailable(manifest)
                for r in starts[:3]:
                    r["laps"][1]["valid"] = False
                results.report_unavailable(manifest)
                state = bench.read(work / "campaign-state.json")
                self.assertEqual(state["phase"], "blocked")
                self.assertEqual(state["parent_ids"], [r["id"] for r in starts])
                self.assertFalse((work / "runs").exists())
                campaign.persist_state(work, phase="search")
                results.report_unavailable(manifest)
                self.assertEqual(bench.read(work / "campaign-state.json")["phase"], "search")


if __name__ == "__main__":
    unittest.main()
