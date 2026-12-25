"""Exercise both launch protocols without installing anything in the game."""
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from bench import ai as ai_lap
import record_telemetry
from beamng import lab
from shared import telemetry
from tracks import interlagos as track
from dashboard.live import Session

CHECK = dict(game="offline", level=track.LEVEL, vehicle="sunburst2", configuration="test",
             vehicle_id=3, pos=track.GP_GATE)


def frame(t):
    return dict(x=t, y=0, z=0, v=10, t=t, gearbox="realistic")


class ShortStartTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def test_explicit_placement_only_or_before_arming(self):
        argv = ["test", "--spawn-start", "1080"]
        client = Mock()
        client.lua.return_value = "ok"
        course = SimpleNamespace(sections=[1], road=[(-124, 478, 109.27)])
        with patch.object(lab, "connect", return_value=(client, CHECK)), \
                patch.object(track, "load_track", return_value=course), patch.object(record_telemetry.time, "sleep"), \
                patch.object(lab, "install_extension") as install, patch("builtins.print"), \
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
