"""Registered courses (ride_report.courses, data generated from the GetECU tracks collection): corner names keyed by
GPS position, the lap line with its edges, and where they reach the reports and the video data."""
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

BY_ID = {c["id"]: c for c in courses.COURSES}
OKEGAWA, TOMIN, SHIRAITO, TC1000 = BY_ID["okegawa_full"], BY_ID["tomin_a"], BY_ID["shiraito"], BY_ID["tsukuba_tc1000"]


def circ(a, b, length):
    d = np.abs(np.asarray(a) - np.asarray(b)) % length
    return np.minimum(d, length - d)


def test_the_course_database_is_consistent():
    assert {"okegawa_full", "tomin_a", "shiraito", "tsukuba_tc1000", "tsukuba_tc2000"} <= set(BY_ID)
    for c in courses.COURSES:
        labels = [k["label"] for k in c["corners"]]
        assert len(set(labels)) == len(labels), c["id"]
        assert c["numbering"] in ("official", "provisional")
        x, y = to_xy([k["lat"] for k in c["corners"]], [k["lon"] for k in c["corners"]], tuple(c["center"]))
        assert np.hypot(x, y).max() < 600, c["id"]                    # every corner is near the course's centre
        if "lap" in c:
            lap = c["lap"]["points"]
            s = np.array([p[0] for p in lap])
            assert np.all(np.diff(s) > 0) and abs(s[-1] - c["lap"]["length_m"]) < 1e-6
            lx, ly = to_xy([p[1] for p in lap], [p[2] for p in lap], (lap[0][1], lap[0][2]))
            assert np.hypot(lx[-1], ly[-1]) < 15, c["id"]              # the lap closes up
            assert all(p[3] > 0 and p[4] > 0 for p in lap)             # edges on both sides of the centre line
            for k in c["corners"]:
                assert 0 <= k["s_m"] <= c["lap"]["length_m"]
                if k["usable"]:
                    assert k["off_route_m"] <= 15, (c["id"], k["label"])
                else:
                    assert k["why"]


def test_every_shiraito_corner_is_usable_and_tc1000_flags_the_doubtful_ones():
    assert [k["label"] for k in SHIRAITO["corners"]] == [str(n) for n in range(1, 12)]
    assert all(k["usable"] for k in SHIRAITO["corners"])
    bad = {k["name"] for k in TC1000["corners"] if not k["usable"]}
    assert "ホームストレート" in bad and any("インフィールド" in n for n in bad)   # a straight; spots off the lap line


def test_find_course_by_position():
    for c in (OKEGAWA, TOMIN, SHIRAITO, TC1000):
        assert courses.find_course([c["center"][0]] * 5, [c["center"][1]] * 5)["id"] == c["id"]
    assert courses.find_course([0.001] * 5, [0.001] * 5) is None                 # the made-up sample track
    assert courses.find_course([35.9733 + 0.05] * 5, [139.5255] * 5) is None      # 5 km from Okegawa
    assert courses.find_course([0.0, 0.0], [0.0, 0.0]) is None                   # no GPS fix yet
    lap = np.array(TC1000["lap"]["points"])
    assert courses.find_course(lap[:, 1], lap[:, 2])["id"] == "tsukuba_tc1000"   # a whole lap, not just the centre


def ride(course, laps=2, step=4.0, offset=2.0, noise=0.0, seed=1):
    """Made-up positions going `laps` times round the course's lap line, `offset` m to the right of its centre line."""
    lap = courses.lap_of(course)
    s_true = np.arange(0.0, laps * lap.length, step)
    s1 = s_true % lap.length
    x = np.interp(s1, lap.s, lap.x)
    y = np.interp(s1, lap.s, lap.y)
    k = np.minimum(np.searchsorted(lap.s, s1, side="right") - 1, len(lap.seg_len) - 1)
    dx, dy = lap.seg_dir[k, 0], lap.seg_dir[k, 1]
    x, y = x + offset * dy, y - offset * dx                    # the right-hand normal of the direction of travel
    rng = np.random.default_rng(seed)
    x, y = x + rng.normal(0, noise, len(x)), y + rng.normal(0, noise, len(x))
    lat0, lon0 = lap.origin
    lat = lat0 + np.degrees(y / courses.to_xy.__globals__["EARTH_R"])
    lon = lon0 + np.degrees(x / (courses.to_xy.__globals__["EARTH_R"] * np.cos(np.radians(lat0))))
    return s1, lat, lon


def test_project_to_lap_recovers_distance_offset_and_edges():
    for course in (TC1000, SHIRAITO):
        lap = courses.lap_of(course)
        s_true, lat, lon = ride(course, laps=2, offset=2.0, noise=1.0)
        out = courses.project_to_lap(course, lat, lon)
        assert np.percentile(circ(out["s_m"], s_true, lap.length), 95) < 4.0, course["id"]
        assert abs(np.median(out["offset_m"]) - 2.0) < 0.7, course["id"]       # to the right of the centre line
        # the edge distances are the width on each side minus where the bike is
        assert np.allclose(out["to_right_edge_m"], np.interp(out["s_m"], lap.s, lap.right) - out["offset_m"])
        assert np.allclose(out["to_left_edge_m"] + out["to_right_edge_m"], out["width_m"])
        assert (np.diff(np.unwrap(out["s_m"], period=lap.length)) > -5).all(), course["id"]   # never jumps back to another lane


