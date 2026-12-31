import QtQuick
import Quickshell
import Quickshell.Io
import qs.Commons
import qs.Commons as Commons
import qs.Ui
import "UiSafe.js" as Safe

// The pill: the highest active official alert, else today's SPC category, else a
// quiet icon. The worker chooses it (worker/summary.py); this file only draws it.
BarWidget {
    id: root
    moduleName: "shaggyrs6.weather-sentry"
    settings: null
    readonly property var svc: bar && bar.shell ? bar.shell.serviceFor(moduleName) : null
    readonly property var pill: svc ? svc.pill : {kind: "loading"}
    readonly property var snapshot: svc ? svc.snapshot : ({state: "loading", locations: []})
    readonly property int locationCount: (snapshot.locations || []).length
    readonly property color foreground: bar ? bar.barForeground : Commons.Color.foreground
    // Colour follows the official alert type only (safety rule 1).
    readonly property color tone: pill.kind === "alert" && pill.level === "warning" ? Commons.Color.urgent
        : pill.kind === "alert" && pill.level === "watch" ? Commons.Color.warning
        : pill.kind === "nodata" || pill.kind === "error" ? Commons.Color.warning : foreground
    readonly property string glyph: pill.kind === "alert" ? "\u{F0026}"
        : pill.kind === "nodata" || pill.kind === "error" ? "\u{F0A39}"
        : pill.kind === "outlook" && pill.source === "wssi" ? "\u{F0717}"
        : pill.kind === "outlook" ? "\u{F0F2F}" : "\u{F0593}"
    readonly property var alertIssue: {
        if (pill.kind !== "nodata" || !pill.locationId || (svc && svc.stalled)) return null
        var loc = (snapshot.locations || []).find(l => l.id === pill.locationId)
        return loc && loc.alerts ? loc.alerts.issue || null : null
    }
    readonly property string label: {
        var where = root.locationCount > 1 && pill.locationName ? " · " + pill.locationName : ""
        // WSSI levels are bare words (MODERATE), so the pill names the product; the level stays verbatim.
        if (pill.kind === "outlook" && pill.source === "wssi")
            return strings.t("pill.winter").arg(Safe.plain(pill.text, 32)) + Safe.plain(where, 30)
        if (pill.kind === "alert" || pill.kind === "outlook") return Safe.plain(pill.text, 48) + Safe.plain(where, 30)
        if (alertIssue) return strings.t(alertIssue.kind === "service" ? "pill.service" : "pill.retry")
        if (pill.kind === "nodata") return strings.t("pill.nodata")
        if (pill.kind === "configure") return strings.t("pill.configure")
        if (pill.kind === "error") return strings.t("pill.error")
        return ""   // quiet and loading: icon only
    }
    readonly property string tooltip: {
        var k = pill.kind
        if (k === "alert") return strings.t("tooltip.alert").arg(Safe.plain(pill.text, 64)).arg(Safe.plain(pill.locationName, 30))
        if (k === "outlook") return strings.t(pill.source === "wssi" ? "tooltip.winter" : "tooltip.outlook")
            .arg(Safe.plain(pill.text, 64)).arg(Safe.plain(pill.locationName, 30))
        if (k === "quiet") return strings.t(pill.outlookMissing ? "tooltip.quietOutlookMissing" : "tooltip.quiet")
        if (alertIssue) return strings.t("outage." + alertIssue.kind).arg(Safe.plain(pill.locationName, 30))
            + " " + strings.t("outage.action")
        if (k === "nodata") return pill.locationName ? strings.t("tooltip.nodata").arg(Safe.plain(pill.locationName, 30))
            : strings.t("tooltip.nodataAll")
        return strings.t("tooltip." + (k === "configure" || k === "error" ? k : "loading"))
    }
    implicitWidth: vertical ? barSize : button.implicitWidth
    implicitHeight: vertical ? button.implicitHeight : barSize

    Translations { id: strings; directory: Qt.resolvedUrl("i18n") }
    Binding {
        target: root.svc
        property: "settings"
        value: root.settings
        when: root.svc !== null && root.settings !== null
        restoreMode: Binding.RestoreNone
    }

    FileView {
        id: installedView
        path: Qt.resolvedUrl("view-default")
        blockLoading: true
    }
    readonly property string viewMode: settings && ["geek", "glance"].includes(settings.viewMode)
        ? settings.viewMode : installedView.text().trim() === "geek" ? "geek" : "glance"
    property bool saveFailed: false
    function chooseView(mode) {
        if (!["geek", "glance"].includes(mode)) return
        if (mode !== viewMode || (settings && settings.autoGeek === true))
            saveViewSettings({viewMode: mode, autoGeek: false})
    }
    function saveViewSettings(changes) {
        // updateEntryInline replaces the entry. Keep units, notifications and other options.
        saveFailed = !(bar && bar.shell && typeof bar.shell.updateEntryInline === "function"
            && bar.shell.updateEntryInline(moduleName, Object.assign({}, settings, changes)))
    }

    property bool opened: false
    onOpenedChanged: if (opened) scroll.contentY = 0
    function open() { opened = true }
    function close() { opened = false }

    WidgetButton {
        id: button
        anchors.fill: parent
        bar: root.bar
        text: ""
        labelVisible: false
        hasVisualContent: true
        tooltipText: root.tooltip
        implicitWidth: Math.max(root.barSize, content.implicitWidth + Style.space(17))
        onPressed: function(code) {
            if (root.bar) root.bar.hideTooltip(root)
            root.opened = !root.opened
        }
        Row {
            id: content
            objectName: "pillContent"
            anchors.centerIn: parent
            spacing: Style.space(5)
            scale: button.pressScale
            rotation: root.vertical ? 270 : 0
            PlainText {
                objectName: "pillGlyph"
                anchors.verticalCenter: parent.verticalCenter
                text: root.glyph
                color: root.tone
                opacity: root.pill.kind === "loading" ? 0.5 : 1
                wrapMode: Text.NoWrap
                font.pixelSize: Style.font.icon
                renderType: Text.NativeRendering
            }
            PlainText {
                objectName: "pillLabel"
                visible: text !== "" && !root.vertical
                anchors.verticalCenter: parent.verticalCenter
                text: root.label
                color: root.tone
                wrapMode: Text.NoWrap
                font.bold: root.pill.kind === "alert"
                renderType: Text.NativeRendering
            }
        }
    }

    KeyboardPanel {
        id: popup
        objectName: "popup"
        anchorItem: root
        bar: root.bar
        owner: root
        open: root.opened
        focusTarget: panel.locationInput
        contentWidth: popup.fittedContentWidth(Style.space(panel.wideRadar ? 840 : 420))
        contentHeight: popup.fittedContentHeight(panel.implicitHeight, Style.space(720))

        Flickable {
            id: scroll
            Connections {
                target: scroll.Window.window
                function onActiveFocusItemChanged() {
                    var win = scroll.Window.window
                    var item = win ? win.activeFocusItem : null
                    var ancestor = item
                    while (ancestor && ancestor !== panel) ancestor = ancestor.parent
                    if (!ancestor) return
                    var top = item.mapToItem(panel, 0, 0).y
                    if (top < scroll.contentY) scroll.contentY = top
                    else if (top + item.height > scroll.contentY + scroll.height)
                        scroll.contentY = top + item.height - scroll.height
                }
            }
            anchors.fill: parent
            contentWidth: width
            contentHeight: panel.implicitHeight
            clip: true
            boundsBehavior: Flickable.StopAtBounds
            SentryPanel {
                id: panel
                objectName: "panel"
                width: parent.width
                viewSettings: root.settings || ({})
                onPreferenceRequested: changes => root.saveViewSettings(changes)
                viewMode: root.viewMode
                saveFailed: root.saveFailed
                onViewRequested: mode => root.chooseView(mode)
                panelOpen: root.opened
                onRadarLaunched: root.close()
                snapshot: root.snapshot
                now: root.svc ? root.svc.now : Date.now() / 1000
                stalled: root.svc ? root.svc.stalled : false
                helperPath: root.svc ? root.svc.helper : "worker/sentry.py"
                stateDirectory: root.svc ? root.svc.stateDirectory : ""
                Keys.onPressed: function(event) {
                    if (![Qt.Key_PageUp, Qt.Key_PageDown].includes(event.key)) return
                    var delta = (event.key === Qt.Key_PageDown ? 1 : -1) * scroll.height * 0.85
                    scroll.contentY = Math.max(0, Math.min(scroll.contentHeight - scroll.height, scroll.contentY + delta))
                    event.accepted = true
                }
                Keys.onEscapePressed: root.close()
            }
        }
    }
}
