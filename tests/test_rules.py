#!/usr/bin/env python3
"""Rule table tests: the 6 December replay, one case per rule, and the safety checks."""

import json
import re
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from rules.engine import evaluate, evaluate_rule, render  # noqa: E402
from rules.table import RULES, RULES_BY_ID  # noqa: E402
from worker.derived import add_derived  # noqa: E402
from worker.models import merge  # noqa: E402
from worker.sentry import replay  # noqa: E402

FIX = ROOT / "tests" / "fixtures" / "2026-12-06"
RUN = "(HRRR, run time not stated)"

# What the rules say for Mount Juliet, 06:00 to 18:00 local, from the HRRR fixture.
EXPECTED_DEC6 = [
    f"A strong cap: 206 J/kg of inhibition at 9 AM. {RUN}",
    f"Little cap left: 420 J/kg of instability with only 1 J/kg of inhibition at 1 PM. {RUN}",
    f"Very moist air: 1.94 in of precipitable water at 8 AM. {RUN}",
    f"Heavy rain in the model: 1.13 in in the hour ending 8 AM. {RUN}",
    f"Strong low-level jet: 55 mph winds at 850 hPa (about 5,000 ft) at 6 AM. {RUN}",
    "Low instability (0 J/kg) and strong wind shear (91 mph from the surface to 500 hPa) "
    "occur together at 2 PM. (derived from HRRR, run time not stated)",
]


def hour(time="2026-12-06T12:00:00-06:00", model="HRRR", run="2026-12-06T11:00Z", **values):
    return {"time": time, "model": model, "run": run, "values": values}


# One firing case and one quiet case for every rule (SI units).
CASES = {
    "cap.holding": ({"cape": 800, "convective_inhibition": 150},
                    {"cape": 800, "convective_inhibition": 20}),
    "cap.strong": ({"cape": 150, "convective_inhibition": 120}, {"cape": 0, "convective_inhibition": 120}),
    "cap.weak_with_fuel": ({"cape": 1200, "convective_inhibition": 5},
                           {"cape": 1200, "convective_inhibition": 80}),
    "fuel.low": ({"cape": 40}, {"cape": 600}),
    "moisture.pw_high": ({"total_column_integrated_water_vapour": 45},
                         {"total_column_integrated_water_vapour": 20}),
    "moisture.rain_rate": ({"precipitation": 30}, {"precipitation": 5}),
    "wind.low_level_jet": ({"wind_speed_850hPa": 25}, {"wind_speed_850hPa": 15}),
    "wind.gusts": ({"wind_gusts_10m": 25}, {"wind_gusts_10m": 12}),
    "wind.low_cape_shear": ({"cape": 200, "shear_10m_500hPa": 30},
                            {"cape": 250, "shear_10m_500hPa": 30}),
    "wind.deep_shear": ({"shear_10m_500hPa": 30}, {"shear_10m_500hPa": 10}),
    "winter.snow_rate": ({"snowfall": 3.0}, {"snowfall": 1.0}),
    "winter.snow_total": ({"snowfall": 6.0}, {"snowfall": 1.0}),
    "winter.freezing_rain": ({"categorical_freezing_rain": 1}, {"categorical_freezing_rain": 0}),
    "winter.feels_like_cold": ({"apparent_temperature": -20.0}, {"apparent_temperature": -5.0}),
    "heat.feels_like_hot": ({"apparent_temperature": 41.0}, {"apparent_temperature": 35.0}),
    "heat.wet_bulb": ({"wet_bulb_temperature_2m": 28.0}, {"wet_bulb_temperature_2m": 24.0}),
    "cold.hard_freeze": ({"temperature_2m": -8.0}, {"temperature_2m": -2.0}),
}


class Dec6Replay(unittest.TestCase):
    def test_expected_sentences(self):
        got = [r["text"] for r in replay(FIX, "06:00", "18:00", "us")]
        self.assertEqual(got, EXPECTED_DEC6)

    def test_quiet_rules_on_dec6(self):
        doc = json.loads((FIX / "open_meteo_hrrr.json").read_text())
        hours = add_derived(merge(doc)["hours"])
        window = [h for h in hours if "T06:00" <= h["time"][10:16] < "T18:00"]
        status = {r["id"]: r["status"] for r in evaluate(window)}
        # gusts peaked at 34 mph, under the 40 mph line; no hour had cap and fuel together
        self.assertEqual(status["wind.gusts"], "quiet")
        self.assertEqual(status["cap.holding"], "quiet")
        self.assertEqual(status["fuel.low"], "quiet")

    def test_metric_units(self):
        got = [r["text"] for r in replay(FIX, "06:00", "18:00", "metric")]
        self.assertIn(f"Very moist air: 49 mm of precipitable water at 8 AM. {RUN}", got)
        self.assertIn(f"Strong low-level jet: 89 km/h winds at 850 hPa (about 5,000 ft) at 6 AM. {RUN}", got)