def test_project_to_lap_names_the_nearest_corner():
    s_true, lat, lon = ride(SHIRAITO, laps=1, offset=0.0)
    out = courses.project_to_lap(SHIRAITO, lat, lon)
    c5 = next(k for k in SHIRAITO["corners"] if k["label"] == "5")
    i = int(np.argmin(circ(out["s_m"], c5["s_m"], courses.lap_of(SHIRAITO).length)))
    assert out["corner"][i] == "5" and out["corner_m"][i] < 5
    assert courses.project_to_lap(TC1000, lat[:3], lon[:3])["s_m"].shape == (3,)


def test_a_course_without_a_lap_line_says_so():
    import pytest
    with pytest.raises(ValueError):
        courses.project_to_lap(OKEGAWA, [35.97], [139.52])


def channels_through(course, labels_at):
    """A made-up lap with a dip at each registered corner: the channels the report builds, and the dip indexes."""
    lap = courses.lap_of(course)
    s_true, lat, lon = ride(course, laps=1, step=2.0, offset=1.0, noise=0.5)
    origin = (float(lat[0]), float(lon[0]))
    x, y = to_xy(lat, lon, origin)
    cs = [k for k in course["corners"] if k["usable"] and k["label"] in labels_at]
    idx = [int(np.argmin(circ(s_true, k["s_m"], lap.length))) for k in cs]
    ch = {"x": x, "y": y, "lat": lat, "lon": lon, "origin": origin, "course": course,
          "s": np.concatenate([[0.0], np.cumsum(np.hypot(np.diff(x), np.diff(y)))]), "speed": np.full(len(x), 60.0)}
    return ch, idx, [k["label"] for k in cs]


def test_corners_take_their_names_along_the_lap_on_shiraito_and_tc1000():
    for course in (SHIRAITO, TC1000):
        every = [k["label"] for k in course["corners"] if k["usable"]]
        ch, idx, labs = channels_through(course, every)
        corners = [(i, ch["s"][i], 30.0) for i in idx]
        assert courses.name_corners(ch, corners) == labs, course["id"]


def test_a_dip_far_from_every_corner_is_a_question_mark():
    lap = courses.lap_of(SHIRAITO)
    ch, idx, labs = channels_through(SHIRAITO, ["1"])
    cs = np.array([k["s_m"] for k in SHIRAITO["corners"]])
    grid = np.arange(0.0, lap.length, 2.0)
    s_far = grid[int(np.argmax(circ(grid[:, None], cs[None, :], lap.length).min(axis=1)))]   # the spot farthest from any corner
    assert circ(s_far, cs, lap.length).min() > 30
    names = courses.name_corners(ch, [(idx[0], 0.0, 30.0), (int(round(s_far / 2.0)), 0.0, 30.0)])   # one sample per 2 m
    assert names == ["1", "?"]


# ---------------------------------------------------------------- courses with corners only (distance match)
def lap_through(course, labels, origin, noise=(8.0, -6.0)):
    pts = {lab: (x, y) for lab, x, y in courses.course_corners_xy(course, origin)}
    path = [pts[n] for n in labels]
    mid = ((path[-1][0] + path[0][0]) / 2, (path[-1][1] + path[0][1]) / 2)   # start between two corners, not on one
    stops = [mid] + path
    xs, ys, at = [], [], []
    for j, ((x0, y0), (x1, y1)) in enumerate(zip(stops, stops[1:] + stops[:1])):
        k = np.linspace(0, 1, 100, endpoint=False)
        xs += list(x0 + (x1 - x0) * k + noise[0]); ys += list(y0 + (y1 - y0) * k + noise[1])
        if j >= 1:
            at.append(len(xs) - 100)
    x, y = np.array(xs), np.array(ys)
    s = np.concatenate([[0.0], np.cumsum(np.hypot(np.diff(x), np.diff(y)))])
    speed = np.full(len(x), 80.0)
    for i in at:
        speed -= 55.0 * np.exp(-(((s - s[i]) / 18.0) ** 2))
    return {"x": x, "y": y, "s": s, "t": s / 15.0, "speed": speed, "origin": origin, "course": course}


