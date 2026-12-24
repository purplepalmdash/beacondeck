"""Unit tests for effects.py / hw.py (no I2C hardware required)."""
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))

import effects  # noqa: E402
import hw  # noqa: E402


class TestEffectsCatalogue(unittest.TestCase):
    def test_effects_present(self):
        ids = {e["id"] for e in effects.EFFECTS}
        expected = {"off", "static", "breath", "colorcycle", "rainbow", "wave",
                    "comet", "starrysky", "smart", "audio", "input"}
        self.assertEqual(ids, expected)

    def test_disabled_effects(self):
        self.assertTrue(effects.EFFECT_MAP["audio"].get("disabled"))
        self.assertTrue(effects.EFFECT_MAP["input"].get("disabled"))
        self.assertNotIn("audio", effects.ENABLED_IDS)
        self.assertNotIn("input", effects.ENABLED_IDS)

    def test_controls_exist(self):
        meta_keys = set(effects.CONTROL_META)
        for e in effects.EFFECTS:
            for c in e["controls"]:
                self.assertIn(c, meta_keys, "%s uses unknown control %s" % (e["id"], c))


class TestColour(unittest.TestCase):
    def test_hex(self):
        self.assertEqual(effects.hex_to_rgb("#FF0000"), (255, 0, 0))
        self.assertEqual(effects.hex_to_rgb("00ff00"), (0, 255, 0))
        self.assertIsNone(effects.hex_to_rgb("#12345"))
        self.assertIsNone(effects.hex_to_rgb("zzzzzz"))
        self.assertEqual(effects.rgb_to_hex((255, 128, 0)), "#ff8000")

    def test_hsv(self):
        self.assertEqual(tuple(round(v) for v in effects.hsv_to_rgb(0.0, 1, 1)), (255, 0, 0))
        self.assertEqual(tuple(round(v) for v in effects.hsv_to_rgb(1 / 3, 1, 1)), (0, 255, 0))
        self.assertEqual(tuple(round(v) for v in effects.hsv_to_rgb(2 / 3, 1, 1)), (0, 0, 255))


class TestSanitize(unittest.TestCase):
    def test_clamp(self):
        st = effects.sanitize_state({
            "effect": "static", "color": "ABCDEF", "brightness": 999,
            "speed": -5, "wave_length": 1, "tail_length": 999,
            "direction": "reverse", "density": "bad",
        })
        self.assertEqual(st["effect"], "static")
        self.assertEqual(st["color"], "#abcdef")
        self.assertEqual(st["brightness"], 100)
        self.assertEqual(st["speed"], 0)
        self.assertEqual(st["wave_length"], 8)
        self.assertEqual(st["tail_length"], 64)
        self.assertEqual(st["direction"], "reverse")
        self.assertEqual(st["density"], effects.DEFAULT_STATE["density"])

    def test_rejects_disabled_and_unknown(self):
        st = effects.sanitize_state({"effect": "audio", "color": "#ffffff"})
        self.assertEqual(st["effect"], effects.DEFAULT_STATE["effect"])
        st = effects.sanitize_state({"effect": "nope"})
        self.assertEqual(st["effect"], effects.DEFAULT_STATE["effect"])


