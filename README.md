# Keyboard Backlight (`auxxed.kbd-backlight`)

An [Omarchy](https://omarchy.org) Quickshell bar widget and keyboard-driven panel for controlling laptop keyboard backlighting, RGB color & effects, live Omarchy theme-accent syncing, and **ASUS TUF WMI power-gate wake rescue**.

![Bar widget preview](preview.png)

## Features

- **Instant bar controls**
  - **Left click**: Open the keyboard-driven panel
  - **Right click**: Toggle backlight on/off (remembers your last non-zero level)
  - **Middle click**: Cycle brightness presets (`Off` → `Low` → `Med` → `High`)
  - **Mouse wheel**: Step brightness up/down directly on the bar icon
  - **Live sysfs sync**: Watches `/sys/class/leds/<device>/brightness` via Quickshell `FileView` (zero background polling when idle; stays synced with `Fn` keys and lock-screen blanking)
- **Brightness panel**
  - Notched `PanelSlider` adapted to any `max_brightness` (`0–3`, `0–2`, `0–255`, etc.)
  - Quick level preset buttons (`Off`, `Low`, `Med`, `High`) and `−` / `+` buttons
  - Optional percentage display in the bar (`Show level in bar`)
- **RGB Color & Effect controls** *(shown automatically when `kbd_rgb_mode` is exposed)*
  - **Effect modes**: Static, Breathing, Color Cycle, Strobe
  - **Effect speeds**: Slow, Medium, Fast
  - **Color swatches**: Live **Omarchy Theme Accent** swatch, 8 curated presets, plus collapsible custom **R / G / B** sliders
  - **Apply** live or **Save to BIOS/NVRAM**
  - **Live Omarchy theme sync**: Automatically updates keyboard RGB to match your active Omarchy theme accent whenever you switch themes
  - **One-click passwordless RGB**: Optional `/etc/udev/rules.d/90-omarchy-kbd-backlight.rules` installer (under Settings) so RGB changes and theme syncing work instantly without a password prompt
- **ASUS TUF Firmware Rescue & Power States** *(shown automatically when `asus-nb-wmi` is present)*
  - **Wake Backlight (EC Fix)**: Fixes the notorious ASUS TUF issue (e.g. TUF Gaming A16 FA617NT) where the write-only WMI power-gate (`0x00100057`) turns off and leaves the keyboard physically dark even at max brightness. Writes the exact boot+awake bitmask (`0x000F00BD` / `0x000F01BD`), resets `kbd_rgb_mode` to static, and cycles brightness to re-latch the EC.
  - **Power State toggles**: Independently configure **Boot**, **Awake**, **Sleep**, and **Shutdown** lighting states (`0x00100057`) and save to BIOS.
- **Full keyboard navigation & IPC**
  - Inside the panel: `←`/`→` (or `h`/`l`) adjust brightness, `Space` / `t` toggles on/off, `0`–`3` jumps to brightness level, `s` toggles Settings, `r` refreshes hardware state, `Esc` closes, `Tab` switches neighboring panels.
  - IPC commands via `omarchy-shell kbd-backlight <cmd>`: `open`, `close`, `toggle`, `up`, `down`, `cycle`, `powerToggle`, `set <level>`, `wakeAsus`, `status`.

## Installation

```bash
omarchy plugin add https://github.com/Auxxed/omarchy-kbd-backlight --enable
```

Or install manually:

```bash
git clone https://github.com/Auxxed/omarchy-kbd-backlight ~/.config/omarchy/plugins/auxxed.kbd-backlight
omarchy bar put auxxed.kbd-backlight --section right
```

## Removal

```bash
omarchy plugin remove auxxed.kbd-backlight
```

If you enabled the optional passwordless RGB udev rule from Settings, you can remove it inside the panel (**Settings → Remove passwordless RGB rule**) or manually:

```bash
sudo rm -f /etc/udev/rules.d/90-omarchy-kbd-backlight.rules
sudo udevadm control --reload-rules
```

## External Dependencies & Privilege Model

- `brightnessctl` (shipped in `omarchy-base`) — adjusts `/sys/class/leds/*kbd_backlight*` brightness without root via `systemd-logind`
- `python3` — runs the local `bin/kbdctl.py` helper **unprivileged** (`-I -S`, standard library only, no third-party Python packages); the plugin never elevates `bin/kbdctl.py` or any file from the plugin checkout as root
- `pkexec` (polkit, shipped with Omarchy) — optional; only invokes fixed, root-owned system binaries (`/usr/bin/tee`, `/usr/bin/cat`, `/usr/bin/install`, `/usr/bin/rm`, `/usr/bin/udevadm`, `/usr/bin/chgrp`, `/usr/bin/chmod`) directly when writing root-only `kbd_rgb_mode`, ASUS TUF `0x00100057` WMI debugfs entries, or managing the optional udev rule

If you prefer installing the optional passwordless RGB udev rule in one terminal command instead of via the Settings button:

```bash
sudo tee /etc/udev/rules.d/90-omarchy-kbd-backlight.rules >/dev/null <<'EOF'
# Allow wheel users to update keyboard RGB mode without root
ACTION=="add|change", SUBSYSTEM=="leds", KERNEL=="*kbd_backlight*", RUN+="/usr/bin/chgrp wheel /sys%p/kbd_rgb_mode", RUN+="/usr/bin/chmod 0660 /sys%p/kbd_rgb_mode"
EOF
sudo chmod 0644 /etc/udev/rules.d/90-omarchy-kbd-backlight.rules
sudo udevadm control --reload-rules
sudo udevadm trigger --settle --subsystem-match=leds
```

## IPC Usage

```bash
omarchy-shell kbd-backlight toggle
omarchy-shell kbd-backlight up
omarchy-shell kbd-backlight down
omarchy-shell kbd-backlight powerToggle
omarchy-shell kbd-backlight set 3
omarchy-shell kbd-backlight wakeAsus
omarchy-shell kbd-backlight status
```

## Tests

```bash
python3 -m unittest discover -s tests -v
omarchy plugin validate .
```

## License

MIT