def test_detected_corners_take_the_registered_numbers_by_distance():
    origin = (35.9732437, 139.5252938)
    ch = lap_through(OKEGAWA, ["2", "6", "9"], origin)
    labs = report.corner_labels(report.find_corners(ch))
    assert {"2", "6", "9"} <= set(labs) and len(set(labs)) == len(labs)   # the straight legs also pass other corners
    ch2 = dict(ch, x=ch["x"] + 300, y=ch["y"] + 300)           # far from every registered corner
    assert set(report.corner_labels(report.find_corners(ch2))) == {"?"}
    t = lap_through(TOMIN, ["C1", "C2", "C4"], (36.1123065, 140.319921))
    tl = report.corner_labels(report.find_corners(t))
    assert {"C1", "C2", "C4"} <= set(tl) and len(set(tl)) == len(tl)


def test_without_a_known_course_corners_are_numbered_in_riding_order():
    ch = lap_through(OKEGAWA, ["2", "6", "9"], (35.9732437, 139.5252938))
    ch = dict(ch, course=None, origin=(0.0, 0.0))
    assert report.corner_labels(report.find_corners(ch)) == ["1", "2", "3"]


def test_report_channels_know_their_course():
    df = pd.read_csv(io.StringIO(make_drogger(LAPS)))
    df["Latitude"] = df["Latitude"] - 0.001 + OKEGAWA["center"][0]
    df["Longitude"] = df["Longitude"] - 0.001 + OKEGAWA["center"][1]
    from ride_report.loader import load_text
    d, laps, origin = load_text(df.assign(Rpm=8000.0).to_csv(index=False))
    ch = report.lap_channels(d, laps[1]["i0"], laps[1]["i1"], origin)
    assert ch["course"]["id"] == "okegawa_full" and ch["origin"] is not None and len(ch["lat"]) == len(ch["x"])
    assert "公式コース図" in courses.numbering_text(ch)


def test_video_data_carries_the_course_corners_in_the_gps_frame():
    df = pd.read_csv(io.StringIO(make_drogger(LAPS)))
    df["Rpm"] = 8000.0
    plain = json.loads(video.video_data(df.to_csv(index=False), json.dumps({"vehicle": VEHICLE, "rider": None})))
    assert plain["course"] is None
    df["Latitude"] = df["Latitude"] - 0.001 + OKEGAWA["center"][0]
    df["Longitude"] = df["Longitude"] - 0.001 + OKEGAWA["center"][1]
    d = json.loads(video.video_data(df.to_csv(index=False), json.dumps({"vehicle": VEHICLE, "rider": None})))
    c = d["course"]
    assert c["short"] == "桶川" and [k["label"] for k in c["corners"]] == [str(n) for n in range(1, 11)]
    gx, gy = np.array(d["gps"]["x"]), np.array(d["gps"]["y"])
    assert all(abs(k["x"] - gx[0]) < 400 and abs(k["y"] - gy[0]) < 400 for k in c["corners"])


def test_every_registered_corner_the_lap_passes_gets_an_entry_even_without_a_speed_dip():
    origin = (35.9732437, 139.5252938)
    ch = lap_through(OKEGAWA, ["2", "6", "9"], origin)
    flat = dict(ch, speed=np.full(len(ch["x"]), 60.0))            # nothing bottoms out: the dips are all gone
    cs = report.find_corners(flat)
    labs = report.corner_labels(cs)
    assert {"2", "6", "9"} <= set(labs) and len(set(labs)) == len(labs)   # the corners it passes, each once
    assert [c[1] for c in cs] == sorted(c[1] for c in cs)                 # in riding order
    rows = report.corner_rows(flat, corners=cs)                           # so they get table rows and pages
    assert [r["label"] for r in rows] == labs
    dipped = report.corner_labels(report.find_corners(ch))                # a corner already found is not added twice
    assert len(set(dipped)) == len(dipped) and {"2", "6", "9"} <= set(dipped)


def test_a_whole_lap_on_shiraito_lists_all_eleven_corners():
    ch, idx, labs = channels_through(SHIRAITO, [k["label"] for k in SHIRAITO["corners"]])
    ch["t"] = ch["s"] / 15.0
    cs = report.find_corners(ch)
    assert sorted(report.corner_labels(cs), key=int) == [str(n) for n in range(1, 12)]


def test_shiraito_keeps_all_eleven_corners_with_dips_off_the_registered_spots():
    # corners as close as 33 m, a dip 16 m wide at each, and the dips up to 10 m (+ noise) off the registered positions
    for shift in (0, 10, -10):
        for seed in range(3):
            rng = np.random.default_rng(seed)
            ch, _, _ = channels_through(SHIRAITO, [k["label"] for k in SHIRAITO["corners"]])
            s, speed = ch["s"], np.full(len(ch["s"]), 60.0)
            for k in SHIRAITO["corners"]:
                speed -= 30 * np.exp(-(((s - (k["s_m"] + shift + rng.normal(0, 3))) / 8.0) ** 2))
            ch.update(speed=speed, t=s / (speed / 3.6).mean())
            labs = report.corner_labels(report.find_corners(ch))
            assert {str(n) for n in range(1, 12)} <= set(labs), (shift, seed, labs)
            assert len([l for l in labs if l != "?"]) == len({l for l in labs if l != "?"})   # no name twice
