#!/usr/bin/env python3
"""Worker tests: parsers, merge, state files, lock, budget, backoff. No network."""

import copy
import json
import os
import stat
import sys
import tempfile
import unittest
from unittest.mock import patch
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from worker import sources  # noqa: E402
from worker.geo import features_containing  # noqa: E402
from worker.models import merge  # noqa: E402
from worker.net import FeedError, get_json, parse_response, parse_retry_after  # noqa: E402
from worker.sentry import NATIONAL, PER_LOCATION, SOURCES, _refresh, alert_interval, refresh  # noqa: E402
from worker.state import BACKOFF_SECONDS, Budget, WorkerLock  # noqa: E402

FIX = ROOT / "tests" / "fixtures" / "2026-12-06"
LAT, LON = 36.19, -86.52
NOON = datetime.fromisoformat("2026-12-06T08:00:00-06:00").timestamp()
HOME = {"id": "home", "name": "Home", "lat": LAT, "lon": LON}


def load(name):
    return json.loads((FIX / name).read_text())


def hrrr_live():
    """The fixture, shaped like a live HRRR answer: nulls after 18:00 (horizon)."""
    d = load("open_meteo_hrrr.json")
    for v, col in d["hourly"].items():
        if v != "time":
            d["hourly"][v] = col[:18] + [None] * 6
    return d


def gfs_live():
    d = load("open_meteo_hrrr.json")
    d["hourly"]["cape"] = [999.0] * 24   # recognisably different
    return d


WPC = {"type": "FeatureCollection", "features": [{
    "properties": {"OUTLOOK": "Slight (At Least 15%)", "ISSUE_TIME": "2026-12-06 08:05:00",
                   "VALID_TIME": "12Z 12/06/26 - 12Z 12/07/26"},
    "geometry": {"type": "Polygon", "coordinates": [[[-88, 35], [-85, 35], [-85, 37], [-88, 37], [-88, 35]]]}}]}


class FakeFeed:
    def __init__(self, fail=None):
        self.calls = []
        self.fail = fail or {}

    def __call__(self, url, accept=None, timeout=30, binary=False):
        self.calls.append(url)
        for key, err in self.fail.items():
            if key in url:
                raise err
        if "/wssi/" in url:
            # Only day 1 is in the winter fixture; days 2-3 reuse it.
            assert binary, url
            return (ROOT / "tests/fixtures/2026-12-08-winter/wssi_day1.kmz").read_bytes()
        if "NWS_HeatRisk" in url:
            return getattr(self, "heatrisk", None) or json.loads(
                (ROOT / "tests/fixtures/2026-12-08-heatrisk/getsamples_mount_juliet.json").read_text())
        if "api.weather.gov" in url:
            return getattr(self, "alerts", None) or load("nws_alerts.json")
        if "spc.noaa.gov" in url:
            # Only day 1 is in the fixture; days 2-3 reuse it (day 3 "prob" uses "cat").
            prod = url.split("otlk_")[1].split(".")[0].replace("prob", "cat")
            return load(f"spc_day1_1300z_{prod}.geojson")
        if "wpc.ncep" in url:
            return WPC
        if "meta.json" in url:
            return {"last_run_initialisation_time": int(NOON) - 3 * 3600}
        if "ncep_hrrr_conus" in url:
            return hrrr_live()
        if "gfs_seamless" in url:
            return gfs_live()
        raise AssertionError(url)


class Geo(unittest.TestCase):
    def test_point_inside_enhanced(self):
        hits = features_containing(LON, LAT, load("spc_day1_1300z_cat.geojson"))
        self.assertEqual([h["LABEL2"] for h in hits], ["Enhanced Risk"])

    def test_point_outside(self):
        self.assertEqual(features_containing(-120.0, 45.0, load("spc_day1_1300z_cat.geojson")), [])

    def test_garbage_is_empty(self):
        self.assertEqual(features_containing(LON, LAT, {"features": [{"geometry": "x"}, 5]}), [])


