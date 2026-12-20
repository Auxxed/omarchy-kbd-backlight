.pragma library

// Pure helpers for auuxed.kbd-backlight. Kept free of Qt/DOM globals so
// both QML and unit tests can import the exact same logic.

var COLOR_PRESETS = [
  { name: "White", hex: "#FFFFFF" },
  { name: "Warm", hex: "#FFD2A1" },
  { name: "Ice", hex: "#60B5FF" },
  { name: "Cyan", hex: "#00E5FF" },
  { name: "Mint", hex: "#2EE59D" },
  { name: "Amber", hex: "#FF9F1C" },
  { name: "Coral", hex: "#FF3B5C" },
  { name: "Violet", hex: "#A855F7" }
]

var RGB_MODES = [
  { value: "0", label: "Static" },
  { value: "1", label: "Breathe" },
  { value: "2", label: "Cycle" },
  { value: "3", label: "Strobe" }
]

var RGB_SPEEDS = [
  { value: "0", label: "Slow" },
  { value: "1", label: "Medium" },
  { value: "2", label: "Fast" }
]

function clamp(v, lo, hi) {
  var n = Number(v)
  if (!isFinite(n)) return lo
  return Math.max(lo, Math.min(hi, n))
}

function clampInt(v, lo, hi) {
  return Math.round(clamp(v, lo, hi))
}

// Neutralize control characters and HTML/Qt markup characters before passing
// any dynamic string into a shared tooltip or notification sink.
function plain(text, maxLen) {
  var s = text === undefined || text === null ? "" : String(text)
  s = s.replace(/[\x00-\x1f\x7f]/g, " ")
  s = s.replace(/[&<>]/g, function(ch) {
    if (ch === "&") return "and"
    return ""
  })
  s = s.replace(/\s+/g, " ").trim()
  if (maxLen && maxLen > 0 && s.length > maxLen)
    s = s.slice(0, maxLen - 1) + "\u2026"
  return s
}

function percent(level, max) {
  var m = Number(max)
  if (!isFinite(m) || m <= 0) return 0
  return Math.round((clamp(level, 0, m) / m) * 100)
}

function stepSize(max) {
  var m = Number(max)
  if (!isFinite(m) || m <= 10) return 1
  return Math.max(1, Math.round(m / 10))
}

function quickStops(max) {
  var m = clampInt(max, 1, 65535)
  if (m === 1) {
    return [
      { value: "0", level: 0, label: "Off" },
      { value: "1", level: 1, label: "On" }
    ]
  }
  if (m === 2) {
    return [
      { value: "0", level: 0, label: "Off" },
      { value: "1", level: 1, label: "Low" },
      { value: "2", level: 2, label: "High" }
    ]
  }
  if (m === 3) {
    return [
      { value: "0", level: 0, label: "Off" },
      { value: "1", level: 1, label: "Low" },
      { value: "2", level: 2, label: "Med" },
      { value: "3", level: 3, label: "High" }
    ]
  }
  var low = Math.max(1, Math.round(m * 0.33))
  var med = Math.max(low + 1, Math.round(m * 0.66))
  return [
    { value: "0", level: 0, label: "Off" },
    { value: String(low), level: low, label: "Low" },
    { value: String(med), level: med, label: "Med" },
    { value: String(m), level: m, label: "High" }
  ]
}

function parseHexColor(hex) {
  var s = String(hex || "").trim()
  if (s.indexOf("#") === 0) s = s.slice(1)
  if (s.length === 8) s = s.slice(2) // strip Qt #AARRGGBB alpha prefix
  if (!/^[0-9a-fA-F]{6}$/.test(s)) return { r: 255, g: 255, b: 255, hex: "#FFFFFF" }
  var r = parseInt(s.slice(0, 2), 16)
  var g = parseInt(s.slice(2, 4), 16)
  var b = parseInt(s.slice(4, 6), 16)
  return { r: r, g: g, b: b, hex: "#" + s.toUpperCase() }
}

function formatHexColor(r, g, b) {
  function h(n) {
    var s = clampInt(n, 0, 255).toString(16).toUpperCase()
    return s.length < 2 ? "0" + s : s
  }
  return "#" + h(r) + h(g) + h(b)
}

// Exact ASUS TUF WMI 0x00100057 (TUF_KB_STATE) bitmask verified against
// G-Helper AsusACPI.cs and FA617NT DSDT:
//   0xBD prefix | (save ? 0x01 << 8 : 0) | (stateFlags << 16)
//   boot=0x03, awake=0x0C, sleep=0x30, shutdown=0xC0
function tufPowerMask(boot, awake, sleep, shutdown, save) {
  var flags = 0
  if (boot) flags |= 0x03
  if (awake) flags |= 0x0C
  if (sleep) flags |= 0x30
  if (shutdown) flags |= 0xC0
  var val = 0xBD | (flags << 16)
  if (save) val |= (0x01 << 8)
  return val >>> 0
}

function iconFor(level, max, available) {
  if (!available) return "\u{F0E4B}" // md-keyboard_off_outline
  var m = Number(max) || 0
  var l = Number(level) || 0
  if (m <= 0 || l <= 0) return "\u{F0310}" // md-keyboard_off
  if (l / m <= 0.4) return "\u{F097B}" // md-keyboard_outline
  return "\u{F030C}" // md-keyboard
}

function barText(level, max, available) {
  if (!available) return "--"
  var pct = percent(level, max)
  return pct <= 0 ? "Off" : (pct + "%")
}

function tooltip(state) {
  if (!state || !state.available)
    return "Keyboard Backlight\nNo keyboard backlight device found"
  var pct = percent(state.brightness, state.max)
  var lvl = state.brightness + "/" + state.max
  var dev = plain(state.device, 48)
  var header = "Keyboard Backlight: " + (pct <= 0 ? "Off" : pct + "% (" + lvl + ")")
  var detail = dev ? ("\n" + dev) : ""
  return header + detail + "\nLeft click: panel · Right click: toggle · Scroll: step"
}

function emptyState() {
  return {
    available: false,
    device: "",
    devices: [],
    brightness: 0,
    max: 3,
    hasRgbMode: false,
    rgbWritable: false,
    hasAsusWmi: false,
    udevInstalled: false
  }
}
