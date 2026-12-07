#!/usr/bin/env python3
"""Offline checks against the 6 December 2026 replay fixture. No network.

Run: python3 tests/test_fixture.py   (exit 0 = all passed)
"""

import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "spike"))
from common import features_containing  # noqa: E402

FIX = ROOT / "tests" / "fixtures" / "2026-12-06"
LAT, LON = 36.19, -86.52


def labels(name):
    gj = json.loads((FIX / name).read_text())
    return [p.get("LABEL2") or p.get("LABEL") for p in features_containing(LON, LAT, gj)]


class Dec6Replay(unittest.TestCase):
    def test_morning_outlook_was_enhanced(self):
        self.assertEqual(labels("spc_day1_1300z_cat.geojson"), ["Enhanced Risk"])

    def test_downgraded_to_slight_by_1630z(self):
        self.assertEqual(labels("spc_day1_1630z_cat.geojson"), ["Slight Risk"])

    def test_morning_wind_probability(self):
        self.assertIn("30% Wind Risk", labels("spc_day1_1300z_wind.geojson"))

    def test_flash_flood_warnings_recorded(self):
        alerts = json.loads((FIX / "nws_alerts.json").read_text())["features"]
        events = [a["properties"]["event"] for a in alerts]
        self.assertEqual(events.count("Flash Flood Warning"), 3)
        self.assertNotIn("Tornado Warning", events)

    def test_point_outside_is_not_matched(self):
        gj = json.loads((FIX / "spc_day1_1300z_cat.geojson").read_text())
        self.assertEqual(features_containing(-120.0, 45.0, gj), [])  # Oregon

    def test_hrrr_cap_eroded_before_peak(self):
        h = json.loads((FIX / "open_meteo_hrrr.json").read_text())["hourly"]
        at = {t[-5:]: i for i, t in enumerate(h["time"])}
        self.assertGreater(h["convective_inhibition"][at["08:00"]], 200)
        self.assertLess(h["convective_inhibition"][at["12:00"]], 10)


if __name__ == "__main__":
    unittest.main(verbosity=2)
