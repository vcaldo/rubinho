"""An optimistic requested line has no effect on measured tyre eligibility."""
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from experiments.racing_line import kerb, limits, solver, widen


class KerbTests(unittest.TestCase):
    def setUp(self):
        self.map = SimpleNamespace(length=100, sections=[(-5, 0, 5, 0, True)] * 8,
                                   segments=[], clearance=lambda x, y, i: 5 - abs(x), locate=None)
        with patch.object(kerb.geo, "Terrain") as terrain:
            self.proposal = kerb.Target(self.map)
            self.surface = terrain.return_value

    def test_strict_line_remains_strict(self):
        with patch.object(kerb.generate, "geometry_check", return_value=0.1) as geometry:
            self.assertEqual(kerb.check({}, {}, self.map), 0.1)
            geometry.assert_called_once_with({}, {}, self.map)
        for overlap in (float("nan"), -1, 0.001):
            with self.assertRaises(ValueError):
                kerb.check({"kerb_target": dict(version=kerb.VERSION, overlap_m=overlap)}, {}, self.map)

    def test_positive_original_margin_unchanged(self):
        self.assertAlmostEqual(self.proposal.clearance(4.85, 0, 0), 0.15)
        self.surface.at.assert_not_called()

    def test_long_chords_require_explicit_mesh_provenance(self):
        extension = dict(version=kerb.VERSION, overlap_m=0.22, mesh=kerb.MESH)
        line = {"kerb_target": extension, "path": []}
        with patch.object(kerb, "Target", return_value=self.proposal):
            with patch.object(kerb.generate, "geometry_check") as inspect:
                self.proposal.minimum = 0.02
                self.assertEqual(kerb.check(line, {}, self.map), 0.02)
                inspect.assert_called_once_with(line, {}, self.proposal)
            extension["mesh"] = "unknown"
            with self.assertRaisesRegex(ValueError, "version"):
                kerb.check(line, {}, self.map)

    def test_kerb_only_with_bounded_reach(self):
        self.surface.at.return_value = {"kerb"}
        self.assertGreater(self.proposal.clearance(5.89, 0, 0), 0)
        self.assertLess(self.proposal.clearance(-5.91, 0, 0), 0)
        self.assertAlmostEqual(self.proposal.minimum, -0.91)
        self.surface.at.return_value = {"paving"}
        self.assertGreater(self.proposal.clearance(5.50, 0, 0), 0)
        self.assertLess(self.proposal.clearance(5.56, 0, 0), 0)
        self.surface.at.return_value = {"grass", "paving"}
        self.assertLess(self.proposal.clearance(5.17, 0, 0), 0)

    def test_blank_or_ambiguous_pit_stays_conservative(self):
        self.surface.at.return_value = set()
        self.assertLess(self.proposal.clearance(5.18, 0, 0), 0)
        self.surface.at.return_value = {"kerb"}
        self.map.sections[2] = (-5, 0, 5, 0, False)
        self.assertLess(self.proposal.clearance(5.18, 0, 0), 0)

    def test_long_reach_demands_contiguous_kerbing(self):
        self.proposal.compensate = True
        self.surface.at.return_value = {"kerb"}
        self.assertAlmostEqual(self.proposal.clearance(6.65, 0, 0), 0.50)
        self.assertLess(self.proposal.clearance(7.21, 0, 0), 0)
        self.surface.at.side_effect = lambda z: {"kerb"} if abs(z.real)>6.1 else {"grass"}
        self.assertLess(self.proposal.clearance(6.65, 0, 0), 0)
        self.assertLess(self.proposal.clearance(-6.65, 0, 0), 0)
        request = dict(version=kerb.VERSION, reach=kerb.REACH, overlap_m=0.113)
        with self.assertRaisesRegex(ValueError, "support"):
            kerb.check({"kerb_target": request}, {}, self.map)

    def test_measured_wheel_classification_remains_fixed(self):
        self.surface.at.return_value = {"kerb"}
        x = 5.85
        self.assertGreater(self.proposal.clearance(x, 0, 0), 0)
        wheels = {name: dict(x=x, y=0, width=0.2, load=1, surface="RUMBLE_STRIP") for name in limits.WHEELS}
        markers, out, support, _, _ = limits.frame(self.map, dict(x=x, y=0, wheels=wheels), 0)
        self.assertIn("exit", markers)
        self.assertEqual(out, 4)
        self.assertLess(support, 0)

    def test_corridor_respects_tracking_and_surface(self):
        row = kerb.geo.Station(0j, 1j, 0, 0, 0, -6, 6, "grass", "kerb", False)
        feedback = SimpleNamespace(offset=0.55, left=1.1, right=0.6, scatter=0.1)
        result, = widen.corridor([row], [feedback], widen.Option())
        self.assertAlmostEqual(result.right + solver.EDGE["grass"], -5.85)
        self.assertAlmostEqual(result.left - solver.EDGE["kerb"], 6 - (0.23 + 0.08 + 0.55 - 0.6))


class InspectionTests(unittest.TestCase):
    def test_long_chord_inspection_preserves_locations_without_changing_script(self):
        import math
        import copy
        for length in (16.01, 17., 18., 19.2, 20.999, 22.8, 24., 24.099):
            vertices = [dict(x=0., y=0., z=8.), dict(x=length, y=0., z=15.), dict(x=length/2,y=5.,z=10.)]
            data = dict(path=vertices)
            before = copy.deepcopy(data)
            sample = kerb.inspection_copy(data)["path"]
            self.assertEqual(data, before)
            self.assertEqual(len(sample),4)
            self.assertEqual(sample[0],vertices[0])
            coordinates = []
            for p,q in zip(sample,sample[1:3]):
                size = int(math.hypot(q["x"]-p["x"], q["y"]-p["y"]))+1
                self.assertLess(size,17)
                for j in range(size):
                    coordinates.append(p["x"]+(q["x"]-p["x"])*j/size)
            self.assertEqual(len(coordinates),int(length)+1)
            for i,v in enumerate(coordinates):
                self.assertAlmostEqual(v,length*i/len(coordinates),places=11)
        with self.assertRaises(ValueError):
            kerb.inspection_copy(dict(path=[dict(x=v,y=0,z=0) for v in (0.,25.,12.)]))


if __name__ == "__main__":
    unittest.main()
