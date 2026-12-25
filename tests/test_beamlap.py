"""Exercise the BeamLap reader through the same entry point as Rubinho JSON."""
import json
import math
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from bench import ai as ai_lap
from tracks.interlagos import GP_GATE, REFERENCE


def gp_lap():
    sections = json.loads(REFERENCE.read_text(encoding="utf-8"))["sections"][::5]
    points = [((a + c) / 2, (b + d) / 2) for a, b, c, d, _ in sections]
    normal = GP_GATE["dir"]

    def side(p):
        x, y = p
        return (x - GP_GATE["x"]) * normal["x"] + (y - GP_GATE["y"]) * normal["y"]

    # The GP timing line is just after distance zero on the stored reference.
    start = next(i for i in range(1, 10) if side(points[i - 1]) < 0 <= side(points[i]))
    points = points[start:] + points[:start]
    yaw = math.degrees(math.atan2(normal["y"], normal["x"]))
    samples = [[i / 10, x, y, GP_GATE["z"], yaw, 0, 1, 0] for i, (x, y) in enumerate(points, 1)]
    return {"direction": "forward", "lapTime": (len(samples) + 1) / 10,
            "course": {"levelId": "Gheo_Interlagos", "closed": True},
            "trace": {"hz": 10, "samples": samples}}


class BeamLapTests(unittest.TestCase):
    def test_xyz_yaw_and_geometry_only(self):
        data = gp_lap()
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "gp.beamlap"
            path.write_text(json.dumps(data), encoding="utf-8")
            name, lap = ai_lap.load_lap(path)
        first = data["trace"]["samples"][0]
        check = {"level": "Gheo_Interlagos", "pos": dict(zip("xyz", first[1:4]))}
        points = ai_lap.prepare_lap(lap, check)
        self.assertEqual(name, "gp.beamlap")
        self.assertEqual(lap["info"]["time_s"], data["lapTime"])
        self.assertEqual([points[0][k] for k in "xyz"], first[1:4])
        self.assertAlmostEqual(points[0]["dir"]["x"], GP_GATE["dir"]["x"], places=3)
        self.assertEqual(points[0]["up"], dict(x=0, y=0, z=1))
        self.assertEqual(set(points[1]), set("xyz"))
        with self.assertRaisesRegex(ai_lap.McpError, "load Gheo Interlagos"):
            ai_lap.prepare_lap(lap, dict(check, level="west_coast_usa"))

    def test_bad_trace_fails_before_connect(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(ai_lap, "connect") as connect:
            path = Path(tmp) / "bad.beamlap"
            args = Mock(lap=path)
            path.write_text("{", encoding="utf-8")
            with self.assertRaisesRegex(ai_lap.McpError, "invalid BeamLap lap"):
                ai_lap.run(args)
            for case in ("2D", "out of order", "reverse heading", "gap", "wrong course"):
                with self.subTest(case=case):
                    data = gp_lap()
                    samples = data["trace"]["samples"]
                    if case == "2D":
                        samples[0] = samples[0][:3]
                    elif case == "out of order":
                        samples[1][0] = samples[0][0]
                    elif case == "reverse heading":
                        samples[0][4] += 180
                    elif case == "gap":
                        del samples[20:40]
                    else:
                        data["course"]["levelId"] = "west_coast_usa"
                    path.write_text(json.dumps(data), encoding="utf-8")
                    with self.assertRaisesRegex(ai_lap.McpError, "invalid BeamLap lap"):
                        ai_lap.run(args)
            connect.assert_not_called()

    def test_existing_rubinho_json(self):
        path = next((ai_lap.HERE / "human_runs").glob("human_*.json"))
        self.assertEqual(ai_lap.load_lap(path), (path.name, json.loads(path.read_text(encoding="utf-8"))))

    def test_closed_trace_near_gate_must_cover_the_circuit(self):
        data = gp_lap()
        samples = data["trace"]["samples"]
        data["trace"]["samples"] = samples[:3] + samples[-3:]
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "incomplete.beamlap"
            path.write_text(json.dumps(data), encoding="utf-8")
            with self.assertRaisesRegex(ai_lap.McpError, "one forward Gheo Interlagos GP lap"):
                ai_lap.load_lap(path)
