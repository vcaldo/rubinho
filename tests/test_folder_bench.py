import csv
import json
import tempfile
import unittest
import zipfile
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import ai_lap
import telemetry
from racing_line import bench, campaign, folder_bench


class FolderBenchTests(unittest.TestCase):
    def test_reference_falls_back_to_original_when_seam_is_invalid(self):
        points = [{"x": 0, "y": 0, "z": 0}]
        with patch.object(ai_lap, "script_from_lap", return_value=points), \
                patch.object(ai_lap, "smooth_seam", side_effect=ai_lap.McpError("unsafe seam")), \
                patch.object(folder_bench.outlap, "plan") as plan:
            self.assertEqual(folder_bench.reference_line({}, 1080), ("base", "unsafe seam"))
            plan.assert_called_once_with(points, 1080)

    def test_validation_uses_the_selected_original_reference(self):
        with tempfile.TemporaryDirectory() as temp:
            ctx = SimpleNamespace(work=Path(temp))
            states = [
                dict(base="base", ids=[], confirmed=False),
                dict(base="base", ids=["one"], confirmed=False),
                dict(base="base", ids=["one", "two"], confirmed=True),
            ]
            with patch.object(campaign.evidence, "validation", side_effect=states), \
                    patch.object(campaign, "start") as start:
                campaign.validate(ctx, None, [], "pace", "folder")
            self.assertEqual([call.args[3] for call in start.call_args_list], ["base", "pace"])

    def test_share_and_loose_recordings_are_assigned_once(self):
        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp)
            pc = b'{"model":"test"}'
            config = "vehicles/test/rubinho_test.pc"
            data = dict(schema=telemetry.SCHEMA, source="human", start="rolling",
                        vehicle="test", vehicle_config_path=config, vehicle_config_sha256=bench.digest(pc))
            raw = json.dumps(data).encode()
            (folder / "a.json").write_bytes(raw)
            for name in ("a", "b"):
                with zipfile.ZipFile(folder / f"{name}_share.zip", "w") as share:
                    share.writestr(f"{name}.json", raw)
                    share.writestr(config, pc)
            telemetry.write_json(folder / "c.json", dict(data, start="standing"))
            telemetry.write_json(folder / "d.json", dict(data, source="ai"))
            paths = folder_bench.sources(folder)
            self.assertEqual([path.name for path in paths], ["a.json", "b_share.zip"])
            archive = folder / "job.zip"
            args = SimpleNamespace(pc_mod=folder / "mods/track.zip", deck_mod="/deck/mods/track.zip",
                                   legacy_vehicle_config=None)
            folder_bench.snapshot(archive, args, paths)
            with zipfile.ZipFile(archive) as bundle:
                manifest = json.loads(bundle.read("job.json"))
                self.assertEqual(manifest["short_start"], 1080)
                self.assertIn("racing_line/guide.html", bundle.namelist())
                for machine, name in (("pc", "a.json"), ("deck", "b.json")):
                    entry, = manifest["entries"][machine]
                    self.assertEqual(entry["name"], name)
                    self.assertEqual(entry["setup"], config)
                    self.assertEqual(bundle.read(entry["source"]), raw)
                    self.assertEqual(bundle.read(f"source/{entry['id']}/setup.pc"), pc)

    def test_shared_setup_is_installed_without_replacing_a_different_file(self):
        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp)
            lap = folder / "lap.json"
            pc = b"recorded setup"
            name = "vehicles/test/recorded.pc"
            telemetry.write_json(lap, dict(vehicle="test", vehicle_config_path=name,
                                       vehicle_config_sha256=bench.digest(pc)))
            lap.with_name("setup.pc").write_bytes(pc)
            ctx = SimpleNamespace(lap=lap, mod=folder / "game/mods/track.zip")
            entry = {"setup": name}
            target = folder / "game" / name
            folder_bench.install_config(ctx, entry)
            self.assertEqual(target.read_bytes(), pc)
            folder_bench.install_config(ctx, entry)
            target.write_bytes(b"other setup")
            with self.assertRaises(ValueError):
                folder_bench.install_config(ctx, entry)
            self.assertEqual(target.read_bytes(), b"other setup")

    def test_report_preserves_station_and_unfinished_recordings(self):
        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp)
            jobs = {"pc": [{"id": "0001", "name": "a.json"}],
                    "deck": [{"id": "0002", "name": "b.json"}]}
            work = folder / "deck/results/0002"
            work.mkdir(parents=True)
            telemetry.write_json(work / "summary.json", dict(source="b.json", machine="deck",
                                  status="finished", results="deck/results/0002", gain_pct=11))
            (work / "attempts.csv").write_text("id,stage\ntrial,search\n", encoding="utf-8")
            folder_bench.report(folder, jobs)
            with (folder / "summary.csv").open(newline="", encoding="utf-8") as file:
                rows = list(csv.DictReader(file))
            self.assertEqual([(r["source"], r["machine"], r["status"]) for r in rows],
                             [("a.json", "pc", "missing"), ("b.json", "deck", "finished")])
            with (folder / "attempts.csv").open(newline="", encoding="utf-8") as file:
                rows = list(csv.DictReader(file))
            self.assertEqual((rows[0]["source"], rows[0]["machine"], rows[0]["id"]),
                             ("b.json", "deck", "trial"))


if __name__ == "__main__":
    unittest.main()
