"""Exercise the Windows HTTPS fallback without publishing recordings."""
import gzip
import json
import ssl
import subprocess
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch
from urllib.error import URLError

from manager import lap_upload
from manager import recorder_https as https


class FallbackTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.object(https, "WINDOWS", True))
        self.enterContext(patch.dict(https.os.environ, SystemRoot="C:/Windows"))
        self.run = self.enterContext(patch.object(https.subprocess, "run"))
        self.error = ssl.SSLCertVerificationError("certificate has expired")
        self.args = SimpleNamespace(server=lap_upload.DEFAULT_SERVER, author="Jos\u00e9")
        self.file = Path("human_1_share.zip")

    def reply(self, body, code=200):
        def run(command, **kwargs):
            kwargs["stdout"].write(json.dumps(body).encode() + str(code).encode())
            return subprocess.CompletedProcess(command, 0)
        self.run.side_effect = run

    def send(self, error):
        with patch.object(lap_upload, "urlopen", side_effect=error):
            return lap_upload.send(self.file, self.args, raw=b"zip\x00\xff")

    def test_uploaded_bytes_and_driver(self):
        self.reply({"duplicate": False, "lap": {"id": 4}}, 201)
        with self.assertLogs("rubinho", level="INFO") as logs:
            self.assertTrue(self.send(URLError(self.error)))
        self.assertIn("HTTP 201", " ".join(logs.output))
        command = self.run.call_args.args[0]
        self.assertEqual(command[1], "--disable")
        self.assertNotIn("--insecure", command)
        self.assertNotIn("-k", command)
        self.assertIn("X-author: Jos%C3%A9", command)
        self.assertIn("Content-type: application/zip", command)
        self.assertIn("--data-binary", command)
        self.assertEqual(self.run.call_args.kwargs["input"], b"zip\x00\xff")

    def test_large_json_keeps_its_content_encoding(self):
        self.reply({"duplicate": False, "lap": {"id": 5}}, 201)
        raw = b"{}" + b" " * 500
        with patch.object(lap_upload, "MAX_SIZE", 100), patch.object(
                lap_upload, "urlopen", side_effect=URLError(self.error)):
            self.assertTrue(lap_upload.send(Path("human_2.json"), self.args, raw=raw))
        self.assertIn("Content-encoding: gzip", self.run.call_args.args[0])
        self.assertEqual(gzip.decompress(self.run.call_args.kwargs["input"]), raw)

    def test_no_retry_for_timeout_dns_or_other_host(self):
        for error in (TimeoutError(), URLError("unreachable"), ssl.SSLError("connection lost")):
            self.assertIsNone(self.send(error))
        self.args.server += ".example.org"
        self.assertIsNone(self.send(self.error))
        self.run.assert_not_called()

    def test_http_and_connection_failures(self):
        for code, expected in [(409, False), (429, None), (503, None)]:
            self.reply({}, code)
            self.assertIs(self.send(self.error), expected)
        for failure in (FileNotFoundError(), subprocess.TimeoutExpired("curl", 15)):
            self.run.side_effect = failure
            self.assertIsNone(self.send(self.error))
        self.run.side_effect = None
        self.run.return_value = subprocess.CompletedProcess([], 60, stderr=b"certificate failed")
        self.assertIsNone(self.send(self.error))

    def test_existing_lap_skips_post(self):
        self.reply({"lap": {"id": 3, "has_setup": 1}})
        with tempfile.TemporaryDirectory() as folder:
            file = Path(folder) / "lap_one.json"
            file.write_bytes(b"{}")
            with patch.object(lap_upload.recording, "validate", return_value=("a"*64,)), \
                    patch.object(lap_upload, "urlopen", side_effect=URLError(self.error)), \
                    patch.object(lap_upload, "send") as send:
                result = lap_upload.publish_one(file, self.args.server, "Alex")
                self.assertEqual(result, "skipped")
                send.assert_not_called()
        self.assertNotIn("--data-binary", self.run.call_args.args[0])

    def test_successful_opener_never_calls_curl(self):
        opener = Mock()
        self.assertIs(https.open_verified(opener, self.args.server, 5, 100), opener.return_value)
        self.run.assert_not_called()
