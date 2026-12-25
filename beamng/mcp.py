"""Minimal transport for BeamNG's single-player MCP server."""
import json
import socket
import urllib.error
import urllib.request

DEFAULT_PORT = 29292            # the game's MCP port, unless it was changed with -mcpport


class McpError(RuntimeError):
    pass


class McpClient:
    """Minimal MCP client for the game's server: JSON-RPC over HTTP POST, one JSON reply each."""

    def __init__(self, url, timeout):
        self.url, self.timeout, self.next_id = url, timeout, 0

    def _post(self, message):
        request = urllib.request.Request(
            self.url, json.dumps(message, ensure_ascii=False).encode("utf-8"),
            {"Content-Type": "application/json", "Accept": "application/json"})
        try:
            with urllib.request.urlopen(request, timeout=self.timeout) as response:
                return response.read()
        except urllib.error.URLError as error:
            reason = error.reason
        except OSError as error:        # reset or timeout while reading the answer
            reason = error
        if isinstance(reason, socket.timeout):
            raise McpError(f"the game accepted the connection but did not answer within {self.timeout:g} s. "
                           "BeamMP switches the MCP server off on purpose while you are connected to a "
                           "server: leave the server and load the track in single player. If you are "
                           "already in single player, check that the game is not stuck loading.")
        raise McpError(f"cannot reach the game's MCP server at {self.url} ({reason}). "
                       "Is BeamNG running with Options > Advanced > Enable MCP server on?")

    def request(self, method, params=None):
        self.next_id += 1
        message = {"jsonrpc": "2.0", "id": self.next_id, "method": method}
        if params is not None:
            message["params"] = params
        reply = json.loads(self._post(message))
        if "error" in reply:
            raise McpError(f"{method}: {reply['error'].get('message')}")
        return reply["result"]

    def connect(self):
        self.request("initialize", {"protocolVersion": "2025-06-18", "capabilities": {},
                                    "clientInfo": {"name": "rubinho-ai-lap", "version": "1.0"}})
        self._post({"jsonrpc": "2.0", "method": "notifications/initialized"})
        tools = {tool["name"] for tool in self.request("tools/list")["tools"]}
        if "run_lua" not in tools:
            raise McpError("this game's MCP server has no run_lua tool, which this script needs")

    def tool(self, name, **arguments):
        result = self.request("tools/call", {"name": name, "arguments": arguments})
        text = "".join(part.get("text", "") for part in result.get("content", []))
        if result.get("isError"):
            raise McpError(f"{name}: {text}")
        return text

    def lua(self, code):
        """Run Lua in the game's GE VM and return tostring() of what the chunk returns."""
        return self.tool("run_lua", code=code)

    def lua_json(self, code):
        text = self.lua(code)
        try:
            return json.loads(text)
        except ValueError:
            raise McpError(f"unexpected answer from the game: {text[:200]!r}")


def lua_string(text):
    """A Lua long-bracket string that holds `text` exactly."""
    level = 0
    while f"]{'=' * level}]" in text:
        level += 1
    bar = "=" * level
    return f"[{bar}[\n{text}]{bar}]"     # the newline right after the opening bracket is skipped
