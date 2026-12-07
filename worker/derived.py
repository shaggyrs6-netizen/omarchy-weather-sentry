"""Derived ingredients from spike/VARIABLES.md. Always labelled as derived.

Only these two. Helicity, DCAPE and updraft values are not available from
Open-Meteo and are never estimated (CLAUDE.md safety rule 4).
"""

import math

SHEAR_LABEL = "approx. surface to 500 hPa (~5.5 km) shear"
LAPSE_LABEL = "700-500 hPa lapse rate, degC/km"


def _wind_uv(speed, direction_from):
    rad = math.radians(direction_from)
    return -speed * math.sin(rad), -speed * math.cos(rad)


def bulk_shear(speed_10m, dir_10m, speed_500, dir_500):
    """Magnitude of the vector wind difference 10 m -> 500 hPa, same unit as the speeds."""
    if None in (speed_10m, dir_10m, speed_500, dir_500):
        return None
    u1, v1 = _wind_uv(speed_10m, dir_10m)
    u2, v2 = _wind_uv(speed_500, dir_500)
    return math.hypot(u2 - u1, v2 - v1)


def lapse_rate_700_500(t700, t500, z700, z500):
    """(T700 - T500) / (Z500 - Z700) x 1000, in degC/km. None if inputs missing or odd."""
    if None in (t700, t500, z700, z500) or z500 - z700 < 1000:
        return None
    return (t700 - t500) / (z500 - z700) * 1000.0


def add_derived(hours):
    """Add 'shear_10m_500hPa' (m/s) and 'lapse_rate_700_500' (degC/km) to each hour."""
    for h in hours:
        v = h["values"]
        v["shear_10m_500hPa"] = bulk_shear(v.get("wind_speed_10m"), v.get("wind_direction_10m"),
                                           v.get("wind_speed_500hPa"), v.get("wind_direction_500hPa"))
        v["lapse_rate_700_500"] = lapse_rate_700_500(
            v.get("temperature_700hPa"), v.get("temperature_500hPa"),
            v.get("geopotential_height_700hPa"), v.get("geopotential_height_500hPa"))
    return hours
