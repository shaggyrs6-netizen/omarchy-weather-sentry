"""On-demand radar helper. Never shares the alert worker's lock, budget or queue."""
import argparse
import gzip
import hashlib
import json
import math
import os
from pathlib import Path
import re
import struct
import sys
import tempfile
import time
from datetime import datetime
from urllib.parse import urlencode
from xml.etree import ElementTree

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from worker import locations, net, state

RADAR = "https://opengeo.ncep.noaa.gov/geoserver/conus/conus_bref_qcd/ows?"
MAP = "https://basemap.nationalmap.gov/arcgis/rest/services/USGSImageryOnly/MapServer/export?"
CAPS = RADAR + "service=WMS&version=1.3.0&request=GetCapabilities"
WIDTH, HEIGHT = 840, 480
MAX_AGE = 15 * 60
CAPS_TTL = 120
LIMITS = {"catalog": 750, "map": 90, "frame": 1800}
IMAGE_NAME = re.compile(r"(map|frame)-[0-9a-f]{32}\.png")


def project(lat, lon):
    radius = 6378137
    return (radius * math.radians(lon), radius * math.asinh(math.tan(math.radians(lat))))


def towns(box):
    """Local names in population order. QML checks the room for each actual label."""
    left, bottom, right, top = map(int, box.split(","))
    labels = []
    try:
        with gzip.open(Path(__file__).with_name("radar-towns.tsv.gz"), "rt") as rows:
            for row in rows:
                name, lat, lon = row.rstrip().split("\t")
                x, y = project(float(lat), float(lon))
                if left < x < right and bottom < y < top:
                    labels.append(dict(name=name, x=(x-left)/(right-left), y=(top-y)/(top-bottom)))
                    if len(labels) >= 100:
                        break
    except (OSError, EOFError, ValueError):
        return []
    return labels


def bounds(lat, lon, miles):
    """Web Mercator. Snap the box to a grid and place the pin locally."""
    if not (24 <= lat <= 50 and -125 <= lon <= -66):
        raise ValueError("outside CONUS")
    x, y = project(lat, lon)
    # Whole 7:4 boxes, avoiding any change of aspect ratio by either server.
    unit = round(miles * 1609.344 / math.cos(math.radians(lat)) / 14)
    dx, dy = 7 * unit, 4 * unit
    cx, cy = (round(n / 10000) * 10000 for n in (x, y))
    box = f"{cx-dx},{cy-dy},{cx+dx},{cy+dy}"
    return box, (0.5 + (x-cx)/(2*dx), 0.5 - (y-cy)/(2*dy))


def catalog(raw, now):
    if len(raw) > 500000 or b"<!DOCTYPE" in raw.upper():
        raise ValueError("bad catalog")
    doc = ElementTree.fromstring(raw)
    dim = doc.find(".//{*}Dimension[@name='time']")
    times = set()
    for s in (dim.text if dim is not None and dim.text else "").split(","):
        s = s.strip()
        if re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d+)?Z", s):
            stamp = datetime.fromisoformat(s[:-1] + "+00:00").timestamp()
            if now - 3 * 3600 <= stamp <= now + 60:
                times.add((stamp, s))
    if not times:
        raise ValueError("no usable scans")
    return sorted(times)


