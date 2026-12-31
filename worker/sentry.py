#!/usr/bin/env python3
"""Omarchy Weather Sentry worker. Python standard library + curl only.

  sentry.py locations list
  sentry.py locations set --slot 1 --name Home --lat 36.19 --lon -86.52   (slot 1 = home)
  sentry.py locations remove --slot 3
  sentry.py once   [--lat .. --lon ..]   one refresh of the saved locations (or one point), print it
  sentry.py worker [--no-notify-warnings] [--no-notify-watches]
                                          refresh loop, one JSON line per change (Service.qml);
                                          notifies new NWS warnings and watches once each
  sentry.py demo   [--follow] [--winter]  6 Dec 2026 storm replay (or 8 Dec winter), no network
  sentry.py replay --fixture tests/fixtures/2026-12-06 --start 06:00 --end 18:00

State lives in $XDG_STATE_HOME/weather-sentry/ (dir 0700, files 0600):
  locations.json, worker.lock, budget.json, cache/..., snapshot.json
"""

import argparse
import json
import os
import signal
import sys
import time
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from rules import hazards  # noqa: E402
from rules.engine import evaluate  # noqa: E402
from worker import locations as saved  # noqa: E402
from worker import bulletins, kml, location_index, notify, sources, summary  # noqa: E402
from worker.derived import add_derived  # noqa: E402
from worker.models import merge  # noqa: E402
from worker.net import FeedError, get_json  # noqa: E402
from worker.state import (DEFAULT_STATE, Budget, WorkerLock, private_directory,  # noqa: E402
                          read_local, write_local)

SCHEMA = 2
# ttl: normal refresh (s); ttl_active: while an NWS alert is active at any location;
# max_age: older than this is shown as stale; cap: requests per UTC day per budget key;
# requests: HTTP requests one refresh makes.
SOURCES = {
    # per location
    "nws_alerts": dict(ttl=300, ttl_active=120, ttl_watch=60, max_age=600, cap=1500, requests=1),
    "open_meteo": dict(ttl=3600, ttl_active=1800, max_age=3 * 3600, cap=150, requests=3),
    # NWS HeatRisk (experimental), 7 days per place; NWS updates it about once a day (v2.3)
    "heatrisk": dict(ttl=3 * 3600, ttl_active=3 * 3600, max_age=30 * 3600, cap=20, requests=1),
    # national files, fetched once and tested against every location
    "spc_day1": dict(ttl=1800, ttl_active=900, max_age=4 * 3600, cap=400, requests=4),
    "spc_day2": dict(ttl=3600, ttl_active=3600, max_age=12 * 3600, cap=200, requests=4),
    "spc_day3": dict(ttl=3600, ttl_active=3600, max_age=24 * 3600, cap=100, requests=2),
    "wpc_ero_day1": dict(ttl=1800, ttl_active=1800, max_age=6 * 3600, cap=100, requests=1),
    # WPC Winter Storm Severity Index KMZ, about 0.6 MB each (v2.1)
    "wssi_day1": dict(ttl=3600, ttl_active=1800, max_age=12 * 3600, cap=80, requests=1),
    "wssi_day2": dict(ttl=7200, ttl_active=3600, max_age=18 * 3600, cap=40, requests=1),
    "wssi_day3": dict(ttl=7200, ttl_active=3600, max_age=24 * 3600, cap=40, requests=1),
}
PER_LOCATION = ("nws_alerts", "open_meteo", "heatrisk")
NATIONAL = ("spc_day1", "spc_day2", "spc_day3", "wpc_ero_day1", "wssi_day1", "wssi_day2", "wssi_day3")
NWS_REQUEST_INTERVAL = 30
INGREDIENT_WINDOW_HOURS = 12
LOOP_SLEEP = 30
HEARTBEAT = 300
DISCLAIMER = ("Not a replacement for NOAA Weather Radio, Wireless Emergency Alerts "
              "or local officials.")
stopping = False


def point_key(loc):
    return f"{loc['lat']:.4f},{loc['lon']:.4f}"


# --- fetching -----------------------------------------------------------------

