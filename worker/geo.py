"""Point-in-polygon for GeoJSON (Polygon and MultiPolygon, with holes).

Moved from spike/common.py. Coordinates are GeoJSON order: [lon, lat].
"""


def _in_ring(lon, lat, ring):
    inside = False
    j = len(ring) - 1
    for i in range(len(ring)):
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
    if not isinstance(geom, dict):
        return False
    try:
        if geom.get("type") == "Polygon":
            return _in_polygon(lon, lat, geom["coordinates"])
        if geom.get("type") == "MultiPolygon":
            return any(_in_polygon(lon, lat, p) for p in geom["coordinates"])
    except (KeyError, TypeError, IndexError, ZeroDivisionError):
        return False
    return False


def features_containing(lon, lat, geojson):
    """Properties of every feature whose geometry contains the point."""
    if not isinstance(geojson, dict):
        return []
    feats = geojson.get("features")
    if not isinstance(feats, list):
        return []
    return [f.get("properties") or {} for f in feats
            if isinstance(f, dict) and point_in_geometry(lon, lat, f.get("geometry"))]
