"""Import native laps and manage optional desktop recordings and uploads."""
import hashlib
import json
import ctypes
import os
import queue
import re
import stat
import subprocess
import sys
import tempfile
import threading
import time
import tkinter as tk
import uuid
import webbrowser
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path, PurePosixPath
from tkinter import filedialog, messagebox, simpledialog, ttk
from types import SimpleNamespace
from zipfile import ZIP_DEFLATED, ZipFile

import record_telemetry
from beamng import lab, lap_photo
from beamng.vehicle_config import PART_SOURCES, config_path
from installer import folders, setup, track as track_install
from manager import lap_upload, native_laps, recorder_update as updater
from manager.controls import Controls
from recorder import game, native as recorder_mod
from shared import telemetry
from tracks import registry

REQUEST_TIMEOUT = 4  # wall seconds per game request
UI_POLL = 100  # ms between worker message checks
IMPORT_POLL = 5000  # ms between BeamNG inbox scans
COURSE_LABELS = {registry.metadata(c)["label"]: c for c in registry.COURSES}
STAGES = {
    "positioning": "Keep the car stopped. Rubinho is moving it to the short start.",
    "setup": "Keep holding the brake while Rubinho checks the position and saves your setup.",
    "ready": "Ready to drive. Check ignition and gear, then cross the yellow line to start the clock.",
    "timing": "Lap in progress. Drive the GP circuit and cross the yellow line again to finish.",
    "saving": "Lap complete. Saving the recording and its share ZIP…",
}


class Cancelled(Exception):
    pass


SETUP_NAME = re.compile(r"Rubinho_(?:backup_)?[0-9]{8}_[0-9]{6}_[0-9]{6}")


def linked(path):
    return path.is_symlink() or bool(getattr(path.lstat(), "st_file_attributes", 0)
                                     & stat.FILE_ATTRIBUTE_REPARSE_POINT)


def setup_pair(pc):
    """Recognize legacy saves by both BeamNG labels and the generated filename."""
    model = pc.parent
    info = pc.with_name(f"info_{pc.stem}.json")
    try:
        for path in (model.parent, model, pc, info):
            if linked(path):
                return None
        raw, companion = pc.read_bytes(), info.read_bytes()
        data, meta = json.loads(raw), json.loads(companion)
        if not isinstance(data, dict) or not isinstance(meta, dict):
            return None
        label = data.get("Configuration")
        if (isinstance(label, str) and SETUP_NAME.fullmatch(label)
                and pc.stem.lower() == label.lower() and meta.get("Configuration") == label
                and data.get("model") == model.name and data.get("format") == 2
                and isinstance(data.get("parts"), dict) and data["parts"]):
            return (pc, hashlib.sha256(raw).digest()), (info, hashlib.sha256(companion).digest())
    except (OSError, ValueError, RecursionError):
        return None


def saved_setups(folder):
    vehicles = folder / "vehicles"
    if not vehicles.is_dir() or linked(vehicles):
        return []
    pairs = []
    for model in vehicles.iterdir():
        if linked(model) or not model.is_dir():
            continue
        for pc in model.glob("*.pc"):
            if pc.stem.lower().startswith("rubinho_"):
                pair = setup_pair(pc)
                if pair:
                    pairs.append(pair)
    return pairs


def remove_setups(pairs):
    removed = 0
    for pair in pairs:
        # Never expand a confirmed selection or delete a later edit.
        if setup_pair(pair[0][0]) != pair:
            continue
        for path, _ in pair:
            try:
                path.unlink()
                removed += 1
            except OSError:
                break
    return removed


def driver_names(author, history):
    if not isinstance(history, list):
        history = []
    return list(dict.fromkeys(value.strip() for value in [author, *history]
                              if isinstance(value, str) and 0 < len(value.strip()) <= 80
                              and value.strip().isprintable()))


def open_local(path):
    if os.name == "nt":
        os.startfile(path)
    else:
        subprocess.Popen(["xdg-open", str(path)])


def recordings_folder():
    if os.name == "nt":
        desktop = ctypes.create_unicode_buffer(260)
        # Use the Windows Desktop location, including a Desktop redirected to OneDrive.
        if ctypes.windll.shell32.SHGetFolderPathW(None, 0x10, None, 0, desktop) == 0:
            return Path(desktop.value) / "rubinho-laps"
    return Path.home() / "Desktop" / "rubinho-laps"


