import hashlib
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch
from zipfile import ZipFile

from manager import app
from beamng import vehicle_config


class SavedSetups(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.model = self.root / "vehicles" / "car"
        self.model.mkdir(parents=True)
        self.window = app.RecorderWindow(Mock(), app.storage.paths(self.root, {}))
        self.window.ready = True
        self.window.user = self.root

    def pair(self, prefix="Rubinho"):
        label = prefix + "_20261220_170606_904595"
        pc = self.model / (label.lower() + ".pc")
        info = self.model / ("info_" + pc.stem + ".json")
        pc.write_text(json.dumps(dict(model="car", Configuration=label, format=2,
                                      parts={"engine": "race"})))
        info.write_text(json.dumps(dict(Configuration=label)))
        return pc, info

    def test_confirmation_and_scope(self):
        ask = self.window.view.ask
        generated = self.pair() + self.pair("Rubinho_backup")
        manual = self.pair("Rubinho_custom") + self.pair("stock")
        ask.return_value = False
        self.window.cleanup()
        self.assertIn("4 files", ask.call_args.args[1])
        self.assertTrue(all(path.exists() for path in generated))
        ask.return_value = True
        self.window.cleanup()
        self.assertFalse(any(path.exists() for path in generated))
        self.assertTrue(all(path.exists() for path in manual))
        pc, info = self.pair()
        info.write_text('{"Configuration": "Manual"}')
        self.assertFalse(app.saved_setups(self.root))
        info.unlink()
        self.assertFalse(app.saved_setups(self.root))

    def test_recheck_before_delete(self):
        pc, info = self.pair()
        pairs = app.saved_setups(self.root)
        pc.write_text(pc.read_text() + " ")
        self.assertEqual(app.remove_setups(pairs), 0)
        self.assertTrue(info.exists())

    def test_reused_setup_in_queued_zip_survives_cleanup(self):
        pc, info = self.pair()
        raw = pc.read_bytes()
        meta = info.read_bytes()
        name = pc.relative_to(self.root).as_posix()
        client = Mock()
        client.lua_json.side_effect = [
            dict(model="car", path=name, reused=True, tuning={"fuel": 20},
                 sha256=hashlib.sha256(raw).hexdigest()),
            dict(pc=raw.hex(), info=meta.hex()),
            dict(parts={"engine": "race"}, mods={}, unknown=[])]
        data = vehicle_config.save_vehicle_config(client, dict(vehicle="car", vehicle_id=3))
        outbox = Mock()
        attempt = app.Attempt(print, self.root, outbox=outbox, driver="Alex")
        attempt.vehicle_saved(client, data)
        lap = self.root / "lap.json"
        attempt.publish(lap, dict(data, info=dict(time_s=90)))
        self.assertEqual(app.remove_setups(app.saved_setups(self.root)), 2)
        self.assertEqual(json.loads(lap.read_bytes())["vehicle_config_path"], name)
        with ZipFile(outbox.enqueue.call_args.args[0]) as archive:
            self.assertEqual(archive.read(name), raw)
            self.assertEqual(archive.read("vehicles/car/" + info.name), meta)

    def test_driver_history(self):
        self.enterContext(patch.object(app.Attempt, "run"))
        ask = self.window.view.prompt
        ask.return_value = " New "
        self.window.pref.author = "Alex"
        self.window.start()
        ask.assert_not_called()
        self.assertEqual(self.window.attempt.driver, "Alex")
        self.window.finished("Done")
        self.window.pref.author = ""
        self.window.start()
        ask.assert_called_once()
        self.assertEqual(self.window.pref.author, "New")
        self.assertEqual(self.window.attempt.driver, "New")
        self.assertEqual(json.loads(self.window.pref.path.read_bytes())["authors"], ["New"])
        self.assertEqual(app.driver_names("New", ["Alex", "New", None]), ["New", "Alex"])
