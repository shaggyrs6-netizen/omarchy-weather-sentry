import QtQuick
import qs.Commons
import qs.Commons as Commons
import qs.Ui
import "UiSafe.js" as Safe

// Panel content. Order is fixed: official alerts first (safety rule 1), then
// outlooks, the timeline, the hazard cards, and the disclaimer.
Column {
    id: root
    property var snapshot: ({state: "loading", locations: []})
    property double now: Date.now() / 1000
    property bool stalled: false
    property string helperPath: ""
    property string stateDirectory: ""
    property string selectedId: ""
    property bool editingLocations: false
    property int locationSlot: 1
    readonly property Item locationInput: snapshot.state === "configure" ? locationSetup.input : null
    readonly property bool canManageLocations: helperPath !== "" && !snapshot.demo && snapshot.state === "ok"
    readonly property var locations: snapshot.locations || []
    readonly property var current: {
        for (var i = 0; i < locations.length; i++)
            if (locations[i].id === selectedId) return locations[i]
        // Default: the place the pill is about, else home.
        var pillId = snapshot.pill ? snapshot.pill.locationId : ""
        for (var j = 0; j < locations.length; j++)
            if (locations[j].id === pillId) return locations[j]
        return locations.length ? locations[0] : null
    }
    spacing: Style.space(10)

    Translations { id: tr; directory: Qt.resolvedUrl("i18n") }

    function ageText(fetchedAt) {
        var m = Safe.ageMinutes(fetchedAt, root.now)
        if (m < 0) return tr.t("age.never")
        if (m < 1) return tr.t("age.justNow")
        if (m < 60) return tr.tn("age.minutes", m).arg(Commons.I18n.formatNumber(m))
        var h = Math.floor(m / 60)
        return tr.tn("age.hours", h).arg(Commons.I18n.formatNumber(h))
    }

    component SectionTitle: PlainText {
        width: root.width
        font.bold: true
        font.pixelSize: Style.font.title
    }
    component Caption: PlainText {
        width: root.width
        opacity: 0.6
        font.pixelSize: Style.font.caption
    }

    PlainText {
        text: tr.t("panel.title")
        font.bold: true
        font.pixelSize: Style.font.heading
    }
    PlainText {
        objectName: "demoBanner"
        width: root.width
        visible: !!root.snapshot.demo
        text: root.snapshot.demo ? tr.t("panel.demo").arg(root.snapshot.demo.label) : ""
        color: Commons.Color.warning
        font.bold: true
    }
    PlainText {
        width: root.width
        visible: root.stalled
        text: tr.t("panel.workerStalled")
        color: Commons.Color.urgent
        font.bold: true
    }

    // --- states with nothing to show ------------------------------------------
    PlainText {
        visible: root.snapshot.state === "loading"
        width: root.width
        text: tr.t("panel.loading")
    }
    PlainText {
        visible: root.snapshot.state === "error"
        width: root.width
        text: tr.t("panel.workerError")
        color: Commons.Color.urgent
    }

    // --- location picker --------------------------------------------------------
    ButtonGroup {
        objectName: "locationPicker"
        visible: root.locations.length > 1
        focusable: false   // as in Omarchy's own bar panels: no stray focus highlight
        width: root.width
        options: root.locations.map(function(l) { return {value: l.id, label: l.name} })
        value: root.current ? root.current.id : ""
        onChanged: function(v) { root.selectedId = v }
    }

    // --- 1. official alerts -----------------------------------------------------
    Column {
        objectName: "alertsSection"
        visible: root.current !== null
        width: root.width
        spacing: Style.space(6)
        readonly property var src: root.current ? root.current.alerts : null
        readonly property var items: src && src.status === "ok" ? src.data.alerts : []
        SectionTitle { text: tr.t("panel.alerts") }
        PlainText {
            objectName: "alertsStatus"
            width: root.width
            visible: !parent.src || parent.src.status !== "ok" || parent.items.length === 0
            text: !parent.src ? "" : parent.src.status === "missing" ? tr.t("panel.alertsMissing").arg(root.current.name)
                : parent.src.status === "stale" ? tr.t("panel.alertsStale").arg(root.current.name)
                : tr.t("panel.noAlerts").arg(root.current.name)
            color: parent.src && parent.src.status !== "ok" ? Commons.Color.urgent : Commons.Color.popups.text
        }
        Repeater {
            model: parent.items
            delegate: AlertItem {
                required property var modelData
                width: root.width
                alert: modelData
                strings: tr
            }
        }
        Caption { objectName: "alertsAge"; text: parent.src ? root.ageText(parent.src.fetchedAt) : "" }
    }

    Column {
        objectName: "configureHelp"
        visible: root.snapshot.state === "configure" || root.canManageLocations
        width: root.width
        spacing: Style.space(6)

        Button {
            visible: root.canManageLocations
            foreground: Commons.Color.popups.text
            focusable: true
            text: tr.t(root.editingLocations ? "location.done" : "location.manage")
            enabled: !locationSetup.busy
            onClicked: {
                root.locationSlot = 1
                locationSetup.reset()
                root.editingLocations = !root.editingLocations
                if (root.editingLocations) locationSetup.input.forceActiveFocus()
            }
        }

        SectionTitle {
            visible: locationSetup.visible
            text: tr.t(root.canManageLocations ? "location.manage" : "location.first")
        }

        // Pick a slot explicitly before replacing a saved place.
        Column {
            visible: root.canManageLocations && root.editingLocations
            width: parent.width
            Repeater {
                model: Math.min(3, root.locations.length + 1)
                Button {
                    required property int index
                    width: parent.width
                    foreground: Commons.Color.popups.text
                    focusable: true
                    leftAlign: true
                    selected: root.locationSlot === index + 1
                    enabled: !locationSetup.busy
                    text: index < root.locations.length
                        ? tr.t("location.replace").arg(root.locations[index].name)
                        : tr.t("location.add")
                    onClicked: {
                        root.locationSlot = index + 1
                        locationSetup.reset()
                        locationSetup.input.forceActiveFocus()
                    }
                }
            }
        }

        LocationSetup {
            id: locationSetup
            width: parent.width
            visible: (root.snapshot.state === "configure" || root.editingLocations) && !root.snapshot.demo
            strings: tr
            helperPath: root.helperPath
            stateDirectory: root.stateDirectory
            slot: root.locationSlot
            expectedSlotId: root.locations[slot - 1] ? root.locations[slot - 1].id : ""
        }
    }

    // --- 2. outlooks --------------------------------------------------------------
    Column {
        objectName: "outlookSection"
        visible: root.current !== null
        width: root.width
        spacing: Style.space(3)
        SectionTitle { text: tr.t("panel.outlooks") }
        Repeater {
            model: root.current ? root.current.spc.days : []
            delegate: Item {
                required property var modelData
                width: root.width
                height: Math.max(dayName.implicitHeight, dayValue.implicitHeight)
                PlainText { id: dayName; text: tr.t("panel.spcDay").arg(modelData.day); opacity: 0.8 }
                PlainText {
                    id: dayValue
                    objectName: "outlookDay" + modelData.day
                    anchors.right: parent.right
                    width: parent.width * 0.65
                    horizontalAlignment: Text.AlignRight
                    readonly property var labels: modelData.status === "ok"
                        ? ((modelData.data.cat || {}).labels || []).concat(
                            modelData.day === 3 ? ((modelData.data.prob || {}).labels || []) : [])
                        : []
                    text: modelData.status === "missing" ? tr.t("panel.notAvailable")
                        : modelData.status === "stale" ? tr.t("panel.outOfDate")
                        : labels.length ? labels.join(" · ") : tr.t("panel.noRiskArea")
                    opacity: modelData.status === "ok" ? 1 : 0.6
                }
            }
        }
        Item {
            width: root.width
            height: Math.max(wpcName.implicitHeight, wpcValue.implicitHeight)
            readonly property var src: root.current ? root.current.wpc : null
            PlainText { id: wpcName; text: tr.t("panel.wpc"); opacity: 0.8; width: parent.width * 0.5 }
            PlainText {
                id: wpcValue
                objectName: "outlookWpc"
                anchors.right: parent.right
                width: parent.width * 0.5
                horizontalAlignment: Text.AlignRight
                text: !parent.src || parent.src.status === "missing" ? tr.t("panel.notAvailable")
                    : parent.src.status === "stale" ? tr.t("panel.outOfDate")
                    : parent.src.data.labels.length ? parent.src.data.labels.join(" · ") : tr.t("panel.noRiskArea")
                opacity: parent.src && parent.src.status === "ok" ? 1 : 0.6
            }
        }
        // WPC Winter Storm Severity Index (v2.1): areas nest, so quote the highest, verbatim.
        Repeater {
            model: root.current && root.current.wssi ? root.current.wssi.days : []
            delegate: Item {
                required property var modelData
                width: root.width
                height: Math.max(wssiName.implicitHeight, wssiValue.implicitHeight)
                PlainText { id: wssiName; text: tr.t("panel.wssiDay").arg(modelData.day); opacity: 0.8; width: parent.width * 0.5 }
                PlainText {
                    id: wssiValue
                    objectName: "outlookWssi" + modelData.day
                    anchors.right: parent.right
                    width: parent.width * 0.5
                    horizontalAlignment: Text.AlignRight
                    readonly property var labels: modelData.status === "ok" ? (modelData.data.labels || []) : []
                    text: modelData.status === "missing" ? tr.t("panel.notAvailable")
                        : modelData.status === "stale" ? tr.t("panel.outOfDate")
                        : labels.length ? labels[0] : tr.t("panel.noWinterArea")
                    opacity: modelData.status === "ok" ? 1 : 0.6
                }
            }
        }
        // NWS HeatRisk (experimental, v2.3): today's level, and the week's highest if higher.
        Item {
            readonly property var src: root.current ? root.current.heatrisk : null
            readonly property var days: src && src.status === "ok" ? ((src.data || {}).days || []) : []
            readonly property var today: days.length ? days[0] : null
            readonly property var peak: {
                var best = null
                for (var i = 1; i < days.length; i++)
                    if (days[i].category !== null && (best === null || days[i].category > best.category)) best = days[i]
                return best && today && today.category !== null && best.category > today.category ? best : null
            }
            visible: !!src
            width: root.width
            height: Math.max(hrName.implicitHeight, hrValue.implicitHeight)
            PlainText { id: hrName; text: tr.t("panel.heatRisk"); opacity: 0.8; width: parent.width * 0.5 }
            PlainText {
                id: hrValue
                objectName: "outlookHeatRisk"
                anchors.right: parent.right
                width: parent.width * 0.5
                horizontalAlignment: Text.AlignRight
                text: !parent.src || parent.src.status === "missing" ? tr.t("panel.notAvailable")
                    : parent.src.status === "stale" ? tr.t("panel.outOfDate")
                    : !parent.today || parent.today.label === null ? tr.t("panel.noHeatRiskData")
                    : parent.peak ? tr.t("panel.heatRiskPeak").arg(parent.today.label).arg(parent.peak.label).arg(parent.peak.dateLabel)
                    : parent.today.label
                opacity: parent.src && parent.src.status === "ok" ? 1 : 0.6
            }
        }
        Caption {
            objectName: "outlookAge"
            text: root.current ? tr.t("panel.ageFor").arg("SPC").arg(root.ageText(root.current.spc.days[0].fetchedAt)) : ""
        }
        Caption {
            objectName: "heatRiskAge"
            visible: !!(root.current && root.current.heatrisk)
            text: root.current && root.current.heatrisk
                ? tr.t("panel.ageFor").arg(tr.t("panel.heatRiskShort")).arg(root.ageText(root.current.heatrisk.fetchedAt)) : ""
        }
        Caption {
            objectName: "wssiAge"
            visible: !!(root.current && root.current.wssi)
            text: root.current && root.current.wssi
                ? tr.t("panel.ageFor").arg(tr.t("panel.wssiShort")).arg(root.ageText(root.current.wssi.days[0].fetchedAt)) : ""
        }
    }

    // --- 3. timeline ------------------------------------------------------------
    Column {
        visible: !!(root.current && root.current.ingredients.timeline)
        width: root.width
        spacing: Style.space(4)
        SectionTitle { text: tr.t("panel.timeline") }
        TimelineStrip {
            objectName: "timeline"
            width: root.width
            timeline: root.current ? root.current.ingredients.timeline : null
            strings: tr
        }
    }

    // --- 4. hazard cards -----------------------------------------------------------
    Column {
        visible: root.current !== null
        width: root.width
        spacing: Style.space(6)
        SectionTitle { text: tr.t("panel.ingredients") }
        Repeater {
            model: root.current ? root.current.ingredients.hazards : []
            delegate: HazardCard {
                required property var modelData
                objectName: "hazard_" + modelData.id
                width: root.width
                hazard: modelData
                ingredientStatus: root.current.ingredients.status
                ageText: root.ageText(root.current.ingredients.fetchedAt)
                strings: tr
            }
        }
    }

    PlainText {
        objectName: "disclaimer"
        width: root.width
        text: root.snapshot.disclaimer || "Not a replacement for NOAA Weather Radio, Wireless Emergency Alerts or local officials."
        opacity: 0.75
        font.pixelSize: Style.font.bodySmall
        font.italic: true
    }
}
