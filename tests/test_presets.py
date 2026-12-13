import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "lib"))

from snd import presets, util  # noqa: E402


class PresetTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.old_dir = util.PRESETS_DIR
        util.PRESETS_DIR = self.tmp.name

    def tearDown(self):
        util.PRESETS_DIR = self.old_dir
        self.tmp.cleanup()

    def test_save_and_load_roundtrip(self):
        preset = {
            "name": "test",
            "description": "roundtrip",
            "preamp": -3.0,
            "bands": [{"type": "peaking", "freq": 1000.0, "gain": -2.0, "q": 1.0}],
        }
        presets.save(preset)
        loaded = presets.load("test")
        self.assertEqual(loaded["name"], "test")
        self.assertEqual(loaded["preamp"], -3.0)
        self.assertEqual(loaded["bands"][0]["freq"], 1000.0)
        self.assertIn("test", presets.list_names())

    def test_default_presets_are_valid(self):
        root = os.path.join(os.path.dirname(__file__), "..", "presets")
        for name in sorted(os.listdir(root)):
            if not name.endswith(".yaml"):
                continue
            data = util.read_yaml(os.path.join(root, name))
            normalized = presets.normalize(data)
            self.assertEqual(normalized["name"], name[:-5])

    def test_invalid_name_rejected(self):
        with self.assertRaises(ValueError):
            presets.normalize({"name": "../evil", "bands": []})

    def test_frequency_range(self):
        with self.assertRaises(ValueError):
            presets.normalize({"name": "x", "bands": [{"type": "peaking", "freq": 5, "gain": 0}]})

    def test_q_range(self):
        with self.assertRaises(ValueError):
            presets.normalize({"name": "x", "bands": [{"type": "peaking", "freq": 1000, "gain": 0, "q": 50}]})

    def test_shelf_gets_default_slope(self):
        normalized = presets.normalize({
            "name": "x",
            "bands": [{"type": "lowshelf", "freq": 100, "gain": 3}],
        })
        self.assertEqual(normalized["bands"][0]["slope"], 12.0)

    def test_delete_missing(self):
        with self.assertRaises(ValueError):
            presets.delete("nope")


if __name__ == "__main__":
    unittest.main()
