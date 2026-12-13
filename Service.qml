import QtQuick
import Quickshell
import Quickshell.Io
import "UiSafe.js" as Safe

// Runs the one shared Python worker and keeps its latest snapshot.
// The shell never touches the network itself.
Item {
    id: root
    property var settings: null
    // Test harnesses point this at a private directory.
    property string stateDirectory: ""
    // Tests set this to stop the worker from starting at all.
    property bool workerEnabled: true
    readonly property string helper: decodeURIComponent(String(Qt.resolvedUrl("worker/sentry.py"))
        .replace(/^file:\/\/(localhost)?/, ""))
    readonly property bool demo: settings !== null && settings.demoMode === true
    // Settings are validated here; anything unexpected falls back to the default.
    readonly property string units: settings !== null && settings.units === "metric" ? "metric" : "us"
    readonly property bool notifyWarnings: !(settings !== null && settings.notifyWarnings === false)
    readonly property bool notifyWatches: !(settings !== null && settings.notifyWatches === false)
    readonly property var command: ["python3", "-B", root.helper]
        .concat(root.demo ? ["demo", "--follow"] : ["worker"])
        .concat(["--units", root.units])
        .concat(!root.demo && !root.notifyWarnings ? ["--no-notify-warnings"] : [])
        .concat(!root.demo && !root.notifyWatches ? ["--no-notify-watches"] : [])
        .concat(root.stateDirectory ? ["--state-dir", root.stateDirectory] : [])

    property var received: ({schema: 2, state: "loading", locations: [], pill: {kind: "loading"}})
    readonly property var snapshot: Safe.currentAlerts(received, now)
    property double now: Date.now() / 1000
    property int crashCount: 0
    readonly property int retryDelay: crashCount >= 3 ? 600000 : Math.max(1, crashCount * 5) * 1000
    property bool shuttingDown: false
    property string runningCommand: ""
    // The worker emits at least every 5 minutes. Silence for 15 means it has stalled,
    // and nothing it said earlier can be trusted as current.
    readonly property bool stalled: Safe.number(snapshot.generatedAt) && now - snapshot.generatedAt > 900
    readonly property var pill: snapshot.state === "error" ? {kind: "error"}
        : stalled ? {kind: "nodata"} : (snapshot.pill || {kind: "loading"})

    function apply(line) {
        if (line.length > 2000000) return false
        try {
            var value = JSON.parse(line)
            if (!Safe.validSnapshot(value)) return false
            root.received = value
            if (worker.running) watchdog.restart()
            if (!value.refreshing) root.crashCount = 0
            return true
        } catch (e) {
            return false
        }
    }

    property bool intentionalRestart: false
    function restart() {
        if (root.shuttingDown || !root.workerEnabled) return
        root.runningCommand = JSON.stringify(root.command)
        root.crashCount = 0
        // Never carry one mode's data (demo or live) into the other.
        root.received = {schema: 2, state: "loading", locations: [], pill: {kind: "loading"}}
        if (worker.running) {
            root.intentionalRestart = true
            worker.running = false
        } else {
            restartTimer.restart()
        }
    }
    onCommandChanged: if (JSON.stringify(root.command) !== root.runningCommand) settleTimer.restart()
    onWorkerEnabledChanged: {
        if (workerEnabled) {
            restart()
        } else {
            restartTimer.stop()
            if (worker.running) {
                root.intentionalRestart = true
                worker.running = false
            }
        }
    }
    Component.onCompleted: restart()
    Component.onDestruction: { root.shuttingDown = true; worker.running = false }

    Timer { interval: 30000; repeat: true; running: true; onTriggered: root.now = Date.now() / 1000 }
    // Settings can rebind several times while the bar rebuilds.
    Timer { id: settleTimer; interval: 200; onTriggered: root.restart() }
    function handleWorkerFailure() {
        root.crashCount++
        if (root.crashCount >= 3) root.received = {schema: 2, state: "error", locations: [], pill: {kind: "error"}}
        restartTimer.restart()
    }
    // Also covers a worker which never emitted its first valid snapshot.
    Timer {
        id: watchdog
        objectName: "workerWatchdog"
        interval: 900000
        onTriggered: {
            if (!root.workerEnabled || !worker.running || root.shuttingDown || root.intentionalRestart) return
            root.received = {schema: 2, state: "error", locations: [], pill: {kind: "error"}}
            worker.signal(9)  // a stuck worker may never handle SIGTERM; onExited schedules recovery
        }
    }
    Timer {
        id: restartTimer
        objectName: "workerRetryTimer"
        interval: root.retryDelay
        onTriggered: if (!root.shuttingDown && root.workerEnabled && !worker.running) worker.running = true
    }
    Process {
        id: worker
        command: root.command
        running: false
        onStarted: watchdog.restart()
        stdout: SplitParser { splitMarker: "\n"; onRead: function(line) { root.apply(line) } }
        stderr: null
        onExited: function(code, status) {
            watchdog.stop()
            if (root.shuttingDown) return
            if (root.intentionalRestart) {
                root.intentionalRestart = false
                if (root.workerEnabled) restartTimer.restart()
                return
            }
            if (root.workerEnabled) root.handleWorkerFailure()
        }
    }
    IpcHandler {
        target: "shaggyrs6.weather-sentry.service"
        function status(): string {
            return JSON.stringify({state: root.snapshot.state, demo: root.demo, units: root.units,
                notifyWarnings: root.notifyWarnings, notifyWatches: root.notifyWatches, workerRunning: worker.running,
                stalled: root.stalled, crashCount: root.crashCount, pill: root.pill,
                locations: (root.snapshot.locations || []).map(function(l) {
                    return {id: l.id, alerts: l.alerts.status, ingredients: l.ingredients.status}
                })})
        }
    }
}
