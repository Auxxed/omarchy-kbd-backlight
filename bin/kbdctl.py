#!/usr/bin/env python3
"""Backend helper for auxxed.kbd-backlight Omarchy shell plugin.

Runs with `python3 -I -S` for minimal startup overhead and strict isolation.
All sysfs paths and numeric parameters are validated before use; no shell
interpolation is ever performed.
"""

import json
import os
import re
import subprocess
import sys

LEDS_ROOT = "/sys/class/leds"
ASUS_WMI_PLATFORM = "/sys/devices/platform/asus-nb-wmi"
ASUS_WMI_DEBUG = "/sys/kernel/debug/asus-nb-wmi"
UDEV_RULE_PATH = "/etc/udev/rules.d/90-omarchy-kbd-backlight.rules"
UDEV_RULE_CONTENT = (
    '# Allow wheel users to update keyboard RGB mode without root\n'
    'ACTION=="add|change", SUBSYSTEM=="leds", KERNEL=="*kbd_backlight*", '
    'RUN+="/usr/bin/chgrp wheel /sys%p/kbd_rgb_mode", '
    'RUN+="/usr/bin/chmod 0660 /sys%p/kbd_rgb_mode"\n'
)

DEV_NAME_RE = re.compile(r"^[A-Za-z0-9_.:-]{1,80}$")


def valid_device_name(name):
    return bool(name and DEV_NAME_RE.match(name) and ".." not in name and "/" not in name)


def list_kbd_devices():
    found = []
    if not os.path.isdir(LEDS_ROOT):
        return found
    try:
        entries = sorted(os.listdir(LEDS_ROOT))
    except OSError:
        return found
    for name in entries:
        if "kbd_backlight" in name and valid_device_name(name):
            found.append(name)
    return found


def resolve_device(preferred=""):
    devices = list_kbd_devices()
    if preferred and valid_device_name(preferred):
        candidate = os.path.join(LEDS_ROOT, preferred)
        if os.path.isdir(candidate):
            return preferred, devices if preferred in devices else [preferred] + devices
    if devices:
        return devices[0], devices
    return "", []


def read_int(path, default=0):
    try:
        with open(path, "r", encoding="utf-8") as f:
            return int(f.read().strip())
    except (OSError, ValueError):
        return default


def clamp_int(val, lo, hi):
    return max(lo, min(hi, int(val)))


def tuf_power_mask(boot, awake, sleep, shutdown, save):
    flags = 0
    if boot:
        flags |= 0x03
    if awake:
        flags |= 0x0C
    if sleep:
        flags |= 0x30
    if shutdown:
        flags |= 0xC0
    val = 0xBD | (flags << 16)
    if save:
        val |= (0x01 << 8)
    return val


def cmd_probe(preferred=""):
    device, devices = resolve_device(preferred)
    if not device:
        return {
            "ok": True,
            "available": False,
            "device": "",
            "devices": [],
            "brightness": 0,
            "max": 0,
            "hasRgbMode": False,
            "rgbWritable": False,
            "hasAsusWmi": os.path.isdir(ASUS_WMI_PLATFORM),
            "udevInstalled": os.path.isfile(UDEV_RULE_PATH),
        }

    base = os.path.join(LEDS_ROOT, device)
    rgb_path = os.path.join(base, "kbd_rgb_mode")
    has_rgb = os.path.exists(rgb_path)
    rgb_writable = has_rgb and os.access(rgb_path, os.W_OK)

    return {
        "ok": True,
        "available": True,
        "device": device,
        "devices": devices,
        "brightness": read_int(os.path.join(base, "brightness"), 0),
        "max": max(1, read_int(os.path.join(base, "max_brightness"), 3)),
        "hasRgbMode": has_rgb,
        "rgbWritable": rgb_writable,
        "hasAsusWmi": os.path.isdir(ASUS_WMI_PLATFORM),
        "udevInstalled": os.path.isfile(UDEV_RULE_PATH),
    }


def write_text(path, content):
    with open(path, "w", encoding="utf-8") as f:
        f.write(content)


def run_pkexec_self(args):
    script = os.path.realpath(__file__)
    cmd = ["/usr/bin/pkexec", "/usr/bin/python3", "-I", "-S", script] + args
    res = subprocess.run(cmd, capture_output=True, text=True, check=False)
    if res.returncode != 0:
        err = (res.stderr or res.stdout or "Authentication cancelled or failed").strip()
        return {"ok": False, "error": err[:240], "code": res.returncode}
    try:
        return json.loads(res.stdout.strip())
    except ValueError:
        return {"ok": True}


