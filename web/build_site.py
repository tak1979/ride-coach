"""Assemble the static site that GitHub Pages serves.

    python web/build_site.py [out_dir] [font_cache]        (default: _site)

Copies web/ (the pages: analysis, video and chase view, and web/vendor/), analysis/replay3d/, analysis/ride_report/*.py (run by Pyodide in the browser), vehicles/*.json,
riders/*.json and teachers/ (built-in teacher laps). Writes small index files the page reads:
pyfiles.json, vehicles/index.json, riders/index.json.
The Japanese font (M PLUS 1p, SIL OFL) is downloaded here, not stored in the repository.
"""
import json
import os
import shutil
import sys
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
FONT_BASE = "https://cdn.jsdelivr.net/gh/google/fonts@main/ofl/mplus1p/"
FONTS = ["MPLUS1p-Regular.ttf", "MPLUS1p-Bold.ttf", "OFL.txt"]
PAGE_FILES = ["index.html", "app.js", "sw.js", "manifest.webmanifest",
              "video.html", "video.js", "videolib.js", "videodraw.js", "analytics.js", "scrub.js", "corner.js", "update.js"]   # the video page and its modules
VENDOR_FILES = ["mediabunny.min.mjs", "LICENSE-mediabunny.txt"]   # web/vendor/: pinned copies, see web/vendor/README.md


DEFAULT_VEHICLE = "yz250f_2020"

REPLAY_PAGES = ["replay.html", "replay.js", "replay-gl.js", "replay-pose.js", "replay-hud.js", "replay-export.js", "replay-worker.js"]
REPLAY_DATA = ["replay-model.json"]
REPLAY_PY = ["replay_core.py", "bridge.py", "web_settings.json", "pose.json"]   # analysis/replay3d/, read by the worker

def make_icon(path, size):
    """A plain PNG made with the standard library: dark tile, blue ring (a lap), orange dot (the rider)."""
    import math
    import struct
    import zlib

    bg, ring, dot = (16, 24, 32), (31, 119, 180), (255, 127, 14)
    c, r, w = size / 2, size * 0.30, size * 0.06
    px = size * 0.5 + r * math.cos(-0.8), size * 0.5 + r * math.sin(-0.8)
    rows = []
    for y in range(size):
        row = bytearray([0])
        for x in range(size):
            d = math.hypot(x - c, y - c)
            col = bg
            if abs(d - r) < w:
                col = ring
            if math.hypot(x - px[0], y - px[1]) < size * 0.07:
                col = dot
            row += bytes(col)
        rows.append(bytes(row))

    def chunk(tag, data):
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data))

    png = (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", size, size, 8, 2, 0, 0, 0))
           + chunk(b"IDAT", zlib.compress(b"".join(rows), 9)) + chunk(b"IEND", b""))
    Path(path).write_bytes(png)


def fetch_fonts(dest, cache):
    dest.mkdir(parents=True, exist_ok=True)
    for name in FONTS:
        src = cache / name if cache else None
        if src and src.exists():
            shutil.copy(src, dest / name)
            continue
        with urllib.request.urlopen(FONT_BASE + name, timeout=60) as r:
            (dest / name).write_bytes(r.read())


def build(out, font_cache=None):
    out = Path(out)
    if out.exists():
        shutil.rmtree(out)
    out.mkdir(parents=True)
    # A new stamp on every build: the page adds it to each URL and the service worker names its
    # cache after it, so a phone never mixes files from two deploys.
    build_id = (os.environ.get("GITHUB_SHA", "")[:7] or "local") + "-" + time.strftime("%Y%m%d%H%M%S", time.gmtime())
    for name in PAGE_FILES:
        text = (ROOT / "web" / name).read_text(encoding="utf-8")
        (out / name).write_text(text.replace("__BUILD__", build_id), encoding="utf-8")

    (out / "version.json").write_text(json.dumps({"build": build_id}), encoding="utf-8")   # update.js asks for this

    (out / "vendor").mkdir()
    for name in VENDOR_FILES:
        shutil.copy(ROOT / "web" / "vendor" / name, out / "vendor" / name)

    make_icon(out / "icon-192.png", 192)
    make_icon(out / "icon-512.png", 512)

    pkg = out / "ride_report"
    pkg.mkdir()
    py = sorted((ROOT / "analysis" / "ride_report").glob("*.py"))
    for p in py:
        shutil.copy(p, pkg / p.name)
    (out / "pyfiles.json").write_text(json.dumps([p.name for p in py]), encoding="utf-8")
    # the stored aerial photos of the courses (GSI tiles): the page loads the one for the log's course, on demand
    aer = pkg / "aerial"
    aer.mkdir()
    for p in sorted((ROOT / "analysis" / "ride_report" / "aerial").glob("*")):
        shutil.copy(p, aer / p.name)

    for kind in ("vehicles", "riders"):
        d = out / kind
        d.mkdir()
        items = []
        # the first vehicle is the default for a new run: keep YZ250F there, the rest by file name
        for p in sorted((ROOT / kind).glob("*.json"), key=lambda q: (q.stem != DEFAULT_VEHICLE, q.stem)):
            data = json.loads(p.read_text(encoding="utf-8"))
            shutil.copy(p, d / p.name)
            items.append({"id": p.stem, "name": data.get("name", p.stem), "vehicle": data.get("vehicle"),
                          "teacher_only": bool(data.get("teacher_only"))})
        (d / "index.json").write_text(json.dumps(items, ensure_ascii=False), encoding="utf-8")

    # built-in teacher laps: the list as written, and each CSV it names
    (out / "teachers").mkdir()
    teachers = json.loads((ROOT / "teachers" / "teachers.json").read_text(encoding="utf-8"))
    for t in teachers:
        shutil.copy(ROOT / "teachers" / f"{t['id']}.csv", out / "teachers" / f"{t['id']}.csv")
    (out / "teachers" / "index.json").write_text(json.dumps(teachers, ensure_ascii=False), encoding="utf-8")

    for name in REPLAY_PAGES:
        text = (ROOT / "web" / name).read_text(encoding="utf-8")
        (out / name).write_text(text.replace("__BUILD__", build_id), encoding="utf-8")
    for name in REPLAY_DATA:
        shutil.copy(ROOT / "web" / name, out / name)
    (out / "replay3d").mkdir()
    for name in REPLAY_PY:
        shutil.copy(ROOT / "analysis" / "replay3d" / name, out / "replay3d" / name)

    fetch_fonts(out / "fonts", Path(font_cache) if font_cache else None)
    return out


if __name__ == "__main__":
    args = sys.argv[1:]
    print("built", build(args[0] if args else ROOT / "_site", args[1] if len(args) > 1 else None))
