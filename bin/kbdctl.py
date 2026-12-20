#!/usr/bin/env python3
"""Backend helper for auxxed.kbd-backlight Omarchy shell plugin.

Runs unprivileged with `python3 -I -S` for minimal startup overhead and strict
isolation. All sysfs paths and numeric parameters are validated before use; no
shell interpolation is ever performed, and privileged writes invoke only fixed,
root-owned system binaries via `pkexec` (never executing this script as root).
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

PKEXEC_BIN = "/usr/bin/pkexec"
TEE_BIN = "/usr/bin/tee"
CAT_BIN = "/usr/bin/cat"
INSTALL_BIN = "/usr/bin/install"
RM_BIN = "/usr/bin/rm"
CHGRP_BIN = "/usr/bin/chgrp"
CHMOD_BIN = "/usr/bin/chmod"
UDEVADM_BIN = "/usr/bin/udevadm"
BRIGHTNESSCTL_BIN = "/usr/bin/brightnessctl"

# Fixed allowlist of root-owned system binaries that may be elevated via pkexec.
# Never includes interpreters (python3, sh, bash) or any plugin checkout path.
ALLOWED_PRIVILEGED_BINS = frozenset({
    TEE_BIN,
    CAT_BIN,
    INSTALL_BIN,
    RM_BIN,
    CHGRP_BIN,
    CHMOD_BIN,
    UDEVADM_BIN,
})

ALLOWED_LED_ATTRS = frozenset({"kbd_rgb_mode", "brightness", "max_brightness"})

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


def resolve_led_attr(device, attr):
    if attr not in ALLOWED_LED_ATTRS or not valid_device_name(device):
        return None
    try:
        entries = os.listdir(LEDS_ROOT)
    except OSError:
        return None
    if device not in entries:
        return None
    path = os.path.join(LEDS_ROOT, device, attr)
    if not os.path.isfile(path) or os.path.islink(path):
        return None
    if LEDS_ROOT == "/sys/class/leds":
        real = os.path.realpath(path)
        if not real.startswith("/sys/") or os.path.basename(real) != attr:
            return None
    return path


class PrivilegedError(Exception):
    def __init__(self, message, code=1):
        super().__init__(message)
        self.code = code


def run_privileged(argv, stdin_text=None):
    """Run an allowlisted root-owned system binary via pkexec when not root."""
    if not argv or argv[0] not in ALLOWED_PRIVILEGED_BINS:
        raise PrivilegedError("Disallowed privileged executable", 126)
    cmd = list(argv) if os.geteuid() == 0 else [PKEXEC_BIN] + list(argv)
    try:
        res = subprocess.run(
            cmd,
            input=stdin_text,
            capture_output=True,
            text=True,
            check=False,
        )
    except OSError as exc:
        raise PrivilegedError(str(exc)[:240], 1)
    if res.returncode != 0:
        err = (res.stderr or res.stdout or "Authentication cancelled or failed").strip()
        raise PrivilegedError(err[:240], res.returncode)
    return res.stdout


def write_privileged_file(path, content):
    """Write text directly if writable, otherwise via pkexec /usr/bin/tee."""
    if os.geteuid() == 0 or os.access(path, os.W_OK):
        write_text(path, content)
        return
    run_privileged([TEE_BIN, path], stdin_text=content)


def read_privileged_file(path):
    """Read text directly if readable, otherwise via pkexec /usr/bin/cat."""
    if os.geteuid() == 0 or os.access(path, os.R_OK):
        with open(path, "r", encoding="utf-8") as f:
            return f.read().strip()
    return run_privileged([CAT_BIN, path]).strip()


def cmd_set_rgb(device, mode, r, g, b, speed, save):
    if not valid_device_name(device):
        return {"ok": False, "error": "Invalid device name"}
    rgb_path = resolve_led_attr(device, "kbd_rgb_mode")
    if not rgb_path:
        return {"ok": False, "error": "Device does not expose kbd_rgb_mode"}

    mode = clamp_int(mode, 0, 12)
    r = clamp_int(r, 0, 255)
    g = clamp_int(g, 0, 255)
    b = clamp_int(b, 0, 255)
    speed = clamp_int(speed, 0, 2)
    save = 1 if int(save) else 0

    try:
        write_privileged_file(rgb_path, f"0 {mode} {r} {g} {b} {speed}\n")
        if save:
            write_privileged_file(rgb_path, f"1 {mode} {r} {g} {b} {speed}\n")
    except PrivilegedError as exc:
        return {"ok": False, "error": str(exc)[:240], "code": exc.code}
    except OSError as exc:
        return {"ok": False, "error": str(exc)[:240]}

    return {
        "ok": True,
        "saved": bool(save),
        "mode": mode,
        "rgb": [r, g, b],
        "speed": speed,
    }


def write_asus_devs(devid, param, write_devid=True):
    if os.geteuid() == 0:
        if not os.path.isdir(ASUS_WMI_DEBUG):
            raise OSError("ASUS WMI debugfs interface not available")
    elif not os.path.isdir(ASUS_WMI_PLATFORM):
        raise OSError("ASUS WMI platform interface not available")

    if write_devid:
        write_privileged_file(os.path.join(ASUS_WMI_DEBUG, "dev_id"), f"0x{devid:x}\n")
    write_privileged_file(os.path.join(ASUS_WMI_DEBUG, "ctrl_param"), f"0x{param:x}\n")
    return read_privileged_file(os.path.join(ASUS_WMI_DEBUG, "devs"))


def cmd_asus_power(boot, awake, sleep, shutdown, save):
    boot = 1 if int(boot) else 0
    awake = 1 if int(awake) else 0
    sleep = 1 if int(sleep) else 0
    shutdown = 1 if int(shutdown) else 0
    save = 1 if int(save) else 0

    try:
        raw_nosave = tuf_power_mask(boot, awake, sleep, shutdown, False)
        out = [write_asus_devs(0x00100057, raw_nosave, write_devid=True)]
        if save:
            raw_save = tuf_power_mask(boot, awake, sleep, shutdown, True)
            out.append(write_asus_devs(0x00100057, raw_save, write_devid=False))
    except PrivilegedError as exc:
        return {"ok": False, "error": str(exc)[:240], "code": exc.code}
    except OSError as exc:
        return {"ok": False, "error": str(exc)[:240]}

    return {"ok": True, "result": " | ".join(out)}


def set_brightness_value(device, value):
    """Set keyboard backlight brightness without root via brightnessctl when possible."""
    val_str = str(int(value))
    brightness_path = resolve_led_attr(device, "brightness")
    if brightness_path and (os.geteuid() == 0 or os.access(brightness_path, os.W_OK)):
        write_text(brightness_path, f"{val_str}\n")
        return
    if os.path.isfile(BRIGHTNESSCTL_BIN):
        res = subprocess.run(
            [BRIGHTNESSCTL_BIN, "-q", "-d", device, "set", val_str],
            capture_output=True,
            text=True,
            check=False,
        )
        if res.returncode == 0:
            return
    if not brightness_path:
        raise OSError("Brightness sysfs attribute not available")
    write_privileged_file(brightness_path, f"{val_str}\n")


def cmd_asus_wake(device, r=255, g=255, b=255):
    resolved, _ = resolve_device(device if valid_device_name(device) else "")
    if not resolved:
        return {"ok": False, "error": "No keyboard backlight device found"}
    device = resolved

    r = clamp_int(r, 0, 255)
    g = clamp_int(g, 0, 255)
    b = clamp_int(b, 0, 255)

    steps = []
    try:
        # 1. Re-open the write-only ASUS TUF keyboard power-gate (0x00100057)
        #    for boot (0x03) + awake (0x0C), both live and saved to BIOS/NVRAM.
        has_asus = (
            os.path.isdir(ASUS_WMI_DEBUG)
            if os.geteuid() == 0
            else os.path.isdir(ASUS_WMI_PLATFORM)
        )
        if has_asus:
            steps.append(write_asus_devs(0x00100057, tuf_power_mask(1, 1, 0, 0, False), write_devid=True))
            steps.append(write_asus_devs(0x00100057, tuf_power_mask(1, 1, 0, 0, True), write_devid=False))

        # 2. Reset RGB mode to static color (live + BIOS save) if exposed.
        rgb_path = resolve_led_attr(device, "kbd_rgb_mode")
        if rgb_path:
            write_privileged_file(rgb_path, f"0 0 {r} {g} {b} 0\n")
            write_privileged_file(rgb_path, f"1 0 {r} {g} {b} 0\n")
            steps.append("rgb_reset")

        # 3. Cycle brightness 0 -> max so EC re-latches LED output.
        base = os.path.join(LEDS_ROOT, device)
        max_b = max(1, read_int(os.path.join(base, "max_brightness"), 3))
        set_brightness_value(device, 0)
        set_brightness_value(device, max_b)
        steps.append(f"brightness={max_b}")
    except PrivilegedError as exc:
        return {"ok": False, "error": str(exc)[:240], "code": exc.code}
    except OSError as exc:
        return {"ok": False, "error": str(exc)[:240]}

    return {"ok": True, "steps": steps}


def _needs_rgb_permission_reset(path):
    try:
        mode = os.stat(path).st_mode & 0o777
    except OSError:
        return False
    return bool(mode & 0o077) or os.access(path, os.W_OK)


def cmd_udev(action, device=""):
    if action not in ("install", "remove"):
        return {"ok": False, "error": "Invalid udev action"}

    try:
        if action == "install":
            if os.geteuid() == 0:
                write_text(UDEV_RULE_PATH, UDEV_RULE_CONTENT)
                os.chmod(UDEV_RULE_PATH, 0o644)
            else:
                run_privileged(
                    [INSTALL_BIN, "-D", "-m", "0644", "/dev/stdin", UDEV_RULE_PATH],
                    stdin_text=UDEV_RULE_CONTENT,
                )
            run_privileged([UDEVADM_BIN, "control", "--reload-rules"])
            run_privileged([UDEVADM_BIN, "trigger", "--settle", "--subsystem-match=leds"])
            return {"ok": True, "installed": True}
        else:
            if os.path.exists(UDEV_RULE_PATH):
                if os.geteuid() == 0:
                    os.remove(UDEV_RULE_PATH)
                else:
                    run_privileged([RM_BIN, "-f", UDEV_RULE_PATH])
            run_privileged([UDEVADM_BIN, "control", "--reload-rules"])
            rgb_paths = [
                p for dev in list_kbd_devices()
                for p in (resolve_led_attr(dev, "kbd_rgb_mode"),)
                if p is not None and _needs_rgb_permission_reset(p)
            ]
            if rgb_paths:
                run_privileged([CHGRP_BIN, "root"] + rgb_paths)
                run_privileged([CHMOD_BIN, "0200"] + rgb_paths)
            return {"ok": True, "installed": False}
    except PrivilegedError as exc:
        return {"ok": False, "error": str(exc)[:240], "code": exc.code}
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
                out = cmd_set_rgb(argv[2], argv[3], argv[4], argv[5], argv[6], argv[7], argv[8])
        elif cmd == "asus-power":
            if len(argv) < 7:
                out = {"ok": False, "error": "Usage: asus-power boot awake sleep shutdown save"}
            else:
                out = cmd_asus_power(argv[2], argv[3], argv[4], argv[5], argv[6])
        elif cmd == "asus-wake":
            dev = argv[2] if len(argv) > 2 else ""
            r = argv[3] if len(argv) > 3 else 255
            g = argv[4] if len(argv) > 4 else 255
            b = argv[5] if len(argv) > 5 else 255
            out = cmd_asus_wake(dev, r, g, b)
        elif cmd == "udev":
            action = argv[2] if len(argv) > 2 else ""
            dev = argv[3] if len(argv) > 3 else ""
            out = cmd_udev(action, dev)
        else:
            out = {"ok": False, "error": f"Unknown command: {cmd}"}
    except (ValueError, IndexError) as exc:
        out = {"ok": False, "error": str(exc)[:240]}

    print(json.dumps(out))
    return 0 if out.get("ok") else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
