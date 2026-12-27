"""Where a place written in words is, without asking anyone: "Lyon, France" -> 45.75, 4.85.

The list (places.tsv.gz) is made by build.py from GeoNames (https://www.geonames.org, CC BY
4.0): countries, their first-level regions and cities of 15,000 people or more, with their
Latin and Cyrillic names. The map's outline (static/vendor/world/world.json) is Natural
Earth's (public domain). A lookup never leaves the computer: a case's places are private.

What can't be placed with some certainty is None ("somewhere over the rainbow", "Moon"):
a lone word is taken for a city only when it is a big one.
"""
import csv
import gzip
import re
import threading
from functools import lru_cache
from pathlib import Path
from typing import Any, Optional

PLACES_FILE = Path(__file__).with_name("places.tsv.gz")
LONE_CITY_MIN = 100_000         # people; "Moon", "Home" and "Same" are towns too
RIVAL = 5                       # a namesake with a fifth of the people makes it a guess
NICKNAMES = {"nyc": "new york city", "new york": "new york city", "la": "los angeles", "sf": "san francisco",
             "uk": "united kingdom", "england": "united kingdom", "scotland": "united kingdom",
             "wales": "united kingdom", "great britain": "united kingdom", "usa": "united states",
             "u.s.a.": "united states", "u.s.": "united states", "us": "united states", "america": "united states",
             "uae": "united arab emirates", "czech republic": "czechia", "holland": "netherlands",
             "the netherlands": "netherlands", "russian federation": "russia", "korea": "south korea",
             "republic of korea": "south korea", "türkiye": "turkey", "viet nam": "vietnam"}
COORDINATES = re.compile(r"^\(?\s*([-+]?\d{1,2}\.\d{1,12})\s*°?\s*[,;\s]\s*([-+]?\d{1,3}\.\d{1,12})\s*°?\s*\)?$")

_lock = threading.Lock()
_index: Optional[dict[str, Any]] = None


def _fold(text: str) -> str:
    # (no pattern: it runs for each of the list's 175,000 names when it is read)
    return " ".join(text.replace("’", "'").strip(" .'\"").casefold().split())


def _load() -> dict[str, Any]:
    global _index
    with _lock:
        if _index is None:
            names: dict[str, list[dict[str, Any]]] = {}
            countries: dict[str, dict[str, Any]] = {}
            with gzip.open(PLACES_FILE, "rt", encoding="utf-8", newline="") as f:
                for kind, name, cc, region, lat, lon, people, others in csv.reader(f, delimiter="\t", quoting=csv.QUOTE_NONE):
                    place = {"kind": kind, "name": name, "cc": cc, "region": region, "lat": float(lat),
                             "lon": float(lon), "people": int(people)}
                    if kind == "country":
                        countries[cc] = place
                    for label in dict.fromkeys(_fold(n) for n in [name, *others.split("|")] if n):
                        names.setdefault(label, []).append(place)
            _index = {"names": names, "countries": countries}
        return _index


def _find(piece: str) -> list[dict[str, Any]]:
    key = _fold(piece)
    names = _load()["names"]
    return names.get(NICKNAMES.get(key, key)) or names.get(key) or []


def _answer(place: dict[str, Any], guess: bool = False) -> dict[str, Any]:
    country = _load()["countries"].get(place["cc"], {}).get("name")
    parts = [place["name"], place["region"] if place["kind"] == "city" else "", country if place["kind"] != "country" else ""]
    return {"lat": place["lat"], "lon": place["lon"], "precision": place["kind"], "country": place["cc"],
            "name": ", ".join(p for p in dict.fromkeys(parts) if p), "guess": guess}


def _flag_country(text: str) -> Optional[str]:
    letters = [chr(ord(c) - 0x1F1E6 + 65) for c in text if 0x1F1E6 <= ord(c) <= 0x1F1FF]
    return "".join(letters[:2]) if len(letters) >= 2 else None


def _resolve(pieces: list[str], country: Optional[str]) -> Optional[dict[str, Any]]:
    index = _load()
    region = None
    cities: list[tuple[str, list[dict[str, Any]]]] = []
    # the last parts say where the first ones are: "Springfield, IL 62701, USA"
    for piece in reversed(pieces):
        found = _find(piece)
        code = piece.strip().upper()
        if not found:
            found = _find(re.sub(r"(?<![\w-])(?:(?!\d)[\w-])*\d[\w-]*", "", piece))       # its post code, house number
        here = next((p for p in found if p["kind"] == "country"), None)
        if here is None and len(pieces) > 1 and code in index["countries"] and piece.strip().isupper():
            here = index["countries"][code]
        if here and country is None and not (len(pieces) == 1 and not found):
            country = here["cc"]
            continue
        inside = [p for p in found if country is None or p["cc"] == country]
        if region is None and len(pieces) > 1:
            spot = next((p for p in inside if p["kind"] == "region"), None)
            if spot and piece is not pieces[0]:
                region, country = spot, country or spot["cc"]
                continue
        if inside:
            cities.append((piece, inside))
    for _, found in reversed(cities):       # the most exact is written first
        towns = sorted((p for p in found if p["kind"] == "city" and (country is None or p["cc"] == country)),
                       key=lambda p: -p["people"])
        named = [p for p in towns if region is None or p["region"] == region["name"]]
        towns = named or towns
        sure = country is not None or region is not None
        if towns and (sure or towns[0]["people"] >= LONE_CITY_MIN):
            return _answer(towns[0], guess=len(towns) > 1 and towns[1]["people"] * RIVAL > towns[0]["people"])
        spot = next((p for p in found if p["kind"] == "region" and (country is None or p["cc"] == country)), None)
        if spot:
            return _answer(spot)
    if region:
        return _answer(region)
    return _answer(index["countries"][country]) if country in index["countries"] else None


@lru_cache(maxsize=4096)
def _locate(text: str) -> Optional[dict[str, Any]]:
    exact = COORDINATES.match(text)
    if exact:
        lat, lon = float(exact[1]), float(exact[2])
        if abs(lat) <= 90 and abs(lon) <= 180 and (lat or lon):
            return {"lat": lat, "lon": lon, "precision": "point", "country": None, "name": f"{lat:.5f}, {lon:.5f}",
                    "guess": False}
        return None
    country = _flag_country(text)
    if country not in _load()["countries"]:
        country = None
    words = re.sub(r"[^\w\s,.'’/|•·;()&-]", " ", text)
    for part in re.split(r"[/|•·;()&]|\s[-–]\s|\band\b", words):      # "Kyiv / Berlin": the first one known
        pieces = [p.strip() for p in part.split(",") if re.search(r"[^\W\d_]", p)][-6:]
        found = _resolve(pieces, country) if pieces else None
        if found:
            return found
    return _answer(_load()["countries"][country]) if country else None


def locate(text: Any, country: bool = False) -> Optional[dict[str, Any]]:
    """{"lat", "lon", "precision": point/city/region/country, "country": code, "name", "guess":
    several places have the name} for a place as someone wrote it; None when it isn't known.
    ``country``: the text is a country, maybe its two-letter code."""
    text = re.sub(r"\s+", " ", str(text or "")).strip()
    if not 2 <= len(text) <= 200:
        return None
    if country and re.fullmatch(r"[A-Za-z]{2}", text):
        named = _load()["countries"].get(text.upper())
        return _answer(named) if named else None
    found = _locate(text)
    return dict(found) if found else None
