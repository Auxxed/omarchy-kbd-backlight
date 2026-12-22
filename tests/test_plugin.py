#!/usr/bin/env python3
"""Unit and safety regression tests for auxxed.kbd-backlight."""

import importlib.util
import json
import os
import re
import shutil
import subprocess
import tempfile
import unittest
from unittest import mock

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

    def test_no_root_self_elevation_subcommands(self):
        self.assertFalse(hasattr(self.kbdctl, "run_pkexec_self"))
        for removed_cmd in ("set-rgb-root", "asus-power-root", "asus-wake-root", "udev-root"):
            res = subprocess.run(
                ["/usr/bin/python3", "-I", "-S", KBDCTL_PATH, removed_cmd],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertNotEqual(res.returncode, 0)
            data = json.loads(res.stdout)
            self.assertFalse(data["ok"])

    def test_run_privileged_rejects_interpreters_and_checkout_scripts(self):
        for bad_argv in (
            ["/usr/bin/python3", "-I", "-S", KBDCTL_PATH, "probe"],
            ["/usr/bin/sh", "-c", "id"],
            ["/bin/bash", "-c", "id"],
            [KBDCTL_PATH, "probe"],
            [],
        ):
            with self.assertRaises(self.kbdctl.PrivilegedError):
                self.kbdctl.run_privileged(bad_argv)

    def test_set_rgb_uses_pkexec_tee_when_not_writable(self):
        with tempfile.TemporaryDirectory() as td:
            dev_dir = os.path.join(td, "asus::kbd_backlight")
            os.makedirs(dev_dir)
            rgb_file = os.path.join(dev_dir, "kbd_rgb_mode")
            with open(rgb_file, "w", encoding="utf-8") as f:
                f.write("")

            calls = []

            def fake_run(cmd, input=None, capture_output=True, text=True, check=False):
                calls.append((cmd, input))
                return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")

            with (
                mock.patch.object(self.kbdctl, "LEDS_ROOT", td),
                mock.patch.object(self.kbdctl.os, "geteuid", return_value=1000),
                mock.patch.object(self.kbdctl.os, "access", return_value=False),
                mock.patch.object(self.kbdctl.subprocess, "run", side_effect=fake_run),
            ):
                out = self.kbdctl.cmd_set_rgb("asus::kbd_backlight", 1, 10, 20, 30, 2, 1)

            self.assertTrue(out["ok"])
            self.assertEqual(len(calls), 2)
            self.assertEqual(calls[0], (["/usr/bin/pkexec", "/usr/bin/tee", rgb_file], "0 1 10 20 30 2\n"))
            self.assertEqual(calls[1], (["/usr/bin/pkexec", "/usr/bin/tee", rgb_file], "1 1 10 20 30 2\n"))

    def test_set_rgb_writes_directly_when_writable(self):
        with tempfile.TemporaryDirectory() as td:
            dev_dir = os.path.join(td, "asus::kbd_backlight")
            os.makedirs(dev_dir)
            rgb_file = os.path.join(dev_dir, "kbd_rgb_mode")
            with open(rgb_file, "w", encoding="utf-8") as f:
                f.write("")

            with (
                mock.patch.object(self.kbdctl, "LEDS_ROOT", td),
                mock.patch.object(self.kbdctl.os, "geteuid", return_value=1000),
                mock.patch.object(self.kbdctl.subprocess, "run") as mock_run,
            ):
                out = self.kbdctl.cmd_set_rgb("asus::kbd_backlight", 0, 255, 128, 64, 1, 0)

            self.assertTrue(out["ok"])
            mock_run.assert_not_called()
            with open(rgb_file, "r", encoding="utf-8") as f:
                self.assertEqual(f.read(), "0 0 255 128 64 1\n")

    def test_resolve_led_attr_rejects_symlinks_and_traversal(self):
        with tempfile.TemporaryDirectory() as td:
            dev_dir = os.path.join(td, "asus::kbd_backlight")
            os.makedirs(dev_dir)
            target = os.path.join(td, "outside")
            with open(target, "w", encoding="utf-8") as f:
                f.write("x")
            os.symlink(target, os.path.join(dev_dir, "kbd_rgb_mode"))

            with mock.patch.object(self.kbdctl, "LEDS_ROOT", td):
                self.assertIsNone(self.kbdctl.resolve_led_attr("asus::kbd_backlight", "kbd_rgb_mode"))
                self.assertIsNone(self.kbdctl.resolve_led_attr("../etc", "kbd_rgb_mode"))
                self.assertIsNone(self.kbdctl.resolve_led_attr("asus::kbd_backlight", "passwd"))

    def test_asus_power_uses_allowlisted_tee_and_cat(self):
        with tempfile.TemporaryDirectory() as td:
            platform_dir = os.path.join(td, "platform")
            debug_dir = os.path.join(td, "debug")
            os.makedirs(platform_dir)

            calls = []

            def fake_run(cmd, input=None, capture_output=True, text=True, check=False):
                calls.append((cmd, input))
                stdout = "DEVS(0x100057, 0xf00bd) = 0x1\n" if cmd[1] == "/usr/bin/cat" else ""
                return subprocess.CompletedProcess(cmd, 0, stdout=stdout, stderr="")

            with (
                mock.patch.object(self.kbdctl, "ASUS_WMI_PLATFORM", platform_dir),
                mock.patch.object(self.kbdctl, "ASUS_WMI_DEBUG", debug_dir),
                mock.patch.object(self.kbdctl.os, "geteuid", return_value=1000),
                mock.patch.object(self.kbdctl.subprocess, "run", side_effect=fake_run),
            ):
                out = self.kbdctl.cmd_asus_power(1, 1, 0, 0, 1)

            self.assertTrue(out["ok"])
            self.assertEqual(
                calls,
                [
                    (["/usr/bin/pkexec", "/usr/bin/tee", os.path.join(debug_dir, "dev_id")], "0x100057\n"),
                    (["/usr/bin/pkexec", "/usr/bin/tee", os.path.join(debug_dir, "ctrl_param")], "0xf00bd\n"),
                    (["/usr/bin/pkexec", "/usr/bin/cat", os.path.join(debug_dir, "devs")], None),
                    (["/usr/bin/pkexec", "/usr/bin/tee", os.path.join(debug_dir, "ctrl_param")], "0xf01bd\n"),
                    (["/usr/bin/pkexec", "/usr/bin/cat", os.path.join(debug_dir, "devs")], None),
                ],
            )

    def test_asus_power_stops_on_polkit_cancel(self):
        with tempfile.TemporaryDirectory() as td:
            platform_dir = os.path.join(td, "platform")
            debug_dir = os.path.join(td, "debug")
            os.makedirs(platform_dir)

            calls = []

            def fake_run(cmd, input=None, capture_output=True, text=True, check=False):
                calls.append(cmd)
                return subprocess.CompletedProcess(cmd, 126, stdout="", stderr="Dismissed")

            with (
                mock.patch.object(self.kbdctl, "ASUS_WMI_PLATFORM", platform_dir),
                mock.patch.object(self.kbdctl, "ASUS_WMI_DEBUG", debug_dir),
                mock.patch.object(self.kbdctl.os, "geteuid", return_value=1000),
                mock.patch.object(self.kbdctl.subprocess, "run", side_effect=fake_run),
            ):
                out = self.kbdctl.cmd_asus_power(1, 1, 0, 0, 1)

            self.assertFalse(out["ok"])
            self.assertEqual(out["code"], 126)
            self.assertEqual(len(calls), 1)

    def test_asus_wake_uses_allowlisted_binaries_and_unprivileged_brightnessctl(self):
        with tempfile.TemporaryDirectory() as td:
            leds_dir = os.path.join(td, "leds")
            dev_dir = os.path.join(leds_dir, "asus::kbd_backlight")
            platform_dir = os.path.join(td, "platform")
            debug_dir = os.path.join(td, "debug")
            os.makedirs(dev_dir)
            os.makedirs(platform_dir)
            rgb_file = os.path.join(dev_dir, "kbd_rgb_mode")
            bright_file = os.path.join(dev_dir, "brightness")
            max_file = os.path.join(dev_dir, "max_brightness")
            with open(rgb_file, "w", encoding="utf-8") as f:
                f.write("")
            with open(bright_file, "w", encoding="utf-8") as f:
                f.write("0\n")
            with open(max_file, "w", encoding="utf-8") as f:
                f.write("3\n")

            calls = []
            real_isfile = os.path.isfile

            # The runner may not have brightnessctl; the code only checks it exists.
            def fake_isfile(path):
                return path == self.kbdctl.BRIGHTNESSCTL_BIN or real_isfile(path)

            def fake_run(cmd, input=None, capture_output=True, text=True, check=False):
                calls.append((cmd, input))
                return subprocess.CompletedProcess(cmd, 0, stdout="ok\n", stderr="")

            with (
                mock.patch.object(self.kbdctl, "LEDS_ROOT", leds_dir),
                mock.patch.object(self.kbdctl, "ASUS_WMI_PLATFORM", platform_dir),
                mock.patch.object(self.kbdctl, "ASUS_WMI_DEBUG", debug_dir),
                mock.patch.object(self.kbdctl.os, "geteuid", return_value=1000),
                mock.patch.object(self.kbdctl.os.path, "isfile", side_effect=fake_isfile),
                mock.patch.object(self.kbdctl.os, "access", return_value=False),
                mock.patch.object(self.kbdctl.subprocess, "run", side_effect=fake_run),
            ):
                out = self.kbdctl.cmd_asus_wake("asus::kbd_backlight", 255, 128, 0)

            self.assertTrue(out["ok"])
            for cmd, _ in calls:
                if cmd[0] == "/usr/bin/pkexec":
                    self.assertIn(cmd[1], self.kbdctl.ALLOWED_PRIVILEGED_BINS)
                else:
                    self.assertEqual(cmd[0], "/usr/bin/brightnessctl")
            self.assertIn((["/usr/bin/brightnessctl", "-q", "-d", "asus::kbd_backlight", "set", "0"], None), calls)
            self.assertIn((["/usr/bin/brightnessctl", "-q", "-d", "asus::kbd_backlight", "set", "3"], None), calls)

    def test_udev_install_and_remove_use_allowlisted_system_binaries(self):
        with tempfile.TemporaryDirectory() as td:
            leds_dir = os.path.join(td, "leds")
            dev_dir = os.path.join(leds_dir, "asus::kbd_backlight")
            os.makedirs(dev_dir)
            rgb_file = os.path.join(dev_dir, "kbd_rgb_mode")
            with open(rgb_file, "w", encoding="utf-8") as f:
                f.write("")
            os.chmod(rgb_file, 0o660)
            rule_path = os.path.join(td, "90-omarchy-kbd-backlight.rules")

            install_calls = []

            def fake_install_run(cmd, input=None, capture_output=True, text=True, check=False):
                install_calls.append((cmd, input))
                return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")

            with (
                mock.patch.object(self.kbdctl, "LEDS_ROOT", leds_dir),
                mock.patch.object(self.kbdctl, "UDEV_RULE_PATH", rule_path),
                mock.patch.object(self.kbdctl.os, "geteuid", return_value=1000),
                mock.patch.object(self.kbdctl.subprocess, "run", side_effect=fake_install_run),
            ):
                out_install = self.kbdctl.cmd_udev("install")

            self.assertTrue(out_install["ok"])
            self.assertTrue(out_install["installed"])
            self.assertEqual(
                install_calls,
                [
                    (
                        ["/usr/bin/pkexec", "/usr/bin/install", "-D", "-m", "0644", "/dev/stdin", rule_path],
                        self.kbdctl.UDEV_RULE_CONTENT,
                    ),
                    (["/usr/bin/pkexec", "/usr/bin/udevadm", "control", "--reload-rules"], None),
                    (["/usr/bin/pkexec", "/usr/bin/udevadm", "trigger", "--settle", "--subsystem-match=leds"], None),
                ],
            )

            with open(rule_path, "w", encoding="utf-8") as f:
                f.write(self.kbdctl.UDEV_RULE_CONTENT)
            remove_calls = []

            def fake_remove_run(cmd, input=None, capture_output=True, text=True, check=False):
                remove_calls.append((cmd, input))
                return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")

            with (
                mock.patch.object(self.kbdctl, "LEDS_ROOT", leds_dir),
                mock.patch.object(self.kbdctl, "UDEV_RULE_PATH", rule_path),
                mock.patch.object(self.kbdctl.os, "geteuid", return_value=1000),
                mock.patch.object(self.kbdctl.subprocess, "run", side_effect=fake_remove_run),
            ):
                out_remove = self.kbdctl.cmd_udev("remove")

            self.assertTrue(out_remove["ok"])
            self.assertFalse(out_remove["installed"])
            self.assertEqual(
                remove_calls,
                [
                    (["/usr/bin/pkexec", "/usr/bin/rm", "-f", rule_path], None),
                    (["/usr/bin/pkexec", "/usr/bin/udevadm", "control", "--reload-rules"], None),
                    (["/usr/bin/pkexec", "/usr/bin/chgrp", "root", rgb_file], None),
                    (["/usr/bin/pkexec", "/usr/bin/chmod", "0200", rgb_file], None),
                ],
            )


class TestManifestAndSafety(unittest.TestCase):
    def test_kbdctl_never_elevates_python_or_shell(self):
        with open(KBDCTL_PATH, "r", encoding="utf-8") as f:
            src = f.read()
        self.assertNotIn("run_pkexec_self", src)
        self.assertNotIn("__file__", src)
        self.assertNotRegex(src, r"pkexec[^\n]*(python|sh|bash)")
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
        node = shutil.which("node")
        if not node:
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
