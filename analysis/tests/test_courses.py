"""Corner names keyed by GPS position (ride_report.courses) and where they reach the reports and the video data."""
import io
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from test_drogger_laptime import LAPS, VEHICLE, make_drogger  # noqa: E402

from ride_report import courses, report, video  # noqa: E402
from ride_report.geo import to_xy  # noqa: E402

OKEGAWA = next(c for c in courses.COURSES if c["id"] == "okegawa_full")
TOMIN = next(c for c in courses.COURSES if c["id"] == "tomin_a")


def test_the_course_database_is_consistent():
    for c in courses.COURSES:
        nos = [k["no"] for k in c["corners"]]
        assert nos == list(range(1, len(nos) + 1)), c["id"]          # 1..n, no gaps or repeats
        assert c["numbering"] in ("official", "provisional")
        x, y = to_xy([k["lat"] for k in c["corners"]], [k["lon"] for k in c["corners"]], c["center"])
        assert np.hypot(x, y).max() < 400, c["id"]                    # every corner is on the course, near its centre
        # two corners almost on top of each other could not be told apart by position (7 and 10 are on different strands)
        for a in range(len(nos)):
            for b in range(a + 1, len(nos)):
                assert np.hypot(x[a] - x[b], y[a] - y[b]) > 15, (c["id"], a + 1, b + 1)


def test_find_course_by_position():
    assert courses.find_course([35.9733] * 5, [139.5255] * 5)["id"] == "okegawa_full"
    assert courses.find_course([36.1122] * 5, [140.3202] * 5)["id"] == "tomin_a"
    assert courses.find_course([0.001] * 5, [0.001] * 5) is None          # the made-up sample track
    assert courses.find_course([35.9733 + 0.05] * 5, [139.5255] * 5) is None   # 5 km away: another place
    assert courses.find_course([0.0, 0.0], [0.0, 0.0]) is None            # no GPS fix yet


def lap_through(course, wanted, origin, noise=(8.0, -6.0)):
    """A made-up lap that slows down at registered corners `wanted` (noise: how far off the apex it is)."""
    pts = {no: (x, y) for no, x, y in courses.course_corners_xy(course, origin)}
    path = [pts[n] for n in wanted]
    mid = ((path[-1][0] + path[0][0]) / 2, (path[-1][1] + path[0][1]) / 2)   # start between two corners, not on one
    stops = [mid] + path
    xs, ys, at = [], [], []
    for j, ((x0, y0), (x1, y1)) in enumerate(zip(stops, stops[1:] + stops[:1])):
        k = np.linspace(0, 1, 100, endpoint=False)
        xs += list(x0 + (x1 - x0) * k + noise[0]); ys += list(y0 + (y1 - y0) * k + noise[1])
        if j >= 1:
            at.append(len(xs) - 100)                                          # the sample at corner j
    x, y = np.array(xs), np.array(ys)
    s = np.concatenate([[0.0], np.cumsum(np.hypot(np.diff(x), np.diff(y)))])
    speed = np.full(len(x), 80.0)
    for i in at:
        speed -= 55.0 * np.exp(-(((s - s[i]) / 18.0) ** 2))
    return {"x": x, "y": y, "s": s, "t": s / 15.0, "speed": speed, "origin": origin, "course": course}


def test_detected_corners_take_the_registered_numbers():
    origin = (35.9732437, 139.5252938)
    ch = lap_through(OKEGAWA, [2, 6, 9], origin)
    cs = report.find_corners(ch)
    assert report.corner_labels(cs) == ["2", "6", "9"]
    # a dip far from every registered corner is "?", not somebody else's number
    ch2 = dict(ch, x=ch["x"] + 300, y=ch["y"] + 300)
    assert set(report.corner_labels(report.find_corners(ch2))) == {"?"}


def test_one_registered_corner_goes_to_one_detected_corner_only():
    origin = (35.9732437, 139.5252938)
    ch = lap_through(OKEGAWA, [2, 3], origin)
    ch = dict(ch, speed=ch["speed"].copy())
    labels = courses.name_corners(ch, [(3, 0.0, 25.0), (4, 3.0, 25.0), (123, 100.0, 25.0)])   # two dips at corner 2
    assert labels.count("2") == 1


def test_without_a_known_course_corners_are_numbered_in_riding_order():
    origin = (0.0, 0.0)
    ch = lap_through(OKEGAWA, [2, 6, 9], (35.9732437, 139.5252938))
    ch = dict(ch, course=None, origin=origin)
    assert report.corner_labels(report.find_corners(ch)) == ["1", "2", "3"]


def test_report_channels_know_their_course(tmp_path=None):
    df = pd.read_csv(io.StringIO(make_drogger(LAPS)))
    df["Latitude"] = df["Latitude"] - 0.001 + OKEGAWA["center"][0]
    df["Longitude"] = df["Longitude"] - 0.001 + OKEGAWA["center"][1]
    from ride_report.loader import load_text
    d, laps, origin = load_text(df.assign(Rpm=8000.0).to_csv(index=False))
    ch = report.lap_channels(d, laps[1]["i0"], laps[1]["i1"], origin)
    assert ch["course"]["id"] == "okegawa_full" and ch["origin"] is not None
    assert "公式コース図" in courses.numbering_text(ch)
    assert courses.numbering_text(dict(ch, course=TOMIN)).startswith("トミン")


def test_video_data_carries_the_course_corners_in_the_gps_frame():
    df = pd.read_csv(io.StringIO(make_drogger(LAPS)))
    df["Rpm"] = 8000.0
    plain = json.loads(video.video_data(df.to_csv(index=False), json.dumps({"vehicle": VEHICLE, "rider": None})))
    assert plain["course"] is None
    df["Latitude"] = df["Latitude"] - 0.001 + OKEGAWA["center"][0]
    df["Longitude"] = df["Longitude"] - 0.001 + OKEGAWA["center"][1]
    d = json.loads(video.video_data(df.to_csv(index=False), json.dumps({"vehicle": VEHICLE, "rider": None})))
    c = d["course"]
    assert c["short"] == "桶川" and [k["no"] for k in c["corners"]] == list(range(1, 11))
    # same frame as the GPS series: the corners lie within a few hundred metres of the track
    gx, gy = np.array(d["gps"]["x"]), np.array(d["gps"]["y"])
    assert all(abs(k["x"] - gx[0]) < 400 and abs(k["y"] - gy[0]) < 400 for k in c["corners"])
