"""Exercise the file and HTTP boundary without a running game or installed mod."""
import json
import math
import shutil
import subprocess
import tempfile
import threading
import unittest
import urllib.error
import urllib.parse
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest.mock import Mock, patch

from bench import ai as ai_lap
import record_telemetry
from beamng import lab
from shared import telemetry
from dashboard.__main__ import handler
from shared.catalog import WHEELS, ROOT, analyse, find_events, read_lap, section_times, summary
from tracks.interlagos import Track, load_track


CHECK = {"level": "gheo_interlagos", "vehicle": "test-car", "vehicle_id": 11}
SAMPLE_SIGNALS = telemetry.SIGNAL_UNITS | telemetry.INPUT_UNITS


def frame(t, y=0, material="ASPHALT"):
    return dict(x=t * 20, y=y, z=1, t=t, v=20, gear=3, gearbox="realistic",
                wheels={name: dict(x=t * 20, y=y, z=1, width=.2, load=100, surface=material)
                        for name in WHEELS})


def simulated():
    trace = [frame(2), frame(2.05, 0, "RUMBLE_STRIP"), frame(2.1, 7), frame(2.15, 7), frame(2.2)]
    state = dict(cuts=[1, 5], laps=[.2])
    return next(telemetry.split_laps(trace, state, CHECK, "human", "human_test", "test.json", trace[0]))


def driver_frames():
    frames = [frame(t) for t in (3, 3.02, 3.04, 3.06, 3.3, 3.32)]
    for p in frames:
        p.update(throttleInput=.75, throttle=.5, brakeInput=.3, brake=.25,
                 clutchInput=0, clutch=1, parkingbrakeInput=0, parkingbrake=0,
                 steeringInput=-.4, steeringApplied=-.2, steeringDeg=-54,
                 gLong=-.7, gLat=-.8, gVert=1, gear=3, rpm=5100, yawRate=-.3,
                 absActive=1, tcsActive=0)
        p["wheels"]["FL"]["wheelSpeed"] = 19.12345
        p["wheels"]["FL"]["steerDeg"] = -7.5
    frames[1].update(dict.fromkeys(SAMPLE_SIGNALS, 0))
    frames[1]["gear"] = 0
    frames[1]["wheels"]["FL"].update(wheelSpeed=0, steerDeg=0, load=0)
    frames[2].update(rpm=math.nan, steeringInput=-math.inf, absActive=None, brakeInput=math.inf)
    frames[2]["wheels"]["FL"].update(wheelSpeed=math.nan, steerDeg=None)
    del frames[2]["gLong"]
    return frames


def circuit():
    # A straight travelling east between stripes at y = -5 and y = 5, then a return well above it.
    sections = [[x, -5, x, 5, 1] for x in range(90)]
    sections += [[89, 55, 89, 45, 1], [0, 55, 0, 45, 1]]
    return Track(sections)


