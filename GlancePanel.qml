import QtQuick
import qs.Commons
import qs.Commons as Commons
import qs.Ui

// This view only changes presentation. No thresholds, hazard rankings or alert logic.
Column {
    id: root
    required property var dataSource
    required property var strings
    required property string place
    required property string ageText
    readonly property bool current: !!dataSource && dataSource.status === "ok"
    readonly property var timeline: current ? dataSource.timeline : null
    readonly property var hazards: dataSource ? dataSource.hazards : []
    readonly property var chosen: hazards.find(h => h.id === selection) || null
    property string selection: ""
    property bool readings: false
    onPlaceChanged: selection = ""
    onSelectionChanged: readings = false
    spacing: Style.space(8)

    function t(key) { return strings.t(key) }
    readonly property var icons: ({
        tornado: "\u{F0F38}", hail: "\u{F0592}", wind: "\u{F059D}",
        flood: "\u{F078D}", winter: "\u{F0717}", heatcold: "\u{F050F}"
    })
    function peakLabel(label) {
        var key = {"Low CAPE + shear": "combined", "Low-level jet": "jet", "Shear": "shear", "Strong cap": "cap",
                   "Cap gone": "uncapped", "Cap holding fuel": "trapped", "Little fuel": "low"}
        return key[label] ? t("peak." + key[label]) : label
    }
    component Heading: PlainText {
        width: root.width
        font.bold: true
        font.pixelSize: Style.font.title
    }

    Heading { text: root.t("view.peaks") }
    PlainText {
        objectName: "glanceStatus"
        width: parent.width
        visible: !root.timeline || !root.timeline.marks.length
        text: !root.current || !root.timeline
            ? root.t(root.dataSource && root.dataSource.status === "stale" ? "panel.ingredientsStale" : "panel.ingredientsMissing")
            : root.t("panel.noPeaks")
        color: root.timeline ? Commons.Color.popups.text : Commons.Color.warning
    }
    Column {
        width: parent.width
        Repeater {
            model: root.timeline ? root.timeline.marks : []
            delegate: Item {
                required property var modelData
                required property int index
                width: root.width
                height: Math.max(hour.implicitHeight, summary.implicitHeight) + Style.space(6)
                PlainText {
                    id: hour
                    width: parent.width * 0.23
                    horizontalAlignment: Text.AlignRight
                    anchors.verticalCenter: parent.verticalCenter
                    text: modelData.timeLabel
                    font.bold: true
                }
                Rectangle {
                    anchors.horizontalCenter: dot.horizontalCenter
                    y: index === 0 ? parent.height / 2 : 0
                    height: parent.height - y - (root.timeline && index === root.timeline.marks.length - 1 ? parent.height / 2 : 0)
                    width: Style.space(2)
                    color: Qt.alpha(Commons.Color.accent, 0.4)
                }
                Rectangle {
                    id: dot
                    x: hour.width + Style.space(10)
                    anchors.verticalCenter: parent.verticalCenter
                    width: Style.space(8)
                    height: width
                    radius: width / 2
                    color: Commons.Color.accent
                }
                PlainText {
                    id: summary
                    objectName: "glancePeak"
                    x: dot.x + dot.width + Style.space(10)
                    anchors.verticalCenter: parent.verticalCenter
                    width: parent.width - x
                    text: root.peakLabel(modelData.label)
                }
            }
        }
    }
    PlainText {
        width: parent.width
        objectName: "glanceSource"
        text: root.current && root.dataSource.models.length
            ? root.dataSource.models.join(" · ") + " · " + root.ageText : root.ageText
        font.pixelSize: Style.font.caption
        opacity: 0.75
    }
    Heading { text: root.t("view.explore") }
    Grid {
        id: grid
        width: parent.width
        columns: width < Style.space(370) ? 2 : 3
        spacing: Style.space(6)
        Repeater {
            model: root.hazards
            delegate: Button {
                id: tile
                required property var modelData
                objectName: "tile_" + modelData.id
                width: Math.floor((grid.width - (grid.columns - 1) * grid.spacing) / grid.columns)
                height: Style.space(40) + Style.font.bodySmall * 3
                focusable: true
                bordered: true
                selected: root.selection === modelData.id
                foreground: Commons.Color.popups.text
                Accessible.role: Accessible.Button
                Accessible.name: modelData.title
                Accessible.checkable: true
                Accessible.checked: selected
                onClicked: root.selection = selected ? "" : modelData.id
                Column {
                    anchors.centerIn: parent
                    width: parent.width - Style.space(8)
                    spacing: Style.space(3)
                    PlainText {
                        width: parent.width
                        horizontalAlignment: Text.AlignHCenter
                        text: root.icons[tile.modelData.id] || ""
                        font.pixelSize: Style.space(24)
                        color: tile.selected ? Style.selectedStateColor(tile.foreground, tile.accent) : Commons.Color.accent
                    }
                    PlainText {
                        width: parent.width
                        horizontalAlignment: Text.AlignHCenter
                        text: tile.modelData.title
                        font.pixelSize: Style.font.bodySmall
                        color: tile.selected ? Style.selectedStateColor(tile.foreground, tile.accent) : tile.foreground
                    }
                }
            }
        }
    }
    PlainText {
        objectName: "glanceExplanation"
        visible: !!root.chosen
        width: parent.width
        text: root.chosen ? root.t("explain." + root.chosen.id) : ""
    }
    Button {
        objectName: "showReadings"
        visible: !!root.chosen
        focusable: true
        bordered: true
        foreground: Commons.Color.popups.text
        text: root.t(root.readings ? "view.hide" : "view.readings")
        onClicked: root.readings = !root.readings
    }
    Repeater {
        model: root.readings && root.chosen ? [root.chosen] : []
        delegate: HazardCard {
            required property var modelData
            objectName: "glanceCard"
            width: root.width
            hazard: modelData
            ingredientStatus: root.dataSource ? root.dataSource.status : "missing"
            ageText: root.ageText
            strings: root.strings
        }
    }
}