def cmd_set_rgb(device, mode, r, g, b, speed, save, elevated=False):
    if not valid_device_name(device):
        return {"ok": False, "error": "Invalid device name"}
    rgb_path = os.path.join(LEDS_ROOT, device, "kbd_rgb_mode")
    if not os.path.exists(rgb_path):
        return {"ok": False, "error": "Device does not expose kbd_rgb_mode"}

    mode = clamp_int(mode, 0, 12)
    r = clamp_int(r, 0, 255)
    g = clamp_int(g, 0, 255)
    b = clamp_int(b, 0, 255)
    speed = clamp_int(speed, 0, 2)
    save = 1 if int(save) else 0

    if not elevated and not os.access(rgb_path, os.W_OK):
        return run_pkexec_self([
            "set-rgb-root",
            device, str(mode), str(r), str(g), str(b), str(speed), str(save)
        ])

    try:
        write_text(rgb_path, f"0 {mode} {r} {g} {b} {speed}\n")
        if save:
            write_text(rgb_path, f"1 {mode} {r} {g} {b} {speed}\n")
    except OSError as exc:
        return {"ok": False, "error": str(exc)[:240]}

    return {
        "ok": True,
        "saved": bool(save),
        "mode": mode,
        "rgb": [r, g, b],
        "speed": speed,
    }


def write_asus_devs(devid, param):
    if not os.path.isdir(ASUS_WMI_DEBUG):
        raise OSError("ASUS WMI debugfs interface not available")
    write_text(os.path.join(ASUS_WMI_DEBUG, "dev_id"), f"0x{devid:x}\n")
    write_text(os.path.join(ASUS_WMI_DEBUG, "ctrl_param"), f"0x{param:x}\n")
    with open(os.path.join(ASUS_WMI_DEBUG, "devs"), "r", encoding="utf-8") as f:
        return f.read().strip()


def cmd_asus_power(boot, awake, sleep, shutdown, save, elevated=False):
    boot = 1 if int(boot) else 0
    awake = 1 if int(awake) else 0
    sleep = 1 if int(sleep) else 0
    shutdown = 1 if int(shutdown) else 0
    save = 1 if int(save) else 0

    if not elevated and os.geteuid() != 0:
        return run_pkexec_self([
            "asus-power-root",
            str(boot), str(awake), str(sleep), str(shutdown), str(save)
        ])

    try:
        raw_nosave = tuf_power_mask(boot, awake, sleep, shutdown, False)
        out = [write_asus_devs(0x00100057, raw_nosave)]
        if save:
            raw_save = tuf_power_mask(boot, awake, sleep, shutdown, True)
            out.append(write_asus_devs(0x00100057, raw_save))
    except OSError as exc:
        return {"ok": False, "error": str(exc)[:240]}

    return {"ok": True, "result": " | ".join(out)}


def cmd_asus_wake(device, r=255, g=255, b=255, elevated=False):
    if not valid_device_name(device):
        device, _ = resolve_device("")
    if not device:
        return {"ok": False, "error": "No keyboard backlight device found"}

    r = clamp_int(r, 0, 255)
    g = clamp_int(g, 0, 255)
    b = clamp_int(b, 0, 255)

    if not elevated and os.geteuid() != 0:
        return run_pkexec_self(["asus-wake-root", device, str(r), str(g), str(b)])

    steps = []
    try:
        # 1. Re-open the write-only ASUS TUF keyboard power-gate (0x00100057)
        #    for boot (0x03) + awake (0x0C), both live and saved to BIOS/NVRAM.
        if os.path.isdir(ASUS_WMI_DEBUG):
            steps.append(write_asus_devs(0x00100057, tuf_power_mask(1, 1, 0, 0, False)))
            steps.append(write_asus_devs(0x00100057, tuf_power_mask(1, 1, 0, 0, True)))

        # 2. Reset RGB mode to static color (live + BIOS save) if exposed.
        rgb_path = os.path.join(LEDS_ROOT, device, "kbd_rgb_mode")
        if os.path.exists(rgb_path):
            write_text(rgb_path, f"0 0 {r} {g} {b} 0\n")
            write_text(rgb_path, f"1 0 {r} {g} {b} 0\n")
            steps.append("rgb_reset")

        # 3. Cycle brightness 0 -> max so EC re-latches LED output.
        base = os.path.join(LEDS_ROOT, device)
        max_b = max(1, read_int(os.path.join(base, "max_brightness"), 3))
        write_text(os.path.join(base, "brightness"), "0\n")
        write_text(os.path.join(base, "brightness"), f"{max_b}\n")
        steps.append(f"brightness={max_b}")
    except OSError as exc:
        return {"ok": False, "error": str(exc)[:240]}

    return {"ok": True, "steps": steps}