def _fetch_national(name, locs, fetch):
    """{point_key: parsed} for every location, from one download of each file."""
    out = {point_key(loc): {} for loc in locs}
    if name == "wpc_ero_day1":
        doc = fetch(sources.WPC_ERO_DAY1)
        return {point_key(loc): sources.parse_wpc_ero(loc["lat"], loc["lon"], doc) for loc in locs}
    if name.startswith("wssi_day"):
        kmz = fetch(sources.wssi_url(int(name[-1])), binary=True)
        found = kml.parse_wssi(kmz, {point_key(loc): (loc["lat"], loc["lon"]) for loc in locs})
        return found
    day = int(name[-1])
    for product in sources.SPC_PRODUCTS[day]:
        doc = fetch(sources.spc_url(day, product))
        for loc in locs:
            out[point_key(loc)][product] = sources.parse_spc(loc["lat"], loc["lon"], doc)
    return out


def _fetch_local(name, loc, fetch):
    lat, lon = loc["lat"], loc["lon"]
    if name == "nws_alerts":
        return {"alerts": sources.parse_nws_alerts(
            fetch(sources.nws_alerts_url(lat, lon), accept="application/geo+json"))}
    if name == "heatrisk":
        try:
            return sources.parse_heatrisk(fetch(sources.heatrisk_url(lat, lon)))
        except ValueError:
            raise FeedError(-1) from None
    try:
        run = sources.parse_hrrr_meta(fetch(sources.open_meteo_meta_url(sources.HRRR_MODEL)))
    except FeedError:
        run = None   # shown as "run time not stated", never guessed
    hrrr = fetch(sources.open_meteo_url(lat, lon, sources.HRRR_MODEL))
    gfs = fetch(sources.open_meteo_url(lat, lon, sources.GFS_MODEL))
    for doc in (hrrr, gfs):
        if isinstance(doc, dict) and doc.get("error"):
            raise FeedError(-1)
    return merge(hrrr, gfs, run)


def alert_interval(cache, now):
    cfg = SOURCES["nws_alerts"]
    active = [alert for alert in cache["data"]["alerts"] if notify.is_active(alert, now)] if cache else []
    if any(alert.get("isWatch") for alert in active):
        return cfg["ttl_watch"]
    return cfg["ttl_active"] if active else cfg["ttl"]


def refresh(directory, locs, now=None, fetch=get_json, units="us", on_alerts=None):
    """Fetch whatever is due and within budget, then build the snapshot from the cache."""
    snapshot, _ = _refresh(directory, locs, now, fetch, units, on_alerts)
    return snapshot


def alert_issue(entry, retry_at):
    """Only pass classified poll failures to the UI, never server-supplied text."""
    if not entry.get("failures"):
        return None
    code = entry.get("httpStatus")
    if code == 429:
        kind = "limited"
    elif code == 0:
        kind = "connection"
    elif code == -1:
        kind = "invalid"
    elif isinstance(code, int) and 500 <= code < 600:
        kind = "service"
    else:
        kind = "failed"
    return {"kind": kind, "retryAt": retry_at}