class CaptureTests(unittest.TestCase):
    def test_track_warning_matches_four_wheel_rule_and_shared_crossing(self):
        client = Mock()
        monitor = record_telemetry.TrackWarnings(client, circuit(), "'session'", None)
        partial = frame(1.02, 7)
        partial["wheels"]["FL"]["load"] = 0
        state = dict(cuts=[1], status="running")
        monitor.ingest(state, 1, [frame(1, 0, "RUMBLE_STRIP"), partial, frame(1.04, 5.4)])
        client.lua.assert_not_called()
        monitor.ingest(state, 4, [frame(1.06, 7), frame(1.08, 7)])
        client.lua.assert_called_once_with("return extensions.lapLab.warnTrackLimits('session', 1)")
        state["cuts"].append(6)
        monitor.ingest(state, 6, [frame(1.1, 7), frame(1.12)])
        client.lua.assert_called_with("return extensions.lapLab.warnTrackLimits('session', 2)")
        state.update(status="finished", cuts=[1, 6, 8])
        monitor.ingest(state, 8, [frame(1.14, 7)])
        self.assertEqual(client.lua.call_count, 2)

    def test_warning_poll_keeps_desktop_token_on_retry(self):
        client = Mock()
        state = dict(status="running", t=1, speed=0, samples=0, cuts=[], laps=[])
        client.lua_json.side_effect = [
            ai_lap.McpError("lost batch"), state,
            dict(state, status="finished", cuts=[1, 2], laps=[.02], samples=2,
                 batch=[frame(1), frame(1.02, 7)])]
        preview = record_telemetry.TrackWarnings(client, circuit(), "'session'", None)
        with patch("beamng.lab.LIVE_POLL_SECONDS", 0):
            ai_lap.wait_for_laps(client, 1, 10, human=True, preview=preview,
                                 state_call="humanState('session')")
        for call in client.lua_json.call_args_list:
            self.assertIn("humanState('session')", call.args[0])
        client.lua.assert_called_once_with("return extensions.lapLab.warnTrackLimits('session', 1)")

    def test_ai_cuts_share_sample_and_reset_clock(self):
        frames = [frame(t) for t in (.03, 1, 2, 3, 4)]
        state = dict(cuts=[3, 5], laps=[2, 2])
        laps = list(telemetry.split_laps(frames, state, CHECK, "ai", "ai_test", "test", frames[0]))
        self.assertEqual([[p["t"] for p in l["path"]] for l in laps], [[.03, 1, 2], [0, 1, 2]])
        self.assertEqual(laps[1]["path"][0]["x"], 40)
        self.assertEqual(laps[1]["info"]["distance_m"], 40)
        self.assertEqual(laps[1]["info"]["top_speed_kmh"], 72)
        self.assertEqual(laps[1]["run_id"], "ai_test")
        self.assertEqual(laps[1]["lap"], 2)
        self.assertEqual(laps[0]["units"], telemetry.COMMON_UNITS)
        self.assertFalse(analyse(laps[0], Track([]))["driverTelemetry"])
        with self.assertRaises(ValueError):
            list(telemetry.split_laps(frames[:-1], state, CHECK, "ai", "bad", "test", frames[0]))

    def test_partial_mcp_reply(self):
        client = Mock()
        client.lua_json.return_value = [frame(0)]
        with self.assertRaises(ValueError):
            telemetry.read_trace(client, dict(samples=3))

    @patch("record_telemetry.track.load_track", new=lambda _: circuit())
    def test_human_mcp_to_file(self):
        client = Mock()
        frames = driver_frames()
        client.lua.side_effect = ["true", "ok", "ok", "ok"]
        client.lua_json.side_effect = [
            dict(model="test-car", path="vehicles/test-car/rubinho_test.pc", sha256="a" * 64, tuning={}),
            dict(cuts=[1, 6], samples=6, laps=[.32], status="finished", t=3.32, speed=20),
            frames,
        ]
        with tempfile.TemporaryDirectory() as tmp, patch.object(lab, "connect", return_value=(client, CHECK)), \
                patch.object(lab, "LAPS_DIR", Path(tmp) / "missing"), patch.object(lab, "load_lap") as load:
            record_telemetry.record(Mock(reference=None, dir=Path(tmp), no_live=True, laps=1, timeout=900))
            data = read_lap(next(Path(tmp).glob("human_*.json")))
            self.assertEqual(data["source"], "human")
            self.assertEqual(data["vehicle_config_path"], "vehicles/test-car/rubinho_test.pc")
            self.assertEqual(data["path"][0]["t"], 0)
            self.assertEqual(data["info"], dict(time_s=.32, distance_m=6.4, points=6, top_speed_kmh=72))
            self.assertEqual(data["units"]["wheelSpeed"], "m/s")
            self.assertEqual(data["units"]["yawRate"], "rad/s")
            first, zero, missing = data["path"][:3]
            for key in SAMPLE_SIGNALS:
                self.assertEqual(first[key], frames[0][key])
                self.assertEqual(zero[key], 0)
            self.assertEqual(zero["gear"], 0)
            self.assertEqual(zero["wheels"]["FL"]["wheelSpeed"], 0)
            self.assertNotIn("wheelSpeed", missing["wheels"]["FL"])
            for key in ("rpm", "steeringInput", "brakeInput", "gLong", "absActive"):
                self.assertNotIn(key, missing)
            self.assertEqual(data["clock"], "simulation")
            load.assert_not_called()
            self.assertEqual(data["reference"], record_telemetry.track.GP_REFERENCE)
            self.assertEqual(data["gate"], record_telemetry.track.GP_GATE)
            self.assertEqual((data["layout"], data["map_version"]), ("gp", record_telemetry.track.MAP_VERSION))
            self.assertIn("setHumanGate(-479.490", client.lua.call_args_list[1].args[0])
            self.assertIn("arm(1)", client.lua.call_args_list[2].args[0])
            client.lua.assert_called_with(ai_lap.STOP)

    @patch("beamng.lab.POLL_SECONDS", 0)
    def test_continuous_human_laps(self):
        for stop, error in [(KeyboardInterrupt(), KeyboardInterrupt), (dict(status="reset", t=7, speed=0), ai_lap.McpError)]:
            with self.subTest(stop=stop), tempfile.TemporaryDirectory() as tmp:
                client = Mock()
                client.lua.return_value = "ok"
                client.lua_json.side_effect = [
                    dict(status="running", cuts=[1, 3], samples=4, laps=[2], t=4, speed=20),
                    [frame(1), frame(2), frame(3)],
                    dict(status="running", cuts=[1, 3, 5], samples=6, laps=[2, 3], t=7, speed=20),
                    [frame(3), frame(4), frame(6)],
                    stop,
                ]
                args = Mock(dir=Path(tmp), laps=None, timeout=900)
                with self.assertRaises(error):
                    record_telemetry.capture(args, "ref", client, CHECK, frame(0), None, {})
                client.lua.assert_called_with(ai_lap.STOP)
                first, second = sorted((read_lap(p) for p in Path(tmp).glob("*.json")), key=lambda d: d["lap"])
                self.assertEqual([first["lap"], second["lap"]], [1, 2])
                self.assertEqual(first["path"][-1]["x"], second["path"][0]["x"])
                self.assertEqual([p["t"] for p in second["path"]], [0, 1, 3])
                self.assertIn("readTrace(3, 3)", client.lua_json.call_args_list[3].args[0])

    def test_stalled_realistic_launch(self):
        client = Mock()
        client.lua_json.return_value = dict(status="running", laps=[], t=16, topSpeed=.1, speed=0)
        with self.assertRaisesRegex(ai_lap.McpError, "no launch"):
            ai_lap.wait_for_laps(client, 2, 20)