class TestRenderer(unittest.TestCase):
    def setUp(self):
        self.r = effects.Renderer(128)
        self.base = dict(effects.DEFAULT_STATE)

    def _state(self, **kw):
        st = dict(self.base)
        st.update(kw)
        return st

    def _check_frame(self, frame):
        self.assertEqual(len(frame), 128)
        for px in frame:
            self.assertEqual(len(px), 3)
            for v in px:
                self.assertIsInstance(v, int)
                self.assertGreaterEqual(v, 0)
                self.assertLessEqual(v, 255)

    def test_all_enabled_effects_render(self):
        for eff in effects.ENABLED_IDS:
            st = self._state(effect=eff, brightness=100)
            frame = self.r.render(st, 1.25)
            self._check_frame(frame)

    def test_off_is_black(self):
        frame = self.r.render(self._state(effect="off", brightness=100, color="#ffffff"), 2.0)
        self._check_frame(frame)
        self.assertTrue(all(p == (0, 0, 0) for p in frame))

    def test_static_scaling(self):
        frame = self.r.render(self._state(effect="static", brightness=100, color="#ff0000"), 0.0)
        self.assertTrue(all(p == (255, 0, 0) for p in frame))
        frame = self.r.render(self._state(effect="static", brightness=50, color="#ff0000"), 0.0)
        self.assertTrue(all(p == (127, 0, 0) for p in frame))
        frame = self.r.render(self._state(effect="static", brightness=0, color="#ffffff"), 0.0)
        self.assertTrue(all(p == (0, 0, 0) for p in frame))

    def test_breath_varies_over_time(self):
        st = self._state(effect="breath", brightness=100, color="#ffffff", speed=80)
        vals = [self.r.render(st, t)[0][0] for t in (0.0, 0.4, 0.8, 1.2)]
        self.assertGreater(max(vals), min(vals))

    def test_rainbow_spatial_and_temporal(self):
        st = self._state(effect="rainbow", brightness=100, speed=60)
        f1 = self.r.render(st, 1.0)
        f2 = self.r.render(st, 2.0)
        self.assertGreater(len({p for p in f1}), 20)
        self.assertNotEqual(f1, f2)
        # brightness 0 -> black
        f0 = self.r.render(self._state(effect="rainbow", brightness=0), 1.0)
        self.assertTrue(all(p == (0, 0, 0) for p in f0))

    def test_wave_spatial(self):
        st = self._state(effect="wave", brightness=100, color="#00ffff", speed=50, wave_length=24)
        f = self.r.render(st, 0.9)
        self.assertGreater(len(set(p[1] for p in f)), 5)

    def test_comet_has_light(self):
        st = self._state(effect="comet", brightness=100, color="#ffffff", speed=80, density=80)
        any_lit = False
        for t in (0.1, 0.3, 0.5, 0.7, 0.9, 1.1):
            f = self.r.render(st, t)
            if any(p != (0, 0, 0) for p in f):
                any_lit = True
                break
        self.assertTrue(any_lit)

    def test_starrysky_background_and_stars(self):
        st = self._state(effect="starrysky", brightness=100, color="#ffffff",
                         bg_color="#102030", density=80, speed=50)
        f = self.r.render(st, 1.0)
        bg = (int(16 * 0.85), int(32 * 0.85), int(48 * 0.85))
        self.assertTrue(all(p == bg or max(p) > max(bg) for p in f))
        self.assertTrue(any(p != bg for p in f))

    def test_colorcycle_all_equal(self):
        st = self._state(effect="colorcycle", brightness=100, speed=80)
        f1 = self.r.render(st, 0.5)
        f2 = self.r.render(st, 2.0)
        self.assertEqual(len(set(f1)), 1)
        self.assertNotEqual(f1[0], f2[0])

    def test_smart_render(self):
        frame = self.r.render(self._state(effect="smart", brightness=70), 0.5)
        self._check_frame(frame)
        self.assertEqual(len(set(frame)), 1)


class TestFrameEncoding(unittest.TestCase):
    def test_write_frame_bytes(self):
        captured = {}
        old = hw._xfer
        hw._xfer = lambda fd, addr, wbuf=None, rlen=0: captured.update(addr=addr, buf=bytes(wbuf)) or b""
        try:
            dev = hw.STCDevice()
            dev.fd = 1
            dev.n1, dev.n2 = 64, 64
            pixels = [(1, 2, 3)] * 128
            dev.write_frame(pixels)
        finally:
            hw._xfer = old
        buf = captured["buf"]
        self.assertEqual(len(buf), 389)
        self.assertEqual(buf[0:5], bytes([0x00, 0x53, 0x02, 64, 64]))
        self.assertEqual(buf[5:8], bytes([2, 1, 3]))  # G, R, B for (r=1,g=2,b=3)
        self.assertEqual(captured["addr"], 0x43)


if __name__ == "__main__":
    unittest.main(verbosity=2)