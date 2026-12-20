import QtQuick
import QtQuick.Controls
import Quickshell
import Quickshell.Io
import qs.Ui
import qs.Commons
import qs.Commons as Commons
import "Model.js" as Model

// Keyboard backlight bar widget and keyboard-driven panel.
// Left-click opens the panel, right-click toggles on/off, middle-click cycles
// levels, and scrolling the wheel steps brightness up or down.
Panel {
  id: root
  moduleName: "auxxed.kbd-backlight"
  ipcTarget: ""
  manageIpc: false

  Commons.Translations {
    id: strings
    directory: Qt.resolvedUrl("i18n")
  }

  readonly property var service: (bar && bar.shell && typeof bar.shell.serviceFor === "function")
    ? bar.shell.serviceFor(moduleName) : null
  readonly property bool leader: service ? service.owner === root : false

  function claim() {
    if (service && !service.owner) service.owner = root
  }

  // Standalone preview overrides for `omarchy agent look plugin --set ...`
  property int previewLevel: 3
  property int previewMax: 3
  property bool previewAvailable: true

  readonly property color fg: bar ? bar.foreground : Commons.Color.foreground
  readonly property color barFg: bar ? bar.barForeground : Commons.Color.foreground
  readonly property color urgent: bar ? bar.urgent : Commons.Color.urgent
  readonly property string fontFamily: bar ? bar.fontFamily : Style.font.family

  // -------------------------------------------------------------- settings

  readonly property bool showLevel: setting("showLevel", false) === true
  readonly property string preferredDevice: String(setting("device", "") || "")
  readonly property bool syncThemeAccent: setting("syncThemeAccent", false) === true
  readonly property int savedRgbMode: Model.clampInt(setting("rgbMode", 0), 0, 3)
  readonly property int savedRgbSpeed: Model.clampInt(setting("rgbSpeed", 1), 0, 2)
  readonly property string savedRgbColor: Model.parseHexColor(setting("rgbColor", "#FFFFFF")).hex
  readonly property bool savedAsusBoot: setting("asusBoot", true) !== false
  readonly property bool savedAsusAwake: setting("asusAwake", true) !== false
  readonly property bool savedAsusSleep: setting("asusSleep", false) === true
  readonly property bool savedAsusShutdown: setting("asusShutdown", false) === true

  function persist(values) {
    var entry = { id: moduleName }
    var src = settings || {}
    for (var key in src) if (key !== "id") entry[key] = src[key]
    for (var name in values) entry[name] = values[name]
    settings = entry
    if (bar && bar.shell && typeof bar.shell.updateEntryInline === "function")
      bar.shell.updateEntryInline(moduleName, entry)
  }

  function pushSettings() {
    if (!leader || !service) return
    service.preferredDevice = preferredDevice
    service.syncThemeAccent = syncThemeAccent
    service.rgbMode = savedRgbMode
    service.rgbSpeed = savedRgbSpeed
    service.rgbColor = savedRgbColor
  }

  onLeaderChanged: pushSettings()
  onPreferredDeviceChanged: pushSettings()
  onSyncThemeAccentChanged: pushSettings()
  onSavedRgbModeChanged: pushSettings()
  onSavedRgbSpeedChanged: pushSettings()
  onSavedRgbColorChanged: pushSettings()

  // ----------------------------------------------------------------- state

  readonly property bool available: service ? service.available : previewAvailable
  readonly property string device: service ? service.device : "asus::kbd_backlight"
  readonly property int brightness: service ? service.brightness : previewLevel
  readonly property int maxBrightness: service ? service.maxBrightness : previewMax
  readonly property bool isLit: available && brightness > 0
  readonly property int pct: Model.percent(brightness, maxBrightness)
  readonly property bool hasRgbMode: service ? service.hasRgbMode : false
  readonly property bool rgbWritable: service ? service.rgbWritable : false
  readonly property bool hasAsusWmi: service ? service.hasAsusWmi : false
  readonly property bool udevInstalled: service ? service.udevInstalled : false
  readonly property bool busy: service ? service.busy : false
  readonly property bool elevating: service ? service.elevating : false
  readonly property string feedbackText: service ? service.feedbackText : ""
  readonly property bool feedbackError: service ? service.feedbackError : false

  readonly property string themeAccentHex: {
    var c = Commons.Color.accent
    return Model.formatHexColor(Math.round(c.r * 255), Math.round(c.g * 255), Math.round(c.b * 255))
  }

  property int draftMode: savedRgbMode
  property int draftSpeed: savedRgbSpeed
  property string draftColor: savedRgbColor
  property bool customRgbOpen: false
  property bool asusPowerOpen: false
  property bool settingsOpen: false

  property bool draftBoot: savedAsusBoot
  property bool draftAwake: savedAsusAwake
  property bool draftSleep: savedAsusSleep
  property bool draftShutdown: savedAsusShutdown

  readonly property var draftRgb: Model.parseHexColor(draftColor)
  readonly property var stops: Model.quickStops(maxBrightness)

  function syncDrafts() {
    draftMode = savedRgbMode
    draftSpeed = savedRgbSpeed
    draftColor = savedRgbColor
    draftBoot = savedAsusBoot
    draftAwake = savedAsusAwake
    draftSleep = savedAsusSleep
    draftShutdown = savedAsusShutdown
  }

  function applyDraftRgb(saveToBios) {
    if (!service) return
    persist({
      rgbMode: draftMode,
      rgbSpeed: draftSpeed,
      rgbColor: draftColor
    })
    service.applyRgb(draftMode, draftColor, draftSpeed, saveToBios === true, false)
  }

  function selectColorHex(hex) {
    draftColor = Model.parseHexColor(hex).hex
    persist({ rgbColor: draftColor })
    // Instant live preview when passwordless udev access is enabled
    if (service && rgbWritable)
      service.applyRgb(draftMode, draftColor, draftSpeed, false, false)
  }

  function selectMode(modeVal) {
    draftMode = Model.clampInt(modeVal, 0, 3)
    persist({ rgbMode: draftMode })
    if (service && rgbWritable)
      service.applyRgb(draftMode, draftColor, draftSpeed, false, false)
  }

  function selectSpeed(speedVal) {
    draftSpeed = Model.clampInt(speedVal, 0, 2)
    persist({ rgbSpeed: draftSpeed })
    if (service && rgbWritable)
      service.applyRgb(draftMode, draftColor, draftSpeed, false, false)
  }

  function applyAsusPowerStates() {
    if (!service) return
    persist({
      asusBoot: draftBoot,
      asusAwake: draftAwake,
      asusSleep: draftSleep,
      asusShutdown: draftShutdown
    })
    service.applyAsusPower(draftBoot, draftAwake, draftSleep, draftShutdown, true)
  }

  // ------------------------------------------------------ shell plumbing

  function viaShell(action) {
    var sh = bar ? bar.shell : null
    if (!sh || typeof sh[action] !== "function") return false
    if (action === "hide") sh.hide(moduleName)
    else sh[action](moduleName, "{}")
    return true
  }

  onServiceChanged: {
    claim()
    pushSettings()
  }

  onOpenedChanged: {
    if (opened) {
      syncDrafts()
      settingsOpen = false
      if (service) service.probe()
      if (panelFlick) panelFlick.contentY = 0
      Qt.callLater(function() { if (root && root.opened && keyCatcher) keyCatcher.forceActiveFocus() })
    }
  }

  Component.onCompleted: {
    claim()
    pushSettings()
    syncDrafts()
  }

  Component.onDestruction: {
    if (service && service.owner === root) service.owner = null
  }

  Connections {
    target: root.service
    ignoreUnknownSignals: true
    function onOwnerChanged() { Qt.callLater(function() { if (root) root.claim() }) }
  }

  Loader {
    active: root.leader
    sourceComponent: IpcHandler {
      target: "kbd-backlight"

      function open(): void { if (!root.viaShell("summon")) root.open() }
      function close(): void { if (!root.viaShell("hide")) root.close() }
      function toggle(): void { if (!root.viaShell("toggle")) root.toggle() }
      function up(): void { if (root.service) root.service.stepUp() }
      function down(): void { if (root.service) root.service.stepDown() }
      function cycle(): void { if (root.service) root.service.cycleLevel() }
      function powerToggle(): void { if (root.service) root.service.togglePower() }
      function set(level: int): void { if (root.service) root.service.setLevel(level) }
      function wakeAsus(): void { if (root.service) root.service.wakeAsus(root.draftColor) }
      function status(): string {
        return JSON.stringify({
          available: root.available,
          device: root.device,
          brightness: root.brightness,
          max: root.maxBrightness,
          percent: root.pct,
          hasRgbMode: root.hasRgbMode,
          rgbWritable: root.rgbWritable,
          hasAsusWmi: root.hasAsusWmi
        })
      }
    }
  }

  // ------------------------------------------------------------- bar button

  readonly property bool levelShown: showLevel && !(bar && bar.vertical) && available

  implicitWidth: button.implicitWidth
  implicitHeight: bar ? bar.barSize : 26

  WidgetButton {
    id: button
    anchors.fill: parent
    bar: root.bar
    labelVisible: false
    hasVisualContent: true
    dimmed: !root.isLit
    fixedWidth: root.bar && root.bar.vertical ? -1
      : (root.levelShown ? barRow.implicitWidth + Style.space(14) : Style.bar.iconSlot)
    fixedHeight: root.bar && root.bar.vertical ? Style.bar.iconSlot : -1
    tooltipText: Model.tooltip({
      available: root.available,
      device: root.device,
      brightness: root.brightness,
      max: root.maxBrightness
    })

    onPressed: function(b) {
      if (b === Qt.RightButton) {
        if (root.service) root.service.togglePower()
      } else if (b === Qt.MiddleButton) {
        if (root.service) root.service.cycleLevel()
      } else {
        root.toggle()
      }
    }

    onWheelMoved: function(delta) {
      if (!root.service) return
      if (delta > 0) root.service.stepUp()
      else if (delta < 0) root.service.stepDown()
    }

    Row {
      id: barRow
      anchors.centerIn: parent
      spacing: Style.space(5)

      Text {
        anchors.verticalCenter: parent.verticalCenter
        textFormat: Text.PlainText
        text: Model.iconFor(root.brightness, root.maxBrightness, root.available)
        color: root.isLit ? root.barFg : Qt.darker(root.barFg, 1.45)
        font.family: root.fontFamily
        font.pixelSize: Style.font.icon
      }

      Text {
        visible: root.levelShown
        anchors.verticalCenter: parent.verticalCenter
        textFormat: Text.PlainText
        text: root.isLit
          ? (Commons.I18n.formatNumber(root.pct) + "%")
          : strings.t("off")
        color: root.isLit ? root.barFg : Qt.darker(root.barFg, 1.45)
        font.family: root.fontFamily
        font.pixelSize: Style.font.body
      }
    }
  }

  // ------------------------------------------------------------------ panel

  KeyboardPanel {
    id: panel
    anchorItem: button
    owner: root
    bar: root.bar
    open: root.opened
    yielding: root.elevating
    focusTarget: keyCatcher
    contentWidth: panel.fittedContentWidth(Style.space(350))
    contentHeight: panel.fittedContentHeight(column.implicitHeight, Style.space(720))

    PanelKeyCatcher {
      id: keyCatcher
      anchors.fill: parent
      onMoveRequested: function(dx, dy) {
        if (dx !== 0 && root.service) {
          if (dx > 0) root.service.stepUp()
          else root.service.stepDown()
        } else if (dy !== 0 && panelFlick.interactive) {
          panelFlick.contentY = Math.max(0, Math.min(panelFlick.contentHeight - panelFlick.height, panelFlick.contentY + dy * Style.space(60)))
        }
      }
      onActivateRequested: {
        if (root.service) root.service.togglePower()
      }
      onCloseRequested: root.close()
      onTabRequested: function(direction) { root.switchPanel(direction) }
      onTextKey: function(t) {
        var k = t.toLowerCase()
        if (k === "t" && root.service) root.service.togglePower()
        else if (k === "r" && root.service) root.service.probe()
        else if (k === "s") root.settingsOpen = !root.settingsOpen
        else if (k >= "0" && k <= "9" && root.service) {
          var n = parseInt(k, 10)
          if (n <= root.maxBrightness) root.service.setLevel(n)
        }
      }

      Flickable {
        id: panelFlick
        anchors.fill: parent
        contentWidth: width
        contentHeight: column.implicitHeight
        clip: true
        boundsBehavior: Flickable.StopAtBounds
        flickableDirection: Flickable.VerticalFlick
        interactive: contentHeight > height
        ScrollBar.vertical: ScrollBar { policy: ScrollBar.AsNeeded }

        Column {
          id: column
          width: panelFlick.width
          spacing: Style.space(10)

          // ---------------------------------------------------------- Hero
          PanelHero {
            width: parent.width
            foreground: root.fg
            fontFamily: root.fontFamily
            title: strings.t("title")
            meta: root.available
              ? (Model.plain(root.device, 36) + " · " + Commons.I18n.formatNumber(root.brightness) + "/" + Commons.I18n.formatNumber(root.maxBrightness))
              : strings.t("noDevice")
            detail: root.available
              ? (root.isLit ? (Commons.I18n.formatNumber(root.pct) + "%") : strings.t("off"))
              : ""
            iconComponent: Component {
              Text {
                textFormat: Text.PlainText
                text: Model.iconFor(root.brightness, root.maxBrightness, root.available)
                color: root.isLit ? Commons.Color.accent : Qt.darker(root.fg, 1.5)
                font.family: root.fontFamily
                font.pixelSize: Style.font.display
              }
            }
            trailingControl: Component {
              Row {
                spacing: Style.space(6)
                ToggleSwitch {
                  anchors.verticalCenter: parent.verticalCenter
                  checked: root.isLit
                  interactive: root.available
                  foreground: root.fg
                  accent: Commons.Color.accent
                  onToggled: if (root.service) root.service.togglePower()
                }
                PanelActionButton {
                  anchors.verticalCenter: parent.verticalCenter
                  iconText: "\u{F0493}" // md-cog
                  tooltipText: strings.t("tooltip.settings")
                  foreground: root.fg
                  fontFamily: root.fontFamily
                  outlined: root.settingsOpen
                  onClicked: root.settingsOpen = !root.settingsOpen
                }
              }
            }
          }

          // --------------------------------------------- Feedback banner
          BorderSurface {
            visible: root.feedbackText !== ""
            width: parent.width
            implicitHeight: fbText.implicitHeight + Style.space(10)
            radius: Style.cornerRadius
            color: root.feedbackError
              ? Qt.rgba(root.urgent.r, root.urgent.g, root.urgent.b, 0.14)
              : Qt.rgba(Commons.Color.accent.r, Commons.Color.accent.g, Commons.Color.accent.b, 0.12)
            borderSpec: Border.flat(root.feedbackError ? root.urgent : Commons.Color.accent, 1)

            Text {
              id: fbText
              anchors.fill: parent
              anchors.margins: Style.space(6)
              textFormat: Text.PlainText
              text: root.feedbackText
              color: root.feedbackError ? root.urgent : root.fg
              font.family: root.fontFamily
              font.pixelSize: Style.font.caption
              wrapMode: Text.Wrap
            }
          }

          // ---------------------------------------------- Brightness block
          PanelSeparator { width: parent.width; foreground: root.fg }

          PanelSectionHeader {
            text: strings.t("section.brightness")
            foreground: root.fg
            fontFamily: root.fontFamily
          }

          Row {
            width: parent.width
            spacing: Style.space(6)

            PanelActionButton {
              id: downBtn
              anchors.verticalCenter: parent.verticalCenter
              iconText: "\u{F0374}" // md-minus
              tooltipText: strings.t("tooltip.stepDown")
              foreground: root.fg
              fontFamily: root.fontFamily
              enabled: root.available && root.brightness > 0
              onClicked: if (root.service) root.service.stepDown()
            }

            PanelSlider {
              anchors.verticalCenter: parent.verticalCenter
              width: parent.width - downBtn.width - upBtn.width - Style.space(12)
              bar: root.bar
              minimum: 0
              maximum: Math.max(1, root.maxBrightness)
              step: Model.stepSize(root.maxBrightness)
              integer: true
              tickCount: root.maxBrightness <= 10 ? (root.maxBrightness + 1) : 0
              value: root.brightness
              fillColor: Commons.Color.accent
              knobColor: root.isLit ? Commons.Color.accent : root.fg
              onMoved: function(v) {
                if (root.service) root.service.setLevel(Math.round(v))
              }
              onRightClicked: if (root.service) root.service.togglePower()
            }

            PanelActionButton {
              id: upBtn
              anchors.verticalCenter: parent.verticalCenter
              iconText: "\u{F0415}" // md-plus
              tooltipText: strings.t("tooltip.stepUp")
              foreground: root.fg
              fontFamily: root.fontFamily
              enabled: root.available && root.brightness < root.maxBrightness
              onClicked: if (root.service) root.service.stepUp()
            }
          }

          ButtonGroup {
            width: parent.width
            options: root.stops
            value: String(root.brightness)
            foreground: root.fg
            accent: Commons.Color.accent
            fontFamily: root.fontFamily
            focusable: false
            onChanged: function(v) {
              if (root.service) root.service.setLevel(parseInt(v, 10))
            }
          }

          // --------------------------------------------- RGB & Effect block
          PanelSeparator {
            visible: root.hasRgbMode
            width: parent.width
            foreground: root.fg
          }

          Column {
            visible: root.hasRgbMode
            width: parent.width
            spacing: Style.space(8)

            Row {
              width: parent.width
              PanelSectionHeader {
                text: strings.t("section.rgb")
                foreground: root.fg
                fontFamily: root.fontFamily
              }
              Item { width: Math.max(0, parent.width - parent.children[0].implicitWidth - rgbBadge.implicitWidth); height: 1 }
              Text {
                id: rgbBadge
                anchors.verticalCenter: parent.verticalCenter
                textFormat: Text.PlainText
                text: root.rgbWritable ? strings.t("rgb.instantNote") : root.draftColor
                color: Qt.darker(root.fg, 1.45)
                font.family: root.fontFamily
                font.pixelSize: Style.font.caption
              }
            }

            ButtonGroup {
              width: parent.width
              options: Model.RGB_MODES
              value: String(root.draftMode)
              foreground: root.fg
              accent: Commons.Color.accent
              fontFamily: root.fontFamily
              focusable: false
              onChanged: function(v) { root.selectMode(parseInt(v, 10)) }
            }

            Row {
              visible: root.draftMode !== 0
              width: parent.width
              spacing: Style.space(8)

              Text {
                anchors.verticalCenter: parent.verticalCenter
                textFormat: Text.PlainText
                text: strings.t("rgb.speed")
                color: Qt.darker(root.fg, 1.35)
                font.family: root.fontFamily
                font.pixelSize: Style.font.caption
              }

              ButtonGroup {
                options: Model.RGB_SPEEDS
                value: String(root.draftSpeed)
                foreground: root.fg
                accent: Commons.Color.accent
                fontFamily: root.fontFamily
                focusable: false
                onChanged: function(v) { root.selectSpeed(parseInt(v, 10)) }
              }
            }

            // Color swatch row (Theme Accent + 8 presets)
            Flow {
              visible: root.draftMode !== 2
              width: parent.width
              spacing: Style.space(6)

              // Live Omarchy theme accent swatch
              BorderSurface {
                width: Style.space(26)
                height: Style.space(26)
                radius: Style.cornerRadius
                color: Commons.Color.accent
                borderSpec: root.draftColor === root.themeAccentHex
                  ? Border.flat(root.fg, 2)
                  : Border.flat(Qt.rgba(root.fg.r, root.fg.g, root.fg.b, 0.25), 1)

                Text {
                  anchors.centerIn: parent
                  textFormat: Text.PlainText
                  text: "\u{F03D8}" // md-palette
                  color: "#101315"
                  font.family: root.fontFamily
                  font.pixelSize: Style.font.caption
                }

                MouseArea {
                  anchors.fill: parent
                  cursorShape: Qt.PointingHandCursor
                  onClicked: root.selectColorHex(root.themeAccentHex)
                }
              }

              Repeater {
                model: Model.COLOR_PRESETS
                delegate: BorderSurface {
                  required property var modelData
                  width: Style.space(26)
                  height: Style.space(26)
                  radius: Style.cornerRadius
                  color: modelData.hex
                  borderSpec: root.draftColor === modelData.hex
                    ? Border.flat(root.fg, 2)
                    : Border.flat(Qt.rgba(root.fg.r, root.fg.g, root.fg.b, 0.25), 1)

                  MouseArea {
                    anchors.fill: parent
                    cursorShape: Qt.PointingHandCursor
                    onClicked: root.selectColorHex(modelData.hex)
                  }
                }
              }

              Button {
                text: strings.t("rgb.custom")
                selected: root.customRgbOpen
                bordered: true
                foreground: root.fg
                accent: Commons.Color.accent
                fontFamily: root.fontFamily
                fontSize: Style.font.caption
                horizontalPadding: Style.space(8)
                verticalPadding: Style.space(4)
                onClicked: root.customRgbOpen = !root.customRgbOpen
              }
            }

            // Collapsible custom R/G/B sliders
            Column {
              visible: root.customRgbOpen && root.draftMode !== 2
              width: parent.width
              spacing: Style.space(4)

              Repeater {
                model: [
                  { ch: "R", val: root.draftRgb.r, tint: "#FF5555" },
                  { ch: "G", val: root.draftRgb.g, tint: "#50FA7B" },
                  { ch: "B", val: root.draftRgb.b, tint: "#60B5FF" }
                ]
                delegate: Row {
                  required property var modelData
                  width: parent.width
                  spacing: Style.space(6)

                  Text {
                    width: Style.space(14)
                    anchors.verticalCenter: parent.verticalCenter
                    textFormat: Text.PlainText
                    text: modelData.ch
                    color: Qt.darker(root.fg, 1.3)
                    font.family: root.fontFamily
                    font.pixelSize: Style.font.caption
                    font.bold: true
                  }

                  PanelSlider {
                    width: parent.width - Style.space(52)
                    anchors.verticalCenter: parent.verticalCenter
                    bar: root.bar
                    minimum: 0
                    maximum: 255
                    step: 5
                    integer: true
                    value: modelData.val
                    fillColor: modelData.tint
                    knobColor: modelData.tint
                    onMoved: function(v) {
                      var n = Math.round(v)
                      var r = modelData.ch === "R" ? n : root.draftRgb.r
                      var g = modelData.ch === "G" ? n : root.draftRgb.g
                      var b = modelData.ch === "B" ? n : root.draftRgb.b
                      root.draftColor = Model.formatHexColor(r, g, b)
                    }
                    onReleased: function() {
                      root.persist({ rgbColor: root.draftColor })
                      if (root.service && root.rgbWritable)
                        root.service.applyRgb(root.draftMode, root.draftColor, root.draftSpeed, false, false)
                    }
                  }

                  Text {
                    width: Style.space(26)
                    horizontalAlignment: Text.AlignRight
                    anchors.verticalCenter: parent.verticalCenter
                    textFormat: Text.PlainText
                    text: Commons.I18n.formatNumber(modelData.val)
                    color: Qt.darker(root.fg, 1.3)
                    font.family: root.fontFamily
                    font.pixelSize: Style.font.caption
                  }
                }
              }
            }

            Row {
              width: parent.width
              spacing: Style.space(6)

              Button {
                text: strings.t("rgb.apply")
                iconText: "\u{F012C}" // md-check
                bordered: true
                enabled: !root.busy
                foreground: root.fg
                accent: Commons.Color.accent
                fontFamily: root.fontFamily
                onClicked: root.applyDraftRgb(false)
              }

              Button {
                text: strings.t("rgb.saveBios")
                iconText: "\u{F0193}" // md-content_save
                bordered: true
                enabled: !root.busy
                foreground: root.fg
                accent: Commons.Color.accent
                fontFamily: root.fontFamily
                onClicked: root.applyDraftRgb(true)
              }
            }
          }

          // --------------------------------------------- ASUS TUF Rescue
          PanelSeparator {
            visible: root.hasAsusWmi
            width: parent.width
            foreground: root.fg
          }

          Column {
            visible: root.hasAsusWmi
            width: parent.width
            spacing: Style.space(8)

            Row {
              width: parent.width
              PanelSectionHeader {
                text: strings.t("section.asus")
                foreground: root.fg
                fontFamily: root.fontFamily
              }
              Item { width: Math.max(0, parent.width - parent.children[0].implicitWidth - powerToggleBtn.implicitWidth); height: 1 }
              Button {
                id: powerToggleBtn
                text: strings.t("asus.powerStates")
                selected: root.asusPowerOpen
                bordered: true
                foreground: root.fg
                accent: Commons.Color.accent
                fontFamily: root.fontFamily
                fontSize: Style.font.caption
                horizontalPadding: Style.space(8)
                verticalPadding: Style.space(3)
                onClicked: root.asusPowerOpen = !root.asusPowerOpen
              }
            }

            Button {
              width: parent.width
              text: strings.t("asus.wake")
              iconText: "\u{F0241}" // md-flash
              tooltipText: strings.t("asus.wakeTip")
              bordered: true
              enabled: !root.busy
              foreground: root.fg
              accent: Commons.Color.accent
              fontFamily: root.fontFamily
              onClicked: if (root.service) root.service.wakeAsus(root.draftColor)
            }

            Column {
              visible: root.asusPowerOpen
              width: parent.width
              spacing: Style.space(6)

              Flow {
                width: parent.width
                spacing: Style.space(6)

                Button {
                  text: strings.t("asus.boot")
                  selected: root.draftBoot
                  bordered: true
                  foreground: root.fg
                  accent: Commons.Color.accent
                  fontFamily: root.fontFamily
                  fontSize: Style.font.caption
                  onClicked: root.draftBoot = !root.draftBoot
                }
                Button {
                  text: strings.t("asus.awake")
                  selected: root.draftAwake
                  bordered: true
                  foreground: root.fg
                  accent: Commons.Color.accent
                  fontFamily: root.fontFamily
                  fontSize: Style.font.caption
                  onClicked: root.draftAwake = !root.draftAwake
                }
                Button {
                  text: strings.t("asus.sleep")
                  selected: root.draftSleep
                  bordered: true
                  foreground: root.fg
                  accent: Commons.Color.accent
                  fontFamily: root.fontFamily
                  fontSize: Style.font.caption
                  onClicked: root.draftSleep = !root.draftSleep
                }
                Button {
                  text: strings.t("asus.shutdown")
                  selected: root.draftShutdown
                  bordered: true
                  foreground: root.fg
                  accent: Commons.Color.accent
                  fontFamily: root.fontFamily
                  fontSize: Style.font.caption
                  onClicked: root.draftShutdown = !root.draftShutdown
                }
              }

              Button {
                text: strings.t("asus.savePower")
                iconText: "\u{F0193}"
                bordered: true
                enabled: !root.busy
                foreground: root.fg
                accent: Commons.Color.accent
                fontFamily: root.fontFamily
                fontSize: Style.font.caption
                onClicked: root.applyAsusPowerStates()
              }
            }
          }

          // --------------------------------------------- Settings Drawer
          PanelSeparator {
            visible: root.settingsOpen
            width: parent.width
            foreground: root.fg
          }

          Column {
            visible: root.settingsOpen
            width: parent.width
            spacing: Style.space(8)

            PanelSectionHeader {
              text: strings.t("section.settings")
              foreground: root.fg
              fontFamily: root.fontFamily
            }

            Row {
              width: parent.width
              Text {
                anchors.verticalCenter: parent.verticalCenter
                textFormat: Text.PlainText
                text: strings.t("settings.showLevel")
                color: root.fg
                font.family: root.fontFamily
                font.pixelSize: Style.font.body
              }
              Item { width: Math.max(0, parent.width - parent.children[0].implicitWidth - showLevelSw.implicitWidth); height: 1 }
              ToggleSwitch {
                id: showLevelSw
                checked: root.showLevel
                foreground: root.fg
                accent: Commons.Color.accent
                onToggled: root.persist({ showLevel: !root.showLevel })
              }
            }

            Column {
              visible: root.hasRgbMode
              width: parent.width
              spacing: Style.space(4)

              Row {
                width: parent.width
                Text {
                  anchors.verticalCenter: parent.verticalCenter
                  textFormat: Text.PlainText
                  text: strings.t("settings.syncTheme")
                  color: root.fg
                  font.family: root.fontFamily
                  font.pixelSize: Style.font.body
                }
                Item { width: Math.max(0, parent.width - parent.children[0].implicitWidth - syncThemeSw.implicitWidth); height: 1 }
                ToggleSwitch {
                  id: syncThemeSw
                  checked: root.syncThemeAccent
                  foreground: root.fg
                  accent: Commons.Color.accent
                  onToggled: root.persist({ syncThemeAccent: !root.syncThemeAccent })
                }
              }

              Text {
                visible: !root.rgbWritable
                width: parent.width
                textFormat: Text.PlainText
                text: strings.t("settings.syncHint")
                color: Qt.darker(root.fg, 1.45)
                font.family: root.fontFamily
                font.pixelSize: Style.font.caption
                wrapMode: Text.Wrap
              }

              Button {
                width: parent.width
                text: root.udevInstalled ? strings.t("settings.udevRemove") : strings.t("settings.udevInstall")
                tooltipText: strings.t("settings.udevDesc")
                bordered: true
                enabled: !root.busy
                foreground: root.fg
                accent: Commons.Color.accent
                fontFamily: root.fontFamily
                fontSize: Style.font.caption
                onClicked: if (root.service) root.service.setUdevRule(!root.udevInstalled)
              }
            }
          }

          // ------------------------------------------------------- Footer
          PanelSeparator { width: parent.width; foreground: root.fg }

          Row {
            width: parent.width
            Text {
              anchors.verticalCenter: parent.verticalCenter
              width: parent.width - refreshBtn.width - Style.space(6)
              textFormat: Text.PlainText
              text: strings.t("footer.hints")
              color: Qt.darker(root.fg, 1.5)
              font.family: root.fontFamily
              font.pixelSize: Style.font.caption
              elide: Text.ElideRight
            }
            PanelActionButton {
              id: refreshBtn
              anchors.verticalCenter: parent.verticalCenter
              iconText: "\u{F0450}" // md-refresh
              tooltipText: strings.t("tooltip.refresh")
              foreground: root.fg
              fontFamily: root.fontFamily
              onClicked: if (root.service) root.service.probe()
            }
          }
        }
      }
    }
  }
}
