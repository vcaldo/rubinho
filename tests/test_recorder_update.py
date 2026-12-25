"""Exercise release checks, integrity failures and the Windows exit handoff."""
import hashlib
import io
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from manager import recorder_update as updater


class UpdateTests(unittest.TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.payload = b"new recorder"
        self.release = dict(version="2.0.0", size=len(self.payload),
                            sha256=hashlib.sha256(self.payload).hexdigest(), signature="A"*512)

    def test_numeric_version_order_and_no_downgrades(self):
        self.assertGreater(updater.version("1.10.0"), updater.version("1.9.9"))
        for current in ("2.0.0", "2.0.1", "3.0.0"):
            with patch.object(updater, "urlopen", return_value=io.BytesIO(json.dumps(self.release).encode())), \
                    patch.object(updater, "authenticate") as check:
                self.assertIsNone(updater.latest(current))
                check.assert_called_once_with(self.release)

    def test_invalid_releases(self):
        for changes in (dict(version="1.02.3"), dict(size=True), dict(size=updater.LIMIT+1),
                        dict(sha256="../untrusted"), dict(signature="")):
            with self.assertRaises(ValueError):
                updater.authenticate(dict(self.release, **changes))

    @unittest.skipUnless(os.name == "nt", "Uses Windows signature verification")
    def test_untrusted_signature(self):
        with self.assertRaises(ValueError):
            updater.authenticate(self.release)

    def test_partial_and_corrupt_downloads_are_not_staged(self):
        for payload in (self.payload[:-1], self.payload + b"x", b"X"*len(self.payload)):
            with patch.object(updater, "urlopen", return_value=io.BytesIO(payload)):
                with self.assertRaises(ValueError):
                    updater.download(self.release, self.folder)
            self.assertFalse(list(self.folder.iterdir()))

    def test_previously_verified_download_is_rechecked(self):
        with patch.object(updater, "urlopen", return_value=io.BytesIO(self.payload)) as fetch:
            stage = updater.download(self.release, self.folder)
            self.assertEqual(updater.download(self.release, self.folder), stage)
            fetch.assert_called_once()
            stage.write_bytes(b"X"*len(self.payload))
            fetch.side_effect = TimeoutError
            with self.assertRaises(TimeoutError):
                updater.download(self.release, self.folder)

    @unittest.skipUnless(os.name == "nt", "Uses Windows file replacement")
    def test_exit_handoff_and_recheck(self):
        target = self.folder / updater.APP
        target.write_bytes(b"old recorder")
        stage = self.folder / "test.pending"
        with patch.object(sys, "frozen", True, create=True), patch.object(sys, "executable", str(target)), \
                patch.object(updater, "VERSION", "1.0.0"):
            stage.write_bytes(b"unexpected content")
            self.assertNotEqual(updater.apply_on_exit(stage, self.release).wait(15), 0)
            self.assertEqual(target.read_bytes(), b"old recorder")
            stage.write_bytes(self.payload)
            self.assertEqual(updater.apply_on_exit(stage, self.release).wait(15), 0)
            self.assertEqual(target.read_bytes(), self.payload)
            self.assertEqual(Path(str(target)+".previous").read_bytes(), b"old recorder")
