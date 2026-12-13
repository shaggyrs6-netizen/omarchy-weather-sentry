#!/usr/bin/env python3
"""v2.1 winter: the WSSI KMZ reader, the winter rules and card, and the 8 December 2026
North Cascades replay (WSSI MODERATE; HRRR 16Z run)."""

import io
import json
import sys
import unittest
import zipfile
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from rules import hazards  # noqa: E402
from rules.engine import evaluate, evaluate_rule, render  # noqa: E402
from rules.table import RULES_BY_ID  # noqa: E402
from rules.units import fmt  # noqa: E402
from worker.derived import add_derived  # noqa: E402
from worker.kml import parse_wssi  # noqa: E402
from worker.models import merge  # noqa: E402
from worker.net import FeedError  # noqa: E402
from worker.sentry import build_location, ingredient_window  # noqa: E402

FX = ROOT / "tests" / "fixtures" / "2026-12-08-winter"
CASCADES = (48.2901, -120.9027)       # inside today's MODERATE area
MARIAS = (48.1174, -112.9917)         # EXTREME core inside a MODERATE area
MT_JULIET = (36.19, -86.52)           # no WSSI area
RUN = "HRRR 16Z run, 8 Dec"


def kmz(kml_text, extra_members=0):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("doc.kml", kml_text)
        for i in range(extra_members):
            z.writestr(f"x{i}.txt", "x")
    return buf.getvalue()


def placemark(impact, outer, holes=()):
    ring = lambda pts: " ".join(f"{x},{y},0" for x, y in pts)
    inner = "".join(f"<innerBoundaryIs><LinearRing><coordinates>{ring(h)}</coordinates>"
                    f"</LinearRing></innerBoundaryIs>" for h in holes)
    return (f"<Placemark><name>{impact}</name><ExtendedData>"
            f"<Data name='IMPACT'><value>{impact}</value></Data>"
            f"<Data name='ISSUE_TIME'><value>16Z 2026/12/08</value></Data>"
            f"<Data name='START_TIME'><value>12Z 2026/12/08</value></Data>"
            f"<Data name='END_TIME'><value>12Z 2026/12/09</value></Data></ExtendedData>"
            f"<Polygon><outerBoundaryIs><LinearRing><coordinates>{ring(outer)}</coordinates>"
            f"</LinearRing></outerBoundaryIs>{inner}</Polygon></Placemark>")


def doc(*marks):
    return ("<?xml version='1.0' encoding='UTF-8'?><kml xmlns='http://www.opengis.net/kml/2.2'>"
            "<Document>" + "".join(marks) + "</Document></kml>")


SQUARE = [(-100, 40), (-90, 40), (-90, 50), (-100, 50), (-100, 40)]
HOLE = [(-96, 44), (-94, 44), (-94, 46), (-96, 46), (-96, 44)]


