"""One card per hazard (plan doc, Phase 2): the official layer, the ingredients with
units, model and run time, and the rule sentences that belong to that hazard.

Official labels are copied verbatim from SPC or WPC. Nothing here changes them.
"""

from dataclasses import dataclass
from datetime import datetime

from .engine import complete_window, model_label, window_label
from .table import RULES_BY_ID

from .units import fmt, fmt_clock, fmt_time

DERIVED = {"shear_10m_500hPa", "lapse_rate_700_500"}


@dataclass(frozen=True)
class Hazard:
    id: str
    title: str
    official: tuple        # ("spc", product), ("wpc", None), ("wssi", None) or ("heatrisk", None)
    ingredients: tuple     # (variable, label, "max"|"min"|"sum"|"count", kind)
    rules: tuple           # rule ids whose sentences show on this card


HAZARDS = (
    Hazard("tornado", "Tornado", ("spc", "torn"), (
        ("cape", "Instability (CAPE)", "max", "jkg"),
        ("convective_inhibition", "Cap (CIN)", "max", "jkg"),
        ("lifted_index", "Lifted index (lowest)", "min", "index"),
        ("shear_10m_500hPa", "Shear, surface to 500 hPa (derived)", "max", "speed"),
        ("wind_speed_850hPa", "Low-level wind, 850 hPa", "max", "speed"),
    ), ("cap.holding", "cap.strong", "cap.weak_with_fuel", "fuel.low",
        "wind.low_cape_shear", "wind.deep_shear", "wind.low_level_jet")),
    Hazard("hail", "Large hail", ("spc", "hail"), (
        ("cape", "Instability (CAPE)", "max", "jkg"),
        ("freezing_level_height", "Freezing level (lowest)", "min", "height"),
        ("lapse_rate_700_500", "Lapse rate, 700-500 hPa (derived)", "max", "lapse"),
        ("shear_10m_500hPa", "Shear, surface to 500 hPa (derived)", "max", "speed"),
    ), ("cap.holding", "cap.strong", "cap.weak_with_fuel", "fuel.low", "wind.low_cape_shear", "wind.deep_shear")),
    Hazard("wind", "Damaging wind", ("spc", "wind"), (
        ("wind_gusts_10m", "Surface gusts", "max", "speed"),
        ("wind_speed_850hPa", "Low-level wind, 850 hPa", "max", "speed"),
        ("wind_speed_500hPa", "Mid-level wind, 500 hPa", "max", "speed"),
    ), ("wind.gusts", "wind.low_level_jet")),
    Hazard("flood", "Flash flooding", ("wpc", None), (
        ("total_column_integrated_water_vapour", "Precipitable water", "max", "mm"),
        ("precipitation", "Rain in one hour", "max", "mm"),
    ), ("moisture.pw_high", "moisture.rain_rate")),
    Hazard("winter", "Winter weather", ("wssi", None), (
        ("snowfall", "Snowfall in one hour", "max", "snow"),
        ("snowfall", "Snowfall, next 12 hours", "sum", "snow"),
        ("snow_depth", "Snow on the ground", "max", "depth"),
        ("categorical_freezing_rain", "Hours with freezing rain", "count", "hours"),
        ("temperature_2m", "Lowest temperature", "min", "temp"),
        ("apparent_temperature", "Lowest feels-like temperature (Open-Meteo)", "min", "temp"),
    ), ("winter.snow_rate", "winter.snow_total", "winter.freezing_rain", "winter.feels_like_cold")),
    Hazard("heatcold", "Heat and cold", ("heatrisk", None), (
        ("temperature_2m", "Highest temperature", "max", "temp"),
        ("apparent_temperature", "Highest feels-like temperature (Open-Meteo)", "max", "temp"),
        ("wet_bulb_temperature_2m", "Highest wet-bulb temperature (Open-Meteo)", "max", "temp"),
        ("temperature_2m", "Lowest temperature", "min", "temp"),
        ("apparent_temperature", "Lowest feels-like temperature (Open-Meteo)", "min", "temp"),
    ), ("heat.feels_like_hot", "heat.wet_bulb", "cold.hard_freeze", "winter.feels_like_cold")),
)


def _peak(hours, var, how):
    usable = [h for h in hours if h["values"].get(var) is not None]
    if not usable:
        return None
    pick = max if how == "max" else min
    return pick(usable, key=lambda h: h["values"][var])   # first hour wins ties


