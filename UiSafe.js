.pragma library

// Network text (alert wording, SPC labels) is shown only through PlainText items.
// Shared shell sinks (tooltips) may render rich text, so strip markup before them.
function plain(value, limit) {
    if (typeof value !== "string" && typeof value !== "number") return ""
    return String(value).replace(/[<>&\x00-\x08\x0b-\x1f\x7f]/g, "").slice(0, limit || 256)
}

function number(value) { return typeof value === "number" && isFinite(value) }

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
