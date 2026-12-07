import QtQuick
import qs.Commons
import qs.Commons as Commons
import "UiSafe.js" as Safe

// One official NWS alert, word for word. Colour comes from the event type only.
Column {
    id: root
    required property var alert
    property var strings: null
    property bool expanded: false
    readonly property string role: Safe.alertRole(alert.event)
    readonly property color tone: role === "warning" ? Commons.Color.urgent
        : role === "watch" ? Commons.Color.warning : Commons.Color.popups.text
    spacing: Style.space(3)

    Row {
        width: parent.width
        spacing: Style.space(6)
        Rectangle { width: Style.space(3); height: event.height; color: root.tone }
        PlainText {
            id: event
            objectName: "alertEvent"
            width: parent.width - Style.space(9)
            text: root.alert.event || ""
            color: root.tone
            font.bold: true
            font.pixelSize: Style.font.subtitle
        }
    }
    PlainText {
        objectName: "alertHeadline"
        width: parent.width
        visible: text !== ""
        text: root.alert.headline || ""
    }
    PlainText {
        width: parent.width
        visible: !!root.alert.senderName
        text: root.strings ? root.strings.t("panel.issuedBy").arg(root.alert.senderName || "") : ""
        opacity: 0.7
        font.pixelSize: Style.font.caption
    }
    PlainText {
        id: toggle
        objectName: "alertToggle"
        visible: !!(root.alert.description || root.alert.instruction)
        text: root.strings ? root.strings.t(root.expanded ? "panel.hideText" : "panel.showText") : ""
        color: Commons.Color.accent
        font.pixelSize: Style.font.bodySmall
        font.underline: hover.hovered
        HoverHandler { id: hover; cursorShape: Qt.PointingHandCursor }
        TapHandler { onTapped: root.expanded = !root.expanded }
    }
    PlainText {
        objectName: "alertDescription"
        width: parent.width
        visible: root.expanded && text !== ""
        text: root.alert.description || ""
        font.pixelSize: Style.font.bodySmall
    }
    PlainText {
        objectName: "alertInstruction"
        width: parent.width
        visible: root.expanded && text !== ""
        text: root.alert.instruction || ""
        font.pixelSize: Style.font.bodySmall
        font.bold: true
    }
}
