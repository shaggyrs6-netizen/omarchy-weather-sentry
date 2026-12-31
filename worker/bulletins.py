"""Read recent public NWS CAP bulletins for the outage panel only.

The directory is a log, never an active-alert list. Rebuild from the newest
records on each check. Never merge these into the primary alert cache.
"""
import re
from datetime import datetime, timezone
from xml.etree import ElementTree as ET

from worker.geo import point_in_geometry
from worker.net import FeedError

BASE = "https://tgftp.nws.noaa.gov/SL.us008001/DF.xml/DC.cap/"
NS = "{urn:oasis:names:tc:emergency:cap:1.2}"
EVENTS = {"TO-W": "Tornado Warning", "SV-W": "Severe Thunderstorm Warning",
          "TO-A": "Tornado Watch", "SV-A": "Severe Thunderstorm Watch"}
FILE = re.compile(r"T_XOUS\d{2}_C_KWBC_(\d{14})_(urn:oid:2\.49\.0\.1\.840\.0\.([a-f0-9]{40})\.\d+\.\d+)"
                  r"-O-([A-Z]{3})-([A-Z0-9]{4})-(TO|SV)-(W|A)-(\d{4})\.xml")
MAX_FILES = 6
INDEX_BYTES = 524288


def region(doc):
    props = doc.get("properties") if isinstance(doc, dict) else None
    if isinstance(props, dict):
        county = re.fullmatch(r"https://api\.weather\.gov/zones/county/([A-Z]{2}C\d{3})",
                              str(props.get("county")))
        office = str(props.get("cwa"))
        if county and re.fullmatch("[A-Z]{3}", office):
            return {"county": county[1], "office": "K" + office}
    raise FeedError(-1)


def stamp(value):
    t = datetime.fromisoformat(value)
    if t.tzinfo is None:
        raise ValueError
    return t.timestamp()


def matches(area, loc, county, warning):
    polygons = area.findall(NS + "polygon")
    if not polygons:
        return not warning and any(
            g.findtext(NS + "valueName") == "UGC" and county in g.findtext(NS + "value", "").split()
            for g in area.findall(NS + "geocode"))
    for poly in polygons:
        ring = []
        for pair in poly.text.split():
            lat, lon = map(float, pair.split(","))
            if not (-90 <= lat <= 90 and -180 <= lon <= 180):
                raise ValueError
            ring.append((lon, lat))
        if len(ring) < 4 or ring[0] != ring[-1]:
            raise ValueError
        if point_in_geometry(loc["lon"], loc["lat"], {"type": "Polygon", "coordinates": [ring]}):
            return True
    return False


def parse(raw, file, loc, county, now):
    if len(raw) > 131072 or b"<!" in raw or b"\x00" in raw:
        raise ValueError
    root = ET.fromstring(raw.decode("utf-8"))
    _, ident, _, action, office, phen, sig, number = file.groups()
    if (root.tag != NS + "alert" or root.findtext(NS + "identifier") != ident
            or root.findtext(NS + "status") != "Actual" or root.findtext(NS + "scope") != "Public"
            or root.findtext(NS + "sender") != "w-nws.webmaster@noaa.gov"
            or root.findtext(NS + "msgType") not in ("Alert", "Update")):
        raise ValueError
    sent = stamp(root.findtext(NS + "sent"))
    info, = [i for i in root.findall(NS + "info") if i.findtext(NS + "language") == "en-US"]
    event = info.findtext(NS + "event")
    if event != EVENTS[phen + "-" + sig]:
        raise ValueError
    vtec, = [p.findtext(NS + "value") for p in info.findall(NS + "parameter")
             if p.findtext(NS + "valueName") == "VTEC"]
    prefix = f"/O.{action}.{office}.{phen}.{sig}.{number}."
    if not vtec.startswith(prefix) or not re.fullmatch(r"\d{6}T\d{4}Z-\d{6}T\d{4}Z/", vtec[len(prefix):]):
        raise ValueError
    end = datetime.strptime(vtec[-13:], "%y%m%dT%H%MZ/").replace(tzinfo=timezone.utc).timestamp()
    expires = min(end, stamp(info.findtext(NS + "expires")))
    if not (now - 21600 <= sent <= now < expires and stamp(info.findtext(NS + "effective")) <= now):
        return None
    if any(matches(a, loc, county, sig == "W") for a in info.findall(NS + "area")):
        return {"event": event, "office": office, "sent": sent, "until": expires}


def recent(fetch, loc, area, now):
    try:
        raw = fetch(BASE + "ls-lt", binary=True, timeout=5, prefix=INDEX_BYTES)
        # A range may cut off the final line. The directory is newest first.
        lines = raw.decode("ascii").split("\n")[:-1]
        if len(raw) > INDEX_BYTES or len(lines) < 2 or not lines[0].startswith("total "):
            raise ValueError
        newest = 0
        groups = {}
        for line in lines[1:]:
            name = line.split()[-1]
            date = datetime.strptime(name.split("_")[4], "%Y%m%d%H%M%S").replace(tzinfo=timezone.utc)
            newest = max(newest, date.timestamp())
            if date.timestamp() < now - 21600:
                continue
            if not any(f"-{area['office']}-{p}-" in name for p in ("TO", "SV")):
                continue
            m = FILE.fullmatch(name)
            if not m:
                raise ValueError
            groups.setdefault(m.group(6, 7, 8), []).append(m)
        if not 0 <= now - newest <= 300:
            raise ValueError
        items = []
        remaining = MAX_FILES
        for group in groups.values():
            # A single issuance can cancel some counties and continue others.
            # Never revive an older issuance, even if its expiry is still ahead.
            latest = max(group, key=lambda m: m[1])
            if len({f[3] for f in group if f[1] == latest[1]}) != 1:
                continue
            for f in group:
                if f[3] != latest[3] or f[4] not in ("NEW", "CON", "EXT", "EXA", "EXB", "COR"):
                    continue
                if not remaining:
                    raise ValueError
                remaining -= 1
                item = parse(fetch(BASE + f[0], binary=True, timeout=4), f, loc, area["county"], now)
                if item and item not in items:
                    items.append(item)
        return {"asOf": newest, "items": items}
    except (ValueError, TypeError, IndexError, KeyError, AttributeError, OverflowError, ET.ParseError):
        raise FeedError(-1) from None
