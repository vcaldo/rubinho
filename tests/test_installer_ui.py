"""Qt workflow checks on real widgets. All file and network locations are isolated."""
import hashlib
import importlib.util
import io
import json
import os
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from installer import folders, track
from manager import checks, lap_upload, native_laps
from recorder import game, native
from shared import storage
from tracks import registry


class Checks(unittest.TestCase):
    def setUp(self):
        self.home = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.user = self.home / "current"
        self.user.mkdir()
        self.images = self.enterContext(patch.object(game, "process_images", return_value=["steam"]))
        self.enterContext(patch.object(folders, "detect", return_value=self.user))

    def test_unknown_open_closed_and_repaired_installation(self):
        self.images.side_effect = PermissionError
        unknown = checks.scan()
        self.assertEqual(unknown.game.state, "unknown")
        self.assertEqual(checks.next_step(unknown, registry.DEFAULT, None)[-1], "refresh")
        self.images.side_effect = None
        self.images.return_value = ["beamng.drive.exe"]
        opened = checks.scan(previous=unknown)
        self.assertEqual(opened.game.state, "open")
        self.assertEqual(checks.next_step(opened, registry.DEFAULT, None)[-1], "refresh")
        self.images.return_value = ["steam"]
        closed = checks.scan(previous=opened)
        self.assertEqual(checks.next_step(closed, registry.DEFAULT, None)[-1], "install")
        native.install(self.user)
        current = checks.scan(previous=closed)
        self.assertEqual(current.mod.state, "current")
        self.assertEqual(checks.next_step(current, registry.DEFAULT, None)[-1], "tracks")
        self.assertIs(current, checks.scan(previous=current))
        (self.user / "mods/db.json").write_text(json.dumps(dict(mods={
            "recorder": dict(active=False, fullpath="/mods/" + native.NAME)})))
        disabled = checks.scan(previous=current)
        self.assertEqual(disabled.mod.state, "disabled")
        (self.user / "mods/db.json").write_text("{")
        self.assertEqual(checks.scan(previous=disabled).mod.state, "unchecked")

    def test_track_states_reflect_actual_files_and_mod_database(self):
        course = registry.DEFAULT
        self.assertEqual(checks.track_status(self.user, course).state, "missing")
        mods = self.user / "mods"
        mods.mkdir()
        (mods / course.ARCHIVE).write_bytes(b"unrecognized")
        self.assertEqual(checks.track_status(self.user, course).state, "incompatible")
        with patch.object(track, "ZipFile", side_effect=PermissionError):
            self.assertEqual(checks.track_status(self.user, course).state, "unknown")
        database = mods / "db.json"
        database.write_text(json.dumps(dict(mods={"track": dict(active=False, fullpath="/mods/" + course.ARCHIVE)})))
        self.assertEqual(checks.track_status(self.user, course).state, "disabled")
        database.write_text("{}")
        (mods / "Gheo_Interlagos_2.zip").write_bytes(b"another")
        self.assertEqual(checks.track_status(self.user, course).state, "multiple")

    def test_no_guessing_from_an_installed_or_selected_track(self):
        a, b = registry.COURSES[:2]
        for request, state in ((None, "unknown"), (dict(driver="Alex"), "unknown"),
                               (dict(scene="", problem="Unsupported track or layout"), "unknown"),
                               (dict(scene=b.LEVEL, level=a.LEVEL, layout=a.LAYOUT), "unknown"),
                               (dict(problem="Unsupported track or layout"), "unsupported"),
                               (dict(problem="Unsupported map version"), "version"),
                               (dict(level=b.LEVEL, layout=b.LAYOUT), "different"),
                               (dict(level=a.LEVEL, layout="kart"), "unsupported"),
                               (dict(level=a.LEVEL, layout=a.LAYOUT), "match")):
            with self.subTest(state=state):
                self.assertEqual(checks.active_map(request, a).state, state)


