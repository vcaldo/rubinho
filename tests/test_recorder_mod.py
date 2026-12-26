"""Check the installable game package and desktop transitions without BeamNG."""
import json
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import Mock, patch
from zipfile import ZipFile

import record_telemetry
from recorder import native as recorder_mod
from manager import app
from shared.release import VERSION


class RecorderModTests(unittest.TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.archive = self.folder / "mods" / recorder_mod.NAME
        self.images = self.enterContext(patch.object(recorder_mod.game, "process_images",
                                                     return_value=["explorer.exe"]))

    def test_install_and_reinstall(self):
        recorder_mod.install(self.folder)
        with ZipFile(self.archive) as mod:
            self.assertEqual(set(mod.namelist()), {*recorder_mod.FILES, recorder_mod.VERSION_FILE})
            actions = json.loads(mod.read("lua/ge/extensions/core/input/actions/rubinho.json"))
            for name in ("record", "cancel", "restart"):
                action = actions["rubinho_" + name]
                self.assertEqual((action["cat"], action["ctx"]), ("gameplay", "tlua"))
                self.assertIn(f"command('{name}')", action["onDown"])
                self.assertNotIn("onUp", action)
            ui = "ui/modules/apps/RubinhoRecorder/"
            directive = json.loads(mod.read(ui + "app.json"))["directive"]
            script = mod.read(ui + "app.js").decode()
            self.assertIn(f"directive('{directive}'", script)
            for mode, value in (("One Lap", "false"), ("Continuous", "true")):
                self.assertIn(f">{mode}</button>", script)
                self.assertIn(f'ng-click="setMode({value})"', script)
        self.assertIn("up to date", recorder_mod.install(self.folder))

    def test_block_changes_while_game_or_launcher_is_open(self):
        for process in ("beamng.drive.x64.exe", "beamng.drive.exe"):
            self.images.return_value = [process]
            with self.assertRaisesRegex(recorder_mod.game.GameOpenError, "Close BeamNG"):
                recorder_mod.install(self.folder)
            self.assertFalse(self.archive.exists())
        self.archive.parent.mkdir()
        with ZipFile(self.archive, "w") as archive:
            archive.comment = recorder_mod.MARKER
            for name in recorder_mod.FILES:
                archive.writestr(name, b"old version")
        before = self.archive.read_bytes(), self.archive.stat().st_mtime_ns
        with self.assertRaises(recorder_mod.game.GameOpenError):
            recorder_mod.install(self.folder)
        self.assertEqual((self.archive.read_bytes(), self.archive.stat().st_mtime_ns), before)
        self.images.return_value = ["explorer.exe"]
        recorder_mod.install(self.folder)
        recorder_mod.verify(self.folder)

    def test_matching_windows_and_proton_files_never_replace_a_mounted_mod(self):
        self.archive.parent.mkdir()
        with ZipFile(self.archive, "w") as archive:
            archive.comment = recorder_mod.MARKER
            for name, data in recorder_mod.payload().items():
                archive.writestr(name, data.replace(b"\n", b"\r\n"))
        before = self.archive.read_bytes(), self.archive.stat().st_mtime_ns
        self.images.return_value = ["beamng.drive.x64.exe"]
        recorder_mod.verify(self.folder)
        self.assertIn("up to date", recorder_mod.install(self.folder))
        self.images.assert_not_called()
        self.assertEqual((self.archive.read_bytes(), self.archive.stat().st_mtime_ns), before)

    def test_unavailable_process_list_leaves_the_folder_unchanged(self):
        for failure in ([], OSError("no process list")):
            if isinstance(failure, list):
                self.images.return_value = failure
            else:
                self.images.side_effect = failure
            with self.assertRaisesRegex(recorder_mod.game.GameOpenError, "Could not check"):
                recorder_mod.install(self.folder)
            self.assertFalse(list(self.folder.iterdir()))

    def test_button_explains_why_installation_was_blocked(self):
        w = self.window()
        self.images.return_value = ["beamng.drive.x64.exe"]
        w.install()
        self.finish(w)
        self.assertIn("Close BeamNG", w.notice[1])
        self.assertFalse(w.pref.path.exists())
        self.assertFalse(self.archive.exists())

    def test_other_archive_is_preserved(self):
        self.archive.parent.mkdir()
        with ZipFile(self.archive, "w") as mod:
            mod.writestr("other", "data")
        before = self.archive.read_bytes()
        with self.assertRaises(ValueError):
            recorder_mod.install(self.folder)
        self.assertEqual(before, self.archive.read_bytes())

    def window(self):
        window = app.RecorderWindow(Mock(), app.storage.paths(self.folder, {}))
        window.user = self.folder
        window.pref.manual = str(self.folder)
        window.pref.author = "Fallback"
        window.worker = Mock()
        window.ready = True
        window.next_scan = window.next_library = float("inf")
        self.archive.parent.mkdir()
        self.enterContext(patch.object(app.track, "check",
                                       return_value=self.archive.parent / app.registry.DEFAULT.ARCHIVE))
        window.controls.enabled.set()
        self.enterContext(patch.object(app.Attempt, "run"))
        self.addCleanup(self.finish, window)
        return window

    def finish(self, window):
        deadline = time.monotonic() + 5
        while window.jobs:
            window.update()
            self.assertLess(time.monotonic(), deadline)
            time.sleep(.005)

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
        w.pref.upload = True
        w.control(dict(action="record", vehicle=3, driver="  José  "))
        w.control(dict(driver="New driver"))
        w.worker.assert_called_once_with("José")
        self.assertEqual(w.attempt.driver, "José")
        self.assertIs(w.attempt.outbox, w.worker.return_value)
        w.control(dict(action="restart", vehicle=4, driver="New driver"))
        self.assertIsNone(w.restart_request)

    def test_reinstall_keeps_connected_player_for_desktop_button(self):
        w = self.window()
        recorder_mod.install(self.folder)
        self.images.return_value = ["beamng.drive.x64.exe"]
        w.control(dict(driver="Connected"))
        w.install()
        self.finish(w)
        w.start()
        self.assertEqual(w.attempt.driver, "Connected")

    def test_old_hud_prompts_for_install_without_replacing_mod(self):
        w = self.window()
        with ZipFile(self.archive, "w") as archive:
            archive.comment = recorder_mod.MARKER
            for name in recorder_mod.FILES:
                archive.writestr(name, b"old version")
        before = self.archive.read_bytes()
        w.scan()
        self.finish(w)
        self.assertIn("Mod version unknown", w.installation.mod.title)
        self.assertEqual(app.checks.next_step(w.installation, w.profile, None)[-1], "install")
        self.assertEqual(self.archive.read_bytes(), before)

    def test_manager_reports_local_mod_when_online_check_finds_no_manager_update(self):
        w = self.window()
        w.installed = True
        with ZipFile(self.archive, "w") as archive:
            archive.comment = recorder_mod.MARKER
            for name, content in recorder_mod.payload().items():
                archive.writestr(name, content)
            archive.writestr(recorder_mod.VERSION_FILE, "0.10.0\n")
        with patch.object(app.updater, "latest", return_value=None):
            w.check_updates(True)
            self.finish(w)
        self.assertEqual(w.installation.mod.state, "outdated")
        self.assertIn("0.10.0", w.installation.mod.detail)
        self.assertIn(VERSION, w.installation.mod.detail)
        self.assertEqual(w.update_status, f"Rubinho {VERSION} is up to date.")
        self.assertEqual(app.checks.next_step(w.installation, w.profile, None)[-1], "install")

    def test_publishing_choice_reaches_native_recorder_before_closing(self):
        w = self.window()
        recorder_mod.install(self.folder)
        preference = self.folder / app.inbox.ROOT / "publish.json"
        for enabled in (True, False):
            w.change_sharing(enabled)
            self.assertEqual(json.loads(preference.read_bytes()), {"enabled": enabled})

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
