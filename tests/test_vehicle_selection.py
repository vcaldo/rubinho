"""Verify the setup selection workflow without a simulator."""
import json
import re
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import ai_lap
import telemetry
import vehicle_config as vehicles
from racing_line import bench, campaign


MODEL = "ccf"
PC = "vehicles/ccf/rubinho_recording.pc"
HASH = "a" * 64
LAP = dict(vehicle=MODEL, vehicle_config_path=PC, level=bench.LEVEL)
SETUP = dict(parts={"tires": "race", "antenna": ""}, main_part=MODEL,
             tuning={"$pressure": 27, "$toe": 0}, defaults={"$pressure": 30, "$toe": 0})


def snapshot(model=MODEL, ident=17, setup=SETUP):
    return dict(vehicle=model, vehicle_id=ident, setup=setup, speed=0, level=bench.LEVEL,
                configuration="factory", loaded_config=PC, pos=dict(x=0, y=0, z=0), game="0.41")


class Game:
    def __init__(self, active, replacement=None):
        self.active = active
        self.replacement = iter(replacement or [snapshot(ident=31)])
        self.target = dict(parts=SETUP["parts"], main_part=MODEL, tuning={"$pressure": 27}, sha256=HASH)
        self.swaps = 0
        self.backups = []
        self.history = []
        self.failure = None
        self.box = "sequentialGearbox"
        self.controller_ready = True

    def lua_json(self, code):
        if code == vehicles.SNAPSHOT:
            if self.swaps:
                self.active = next(self.replacement, self.active)
            self.history.append(self.active.get("vehicle_id"))
            return self.active.copy()
        if code == vehicles.PROBE_RESULT:
            if not self.controller_ready:
                return {}
            return dict(token=self.token, ai_mode="disabled", transmission=self.box, can_launch=True,
                        auto_clutch=True, engine="combustionEngine")
        if "loadJbeamOnlyConfig" in code:
            assert PC in code or vehicles.HISTORICAL_CONFIG in code
            if self.failure:
                raise ai_lap.McpError(self.failure)
            return self.target
        if code == bench.CONDITIONS:
            return dict(parts={"slot": "part"}, tuning={}, environment={}, simulationSpeed=1, autoClutch=True)
        if "saveNewLocalConfig" in code:
            self.backups.append(self.active["vehicle_id"])
            model = self.active["vehicle"]
            return dict(model=model, path=f"vehicles/{model}/rubinho_backup_test.pc", sha256=HASH, tuning={})
        raise AssertionError(code)

    def lua(self, code):
        if "rubinhoVehicleProbe = nil" in code:
            self.token = re.search(r"token = \[\[\n(.*?)\]\]", code)[1]
        if code.endswith(vehicles.REPLACE):
            assert self.backups
            self.swaps += 1
        return "ok"


