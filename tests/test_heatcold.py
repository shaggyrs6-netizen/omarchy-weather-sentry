#!/usr/bin/env python3
"""v2.3 heat and cold: rules, the Heat and cold card, two replays for Mount Juliet from
Open-Meteo's historical HRRR (28 July 2025 heat, 22 January 2025 cold), and the
daylight-saving fix in the model merge."""

import json
import sys
import unittest
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from rules import hazards  # noqa: E402
from rules.engine import evaluate  # noqa: E402
from rules.table import RULES, RULES_BY_ID  # noqa: E402
from worker.derived import add_derived  # noqa: E402
from worker.models import merge  # noqa: E402
from worker.sentry import ingredient_window  # noqa: E402

FIX = ROOT / "tests" / "fixtures"
NO_RUN = "(HRRR, run time not stated)"


def replay(name, now_iso):
    m = merge(json.loads((FIX / name / "open_meteo_hrrr.json").read_text()))
    hours = add_derived(ingredient_window(m["hours"], datetime.fromisoformat(now_iso).timestamp()))
    res = evaluate(hours)
    cards = hazards.build(hours, res, {"status": "missing"}, {"status": "missing"}, "us",
                          {"status": "missing"})
    return hours, res, next(c for c in cards if c["id"] == "heatcold")


class HeatReplay(unittest.TestCase):
    """28 July 2025, 10 AM CDT, Mount Juliet: feels-like 108 degF, wet-bulb 83 degF."""

    @classmethod
    def setUpClass(cls):
        cls.hours, cls.res, cls.card = replay("2025-07-28-heat", "2025-07-28T10:00:00-05:00")

    def test_sentences(self):
        self.assertEqual(self.card["sentences"], [
            f"Very hot air in the model: it feels like 108 °F at 3 PM. {NO_RUN}",
            f"Hot and humid in the model: a wet-bulb temperature of 83 °F at 2 PM. {NO_RUN}",
        ])

    def test_ingredients(self):
        got = {i["label"]: (i["value"], i["time"]) for i in self.card["ingredients"]}
        self.assertEqual(got, {
            "Highest temperature": ("94 °F", "3 PM"),
            "Highest feels-like temperature (Open-Meteo)": ("108 °F", "3 PM"),
            "Highest wet-bulb temperature (Open-Meteo)": ("83 °F", "2 PM"),
            "Lowest temperature": ("84 °F", "9 AM"),
            "Lowest feels-like temperature (Open-Meteo)": ("96 °F", "8 PM"),
        })

    def test_cold_rules_quiet_in_heat(self):
        status = {r["id"]: r["status"] for r in self.res}
        self.assertEqual((status["cold.hard_freeze"], status["winter.feels_like_cold"]), ("quiet", "quiet"))

    def test_heatrisk_missing_reads_as_missing(self):
        # The replay has no HeatRisk sample for that day, so the official line is missing.
        self.assertEqual(self.card["official"]["status"], "missing")
        self.assertEqual(self.card["official"]["labels"], [])


class ColdReplay(unittest.TestCase):
    """22 January 2025, 12:30 AM CST, Mount Juliet: low 5 degF, feels-like -3 degF."""

    @classmethod
    def setUpClass(cls):
        cls.hours, cls.res, cls.card = replay("2025-01-22-cold", "2025-01-22T00:30:00-06:00")

    def test_sentences(self):
        self.assertEqual(self.card["sentences"], [
            f"Hard freeze in the model: 5 °F at 7 AM. {NO_RUN}",
            f"Very cold air in the model: it feels like -3 °F at 4 AM. {NO_RUN}",
        ])

    def test_heat_rules_quiet_in_cold(self):
        status = {r["id"]: r["status"] for r in self.res}
        self.assertEqual((status["heat.feels_like_hot"], status["heat.wet_bulb"]), ("quiet", "quiet"))

    def test_metric(self):
        m = merge(json.loads((FIX / "2025-01-22-cold" / "open_meteo_hrrr.json").read_text()))
        now = datetime.fromisoformat("2025-01-22T00:30:00-06:00").timestamp()
        hours = add_derived(ingredient_window(m["hours"], now))
        texts = [r["text"] for r in evaluate(hours, "metric") if r["status"] == "fires"]
        self.assertIn(f"Hard freeze in the model: -15 °C at 7 AM. {NO_RUN}", texts)


class DaylightSaving(unittest.TestCase):
    """Open-Meteo stamps every hour with one fixed offset (the one in force when asked)."""

    def doc(self, times, offset, tz="America/Chicago"):
        from worker.sources import OPEN_METEO_VARIABLES
        from worker.models import UNITS, SPEEDS
        units = {v: ("km/h" if v in SPEEDS else UNITS[v]) for v in OPEN_METEO_VARIABLES}
        hourly = {"time": times, **{v: [1.0] * len(times) for v in OPEN_METEO_VARIABLES}}
        return {"timezone": tz, "utc_offset_seconds": offset, "hourly": hourly,
                "hourly_units": {"time": "iso8601", **units}}

    def test_july_day_fetched_in_winter_gets_daylight_time(self):
        hours = merge(self.doc(["2025-07-28T14:00"], -21600))["hours"]
        self.assertEqual(hours[0]["time"], "2025-07-28T15:00:00-05:00")   # same instant, CDT label

    def test_spring_forward_inside_the_window(self):
        # Fetched on 7 Mar in CST: 01:00, 02:00, 03:00 at UTC-6 are 07Z, 08Z, 09Z.
        hours = merge(self.doc(["2026-03-08T01:00", "2026-03-08T02:00", "2026-03-08T03:00"], -21600))["hours"]
        self.assertEqual([h["time"] for h in hours],
                         ["2026-03-08T01:00:00-06:00", "2026-03-08T03:00:00-05:00",
                          "2026-03-08T04:00:00-05:00"])

    def test_unknown_zone_falls_back_to_the_fixed_offset(self):
        hours = merge(self.doc(["2025-07-28T14:00"], -21600, tz="Not/AZone"))["hours"]
        self.assertEqual(hours[0]["time"], "2025-07-28T14:00:00-06:00")


