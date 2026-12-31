"""What the bar pill shows (plan doc, Phase 2; winter added in v2.1):
the highest active official alert, else today's SPC category, else today's WPC winter
severity (Minor and up), else a quiet icon.

Safety: when alerts for any saved location are stale or missing, the pill never
shows the quiet icon, because that would read as "nothing is happening".
Alert and outlook text is passed through verbatim.
"""

KIND_RANK = {"Warning": 3, "Watch": 2, "Advisory": 1}
SEVERITY_RANK = {"Extreme": 4, "Severe": 3, "Moderate": 2, "Minor": 1}
# SPC categorical LABEL2 values, lowest to highest. General thunder is not a risk
# category, so it leaves the pill quiet (it still shows in the panel).
SPC_CATEGORY_RANK = {"Marginal Risk": 1, "Slight Risk": 2, "Enhanced Risk": 3,
                     "Moderate Risk": 4, "High Risk": 5}
# WPC Winter Storm Severity Index impact levels. "WINTER WEATHER AREA" is below Minor, so
# like general thunder it leaves the pill quiet (it still shows in the panel). Lee, 8 Dec 2026.
WSSI_RANK = {"MINOR": 1, "MODERATE": 2, "MAJOR": 3, "EXTREME": 4}


def alert_rank(alert):
    event = alert.get("event") or ""
    kind = next((v for k, v in KIND_RANK.items() if event.endswith(" " + k)), 0)
    return kind, SEVERITY_RANK.get(alert.get("severity"), 0)


def alert_level(alert):
    k = alert_rank(alert)[0]
    return {3: "warning", 2: "watch", 1: "advisory"}.get(k, "statement")


def alert_priority(alert):
    kind, severity = alert_rank(alert)
    return kind * 10 + severity


def pill(locations):
    """locations: snapshot location dicts in saved order."""
    if not locations:
        return {"kind": "configure"}
    best = None
    for li, loc in enumerate(locations):
        alerts = loc["alerts"]
        if alerts["status"] != "ok":
            continue
        for ai, a in enumerate(alerts["data"]["alerts"]):
            if a.get("messageType") == "Cancel":
                continue
            key = (alert_rank(a), -li, -ai)   # higher rank, then earlier location, then NWS order
            if best is None or key > best[0]:
                best = (key, a, loc)
    if best:
        _, a, loc = best
        return {"kind": "alert", "level": alert_level(a), "text": a["event"],
                "locationId": loc["id"], "locationName": loc["name"]}
    unavailable = [loc for loc in locations
                   if loc["alerts"]["status"] != "ok" or loc["alerts"].get("issue")]
    if unavailable:
        return {"kind": "nodata", "locationId": unavailable[0]["id"],
                "locationName": unavailable[0]["name"]}
    best = None
    for li, loc in enumerate(locations):
        day1 = loc["spc"]["days"][0]
        if day1["status"] != "ok":
            continue
        for label in (day1["data"].get("cat") or {}).get("labels") or []:
            key = (SPC_CATEGORY_RANK.get(label, 0), -li)
            if key[0] and (best is None or key > best[0]):
                best = (key, label, loc)
    if best:
        _, label, loc = best
        return {"kind": "outlook", "level": "outlook", "source": "spc", "text": label,
                "locationId": loc["id"], "locationName": loc["name"]}
    best = None
    for li, loc in enumerate(locations):
        day1 = _wssi_day1(loc)
        if day1["status"] != "ok":
            continue
        for label in (day1["data"] or {}).get("labels") or []:
            key = (WSSI_RANK.get(label, 0), -li)
            if key[0] and (best is None or key > best[0]):
                best = (key, label, loc)
    if best:
        _, label, loc = best
        return {"kind": "outlook", "level": "outlook", "source": "wssi", "text": label,
                "locationId": loc["id"], "locationName": loc["name"]}
    # Quiet, but say so if today's outlooks could not be checked for every location.
    partial = any(loc["spc"]["days"][0]["status"] != "ok" or _wssi_day1(loc)["status"] != "ok"
                  for loc in locations)
    return {"kind": "quiet", "outlookMissing": partial}


def _wssi_day1(loc):
    days = (loc.get("wssi") or {}).get("days") or []
    return days[0] if days else {"status": "missing", "data": None}
