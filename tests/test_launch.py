"""Exercise launch and cleanup without connecting to BeamNG."""
import ctypes
import os
import shutil
import subprocess
import unittest
from unittest.mock import Mock, patch

from bench import ai as ai_lap
from shared import telemetry


class LaunchTests(unittest.TestCase):
    def test_vehicle_queue(self):
        self.run_lua("tests/launch.lua")

    def test_mod_controls(self):
        self.run_lua("tests/recorder_mod.lua")

    def run_lua(self, path):
        # A standalone Lua 5.1 VM is optional. No game files or Python bindings are needed.
        executable = shutil.which("luajit") or shutil.which("lua5.1") or shutil.which("lua")
        if executable:
            subprocess.run([executable, path], cwd=ai_lap.HERE, check=True)
            return
        library = os.getenv("LUA51_DLL")
        if not library:
            self.skipTest("Provide LuaJIT, lua5.1 or LUA51_DLL for the vehicle queue test")
        lua = ctypes.CDLL(library)
        lua.luaL_newstate.restype = ctypes.c_void_p
        lua.lua_tolstring.restype = ctypes.c_char_p
        vm = ctypes.c_void_p(lua.luaL_newstate())
        self.assertTrue(vm)
        try:
            lua.luaL_openlibs(vm)
            if lua.luaL_loadfile(vm, path.encode()) or lua.lua_pcall(vm, 0, 0, 0):
                self.fail(lua.lua_tolstring(vm, -1, None).decode())
        finally:
            lua.lua_close(vm)

    def test_diagnostics_and_cleanup(self):
        for status, phase, seconds in [
            ("preparation timeout", "ignition", 5.01),
            ("preparation timeout", "engagement", 5.01),
            ("gearbox changed", "driving", 10),
            ("running", "driving", 15),
        ]:
            with self.subTest(status=status, phase=phase):
                client = Mock()
                client.lua.return_value = "ok"
                client.lua_json.return_value = dict(
                    t=seconds, status=status, phase=phase, speed=0, topSpeed=.15,
                    gearbox="arcade" if status == "gearbox changed" else "realistic",
                    car=dict(gear=0, rpm=0, ignition=2, engineRunning=0))
                with self.assertRaises(ai_lap.McpError) as error:
                    self.drive(client)
                self.assertIn(f"phase={phase}", str(error.exception))
                self.assertIn("ignition=2 rpm=0 engineRunning=0 gear=0", str(error.exception))
                self.assert_cleanup(client)

    def test_cancel_during_launch(self):
        client = Mock()
        client.lua.return_value = "ok"
        client.lua_json.side_effect = KeyboardInterrupt
        with self.assertRaises(KeyboardInterrupt):
            self.drive(client)
        self.assert_cleanup(client)

    def test_interrupted_start_reply_still_stops_the_vehicle(self):
        client = Mock()
        client.lua.side_effect = [KeyboardInterrupt, "ok"]
        with self.assertRaises(KeyboardInterrupt):
            self.drive(client)
        self.assert_cleanup(client)

    def assert_cleanup(self, client):
        start, stop = client.lua.call_args_list
        self.assertIn("lapLab.start", start.args[0])
        self.assertEqual(stop.args, (ai_lap.STOP,))

    @staticmethod
    def drive(client):
        args = Mock(laps=2, racing=True, aggression=1, timeout=100, label="", smooth_seam=False)
        with patch("builtins.print"):
            ai_lap.drive(args, client, dict(vehicle="sunburst2", level="gheo_interlagos"),
                         [], dict(length=4247), None, dict(info=dict(distance_m=4247)), "lap.json", None)

    def test_standing_clock_includes_preparation(self):
        trace = [dict(t=t, x=t, y=0, z=0, v=0, phase=phase, engineRunning=run, rpm=rpm)
                 for t, phase, run, rpm in [(.2, "ignition", 0, 500), (1.1, "driving", 1, 1200),
                                           (130, "driving", 1, 6500), (250, "driving", 1, 6400)]]
        standing, rolling = telemetry.split_laps(
            trace, dict(cuts=[3, 4], laps=[130, 120]), dict(vehicle="sunburst2", level="gheo_interlagos"),
            "ai", "test", "lap.json", {})
        self.assertEqual(standing["path"][0]["t"], .2)
        self.assertEqual(standing["path"][0]["engineRunning"], 0)
        self.assertEqual(standing["path"][1]["rpm"], 1200)
        self.assertEqual(standing["path"][-1]["t"], 130)
        self.assertEqual(rolling["path"][0]["t"], 0)
