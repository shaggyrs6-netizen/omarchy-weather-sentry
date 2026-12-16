"""The fixed rule table. Every ingredient sentence the plugin can show is a template here.

Safety (CLAUDE.md):
- Rule 2: templates describe what the model shows. They never forecast, warn or say
  "likely"; tests/test_rules.py scans every template for banned words.
- Rule 3: no free text. A sentence is a template plus numbers, a time and a model label.
- Rule 4: each sentence ends with the model and run time of the hour it came from;
  a rule whose inputs are all missing reports "missing", never a guess.

A rule picks one hour from the window (the peak of `measure` among hours that pass
`when`) and fires if that peak passes `threshold`. Thresholds are in SI units.
how="min" picks the lowest hour instead and fires at or below the threshold.
how="sum" adds `measure` over the window; the sentence has no single time, and its label
names every model run the total came from.
"""

from dataclasses import dataclass
from typing import Callable, Optional

KT = 0.514444  # m/s per knot


@dataclass(frozen=True)
class Rule:
    id: str
    group: str                      # cap | moisture | wind | winter | heat | cold
    needs: tuple                    # variables that must be present
    measure: str                    # variable whose peak is reported
    threshold: float                # fire when peak >= threshold (or <= if below=True)
    template: str                   # en, placeholders filled from slots
    slots: tuple                    # (placeholder, variable, kind)
    when: Optional[Callable] = None  # extra per-hour filter on values
    below: bool = False             # fire when the window's peak is BELOW threshold
    derived: bool = False           # label says "derived from <model>"
    short: str = ""                 # timeline marker label
    how: str = "max"                # max | min | sum


RULES = (
    # --- cap vs fuel -------------------------------------------------------
    Rule("cap.holding", "cap", ("cape", "convective_inhibition"), "cape", 250,
         "A strong cap is holding back the fuel: {cape} of instability under "
         "{cin} of inhibition at {time}.",
         (("cape", "cape", "jkg"), ("cin", "convective_inhibition", "jkg")),
         when=lambda v: v["convective_inhibition"] >= 100, short="Cap holding fuel"),
    Rule("cap.strong", "cap", ("cape", "convective_inhibition"), "convective_inhibition", 100,
         "A strong cap: {cin} of inhibition at {time}.",
         (("cin", "convective_inhibition", "jkg"),),
         when=lambda v: 100 <= v["cape"] < 250, short="Strong cap"),
    Rule("cap.weak_with_fuel", "cap", ("cape", "convective_inhibition"), "cape", 250,
         "Little cap left: {cape} of instability with only {cin} of inhibition at {time}.",
         (("cape", "cape", "jkg"), ("cin", "convective_inhibition", "jkg")),
         when=lambda v: v["convective_inhibition"] < 25, short="Cap gone"),
    Rule("fuel.low", "cap", ("cape",), "cape", 100,
         "Little fuel for storms: instability peaks at {cape} at {time}.",
         (("cape", "cape", "jkg"),), below=True, short="Little fuel"),
    # --- flash-flood moisture ---------------------------------------------
    Rule("moisture.pw_high", "moisture", ("total_column_integrated_water_vapour",),
         "total_column_integrated_water_vapour", 38,   # mm, 1.5 in
         "Very moist air: {pw} of precipitable water at {time}.",
         (("pw", "total_column_integrated_water_vapour", "mm"),), short="Moist air"),
    Rule("moisture.rain_rate", "moisture", ("precipitation",), "precipitation", 25,  # 1 in/h
         "Heavy rain in the model: {rain} in the hour ending {time}.",
         (("rain", "precipitation", "mm"),), short="Heavy rain"),
    # --- wind ----------------------------------------------------------------
    Rule("wind.low_level_jet", "wind", ("wind_speed_850hPa",), "wind_speed_850hPa", 40 * KT,
         "Strong low-level jet: {speed} winds at 850 hPa (about 5,000 ft) at {time}.",
         (("speed", "wind_speed_850hPa", "speed"),), short="Low-level jet"),
    Rule("wind.gusts", "wind", ("wind_gusts_10m",), "wind_gusts_10m", 40 * 0.44704,  # 40 mph
         "Model gusts reach {gust} at the surface at {time}.",
         (("gust", "wind_gusts_10m", "speed"),), short="Gusts"),
    Rule("wind.low_cape_shear", "wind", ("cape", "shear_10m_500hPa"),
         "shear_10m_500hPa", 40 * KT,
         "Low instability ({cape}) and strong wind shear ({shear} from the surface to 500 hPa) "
         "occur together at {time}.",
         (("cape", "cape", "jkg"), ("shear", "shear_10m_500hPa", "speed")),
         when=lambda v: v["cape"] < 250, derived=True, short="Low CAPE + shear"),
    Rule("wind.deep_shear", "wind", ("shear_10m_500hPa",), "shear_10m_500hPa", 40 * KT,
         "Strong wind shear: about {shear} of change between the surface and 500 hPa "
         "(about 18,000 ft) at {time}.",
         (("shear", "shear_10m_500hPa", "speed"),), derived=True, short="Shear"),
    # --- winter (v2.1; thresholds approved by Lee 8 Dec 2026) -----------------------
    Rule("winter.snow_rate", "winter", ("snowfall",), "snowfall", 2.54,   # 1 in/h
         "Heavy snow in the model: {snow} of snow in the hour ending {time}.",
         (("snow", "snowfall", "snow"),), short="Heavy snow"),
    Rule("winter.snow_total", "winter", ("snowfall",), "snowfall", 5.08,  # 2 in
         "Snow adds up in the model: {snow} over the next 12 hours.",
         (("snow", "snowfall", "snow"),), how="sum", short="Snow total"),
    Rule("winter.freezing_rain", "winter", ("categorical_freezing_rain",),
         "categorical_freezing_rain", 1,
         "Freezing rain in the model at {time}.", (), short="Freezing rain"),
    Rule("winter.feels_like_cold", "winter", ("apparent_temperature",), "apparent_temperature",
         -17.78,                                                          # 0 degF
         "Very cold air in the model: it feels like {temp} at {time}.",
         (("temp", "apparent_temperature", "temp"),), how="min", short="Very cold"),
    # --- heat and cold (v2.3; thresholds approved by Lee 8 Dec 2026) ---------------
    # Open-Meteo's apparent ("feels like") and wet-bulb temperatures, never called the NWS
    # heat index or wind chill (not available; safety rule 4).
    Rule("heat.feels_like_hot", "heat", ("apparent_temperature",), "apparent_temperature",
         40.56,                                                           # 105 degF
         "Very hot air in the model: it feels like {temp} at {time}.",
         (("temp", "apparent_temperature", "temp"),), short="Very hot"),
    Rule("heat.wet_bulb", "heat", ("wet_bulb_temperature_2m",), "wet_bulb_temperature_2m",
         27.78,                                                           # 82 degF
         "Hot and humid in the model: a wet-bulb temperature of {temp} at {time}.",
         (("temp", "wet_bulb_temperature_2m", "temp"),), short="Humid heat"),
    Rule("cold.hard_freeze", "cold", ("temperature_2m",), "temperature_2m",
         -6.67,                                                           # 20 degF
         "Hard freeze in the model: {temp} at {time}.",
         (("temp", "temperature_2m", "temp"),), how="min", short="Hard freeze"),
)

RULES_BY_ID = {r.id: r for r in RULES}