def _refresh(directory, locs, now, fetch, units, on_alerts):
    """Return the snapshot and the next time an NWS poll is eligible."""
    clock = time.time if now is None else lambda: now
    started_at = clock()
    directory = private_directory(directory)
    cache_dir = private_directory(directory / "cache")
    caps = {}
    for name, cfg in SOURCES.items():
        if name in PER_LOCATION:
            caps.update({f"{name}:{loc['id']}": cfg["cap"] for loc in locs})
        else:
            caps[name] = cfg["cap"]
    # All point queries share the NWS host limit, including after a restart.
    caps["nws_alerts"] = 86400 // NWS_REQUEST_INTERVAL
    caps["cap_host"] = 2400
    for loc in locs:
        caps["region:" + loc["id"]] = 4
        caps["cap:" + loc["id"]] = 480
    budget = Budget(directory, caps)

    def local_cache(name, loc):
        c = read_local(private_directory(cache_dir / loc["id"]) / f"{name}.json")
        return c if isinstance(c, dict) and c.get("point") == point_key(loc) else None

    def national_cache(name):
        c = read_local(private_directory(cache_dir / "national") / f"{name}.json")
        return c if isinstance(c, dict) and isinstance(c.get("points"), dict) else None

    def attempt(key, name, ttl, do):
        at = clock()
        if not budget.allowed(key, at):
            return None
        budget.spend(key, at, ttl, SOURCES[name]["requests"])   # persisted before any request
        try:
            data = do()
        except FeedError as e:
            budget.failure(key, clock(), e.code, e.retry_after)
            return None
        budget.success(key)
        return data

    alerts = {loc["id"]: local_cache("nws_alerts", loc) for loc in locs}

    def alert_deadlines(at):
        for loc in locs:
            key = f"nws_alerts:{loc['id']}"
            cache = alerts[loc["id"]]
            interval = alert_interval(cache, at)
            deadline = cache["fetchedAt"] + interval if cache else 0
            yield (max(deadline, budget.next_allowed_at(key, at)), interval, loc)

    def poll_alerts():
        at = clock()
        shared = "nws_alerts"
        if not budget.allowed(shared, at):
            return False
        available = min(alert_deadlines(at), key=lambda item: item[:2], default=None)
        if available is None or available[0] > at:
            return False
        # Earliest deadline first keeps unwatched locations from starving.
        _, _, loc = available
        key = f"nws_alerts:{loc['id']}"
        budget.spend(shared, at, NWS_REQUEST_INTERVAL)
        budget.spend(key, at, NWS_REQUEST_INTERVAL)
        try:
            data = _fetch_local("nws_alerts", loc, fetch)
        except FeedError as error:
            finished = clock()
            budget.data[key]["failedPoint"] = point_key(loc)
            budget.failure(key, finished, error.code, error.retry_after)
            if error.code == 429 or error.retry_after:
                budget.failure(shared, finished, error.code, max(NWS_REQUEST_INTERVAL, error.retry_after))
            return False
        finished = clock()
        cache = {"point": point_key(loc), "fetchedAt": finished, "data": data}
        write_local(cache_dir / loc["id"] / "nws_alerts.json", cache)
        alerts[loc["id"]] = cache
        budget.data[key].pop("failedPoint", None)
        budget.success(key, max(at + NWS_REQUEST_INTERVAL, finished + alert_interval(cache, finished)))
        budget.success(shared)
        return True

    def snapshot_at(at):
        caches = {loc["id"]: {**{n: local_cache(n, loc) for n in PER_LOCATION},
                              **{n: _national_for(national_cache(n), loc) for n in NATIONAL}}
                  for loc in locs}
        issues = {}
        # Include both the per-place backoff and the shared host limit. A retry
        # time is the earliest eligible slot, not a promise of a successful poll.
        shared = budget.next_allowed_at("nws_alerts", at)
        for deadline, _, loc in alert_deadlines(at):
            entry = budget.data.get(f"nws_alerts:{loc['id']}", {})
            # Older budgets have no point. Only trust them with a matching cache.
            point = entry.get("failedPoint") or (alerts[loc["id"]] or {}).get("point")
            if point == point_key(loc):
                issue = alert_issue(entry, max(shared, deadline))
                if issue:
                    issues[loc["id"]] = issue
                    primary = alerts[loc["id"]]
                    if _status(primary, "nws_alerts", at) != "ok":
                        backup = local_cache("bulletins", loc)
                        if (backup and backup.get("data") and
                                backup["fetchedAt"] > (primary or {}).get("fetchedAt", 0)
                                and 0 <= at - backup["data"]["asOf"] <= 300):
                            issue["bulletins"] = backup["data"]
        return build_snapshot(locs, caches, at, units, issues=issues)

    def deliver_cached_alerts():
        if on_alerts is not None:
            at = clock()
            early = snapshot_at(at)
            early["refreshing"] = True
            on_alerts(early, at)

    def fetch_outlook(url, **options):
        # Recheck between requests so a batch of slow outlooks cannot hold up alerts.
        if poll_alerts():
            deliver_cached_alerts()
        return fetch(url, **options)

    poll_alerts()
    deliver_cached_alerts()
    alert_active = any(cache and any(notify.is_active(a, clock()) for a in cache["data"]["alerts"])
                       for cache in alerts.values())

    # Learn the county and office only in a spare primary host slot. Never
    # make a point lookup during an outage or delay a due alert check.
    at = clock()
    if (not alert_active and budget.allowed("nws_alerts", at)
            and all(d > at + 40 for d, _, _ in alert_deadlines(at))
            and all(c and at - c["fetchedAt"] >= 60 for c in alerts.values())
            and all(not budget.data.get("nws_alerts:" + l["id"], {}).get("failures") for l in locs)):
        for loc in locs:
            key = "region:" + loc["id"]
            area = local_cache("region", loc)
            if (area and 0 <= at - area["fetchedAt"] < 7 * 86400) or not budget.allowed(key, at):
                continue
            budget.spend("nws_alerts", at, NWS_REQUEST_INTERVAL)
            budget.spend(key, at, 3600)
            try:
                region = bulletins.region(fetch("https://api.weather.gov/points/" + point_key(loc), timeout=5))
            except FeedError as err:
                budget.failure(key, clock(), err.code, max(3600, err.retry_after))
                if err.code == 429 or err.retry_after:
                    budget.failure("nws_alerts", clock(), err.code, max(30, err.retry_after))
            else:
                write_local(cache_dir / loc["id"] / "region.json",
                            {"point": point_key(loc), "fetchedAt": at, "data": region})
                budget.success(key, at + NWS_REQUEST_INTERVAL)
            break

    def archive_fetch(url, **options):
        if not budget.allowed("cap_host", clock()):
            raise FeedError(429, 180)
        budget.spend("cap_host", clock(), 0)
        return fetch_outlook(url, **options)

    for loc in locs:
        at = clock()
        key = "cap:" + loc["id"]
        failure = budget.data.get("nws_alerts:" + loc["id"], {})
        if (not failure.get("failures") or failure.get("failedPoint") != point_key(loc)
                or _status(alerts[loc["id"]], "nws_alerts", at) == "ok"
                or not budget.allowed(key, at) or not budget.allowed("cap_host", at)):
            continue
        area = local_cache("region", loc)
        if not area or not 0 <= at - area["fetchedAt"] < 14 * 86400:
            continue
        budget.spend(key, at, 180)
        path = cache_dir / loc["id"] / "bulletins.json"
        write_local(path, {"point": point_key(loc), "fetchedAt": at, "data": None})
        try:
            data = bulletins.recent(archive_fetch, loc, area["data"], at)
        except FeedError as err:
            budget.failure(key, clock(), err.code, max(180, err.retry_after))
            if err.code == 429 or err.retry_after:
                budget.failure("cap_host", clock(), err.code, max(180, err.retry_after))
        else:
            budget.success(key)
            budget.success("cap_host")
            write_local(path, {"point": point_key(loc), "fetchedAt": at, "data": data})

    mode = "ttl_active" if alert_active else "ttl"
    for name in ("open_meteo", "heatrisk"):
        for loc in locs:
            c = local_cache(name, loc)
            ttl = SOURCES[name][mode]
            if not c or started_at - c["fetchedAt"] >= ttl:
                data = attempt(f"{name}:{loc['id']}", name, ttl,
                               lambda name=name, loc=loc: _fetch_local(name, loc, fetch_outlook))
                if data is not None:
                    write_local(cache_dir / loc["id"] / f"{name}.json",
                                {"point": point_key(loc), "fetchedAt": started_at, "data": data})

    for name in (NATIONAL if locs else ()):
        c = national_cache(name)
        ttl = SOURCES[name][mode]
        missing_point = not c or any(point_key(loc) not in c["points"] for loc in locs)
        if missing_point or started_at - c["fetchedAt"] >= ttl:
            data = attempt(name, name, ttl, lambda name=name: _fetch_national(name, locs, fetch_outlook))
            if data is not None:
                write_local(cache_dir / "national" / f"{name}.json", {"fetchedAt": started_at, "points": data})

    if poll_alerts():
        deliver_cached_alerts()
    at = clock()
    snap = snapshot_at(at)
    write_local(directory / "snapshot.json", snap)
    next_place = min((deadline for deadline, _, _ in alert_deadlines(at)), default=float("inf"))
    return snap, max(next_place, budget.next_allowed_at("nws_alerts", at))


