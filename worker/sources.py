"""URLs and parsers for each source. Parsers keep official wording exactly as sent.

Every parser takes already-decoded JSON and returns a small dict that is cached
and shown; raw GeoJSON (often several MB) is never kept.
"""

import json
import re
from datetime import datetime, timezone
from urllib.parse import urlencode

from .geo import features_containing
from .net import FeedError

SPC_BASE = "https://www.spc.noaa.gov/products/outlook"
SPC_DAY1_PRODUCTS = ("cat", "torn", "wind", "hail")
# Day 3 has no per-hazard products, only "prob" (any severe) (spike/fetch.py).
SPC_PRODUCTS = {1: SPC_DAY1_PRODUCTS, 2: SPC_DAY1_PRODUCTS, 3: ("cat", "prob")}
WPC_ERO_DAY1 = "https://www.wpc.ncep.noaa.gov/exper/eromap/geojson/Day1_Latest.geojson"
OPEN_METEO = "https://api.open-meteo.com/v1/gfs"
# Model names live here so HRRR -> RRFS is a one-line change (spike/MODELS.md).
HRRR_MODEL = "ncep_hrrr_conus"
GFS_MODEL = "gfs_seamless"
FORECAST_HOURS = 48

OPEN_METEO_VARIABLES = (
    "cape", "convective_inhibition", "lifted_index", "freezing_level_height",
    "wind_speed_10m", "wind_direction_10m", "wind_gusts_10m",
    "wind_speed_850hPa", "wind_direction_850hPa",
    "wind_speed_500hPa", "wind_direction_500hPa",
    "temperature_700hPa", "temperature_500hPa",
    "geopotential_height_700hPa", "geopotential_height_500hPa",
    "dew_point_2m", "relative_humidity_2m",
    "total_column_integrated_water_vapour", "precipitation",
    "temperature_2m", "apparent_temperature", "wet_bulb_temperature_2m",
    "snowfall", "snow_depth", "categorical_freezing_rain",
    "boundary_layer_height", "visibility",
)

# NWS alert fields passed through verbatim. Nothing here is rewritten or shortened.
ALERT_FIELDS = ("id", "event", "headline", "description", "instruction", "severity",
                "certainty", "urgency", "sent", "effective", "onset", "expires", "ends",
                "messageType", "senderName", "areaDesc", "status")
MAX_ALERTS = 50
# NWS CAP parameters only. Never infer a tag from severity, prose or model data.
DAMAGE_FIELDS = {
    "tornadoDamageThreat": ("CONSIDERABLE", "CATASTROPHIC"),
    "thunderstormDamageThreat": ("CONSIDERABLE", "DESTRUCTIVE"),
    "flashFloodDamageThreat": ("CONSIDERABLE", "CATASTROPHIC"),
}


def damage_threats(parameters):
    tags = []
    if isinstance(parameters, dict):
        for field, allowed in DAMAGE_FIELDS.items():
            values = parameters.get(field)
            if isinstance(values, list):
                for value in values:
                    if isinstance(value, str) and value.upper() in allowed:
                        tag = {"field": field, "value": value}
                        if tag not in tags:
                            tags.append(tag)
    return tags


def nws_alerts_url(lat, lon):
    return f"https://api.weather.gov/alerts/active?{urlencode({'point': f'{lat:.4f},{lon:.4f}'})}"


def spc_url(day, product):
    if product not in SPC_PRODUCTS.get(day, ()):
        raise ValueError(f"day{day} {product}")
    return f"{SPC_BASE}/day{day}otlk_{product}.nolyr.geojson"


def spc_day1_url(product):
    return spc_url(1, product)


def open_meteo_url(lat, lon, model):
    if model not in (HRRR_MODEL, GFS_MODEL):
        raise ValueError(model)
    q = {"latitude": f"{lat:.4f}", "longitude": f"{lon:.4f}",
         "hourly": ",".join(OPEN_METEO_VARIABLES), "models": model,
         "forecast_hours": FORECAST_HOURS, "timezone": "auto"}
    return f"{OPEN_METEO}?{urlencode(q, safe=',')}"


def open_meteo_meta_url(model):
    if model != HRRR_MODEL:   # gfs_seamless has no meta.json (checked 7 Dec 2026)
        raise ValueError(model)
    return f"https://api.open-meteo.com/data/{model}/static/meta.json"


def parse_nws_alerts(doc):
    """Active alerts in NWS order, fields verbatim. Only status Actual is kept."""
    out = []
    if not isinstance(doc, dict) or not isinstance(doc.get("features"), list):
        raise FeedError(-1)
    if doc.get("type", "FeatureCollection") != "FeatureCollection":
        raise FeedError(-1)
    for f in doc["features"]:
        p = f.get("properties") if isinstance(f, dict) else None
        if not isinstance(p, dict) or p.get("status") not in ("Actual", "Test", "Exercise", "System", "Draft"):
            raise FeedError(-1)
        if p["status"] != "Actual":
            continue
        item = {k: p.get(k) for k in ALERT_FIELDS if isinstance(p.get(k), str)}
        if not all(item.get(key, "").strip() for key in ("event", "id", "messageType")):
            raise FeedError(-1)
        if item["messageType"] not in ("Alert", "Update", "Cancel"):
            raise FeedError(-1)
        if item["messageType"] != "Cancel" and not (item.get("ends") or item.get("expires")):
            raise FeedError(-1)
        for key in ("ends", "expires"):
            if p.get(key) is not None:
                try:
                    if datetime.fromisoformat(p[key]).tzinfo is None:
                        raise ValueError
                except (TypeError, ValueError):
                    raise FeedError(-1) from None
        tags = damage_threats(p.get("parameters"))
        if tags:
            item["damageThreats"] = tags
        item["isWarning"] = item["event"].endswith(" Warning")
        item["isWatch"] = item["event"].endswith(" Watch")
        out.append(item)
        if len(out) >= MAX_ALERTS:
            break
    return out