class Attempt:
    def __init__(self, notify, folder, mod=None, outbox=None, driver=None, *, vehicle_id=None,
                 restart=False, profile=registry.DEFAULT, user=None):
        self.profile = profile
        self.user = user
        self.vehicle_id = vehicle_id
        self.restart = restart
        self.driver = driver
        self.dependencies = {}
        self.mod = mod
        self.outbox = outbox
        self.notify = notify
        self.folder = folder
        self.cancel = threading.Event()
        self.token = lab.lua_string(uuid.uuid4().hex)
        self.files = {}
        self.stage = None
        self.result = None
        self.photo = None

    def checkpoint(self):
        if self.cancel.is_set():
            raise Cancelled

    def status(self, stage):
        if stage != self.stage:
            self.stage = stage
            self.notify(("status", STAGES[stage]))

    def observe(self, state):
        self.checkpoint()
        if state["status"] == "finished":
            # Start while the recorder fetches the completed trace on its own connection.
            if state.get("laps") and self.photo is None:
                self.photo = self.worker.submit(lap_photo.take, lab.DEFAULT_PORT, self.vehicle_id,
                                                time.monotonic(), self.profile.GP_GATE, self.user)
            self.status("saving")
        elif state["status"] == "running" and state.get("cuts"):
            self.status("timing")

    def vehicle_saved(self, client, vehicle):
        self.checkpoint()
        name = config_path(vehicle["vehicle"], vehicle["vehicle_config_path"])
        path = PurePosixPath(name)
        companion = str(path.with_name(f"info_{path.stem}.json"))
        # Hex carries the original bytes through the game's JSON text reply.
        assets = client.lua_json(f"""
local function readHex(path)
  local file = io.open(path, 'rb')
  if not file then return nil end
  local data = file:read('*a')
  file:close()
  return (data:gsub('.', function(byte) return ('%02x'):format(byte:byte()) end))
end
return jsonEncode({{pc = readHex({lab.lua_string(name)}),
                   info = readHex({lab.lua_string(companion)})}})
""")
        pc = bytes.fromhex(assets.get("pc") or "")
        if hashlib.sha256(pc).hexdigest() != vehicle["vehicle_config_sha256"]:
            raise ValueError("BeamNG's car setup file could not be verified for sharing")
        self.files[name] = pc
        if assets.get("info"):
            self.files[companion] = bytes.fromhex(assets["info"])
        sources = client.lua_json(PART_SOURCES)
        if sources["parts"] != json.loads(pc)["parts"]:
            raise ValueError("Saved parts differ from the active vehicle.")
        for filename, mod in (sources["mods"] or {}).items():
            path = mod.pop("path", "")
            mod["parts"] = sorted(set(mod["parts"]))
            # Only identify local archives. Never upload their contents or local paths.
            if self.mod and path.lower().startswith("/mods/") and path.lower().endswith(".zip"):
                try:
                    archive = (self.mod.parent / path[6:]).resolve()
                    if archive.is_relative_to(self.mod.parent.resolve()) and archive.name == filename:
                        with archive.open("rb") as stream:
                            mod["sha256"] = hashlib.file_digest(stream, "sha256").hexdigest()
                except OSError:
                    pass
        self.dependencies = dict(mods=sources["mods"] or {}, unresolved=sorted(sources["unknown"]))
        for key in ("model_label", "config_label"):
            if sources.get(key):
                self.dependencies[key] = sources[key]

    def publish(self, file, data):
        if self.driver:
            data.update(driver=self.driver, vehicle_dependencies=self.dependencies)
        share = file.with_name(f"{file.stem}_share.zip")
        with tempfile.TemporaryDirectory(prefix=".rubinho-", dir=file.parent) as temp:
            staged = Path(temp)
            telemetry.write_json(staged / file.name, data)
            with ZipFile(staged / share.name, "w", ZIP_DEFLATED) as archive:
                archive.write(staged / file.name, file.name)
                for name, content in self.files.items():
                    archive.writestr(name, content)
            self.checkpoint()
            (staged / share.name).rename(share)
            try:
                (staged / file.name).rename(file)
            except OSError:
                share.unlink()
                raise
        duration = lab.format_time(data["info"]["time_s"])
        self.result = f"Saved lap of {duration}\n{file}\nSetup package: {share.name}"
        if self.photo:
            view = lap_photo.save(file, self.photo.result(), share)
            self.result += f"\nPhoto: {view}"
        if self.outbox:
            self.outbox.enqueue(share)

    def run(self):
        try:
            self.folder.mkdir(parents=True, exist_ok=True)
            with tempfile.TemporaryFile(dir=self.folder):
                pass
            args = SimpleNamespace(reference=None, laps=1, no_live=True, port=lab.DEFAULT_PORT,
                                   request_timeout=REQUEST_TIMEOUT, timeout=lab.RUN_TIMEOUT,
                                   dir=self.folder)
            self.checkpoint()
            with ThreadPoolExecutor(max_workers=1) as self.worker:
                record_telemetry.record(args, self.profile.SHORT_START, desktop=self)
            message = self.result
        except Cancelled:
            message = "Recording cancelled. Stop the car before trying again."
        except (lab.McpError, ValueError, OSError) as error:
            message = retry_message(error)
        except Exception as error:
            message = f"Recording stopped. Restart Rubinho and try again.\n\n{error}"
        self.notify(("done", message))


