"""Install the BeamNG controls and relay them through the existing local MCP server."""
import json
import tempfile
import threading
import uuid
from pathlib import Path
from zipfile import BadZipFile, ZIP_DEFLATED, ZipFile

import ai_lap

SOURCE = Path(__file__).resolve().parent / "recorder" / "mod"
NAME = "RubinhoRecorder.zip"
FILES = (
    "lua/ge/extensions/rubinhoRecorder.lua",
    "lua/ge/extensions/core/input/actions/rubinho.json",
    "ui/modules/apps/RubinhoRecorder/app.json",
    "ui/modules/apps/RubinhoRecorder/app.js",
)
MARKER = b"Rubinho Lap Recorder"
POLL = 0.15  # seconds between control checks
RETRY = 2  # seconds between connection attempts
TIMEOUT = 2  # seconds per MCP request
POLL_LUA = """
if not FS:fileExists('/lua/ge/extensions/rubinhoRecorder.lua') then return 'null' end
if not extensions.rubinhoRecorder then extensions.load('rubinhoRecorder') end
return jsonEncode(extensions.rubinhoRecorder.poll({owner}, {status}, {sharing}))
"""


def install(folder):
    if not folder.is_dir() or folder.name.lower() == "mods":
        raise ValueError("Select the active BeamNG user folder, one level above mods.")
    files = {name: (SOURCE / name).read_bytes() for name in FILES}
    mods = folder / "mods"
    mods.mkdir(exist_ok=True)
    target = mods / NAME
    update = target.exists()
    if update:
        try:
            with ZipFile(target) as old:
                if old.comment != MARKER:
                    raise ValueError(f"Different mod at {target}. Move it before installing.")
                if set(old.namelist()) == set(files) and all(old.read(k) == v for k, v in files.items()):
                    return "Rubinho controls already installed."
        except BadZipFile as error:
            raise ValueError(f"Invalid ZIP at {target}. Move it before installing.") from error
    with tempfile.TemporaryDirectory(dir=folder, prefix=".rubinho-") as stage:
        archive = Path(stage) / NAME
        with ZipFile(archive, "w", ZIP_DEFLATED) as package:
            package.comment = MARKER
            for name, content in files.items():
                package.writestr(name, content)
        if update:
            archive.replace(target)
        else:
            archive.rename(target)
    return "Rubinho controls installed. Restart BeamNG and search Controls for Rubinho."


class Controls:
    """Keep MCP timeouts off the Tk thread. The window serializes all attempts."""

    def __init__(self, notify):
        self.notify = notify
        self.owner = uuid.uuid4().hex
        self.state = ("idle", False)
        self.stop = threading.Event()
        self.enabled = threading.Event()

    def run(self):
        client = None
        previous = None
        while not self.stop.is_set():
            result = None
            if self.enabled.is_set():
                try:
                    if client is None:
                        client = ai_lap.McpClient(f"http://127.0.0.1:{ai_lap.DEFAULT_PORT}/mcp", TIMEOUT)
                        client.connect()
                    status, sharing = self.state
                    result = client.lua_json(POLL_LUA.format(
                        owner=ai_lap.lua_string(self.owner), status=ai_lap.lua_string(status),
                        sharing=json.dumps(sharing)))
                except (ai_lap.McpError, OSError, ValueError, KeyError, TypeError):
                    client = None
            if not isinstance(result, dict) or "driver" not in result:
                result = None
            if result != previous:
                self.notify(("controls", result))
            # Identical consecutive button presses are still separate events.
            previous = result if result is None else {"driver": result["driver"]}
            self.stop.wait(POLL if result else RETRY)
