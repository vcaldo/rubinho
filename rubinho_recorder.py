"""Double-click recorder for the Gheo Interlagos GP short start."""
import hashlib
import ctypes
import os
import queue
import tempfile
import threading
import tkinter as tk
import uuid
from pathlib import Path, PurePosixPath
from tkinter import ttk
from types import SimpleNamespace
from zipfile import ZIP_DEFLATED, ZipFile

import ai_lap
import record_telemetry
import telemetry
from vehicle_config import config_path

SHORT_START = 1080  # m before the GP line
REQUEST_TIMEOUT = 4  # wall seconds per game request
UI_POLL = 100  # ms between worker message checks
STAGES = {
    "positioning": "Keep the car stopped. Rubinho is moving it to the short start.",
    "setup": "Keep holding the brake while Rubinho checks the position and saves your setup.",
    "ready": "Ready to drive. Check ignition and gear, then cross the yellow line to start the clock.",
    "timing": "Lap in progress. Drive the GP circuit and cross the yellow line again to finish.",
    "saving": "Lap complete. Saving the recording and its share ZIP…",
}


class Cancelled(Exception):
    pass


def recordings_folder():
    if os.name == "nt":
        desktop = ctypes.create_unicode_buffer(260)
        # Use the Windows Desktop location, including a Desktop redirected to OneDrive.
        if ctypes.windll.shell32.SHGetFolderPathW(None, 0x10, None, 0, desktop) == 0:
            return Path(desktop.value) / "rubinho-laps"
    return Path.home() / "Desktop" / "rubinho-laps"


class Attempt:
    def __init__(self, notify, folder):
        self.notify = notify
        self.folder = folder
        self.cancel = threading.Event()
        self.token = ai_lap.lua_string(uuid.uuid4().hex)
        self.files = {}
        self.stage = None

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
return jsonEncode({{pc = readHex({ai_lap.lua_string(name)}),
                   info = readHex({ai_lap.lua_string(companion)})}})
""")
        pc = bytes.fromhex(assets.get("pc") or "")
        if hashlib.sha256(pc).hexdigest() != vehicle["vehicle_config_sha256"]:
            raise ValueError("BeamNG's car setup file could not be verified for sharing")
        self.files[name] = pc
        if assets.get("info"):
            self.files[companion] = bytes.fromhex(assets["info"])

    def publish(self, file, data):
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
        duration = ai_lap.format_time(data["info"]["time_s"])
        self.result = f"Saved lap of {duration}\n{file}\n\nSend {share.name} to share the lap and car setup."

    def run(self):
        try:
            self.folder.mkdir(parents=True, exist_ok=True)
            with tempfile.TemporaryFile(dir=self.folder):
                pass
            args = SimpleNamespace(reference=None, laps=1, no_live=True, port=ai_lap.DEFAULT_PORT,
                                   request_timeout=REQUEST_TIMEOUT, timeout=ai_lap.RUN_TIMEOUT,
                                   dir=self.folder)
            self.checkpoint()
            record_telemetry.record(args, SHORT_START, desktop=self)
            message = self.result
        except Cancelled:
            message = "Recording cancelled. Stop the car before trying again."
        except (ai_lap.McpError, ValueError, OSError) as error:
            message = retry_message(error)
        except Exception as error:
            message = f"Recording stopped. Restart Rubinho and try again.\n\n{error}"
        self.notify(("done", message))


def retry_message(error):
    detail = str(error)
    if "MCP server" in detail or "did not answer" in detail:
        action = "Open Gheo Interlagos in single player, enable the MCP server and unpause."
    elif "calibrated Gheo" in detail:
        action = "Install the matching Gheo_Interlagos.zip from your friend. See START HERE.txt."
    elif "active" in detail or "other Rubinho" in detail:
        action = "Close the other recorder or finish the AI test, then try again."
    elif isinstance(error, OSError):
        action = "Check that the recordings folder is writable and the drive has free space."
    else:
        action = "Load Gheo Interlagos, choose your car, unpause and hold the brake before retrying."
    return f"{action}\n\n{detail}"


class RecorderWindow:
    def __init__(self, root):
        self.root = root
        self.inbox = queue.SimpleQueue()
        self.folder = recordings_folder()
        self.attempt = None
        self.closing = False
        root.title("Rubinho Lap Recorder")
        root.minsize(630, 290)
        root.protocol("WM_DELETE_WINDOW", self.close)

        panel = ttk.Frame(root, padding=22)
        panel.pack(fill="both", expand=True)
        ttk.Label(panel, text="Gheo Interlagos · GP lap", font=("Segoe UI", 16, "bold")).pack(anchor="w")
        ttk.Label(panel, wraplength=565, text=(
            "Load Gheo Interlagos in single player and choose your car and setup.\n"
            "Turn on Options → Advanced → Enable MCP server in BeamNG.\n"
            "Keep the game unpaused. Stop the car and hold the brake before recording."
        )).pack(anchor="w", pady=(8, 16))

        buttons = ttk.Frame(panel)
        buttons.pack(anchor="w")
        self.record_button = ttk.Button(buttons, text="Record lap", command=self.start)
        self.record_button.pack(side="left")
        self.cancel_button = ttk.Button(buttons, text="Cancel", command=self.cancel, state="disabled")
        self.cancel_button.pack(side="left", padx=8)
        ttk.Button(buttons, text="Open recordings folder", command=self.open_folder).pack(side="left")

        self.message = tk.StringVar(value="Ready when your car is stopped.")
        ttk.Label(panel, textvariable=self.message, wraplength=565).pack(anchor="w", pady=(16, 0))
        root.after(UI_POLL, self.update)

    def start(self):
        if self.attempt is not None:
            return
        self.message.set("Connecting to BeamNG…")
        self.record_button.state(["disabled"])
        self.cancel_button.state(["!disabled"])
        self.attempt = Attempt(self.inbox.put, self.folder)
        threading.Thread(target=self.attempt.run).start()

    def cancel(self):
        if self.attempt is not None:
            self.attempt.cancel.set()
            self.cancel_button.state(["disabled"])
            self.message.set("Stopping the recording…")

    def close(self):
        if self.attempt is None:
            self.root.destroy()
        else:
            self.closing = True
            self.cancel()

    def open_folder(self):
        try:
            self.folder.mkdir(parents=True, exist_ok=True)
            os.startfile(self.folder)
        except OSError as error:
            self.message.set(f"Could not open {self.folder}.\n{error}")

    def update(self):
        while not self.inbox.empty():
            event, message = self.inbox.get()
            if event == "done":
                self.attempt = None
                if self.closing:
                    self.root.destroy()
                    return
                self.record_button.state(["!disabled"])
                self.cancel_button.state(["disabled"])
                self.message.set(message)
            elif not self.attempt.cancel.is_set():
                self.message.set(message)
        self.root.after(UI_POLL, self.update)


def main():
    root = tk.Tk()
    RecorderWindow(root)
    root.mainloop()


if __name__ == "__main__":
    main()
