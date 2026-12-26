"""Exercise upgrades, storage failures and privacy without using a real user profile."""
import ctypes
import json
import os
import shutil
import stat
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from installer import setup
from manager import lap_upload, library, migration
from manager.preferences import Preferences
from shared import storage


class Locations(unittest.TestCase):
    def setUp(self):
        self.home = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()

    def test_windows_local_data_and_redirected_desktops(self):
        env = {"LOCALAPPDATA": str(self.home / "Local"), "OneDrive": str(self.home / "Cloud")}
        paths = storage.paths(self.home, env, windows=True)
        for folder in (paths.config, paths.state, paths.data, paths.cache):
            self.assertEqual(folder.parent, self.home / "Local/Rubinho")
        self.assertEqual(paths.recordings, paths.data / "recordings")
        self.assertEqual(paths.log, paths.state / "logs/recorder.log")
        redirected = self.home / "Cloud/Área de Trabalho"
        with patch.object(storage, "windows_desktop", return_value=redirected):
            folders = storage.old_libraries(paths, env, windows=True)
        self.assertIn(redirected / "rubinho-laps", folders)
        self.assertIn(self.home / "Desktop/rubinho-laps", folders)
        self.assertIn(self.home / "Cloud/Desktop/rubinho-laps", folders)
        self.assertFalse(any(self.home.iterdir()))

    def test_linux_xdg_variables_and_user_dirs(self):
        env = {f"XDG_{key}_HOME": str(self.home / key) for key in ("DATA", "CONFIG", "STATE", "CACHE")}
        env["LOCALAPPDATA"] = str(self.home / "wrong")
        paths = storage.paths(self.home, env, windows=False)
        self.assertEqual((paths.data, paths.config, paths.state, paths.cache),
                         tuple(self.home / key / "rubinho" for key in ("DATA", "CONFIG", "STATE", "CACHE")))
        paths.config.parent.mkdir()
        (paths.config.parent / "user-dirs.dirs").write_text('XDG_DESKTOP_DIR="$HOME/Büro"\n', encoding="utf-8")
        self.assertIn(self.home / "Büro/rubinho-laps", storage.old_libraries(paths, env, windows=False))
        self.assertFalse(paths.data.exists())

    def test_default_and_relative_xdg_values(self):
        for env in ({}, {"XDG_DATA_HOME": ".", "XDG_STATE_HOME": "relative", "XDG_CACHE_HOME": ""}):
            paths = storage.paths(self.home, env, windows=False)
            self.assertEqual(paths.data, self.home / ".local/share/rubinho")
            self.assertEqual(paths.config, self.home / ".config/rubinho")
            self.assertEqual(paths.state, self.home / ".local/state/rubinho")
            self.assertEqual(paths.cache, self.home / ".cache/rubinho")

    def test_read_only_setup_and_cli_fallback_before_migration(self):
        paths = storage.paths(self.home, {})
        paths.legacy.mkdir()
        desktop = dict(author="Ana", upload=False, folder=str(self.home))
        (paths.legacy / "desktop.json").write_text(json.dumps(desktop))
        (paths.legacy / "sharing.json").write_text('{"author":"Jo","auto_upload":false}')
        with patch.object(storage, "USER", paths), patch.object(setup, "SETTINGS", paths.config / "desktop.json"), \
                patch.object(lap_upload, "CONFIG", paths.config / "sharing.json"):
            self.assertEqual(setup.preferences(), desktop)
            args = SimpleNamespace(server=None, author=None, auto_upload=None, configure=False,
                                   upload=None, upload_dir=None)
            self.assertFalse(lap_upload.configure(args))
            self.assertEqual(args.author, "Jo")
            self.assertFalse(paths.config.exists())
            self.assertFalse(paths.data.exists())


