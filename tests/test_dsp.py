import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "lib"))

from snd import dsp, util  # noqa: E402


FLAT = {"name": "flat", "preamp": 0.0, "bands": []}


class RenderTests(unittest.TestCase):
    def setUp(self):
        self.cfg = dict(util.DEFAULT_CONFIG)

    def test_flat_has_empty_pipeline(self):
        config = dsp.render(FLAT, self.cfg, "USB DAC")
        self.assertEqual(config["pipeline"], [])
        self.assertEqual(config["filters"], {})
        self.assertEqual(config["devices"]["playback"]["device"], "USB DAC")

    def test_preamp_and_bands(self):
        preset = {
            "name": "x",
            "preamp": -3.0,
            "bands": [
                {"type": "peaking", "freq": 1000.0, "gain": -2.0, "q": 1.0},
                {"type": "lowshelf", "freq": 80.0, "gain": 3.0, "slope": 12.0},
            ],
        }
        config = dsp.render(preset, self.cfg, "DAC")
        self.assertIn("preamp", config["filters"])
        self.assertEqual(config["filters"]["preamp"]["parameters"]["gain"], -3.0)
        self.assertEqual(config["filters"]["band0"]["parameters"]["type"], "Peaking")
        self.assertEqual(config["filters"]["band1"]["parameters"]["type"], "Lowshelf")
        self.assertEqual(config["filters"]["band1"]["parameters"]["slope"], 12.0)
        self.assertEqual(config["pipeline"][0]["names"], ["preamp", "band0", "band1"])

    def test_bypass_drops_all_filters(self):
        preset = {
            "name": "x",
            "preamp": -3.0,
            "bands": [{"type": "peaking", "freq": 1000.0, "gain": -2.0, "q": 1.0}],
        }
        config = dsp.render(preset, self.cfg, "DAC", bypass=True)
        self.assertEqual(config["pipeline"], [])
        self.assertEqual(config["filters"], {})

    def test_loudness_filter(self):
        preset = dict(FLAT, loudness={"ref": -20.0, "high": 7.0, "low": 8.0})
        config = dsp.render(preset, self.cfg, "DAC")
        self.assertEqual(config["filters"]["loudness"]["type"], "Loudness")
        self.assertEqual(config["filters"]["loudness"]["parameters"]["fader"], "Main")

    def test_limiter_filter(self):
        preset = dict(FLAT, limiter={"clip_limit": -0.5, "soft_clip": True})
        config = dsp.render(preset, self.cfg, "DAC")
        self.assertEqual(config["filters"]["limiter"]["type"], "Limiter")
        self.assertEqual(config["filters"]["limiter"]["parameters"]["clip_limit"], -0.5)
        self.assertIn("limiter", config["pipeline"][0]["names"])

    def test_band_types(self):
        for kind, expected in (("highpass", "Highpass"), ("lowpass", "Lowpass"),
                               ("notch", "Notch"), ("bandpass", "Bandpass")):
            band = dsp.band_to_filter({"type": kind, "freq": 1000.0, "q": 0.707})
            self.assertEqual(band["parameters"]["type"], expected)

    def test_unknown_band_type(self):
        with self.assertRaises(ValueError):
            dsp.band_to_filter({"type": "magic", "freq": 1000.0})


if __name__ == "__main__":
    unittest.main()
