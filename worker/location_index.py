"""Search the bundled US Census place and ZIP-area reference points offline."""

import csv
import gzip
import re
import unicodedata
from pathlib import Path


INDEX = Path(__file__).with_name("us-locations.tsv.gz")
MAX_QUERY = 80
MAX_RESULTS = 8


def rows():
    with gzip.open(INDEX, "rt", encoding="utf-8", newline="") as stream:
        yield from csv.reader(stream, delimiter="\t")


def normalize(text):
    text = unicodedata.normalize("NFKD", text.casefold())
    return " ".join(re.findall(r"[^\W_]+", "".join(c for c in text if not unicodedata.combining(c))))


def result(kind, code, name, state):
    return {"id": f"{kind}-{code}", "name": name, "state": state, "zip": code if kind == "zip" else ""}


def search(query):
    query = query.strip()
    if not 2 <= len(query) <= MAX_QUERY:
        return []
    if re.fullmatch(r"[0-9]{5}(?:-[0-9]{4})?", query):
        return [result(kind, code, name, state) for kind, code, name, state, _, _ in rows()
                if kind == "zip" and code == query[:5]]

    city, _, state = query.partition(",")
    city, state = normalize(city), normalize(state)
    if len(city) < 2:
        return []
    matches = []
    for kind, code, name, region, _, _ in rows():
        if kind != "place" or (state and state != region.lower()):
            continue
        key = normalize(name)
        if key.startswith(city) or f"{key} {region.lower()}" == city:
            matches.append((key != city and f"{key} {region.lower()}" != city, key, region, code, name))
    return [result("place", code, name, region)
            for _, _, region, code, name in sorted(matches)[:MAX_RESULTS]]


def resolve(match_id):
    kind, _, code = match_id.partition("-")
    if not re.fullmatch(r"(?:place-[0-9]{7}|zip-[0-9]{5})", match_id):
        raise ValueError("invalid location match")
    for row_kind, row_code, name, state, lat, lon in rows():
        if (row_kind, row_code) == (kind, code):
            return result(kind, code, name, state), float(lat), float(lon)
    raise ValueError("location match unavailable")
