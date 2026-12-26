"""Course declarations, shared tyre rules and public archive isolation."""
import copy
import hashlib
import json
import math
import sqlite3
import tempfile
import threading
import unittest
import zlib
from contextlib import closing
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.request import urlopen
from zipfile import ZipFile

from beamng import outlap
from installer import track as install
from recorder import game, native
from shared import catalog, eligibility, recording, telemetry
from tracks import interlagos, registry, spa
from web import analysis, server

SPA_BRANCHES = {  # XY metres in the map, alongside other roads
    "pit_entry": (-16.236, -516.243),
    "pit_lane": (140.25, -785.372),
    "bike_shortcut": (-529.667, 823.061),
    "kart_track": (286.4, 484.2),
}


def hubs(x, y, dx, dy):
    return {k: dict(x=x + a * dx - b * dy, y=y + a * dy + b * dx, width=.22,
                    load=3100, surface="ASPHALT")
            for k, a, b in (("FL", 1.2, .7), ("FR", 1.2, -.7), ("RL", -1.2, .7), ("RR", -1.2, -.7))}


def sample(course, i, offset=0):
    t = registry.calibration(course)
    x, y, dx, dy, _, _ = t.segments[i]
    x, y = x - offset * dy, y + offset * dx
    z = t.heights[i] if t.heights else course.GP_GATE["z"]
    return dict(x=x, y=y, z=z, wheels=hubs(x, y, dx, dy))


def lap(course, speed=50, *, cut=False, standing=False):
    """Use the first reference sample past the real GP plane. No map assets required."""
    t = registry.calibration(course)
    i = t.locate(course.GP_GATE["x"], course.GP_GATE["y"])[0] + 1
    n = len(t.segments)
    path = []
    length = 0
    for step in [*range(0, n, 2), n]:
        j = (i + step) % n
        point = sample(course, j, 9 if cut and 2048 < t.segments[j][-1] < 2054 else 0)
        if path:
            length += math.dist([path[-1][k] for k in "xyz"], [point[k] for k in "xyz"])
        point.update(t=length / speed, v=speed)
        path.append(point)
    path[0].update(dir=course.GP_GATE["dir"], up=dict(x=0, y=0, z=1), v=0 if standing else speed)
    return dict(schema=telemetry.SCHEMA, level=course.LEVEL, layout=course.LAYOUT,
                map_version=course.MAP_VERSION, gate=course.GP_GATE, reference=course.GP_REFERENCE,
                start="standing" if standing else "rolling", clock="simulation", vehicle="sunburst2",
                source="human", run_id="offline", lap=1, units=telemetry.HUMAN_UNITS, path=path,
                info=dict(time_s=length / speed, distance_m=length, top_speed_kmh=speed * 3.6,
                          points=len(path)))


