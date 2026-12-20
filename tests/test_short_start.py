"""Exercise both launch protocols without installing anything in the game."""
import csv
import math
import re
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

import ai_lap
import outlap
import record_telemetry
import telemetry
import vehicle_config
from dashboard import catalog, track
from dashboard.live import Session
from racing_line import archive, bench, campaign, check_lap, evidence, generate, pilot, profile
from test_racing_line import HUMAN

FIRST = HUMAN.with_name("human_20261219_230824_832250.json")
CHECK = dict(game="offline", level=bench.LEVEL, vehicle="sunburst2", configuration="test",
             vehicle_id=3, pos=track.GP_GATE)


def frame(t):
    return dict(x=t, y=0, z=0, v=10, t=t, gearbox="realistic")


class ShortStartTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def test_manual_guide_and_first_human_lap(self):
        with patch.object(ai_lap, "connect") as connect, patch("builtins.print"):
            record_telemetry.show_start(1080, None)
            record_telemetry.show_start(1080, FIRST)
            connect.assert_not_called()
        guide = outlap.gp_guide(1080)
        self.assertAlmostEqual(guide["x"], -115.80, places=2)
        self.assertLess(guide["dir"]["x"], 0)
        lap = catalog.read_lap(FIRST)
        self.assertEqual((lap["lap"], lap["start"], lap["path"][0]["t"]), (1, "rolling", 0))
        data = bench.read(track.REFERENCE)
        course = track.Track(data["sections"], data["outlines"])
        for points in (ai_lap.prepare_lap(lap, CHECK), generate.build(FIRST, course)["path"]):
            route = ai_lap.target_line(points)
            plan = outlap.plan(points, 1080)
            i = plan["index"] - 1
            distance = sum(map(math.dist, route[i:], route[i+1:] + route[:1]))
            self.assertAlmostEqual(plan["distance_m"], distance, places=3)
            self.assertLess(abs(distance - 1080), outlap.MAX_OFFSET)
            self.assertEqual(list(plan["point"].values()), route[i])
            self.assertLess(plan["dir"]["x"], 0)
            self.assertEqual(ai_lap.target_line(points), route)
            with self.assertRaises(ValueError):
                outlap.plan(points, 5000)

    def test_explicit_placement_only_or_before_arming(self):
        argv = ["test", "--spawn-start", "1080"]
        client = Mock()
        client.lua.return_value = "ok"
        course = SimpleNamespace(sections=[1], road=[(-124, 478, 109.27)])
        with patch.object(ai_lap, "connect", return_value=(client, CHECK)), \
                patch.object(track, "load_track", return_value=course), patch.object(record_telemetry.time, "sleep"), \
                patch.object(ai_lap, "install_extension") as install, patch("builtins.print"), \
                patch.object(record_telemetry, "save_vehicle_config") as save, \
                patch.object(record_telemetry, "capture") as capture:
            with patch.object(sys, "argv", argv):
                record_telemetry.main()
            move, verify = [call.args[0] for call in client.lua.call_args_list]
            self.assertIn("spawn.safeTeleport(veh, pos, quatFromDir(dir)", move)
            self.assertIn("vec3(-115.796183, 474.026971, 109.270000)", move)
            self.assertIn("vec3(-0.87913696, 0.47656920, 0)", move)
            self.assertIn("getDirectionVector():dot(dir)", verify)
            self.assertNotIn("safeTeleport", verify)
            install.assert_not_called()
            save.assert_not_called()
            capture.assert_not_called()
            with patch.object(sys, "argv", argv + ["--laps", "1", "--no-live"]):
                client.lua.side_effect = ["ok", "unexpected heading"]
                with self.assertRaisesRegex(SystemExit, "Recorder off"):
                    record_telemetry.main()
                capture.assert_not_called()
                client.lua.side_effect = None
                record_telemetry.main()
                capture.assert_called_once()
                self.assertEqual(capture.call_args.args[0].laps, 1)

    def test_one_human_cut_round_trips_as_a_valid_optimizer_input(self):
        # Replay an archived clean crossing-to-crossing trace as the sole cut in a temporary session.
        original = catalog.read_lap(HUMAN)
        frames = [dict(p, t=p["t"] + 32) for p in original["path"]]
        state = dict(status="finished", cuts=[1, len(frames)], samples=len(frames),
                     laps=[original["info"]["time_s"]], speed=frames[-1]["v"], t=frames[-1]["t"])
        client = Mock()
        client.lua.return_value = "ok"
        client.lua_json.side_effect = [state, *(frames[i:i+telemetry.CHUNK]
                                               for i in range(0, len(frames), telemetry.CHUNK))]
        args = SimpleNamespace(laps=1, dir=self.root / "human_runs", timeout=900)
        with patch("builtins.print"):
            record_telemetry.capture(args, track.GP_REFERENCE, client, CHECK, track.GP_GATE, None, {})
        file, = catalog.candidates(self.root)
        saved = catalog.read_lap(file)
        self.assertEqual((saved["lap"], saved["start"], saved["path"][0]["t"]), (1, "rolling", 0))
        self.assertEqual(saved["path"], original["path"])
        data = bench.read(track.REFERENCE)
        course = track.Track(data["sections"], data["outlines"])
        with patch.object(track, "load_track", return_value=course), patch("builtins.print"):
            self.assertTrue(check_lap.check(file))
        points = ai_lap.prepare_lap(ai_lap.load_lap(file)[1], CHECK)
        self.assertEqual(ai_lap.lua_points(points), ai_lap.lua_points(ai_lap.script_from_lap(original)))
        self.assertEqual(generate.build(file, course)["source_sha256"], bench.digest(file.read_bytes()))

    def test_cli_defaults_and_invalid_distances(self):
        for options, laps in (([], 2), (["--short-start", "1080"], 1),
                              (["--short-start", "1200", "--laps", "3"], 3)):
            with patch.object(sys, "argv", ["test", *options]), patch.object(ai_lap, "run") as run:
                ai_lap.main()
                self.assertEqual(run.call_args.args[0].laps, laps)
        for options in (["--laps", "1"], ["--short-start", "nan"], ["--short-start", "-1"],
                        ["--short-start", "1080", "--laps", "0"]):
            with patch.object(sys, "argv", ["test", *options]), patch("sys.stderr"), self.assertRaises(SystemExit):
                ai_lap.main()

    def test_live_and_saved_cuts_skip_the_approach(self):
        trace = list(map(frame, range(1, 8)))
        for count in (1, 2):
            cuts = [3, 5, 7][:count + 1]
            state = dict(samples=cuts[-1], shortStart=12, cuts=cuts, laps=[2] * count)
            with Session("ai", root=self.root, total=count, short_start=True) as live:
                live.ingest(dict(samples=2, cuts=[], laps=[]), 1, trace[:2])
                self.assertEqual((live.first, live.points), (3, []))
                live.ingest(state, 1, trace[:cuts[-1]])
                self.assertEqual([h["start"] for h in live.history], ["rolling"] * count)
                self.assertEqual(live.state["status"], "finished")
            laps = list(telemetry.split_laps(trace[:cuts[-1]], state, CHECK, "ai", "r", "source", {}))
            self.assertEqual(len(laps), count)
            self.assertEqual(laps[-1]["path"], live.points)
            self.assertEqual(laps[0]["path"][0]["x"], 3)
            self.assertEqual(laps[0]["path"][0]["t"], 0)
            self.assertEqual(laps[0]["lap"], 1)
            with self.assertRaises(ValueError):
                list(telemetry.split_laps(trace[:cuts[-1]], dict(state, cuts=cuts[1:]),
                                          CHECK, "ai", "r", "source", {}))

    def test_interruption_before_and_after_first_crossing(self):
        for cuts in ([], [3]):
            attempt = self.root / str(len(cuts))
            attempt.mkdir()
            client = Mock()
            state = dict(label="trial", status="reset", samples=4, cuts=cuts, laps=[], shortStart=35, damage=7)
            client.lua_json.side_effect = [state, list(map(frame, range(1, 5)))]
            record = dict(id="trial", status="failed", outlap=dict(mode="short"))
            bench.recover(client, CHECK, attempt, "trial", "source", {}, record)
            telemetry.write_json(attempt / "attempt.json", record)
            row = evidence.summarize(attempt, outlap.calibration())
            self.assertFalse(evidence.eligible(row))
            self.assertEqual(row["damage"], 7)
            self.assertEqual(row["laps"], [])
            self.assertEqual(row["approach"]["samples"], 3 if cuts else 4)
            if cuts:
                self.assertEqual(row["partial"]["start"], "rolling")
            else:
                self.assertNotIn("partial", row)

    def test_separate_plans_and_no_mixed_resumption(self):
        source = self.root / "samples.json"
        original = dict(samples=[dict(id="primary", work="historical")])
        telemetry.write_json(source, original)
        folder, short = campaign.workspace(source, original, 1080)
        self.assertEqual(original["samples"][0]["work"], "historical")
        self.assertEqual(Path(short["samples"][0]["work"]), folder / "primary")
        self.assertNotEqual(folder, campaign.workspace(source, original, 1200)[0])
        campaign.freeze(folder / "optimizer-plan.json", campaign.plan_for(source, 1080))
        campaign.verify_plan(source, folder, 1080)
        for value in (None, 1200):
            with self.assertRaises(ValueError):
                campaign.verify_plan(source, folder, value)
        bench.check_protocol(folder, dict(settings=bench.settings(1080)))
        with self.assertRaises(ValueError):
            bench.check_protocol(folder, dict(settings=bench.settings(None)))

    def test_pilot_one_start_at_a_time_and_read_only_report(self):
        data = bench.read(track.REFERENCE)
        course = track.Track(data["sections"], data["outlines"])
        game = SimulatedGame(course)
        game.trace[0] = dict(game.trace[-2], t=.9)
        best = self.root / "best-line.json"
        telemetry.write_json(best, generate.build(HUMAN, course))
        work = self.root / "pilot"
        args = SimpleNamespace(work=work, port=0, short_start=1080)
        with patch.object(ai_lap, "connect", return_value=(game, CHECK)), patch.object(bench, "settle"), \
                patch.object(track, "load_track", return_value=course), patch.object(pilot, "BEST", best), \
                patch.object(pilot, "SOURCE", HUMAN), patch("builtins.print"):
            for i in range(4):
                pilot.next_start(args, pilot.history(work))
                self.assertEqual(game.starts, i + 1)
            args.short_start = 1200
            with self.assertRaisesRegex(ValueError, "Frozen"):
                pilot.next_start(args, pilot.history(work))
            self.assertEqual(game.starts, 4)
        rows = pilot.history(work)
        self.assertEqual([len(r["laps"]) for r in rows], [2, 1, 2, 1])
        with patch.object(ai_lap, "connect") as connect, patch("builtins.print"):
            self.assertFalse(pilot.report(work, rows))
            with patch.object(evidence, "MIN_RUNS", 1):
                self.assertTrue(pilot.report(work, rows))
            connect.assert_not_called()

    def test_reference_search_resume_validation_and_reaudit(self):
        data = bench.read(track.REFERENCE)
        course = track.Track(data["sections"], data["outlines"])
        game = SimulatedGame(course)
        check = vehicle_config.prepare_vehicle(game, ai_lap.load_lap(HUMAN)[1])
        common = campaign.fixed_protocol(bench.protocol(game, check, HUMAN, 1080))
        ctx = SimpleNamespace(work=self.root, lap=HUMAN, port=0, short_start=1080, expected_protocol=common)
        entry = dict(group="primary", input_sha256=bench.digest(HUMAN.read_bytes()))

        def resume():
            campaign.run_source(ctx, course, ("smooth",), entry)

        with patch.object(ai_lap, "connect", return_value=(game, CHECK)), patch.object(bench, "settle"), \
                patch.object(track, "load_track", return_value=course), patch("builtins.print"):
            with self.assertRaises(KeyboardInterrupt):
                with patch.object(campaign, "validate", side_effect=KeyboardInterrupt):
                    resume()
            before = evidence.records(self.root)
            self.assertEqual([r["stage"] for r in before[:3]], ["reference"] * 3)
            self.assertTrue(any(r["stage"] == "search" for r in before))
            resume()
        rows = evidence.records(self.root)
        self.assertEqual(rows[:len(before)], before)
        self.assertEqual([r["line"] for r in rows[-6:]], ["seam", "smooth"] * 3)
        self.assertEqual(game.starts, len(rows))
        self.assertTrue((self.root / "best-line.json").exists())
        self.assertTrue((self.root / "drive.html").exists())
        for row in rows:
            self.assertTrue(evidence.eligible(row))
            self.assertEqual(row["outlap"]["requested_m"], 1080)
            self.assertEqual(len(row["laps"]), 1)
            self.assertEqual(row["laps"][0]["start"], "rolling")
            self.assertEqual(row["entry"]["v"], 30)
            self.assertGreater(row["wall_s"], 0)
        with archive.attempt(self.root, rows[0], packed=True) as attempt:
            self.assertEqual(evidence.summarize(attempt, course), rows[0])
        self.assertEqual(profile.measured(self.root, rows[0])["lap"], 1)
        with (self.root / "attempts.csv").open(encoding="utf-8") as file:
            saved = next(csv.DictReader(file))
        self.assertEqual((saved["standing_s"], saved["start_mode"]), ("", "short"))
        self.assertEqual(saved["approach_exits"], "1")
        self.assertEqual(campaign.exit_count(rows), len(rows))


