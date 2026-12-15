"""Laps that did not ride the whole course are invalid whatever their time.

The two made-up logs below copy the lap times of two real logs where the best lap and the
teacher's compared lap were laps that skipped about 215 m of the ~760 m course (the rider left the
track between the 280 m and 495 m points, which lie about 15 m apart). No real positions are used:
the course here is a drawn hairpin loop of exactly 760 m.
"""
import base64
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from ride_report import webapi  # noqa: E402
from ride_report.gearing import load_json  # noqa: E402
from ride_report.laps import best_lap, laps_by_gate  # noqa: E402

VEHICLE = load_json(ROOT.parent / "vehicles" / "yz250f_2020.json")

# loop of 760 m with a hairpin: the 280 m point (200, 0) and the 495 m point (215, 0) are 15 m apart
_V = np.array([(15, -65), (0, -65), (0, 0), (200, 0), (200, 100), (215, 100), (215, -65), (15, -65)], float)
_SEG = np.hypot(*np.diff(_V, axis=0).T)
_S = np.concatenate([[0], np.cumsum(_SEG)])
LENGTH = float(_S[-1])
CUT_FROM, CUT_TO = 280.0, 495.0

# lap times [s] of the two logs; the laps in CUT skipped 280 m -> 495 m
RIDER = [47.0, 49.0, 46.4, 46.3, 47.0, 45.7, 46.2, 45.7, 45.8, 46.1, 47.5, 34.1, 45.7, 46.2, 46.1, 41.9, 47.5, 58.1]
RIDER_CUT = {11, 15, 17}
TEACHER = [44.8, 44.3, 44.0, 43.7, 43.7, 43.8, 43.8, 43.5, 43.5, 43.6, 48.1, 43.4, 52.6, 43.4, 43.2, 48.4, 43.4, 39.1]
TEACHER_CUT = {17}


def _xy(s):
    s = np.mod(s, LENGTH)
    return np.interp(s, _S, _V[:, 0]), np.interp(s, _S, _V[:, 1])


def _lap_xy(u, cut):
    """Position at fraction u (0..1) of one lap; a cut lap goes straight from the 280 m to the 495 m point."""
    if not cut:
        return _xy(u * LENGTH)
    gap = float(np.hypot(*np.subtract(_xy(CUT_TO), _xy(CUT_FROM))))
    ridden = LENGTH - (CUT_TO - CUT_FROM) + gap
    d = u * ridden
    x, y = _xy(np.where(d <= CUT_FROM, d, d - CUT_FROM - gap + CUT_TO))
    k = (d > CUT_FROM) & (d < CUT_FROM + gap)
    a, b = np.array(_xy(CUT_FROM)), np.array(_xy(CUT_TO))
    f = (d[k] - CUT_FROM) / gap
    x[k], y[k] = a[0] + f * (b[0] - a[0]), a[1] + f * (b[1] - a[1])
    return x, y


def make_log(times, cut, hz=10):
    """Made-up log with a lap column: one row every 1/hz s, speed constant within a lap."""
    rows, t0 = [], 0.0
    for no, lt in enumerate(list(times) + [10.0]):  # + a short in-lap, dropped as unfinished
        n = int(round(lt * hz))
        u = np.arange(n) / n if no < len(times) else np.arange(n) / (n * 5)
        x, y = _lap_xy(u, no in cut)
        dist = LENGTH - (CUT_TO - CUT_FROM) + 15 if no in cut else LENGTH
        for i in range(n):
            rows.append((t0 + i / hz, x[i], y[i], 3.6 * dist / lt, no))
        t0 += n / hz
    t, x, y, v, lap = map(np.array, zip(*rows))
    return pd.DataFrame({"time": t, "lat": 0.001 + y / 111320.0, "lon": 0.001 + x / 111320.0,  # made-up place near 0, 0
                         "speed": v, "lap": lap.astype(int)})


def _csv(df):
    return df.to_csv(index=False)


def _laps(times, cut):
    """Laps as the app finds them (CSV text through the loader)."""
    return webapi._load(_csv(make_log(times, cut)))[1]


