"""Coordinate the installer, library and optional live controls on the GUI thread."""
import os
import queue
import sys
import threading
import time
from functools import partial
from pathlib import Path
from types import SimpleNamespace

from installer import folders, track
from manager import checks, lap_upload, launch, library, migration, recorder_update as updater, transfers
from manager.controls import Controls
from manager.desktop import Attempt, driver_names, remove_setups, saved_setups
from manager.preferences import Preferences, capture_choice
from recorder import game, inbox, native
from shared import storage
from tracks import registry

UI_POLL = 100  # milliseconds between worker messages
SCAN_INTERVAL = 5  # seconds between inbox and installation checks
LOG = lap_upload.LOG


class RecorderWindow:
    """The Qt view owns widgets. Workers receive snapshots, never widget references."""

    def __init__(self, view, locations=storage.USER, server=lap_upload.DEFAULT_SERVER):
        self.view = view
        self.paths = locations
        self.folder = locations.recordings
        self.server = server
        self.pref = Preferences(locations, read=False)
        self.profile = registry.DEFAULT
        self.inbox = queue.SimpleQueue()
        self.controls = Controls(self.inbox.put)
        self.game_driver = ""
        self.connection = self.restart_request = self.attempt = None
        self.mod_status = "idle"
        self.desktop_message = ""
        self.jobs = set()
        self.writes = set()
        self.closing = self.ready = self.manual_upload = self.confirming_upload = False
        self.dirty = True
        self.checking = self.full_scan = False
        self.privacy_unwritten = False
        self.installation = self.user = self.capture = None
        self.migrated = self.migration_error = None
        self.progress = {}
        self.notice = self.import_status = self.upload_status = None
        self.library = library.Library()
        self.revision = 0
        self.blocked = set()
        self.online = {}
        self.manual_result = None
        self.cancel_upload = threading.Event()
        self.next_upload = self.next_scan = self.next_library = 0
        self.next_update = time.monotonic() + 2
        self.pending_update = None
        self.install_dir = Path(sys.executable).parent
        self.installed = os.name == "nt" and getattr(sys, "frozen", False) and Path(sys.executable).name == updater.APP
        self.flag = self.install_dir / updater.FLAG
        self.automatic = self.installed and self.flag.is_file()
        self.update_status = ""
        if self.installed and (self.install_dir / (updater.APP + ".update-failed")).exists():
            self.update_status = "Last update failed. Close other copies and check again."
        self.log_handler = None

    def begin(self):
        try:
            self.log_handler = lap_upload.start_log(self.paths.log)
            LOG.info("Rubinho %s started", updater.VERSION)
        except OSError:
            pass
        threading.Thread(target=self.controls.run, daemon=True).start()
        self.migrate()

    def post(self, operation, *args):
        self.inbox.put(("call", partial(operation, *args)))

    def task(self, name, operation, success, failure=None, *, durable=False):
        if name in self.jobs or self.closing:
            return
        self.jobs.add(name)
        if durable:
            self.writes.add(name)
        self.dirty = True

        def run():
            try:
                result = operation()
            except Exception as error:
                LOG.warning("%s failed (%s)", name, type(error).__name__)
                self.post(self.complete, name, failure or self.failure, error)
            else:
                self.post(self.complete, name, success, result)

        threading.Thread(target=run, daemon=not durable, name="rubinho-" + name).start()

    def complete(self, name, callback, result):
        self.jobs.discard(name)
        self.writes.discard(name)
        self.progress.pop(name, None)
        if not self.closing:
            callback(result)

    def report(self, name, current, total, detail=""):
        self.progress[name] = (current, total, detail)

    def show(self, text, tone="info"):
        self.notice = (tone, text) if text else None
        self.dirty = True

    def failure(self, error):
        if isinstance(error, (game.GameOpenError, ValueError)):
            self.show(str(error) or "Check the selected file and try again.", "warn")
        else:
            self.show("Could not save changes. Check folder access and free space, then retry.", "error")

    def migrate(self):
        self.migration_error = None
        self.ready = False

        def prepare():
            result = migration.migrate(self.paths, lambda n, total: self.post(self.report, "migration", n, total))
            return result, Preferences(self.paths)

        def loaded(data):
            self.migrated, self.pref = data
            self.profile = self.pref.course or registry.DEFAULT
            self.ready = True
            if self.migrated.kept:
                self.show("Kept your current settings. The older settings are still in .rubinho.", "warn")
            elif self.migrated.copied or self.migrated.matched:
                self.show(f"Copied {self.migrated.copied} files and verified {self.migrated.matched} existing "
                          "copies. Your originals are intact.", "good")
            self.refresh()

        def failed(error):
            self.migration_error = error if isinstance(error, migration.MigrationError) else (
                migration.MigrationError(self.pref.path, "Check access to desktop.json and its contents, then retry."))

        self.task("migration", prepare, loaded, failed, durable=True)

    def refresh(self):
        self.checking = True
        self.next_scan = self.next_library = 0
        self.dirty = True

    def recheck(self):
        self.revision += 1
        self.show("")
        self.refresh()

    def scan(self):
        manual = self.pref.manual
        self.full_scan = self.checking
        previous = None if self.checking else self.installation
        self.next_scan = time.monotonic() + SCAN_INTERVAL
        self.checking = False

        def checked(result):
            self.full_scan = False
            if manual != self.pref.manual:
                self.refresh()
                return
            if result.folder != self.user:
                self.disconnect()
                self.user = result.folder
                self.next_library = 0
            self.installation = result
            if not self.pref.course and result.tracks[self.profile].state != "verified":
                self.profile = next((c for c, s in result.tracks.items() if s.state == "verified"), self.profile)
            if result.game.state == "closed" or result.mod.state != "current":
                self.disconnect()
            self.capture = capture_choice(self.user) if self.user else None

        def failed(error):
            self.full_scan = False
            self.installation = checks.unknown_installation(checks.game_status())
            self.user = None
            self.disconnect()
            self.show("Checks failed. Check folder access in Settings, then check again.", "warn")

        self.task("checks", lambda: checks.scan(manual, previous), checked, failed)

    def change_folder(self, path=None):
        if path:
            path = Path(path)
            if path.name.lower() == "mods":
                path = path.parent
            path = folders.user_folder(path)
            if not path:
                self.show("Choose BeamNG’s active user folder. It contains mods or settings.", "warn")
                return
        try:
            self.pref.save(folder=str(path or ""))
        except OSError as error:
            return self.failure(error)
        self.user = self.installation = None
        self.disconnect()
        self.show("")
        self.refresh()

    def select_course(self, course):
        try:
            self.pref.save(course=[course.LEVEL, course.LAYOUT])
        except OSError as error:
            return self.failure(error)
        self.profile = course
        self.show(f"Selected {registry.title(course)}. All supported laps still import.", "good")

    def can_launch(self):
        return (self.user and self.installation and not self.attempt
                and not (self.connection and self.connection.get("native"))
                and self.jobs.isdisjoint({"install", "launch"})
                and self.installation.game.state in ("open", "closed")
                and self.installation.tracks[self.profile].state == "verified")

    def open_track(self, running, vehicle=None, executable=None):
        if not self.can_launch():
            return
        user, course = self.user, self.profile

        def finished(text):
            self.show(text, "good")
            self.refresh()

        def failed(error):
            self.show(str(error) if isinstance(error, ValueError) else
                      "Check the game installation, selected track and running processes.", "warn")
            self.refresh()

        self.show(f"Opening {registry.title(course)} in BeamNG…")
        self.task("launch", lambda: launch.open_track(user, course, running, vehicle, executable),
                  finished, failed)

    def save_driver(self, name):
        try:
            self.pref.save_driver(name)
        except (ValueError, OSError) as error:
            self.failure(error)
            return False
        self.show("Fallback driver saved." if self.pref.author else "Fallback name cleared.", "good")
        return True

    def sync_privacy(self):
        if self.privacy_unwritten:
            self.change_sharing(False)
            return
        if self.user:
            try:
                inbox.preference(self.user, self.pref.upload)
            except OSError:
                self.capture = capture_choice(self.user)
                self.show("Could not update the in-game setting. Check folder access and retry in Uploads.", "error")
                return
            self.capture = self.pref.upload
        self.show("Automatic uploads on." if self.pref.upload else
                  "Automatic uploads off. Pending items stay local until you resume.", "good")

    def change_sharing(self, enabled):
        if not enabled and not self.manual_upload:
            self.cancel_upload.set()
        try:
            self.pref.save(upload=enabled)
        except OSError:
            if not enabled:
                self.pref.upload = False
                self.pref.original["upload"] = False
                self.privacy_unwritten = True
                self.controls.state = (self.mod_status, False)
                if self.user:
                    try:
                        inbox.preference(self.user, False)
                    except OSError:
                        pass
                    self.capture = capture_choice(self.user)
            self.show("Could not save your choice. Check access to Settings and retry in Uploads before closing.",
                      "error")
            return
        self.privacy_unwritten = False
        self.next_upload = 0
        self.controls.state = (self.mod_status, enabled)
        self.sync_privacy()

    def install(self, course=None, source=None, *, replace_unknown=False):
        if "launch" in self.jobs:
            self.show("Wait for BeamNG to finish opening.", "warn")
            return
        folder, sharing = self.user, self.pref.upload
        if not folder:
            self.show("Choose your BeamNG user folder first.", "warn")
            return

        def write():
            if course:
                track.install(folder, source, course)
                track.check(folder, course)
                return f"{registry.title(course)} verified."
            native.install(folder, replace_unknown=replace_unknown)
            native.verify(folder)
            inbox.preference(folder, sharing)
            return f"Rubinho mod {updater.VERSION} verified. Enable it in BeamNG’s Mod Manager."

        def finished(text):
            self.show(text, "good")
            self.refresh()

        def failed(error):
            self.failure(error)
            self.refresh()

        self.show("Checking and installing the track…" if course else "Installing the recorder mod…")
        self.task("install", write, finished, failed, durable=True)

    def read_library(self):
        user, authors = self.user, self.pref.authors
        self.next_library = time.monotonic() + SCAN_INTERVAL

        def listed(result):
            if user != self.user:
                self.next_library = 0
                return
            if self.library.dates != result.dates or self.library.files != result.files:
                dates = dict(zip(result.files, result.dates))
                for path, old in zip(self.library.files, self.library.dates):
                    if dates.get(path) != old:
                        self.online.pop(path, None)
            self.library = result
            if not result.inbox and self.import_status and self.import_status[0] != "good":
                self.import_status = None
            if result.inbox and not self.attempt and "install" not in self.jobs:
                self.import_native(result.inbox)
            self.blocked.intersection_update(self.folder / marker.name for marker, _ in result.queue)

        self.task("library", lambda: library.scan(self.folder, user, authors, self.server), listed)

    def worker(self, author):
        args = SimpleNamespace(server=self.server, author=author, dir=self.folder)
        return lap_upload.Outbox(args, prefix="human_")

    def import_native(self, sources):
        user, fallback = self.user, self.pref.author
        worker = self.worker if self.pref.upload else None

        def progress(current, total):
            self.post(self.report, "import", current, total)

        def finished(result):
            self.import_status = result
            if result[0] == "good":
                self.next_library = self.next_upload = 0
                LOG.info("Native import finished")
            elif result[0] == "error":
                LOG.warning("Some native files are still waiting for import")

        self.task("import", lambda: library.import_laps(sources, user, self.folder, fallback, worker, progress),
                  finished, durable=True)

    def send(self, files=None, *, manual=False):
        if self.closing or self.confirming_upload or "transfer" in self.jobs or not self.ready:
            return
        queued = files is None
        if queued:
            items = [(self.folder / p.name, a) for p, a in self.library.queue
                     if manual or self.folder / p.name not in self.blocked]
        else:
            items = [(file, self.pref.author) for file in files]
        if not items:
            self.next_upload = time.monotonic() + lap_upload.RESCAN
            return
        if manual and (not queued or not self.pref.upload):
            scope = "queued" if queued else "local"
            what = f"{len(items)} {scope} laps" if len(items) > 1 else "the queued lap" if queued else "this lap"
            # A modal Qt dialog runs its own event loop. Do not start a timer-driven
            # transfer while the user is still choosing which recordings to send.
            self.confirming_upload = True
            try:
                confirmed = self.view.ask("Publish recordings?",
                        f"Publish {what} on rubinho.dibre.fun? This can include private laps, driver names, "
                        "telemetry, car setups, mod lists and finish photos. Driver-view photos may show the HUD. "
                        "This cannot be undone here.")
            finally:
                self.confirming_upload = False
            if not confirmed or self.closing:
                return
        self.manual_upload = manual
        self.manual_result = None
        self.cancel_upload = threading.Event()
        cancelled = self.cancel_upload
        self.upload_status = None
        self.next_upload = time.monotonic() + lap_upload.RESCAN

        def progress(current, total, name):
            self.post(self.report, "transfer", current, total, name)

        def finished(result):
            self.manual_upload = False
            self.online.update(result.online)
            self.blocked.difference_update(dict(result.online))
            if queued:
                self.blocked.update(result.blocked)
            self.upload_status = (result.tone, result.message)
            if not queued and len(items) == 1:
                self.manual_result = items[0][0], self.upload_status
            self.next_library = 0
            self.next_upload = time.monotonic() + (lap_upload.RESCAN if result.tone == "warn" else 0)

        def failed(error):
            finished(transfers.Result("warn", "Upload interrupted. Check your files and connection, then retry."))

        self.task("transfer", lambda: transfers.run(items, queued, lambda: not cancelled.is_set(), progress,
                                                    self.server), finished, failed, durable=True)

    def cleanup(self):
        if not self.user or self.attempt:
            return
        try:
            pairs = saved_setups(self.user)
            count = 2 * len(pairs)
            if not count:
                self.show("No verified Rubinho setups to clean up.")
            elif self.view.ask("Delete saved setups?",
                    f"Delete {count} files for {len(pairs)} Rubinho setups, including backups, from "
                    f"{self.user / 'vehicles'}?\n\nRecordings and ZIPs stay intact. To replay a lap, "
                    "you may need to restore the setup from its ZIP."):
                removed = remove_setups(pairs)
                self.show(f"Deleted {removed} of {count} files. Skipped {count - removed}.")
        except OSError:
            self.show("Could not check the vehicles folder. Check access and retry.", "warn")

    def disconnect(self):
        self.controls.enabled.clear()
        self.connection = self.restart_request = None
        self.game_driver = ""
        self.dirty = True

    def control(self, request):
        if not self.controls.enabled.is_set():
            return
        names = driver_names(request.get("driver") if request else None, [])
        self.game_driver = names[0] if names else ""
        self.connection = request
        if not request:
            self.restart_request = None
            return
        action = request.get("action")
        if action == "cancel":
            self.cancel()
        elif (action in ("record", "restart") and type(request.get("vehicle")) is int
              and not self.closing):
            if self.attempt is None:
                self.start(request)
            elif action == "restart" and self.attempt.vehicle_id in (None, request["vehicle"]):
                self.cancel()
                self.restart_request = request

    def start(self, request=None, *, restart=False):
        if self.attempt or not self.user or not self.ready or "launch" in self.jobs:
            return
        self.dirty = True
        status = checks.active_map(self.connection, self.profile)
        if self.connection and (status.tone == "warn" or self.connection.get("native")):
            self.desktop_message = ("Finish the native recording first." if self.connection.get("native")
                                    else status.detail)
            self.mod_status = "error"
            return
        author = self.game_driver or self.pref.author
        if not author and not request:
            author = self.view.prompt("Driver name")
            if author is None or not self.save_driver(author):
                return
            author = self.pref.author
        if not author:
            self.desktop_message = "Set a fallback driver in Settings first."
            self.mod_status = "name"
            return
        self.desktop_message = "Verifying the track and connecting to BeamNG…"
        self.attempt = Attempt(self.inbox.put, self.folder,
                               outbox=self.worker(author) if self.pref.upload else None, driver=author,
                               vehicle_id=request["vehicle"] if request else None, restart=restart,
                               profile=self.profile, user=self.user)
        threading.Thread(target=self.attempt.run, name="rubinho-desktop").start()

    def cancel(self):
        self.restart_request = None
        if self.attempt:
            self.attempt.cancel.set()
            self.desktop_message = "Stopping the recording…"
            self.dirty = True

    def finished(self, message):
        self.mod_status = ("saved" if self.attempt.result else
                           "cancelled" if self.attempt.cancel.is_set() else "error")
        LOG.info("Desktop recording %s", self.mod_status)
        armed = self.attempt.stage in ("ready", "timing")
        self.attempt = None
        self.desktop_message = message
        self.next_library = self.next_upload = 0
        if self.restart_request and not self.closing:
            request, self.restart_request = self.restart_request, None
            self.start(request, restart=armed)

    def toggle_updates(self, enabled):
        try:
            if enabled:
                self.flag.touch()
            else:
                self.flag.unlink(missing_ok=True)
                self.pending_update = None
                self.update_status = "Automatic updates off."
            self.automatic = enabled
            self.next_update = 0
        except OSError:
            self.update_status = "Check access to the application folder, then retry."
        self.dirty = True

    def check_updates(self, manual=False):
        if not self.installed or self.pending_update or "update" in self.jobs:
            return
        self.next_update = time.monotonic() + updater.INTERVAL / 1000
        if manual:
            self.refresh()
        self.update_status = "Checking for signed updates…"

        def downloaded(pair):
            if manual or self.automatic:
                self.pending_update = pair
                self.update_status = f"Close Rubinho to install {pair[1]['version']}. Reopen to check the mod."

        def failed(error):
            self.update_status = "Update unavailable. Check your connection and retry. Current version kept."

        def found(release):
            if not manual and not self.automatic:
                return
            if release is None:
                self.update_status = f"Rubinho {updater.VERSION} is up to date."
            elif manual and not self.view.ask("Update Rubinho?",
                    f"Download {release['version']} and install it when you close Rubinho?"):
                self.update_status = f"Version {release['version']} is available."
            else:
                self.update_status = f"Downloading {release['version']}…"
                self.task("update", lambda: (updater.download(release, self.install_dir), release), downloaded, failed)

        self.task("update", updater.latest, found, failed)

    def update(self):
        while not self.inbox.empty():
            event, message = self.inbox.get()
            self.dirty = True
            if event == "call":
                message()
            elif event == "controls":
                self.control(message)
            elif event == "done":
                self.finished(message)
            elif event == "status" and self.attempt and not self.attempt.cancel.is_set():
                self.desktop_message = message

        if self.closing:
            if not self.attempt and not self.writes:
                self.view.close()
            return
        status = self.mod_status
        if self.attempt:
            status = self.attempt.stage or "connecting"
            if self.attempt.cancel.is_set():
                status = "restarting" if self.restart_request else "stopping"
        self.controls.state = (status, self.pref.upload)

        now = time.monotonic()
        if self.ready:
            if now >= self.next_scan and self.jobs.isdisjoint({"checks", "install"}):
                self.scan()
            if now >= self.next_library and self.jobs.isdisjoint({"library", "import"}):
                self.read_library()
            if (self.pref.upload and now >= self.next_upload and self.library.queue
                    and self.jobs.isdisjoint({"library", "transfer"}) and not self.library.error):
                self.send()
            if self.automatic and not self.attempt and now >= self.next_update:
                self.check_updates()
        if self.dirty:
            self.dirty = False
            self.view.render()

    def close(self):
        if not self.closing and self.privacy_unwritten and not self.view.ask("Privacy setting not saved",
                "Automatic uploads may resume next time. Close anyway? Choose No to retry in Uploads."):
            return False
        if self.manual_upload and not self.view.ask("Stop this upload?",
                "Run the upload again to resume. Completed laps will be skipped."):
            return False
        self.manual_upload = False
        self.closing = True
        self.cancel_upload.set()
        self.controls.stop.set()
        if self.attempt or self.writes:
            self.cancel()
            self.view.render()
            return False
        if self.pending_update:
            try:
                updater.apply_on_exit(*self.pending_update)
            except (OSError, ValueError):
                self.view.warn("Update failed. Current version kept. Check again later.")
        if self.log_handler:
            LOG.removeHandler(self.log_handler)
            try:
                self.log_handler.close()
            except OSError:
                pass
            self.log_handler = None
        return True


def main():
    from manager.window import run
    return run()
