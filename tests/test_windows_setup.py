"""Exercise the desktop installer without touching the player's mods."""
import json
import os
import tempfile
import unittest
import zlib
from pathlib import Path
from unittest.mock import patch
from zipfile import ZipFile

from installer import folders, setup, track
from recorder import native
from shared import storage
from shared.release import VERSION
from tracks import interlagos, registry


class SetupTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.base = self.root / "BeamNG"
        self.default = self.base / "BeamNG.drive" / "current"
        self.default.mkdir(parents=True)
        self.game = self.root / "Steam Library" / "BeamNG.drive"
        self.game.mkdir(parents=True)
        (self.base / "BeamNG.drive.ini").write_text(f"installPath = {self.game}", encoding="utf-8")
        self.enterContext(patch.dict(os.environ, LOCALAPPDATA=str(self.root)))
        self.enterContext(patch.object(folders.sys, "platform", "win32"))
        self.enterContext(patch.object(setup, "SETTINGS", self.root / "desktop.json"))
        self.enterContext(patch.object(storage, "USER", storage.paths(self.root, {})))
        self.mods = self.default / "mods"
        self.target = self.mods / native.NAME
        self.images = self.enterContext(patch.object(native.game, "process_images", return_value=["explorer.exe"]))

    def recorder(self, version=None, *, changed=False, marker=native.MARKER):
        self.mods.mkdir(exist_ok=True, parents=True)
        files = native.payload()
        if changed:
            files[native.FILES[0]] += b"-- Older recorder\n"
        if version is not None:
            files[native.VERSION_FILE] = version.encode()
        with ZipFile(self.target, "w") as archive:
            archive.comment = marker
            for name, content in files.items():
                archive.writestr(name, content)

    def test_mod_version_states_and_legacy_content_evidence(self):
        self.assertEqual(native.check(self.default).state, "missing")
        for installed, changed, expected in (
                (None, False, "current"), (None, True, "unknown"),
                ("not a version", False, "unknown"), ("0.10.0\n", True, "outdated"),
                (VERSION + "\n", True, "unknown"), (VERSION + "\n", False, "current"),
                ("99.0.0\n", False, "newer")):
            with self.subTest(installed=installed, changed=changed):
                self.recorder(installed, changed=changed)
                status = native.check(self.default)
                self.assertEqual(status.state, expected)
                if installed and installed.endswith("\n"):
                    self.assertEqual(status.installed_version, installed.strip())
                else:
                    self.assertIsNone(status.installed_version)
        before = self.target.read_bytes()
        with self.assertRaisesRegex(ValueError, "newer"):
            native.install(self.default)
        self.assertEqual(self.target.read_bytes(), before)

    def test_old_recorder_updates_without_touching_user_files(self):
        for installed in (None, "0.10.0\n"):
            with self.subTest(installed=installed):
                self.recorder(installed, changed=True)
                user_files = [self.mods / interlagos.ARCHIVE, self.mods / "car.zip",
                              self.default / "settings/rubinho/laps/lap.json"]
                for path in user_files:
                    path.parent.mkdir(parents=True, exist_ok=True)
                    path.write_bytes(b"user data")
                native.install(self.default)
                self.assertEqual(native.check(self.default).installed_version, VERSION)
                with ZipFile(self.target) as archive:
                    self.assertEqual(archive.read(native.VERSION_FILE), (VERSION + "\n").encode())
                    self.assertEqual(set(archive.namelist()), {*native.FILES, native.VERSION_FILE})
                self.assertEqual([path.read_bytes() for path in user_files], [b"user data"] * 3)

    def test_setup_preserves_unknown_mod_until_review(self):
        self.recorder(changed=True)
        before = self.target.read_bytes()
        lines = []
        self.assertEqual(setup.run(True, report=lines.append, replace_unknown=False), setup.FAILED)
        self.assertIn("version unknown", lines[-1])
        self.assertEqual(self.target.read_bytes(), before)
        self.images.assert_not_called()
        self.assertEqual(setup.run(True, replace_unknown=True), setup.MISSING)
        native.verify(self.default)

    def test_check_reports_disabled_recorder_without_changing_activation(self):
        self.recorder(VERSION)
        database = self.mods / "db.json"
        database.write_text(json.dumps({"mods": {"app": {"fullpath": "/mods/" + native.NAME, "active": False}}}))
        before = database.read_bytes()
        lines = []
        self.assertEqual(setup.run(False, report=lines.append), setup.FAILED)
        self.assertIn("Mod Manager", lines[-1])
        self.assertEqual(database.read_bytes(), before)

    def test_invalid_or_inaccessible_mod_and_bundle(self):
        self.recorder(marker=b"Another mod")
        with self.assertRaisesRegex(ValueError, "Different mod"):
            native.install(self.default)
        self.assertEqual(native.check(self.default).state, "invalid")
        self.target.write_bytes(b"corrupt")
        self.assertEqual(native.check(self.default).state, "invalid")
        with self.assertRaisesRegex(ValueError, "Invalid Rubinho mod"):
            native.install(self.default)
        self.assertEqual(self.target.read_bytes(), b"corrupt")
        with patch.object(native, "ZipFile", side_effect=PermissionError):
            self.assertIn("Cannot read", native.check(self.default).message)
        for error in (PermissionError, ValueError):
            with patch.object(native, "payload", side_effect=error):
                self.assertEqual(native.check(self.default).state, "unavailable")
                lines = []
                self.assertEqual(setup.run(False, report=lines.append), setup.FAILED)
                self.assertIn("Bundled Rubinho mod", lines[-1])

    def test_verify_is_read_only_while_open_and_last_install_check_detects_launch(self):
        self.recorder("0.10.0\n", changed=True)
        before = self.target.read_bytes(), self.target.stat().st_mtime_ns
        self.images.return_value = ["beamng.drive.x64.exe"]
        lines = []
        self.assertEqual(setup.run(False, report=lines.append), setup.FAILED)
        self.assertTrue(any("0.10.0 is out of date" in line for line in lines))
        self.images.assert_not_called()
        self.assertEqual(setup.run(True), setup.GAME_OPEN)
        self.images.side_effect = [["explorer.exe"], ["beamng.drive.x64.exe"]]
        self.assertEqual(setup.run(True), setup.GAME_OPEN)
        self.assertEqual((self.target.read_bytes(), self.target.stat().st_mtime_ns), before)
        self.recorder()
        lines = []
        self.assertEqual(setup.run(False, report=lines.append), setup.MISSING)
        self.assertTrue(any("up to date" in line for line in lines))

    def test_nsis_identifies_a_running_game_and_leaves_the_mod_alone(self):
        self.images.return_value = ["beamng.drive.x64.exe"]
        lines = []
        self.assertEqual(setup.run(True, report=lines.append), 4)
        self.assertIn("Close BeamNG", lines[-1])
        self.assertFalse(self.mods.exists())
        self.assertFalse((self.default / "settings/rubinho/publish.json").exists())
        self.assertIn("StrCmp $0 4 game_open", Path("installer/setup.nsi").read_text())

    def test_process_names_on_windows_and_proton(self):
        with patch.object(native.game.subprocess, "check_output",
                          return_value=b'"BeamNG.drive.x64.exe","42","Console","1","1,222 K"\r\n'), \
             patch.object(native.game.subprocess, "CREATE_NO_WINDOW", 0, create=True), \
             patch.dict(os.environ, SystemRoot="C:/Windows"):
            self.assertEqual(native.game.windows_images(), ["beamng.drive.x64.exe"])
        pid = self.root / "42"
        pid.mkdir()
        (pid / "cmdline").write_bytes(b"S:\\steamapps\\common\\BeamNG.drive\\Bin64\\BeamNG.drive.x64.exe\0-arg\0")
        with patch.object(os, "getuid", return_value=pid.stat().st_uid, create=True):
            self.assertEqual(list(native.game.proton_images(self.root)), ["beamng.drive.x64.exe"])
            with patch.object(Path, "open", side_effect=PermissionError), self.assertRaises(PermissionError):
                list(native.game.proton_images(self.root))

    def test_steam_deck_proton_and_custom_library(self):
        default = self.root / ".local/share/Steam/steamapps/compatdata/284160"
        card = self.root / "Other Library/steamapps/compatdata/284160"
        tail = Path("pfx/drive_c/users/steamuser/AppData/Local/BeamNG/BeamNG.drive/current")
        self.assertIsNone(folders.proton(self.root))
        for path in (default, card):
            (path / tail).mkdir(parents=True)
        self.assertEqual(folders.proton(self.root), (default / tail).resolve())
        self.assertEqual(folders.proton(self.root, str(card)), (card / tail).resolve())
        with patch.object(folders.sys, "platform", "linux"):
            os.environ["STEAM_COMPAT_DATA_PATH"] = str(card)
            self.assertEqual(setup.run(True), setup.MISSING)
            native.verify(card / tail)
            self.assertFalse((default / tail / "mods").exists())
            self.assertFalse(self.mods.exists())
            target = card / tail / "mods" / native.NAME
            with ZipFile(target) as archive:
                files = {name: archive.read(name) for name in archive.namelist()}
            files[native.VERSION_FILE] = b"0.10.0\n"
            with ZipFile(target, "w") as archive:
                archive.comment = native.MARKER
                for name, content in files.items():
                    archive.writestr(name, content)
            before = target.read_bytes()
            self.images.side_effect = [["steam"], ["beamng.drive.x64.exe"]]
            self.assertEqual(setup.run(False), setup.FAILED)
            self.assertEqual(setup.run(True), setup.GAME_OPEN)
            self.assertEqual(target.read_bytes(), before)

    def test_default_and_custom_user_paths(self):
        self.assertEqual(folders.detect(self.root), self.default)
        custom = self.root / "My BeamNG Folder"
        (custom / "current").mkdir(parents=True)
        startup = self.game / "startup.ini"
        startup.write_text(f";UserPath = ignored\nUserPath = {custom}", encoding="utf-8")
        self.assertEqual(folders.detect(self.root), (custom / "current").resolve())
        startup.write_text("UserPath = ../other", encoding="utf-8")
        self.assertIsNone(folders.detect(self.root))
        (self.game.parent / "other" / "mods").mkdir(parents=True)
        self.assertEqual(folders.detect(self.root), (self.game.parent / "other").resolve())

    def test_launcher_log_and_saved_folder(self):
        custom = self.root / "Game data"
        (custom / "mods").mkdir(parents=True)
        log = self.default / "beamng-launcher.log"
        log.write_text(f"userpath = '{self.default}'\nuserpath = '{custom}'", encoding="utf-8")
        self.assertEqual(folders.detect(), custom)
        self.assertIsNone(folders.selected({"folder": str(custom / "mods")}))
        self.assertIsNone(folders.selected({"folder": str(self.root / "missing")}))
        setup.SETTINGS.write_text(json.dumps({"folder": str(self.default)}))
        self.assertEqual(setup.run(True), setup.MISSING)
        native.verify(self.default)
        self.assertFalse((custom / "mods" / native.NAME).exists())

    def test_missing_folder_does_not_create_one(self):
        (self.game / "startup.ini").write_text("UserPath = ../missing", encoding="utf-8")
        self.assertEqual(setup.run(True), setup.FAILED)
        self.assertFalse(self.mods.exists())
        self.assertFalse((self.game.parent / "missing").exists())

    def test_missing_saved_folder_does_not_change_the_default_installation(self):
        setup.SETTINGS.write_text(json.dumps({"folder": str(self.root / "offline volume/current")}))
        self.assertEqual(setup.run(True), setup.FAILED)
        self.assertFalse(self.mods.exists())
        self.assertEqual(setup.run(True, folder=self.default), setup.MISSING)

    def test_partial_settings_cannot_trigger_an_install_to_a_different_profile(self):
        setup.SETTINGS.write_text('{"folder":')
        lines = []
        self.assertEqual(setup.run(True, report=lines.append), setup.FAILED)
        self.assertIn("desktop.json", lines[-1])
        self.assertFalse(self.mods.exists())

    def test_map_install_rechecks_game_after_copy_and_never_replaces_a_competing_file(self):
        source = self.root / "Downloads" / interlagos.ARCHIVE
        self.course(source)
        target = self.mods / interlagos.ARCHIVE
        self.images.side_effect = [["steam"], ["beamng.drive.x64.exe"]]
        with self.assertRaises(native.game.GameOpenError):
            track.install(self.default, source, interlagos)
        self.assertFalse(target.exists())
        self.assertEqual(list(self.default.glob(".rubinho-map-*")), [])

        def concurrent_install():
            if self.images.call_count == 2:
                target.write_bytes(b"Another map")
            return ["steam"]

        self.images.reset_mock()
        self.images.side_effect = concurrent_install
        with self.assertRaises(FileExistsError):
            track.install(self.default, source, interlagos)
        self.assertEqual(self.images.call_count, 2)
        self.assertEqual(target.read_bytes(), b"Another map")

    def test_missing_map_still_installs_recorder_without_copying_any_map(self):
        self.assertEqual(setup.run(False), setup.FAILED)
        self.assertEqual(setup.run(True), setup.MISSING)
        self.assertEqual(setup.run(False), setup.MISSING)
        self.assertEqual(list(self.mods.iterdir()), [self.mods / native.NAME])
        native.verify(self.default)
        with ZipFile(self.mods / native.NAME) as mod:
            self.assertFalse(any(name.lower().endswith(".zip") for name in mod.namelist()))
            code = mod.read(native.FILES[0]).decode()
            spec = json.loads(code.split("[=[", 1)[1].split("]=]", 1)[0])
            self.assertEqual([(c["level"], c["layout"]) for c in spec["courses"]],
                             [(c.LEVEL, c.LAYOUT) for c in registry.COURSES])
            spec = spec["courses"][0]
            self.assertEqual(spec["level"], "gheo_interlagos")
            self.assertEqual(spec["reference"], "001-InterlagosGPTT/startNode/5")
            self.assertEqual((spec["halfWidth"], spec["radius"], len(spec["checkpoints"])), (17.5, 45, 11))

    def test_invalid_zip_and_other_mod_are_never_overwritten(self):
        self.mods.mkdir()
        target = self.mods / interlagos.ARCHIVE
        target.write_bytes(b"broken")
        other = self.mods / "other.zip"
        other.write_bytes(b"other version")
        self.assertEqual(setup.run(True), setup.INCOMPATIBLE)
        self.assertEqual(target.read_bytes(), b"broken")
        self.assertEqual(other.read_bytes(), b"other version")
        native.verify(self.default)

    def course(self, path, *, gate=5, surface=b"surface"):
        # A tiny fixture exercises the real ZIP, CRC and GP gate checks.
        reference = self.root / "fixture.json"
        data = json.loads(interlagos.REFERENCE.read_bytes())
        data["files"] = {"test": zlib.crc32(b"surface")}
        reference.write_text(json.dumps(data))
        self.enterContext(patch.object(interlagos, "REFERENCE", reference))
        self.enterContext(patch.object(interlagos, "SIGNATURES", {}))
        path.parent.mkdir(parents=True, exist_ok=True)
        with ZipFile(path, "w") as archive:
            archive.writestr(interlagos.BASE + "test", surface)
            roads = [dict(name=name, nodes=[[n, n, 0, 5]]) for n, name in enumerate(("aiRoad", "aiRoadTen"))]
            archive.writestr(interlagos.BASE + interlagos.ROADS, "\n".join(map(json.dumps, roads)))
            node = dict(oldId=5, pos=[-479.49047851562, -272.35830688477, 137.07734680176],
                        normal=[0.24682676589758, -0.96859176951995, 0.030108664114353])
            archive.writestr(interlagos.MISSION, json.dumps(dict(startNode=gate, pathnodes=[node])))

    def test_valid_hotfix_is_read_only_on_install_and_recheck(self):
        path = self.mods / "repo/Gheo_Interlagos_Hotfix2.zip"
        self.course(path)
        before = path.read_bytes(), path.stat().st_mtime_ns
        self.assertEqual(setup.run(True), 0)
        self.assertEqual(setup.run(False), 0)
        self.assertEqual(setup.run(True), 0)
        self.assertEqual(track.check(self.default), path)
        self.assertEqual(track.default_mod(), path)
        self.assertEqual(interlagos.load_track(path).road[0][0], 1)
        self.assertEqual((path.read_bytes(), path.stat().st_mtime_ns), before)
        self.assertFalse((self.mods / interlagos.ARCHIVE).exists())

    def test_changed_layout_or_gate_is_incompatible(self):
        path = self.mods / interlagos.ARCHIVE
        for changes in (dict(gate=6), dict(surface=b"modified")):
            with self.subTest(changes=changes):
                self.course(path, **changes)
                before = path.read_bytes()
                self.assertEqual(setup.run(True), setup.INCOMPATIBLE)
                self.assertEqual(path.read_bytes(), before)

    def test_disabled_or_multiple_releases(self):
        path = self.mods / interlagos.ARCHIVE
        self.course(path)
        database = self.mods / "db.json"
        database.write_text(json.dumps({"mods": {"map": {"fullpath": "/mods/" + path.name, "active": False}}}))
        with self.assertRaisesRegex(ValueError, "Enable"):
            track.check(self.default)
        extra = self.mods / "Gheo_Interlagos_2.zip"
        extra.write_bytes(path.read_bytes())
        self.assertEqual(track.check(self.default), extra)
        self.assertEqual(track.default_mod(), extra)
        database.write_text("{}")
        with self.assertRaisesRegex(ValueError, "Multiple"):
            track.check(self.default)
