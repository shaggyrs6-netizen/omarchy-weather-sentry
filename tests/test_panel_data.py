#!/usr/bin/env python3
"""Phase 2 data tests: saved locations, the bar pill, hazard cards, timeline, demo."""

import contextlib
import io
import json
import os
import stat
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))
from rules.hazards import HAZARDS  # noqa: E402
from rules.table import RULES  # noqa: E402
from test_worker import HOME, NOON, FakeFeed  # noqa: E402
from worker import locations, sources, summary  # noqa: E402
from worker.sentry import SOURCES, demo_snapshot, main, refresh  # noqa: E402

NASHVILLE = {"id": "nashville", "name": "Nashville", "lat": 36.16, "lon": -86.78}
OREGON = {"id": "oregon", "name": "Bend", "lat": 44.06, "lon": -121.31}


class Tmp(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name) / "weather-sentry"
        self.dir.mkdir(mode=0o700)

    def tearDown(self):
        self.tmp.cleanup()


class Locations(Tmp):
    def test_set_three_then_refuse_a_fourth(self):
        locations.set_slot(self.dir, 1, "Home", 36.19, -86.52)
        locations.set_slot(self.dir, 2, "Office", 36.16, -86.78)
        locations.set_slot(self.dir, 3, "Lake House", 36.0, -85.0)
        self.assertEqual([x["id"] for x in locations.load(self.dir)], ["home", "office", "lake-house"])
        with self.assertRaises(ValueError):
            locations.set_slot(self.dir, 4, "Too many", 35.0, -85.0)
        self.assertEqual(stat.S_IMODE(os.stat(self.dir / "locations.json").st_mode), 0o600)

    def test_slots_fill_in_order(self):
        with self.assertRaises(ValueError):
            locations.set_slot(self.dir, 2, "Office", 36.16, -86.78)   # no home yet

    def test_bad_names_and_coordinates_refused(self):
        for name, lat, lon in (("<b>Home</b>", 36, -86), ("", 36, -86), ("x" * 25, 36, -86),
                               ("Home", 91, -86), ("Home", 36, -181)):
            with self.subTest(name=name, lat=lat, lon=lon), self.assertRaises(ValueError):
                locations.set_slot(self.dir, 1, name, lat, lon)

    def test_home_cannot_be_removed(self):
        locations.set_slot(self.dir, 1, "Home", 36.19, -86.52)
        locations.set_slot(self.dir, 2, "Office", 36.16, -86.78)
        with self.assertRaises(ValueError):
            locations.remove_slot(self.dir, 1)
        locations.remove_slot(self.dir, 2)
        self.assertEqual(len(locations.load(self.dir)), 1)

    def test_tampered_file_is_filtered(self):
        (self.dir / "locations.json").write_text(json.dumps({"locations": [
            HOME, HOME, {"id": "x", "name": "Bad", "lat": "36", "lon": -86},
            NASHVILLE, OREGON, dict(OREGON, id="fourth")]}))
        os.chmod(self.dir / "locations.json", 0o600)
        self.assertEqual([x["id"] for x in locations.load(self.dir)], ["home", "nashville", "oregon"])

    def test_cli_set_and_list(self):
        sd = ["--state-dir", str(self.dir)]
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            self.assertEqual(main(["locations", "set", "--slot", "1", "--name", "Home",
                                   "--lat", "36.19", "--lon", "-86.52", *sd]), 0)
            self.assertEqual(main(["locations", "remove", "--slot", "1", *sd]), 2)
        self.assertEqual(out.getvalue().splitlines()[0], "1. Home (home): 36.19, -86.52")
        self.assertIn("only locations 2 and 3", err.getvalue())


