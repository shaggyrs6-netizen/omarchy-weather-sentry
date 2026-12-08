"""WPC Winter Storm Severity Index (WSSI) from its KMZ files. Standard library only.

A KMZ is a zip holding one KML document. Each Placemark is one area with an impact level
in ExtendedData (IMPACT: MINOR, MODERATE, MAJOR, EXTREME or WINTER WEATHER AREA) and its
issue and valid times. The day 1 file is about 0.6 MB zipped and 5.6 MB unzipped, so the
KML is streamed and each Placemark is dropped once read.

Labels are passed through verbatim (safety rule 1 applies to outlooks too).
Limits: at most 4 zip members, the KML at most 60 MB unzipped.
"""

import io
import zipfile
import xml.etree.ElementTree as ET

from .net import FeedError

NS = "{http://www.opengis.net/kml/2.2}"
MAX_MEMBERS = 4
MAX_KML_BYTES = 60_000_000
# Highest first. Anything else WPC adds later is still shown, after these.
SEVERITY = ("EXTREME", "MAJOR", "MODERATE", "MINOR", "WINTER WEATHER AREA")


def _ring(text):
    pts = []
    for chunk in (text or "").split():
        parts = chunk.split(",")
        if len(parts) >= 2:
            try:
                pts.append((float(parts[0]), float(parts[1])))
            except ValueError:
                return []
    return pts if len(pts) >= 4 else []


def _in_ring(lon, lat, ring):
    inside, j = False, len(ring) - 1
    for i in range(len(ring)):
        xi, yi = ring[i]
        xj, yj = ring[j]
        if (yi > lat) != (yj > lat) and lon < (xj - xi) * (lat - yi) / (yj - yi) + xi:
            inside = not inside
        j = i
    return inside


def _polygons(placemark):
    for poly in placemark.iter(NS + "Polygon"):
        outer = _ring(poly.findtext(f"{NS}outerBoundaryIs/{NS}LinearRing/{NS}coordinates"))
        if not outer:
            continue
        holes = [_ring(r.findtext(f"{NS}LinearRing/{NS}coordinates"))
                 for r in poly.findall(NS + "innerBoundaryIs")]
        xs, ys = [p[0] for p in outer], [p[1] for p in outer]
        yield (min(xs), max(xs), min(ys), max(ys)), outer, [h for h in holes if h]


def _contains(polys, lon, lat):
    for (x0, x1, y0, y1), outer, holes in polys:
        if x0 <= lon <= x1 and y0 <= lat <= y1 and _in_ring(lon, lat, outer) \
                and not any(_in_ring(lon, lat, h) for h in holes):
            return True
    return False


def _kml_stream(kmz):
    try:
        z = zipfile.ZipFile(io.BytesIO(kmz))
    except (zipfile.BadZipFile, ValueError):
        raise FeedError(-1) from None
    infos = z.infolist()
    kmls = [i for i in infos if i.filename.lower().endswith(".kml")]
    if len(infos) > MAX_MEMBERS or len(kmls) != 1 or kmls[0].file_size > MAX_KML_BYTES:
        raise FeedError(-1)
    return z.open(kmls[0])


def parse_wssi(kmz, points):
    """points: {key: (lat, lon)}. Returns {key: {"labels": [...], "issued", "start", "end"}}.

    labels: distinct impact levels whose areas contain the point, highest first, verbatim.
    Times are WPC's own strings (for example "16Z 2026/12/08"), verbatim.
    """
    found = {k: set() for k in points}
    meta = {}
    try:
        for _, el in ET.iterparse(_kml_stream(kmz), events=("end",)):
            if el.tag != NS + "Placemark":
                continue
            data = {d.get("name"): (d.findtext(NS + "value") or "").strip()
                    for d in el.iter(NS + "Data")}
            label = data.get("IMPACT") or (el.findtext(NS + "name") or "").strip()
            if not meta and data.get("ISSUE_TIME"):
                meta = {"issued": data.get("ISSUE_TIME"), "start": data.get("START_TIME"),
                        "end": data.get("END_TIME"), "valid": data.get("VALID_TIME")}
            if label and len(label) <= 60:
                polys = list(_polygons(el))
                for key, (lat, lon) in points.items():
                    if label not in found[key] and _contains(polys, lon, lat):
                        found[key].add(label)
            el.clear()
    except ET.ParseError:
        raise FeedError(-1) from None

    def order(label):
        return (SEVERITY.index(label) if label in SEVERITY else len(SEVERITY), label)
    return {k: {"labels": sorted(v, key=order), **meta} for k, v in found.items()}
