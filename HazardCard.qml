import QtQuick
import qs.Commons
import qs.Commons as Commons
import "UiSafe.js" as Safe

// One hazard: official layer (verbatim), ingredients with units and time,
// the rule-table sentences, the model and run time, and the data age.
Rectangle {
    id: root
    required property var hazard
    property string ingredientStatus: "ok"
    property string ageText: ""
    property var strings: null
    readonly property var official: hazard.official || {}
    readonly property var models: Safe.modelLabels(hazard.ingredients)
    readonly property bool hasSignal: (official.labels || []).length > 0 || (hazard.sentences || []).length > 0
    color: "transparent"
    border.width: Math.max(1, Style.space(1))
    border.color: Qt.alpha(Commons.Color.popups.text, hasSignal ? 0.35 : 0.15)
    radius: Style.space(4)
    implicitHeight: body.implicitHeight + Style.space(16)

    function t(key) { return root.strings ? root.strings.t(key) : key }

    Column {
        id: body
        x: Style.space(8); y: Style.space(8)
        width: parent.width - Style.space(16)
        spacing: Style.space(4)

        PlainText {
            text: root.hazard.title
            font.bold: true
            font.pixelSize: Style.font.subtitle
        }
        PlainText {
            objectName: "officialLine"
            width: parent.width
            text: root.official.status === "none" ? root.t("panel.officialNoOutlook")
                : root.official.status !== "ok" ? root.t("panel.officialMissing").arg(root.official.source)
                : (root.official.labels || []).length === 0 ? root.t("panel.officialNone").arg(root.official.source)
                : root.official.source + ": " + root.official.labels.join(" · ")
            opacity: (root.official.labels || []).length ? 1 : 0.7
        }

        PlainText {
            width: parent.width
            visible: root.ingredientStatus !== "ok"
            text: root.t(root.ingredientStatus === "stale" ? "panel.ingredientsStale" : "panel.ingredientsMissing")
            color: Commons.Color.warning
            font.pixelSize: Style.font.bodySmall
        }
        Repeater {
            model: root.ingredientStatus === "ok" ? root.hazard.ingredients : []
            delegate: Item {
                required property var modelData
                width: body.width
                height: Math.max(name.implicitHeight, value.implicitHeight)
                PlainText {
                    id: name
                    width: parent.width * 0.55
                    text: modelData.label
                    opacity: 0.8
                    font.pixelSize: Style.font.bodySmall
                }
                PlainText {
                    id: value
                    anchors.right: parent.right
                    width: parent.width * 0.45
                    horizontalAlignment: Text.AlignRight
                    text: modelData.value === null ? root.t("panel.valueMissing")
                        : modelData.time ? root.t("panel.valueAt").arg(modelData.value).arg(modelData.time)
                        : modelData.value
                    opacity: modelData.value === null ? 0.6 : 1
                    font.pixelSize: Style.font.bodySmall
                }
            }
        }
        Repeater {
            model: root.ingredientStatus === "ok" ? root.hazard.sentences || [] : []
            delegate: PlainText {
                required property var modelData
                objectName: "sentence"
                width: body.width
                text: modelData
            }
        }
        PlainText {
            width: parent.width
            visible: root.ingredientStatus === "ok" && root.models.length > 0
            text: root.t("panel.model").arg(root.models.join("; "))
            opacity: 0.6
            font.pixelSize: Style.font.caption
        }
        PlainText {
            objectName: "ageStamp"
            width: parent.width
            text: root.ageText
            opacity: 0.6
            font.pixelSize: Style.font.caption
        }
    }
}