class MultiLocationFetch(Tmp):
    def test_national_files_fetched_once_for_three_places(self):
        feed = FakeFeed()
        snap = refresh(self.dir, [HOME, NASHVILLE, OREGON], now=NOON, fetch=feed)
        spc = [u for u in feed.calls if "spc.noaa.gov" in u]
        self.assertEqual(len(spc), 10)                      # day 1: 4, day 2: 4, day 3: 2
        self.assertEqual(len(set(spc)), 10)
        self.assertEqual(sum("api.weather.gov" in u for u in feed.calls), 1)
        self.assertEqual([loc["alerts"]["status"] for loc in snap["locations"]], ["ok", "missing", "missing"])
        refresh(self.dir, [HOME, NASHVILLE, OREGON], now=NOON + 29, fetch=feed)
        self.assertEqual(sum("api.weather.gov" in u for u in feed.calls), 1)
        refresh(self.dir, [HOME, NASHVILLE, OREGON], now=NOON + 30, fetch=feed)
        snap = refresh(self.dir, [HOME, NASHVILLE, OREGON], now=NOON + 60, fetch=feed)
        self.assertEqual(sum("api.weather.gov" in u for u in feed.calls), 3)
        self.assertEqual([loc["alerts"]["status"] for loc in snap["locations"]], ["ok", "ok", "ok"])
        self.assertEqual(sum("eromap" in u for u in feed.calls), 1)        # rainfall outlook
        wssi = [u for u in feed.calls if "/wssi/" in u]
        self.assertEqual(sorted(wssi), [sources.wssi_url(d) for d in (1, 2, 3)])   # once per day
        cats = [loc["spc"]["days"][0]["data"]["cat"]["labels"] for loc in snap["locations"]]
        self.assertEqual(cats[0], ["Enhanced Risk"])
        self.assertEqual(cats[2], [])                       # Oregon is outside every polygon

    def test_new_location_triggers_national_refetch(self):
        feed = FakeFeed()
        refresh(self.dir, [HOME], now=NOON, fetch=feed)
        before = sum("spc.noaa.gov" in u for u in feed.calls)
        snap = refresh(self.dir, [HOME, NASHVILLE], now=NOON + 4000, fetch=feed)
        self.assertGreater(sum("spc.noaa.gov" in u for u in feed.calls), before)
        self.assertEqual(snap["locations"][1]["spc"]["days"][0]["status"], "ok")

    def test_requests_per_day_within_open_meteo_free_tier(self):
        # Worst case: an alert all day, three places -> half-hourly model refreshes.
        per_day = 3 * (86400 // SOURCES["open_meteo"]["ttl_active"]) * SOURCES["open_meteo"]["requests"]
        self.assertLessEqual(per_day, 3 * SOURCES["open_meteo"]["cap"])
        self.assertLess(per_day, 10_000)                    # Open-Meteo free daily limit

    def test_no_locations_is_configure(self):
        feed = FakeFeed()
        snap = refresh(self.dir, [], now=NOON, fetch=feed)
        self.assertEqual(feed.calls, [])
        self.assertEqual((snap["state"], snap["pill"]["kind"]), ("configure", "configure"))


def loc(alerts=None, status="ok", cat=None, spc_status="ok", name="Home", lid="home",
        wssi=None, wssi_status="ok"):
    return {"id": lid, "name": name,
            "alerts": {"status": status, "data": {"alerts": alerts or []} if status == "ok" else None},
            "spc": {"days": [{"day": 1, "status": spc_status,
                              "data": {"cat": {"labels": cat or []}} if spc_status == "ok" else None}]},
            "wssi": {"days": [{"day": 1, "status": wssi_status,
                               "data": {"labels": wssi or []} if wssi_status == "ok" else None}]}}


def alert(event, severity="Severe", message_type="Alert"):
    return {"id": event, "event": event, "severity": severity, "messageType": message_type}


class Pill(unittest.TestCase):
    def test_warning_beats_watch_and_outlook(self):
        p = summary.pill([loc([alert("Flood Watch"), alert("Flash Flood Warning")], cat=["High Risk"])])
        self.assertEqual((p["kind"], p["level"], p["text"]), ("alert", "warning", "Flash Flood Warning"))

    def test_highest_across_locations(self):
        p = summary.pill([loc([alert("Flood Watch")]),
                          loc([alert("Tornado Warning", "Extreme")], name="Office", lid="office")])
        self.assertEqual((p["text"], p["locationName"]), ("Tornado Warning", "Office"))

    def test_severity_then_location_order_breaks_ties(self):
        p = summary.pill([loc([alert("Severe Thunderstorm Warning", "Severe")]),
                          loc([alert("Tornado Warning", "Extreme")], lid="b", name="B")])
        self.assertEqual(p["text"], "Tornado Warning")
        p = summary.pill([loc([alert("Flood Warning")]), loc([alert("Flash Flood Warning")], lid="b", name="B")])
        self.assertEqual(p["locationId"], "home")

    def test_cancellations_ignored(self):
        p = summary.pill([loc([alert("Tornado Warning", message_type="Cancel")], cat=["Slight Risk"])])
        self.assertEqual((p["kind"], p["text"]), ("outlook", "Slight Risk"))

    def test_outlook_verbatim_highest_category(self):
        p = summary.pill([loc(cat=["Marginal Risk"]), loc(cat=["Enhanced Risk"], lid="b", name="B")])
        self.assertEqual((p["kind"], p["text"], p["locationId"]), ("outlook", "Enhanced Risk", "b"))

    def test_general_thunder_is_quiet(self):
        self.assertEqual(summary.pill([loc(cat=["General Thunderstorms Risk"])])["kind"], "quiet")

    def test_missing_alerts_never_quiet(self):
        p = summary.pill([loc(), loc(status="stale", lid="b", name="B")])
        self.assertEqual((p["kind"], p["locationName"]), ("nodata", "B"))

    def test_alert_still_shown_when_another_place_has_no_data(self):
        p = summary.pill([loc(status="missing"), loc([alert("Flood Watch")], lid="b", name="B")])
        self.assertEqual(p["text"], "Flood Watch")

    def test_quiet_says_when_outlook_missing(self):
        p = summary.pill([loc(spc_status="missing")])
        self.assertEqual(p, {"kind": "quiet", "outlookMissing": True})
        self.assertEqual(summary.pill([loc(wssi_status="stale")]), {"kind": "quiet", "outlookMissing": True})
        self.assertEqual(summary.pill([loc()]), {"kind": "quiet", "outlookMissing": False})

    def test_winter_severity_after_alerts_and_spc(self):
        p = summary.pill([loc(wssi=["MAJOR", "MODERATE"])])
        self.assertEqual((p["kind"], p["source"], p["text"]), ("outlook", "wssi", "MAJOR"))
        self.assertEqual(summary.pill([loc(cat=["Marginal Risk"], wssi=["EXTREME"])])["source"], "spc")
        self.assertEqual(summary.pill([loc([alert("Flood Watch")], wssi=["EXTREME"])])["kind"], "alert")

    def test_winter_severity_highest_across_places(self):
        p = summary.pill([loc(wssi=["MINOR"]), loc(wssi=["MAJOR"], lid="b", name="Pass")])
        self.assertEqual((p["text"], p["locationName"]), ("MAJOR", "Pass"))

    def test_winter_weather_area_alone_is_quiet(self):
        self.assertEqual(summary.pill([loc(wssi=["WINTER WEATHER AREA"])])["kind"], "quiet")

    def test_snapshot_without_wssi_still_works(self):
        old = loc()
        del old["wssi"]
        self.assertEqual(summary.pill([old]), {"kind": "quiet", "outlookMissing": True})


class HazardCards(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.snap = demo_snapshot(real_now=2_000_000_000)
        cls.home = cls.snap["locations"][0]

    def test_every_rule_belongs_to_a_hazard(self):
        used = {r for hz in HAZARDS for r in hz.rules}
        self.assertEqual(used, {r.id for r in RULES})

    def test_six_cards_in_order(self):
        self.assertEqual([h["id"] for h in self.home["ingredients"]["hazards"]],
                         ["tornado", "hail", "wind", "flood", "winter", "heatcold"])

    def test_official_labels_verbatim(self):
        cards = {h["id"]: h for h in self.home["ingredients"]["hazards"]}
        self.assertEqual(cards["tornado"]["official"]["labels"],
                         ["2% Tornado Risk", "Tornado Conditional Intensity Group 1 Risk"])
        self.assertEqual(cards["wind"]["official"]["labels"], ["15% Wind Risk"])

    def test_ingredients_have_units_time_and_model(self):
        tornado = self.home["ingredients"]["hazards"][0]
        cape = tornado["ingredients"][0]
        self.assertEqual((cape["value"], cape["time"], cape["model"]),
                         ("420 J/kg", "1 PM", "HRRR, run time not stated"))
        shear = tornado["ingredients"][3]
        self.assertTrue(shear["model"].startswith("derived from HRRR"))

    def test_zero_peak_has_no_time(self):
        rain = self.home["ingredients"]["hazards"][3]["ingredients"][1]
        self.assertEqual((rain["value"], rain["time"]), ("0.00 in", None))

    def test_missing_model_data_reads_as_missing(self):
        nash = self.snap["locations"][1]
        self.assertEqual(nash["ingredients"]["status"], "missing")
        for card in nash["ingredients"]["hazards"]:
            self.assertTrue(all(i["value"] is None for i in card["ingredients"]))
            self.assertEqual(card["sentences"], [])
        # the official layer still shows
        self.assertEqual(nash["ingredients"]["hazards"][0]["official"]["labels"][0], "2% Tornado Risk")

    def test_timeline_marks_inside_window(self):
        tl = self.home["ingredients"]["timeline"]
        self.assertEqual([m["label"] for m in tl["marks"]],
                         ["Cap gone", "Moist air", "Low-level jet", "Strong cap", "Low CAPE + shear"])
        self.assertTrue(all(tl["start"] <= m["time"] <= tl["end"] for m in tl["marks"]))
        self.assertEqual(tl["outlookValid"], "2026-12-06T16:30:00+00:00")
        # SPC times are UTC; the legend shows them in the location's own time (CST).
        self.assertEqual(tl["outlookLabel"], "10:30 AM to 6 AM")
        self.assertEqual([t["label"] for t in tl["ticks"]], ["3 PM", "6 PM", "9 PM"])


class Demo(unittest.TestCase):
    def test_demo_replay(self):
        snap = demo_snapshot(real_now=2_000_000_000)
        self.assertEqual(snap["pill"]["text"], "Flash Flood Warning")
        self.assertIn("Replay", snap["demo"]["label"])
        home = snap["locations"][0]
        self.assertEqual([a["event"] for a in home["alerts"]["data"]["alerts"]],
                         ["Flash Flood Warning", "Flood Watch"])
        self.assertEqual(len(snap["notify"]), 2)
        self.assertEqual(snap["locations"][1]["alerts"]["status"], "missing")
        self.assertEqual(home["spc"]["days"][1]["status"], "missing")
        self.assertAlmostEqual(home["alerts"]["fetchedAt"], 2_000_000_000 - 60)

    def test_alert_text_is_untouched_by_the_shift(self):
        raw = json.loads((ROOT / "tests/fixtures/2026-12-06/nws_alerts.json").read_text())
        src = {f["properties"]["id"]: f["properties"] for f in raw["features"]}
        for a in demo_snapshot()["locations"][0]["alerts"]["data"]["alerts"]:
            for k in ("headline", "description", "instruction", "onset", "ends"):
                self.assertEqual(a.get(k), src[a["id"]].get(k))

    def test_snapshot_is_one_bounded_json_line(self):
        line = json.dumps(demo_snapshot(), separators=(",", ":"))
        self.assertNotIn("\n", line)
        self.assertLess(len(line), 1_000_000)


class QmlStrings(unittest.TestCase):
    def test_every_string_key_exists(self):
        import re
        catalog = json.loads((ROOT / "i18n" / "en.json").read_text())
        used = set()
        for qml in ROOT.glob("*.qml"):
            src = qml.read_text()
            used |= {k for k in re.findall(r'\.tn?\("([a-zA-Z.]+)"', src) if not k.endswith(".")}
            used |= {"tooltip." + k for k in ("configure", "error", "loading")}
        self.assertTrue(used)
        self.assertEqual(sorted(k for k in used if k not in catalog), [])

    def test_product_name_everywhere(self):
        import re
        name = "Omarchy Weather Sentry"
        manifest = json.loads((ROOT / "manifest.json").read_text())
        self.assertEqual((manifest["name"], manifest["barWidget"]["displayName"]), (name, name))
        catalog = json.loads((ROOT / "i18n" / "en.json").read_text())
        self.assertEqual(catalog["panel.title"], name)
        for key, value in catalog.items():
            if isinstance(value, str):
                self.assertNotRegex(value, r"(?<!Omarchy )Weather Sentry", key)

    def test_all_qml_text_is_plain(self):
        self.assertIn("textFormat: Text.PlainText", (ROOT / "PlainText.qml").read_text())
        for qml in ROOT.glob("*.qml"):
            src = qml.read_text()
            if qml.name == "PlainText.qml":
                continue
            with self.subTest(file=qml.name):
                self.assertNotRegex(src, r"\bText\s*\{")          # only PlainText
                self.assertNotIn("RichText", src)
                self.assertNotIn("StyledText", src)


if __name__ == "__main__":
    unittest.main(verbosity=2)
