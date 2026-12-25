"""Check the portable index without a game connection or measured files."""
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path
from unittest.mock import patch

from experiments.racing_line import overview


class OverviewTests(unittest.TestCase):
    def test_clock_rounds_before_crossing_the_minute(self):
        self.assertEqual(overview.clock(119.9999), "2:00.000")
        self.assertEqual(overview.clock(126.601), "2:06.601")

    def test_diagram_links_every_group_and_preserves_a_loss(self):
        guide = dict(scale=100, samples=[[0, 0], [300, 0], [300, 300], [0, 200]],
                     turns=[dict(number="6–7", start=0, end=2), dict(number="8", start=2, end=4)])
        first = dict(name="Left & right", turn="6–7", start_m=0, end_m=2, base_time_s=2.1, candidate_time_s=2,
                     saved_s=.1, base_minimum_kmh=70, candidate_minimum_kmh=78)
        second = dict(first, turn="8", start_m=2, end_m=4, saved_s=-.2)
        drawing, rows = overview.diagram(guide, [first, second], "work")
        svg = ET.fromstring(drawing)
        self.assertEqual(len(svg.findall(".//circle")), 2)
        self.assertEqual({a.get("href") for a in svg.findall("a")}, {"work/drive.html#T6", "work/drive.html#T8"})
        self.assertIn("Left &amp; right", rows)
        self.assertIn('-0.200', rows)
        with self.assertRaises(ValueError):
            overview.diagram(guide, [second, first], "work")

    def test_alternate_uses_a_complete_series_and_no_soft_frames(self):
        trial = dict(confirmed="True", candidate_eligible="3", base_eligible="3", base_s="137", seconds_saved="10",
                     gain_pct="7.4", ids="a b c d e f")
        chosen = dict(trial, line="best", study="primary-preview", candidate_s="126",
                      attempts_csv="primary-preview/attempts.csv")
        clean = dict(trial, line="clear", study="v2", candidate_s="128", attempts_csv="response/primary/attempts.csv")
        other = dict(trial, line="near", study="primary-dev", candidate_s="127", attempts_csv="primary-dev/attempts.csv")

        def contacts(study, low=2, soft=0):
            return [dict(line=study["line"], minimum_whole=str(low), soft_frames=str(soft), start_id=key, soft_s=".1")
                    for key in ["b", "d", "f"]]

        for rejected in (contacts(other, low=1), contacts(other, soft=1)):
            with patch.object(overview, "records", side_effect=[contacts(clean), rejected, contacts(chosen)]):
                _, text, alternate = overview.comparison(Path("sample"), [clean, other, chosen], chosen)
            self.assertEqual(alternate, "response/primary")
            self.assertIn("clear", text)
        with patch.object(overview, "records", return_value=contacts(clean)[:2]):
            with self.assertRaises(ValueError):
                overview.wheels(Path("sample"), clean)

    def test_inconclusive_references_have_no_invented_gain(self):
        row = dict(id="replay-99", group="external", driver="A<B", vehicle="car", configuration="M",
                   gain_pct="", outcome="inconclusive")
        refs = [dict(sample=row["id"], starts="12", eligible="0", deepest_m="1.2", with_exit="12", failures="0")]
        with patch.object(overview, "records", return_value=refs):
            rows, summary = overview.external(Path("study"), [row])
        self.assertIn("A&lt;B", rows)
        self.assertNotIn("%", rows)
        self.assertIn("0 of 12", summary)
        self.assertIn("no external gain", summary)