def _national_for(c, loc):
    if not c or point_key(loc) not in c["points"]:
        return None
    return {"fetchedAt": c["fetchedAt"], "data": c["points"][point_key(loc)]}


# --- snapshot -----------------------------------------------------------------

def _status(c, name, now):
    if not c:
        return "missing"
    return "stale" if now - c["fetchedAt"] > SOURCES[name]["max_age"] else "ok"


def _layer(c, name, now):
    status = _status(c, name, now)
    return {"status": status, "fetchedAt": c["fetchedAt"] if c else None,
            "data": c["data"] if status == "ok" else None}


def ingredient_window(hours, now, length=INGREDIENT_WINDOW_HOURS):
    # Include the current instant, never the preceding hour. Use elapsed time across DST.
    return [h for h in hours
            if now <= datetime.fromisoformat(h["time"]).timestamp() < now + length * 3600]


def build_location(loc, cache, now, units="us"):
    """Alerts first and verbatim; outlooks verbatim; ingredients only from fresh data."""
    out = {"id": loc["id"], "name": loc["name"], "lat": loc["lat"], "lon": loc["lon"],
           "alerts": _layer(cache.get("nws_alerts"), "nws_alerts", now),
           "spc": {"days": [dict(day=d, **_layer(cache.get(f"spc_day{d}"), f"spc_day{d}", now))
                            for d in (1, 2, 3)]},
           "wpc": _layer(cache.get("wpc_ero_day1"), "wpc_ero_day1", now),
           "wssi": {"days": [dict(day=d, **_layer(cache.get(f"wssi_day{d}"), f"wssi_day{d}", now))
                             for d in (1, 2, 3)]},
           "heatrisk": _layer(cache.get("heatrisk"), "heatrisk", now)}
    layer = out["alerts"]
    if layer["status"] == "ok":
        layer["data"] = {"alerts": [
            dict(alert, validUntil=notify.expires_at(alert), level=summary.alert_level(alert),
                 priority=summary.alert_priority(alert))
            for alert in layer["data"]["alerts"] if notify.is_active(alert, now)
        ]}
    om = _layer(cache.get("open_meteo"), "open_meteo", now)
    series = om["data"]["hours"] if om["data"] else []
    hours = add_derived(ingredient_window(series, now))
    # Snowfall is reported for the preceding hour. At exactly noon the first
    # accumulation to include ends at 1 pm, while noon's temperature is current.
    accumulations = [h for h in series
                     if now < datetime.fromisoformat(h["time"]).timestamp() <= now + INGREDIENT_WINDOW_HOURS * 3600]
    status = om["status"] if om["status"] != "ok" or hours else "missing"
    rule_results = evaluate(hours, units, accumulations=accumulations) if hours else []
    spc_day1 = out["spc"]["days"][0]
    out["ingredients"] = {
        "status": status, "fetchedAt": om["fetchedAt"],
        "models": sorted({hazards.model_label(h) for h in hours}),
        "hazards": hazards.build(hours, rule_results, spc_day1, out["wpc"], units,
                                 out["wssi"]["days"][0], out["heatrisk"], accumulations=accumulations),
        "timeline": hazards.timeline(hours, rule_results, spc_day1),
    }
    return out


