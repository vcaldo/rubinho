"""Offline tests for the experiment boundary, limit audit and optimizers."""
import math
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock

import ai_lap
from dashboard import track
from racing_line import bench, evidence, generate, geometry, limits, pace, solver


def attempt(i, line, seconds, stage="reference", valid=True):
    return dict(id=str(i), stage=stage, line=line, script_sha256=line, protocol_sha256="same",
                status="finished", rolling_lap_s=seconds,
                laps=[dict(start="standing", valid=False), dict(start="rolling", valid=valid)])


class ComparisonTests(unittest.TestCase):
    def setUp(self):
        self.base = [attempt(i, "base", t) for i, t in enumerate([99, 101, 100])]

    def test_requires_independent_matching_runs(self):
        self.assertEqual(evidence.reference(self.base)["median_s"], 100)
        for rows in [self.base[:2], [self.base[0]] * 3, self.base[:2] + [
                dict(self.base[2], script_sha256="other")], self.base[:2] + [
                dict(self.base[2], protocol_sha256="other")]]:
            with self.assertRaises(ValueError):
                evidence.reference(rows)

    def test_alternation_wraps_exits_and_failures(self):
        stage = "validation-test"
        rows = self.base + [attempt(i + 3, "base" if i % 2 == 0 else "line", t, stage, i != 1)
                            for i, t in enumerate([119, 0.1, 120, 103, 140, 101, 121, 102])]
        rows[7]["status"] = "failed"
        self.assertFalse(evidence.validation(rows[:-1], "line", stage)["confirmed"])
        result = evidence.validation(rows, "line", stage)
        self.assertEqual(result["base_s"], 120)
        self.assertEqual(result["candidate_s"], 102)
        self.assertEqual(result["gain_pct"], 15)
        self.assertTrue(result["met"])
        self.assertFalse(evidence.compare([120] * 3, [102.001] * 3)["met"])
        with self.assertRaises(ValueError):
            evidence.validation(rows[0:4] + rows[5:], "line", stage)

    def test_recover_standing_time_and_partial(self):
        client = Mock()
        state = dict(label="try", laps=[2], cuts=[3], samples=4, status="stopped")
        trace = [dict(t=t, x=t, y=0, z=0, v=1, gearbox="realistic") for t in (0.1, 1, 2, 3)]
        client.lua_json.side_effect = [state, trace]
        check = dict(level=bench.LEVEL, vehicle="test")
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)
            info = {}
            bench.recover(client, check, path, "try", "lap.json", {}, info)
            self.assertEqual(bench.read(path / "lap_001.json")["info"]["time_s"], 2)
            self.assertEqual(bench.read(path / "partial.json"), trace[2:])
            self.assertEqual(info["state"], state)


class LimitTests(unittest.TestCase):
    def setUp(self):
        self.course = track.Track([[i, -5, i, 5, 1] for i in range(20)])

    def sample(self, y, surface="ASPHALT", load=1):
        return dict(x=8, y=y, wheels={k: dict(x=8, y=y, width=0.2, surface=surface, load=load)
                                      for k in limits.WHEELS})

    def test_asphalt_runoff_and_kerb_are_different(self):
        p = self.sample(5.5)
        hits, n, *_ = limits.frame(self.course, p, 8)
        self.assertEqual(n, 4)
        self.assertIn("exit", hits)
        self.assertIn("painted_runoff", hits)
        p["wheels"]["FL"].update(y=4.8, surface="RUMBLE_STRIP")
        hits, n, *_ = limits.frame(self.course, p, 8)
        self.assertEqual(n, 3)
        self.assertEqual(hits["kerb"], ["FL"])
        self.assertNotIn("exit", hits)
        self.assertNotIn("unresolved", hits)

    def test_unknown_does_not_count_as_clean(self):
        for p in (self.sample(0, load=0), self.sample(5.2), self.sample(0, "TRACKGRASS")):
            self.assertIn("unresolved", limits.frame(self.course, p, 8)[0])
        self.course.sections[8][4] = 0
        self.assertTrue(limits.frame(self.course, self.sample(0), 8)[3])
        self.assertIn("unresolved", limits.frame(self.course, self.sample(4.7), 8)[0])


class NumericTests(unittest.TestCase):
    def test_self_contained_line_is_the_unmodified_ai_input(self):
        root = ai_lap.HERE / "experiments" / "interlagos"
        spec = bench.read(root / "protocol.json")
        src = ai_lap.HERE / "human_runs" / spec["source"]
        calibration = bench.read(bench.CALIBRATION)
        course = track.Track(calibration["sections"], calibration["outlines"])
        original = bench.read(src)
        result = generate.build(src, course)
        self.assertEqual(result, bench.read(root / "lines" / "smooth.json"))
        script = ai_lap.script_from_lap(result)
        self.assertEqual(len(result["path"]), len(script))
        self.assertEqual(ai_lap.lua_points(script[:1]), ai_lap.lua_points(original["path"][:1]))
        self.assertTrue(all(set(p) == set("xyz") for p in script[1:]))
        self.assertNotIn("v=", ai_lap.lua_points(script))
        script[2]["t"] = 0.1
        with self.assertRaises(ValueError):
            generate.geometry_check(result, original, course)

    def test_banded_solution_and_active_bounds(self):
        q = solver.Quadratic(5)
        for i in range(3):
            q.term(i, [1 + 0j, -2 + 0j, 1 + 0j], 0j, 1)
        for i in range(5):
            q.term(i, [1 + 0j], -2j if i != 2 else -10 + 0j, 1)
        u = q.solve({})
        self.assertLess(max(abs(q.gradient(i, u)) for i in range(5)), 1e-10)
        bounded = q.bounded([-1] * 5, [1] * 5)
        self.assertEqual(bounded[2], 1)
        self.assertLess(q.gradient(2, bounded), 0)
        self.assertTrue(all(-1 <= v <= 1 for v in bounded))

    def test_even_odd_nested_terrain_and_periodic_chord(self):
        def square(w):
            return [[0, 0], [w, 0], [w, w], [0, w], [0, 0]]
        terrain = geometry.Terrain(track.Track([], {"paving": [square(5), square(2)]}))
        self.assertFalse(terrain.at(1 + 1j))
        self.assertEqual(terrain.at(3 + 3j), {"paving"})
        path = [0j, 1 + 0j, 1 + 1j, 1j]
        self.assertEqual(geometry.interpolate(geometry.distances(path), path, -0.5), 0.5j)

    def test_time_gradient_and_fold(self):
        n = 64
        radius = 40
        path = [radius * complex(math.cos(i * math.tau / n), math.sin(i * math.tau / n)) for i in range(n)]
        rows = [geometry.Station(p, -p / radius, 0, 0, i, -5, 5, "paving", "grass", False)
                for i, p in enumerate(path)]
        first = dict(x=radius, y=0, dir=dict(x=0, y=1))
        model = pace.Model(rows, first, solver.Recipe(), pace.Pace())
        x = model.initial(path)
        x[7] += 0.3
        s = pace.System(len(x))
        _, slow = model.evaluate(x, .01, s)
        for i in [1, 7, 10, 34, 50, 127]:
            delta = 1e-5
            x[i] += delta
            plus = model.evaluate(x, .01)[0]
            x[i] -= 2 * delta
            minus = model.evaluate(x, .01)[0]
            x[i] += delta
            self.assertAlmostEqual(s.g[i], (plus - minus) / (2 * delta), places=5)
        result = model.optimize(x)
        self.assertLess(model.evaluate(result, 0)[1], slow)
        self.assertEqual(model.line(result)[0], path[0])


if __name__ == "__main__":
    unittest.main()
