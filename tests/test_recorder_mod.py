"""Check the installable game package and desktop transitions without BeamNG."""
import json
import queue
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch
from zipfile import ZipFile

import record_telemetry
from recorder import native as recorder_mod
from manager import app


class RecorderModTests(unittest.TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.archive = self.folder / "mods" / recorder_mod.NAME

    def test_install_and_reinstall(self):
        recorder_mod.install(self.folder)
        with ZipFile(self.archive) as mod:
            self.assertEqual(set(mod.namelist()), set(recorder_mod.FILES))
            actions = json.loads(mod.read("lua/ge/extensions/core/input/actions/rubinho.json"))
            for name in ("record", "cancel", "restart"):
                action = actions["rubinho_" + name]
                self.assertEqual((action["cat"], action["ctx"]), ("gameplay", "tlua"))
                self.assertIn(f"command('{name}')", action["onDown"])
                self.assertNotIn("onUp", action)
            ui = "ui/modules/apps/RubinhoRecorder/"
            directive = json.loads(mod.read(ui + "app.json"))["directive"]
            self.assertIn(f"directive('{directive}'", mod.read(ui + "app.js").decode())
        self.assertIn("already installed", recorder_mod.install(self.folder))

    def test_other_archive_is_preserved(self):
        self.archive.parent.mkdir()
        with ZipFile(self.archive, "w") as mod:
            mod.writestr("other", "data")
        before = self.archive.read_bytes()
        with self.assertRaises(ValueError):
            recorder_mod.install(self.folder)
        self.assertEqual(before, self.archive.read_bytes())

    def window(self):
        window = app.RecorderWindow.__new__(app.RecorderWindow)
        for field in ("root", "user", "author", "upload", "cancel_button", "message", "game_status",
                      "worker", "busy", "save_settings"):
            setattr(window, field, Mock())
        window.folder = self.folder
        window.user.get.return_value = str(self.folder)
        self.archive.parent.mkdir()
        self.enterContext(patch.object(app.track_install, "check",
                                       return_value=self.archive.parent / app.track.ARCHIVE))
        window.track_status = Mock()
        window.author.get.return_value = "Fallback"
        window.upload.get.return_value = False
        window.attempt = window.restart_request = None
        window.importing = window.uploading_folder = window.closing = False
        window.inbox = queue.SimpleQueue()
        window.controls = app.Controls(window.inbox.put)
        window.controls.enabled.set()
        self.enterContext(patch.object(app.threading, "Thread"))
        return window

    def test_restart_waits_for_cleanup_and_respects_private_laps(self):
        w = self.window()
        w.control(dict(action="record", vehicle=3, driver="  José  "))
        first = w.attempt
        first.stage = "timing"
        self.assertEqual(first.driver, "José")
        w.control(dict(action="record", vehicle=3, driver="Other"))
        self.assertFalse(first.cancel.is_set())
        w.control(dict(action="restart", vehicle=3, driver="Other"))
        self.assertTrue(first.cancel.is_set())
        self.assertIs(w.attempt, first)
        w.inbox.put(("done", "cancelled"))
        w.update()
        self.assertNotEqual(first.token, w.attempt.token)
        self.assertTrue(w.attempt.restart)
        self.assertEqual(w.attempt.driver, "Other")
        self.assertEqual(w.attempt.vehicle_id, 3)
        w.worker.assert_not_called()
        w.control(dict(action="restart", vehicle=3, driver="Other"))
        w.control(dict(action="cancel", driver="Other"))
        w.inbox.put(("done", "cancelled"))
        w.update()
        self.assertIsNone(w.attempt)

    def test_missing_game_name_keeps_manual_fallback(self):
        w = self.window()
        w.control(dict(action="restart", vehicle=2, driver=" "))
        self.assertEqual(w.attempt.driver, "Fallback")
        self.assertFalse(w.attempt.restart)

    def test_driver_is_fixed_for_public_lap_even_if_profile_changes(self):
        w = self.window()
        w.upload.get.return_value = True
        w.control(dict(action="record", vehicle=3, driver="  José  "))
        w.control(dict(driver="New driver"))
        w.worker.assert_called_once_with("José")
        self.assertEqual(w.attempt.driver, "José")
        self.assertIs(w.attempt.outbox, w.worker.return_value)
        w.control(dict(action="restart", vehicle=4, driver="New driver"))
        self.assertIsNone(w.restart_request)

    def test_reinstall_keeps_connected_player_for_desktop_button(self):
        w = self.window()
        w.control(dict(driver="Connected"))
        w.install_mod()
        w.start()
        self.assertEqual(w.attempt.driver, "Connected")

    @patch.object(record_telemetry.time, "sleep")
    def test_moving_restart_still_checks_speed_after_placement(self, sleep):
        for restart in (False, True):
            client = Mock()
            client.lua.return_value = "ok"
            attempt = app.Attempt(print, self.folder, restart=restart)
            point = dict(x=0, y=0, z=0, dir=dict(x=1, y=0), distance_m=1080)
            verify = record_telemetry.spawn_start(client, dict(vehicle_id=3), point, attempt)
            place, confirm = client.lua.call_args_list
            self.assertEqual("stop the car first" in place.args[0], not restart)
            self.assertIn("stop the car first", confirm.args[0])
            self.assertIn("stop the car first", verify)
