"""Rebuild the stored aerial photos of the courses (GSI seamless photo tiles, zoom 18, ~0.48 m/px).

    python analysis/tools/fetch_aerial.py [course_id ...]      (default: every course below)

The only place that touches the network; the report itself never does. Writes `ride_report/aerial/<id>.jpg` and
`index.json`. A `shift_m` already set in index.json is kept (it is a measured correction, see docs/courses.md).
To add a course: add a line to COURSES (S, N, W, E in degrees, a little wider than the track), run this, commit.
Tiles: Geospatial Information Authority of Japan (https://maps.gsi.go.jp/development/ichiran.html) - credit them.
"""
import io
import json
import math
import sys
import time
import urllib.request
from pathlib import Path

from PIL import Image

Z = 18
URL = "https://cyberjapandata.gsi.go.jp/xyz/seamlessphoto/{z}/{x}/{y}.jpg"
OUT = Path(__file__).resolve().parent.parent / "ride_report" / "aerial"
N = 2 ** Z

# id: (name, (south, north, west, east)). tsukuba holds both TC1000 and TC2000.
COURSES = {
    "okegawa": ("桶川スポーツランド", (35.9715, 35.9755, 139.5232, 139.5280)),
    "tomin_a": ("トミン（コース A）", (36.1105, 36.1135, 140.3180, 140.3217)),
    "shiraito": ("白糸スピードランド", (35.3065, 35.3103, 138.6195, 138.6250)),
    "tsukuba": ("筑波サーキット（TC1000・TC2000）", (36.1475, 36.1535, 139.9185, 139.9265)),
    "fuji_kart": ("富士スピードウェイ カートコース", (35.3672, 35.3715, 138.9305, 138.9362)),
}


def tile_xy(lat, lon):
    return (lon + 180) / 360 * N, (1 - math.asinh(math.tan(math.radians(lat))) / math.pi) / 2 * N


def pixel_ll(px, py):
    n = N * 256.0
    return math.degrees(math.atan(math.sinh(math.pi * (1 - 2 * py / n)))), px / n * 360 - 180


def get(x, y):
    req = urllib.request.Request(URL.format(z=Z, x=x, y=y), headers={"User-Agent": "ride-coach-aerial-fetch/1.0"})
    with urllib.request.urlopen(req, timeout=30) as r:
        data = r.read()
    time.sleep(0.15)   # be gentle with the tile server
    return Image.open(io.BytesIO(data)).convert("RGB")


def build(cid, name, bounds, old):
    s, n, w, e = bounds
    ax, ay = tile_xy(n, w)
    bx, by = tile_xy(s, e)
    xs, xe, ys, ye = int(ax), int(bx), int(ay), int(by)
    img = Image.new("RGB", ((xe - xs + 1) * 256, (ye - ys + 1) * 256))
    for x in range(xs, xe + 1):
        for y in range(ys, ye + 1):
            img.paste(get(x, y), ((x - xs) * 256, (y - ys) * 256))
    img.save(OUT / f"{cid}.jpg", quality=82, optimize=True, progressive=True)
    px0, py0 = xs * 256, ys * 256
    nlat, wlon = pixel_ll(px0, py0)
    slat, elon = pixel_ll(px0 + img.width, py0 + img.height)
    return {"id": cid, "name": name, "file": f"{cid}.jpg", "z": Z, "px0": px0, "py0": py0, "w": img.width, "h": img.height,
            "bounds": [round(slat, 6), round(nlat, 6), round(wlon, 6), round(elon, 6)],
            "shift_m": old.get(cid, {}).get("shift_m", [0.0, 0.0])}


def main(ids):
    OUT.mkdir(parents=True, exist_ok=True)
    try:
        prev = json.loads((OUT / "index.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        prev = {}
    old = {c["id"]: c for c in prev.get("courses", [])}
    done = dict(old)
    for cid in ids or COURSES:
        name, bounds = COURSES[cid]
        done[cid] = build(cid, name, bounds, old)
        print(cid, done[cid]["w"], "x", done[cid]["h"])
    idx = {"attribution": prev.get("attribution", "国土地理院 地理院タイル（全国最新写真（シームレス））"),
           "source": URL, "note": prev.get("note", ""),
           "courses": [done[c] for c in COURSES if c in done]}
    (OUT / "index.json").write_text(json.dumps(idx, ensure_ascii=False, indent=1), encoding="utf-8")


if __name__ == "__main__":
    main(sys.argv[1:])