def samples(times, minutes):
    """Use actual scans, with stable five/ten minute buckets for cache reuse."""
    end = times[-1][0]
    step = 600 if minutes == 120 else 300
    buckets = {}
    for stamp, iso in times:
        if end - minutes * 60 <= stamp <= end:
            buckets[int(stamp // step)] = (stamp, iso)
    return list(buckets.values())


def image_urls(box, iso):
    base = MAP + urlencode(dict(bbox=box, bboxSR=3857, imageSR=3857, size=f"{WIDTH},{HEIGHT}",
                                format="png32", f="image"))
    frame = RADAR + urlencode(dict(service="WMS", version="1.3.0", request="GetMap",
                                   layers="conus_bref_qcd", styles="", crs="EPSG:3857",
                                   bbox=box, width=WIDTH, height=HEIGHT, format="image/png",
                                   transparent="TRUE", time=iso))
    return base, frame


def check_png(blob):
    if (len(blob) > 3_000_000 or not blob.startswith(b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR")
            or blob[16:24] != struct.pack(">II", WIDTH, HEIGHT)
            or not blob.endswith(b"IEND\xaeB\x60\x82")):
        raise ValueError("bad image")
    return blob


def request(budget, key, url, validate):
    now = time.time()
    if not budget.allowed(key, now):
        raise net.FeedError(429)
    budget.spend(key, now, 0)
    try:
        data = validate(net.get_json(url, timeout=10, binary=True))
    except net.FeedError as error:
        budget.failure(key, now, error.code, error.retry_after)
        raise
    except (ValueError, ElementTree.ParseError):
        budget.failure(key, now, -1)
        raise net.FeedError(-1) from None
    budget.success(key)
    return data


def image(directory, budget, kind, url):
    digest = hashlib.sha256(url.encode()).hexdigest()[:32]
    path = directory / f"{kind}-{digest}.png"
    if path.is_symlink():
        raise ValueError("unsafe path")
    if path.is_file() and 0 <= time.time() - path.stat().st_mtime < (86400 if kind == "map" else 10800):
        try:
            if path.stat().st_size <= 3_000_000:
                check_png(path.read_bytes())
                return path.as_uri()
        except ValueError:
            pass
    data = request(budget, kind, url, check_png)
    with tempfile.NamedTemporaryFile(dir=directory, delete=False, prefix=".radar-") as out:
        out.write(data)
    os.replace(out.name, path)
    return path.as_uri()


def prune(directory, now):
    # Only age out this helper's own generated PNGs.
    files = [p for p in directory.iterdir() if IMAGE_NAME.fullmatch(p.name)
             and not p.is_symlink() and p.is_file()]
    files.sort(key=lambda p: p.stat().st_mtime, reverse=True)
    size = 0
    for p in files:
        info = p.stat()
        size += info.st_size
        if now-info.st_mtime > (86400 if p.name.startswith("map-") else 10800) or size > 48000000:
            p.unlink()


def scans(directory, budget, now):
    path = directory / "scans.json"
    cached = state.read_local(path, {})
    if isinstance(cached, dict) and 0 <= now - cached.get("fetched", 0) < CAPS_TTL:
        return cached["times"], False
    try:
        times = request(budget, "catalog", CAPS, lambda raw: catalog(raw, now))
    except net.FeedError:
        if isinstance(cached, dict) and cached.get("times") and 0 <= now-cached["fetched"] < 3600:
            return cached["times"], True
        raise
    state.write_local(path, {"fetched": now, "times": times})
    return times, False


def run(directory, loc, miles, minutes, emit):
    try:
        box, pin = bounds(loc["lat"], loc["lon"], miles)
    except ValueError:
        emit({"error": "coverage"})
        return
    now = time.time()
    prune(directory, now)
    budget = state.Budget(directory, LIMITS)
    times, offline = scans(directory, budget, now)
    sequence = samples(times, minutes)
    if not -60 <= now - times[-1][0] <= MAX_AGE:
        emit({"error": "stale"})
        return
    base = image(directory, budget, "map", image_urls(box, "")[0])
    labels = towns(box)
    frames = []
    for stamp, iso in reversed(sequence):
        try:
            url = image(directory, budget, "frame", image_urls(box, iso)[1])
        except net.FeedError:
            continue
        if not frames and time.time() - stamp > MAX_AGE:
            emit({"error": "stale"})
            return
        frames.insert(0, {"stamp": stamp, "src": url})
        if len(frames) == 1:
            emit({"base": base, "pin": pin, "towns": labels, "frames": frames.copy(), "loading": True, "offline": offline})
    if not frames:
        emit({"error": "unavailable"})
        return
    emit({"base": base, "pin": pin, "towns": labels, "frames": frames, "offline": offline,
          "partial": len(frames) != len(sequence)})


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--state-dir", type=Path, default=state.DEFAULT_STATE)
    parser.add_argument("--place", required=True)
    parser.add_argument("--miles", type=int, choices=(70, 140, 280), required=True)
    parser.add_argument("--minutes", type=int, choices=(30, 60, 120), required=True)
    args = parser.parse_args()
    def emit(value):
        manifest = Path.home() / ".config/omarchy/plugins/com.omastorm.radar/manifest.json"
        print(json.dumps(dict(value, omastorm=manifest.is_file()), allow_nan=False), flush=True)
    lock = None
    try:
        parent = state.private_directory(args.state_dir.absolute())
        loc = next(p for p in locations.load(parent) if p["id"] == args.place)
        directory = state.private_directory(parent / "radar")
        lock = state.WorkerLock(directory, "radar.lock")
        if not lock.acquire():
            emit({"error": "busy"})
            return
        def report(value):
            emit(dict(value, lat=loc["lat"], lon=loc["lon"]))
        run(directory, loc, args.miles, args.minutes, report)
    except (OSError, ValueError, KeyError, TypeError, StopIteration, net.FeedError):
        emit({"error": "unavailable"})
    finally:
        if lock:
            lock.release()


if __name__ == "__main__":
    main()
