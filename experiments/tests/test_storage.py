"""Retention checks protect old archives and distinguish copies from aliases."""
import contextlib
import io
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from experiments.racing_line import bundle, storage


class StorageTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        home = Path(temp.name).resolve()
        source = home/"input"
        source.mkdir()
        self.target = home/"other"
        self.origin = source/"exports"
        self.enterContext(contextlib.chdir(source))
        self.enterContext(contextlib.redirect_stdout(io.StringIO()))
        self.data = Path("test.json")
        self.data.write_bytes(b"{}")
        self.files = {self.data.name: self.data}
        for name in storage.ARCHIVES:
            bundle.write(self.origin/name, self.files, "Instructions\n")

    def test_hashes_and_copy(self):
        for name in storage.ARCHIVES:
            storage.match(self.origin/name, self.files)
        storage.check_copy(self.origin, self.target, True)
        storage.check_copy(self.origin, self.target)
        storage.check_copy(self.origin, self.target, True)
        self.data.write_bytes(b"changed")
        with self.assertRaises(ValueError):
            storage.match(self.origin/storage.ARCHIVES[0], self.files)
        path = self.target/storage.ARCHIVES[0]
        path.write_bytes(b"older results")
        with self.assertRaises(ValueError):
            storage.check_copy(self.origin, self.target, True)
        self.assertEqual(path.read_bytes(), b"older results")

    def test_same_file_and_inside_repository_do_not_count_as_copies(self):
        for where in (self.origin, self.origin/"inside", self.origin.parent/"other"):
            with self.assertRaises(ValueError):
                storage.check_copy(self.origin, where, True)
        self.target.mkdir()
        name = storage.ARCHIVES[0]
        try:
            os.link(self.origin/name, self.target/name)
        except OSError:
            self.skipTest("No hard link support in the temporary directory")
        with self.assertRaises(ValueError):
            storage.check_copy(self.origin, self.target, True)

    def test_ignored_tracked_files_are_detected(self):
        with patch.object(storage, "git_paths", return_value=[Path("experiments/example/file.json")]):
            with self.assertRaisesRegex(ValueError, "already tracked"):
                storage.policy()
        with patch.object(storage, "git_paths", side_effect=[[], [Path("raw.beamlap")]]):
            with self.assertRaisesRegex(ValueError, "local-only"):
                storage.policy()

    def test_raw_copy_match_requires_identical_content(self):
        import zipfile
        z = Path("series/evidence/id.zip")
        z.parent.mkdir(parents=True)
        f = Path("series/raw/id/time.json")
        f.parent.mkdir(parents=True)
        f.write_bytes(b"{}")
        with zipfile.ZipFile(z, "x") as archive:
            archive.write(f, "time.json")
        self.assertEqual(storage.originals({"key":z}), (1,1,0))
        f.write_bytes(b"changed")
        with self.assertRaises(ValueError):
            storage.originals({"key":z})
