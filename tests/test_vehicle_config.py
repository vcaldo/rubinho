"""Exercise both recorder entry points with simulated MCP replies and UDP packets."""
import io
import json
import math
import sys
import tempfile
import time
import unittest
from contextlib import redirect_stdout
from datetime import datetime
from pathlib import Path
from unittest.mock import patch

from bench import ai as ai_lap
import record_lap
import record_telemetry
from shared.catalog import read_lap


MODEL = "sunburst2"
NAME = "Rubinho_20261219_143312_123456"
SAVE = f"vehicles/{MODEL}/{NAME.lower()}.pc"
SHA256 = "a" * 64
ORIGINAL = f"vehicles/{MODEL}/sport_RS_DCT.pc"


class VehicleConfigTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch("manager.lap_upload.CONFIG", self.root / "sharing.json"))
        self.output = self.enterContext(redirect_stdout(io.StringIO()))
        self.udp = self.enterContext(patch("record_lap.socket.socket"))
        self.http = self.enterContext(patch("urllib.request.urlopen", side_effect=self.respond))
        clock = self.enterContext(patch("beamng.vehicle_config.datetime"))
        clock.now.return_value = datetime(2026, 12, 19, 14, 33, 12, 123456)
        self.check = dict(level="gheo_interlagos", vehicle=MODEL, vehicle_id=42,
                          configuration=ORIGINAL, pos=dict(x=0, y=0, z=0))
        self.trace = [dict(x=i*10, y=0, z=0, v=10, t=i) for i in range(3)]
        self.reference = self.root / "reference.json"
        self.reference.write_text(json.dumps(dict(info={}, path=self.trace)), encoding="utf-8")
        self.reply = dict(model=MODEL, path=SAVE, sha256=SHA256, tuning={"$fuel": 45})
        self.events = []

    def respond(self, request, timeout):
        message = json.loads(request.data)
        method = message["method"]
        if method == "tools/call":
            self.assertEqual(message["params"]["name"], "run_lua")
            answer = self.lua(message["params"]["arguments"]["code"])
            if isinstance(answer, TimeoutError):
                raise answer
            failed = isinstance(answer, ai_lap.McpError)
            text = str(answer) if failed or isinstance(answer, str) else json.dumps(answer)
            result = dict(isError=failed, content=[dict(type="text", text=text)])
        else:
            self.events.append(method)
            result = dict(tools=[dict(name="run_lua")]) if method == "tools/list" else {}
        return io.BytesIO(json.dumps(dict(result=result)).encode())

    def lua(self, code):
        if code == ai_lap.PREFLIGHT:
            return self.check
        if "package.preload" in code:
            return "true"
        if "lapLab.setScript" in code:
            self.events.append("route")
            return dict(length=20)
        if "RenderViewManagerInstance" in code:
            return "unavailable"
        if "saveNewLocalConfig" in code:
            self.events.append("save")
            self.assertIn(NAME, code)
            self.assertIn("generateThumbnail = false", code)
            self.assertIn("getConfigVehicleId()", code)
            self.assertIn("FS:fileExists", code)
            self.assertIn("hashStringSHA256", code)
            return self.reply
        if "lapLab.arm(0)" in code:
            self.events.append("arm")
            return "ok"
        if code == ai_lap.STATE or "local s = lab.state()" in code:
            return dict(status="finished", cuts=[1, 3], samples=3, laps=[2], speed=10, t=2)
        if code == ai_lap.STOP:
            return "ok"
        if "lapLab.readTrace" in code:
            return self.trace
        self.fail(f"unexpected MCP call: {code[:80]}")

    def record(self, module, *options):
        motion = module is record_lap
        folder = self.root / ("laps" if motion else "human_runs")
        args = [module.__name__, "--no-live", "--dir", str(folder), *options]
        if not motion:
            args.extend(["--reference", str(self.reference)])
        with patch.object(sys, "argv", args):
            module.main()
        return sorted(folder.glob("*.json"))

    def drive(self, *options):
        packets = []
        for i in range(940):
            angle = i * math.tau / 300.35
            data = record_lap.PACKET.pack(b"BNG1", 100*math.sin(angle), 100*math.cos(angle),
                                          0, 21, *([0]*7), 1, *([0]*9))
            packets.append((data, None))
        self.udp.return_value.recvfrom.side_effect = [*packets, KeyboardInterrupt()]
        self.udp.return_value.bind.side_effect = lambda addr: self.events.append("bind")
        with patch.object(record_lap, "time") as clock:
            clock.perf_counter.side_effect = (i / 10 for i in range(len(packets)))
            clock.monotonic.side_effect = time.monotonic
            clock.strftime.side_effect = [f"lap_{i}.json" for i in range(3)]
            return self.record(record_lap, *options)

    def test_three_laps_one_save_and_a_renamed_save_next_session(self):
        files = self.drive("--port", "4545", "--mcp-port", "30303")
        self.assertEqual(self.events[-2:], ["save", "bind"])
        self.assertEqual(self.events.count("save"), 1)
        self.udp.return_value.bind.assert_called_once_with(("127.0.0.1", 4545))
        self.assertTrue(all(call.args[0].host == "127.0.0.1:30303" for call in self.http.call_args_list))
        self.assertEqual(len(files), 3)
        self.assertIn(SAVE, self.output.getvalue())

        # The same requested timestamp can yield a distinct filename in BeamNG.
        renamed = SAVE.removesuffix(".pc") + "654321.pc"
        self.reply = dict(model=MODEL, path=renamed, sha256=SHA256, tuning={"$fuel": 45})
        human, = self.record(record_telemetry)
        self.assertEqual(self.events[-3:], ["route", "save", "arm"])
        self.assertEqual(self.events.count("initialize"), 2)
        self.assertEqual(self.events.count("save"), 2)
        self.assertIn(renamed, self.output.getvalue())
        self.assertEqual(read_lap(human)["configuration"], ORIGINAL)
        for file in [*files, human]:
            lap = read_lap(file)
            self.assertEqual(lap["vehicle"], MODEL)
            self.assertEqual(lap["vehicle_config_path"], renamed if file == human else SAVE)
            self.assertEqual(lap["vehicle_config_sha256"], SHA256)
            self.assertEqual(lap["vehicle_config_effective_tuning"], {"$fuel": 45})
            self.assertEqual(ai_lap.load_lap(file)[1]["path"], lap["path"])

    def test_motion_without_mcp_keeps_old_files_compatible(self):
        files = self.drive("--no-vehicle-save")
        self.http.assert_not_called()
        self.assertEqual(len(files), 3)
        originals = []
        for file in files:
            lap = ai_lap.load_lap(file)[1]
            self.assertEqual(set(lap), {"info", "path"})
            originals.append(lap)
            self.assertEqual(read_lap(file)["vehicle"], "Unknown")
            self.assertNotIn("vehicle_config_path", read_lap(file))
        # A second recording in the same second must not overwrite the first.
        recorded = self.drive()
        self.assertEqual(len(recorded), 6)
        self.assertEqual([ai_lap.load_lap(file)[1] for file in files], originals)
        for file, original in zip(sorted(set(recorded) - set(files)), originals, strict=True):
            saved = ai_lap.load_lap(file)[1]
            self.assertEqual(saved, dict(original, vehicle=MODEL, vehicle_config_path=SAVE,
                                         vehicle_config_sha256=SHA256,
                                         vehicle_config_effective_tuning={"$fuel": 45}))

    def test_older_wheel_telemetry_without_a_save(self):
        file, = self.record(record_telemetry)
        old = json.loads(file.read_text(encoding="utf-8"))
        del old["vehicle_config_path"]
        del old["vehicle_config_sha256"]
        del old["vehicle_config_effective_tuning"]
        file.write_text(json.dumps(old), encoding="utf-8")
        self.assertEqual(read_lap(file), old)
        self.assertEqual(ai_lap.load_lap(file)[1], old)

    def test_unconfirmed_save_never_starts_or_retries(self):
        for module in (record_lap, record_telemetry):
            for reply, message in [
                (ai_lap.McpError("new vehicle configuration not found"), "not found"),
                (ai_lap.McpError("unreadable vehicle configuration"), "unreadable"),
                (ai_lap.McpError("ambiguous vehicle save: multiple new files"), "ambiguous"),
                (ai_lap.McpError("configuration target is not the player's car"), "target"),
                (ai_lap.McpError("vehicle save failed: saveFailed"), "saveFailed"),
                (dict(model="other", path=SAVE), "does not match"),
                (dict(model=MODEL, path="vehicles/other/file.pc"), "invalid"),
                (dict(model=MODEL, path=r"C:\test.pc"), "invalid"),
                (TimeoutError(), "did not answer"),
            ]:
                with self.subTest(module=module.__name__, reply=reply):
                    self.events.clear()
                    self.reply = reply
                    with self.assertRaisesRegex(SystemExit, message):
                        self.record(module)
                    self.assertEqual(self.events.count("save"), 1)
                    self.assertNotIn("arm", self.events)
                    self.udp.assert_not_called()

    def test_preflight_failure_never_saves(self):
        for module in (record_lap, record_telemetry):
            with self.subTest(module=module.__name__):
                with patch("urllib.request.urlopen", side_effect=ConnectionRefusedError()), \
                        self.assertRaisesRegex(SystemExit, "cannot reach"):
                    self.record(module)
                for change in (dict(vehicle=""), dict(vehicle_id=None), dict(multiplayer=True), dict(busy=True)):
                    with patch.dict(self.check, change), self.assertRaises(SystemExit):
                        self.record(module)
        with patch.dict(self.check, level="elsewhere"), self.assertRaisesRegex(SystemExit, "Interlagos"):
            self.record(record_telemetry)
        self.assertNotIn("save", self.events)
        self.assertNotIn("arm", self.events)
        self.udp.assert_not_called()
