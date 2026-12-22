"""Aerial photo under the riding line (the corner pages).

The photos are Geospatial Information Authority of Japan (GSI) tiles, stored per course in `aerial/` (see
`aerial/index.json`; `analysis/tools/fetch_aerial.py` makes them). Nothing is fetched while analysing: the page
cuts the part it needs out of the stored picture, in the metre frame the channels use (`ch["origin"]`).

* find(lat, lon)                   the stored course a log was ridden on, or None
* render(entry, origin, xlim, ylim) the picture for that window as an RGBA array + its extent, to `imshow`

`shift_m` in the index moves the photo (east, north, metres) when a log's line runs beside the road in it.
"""
import json
import math
from pathlib import Path

import numpy as np

from .geo import EARTH_R

DIR = Path(__file__).resolve().parent / "aerial"
CREDIT = {"ja": "航空写真: 国土地理院 地理院タイル", "en": "Aerial photo: GSI Japan tiles"}   # printed on the map
_index = None
_images = {}


def index():
    """The stored courses ({} when the folder is not there, e.g. a trimmed copy of the package)."""
    global _index
    if _index is None:
        try:
            _index = json.loads((DIR / "index.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {"courses": []}   # not loaded yet (the web page writes it at start): ask again next time
    return _index


def _have(entry):
    return (DIR / entry["file"]).exists()


def find(lat, lon, need_file=True):
    """The stored photo whose area holds the middle (median position) of a log, or None.

    need_file=False names the course even when its picture is not loaded yet (the web page asks first, then loads it)."""
    lat = np.asarray(lat, dtype=float)
    lon = np.asarray(lon, dtype=float)
    ok = np.isfinite(lat) & np.isfinite(lon) & ((lat != 0) | (lon != 0))
    if not ok.any():
        return None
    mlat, mlon = float(np.median(lat[ok])), float(np.median(lon[ok]))
    for c in index()["courses"]:
        s, n, w, e = c["bounds"]
        if s <= mlat <= n and w <= mlon <= e and (_have(c) or not need_file):
            return c
    return None


def _load(entry):
    if entry["id"] not in _images:
        from matplotlib import image
        a = image.imread(str(DIR / entry["file"]))
        if a.dtype != np.uint8:   # imread gives floats 0..1 for PNG; the photos are JPEG (uint8)
            a = (a[..., :3] * 255).astype(np.uint8)
        _images[entry["id"]] = a[..., :3]
    return _images[entry["id"]]


def _pixel(lat, lon, z):
    """Web Mercator pixel (x, y) of a position at zoom z (256 px tiles)."""
    n = 256.0 * 2 ** z
    x = (np.asarray(lon, dtype=float) + 180.0) / 360.0 * n
    y = (1.0 - np.arcsinh(np.tan(np.radians(np.asarray(lat, dtype=float)))) / math.pi) / 2.0 * n
    return x, y


def render(entry, origin, xlim, ylim, max_px=380):
    """The photo for a window of the metre frame around `origin` (lat, lon): (RGBA uint8, (x0, x1, y0, y1)).

    Samples the stored picture on a regular metre grid (bilinear), `max_px` on the longer side at most (the
    pictures are ~0.5 m per pixel; the SVG pages carry the result as an embedded PNG, so it is kept small).
    Outside the stored picture the result is transparent."""
    x0, x1 = float(xlim[0]), float(xlim[1])
    y0, y1 = float(ylim[0]), float(ylim[1])
    img = _load(entry)
    lat0, lon0 = origin
    se, sn = entry.get("shift_m", [0.0, 0.0])
    step = max(x1 - x0, y1 - y0) / max_px
    step = max(step, 0.45)                     # no finer than the photo itself
    nx, ny = max(2, int(round((x1 - x0) / step))), max(2, int(round((y1 - y0) / step)))
    gx = x0 + (np.arange(nx) + 0.5) * (x1 - x0) / nx
    gy = y1 - (np.arange(ny) + 0.5) * (y1 - y0) / ny          # row 0 = north
    X, Y = np.meshgrid(gx - se, gy - sn)                      # a shifted photo: look up the place it was moved from
    lat = lat0 + np.degrees(Y / EARTH_R)
    lon = lon0 + np.degrees(X / (EARTH_R * math.cos(math.radians(lat0))))
    px, py = _pixel(lat, lon, entry["z"])
    px, py = px - entry["px0"] - 0.5, py - entry["py0"] - 0.5
    h, w = img.shape[:2]
    inside = (px >= 0) & (px <= w - 1) & (py >= 0) & (py <= h - 1)
    ix, iy = np.clip(np.floor(px).astype(int), 0, w - 2), np.clip(np.floor(py).astype(int), 0, h - 2)
    fx, fy = (px - ix)[..., None], (py - iy)[..., None]
    a = img.astype(float)
    out = (a[iy, ix] * (1 - fx) * (1 - fy) + a[iy, ix + 1] * fx * (1 - fy)
           + a[iy + 1, ix] * (1 - fx) * fy + a[iy + 1, ix + 1] * fx * fy)
    rgba = np.concatenate([np.clip(out, 0, 255), np.where(inside, 255.0, 0.0)[..., None]], axis=2).astype(np.uint8)
    return rgba, (x0, x1, y0, y1)
