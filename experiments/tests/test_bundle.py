"""Portable evidence must preserve exact audited bytes and exclude private exports."""
import contextlib
import io
import json
import os
import tempfile
import unittest
import zipfile
from pathlib import Path

from experiments.racing_line import bench, bundle


class BundleTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.addCleanup(os.chdir, Path.cwd())
        os.chdir(temp.name)
        self.source = Path("experiments/beamlap/inputs/replay-42.beamlap")
        self.source.parent.mkdir(parents=True)
        self.data = dict(course=dict(levelId="gheo_interlagos", closed=True), direction="forward",
                         lapTime=101.2, trace=dict(hz=10, samples=[[1, 2, 3, 4, 5, 6, 7, 8]]))
        self.output = Path("exports/reference.zip")

    def test_pending_search_is_packaged_without_becoming_a_finalist(self):
        root = Path("experiments")
        folder = root/"primary-explore"
        folder.mkdir()
        (folder/"policy.json").write_text("{}")
        (folder/"campaign-state.json").write_text('{"phase":"search"}')
        confirmed = dict(study=bundle.confirmation.NAME)
        pending = dict(study=folder.name,comparisons=[])
        file = root/"integrity.json"
        file.write_text(json.dumps(dict(studies=[confirmed,pending])))
        self.assertEqual(bundle.campaigns(),([],[folder.name]))
        self.assertEqual(bundle.study_flags()," --paused explore")
        self.assertEqual(bundle.extensions(),[folder.name])
        for bad in ([pending,pending],[dict(pending,comparisons=[1])],[dict(pending,study="primary-../bad")]):
            file.write_text(json.dumps(dict(studies=[confirmed,*bad])))
            with self.assertRaises(ValueError):
                bundle.campaigns()

    def record(self):
        self.source.write_bytes(json.dumps(self.data).encode())
        return dict(input=self.source.as_posix(), replay=42, input_sha256=bench.digest(self.source.read_bytes()))

    def test_only_the_fingerprinted_numeric_public_trace_is_selected(self):
        row = self.record()
        self.assertEqual(bundle.public_input(row), self.source)
        with self.assertRaises(ValueError):
            bundle.public_input(dict(row, replay=43))
        with self.assertRaises(ValueError):
            bundle.public_input(dict(row, input="downloads/recording.beamlap"))
        self.source.write_bytes(self.source.read_bytes() + b"\n")
        with self.assertRaises(ValueError):
            bundle.public_input(row)

    def test_even_a_matching_fingerprint_cannot_admit_extra_metadata(self):
        for obj in [self.data, self.data["trace"], self.data["course"]]:
            obj["unexpected"] = True
            with self.assertRaises(ValueError):
                bundle.public_input(self.record())
            del obj["unexpected"]
        for invalid in ("text", float("inf"), True, None, {}):
            self.data["trace"]["samples"][0][3] = invalid
            with self.assertRaises(ValueError):
                bundle.public_input(self.record())

    def test_indexed_paths_are_local_and_unambiguous(self):
        self.record()
        for key in ["../outside.json", "/root/path", "data\\one", "C:/foo", "a/../b", "src/RESUME.md",
                    "START-HERE.txt", "sha256sums.txt"]:
            with self.assertRaises(ValueError):
                bundle.verify_files({key: self.source})
        with self.assertRaises(ValueError):
            bundle.verify_files({"one": self.source, "One": self.source})
        with self.assertRaises(ValueError):
            bundle.verify_files({"one": self.source.absolute()})
        local = Path("resume.md")
        local.write_bytes(b"local")
        with self.assertRaises(ValueError):
            bundle.verify_files({"other.md": local})

    def test_verify_every_member_and_keep_existing_output(self):
        row = self.record()
        files = {self.source.as_posix(): bundle.public_input(row)}
        with contextlib.redirect_stdout(io.StringIO()):
            bundle.write(self.output, files, "Guide\n")
            backup = self.output.read_bytes()
            bundle.write(self.output, files, "Guide\n")
            with zipfile.ZipFile(self.output) as saved:
                checks = saved.read(bundle.CHECKS).decode().splitlines()
                self.assertEqual(len(checks), 2)
                for line in checks:
                    sha, name = line.split("  ", 1)
                    self.assertEqual(sha, bench.digest(saved.read(name)))
            self.source.write_bytes(b"changed")
            with self.assertRaises(ValueError):
                bundle.write(self.output, files, "Guide\n")
            with self.assertRaises(ValueError):
                bundle.write(self.output, {"different": self.source}, "Guide\n")
            self.assertEqual(backup, self.output.read_bytes())