@unittest.skipUnless(importlib.util.find_spec("PySide6"), "Install the desktop build requirements for Qt checks")
class InstallerUI(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if os.name != "nt" and not os.getenv("DISPLAY"):
            os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from manager import window
        cls.qt = window.QApplication.instance() or window.QApplication([])
        window.configure(cls.qt)

    def setUp(self):
        from manager import window
        self.home = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.user = self.home / "current"
        self.user.mkdir()
        self.paths = storage.paths(self.home, {})
        self.old = self.home / "Desktop/rubinho-laps"
        self.enterContext(patch.object(storage, "old_libraries", return_value=(self.old,)))
        self.detect = self.enterContext(patch.object(folders, "detect", return_value=self.user))
        self.images = self.enterContext(patch.object(game, "process_images", return_value=["steam"]))
        self.network = self.enterContext(patch.object(lap_upload, "urlopen", side_effect=TimeoutError))
        self.w = window.Window(self.paths, server="http://127.0.0.1:1")
        self.enterContext(patch.object(self.w.model.controls, "run"))
        self.w.setAttribute(window.Qt.WA_DontShowOnScreen)
        self.w.show()
        self.model = self.w.model
        self.addCleanup(self.finish)

    def finish(self):
        self.until(lambda: not self.model.jobs)
        self.w.close()
        self.w.deleteLater()
        self.qt.processEvents()

    def until(self, condition):
        deadline = time.monotonic() + 8
        while True:
            self.model.update()
            self.qt.processEvents()
            if condition():
                return
            self.assertLess(time.monotonic(), deadline, self.model.jobs)
            time.sleep(.005)

    def start(self):
        self.w.begin()
        self.until(lambda: self.model.installation and not self.model.jobs)

    def test_open_selected_track_and_confirm_switch_without_desktop_controls(self):
        from manager import launch, window
        from PySide6.QtWidgets import QPushButton
        course = registry.COURSES[2]
        self.enterContext(patch.object(checks, "track_status", return_value=checks.Status("verified", "OK", "")))
        self.enterContext(patch.object(launch, "windows_executable", return_value=Path("game")))
        self.enterContext(patch.object(launch, "recent_vehicles", return_value=["vivace/race_SQ"]))
        run = self.enterContext(patch.object(launch, "open_track", return_value="Opening"))
        self.start()
        self.w.resize(780, 545)
        self.w.navigate("tracks")
        tracks = self.w.pages["tracks"]
        tracks.panels[2].select.click()
        self.until(lambda: tracks.panels[2].launch.isVisible())
        self.assertEqual(self.w.area.currentWidget().horizontalScrollBar().maximum(), 0)
        self.assertFalse(tracks.panels[0].launch.isVisible())

        def accept():
            dialog = self.qt.activeModalWidget()
            if dialog:
                for button in dialog.findChildren(QPushButton):
                    if button.text() == "Open BeamNG":
                        button.click()
                        return
                dialog.reject()

        window.QTimer.singleShot(0, accept)
        tracks.panels[2].launch.click()
        self.until(lambda: not self.model.jobs)
        self.assertEqual(run.call_args.args[:4], (self.user, course, False, "vivace/race_SQ"))
        self.images.return_value = ["beamng.drive.x64.exe"]
        self.model.recheck()
        self.w.navigate("overview")
        control = self.w.pages["overview"].launch
        self.until(lambda: control.text() == "Switch track…")
        self.assertEqual(self.w.area.currentWidget().horizontalScrollBar().maximum(), 0)
        with patch.object(self.w, "ask", side_effect=[False, True]):
            control.click()
            self.assertEqual(run.call_count, 1)
            control.click()
        self.until(lambda: not self.model.jobs)
        self.assertEqual(run.call_args.args, (self.user, course, True, None, None))
        self.assertFalse(self.model.controls.enabled.is_set())
        self.assertIsNone(self.model.attempt)

    def test_first_run_closed_game_install_and_disabled_copy_recovery(self):
        self.images.return_value = ["beamng.drive.x64.exe"]
        self.start()
        page = self.w.pages["overview"]
        self.assertEqual(page.go.text(), "Check again")
        self.assertFalse(self.model.pref.upload)
        self.assertFalse(self.model.controls.enabled.is_set())
        self.images.return_value = ["steam"]
        page.go.click()
        self.until(lambda: page.go.text() == "Install Mod")
        page.go.click()
        self.until(lambda: page.go.text() == "View tracks" and not self.model.jobs)
        self.assertEqual(native.check(self.user).state, "current")
        self.assertEqual(json.loads((self.user / "settings/rubinho/publish.json").read_bytes()), {"enabled": False})
        self.assertFalse(self.old.exists())
        self.network.assert_not_called()

    def test_choose_missing_folder_and_manual_recheck(self):
        self.detect.return_value = None
        self.start()
        page = self.w.pages["overview"]
        self.assertEqual(page.go.text(), "Choose folder")
        self.model.change_folder(self.home / "missing")
        self.assertIn("active user folder", self.model.notice[1])
        self.assertFalse((self.home / "missing").exists())
        self.model.change_folder(self.user)
        self.until(lambda: self.model.user == self.user and page.go.text() == "Install Mod")
        self.assertEqual(json.loads(self.model.pref.path.read_bytes())["folder"], str(self.user))

    def test_migration_conflict_explains_retry_and_allows_recovery(self):
        self.old.mkdir(parents=True)
        self.paths.recordings.mkdir(parents=True)
        original = self.old / "human_test.json"
        original.write_bytes(b"old")
        conflict = self.paths.recordings / original.name
        conflict.write_bytes(b"different")
        self.w.begin()
        self.until(lambda: self.model.migration_error)
        self.assertIn("Two different files", self.w.work.caption.text())
        self.assertTrue(self.w.again.isVisible())
        self.assertTrue(self.w.other.isVisible())
        with patch.object(self.w, "open") as show:
            self.w.origin.click()
            show.assert_called_with(self.paths.recordings)
            self.w.other.click()
            show.assert_called_with(self.old)
        self.assertEqual(conflict.read_bytes(), b"different")
        self.network.assert_not_called()
        conflict.rename(self.home / "backup.json")
        self.w.again.click()
        self.until(lambda: self.model.installation and not self.model.jobs)
        self.assertEqual(conflict.read_bytes(), original.read_bytes())
        self.assertEqual(len(self.model.library.files), 1)

    def test_close_waits_for_writes_and_never_starts_another_job(self):
        self.start()
        release = threading.Event()
        self.model.task("export", lambda: release.wait(5), self.fail, durable=True)
        try:
            self.assertFalse(self.w.close())
            self.assertTrue(self.w.isVisible())
            self.assertIn("Finishing", self.w.loading.text())
            self.model.task("import", self.fail, self.fail)
            self.assertNotIn("import", self.model.jobs)
        finally:
            release.set()
        self.until(lambda: not self.w.isVisible())
        self.assertFalse(self.model.writes)

    def test_second_launch_respects_the_library_lock(self):
        from manager import window
        self.paths.data.mkdir(parents=True)
        first = window.QLockFile(str(self.paths.data / "installer.lock"))
        self.assertTrue(first.tryLock(0))
        self.addCleanup(first.unlock)
        with patch.object(window, "QApplication", return_value=self.qt), patch.object(storage, "USER", self.paths), \
                patch.object(window.QMessageBox, "information") as message:
            self.assertEqual(window.run(), 1)
            self.assertIn("already open", message.call_args.args[2])
            self.assertFalse(self.paths.recordings.exists())

    def test_failed_privacy_change_pauses_until_a_successful_retry(self):
        self.start()
        self.w.navigate("uploads")
        page = self.w.pages["uploads"]
        self.model.change_sharing(True)
        self.model.update()
        with patch.object(self.model.pref, "save", side_effect=PermissionError):
            page.auto.click()
            self.model.update()
        self.assertFalse(self.model.pref.upload)
        self.assertFalse(self.model.capture)
        self.assertTrue(self.model.privacy_unwritten)
        self.assertEqual(page.apply.text(), "Retry saving")
        with patch.object(self.w, "ask", return_value=False):
            self.assertFalse(self.w.close())
        page.apply.click()
        self.model.update()
        self.assertFalse(page.apply.isVisible())
        self.assertFalse(json.loads(self.model.pref.path.read_bytes())["upload"])

    def connect_verified_tracks(self):
        native.install(self.user)
        self.images.return_value = ["beamng.drive.x64.exe"]
        self.enterContext(patch.object(track, "check", side_effect=lambda u, c: u / "mods" / c.ARCHIVE))
        self.start()
        self.model.controls.enabled.set()

    def test_active_map_warning_clears_after_selecting_the_matching_course(self):
        self.connect_verified_tracks()
        other = registry.COURSES[1]
        self.model.inbox.put(("controls", dict(driver="Test", level=other.LEVEL, layout=other.LAYOUT)))
        self.model.update()
        overview = self.w.pages["overview"]
        self.assertIn(other.NAME, overview.title.text())
        overview.go.click()
        tracks = self.w.pages["tracks"]
        tracks.panels[1].select.click()
        self.model.update()
        self.assertIn("matches", tracks.active.caption.text())
        self.w.navigate("overview")
        self.assertEqual(overview.title.text(), "Ready to record")
        self.assertIn(f"{other.NAME} GP is active", overview.detail.text())
        self.assertIn("hold the brake", overview.detail.text())
        self.assertIn("Keep Rubinho open", overview.drive_hint.text())
        self.assertIn("BeamNG open", overview.states[0].caption.text())
        self.model.inbox.put(("controls", dict(driver="Test", native=True, level=other.LEVEL, layout=other.LAYOUT)))
        self.model.update()
        self.assertIn("active in BeamNG", overview.title.text())
        self.assertIn("close this app", overview.drive_hint.text())
        self.assertEqual(overview.target, "recordings")
        self.model.inbox.put(("controls", None))
        self.model.update()
        self.assertEqual(overview.title.text(), "Check the layout in BeamNG")
        self.assertIn("launcher", overview.states[0].caption.text())

    def test_short_start_needs_matching_hud_and_desktop_layouts_on_the_same_map(self):
        self.connect_verified_tracks()
        gp, nord = registry.gp_strecke, registry.nordschleife
        panels = {p.course: p for p in self.w.pages["tracks"].panels}
        guide = self.w.pages["guide"]

        def select(course):
            self.w.navigate("tracks")
            panels[course].select.click()
            self.model.update()
            self.assertIs(self.model.profile, course)
            self.w.navigate("guide")

        def hud(**state):
            self.model.inbox.put(("controls", dict(driver="Test", scene=gp.LEVEL, **state)))
            self.model.update()

        select(gp)
        hud(problem="Choose a layout")
        self.assertFalse(guide.start.isEnabled())
        self.assertIn("HUD", guide.reason.text())
        hud(level=gp.LEVEL, layout=gp.LAYOUT)
        self.assertTrue(guide.start.isEnabled())
        hud(level=nord.LEVEL, layout=nord.LAYOUT)
        self.assertFalse(guide.start.isEnabled())
        self.assertIn("GP-Strecke", guide.reason.text())
        select(nord)
        self.assertTrue(guide.start.isEnabled())
        hud(level=gp.LEVEL, layout=gp.LAYOUT)
        self.assertFalse(guide.start.isEnabled())
        self.assertIn("Nordschleife", guide.reason.text())
        hud(problem="Unsupported map version")
        self.assertFalse(guide.start.isEnabled())
        self.assertIn("verified release", guide.reason.text())

    def test_private_inbox_photo_setup_export_and_manual_upload_recovery(self):
        from PySide6.QtWidgets import QFileDialog
        from test_photo import png
        key = "20261225_133300_012345"
        folder = self.user / native_laps.ROOT / "laps"
        folder.mkdir(parents=True)
        photo = self.user / "screenshots/rubinho" / f"rubinho_{key}.png"
        photo.parent.mkdir(parents=True)
        photo.write_bytes(png(42, width=768, height=432))
        pc = json.dumps(dict(Configuration="Test", model="car", format=2, parts={"engine": "stock"},
                             vars={"fuel": 20}))
        lap = dict(info=dict(time_s=1, top_speed_kmh=18, points=2, distance_m=5),
                   path=[dict(x=0, y=0, z=0, t=0, v=5, dir=dict(x=1, y=0, z=0),
                              up=dict(x=0, y=0, z=1), wheels={}), dict(x=3, y=4, z=0, t=1, v=5, wheels={})],
                   schema="rubinho.telemetry/1", source="human", clock="simulation", driver="Ana",
                   level="Gheo_Interlagos", start="rolling", vehicle="car", run_id="human_native_" + key,
                   vehicle_config_path="vehicles/car/test.pc", vehicle_config_effective_tuning={"fuel": 20},
                   vehicle_config_sha256=hashlib.sha256(pc.encode()).hexdigest())
        source = folder / (key + ".json")
        source.write_text(json.dumps(lap))
        source.with_suffix(".setup").write_text(json.dumps(dict(path=lap["vehicle_config_path"], pc=pc,
                                                               mods={}, unknown=[])))
        self.start()
        self.w.resize(780, 545)
        self.w.navigate("recordings")
        page = self.w.pages["recordings"]
        self.until(lambda: page.details or page.problem)
        self.assertTrue(page.view_photo.isVisible(), page.problem)
        self.assertFalse(page.photo.pixmap().isNull())
        self.assertIn("test.pc", page.setup.text())
        self.assertTrue(source.with_suffix(".imported").exists())
        self.assertEqual(self.w.area.currentWidget().horizontalScrollBar().maximum(), 0)
        export = self.home / "export.zip"
        with patch.object(QFileDialog, "getSaveFileName", return_value=(str(export), "")):
            page.save.click()
        self.until(lambda: not self.model.jobs)
        self.assertTrue(export.exists())
        self.network.assert_not_called()
        with patch.object(self.w, "ask", return_value=True) as consent:
            page.send.click()
            self.until(lambda: self.model.upload_status and not self.model.jobs)
            self.assertIn("connection", page.sharing.caption.text())
            self.assertEqual(page.send.text(), "Retry upload…")
            self.network.side_effect = [io.BytesIO(b'{"lap":{"id":12,"has_setup":true,"photo":"external"}}')]
            page.send.click()
            self.until(lambda: not self.model.jobs)
            self.assertIn("#12", page.sharing.caption.text())
            self.assertEqual(consent.call_count, 2)
        self.model.online.clear()
        self.w.check.click()
        self.until(lambda: not self.model.jobs and page.details)
        self.assertIn("#12", page.sharing.caption.text())
        with patch.object(self.w, "web") as web:
            page.published.click()
            web.assert_called_once_with("http://127.0.0.1:1/laps/12")

    def test_privacy_queue_network_failure_and_recovery_controls(self):
        self.start()
        self.w.navigate("uploads")
        page = self.w.pages["uploads"]
        with patch.object(self.w, "ask", return_value=False):
            page.auto.click()
        self.assertFalse(self.model.pref.upload)
        with patch.object(self.w, "ask", return_value=True):
            page.auto.click()
        self.assertTrue(self.model.pref.upload)
        self.assertTrue(json.loads((self.user / "settings/rubinho/publish.json").read_bytes())["enabled"])
        file = self.paths.recordings / "human_test.json"
        file.write_text(json.dumps(dict(info=dict(time_s=1, top_speed_kmh=18, points=2, distance_m=5),
                                        path=[dict(x=0, y=0, z=0, t=0, v=5, dir=dict(x=1, y=0, z=0),
                                                   up=dict(x=0, y=0, z=1)), dict(x=3, y=4, z=0, t=1, v=5)])))
        self.model.worker("Alex").enqueue(file)
        with patch.object(native_laps, "pending", side_effect=PermissionError):
            self.model.refresh()
            self.until(lambda: self.model.upload_status and not self.model.jobs)
            self.assertIn("inbox", self.model.library.inbox_error)
        self.assertIn("connection", page.status.caption.text())
        self.assertEqual(len(self.model.library.queue), 1)
        self.assertTrue(page.retry.isVisible())
        page.auto.click()
        self.until(lambda: not self.model.pref.upload)
        self.assertIn("paused", page.state.text())
        self.network.reset_mock()
        self.model.next_upload = 0
        self.model.refresh()
        self.until(lambda: not self.model.jobs)
        self.network.assert_not_called()
        self.assertEqual(len(self.model.library.queue), 1)
        self.assertTrue(file.is_file())

    def test_all_pages_fit_deck_and_compact_windows_and_keep_keyboard_focus(self):
        from PySide6.QtCore import Qt
        from PySide6.QtWidgets import QPushButton
        self.start()
        self.w.model.installed = True
        self.w.model.automatic = False
        for size in ((1280, 800), (1100, 690), (780, 545)):
            self.w.resize(*size)
            for key, link in self.w.links.items():
                with self.subTest(size=size, page=key):
                    link.click()
                    self.qt.processEvents()
                    self.qt.processEvents()
                    page = self.w.pages[key]
                    self.assertTrue(page.isVisible())
                    self.assertTrue(link.isChecked())
                    self.assertEqual(self.w.area.currentWidget().horizontalScrollBar().maximum(), 0)
                    for item in page.findChildren(QPushButton):
                        if item.isVisible() and item.isEnabled():
                            self.assertTrue(item.focusPolicy() & Qt.TabFocus)
                            self.assertGreaterEqual(item.height(), 36)
                            self.assertGreaterEqual(item.width() + 3, item.minimumSizeHint().width(), item.text())
        self.w.model.installed = False