class SimulatedGame:
    """Supply synthetic wheel frames to the actual collector and campaign. No MCP calls."""
    def __init__(self, course):
        self.starts = 0
        self.trace = []
        for i, (x, y, dx, dy, *_) in enumerate(course.segments[::3]):
            wheels = {name: dict(x=x-sign*dy, y=y+sign*dx, load=100, width=.2, surface="ASPHALT")
                      for name, sign in zip(catalog.WHEELS, (1, -1, 1, -1))}
            self.trace.append(dict(frame(1 + i * .14), x=x, y=y, v=30, throttle=1, brake=0, gear=3,
                                   wheels=wheels))
        self.trace.append(dict(self.trace[0], t=1 + len(self.trace) * .14))
        a, b, x, y, _ = course.sections[2054]
        wheel = dict(x=x+.2*(x-a), y=y+.2*(y-b), width=.2, load=100, surface="ASPHALT")
        self.trace.insert(0, dict(frame(.9), x=wheel["x"], y=wheel["y"], wheels=dict.fromkeys(catalog.WHEELS, wheel)))

    def lua(self, code):
        if "rubinhoVehicleProbe = nil" in code:
            self.probe_token = re.search(r"token = \[\[\n(.*?)\]\]", code)[1]
        if "package.preload" in code:
            return "true"
        if "lapLab.start" in code:
            self.starts += 1
            index = re.search(r"startIndex = (\d+)", code)
            self.index = int(index[1]) if index else None
            self.label = re.search(r"label = \[\[\n(.*?)\]\]", code)[1]
            assert ("laps = 1," if self.index else "laps = 2,") in code
        return "ok"

    def lua_json(self, code):
        if code == vehicle_config.SNAPSHOT:
            return dict(CHECK, speed=0, setup=dict(parts={"slot": "part"}, tuning={}, defaults={}))
        if "loadJbeamOnlyConfig" in code:
            return dict(parts={"slot": "part"}, tuning={}, sha256="a" * 64)
        if code == vehicle_config.PROBE_RESULT:
            return dict(token=self.probe_token, transmission="manualGearbox", engine="combustionEngine",
                        can_launch=True, ai_mode="disabled", auto_clutch=True)
        if code == bench.CONDITIONS:
            return dict(parts={"test": True}, environment={}, simulationSpeed=1, autoClutch=True)
        if code == ai_lap.PREFLIGHT:
            return CHECK
        if "lapLab.setScript" in code:
            assert "v=" not in code and "t=" not in code
            return dict(length=4300)
        if code == ai_lap.STATE:
            n = len(self.trace)
            laps = [self.trace[-1]["t"] - 1]
            return dict(label=self.label, status="finished", cuts=[2, n], laps=laps if self.index else [1, *laps],
                        samples=n, shortStart=self.index, entry=outlap.crossing(self.trace[1]),
                        gearbox="realistic", damage=0, released=.5, topSpeed=30, t=140, speed=30)
        first, count = map(int, re.search(r"readTrace\((\d+), (\d+)\)", code).groups())
        return self.trace[first - 1:first - 1 + count]
