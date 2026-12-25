"""Exercise the release boundaries without importing the optional study."""
import subprocess
import sys
import unittest
from pathlib import Path

from tracks import registry

ROOT = Path(__file__).resolve().parents[1]


class ComponentTests(unittest.TestCase):
    def isolated(self, actions, forbidden):
        # A fresh interpreter catches imports hidden by previous tests and site packages.
        subprocess.run([sys.executable, "-B", "-S", "-c", f"""
import sys
blocked = {("experiments", "racing_line", *forbidden)!r}
class Boundary:
    def find_spec(self, name, path=None, target=None):
        if name.split(".")[0] in blocked:
            raise AssertionError(name)
sys.meta_path.insert(0, Boundary())
{actions}
"""], cwd=ROOT, check=True)

    def test_site_without_local_components(self):
        self.isolated("from web import server\nassert server.analysis.TRACK.sections",
                      ("beamng", "bench", "manager", "recorder", "installer", "dashboard", "tkinter"))

    def test_mod_without_manager_or_site(self):
        self.isolated("from installer import setup\nassert setup.native.payload()",
                      ("manager", "web", "bench", "dashboard", "tkinter"))

    def test_recorders_and_manager_without_bench_or_site(self):
        self.isolated("import record_lap, record_telemetry\nfrom manager import app", ("web", "bench"))

    def test_bench_without_manager_or_site(self):
        self.isolated("from bench import ai\nassert ai.LAPLAB.is_file()", ("web", "manager", "installer", "recorder"))

    def test_packaged_instructions_match_the_updater(self):
        from manager.recorder_update import VERSION
        first = (ROOT / "installer/START HERE.txt").read_text(encoding="utf-8").splitlines()[0]
        self.assertIn(f"Rubinho Lap Recorder {VERSION} ", first)

    def test_map_link_and_distribution(self):
        from web import courses
        header = courses.page((ROOT / "web/header.html").read_bytes(), registry.DEFAULT).decode()
        for course in registry.COURSES:
            self.assertIn(course.DISTRIBUTION, header)
            self.assertIn(course.MAP_VERSION, header)
        for file in ("installer/setup.nsi", "installer/START HERE.txt", "README.md"):
            for course in registry.COURSES:
                self.assertIn(course.DISTRIBUTION, (ROOT / file).read_text(encoding="utf-8"))
        for file in ("installer/build.ps1", "installer/setup.ps1", "installer/setup.nsi", "installer/recorder.spec"):
            text = (ROOT / file).read_text(encoding="utf-8")
            for course in registry.COURSES:
                self.assertNotIn(course.ARCHIVE.lower(), text.lower())
            self.assertNotIn("experiments", text)
