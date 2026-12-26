"""Exercise finish photos without a game, a graphics library or a public upload."""
import json
import struct
import tempfile
import threading
import time
import unittest
import zlib
from concurrent.futures import ThreadPoolExecutor
from functools import partial
from pathlib import Path
from unittest.mock import Mock, patch
from urllib.error import HTTPError
from urllib.request import urlopen

from bench import ai as ai_lap
from beamng import lap_photo
import record_lap
from dashboard.__main__ import ThreadingHTTPServer, handler
from tracks.interlagos import Track
from test_live import wire
from shared import photos


def png(pixel=0, width=1, alpha=False, height=1):
    def chunk(name, data):
        return struct.pack(">I", len(data)) + name + data + struct.pack(">I", zlib.crc32(name + data))

    header = struct.pack(">IIBBBBB", width, height, 8, 6 if alpha else 2, 0, 0, 0)
    row = bytes([1]) + (bytes([pixel, 0, 0, 9] if alpha else [pixel, 0, 0]) * width)
    return photos.SIGNATURE + chunk(b"IHDR", header) + chunk(b"IDAT", zlib.compress(row * height)) + photos.END


class PhotoTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()

    def test_external_render_alpha_is_not_browser_transparency(self):
        image = photos.opaque(png(12, 4, alpha=True))
        self.assertEqual(photos.decode(image), photos.decode(png(12, 4)))

    def test_proton_mcp_render_uses_selected_inbox_and_spa_gate(self):
        from tracks import spa
        folder = self.root / "screenshots" / "rubinho"
        folder.mkdir(parents=True)
        path = folder / "rubinho_steam.png"
        path.write_bytes(png(6))
        with patch.object(lap_photo.uuid, "uuid4", return_value=Mock(hex="steam")), \
                patch.object(ai_lap.McpClient, "lua", return_value=str(lap_photo.PROTON_USER)) as lua:
            self.assertEqual(lap_photo.take(12345, 99, time.monotonic(), spa.GP_GATE, self.root),
                             ("external", png(6)))
            self.assertIn(str(spa.GP_GATE["x"]), lua.call_args.args[0])
            self.assertFalse(path.exists())
            lua.return_value = "unavailable"
            with self.assertRaises(ValueError):
                lap_photo.capture(12345, 99, spa.GP_GATE, self.root)

    def test_partial_file_and_driver_fallback_are_scoped_to_one_request(self):
        folder = self.root / "screenshots" / "rubinho"
        folder.mkdir(parents=True)
        other = folder / "rubinho_earlier.png"
        other.write_bytes(png())
        for view, suffix in (("current", "_current"), ("external", "")):
            path = folder / ("rubinho_test" + suffix + ".png")
            path.write_bytes(png(3)[:-1])
            with patch.object(lap_photo.uuid, "uuid4", return_value=Mock(hex="test")), \
                    patch.object(ai_lap.McpClient, "lua", return_value=str(self.root)) as lua, \
                    patch.object(time, "sleep", side_effect=lambda _: path.write_bytes(png(3))):
                self.assertEqual(lap_photo.capture(12345, 99), (view, png(3)))
            self.assertIn("veh:getID() ~= 99", lua.call_args.args[0])
            self.assertFalse(path.exists())
            self.assertEqual(other.read_bytes(), png())

    def test_udp_keeps_running_during_capture_and_discard_does_not_queue(self):
        started, release = threading.Event(), threading.Event()
        shots = []

        def capture(port, vehicle):
            shots.append((port, vehicle))
            started.set()
            if not release.wait(3):
                raise TimeoutError
            return "external", png(len(shots))

        def packets():
            yield b"bad", None
            yield wire(150), None  # jumping to point 0 discards the partial lap
            for index in range(650):
                if index == 340:
                    self.assertTrue(started.wait(2))
                    self.assertTrue((self.root / "lap_one.json").is_file())
                    self.assertFalse(outbox.enqueue.called)
                    release.set()
                yield wire(index), None
            raise KeyboardInterrupt

        sock, outbox = Mock(), Mock()
        sock.recvfrom.side_effect = packets()
        with patch.object(lap_photo, "capture", side_effect=capture), \
                patch.object(time, "perf_counter", side_effect=[i / 10 for i in range(651)]), \
                patch.object(time, "strftime", return_value="lap_one.json"), \
                ThreadPoolExecutor(max_workers=1) as worker:
            photo = partial(worker.submit, lap_photo.finish, 12345, 99)
            record_lap.capture(sock, record_lap.LapRecorder(), self.root, None, outbox=outbox, photo=photo)
        self.assertEqual(shots, [(12345, 99)] * 2)
        files = [self.root / name for name in ("lap_one.json", "lap_one_1.json")]
        self.assertEqual([call.args[0] for call in outbox.enqueue.call_args_list], files)
        for i, file in enumerate(files):
            self.assertEqual(lap_photo.read(file)[1], png(i + 1))
            self.assertAlmostEqual(json.loads(file.read_bytes())["info"]["time_s"], 30.035, places=2)

    def test_failure_and_expired_capture_keep_lap_and_queue(self):
        file = self.root / "lap_a.json"
        file.write_bytes(b"original")
        queue = Mock()
        with patch.object(lap_photo, "capture", side_effect=ai_lap.McpError("offline")) as shot:
            for age in (0, 10):
                lap_photo.finish(123, 99, file, time.monotonic() - age, queue)
                self.assertEqual(file.read_bytes(), b"original")
                self.assertEqual(lap_photo.read(file)[0]["view"], "failed")
            shot.assert_called_once()
            self.assertEqual(queue.enqueue.call_count, 2)

    def test_local_view_only_serves_valid_bound_photos(self):
        folder = self.root / "laps"
        folder.mkdir()
        file = folder / "lap_a.json"
        data = dict(info=dict(time_s=1, top_speed_kmh=18, distance_m=5),
                    path=[dict(x=0, y=0, z=0, t=0, v=5), dict(x=3, y=4, z=0, t=1, v=5)])
        file.write_text(json.dumps(data))
        lap_photo.save(file, ("current", png()))
        server = self.enterContext(ThreadingHTTPServer(("127.0.0.1", 0), handler(Track([]), self.root)))
        threading.Thread(target=server.serve_forever, args=(.02,), daemon=True).start()
        self.addCleanup(server.shutdown)
        url = f"http://127.0.0.1:{server.server_port}/api/"
        query = "?id=laps/lap_a.json"
        with urlopen(url + "lap" + query) as response:
            self.assertEqual(json.load(response)["photo"], dict(view="current", upload="local"))
        with urlopen(url + "photo" + query) as response:
            self.assertEqual(response.headers.get_content_type(), "image/png")
            self.assertEqual(response.read(), png())
        file.write_text(json.dumps(data, indent=2))
        for bad in (query, "?id=../lap_a.json", "?id=laps/lap_a.photo.png"):
            with self.assertRaises(HTTPError) as caught:
                urlopen(url + "photo" + bad)
            self.assertEqual(caught.exception.code, 404)
            caught.exception.close()
