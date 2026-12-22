import QtQuick
import Quickshell
import Quickshell.Io
import qs.Commons
import qs.Commons as Commons
import qs.Ui

// Exists only for an expanded radar in an open panel. One short-lived helper
// per refresh, with no interaction with the weather worker or its request queue.
Column {
    id: radar
    objectName: "radarView"
    required property var place
    required property var strings
    required property double now
    property string stateDirectory: ""
    signal launched()
    property bool metric: false
    property int minutes: 30
    property int miles: 140
    property int index: 0
    property bool playing: false
    property bool followLatest: true
    property bool omastorm: false
    property bool launchFailed: false
    property var result: ({})
    readonly property var frames: result.frames || []
    readonly property var latest: frames.length ? frames[frames.length - 1] : null
    readonly property bool stale: !!latest && now - latest.stamp > 900
    readonly property var frame: stale ? null : frames[index] || null
    readonly property string key: place ? [place.id, place.lat, place.lon, miles, minutes].join("/") : ""
    readonly property string helper: decodeURIComponent(String(Qt.resolvedUrl("worker/radar.py")).replace(/^file:\/\/(localhost)?/, ""))
    readonly property bool broken: base.status === Image.Error || sweep.status === Image.Error
    spacing: Style.space(6)
    function t(key) { return strings.t(key) }
    function seek(value) {
        playing = false
        followLatest = value >= frames.length - 1
        index = Math.max(0, Math.min(value, frames.length - 1))
    }
    function refresh() {
        if (!place || task.running) return
        task.request = key
        task.complete = false
        task.command = ["python3", "-B", helper, "--place", place.id,
                        "--minutes", String(minutes), "--miles", String(miles)]
            .concat(stateDirectory ? ["--state-dir", stateDirectory] : [])
        task.running = true
    }
    function receive(line) {
        if (task.request !== key || !place) return
        var data
        try { data = JSON.parse(line) } catch (e) { return }
        if (data.frames && (data.lat !== place.lat || data.lon !== place.lon)) return
        omastorm = !!data.omastorm
        task.complete = !data.loading
        if (data.loading && latest && !stale) return
        var previous = frame ? frame.stamp : 0
        result = data
        var pos = frames.findIndex(f => f.stamp === previous)
        index = !playing && !followLatest && pos >= 0 ? pos : Math.max(0, frames.length - 1)
    }

    onKeyChanged: {
        playing = false
        followLatest = true
        if (task.running) task.running = false
        result = ({})
        index = 0
        delay.restart()
    }
    Component.onCompleted: delay.restart()
    Component.onDestruction: task.running = false
    Timer { id: delay; interval: 250; onTriggered: radar.refresh() }
    Timer { interval: 120000; running: true; repeat: true; onTriggered: radar.refresh() }
    Timer {
        interval: radar.index === radar.frames.length - 1 ? 1400 : 650
        running: radar.playing && !radar.stale && radar.frames.length > 1 && !radar.broken
        repeat: true
        onTriggered: radar.index = (radar.index + 1) % radar.frames.length
    }
    Process {
        id: task
        property string request: ""
        property bool complete: false
        stdout: SplitParser { onRead: line => radar.receive(line) }
        onExited: {
            if (request !== radar.key) delay.restart()
            else if (!complete) radar.result = {error: "unavailable"}
        }
    }
    Process {
        id: launcher
        command: ["omarchy", "shell", "shell", "summon", "com.omastorm.radar", "{}"]
        property string reply: ""
        stdout: SplitParser { onRead: data => launcher.reply = data.trim() }
        onExited: code => {
            radar.launchFailed = code !== 0 || reply !== "ok"
            if (!radar.launchFailed) radar.launched()
        }
    }
    component Control: Button {
        foreground: Commons.Color.popups.text
        focusable: true
        bordered: true
        Accessible.name: tooltipText || text
        opacity: enabled ? 1 : 0.5
    }
    component Note: PlainText {
        width: radar.width
        font.pixelSize: Style.font.bodySmall
    }
    Row {
        width: parent.width
        spacing: Style.space(5)
        PlainText {
            anchors.verticalCenter: parent.verticalCenter
            width: parent.width - zoom.width - parent.spacing
            font.bold: true
            text: radar.place ? radar.t(radar.metric ? "radar.widthKm" : "radar.width")
                .arg(radar.place.name).arg(radar.metric ? Math.round(radar.miles * 1.609344) : radar.miles) : ""
        }
        Row {
            id: zoom
            spacing: Style.space(4)
            Control {
                objectName: "radarOut"
                text: "−"
                width: Style.space(38)
                tooltipText: radar.t("radar.out")
                enabled: radar.miles < 280
                onClicked: radar.miles *= 2
            }
            Control {
                objectName: "radarIn"
                text: "+"
                width: Style.space(38)
                tooltipText: radar.t("radar.in")
                enabled: radar.miles > 70
                onClicked: radar.miles /= 2
            }
        }
    }
    Rectangle {
        id: mapArea
        objectName: "radarMap"
        width: parent.width
        height: Math.round(width * 4 / 7)
        color: Qt.alpha(Commons.Color.popups.text, 0.06)
        clip: true
        Image {
            id: base
            anchors.fill: parent
            source: radar.frame ? radar.result.base : ""
            visible: !radar.broken && !!radar.frame
            asynchronous: true
        }
        Rectangle {
            anchors.fill: parent
            visible: base.visible
            color: "#031b15"
            opacity: 0.42
        }
        Image {
            id: sweep
            objectName: "radarSweep"
            anchors.fill: parent
            source: radar.frame ? radar.frame.src : ""
            opacity: 0.95
            asynchronous: true
            retainWhileLoading: true
            visible: base.status === Image.Ready && !!radar.frame
        }
        FontMetrics {
            id: townFont
            font.family: Style.font.family
            font.pixelSize: Style.font.body
        }
        Repeater {
            model: {
                if (!radar.frame || radar.broken || base.status !== Image.Ready || !radar.result.pin) return []
                var w = mapArea.width, h = mapArea.height
                var wide = w >= Style.space(600)
                var out = []
                var occupied = [{x: radar.result.pin[0]*w, y: radar.result.pin[1]*h, half: Style.space(8), pin: true}]
                for (var town of (radar.result.towns || [])) {
                    var x = town.x*w, y = town.y*h
                    var half = townFont.advanceWidth(town.name)/2
                    if (x < half+6 || x > w-half-6 || y < 14 || y > h-14) continue
                    if (occupied.some(p => Math.abs(x-p.x) < half+p.half+Style.space(p.pin ? 5 : 19)
                            && Math.abs(y-p.y) < townFont.height+Style.space(p.pin ? 7 : 20))) continue
                    occupied.push({x: x, y: y, half: half})
                    out.push(town)
                    if (out.length >= (wide ? 9 : 5)) break
                }
                return out
            }
            delegate: PlainText {
                required property var modelData
                objectName: "radarTown"
                text: modelData.name
                font: townFont.font
                x: Math.round(modelData.x * mapArea.width - width/2)
                y: Math.round(modelData.y * mapArea.height - height/2)
                color: "#f3f6f8"
                style: Text.Outline
                styleColor: "#101923"
            }
        }
        Rectangle {
            visible: base.status === Image.Ready && !radar.broken && !!radar.frame
            x: parent.width * (radar.result.pin || [0,0])[0] - width/2
            y: parent.height * (radar.result.pin || [0,0])[1] - height/2
            width: Style.space(15); height: width; radius: width/2
            color: "white"
            border.color: "#10182a"
            border.width: 2
            Rectangle {
                anchors.centerIn: parent
                width: parent.width/2; height: width; radius: width/2
                color: "#2055ce"
            }
        }
        Column {
            width: parent.width - Style.space(28)
            anchors.centerIn: parent
            spacing: Style.space(10)
            visible: !radar.frame || radar.broken || base.status !== Image.Ready
            Note {
                width: parent.width
                objectName: "radarStatus"
                horizontalAlignment: Text.AlignHCenter
                text: radar.t("radar." + (radar.stale ? "stale" : radar.broken ? "unavailable" : radar.result.error || "loading"))
            }
            Control {
                visible: !task.running && (!!radar.result.error || radar.stale || radar.broken)
                anchors.horizontalCenter: parent.horizontalCenter
                text: radar.t("radar.retry")
                onClicked: { radar.result = ({}); radar.refresh() }
            }
        }
    }
    Note {
        visible: !!radar.frame && !radar.broken
        objectName: "radarTime"
        text: radar.frame && radar.latest ? radar.t("radar.time").arg(Qt.formatDateTime(new Date(radar.frame.stamp*1000), "h:mm AP t"))
            .arg(Math.max(0, Math.floor((radar.now - radar.latest.stamp)/60))) : ""
    }
    Note {
        visible: text !== ""
        color: Commons.Color.warning
        text: !radar.frame ? "" : radar.result.offline ? radar.t("radar.offline")
            : radar.result.partial ? radar.t("radar.partial") : ""
    }
    Row {
        visible: !!radar.frame && !radar.broken
        width: parent.width
        spacing: Style.space(6)
        Control {
            id: play
            objectName: "radarPlay"
            text: radar.t(radar.playing ? "radar.pause" : "radar.play")
            width: Style.space(70)
            enabled: radar.frames.length > 1
            onClicked: {
                radar.followLatest = false
                radar.playing = !radar.playing
            }
        }
        PanelSlider {
            objectName: "radarSlider"
            anchors.verticalCenter: parent.verticalCenter
            width: parent.width - play.width - end.width - 2 * parent.spacing
            integer: true
            step: 1
            maximum: Math.max(1, radar.frames.length - 1)
            enabled: radar.frames.length > 1
            tickCount: radar.frames.length
            value: radar.index
            activeFocusOnTab: true
            Keys.onLeftPressed: radar.seek(radar.index - 1)
            Keys.onRightPressed: radar.seek(radar.index + 1)
            onMoved: function(v) { radar.seek(Math.round(v)) }
            Rectangle {
                anchors.fill: parent
                visible: parent.activeFocus
                color: "transparent"
                border.color: Commons.Color.accent
            }
        }
        Control {
            id: end
            text: radar.t("radar.latest")
            onClicked: radar.seek(radar.frames.length - 1)
        }
    }
    ButtonGroup {
        objectName: "radarMinutes"
        foreground: Commons.Color.popups.text
        options: [30, 60, 120].map(m => ({value: String(m), label: radar.t("radar.duration").arg(m)}))
        value: String(radar.minutes)
        onChanged: v => radar.minutes = Number(v)
    }
    Note {
        text: radar.t("radar.source") + (radar.frame ? "\n" + radar.t("radar.gaps") : "")
        font.pixelSize: Style.font.caption
        opacity: 0.8
    }
    Control {
        visible: radar.omastorm
        objectName: "openOmastorm"
        enabled: !launcher.running
        text: radar.t("radar.oma")
        onClicked: { launcher.reply = ""; launcher.running = true }
    }
    Note { visible: radar.launchFailed; text: radar.t("radar.failed"); color: Commons.Color.warning }
}