class WssiReader(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.live = parse_wssi((FX / "wssi_day1.kmz").read_bytes(),
                              {"cascades": CASCADES, "marias": MARIAS, "mtj": MT_JULIET})

    def test_live_file_labels_verbatim_highest_first(self):
        self.assertEqual(self.live["cascades"]["labels"], ["MODERATE"])
        self.assertEqual(self.live["marias"]["labels"], ["EXTREME", "MODERATE"])
        self.assertEqual(self.live["mtj"]["labels"], [])

    def test_live_file_times_verbatim(self):
        w = self.live["cascades"]
        self.assertEqual((w["issued"], w["start"], w["end"], w["valid"]),
                         ("16Z 2026/12/08", "12Z 2026/12/08", "12Z 2026/12/09", "Day 1"))

    def test_hole_is_outside(self):
        data = kmz(doc(placemark("MAJOR", SQUARE, [HOLE])))
        r = parse_wssi(data, {"in": (42, -98), "hole": (45, -95), "out": (30, -95)})
        self.assertEqual([r[k]["labels"] for k in ("in", "hole", "out")], [["MAJOR"], [], []])

    def test_unknown_label_shown_after_known_ones(self):
        data = kmz(doc(placemark("NEW CATEGORY", SQUARE), placemark("MINOR", SQUARE)))
        self.assertEqual(parse_wssi(data, {"p": (42, -98)})["p"]["labels"], ["MINOR", "NEW CATEGORY"])

    def test_bad_files_are_feed_errors(self):
        for bad in (b"not a zip", kmz("<kml><unclosed>"), kmz(doc(), extra_members=4)):
            with self.subTest(bad=bad[:20]), self.assertRaises(FeedError):
                parse_wssi(bad, {"p": (42, -98)})

    def test_markup_in_labels_is_data(self):
        data = kmz(doc(placemark("&lt;b&gt;MAJOR&lt;/b&gt;", SQUARE)))
        self.assertEqual(parse_wssi(data, {"p": (42, -98)})["p"]["labels"], ["<b>MAJOR</b>"])


class WinterUnits(unittest.TestCase):
    def test_formats(self):
        self.assertEqual(fmt(2.54, "snow"), "1.0 in")
        self.assertEqual(fmt(2.54, "snow", "metric"), "2.5 cm")
        self.assertEqual(fmt(0.01, "depth"), "0.4 in")
        self.assertEqual(fmt(0.49, "depth", "metric"), "49 cm")
        self.assertEqual(fmt(-17.78, "temp"), "0 °F")
        self.assertEqual(fmt(-2.3, "temp", "metric"), "-2 °C")
        self.assertEqual((fmt(1, "hours"), fmt(4, "hours")), ("1 hour", "4 hours"))


def hour(time, model="HRRR", run="2026-12-08T16:00Z", **values):
    return {"time": time, "model": model, "run": run, "values": values}


class WinterRules(unittest.TestCase):
    def test_twelve_hour_window_excludes_previous_hour_and_incomplete_totals(self):
        now = datetime.fromisoformat("2026-12-08T10:00:00-08:00").timestamp()
        hours = [hour(f"2026-12-08T{i:02}:00:00-08:00", snowfall=0.4, categorical_freezing_rain=1)
                 for i in range(9, 23)]
        for offset in (0, 1800):
            window = ingredient_window(hours, now + offset)
            self.assertEqual(len(window), 12)
            self.assertEqual(evaluate_rule(RULES_BY_ID["winter.snow_total"], window)["status"], "quiet")
        hours[1]["values"]["snowfall"] = 20  # hour ending at 10 am is already past
        cache = {"open_meteo": {"fetchedAt": now, "data": {"hours": hours}}}
        loc = {"name": "Example", "id": "home", "lat": 40, "lon": -100}
        def winter_card():
            return build_location(loc, cache, now)["ingredients"]["hazards"][4]
        self.assertEqual(winter_card()["ingredients"][1]["value"], "1.9 in")
        hours[2]["values"]["snowfall"] = 20
        hours[3]["values"].update(snowfall=None, categorical_freezing_rain=None)
        card = winter_card()
        self.assertIsNone(card["ingredients"][1]["value"])
        self.assertIsNone(card["ingredients"][3]["value"])
        self.assertFalse(any("Snow adds up" in text for text in card["sentences"]))

    def test_snow_total_adds_up_and_names_every_run(self):
        hours = [hour("2026-12-08T10:00:00-08:00", snowfall=3.0),
                 hour("2026-12-08T11:00:00-08:00", model="GFS", run=None, snowfall=3.0)]
        hours.extend(hour(f"2026-12-08T{i}:00:00-08:00", model="GFS", run=None, snowfall=0)
                     for i in range(12, 22))
        rule = RULES_BY_ID["winter.snow_total"]
        text = render(rule, evaluate_rule(rule, hours))
        self.assertEqual(text, "Snow adds up in the model: 2.4 in over the next 12 hours. "
                               "(HRRR 16Z run, 8 Dec and GFS, run time not stated)")

    def test_heavy_snow_sentence(self):
        rule = RULES_BY_ID["winter.snow_rate"]
        r = evaluate_rule(rule, [hour("2026-12-08T19:00:00-08:00", snowfall=5.08)])
        self.assertEqual(render(rule, r), f"Heavy snow in the model: 2.0 in of snow in the hour ending 7 PM. ({RUN})")

    def test_cold_uses_the_lowest_hour(self):
        hours = [hour("2026-12-08T18:00:00-08:00", apparent_temperature=-10.0),
                 hour("2026-12-08T23:00:00-08:00", apparent_temperature=-20.0)]
        rule = RULES_BY_ID["winter.feels_like_cold"]
        self.assertEqual(render(rule, evaluate_rule(rule, hours)),
                         f"Very cold air in the model: it feels like -4 °F at 11 PM. ({RUN})")

    def test_totals_never_put_a_mark_on_the_timeline(self):
        hours = add_derived([hour("2026-12-08T10:00:00-08:00", snowfall=6.0)])
        res = evaluate(hours)
        tl = hazards.timeline(hours, res, {"status": "missing"})
        self.assertNotIn("Snow total", [m["label"] for m in tl["marks"]])
        self.assertIn("Heavy snow", [m["label"] for m in tl["marks"]])


class CascadesReplay(unittest.TestCase):
    """8 Dec 2026, 10:30 PST: WSSI MODERATE; HRRR shows freezing rain 6 PM to 9 PM."""

    @classmethod
    def setUpClass(cls):
        run = json.loads((FX / "hrrr_meta.json").read_text())["last_run_initialisation_time"]
        m = merge(json.loads((FX / "open_meteo_hrrr.json").read_text()),
                  json.loads((FX / "open_meteo_gfs.json").read_text()), run)
        now = datetime.fromisoformat("2026-12-08T10:30:00-08:00").timestamp()
        cls.hours = add_derived(ingredient_window(m["hours"], now))
        cls.results = evaluate(cls.hours)
        wssi = parse_wssi((FX / "wssi_day1.kmz").read_bytes(), {"k": CASCADES})["k"]
        cards = hazards.build(cls.hours, cls.results, {"status": "missing"}, {"status": "missing"},
                              "us", {"status": "ok", "fetchedAt": 0, "data": wssi})
        cls.card = next(c for c in cards if c["id"] == "winter")

    def test_rules(self):
        status = {r["id"]: r["status"] for r in self.results if r["group"] == "winter"}
        self.assertEqual(status, {"winter.snow_rate": "quiet", "winter.snow_total": "quiet",
                                  "winter.freezing_rain": "fires", "winter.feels_like_cold": "quiet"})

    def test_card(self):
        self.assertEqual(self.card["official"]["labels"], ["MODERATE"])
        self.assertEqual(self.card["sentences"], [f"Freezing rain in the model at 6 PM. ({RUN})"])
        got = {i["label"]: (i["value"], i["time"]) for i in self.card["ingredients"]}
        self.assertEqual(got, {
            "Snowfall in one hour": ("0.4 in", "3 PM"),
            "Snowfall, next 12 hours": ("0.5 in", None),
            "Snow on the ground": ("0.4 in", "12 PM"),
            "Hours with freezing rain": ("4 hours", None),
            "Lowest temperature": ("28 °F", "10 PM"),
            "Lowest feels-like temperature (Open-Meteo)": ("18 °F", "7 PM"),
        })
        self.assertTrue(all(i["model"] == RUN for i in self.card["ingredients"]))

    def test_models_disagree_on_snow_depth_and_each_is_labelled(self):
        # Over the full 48 hours, HRRR peaks at 5 cm on the ground and the later GFS hours
        # at 49 cm. Each hour keeps its own model label, so the panel never mixes them.
        run = json.loads((FX / "hrrr_meta.json").read_text())["last_run_initialisation_time"]
        allh = merge(json.loads((FX / "open_meteo_hrrr.json").read_text()),
                     json.loads((FX / "open_meteo_gfs.json").read_text()), run)["hours"]
        peak = {}
        for h in allh:
            peak[h["model"]] = max(peak.get(h["model"], 0), h["values"]["snow_depth"] or 0)
        self.assertEqual(peak, {"HRRR": 0.05, "GFS": 0.49})
        self.assertEqual({h["model"] for h in self.hours}, {"HRRR"})   # the 12-hour window

    def test_no_wind_chill_or_heat_index_anywhere(self):
        for rule in RULES_BY_ID.values():
            self.assertNotRegex(" ".join(rule.needs), "wind_chill|heat_index")
            self.assertNotRegex(rule.template.lower(), "wind chill|heat index")


class WinterDemo(unittest.TestCase):
    def test_winter_replay_snapshot(self):
        from worker.sentry import winter_demo_snapshot
        s = winter_demo_snapshot(real_now=2_000_000_000)
        loc = s["locations"][0]
        self.assertEqual(loc["wssi"]["days"][0]["data"]["labels"], ["MODERATE"])
        self.assertEqual(loc["wssi"]["days"][1]["status"], "missing")
        self.assertEqual(s["pill"]["kind"], "nodata")      # no NWS alerts saved: never quiet
        self.assertEqual(s["notify"], [])
        self.assertAlmostEqual(loc["wssi"]["days"][0]["fetchedAt"], 2_000_000_000 - 600)


if __name__ == "__main__":
    unittest.main(verbosity=2)