def build_snapshot(locs, caches, now, units="us", *, issues=None):
    locations = [build_location(loc, caches.get(loc["id"], {}), now, units) for loc in locs]
    for location in locations:
        if issues and location["id"] in issues:
            location["alerts"]["issue"] = issues[location["id"]]
    # Safety rule 5: only an NWS warning or watch may notify; never advisories,
    # statements or cancellations. Phase 2 lists them; Phase 3 sends them.
    notify = [{"locationId": loc["id"], "alertId": a["id"]}
              for loc in locations if loc["alerts"]["status"] == "ok"
              for a in loc["alerts"]["data"]["alerts"]
              if (a.get("isWarning") or a.get("isWatch")) and a.get("id")
              and a.get("messageType") != "Cancel"]
    return {"schema": SCHEMA, "state": "ok" if locs else "configure", "generatedAt": now,
            "units": units, "disclaimer": DISCLAIMER, "pill": summary.pill(locations),
            "locations": locations, "notify": notify}


# --- demo: the 6 December 2026 replay ------------------------------------------

DEMO_FIXTURE = ROOT / "tests" / "fixtures" / "2026-12-06"
DEMO_NOW_ISO = "2026-12-06T13:00:00-06:00"
DEMO_LOCATIONS = [
    {"id": "home", "name": "Mount Juliet", "lat": 36.19, "lon": -86.52},
    {"id": "nashville", "name": "Nashville", "lat": 36.16, "lon": -86.78},
    {"id": "knoxville", "name": "Knoxville", "lat": 35.96, "lon": -83.92},
]


