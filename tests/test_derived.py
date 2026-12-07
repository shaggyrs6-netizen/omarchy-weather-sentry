#!/usr/bin/env python3
"""Unit tests for derived ingredients (spike/VARIABLES.md)."""

import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from worker.derived import add_derived, bulk_shear, lapse_rate_700_500  # noqa: E402
from worker.models import merge  # noqa: E402

FIX = ROOT / "tests" / "fixtures" / "2026-12-06"


class Shear(unittest.TestCase):
    def test_same_wind_no_shear(self):
        self.assertAlmostEqual(bulk_shear(10, 270, 10, 270), 0)

    def test_speed_change_only(self):
        self.assertAlmostEqual(bulk_shear(5, 180, 25, 180), 20)

    def test_opposite_directions_add(self):
        self.assertAlmostEqual(bulk_shear(10, 90, 10, 270), 20)

    def test_right_angle(self):
        self.assertAlmostEqual(bulk_shear(3, 0, 4, 90), 5)

    def test_direction_wraps(self):
        self.assertAlmostEqual(bulk_shear(10, 359, 10, 1), bulk_shear(10, 0, 10, 2))

    def test_missing_input(self):
        self.assertIsNone(bulk_shear(None, 180, 20, 230))


class LapseRate(unittest.TestCase):
    def test_formula(self):
        # 15 degC over 2.5 km = 6.0 degC/km
        self.assertAlmostEqual(lapse_rate_700_500(0, -15, 3000, 5500), 6.0)

    def test_missing_input(self):
        self.assertIsNone(lapse_rate_700_500(3.0, None, 3000, 5600))

    def test_implausible_heights_are_missing(self):
        self.assertIsNone(lapse_rate_700_500(3.0, -12.0, 5600, 3000))


class Dec6Fixture(unittest.TestCase):
    def setUp(self):
        doc = json.loads((FIX / "open_meteo_hrrr.json").read_text())
        self.hours = {h["time"][11:16]: h["values"] for h in add_derived(merge(doc)["hours"])}

    def test_lapse_rate_at_1pm(self):
        # (4.1 - -9.8) / (5706 - 3036) * 1000
        self.assertAlmostEqual(self.hours["13:00"]["lapse_rate_700_500"], 13.9 / 2670 * 1000)

    def test_shear_at_2pm_in_knots(self):
        self.assertEqual(round(self.hours["14:00"]["shear_10m_500hPa"] / 0.514444), 79)


if __name__ == "__main__":
    unittest.main(verbosity=2)