def test_cut_laps_are_invalid_whatever_their_time():
    laps = _laps(RIDER, RIDER_CUT)
    assert len(laps) == 18
    for l in laps:
        if l["no"] in RIDER_CUT:
            assert l["reason"] == "short" and not l["valid"]
            assert 550 <= l["dist"] <= 570  # ~215 m of the ~760 m course skipped
        else:
            assert l["valid"] and abs(l["dist"] - LENGTH) < 5
    best = best_lap(laps)
    # before: lap 15 (41.9 s, a cut lap) was the best lap
    assert best["no"] == 5 and abs(best["time"] - 45.7) < 0.05


def test_teacher_cut_lap_and_slow_lap_have_their_own_reason():
    laps = _laps(TEACHER, TEACHER_CUT)
    bad = {l["no"]: l["reason"] for l in laps if not l["valid"]}
    assert bad == {12: "slow", 17: "short"}  # 52.6 s is slow; 39.1 s (lap 17) skipped part of the course
    assert best_lap(laps)["no"] == 14 and abs(best_lap(laps)["time"] - 43.2) < 0.05


def test_distance_check_also_applies_to_gate_laps():
    df = webapi._load(_csv(make_log(RIDER, RIDER_CUT).drop(columns="lap")))[0]
    laps = laps_by_gate(df, (float(df.lat[0]), float(df.lon[0])))
    assert {l["no"] for l in laps if l.get("reason") == "short"} == {n + 1 for n in RIDER_CUT}  # gate laps count from 1


def test_pwa_and_text_exclude_cut_laps_and_say_why():
    rider, teacher = _csv(make_log(RIDER, RIDER_CUT)), _csv(make_log(TEACHER, TEACHER_CUT))
    info = json.loads(webapi.inspect(rider))
    assert info["best_no"] == 5
    by_no = {l["no"]: l for l in info["laps"]}
    assert not by_no[15]["valid"] and by_no[15]["reason"] == "short" and by_no[15]["reason_text"].startswith("距離不足 5")

    o = {"lang": "ja", "vehicle": VEHICLE, "rider": None, "image_format": "svg",
         "compare": {"kind": "teacher"}, "teacher": {"csv": teacher, "label": "T"}}
    r = json.loads(webapi.analyze(rider, json.dumps(o)))
    assert r["main_no"] == 5
    text = r["text"]
    assert "ベストラップ: 0:45.700 (周 5)" in text
    # the teacher's best is lap 14, a full lap -- not lap 17 (0:39.100), which skipped part of the course
    assert "比較先: 教師データ T のベスト 0:43.200" in text and "0:39.100" not in text
    assert "×(除外: 距離不足 5" in text and "除外しました" in text
    summary = base64.b64decode(r["pages"][0]).decode("utf-8") if not r["pages"][0].lstrip().startswith("<") \
        else r["pages"][0]
    assert "距離不足" in summary  # reason shown in the lap table of the report


def test_one_or_two_laps_are_measured_against_the_longest():
    # with one or two laps there is no median: the longest lap is the full course
    laps = _laps([46.0, 34.1], {1})
    assert [l["valid"] for l in laps] == [True, False] and laps[1]["reason"] == "short"
    assert [l["valid"] for l in _laps([46.0], set())] == [True]
    out = _laps([70.0, 46.0], set())  # an out-lap of full length and one lap: the out-lap is slow, not the lap
    assert [l.get("reason") for l in out] == ["slow", None]


def test_one_full_lap_after_the_part_before_the_line_is_valid():
    # a log that starts part-way round (the end of the previous lap) and then has one full lap: before, the
    # median of the two (part + full) made the full lap "slow" and nothing could be compared with it
    df = make_log([46.0, 46.0], set())
    df = df[(df.lap > 0) | (df.time >= 46.0 * 0.7)]
    laps = webapi._load(_csv(df))[1]
    assert [(l["no"], l["valid"], l.get("reason")) for l in laps] == [(0, False, "short"), (1, True, None)]
    assert best_lap(laps)["no"] == 1