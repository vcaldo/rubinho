"""Offline checks for the radius profile and the script sent to lapLab."""
import argparse
import contextlib
import io
import json
import re
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

from bench import ai as ai_lap


class SeamRadiusTests(unittest.TestCase):
    def test_distance_follows_both_arcs_including_closing_segment(self):
        # A bend after 15 m and unequal sample spacing rule out straight-line and index distances.
        xyz = [(0, 0, 0), (15, 0, 0), (15, 15, 0), (15, 45, 0),
               (-60, 0, 0), (-30, 0, 0), (-15, 0, 0)]
        points = [dict(x=x, y=y, z=z) for x, y, z in xyz]
        self.assertEqual(ai_lap.seam_radius_scales(points, 2),
                         {0: 2, 1: 1.84375, 2: 1.5, 5: 1.5, 6: 1.84375})

    def test_invalid_factors(self):
        for value in ("-1", "0", "0.5", "1", "nan", "inf"):
            with self.subTest(value=value), self.assertRaises(argparse.ArgumentTypeError):
                ai_lap.seam_radius_value(value)

    def test_cli_with_and_without_smoothing(self):
        path = Path("synthetic.json")
        xs = [3.6*i for i in [*range(21), *range(-20, 0)]]
        lap = dict(info=dict(time_s=100, distance_m=288), path=[dict(x=x, y=min(x, 0)*.01, z=0) for x in xs])
        load = patch.object(ai_lap, "load_lap", return_value=(path.name, lap))
        load.start()
        self.addCleanup(load.stop)
        points = ai_lap.script_from_lap(lap)
        for smooth in (False, True):
            line = ai_lap.smooth_seam(points) if smooth else points
            baseline = ai_lap.SET_SCRIPT.format(points=ai_lap.lua_points(line))
            for wider in (False, True):
                with self.subTest(smooth=smooth, wider=wider):
                    argv = ["ai_lap.py", "--lap", str(path), "--no-live"]
                    if smooth:
                        argv.append("--smooth-seam")
                    if wider:
                        argv.extend(["--seam-radius-scale", "2"])
                    script, result = self.simulate(argv, points[0])
                    self.assertNotIn("v=", script)
                    self.assertNotIn("t=", script)
                    settings = dict(laps=2, aggression=0.9, racing=True)
                    if smooth:
                        settings["smooth_seam"] = True
                    if wider:
                        settings.update(seam_radius_scale=2, seam_radius_length_m=60)
                        self.assertIn(",radiusScale=2.0}", script.split("},{", 1)[0] + "}")
                        self.assertIn(",radiusScale=", script.rsplit("},{", 1)[-1])
                        self.assertEqual(script.count("radiusScale="), 33)
                        script = re.sub(r",radiusScale=[0-9.]+", "", script)
                    self.assertEqual(script, baseline)
                    self.assertEqual(result["settings"], settings)
                    self.assertEqual(result["gearbox"], "realistic")
                    self.assertEqual(result["rolling_lap_s"], 101.5)

    def simulate(self, argv, start):
        with patch.object(sys, "argv", argv), patch("beamng.lab.McpClient") as client, \
                patch.object(Path, "mkdir"), patch.object(ai_lap.telemetry, "write_json") as write, \
                patch("beamng.vehicle_config.prepare_vehicle", return_value=dict(vehicle="test", level="test")), \
                contextlib.redirect_stdout(io.StringIO()):
            game = client.return_value
            game.lua_json.side_effect = [
                dict(vehicle="test", level="test", pos=start),
                dict(length=4246.7),
                dict(status="finished", laps=[110, 101.5], gearbox="realistic",
                     topSpeed=50, damage=0, t=211.5, speed=40, cuts=[2, 3], samples=3),
                [dict(x=t, y=0, z=0, t=t, v=1, gearbox="realistic") for t in (0, 110, 211.5)],
            ]
            game.lua.side_effect = ["true", "ok", "ok"]
            ai_lap.main()
            self.assertEqual(write.call_count, 4)
            return game.lua_json.call_args_list[1].args[0], write.call_args.args[1]
