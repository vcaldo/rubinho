"""Exercise the desktop installer without touching the player's mods."""
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import track_install as setup


class SetupTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.base = self.root / "BeamNG"
        self.default = self.base / "BeamNG.drive" / "current"
        self.default.mkdir(parents=True)
        self.game = self.root / "Steam Library" / "BeamNG.drive"
        self.game.mkdir(parents=True)
        (self.base / "BeamNG.drive.ini").write_text(f"installPath = {self.game}", encoding="utf-8")

    def test_default_and_custom_user_paths(self):
        self.assertEqual(setup.detect(self.root), self.default)
        custom = self.root / "My BeamNG Folder"
        (custom / "current").mkdir(parents=True)
        startup = self.game / "startup.ini"
        startup.write_text(f";UserPath = ignored\nUserPath = {custom}", encoding="utf-8")
        self.assertEqual(setup.detect(self.root), (custom / "current").resolve())
        startup.write_text("UserPath = ../other", encoding="utf-8")
        self.assertIsNone(setup.detect(self.root))
        (self.game.parent / "other" / "mods").mkdir(parents=True)
        self.assertEqual(setup.detect(self.root), (self.game.parent / "other").resolve())

    def test_invalid_or_conflicting_file_is_never_overwritten(self):
        source = self.root / "broken.zip"
        source.write_bytes(b"broken")
        with self.assertRaises(ValueError):
            setup.install(self.default, source)
        target = self.default / "mods" / setup.NAME
        self.assertFalse(target.exists())
        target.write_bytes(b"other version")
        with self.assertRaises(ValueError):
            setup.install(self.default, source)
        self.assertEqual(target.read_bytes(), b"other version")

    def test_install_keeps_other_mods_and_checks_repeat(self):
        source = self.root / setup.NAME
        source.write_bytes(b"fixture")
        mods = self.default / "mods"
        mods.mkdir()
        (mods / "other.zip").write_bytes(b"unchanged")
        with patch.object(setup, "verify") as verify:
            setup.install(self.default, source)
            self.assertIn("Already installed", setup.install(self.default, source))
            self.assertEqual(verify.call_count, 2)
        self.assertEqual((mods / setup.NAME).read_bytes(), source.read_bytes())
        self.assertEqual((mods / "other.zip").read_bytes(), b"unchanged")
