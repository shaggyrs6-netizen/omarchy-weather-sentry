"""Display formatting. Values are SI inside; only these functions convert for display."""

from datetime import datetime

UNITS = ("us", "metric")


def fmt(value, kind, units="us"):
    if value is None:
        return None
    if kind == "jkg":
        return f"{round(value)} J/kg"
    if kind == "mm":
        return f"{value / 25.4:.2f} in" if units == "us" else f"{round(value)} mm"
    if kind == "speed":
        return f"{round(value * 2.23694)} mph" if units == "us" else f"{round(value * 3.6)} km/h"
    if kind == "height":
        return f"{round(value * 3.28084 / 100) * 100:,} ft" if units == "us" else f"{round(value / 10) * 10:,} m"
    if kind == "lapse":
        return f"{value:.1f} °C/km"
    if kind == "index":
        return f"{value:+.1f}".replace("+0.0", "0.0")
    if kind == "snow":                       # cm of snowfall
        return f"{value / 2.54:.1f} in" if units == "us" else f"{value:.1f} cm"
    if kind == "depth":                      # m of snow on the ground
        return f"{value * 39.3701:.1f} in" if units == "us" else f"{round(value * 100)} cm"
    if kind == "temp":                       # degC
        return f"{round(value * 9 / 5 + 32)} °F" if units == "us" else f"{round(value)} °C"
    if kind == "hours":
        n = round(value)
        return f"{n} hour" if n == 1 else f"{n} hours"
    raise ValueError(kind)


def fmt_clock(iso):
    """Like fmt_time but keeps minutes when they are not zero: 10:30 AM."""
    t = datetime.fromisoformat(iso)
    hour = t.hour % 12 or 12
    mins = f":{t.minute:02d}" if t.minute else ""
    return f"{hour}{mins} {'AM' if t.hour < 12 else 'PM'}"


def fmt_time(iso):
    t = datetime.fromisoformat(iso)
    hour = t.hour % 12 or 12
    return f"{hour} {'AM' if t.hour < 12 else 'PM'}"
