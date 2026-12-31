import QtQuick
import QtTest
import Quickshell
import qs.Commons as Commons
import "Sentry" as Sentry

// Isolated Qt test: the real Service, BarWidget and SentryPanel fed the 6 December
// replay snapshot. No worker runs and nothing touches the network or home state.
ShellRoot {
    Sentry.Service { id: svc; workerEnabled: false }
    QtObject {
        id: mockBar
        property var shell: QtObject {
            function serviceFor(name) { return svc }
            function updateEntryInline(name, settings) {
                if (name !== widget.moduleName) return false
                widget.settings = settings
                return true
            }
        }
        property bool indicatorItemsRevealed: true
        property bool foregroundAnimationEnabled: true
        property string position: "top"
        property bool vertical: false
        property int barSize: 32
        property string fontFamily: Commons.Style.font.family
        property color barForeground: Commons.Color.foreground
        property color urgent: Commons.Color.urgent
        property var activePopout: null
        function requestPopout(owner) { activePopout = owner }
        function releasePopout(owner) { activePopout = null }
        function hideTooltip(owner) {}
        function showTooltip(owner, text) {}
    }
    FloatingWindow {
        id: barWin
        visible: true
        implicitWidth: 420; implicitHeight: 48
        title: "Omarchy Weather Sentry bar test"
        color: Commons.Color.background
        Rectangle { id: barStrip; width: widget.width + 20; height: 48; color: Commons.Color.background
            Sentry.BarWidget { id: widget; x: 10; y: 8; bar: mockBar; settings: ({demoMode: false}) }
        }
    }
    FloatingWindow {
        id: panelWin
        visible: true
        implicitWidth: 460; implicitHeight: Math.min(4000, panel.implicitHeight + 40)
        title: "Omarchy Weather Sentry panel test"
        color: Commons.Color.popups.background
        Rectangle { id: panelBg; width: 460; height: panel.implicitHeight + 40; color: Commons.Color.popups.background
            Sentry.SentryPanel {
                id: panel
                property bool launchSeen: false
                onRadarLaunched: launchSeen = true
                x: 20; y: 20; width: 420
                viewSettings: widget.settings || ({})
                onPreferenceRequested: changes => widget.saveViewSettings(changes)
                viewMode: widget.viewMode
                onViewRequested: mode => widget.chooseView(mode)
                snapshot: svc.snapshot
                now: svc.now
                stalled: svc.stalled
                helperPath: svc.helper
                stateDirectory: Quickshell.env("WS_TEST_LOCATION_STATE")
            }
        }
    }

    TestCase {
        name: "WeatherSentryPanel"
        when: barWin.visible && panelWin.visible

        readonly property var demo: JSON.parse(Quickshell.env("WS_TEST_DEMO"))
        readonly property string shots: Quickshell.env("WS_TEST_SCREENSHOTS") || ""

        function capture(item, name) {
            if (!shots) return
            var saved = false
            wait(400)   // let colour fades finish
            verify(item.grabToImage(function(image) { saved = image.saveToFile(shots + "/" + name + ".png") }))
            tryVerify(function() { return saved }, 3000)
        }
        function load(snap) {
            svc.now = snap.generatedAt + 30
            verify(svc.apply(JSON.stringify(snap)))
        }
        function clone(v) { return JSON.parse(JSON.stringify(v)) }
        function texts(parent, name) {
            var out = []
            function walk(item) {
                if (!item) return
                if (item.objectName === name && item.visible) out.push(item.text)
                var kids = item.children || []
                for (var i = 0; i < kids.length; i++) walk(kids[i])
            }
            walk(parent)
            return out
        }
        function sceneY(item) { return item.mapToItem(null, 0, 0).y }

        function step1_alert_pill_and_panel() {
            compare(widget.viewMode, "glance")
            widget.settings = {demoMode: false, viewMode: "geek"}
            load(demo)
            var label = findChild(widget, "pillLabel")
            compare(label.text, "Flash Flood Warning · Mount Juliet")
            compare(String(label.color), String(Commons.Color.urgent))
            compare(label.textFormat, Text.PlainText)
            capture(barStrip, "bar-warning")

            mouseClick(widget, widget.width / 2, widget.height / 2, Qt.LeftButton)
            verify(widget.opened)
            mouseClick(widget, widget.width / 2, widget.height / 2, Qt.LeftButton)
            verify(!widget.opened)

            // Alerts first, verbatim, in NWS order.
            var events = texts(panel, "alertEvent")
            compare(events, ["Flash Flood Warning", "Flood Watch"])
            var headlines = texts(panel, "alertHeadline")
            compare(headlines[0], demo.locations[0].alerts.data.alerts[0].headline)
            var alertsY = sceneY(findChild(panel, "alertsSection"))
            verify(alertsY < sceneY(findChild(panel, "outlookSection")))
            verify(alertsY < sceneY(findChild(panel, "hazard_tornado")))
            verify(findChild(panel, "demoBanner").visible)

            // Outlooks verbatim; missing days say so.
            compare(findChild(panel, "outlookDay1").text, "Slight Risk")
            compare(findChild(panel, "outlookDay2").text, "Not available")
            compare(findChild(panel, "outlookWpc").text, "SLGT")

            // Hazard cards: official line, sentences from the rule table, age stamp.
            var tornado = findChild(panel, "hazard_tornado")
            compare(findChild(tornado, "officialLine").text,
                    "SPC day 1 outlook: 2% Tornado Risk · Tornado Conditional Intensity Group 1 Risk")
            compare(texts(tornado, "sentence"), demo.locations[0].ingredients.hazards[0].sentences)
            verify(texts(tornado, "sentence").length > 0)
            verify(/^Updated /.test(findChild(tornado, "ageStamp").text))
            compare(texts(panel, "timelineMark").length, demo.locations[0].ingredients.timeline.marks.length)
            compare(findChild(panel, "outlookLegend").text, "Shaded: SPC day 1 outlook valid 10:30 AM to 6 AM")
            verify(findChild(panel, "disclaimer").text.indexOf("NOAA Weather Radio") >= 0)
            capture(panelBg, "panel-mount-juliet")

            // Full alert text on request.
            var toggle = findChild(panel, "alertToggle")
            verify(!findChild(panel, "alertDescription").visible)
            mouseClick(toggle)
            verify(findChild(panel, "alertDescription").visible)
            compare(findChild(panel, "alertDescription").text, demo.locations[0].alerts.data.alerts[0].description)
            mouseClick(toggle)
        }

        function step2_other_location_shows_missing_layers() {
            load(demo)
            panel.selectedId = "nashville"
            var status = findChild(panel, "alertsStatus")
            verify(status.visible)
            compare(status.text, "NWS alerts are not available for Nashville. Check weather.gov or local media.")
            compare(texts(panel, "alertEvent"), [])
            compare(texts(findChild(panel, "hazard_tornado"), "sentence"), [])
            compare(findChild(panel, "outlookDay1").text, "Slight Risk")
            capture(panelBg, "panel-nashville-missing-data")
            panel.selectedId = ""
        }

        function step3_pill_states() {
            var label = findChild(widget, "pillLabel")
            var s = clone(demo)
            s.pill = {kind: "outlook", level: "outlook", text: "Enhanced Risk", locationId: "knoxville", locationName: "Knoxville"}
            load(s)
            compare(label.text, "Enhanced Risk · Knoxville")
            compare(String(label.color), String(Commons.Color.foreground))
            capture(barStrip, "bar-outlook")

            s.pill = {kind: "alert", level: "watch", text: "Tornado Watch", locationId: "home", locationName: "Mount Juliet"}
            load(s)
            compare(String(label.color), String(Commons.Color.warning))
            capture(barStrip, "bar-watch")

            s.pill = {kind: "quiet", outlookMissing: false}
            load(s)
            verify(!label.visible)
            capture(barStrip, "bar-quiet")

            s.pill = {kind: "nodata", locationId: "nashville", locationName: "Nashville"}
            load(s)
            compare(label.text, "No alert data")
            compare(String(label.color), String(Commons.Color.warning))
            capture(barStrip, "bar-nodata")
        }

        function step4_stalled_worker_never_reads_as_current() {
            var live = clone(demo)
            delete live.demo
            live.locations = [live.locations[0]]
            live.locations[0].alerts.data.alerts[0].validUntil = live.generatedAt + 60
            live.locations[0].alerts.data.alerts[1].validUntil = live.generatedAt + 7200
            load(live)
            svc.now = live.generatedAt + 61
            compare(svc.pill.text, "Flood Watch")
            compare(texts(panel, "alertEvent"), ["Flood Watch"])
            svc.now = live.generatedAt + 541
            compare(svc.pill.kind, "nodata")
            compare(texts(panel, "alertEvent"), [])
            compare(svc.snapshot.locations[0].alerts.status, "stale")
            load(demo)
            svc.now = demo.generatedAt + 901
            compare(svc.pill.kind, "nodata")
            compare(findChild(widget, "pillLabel").text, "No alert data")
        }

        function step5_markup_is_never_rendered() {
            var s = clone(demo)
            var evil = "<img src='https://example.invalid/t.png'><b>Tornado Warning</b>"
            s.locations[0].alerts.data.alerts[0].headline = evil
            s.locations[0].alerts.data.alerts[0].event = evil
            s.pill = {kind: "alert", level: "warning", text: evil, locationId: "home", locationName: "<i>Home</i>"}
            load(s)
            var label = findChild(widget, "pillLabel")
            verify(label.text.indexOf("<") < 0)
            verify(widget.tooltip.indexOf("<") < 0)
            var headline = findChild(panel, "alertHeadline")
            compare(headline.text, evil)                 // shown literally, word for word
            compare(headline.textFormat, Text.PlainText)
            compare(findChild(panel, "alertEvent").textFormat, Text.PlainText)
            // Unrecognised event type: no warning colour from markup tricks.
            compare(String(findChild(panel, "alertEvent").color), String(Commons.Color.popups.text))
        }

        function step6_configure_and_bad_input() {
            load({schema: 2, state: "configure", generatedAt: demo.generatedAt, locations: [],
                  pill: {kind: "configure"}, disclaimer: demo.disclaimer, notify: []})
            compare(findChild(widget, "pillLabel").text, "Set a location")
            verify(findChild(panel, "configureHelp").visible)
            capture(panelBg, "panel-configure")
            verify(!svc.apply("not json"))
            verify(!svc.apply(JSON.stringify({schema: 1, state: "ok"})))
            verify(!svc.apply(JSON.stringify({schema: 2, state: "ok", generatedAt: 1, pill: {kind: "quiet"},
                                              locations: [{}, {}, {}, {}]})))
            compare(svc.snapshot.state, "configure")         // bad lines change nothing

        }

        function step7_settings_reach_the_worker() {
            compare(svc.units, "us")
            verify(svc.command.indexOf("--no-notify-warnings") < 0 && svc.command.indexOf("--no-notify-watches") < 0)
            svc.settings = {units: "metric", notifyWarnings: true, notifyWatches: false}
            compare(svc.command.slice(-3).join(" "), "--units metric --no-notify-watches")
            svc.settings = {units: "<b>imperial</b>", notifyWarnings: "no"}   // junk falls back to defaults
            compare(svc.units, "us")
            verify(svc.notifyWarnings)
            svc.settings = {demoMode: true, notifyWarnings: false}
            verify(svc.command.indexOf("demo") >= 0)
            verify(svc.command.indexOf("--no-notify-warnings") < 0)      // demo never notifies anyway
            svc.settings = null
        }

        function step8_search_and_save_location() {
            var query = findChild(panel, "locationQuery")
            query.text = "Springfield, IL"
            query.forceActiveFocus()
            keyClick(Qt.Key_Return)
            tryVerify(function() { return !!findChild(panel, "locationMatch") }, 5000)
            var match = findChild(panel, "locationMatch")
            compare(match.text, "Springfield, IL")
            mouseClick(match, match.width / 2, match.height / 2)
            var status = findChild(panel, "locationStatus")
            tryVerify(function() { return status.text.indexOf("Location saved") === 0 }, 5000)
            query.text = "08540"
            findChild(panel, "locationSearch").clicked()
            tryVerify(function() {
                var item = findChild(panel, "locationMatch")
                return item && item.text === "ZIP 08540"
            }, 5000)
            capture(panelBg, "panel-location-zip")
        }

        function step9_winter_outlook_and_card() {
            var winter = JSON.parse(Quickshell.env("WS_TEST_WINTER"))
            load(winter)
            panel.selectedId = ""
            compare(findChild(panel, "outlookWssi1").text, "MODERATE")
            compare(findChild(panel, "outlookWssi2").text, "Not available")
            var card = findChild(panel, "hazard_winter")
            verify(card !== null)
            compare(findChild(card, "officialLine").text, "WPC Winter Storm Severity Index, day 1: MODERATE")
            compare(texts(card, "sentence"), ["Freezing rain in the model at 6 PM. (HRRR 16Z run, 8 Dec)"])
            // No NWS alerts in this replay: the pill must not look quiet.
            compare(findChild(widget, "pillLabel").text, "No alert data")
            // With alerts current and no SPC risk, today's winter severity leads the pill.
            var w = clone(winter)
            w.pill = {kind: "outlook", level: "outlook", source: "wssi", text: "MODERATE",
                      locationId: "home", locationName: "North Cascades, WA"}
            load(w)
            compare(findChild(widget, "pillLabel").text, "Winter: MODERATE")
            compare(findChild(widget, "pillGlyph").text, "\u{F0717}")
            compare(String(findChild(widget, "pillLabel").color), String(Commons.Color.foreground))
            verify(widget.tooltip.indexOf("WPC winter severity today: MODERATE for North Cascades, WA") === 0)
            capture(barStrip, "bar-winter")
            load(winter)
            compare(findChild(panel, "wssiAge").text, "WPC winter severity: Updated 10 minutes ago")
            compare(findChild(panel, "outlookAge").text, "SPC: Never updated")
            // Timeline labels on the same row never overlap (four peaks between 2 and 6 PM here).
            var marks = []
            function collect(item) {
                if (!item) return
                if (item.objectName === "timelineMark" && item.visible) marks.push(item)
                var kids = item.children || []
                for (var i = 0; i < kids.length; i++) collect(kids[i])
            }
            collect(panel)
            compare(marks.length, 3)
            for (var a = 0; a < marks.length; a++)
                for (var b = a + 1; b < marks.length; b++)
                    if (marks[a].y === marks[b].y)
                        verify(marks[a].x + marks[a].implicitWidth <= marks[b].x
                               || marks[b].x + marks[b].implicitWidth <= marks[a].x,
                               marks[a].text + " overlaps " + marks[b].text)
            capture(panelBg, "panel-winter")
            // Heat and cold: NWS HeatRisk (experimental) is its official line. Missing here.
            var hc = findChild(panel, "hazard_heatcold")
            verify(hc !== null)
            compare(findChild(hc, "officialLine").text, "NWS HeatRisk (experimental), today: not available")
            compare(findChild(panel, "outlookHeatRisk").text, "Not available")
            // With a HeatRisk week: today's level, and the week's highest when it is higher.
            var h = clone(winter)
            var days = []
            var names = ["Little to no risk", "Minor", "Moderate"]
            var cats = [0, 1, 2, 1, 0, 0, 0]
            var labels = ["Tue 8 Dec", "Wed 9 Dec", "Thu 10 Dec", "Fri 11 Dec", "Sat 12 Dec", "Sun 13 Dec", "Mon 14 Dec"]
            for (var d = 0; d < 7; d++)
                days.push({day: d + 1, valid: "", dateLabel: labels[d], category: cats[d],
                           label: cats[d] + " " + names[cats[d]]})
            h.locations[0].heatrisk = {status: "ok", fetchedAt: h.generatedAt - 120, data: {days: days}}
            for (var c = 0; c < h.locations[0].ingredients.hazards.length; c++)
                if (h.locations[0].ingredients.hazards[c].id === "heatcold")
                    h.locations[0].ingredients.hazards[c].official =
                        {source: "NWS HeatRisk (experimental), today", status: "ok", labels: ["0 Little to no risk"]}
            load(h)
            compare(findChild(panel, "outlookHeatRisk").text, "0 Little to no risk today; 2 Moderate on Thu 10 Dec")
            compare(findChild(findChild(panel, "hazard_heatcold"), "officialLine").text,
                    "NWS HeatRisk (experimental), today: 0 Little to no risk")
            compare(findChild(panel, "heatRiskAge").text, "NWS HeatRisk: Updated 2 minutes ago")
            load(winter)
            // The storm replay has no WSSI data: every winter row says so.
            load(demo)
            compare(findChild(panel, "outlookWssi1").text, "Not available")
        }

        // One driver so a failed check (which throws) stops the run before PASS prints.
        function step10_worker_recovers_after_repeated_failures() {
            svc.stateDirectory = Quickshell.env("WS_TEST_LOCATION_STATE") + "-recovery"
            wait(250)  // let the command change settle before enabling the worker
            svc.workerEnabled = true
            try {
                var retry = findChild(svc, "workerRetryTimer")
                svc.handleWorkerFailure()
                compare(retry.interval, 5000)
                svc.handleWorkerFailure()
                compare(retry.interval, 10000)
                for (var i = 0; i < 4; i++) svc.handleWorkerFailure()
                compare(svc.pill.kind, "error")
                compare(retry.interval, 600000)
                verify(retry.running)
                retry.stop()
                retry.triggered()  // simulate expiry of the ten-minute timer
                tryCompare(svc, "crashCount", 0, 5000)
                compare(svc.pill.kind, "configure")
                compare(retry.interval, 1000)
                var watchdog = findChild(svc, "workerWatchdog")
                verify(watchdog.running)
                compare(watchdog.interval, 900000)
                watchdog.triggered()
                tryCompare(svc, "crashCount", 1, 3000)
                compare(svc.pill.kind, "error")
                verify(retry.running)
                retry.stop()
                retry.triggered()
                tryCompare(svc, "crashCount", 0, 5000)
                compare(svc.pill.kind, "configure")
            } finally {
                svc.workerEnabled = false
            }
        }

        function step11_views() {
            load(demo)
            widget.settings = {viewMode: "geek", units: "metric", notifyWatches: false}
            var command = JSON.stringify(svc.command)
            var picker = findChild(panel, "viewPicker")
            var alerts = texts(panel, "alertEvent")
            picker.forceActiveFocus()
            keyClick(Qt.Key_Left)
            keyClick(Qt.Key_Return)
            compare(panel.viewMode, "glance")
            compare(widget.settings.notifyWatches, false)
            compare(widget.settings.units, "metric")
            compare(JSON.stringify(svc.command), command)
            compare(texts(panel, "alertEvent"), alerts)
            verify(!findChild(panel, "outlookDay2").visible)
            findChild(panel, "moreOutlooks").clicked()
            verify(findChild(panel, "outlookDay2").visible)
            findChild(panel, "moreOutlooks").clicked()
            compare(texts(panel, "glancePeak").length, demo.locations[0].ingredients.timeline.marks.length)
            compare(findChild(panel, "outlookWpc").text, "Slight (SLGT)")
            verify(findChild(panel, "glanceSource").text.includes("HRRR"))
            capture(panelBg, "glance-storm")
            var full = findChild(panel, "alertToggle")
            full.forceActiveFocus()
            keyClick(Qt.Key_Space)
            verify(findChild(panel, "alertDescription").visible)
            keyClick(Qt.Key_Space)
            for (var hazard of demo.locations[0].ingredients.hazards) {
                var tile = findChild(panel, "tile_" + hazard.id)
                verify(tile.visible)
                mouseClick(tile)
                verify(findChild(panel, "glanceExplanation").text.length > 30)
                findChild(panel, "showReadings").clicked()
                compare(findChild(panel, "glanceCard").hazard.id, hazard.id)
            }
            panel.selectedId = "nashville"
            compare(texts(panel, "glancePeak"), [])
            verify(findChild(panel, "glanceStatus").visible)
            verify(!findChild(panel, "showReadings").visible)
            capture(panelBg, "glance-missing")
            panel.selectedId = ""
            var winter = JSON.parse(Quickshell.env("WS_TEST_WINTER"))
            load(winter)
            findChild(panel, "tile_winter").clicked()
            compare(findChild(panel, "outlookWssi1").text, "MODERATE")
            capture(panelBg, "glance-winter")
            for (var label of ["Very hot", "Very cold"]) {
                var kind = label === "Very hot" ? "heat" : "cold"
                load(JSON.parse(Quickshell.env("WS_TEST_" + kind.toUpperCase())))
                verify(texts(panel, "glancePeak").includes(label))
                findChild(panel, "tile_heatcold").clicked()
                findChild(panel, "showReadings").clicked()
                verify(texts(panel, "sentence").length > 0)
                capture(panelBg, "glance-" + kind)
                picker.changed("geek")
                verify(findChild(panel, "hazard_heatcold").visible)
                picker.changed("glance")
            }
            var old = clone(demo)
            old.locations[0].ingredients.status = "stale"
            old.locations[0].alerts.status = "stale"
            load(old)
            compare(texts(panel, "glancePeak"), [])
            verify(findChild(panel, "glanceStatus").text.includes("out of date"))
            verify(findChild(panel, "alertsStatus").text.includes("out of date"))
            findChild(panel, "tile_tornado").clicked()
            findChild(panel, "showReadings").clicked()
            compare(texts(panel, "sentence"), [])
            picker.changed("geek")
            compare(texts(panel, "sentence"), [])
            load(demo)
            compare(texts(panel, "alertEvent"), alerts)
            verify(findChild(panel, "hazard_tornado").visible)
            // The inactive Glance loader must leave no space in Geek.
            var outlook = findChild(panel, "outlookSection")
            var chart = findChild(panel, "timeline").parent
            tryVerify(function() {
                return chart.y - outlook.y - outlook.height === panel.spacing
            })
        }

        function step12_threats() {
            var sample = clone(demo)
            sample.demo.label = "Synthetic damage tag test · no live alert"
            sample.locations[0].alerts.data.alerts[0].damageThreats =
                [{field: "flashFloodDamageThreat", value: "CATASTROPHIC"}]
            load(sample)
            var picker = findChild(panel, "viewPicker")
            for (var mode of ["geek", "glance"]) {
                picker.changed(mode)
                compare(texts(panel, "damageTag"), ["NWS flash flood damage threat: CATASTROPHIC"])
                compare(texts(panel, "alertEvent"), ["Flash Flood Warning", "Flood Watch"])
                compare(texts(panel, "alertHeadline")[0], demo.locations[0].alerts.data.alerts[0].headline)
                verify(sceneY(findChild(panel, "damageTag")) < sceneY(findChild(panel, "outlookSection")))
            }
            load(demo)
            compare(texts(panel, "damageTag"), [])
            verify(texts(panel, "glancePeak").includes("Low instability with strong wind shear"))
            picker.changed("geek")
        }

        function step13_autoGeek() {
            load(demo)
            widget.settings = {viewMode: "glance", units: "metric", notifyWarnings: false}
            var cmd = JSON.stringify(svc.command)
            var toggle = findChild(panel, "autoGeekToggle")
            var picker = findChild(panel, "viewPicker")
            verify(!panel.automatic && panel.glance)
            mouseClick(toggle)
            verify(panel.automatic && !panel.glance && !panel.warningOverride)
            compare(panel.minimumRank, 2)
            capture(panelBg, "auto-geek-slight")
            var sample = clone(demo)
            var day = sample.locations[0].spc.days[0]
            var names = ["Marginal", "Slight", "Enhanced", "Moderate", "High"]
            for (var i = 0; i < names.length; i++) {
                var choice = findChild(panel, "threshold_" + names[i].toLowerCase())
                mouseClick(choice)
                compare(panel.minimumRank, i + 1)
                for (var j = 4; j >= 0; j--) {
                    day.data.cat.labels = [names[j] + " Risk"]
                    load(sample)
                    compare(panel.glance, j < i)
                }
            }
            compare(widget.settings.autoGeekThreshold, "high")
            // Use the unmodified replay for both threshold and warning screenshots.
            load(demo)
            verify(panel.glance && panel.outlookRank === 2)
            capture(panelBg, "auto-glance-high")
            findChild(panel, "autoWarning").clicked()
            verify(panel.warningHere && !panel.glance)
            capture(panelBg, "auto-geek-warning")
            findChild(panel, "autoWarning").clicked()
            verify(panel.glance)
            day.data.cat.labels = ["General Thunderstorms Risk"]
            load(sample)
            compare(panel.outlookRank, 0)
            day.data.cat.labels = ["High Risk"]
            day.status = "stale"
            load(sample)
            verify(panel.glance && panel.outlookRank === -1)
            findChild(panel, "autoWarning").clicked()
            verify(panel.warningHere && !panel.glance)
            compare(texts(panel, "alertEvent"), ["Flash Flood Warning", "Flood Watch"])
            sample.locations[0].alerts.data.alerts.shift()
            load(sample)
            verify(panel.glance && !panel.warningHere)
            day.status = "ok"
            load(sample)
            verify(!panel.glance)
            panel.selectedId = "nashville"
            verify(panel.glance)
            panel.selectedId = ""
            verify(!panel.glance)
            delete sample.demo
            day.data.cat.valid = new Date((sample.generatedAt - 60) * 1000).toISOString()
            day.data.cat.expires = new Date((sample.generatedAt + 60) * 1000).toISOString()
            load(sample)
            verify(!panel.glance)
            svc.now = sample.generatedAt + 61
            verify(panel.glance && panel.outlookRank === -1)
            load(demo)
            verify(panel.warningHere)
            picker.changed("glance")
            verify(!panel.automatic && panel.glance)
            toggle.clicked()
            verify(panel.automatic && panel.warningHere && panel.minimumRank === 5)
            toggle.clicked()
            verify(!panel.automatic && panel.glance)
            compare(JSON.stringify(svc.command), cmd)
            compare(widget.settings.notifyWarnings, false)
            widget.settings = {viewMode: "geek"}
        }

        function step14_radar() {
            var oldState = panel.stateDirectory
            panel.stateDirectory = Quickshell.env("WS_TEST_LOCATION_STATE") + "/../radar-state"
            widget.settings = {viewMode: "glance", autoGeek: true, autoGeekWarning: true}
            load(demo)
            var loader = findChild(panel, "radarLoader")
            verify(!loader.active)
            verify(!findChild(panel, "radarToggle").visible)
            var live = clone(demo)
            delete live.demo
            live.locations = [live.locations[0]]
            var place = live.locations[0]
            place.name = "Denver"
            place.lat = 39.74
            place.lon = -104.99
            place.alerts.data.alerts[0].validUntil = live.generatedAt + 180
            load(live)
            var cmd = JSON.stringify(svc.command)
            verify(!loader.active)
            findChild(panel, "autoRadarToggle").clicked()
            verify(widget.settings.autoRadar && !loader.active)
            panel.panelOpen = true
            tryVerify(() => !!loader.item && loader.item.frames.length > 1, 4000)
            var radar = loader.item
            tryCompare(findChild(radar, "radarSweep"), "status", Image.Ready)
            verify(sceneY(findChild(panel, "alertsSection")) < sceneY(radar))
            var play = findChild(radar, "radarPlay")
            verify(!radar.playing)
            compare(play.text, "Play")
            compare(radar.index, radar.frames.length - 1)
            var towns = texts(radar, "radarTown")
            verify(towns.length > 0 && towns.length <= 5)
            wait(1600)
            compare(radar.index, radar.frames.length - 1)
            play.clicked()
            tryVerify(() => radar.index !== radar.frames.length - 1, 3000)
            play.clicked()
            verify(!radar.playing)
            findChild(radar, "radarSlider").moved(1)
            compare(radar.index, 1)
            radar.omastorm = true
            findChild(radar, "openOmastorm").clicked()
            tryCompare(panel, "launchSeen", true, 3000)
            radar.omastorm = false
            verify(!findChild(radar, "openOmastorm").visible)
            findChild(panel, "radarExpand").clicked()
            verify(panel.wideRadar)
            var oldTime = svc.now
            svc.now = radar.latest.stamp + 1000
            // A stalled alert worker switches off Auto Geek. A manual radar
            // can instead stay open, but old scans must still be hidden.
            verify(!loader.active || !radar.frame)
            svc.now = oldTime
            tryVerify(() => !!loader.item)
            findChild(panel, "radarToggle").clicked()
            verify(!loader.active && !panel.wideRadar)
            panel.panelOpen = false
            panel.panelOpen = true
            verify(loader.active)
            widget.chooseView("glance")
            verify(!loader.active)
            findChild(panel, "radarToggle").clicked()
            verify(loader.active)
            tryVerify(() => loader.item.frames.length > 1, 4000)
            verify(!loader.item.playing)
            compare(loader.item.index, loader.item.frames.length - 1)
            findChild(loader.item, "radarMinutes").changed("120")
            compare(loader.item.minutes, 120)
            verify(!loader.item.playing)
            findChild(loader.item, "radarIn").clicked()
            compare(loader.item.miles, 70)
            panel.panelOpen = false
            verify(!loader.active)
            compare(JSON.stringify(svc.command), cmd)
            panel.stateDirectory = oldState
            widget.settings = {viewMode: "geek"}
            load(demo)
        }

        function step15_outage() {
            var s = clone(demo)
            delete s.demo
            s.locations = [s.locations[0]]
            var l = s.locations[0]
            l.alerts.issue = {kind:"service", retryAt:s.generatedAt+500}
            l.alerts.data.alerts[0].validUntil = s.generatedAt+450
            l.alerts.data.alerts[1].validUntil = s.generatedAt+450
            l.spc.days[0].data.cat.valid = new Date((s.generatedAt-1800)*1000).toISOString()
            l.spc.days[0].data.cat.expires = new Date((s.generatedAt+1800)*1000).toISOString()
            load(s)
            compare(texts(panel, "alertEvent"), ["Flash Flood Warning", "Flood Watch"])
            verify(findChild(panel, "outageTitle").visible)
            svc.now = s.generatedAt+550
            compare(texts(panel, "alertEvent"), [])
            compare(widget.label, "NWS alerts unavailable")
            compare(findChild(panel, "outageRetry").text, "Retrying automatically.")
            l.alerts = {status:"stale", fetchedAt:s.generatedAt-720, data:null, issue:l.alerts.issue}
            s.pill = {kind:"nodata",locationId:l.id,locationName:l.name}
            load(s)
            verify(!findChild(panel, "alertsStatus").visible)
            verify(findChild(panel, "outageLast").text.includes("Last successful check"))
            verify(findChild(panel, "outageRetry").text.includes("Automatic retry"))
            verify(findChild(panel, "outageOther").visible)
            capture(findChild(panel, "alertsSection"), "alerts-service-unavailable")
            l.alerts.issue.bulletins = {asOf:s.generatedAt, items:[
                {event:"Tornado Watch",office:"KOHX",sent:s.generatedAt-120,until:s.generatedAt+240}]}
            load(s)
            verify(findChild(panel, "capTitle").visible)
            verify(texts(panel, "capBulletin")[0].includes("Tornado Watch"))
            compare(widget.label, "NWS alerts unavailable")
            capture(findChild(panel, "alertsSection"), "recent-bulletins")
            svc.now = s.generatedAt+241
            compare(texts(panel, "capBulletin"), [])
            svc.now = s.generatedAt+301
            verify(!findChild(panel, "capTitle").visible)
            delete l.alerts.issue.bulletins
            l.alerts.issue.kind = "connection"
            l.alerts.fetchedAt = null
            l.alerts.status = "missing"
            l.ingredients.status = "missing"
            load(s)
            compare(widget.label, "NWS check failed")
            verify(!findChild(panel, "outageOther").visible)
            compare(findChild(panel, "outageLast").text, "No successful alert check yet.")
            svc.now = s.generatedAt+901
            verify(!findChild(panel, "outageTitle").visible)
            load(demo)
            verify(!findChild(panel, "outageTitle").visible)
        }

        function test_all() {
            var steps = [step1_alert_pill_and_panel, step2_other_location_shows_missing_layers,
                         step3_pill_states, step4_stalled_worker_never_reads_as_current,
                         step5_markup_is_never_rendered, step7_settings_reach_the_worker,
                         step9_winter_outlook_and_card, step11_views, step12_threats, step13_autoGeek, step14_radar, step15_outage, step6_configure_and_bad_input,
                         step8_search_and_save_location, step10_worker_recovers_after_repeated_failures]
            var done = 0
            try {
                for (var i = 0; i < steps.length; i++) { steps[i](); done++ }
                console.log("REGRESSION PASS: " + done + " steps: pill states, alerts-first panel, verbatim text, missing data, markup safety, settings, place search and save")
            } catch (error) {
                console.error("REGRESSION FAIL in step " + (done + 1) + ": " + error + "\n" + error.stack)
            }
            Qt.callLater(Qt.quit)
        }
    }
}
