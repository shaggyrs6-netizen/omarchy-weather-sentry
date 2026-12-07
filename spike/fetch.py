#!/usr/bin/env python3
"""Phase 0 spike: pull every v1 source for one point, save raw responses,
and write summary.json saying what applies to that point.

Usage: python3 spike/fetch.py --lat 36.19 --lon -86.52 --out spike/out
"""

import argparse
import json
from datetime import datetime, timezone
from pathlib import Path

from common import (OPEN_METEO_EXPECTED_MISSING, OPEN_METEO_VARIABLES, fetch,
                    features_containing, load_json, save)

SPC = "https://www.spc.noaa.gov/products/outlook"
SPC_PRODUCTS = {
    1: ["cat", "torn", "sigtorn", "wind", "sigwind", "hail", "sighail"],
    2: ["cat", "torn", "sigtorn", "wind", "sigwind", "hail", "sighail"],
    3: ["cat", "prob", "sigprob"],
}
WPC_ERO = "https://www.wpc.ncep.noaa.gov/exper/eromap/geojson/Day{day}_Latest.geojson"
OM = "https://api.open-meteo.com/v1/gfs"
OM_MODELS = ["ncep_hrrr_conus", "gfs_seamless"]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--lat", type=float, required=True)
    ap.add_argument("--lon", type=float, required=True)
    ap.add_argument("--out", default="spike/out")
    a = ap.parse_args()
    out = Path(a.out)
    summary = {"point": {"lat": a.lat, "lon": a.lon},
               "fetched_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
               "sources": {}}

    # 1. NWS active alerts for the point
    status, body = fetch(f"https://api.weather.gov/alerts/active?point={a.lat},{a.lon}",
                         accept="application/geo+json")
    save(out / "nws_alerts_active.json", body)
    d = load_json(body) or {}
    summary["sources"]["nws_alerts"] = {
        "http": status,
        "alerts": [{k: f["properties"].get(k) for k in
                    ("event", "severity", "urgency", "headline", "onset", "ends", "expires")}
                   for f in d.get("features", [])],
    }

    # 2. SPC convective outlooks, days 1-3
    spc = {}
    for day, prods in SPC_PRODUCTS.items():
        for p in prods:
            name = f"day{day}otlk_{p}.nolyr.geojson"
            status, body = fetch(f"{SPC}/{name}")
            save(out / "spc" / name, body)
            hits = features_containing(a.lon, a.lat, load_json(body))
            spc[f"day{day}_{p}"] = {"http": status,
                                    "at_point": [h.get("LABEL2") or h.get("LABEL") for h in hits],
                                    "valid": hits[0].get("VALID_ISO") if hits else None,
                                    "expire": hits[0].get("EXPIRE_ISO") if hits else None}
    summary["sources"]["spc"] = spc

    # 3. WPC Excessive Rainfall Outlook, days 1-3
    ero = {}
    for day in (1, 2, 3):
        status, body = fetch(WPC_ERO.format(day=day))
        save(out / "wpc" / f"ero_day{day}.geojson", body)
        hits = features_containing(a.lon, a.lat, load_json(body))
        ero[f"day{day}"] = {"http": status, "at_point": hits}
    summary["sources"]["wpc_ero"] = ero

    # 4. Open-Meteo ingredients, per model
    om = {}
    for model in OM_MODELS:
        url = (f"{OM}?latitude={a.lat}&longitude={a.lon}&hourly={','.join(OPEN_METEO_VARIABLES)}"
               f"&models={model}&forecast_hours=48&timezone=UTC")
        status, body = fetch(url)
        save(out / "open_meteo" / f"{model}.json", body)
        d = load_json(body) or {}
        units = d.get("hourly_units", {})
        hourly = d.get("hourly", {})
        om[model] = {
            "http": status,
            "error": d.get("reason"),
            "grid_point": [d.get("latitude"), d.get("longitude")],
            "variables": {v: {"unit": units.get(v),
                              "values": len(hourly.get(v, [])),
                              "nulls": sum(x is None for x in hourly.get(v, []))}
                          for v in OPEN_METEO_VARIABLES},
        }
    # prove the expected-missing ones really are missing
    for v in OPEN_METEO_EXPECTED_MISSING:
        status, body = fetch(f"{OM}?latitude={a.lat}&longitude={a.lon}&hourly={v}&forecast_hours=1")
        save(out / "open_meteo" / f"missing_{v}.json", body)
        om.setdefault("expected_missing", {})[v] = (load_json(body) or {}).get("reason", "no error?")
    summary["sources"]["open_meteo"] = om

    save(out / "summary.json", json.dumps(summary, indent=2).encode())
    print(json.dumps(summary, indent=2)[:6000])


if __name__ == "__main__":
    main()
