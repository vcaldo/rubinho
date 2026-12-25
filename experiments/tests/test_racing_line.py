"""Offline tests for the experiment boundary, limit audit and optimizers."""
import math
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from bench import ai as ai_lap
from shared import telemetry
from tracks import interlagos as track
from experiments.racing_line import archive, bench, campaign, control, evidence, generate, geometry, limits, pace, profile, solver

HUMAN = ai_lap.HERE / "human_runs" / "human_20261219_230824_832250_lap_002.json"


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
                            for i, t in enumerate([119, 0.1, 120, 109, 140, 107, 121, 108])]
        rows[7]["status"] = "failed"
        self.assertFalse(evidence.validation(rows[:-1], "line", stage)["confirmed"])
        result = evidence.validation(rows, "line", stage)
        self.assertEqual(result["base_s"], 120)
        self.assertEqual(result["candidate_s"], 108)
        self.assertEqual(result["gain_pct"], 10)
        self.assertTrue(result["met"])
        self.assertFalse(evidence.compare([120] * 3, [108.001] * 3)["met"])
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

    def test_driver_checkpoint_keeps_the_time_when_the_game_disconnects(self):
        client = Mock()
        state = dict(label="try", laps=[130.45], cuts=[4321])
        client.lua_json.side_effect = [state, ai_lap.McpError("connection lost")]
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "attempt.json"
            journal = bench.Journal(client, path, dict(id="try", status="pending"))
            self.assertIs(journal.lua_json(ai_lap.STATE), state)
            with self.assertRaises(ai_lap.McpError):
                journal.lua_json(ai_lap.STATE)
            self.assertEqual(bench.read(path)["state"]["laps"], [130.45])
            self.assertEqual(client.lua_json.call_count, 2)

    def test_isolate_seam_gain_and_use_seam_in_validation(self):
        trial = self.base + [attempt(3, "early", 92, "search")]
        trial += [attempt(i + 4, "seam", t, "seam-control") for i, t in enumerate([94, 95, 96])]
        self.assertEqual(evidence.reference(trial)["median_s"], 100)
        with self.assertRaises(ValueError):
            evidence.control(trial[:-1])
        selected = evidence.control(trial)
        self.assertTrue(selected["adopted"])
        self.assertEqual(selected["seam_gain_pct"], 5)
        self.assertEqual(selected["line"], "seam")
        stage = "validation-separate"
        trial += [attempt(i + 7, "seam" if i % 2 == 0 else "line", t, stage)
                  for i, t in enumerate([96, 81, 95, 82, 94, 83])]
        final = evidence.validation(trial, "line", stage)
        self.assertEqual(final["base_s"], 95)
        self.assertTrue(final["met"])
        self.assertAlmostEqual(final["gain_pct"], 100 * (95 - 82) / 95)
        trial[-2]["line"] = trial[-2]["script_sha256"] = "base"
        with self.assertRaises(ValueError):
            evidence.validation(trial, "line", stage)

    def test_seam_reference_needs_no_raw_runs(self):
        trial = [attempt(i, "seam", t) for i, t in enumerate([99, 101, 100])]
        self.assertEqual(evidence.control(trial)["line"], "seam")
        stage = "validation-seam"
        trial += [attempt(i + 3, "seam" if i % 2 == 0 else "line", t, stage)
                  for i, t in enumerate([100, 89, 101, 90, 99, 91])]
        self.assertTrue(evidence.validation(trial, "line", stage)["met"])

    def test_small_seam_difference_leaves_original_in_place(self):
        trial = self.base + [attempt(i + 3, "seam", t, "seam-control") for i, t in enumerate([98, 99, 100])]
        self.assertEqual(evidence.control(trial)["line"], "base")

    def test_an_outside_rolling_lap_cannot_reach_the_goal(self):
        stage = "validation-a"
        rows = self.base + [attempt(i + 3, "base" if i % 2 == 0 else "line", t, stage, i != 3)
                            for i, t in enumerate([100, 92, 100, 80, 100, 95, 100, 96])]
        result = evidence.validation(rows, "line", stage)
        self.assertEqual(result["candidate_clean_s"], [92, 95, 96])
        self.assertEqual(result["gain_pct"], 5)
        self.assertFalse(result["met"])
        self.assertEqual(len(result["ids"]), 8)

    def test_reference_limits_allowed_but_candidate_limits_remain_ineligible(self):
        def updated(row, *, reference, reasons):
            row.update(reference_policy=bench.REFERENCE_POLICY, reference_target=reference)
            row["laps"][-1].update(valid=not reasons, reasons=reasons)
            return row

        base = [updated(attempt(i, "seam", t, valid=False), reference=True, reasons=["exit", "unresolved"])
                for i, t in enumerate([99, 101, 100])]
        self.assertTrue(all(evidence.eligible(row) for row in base))
        self.assertEqual(evidence.reference(base)["median_s"], 100)
        self.assertEqual(evidence.reference(base)["reference_with_limits"], 3)
        old = dict(base[0], reference_policy=None)
        self.assertFalse(evidence.eligible(old))
        incomplete = updated(attempt(20, "seam", 100), reference=True, reasons=["exit", "sample gap"])
        self.assertFalse(evidence.eligible(incomplete))
        failed = dict(base[0], status="failed")
        self.assertFalse(evidence.eligible(failed))
        unexpected = updated(attempt(21, "seam", 90, "search"), reference=True, reasons=["exit"])
        self.assertFalse(evidence.eligible(unexpected))
        seam_control = updated(attempt(22, "seam", 90, "seam-control"), reference=True, reasons=["exit"])
        self.assertFalse(evidence.eligible(seam_control))

        stage = "validation-new"
        validation = [
            updated(attempt(i + 3, "seam" if i % 2 == 0 else "pace", t, stage),
                    reference=i % 2 == 0,
                    reasons=["exit"] if i % 2 == 0 or i == 1 else [])
            for i, t in enumerate([100, 80, 101, 95, 99, 96, 100, 97])
        ]
        self.assertFalse(evidence.eligible(validation[1]))
        self.assertFalse(evidence.validation(base + validation[:6], "pace", stage)["confirmed"])
        result = evidence.validation(base + validation, "pace", stage)
        self.assertTrue(result["confirmed"])
        self.assertEqual(result["base_with_track_limits"], 4)
        self.assertEqual(result["base_s"], 100)
        self.assertEqual(result["candidate_clean_s"], [95, 96, 97])
        self.assertEqual(result["candidate_s"], 96)

    def test_reference_stage_advances_after_three_complete_times_with_limits(self):
        with tempfile.TemporaryDirectory() as temp:
            ctx = Mock(work=Path(temp))
            rows = []

            def start(ctx, course, stage, key, rows):
                row = attempt(len(rows), key, 100 + len(rows), stage, valid=False)
                row.update(reference_policy=bench.REFERENCE_POLICY, reference_target=True)
                row["laps"][-1]["reasons"] = ["exit"]
                rows.append(row)

            with patch.object(campaign, "start", side_effect=start) as run:
                campaign.reference(ctx, None, rows)
                self.assertEqual(run.call_count, 3)
            result = bench.read(ctx.work / "reference.json")
            self.assertEqual(result["median_s"], 101)
            self.assertEqual(result["reference_with_limits"], 3)

    def test_archived_evidence_without_the_original_work_directory(self):
        with tempfile.TemporaryDirectory() as tmp, tempfile.TemporaryDirectory() as replay:
            folder, target = Path(tmp), Path(replay)
            attempt_dir = folder / "raw" / "trial"
            run = attempt_dir / "ai_trial"
            run.mkdir(parents=True)
            telemetry.write_json(attempt_dir / "attempt.json", dict(
                id="trial", status="finished", summary="ai_trial.json", line="seam"))
            telemetry.write_json(attempt_dir / "ai_trial.json", dict(
                label="trial", settings=dict(bench.SETTINGS, smooth_seam=True), laps_s=[1, 1],
                rolling_lap_s=1, top_speed_kmh=36, damage=0, launch={}, gearbox="realistic",
                route_length_m=10, script_points=3, lap_file="input.json", target="ai_trial/target.json",
                telemetry=["ai_trial/lap_001.json", "ai_trial/lap_002.json"]))
            telemetry.write_json(run / "target.json", [[0, 0, 0], [5, 0, 0], [10, 0, 0]])
            frames = [dict(t=i, x=i*10, y=0, z=0, v=10, gearbox="realistic") for i in range(3)]
            state = dict(cuts=[2, 3], laps=[1, 1])
            check = dict(level=bench.LEVEL, vehicle="test")
            for lap in telemetry.split_laps(frames, state, check, "ai", "ai_trial", "input.json", {}):
                telemetry.write_json(run / f"lap_{lap['lap']:03}.json", lap)
            course = track.Track([[i, -5, i, 5, 1] for i in range(25)])
            row = evidence.summarize(attempt_dir, course)
            archive.pack(folder, row)
            (folder / "evidence").rename(target / "evidence")
            self.assertEqual(profile.measured(target, row)["info"]["time_s"], 1)
            with archive.attempt(target, row) as path:
                self.assertEqual(evidence.summarize(path, course), row)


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

    def audit_samples(self, samples, policy=limits.CONTACT_POLICY):
        lap = dict(level=bench.LEVEL, lap=1, start="approach",
                   info={"distance_m": 0, "time_s": (len(samples) - 1) * 0.1},
                   path=[dict(p, t=i * 0.1) for i, p in enumerate(samples)])
        return limits.audit(self.course, lap, policy=policy)

    def test_short_marginal_contact_preserves_warning_and_legacy_rejection(self):
        clean, marginal = self.sample(0), self.sample(5.25)
        samples = [clean] + [marginal] * 5 + [clean]
        result = self.audit_samples(samples)
        self.assertTrue(result["valid"])
        self.assertEqual(result["warnings"], ["marginal contact"])
        event = next(e for e in result["events"] if e["kind"] == "unresolved")
        self.assertTrue(event["tolerated"])
        self.assertAlmostEqual(event["min_support_m"], -0.15)
        legacy = self.audit_samples(samples, policy=None)
        self.assertFalse(legacy["valid"])
        self.assertNotIn("warnings", legacy)
        self.assertNotIn("tolerated", legacy["events"][0])

    def test_large_or_long_marginal_contact_and_exit_are_rejected(self):
        clean = self.sample(0)
        for samples, reason in (
                ([clean, self.sample(5.26), clean], "unresolved"),
                ([clean] + [self.sample(5.2)] * 6 + [clean], "unresolved"),
                ([clean, self.sample(5.5), clean], "exit"),
                ([clean, self.sample(0, "GRASS"), clean], "unresolved")):
            with self.subTest(reason=reason, sample=samples[1]):
                result = self.audit_samples(samples)
                self.assertFalse(result["valid"])
                self.assertIn(reason, result["reasons"])

    def test_missing_contact_requires_two_or_fewer_bracketed_samples(self):
        clean = self.sample(0)
        missing = dict(x=8, y=0, wheels={})
        result = self.audit_samples([clean, missing, missing, clean])
        self.assertTrue(result["valid"])
        self.assertEqual(result["warnings"], ["missing wheel samples"])
        event = next(e for e in result["events"] if e["kind"] == "unresolved")
        self.assertEqual(event["missing_samples"], 2)
        for samples in ([missing, clean], [clean, missing], [clean] + [missing] * 3 + [clean],
                        [clean, self.sample(0, load=0), clean]):
            with self.subTest(samples=samples):
                self.assertFalse(self.audit_samples(samples)["valid"])


class NumericTests(unittest.TestCase):
    def test_control_is_the_existing_seam_option_only(self):
        report = control.geometry_report(bench.read(HUMAN))
        self.assertEqual(report["points"], 1269)
        self.assertEqual(report["changed_indices"], list(range(1252, 1269)))
        self.assertAlmostEqual(report["max_shift_m"], 0.5577693)
        self.assertAlmostEqual(report["raw_turns_deg"][0], 7.64518, places=4)
        self.assertAlmostEqual(report["seam_turns_deg"][1], 0)

    def test_self_contained_line_is_the_unmodified_ai_input(self):
        calibration = bench.read(bench.CALIBRATION)
        course = track.Track(calibration["sections"], calibration["outlines"])
        original = bench.read(HUMAN)
        result = generate.build(HUMAN, course)
        self.assertEqual(result, generate.build(HUMAN, course))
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
