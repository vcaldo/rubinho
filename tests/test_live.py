"""Recorder, cache and HTTP tests. No game, mod, saved input laps or fixed ports."""
import io
import json
import math
import re
import sqlite3
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.parse
import urllib.request
from contextlib import contextmanager, redirect_stdout
from datetime import datetime
from functools import partial
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest.mock import Mock, patch

from bench import ai as ai_lap
import record_lap
import record_telemetry
from shared import telemetry
from dashboard.__main__ import handler
from shared.catalog import WHEELS, analyse, read_lap
from dashboard.feed import Feed, STALE_SECONDS
from dashboard.live import Session
from tracks.interlagos import Track


def frame(t, y=0, material="ASPHALT"):
    return dict(x=t*10, y=y, z=0, t=t, v=10, gear=3, gearbox="realistic",
                wheels={name: dict(x=t*10, y=y, width=.2, load=350, surface=material) for name in WHEELS})


def packet(i):
    a = i * math.tau / 300.35  # avoid an exact match at the gate
    return dict(pos=(100*math.sin(a), 100*math.cos(a), 0), v=21, up=(0, 0, 1))


def wire(i):
    p = packet(i)
    return record_lap.PACKET.pack(b"BNG1", *p["pos"], p["v"], *([0]*7), 1, *([0]*9))


def cursor(data):
    return dict(session=data["session"], stream=data["stream"], after=data["size"],
                history=data["historyVersion"])


class LiveTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.db = self.root / "preview.sqlite3"
        self.enterContext(patch("dashboard.live.cache_path", return_value=self.db))
        self.enterContext(patch("dashboard.live.WRITE_PERIOD", .005))
        self.enterContext(redirect_stdout(io.StringIO()))
        self.track = Track([[x, -5, x, 5, 1] for x in range(90)] +
                           [[89, 55, 89, 45, 1], [0, 55, 0, 45, 1]])
        self.feed = Feed(self.track, self.root, self.db)

    def snapshot(self, run, **params):
        # Wait for the worker's transaction, without relying on fixed sleeps.
        deadline = time.monotonic() + 3
        while time.monotonic() < deadline:
            try:
                data = self.feed.read(**params)
                if all(data.get(k) == v for k, v in run.state.items()):
                    return data
            except sqlite3.OperationalError:
                pass  # database still being initialized
            time.sleep(.005)
        self.fail(f"Preview did not reach {run.state}")

    @contextmanager
    def server(self):
        with ThreadingHTTPServer(("127.0.0.1", 0), handler(self.track, self.root, self.db)) as http:
            worker = threading.Thread(target=http.serve_forever, args=(.02,))
            worker.start()

            def read(**params):
                url = f"http://127.0.0.1:{http.server_port}/api/live?" + urllib.parse.urlencode(params)
                with urllib.request.urlopen(url, timeout=3) as response:
                    return json.load(response)
            try:
                yield read
            finally:
                http.shutdown()
                worker.join()

    def test_http_late_join_repeat_restart_and_replacement(self):
        self.assertEqual(self.feed.read()["status"], "idle")
        with Session("ai", total=2, target=[[1, 2, 3]]) as run:
            run.ingest({}, 1, [frame(.03), frame(.1)])
            self.snapshot(run)
            with self.server() as get:
                start = get()
                self.assertEqual(start["target"], [[1, 2, 3]])
                self.assertEqual(start["start"], "standing")
                self.assertEqual([p["t"] for p in start["points"]], [.03, .1])
                with self.assertRaises(urllib.error.HTTPError) as bad:
                    get(after=-1)
                self.assertEqual(bad.exception.code, 400)
            # There is no dashboard process at all during this batch.
            run.ingest({}, 2, [frame(.1), frame(.2), frame(.3)])
            run.ingest({}, 2, [frame(.1), frame(.2), frame(.3)])
            self.snapshot(run)
            with self.server() as get:
                tail = get(**cursor(start))
                self.assertEqual([p["t"] for p in tail["points"]], [.2, .3])
                self.assertEqual(get()["points"], start["points"] + tail["points"])
                self.assertNotIn("target", tail)
                self.assertNotIn("history", tail)
                self.assertEqual(get(**cursor(tail))["points"], [])
                self.assertEqual(get(**cursor(tail))["events"], {})
                self.assertEqual(get(**dict(cursor(tail), after=999))["first"], 0)
                with Session("human", total=1) as new:
                    self.snapshot(new)
                    replaced = get(**cursor(tail))
                    self.assertNotEqual(replaced["session"], tail["session"])
                    self.assertEqual(replaced["status"], "waiting")
                    self.assertIsNone(replaced["target"])
                    self.assertFalse(replaced["points"] or replaced["history"])
        self.assertEqual(self.feed.read()["session"], new.state["session"])

    def test_continuous_human_preview(self):
        with Session("human") as run:
            run.ingest(dict(cuts=[1, 3], laps=[2]), 1, [frame(1), frame(2), frame(3)])
            run.ingest(dict(cuts=[1, 3, 5], laps=[2, 3]), 3, [frame(3), frame(4), frame(6), frame(7)])
            current = self.snapshot(run)
            self.assertEqual((current["lap"], current["status"]), (3, "recording"))
            self.assertEqual([h["time"] for h in current["history"]], [2, 3])
            self.assertEqual([p["t"] for p in current["points"]], [0, 1])

    def test_human_wait_pause_events_and_filter(self):
        with Session("human", total=1) as run:
            run.ingest(dict(lastTime=2, cuts=[]), 1, [])
            waiting = self.snapshot(run)
            self.assertEqual((waiting["status"], waiting["elapsed"]), ("waiting", 0))
            samples = [frame(2), frame(2.05, 7, "RUMBLE_STRIP"), frame(2.1, 7), frame(2.2)]
            del samples[1]["wheels"]["FL"]
            run.ingest(dict(cuts=[1]), 1, samples[:2])
            active = self.snapshot(run)
            self.assertEqual(active["origin"], "human")
            self.assertEqual(active["points"][0]["t"], 0)
            self.assertEqual(active["events"][0]["kind"], "kerb")
            self.assertEqual(active["points"][1]["wheels"]["RR"]["limit"], "outside")
            with patch("dashboard.feed.time.time", return_value=active["signal"] + STALE_SECONDS + .1):
                frozen = self.feed.read(**cursor(active))
            self.assertTrue(frozen["stale"])
            self.assertEqual(frozen["elapsed"], active["elapsed"])
            self.assertEqual(frozen["points"], [])
            new_filter = self.feed.read(**cursor(active), threshold=3, filter_changed=True)
            self.assertEqual(new_filter["events"][1]["kind"], "exit")
            self.assertFalse(new_filter["points"])
            state = dict(cuts=[1, 4], laps=[.2])
            run.ingest(state, 3, samples[2:])
            tail = self.snapshot(run, **cursor(active))
            self.assertEqual(tail["status"], "finished")
            self.assertAlmostEqual(tail["events"][0]["duration"], .05)
            self.assertEqual(tail["history"][0]["time"], .2)
            saved, = telemetry.split_laps(samples, state, dict(level=active["level"], vehicle="car"),
                                          "human", "test", "lap", samples[0])
            for threshold in (1, 2, 3, 4):
                result = self.feed.read(threshold=threshold)
                archive = analyse(saved, self.track, threshold)
                self.assertEqual(archive["points"], result["points"])
                self.assertEqual(archive["events"], list(result["events"].values()))

    def test_analysis_is_incremental_even_when_refiltering(self):
        with Session("ai", total=2) as run, patch.object(self.track, "locate", wraps=self.track.locate) as locate:
            run.ingest({}, 1, [frame(.03), frame(.1), frame(.2)])
            first = self.snapshot(run)
            self.feed.read(**cursor(first), threshold=2, filter_changed=True)
            self.assertEqual(locate.call_count, 3)
            run.ingest({}, 4, [frame(.3)])
            self.snapshot(run, **cursor(first))
            self.assertEqual(locate.call_count, 4)

    def test_late_writer_cannot_replace_the_latest_session(self):
        with patch("dashboard.live.WRITE_PERIOD", 30):
            with Session("motionsim") as older:
                # Both workers flush only on close, in reverse order.
                with Session("human", total=1) as newer:
                    newer.ingest(dict(cuts=[1, 2], laps=[.1]), 1, [frame(2), frame(2.1)])
                older.stop_motion()
        self.assertEqual(self.feed.read()["session"], newer.state["session"])

    def test_ai_shared_cut_and_final_freeze(self):
        with Session("ai", total=2) as run:
            run.ingest({}, 1, [frame(.1), frame(.2)])
            first = self.snapshot(run)
            run.ingest(dict(cuts=[3], laps=[.3]), 3, [frame(.3), frame(.4)])
            second = self.snapshot(run, **cursor(first))
            self.assertEqual((second["lap"], second["start"], second["first"]), (2, "rolling", 0))
            self.assertEqual([p["t"] for p in second["points"]], [0, .1])
            self.assertEqual(second["history"], [dict(lap=1, time=.3, start="standing", file=None)])
            state = dict(cuts=[3, 5], laps=[.3, .2])
            run.ingest(state, 5, [frame(.5), frame(.6)])
            run.ingest(state, 6, [frame(.6)])
        final = self.feed.read(**cursor(second))
        self.assertEqual((final["lap"], final["elapsed"], final["status"]), (2, .2, "finished"))
        self.assertEqual([p["t"] for p in final["points"]], [.2])
        self.assertEqual(len(final["history"]), 2)

    def test_motion_provisional_rebase_crossing_and_jump(self):
        recorder = record_lap.LapRecorder()
        with Session("motionsim") as run:
            def drive(i):
                event, lap = recorder.add(packet(i), i*.1 + (4 if i >= 10 else 0))
                run.motion_sample(recorder, event, lap)
                return lap
            for i in range(290):
                drive(i)
            before = self.snapshot(run)
            self.assertEqual(before["origin"], "motionsim")
            self.assertTrue(before["provisional"])
            self.assertAlmostEqual(before["elapsed"], 28.8)
            for i in range(290, 300):
                drive(i)
            after = self.snapshot(run, **cursor(before))
            self.assertFalse(after["provisional"])
            self.assertEqual(after["points"][0]["d"], 0)
            self.assertEqual(after["first"], 0)
            self.assertEqual(len(after["points"]), len(recorder.points))
            self.assertAlmostEqual(after["elapsed"], recorder.clock-recorder.points[0]["t"])
            self.assertFalse(any(p["wheels"] or p["gear"] for p in after["points"]))
            for i in range(300, 330):
                saved = drive(i)
                if saved:
                    break
            crossed = self.snapshot(run, **cursor(after))
            self.assertEqual(crossed["history"][0]["time"], saved["info"]["time_s"])
            self.assertEqual(len(crossed["points"]), 2)
            self.assertEqual(crossed["points"][0]["t"], 0)
            self.assertAlmostEqual(crossed["points"][0]["x"], saved["path"][-1]["x"], places=2)
            drive(410)
            reset = self.snapshot(run, **cursor(crossed))
            self.assertEqual(reset["status"], "cancelled")
            self.assertFalse(reset["points"])
            drive(411)
            fresh = self.snapshot(run, **cursor(reset))
            self.assertTrue(fresh["provisional"])
            self.assertEqual(len(fresh["points"]), 1)
            self.assertEqual(fresh["points"][0]["d"], 0)

    def test_motion_same_udp_output_with_and_without_preview_and_cache_failure(self):
        def capture(preview, subdir):
            directory = self.root / subdir
            directory.mkdir()
            sock = Mock()
            sock.recvfrom.side_effect = [(wire(i), None) for i in range(340)] + [KeyboardInterrupt()]
            with patch("record_lap.time.perf_counter", side_effect=[i*.1 for i in range(340)]), \
                    patch("record_lap.time.strftime", return_value="lap_test.json"):
                record_lap.capture(sock, record_lap.LapRecorder(), directory, preview)
            return (directory / "lap_test.json").read_bytes()

        baseline = capture(None, "baseline")
        with Session("motionsim", root=self.root) as run:
            self.assertEqual(capture(run, "laps"), baseline)
        result = self.feed.read()
        self.assertEqual(result["status"], "finished")
        self.assertEqual(result["history"][0]["file"], "laps/lap_test.json")
        self.assertEqual(result["size"], json.loads(baseline)["info"]["points"])
        with patch("dashboard.live.sqlite3.connect", side_effect=sqlite3.OperationalError()), \
                Session("motionsim") as run:
            self.assertEqual(capture(run, "failed_cache"), baseline)

    def test_motion_stationary_cursor_and_pause_do_not_add_samples(self):
        recorder = record_lap.LapRecorder()
        with Session("motionsim") as run:
            p = packet(0)
            for now, velocity in ((0, 10), (.1, 0), (5, 0)):
                p["v"] = velocity
                event, lap = recorder.add(p, now)
                run.motion_sample(recorder, event, lap, packet=p)
            view = self.snapshot(run)
            self.assertEqual(view["size"], 1)
            self.assertEqual(view["cursor"]["v"], 0)
            self.assertEqual(view["cursor"]["t"], .1)
            self.assertEqual(view["elapsed"], .1)
            self.assertFalse(view["cursor"]["wheels"])
            p = packet(1)
            event, lap = recorder.add(p, 5.1)
            run.motion_sample(recorder, event, lap, packet=p)
            tail = self.snapshot(run, **cursor(view))
            self.assertIsNone(tail["cursor"])
            self.assertEqual(len(tail["points"]), 1)
            self.assertAlmostEqual(tail["points"][0]["t"], .2)

    def test_mcp_retries_missing_and_duplicate_preview_without_changing_final_state(self):
        client = Mock()
        state = dict(status="running", samples=2, cuts=[1], speed=1, t=3)
        finished = dict(state, status="finished", samples=3, cuts=[1, 3], laps=[.2])
        client.lua_json.side_effect = [
            ai_lap.McpError("Preview unavailable"), state,
            dict(state, batch=[frame(2)]),  # incomplete
            dict(state, batch=[frame(2), {}]),  # malformed second point
            dict(state, batch=[frame(2)]),  # first point sent again
            dict(finished, batch=[frame(2.1), frame(2.2)]),
        ]
        with Session("human", total=1) as run, patch("beamng.lab.LIVE_POLL_SECONDS", 0):
            final = ai_lap.wait_for_laps(client, 1, 10, human=True, preview=run)
            self.assertEqual(final, finished)
            self.assertEqual(run.first, 4)
        self.assertEqual([p["t"] for p in self.feed.read()["points"]], [0, .1, .2])

    def test_mcp_abort_never_joins_discontinuous_samples(self):
        for reason in ("reset", "teleport", "car changed", "gearbox changed", "stopped"):
            client = Mock()
            client.lua_json.side_effect = [
                dict(status="running", samples=1, batch=[frame(.1)], t=.1, speed=1),
                dict(status=reason, samples=2, batch=[frame(20)], t=20, speed=0)]
            with self.subTest(reason=reason), self.assertRaises(ai_lap.McpError), \
                    patch("beamng.lab.LIVE_POLL_SECONDS", 0), Session("ai", total=2) as run:
                ai_lap.wait_for_laps(client, 2, 10, preview=run)
            data = self.feed.read()
            self.assertEqual((data["status"], data["size"]), ("cancelled", 1))
            self.assertIn(reason, data["reason"])
        with self.assertRaises(KeyboardInterrupt), Session("human", total=1) as run:
            run.ingest(dict(cuts=[1]), 1, [frame(3)])
            raise KeyboardInterrupt
        self.assertEqual(self.feed.read()["status"], "cancelled")

    def test_mcp_commands_identical_files_and_target(self):
        for ai in (True, False):
            with self.subTest(ai=ai):
                baseline = self.run_mcp(ai, live=False)
                current = self.run_mcp(ai, live=True)
                self.assertEqual(current, baseline)
                result = self.feed.read()
                self.assertEqual(result["status"], "finished")
                self.assertEqual(result["origin"], "ai" if ai else "human")
                for item in result["history"]:
                    self.assertIn(item["file"], current)
                last = read_lap(self.root / result["history"][-1]["file"])
                self.assertEqual(result["points"], analyse(last, self.track)["points"])
                if ai:
                    target = next(v for k, v in current.items() if k.endswith("/target.json"))
                    self.assertEqual(result["target"], json.loads(target))

    def run_mcp(self, ai, live):
        # A smoothable approach with a lateral offset. Avoid any reads from laps/.
        points = [dict(x=x, y=.01*x if x < 0 else 0, z=0) for x in [0, 5, 10, *range(-75, 0, 5)]]
        lap = dict(path=points, info=dict(time_s=1, distance_m=180))
        client = Mock()
        client.lua.side_effect = ["ok", "ok"] if ai else ["true", "ok", "ok", "ok"]
        check = dict(level="gheo_interlagos", vehicle="car", vehicle_id=7, pos=points[0])
        trace = [frame(t) for t in ((.1, .2, .3, .4, .5) if ai else (2, 2.1, 2.2))]
        sizes = iter([2, 2, 4, 5] if ai else [0, 1, 2, 3])
        starts = []

        def lua_json(code):
            if "saveNewLocalConfig" in code:
                self.assertFalse(ai)
                return dict(model="car", path="vehicles/car/rubinho_test.pc", sha256="a" * 64, tuning={})
            if "extensions.lapLab.readTrace" in code:
                return trace
            n = next(sizes)
            done = n == len(trace)
            cuts = [i for i in ([3, 5] if ai else [1, 3]) if i <= n]
            laps = [.3, .2][:len(cuts)] if ai else [.2] if done else []
            state = dict(cuts=cuts, laps=laps, samples=n, status="finished" if done else "running",
                         speed=10, t=.5, topSpeed=12, damage=1.5, gearbox="realistic")
            # The human HUD consumes batches even when Live publishing is off.
            if live or not ai:
                first, count = map(int, re.search(r"lab.readTrace\((\d+), (\d+)\)", code).groups())
                starts.append(first)
                self.assertLessEqual(count, telemetry.CHUNK)
                state["batch"] = trace[first-1:n]
            else:
                self.assertEqual(code, ai_lap.STATE)
            return state

        client.lua_json.side_effect = lua_json
        module = ai_lap if ai else record_telemetry
        base = self.root if live else self.root / "baseline"
        folder = base / ("ai_runs" if ai else "human_runs")
        argv = ["test", "--dir", str(folder)] + (["--smooth-seam"] if ai else ["--laps", "1"])
        if not live:
            argv.append("--no-live")
        with patch.object(sys, "argv", argv), patch.object(module, "datetime") as clock, \
                patch.object(ai_lap, "time", Mock(monotonic=Mock(return_value=100))), \
                patch.object(module, "Session", partial(Session, root=self.root)), \
                patch("tracks.interlagos.load_track", return_value=self.track), \
                patch("bench.ai.load_lap", return_value=("example.json", lap)), \
                patch("bench.ai.connect" if ai else "beamng.lab.connect", return_value=(client, check)), \
                patch("beamng.vehicle_config.prepare_vehicle", return_value=check), \
                patch("bench.ai.install", return_value=dict(length=180)) as install, \
                patch("beamng.lab.LIVE_POLL_SECONDS", 0), patch("beamng.lab.POLL_SECONDS", 0):
            clock.now.return_value = datetime(2026, 12, 19, 14)
            module.main()
            client.lua.assert_called_with(ai_lap.STOP)
            if live or not ai:
                self.assertEqual(starts, [1, 3, 3, 5] if ai else [1, 1, 2, 3])
                if ai:
                    sent = install.call_args.args[1]
                    self.assertNotEqual(points[-1], sent[-1])
                    self.assertEqual(ai_lap.target_line(sent), self.feed.read()["target"])
        return {p.relative_to(base).as_posix(): p.read_bytes() for p in folder.rglob("*.json")}