class Net(unittest.TestCase):
    def test_parse_response(self):
        status, headers, body = parse_response(b"HTTP/2 429\r\nRetry-After: 120\r\n\r\n{}")
        self.assertEqual((status, headers["retry-after"], body), (429, "120", b"{}"))

    def test_retry_after_seconds_and_date(self):
        self.assertEqual(parse_retry_after("90"), 90)
        self.assertAlmostEqual(parse_retry_after("Thu, 01 Jan 2026 00:02:00 GMT",
                                                 now=1767225600), 120)
        self.assertEqual(parse_retry_after("soon"), 0)

    def test_user_agent_version_matches_manifest(self):
        from worker.net import USER_AGENT, VERSION
        manifest = json.loads((ROOT / "manifest.json").read_text())
        self.assertEqual(VERSION, manifest["version"])
        self.assertTrue(USER_AGENT.startswith(f"OmarchyWeatherSentry/{VERSION} "))

    def test_only_fixed_https_hosts(self):
        with self.assertRaises(ValueError):
            get_json("https://example.com/x")
        with self.assertRaises(ValueError):
            get_json("http://api.weather.gov/alerts")

    def test_urls_use_allowed_hosts(self):
        from urllib.parse import urlsplit
        from worker.net import ALLOWED_HOSTS
        urls = [sources.nws_alerts_url(LAT, LON), sources.WPC_ERO_DAY1,
                sources.open_meteo_meta_url(sources.HRRR_MODEL)]
        urls += [sources.spc_day1_url(p) for p in sources.SPC_DAY1_PRODUCTS]
        urls += [sources.open_meteo_url(LAT, LON, m) for m in (sources.HRRR_MODEL, sources.GFS_MODEL)]
        for u in urls:
            self.assertIn(urlsplit(u).hostname, ALLOWED_HOSTS)


class Parsers(unittest.TestCase):
    def test_bad_alert_payload_is_not_an_all_clear(self):
        for bad in ({}, None, [], {"features": None}, {"features": {}},
                    {"features": [None]}, {"features": [{"properties": {"status": "Actual"}}]}):
            with self.subTest(bad=bad), self.assertRaises(FeedError):
                sources.parse_nws_alerts(bad)
        self.assertEqual(sources.parse_nws_alerts({"features": []}), [])

    def test_alerts_verbatim_in_nws_order(self):
        raw = load("nws_alerts.json")["features"]
        alerts = sources.parse_nws_alerts(load("nws_alerts.json"))
        self.assertEqual([a["headline"] for a in alerts], [f["properties"]["headline"] for f in raw])
        self.assertEqual(alerts[1]["description"], raw[1]["properties"]["description"])
        self.assertEqual(sum(a["isWarning"] for a in alerts), 3)

    def test_damage_tags_preserve_nws_words(self):
        doc = copy.deepcopy(load("nws_alerts.json"))
        p = doc["features"][0]["properties"]
        for field, level in (("tornadoDamageThreat", "CATASTROPHIC"),
                             ("thunderstormDamageThreat", "DESTRUCTIVE"),
                             ("flashFloodDamageThreat", "Considerable")):
            p["parameters"] = {field: [level, level], "unrelated": ["DESTRUCTIVE"]}
            a = sources.parse_nws_alerts(doc)[0]
            self.assertEqual(a["damageThreats"], [{"field": field, "value": level}])
            self.assertEqual(a["event"], p["event"])
            self.assertEqual(a["headline"], p["headline"])

    def test_bad_optional_tags_never_hide_alert_or_invent_level(self):
        doc = copy.deepcopy(load("nws_alerts.json"))
        p = doc["features"][0]["properties"]
        for value in (None, [], {"tornadoDamageThreat": "CATASTROPHIC"},
                      {"tornadoDamageThreat": [None, {}, "DESTRUCTIVE", "<b>CAT</b>"]}):
            p["parameters"] = value
            alert = sources.parse_nws_alerts(doc)[0]
            self.assertNotIn("damageThreats", alert)
            self.assertEqual(alert["id"], p["id"])

    def test_non_actual_alerts_dropped(self):
        doc = copy.deepcopy(load("nws_alerts.json"))
        for f in doc["features"]:
            f["properties"]["status"] = "Test"
        self.assertEqual(sources.parse_nws_alerts(doc), [])

    def test_spc_labels_verbatim(self):
        r = sources.parse_spc(LAT, LON, load("spc_day1_1300z_wind.geojson"))
        self.assertEqual(r["labels"], ["30% Wind Risk", "Wind Conditional Intensity Group 1 Risk"])
        self.assertTrue(r["issued"])

    def test_wpc_point_inside_and_outside(self):
        self.assertEqual(sources.parse_wpc_ero(LAT, LON, WPC)["labels"], ["Slight (At Least 15%)"])
        self.assertEqual(sources.parse_wpc_ero(45.0, -120.0, WPC)["labels"], [])

    def test_hrrr_meta(self):
        self.assertEqual(sources.parse_hrrr_meta({"last_run_initialisation_time": 1796641200}), 1796641200)
        self.assertIsNone(sources.parse_hrrr_meta({"last_run_initialisation_time": "x"}))


