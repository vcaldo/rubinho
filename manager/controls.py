"""Optional desktop control relay. Native capture does not require MCP."""
import json
import threading
import uuid

from beamng import mcp

POLL = 0.15  # seconds between control checks
RETRY = 2  # seconds between connection attempts
TIMEOUT = 2  # seconds per MCP request
POLL_LUA = """
if MPCoreNetwork and MPCoreNetwork.isMPSession() then return 'null' end
if not FS:fileExists('/lua/ge/extensions/rubinhoRecorder.lua') then return 'null' end
if not extensions.rubinhoRecorder then extensions.load('rubinhoRecorder') end
local result = extensions.rubinhoRecorder.poll({owner}, {status}, {sharing})
result.scene = getCurrentLevelIdentifier() or ''
return jsonEncode(result)
"""


class Controls:
    """Keep MCP timeouts off the GUI thread. The window serializes all attempts."""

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
                        client = mcp.McpClient(f"http://127.0.0.1:{mcp.DEFAULT_PORT}/mcp", TIMEOUT)
                        client.connect()
                    status, sharing = self.state
                    result = client.lua_json(POLL_LUA.format(
                        owner=mcp.lua_string(self.owner), status=mcp.lua_string(status),
                        sharing=json.dumps(sharing)))
                except (mcp.McpError, OSError, ValueError, KeyError, TypeError):
                    client = None
            if not isinstance(result, dict) or "driver" not in result:
                result = None
            if result != previous:
                self.notify(("controls", result))
            # Identical consecutive button presses are still separate events.
            previous = result if result is None else {k: v for k, v in result.items() if k != "action"}
            self.stop.wait(POLL if result else RETRY)
