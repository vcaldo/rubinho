import csv
import json
import os
import tempfile
import unittest
import zipfile
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from bench import ai as ai_lap
from shared import telemetry
from experiments.racing_line import bench, campaign, evidence, folder_bench, limits


class FolderBenchTests(unittest.TestCase):
    def test_worker_resumes_partial_recording_and_skips_completed_one(self):
        cwd = Path.cwd()
        with tempfile.TemporaryDirectory() as temp:
            try:
                os.chdir(temp)
                entries = [dict(id="0001", name="done.json", source="done.json"),
                           dict(id="0002", name="partial.json", source="partial.json")]
                telemetry.write_json(Path("job.json"), dict(
                    entries={"deck": entries}, mods={"deck": "track.zip"},
                    short_start=1080, legacy_config=None))
                done, partial = Path("results/0001"), Path("results/0002")
                done.mkdir(parents=True)
                partial.mkdir(parents=True)
                telemetry.write_json(done / "summary.json", dict(status="finished", best_line="best-line.json"))
                telemetry.write_json(partial / "summary.json", dict(status="failed", reason="reset"))
                telemetry.write_json(partial / "protocol.json", {})
                existing = [dict(id="measured", stage="reference")]

                def continue_lap(ctx, course, summary, rows):
                    self.assertEqual(ctx.work, partial)
                    self.assertEqual(rows, existing)
                    self.assertNotIn("reason", summary)

                with patch.object(folder_bench, "check_station"), \
                        patch.object(folder_bench.track, "load_track"), \
                        patch.object(folder_bench.evidence, "index", return_value=existing), \
                        patch.object(folder_bench.control, "verify"), \
                        patch.object(folder_bench, "install_config"), \
                        patch.object(folder_bench.export, "export"), \
                        patch.object(folder_bench, "run_lap", side_effect=continue_lap) as run:
                    self.assertEqual(folder_bench.worker("resume-drive", "deck"), 0)
                    run.assert_called_once()
                self.assertEqual(bench.read(done / "summary.json")["best_line"], "best-line.json")
                self.assertEqual(bench.read(partial / "resume-history.json")[0]["summary"]["reason"], "reset")
                self.assertEqual(bench.read(partial / "summary.json")["status"], "finished")
            finally:
                os.chdir(cwd)

    def test_resume_keeps_station_for_recording_without_prior_reference(self):
        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp)
            lap = folder / "aria.json"
            telemetry.write_json(lap, dict(schema=telemetry.SCHEMA, source="human", start="rolling"))
            previous = folder / "old"
            old_summary = previous / "deck/results/0002/summary.json"
            old_summary.parent.mkdir(parents=True)
            telemetry.write_json(old_summary, dict(reason="vehicle model unavailable: ariahatch"))
            args = SimpleNamespace(pc_mod=folder / "mods/track.zip", deck_mod="/deck/mods/track.zip",
                                   legacy_vehicle_config=None)
            package = folder / "job.zip"
            old = {"aria.json": ("deck", {"id": "0002"})}
            with patch.object(folder_bench, "previous_job", return_value=(previous, old, {})), \
                    patch.object(folder_bench, "package_references", return_value=0):
                folder_bench.snapshot(package, args, [lap])
            with zipfile.ZipFile(package) as bundle:
                entries = json.loads(bundle.read("job.json"))["entries"]
            self.assertEqual(entries["pc"], [])
            self.assertEqual(entries["deck"][0]["name"], "aria.json")
            self.assertEqual(entries["deck"][0]["reuse_count"], 0)

    def test_resume_packages_first_three_reference_times_only(self):
        with tempfile.TemporaryDirectory() as temp:
            previous = Path(temp)
            source = previous / "pc/source/0001/lap.json"
            source.parent.mkdir(parents=True)
            data = b'{"reference":"original"}'
            source.write_bytes(data)
            work = previous / "deck/results/0001"
            work.mkdir(parents=True)
            telemetry.write_json(work.parent / "station.json", dict(track_sha256="track"))
            telemetry.write_json(work / "protocol.json", dict(
                source_sha256=bench.digest(data), settings=bench.settings(1080)))
            rows = []
            for i in range(5):
                row = dict(id=f"trial-{i}", line="seam", stage="reference", status="finished",
                           rolling_lap_s=100 + i, outlap={"mode": "short"},
                           laps=[dict(start="rolling", valid=False, reasons=["exit"])])
                rows.append(row)
                raw = work / "raw" / row["id"]
                raw.mkdir(parents=True)
                telemetry.write_json(raw / "attempt.json", row)
            old_entry = dict(id="0001", source="source/0001/lap.json")
            package = previous / "resume.zip"
            with zipfile.ZipFile(package, "w") as bundle, \
                    patch.object(evidence, "records", return_value=rows), \
                    patch.object(folder_bench.control, "verify") as verify:
                count = folder_bench.package_references(bundle, previous, old_entry, "deck", "0005", data)
            self.assertEqual(count, 3)
            self.assertEqual(verify.call_args.args[2], rows[:3])
            with zipfile.ZipFile(package) as bundle:
                self.assertIn("reuse/0005/raw/trial-2/attempt.json", bundle.namelist())
                self.assertNotIn("reuse/0005/raw/trial-3/attempt.json", bundle.namelist())

    def test_import_preserves_original_attempt_and_applies_only_policy_changes(self):
        with tempfile.TemporaryDirectory() as temp:
            work = Path(temp)
            original = dict(source="lap.json", settings=bench.settings(1080))
            telemetry.write_json(work / "original-protocol.json", original)
            meta = dict(id="test", status="finished", stage="reference", line="seam",
                        protocol_sha256=bench.digest((work / "original-protocol.json").read_bytes()))
            telemetry.write_json(work / "attempt.json", meta)
            raw_bytes = (work / "attempt.json").read_bytes()
            updated = dict(original, contact_policy=limits.CONTACT_POLICY, reference_policy=bench.REFERENCE_POLICY)
            telemetry.write_json(work / "reference-protocol.json", updated)
            telemetry.write_json(work / "reference-import.json", dict(
                job="old", machine="deck", attempt_sha256=bench.digest(raw_bytes)))
            result = evidence.imported_reference(work, meta)
            self.assertEqual(result["reference_policy"], bench.REFERENCE_POLICY)
            self.assertTrue(result["reference_target"])
            self.assertEqual((work / "attempt.json").read_bytes(), raw_bytes)
            telemetry.write_json(work / "reference-protocol.json", dict(updated, source="other.json"))
            with self.assertRaisesRegex(ValueError, "Invalid imported reference"):
                evidence.imported_reference(work, meta)

    def test_resume_measures_fresh_reference_if_live_conditions_differ(self):
        cwd = Path.cwd()
        with tempfile.TemporaryDirectory() as temp:
            try:
                os.chdir(temp)
                reuse = Path("reuse/0001")
                reuse.mkdir(parents=True)
                Path("results").mkdir()
                station = dict(track_sha256="track")
                telemetry.write_json(reuse / "station.json", station)
                telemetry.write_json(Path("results/station.json"), station)
                prior = dict(settings=bench.settings(1080), game="0.41")
                telemetry.write_json(reuse / "protocol.json", prior)
                ctx = SimpleNamespace(entry=dict(id="0001", resumed_from="old", reuse_count=3),
                                      work=Path("results/0001"), lap=Path("lap.json"))
                summary, rows = {}, []
                new_spec = dict(prior, game="0.42", contact_policy=limits.CONTACT_POLICY,
                                reference_policy=bench.REFERENCE_POLICY)
                with patch.object(campaign, "preflight", return_value=new_spec):
                    folder_bench.reuse_references(ctx, None, "seam", summary, rows)
                self.assertEqual(summary["reused_references"], 0)
                self.assertIn("game", summary["resume_note"])
                self.assertFalse((ctx.work / "protocol.json").exists())
                self.assertEqual(rows, [])
            finally:
                os.chdir(cwd)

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
                self.assertIn("experiments/racing_line/guide.html", bundle.namelist())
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