def _ingredient(hours, var, how, label, kind, units):
    """One ingredient row. Totals and counts have no single time; their model label names
    every run they came from."""
    usable = [h for h in hours if h["values"].get(var) is not None]
    if not usable or (how in ("sum", "count") and not complete_window(usable)):
        return {"label": label, "value": None, "time": None, "model": None}
    if how in ("sum", "count"):
        vals = [h["values"][var] for h in usable]
        value = sum(vals) if how == "sum" else sum(1 for v in vals if v >= 1)
        return {"label": label, "value": fmt(value, kind, units), "time": None,
                "model": window_label(usable, var in DERIVED)}
    h = _peak(hours, var, how)
    # A peak of exactly zero (no rain, no CAPE) has no meaningful time.
    timed = not (how == "max" and h["values"][var] == 0)
    return {"label": label, "value": fmt(h["values"][var], kind, units),
            "time": fmt_time(h["time"]) if timed else None,
            "model": model_label(h, var in DERIVED)}


def _official(hazard, spc_day1, wpc, wssi_day1=None, heatrisk=None):
    kind, product = hazard.official
    if kind == "heatrisk":
        # NWS HeatRisk (experimental), today. Category 0 is a real value ("Little to no
        # risk"), so it is shown, not treated as "no area". Outside coverage: "none".
        h = heatrisk or {}
        days = (h.get("data") or {}).get("days") or []
        today = days[0] if days else None
        if h.get("status") == "ok" and today and today["label"] is None:
            return {"source": "", "status": "none", "labels": []}
        return {"source": "NWS HeatRisk (experimental), today", "status": h.get("status", "missing"),
                "labels": [today["label"]] if today and today["label"] else []}
    if kind == "wssi":
        w = wssi_day1 or {}
        labels = list((w.get("data") or {}).get("labels") or [])
        # WSSI areas nest (a MAJOR core inside a MODERATE area): quote the highest, verbatim.
        return {"source": "WPC Winter Storm Severity Index, day 1",
                "status": w.get("status", "missing"), "labels": labels[:1]}
    if kind == "spc":
        data = spc_day1.get("data") or {}
        return {"source": "SPC day 1 outlook", "status": spc_day1.get("status", "missing"),
                "labels": list((data.get(product) or {}).get("labels") or [])}
    return {"source": "WPC excessive rainfall, day 1", "status": wpc.get("status", "missing"),
            "labels": list((wpc.get("data") or {}).get("labels") or [])}


def build(hours, rule_results, spc_day1, wpc, units="us", wssi_day1=None, heatrisk=None, *, accumulations=None):
    """Cards in fixed order. hours may be [] (ingredients missing): cards still show
    the official layer, and every ingredient reads as not available."""
    by_id = {r["id"]: r for r in rule_results}
    cards = []
    for hz in HAZARDS:
        ingredients = []
        for var, label, how, kind in hz.ingredients:
            window = accumulations if how == "sum" and accumulations is not None else hours
            ingredients.append(_ingredient(window, var, how, label, kind, units))
        sentences = [by_id[r]["text"] for r in hz.rules
                     if r in by_id and by_id[r]["status"] == "fires"]
        cards.append({"id": hz.id, "title": hz.title,
                      "official": _official(hz, spc_day1, wpc, wssi_day1, heatrisk),
                      "ingredients": ingredients, "sentences": sentences})
    return cards


def timeline(hours, rule_results, spc_day1):
    """Markers for the strip: when each firing rule peaks, inside the window, plus the
    SPC day 1 valid window (verbatim ISO times from SPC)."""
    if not hours:
        return None
    cat = ((spc_day1.get("data") or {}).get("cat") or {}) if spc_day1.get("status") == "ok" else {}
    marks = sorted(({"time": r["time"], "timeLabel": fmt_time(r["time"]), "label": r["short"],
                     "group": r["group"]}
                    for r in rule_results
                    if r["status"] == "fires" and r.get("time") and RULES_BY_ID.get(r["id"])),
                   key=lambda m: m["time"])
    # Tick labels in the location's own time (from the model hours), every 3 hours.
    ticks = [{"time": h["time"], "label": fmt_time(h["time"])}
             for h in hours if int(h["time"][11:13]) % 3 == 0]
    outlook_label = None
    if cat.get("valid") and cat.get("expires"):
        try:
            tz = datetime.fromisoformat(hours[0]["time"]).tzinfo
            a = datetime.fromisoformat(cat["valid"]).astimezone(tz).isoformat()
            b = datetime.fromisoformat(cat["expires"]).astimezone(tz).isoformat()
            outlook_label = f"{fmt_clock(a)} to {fmt_clock(b)}"
        except ValueError:
            outlook_label = None
    return {"start": hours[0]["time"], "end": hours[-1]["time"],
            "outlookValid": cat.get("valid"), "outlookExpires": cat.get("expires"),
            "outlookLabel": outlook_label, "marks": marks, "ticks": ticks}
