"""Saved locations: up to three, stored in locations.json in the private state dir.

    {"schema": 1, "locations": [{"id": "home", "name": "Home", "lat": 36.19, "lon": -86.52}]}

The first location is "home". Coordinates come from a selected match or manual entry.
"""

import re

from .state import read_local, write_local

MAX_LOCATIONS = 3
MAX_NAME = 24
_ID = re.compile(r"^[a-z0-9][a-z0-9-]{0,15}$")
_NAME_BAD = re.compile(r"[\x00-\x1f\x7f<>&]")


def valid_location(loc):
    if not isinstance(loc, dict):
        return False
    lat, lon, name, lid = loc.get("lat"), loc.get("lon"), loc.get("name"), loc.get("id")
    return (isinstance(lid, str) and bool(_ID.match(lid))
            and isinstance(name, str) and 0 < len(name) <= MAX_NAME and not _NAME_BAD.search(name)
            and isinstance(lat, (int, float)) and not isinstance(lat, bool) and -90 <= lat <= 90
            and isinstance(lon, (int, float)) and not isinstance(lon, bool) and -180 <= lon <= 180)


def load(directory):
    """Valid saved locations, in order. Bad or duplicate entries are dropped."""
    doc = read_local(directory / "locations.json", {}, max_bytes=8192)
    out, seen = [], set()
    for loc in (doc.get("locations") if isinstance(doc, dict) else None) or []:
        if valid_location(loc) and loc["id"] not in seen:
            seen.add(loc["id"])
            out.append({"id": loc["id"], "name": loc["name"],
                        "lat": round(float(loc["lat"]), 4), "lon": round(float(loc["lon"]), 4)})
        if len(out) == MAX_LOCATIONS:
            break
    return out


def save(directory, locations):
    if len(locations) > MAX_LOCATIONS or not all(valid_location(x) for x in locations):
        raise ValueError("invalid locations")
    if len({x["id"] for x in locations}) != len(locations):
        raise ValueError("duplicate location id")
    write_local(directory / "locations.json", {"schema": 1, "locations": locations})


def slug(name, taken):
    base = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")[:16] or "place"
    if not _ID.match(base):
        base = "place"
    candidate, n = base, 2
    while candidate in taken:
        suffix = f"-{n}"
        candidate, n = base[:16 - len(suffix)] + suffix, n + 1
    return candidate


def set_slot(directory, slot, name, lat, lon, expected=None):
    """Set location 1..3. Slot 1 is home. Returns the saved list."""
    locs = load(directory)
    if not 1 <= slot <= MAX_LOCATIONS or slot > len(locs) + 1:
        raise ValueError(f"slot must be 1..{min(MAX_LOCATIONS, len(locs) + 1)}")
    existing = locs[slot - 1]["id"] if slot <= len(locs) else ""
    if expected is not None and expected != existing:
        raise ValueError("location slot has changed; try again after refresh")
    taken = {x["id"] for i, x in enumerate(locs) if i != slot - 1}
    lid = "home" if slot == 1 else slug(name, taken | {"home"})
    entry = {"id": lid, "name": name, "lat": round(lat, 4), "lon": round(lon, 4)}
    if not valid_location(entry):
        raise ValueError("invalid name or coordinates")
    if slot <= len(locs):
        locs[slot - 1] = entry
    else:
        locs.append(entry)
    save(directory, locs)
    return locs


def remove_slot(directory, slot):
    locs = load(directory)
    if not 2 <= slot <= len(locs):
        raise ValueError("only locations 2 and 3 can be removed; change home with set")
    del locs[slot - 1]
    save(directory, locs)
    return locs


def match_label(match):
    if match["zip"]:
        return f"ZIP {match['zip']}"
    suffix = f", {match['state']}"
    name = _NAME_BAD.sub("", match["name"])
    return name[:MAX_NAME - len(suffix)].rstrip() + suffix
