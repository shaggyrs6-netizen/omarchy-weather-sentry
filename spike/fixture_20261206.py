#!/usr/bin/env python3
"""Build the 6 December 2026 replay fixture for Mount Juliet, TN.

Official archive data where it exists (SPC archive, NWS alerts, Open-Meteo
historical forecast). The Iowa Environmental Mesonet is used for the WPC
outlook history only, because WPC keeps no simple point archive. IEM is
unofficial: fixtures only, never a live source.

Usage: python3 spike/fixture_20261206.py --out tests/fixtures/2026-12-06
"""

import argparse
import json
from pathlib import Path

from common import OPEN_METEO_VARIABLES, fetch, features_containing, load_json, save

LAT, LON = 36.19, -86.52
DATE = "20261206"
SPC_ARCHIVE = "https://www.spc.noaa.gov/products/outlook/archive/2026/day1otlk_{date}_{t}_{p}.nolyr.geojson"
# SPC names day-1 files by issuance: 1200 = the overnight outlook (issued ~05Z),
# then the 1300, 1630 and 2000 updates.
ISSUES = ["1200", "1300", "1630", "2000"]
PRODUCTS = ["cat", "torn", "wind", "hail"]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="tests/fixtures/2026-12-06")
    out = Path(ap.parse_args().out)
    expected = {"point": {"lat": LAT, "lon": LON}, "spc_day1": {}, "notes": []}

    for t in ISSUES:
        for p in PRODUCTS:
            status, body = fetch(SPC_ARCHIVE.format(date=DATE, t=t, p=p))
            name = f"spc_day1_{t}z_{p}.geojson"
            if status != 200:
                expected["notes"].append(f"{name}: HTTP {status}")
                continue
            save(out / name, body)
            hits = features_containing(LON, LAT, load_json(body))
            expected["spc_day1"][f"{t}z_{p}"] = [h.get("LABEL2") or h.get("LABEL") for h in hits]

    status, body = fetch(f"https://api.weather.gov/alerts?point={LAT},{LON}"
                         "&start=2026-12-06T00:00:00Z&end=2026-12-07T12:00:00Z",
                         accept="application/geo+json")
    save(out / "nws_alerts.json", body)
    d = load_json(body) or {}
    expected["nws_alerts"] = sorted(
        ({"event": f["properties"]["event"], "onset": f["properties"]["onset"]}
         for f in d.get("features", [])), key=lambda x: x["onset"])

    status, body = fetch(f"https://mesonet.agron.iastate.edu/json/wpcoutlook.py?lat={LAT}&lon={LON}&day=1")
    d = load_json(body) or {}
    dec6 = [o for o in d.get("outlooks", []) if o["utc_issue"].startswith("2026-12-06")]
    save(out / "iem_wpc_ero_day1.json", json.dumps(dec6, indent=2).encode())
    expected["wpc_ero_day1"] = sorted({o["threshold"] for o in dec6})

    status, body = fetch("https://historical-forecast-api.open-meteo.com/v1/forecast"
                         f"?latitude={LAT}&longitude={LON}&start_date=2026-12-06&end_date=2026-12-06"
                         f"&hourly={','.join(OPEN_METEO_VARIABLES)}&models=ncep_hrrr_conus"
                         "&timezone=America/Chicago")
    save(out / "open_meteo_hrrr.json", body)
    h = (load_json(body) or {}).get("hourly", {})
    if h.get("cape"):
        i = max(range(len(h["cape"])), key=lambda k: h["cape"][k] or 0)
        expected["hrrr_peak_cape"] = {"time_local": h["time"][i], "cape": h["cape"][i],
                                      "cin": h["convective_inhibition"][i]}

    save(out / "expected.json", json.dumps(expected, indent=2).encode())
    print(json.dumps(expected, indent=2))


if __name__ == "__main__":
    main()