class EachRule(unittest.TestCase):
    def test_every_rule_has_a_case(self):
        self.assertEqual(set(CASES), set(RULES_BY_ID))

    def test_fires_and_quiet(self):
        for rid, (fire, quiet) in CASES.items():
            rule = RULES_BY_ID[rid]
            with self.subTest(rule=rid):
                padding = [hour(f"2026-12-06T{i}:00:00-06:00", snowfall=0) for i in range(13, 24)] if rule.how == "sum" else []
                r = evaluate_rule(rule, [hour(**fire), *padding])
                self.assertEqual(r["status"], "fires")
                text = render(rule, r)
                self.assertTrue(text.endswith("HRRR 11Z run, 6 Dec)"), text)
                self.assertNotIn("{", text)
                self.assertEqual(evaluate_rule(rule, [hour(**quiet), *padding])["status"], "quiet")

    def test_missing_inputs_are_missing_not_quiet(self):
        for rule in RULES:
            with self.subTest(rule=rule.id):
                r = evaluate_rule(rule, [hour(**{n: None for n in rule.needs})])
                self.assertEqual(r["status"], "missing")
                self.assertIsNone(render(rule, r))

    def test_combined_shear_replaces_both_single_lines(self):
        for cape in (0, 99, 200, 249):
            results = evaluate([hour(cape=cape, shear_10m_500hPa=30)], "metric")
            lines = [r["text"] for r in results if r["status"] == "fires"]
            self.assertEqual(len(lines), 1)
            self.assertIn(f"Low instability ({cape} J/kg)", lines[0])
            self.assertIn("108 km/h", lines[0])

    def test_separate_hours_and_missing_inputs(self):
        hours = [hour(cape=15, shear_10m_500hPa=10),
                 hour("2026-12-06T13:00:00-06:00", shear_10m_500hPa=30)]
        self.assertEqual([r["id"] for r in evaluate(hours) if r["status"] == "fires"],
                         ["wind.deep_shear"])
        self.assertEqual([r["id"] for r in evaluate(hours[:1]) if r["status"] == "fires"],
                         ["fuel.low"])

    def test_cap_needs_instability_in_same_hour(self):
        for cape, expected in ((None, []), (99, []), (100, ["cap.strong"]),
                               (249, ["cap.strong"]), (250, ["cap.holding"])):
            results = evaluate([hour(cape=cape, convective_inhibition=100)])
            self.assertEqual([r["id"] for r in results if r["id"].startswith("cap.")
                              and r["status"] == "fires"], expected)

    def test_peak_hour_is_reported(self):
        hours = [hour("2026-12-06T09:00:00-06:00", precipitation=26),
                 hour("2026-12-06T15:00:00-06:00", precipitation=40)]
        r = evaluate_rule(RULES_BY_ID["moisture.rain_rate"], hours)
        self.assertIn("1.57 in in the hour ending 3 PM", render(RULES_BY_ID["moisture.rain_rate"], r))

    def test_gfs_hour_says_run_time_not_stated(self):
        r = evaluate_rule(RULES_BY_ID["cap.strong"],
                          [hour(model="GFS", run=None, cape=140, convective_inhibition=300)])
        self.assertTrue(render(RULES_BY_ID["cap.strong"], r).endswith("(GFS, run time not stated)"))

    def test_derived_rule_is_labelled_derived(self):
        rule = RULES_BY_ID["wind.deep_shear"]
        text = render(rule, evaluate_rule(rule, [hour(shear_10m_500hPa=30)]))
        self.assertIn("(derived from HRRR", text)


class Safety(unittest.TestCase):
    BANNED = re.compile(r"\b(likely|warning|warn|watch|expect\w*|will|danger\w*|tornado|"
                        r"severe|threat\w*|helicity|dcape|updraft)\b", re.I)

    def test_templates_never_forecast_or_warn(self):
        for rule in RULES:
            with self.subTest(rule=rule.id):
                self.assertIsNone(self.BANNED.search(rule.template), rule.template)

    def test_no_rule_uses_unavailable_ingredients(self):
        for rule in RULES:
            for name in rule.needs:
                self.assertNotRegex(name, r"helicity|updraft|dcape")


if __name__ == "__main__":
    unittest.main(verbosity=2)
