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