class Merge(unittest.TestCase):
    def test_hrrr_until_horizon_then_gfs(self):
        hours = merge(hrrr_live(), gfs_live(), 1796641200)["hours"]
        self.assertEqual([h["model"] for h in hours], ["HRRR"] * 18 + ["GFS"] * 6)
        self.assertEqual(hours[0]["run"], "2026-12-07T11:00Z")
        self.assertIsNone(hours[-1]["run"])          # GFS run time is not published
        self.assertEqual(hours[13]["values"]["cape"], 420.0)  # HRRR value kept
        self.assertEqual(hours[20]["values"]["cape"], 999.0)  # GFS fills after horizon

    def test_single_null_in_hrrr_hour_is_not_filled_from_gfs(self):
        h = hrrr_live()
        h["hourly"]["cape"][5] = None
        hours = merge(h, gfs_live())["hours"]
        self.assertEqual(hours[5]["model"], "HRRR")
        self.assertIsNone(hours[5]["values"]["cape"])

    def test_si_units_and_local_offset(self):
        hours = merge(load("open_meteo_hrrr.json"))["hours"]
        self.assertAlmostEqual(hours[0]["values"]["wind_speed_10m"], 8.2 / 3.6)
        self.assertEqual(hours[0]["time"], "2026-12-06T00:00:00-06:00")

    def test_unexpected_unit_becomes_missing(self):
        d = load("open_meteo_hrrr.json")
        d["hourly_units"]["lifted_index"] = "undefined"   # what NBM returned in Phase 0
        m = merge(d)
        self.assertIn("lifted_index", m["badUnits"]["HRRR"])
        self.assertTrue(all(h["values"]["lifted_index"] is None for h in m["hours"]))

    def test_hrrr_still_returns_500hpa_wind(self):
        # spike/MODELS.md: the docs say this isn't offered for HRRR; it is. Fail loudly if not.
        hours = merge(load("open_meteo_hrrr.json"))["hours"]
        self.assertTrue(all(h["values"]["wind_speed_500hPa"] is not None for h in hours))


