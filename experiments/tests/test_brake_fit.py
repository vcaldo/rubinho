"""Exercise local timing and the stopping error objective without game evidence."""
import tempfile
import unittest
from unittest.mock import patch
from pathlib import Path

from experiments.racing_line import brake_fit


class TestStoppingFit(unittest.TestCase):
    def test_interpolated_crossings_include_the_seam(self):
        gates = brake_fit.map_to_gates([1., 6., 11., 16., 21.], [3.5, 6., 13.5])
        self.assertEqual(gates, [(0, .5), (0, 1.), (2, .5)])
        trace = dict(samples=[[t] for t in (0., 1., 2., 4., 5.)], estimated_s=6.)
        self.assertEqual(brake_fit.clock(trace, gates), [.5, 2., 3.5])
        with self.assertRaisesRegex(ValueError, "Uncovered"):
            brake_fit.map_to_gates([1., 6., 11.], [12.])
        with self.assertRaisesRegex(ValueError, "controller times"):
            brake_fit.clock(trace, [gates[0], gates[2], gates[1]])

    def test_speed_subset_and_bias_are_distinct(self):
        case = dict(id="one", line="test-only", script_sha256="script", telemetry_sha256="telemetry",
                    observed=[10., 8., 7., 8.], brake=[1, 2], gates=[(0, .5), (2, .5)],
                    actual=[2.5, 1.], time_s=3.5)
        pred = dict(estimated_s=4., samples=[(0., 10.), (1., 12.), (2., 6.), (3., 9.)])
        row, = brake_fit.errors([case], [pred])
        self.assertEqual(row["speed_mae"], 1.5)
        self.assertEqual(row["stopping_mae"], 2.5)
        self.assertEqual(row["sectors_s"], [-.5, 1.])
        case2 = dict(row, delta_s=-.5, sectors_s=[-1.5, 1.])
        report = brake_fit.summarize([case2, row])
        self.assertEqual(report["mae_s"], .5)
        self.assertEqual(report["bias_s"], 0.)
        self.assertEqual(report["median_bias_s"], [-1., 1.])
        self.assertEqual(report["centered_s"], .5)
        self.assertEqual(report["absolute_s"], 2.)
        self.assertAlmostEqual(report["loss"], .36*.5 + .40*.5 + .15*2 + .4*1.5 + .6*2.5)
        with self.assertRaises(ValueError):
            brake_fit.errors([case], [])
        with self.assertRaises(ValueError):
            brake_fit.errors([dict(case, observed=[])], [pred])

    def test_only_eligible_search_data_can_enter_the_fit(self):
        root = Path("unused")
        cases = [dict(id="ref", work="a")]
        with patch.object(brake_fit.archive, "calibration"), \
                patch.object(brake_fit.horizon, "training", return_value=(None, None, cases)), \
                patch.object(brake_fit.evidence, "records", return_value=[dict(id="ref", stage="reference")]):
            with self.assertRaisesRegex(ValueError, "six primary"):
                brake_fit.dataset(root, ("beamlap",), last=0)
            with self.assertRaises(KeyError):
                brake_fit.dataset(root, last=0)
            with patch.object(brake_fit.evidence, "records", return_value=[dict(id="ref", stage="search")]), \
                    patch.object(brake_fit.evidence, "eligible", return_value=False):
                with self.assertRaisesRegex(ValueError, "No complete"):
                    brake_fit.dataset(root, last=0)

    def test_forecasts_are_bound_to_the_exact_script_file(self):
        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp)
            (folder/"lines").mkdir()
            line = folder/"lines"/"fit.json"
            line.write_bytes(b"fixed input")
            forecast = dict(name="fit", file_sha256=brake_fit.bench.digest(line.read_bytes()),
                            previous_s=11., fitted_s=9.5)
            rec = dict(line="fit", id="id-search", stage="search", rolling_lap_s=10.)
            with patch.object(brake_fit.evidence, "eligible", return_value=False):
                report = brake_fit.compare(folder, [forecast], [rec, dict(rec, stage="validation")])
                self.assertEqual((report["previous"], report["fitted"]), (1., .5))
                self.assertFalse(report["cases"][0]["eligible"])
                with self.assertRaisesRegex(ValueError, "complete"):
                    brake_fit.compare(folder, [forecast], [dict(rec, rolling_lap_s=None)])
                line.write_bytes(b"changed input")
                with self.assertRaisesRegex(ValueError, "geometry"):
                    brake_fit.compare(folder, [forecast], [rec])
