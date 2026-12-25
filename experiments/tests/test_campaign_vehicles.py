"""Campaign-specific vehicle checks use the same simulator stub as the bench."""
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from shared import telemetry
from beamng import vehicle_config as vehicles
from experiments.racing_line import bench, campaign
from tests.test_vehicle_selection import Game as Vehicle, HASH, LAP, snapshot


class Game(Vehicle):
    def lua_json(self, code):
        if code == bench.CONDITIONS:
            return dict(parts={"slot": "part"}, tuning={}, environment={}, simulationSpeed=1, autoClutch=True)
        return super().lua_json(code)


class CampaignVehicleTests(unittest.TestCase):
    def test_environment_is_validated_before_replacing_a_car(self):
        game = Game(snapshot("sunburst2"))
        with patch.object(bench, "settle"), patch.object(game, "lua_json", return_value={
            "parts": {"slot": "part"}, "environment": {}, "simulationSpeed": 0.5,
        }):
            with self.assertRaisesRegex(ValueError, "normal simulation speed"):
                bench.prepare(game, LAP)
        self.assertEqual(game.swaps, 0)
        self.assertIn("be:getSimulationTimeScale()", bench.CONDITIONS)

    def test_resume_rejects_pc_content_change_without_an_original_hash(self):
        game = Game(snapshot())
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            source = folder / "lap.json"
            telemetry.write_json(source, LAP)
            check = vehicles.prepare_vehicle(game, LAP)
            original = bench.protocol(game, check, source)
            bench.check_protocol(folder, original)
            game.target["sha256"] = "b" * 64
            changed = vehicles.prepare_vehicle(game, LAP)
            with self.assertRaisesRegex(ValueError, "vehicle_setup"):
                bench.check_protocol(folder, bench.protocol(game, changed, source))
            self.assertEqual(bench.read(folder / "protocol.json"), original)
            self.assertNotEqual(campaign.fixed_protocol(original)["vehicle_setup"], changed["vehicle_setup"])

    def test_campaign_freezes_each_car_with_shared_environment(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            manifest = root / "samples.json"
            samples = []
            for model in ("sunburst2", "ccf"):
                source = root / f"{model}.json"
                telemetry.write_json(source, dict(vehicle=model))
                samples.append(dict(id=model, input=str(source), work=str(root / model), eligible=True,
                                    group="primary", input_sha256=bench.digest(source.read_bytes())))
            data = dict(samples=samples)
            telemetry.write_json(manifest, data)
            args = SimpleNamespace(manifest=manifest, short_start=None, only="all", port=0)

            def setup(ctx, source):
                configuration = f"vehicles/{source.stem}/rubinho_setup.pc"
                return dict(game="0.41", source=source.name, vehicle=source.stem, configuration=configuration,
                            vehicle_setup=dict(path=configuration, sha256=HASH))

            def finish(ctx, *_):
                campaign.persist_state(ctx.work, phase="complete")

            with patch.object(bench.track, "load_track", return_value=SimpleNamespace(sections=True)), \
                    patch.object(campaign, "preflight", side_effect=setup), patch.object(campaign, "report"), \
                    patch.object(campaign, "run_source", side_effect=finish) as run:
                campaign.run(args, data, root)
                self.assertEqual(run.call_count, 2)
                campaign.run(args, data, root)
                self.assertEqual(run.call_count, 2)
            self.assertEqual(bench.read(root / "game-conditions.json"), {"game": "0.41"})
            self.assertEqual([bench.read(root / model / "protocol.json")["vehicle"]
                              for model in ("sunburst2", "ccf")], ["sunburst2", "ccf"])
