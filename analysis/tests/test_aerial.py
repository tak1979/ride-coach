"""The aerial photo under the line on the corner pages (stored GSI tiles, nothing fetched while analysing)."""
import base64
import io
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from ride_report import aerial, webapi  # noqa: E402
from ride_report.gearing import load_json  # noqa: E402
from ride_report.geo import EARTH_R  # noqa: E402

REPO = ROOT.parent
SAMPLE = (ROOT / "sample" / "sample_ride.csv").read_text(encoding="utf-8")
VEHICLE = load_json(REPO / "vehicles" / "yz250f_2020.json")
COURSES = {"okegawa": (35.9735, 139.5256), "tomin_a": (36.112, 140.3198), "shiraito": (35.3084, 138.6222),
           "tsukuba": (36.1505, 139.9225), "fuji_kart": (35.3693, 138.9333)}


def test_every_requested_course_is_stored_and_found():
    ids = {c["id"] for c in aerial.index()["courses"]}
    assert ids == set(COURSES)
    for cid, (lat, lon) in COURSES.items():
        c = aerial.find([lat], [lon])
        assert c and c["id"] == cid, cid
        assert (aerial.DIR / c["file"]).stat().st_size > 50_000
        s, n, w, e = c["bounds"]
        assert s < n and w < e and len(c["shift_m"]) == 2
    assert aerial.find([0.0], [0.0]) is None          # the made-up sample track in the ocean
    assert aerial.find([np.nan], [np.nan]) is None


def test_both_tsukuba_courses_are_inside_the_stored_area():
    s, n, w, e = next(c["bounds"] for c in aerial.index()["courses"] if c["id"] == "tsukuba")
    for lat, lon in ((36.1495, 139.9215), (36.1515, 139.9235)):   # TC1000 and TC2000 area
        assert s < lat < n and w < lon < e


def _window(lat, lon, half=60.0):
    return (lat, lon), (-half, half), (-half, half)


def test_render_returns_the_window_and_is_transparent_outside_the_picture():
    entry = aerial.find([COURSES["okegawa"][0]], [COURSES["okegawa"][1]])
    origin, xl, yl = _window(*COURSES["okegawa"])
    img, ext = aerial.render(entry, origin, xl, yl)
    assert img.dtype == np.uint8 and img.shape[2] == 4 and img.shape[0] > 50
    assert ext == (-60.0, 60.0, -60.0, 60.0)
    assert (img[..., 3] == 255).all()
    far = aerial.render(entry, (COURSES["okegawa"][0] + 0.05, COURSES["okegawa"][1]), xl, yl)[0]
    assert (far[..., 3] == 0).all()


def test_shift_m_moves_the_photo_east_and_north():
    entry = dict(aerial.find([COURSES["okegawa"][0]], [COURSES["okegawa"][1]]))
    origin, xl, yl = _window(*COURSES["okegawa"], half=40.0)
    base = aerial.render(entry, origin, xl, yl)[0][..., :3].astype(float)
    entry["shift_m"] = [5.0, 0.0]
    moved = aerial.render(entry, origin, xl, yl)[0][..., :3].astype(float)
    px = 5.0 / (80.0 / base.shape[1])                       # 5 m in output pixels
    k = int(round(px))
    # the photo moved east: what was at x now shows k pixels to the right
    err_moved = np.abs(moved[:, k + 2:-2] - base[:, 2:-k - 2]).mean()
    err_same = np.abs(moved[:, k + 2:-2] - base[:, k + 2:-2]).mean()
    assert err_moved < err_same * 0.7


def _okegawa_csv():
    df = pd.read_csv(io.StringIO(SAMPLE))
    la, lo = COURSES["okegawa"]
    df["lat"] = df["lat"] + la
    df["lon"] = df["lon"] + lo
    return df.to_csv(index=False)


def _pages(csv, **over):
    o = {"lang": "ja", "vehicle": VEHICLE, "rider": None, "image_format": "svg"}
    o.update(over)
    r = json.loads(webapi.analyze(csv, json.dumps(o)))
    return [base64.b64decode(p).decode() for p in r["pages"]]


def test_inspect_names_the_stored_course_for_a_log_on_it():
    assert json.loads(webapi.inspect(_okegawa_csv()))["aerial"] == {"id": "okegawa", "file": "okegawa.jpg"}
    assert json.loads(webapi.inspect(SAMPLE))["aerial"] is None


def test_corner_pages_carry_the_photo_only_on_a_stored_course():
    on = [s for s in _pages(_okegawa_csv()) if "国土地理院" in s]
    off = [s for s in _pages(SAMPLE) if "国土地理院" in s]
    assert on, "no corner page shows the photo"
    assert all("<image" in s for s in on)
    assert not off
    assert not any("cyberjapandata" in s for s in on)   # the picture is embedded, no link out to the tile server


def test_course_is_named_before_its_picture_is_loaded(monkeypatch):
    # the web page asks inspect first and loads the picture afterwards, so find() must not need the file then
    monkeypatch.setattr(aerial, "_have", lambda entry: False)
    la, lo = COURSES["okegawa"]
    assert aerial.find([la], [lo]) is None
    assert aerial.find([la], [lo], need_file=False)["id"] == "okegawa"
    assert json.loads(webapi.inspect(_okegawa_csv()))["aerial"]["id"] == "okegawa"
