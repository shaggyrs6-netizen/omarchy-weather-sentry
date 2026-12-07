import QtQuick
import Quickshell.Io
import qs.Commons
import qs.Commons as Commons
import qs.Ui

Column {
    id: root
    required property var strings
    required property string helperPath
    property string stateDirectory: ""
    required property int slot
    property string expectedSlotId: ""
    property alias input: query
    readonly property bool busy: task.running
    property bool saving: false
    property string statusKey: ""
    property var matches: []
    spacing: Style.space(6)

    function reset() {
        query.clear()
        matches = []
        statusKey = ""
    }

    function run(args) {
        task.command = ["python3", "-B", helperPath, "locations"].concat(args)
            .concat(stateDirectory ? ["--state-dir", stateDirectory] : [])
        output.line = ""
        task.running = true
    }

    function search() {
        if (busy || query.text.trim().length < 2) return
        matches = []
        statusKey = "location.searching"
        saving = false
        run(["search", "--query=" + query.text.trim()])
    }

    function choose(matchId) {
        if (busy) return
        saving = true
        statusKey = "location.saving"
        run(["pick", "--slot", String(slot), "--match=" + matchId, "--expect-slot=" + expectedSlotId])
    }

    PlainText {
        width: parent.width
        text: root.strings.t("location.pointNote")
        font.pixelSize: Style.font.caption
    }

    Row {
        width: parent.width
        spacing: Style.space(6)
        TextField {
            id: query
            objectName: "locationQuery"
            width: parent.width - searchButton.width - parent.spacing
            height: searchButton.height
            foreground: Commons.Color.popups.text
            placeholderText: root.strings.t("location.placeholder")
            Accessible.name: root.strings.t("location.placeholder")
            maximumLength: 80
            readOnly: root.busy
            onAccepted: root.search()
            onTextEdited: {
                root.matches = []
                root.statusKey = ""
            }
        }
        Button {
            id: searchButton
            objectName: "locationSearch"
            text: root.strings.t("location.search")
            foreground: Commons.Color.popups.text
            bordered: true
            focusable: true
            enabled: !root.busy && query.text.trim().length >= 2
            onClicked: root.search()
        }
    }

    PlainText {
        objectName: "locationStatus"
        width: parent.width
        visible: root.statusKey !== ""
        text: root.statusKey ? root.strings.t(root.statusKey) : ""
        color: root.statusKey === "location.failed" ? Commons.Color.urgent : Commons.Color.popups.text
    }

    Repeater {
        model: root.matches
        Button {
            required property var modelData
            objectName: "locationMatch"
            width: root.width
            text: modelData.zip ? root.strings.t("location.zip").arg(modelData.zip)
                : root.strings.t("location.city").arg(modelData.name).arg(modelData.state)
            foreground: Commons.Color.popups.text
            bordered: true
            focusable: true
            leftAlign: true
            enabled: !root.busy
            onClicked: root.choose(modelData.id)
        }
    }

    Process {
        id: task
        stdout: SplitParser {
            id: output
            property string line: ""
            onRead: function(data) { line = data }
        }
        stderr: null
        onExited: function(code, exitStatus) {
            if (code !== 0) {
                root.statusKey = "location.failed"
                return
            }
            if (root.saving) {
                root.matches = []
                root.statusKey = "location.saved"
                return
            }
            try {
                root.matches = JSON.parse(output.line).matches
                root.statusKey = root.matches.length ? "location.choose" : "location.noMatches"
            } catch (error) {
                root.statusKey = "location.failed"
            }
        }
    }
}
