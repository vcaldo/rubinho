"""Use fake processes and loopback transport. Never start the local game in tests."""
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from manager import launch
from tracks import registry


class GameLaunch(unittest.TestCase):
    def setUp(self):
        self.user = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.settings = self.user / "settings"
        self.settings.mkdir()
        self.game = self.enterContext(patch.object(launch.game, "is_open", return_value=True))
        self.process = self.enterContext(patch.object(launch.subprocess, "Popen"))
        self.client = self.enterContext(patch.object(launch.mcp, "McpClient"))
        self.track = self.enterContext(patch.object(launch.track, "check"))
        self.course = registry.COURSES[2]
        self.exe = self.user / "custom install" / "Bin64" / launch.EXE
        self.exe.parent.mkdir(parents=True)
        self.exe.touch()

    def test_recents_preserve_order_and_reject_paths_and_flags(self):
        tile = self.settings / "freeroamConfigurator.json"
        tile.write_text(json.dumps(dict(vehicleTile=dict(modelKey="vivace", configKey="race_SQ"))))
        recent = self.settings / "vehicleSelectorData.json"
        recent.write_text(json.dumps(dict(recentItems=[
            "../escape", "-lua/script", {}, "not a config", "a/b/c", "ccf/f4_sport_M",
            "ccf/f4_sport_M", "pickup/Street 1"])))
        self.assertEqual(launch.recent_vehicles(self.user),
                         ["ccf/f4_sport_M", "pickup/Street 1", "vivace/race_SQ"])
        recent.write_text("{")
        self.assertEqual(launch.recent_vehicles(self.user), ["vivace/race_SQ"])
        tile.unlink()
        self.assertEqual(launch.recent_vehicles(self.user), [])

    def test_saved_configuration_must_be_a_model_under_vehicles(self):
        file = self.user / "vehicles" / "sunburst2" / "Rally M.pc"
        file.parent.mkdir(parents=True)
        file.touch()
        self.assertEqual(launch.saved_vehicle(self.user, file), "sunburst2/Rally M")
        with self.assertRaises(ValueError):
            launch.saved_vehicle(self.user, self.settings / "Rally M.pc")
        with self.assertRaises(ValueError):
            launch.saved_vehicle(self.user, file.with_suffix(".json"))

    @patch.object(launch.sys, "platform", "win32")
    def test_direct_windows_command_uses_custom_install_and_recent_car(self):
        ini = self.user / "BeamNG/BeamNG.drive.ini"
        ini.parent.mkdir()
        ini.write_text(f'installPath = "{self.exe.parent.parent}"', encoding="utf-8")
        with patch.dict(os.environ, LOCALAPPDATA=str(self.user)):
            self.assertEqual(launch.windows_executable(), self.exe)
        self.game.side_effect = [False, True]
        launch.open_track(self.user, self.course, False, "pickup/Street 1", self.exe)
        self.track.assert_called_once_with(self.user, self.course)
        self.assertEqual(self.process.call_args.args[0], [
            str(self.exe), "-nosteam", "-level", self.course.LEVEL, "-vehicleConfig", "pickup/Street 1.pc"])
        self.assertEqual(self.process.call_args.kwargs["cwd"], self.exe.parent.parent)
        self.client.assert_not_called()

    @patch.object(launch.sys, "platform", "linux")
    @patch.object(launch.shutil, "which", return_value="/usr/bin/steam")
    def test_deck_default_uses_proton_and_game_spawn(self, which):
        self.game.side_effect = [False, True]
        with patch.object(launch.sys, "frozen", True, create=True), patch.dict(
                os.environ, LD_LIBRARY_PATH="qt", LD_LIBRARY_PATH_ORIG="steam"):
            launch.open_track(self.user, self.course, False)
        self.assertEqual(self.process.call_args.args[0], [
            "/usr/bin/steam", "-applaunch", "284160", "-nolauncher", "-level", self.course.LEVEL])
        self.assertEqual(self.process.call_args.kwargs["env"]["LD_LIBRARY_PATH"], "steam")
        self.client.assert_not_called()

    @patch.object(launch.sys, "platform", "win32")
    def test_stale_process_state_or_map_never_changes_session(self):
        with self.assertRaisesRegex(ValueError, "already open"):
            launch.open_track(self.user, self.course, False, executable=self.exe)
        self.game.return_value = False
        with self.assertRaisesRegex(ValueError, "closed"):
            launch.open_track(self.user, self.course, True)
        self.game.side_effect = launch.game.GameOpenError
        with self.assertRaises(launch.game.GameOpenError):
            launch.open_track(self.user, self.course, False, executable=self.exe)
        self.track.side_effect = ValueError("unverified")
        with self.assertRaisesRegex(ValueError, "unverified"):
            launch.open_track(self.user, self.course, True)
        self.process.assert_not_called()
        self.client.assert_not_called()

    def test_switch_uses_only_local_mcp_and_never_falls_back_to_launch(self):
        client = self.client.return_value
        client.connect.side_effect = launch.mcp.McpError("unavailable")
        with self.assertRaisesRegex(ValueError, "Enable MCP server"):
            launch.open_track(self.user, self.course, True)
        self.client.assert_called_once_with("http://127.0.0.1:29292/mcp", launch.MCP_TIMEOUT)
        client.lua.assert_not_called()
        client.connect.side_effect = None
        client.lua.return_value = "Stop the vehicle first."
        with self.assertRaisesRegex(ValueError, "Stop the vehicle"):
            launch.open_track(self.user, self.course, True)
        self.process.assert_not_called()

    @patch.object(launch.time, "sleep")
    def test_shared_level_waits_then_uses_selected_layout(self, sleep):
        client = self.client.return_value
        for course in registry.COURSES[-2:]:
            client.lua.side_effect = ["loading", "wait", "ok"]
            self.assertIn("Press Record", launch.open_track(self.user, course, True))
            self.assertIn(course.LAYOUT, client.lua.call_args.args[0])
        self.assertEqual(sleep.call_count, 2)
        self.process.assert_not_called()