class HonestLabels(unittest.TestCase):
    def test_never_called_heat_index_or_wind_chill(self):
        for rule in RULES:
            self.assertNotRegex(rule.template.lower(), "heat index|wind chill")
        for hz in hazards.HAZARDS:
            for var, label, _, _ in hz.ingredients:
                if var in ("apparent_temperature", "wet_bulb_temperature_2m"):
                    self.assertIn("(Open-Meteo)", label)

    def test_card_includes_the_approved_cold_rule(self):
        hz = next(h for h in hazards.HAZARDS if h.id == "heatcold")
        self.assertIn("winter.feels_like_cold", hz.rules)
        self.assertTrue(all(r in RULES_BY_ID for r in hz.rules))


def samples(values):
    """A getSamples response in the shuffled order the live service uses (1, 5, 6, 3, 2, 4, 7)."""
    order = [1, 5, 6, 3, 2, 4, 7]
    base = 1796731200000                     # day 1 valid time, 8 Dec 2026 12Z
    return {"samples": [{"locationId": 0, "value": values[d - 1], "rasterId": d,
                         "attributes": {"name": f"HeatRisk_{d}_Mercator",
                                        "idp_validtime": base + (d - 1) * 86400000}}
                        for d in order]}


class HeatRisk(unittest.TestCase):
    def test_days_sorted_and_named_as_nws_does(self):
        from worker.sources import parse_heatrisk
        r = parse_heatrisk(samples(["0.000000000", "1.0", "2", "3.000", "4", "0", "1"]))["days"]
        self.assertEqual([d["day"] for d in r], [1, 2, 3, 4, 5, 6, 7])
        self.assertEqual([d["label"] for d in r][:5],
                         ["0 Little to no risk", "1 Minor", "2 Moderate", "3 Major", "4 Extreme"])
        self.assertEqual((r[0]["valid"], r[6]["valid"]), ("2026-12-08", "2026-12-14"))

    def test_live_fixture(self):
        from worker.sources import parse_heatrisk
        doc = json.loads((FIX / "2026-12-08-heatrisk" / "getsamples_mount_juliet.json").read_text())
        days = parse_heatrisk(doc)["days"]
        self.assertEqual(len(days), 7)
        self.assertTrue(all(d["category"] == 0 for d in days))     # December, Mount Juliet

    def test_nodata_and_odd_values_are_not_guessed(self):
        from worker.sources import parse_heatrisk
        r = parse_heatrisk(samples(["NoData", "2.5", "9", "-1", "", "0", "1"]))["days"]
        self.assertEqual([d["category"] for d in r], [None, None, None, None, None, 0, 1])

    def test_bad_responses_raise(self):
        from worker.sources import parse_heatrisk
        for bad in ({"error": {"code": 500}}, {"samples": []}, [], {"samples": [{"attributes": {"name": "x"}}]}):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                parse_heatrisk(bad)

    def test_url_is_an_allowed_host_and_safe(self):
        from urllib.parse import urlsplit
        from worker.net import ALLOWED_HOSTS
        from worker.sources import heatrisk_url
        u = heatrisk_url(36.19, -86.52)
        self.assertIn(urlsplit(u).hostname, ALLOWED_HOSTS)
        self.assertFalse(any(c in u for c in '"\\\n\r'))

    def card_official(self, layer):
        cards = hazards.build([], [], {"status": "missing"}, {"status": "missing"}, "us",
                              {"status": "missing"}, layer)
        return next(c for c in cards if c["id"] == "heatcold")["official"]

    def test_card_official_line(self):
        from worker.sources import parse_heatrisk
        ok = {"status": "ok", "fetchedAt": 0, "data": parse_heatrisk(samples(["2"] + ["0"] * 6))}
        self.assertEqual(self.card_official(ok), {"source": "NWS HeatRisk (experimental), today",
                                                  "status": "ok", "labels": ["2 Moderate"]})
        zero = {"status": "ok", "fetchedAt": 0, "data": parse_heatrisk(samples(["0"] * 7))}
        self.assertEqual(self.card_official(zero)["labels"], ["0 Little to no risk"])
        outside = {"status": "ok", "fetchedAt": 0, "data": parse_heatrisk(samples(["NoData"] * 7))}
        self.assertEqual(self.card_official(outside)["status"], "none")
        self.assertEqual(self.card_official({"status": "stale", "fetchedAt": 0, "data": None})["status"], "stale")


if __name__ == "__main__":
    unittest.main(verbosity=2)
