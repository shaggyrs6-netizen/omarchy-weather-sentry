"""One card per hazard (plan doc, Phase 2): the official layer, the ingredients with
units, model and run time, and the rule sentences that belong to that hazard.

Official labels are copied verbatim from SPC or WPC. Nothing here changes them.
"""

from dataclasses import dataclass

from .engine import model_label
from .table import RULES_BY_ID
from datetime import datetime

from .units import fmt, fmt_clock, fmt_time

DERIVED = {"shear_10m_500hPa", "lapse_rate_700_500"}


@dataclass(frozen=True)
class Hazard:
    id: str
    title: str
    official: tuple        # ("spc", product) or ("wpc", None)
    ingredients: tuple     # (variable, label, "max"|"min", kind)
    rules: tuple           # rule ids whose sentences show on this card


HAZARDS = (
    Hazard("tornado", "Tornado", ("spc", "torn"), (
        ("cape", "Instability (CAPE)", "max", "jkg"),
        ("convective_inhibition", "Cap (CIN)", "max", "jkg"),
        ("lifted_index", "Lifted index (lowest)", "min", "index"),
        ("shear_10m_500hPa", "Shear, surface to 500 hPa (derived)", "max", "speed"),
        ("wind_speed_850hPa", "Low-level wind, 850 hPa", "max", "speed"),
    ), ("cap.holding", "cap.strong", "cap.weak_with_fuel", "fuel.low",
        "wind.deep_shear", "wind.low_level_jet")),
    Hazard("hail", "Large hail", ("spc", "hail"), (
        ("cape", "Instability (CAPE)", "max", "jkg"),
        ("freezing_level_height", "Freezing level (lowest)", "min", "height"),
        ("lapse_rate_700_500", "Lapse rate, 700-500 hPa (derived)", "max", "lapse"),
        ("shear_10m_500hPa", "Shear, surface to 500 hPa (derived)", "max", "speed"),
    ), ("cap.holding", "cap.strong", "cap.weak_with_fuel", "fuel.low", "wind.deep_shear")),
    Hazard("wind", "Damaging wind", ("spc", "wind"), (
        ("wind_gusts_10m", "Surface gusts", "max", "speed"),
        ("wind_speed_850hPa", "Low-level wind, 850 hPa", "max", "speed"),
        ("wind_speed_500hPa", "Mid-level wind, 500 hPa", "max", "speed"),
    ), ("wind.gusts", "wind.low_level_jet")),
    Hazard("flood", "Flash flooding", ("wpc", None), (
        ("total_column_integrated_water_vapour", "Precipitable water", "max", "mm"),
        ("precipitation", "Rain in one hour", "max", "mm"),
    ), ("moisture.pw_high", "moisture.rain_rate")),
)


def _peak(hours, var, how):
    usable = [h for h in hours if h["values"].get(var) is not None]
    if not usable:
        return None
    pick = max if how == "max" else min
    return pick(usable, key=lambda h: h["values"][var])   # first hour wins ties


def _official(hazard, spc_day1, wpc):
    kind, product = hazard.official
    if kind == "spc":
        data = spc_day1.get("data") or {}
        return {"source": "SPC day 1 outlook", "status": spc_day1.get("status", "missing"),
                "labels": list((data.get(product) or {}).get("labels") or [])}
    return {"source": "WPC excessive rainfall, day 1", "status": wpc.get("status", "missing"),
            "labels": list((wpc.get("data") or {}).get("labels") or [])}


def build(hours, rule_results, spc_day1, wpc, units="us"):
    """Cards in fixed order. hours may be [] (ingredients missing): cards still show
    the official layer, and every ingredient reads as not available."""
    by_id = {r["id"]: r for r in rule_results}
    cards = []
    for hz in HAZARDS:
        ingredients = []
        for var, label, how, kind in hz.ingredients:
            h = _peak(hours, var, how)
            # A peak of exactly zero (no rain, no CAPE) has no meaningful time.
            timed = h is not None and not (how == "max" and h["values"][var] == 0)
            ingredients.append({
                "label": label,
                "value": fmt(h["values"][var], kind, units) if h else None,
                "time": fmt_time(h["time"]) if timed else None,
                "model": model_label(h, var in DERIVED) if h else None,
            })
        sentences = [by_id[r]["text"] for r in hz.rules
                     if r in by_id and by_id[r]["status"] == "fires"]
        cards.append({"id": hz.id, "title": hz.title,
                      "official": _official(hz, spc_day1, wpc),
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
                    for r in rule_results if r["status"] == "fires" and RULES_BY_ID.get(r["id"])),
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