def demo_snapshot(fixture=DEMO_FIXTURE, real_now=None, units="us"):
    """Snapshot as the worker would have built it at 1 PM on 6 December 2026.

    Only Mount Juliet has saved alerts and model data in the fixture, so the other
    two locations show those layers as missing. SPC days 2-3 are not in the fixture.
    The WPC value is the Iowa Environmental Mesonet archive's code (fixtures only).
    Ages are shifted so the replay reads as just fetched; alert text is untouched.
    """
    fx = Path(fixture)
    now = datetime.fromisoformat(DEMO_NOW_ISO).timestamp()
    real_now = time.time() if real_now is None else real_now
    raw = json.loads((fx / "nws_alerts.json").read_text())
    active = [f for f in raw["features"]
              if f["properties"]["messageType"] != "Cancel"
              and datetime.fromisoformat(f["properties"]["onset"]).timestamp() <= now
              < datetime.fromisoformat(f["properties"]["ends"] or f["properties"]["expires"]).timestamp()]
    alerts = sources.parse_nws_alerts({"features": active})
    spc1 = {}
    for loc in DEMO_LOCATIONS:
        spc1[loc["id"]] = {p: sources.parse_spc(loc["lat"], loc["lon"],
                                                json.loads((fx / f"spc_day1_1630z_{p}.geojson").read_text()))
                           for p in sources.SPC_DAY1_PRODUCTS}
    iem = json.loads((fx / "iem_wpc_ero_day1.json").read_text())
    hrrr = merge(json.loads((fx / "open_meteo_hrrr.json").read_text()))
    caches = {}
    for loc in DEMO_LOCATIONS:
        c = {"spc_day1": {"fetchedAt": now - 300, "data": spc1[loc["id"]]}}
        if loc["id"] == "home":
            c["nws_alerts"] = {"fetchedAt": now - 60, "data": {"alerts": alerts}}
            c["open_meteo"] = {"fetchedAt": now - 1200, "data": hrrr}
            c["wpc_ero_day1"] = {"fetchedAt": now - 900, "data": {
                "labels": sorted({o["threshold"] for o in iem}),
                "issued": iem[0]["utc_product_issue"], "valid": iem[0]["utc_issue"]}}
        caches[loc["id"]] = c
    snap = build_snapshot(DEMO_LOCATIONS, caches, now, units)
    shift = real_now - now
    snap["generatedAt"] += shift
    for loc in snap["locations"]:
        for layer in (loc["alerts"], loc["wpc"], loc["ingredients"], loc["heatrisk"],
                      *loc["spc"]["days"], *loc["wssi"]["days"]):
            if layer["fetchedAt"] is not None:
                layer["fetchedAt"] += shift
    snap["demo"] = {"label": "Replay of 6 December 2026, 1 PM (fixture data)"}
    return snap


WINTER_FIXTURE = ROOT / "tests" / "fixtures" / "2026-12-08-winter"
WINTER_NOW_ISO = "2026-12-08T10:30:00-08:00"
WINTER_LOCATION = {"id": "home", "name": "North Cascades, WA", "lat": 48.2901, "lon": -120.9027}


