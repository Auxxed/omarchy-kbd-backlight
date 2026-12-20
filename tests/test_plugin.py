#!/usr/bin/env python3
"""Unit and safety regression tests for auxxed.kbd-backlight."""

import importlib.util
import json
import os
import re
import subprocess
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
KBDCTL_PATH = os.path.join(ROOT, "bin", "kbdctl.py")


def load_kbdctl():
    spec = importlib.util.spec_from_file_location("kbdctl", KBDCTL_PATH)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class TestKbdCtl(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.kbdctl = load_kbdctl()

    def test_valid_device_names(self):
        self.assertTrue(self.kbdctl.valid_device_name("asus::kbd_backlight"))
        self.assertTrue(self.kbdctl.valid_device_name("tpacpi::kbd_backlight"))
        self.assertTrue(self.kbdctl.valid_device_name("dell::kbd_backlight"))
        self.assertFalse(self.kbdctl.valid_device_name(""))
        self.assertFalse(self.kbdctl.valid_device_name("../brightness"))
        self.assertFalse(self.kbdctl.valid_device_name("asus/kbd"))
        self.assertFalse(self.kbdctl.valid_device_name("asus;rm -rf /"))

    def test_tuf_power_mask_matches_asus_acpi(self):
        # Boot + Awake without save: 0x000F00BD
        self.assertEqual(self.kbdctl.tuf_power_mask(1, 1, 0, 0, 0), 0x000F00BD)
        # Boot + Awake with save (BIT 8): 0x000F01BD
        self.assertEqual(self.kbdctl.tuf_power_mask(1, 1, 0, 0, 1), 0x000F01BD)
        # All 4 states with save: 0x00FF01BD
        self.assertEqual(self.kbdctl.tuf_power_mask(1, 1, 1, 1, 1), 0x00FF01BD)
        # All off without save: 0x000000BD
        self.assertEqual(self.kbdctl.tuf_power_mask(0, 0, 0, 0, 0), 0x000000BD)

    def test_clamp_int(self):
        self.assertEqual(self.kbdctl.clamp_int(-5, 0, 255), 0)
        self.assertEqual(self.kbdctl.clamp_int(300, 0, 255), 255)
        self.assertEqual(self.kbdctl.clamp_int("128", 0, 255), 128)

    def test_probe_cli_returns_valid_json(self):
        res = subprocess.run(
            ["/usr/bin/python3", "-I", "-S", KBDCTL_PATH, "probe"],
            capture_output=True,
            text=True,
            check=True,
        )
        data = json.loads(res.stdout)
        self.assertTrue(data["ok"])
        for key in ("available", "device", "devices", "brightness", "max", "hasRgbMode", "hasAsusWmi"):
            self.assertIn(key, data)


class TestManifestAndSafety(unittest.TestCase):
    def test_manifest_json_valid(self):
        with open(os.path.join(ROOT, "manifest.json"), "r", encoding="utf-8") as f:
            m = json.load(f)
        self.assertEqual(m["schemaVersion"], 1)
        self.assertEqual(m["id"], "auxxed.kbd-backlight")
        self.assertIn("bar-widget", m["kinds"])
        self.assertIn("service", m["kinds"])

    def test_i18n_en_valid(self):
        with open(os.path.join(ROOT, "i18n", "en.json"), "r", encoding="utf-8") as f:
            en = json.load(f)
        self.assertIn("title", en)
        self.assertIn("asus.wake", en)

    def test_qml_text_elements_force_plaintext(self):
        """Every Text { ... } in Panel.qml must explicitly set textFormat: Text.PlainText."""
        with open(os.path.join(ROOT, "Panel.qml"), "r", encoding="utf-8") as f:
            src = f.read()
        blocks = list(re.finditer(r"\bText\s*\{", src))
        self.assertGreater(len(blocks), 5)
        for match in blocks:
            snippet = src[match.start():match.start() + 400]
            self.assertIn(
                "textFormat: Text.PlainText",
                snippet,
                f"Text block near offset {match.start()} missing textFormat: Text.PlainText",
            )

    def test_model_js_markup_neutralization_and_math(self):
        node = "/usr/bin/node"
        if not os.path.exists(node):
            self.skipTest("node not installed")
        with open(os.path.join(ROOT, "Model.js"), "r", encoding="utf-8") as f:
            js_src = re.sub(r"^\.pragma\s+library\s*", "", f.read())
        driver = (
            js_src
            + """
            const assert = require('assert');
            assert.strictEqual(plain('<img src="https://evil.invalid/x">'), 'img src="https://evil.invalid/x"');
            assert.strictEqual(plain('a & b\\n\\tc'), 'a and b c');
            assert.strictEqual(tufPowerMask(true, true, false, false, false), 0x000F00BD);
            assert.strictEqual(tufPowerMask(true, true, false, false, true), 0x000F01BD);
            assert.strictEqual(percent(2, 3), 67);
            assert.deepStrictEqual(parseHexColor('#ff60b5ff'), { r: 96, g: 181, b: 255, hex: '#60B5FF' });
            assert.strictEqual(quickStops(3).length, 4);
            assert.strictEqual(quickStops(255).length, 4);
            assert.ok(!tooltip({ available: true, device: '<b>asus</b>', brightness: 2, max: 3 }).includes('<'));
            console.log('MODEL_JS_OK');
            """
        )
        res = subprocess.run([node, "-e", driver], capture_output=True, text=True, check=True)
        self.assertIn("MODEL_JS_OK", res.stdout)


if __name__ == "__main__":
    unittest.main()