class CourseTests(unittest.TestCase):
    def test_native_profiles_and_gate_direction(self):
        src = native.payload()[native.FILES[0]]
        spec = json.loads(src.split(b"[=[", 1)[1].split(b"]=]", 1)[0])
        for course, profile in zip(registry.COURSES, spec["courses"], strict=True):
            with self.subTest(course=course.LEVEL):
                t = registry.calibration(course)
                self.assertAlmostEqual(t.length, course.GP_LENGTH, places=3)
                self.assertEqual(profile["sections"], t.sections)
                self.assertEqual(profile["gate"], course.GP_GATE)
                self.assertEqual(profile["signatures"], course.SIGNATURES)
                self.assertEqual(profile["edgeSearch"], course.EDGE_SEARCH)
                self.assertEqual(profile["checkpoints"], registry.checkpoints(course))
                self.assertEqual(profile["margin"], .35)
                self.assertEqual(len(profile["checkpoints"]), 11 if course is interlagos else 20)
                gate = course.GP_GATE
                i, start = t.locate(gate["x"], gate["y"])
                self.assertGreater(sum(a * gate["dir"][k] for a, k in zip(t.segments[i][2:4], "xy")), .98)
                placement = outlap.gp_guide(course.SHORT_START, course)
                if course is interlagos:
                    placement["z"] = 109.27314
                self.assertEqual(profile["shortStart"], placement)
                self.assertGreater(placement["z"], 0)
                self.assertEqual(spec["spawn"], dict(speed=outlap.SPAWN_SPEED, settle=outlap.SPAWN_SETTLE,
                                                     tolerance=outlap.SPAWN_TOLERANCE, dot=outlap.SPAWN_DOT))
                station = t.locate(placement["x"], placement["y"])[1]
                self.assertAlmostEqual((start - station) % t.length, course.SHORT_START)

    def test_legacy_and_unrecognized_layouts(self):
        self.assertIs(registry.identify({}), interlagos)
        self.assertIs(registry.identify(dict(level="Gheo_Interlagos")), interlagos)
        data = lap(spa)
        recording.validate(data)
        for override in (dict(level=interlagos.LEVEL), dict(level="other"), dict(layout="bike"),
                         dict(reference="002-SpaEnduranceTT/startNode/5"), dict(map_version="next"),
                         dict(start="standing"), dict(gate=interlagos.GP_GATE), dict(gate=None)):
            with self.subTest(override=override), self.assertRaises(ValueError):
                recording.validate(dict(data, **override))
        for key in ("level", "layout", "map_version", "reference", "gate"):
            with self.subTest(key=key), self.assertRaises(ValueError):
                recording.validate({k: v for k, v in data.items() if k != key})
        with self.assertRaises(ValueError):
            registry.identify(dict(level=spa.LEVEL))

    def test_pit_branch_bike_shortcut_and_kerbs(self):
        t = registry.calibration(spa)
        for x, y in SPA_BRANCHES.values():
            i, _ = t.locate(x, y)
            self.assertLess(t.clearance(x, y, i), -6)
            point = dict(x=x, y=y, wheels=hubs(x, y, 1, 0))
            self.assertTrue(catalog.has_track_exit(dict(level=spa.LEVEL, path=[point]), t))
        self.assertGreater(eligibility.gate_coordinates(dict(x=140.25, y=-785.372), spa.GP_GATE)[1],
                           spa.GATE_HALF_WIDTH)
        # A loaded tyre straddling a white stripe can still touch the kerb.
        i = min(range(len(t.segments)), key=lambda j: abs(t.segments[j][-1] - 2050))
        a, b, c, d, _ = t.sections[i]
        half = math.hypot(a-c, b-d) / 2
        for offset, outside in ((half - .25, False), (half + 2.35, True)):
            point = sample(spa, i, offset)
            for w in point["wheels"].values():
                w["surface"] = "RUMBLE_STRIP"
            data = dict(level=spa.LEVEL, layout="gp", path=[point])
            self.assertEqual(catalog.has_track_exit(data, t), outside)
            point["wheels"]["RR"]["load"] = 0
            self.assertFalse(catalog.has_track_exit(data, t))
        for i, (x, y, _, _, _, s) in enumerate(t.segments):
            if 260 < s < 310:
                self.assertGreater(t.clearance(x, y, i), 4)

    def test_spa_short_last_split_and_wrong_direction(self):
        points = [dict(s=6999, t=0), dict(s=1, t=.1)]
        times = catalog.crossings_at(points, 7003, [0, 7000, 7003])
        self.assertEqual(times, {7000: .02, 0: .08})
        self.assertEqual(catalog.crossings_at(points[::-1], 7003, [0, 7000, 7003]), {})

    def test_local_zip_recheck_and_process_race(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        folder = root / "current"
        folder.mkdir()
        source = root / "my download.zip"
        data = json.loads(spa.REFERENCE.read_bytes())
        surface = b"fixture"
        data["files"] = {"paint": zlib.crc32(surface)}
        reference = root / "fixture.json"
        reference.write_text(json.dumps(data))
        self.enterContext(patch.object(spa, "REFERENCE", reference))
        node = dict(oldId=5, pos=[spa.GP_GATE[k] for k in "xyz"], normal=[spa.GP_GATE["dir"][k] for k in "xyz"])
        mission = json.dumps(dict(startNode=5, pathnodes=[node])).encode()
        self.enterContext(patch.object(spa, "SIGNATURES", {spa.MISSION: hashlib.sha1(mission).hexdigest()}))
        with ZipFile(source, "w") as archive:
            archive.writestr(spa.MISSION, mission)
            archive.writestr(spa.BASE + spa.ROADS, b"{}")
            archive.writestr(spa.BASE + "paint", surface)
        before = source.read_bytes(), source.stat().st_mtime_ns
        with patch.object(game, "require_closed", side_effect=[None, game.GameOpenError("Busy")]):
            with self.assertRaises(game.GameOpenError):
                install.install(folder, source, spa)
        self.assertFalse(list(install.candidates(folder, spa)))
        with patch.object(game, "require_closed") as closed:
            path = install.install(folder, source, spa)
            self.assertEqual(closed.call_count, 2)
            self.assertEqual(install.check(folder, spa), path)
            self.assertEqual(install.install(folder, source, spa), path)
            self.assertEqual(closed.call_count, 2)
        self.assertEqual((source.read_bytes(), source.stat().st_mtime_ns), before)
        self.assertEqual(path.read_bytes(), before[0])
        with self.assertRaises(install.MissingTrack):
            install.check(folder, interlagos)
        with patch.object(spa, "SIGNATURES", {spa.MISSION: "0" * 40}):
            with self.assertRaisesRegex(ValueError, "incompatible"):
                install.check(folder, spa)
        self.assertEqual(path.read_bytes(), before[0])


class CourseArchiveTests(unittest.TestCase):
    def setUp(self):
        path = Path(self.enterContext(tempfile.TemporaryDirectory())) / "laps.db"
        self.enterContext(patch.object(server, "DB", path))
        server.initialize()
        self.db = self.enterContext(closing(sqlite3.connect(path)))
        self.db.row_factory = sqlite3.Row
        http = self.enterContext(server.ThreadingHTTPServer(("127.0.0.1", 0), server.Handler))
        threading.Thread(target=http.serve_forever, args=(.02,), daemon=True).start()
        self.addCleanup(http.shutdown)
        self.base = f"http://127.0.0.1:{http.server_port}"

    def get(self, route):
        with urlopen(self.base + route, timeout=10) as response:
            return json.load(response) if response.headers.get_content_type() == "application/json" else response.read()

    def save(self, data, author="Offline", *, analyse=True):
        status, row = server.save(self.db, author, json.dumps(data).encode())
        self.assertEqual(status, 201)
        if analyse:
            self.assertTrue(analysis.fetch(self.db, row["id"]))
        return row["id"]

    def test_links_ranking_pagination_and_isolation(self):
        old = lap(interlagos)
        del old["layout"], old["map_version"]
        historical = self.save(old)
        slow = self.save(lap(spa, 44))
        fast = self.save(lap(spa, 52))
        cut = self.save(lap(spa, 53, cut=True))
        pending = self.save(lap(spa, 48), analyse=False)
        held = self.save(lap(spa, 49, standing=True))
        route = "?track=spa&layout=gp"
        self.assertEqual(self.get("/api/laps")["total"], 1)
        self.assertEqual(self.get("/api/laps" + route)["total"], 5)
        self.assertEqual(self.get("/api/leaderboard")["laps"][0]["id"], historical)
        with patch.object(server, "PAGE", 2):
            first = self.get("/api/leaderboard" + route)
            self.assertEqual([x["id"] for x in first["laps"]], [fast, slow])
            self.assertEqual([x["position"] for x in first["laps"]], [1, 2])
            self.assertEqual([x["driver_best"] for x in first["laps"]], [1, 0])
            self.assertAlmostEqual(first["laps"][1]["gap_s"], first["laps"][1]["time_s"] - first["laps"][0]["time_s"])
            last = self.get("/api/leaderboard" + route + "&before=" + str(first["next_before"]))
            self.assertEqual([(x["id"], x["position"]) for x in last["laps"]], [(held, 1)])
            self.assertIsNone(last["next_before"])
        self.assertEqual(self.get(f"/api/laps/{cut}")["reason"], "Track exit")
        self.assertIsNone(self.get(f"/api/laps/{pending}")["eligible"])
        self.assertTrue(self.get(f"/api/laps/{slow}")["eligible"])
        self.assertEqual(self.get(f"/api/laps/{slow}")["validity"], "clear")
        for path in (f"/laps/{slow}", f"/analyze?ids={fast},{slow}", "/leaderboard" + route):
            page = self.get(path)
            self.assertIn(b'track=spa&amp;layout=gp" selected', page)
            self.assertIn(b'href="/leaderboard?track=spa&amp;layout=gp"', page)
            self.assertNotIn(b"COURSE_QUERY", page)
        self.assertIn(b'track=interlagos&amp;layout=gp" selected', self.get(f"/laps/{historical}"))
        self.assertNotEqual(self.get("/track.svg"), self.get("/track.svg" + route))
        self.assertEqual(self.get("/api/track" + route)["level"], spa.LEVEL)
        comparison = self.get(f"/api/compare?ids={fast},{slow}")
        self.assertEqual(len(comparison["delta_s"][1]), 72)
        self.assertEqual(self.get(f"/api/compare?ids={fast},{held}")["delta_s"][1], [])
        for bad in ("/api/laps?track=spa&layout=bike", "/api/track?track=missing",
                    f"/api/compare?ids={fast},{historical}", "/api/leaderboard?track=spa&track=interlagos"):
            with self.assertRaises(HTTPError) as caught:
                self.get(bad)
            self.assertEqual(caught.exception.code, 400)
            caught.exception.close()

    def test_server_rechecks_progress_contacts_and_direction(self):
        data = lap(spa)
        view = catalog.analyse(data, registry.calibration(spa))
        points = view["points"]
        self.assertIsNone(eligibility.reason(data, spa, points, False))
        changed = copy.deepcopy(data)
        path = changed["path"]
        path[0]["dir"]["x"] *= -1
        path[0]["dir"]["y"] *= -1
        self.assertEqual(eligibility.reason(changed, spa, points, False), "Wrong direction")
        path[0] = data["path"][0]
        path[1]["z"] += 12
        self.assertEqual(eligibility.reason(changed, spa, points, False), "Off course")
        path[1] = data["path"][1]
        del path[5]["wheels"]["FL"]
        self.assertEqual(eligibility.reason(changed, spa, points, False), "Incomplete wheel telemetry")
        path[2] = dict(path[14], t=path[2]["t"])
        self.assertEqual(eligibility.reason(changed, spa, points, False), "Position jump")
        with patch.object(registry, "checkpoints", return_value=list(reversed(registry.checkpoints(spa)))):
            self.assertEqual(eligibility.reason(data, spa, points, False), "Checkpoint out of order")
        changed = dict(data, path=[data["path"][0], data["path"][-1]])
        self.assertEqual(eligibility.reason(changed, spa, [points[0], points[-1]], False), "Telemetry gap")
        with self.assertRaises(ValueError):
            server.save(self.db, "Offline", json.dumps(dict(data, eligible=True)).encode())
        self.assertEqual(self.get("/api/laps?track=spa")["total"], 0)