def winter_demo_snapshot(fixture=WINTER_FIXTURE, real_now=None, units="us"):
    """Snapshot as the worker would have built it at 10:30 AM PST on 8 December 2026 for a
    point inside that day's WSSI MODERATE area. The fixture holds the WSSI day 1 file and
    HRRR and GFS for the point, but no NWS alerts or SPC outlooks, so those show as missing.
    Ages are shifted so the replay reads as just fetched."""
    fx = Path(fixture)
    now = datetime.fromisoformat(WINTER_NOW_ISO).timestamp()
    real_now = time.time() if real_now is None else real_now
    loc = WINTER_LOCATION
    run = json.loads((fx / "hrrr_meta.json").read_text())["last_run_initialisation_time"]
    model = merge(json.loads((fx / "open_meteo_hrrr.json").read_text()),
                  json.loads((fx / "open_meteo_gfs.json").read_text()), run)
    wssi = kml.parse_wssi((fx / "wssi_day1.kmz").read_bytes(), {"p": (loc["lat"], loc["lon"])})["p"]
    caches = {loc["id"]: {"open_meteo": {"fetchedAt": now - 900, "data": model},
                          "wssi_day1": {"fetchedAt": now - 600, "data": wssi}}}
    snap = build_snapshot([loc], caches, now, units)
    shift = real_now - now
    snap["generatedAt"] += shift
    for L in snap["locations"]:
        for layer in (L["alerts"], L["wpc"], L["ingredients"], L["heatrisk"], *L["spc"]["days"],
                      *L["wssi"]["days"]):
            if layer["fetchedAt"] is not None:
                layer["fetchedAt"] += shift
    snap["demo"] = {"label": "Winter replay, 8 December 2026, 10:30 AM PST (fixture data)"}
    return snap


# --- processes ----------------------------------------------------------------

def emit(data):
    sys.stdout.write(json.dumps(data, allow_nan=False, separators=(",", ":")) + "\n")
    sys.stdout.flush()


def _stop(_sig, _frame):
    global stopping
    stopping = True


def _sleep(seconds, parent):
    until = time.monotonic() + seconds
    while not stopping and os.getppid() == parent:
        remaining = until - time.monotonic()
        if remaining <= 0:
            return
        time.sleep(min(0.5, remaining))


def worker(directory, units="us", notify_warnings=True, notify_watches=True, sender=None, fetch=None):
    directory = private_directory(directory)
    lock = WorkerLock(directory)
    if not lock.acquire():
        return 3
    signal.signal(signal.SIGTERM, _stop)
    parent = os.getppid()
    last, last_emit = None, 0.0

    def publish(snapshot):
        nonlocal last, last_emit
        key = {k: v for k, v in snapshot.items() if k not in ("generatedAt", "refreshing")}
        if snapshot.get("refreshing"):
            if key != last:
                emit(snapshot)
                last = None  # always follow a provisional update with a completed snapshot
        elif key != last or time.time() - last_emit >= HEARTBEAT:
            emit(snapshot)
            last, last_emit = key, time.time()

    def send_alerts(snapshot, now):
        publish(snapshot)
        notify.notify_new(directory, snapshot, now=now, warnings=notify_warnings,
                          watches=notify_watches, sender=sender or notify.send)

    try:
        while not stopping and os.getppid() == parent:
            cycle_started = time.monotonic()
            locs = saved.load(directory)
            # Only the long-running worker notifies; once, demo and replay never do.
            snap, next_alert_at = _refresh(directory, locs, None, fetch or get_json, units, send_alerts)
            publish(snap)
            cycle_wait = LOOP_SLEEP - (time.monotonic() - cycle_started)
            _sleep(max(0, min(cycle_wait, next_alert_at - time.time())), parent)
    finally:
        lock.release()
    return 0


def replay(fixture, start, end, units):
    """Offline: rule sentences for the fixture's HRRR hours between local start and end."""
    doc = json.loads((Path(fixture) / "open_meteo_hrrr.json").read_text())
    hours = add_derived(merge(doc)["hours"])
    day = hours[0]["time"][:10]
    window = [h for h in hours if f"{day}T{start}" <= h["time"][:16] < f"{day}T{end}"]
    return [r for r in evaluate(window, units) if r["status"] == "fires"]