class SelectionTests(unittest.TestCase):
    def setUp(self):
        self.seconds = 0
        self.enterContext(patch.object(vehicles, "time", SimpleNamespace(
            monotonic=lambda: self.seconds, sleep=self.advance)))
        self.enterContext(patch("builtins.print"))

    def advance(self, seconds):
        self.seconds += seconds

    def test_model_change_reacquires_player_id_after_delayed_load(self):
        wrong = snapshot("sunburst2", 7)
        game = Game(wrong, [{}, {}, wrong, snapshot(ident=25), snapshot(ident=31)])
        result = vehicles.prepare_vehicle(game, dict(LAP, vehicle_config_sha256=HASH))
        self.assertEqual(game.backups, [7])
        self.assertEqual(game.history[:6], [7, None, None, 7, 25, 31])
        self.assertGreaterEqual(self.seconds, 1.75)
        self.assertEqual(result["vehicle_id"], 31)
        self.assertTrue(result["vehicle_setup"]["recording_hash_verified"])

    def test_same_model_with_different_parts_or_tuning_reloads(self):
        for setup in (dict(SETUP, tuning={"$pressure": 29, "$toe": 0}),
                      dict(SETUP, parts={"tires": "street", "antenna": ""})):
            with self.subTest(setup=setup):
                game = Game(snapshot(setup=setup))
                result = vehicles.prepare_vehicle(game, LAP)
                self.assertEqual(game.swaps, 1)
                self.assertEqual(game.backups, [17])
                self.assertEqual(result["vehicle_setup"]["effective"]["tuning"], SETUP["tuning"])
                self.assertFalse(result["vehicle_setup"]["recording_hash_verified"])

    def test_equivalent_setup_is_reused_despite_factory_display_name(self):
        game = Game(snapshot())
        result = vehicles.prepare_vehicle(game, LAP)
        self.assertEqual(result["vehicle_id"], 17)
        self.assertEqual(result["vehicle_setup"]["path"], PC)
        self.assertEqual(game.swaps, 0)
        self.assertFalse(game.backups)

    def test_recorded_default_cannot_silently_change_with_a_mod_update(self):
        setup = dict(SETUP, tuning={"$pressure": 27, "$toe": 0.01}, defaults={"$pressure": 30, "$toe": 0.01})
        game = Game(snapshot(setup=setup), [snapshot(ident=31, setup=setup)])
        recording = dict(LAP, vehicle_config_sha256=HASH, vehicle_config_effective_tuning=SETUP["tuning"])
        with self.assertRaisesRegex(ai_lap.McpError, r"differs from the recording: \$toe"):
            vehicles.prepare_vehicle(game, recording)
        self.assertEqual(game.swaps, 0)

    def test_inactive_saved_override_does_not_prevent_verified_replacement(self):
        game = Game(snapshot("sunburst2"))
        game.target["tuning"]["$removed_differential"] = 0.025
        recording = dict(LAP, vehicle_config_sha256=HASH, vehicle_config_effective_tuning=SETUP["tuning"])
        result = vehicles.prepare_vehicle(game, recording)
        self.assertEqual(game.swaps, 1)
        self.assertTrue(result["vehicle_setup"]["recording_tuning_verified"])

        changed = dict(SETUP, tuning=dict(SETUP["tuning"], **{"$removed_differential": 0.025}),
                       defaults=dict(SETUP["defaults"], **{"$removed_differential": 0.025}))
        game = Game(snapshot(setup=changed))
        game.target["tuning"]["$removed_differential"] = 0.025
        with self.assertRaisesRegex(ai_lap.McpError, "available tuning variables differ"):
            vehicles.prepare_vehicle(game, recording)

    def test_environment_is_validated_before_replacing_a_car(self):
        game = Game(snapshot("sunburst2"))
        with patch.object(bench, "settle"), patch.object(game, "lua_json", return_value={
            "parts": {"slot": "part"}, "environment": {}, "simulationSpeed": 0.5,
        }):
            with self.assertRaisesRegex(ValueError, "normal simulation speed"):
                bench.prepare(game, LAP)
        self.assertEqual(game.swaps, 0)
        self.assertIn("be:getSimulationTimeScale()", bench.CONDITIONS)

    def test_missing_invalid_or_unavailable_setup_does_not_replace(self):
        for reason in ("missing vehicle configuration", "invalid single-vehicle configuration",
                       "vehicle part unavailable: race"):
            with self.subTest(reason=reason):
                game = Game(snapshot("sunburst2"))
                game.failure = reason
                with self.assertRaisesRegex(ai_lap.McpError, reason):
                    vehicles.prepare_vehicle(game, LAP, use_current=True)
                self.assertEqual(game.swaps, 0)
                self.assertFalse(game.backups)
        with self.assertRaisesRegex(ai_lap.McpError, "invalid vehicle configuration path"):
            vehicles.prepare_vehicle(Game(snapshot()), dict(LAP, vehicle_config_path="vehicles/other/save.pc"))

    def test_old_input_requires_an_explicit_car_choice(self):
        game = Game(snapshot())
        with self.assertRaisesRegex(ai_lap.McpError, "no saved vehicle setup"):
            vehicles.prepare_vehicle(game, {"vehicle": MODEL, "configuration": PC})
        picked = vehicles.prepare_vehicle(game, {}, use_current=True)["vehicle_setup"]
        self.assertEqual(picked["selection"], "explicit_current")
        self.assertIsNone(picked["sha256"])
        self.assertFalse(picked["recording_hash_verified"])

    def test_replacement_times_out_on_silent_fallback_or_never_ready(self):
        fallback = snapshot(setup=dict(SETUP, parts={"tires": "street"}))
        factory = dict(snapshot(), loaded_config="vehicles/ccf/factory.pc")
        for incomplete, reason in (({}, "still loading"), (fallback, "selected parts differ"),
                                   (factory, "loaded a different configuration")):
            with self.subTest(incomplete=incomplete), patch.object(vehicles, "LOAD_TIMEOUT", 2):
                game = Game(snapshot("sunburst2"), [incomplete])
                with self.assertRaisesRegex(ai_lap.McpError, reason):
                    vehicles.prepare_vehicle(game, LAP)
                self.assertEqual(game.swaps, 1)

    def test_unsupported_gearbox_and_changed_recording_hash_rejected(self):
        game = Game(snapshot())
        game.box = "cvtGearbox"
        with self.assertRaisesRegex(ai_lap.McpError, "unsupported transmission"):
            vehicles.prepare_vehicle(game, LAP)
        with self.assertRaisesRegex(ai_lap.McpError, "changed since recording"):
            vehicles.prepare_vehicle(game, dict(LAP, vehicle_config_sha256="b" * 64))

    def test_optimized_line_resolves_recording_by_hash_and_ignores_geometry_car(self):
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / "recording.json"
            telemetry.write_json(source, dict(LAP, info={}, path=[]))
            line = dict(schema="rubinho.line/1", source_file=source.name, vehicle="foreign",
                        configuration="factory", source_sha256=bench.digest(source.read_bytes()))
            original = ai_lap.original_recording(line, Path(tmp) / "optimized.json")
            self.assertEqual(original["vehicle_config_path"], PC)
            self.assertEqual(original["vehicle"], MODEL)
            source.write_text(json.dumps({}), encoding="utf-8")
            with self.assertRaisesRegex(ai_lap.McpError, "cannot verify original recording"):
                ai_lap.original_recording(line, None, source)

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


if __name__ == "__main__":
    unittest.main()