def retry_message(error):
    detail = str(error)
    if "MCP server" in detail or "did not answer" in detail:
        action = "Open the selected track in single player, enable the MCP server and unpause."
    elif "calibrated Gheo" in detail:
        action = "Check the map and your BeamNG user folder. Use Get Map for the release page."
    elif "active" in detail or "other Rubinho" in detail:
        action = "Close the other recorder or finish the AI test, then try again."
    elif isinstance(error, OSError):
        action = "Check that the recordings folder is writable and the drive has free space."
    else:
        action = "Load the selected track, choose your car, unpause and hold the brake before retrying."
    return f"{action}\n\n{detail}"


class RecorderWindow:
    profile = registry.DEFAULT

    def __init__(self, root):
        self.root = root
        self.inbox = queue.SimpleQueue()
        self.folder = recordings_folder()
        self.workers = {}
        settings = setup.preferences()
        selected = folders.selected(settings)
        self.manual = bool(selected)
        detected = selected or folders.detect()
        self.user = tk.StringVar(value=str(detected or ""))
        self.author = tk.StringVar(value=settings.get("author", ""))
        self.upload = tk.BooleanVar(value=settings.get("upload", True))
        self.upload_status = tk.StringVar()
        self.attempt = None
        self.closing = False
        self.restart_request = None
        self.game_driver = ""
        self.controls = Controls(self.inbox.put)
        self.mod_status = "idle"
        self.game_status = tk.StringVar()
        self.track_status = tk.StringVar()
        self.recorder_status = tk.StringVar()
        self.profile = next((c for c in registry.COURSES
                             if settings.get("course") == [c.LEVEL, c.LAYOUT]), registry.DEFAULT)
        if detected and not settings.get("course"):
            self.profile = next((c for c in registry.COURSES
                                 if any(track_install.candidates(Path(detected), c))), self.profile)
        self.selection = tk.StringVar(value=registry.metadata(self.profile)["label"])
        self.selection.trace_add("write", self.select_course)
        self.user.trace_add("write", self.check_installation)
        self.check_installation()
        root.title(f"Rubinho Lap Recorder {updater.VERSION}")
        root.minsize(660, 480)
        root.protocol("WM_DELETE_WINDOW", self.close)

        panel = ttk.Frame(root, padding=22)
        panel.pack(fill="both", expand=True)
        course = ttk.Frame(panel)
        course.pack(fill="x")
        ttk.Label(course, text="Track", font=("Segoe UI", 15, "bold")).pack(side="left")
        self.selector = ttk.Combobox(course, textvariable=self.selection, values=list(COURSE_LABELS),
                                     state="readonly", width=28)
        self.selector.pack(side="left", padx=12)
        self.map_button = ttk.Button(course, text="Get Map", command=lambda: webbrowser.open(self.profile.DISTRIBUTION))
        self.map_button.pack(side="left")
        self.zip_button = ttk.Button(course, text="Install Map ZIP…", command=self.install_map)
        self.zip_button.pack(side="left", padx=5)
        ttk.Label(panel, wraplength=565, text=(
            "Use the mod alone in single player. Rubinho imports laps from all supported tracks.\n"
            "For desktop short starts, select the loaded track, enable MCP and hold the brake."
        )).pack(anchor="w", pady=(8, 16))

        ttk.Label(panel, text="Active BeamNG user folder (above mods)").pack(anchor="w")
        location = ttk.Frame(panel)
        location.pack(fill="x", pady=(4, 8))
        ttk.Entry(location, textvariable=self.user, state="readonly").pack(side="left", fill="x", expand=True)
        self.browse = ttk.Button(location, text="Browse...", command=self.choose)
        self.browse.pack(side="left", padx=5)
        self.mod_button = ttk.Button(location, text="Install Mod", command=self.install_mod)
        self.mod_button.pack(side="left", padx=5)
        self.mod_check_button = ttk.Button(location, text="Check Mod", command=self.check_mod)
        self.mod_check_button.pack(side="left")
        ttk.Label(panel, textvariable=self.recorder_status, wraplength=565).pack(anchor="w")
        ttk.Label(panel, textvariable=self.track_status, wraplength=565).pack(anchor="w")
        sharing = ttk.Frame(panel)
        sharing.pack(fill="x", pady=(18, 5))
        ttk.Label(sharing, text="Fallback driver").pack(side="left")
        self.authors = driver_names(self.author.get(), settings.get("authors"))
        self.name = ttk.Combobox(sharing, textvariable=self.author, values=self.authors, width=24)
        self.name.pack(side="left", padx=8)
        self.share = ttk.Checkbutton(sharing, text="Publish laps and photos to rubinho.dibre.fun",
                                     variable=self.upload, command=self.change_sharing)
        self.share.pack(side="left")
        ttk.Label(panel, textvariable=self.game_status, wraplength=565).pack(anchor="w")
        ttk.Label(panel, wraplength=565, text=(
            "Publishing shares your name, telemetry, setup, mods list and finish photo. "
            "If the external view fails, the photo may include the in-game HUD."
        )).pack(anchor="w", pady=(0, 18))
        buttons = ttk.Frame(panel)
        buttons.pack(anchor="w")
        self.record_button = ttk.Button(buttons, text="Record Lap", command=self.start)
        self.record_button.pack(side="left")
        self.cancel_button = ttk.Button(buttons, text="Cancel", command=self.cancel, state="disabled")
        self.cancel_button.pack(side="left", padx=8)
        ttk.Button(buttons, text="Open recordings folder", command=self.open_folder).pack(side="left")

        self.cleanup_button = ttk.Button(buttons, text="Clean Up Saved Setups", command=self.cleanup)
        self.cleanup_button.pack(side="left", padx=8)

        tools = ttk.Frame(panel)
        tools.pack(anchor="w", pady=(8, 0))
        self.uploading_folder = False
        self.batch = ttk.Button(tools, text="Upload All Laps", command=self.upload_folder)
        self.batch.pack(side="left")
        ttk.Button(tools, text="Open Logs", command=self.open_logs).pack(side="left", padx=8)

        self.message = tk.StringVar()
        ttk.Label(panel, textvariable=self.message, wraplength=565).pack(anchor="w", pady=(16, 0))
        ttk.Label(panel, textvariable=self.upload_status, wraplength=565).pack(anchor="w", pady=6)
        self.pending_update = None
        self.checking = False
        self.installed = getattr(sys, "frozen", False) and Path(sys.executable).name == updater.APP
        if self.installed:
            self.update_controls(panel)
        if self.upload.get():
            for author in set(lap_upload.pending_drivers(self.folder, lap_upload.DEFAULT_SERVER)):
                self.worker(author)
            if self.author.get().strip():
                self.worker()
        threading.Thread(target=self.controls.run, daemon=True).start()
        self.importing = False
        self.import_errors = set()
        root.after(0, self.scan_native)
        root.after(UI_POLL, self.update)

    def scan_native(self):
        self.root.after(IMPORT_POLL, self.scan_native)
        if self.importing or self.attempt or self.uploading_folder or not self.user.get():
            return
        user = Path(self.user.get()).resolve()
        sources = [p for p in native_laps.pending(user) if p not in self.import_errors]
        if not sources:
            return
        fallback = self.author.get().strip()
        worker = self.worker if self.upload.get() else None
        self.importing = True
        self.busy(True)

        def transfer():
            messages, errors = [], []
            for source in sources:
                try:
                    result = native_laps.import_one(user, source, self.folder, fallback, worker)
                    if result:
                        messages.append(result)
                except Exception:
                    lap_upload.LOG.exception("Could not import %s", source)
                    errors.append(source)
            self.inbox.put(("native", (messages, errors)))

        threading.Thread(target=transfer).start()

    def update_controls(self, panel):
        self.install_dir = Path(sys.executable).parent
        self.flag = self.install_dir / updater.FLAG
        self.automatic = tk.BooleanVar(value=self.flag.is_file())
        self.update_status = tk.StringVar(value="Updates install when you close Rubinho.")
        ttk.Separator(panel).pack(fill="x", pady=10)
        row = ttk.Frame(panel)
        row.pack(fill="x")
        ttk.Checkbutton(row, text="Automatically update Rubinho", variable=self.automatic,
                        command=self.toggle_updates).pack(side="left")
        self.check_button = ttk.Button(row, text="Check for Rubinho updates", command=lambda: self.check_updates(True))
        self.check_button.pack(side="right")
        ttk.Label(panel, textvariable=self.update_status, wraplength=565).pack(anchor="w", pady=5)
        failed = self.install_dir / (updater.APP + ".update-failed")
        if failed.exists():
            self.update_status.set("Last update failed. Close other copies and check for updates again.")
            try:
                failed.unlink()
            except OSError:
                pass
        self.root.after(1500, self.periodic_check)

    def toggle_updates(self):
        try:
            if self.automatic.get():
                self.flag.touch()
                self.check_updates()
            else:
                self.flag.unlink(missing_ok=True)
                self.pending_update = None
                self.update_status.set("Automatic updates off.")
        except OSError:
            self.automatic.set(self.flag.is_file())
            self.update_status.set("Cannot change preferences. Check installation folder permissions.")

    def periodic_check(self):
        if self.automatic.get() and not self.attempt:
            self.check_updates()
        self.root.after(updater.INTERVAL, self.periodic_check)

    def check_updates(self, manual=False):
        if manual:
            self.check_mod()
        if self.checking or self.pending_update:
            return
        self.checking = True
        self.check_button.state(["disabled"])
        self.update_status.set("Checking for updates…")
        self.update_task("release", manual, updater.latest)

    def update_task(self, event, manual, operation):
        def run():
            try:
                result = operation()
            except Exception:
                self.inbox.put(("update_error", (manual, None)))
                return
            self.inbox.put((event, (manual, result)))

        threading.Thread(target=run, daemon=True).start()

    def update_result(self, event, manual, result):
        if not manual and not self.automatic.get():
            self.update_status.set("Automatic updates off.")
        elif event == "update_error":
            self.update_status.set("Could not verify or download the update. Current version kept.")
        elif event == "release" and result is None:
            self.update_status.set(f"Rubinho manager {updater.VERSION} is up to date.")
        elif event == "release":
            name = result["version"]
            if not manual or messagebox.askyesno("Update Rubinho",
                    f"Download version {name} and install it when you close Rubinho?", parent=self.root):
                self.update_status.set(f"Downloading Rubinho {name}…")
                self.update_task("downloaded", manual,
                                 lambda: (updater.download(result, self.install_dir), result))
                return
            self.update_status.set(f"Rubinho manager {name} is available.")
        else:
            self.pending_update = result
            self.update_status.set(f"Close Rubinho to install manager {result[1]['version']}. "
                                   "Reopen Rubinho to check the mod.")
        self.checking = False
        self.check_button.state(["!disabled"])

    def change_sharing(self):
        # Native sessions can start while the manager stays open for uploads.
        try:
            self.save_native_preference()
        except OSError as error:
            self.upload.set(not self.upload.get())
            messagebox.showwarning("Publishing", f"Could not save your choice. {error}", parent=self.root)

    def save_native_preference(self):
        if self.user.get() and (Path(self.user.get()) / "mods" / recorder_mod.NAME).is_file():
            native_laps.preference(Path(self.user.get()), self.upload.get())

    def save_settings(self):
        setup.SETTINGS.parent.mkdir(parents=True, exist_ok=True)
        self.authors = driver_names(self.author.get(), self.authors)
        self.name.configure(values=self.authors)
        data = dict(author=self.author.get().strip(), authors=self.authors, upload=self.upload.get(),
                    folder=self.user.get() if self.manual else "", course=[self.profile.LEVEL, self.profile.LAYOUT])
        tmp = setup.SETTINGS.with_suffix(".tmp")
        tmp.write_text(json.dumps(data), encoding="utf-8")
        tmp.replace(setup.SETTINGS)
        self.save_native_preference()

    def choose(self):
        folder = filedialog.askdirectory(title="Select BeamNG's active user folder (above mods)",
                                         mustexist=True)
        if folder:
            path = Path(folder)
            self.user.set(str(path.parent if path.name.lower() == "mods" else path))
            self.manual = True

    def select_course(self, *_):
        self.profile = COURSE_LABELS[self.selection.get()]
        self.check_track()

    def install_map(self):
        if not self.user.get():
            self.choose()
        if not self.user.get():
            return
        path = filedialog.askopenfilename(title=f"Choose the original {self.profile.NAME} ZIP",
                                          filetypes=[("BeamNG map ZIP", "*.zip")])
        if path:
            try:
                target = track_install.install(Path(self.user.get()), Path(path), self.profile)
                self.message.set(f"Map verified at {target}.")
                self.check_track()
            except (OSError, ValueError, game.GameOpenError) as error:
                self.message.set(str(error))
                messagebox.showwarning("Install Map", str(error), parent=self.root)

    def check_installation(self, *_):
        self.check_mod()
        self.check_track()

    def check_track(self):
        if self.user.get():
            try:
                path = track_install.check(Path(self.user.get()), self.profile)
                self.track_status.set(f"Verified {self.profile.MAP_VERSION} · {path.name} by GheoLei")
            except (OSError, ValueError) as error:
                self.track_status.set(f"{error} Use Get Map for the release page.")
        else:
            self.track_status.set("Choose the active user folder shown in the BeamNG launcher.")

    def check_mod(self):
        folder = Path(self.user.get()) if self.user.get() else None
        present = False
        if folder:
            status = recorder_mod.check(folder)
            hint = " Close BeamNG and its launcher, then click Install Mod." if status.can_install else ""
            self.recorder_status.set(status.message + hint)
            try:
                present = (folder / "mods" / recorder_mod.NAME).is_file()
            except OSError:
                pass
        else:
            self.recorder_status.set("")
        if present:
            # The poller reports a name only when it changes. Keep it on reinstall.
            if not self.controls.enabled.is_set():
                self.game_status.set("Waiting for BeamNG. Enable MCP and the Rubinho mod.")
                self.controls.enabled.set()
        else:
            self.game_driver = ""
            self.game_status.set("Install the mod to use BeamNG controls and player name.")
            self.controls.enabled.clear()

    def install_mod(self):
        if not self.user.get():
            self.choose()
        if self.user.get():
            try:
                self.message.set(recorder_mod.install(Path(self.user.get())))
                self.check_installation()
                self.save_settings()
            except game.GameOpenError as error:
                self.message.set(str(error))
                messagebox.showwarning("Install Mod", str(error), parent=self.root)
            except (OSError, ValueError) as error:
                self.message.set(f"Mod installation failed. {error}")

    def worker(self, author=None):
        author = author or self.author.get().strip()
        if author not in self.workers:
            args = SimpleNamespace(server=lap_upload.DEFAULT_SERVER, author=author, dir=self.folder)
            worker = lap_upload.Outbox(args, lambda text: self.inbox.put(("upload", text)), "human_")
            worker.start()
            self.workers[author] = worker
        return self.workers[author]

    def busy(self, active):
        for control in (self.record_button, self.map_button, self.zip_button, self.selector,
                        self.mod_button, self.mod_check_button, self.browse, self.name, self.share,
                        self.cleanup_button, self.batch):
            control.state(["disabled" if active else "!disabled"])

    def cleanup(self):
        if self.attempt is not None:
            return
        if not self.user.get():
            self.choose()
        if not self.user.get():
            return
        folder = Path(self.user.get())
        try:
            pairs = saved_setups(folder)
        except OSError as error:
            self.message.set(f"Could not list setups. {error}")
            return
        count = 2 * len(pairs)
        if not count:
            self.message.set("No verified Rubinho setups found.")
            return
        if messagebox.askyesno("Clean Up Saved Setups",
                f"Delete {count} files for {len(pairs)} Rubinho setups (including backups) "
                f"from {folder / 'vehicles'}?\n\n"
                "Lap recordings and share ZIPs will stay intact. To replay a lap, "
                "you may need to restore its setup from the ZIP.",
                parent=self.root, default=messagebox.NO):
            removed = remove_setups(pairs)
            self.message.set(f"Deleted {removed} of {count} files. Skipped {count - removed}.")

    def control(self, request):
        if not self.controls.enabled.is_set():
            return
        names = driver_names(request.get("driver") if request else None, [])
        self.game_driver = names[0] if names else ""
        if not request:
            self.restart_request = None
            self.game_status.set("Native recording needs no MCP. Enable MCP for desktop controls.")
            return
        self.game_status.set("BeamNG connected • Driver: " + (self.game_driver or "using fallback"))
        if request.get("problem"):
            self.game_status.set(request["problem"])
            if request.get("action") != "cancel":
                return
        if request.get("level") and not self.attempt:
            try:
                profile = registry.resolve(request["level"], request.get("layout"))
            except ValueError:
                self.game_status.set("Unsupported track or layout.")
                return
            if self.profile is not profile:
                self.selection.set(registry.metadata(profile)["label"])
        action = request.get("action")
        if not action or self.closing:
            return
        if action == "cancel":
            self.cancel()
        elif (action in ("record", "restart") and type(request.get("vehicle")) is int
              and not self.uploading_folder):
            if self.attempt is None:
                self.start(request)
            elif action == "restart" and self.attempt.vehicle_id in (None, request["vehicle"]):
                self.cancel()
                self.restart_request = request

    def start(self, request=None, *, restart=False):
        if self.attempt is not None or self.importing:
            return
        answer = self.game_driver or self.author.get().strip()
        if not answer and not request:
            answer = simpledialog.askstring("Record Lap", "Driver name", parent=self.root)
        if answer is None:
            return
        author = answer.strip()
        if not author or len(author) > 80 or not author.isprintable():
            self.mod_status = "name"
            self.message.set("Enter a driver name (1–80 printable characters).")
            return
        if not self.game_driver:
            self.author.set(author)
        if not self.user.get():
            self.choose()
        if not self.user.get():
            return
        try:
            mod = track_install.check(Path(self.user.get()), self.profile)
        except (OSError, ValueError) as error:
            self.mod_status = "error"
            self.message.set(f"{error} Use Get Map for the release page.")
            return
        try:
            self.save_settings()
        except OSError as error:
            self.mod_status = "error"
            self.message.set(f"Could not save settings. {error}")
            return
        self.message.set("Connecting to BeamNG…")
        self.busy(True)
        self.cancel_button.state(["!disabled"])
        self.attempt = Attempt(self.inbox.put, self.folder, mod,
                               self.worker(author) if self.upload.get() else None, author,
                               vehicle_id=request["vehicle"] if request else None, restart=restart,
                               profile=self.profile, user=Path(self.user.get()))
        threading.Thread(target=self.attempt.run).start()

    def cancel(self):
        self.restart_request = None
        if self.attempt is not None:
            self.attempt.cancel.set()
            self.cancel_button.state(["disabled"])
            self.message.set("Stopping the recording…")

    def close(self):
        if self.uploading_folder and not messagebox.askyesno(
                "Upload All Laps", "Stop the folder upload and close Rubinho? "
                "Run Upload All Laps again to resume.", parent=self.root, default=messagebox.NO):
            return
        if self.attempt is None:
            if not self.author.get().strip() or driver_names(self.author.get(), []):
                try:
                    self.save_settings()
                except OSError as error:
                    messagebox.showwarning("Could not save settings", str(error), parent=self.root)
            if self.pending_update:
                try:
                    updater.apply_on_exit(*self.pending_update)
                except (OSError, ValueError):
                    messagebox.showwarning("Update failed", "Current version kept. Try again later.",
                                           parent=self.root)
            self.controls.stop.set()
            self.root.destroy()
        else:
            self.closing = True
            self.cancel()

    def open_logs(self):
        try:
            open_local(lap_upload.LOG_FILE)
        except OSError as error:
            self.message.set(f"Could not open {lap_upload.LOG_FILE}. {error}")

    def upload_folder(self):
        try:
            files = lap_upload.folder_files(self.folder) if self.folder.exists() else []
        except OSError as error:
            self.message.set(f"Cannot read recordings. {error}")
            return
        if not files:
            self.message.set("No recordings found.")
            return
        fallback = self.author.get().strip()
        if not messagebox.askyesno("Upload All Laps",
                f"Check {len(files)} recordings in {self.folder} and publish missing laps "
                "to rubinho.dibre.fun?\n\nThis includes private laps, driver names, telemetry, "
                "photos and saved setups. Recorded names are preserved. "
                + (f"Laps without a name will use {fallback}." if fallback else
                   "Laps without a name will be reported as failed."),
                default=messagebox.NO, parent=self.root):
            return
        self.busy(True)
        self.uploading_folder = True
        self.message.set("Checking recordings against the server...")

        def upload():
            try:
                result = lap_upload.publish_folder(files, fallback,
                    lambda text: self.inbox.put(("upload", text)))
            except Exception:
                lap_upload.LOG.exception("Folder upload stopped")
                result = "Folder upload interrupted."
            self.inbox.put(("batch", result))

        threading.Thread(target=upload, daemon=True).start()

    def open_folder(self):
        try:
            self.folder.mkdir(parents=True, exist_ok=True)
            open_local(self.folder)
        except OSError as error:
            self.message.set(f"Could not open {self.folder}.\n{error}")

    def update(self):
        while not self.inbox.empty():
            event, message = self.inbox.get()
            if event in ("release", "downloaded", "update_error"):
                self.update_result(event, *message)
            elif event == "controls":
                self.control(message)
            elif event == "native":
                messages, errors = message
                self.import_errors.update(errors)
                self.importing = False
                self.busy(False)
                if errors:
                    self.message.set("Some native files could not be imported. See Open Logs. Restart to retry.")
                elif messages:
                    self.message.set(f"{len(messages)} new lap(s). {messages[-1]}")
            elif event == "batch":
                self.uploading_folder = False
                self.busy(False)
                self.upload_status.set("")
                self.message.set(message + " See Open Logs for details.")
            elif event == "upload":
                lap_upload.LOG.info("%s", message)
                self.upload_status.set(message)
            elif event == "done":
                lap_upload.LOG.info("Recording: %s", message)
                self.mod_status = ("saved" if self.attempt.result else
                                   "cancelled" if self.attempt.cancel.is_set() else "error")
                armed = self.attempt.stage in ("ready", "timing")
                self.attempt = None
                if self.closing:
                    self.close()
                    return
                self.busy(False)
                self.cancel_button.state(["disabled"])
                self.message.set(message)
                if self.restart_request:
                    request, self.restart_request = self.restart_request, None
                    self.start(request, restart=armed)
            elif not self.attempt.cancel.is_set():
                self.message.set(message)
        status = self.mod_status
        if self.attempt:
            status = self.attempt.stage or "connecting"
            if self.attempt.cancel.is_set():
                status = "restarting" if self.restart_request else "stopping"
        elif self.uploading_folder:
            status = "busy"
        self.controls.state = (status, self.upload.get())
        self.root.after(UI_POLL, self.update)


def main():
    root = tk.Tk()
    try:
        lap_upload.start_log()
        lap_upload.LOG.info("Rubinho %s started", updater.VERSION)
    except OSError as error:
        messagebox.showwarning("Logging unavailable", str(error), parent=root)
    RecorderWindow(root)
    root.mainloop()


if __name__ == "__main__":
    main()