class AnalysisTests(unittest.TestCase):
    def test_actual_human_files_preserved_and_supported(self):
        for path in (ROOT / "laps").glob("lap_*.json"):
            data = read_lap(path)
            self.assertEqual(data["clock"], "wall")
            result = analyse(data, Track([]))
            self.assertFalse(result["events"])
            self.assertFalse(result["points"][0]["wheels"])

    def test_surface_and_limit_are_independent(self):
        view = analyse(simulated(), circuit())
        inside, kerb, runoff = view["points"][:3]
        self.assertEqual(inside["wheels"]["FL"]["limit"], "inside")
        self.assertEqual(kerb["wheels"]["RL"]["limit"], "inside")
        self.assertEqual(runoff["wheels"]["FR"]["surface"], "ASPHALT")
        self.assertEqual(runoff["wheels"]["FR"]["limit"], "outside")
        self.assertEqual([e["kind"] for e in view["events"]], ["kerb", "exit"])
        self.assertAlmostEqual(view["events"][1]["duration"], .1)
        self.assertEqual(view["events"][1]["peak"], 72)
        self.assertEqual(view["events"][1]["index"], 2)

    def test_missing_data_and_configurable_rule(self):
        data = simulated()
        del data["path"][2]["wheels"]["FL"]
        data["path"][3]["wheels"]["RL"]["load"] = 0
        strict = analyse(data, circuit())
        self.assertEqual([e["kind"] for e in strict["events"]], ["kerb"])
        self.assertEqual(strict["points"][3]["wheels"]["RL"]["limit"], "unknown")
        self.assertIsNone(strict["points"][3]["wheels"]["RL"]["surface"])
        self.assertEqual(analyse(data, circuit(), 3)["events"][-1]["kind"], "exit")
        with self.assertRaises(ValueError):
            find_events([], 0)

    def test_edges_and_missing_mod(self):
        track = circuit()
        for y in (5, 5.2, -5.2):
            self.assertEqual(track.limit(dict(x=42, y=y, width=.2, load=100), 42), "unknown")
        track.sections[42][4] = 0
        self.assertEqual(track.limit(dict(x=42, y=8, width=.2, load=100), 42), "unknown")
        with tempfile.TemporaryDirectory() as tmp:
            view = analyse(simulated(), load_track(Path(tmp) / "missing.zip"))
        self.assertEqual(view["points"][1]["wheels"]["RR"]["surface"], "RUMBLE_STRIP")
        self.assertEqual(view["points"][2]["wheels"]["FR"]["limit"], "unknown")
        self.assertEqual([e["kind"] for e in view["events"]], ["kerb"])

    def test_calibration_and_distance_direction(self):
        data = json.loads((ROOT / "tracks/interlagos.json").read_text())
        track = Track(data["sections"])
        self.assertAlmostEqual(track.length, 4310, delta=1)
        a = track.locate(-485.5, -264.5)[1]
        b = track.locate(-475.7, -303)[1]
        self.assertAlmostEqual((b - a) % track.length, 40, delta=2)

    def test_section_times_rotated_start_and_different_driven_distances(self):
        for offset in (3, 173, 275):
            points = [dict(t=i*.1, s=(offset+i*5) % 400, d=i*6) for i in range(81)]
            self.assertEqual(section_times(points, 400, 8), [2, 2, 2, 2])
        for p in points:
            if 90 <= p["s"] <= 110:
                p["s"] = None
        self.assertEqual(section_times(points, 400, 8), [None, None, 2, 2])

    def test_gaps_do_not_inflate_events(self):
        points = [dict(t=t, v=40, wheels={"FL": {"surface": "RUMBLE_STRIP"}})
                  for t in (0, .1, 1.5, 1.6)]
        events = find_events(points)
        self.assertEqual(len(events), 2)
        self.assertAlmostEqual(sum(e["duration"] for e in events), .2)


