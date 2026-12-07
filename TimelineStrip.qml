import QtQuick
import qs.Commons
import qs.Commons as Commons
import "UiSafe.js" as Safe

// When each firing ingredient peaks, against the SPC day 1 valid window.
// Times come from the worker in the location's own time; positions use instants.
Item {
    id: root
    property var timeline: null
    property var strings: null
    readonly property var tl: timeline || {marks: [], ticks: []}
    readonly property real a: Safe.fraction(tl.outlookValid, tl.start, tl.end)
    readonly property real b: Safe.fraction(tl.outlookExpires, tl.start, tl.end)
    readonly property bool hasWindow: !!tl.outlookValid && !!tl.outlookExpires && b > 0 && a < 1
    readonly property real rowH: Style.font.caption + Style.space(4)
    implicitHeight: rowH * 2 + Style.space(10) + rowH * 2 + (tl.marks.length === 0 ? rowH : 0)

    function posX(iso) { return Math.max(0, Math.min(1, Safe.fraction(iso, tl.start, tl.end))) * width }

    // Outlook valid window
    Rectangle {
        visible: root.hasWindow
        x: Math.max(0, root.a) * root.width
        width: (Math.min(1, root.b) - Math.max(0, root.a)) * root.width
        y: root.rowH * 2
        height: Style.space(10)
        color: Qt.alpha(Commons.Color.accent, 0.25)
    }
    // Base line
    Rectangle {
        y: root.rowH * 2 + Style.space(5)
        width: parent.width
        height: Math.max(1, Style.space(1))
        color: Qt.alpha(Commons.Color.popups.text, 0.4)
    }
    // Peaks: labels alternate between two rows so neighbours do not collide.
    Repeater {
        model: root.tl.marks
        delegate: Item {
            required property var modelData
            required property int index
            Rectangle {
                x: root.posX(modelData.time) - width / 2
                y: root.rowH * 2 + Style.space(2)
                width: Style.space(7); height: width; radius: width / 2
                color: modelData.group === "moisture" ? Commons.Color.accent
                    : modelData.group === "wind" ? Commons.Color.warning : Commons.Color.popups.text
            }
            PlainText {
                objectName: "timelineMark"
                text: modelData.label + " " + modelData.timeLabel
                wrapMode: Text.NoWrap
                font.pixelSize: Style.font.caption
                y: index % 2 === 0 ? 0 : root.rowH
                x: Math.max(0, Math.min(root.width - implicitWidth, root.posX(modelData.time) - implicitWidth / 2))
            }
        }
    }
    // Hour ticks
    Repeater {
        model: root.tl.ticks
        delegate: PlainText {
            required property var modelData
            text: modelData.label
            wrapMode: Text.NoWrap
            opacity: 0.6
            font.pixelSize: Style.font.caption
            y: root.rowH * 2 + Style.space(12)
            x: Math.max(0, Math.min(root.width - implicitWidth, root.posX(modelData.time) - implicitWidth / 2))
        }
    }
    PlainText {
        objectName: "outlookLegend"
        visible: root.hasWindow && !!root.tl.outlookLabel
        y: root.rowH * 3 + Style.space(12)
        width: parent.width
        text: root.strings && root.tl.outlookLabel ? root.strings.t("panel.outlookWindow").arg(root.tl.outlookLabel) : ""
        opacity: 0.7
        font.pixelSize: Style.font.caption
    }
    PlainText {
        visible: root.tl.marks.length === 0
        y: root.rowH * 4 + Style.space(12)
        width: parent.width
        text: root.strings ? root.strings.t("panel.noPeaks") : ""
        opacity: 0.7
        font.pixelSize: Style.font.bodySmall
    }
}
