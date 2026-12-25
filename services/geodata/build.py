"""Makes places.tsv.gz and static/vendor/world/world.json (see __init__.py). Run once in a while:

    python services/geodata/build.py FOLDER

with, in FOLDER, GeoNames' cities.zip (cities15000.zip), admin1.txt (admin1CodesASCII.txt) and
countryInfo.txt, and Natural Earth's world.geojson (ne_110m_admin_0_countries) and
world50.geojson (ne_50m_admin_0_countries).
"""
import gzip
import json
import re
import sys
import zipfile
from pathlib import Path

HERE = Path(__file__).parent
OUTLINE = HERE.parents[1] / "static" / "vendor" / "world" / "world.json"
CYRILLIC = re.compile(r"[а-яёіїєґ'’ -]+", re.I)
LATIN = re.compile(r"[a-zà-öø-ÿāăąćčďēęěğīłńňōőœřśşšťūůűźżž'’ .-]{4,}", re.I)
TOLERANCE = 0.05        # degrees a coast may be off


def simplify(points, tolerance=TOLERANCE):
    """Douglas-Peucker."""
    keep, stack = {0, len(points) - 1}, [(0, len(points) - 1)]
    while stack:
        a, b = stack.pop()
        (x1, y1), (x2, y2) = points[a], points[b]
        dx, dy = x2 - x1, y2 - y1
        size = (dx * dx + dy * dy) ** 0.5
        far, at = 0, None
        for i in range(a + 1, b):
            x, y = points[i]
            d = abs(dy * (x - x1) - dx * (y - y1)) / size if size else ((x - x1) ** 2 + (y - y1) ** 2) ** 0.5
            if d > far:
                far, at = d, i
        if at is not None and far > tolerance:
            keep.add(at)
            stack += [(a, at), (at, b)]
    return [points[i] for i in sorted(keep)]


def main(folder: Path) -> None:
    label = {}
    for feature in json.loads((folder / "world50.geojson").read_text(encoding="utf-8"))["features"]:
        p = feature["properties"]
        label[p["ISO_A2_EH"]] = (p["LABEL_Y"], p["LABEL_X"])
    regions = {}
    for line in (folder / "admin1.txt").read_text(encoding="utf-8").splitlines():
        code, name, ascii_name, _ = line.split("\t")
        regions[code] = (name, ascii_name)
    cities, by_region, capitals = [], {}, {}
    text = zipfile.ZipFile(folder / "cities.zip").read("cities15000.txt").decode("utf-8")
    for line in text.splitlines():
        c = line.split("\t")
        name, ascii_name, others, lat, lon, kind, cc, admin, people = \
            c[1], c[2], c[3].split(","), float(c[4]), float(c[5]), c[7], c[8], c[10], int(c[14] or 0)
        if kind in ("PPLX", "PPLH", "PPLQ", "PPLW") and people < 100_000:       # quarters, former places
            continue
        names = [ascii_name] + [n for n in others if n and (CYRILLIC.fullmatch(n) or people >= 100_000 and LATIN.fullmatch(n))]
        region = regions.get(f"{cc}.{admin}", ("", ""))[0]
        cities.append(["city", name, cc, region, f"{lat:.3f}", f"{lon:.3f}", str(people),
                       "|".join(dict.fromkeys(n for n in names if n != name))])
        by_region.setdefault(f"{cc}.{admin}", []).append((people or 1, lat, lon))
        if kind == "PPLC":
            capitals[cc] = (lat, lon)
    rows = []
    for line in (folder / "countryInfo.txt").read_text(encoding="utf-8").splitlines():
        if line.startswith("#") or not line.strip():
            continue
        c = line.split("\t")
        at = label.get(c[0]) or capitals.get(c[0])
        if at:
            rows.append(["country", c[4], c[0], "", f"{at[0]:.3f}", f"{at[1]:.3f}", c[7] or "0", c[1]])
    for code, (name, ascii_name) in regions.items():
        inside = by_region.get(code)
        if not inside:
            continue
        total = sum(p for p, _, _ in inside)
        short = [code[3:]] if code[:3] == "US." else []
        rows.append(["region", name, code[:2], "", f"{sum(p * a for p, a, _ in inside) / total:.3f}",
                     f"{sum(p * o for p, _, o in inside) / total:.3f}", str(total), "|".join([ascii_name] * (ascii_name != name) + short)])
    rows += cities
    with gzip.GzipFile(HERE / "places.tsv.gz", "wb", compresslevel=9, mtime=0) as f:
        f.write("".join("\t".join(r) + "\n" for r in rows).encode("utf-8"))

    shapes = []
    for feature in json.loads((folder / "world50.geojson").read_text(encoding="utf-8"))["features"]:
        geometry = feature["geometry"]
        polygons = [geometry["coordinates"]] if geometry["type"] == "Polygon" else geometry["coordinates"]
        rings = []
        for polygon in polygons:
            ring = simplify([tuple(p[:2]) for p in polygon[0]])
            if len(ring) >= 4:
                rings.append([n for x, y in ring for n in (round(x * 100), round(y * 100))])
        if rings and feature["properties"]["NAME"] != "Antarctica":
            shapes.append({"name": feature["properties"]["NAME"], "code": feature["properties"]["ISO_A2_EH"], "rings": rings})
    OUTLINE.parent.mkdir(parents=True, exist_ok=True)
    OUTLINE.write_text(json.dumps(shapes, separators=(",", ":"), ensure_ascii=False), encoding="utf-8")


if __name__ == "__main__":
    main(Path(sys.argv[1]))