def _coord(lo, hi):
    def parse(s):
        x = float(s)
        if not lo <= x <= hi:
            raise argparse.ArgumentTypeError(f"must be {lo}..{hi}")
        return x
    return parse


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("command", choices=["once", "worker", "demo", "replay", "locations"])
    ap.add_argument("action", nargs="?", choices=["list", "set", "remove", "search", "pick"])
    ap.add_argument("--slot", type=int)
    ap.add_argument("--name")
    ap.add_argument("--query")
    ap.add_argument("--match")
    ap.add_argument("--expect-slot")
    ap.add_argument("--lat", type=_coord(-90, 90))
    ap.add_argument("--lon", type=_coord(-180, 180))
    ap.add_argument("--state-dir", type=Path, default=DEFAULT_STATE)
    ap.add_argument("--fixture", type=Path, default=DEMO_FIXTURE)
    ap.add_argument("--start", default="00:00")
    ap.add_argument("--end", default="24:00")
    ap.add_argument("--units", choices=["us", "metric"], default="us")
    ap.add_argument("--follow", action="store_true", help="demo: stay running until the parent exits")
    ap.add_argument("--winter", action="store_true", help="demo: the 8 December 2026 winter replay")
    ap.add_argument("--no-notify-warnings", action="store_true", help="worker: do not notify NWS warnings")
    ap.add_argument("--no-notify-watches", action="store_true", help="worker: do not notify NWS watches")
    a = ap.parse_args(argv)

    if a.command == "replay":
        for r in replay(a.fixture, a.start, a.end, a.units):
            print(r["text"])
        return 0
    if a.command == "demo":
        def build():
            return winter_demo_snapshot(units=a.units) if a.winter else demo_snapshot(a.fixture, units=a.units)
        emit(build())
        if a.follow:
            signal.signal(signal.SIGTERM, _stop)
            parent = os.getppid()
            while not stopping and os.getppid() == parent:
                _sleep(HEARTBEAT, parent)
                if not stopping and os.getppid() == parent:
                    emit(build())
        return 0

    if a.command == "locations" and a.action == "search":
        try:
            emit({"matches": location_index.search(a.query or "")})
        except (OSError, ValueError) as e:
            print(f"error: {e}", file=sys.stderr)
            return 2
        return 0

    directory = private_directory(a.state_dir)
    if a.command == "locations":
        lock = WorkerLock(directory, "locations.lock")
        try:
            if not lock.acquire():
                raise ValueError("locations are being updated; try again")
            if a.action == "pick":
                if a.slot is None or not a.match:
                    ap.error("locations pick needs --slot and --match")
                match, lat, lon = location_index.resolve(a.match)
                saved.set_slot(directory, a.slot, saved.match_label(match), lat, lon, expected=a.expect_slot)
                return 0
            if a.action == "set":
                if a.slot is None or not a.name or a.lat is None or a.lon is None:
                    ap.error("locations set needs --slot, --name, --lat and --lon")
                saved.set_slot(directory, a.slot, a.name, a.lat, a.lon)
            elif a.action == "remove":
                if a.slot is None:
                    ap.error("locations remove needs --slot")
                saved.remove_slot(directory, a.slot)
        except (OSError, ValueError) as e:
            print(f"error: {e}", file=sys.stderr)
            return 2
        finally:
            lock.release()
        for i, loc in enumerate(saved.load(directory), 1):
            print(f"{i}. {loc['name']} ({loc['id']}): {loc['lat']}, {loc['lon']}")
        return 0
    if a.command == "once":
        if (a.lat is None) != (a.lon is None):
            ap.error("give both --lat and --lon, or neither")
        locs = ([{"id": "point", "name": "Point", "lat": round(a.lat, 4), "lon": round(a.lon, 4)}]
                if a.lat is not None else saved.load(directory))
        lock = WorkerLock(directory)
        if not lock.acquire():
            print("another worker holds the lock", file=sys.stderr)
            return 3
        try:
            print(json.dumps(refresh(directory, locs, units=a.units), indent=2))
        finally:
            lock.release()
        return 0
    return worker(directory, a.units, not a.no_notify_warnings, not a.no_notify_watches)


if __name__ == "__main__":
    sys.exit(main())