def cmd_udev(action, device="", elevated=False):
    if action not in ("install", "remove"):
        return {"ok": False, "error": "Invalid udev action"}
    if not elevated and os.geteuid() != 0:
        return run_pkexec_self(["udev-root", action, device or ""])

    try:
        if action == "install":
            write_text(UDEV_RULE_PATH, UDEV_RULE_CONTENT)
            os.chmod(UDEV_RULE_PATH, 0o644)
            # Apply immediately to existing kbd_backlight RGB nodes.
            for dev in list_kbd_devices():
                rgb_path = os.path.join(LEDS_ROOT, dev, "kbd_rgb_mode")
                if os.path.exists(rgb_path):
                    subprocess.run(["/usr/bin/chgrp", "wheel", rgb_path], check=False, capture_output=True)
                    os.chmod(rgb_path, 0o660)
            subprocess.run(["/usr/bin/udevadm", "control", "--reload-rules"], check=False, capture_output=True)
            subprocess.run(
                ["/usr/bin/udevadm", "trigger", "--subsystem-match=leds"],
                check=False,
                capture_output=True,
            )
            return {"ok": True, "installed": True}
        else:
            if os.path.exists(UDEV_RULE_PATH):
                os.remove(UDEV_RULE_PATH)
            for dev in list_kbd_devices():
                rgb_path = os.path.join(LEDS_ROOT, dev, "kbd_rgb_mode")
                if os.path.exists(rgb_path):
                    subprocess.run(["/usr/bin/chgrp", "root", rgb_path], check=False, capture_output=True)
                    os.chmod(rgb_path, 0o200)
            subprocess.run(["/usr/bin/udevadm", "control", "--reload-rules"], check=False, capture_output=True)
            return {"ok": True, "installed": False}
    except OSError as exc:
        return {"ok": False, "error": str(exc)[:240]}


def main(argv):
    if len(argv) < 2:
        print(json.dumps({"ok": False, "error": "Missing command"}))
        return 1

    cmd = argv[1]
    try:
        if cmd == "probe":
            pref = argv[2] if len(argv) > 2 else ""
            out = cmd_probe(pref)
        elif cmd == "set-rgb":
            if len(argv) < 9:
                out = {"ok": False, "error": "Usage: set-rgb device mode r g b speed save"}
            else:
                out = cmd_set_rgb(argv[2], argv[3], argv[4], argv[5], argv[6], argv[7], argv[8], False)
        elif cmd == "set-rgb-root":
            out = cmd_set_rgb(argv[2], argv[3], argv[4], argv[5], argv[6], argv[7], argv[8], True)
        elif cmd == "asus-power":
            if len(argv) < 7:
                out = {"ok": False, "error": "Usage: asus-power boot awake sleep shutdown save"}
            else:
                out = cmd_asus_power(argv[2], argv[3], argv[4], argv[5], argv[6], False)
        elif cmd == "asus-power-root":
            out = cmd_asus_power(argv[2], argv[3], argv[4], argv[5], argv[6], True)
        elif cmd == "asus-wake":
            dev = argv[2] if len(argv) > 2 else ""
            r = argv[3] if len(argv) > 3 else 255
            g = argv[4] if len(argv) > 4 else 255
            b = argv[5] if len(argv) > 5 else 255
            out = cmd_asus_wake(dev, r, g, b, False)
        elif cmd == "asus-wake-root":
            out = cmd_asus_wake(argv[2], argv[3], argv[4], argv[5], True)
        elif cmd == "udev":
            action = argv[2] if len(argv) > 2 else ""
            dev = argv[3] if len(argv) > 3 else ""
            out = cmd_udev(action, dev, False)
        elif cmd == "udev-root":
            out = cmd_udev(argv[2], argv[3] if len(argv) > 3 else "", True)
        else:
            out = {"ok": False, "error": f"Unknown command: {cmd}"}
    except (ValueError, IndexError) as exc:
        out = {"ok": False, "error": str(exc)[:240]}

    print(json.dumps(out))
    return 0 if out.get("ok") else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
