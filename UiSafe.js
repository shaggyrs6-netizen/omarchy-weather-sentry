.pragma library

// Network text (alert wording, SPC labels) is shown only through PlainText items.
// Shared shell sinks (tooltips) may render rich text, so strip markup before them.
function plain(value, limit) {
    if (typeof value !== "string" && typeof value !== "number") return ""
    return String(value).replace(/[<>&\x00-\x08\x0b-\x1f\x7f]/g, "").slice(0, limit || 256)
}

function number(value) { return typeof value === "number" && isFinite(value) }

// Day 1 at the selected point only. -1 means unavailable, 0 means below Marginal.
// Replays use their historical product window. Live outlooks must still be valid.
function dayOneRank(day, now, replay) {
    if (!day || day.day !== 1 || day.status !== "ok" || !day.data) return -1
    var cat = day.data.cat
    if (!cat || !Array.isArray(cat.labels)) return -1
    if (!replay && !(Date.parse(cat.valid) <= now * 1000 && now * 1000 < Date.parse(cat.expires))) return -1
    var categories = ["Marginal Risk", "Slight Risk", "Enhanced Risk", "Moderate Risk", "High Risk"]
    var rank = 0
    for (var label of cat.labels) {
        var index = categories.indexOf(label)
        if (index < 0 && label !== "General Thunderstorms Risk" && label !== "General Thunderstorms") return -1
        rank = Math.max(rank, index + 1)
    }
    return rank
}

// Re-evaluate alert freshness even during a slow refresh or a frozen worker.
// Keep the original object while current so the panel retains its expanded items.
function currentAlerts(snapshot, now) {
    if (snapshot.demo || snapshot.state !== "ok") return snapshot
    var changed = false
    var locations = snapshot.locations.map(function(loc) {
        var layer = loc.alerts
        if (!layer || layer.status !== "ok") return loc
        var stale = !number(layer.fetchedAt) || now - layer.fetchedAt > 600
        var active = layer.data.alerts.filter(function(alert) {
            return !number(alert.validUntil) || now < alert.validUntil
        })
        if (!stale && active.length === layer.data.alerts.length) return loc
        changed = true
        return Object.assign({}, loc, {alerts: Object.assign({}, layer, {
            status: stale ? "stale" : "ok", data: stale ? null : {alerts: active}
        })})
    })
    if (!changed) return snapshot
    var best = null
    for (var loc of locations) {
        if (loc.alerts.status !== "ok") continue
        for (var alert of loc.alerts.data.alerts) {
            if (!best || alert.priority > best.priority)
                best = {kind: "alert", text: alert.event, level: alert.level, priority: alert.priority,
                        locationId: loc.id, locationName: loc.name}
        }
    }
    var unavailable = locations.find(l => l.alerts.issue)
    var fallback = unavailable ? {kind: "nodata", locationId: unavailable.id, locationName: unavailable.name}
                               : {kind: "nodata"}
    return Object.assign({}, snapshot, {locations: locations, pill: best || fallback})
}

function validSnapshot(v) {
    return !!v && v.schema === 2 && typeof v.state === "string" && number(v.generatedAt)
        && Array.isArray(v.locations) && v.locations.length <= 3 && !!v.pill
}

// Whole minutes since a Unix time, or -1 when unknown.
function ageMinutes(fetchedAt, now) {
    if (!number(fetchedAt) || !number(now)) return -1
    return Math.max(0, Math.floor((now - fetchedAt) / 60))
}

// Position (0..1) of an ISO instant between two ISO instants, or -1.
function fraction(iso, startIso, endIso) {
    var t = Date.parse(iso), a = Date.parse(startIso), b = Date.parse(endIso)
    if (!isFinite(t) || !isFinite(a) || !isFinite(b) || b <= a) return -1
    return (t - a) / (b - a)
}

// Distinct model labels on a hazard card, "derived from" folded into the base label.
function modelLabels(ingredients) {
    var seen = []
    for (var i = 0; i < (ingredients || []).length; i++) {
        var m = ingredients[i].model
        if (typeof m !== "string") continue
        m = m.replace(/^derived from /, "")
        if (seen.indexOf(m) < 0) seen.push(m)
    }
    return seen
}

// Colour role for an official alert, from its NWS event type only (safety rule 1).
function alertRole(event) {
    if (typeof event !== "string") return "plain"
    if (/ Warning$/.test(event)) return "warning"
    if (/ Watch$/.test(event)) return "watch"
    return "plain"
}
