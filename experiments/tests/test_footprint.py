"""Verify the offline reference plots independently of a live simulator."""
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path
from unittest.mock import patch

from tracks.interlagos import Track
from experiments.racing_line import excursions, footprint, limits


def example(t, y):
    return dict(x=80.5, y=y, t=t, wheels={
        name: dict(x=80.5 + (1 if name[0] == "F" else -1), y=y + (0.8 if name[1] == "L" else -0.8),
                   width=0.2, surface="ASPHALT", load=1000)
        for name in limits.WHEELS
    })


class FootprintTests(unittest.TestCase):
    def setUp(self):
        self.track = Track([[i, -5, i, 5, 1] for i in range(161)])
        self.path = [dict(x=i, y=0) for i in range(161)]

    def test_map_faces_forward_and_locates_measured_hubs(self):
        p = example(2, 6.5)
        i, s = self.track.locate(p["x"], p["y"])
        svg, hubs = footprint.local_map(self.track, i, s, p, self.path, self.path)
        plot = ET.fromstring(svg)
        self.assertEqual(plot.get("viewBox"), "0 0 660 660")
        center, fl, fr, rl, rr = plot.findall("circle")
        self.assertEqual(float(center.get("cy")), footprint.SCALE)
        self.assertLess(float(fl.get("cy")), float(rl.get("cy")))
        self.assertLess(float(fl.get("cx")), float(fr.get("cx")))
        self.assertEqual(fr.get("cx"), rr.get("cx"))
        self.assertEqual([v[0] for v in hubs], list(limits.WHEELS))
        self.assertEqual([w.get("fill") for w in (fl, fr, rl, rr)], ["#ff7974"] * 4)
        self.assertAlmostEqual(max(v[3] for v in hubs), -0.6)
        self.assertFalse(any(path.get("d") == "M" for path in plot.findall("path")))

    def test_missing_and_implausible_hubs_are_unknown(self):
        p = example(2, 0)
        p["wheels"].pop("FL")
        p["wheels"]["FR"]["x"] += 5.0
        p["wheels"]["RL"]["load"] = 0
        i, s = self.track.locate(p["x"], p["y"])
        svg, hubs = footprint.local_map(self.track, i, s, p, self.path, self.path)
        self.assertEqual([v[3] for v in hubs][:2], [None, None])
        self.assertEqual(len(ET.fromstring(svg).findall("circle")), 3)
        self.assertIn('fill="#90a0a6"', svg)

    def test_follow_actual_order_and_leave_telemetry_gaps_blank(self):
        samples = [dict(x=x, y=0, t=t) for x, t in [(2, 0), (3, .1), (6, .3), (5, .4), (7, .5)]]
        self.assertEqual(list(footprint.fragments(samples, 0j, 30)), [[2, 3], [6, 5, 7]])
        self.assertEqual(list(footprint.fragments([dict(x=-6, y=0), dict(x=8, y=0)], 0j, 2)), [[-6, 8]])

    def test_selection_only_uses_completed_reference_rolling_laps(self):
        records = [dict(id=str(n), stage="reference" if n < 3 else "search",
                        laps=[dict(start="rolling", min_support_m=m, events=[])])
                   for n, m in enumerate((0.3, 0.1, 0.2, 0.01))]
        self.assertIsNone(footprint.pick(Path(), [dict(id="0", stage="reference", laps=[])], []))
        path = [example(1, 0), example(2, 2), example(3, 3)]
        with patch.object(excursions, "points", return_value=path), \
                patch.object(footprint.archive, "calibration", return_value=self.track):
            row, _, p = footprint.pick(Path(), records, [])
            self.assertEqual((row["id"], p["t"]), ("1", 3))
            records[2]["laps"][0]["events"].append(dict(kind="unresolved", start_s=2))
            row, _, p = footprint.pick(Path(), records, [])
            self.assertEqual((row["id"], p["t"]), ("2", 2))
            events = [dict(id=key, start=start, time_s=clock, deepest_s=1, all_tyres_beyond_m=d)
                      for key, start, clock, d in (
                          ("0", "rolling", 132, 0.9), ("1", "rolling", 129, 0.4),
                          ("2", "rolling", None, 1.1), ("3", "rolling", 125, 3),
                          ("2", "standing", 140, 2))]
            row, _, p = footprint.pick(Path(), records, events)
            self.assertEqual((row["id"], p["t"]), ("0", 1))
