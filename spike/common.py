"""Shared helpers for the Phase 0 data spike. Python standard library + curl only."""

import json
import subprocess
from pathlib import Path

USER_AGENT = "OmarchyWeatherSentry/0.0-spike (https://github.com/shaggyrs6-netizen)"

# Every ingredient we want to test. Grouped so the report reads by purpose.
OPEN_METEO_VARIABLES = [
    # instability and the cap
    "cape", "convective_inhibition", "lifted_index",
    # hail
    "freezing_level_height",
    # wind and shear (shear is derived from 10 m and 500 hPa vectors)
    "wind_speed_10m", "wind_direction_10m", "wind_gusts_10m",
    "wind_speed_850hPa", "wind_direction_850hPa",
    "wind_speed_500hPa", "wind_direction_500hPa",
    # lapse rate (derived from 700/500 hPa temperature and height)
    "temperature_700hPa", "temperature_500hPa",
    "geopotential_height_700hPa", "geopotential_height_500hPa",
    # moisture and flooding
    "dew_point_2m", "relative_humidity_2m",
    "total_column_integrated_water_vapour", "precipitation",
    # winter, heat, cold
    "temperature_2m", "apparent_temperature", "snowfall", "categorical_freezing_rain",
    # misc
    "boundary_layer_height", "visibility",
]

# Asked for only to prove they are NOT offered.
OPEN_METEO_EXPECTED_MISSING = ["storm_relative_helicity", "updraft_velocity"]


def fetch(url, accept=None, timeout=30):
    """GET a URL with curl. Returns (http_status, body_bytes)."""
    cmd = ["curl", "-sS", "-L", "--max-time", str(timeout), "--max-filesize", "20000000",
           "-A", USER_AGENT, "-w", "\n%{http_code}", url]
    if accept:
        cmd[1:1] = ["-H", f"Accept: {accept}"]
    out = subprocess.run(cmd, capture_output=True, check=False).stdout
    body, _, code = out.rpartition(b"\n")
    try:
        status = int(code.decode().strip() or 0)
    except ValueError:
        status = 0
    return status, body


def save(path, body):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(body)


def load_json(body):
    try:
        return json.loads(body)
    except (ValueError, TypeError):
        return None


# --- point in polygon (GeoJSON, with holes) -------------------------------

def _in_ring(lon, lat, ring):
    inside = False
    n = len(ring)
    j = n - 1
    for i in range(n):
        xi, yi = ring[i][0], ring[i][1]
        xj, yj = ring[j][0], ring[j][1]
        if (yi > lat) != (yj > lat):
            x_cross = (xj - xi) * (lat - yi) / (yj - yi) + xi
            if lon < x_cross:
                inside = not inside
        j = i
    return inside


def _in_polygon(lon, lat, rings):
    if not rings or not _in_ring(lon, lat, rings[0]):
        return False
    return not any(_in_ring(lon, lat, hole) for hole in rings[1:])


def point_in_geometry(lon, lat, geom):
    if not geom:
        return False
    if geom.get("type") == "Polygon":
        return _in_polygon(lon, lat, geom["coordinates"])
    if geom.get("type") == "MultiPolygon":
        return any(_in_polygon(lon, lat, p) for p in geom["coordinates"])
    return False


def features_containing(lon, lat, geojson):
    """Return the properties of every feature whose geometry contains the point."""
    if not geojson:
        return []
    return [f.get("properties", {}) for f in geojson.get("features", [])
            if point_in_geometry(lon, lat, f.get("geometry"))]
