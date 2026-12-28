"""Exercise the public archive and the standard-library recorder client offline."""
import argparse
import gzip
import hashlib
import io
import json
import os
import tempfile
import threading
import time
import unittest
import zipfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import Mock, patch
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from beamng import lab, lap_photo
from manager import lap_upload
from manager import library, migration, native_laps, transfers
from manager import recorder_update
from manager import app as rubinho_recorder
from shared import storage
from test_photo import png
from web import server


class SharingTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        # Separate HTTP fixtures should not consume each other's per-minute upload budget.
        self.enterContext(patch.object(server, "rates", {}))
        self.enterContext(patch.object(server, "DB", self.root / "archive.db"))
        self.enterContext(patch.object(server, "RESERVE", 0))
        self.enterContext(patch.object(storage, "USER", storage.paths(self.root, {})))
        self.enterContext(patch.object(lap_upload, "CONFIG", self.root / "settings.json"))
        server.initialize()
        http = server.ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
        self.addCleanup(http.server_close)
        threading.Thread(target=http.serve_forever, args=(.02,), daemon=True).start()
        self.addCleanup(http.shutdown)
        self.url = f"http://127.0.0.1:{http.server_port}"
        self.parser = argparse.ArgumentParser()
        lap_upload.options(self.parser)
        self.parser.set_defaults(dir=self.root)
        self.args = self.parser.parse_args(["--server", self.url, "--author", "Jos\u00e9", "--auto-upload"])
        self.file = self.root / "lap_test.json"
        self.data = dict(info=dict(time_s=1, distance_m=5, top_speed_kmh=18, points=2),
                         path=[dict(x=0, y=0, z=0, v=5, t=0, dir=dict(x=1, y=0, z=0),
                                    up=dict(x=0, y=0, z=1)), dict(x=3, y=4, z=0, v=5, t=1)])
        self.file.write_bytes(json.dumps(self.data, indent=2).encode())

    def get(self, path=""):
        with urlopen(self.url + "/api/laps" + path) as response:
            return response.read()

    def test_public_pages_share_navigation_and_recorder(self):
        windows = self.root / "Rubinho-Setup.exe"
        windows.write_bytes(b"fixture")
        self.enterContext(patch.object(server, "INSTALLER", windows))
        for path in ("/", "/leaderboard", "/laps/12", "/analyze?ids=12,11"):
            with self.subTest(path=path), urlopen(self.url + path) as response:
                page = response.read().decode()
                for name in ("library", "ranking", "recorder", "downloads"):
                    self.assertEqual(page.count(f'id="{name}"'), 1)
                self.assertIn('src="/site.js"', page)
                self.assertIn('href="/downloads/Rubinho-Setup.exe"', page)
                self.assertIn(f'id="download-title">Rubinho Installer {recorder_update.VERSION}</h2>', page)
                self.assertNotIn(server.release.LINUX_ARCHIVE, page)
                self.assertNotIn(server.release.WINDOWS_PORTABLE, page)
                self.assertIn("<strong>Install Mod</strong>", page)
                self.assertEqual('id="map"' in page, path.startswith("/analyze"))
                self.assertNotIn('id="target"', page)
                self.assertNotIn('id="showPhotos"', page)
                self.assertNotIn('id="lapPhotos"', page)
        for path, mime in (("/site.js", "text/javascript"), ("/mark.svg", "image/svg+xml"),
                           ("/style.css", "text/css"), ("/analyze.css", "text/css")):
            with urlopen(self.url + path) as response:
                self.assertEqual(response.headers.get_content_type(), mime)

    def test_public_lap_rows_do_not_request_finish_photos(self):
        for path in ("/", "/leaderboard"):
            with urlopen(self.url + path) as response:
                self.assertIn(b'src="/app.js"', response.read())
        with urlopen(self.url + "/app.js") as response:
            script = response.read()
            self.assertNotIn(b"/photo", script)
            self.assertNotIn(b"has_photo", script)

    def test_round_trip_and_duplicate(self):
        original = self.file.read_bytes()
        self.assertTrue(lap_upload.send(self.file, self.args))
        self.args.author = "Someone else"
        self.file.write_bytes(json.dumps(self.data, sort_keys=True).encode())
        self.assertTrue(lap_upload.send(self.file, self.args))
        self.assertEqual(json.loads(self.get())["total"], 1)
        self.assertEqual(json.loads(self.get("/1"))["author"], "Jos\u00e9")
        self.assertEqual(self.get("/1/download"), original)
        self.assertIsNone(json.loads(self.get("/1"))["photo"])

    def test_long_json_only_lap_keeps_its_photo_and_retries_once(self):
        source, _, shot = self.native_attachments()
        source.with_suffix(".setup").unlink()
        data = json.loads(source.read_bytes())
        data["configuration"] = "Long recording " * 400
        source.write_text(json.dumps(data))
        queue = lap_upload.Outbox(self.args, prefix="human_")
        status = native_laps.import_one(self.root, source, self.root, "", lambda _: queue)
        self.assertIn("No setup", status)
        marker, = queue.pending.iterdir()
        file = self.root / marker.name
        original = file.read_bytes()
        self.enterContext(patch.object(lap_upload, "MAX_SIZE", 1024))
        self.enterContext(patch.object(server, "MAX_SIZE", 1024))
        self.assertGreater(len(original), server.MAX_SIZE)
        self.assertEqual(library.describe(file, self.url).image, shot.read_bytes())

        def drop_reply(request, **kwargs):
            if isinstance(request, Request) and request.data:
                self.assertEqual(request.get_header("Content-encoding"), "gzip")
                self.assertLessEqual(len(request.data), server.MAX_SIZE)
                self.assertEqual(gzip.decompress(request.data), original)
                with urlopen(request, **kwargs) as response:
                    self.assertEqual(response.status, 201)
                raise TimeoutError
            return urlopen(request, **kwargs)

        args = file, self.url, self.args.author
        with patch.object(lap_upload, "urlopen", side_effect=drop_reply):
            self.assertEqual(lap_upload.checked_upload(*args, queued=True), ("retry", None))
        self.assertTrue(marker.exists())
        self.assertEqual(json.loads(self.get("/1"))["photo"], "pending")
        self.assertEqual(lap_upload.checked_upload(*args, queued=True), ("uploaded", 1))
        self.assertFalse(marker.exists())
        self.assertEqual(lap_upload.checked_upload(*args), ("skipped", 1))
        self.assertEqual(json.loads(self.get())["total"], 1)
        self.assertEqual(self.get("/1/download"), original)
        self.assertEqual(self.get("/1/photo"), shot.read_bytes())
        self.assertEqual(library.describe(file, self.url).published, 1)
        self.assertFalse(json.loads(self.get("/1"))["has_setup"])

    def test_gzip_requires_a_single_bounded_json_recording(self):
        raw = self.file.read_bytes()
        self.enterContext(patch.object(server.packages, "MAX_LAP", len(raw)))
        body = gzip.compress(raw)
        for encoded, content, status in (
                (body[:-1], "application/json", 400),
                (b"bad", "application/json", 400),
                (body + gzip.compress(b""), "application/json", 400),
                (gzip.compress(raw + b" "), "application/json", 413),
                (body, "application/zip", 415)):
            with self.subTest(status=status), self.assertRaises(HTTPError) as caught:
                urlopen(Request(self.url + "/api/laps", data=encoded, headers={
                    "Content-Type": content, "Content-Encoding": "gzip", "X-Author": "Driver"}))
            self.assertEqual(caught.exception.code, status)
            caught.exception.close()
        self.assertEqual(json.loads(self.get())["total"], 0)
        limit = len(raw) - 1
        with patch.object(lap_upload, "MAX_SIZE", limit), patch.object(server, "MAX_SIZE", limit):
            self.assertTrue(lap_upload.send(self.file, self.args))
        self.assertEqual(self.get("/1/download"), raw)

    def test_photo_retries_independently_of_original_json(self):
        lap_photo.save(self.file, ("external", png()))
        queue = lap_upload.Outbox(self.args)
        queue.enqueue(self.file)
        with patch.object(lap_upload, "urlopen", side_effect=[unittest.mock.DEFAULT, TimeoutError()],
                          wraps=urlopen):
            queue.drain()
        self.assertEqual(json.loads(self.get("/1"))["photo"], "pending")
        self.assertEqual(self.get("/1/download"), self.file.read_bytes())
        self.assertEqual(lap_photo.read(self.file)[0]["upload"], "pending")
        self.assertTrue((queue.pending / self.file.name).is_file())
        lap_upload.Outbox(self.args).drain()
        self.assertEqual(self.get("/1/photo"), png())
        self.assertEqual(lap_photo.read(self.file)[0]["upload"], "uploaded")
        self.assertEqual(json.loads(self.get("/1"))["photo"], "external")
        self.assertEqual(json.loads(self.get())["total"], 1)
        self.assertFalse(list(queue.pending.iterdir()))
        self.assertTrue(lap_upload.send(self.file, self.args))

    def test_finish_photo_can_follow_the_lap_reply_immediately(self):
        lap_photo.save(self.file, ("external", png()))
        finished = threading.Event()
        reply = server.Handler.reply

        def delayed_return(handler, status, *args, **kwargs):
            reply(handler, status, *args, **kwargs)
            if status == 201:
                # The client can read the reply before the first handler returns.
                finished.wait(5)

        try:
            with patch.object(server.Handler, "reply", delayed_return):
                self.assertTrue(lap_upload.send(self.file, self.args))
        finally:
            finished.set()
        self.assertEqual(self.get("/1/photo"), png())

    def test_photo_cannot_be_substituted_and_png_is_bounded(self):
        self.args.author = "Driver"
        lap_photo.save(self.file, ("external", png()))
        self.assertTrue(lap_upload.send(self.file, self.args))
        for body, author, status in [(png(1), "Driver", 409), (png(), "Other", 409),
                                     (png()[:-1], "Driver", 400), (png(width=3000), "Driver", 400),
                                     (png() + b"bad", "Driver", 400), (b"<svg/>", "Driver", 400)]:
            with self.assertRaises(HTTPError) as caught:
                urlopen(Request(self.url + "/api/laps/1/photo", data=body,
                                headers={"Content-Type": "image/png", "X-Author": author}))
            self.assertEqual(caught.exception.code, status)
            caught.exception.close()
        self.assertEqual(self.get("/1/photo"), png())

    def test_corrupt_local_photo_does_not_prevent_publication(self):
        lap_photo.save(self.file, ("external", png()))
        self.file.with_suffix(".photo.png").write_bytes(png(3))
        self.assertTrue(lap_upload.send(self.file, self.args))
        self.assertEqual(self.get("/1/download"), self.file.read_bytes())
        self.assertEqual(json.loads(self.get("/1"))["photo"], "failed")
        with self.assertRaises(HTTPError) as caught:
            self.get("/1/photo")
        self.assertEqual(caught.exception.code, 404)
        caught.exception.close()

    def test_desktop_finish_photo_with_private_package_and_folder_upload(self):
        lap, pc = self.package()
        recorder = rubinho_recorder.Attempt(print, self.root, driver=self.args.author, vehicle_id=9,
                                             user=self.root / "current")
        recorder.dependencies = dict(mods={}, unresolved=[])
        recorder.files = {lap["vehicle_config_path"]: pc}
        file = self.root / "human_test.json"
        with ThreadPoolExecutor(1) as recorder.worker, patch.object(
                lap_photo, "capture", return_value=("current", png())) as capture:
            recorder.observe(dict(status="running", cuts=[1]))
            capture.assert_not_called()
            recorder.observe(dict(status="finished", laps=[1]))
            recorder.publish(file, lap)
            capture.assert_called_once_with(lab.DEFAULT_PORT, 9, recorder.profile.GP_GATE,
                                            self.root / "current")
        self.assertEqual(json.loads(self.get())["total"], 0)
        self.assertEqual(lap_photo.read(file)[1], png())
        package = self.root / "human_test_share.zip"
        self.assertEqual(lap_upload.publish_one(package, self.url, "Other"), "uploaded")
        self.assertEqual(self.get("/1/photo"), png())
        self.assertEqual(self.get("/1/setup"), pc)
        self.assertEqual(json.loads(self.get("/1"))["photo"], "current")

    def native(self):
        lap, pc = self.package()
        key = "20261225_133300_012345"
        folder = self.root / native_laps.ROOT / "laps"
        folder.mkdir(parents=True)
        source = folder / (key + ".json")
        lap.update(driver=self.args.author, run_id="human_native_" + key)
        source.write_text(json.dumps(lap))
        return source, lap, pc

    def native_attachments(self, public=True):
        source, lap, pc = self.native()
        setup = dict(path=lap["vehicle_config_path"], pc=pc.decode(), mods={}, unknown=[],
                     info='{"Configuration":"Test"}')
        source.with_suffix(".setup").write_text(json.dumps(setup))
        if public:
            source.with_suffix(".publish").write_text('{"enabled":true}')
        shot = self.root / "screenshots/rubinho" / f"rubinho_{source.stem}.png"
        shot.parent.mkdir(parents=True)
        shot.write_bytes(png(16))
        return source, pc, shot

    def test_legacy_queue_resumes_photo_only_after_migration_and_lost_reply(self):
        source, pc, shot = self.native_attachments()
        paths = storage.paths(self.root, {})
        self.args.dir = old = self.root / "Desktop/rubinho-laps"
        box = lap_upload.Outbox(self.args, prefix="human_")
        native_laps.import_one(self.root, source, old, "Other", lambda _: box)
        old_package, = lap_upload.folder_files(old)
        marker = box.pending / old_package.name
        # The site accepted the first POST, but the desktop never got the response.
        def dropped(request, **kwargs):
            with urlopen(request, **kwargs) as response:
                response.read()
            raise TimeoutError
        with patch.object(lap_upload, "urlopen", side_effect=dropped):
            box.drain()
        self.assertTrue(marker.is_file())
        self.assertEqual(json.loads(self.get("/1"))["photo"], "pending")
        migration.migrate(paths, libraries=(old,))
        package = paths.recordings / old_package.name
        self.assertEqual(package.read_bytes(), old_package.read_bytes())
        items = [(package, self.args.author)]
        with patch.object(lap_upload, "urlopen", wraps=urlopen) as network:
            result = transfers.run(items, True, lambda: True, Mock(), self.url)
        self.assertEqual(result.tone, "good")
        requests = [c.args[0] for c in network.call_args_list if isinstance(c.args[0], Request)]
        self.assertEqual([r.full_url for r in requests], [self.url + "/api/laps/1/photo"])
        self.assertEqual(self.get("/1/photo"), png(16))
        self.assertEqual(self.get("/1/setup"), pc)
        self.assertEqual(json.loads(self.get())["total"], 1)
        self.assertEqual(lap_photo.read(package)[0]["upload"], "uploaded")
        self.assertEqual(library.describe(package, self.url).published, 1)
        self.assertIsNone(library.describe(package, "https://other.invalid").published)
        self.assertIsNone(lap_upload.published_id(package, b"changed", self.url))
        self.assertEqual(migration.migrate(paths, libraries=(old,)).copied, 0)
        self.assertFalse(list(lap_upload.pending_items(paths.recordings, self.url)))
        self.assertTrue(marker.is_file())
        self.assertIsNone(native_laps.import_one(self.root, source, paths.recordings, "Other",
                                                  lambda _: self.fail("already imported")))
        self.assertEqual(shot.read_bytes(), png(16))
        self.assertTrue(source.with_suffix(".setup").exists())

    def test_receipt_write_error_never_revives_a_completed_lap(self):
        source, _, _ = self.native_attachments()
        box = lap_upload.Outbox(self.args, prefix="human_")
        native_laps.import_one(self.root, source, self.root, "", lambda _: box)
        marker, = box.pending.iterdir()
        file = self.root / marker.name
        (self.root / ".rubinho-published").write_text("unavailable")
        result = transfers.run([(file, self.args.author)], True, lambda: True, Mock(), self.url)
        self.assertEqual(result.tone, "good")
        self.assertFalse(marker.exists())
        self.assertIsNone(library.describe(file, self.url).published)
        self.assertEqual(lap_upload.publish_one(file, self.url, ""), "skipped")
        self.assertEqual(json.loads(self.get())["total"], 1)

    def test_pause_between_lap_and_photo_and_restart_without_extra_post(self):
        source, _, _ = self.native_attachments()
        box = lap_upload.Outbox(self.args, prefix="human_")
        native_laps.import_one(self.root, source, self.root, "", lambda _: box)
        marker, = box.pending.iterdir()
        items = [(self.root / marker.name, self.args.author)]
        allowed = threading.Event()
        allowed.set()

        def pause(request, **kwargs):
            reply = urlopen(request, **kwargs)
            if isinstance(request, Request):
                allowed.clear()
            return reply

        with patch.object(lap_upload, "urlopen", side_effect=pause):
            result = transfers.run(items, True, allowed.is_set, Mock(), self.url)
        self.assertEqual(result.tone, "info")
        self.assertTrue(marker.is_file())
        self.assertEqual(json.loads(self.get("/1"))["photo"], "pending")
        allowed.set()
        with patch.object(lap_upload, "urlopen", wraps=urlopen) as network:
            transfers.run(items, True, allowed.is_set, Mock(), self.url)
            self.assertEqual(network.call_count, 2)
        self.assertFalse(marker.exists())
        self.assertEqual(json.loads(self.get())["total"], 1)
        self.assertEqual(self.get("/1/photo"), png(16))
        # A stale UI snapshot must not requeue an already delivered item.
        with patch.object(lap_upload, "urlopen") as network:
            transfers.run(items, True, allowed.is_set, Mock(), self.url)
            network.assert_not_called()

    def test_export_is_complete_and_cannot_overwrite(self):
        source, pc, _ = self.native_attachments()
        folder = self.root / "library"
        native_laps.import_one(self.root, source, folder, "", None)
        package, = lap_upload.folder_files(folder)
        details = library.describe(package)
        self.assertEqual(details.driver, self.args.author)
        self.assertEqual(details.image, png(16))
        self.assertEqual(details.setup, "test.pc")
        target = self.root / "export.zip"
        library.export(package, target)
        before = target.read_bytes()
        with self.assertRaises(FileExistsError):
            library.export(package, target)
        self.assertEqual(target.read_bytes(), before)
        with zipfile.ZipFile(target) as export:
            self.assertEqual(set(export.namelist()), {p.name for p in folder.iterdir()})
            for file in folder.iterdir():
                self.assertEqual(export.read(file.name), file.read_bytes())
            with zipfile.ZipFile(io.BytesIO(export.read(package.name))) as share:
                self.assertEqual(share.read("vehicles/car/test.pc"), pc)

    def test_import_photo_write_failure_can_be_retried(self):
        source, _, _ = self.native_attachments()
        folder = self.root / "library"
        with patch.object(lap_photo, "atomic", side_effect=PermissionError), self.assertRaises(OSError):
            native_laps.import_one(self.root, source, folder, "", None)
        self.assertFalse(source.with_suffix(".imported").exists())
        self.assertEqual(native_laps.pending(self.root), [source])
        native_laps.import_one(self.root, source, folder, "", None)
        self.assertFalse(native_laps.pending(self.root))
        self.assertEqual(library.describe(lap_upload.folder_files(folder)[0]).image, png(16))

    def test_driver_view_must_belong_to_the_finish_window(self):
        source, pc, shot = self.native_attachments()
        current = shot.rename(shot.with_name(shot.stem + "_current.png"))
        finish = time.time() - 90
        os.utime(source, (finish, finish))
        os.utime(current, (finish + 1, finish + 1))
        self.assertEqual(native_laps.picture(self.root, source.stem), ("current", png(16)))

        # A queued render may capture a menu minutes after the lap. Keep it private.
        current.touch()
        self.args.dir = folder = self.root / "library"
        queue = lap_upload.Outbox(self.args, prefix="human_")
        with self.assertLogs("rubinho", level="WARNING"):
            result = native_laps.import_one(self.root, source, folder, "", lambda _: queue)
        self.assertIn("No photo", result)
        self.assertEqual(current.read_bytes(), png(16))
        share, = lap_upload.folder_files(folder)
        details, image = lap_photo.read(share, share.read_bytes())
        self.assertEqual(details["view"], "failed")
        self.assertIsNone(image)
        queue.drain()
        self.assertEqual(self.get("/1/setup"), pc)
        self.assertEqual(json.loads(self.get("/1"))["photo"], "failed")

    def test_native_json_conflict_cannot_attach_a_different_setup_or_photo(self):
        source, _, _ = self.native_attachments()
        folder = self.root / "library"
        folder.mkdir()
        existing = folder / ("human_native_" + source.name)
        existing.write_bytes(b"earlier recording")
        with self.assertRaises(FileExistsError):
            native_laps.import_one(self.root, source, folder, "", self.fail)
        self.assertEqual(list(folder.iterdir()), [existing])
        self.assertEqual(existing.read_bytes(), b"earlier recording")
        self.assertFalse(source.with_suffix(".imported").exists())
        existing.rename(self.root / "saved.json")
        native_laps.import_one(self.root, source, folder, "", None)
        self.assertTrue(source.with_suffix(".imported").exists())

    def test_queued_file_with_different_embedded_driver_stays_local(self):
        source, _, _ = self.native_attachments()
        self.args.author = "Someone else"
        box = lap_upload.Outbox(self.args, prefix="human_")
        native_laps.import_one(self.root, source, self.root, "", lambda _: box)
        marker, = box.pending.iterdir()
        file = self.root / marker.name
        with patch.object(lap_upload, "urlopen") as network:
            result = transfers.run([(file, self.args.author)], True, lambda: True, Mock(), self.url)
            network.assert_not_called()
        self.assertEqual(result.blocked, (file,))
        self.assertTrue(marker.is_file())

    def test_closed_game_private_import_and_explicit_recovery(self):
        # The inbox exists before the application starts. The game and MCP stay off.
        source, pc, _ = self.native_attachments(public=False)
        paths = storage.paths(self.root, {})
        paths.legacy.mkdir()
        paths.log.mkdir(parents=True)  # A log path conflict must not block importing or uploading.
        (paths.legacy / "desktop.json").write_text(json.dumps(dict(author="Other", upload=True,
                                                                   folder=str(self.root))))
        view = Mock()
        app = rubinho_recorder.RecorderWindow(view, paths, self.url)
        self.enterContext(patch.object(storage, "old_libraries", return_value=()))
        self.enterContext(patch.object(rubinho_recorder.game, "process_images", return_value=["steam"]))
        self.addCleanup(app.close)
        def until(predicate):
            deadline = time.monotonic() + 6
            while not predicate():
                app.update()
                self.assertLess(time.monotonic(), deadline)
                time.sleep(.005)
        app.begin()
        until(lambda: app.library.files and not app.jobs)
        self.assertTrue(app.pref.upload)
        self.assertIsNone(app.log_handler)
        self.assertFalse(app.controls.enabled.is_set())
        self.assertTrue(source.with_suffix(".imported").exists())
        self.assertEqual(app.installation.game.state, "closed")
        self.assertFalse(app.library.queue)
        self.assertEqual(json.loads(self.get())["total"], 0)
        view.ask.return_value = False
        app.send(app.library.files, manual=True)
        self.assertNotIn("transfer", app.jobs)
        view.ask.return_value = True
        app.send(app.library.files, manual=True)
        until(lambda: app.online and not app.jobs)
        self.assertEqual(self.get("/1/photo"), png(16))
        self.assertEqual(self.get("/1/setup"), pc)
        self.assertEqual(json.loads(self.get())["total"], 1)

    def test_native_import_retry_photo_and_configuration_only(self):
        source, lap, pc = self.native()
        setup = dict(path=lap["vehicle_config_path"], pc=pc.decode(), info='{"Configuration":"Test"}',
                     mods={"race.zip": dict(title="Race", version="1.2", parts=["stock"])}, unknown={})
        source.with_suffix(".setup").write_text(json.dumps(setup))
        source.with_suffix(".publish").write_text('{"enabled":true}')
        shots = self.root / "screenshots/rubinho"
        shots.mkdir(parents=True)
        (shots / f"rubinho_{source.stem}.png").write_bytes(png(16))
        queue = lap_upload.Outbox(self.args, prefix="human_")
        def worker(name):
            self.assertEqual(name, self.args.author)
            return queue
        self.assertEqual(native_laps.pending(self.root), [source])
        with patch.object(queue, "enqueue", return_value=False), self.assertRaises(OSError):
            native_laps.import_one(self.root, source, self.root, "Other", worker)
        native_laps.import_one(self.root, source, self.root, "Other", worker)
        self.assertFalse(native_laps.pending(self.root))
        self.assertTrue(source.is_file())
        with patch.object(lap_upload, "urlopen", side_effect=TimeoutError):
            queue.drain()
        self.assertEqual(list(lap_upload.pending_drivers(self.root, self.url)), [self.args.author])
        lap_upload.Outbox(self.args, prefix="human_").drain()
        self.assertEqual(self.get("/1/photo"), png(16))
        self.assertEqual(json.loads(self.get())["laps"][0]["has_photo"], 1)
        details = json.loads(self.get("/1"))["setup"]
        self.assertEqual(details["dependencies"]["mods"]["race.zip"]["version"], "1.2")
        with zipfile.ZipFile(io.BytesIO(self.get("/1/configuration"))) as bundle:
            self.assertEqual(set(bundle.namelist()), {"vehicles/car/test.pc", "vehicles/car/info_test.json"})
            self.assertEqual(bundle.read("vehicles/car/test.pc"), pc)

    @patch.object(native_laps, "PHOTO_WAIT", 0)
    def test_continuous_import_while_first_upload_is_in_flight(self):
        lap, pc = self.package()
        folder = self.root / native_laps.ROOT / "laps"
        folder.mkdir(parents=True)
        queue = lap_upload.Outbox(self.args, prefix="human_")
        started, resume = threading.Event(), threading.Event()

        def delayed(request, **kwargs):
            started.set()
            self.assertTrue(resume.wait(10))
            return urlopen(request, **kwargs)

        def finish(number):
            path = folder / f"20261225_133300_{number:06d}.json"
            lap.update(lap=number, run_id="human_native_" + path.stem, driver=self.args.author)
            if number == 2:
                lap["track_exit"] = True
            else:
                lap.pop("track_exit", None)
            lap["info"]["time_s"] = lap["path"][-1]["t"] = number
            setup = dict(path=lap["vehicle_config_path"], pc=pc.decode(), mods={}, unknown=[])
            path.with_suffix(".setup").write_text(json.dumps(setup))
            path.with_suffix(".publish").write_text('{"enabled":true}')
            path.write_text(json.dumps(lap))
            native_laps.import_one(self.root, path, self.root, "", lambda _: queue)

        with patch.object(lap_upload, "urlopen", side_effect=delayed), ThreadPoolExecutor(1) as pool:
            finish(1)
            first = pool.submit(queue.drain)
            try:
                self.assertTrue(started.wait(5))
                finish(2)
                finish(3)
                self.assertEqual(len(list(queue.pending.glob("*_share.zip"))), 3)
                self.assertFalse(native_laps.pending(self.root))
            finally:
                resume.set()
            first.result()
        queue.drain()
        self.assertFalse(list(queue.pending.iterdir()))
        self.assertEqual(json.loads(self.get())["total"], 3)
        saved = [json.loads(self.get(f"/{i}/download")) for i in range(1, 4)]
        self.assertEqual({lap["lap"] for lap in saved}, {1, 2, 3})
        self.assertEqual([lap["lap"] for lap in saved if lap.get("track_exit")], [2])

    def test_native_without_setup_or_picture_stays_private(self):
        source, lap, pc = self.native()
        for field in ("vehicle_config_path", "vehicle_config_sha256", "vehicle_config_effective_tuning"):
            del lap[field]
        source.write_text(json.dumps(lap))
        with patch.object(native_laps, "PHOTO_WAIT", 0):
            native_laps.import_one(self.root, source, self.root, "Other", lambda _: self.fail("private"))
        file = self.root / (lap["run_id"] + ".json")
        self.assertEqual(lap_photo.read(file)[0]["view"], "failed")
        self.assertTrue(lap_upload.send(file, self.args))
        self.assertFalse(json.loads(self.get("/1"))["has_setup"])
        with self.assertRaises(HTTPError) as error:
            self.get("/1/configuration")
        self.assertEqual(error.exception.code, 404)
        error.exception.close()

    def test_vehicle_metadata_across_recorder_versions(self):
        lap = dict(self.data, vehicle="car", vehicle_config_path="vehicles/car/test.pc")
        original = server.validate(self.file.read_bytes())
        self.assertEqual(server.validate(json.dumps(lap).encode()), original)
        lap.update(vehicle_config_sha256="a"*64, vehicle_config_effective_tuning={"fuel": 10})
        self.assertEqual(server.validate(json.dumps(lap).encode()), original)

    def test_desktop_telemetry_and_clock(self):
        lap = dict(self.data, schema="rubinho.telemetry/1", source="human", clock="simulation",
                   level="Gheo_Interlagos", start="rolling", entry={})
        for sample in lap["path"]:
            sample.update(wheels={}, rpm=1200)
        self.file.write_bytes(json.dumps(lap).encode())
        self.assertTrue(lap_upload.send(self.file, self.args))
        self.assertEqual(json.loads(self.get("/1"))["clock"], "simulation")
        self.assertEqual(self.get("/1/download"), self.file.read_bytes())
        lap["source"] = "ai"
        with self.assertRaises(ValueError):
            server.validate(json.dumps(lap).encode())

    def test_only_the_packaged_installers_are_exposed(self):
        path = self.root / "Rubinho-Setup.exe"
        path.write_bytes(b"fixture")
        with patch.object(server, "INSTALLER", path):
            linux = path.with_name(server.release.LINUX_ARCHIVE)
            linux.write_bytes(b"Linux test release")
            with urlopen(self.url + "/") as response:
                body = response.read()
                self.assertIn(linux.name.encode(), body)
                self.assertIn(hashlib.sha256(linux.read_bytes()).hexdigest().encode(), body)
            with urlopen(self.url + "/downloads/" + linux.name) as response:
                self.assertEqual(response.headers.get_filename(), linux.name)
                self.assertEqual(response.read(), linux.read_bytes())
            linux.unlink()
            with self.assertRaises(HTTPError) as missing:
                urlopen(self.url + "/downloads/" + linux.name)
            self.assertEqual(missing.exception.code, 404)
            missing.exception.close()
            with urlopen(self.url + "/downloads/Rubinho-Setup.exe") as response:
                self.assertEqual(response.headers.get_filename(), path.name)
                self.assertEqual(response.read(), path.read_bytes())
            with self.assertRaises(HTTPError) as caught:
                urlopen(self.url + "/downloads/Gheo_Interlagos.zip")
            self.assertEqual(caught.exception.code, 404)
            caught.exception.close()

    def test_portable_download_requires_a_nonempty_file_and_shows_its_digest(self):
        windows = self.root / "Rubinho-Setup.exe"
        self.enterContext(patch.object(server, "INSTALLER", windows))
        portable = self.root / server.release.WINDOWS_PORTABLE
        url = self.url + "/downloads/" + portable.name
        portable.touch()
        with urlopen(self.url + "/") as response:
            self.assertNotIn(portable.name.encode(), response.read())
        with self.assertRaises(HTTPError) as caught:
            urlopen(url)
        self.assertEqual(caught.exception.code, 404)
        caught.exception.close()
        portable.write_bytes(b"portable test package")
        with urlopen(self.url + "/") as response:
            body = response.read()
            self.assertIn(portable.name.encode(), body)
            self.assertIn(hashlib.sha256(portable.read_bytes()).hexdigest().encode(), body)
            self.assertNotIn(b"Downloads temporarily unavailable", body)
        with urlopen(Request(url, method="HEAD")) as response:
            self.assertEqual(int(response.headers["Content-Length"]), portable.stat().st_size)
        with urlopen(url) as response:
            self.assertEqual(response.headers.get_filename(), portable.name)
            self.assertEqual(response.read(), portable.read_bytes())

    def test_map_only_at_the_unlisted_address(self):
        maps = self.root / "maps"
        self.enterContext(patch.object(server.downloads, "MAPS", maps))
        key = "aB" * 10 + "_-"
        name = "Gheo_Interlagos.zip"
        path = maps / key / name
        path.parent.mkdir(parents=True)
        route = f"/maps/{key}/{name}"
        wrong = f"/maps/{'x' * 22}/{name}"

        def missing(url, method="GET"):
            with self.assertRaises(HTTPError) as caught:
                urlopen(Request(self.url + url, method=method))
            self.assertEqual(caught.exception.code, 404)
            caught.exception.close()

        with patch.object(server.Handler, "log_message") as log:
            missing(route)
            self.assertTrue(log.called)
            self.assertNotIn(key, str(log.call_args_list))
        path.write_bytes(b"map fixture")
        (path.parent / "other.zip").write_bytes(b"unlisted file")
        for url in ("/maps/", "/maps/" + name, f"/maps/{key}/", wrong, f"/maps/{key}/other.zip",
                    f"/maps/{key}/../{name}", f"/maps/{key}/%2e%2e/{name}", "/downloads/" + name,
                    "/downloads/maps/" + key + "/" + name):
            missing(url)
        missing(route, "POST")
        for method in ("HEAD", "GET"):
            with urlopen(Request(self.url + route, method=method)) as response:
                self.assertEqual(response.status, 200)
                self.assertEqual(response.headers.get_filename(), name)
                self.assertEqual(response.headers.get_content_type(), "application/zip")
                self.assertIn("noindex", response.headers["X-Robots-Tag"])
                self.assertIn("no-store", response.headers["Cache-Control"])
                self.assertEqual(response.headers["Accept-Ranges"], "bytes")
                self.assertEqual(int(response.headers["Content-Length"]), path.stat().st_size)
                self.assertEqual(response.read(), b"" if method == "HEAD" else path.read_bytes())
        for page in ("/", "/leaderboard", "/analyze", "/laps/12", "/api/track", "/api/laps"):
            with urlopen(self.url + page) as response:
                raw = response.read()
                self.assertNotIn(key.encode(), raw)
                self.assertNotIn(b"/maps/", raw)
        path.unlink()
        missing(route)

    def test_map_download_can_resume(self):
        key = "a" * 22
        path = self.root / key / "Gheo_Interlagos.zip"
        path.parent.mkdir()
        path.write_bytes(b"0123456789")
        self.enterContext(patch.object(server.downloads, "MAPS", self.root))
        url = f"{self.url}/maps/{key}/{path.name}"
        for span, expected, data in [("2-4", "2-4", b"234"), ("7-", "7-9", b"789"),
                                     ("8-999", "8-9", b"89"), ("-2", "8-9", b"89")]:
            with urlopen(Request(url, headers={"Range": "bytes=" + span})) as response:
                self.assertEqual(response.status, 206)
                self.assertEqual(response.headers["Content-Range"], f"bytes {expected}/10")
                self.assertEqual(int(response.headers["Content-Length"]), len(data))
                self.assertEqual(response.read(), data)
        for span in ("10-", "3-1", "-0"):
            with self.assertRaises(HTTPError) as caught:
                urlopen(Request(url, headers={"Range": "bytes=" + span}))
            self.assertEqual(caught.exception.code, 416)
            self.assertEqual(caught.exception.headers["Content-Range"], "bytes */10")
            caught.exception.close()
        with urlopen(Request(url, headers={"Range": "bytes=4-", "If-Range": '"stale"'})) as response:
            self.assertEqual(response.status, 200)
            self.assertEqual(response.read(), path.read_bytes())

    def test_release_routes_are_separate_from_the_install_bundle(self):
        manifest = self.root / "latest.json"
        recorder = self.root / "Rubinho-Recorder.exe"
        with patch.object(server, "INSTALLER", self.root / "Rubinho-Setup.exe"):
            with self.assertRaises(HTTPError) as caught:
                urlopen(self.url + "/downloads/latest.json")
            self.assertEqual(caught.exception.code, 404)
            caught.exception.close()
            manifest.write_bytes(b'{"version":"1.1.0"}')
            recorder.write_bytes(b"recorder only")
            for path in (manifest, recorder):
                with urlopen(self.url + "/downloads/" + path.name) as response:
                    self.assertEqual(response.read(), path.read_bytes())
                    if path == manifest:
                        self.assertEqual(response.headers["Cache-Control"], "no-store")

    def test_invalid_uploads(self):
        for author, raw in [("", self.file.read_bytes()), ("Alice", b"[]"), ("Alice", b"{"),
                            ("Alice", b'{"info":NaN}'), ("Alice", b'{"path":[],"path":[]}')]:
            with self.assertRaises(HTTPError) as caught:
                urlopen(Request(self.url + "/api/laps", data=raw,
                                headers={"Content-Type":"application/json", "X-Author":author}))
            self.assertEqual(caught.exception.code, 400)
            caught.exception.close()
        for key in self.data["info"]:
            with self.subTest(key=key):
                bad = dict(self.data, info=dict(self.data["info"], **{key: 999}))
                with self.assertRaises(ValueError):
                    server.validate(json.dumps(bad).encode())
        self.assertEqual(json.loads(self.get())["total"], 0)

    def test_outage_restart_and_author_isolation(self):
        queue = lap_upload.Outbox(self.args)
        queue.enqueue(self.file)
        with patch.object(lap_upload, "urlopen", side_effect=TimeoutError):
            queue.drain()
        self.assertTrue(self.file.exists())
        self.args.author = "Other"
        lap_upload.Outbox(self.args).drain()
        self.assertEqual(json.loads(self.get())["total"], 0)
        self.args.author = "Jos\u00e9"
        lap_upload.Outbox(self.args).drain()
        self.assertEqual(self.get("/1/download"), self.file.read_bytes())
        self.assertFalse(list(queue.pending.iterdir()))

    def test_config_and_manual_retry(self):
        with self.assertRaises(ValueError):
            lap_upload.configure(self.parser.parse_args(["--auto-upload"]))
        lap_upload.configure(self.parser.parse_args(["--configure", "--author", "Alice", "--server", self.url]))
        args = self.parser.parse_args(["--upload", str(self.file)])
        with patch.object(lap_upload, "RETRY", (0,)), patch.object(
                lap_upload, "urlopen", side_effect=[TimeoutError(), unittest.mock.DEFAULT], wraps=urlopen):
            self.assertTrue(lap_upload.configure(args))
        self.assertEqual(json.loads(self.get("/1"))["author"], "Alice")

    def package(self):
        lap = dict(self.data, schema="rubinho.telemetry/1", source="human", clock="simulation",
                   level="Gheo_Interlagos", start="rolling", vehicle="car",
                   vehicle_config_path="vehicles/car/test.pc", vehicle_config_effective_tuning={"fuel": 20})
        for sample in lap["path"]:
            sample.update(wheels={})
        pc = json.dumps(dict(Configuration="Test", model="car", format=2, parts={"engine":"stock"},
                             vars={"fuel":20})).encode()
        lap["vehicle_config_sha256"] = hashlib.sha256(pc).hexdigest()
        return lap, pc

    def test_upload_folder_checks_before_post_and_clears_pending(self):
        lap, pc = self.package()
        queue = lap_upload.Outbox(self.args, prefix="human_")
        recorder = rubinho_recorder.Attempt(print, self.root, outbox=queue, driver=self.args.author)
        recorder.files = {lap["vehicle_config_path"]: pc}
        recorder.dependencies = dict(mods={}, unresolved=[])
        recorder.publish(self.root / "human_test.json", lap)
        package = self.root / "human_test_share.zip"
        files = lap_upload.folder_files(self.root)
        self.assertEqual(files, [package, self.file])
        result = lap_upload.publish_folder(files, "Other", print, self.url)
        self.assertEqual(result, "1 uploaded, 1 already online, 0 failed.")
        self.assertEqual(self.get("/1/setup"), pc)
        self.assertEqual(json.loads(self.get("/1"))["author"], self.args.author)
        self.assertFalse(list(queue.pending.iterdir()))
        with patch.object(lap_upload, "send") as send:
            result = lap_upload.publish_folder(files, "Other", print, self.url)
            send.assert_not_called()
        self.assertEqual(result, "0 uploaded, 2 already online, 0 failed.")
        self.assertEqual(json.loads(self.get())["total"], 1)

    def test_folder_logs_failed_check_and_keeps_going(self):
        log = self.root / "recorder.log"
        handler = lap_upload.start_log(log)
        self.addCleanup(handler.close)
        self.addCleanup(lap_upload.LOG.removeHandler, handler)
        bad = self.root / "human_bad_share.zip"
        bad.write_bytes(b"bad")
        with patch.object(lap_upload, "urlopen", side_effect=TimeoutError("timed out")), \
                patch.object(lap_upload, "send") as send:
            result = lap_upload.publish_folder([bad, self.file], "Alex", print, self.url)
            send.assert_not_called()
        self.assertIn("2 failed", result)
        self.assertIn("TimeoutError: timed out", log.read_text())
        self.assertIn(bad.name, log.read_text())
        self.assertTrue(self.file.exists())

    def test_completed_lap_retries_after_restart_with_original_setup(self):
        lap, pc = self.package()
        outbox = lap_upload.Outbox(self.args, prefix="human_")
        recorder = rubinho_recorder.Attempt(print, self.root, outbox=outbox, driver=self.args.author)
        recorder.files = {lap["vehicle_config_path"]:pc}
        recorder.dependencies = dict(mods={}, unresolved=[])
        file = self.root / "human_test.json"
        recorder.publish(file, lap)
        with patch.object(lap_upload, "urlopen", side_effect=TimeoutError):
            outbox.drain()
        self.assertEqual(list(lap_upload.pending_drivers(self.root, self.url)), [self.args.author])
        self.assertEqual(list(lap_upload.pending_drivers(self.root, "https://other.invalid")), [])
        lap_upload.Outbox(self.args, prefix="human_").drain()
        self.assertEqual(self.get("/1/setup"), pc)
        self.assertEqual(self.get("/1/download"), file.read_bytes())
        meta = json.loads(self.get("/1"))
        self.assertEqual(meta["author"], self.args.author)
        self.assertEqual(meta["setup"]["parts"], {"engine":"stock"})
        self.assertEqual(meta["setup"]["tuning"], {"fuel":20})
        with zipfile.ZipFile(io.BytesIO(self.get("/1/package"))) as archive:
            self.assertEqual(archive.read(lap["vehicle_config_path"]), pc)
            self.assertEqual(json.loads(archive.read(file.name))["driver"], self.args.author)
        self.assertTrue(lap_upload.send(self.root / "human_test_share.zip", self.args))
        self.assertEqual(json.loads(self.get())["total"], 1)

    def test_mismatched_hash_model_driver_and_unsafe_members(self):
        lap, pc = self.package()
        file = self.root / "bad_share.zip"
        for extra, change, content in [
                (None, {}, pc + b" "),
                (None, {"driver": "Another driver"}, pc),
                ("../extra.txt", {}, pc),
                ("vehicles/car/test.lua", {}, pc),
                (None, {"vehicle": "other", "vehicle_config_path":"vehicles/other/test.pc"}, pc)]:
            data = dict(lap, **change)
            with zipfile.ZipFile(file, "w") as archive:
                archive.writestr("human.json", json.dumps(data))
                archive.writestr(data["vehicle_config_path"], content)
                if extra:
                    archive.writestr(extra, b"extra")
            self.assertFalse(lap_upload.send(file, self.args))
        self.assertEqual(json.loads(self.get())["total"], 0)

    def test_license_and_archive_digest_required_for_mod_download(self):
        archive = b"reviewed archive"
        digest = hashlib.sha256(archive).hexdigest()
        with patch.object(server.downloads, "MODS", self.root):
            path = self.root / (digest + ".zip")
            path.write_bytes(archive)
            self.assertIsNone(server.downloads.mod_file(digest))
            path.with_suffix(".txt").write_text("Distribution permitted for this fixture.")
            with urlopen(self.url + "/downloads/mods/" + path.name) as response:
                self.assertEqual(response.read(), archive)
            path.write_bytes(b"other")
            self.assertIsNone(server.downloads.mod_file(digest))