class StateAndBudget(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name) / "weather-sentry"

    def tearDown(self):
        self.tmp.cleanup()

    def test_service_outage_and_recovery(self):
        feed = FakeFeed()
        feed.alerts = {"features": []}
        refresh(self.dir, [HOME], now=NOON, fetch=feed)
        feed.fail = {"api.weather.gov": FeedError(502, 900)}
        for elapsed in (300, 650):
            snap = refresh(self.dir, [HOME], now=NOON + elapsed, fetch=feed)
            layer = snap["locations"][0]["alerts"]
            self.assertEqual(layer["fetchedAt"], NOON)
            self.assertEqual(layer["issue"], {"kind": "service", "retryAt": NOON + 1200})
            self.assertEqual(snap["pill"]["kind"], "nodata")
            self.assertEqual(snap["notify"], [])
        moved = refresh(self.dir, [dict(HOME, lat=39)], now=NOON + 700, fetch=feed)
        self.assertNotIn("issue", moved["locations"][0]["alerts"])
        feed.fail = {}
        recovered = refresh(self.dir, [HOME], now=NOON + 1201, fetch=feed)
        self.assertNotIn("issue", recovered["locations"][0]["alerts"])
        self.assertEqual(recovered["locations"][0]["alerts"]["status"], "ok")
        self.assertNotEqual(recovered["pill"]["kind"], "nodata")

    def test_first_poll_failure_reasons_and_shared_delay(self):
        for code, kind in [(0, "connection"), (-1, "invalid"), (403, "failed"),
                           (429, "limited"), (503, "service")]:
            with self.subTest(code=code):
                snap = refresh(self.dir / str(code), [HOME], now=NOON,
                               fetch=FakeFeed(fail={"api.weather.gov": FeedError(code)}))
                layer = snap["locations"][0]["alerts"]
                self.assertIsNone(layer["fetchedAt"])
                self.assertEqual(layer["issue"], {"kind": kind, "retryAt": NOON + 30})
                self.assertEqual(snap["pill"]["kind"], "nodata")

    def test_malformed_refresh_keeps_previous_watch_until_stale(self):
        feed = FakeFeed()
        feed.alerts = watch_feed()
        refresh(self.dir, [HOME], now=NOON, fetch=feed)
        feed.alerts = {"features": None}
        snap = refresh(self.dir, [HOME], now=NOON + 61, fetch=feed)
        self.assertEqual(snap["pill"]["text"], "Tornado Watch")
        self.assertEqual(snap["locations"][0]["alerts"]["issue"]["kind"], "invalid")
        self.assertEqual(snap["locations"][0]["alerts"]["fetchedAt"], NOON)
        snap = refresh(self.dir, [HOME], now=NOON + 601, fetch=feed)
        self.assertEqual(snap["pill"]["kind"], "nodata")
        self.assertEqual(snap["locations"][0]["alerts"]["status"], "stale")

    def test_expired_and_cancelled_alerts_leave_all_views(self):
        feed = FakeFeed()
        feed.alerts = watch_feed()
        watch = feed.alerts["features"][0]["properties"]
        watch["expires"] = "2026-12-06T08:00:15-06:00"
        feed.alerts["features"].append({"properties": dict(watch, id="cancel", messageType="Cancel")})
        first = refresh(self.dir, [HOME], now=NOON, fetch=feed)
        self.assertEqual(len(first["locations"][0]["alerts"]["data"]["alerts"]), 1)
        later = refresh(self.dir, [HOME], now=NOON + 15, fetch=feed)
        self.assertEqual(later["locations"][0]["alerts"]["data"]["alerts"], [])
        self.assertNotEqual(later["pill"]["kind"], "alert")
        self.assertEqual(later["notify"], [])

    def test_snapshot_and_permissions(self):
        snap = refresh(self.dir, [HOME], now=NOON, fetch=FakeFeed())
        self.assertEqual(stat.S_IMODE(os.stat(self.dir).st_mode), 0o700)
        for p in [self.dir / "snapshot.json", self.dir / "budget.json", *self.dir.glob("cache/*.json")]:
            self.assertEqual(stat.S_IMODE(os.stat(p).st_mode), 0o600, p)
        loc = snap["locations"][0]
        self.assertEqual(loc["alerts"]["status"], "ok")
        self.assertEqual(loc["spc"]["days"][0]["data"]["cat"]["labels"], ["Enhanced Risk"])
        self.assertEqual(loc["wpc"]["data"]["labels"], ["Slight (At Least 15%)"])
        self.assertEqual(loc["ingredients"]["status"], "ok")
        texts = [s for h in loc["ingredients"]["hazards"] for s in h["sentences"]]
        self.assertIn("Very moist air: 1.94 in of precipitable water at 8 AM. "
                      "(HRRR 11Z run, 6 Dec)", texts)

    def test_only_warnings_and_watches_notify(self):
        snap = refresh(self.dir, [HOME], now=NOON, fetch=FakeFeed())
        alerts = {a["id"]: a for a in snap["locations"][0]["alerts"]["data"]["alerts"]}
        ids = [n["alertId"] for n in snap["notify"]]
        events = sorted(alerts[i]["event"] for i in ids)
        # 3 warnings + 2 watches; the third Flood Watch in the fixture is a Cancel
        self.assertEqual(events, ["Flash Flood Warning"] * 3 + ["Flood Watch"] * 2)
        self.assertTrue(all(alerts[i]["messageType"] != "Cancel" for i in ids))

    def test_advisories_and_statements_never_notify(self):
        doc = copy.deepcopy(load("nws_alerts.json"))
        for f, event in zip(doc["features"], ["Wind Advisory", "Special Weather Statement",
                                              "Hazardous Weather Outlook", "Flood Advisory",
                                              "Dense Fog Advisory", "Severe Weather Statement"]):
            f["properties"]["event"] = event
        feed = FakeFeed()
        feed.alerts = doc
        snap = refresh(self.dir, [HOME], now=NOON, fetch=feed)
        # The first fixture entry is a cancellation, even after changing its event name.
        self.assertEqual(len(snap["locations"][0]["alerts"]["data"]["alerts"]), 5)
        self.assertEqual(snap["notify"], [])

    def test_no_requests_while_cache_is_fresh(self):
        feed = FakeFeed()
        refresh(self.dir, [HOME], now=NOON, fetch=feed)
        first = len(feed.calls)
        self.assertEqual(first, sum(s["requests"] for s in SOURCES.values()))   # 15 for one place
        refresh(self.dir, [HOME], now=NOON + 59, fetch=feed)
        self.assertEqual(len(feed.calls), first)

    def test_new_watch_immediately_changes_the_next_poll(self):
        feed = FakeFeed()
        feed.alerts = {"features": []}
        refresh(self.dir, [HOME], now=NOON, fetch=feed)
        feed.alerts = watch_feed()
        for elapsed, count in ((299, 1), (300, 2), (359, 2), (360, 3)):
            refresh(self.dir, [HOME], now=NOON + elapsed, fetch=feed)
            self.assertEqual(sum("api.weather.gov" in u for u in feed.calls), count)

    def test_expired_or_cancelled_watches_do_not_accelerate_polling(self):
        cancelled = {"isWatch": True, "messageType": "Cancel"}
        expired = {"isWatch": True, "ends": "2026-12-06T07:59:59-06:00"}
        self.assertEqual(alert_interval({"data": {"alerts": [cancelled, expired]}}, NOON), 300)
        warning = {"isWarning": True, "messageType": "Alert"}
        self.assertEqual(alert_interval({"data": {"alerts": [cancelled, expired, warning]}}, NOON), 120)

    def test_shared_retry_after_blocks_other_locations(self):
        second = dict(HOME, id="second", lat=40)
        feed = FakeFeed(fail={"api.weather.gov": FeedError(429, 120)})
        for elapsed in (0, 30, 60, 119):
            refresh(self.dir, [HOME, second], now=NOON + elapsed, fetch=feed)
        self.assertEqual(sum("api.weather.gov" in u for u in feed.calls), 1)
        refresh(self.dir, [HOME, second], now=NOON + 120, fetch=feed)
        self.assertEqual(sum("api.weather.gov" in u for u in feed.calls), 2)

    def test_watch_is_polled_between_slow_outlook_requests(self):
        now = NOON
        fetches = []
        feed = FakeFeed()
        feed.alerts = watch_feed()

        def slow_feed(url, **kwargs):
            nonlocal now
            if "api.weather.gov" in url:
                fetches.append(("nws", now))
            else:
                fetches.append(("outlook", now))
                now += 30
            return feed(url, **kwargs)

        def sent(snapshot, at):
            self.assertEqual(snapshot["locations"][0]["alerts"]["status"], "ok")
            fetches.append(("send", at))

        with patch("worker.sentry.time.time", side_effect=lambda: now):
            refresh(self.dir, [HOME], fetch=slow_feed, on_alerts=sent)
        self.assertEqual(fetches[:7], [
            ("nws", NOON), ("send", NOON), ("outlook", NOON), ("outlook", NOON + 30),
            ("nws", NOON + 60), ("send", NOON + 60), ("outlook", NOON + 60),
        ])

    def test_next_watch_poll_tracks_the_end_of_the_previous_request(self):
        now = NOON
        feed = FakeFeed()
        feed.alerts = watch_feed()

        def fetch(url, **kwargs):
            nonlocal now
            if "api.weather.gov" in url:
                now += 4
            return feed(url, **kwargs)

        with patch("worker.sentry.time.time", side_effect=lambda: now):
            _, next_poll = _refresh(self.dir, [HOME], None, fetch, "us", None)
        self.assertEqual(next_poll, NOON + 64)
        self.assertGreaterEqual(SOURCES["nws_alerts"]["cap"], 86400 // SOURCES["nws_alerts"]["ttl_watch"])

    def test_budget_survives_restart(self):
        feed = FakeFeed()
        refresh(self.dir, [HOME], now=NOON, fetch=feed)
        (self.dir / "cache" / "home" / "nws_alerts.json").unlink()   # cache gone, budget still on disk
        refresh(self.dir, [HOME], now=NOON + 30, fetch=feed)
        self.assertEqual(sum("api.weather.gov" in u for u in feed.calls), 1)

    def test_retry_after_is_honoured(self):
        feed = FakeFeed(fail={"api.weather.gov": FeedError(429, 900)})
        snap = refresh(self.dir, [HOME], now=NOON, fetch=feed)
        self.assertEqual(snap["locations"][0]["alerts"]["status"], "missing")
        refresh(self.dir, [HOME], now=NOON + 600, fetch=feed)
        self.assertEqual(sum("api.weather.gov" in u for u in feed.calls), 1)
        refresh(self.dir, [HOME], now=NOON + 901, fetch=feed)
        self.assertEqual(sum("api.weather.gov" in u for u in feed.calls), 2)

    def test_backoff_20s_to_10min(self):
        b = Budget(self.dir.parent, {"x": 1000})
        delays = [b.failure("x", 0, 0) for _ in range(8)]
        self.assertEqual(delays, list(BACKOFF_SECONDS) + [600, 600])
        b.success("x")
        self.assertEqual(b.failure("x", 0, 0), 20)

    def test_daily_cap(self):
        b = Budget(self.dir.parent, {"x": 2})
        b.spend("x", 0, 0, requests=2)
        self.assertFalse(b.allowed("x", 1))
        self.assertTrue(b.allowed("x", 86400 + 1))   # next UTC day

    def test_stale_model_data_is_shown_as_stale(self):
        refresh(self.dir, [HOME], now=NOON, fetch=FakeFeed())
        later = NOON + 4 * 3600
        snap = refresh(self.dir, [HOME], now=later,
                       fetch=FakeFeed(fail={"open-meteo": FeedError(0)}))
        ing = snap["locations"][0]["ingredients"]
        self.assertEqual(ing["status"], "stale")
        self.assertTrue(all(i["value"] is None for h in ing["hazards"] for i in h["ingredients"]))
        self.assertTrue(all(h["sentences"] == [] for h in ing["hazards"]))
        self.assertIsNone(ing["timeline"])

    def test_lock_is_exclusive(self):
        self.dir.mkdir(mode=0o700)
        a, b = WorkerLock(self.dir), WorkerLock(self.dir)
        self.assertTrue(a.acquire())
        self.assertFalse(b.acquire())
        a.release()
        self.assertTrue(b.acquire())
        b.release()

    def test_cache_for_another_point_is_ignored(self):
        refresh(self.dir, [HOME], now=NOON, fetch=FakeFeed())
        snap = refresh(self.dir, [dict(HOME, lat=40.0, lon=-90.0)], now=NOON + 30, fetch=FakeFeed())
        self.assertEqual(snap["locations"][0]["alerts"]["status"], "missing")   # old point not reused


def watch_feed():
    return {"features": [{"properties": {
        "id": "urn:test:watch", "event": "Tornado Watch", "status": "Actual", "messageType": "Alert",
        "ends": "2026-12-06T18:00:00-06:00",
    }}]}


if __name__ == "__main__":
    unittest.main(verbosity=2)
