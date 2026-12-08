"""Merge the HRRR and gfs_seamless Open-Meteo responses into one labelled series.

Decision from spike/MODELS.md: for each hour, use HRRR when HRRR has data for that
hour and label it "HRRR <run time>"; otherwise use gfs_seamless and label it "GFS".
An hour is never a mix of the two models, so derived values (shear, lapse rate)
always come from one model. A null inside an HRRR hour stays null (shown as
missing), it is not filled from GFS.

Values are converted to SI on the way in: wind m/s, temperature degC, heights m,
water mm. A variable whose unit is unexpected is treated as missing.
"""

from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from .sources import OPEN_METEO_VARIABLES

SPEED_TO_MS = {"m/s": 1.0, "km/h": 1 / 3.6, "kn": 0.514444, "mp/h": 0.44704}
# Expected unit (as Open-Meteo spells it) for everything that is not a wind speed.
UNITS = {
    "cape": "J/kg", "convective_inhibition": "J/kg", "lifted_index": "",
    "freezing_level_height": "m", "wind_direction_10m": "°",
    "wind_direction_850hPa": "°", "wind_direction_500hPa": "°",
    "temperature_700hPa": "°C", "temperature_500hPa": "°C",
    "geopotential_height_700hPa": "m", "geopotential_height_500hPa": "m",
    "dew_point_2m": "°C", "relative_humidity_2m": "%",
    "total_column_integrated_water_vapour": "kg/m²", "precipitation": "mm",
    "temperature_2m": "°C", "apparent_temperature": "°C", "wet_bulb_temperature_2m": "°C",
    "snowfall": "cm", "snow_depth": "m",
    "categorical_freezing_rain": "", "boundary_layer_height": "m", "visibility": "m",
}
SPEEDS = {"wind_speed_10m", "wind_gusts_10m", "wind_speed_850hPa", "wind_speed_500hPa"}


def _num(x):
    return float(x) if isinstance(x, (int, float)) and not isinstance(x, bool) else None


def _series(doc):
    """{time_str: {var: SI value or None}} plus metadata. Unknown units -> None."""
    if not isinstance(doc, dict) or not isinstance(doc.get("hourly"), dict):
        return {}, {}, []
    hourly, units = doc["hourly"], doc.get("hourly_units") or {}
    times = hourly.get("time") or []
    scale, bad_units = {}, []
    for v in OPEN_METEO_VARIABLES:
        u = units.get(v)
        if v in SPEEDS and u in SPEED_TO_MS:
            scale[v] = SPEED_TO_MS[u]
        elif v not in SPEEDS and u == UNITS[v]:
            scale[v] = 1.0
        else:
            bad_units.append(v)
    rows = {}
    for i, t in enumerate(times):
        if not isinstance(t, str):
            continue
        row = {}
        for v in OPEN_METEO_VARIABLES:
            col = hourly.get(v)
            x = _num(col[i]) if v in scale and isinstance(col, list) and i < len(col) else None
            row[v] = None if x is None else x * scale[v]
        rows[t] = row
    meta = {"lat": doc.get("latitude"), "lon": doc.get("longitude"),
            "utcOffsetSeconds": doc.get("utc_offset_seconds") or 0,
            "timezone": doc.get("timezone")}
    return rows, meta, bad_units


def run_label(run_unix):
    if run_unix is None:
        return None
    return datetime.fromtimestamp(run_unix, timezone.utc).strftime("%Y-%m-%dT%H:%MZ")


def merge(hrrr_doc, gfs_doc=None, hrrr_run=None):
    """Return {"hours": [...], "meta": ..., "badUnits": ...}.

    Each hour: {"time": ISO with offset, "model": "HRRR"|"GFS", "run": ISO or None,
    "values": {var: float or None}}.
    """
    hrrr, hmeta, hbad = _series(hrrr_doc)
    gfs, gmeta, gbad = _series(gfs_doc)
    meta = hmeta or gmeta
    # Open-Meteo writes every hour with ONE fixed offset: the one in force when the request
    # is made. So the instant is local time + that offset, but the wall-clock label can be an
    # hour off across a daylight-saving change (or for a July fixture fetched in December).
    # Rebuild each label in the place's real time zone; fall back to the fixed offset only if
    # the zone is unknown.
    fixed = timezone(timedelta(seconds=int(meta.get("utcOffsetSeconds") or 0)))
    try:
        zone = ZoneInfo(meta.get("timezone") or "")
    except (ZoneInfoNotFoundError, ValueError):
        zone = fixed
    hours = []
    for t in sorted(set(hrrr) | set(gfs)):
        h = hrrr.get(t)
        if h and any(x is not None for x in h.values()):
            model, run, values = "HRRR", run_label(hrrr_run), h
        elif t in gfs:
            # gfs_seamless publishes no run time; say so rather than guess.
            model, run, values = "GFS", None, gfs[t]
        else:
            continue
        try:
            when = datetime.fromisoformat(t).replace(tzinfo=fixed).astimezone(zone)
        except ValueError:
            continue
        hours.append({"time": when.isoformat(), "model": model, "run": run, "values": dict(values)})
    return {"hours": hours, "meta": meta, "badUnits": {"HRRR": hbad, "GFS": gbad}}