def parse_spc(lat, lon, geojson):
    """SPC labels at the point (LABEL2, verbatim) with the outlook's issue and valid times."""
    hits = features_containing(lon, lat, geojson)
    first = hits[0] if hits else {}
    any_props = next((f.get("properties") for f in (geojson or {}).get("features") or []
                      if isinstance(f, dict) and isinstance(f.get("properties"), dict)), {})
    meta = first or any_props or {}
    return {"labels": [str(h.get("LABEL2") or h.get("LABEL")) for h in hits
                       if h.get("LABEL2") or h.get("LABEL")],
            "issued": meta.get("ISSUE_ISO"), "valid": meta.get("VALID_ISO"),
            "expires": meta.get("EXPIRE_ISO")}


def parse_wpc_ero(lat, lon, geojson):
    """WPC excessive rainfall category at the point, verbatim (OUTLOOK)."""
    hits = features_containing(lon, lat, geojson)
    feats = [f.get("properties") for f in (geojson or {}).get("features") or []
             if isinstance(f, dict) and isinstance(f.get("properties"), dict)]
    meta = hits[0] if hits else (feats[0] if feats else {})
    return {"labels": [str(h["OUTLOOK"]) for h in hits if h.get("OUTLOOK")],
            "issued": meta.get("ISSUE_TIME"), "valid": meta.get("VALID_TIME")}


WSSI_URL = "https://www.wpc.ncep.noaa.gov/wwd/wssi/gis/kmz/WSSI_OVERALL_Day_{day}_latest.kmz"


def wssi_url(day):
    if day not in (1, 2, 3):
        raise ValueError(day)
    return WSSI_URL.format(day=day)


HEATRISK = ("https://mapservices.weather.noaa.gov/experimental/rest/services/"
            "NWS_HeatRisk/ImageServer/getSamples")
# NWS's own names, from the HeatRisk service description (checked 8 Dec 2026).
HEATRISK_NAMES = {0: "Little to no risk", 1: "Minor", 2: "Moderate", 3: "Major", 4: "Extreme"}


def heatrisk_url(lat, lon):
    """getSamples returns each day's value with its own file name and valid time, so the
    day of every value is explicit (identify's Values list is not ordered by day)."""
    geometry = json.dumps({"x": round(lon, 4), "y": round(lat, 4), "spatialReference": {"wkid": 4326}},
                          separators=(",", ":"))
    q = {"geometry": geometry, "geometryType": "esriGeometryPoint", "returnFirstValueOnly": "false",
         "outFields": "name,idp_validtime", "f": "json"}
    return f"{HEATRISK}?{urlencode(q)}"


def parse_heatrisk(doc):
    """{"days": [{"day", "valid" (YYYY-MM-DD, UTC date of NWS's valid time), "category"
    (0-4 or None outside coverage), "label"}]} sorted by day. Raises ValueError if the
    response is not a HeatRisk sample set."""
    if not isinstance(doc, dict) or doc.get("error") or not isinstance(doc.get("samples"), list):
        raise ValueError("not a HeatRisk response")
    days = {}
    for s in doc["samples"][:14]:
        attrs = s.get("attributes") or {}
        m = re.fullmatch(r"HeatRisk_([1-7])_Mercator", str(attrs.get("name", "")))
        vt = attrs.get("idp_validtime")
        if not m or not isinstance(vt, (int, float)):
            continue
        try:
            value = float(s.get("value"))
        except (TypeError, ValueError):
            value = None                       # NoData: outside HeatRisk coverage
        cat = int(round(value)) if value is not None and abs(value - round(value)) < 0.01 else None
        if cat not in HEATRISK_NAMES:
            cat = None
        day = int(m.group(1))
        valid = datetime.fromtimestamp(vt / 1000, timezone.utc)
        days[day] = {"day": day,
                     "valid": valid.strftime("%Y-%m-%d"),
                     "dateLabel": f"{valid:%a} {valid.day} {valid:%b}",
                     "category": cat,
                     "label": f"{cat} {HEATRISK_NAMES[cat]}" if cat is not None else None}
    if not days:
        raise ValueError("no HeatRisk days")
    return {"days": [days[d] for d in sorted(days)]}


def parse_hrrr_meta(doc):
    """Unix time of the latest HRRR run Open-Meteo has, or None."""
    t = (doc or {}).get("last_run_initialisation_time")
    return int(t) if isinstance(t, (int, float)) and 1.5e9 < t < 4e9 else None
