"""Verify the frozen campaign's input adapters, work boundaries and result reporting."""
import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from bench import ai as ai_lap
from tracks import interlagos as track
from experiments.racing_line import __main__ as cli
from experiments.racing_line import bench, campaign, control, generate, guide, optimize
from shared import telemetry
from tests.test_beamlap import gp_lap
from test_racing_line import HUMAN, attempt


class CampaignTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.beamlap = self.root / "public.beamlap"
        self.course = track.load_track()
        if not self.course.sections:
            data = bench.read(track.REFERENCE)
            self.course = track.Track(data["sections"], data["outlines"])
        telemetry.write_json(self.beamlap, gp_lap())

    def test_both_formats_in_independent_work_directories(self):
        for source in (HUMAN, self.beamlap):
            work = self.root / source.stem
            args = SimpleNamespace(work=work, lap=source)
            line = generate.build(source, self.course)
            _, original = ai_lap.load_lap(source)
            self.assertEqual(line["path"][0], {k: original["path"][0][k] for k in ("x", "y", "z", "dir", "up")})
            candidate = cli.line_path(args, "curve")
            generate.save(candidate, line)
            self.assertEqual(cli.verify_line(args, "curve", self.course, []), candidate)
            telemetry.write_json(work / "protocol.json", dict(source_sha256=bench.digest(source.read_bytes())))
            points = ai_lap.smooth_seam(ai_lap.script_from_lap(original))
            row = dict(id="test", line="seam", protocol_sha256="same",
                       script_sha256=bench.digest(ai_lap.lua_points(points).encode()))
            control.verify(work, source, [row])
            other = HUMAN if source == self.beamlap else self.beamlap
            with self.assertRaisesRegex(ValueError, "does not belong"):
                cli.verify_line(SimpleNamespace(work=work, lap=other), "curve", self.course, [])
            with patch.object(track, "load_track", return_value=self.course), self.assertRaisesRegex(
                    ValueError, "separate work directory"):
                cli.execute(SimpleNamespace(work=work, lap=other, action="generate"))

    def test_invalid_beamlap_cannot_build_a_line(self):
        bad = gp_lap()
        bad["trace"]["samples"][20] = bad["trace"]["samples"][20][:3]
        telemetry.write_json(self.beamlap, bad)
        with self.assertRaisesRegex(ai_lap.McpError, "contain time, XYZ"):
            generate.build(self.beamlap, self.course)

    def test_guide_uses_both_measured_trajectories_and_pedals(self):
        original = ai_lap.load_lap(self.beamlap)[1]
        line = generate.build(self.beamlap, self.course)
        driven = [dict(p, v=25, gear=3, brake=0.25, throttle=0.5) for p in line["path"]]
        base = [dict(p, v=20, gear=2, brake=0.75) for p in original["path"]]
        def make_lap(points):
            return dict(path=points, info=dict(time_s=138), run_id="dummy", configuration="test")
        data = guide.payload(self.course, original, line, make_lap(driven), make_lap(base), {})
        self.assertEqual(data["samples"][0][2:], [90, 72, 3, 25, 50, data["samples"][0][7], 2, 75, None])
        self.assertEqual(data["baseline"], guide.points(base))
        self.assertEqual(data["driven"], guide.points(driven))
        json.dumps(data, allow_nan=False)

    def test_report_does_not_pool_laps_or_confirm_an_outside_lap(self):
        specs = []
        for ident, base, candidate, category in (
            ("sample-one", 100, 90, "external"), ("sample-two", 200, 220, "external"),
            ("sample-three", 150, 100, "primary"),
        ):
            work = self.root / ident
            (work / "runs").mkdir(parents=True)
            telemetry.write_json(work / "protocol.json", {"test": True})
            fingerprint = bench.digest((work / "protocol.json").read_bytes())
            rows = [attempt(i, "seam", base) for i in range(3)]
            cli.freeze(work, rows)
            stage = "validation-final-1"
            rows += [attempt(i + 3, "seam" if i % 2 == 0 else "smooth",
                             base if i % 2 == 0 else candidate, stage) for i in range(6)]
            rows += [attempt(9, "smooth", 20, "search", valid=False)]
            rows[-1]["laps"][1]["events"] = [{"kind": "exit"}]
            for row in rows:
                telemetry.write_json(work / "runs" / f"{row['id']}.json", dict(row, protocol_sha256=fingerprint))
            specs.append(dict(id=ident, group=category, work=str(work), driver=ident, source=ident, eligible=True))
        with patch("builtins.print"):
            campaign.report(specs, self.root)
        results = bench.read(self.root / "comparison.json")
        self.assertEqual(results["external"]["median_gain_pct"], 0.0)
        self.assertEqual(results["external"]["target_met"], 1)
        self.assertEqual(results["external"]["improved"], 1)
        row = results["rows"][0]
        self.assertEqual((row["base_eligible"], row["candidate_eligible"], row["all_exits"]), (3, 3, 1))
        self.assertEqual(row["gain_pct"], 10)
        self.assertEqual(row["best_exit_gain_pct"], 80)

    def test_new_collector_cannot_resume_historical_plan_or_tampered_copy(self):
        manifest = Path(__file__).resolve().parents[1] / "samples.json"
        with patch.object(campaign, "preflight") as live:
            with self.assertRaisesRegex(ValueError, "optimizer"):
                campaign.verify_plan(manifest)
            manifest = self.root / "samples.json"
            telemetry.write_json(manifest, {"samples": []})
            campaign.freeze(self.root / "optimizer-plan.json", campaign.plan_for(manifest))
            campaign.verify_plan(manifest)
            tampered = campaign.plan_for(manifest)
            tampered["optimizer_sources"]["generate.py"] = "changed"
            with patch.object(bench, "read", return_value=tampered):
                with self.assertRaisesRegex(ValueError, "optimizer"):
                    campaign.verify_plan(manifest)
            live.assert_not_called()

    def test_candidate_ranking_and_budget_are_frozen_by_group(self):
        rows = [attempt(0, "smooth", 140, "search"), attempt(1, "pace", 25, "search", valid=False),
                attempt(2, "tracked", 135, "search"), attempt(3, "seam", 99)]
        self.assertEqual([r["line"] for r in optimize.rank(rows)], ["tracked", "smooth"])
        self.assertEqual(optimize.specification(optimize.EXTERNAL)["search_starts_max"], 4)


if __name__ == "__main__":
    unittest.main()
