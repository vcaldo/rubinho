"""Exercise the same human files through both analyzers without publishing anything."""
import gzip
import json
import shutil
import sqlite3
import subprocess
import tempfile
import threading
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.request import urlopen

from shared import catalog
from tracks import interlagos as track
from web import analysis, server


class AnalysisTests(unittest.TestCase):
    @unittest.skipUnless(shutil.which("node"), "Node.js is required for the leaderboard checks")
    def test_leaderboard_filter_return(self):
        subprocess.run(["node", "tests/public_leaderboard.js"], cwd=catalog.ROOT, check=True)

    @unittest.skipUnless(shutil.which("node"), "Node.js is required for the map checks")
    def test_section_map(self):
        subprocess.run(["node", "tests/sections.js"], cwd=catalog.ROOT, check=True)

    @unittest.skipUnless(shutil.which("node"), "Node.js is required for the action chart checks")
    def test_driver_actions(self):
        subprocess.run(["node", "tests/actions.js"], cwd=catalog.ROOT, check=True)

    @unittest.skipUnless(shutil.which("node"), "Node.js is required for the lap details checks")
    def test_lap_details(self):
        subprocess.run(["node", "tests/lap.js"], cwd=catalog.ROOT, check=True)

    def setUp(self):
        path = Path(self.enterContext(tempfile.TemporaryDirectory())) / "laps.db"
        self.enterContext(patch.object(server, "DB", path))
        server.initialize()
        self.db = self.enterContext(closing(sqlite3.connect(path)))
        self.db.row_factory = sqlite3.Row

    def test_dashboard_equivalence_and_comparison(self):
        local = track.load_track()
        if not local.sections:
            local = analysis.TRACK
        laps = []
        for i, path in enumerate(sorted((catalog.ROOT / "human_runs").glob("*_lap_002.json"))[:2]):
            data = catalog.read_lap(path)
            if i:
                data["vehicle_config_path"] = "vehicles/other/test.pc"
                data["vehicle"] = "other"
            raw = json.dumps(data).encode()
            _, row = server.save(self.db, "Driver " + str(i), raw)
            expected = catalog.analyse(data, local)
            online = json.loads(gzip.decompress(analysis.fetch(self.db, row["id"])))
            for key in ("points", "splits", "events", "maxGap", "section"):
                self.assertEqual(expected[key], online[key])
            for key in ("time_s", "distance_m", "top_speed_kmh"):
                self.assertEqual(data["info"][key], online[key])
            self.assertEqual(catalog.has_track_exit(data, local), online["track_exit"])
            self.assertEqual(self.db.execute("SELECT original FROM laps WHERE id=?", (row["id"],)).fetchone()[0], raw)
            laps.append(online)
        a, b = laps
        self.assertNotEqual(a["author"], b["author"])
        self.assertNotEqual(a["vehicle"], b["vehicle"])
        with patch.object(analysis, "analyse", side_effect=AssertionError):
            result = analysis.compare(self.db, [1, 2])
            self.assertTrue(analysis.fetch(self.db, 1))
        total = 0
        for k, (x, y) in enumerate(zip(a["splits"], b["splits"]), 1):
            total += y - x
            self.assertAlmostEqual(result["delta_s"][1][k], total, places=4)

    def test_unknown_limits_cache_version_and_http(self):
        data = dict(info=dict(time_s=1, distance_m=5, top_speed_kmh=18, points=2),
                    path=[dict(x=0, y=0, z=0, v=5, t=0, dir=dict(x=1, y=0, z=0),
                               up=dict(x=0, y=0, z=1)), dict(x=3, y=4, z=0, v=5, t=1)])
        server.save(self.db, "Legacy", json.dumps(data).encode())
        data.update(schema="rubinho.telemetry/1", source="human", level="gheo_interlagos",
                    clock="simulation", start="rolling")
        data["path"][1].update(x=4, y=3)
        for p in data["path"]:
            p.update(wheels={"FL": {"load": None}}, rpm=1800)
        server.save(self.db, "Partial", json.dumps(data).encode())
        http = self.enterContext(server.ThreadingHTTPServer(("127.0.0.1", 0), server.Handler))
        threading.Thread(target=http.serve_forever, args=(.02,), daemon=True).start()
        self.addCleanup(http.shutdown)

        for script in ("sections.js", "actions.js"):
            with urlopen(f"http://127.0.0.1:{http.server_port}/" + script) as response:
                self.assertEqual(response.headers.get_content_type(), "text/javascript")

        def get(route):
            with urlopen(f"http://127.0.0.1:{http.server_port}/api/" + route) as response:
                return json.load(response)

        self.assertEqual(get("compare?ids=1,2")["delta_s"][1], [])
        self.assertFalse(get("laps/1/analysis")["driverTelemetry"])
        self.assertEqual(get("laps/2/analysis")["points"][0]["rpm"], 1800)
        self.assertEqual(get("leaderboard")["laps"], [])
        for row in get("laps")["laps"]:
            self.assertEqual(row["validity"], "unknown")
            self.assertFalse(row["eligible"])
            self.assertIn("course", row["reason"])
            self.assertNotIn("path", row)
        for ids in ("1,1", "1", "1,2,3,4,5", "1,-1", "1,x"):
            with self.assertRaises(HTTPError) as caught:
                get("compare?ids=" + ids)
            self.assertEqual(caught.exception.code, 400)
            caught.exception.close()
        with patch.object(analysis, "VERSION", "changed"):
            self.assertEqual(get("leaderboard")["laps"], [])
            self.assertIsNone(get("laps")["laps"][0]["validity"])
            self.assertEqual(get("laps/1/analysis")["validity"], "unknown")