class LeaderboardTests(unittest.TestCase):
    def test_driver_names_are_optional_and_explicit(self):
        lap = simulated()
        lap["label"] = "Practice"
        item = summary(lap, "test.json")
        self.assertIsNone(item.get("driver_name"))
        self.assertIsNone(item.get("driver"))
        for field in ("driver_name", "driver"):
            self.assertEqual(summary({**lap, field: "Sam"}, "test.json")[field], "Sam")

    @unittest.skipUnless(shutil.which("node"), "Provide Node.js for the dashboard ranking tests")
    def test_ranking_and_filters(self):
        subprocess.run(["node", "tests/leaderboard.js"], cwd=ROOT, check=True)


class HttpTests(unittest.TestCase):
    def test_selected_folders_are_recursive_and_independent(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp).resolve()
            root = base / "checkout"
            human = root / "human_runs/human_default.json"
            ai = base / "AI experiments/wave one/raw/run/lap_001.json"
            custom_human = base / "Human archive/batch/renamed.json"
            for path in (human, ai, custom_human):
                path.parent.mkdir(parents=True)
            telemetry.write_json(human, simulated())
            lap = simulated()
            lap.update(source="ai", units=telemetry.COMMON_UNITS)
            telemetry.write_json(ai, lap)
            telemetry.write_json(ai.with_name("target.json"), [[1, 2, 3]])
            telemetry.write_json(ai.parent.with_suffix(".json"), {"label": "Wave one"})
            telemetry.write_json(ai.with_name("human.json"), simulated())
            telemetry.write_json(custom_human, {key: lap[key] for key in ("info", "path")})

            with ThreadingHTTPServer(("127.0.0.1", 0), handler(circuit(), root)) as server:
                thread = threading.Thread(target=server.serve_forever, daemon=True)
                thread.start()
                url = f"http://127.0.0.1:{server.server_port}"

                def scan(**folders):
                    request = urllib.request.Request(
                        url + "/api/laps", json.dumps(folders).encode(),
                        {"Content-Type": "application/json"})
                    with urllib.request.urlopen(request) as response:
                        return json.load(response)["laps"]

                def read(endpoint, key):
                    with urllib.request.urlopen(url + endpoint + "?" + urllib.parse.urlencode({"id": key})) as response:
                        return response.read()

                try:
                    ai_item, default = sorted(scan(ai="../AI experiments"), key=lambda item: item["source"])
                    self.assertEqual(default["id"], "human_runs/human_default.json")
                    self.assertEqual(ai_item["file"], "wave one/raw/run/lap_001.json")
                    self.assertEqual(ai_item["label"], "Wave one")
                    ai_id = ai_item["id"]
                    self.assertEqual(json.loads(read("/api/lap", ai_id))["target"], [[1, 2, 3]])
                    self.assertEqual(read("/download", ai_id), ai.read_bytes())
                    prefix = ai_id.rsplit("/", 1)[0]
                    for name in ("target.json", "human.json", "../run.json"):
                        with self.assertRaises(urllib.error.HTTPError) as error:
                            read("/download", f"{prefix}/{name}")
                        self.assertEqual(error.exception.code, 404)

                    item, = scan(human=str(base / "Human archive"))
                    self.assertEqual(item["file"], "batch/renamed.json")
                    self.assertEqual(item["clock"], "wall")
                    self.assertEqual(read("/download", item["id"]), custom_human.read_bytes())
                    with self.assertRaises(urllib.error.HTTPError) as error:
                        scan(ai=str(ai))
                    self.assertEqual(error.exception.code, 400)
                    self.assertEqual(scan()[0]["id"], default["id"])
                    archived = root / "ai_runs/ai_test/lap_001.json"
                    archived.parent.mkdir(parents=True)
                    shutil.copyfile(ai, archived)
                    self.assertEqual(len(scan()), 2)
                    with patch("dashboard.__main__.read_lap", wraps=read_lap) as reader:
                        self.assertEqual(scan(ai=False), [default])
                        reader.assert_called_once_with(human)
                finally:
                    server.shutdown()
                    thread.join()

    def test_driver_detail_and_cursor(self):
        frames = driver_frames()
        lap, = telemetry.split_laps(frames, dict(cuts=[1, 6], laps=[.32]), CHECK,
                                    "human", "human_test", "ref", frames[0])
        ai_frames = [{k: v for k, v in p.items() if k not in telemetry.INPUT_UNITS} for p in frames]
        _, ai_lap_data = telemetry.split_laps(
            [frame(.02), *ai_frames], dict(cuts=[2, 7], laps=[3, .32]), CHECK,
            "ai", "ai_test", "ref", frames[0])
        self.assertEqual(ai_lap_data["units"], {k: v for k, v in lap["units"].items()
                                                if k not in telemetry.INPUT_UNITS})
        self.assertEqual(ai_lap_data["path"], [{k: v for k, v in p.items() if k not in telemetry.INPUT_UNITS}
                                              for p in lap["path"]])
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            path = root / "human_runs/human_test.json"
            path.parent.mkdir()
            telemetry.write_json(path, lap)
            path = root / "ai_runs/ai_test/lap_002.json"
            path.parent.mkdir(parents=True)
            telemetry.write_json(path, ai_lap_data)
            with ThreadingHTTPServer(("127.0.0.1", 0), handler(circuit(), root)) as server:
                thread = threading.Thread(target=server.serve_forever, daemon=True)
                thread.start()
                try:
                    url = f"http://127.0.0.1:{server.server_port}"
                    with urllib.request.urlopen(url + "/signals.js") as response:
                        self.assertTrue(response.read())
                    with urllib.request.urlopen(url + "/api/lap?id=human_runs/human_test.json") as response:
                        view = json.load(response)
                    with urllib.request.urlopen(url + "/api/lap?id=ai_runs/ai_test/lap_002.json") as response:
                        ai_view = json.load(response)
                finally:
                    server.shutdown()
                    thread.join()
        self.assertTrue(view["driverTelemetry"])
        self.assertTrue(ai_view["driverTelemetry"])
        self.assertEqual(ai_view["points"], [{k: v for k, v in p.items() if k not in telemetry.INPUT_UNITS}
                                             for p in view["points"]])
        self.assertEqual(view["points"][0]["v"], 72)
        self.assertNotIn("gLong", view["points"][2])
        self.assertNotIn("wheelSpeed", view["points"][2]["wheels"]["FL"])
        for saved, point in zip(lap["path"], view["points"], strict=True):
            self.assertEqual(point["t"], saved["t"])
            for key in SAMPLE_SIGNALS:
                self.assertEqual(point.get(key), saved.get(key))
            for key in ("load", *telemetry.WHEEL_SIGNAL_UNITS):
                self.assertEqual(point["wheels"]["FL"].get(key), saved["wheels"]["FL"].get(key))
        if not shutil.which("node"):
            self.skipTest("Node.js is required for the canvas checks")
        subprocess.run(["node", "tests/signals.js"], cwd=ROOT, input=json.dumps([view, ai_view]),
                       text=True, check=True)

    def test_archive_round_trip_and_bad_data(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            path = root / "human_runs/human_test.json"
            path.parent.mkdir()
            telemetry.write_json(path, simulated())
            bad = simulated()
            bad["path"][1]["v"] = math.nan
            path.with_name("human_bad.json").write_text(json.dumps(bad))
            (root / "ai_runs").mkdir()
            (root / "ai_runs/ai_old.json").write_text('{}')
            with ThreadingHTTPServer(("127.0.0.1", 0), handler(circuit(), root)) as server:
                thread = threading.Thread(target=server.serve_forever, daemon=True)
                thread.start()

                def get(url):
                    with urllib.request.urlopen(f"http://127.0.0.1:{server.server_port}" + url) as r:
                        return r.read()
                try:
                    self.assertIn(b'/leaderboard.js', get("/"))
                    self.assertTrue(get("/leaderboard.js"))
                    listing = json.loads(get("/api/laps"))
                    self.assertEqual(len(listing["laps"]), 1)
                    self.assertTrue(listing["laps"][0]["track_exit"])
                    self.assertEqual(listing["skipped"], ["human_runs/human_bad.json"])
                    query = "?" + urllib.parse.urlencode({"id": listing["laps"][0]["id"]})
                    self.assertEqual(get("/download" + query), path.read_bytes())
                    view = json.loads(get("/api/lap" + query))
                    self.assertEqual(view["events"][1]["kind"], "exit")
                    partial = simulated()
                    for point in partial["path"]:
                        point["wheels"]["FL"]["load"] = 0
                    telemetry.write_json(path, partial)
                    self.assertFalse(json.loads(get("/api/laps"))["laps"][0]["track_exit"])
                    with self.assertRaises(urllib.error.HTTPError):
                        get("/download?id=../README.md")
                finally:
                    server.shutdown()
                    thread.join()
