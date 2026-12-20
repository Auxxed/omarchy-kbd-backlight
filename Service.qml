import QtQuick
import Quickshell
import Quickshell.Io
import qs.Commons as Commons
import "Model.js" as Model

// Shared keyboard backlight service across all monitors.
// Reads brightness live via sysfs FileView (zero polling when idle),
// adjusts brightness via brightnessctl, and delegates RGB / ASUS TUF WMI
// rescue operations to bin/kbdctl.py.
Item {
  id: root

  property var shell: null
  property var manifest: null
  property var owner: null

  // Settings mirrored from the leader panel
  property string preferredDevice: ""
  property bool syncThemeAccent: false
  property int rgbMode: 0
  property int rgbSpeed: 1
  property string rgbColor: "#FFFFFF"

  // Live hardware state (named `info` to avoid colliding with Item.state)
  property var info: Model.emptyState()
  property int lastNonZeroLevel: 3
  property bool busy: false
  property bool elevating: false
  property string feedbackText: ""
  property bool feedbackError: false

  readonly property bool available: info.available === true
  readonly property string device: info.device || ""
  readonly property int brightness: info.brightness || 0
  readonly property int maxBrightness: info.max || 3
  readonly property bool hasRgbMode: info.hasRgbMode === true
  readonly property bool rgbWritable: info.rgbWritable === true
  readonly property bool hasAsusWmi: info.hasAsusWmi === true
  readonly property bool udevInstalled: info.udevInstalled === true

  readonly property string helperPath: {
    var url = String(Qt.resolvedUrl("bin/kbdctl.py"))
    return url.indexOf("file://") === 0 ? url.slice(7) : url
  }

  // Pending brightness queue so fast slider drags / wheel scrolls coalesce
  // cleanly without dropping the final level.
  property int _pendingLevel: -1
  property bool _stopping: false
  property string _lastSyncedAccent: ""

  onPreferredDeviceChanged: probe()

  // Live Omarchy theme accent sync (only runs silently when passwordless udev
  // access is active, so switching themes never pops up a surprise prompt).
  readonly property string themeAccentHex: {
    var c = Commons.Color.accent
    return Model.formatHexColor(Math.round(c.r * 255), Math.round(c.g * 255), Math.round(c.b * 255))
  }

  onThemeAccentHexChanged: maybeSyncThemeAccent()
  onSyncThemeAccentChanged: maybeSyncThemeAccent()
  onRgbWritableChanged: maybeSyncThemeAccent()

  function maybeSyncThemeAccent() {
    if (_stopping || !syncThemeAccent || !available || !hasRgbMode || !rgbWritable) return
    if (!themeAccentHex || themeAccentHex === _lastSyncedAccent) return
    _lastSyncedAccent = themeAccentHex
    applyRgb(rgbMode, themeAccentHex, rgbSpeed, false, true)
  }

  function showFeedback(text, isError) {
    feedbackText = Model.plain(text, 140)
    feedbackError = isError === true
    feedbackClearTimer.restart()
  }

  Timer {
    id: feedbackClearTimer
    interval: 5000
    onTriggered: {
      root.feedbackText = ""
      root.feedbackError = false
    }
  }

  // ------------------------------------------------------------------ probe

  function probe() {
    if (_stopping) return
    if (probeProc.running) {
      probeAgain.restart()
      return
    }
    var args = ["/usr/bin/python3", "-I", "-S", helperPath, "probe"]
    if (preferredDevice) args.push(preferredDevice)
    probeProc.buf = ""
    probeProc.command = args
    probeProc.running = true
  }

  Timer {
    id: probeAgain
    interval: 150
    onTriggered: root.probe()
  }

  Process {
    id: probeProc
    property string buf: ""
    stdout: SplitParser {
      splitMarker: ""
      onRead: function(chunk) {
        if (probeProc.buf.length < 32768) probeProc.buf += chunk
      }
    }
    onExited: function(code) {
      if (root._stopping) return
      try {
        var parsed = JSON.parse(probeProc.buf.trim())
        if (parsed && parsed.ok) {
          root.info = {
            available: parsed.available === true,
            device: parsed.device || "",
            devices: parsed.devices || [],
            brightness: Model.clampInt(parsed.brightness, 0, Math.max(1, parsed.max || 1)),
            max: Math.max(1, parsed.max || 3),
            hasRgbMode: parsed.hasRgbMode === true,
            rgbWritable: parsed.rgbWritable === true,
            hasAsusWmi: parsed.hasAsusWmi === true,
            udevInstalled: parsed.udevInstalled === true
          }
          if (root.info.brightness > 0) root.lastNonZeroLevel = root.info.brightness
          else if (root.lastNonZeroLevel <= 0 || root.lastNonZeroLevel > root.info.max)
            root.lastNonZeroLevel = root.info.max
          root.maybeSyncThemeAccent()
        }
      } catch (e) {}
    }
  }

  // Live sysfs watcher: picks up Fn keys, lock blanking, and external tools.
  FileView {
    id: brightnessFile
    path: root.device ? ("/sys/class/leds/" + root.device + "/brightness") : ""
    watchChanges: true
    printErrors: false
    onFileChanged: reload()
    onLoaded: {
      var v = parseInt(text().trim(), 10)
      if (!isNaN(v) && root.info.available) {
        var clamped = Model.clampInt(v, 0, root.info.max)
        if (clamped !== root.info.brightness) {
          var next = Object.assign({}, root.info)
          next.brightness = clamped
          root.info = next
        }
        if (clamped > 0) root.lastNonZeroLevel = clamped
      }
    }
  }

  // ------------------------------------------------------------- brightness

  function setLevel(level) {
    if (!available || !device) return
    var target = Model.clampInt(level, 0, maxBrightness)
    if (target > 0) lastNonZeroLevel = target

    // Optimistic update so UI feels instantaneous
    if (target !== info.brightness) {
      var next = Object.assign({}, info)
      next.brightness = target
      info = next
    }

    if (setBrightProc.running) {
      _pendingLevel = target
      return
    }
    _pendingLevel = -1
    setBrightProc.command = ["/usr/bin/brightnessctl", "-q", "-d", device, "set", String(target)]
    setBrightProc.running = true
  }

  function stepUp() {
    if (!available) return
    setLevel(brightness + Model.stepSize(maxBrightness))
  }

  function stepDown() {
    if (!available) return
    setLevel(brightness - Model.stepSize(maxBrightness))
  }

  function togglePower() {
    if (!available) return
    if (brightness > 0) {
      lastNonZeroLevel = brightness
      setLevel(0)
    } else {
      var restore = lastNonZeroLevel > 0 ? lastNonZeroLevel : maxBrightness
      setLevel(restore)
    }
  }

  function cycleLevel() {
    if (!available) return
    var stops = Model.quickStops(maxBrightness)
    for (var i = 0; i < stops.length; i++) {
      if (stops[i].level > brightness) {
        setLevel(stops[i].level)
        return
      }
    }
    setLevel(0)
  }

  Process {
    id: setBrightProc
    onExited: function() {
      if (root._stopping) return
      if (root._pendingLevel >= 0) {
        var next = root._pendingLevel
        root._pendingLevel = -1
        root.setLevel(next)
      } else {
        brightnessFile.reload()
      }
    }
  }

  // ------------------------------------------------ RGB / ASUS / udev helper

  function _runHelper(args, needsElevation, successMsg, quiet) {
    if (_stopping || actionProc.running) return false
    busy = true
    elevating = needsElevation === true
    actionProc.buf = ""
    actionProc.successMsg = successMsg || ""
    actionProc.quiet = quiet === true
    actionProc.command = ["/usr/bin/python3", "-I", "-S", helperPath].concat(args)
    actionProc.running = true
    return true
  }

  function applyRgb(mode, hex, speed, save, quiet) {
    if (!available || !hasRgbMode || !device) return false
    var c = Model.parseHexColor(hex)
    var m = Model.clampInt(mode, 0, 12)
    var sp = Model.clampInt(speed, 0, 2)
    var sv = save ? "1" : "0"
    var needsElev = !rgbWritable
    var msg = save ? "RGB saved to BIOS" : "RGB updated"
    return _runHelper(
      ["set-rgb", device, String(m), String(c.r), String(c.g), String(c.b), String(sp), sv],
      needsElev,
      msg,
      quiet === true
    )
  }

  function wakeAsus(hex) {
    var c = Model.parseHexColor(hex || "#FFFFFF")
    return _runHelper(
      ["asus-wake", device || "asus::kbd_backlight", String(c.r), String(c.g), String(c.b)],
      true,
      "ASUS backlight power-gate restored",
      false
    )
  }

  function applyAsusPower(boot, awake, sleep, shutdown, save) {
    return _runHelper(
      [
        "asus-power",
        boot ? "1" : "0",
        awake ? "1" : "0",
        sleep ? "1" : "0",
        shutdown ? "1" : "0",
        save ? "1" : "0"
      ],
      true,
      save ? "ASUS power states saved" : "ASUS power states applied",
      false
    )
  }

  function setUdevRule(install) {
    return _runHelper(
      ["udev", install ? "install" : "remove", device || ""],
      true,
      install ? "Passwordless RGB enabled" : "Passwordless RGB rule removed",
      false
    )
  }

  Process {
    id: actionProc
    property string buf: ""
    property string successMsg: ""
    property bool quiet: false
    stdout: SplitParser {
      splitMarker: ""
      onRead: function(chunk) {
        if (actionProc.buf.length < 32768) actionProc.buf += chunk
      }
    }
    onExited: function(code) {
      if (root._stopping) return
      root.busy = false
      root.elevating = false
      var parsed = null
      try { parsed = JSON.parse(actionProc.buf.trim()) } catch (e) {}
      if (parsed && parsed.ok) {
        if (!actionProc.quiet && actionProc.successMsg)
          root.showFeedback(actionProc.successMsg, false)
        root.probe()
      } else {
        var err = (parsed && parsed.error) ? parsed.error : ("Action failed (exit " + code + ")")
        if (!actionProc.quiet) root.showFeedback(err, true)
      }
    }
  }

  Component.onCompleted: probe()
  Component.onDestruction: {
    _stopping = true
    if (probeProc.running) probeProc.signal(15)
    if (setBrightProc.running) setBrightProc.signal(15)
    if (actionProc.running) actionProc.signal(15)
  }
}