class Upgrade(unittest.TestCase):
    def setUp(self):
        self.home = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.paths = storage.paths(self.home, {})
        self.old = self.home / "Desktop/rubinho-laps"
        self.new = self.paths.recordings
        self.old.mkdir(parents=True)
        self.paths.legacy.mkdir()
        self.settings = {"author": "André", "authors": ["André", "Zoe"], "upload": False,
                         "course": ["gheo_spa_2026", "gp"], "folder": str(self.home / "My game"),
                         "other": {"keep": True}}
        self.arguments = SimpleNamespace(author=self.settings["author"], server=lap_upload.DEFAULT_SERVER,
                                         dir=self.old)

    def upgrade(self, *others):
        return migration.migrate(self.paths, libraries=(self.old, *others))

    def legacy_files(self):
        for name in ("desktop.json", "sharing.json"):
            (self.paths.legacy / name).write_text(json.dumps(self.settings), encoding="utf-8")
        (self.paths.legacy / "recorder.log").write_text("Historic log")
        for suffix in (".json", "_share.zip", ".photo", ".photo.png"):
            file = self.old / ("human_test" + suffix)
            file.write_bytes(os.urandom(256))
            os.utime(file, (1652048712, 1652048712))
        box = lap_upload.Outbox(self.arguments, prefix="human_")
        file = self.old / "human_test_share.zip"
        self.assertTrue(box.enqueue(file))
        return (box.pending / file.name).relative_to(self.old)

    def test_clean_first_launch_has_no_implicit_consent(self):
        self.assertFalse(self.upgrade().copied)
        self.assertFalse(Preferences(self.paths).upload)
        self.assertFalse(self.new.exists())
        self.assertFalse(self.paths.config.exists())

    def test_copy_and_verify_metadata_relaunch_never_revives_pending_files(self):
        marker = self.legacy_files()
        original = {p: (p.read_bytes(), p.stat().st_mtime_ns)
                    for p in self.home.rglob("*") if p.is_file()}
        self.assertEqual(self.upgrade().copied, 7)
        for source, expected in original.items():
            if source.name == "recorder.log":
                self.assertFalse(self.paths.log.exists())
                continue
            target = (self.new / source.relative_to(self.old) if source.is_relative_to(self.old)
                      else self.paths.config / source.name)
            self.assertEqual((target.read_bytes(), target.stat().st_mtime_ns), expected)
        names = list(lap_upload.pending_drivers(self.new, self.arguments.server))
        self.assertEqual(names, [self.settings["author"]])
        pref = Preferences(self.paths)
        self.assertEqual(pref.original, self.settings)
        self.assertEqual(pref.course.LEVEL, "gheo_spa_2026")
        pref.save(upload=True)
        self.assertEqual(Preferences(self.paths).original["other"], {"keep": True})
        (self.new / marker).unlink()
        (self.new / "human_test.photo").write_text("uploaded")
        self.assertEqual(self.upgrade().copied, 0)
        self.assertFalse((self.new / marker).exists())
        self.assertEqual((self.new / "human_test.photo").read_text(), "uploaded")
        self.assertTrue(Preferences(self.paths).upload)
        for source, expected in original.items():
            self.assertEqual((source.read_bytes(), source.stat().st_mtime_ns), expected)
        (self.old / "human_late.json").write_text("later")
        self.assertEqual(self.upgrade().copied, 1)
        self.assertEqual((self.new / "human_late.json").read_text(), "later")

    def test_new_preferences_win_over_stale_ones(self):
        self.legacy_files()
        self.paths.config.mkdir(parents=True)
        (self.paths.config / "desktop.json").write_text('{"author":"Recent","upload":false}')
        self.assertEqual(self.upgrade().kept, ("desktop.json",))
        self.assertEqual(Preferences(self.paths).author, "Recent")
        self.assertFalse(Preferences(self.paths).upload)

    def test_different_file_with_same_size_blocks_queue_until_resolved(self):
        marker = self.legacy_files()
        self.new.mkdir(parents=True)
        conflict = self.new / "human_test_share.zip"
        conflict.write_bytes(b"X" * 256)
        with self.assertRaisesRegex(migration.MigrationError, "Two different"):
            self.upgrade()
        self.assertEqual(conflict.read_bytes(), b"X" * 256)
        self.assertFalse((self.new / marker).exists())
        self.assertFalse((self.new / "human_test.json").exists())
        conflict.rename(self.home / "retained.zip")
        shutil.copy2(self.old / "human_test.json", self.new)
        self.assertTrue(self.upgrade().matched)
        self.assertEqual(conflict.read_bytes(), (self.old / conflict.name).read_bytes())
        self.assertTrue((self.new / marker).is_file())

    def test_partial_stage_never_becomes_a_lap(self):
        file = self.old / "human_1.json"
        file.write_text("valid original")
        def truncate(source, target):
            target.write_bytes(source.read_bytes()[:3])
        with patch.object(shutil, "copy2", truncate), self.assertRaisesRegex(migration.MigrationError, "verify"):
            self.upgrade()
        self.assertFalse((self.new / file.name).exists())
        self.assertEqual(file.read_text(), "valid original")
        self.assertEqual(self.upgrade().copied, 1)

    def test_permission_error_then_retry_and_partial_destination_conflict(self):
        file = self.old / "human_1.json"
        file.write_bytes(b"lap data")
        with patch.object(shutil, "copy2", side_effect=PermissionError), \
                self.assertRaisesRegex(migration.MigrationError, "access"):
            self.upgrade()
        self.assertFalse((self.new / file.name).exists())
        (self.new / file.name).write_bytes(b"la")
        with self.assertRaisesRegex(migration.MigrationError, "different"):
            self.upgrade()
        self.assertEqual((self.new / file.name).read_bytes(), b"la")
        self.assertEqual(file.read_bytes(), b"lap data")

    @unittest.skipIf(os.name == "nt" or getattr(os, "geteuid", lambda: 0)() == 0, "Needs unprivileged POSIX")
    def test_real_read_only_home(self):
        (self.old / "human_1.json").write_bytes(b"data")
        self.paths.data.mkdir(parents=True)
        self.paths.data.chmod(stat.S_IRUSR | stat.S_IXUSR)
        try:
            with self.assertRaisesRegex(migration.MigrationError, "access"):
                self.upgrade()
        finally:
            self.paths.data.chmod(stat.S_IRWXU)
        self.assertEqual(self.upgrade().copied, 1)

    @unittest.skipUnless(os.name == "nt", "Needs Windows file sharing locks")
    def test_windows_file_in_use_can_be_migrated_after_unlock(self):
        from ctypes import wintypes
        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel.CreateFileW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, wintypes.LPVOID,
                                       wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE]
        kernel.CreateFileW.restype = wintypes.HANDLE
        kernel.CloseHandle.argtypes = [wintypes.HANDLE]
        original = self.old / "human_test.json"
        original.write_bytes(b"recording")
        # GENERIC_READ, exclusive share mode and OPEN_EXISTING.
        handle = kernel.CreateFileW(str(original), 0x80000000, 0, None, 3, 0, None)
        self.assertNotEqual(handle, wintypes.HANDLE(-1).value)
        try:
            with self.assertRaisesRegex(migration.MigrationError, "access"):
                self.upgrade()
            self.assertFalse((self.new / original.name).exists())
        finally:
            kernel.CloseHandle(handle)
        self.assertEqual(self.upgrade().copied, 1)
        self.assertEqual((self.new / original.name).read_bytes(), original.read_bytes())

    def test_interruption_after_marker_copy_is_idempotent(self):
        marker = self.legacy_files()
        with patch.object(migration, "atomic", side_effect=PermissionError), self.assertRaises(migration.MigrationError):
            self.upgrade()
        self.assertTrue((self.new / marker).is_file())
        self.assertEqual(self.upgrade().copied, 0)
        (self.new / marker).unlink()
        self.assertEqual(self.upgrade().copied, 0)
        self.assertFalse((self.new / marker).exists())

    def test_missing_queued_original_cannot_publish_an_unrelated_local_lap(self):
        marker = self.legacy_files()
        (self.old / marker.name).unlink()
        self.new.mkdir(parents=True)
        (self.new / marker.name).write_text("different lap")
        with self.assertRaisesRegex(migration.MigrationError, "Restore"):
            self.upgrade()
        self.assertFalse((self.new / marker).exists())

    def test_two_redirected_libraries_share_one_delivery(self):
        marker = self.legacy_files()
        (self.old / "human_test.photo").write_text('{"lap":"same","upload":"pending"}')
        cloud = self.home / "OneDrive/Desktop/rubinho-laps"
        shutil.copytree(self.old, cloud)
        self.upgrade()
        (self.new / marker).unlink()
        (self.new / "human_test.photo").write_text('{"lap":"same","upload":"uploaded"}')
        self.upgrade(cloud)
        self.assertFalse((self.new / marker).exists())
        self.assertEqual(json.loads((self.new / "human_test.photo").read_bytes())["upload"], "uploaded")

    def test_queue_metadata_is_preserved_without_becoming_a_delivery(self):
        marker = self.legacy_files()
        note = marker.with_name("desktop.ini")
        (self.old / note).write_text("folder view")
        self.upgrade()
        self.assertEqual((self.new / note).read_text(), "folder view")
        self.assertEqual(len(list(lap_upload.pending_items(self.new, self.arguments.server))), 1)

    def test_partial_marker_and_unknown_destination_are_held_for_review(self):
        marker = self.legacy_files()
        self.upgrade()
        imported = self.new / marker
        other = library.scan(self.new, None, [], server="https://other.invalid")
        self.assertEqual(other.unrecognized, (imported,))
        self.assertFalse(other.queue)
        broken = imported.with_name("human_broken.json")
        broken.write_bytes(b"\xff")
        status = library.scan(self.new, None, [])
        self.assertEqual(status.unrecognized, (broken,))
        self.assertEqual(status.queue, ((imported, self.arguments.author),))
        self.assertTrue(broken.exists())

    def test_nested_data_home_does_not_copy_the_library_into_itself(self):
        paths = storage.paths(self.home, {"XDG_DATA_HOME": str(self.old)}, windows=False)
        with self.assertRaisesRegex(migration.MigrationError, "outside"):
            migration.migrate(paths, libraries=(self.old,))
        self.assertFalse(paths.data.exists())

    def test_links_are_not_copied(self):
        private = self.home / "private.txt"
        private.write_text("unrelated")
        try:
            (self.old / "human_1.json").symlink_to(private)
        except OSError:
            self.skipTest("Links unavailable")
        with self.assertRaises(migration.MigrationError):
            self.upgrade()
        self.assertFalse(self.new.exists())

    def test_unreadable_preferences_survive(self):
        old = self.paths.legacy / "desktop.json"
        old.write_bytes(b'{"upload":')
        with self.assertRaisesRegex(migration.MigrationError, "desktop.json"):
            self.upgrade()
        self.assertEqual(old.read_bytes(), b'{"upload":')
        self.assertFalse((self.paths.config / old.name).exists())


class LogTests(unittest.TestCase):
    def test_log_rotates_and_omits_personal_paths_and_tokens(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        lap = root / "human_lap.json"
        lap.write_bytes(b"keep")
        log = root / "logs/recorder.log"
        with patch.object(lap_upload, "LOG_SIZE", 240):
            handler = lap_upload.start_log(log)
        self.addCleanup(handler.close)
        self.addCleanup(lap_upload.LOG.removeHandler, handler)
        for i in range(25):
            lap_upload.LOG.info("%d %s https://example.invalid/?access=secret token=secret", i, Path.home())
        self.assertEqual(len(list(log.parent.iterdir())), 4)
        for path in log.parent.iterdir():
            self.assertLessEqual(path.stat().st_size, 240)
            content = path.read_text(encoding="utf-8")
            self.assertNotIn("secret", content)
            self.assertNotIn(str(Path.home()), content)
        with patch.object(handler, "shouldRollover", side_effect=PermissionError):
            lap_upload.LOG.warning("Cannot rotate")
        self.assertTrue(handler.failed)
        self.assertEqual(lap.read_bytes(), b"keep")
