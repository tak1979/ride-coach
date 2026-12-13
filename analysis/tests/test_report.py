import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from ride_report.report import find_corners, sector_top_speeds  # noqa: E402


def _lap(speeds_at, length=1200.0, n=1200):
    """A made-up lap: speed is piecewise linear through (distance, km/h) points, 1 m per sample."""
    s = np.linspace(0, length, n)
    d, v = zip(*speeds_at)
    speed = np.interp(s, d, v)
    t = np.concatenate([[0.0], np.cumsum(np.diff(s) / (speed[1:] / 3.6))])
    return {"s": s, "t": t, "speed": speed}


def test_corners_and_sector_tops():
    # slows at 300 m and 800 m, still falling at the finish line (the next lap's first corner)
    ch = _lap([(0, 120), (150, 140), (300, 70), (500, 140), (800, 90), (1000, 138), (1200, 110)])
    corners = find_corners(ch)
    assert [round(c[1] / 50) * 50 for c in corners] == [300, 800]  # the dip at the finish line is not a corner
    tops = sector_top_speeds(ch, corners)
    assert len(tops) == len(corners)  # one top speed per stretch between corners, wrapping over the line
    got = sorted(round(ch["s"][i] / 50) * 50 for i, _ in tops)
    # 300->800 m tops out at 500 m; 800 m -> finish -> 300 m is one sector, fastest at 150 m (140 > 138)
    assert got == [150, 500]
    assert max(v for _, v in tops) > 139


def test_corner_rows_find_where_the_throttle_closed():
    from ride_report.report import corner_rows

    ch = _lap([(0, 120), (150, 140), (300, 70), (500, 140), (800, 90), (1000, 138), (1200, 110)])
    # throttle open except from 200 m to 300 m and from 700 m to 800 m
    ch["throttle"] = np.where(((ch["s"] > 200) & (ch["s"] < 300)) | ((ch["s"] > 700) & (ch["s"] < 800)), 0.0, 100.0)
    rows = corner_rows(ch)
    assert [r["n"] for r in rows] == [1, 2]
    assert abs(rows[0]["off_s"] - 200) < 3 and abs(rows[0]["off_m"] - 100) < 5
    assert abs(rows[1]["off_s"] - 700) < 3
    late = {**ch, "throttle": np.where(((ch["s"] > 230) & (ch["s"] < 300)) | ((ch["s"] > 700) & (ch["s"] < 800)),
                                       0.0, 100.0)}
    r2 = corner_rows(ch, late)
    assert 25 < r2[0]["cmp_off_s"] - r2[0]["off_s"] < 35  # the comparison closes the throttle about 30 m later


def test_throttle_closed_before_the_line_counts_for_the_first_corner():
    from ride_report.report import corner_rows

    ch = _lap([(0, 135), (100, 70), (400, 140), (1200, 135)])
    ch["throttle"] = np.where(ch["s"] > 1150, 0.0, 100.0)  # closed 50 m before the line, corner 100 m after it
    rows = corner_rows(ch)
    assert rows[0]["n"] == 1 and abs(rows[0]["off_s"] + 50) < 3  # negative = before the line
    assert abs(rows[0]["off_m"] - (rows[0]["s"] + 50)) < 1  # 50 m before the line plus the corner's distance


def test_throttle_open_ignores_a_short_blip_and_sector_gaps_add_up():
    from ride_report.report import corner_rows, sector_time_gaps, time_delta

    ch = _lap([(0, 120), (150, 140), (300, 70), (500, 140), (800, 90), (1000, 138), (1200, 110)])
    s = ch["s"]
    # closed at 200 m, a 5 m blip at 260 m (shorter than 0.5 s), opened for good at 310 m
    th = np.where((s > 200) & (s < 310), 0.0, 100.0)
    th[(s > 260) & (s < 265)] = 60.0
    th[(s > 700) & (s < 800)] = 0.0
    ch["throttle"] = th
    rows = corner_rows(ch)
    assert abs(rows[0]["on_s"] - 310) < 3 and rows[0]["on_m"] > 0
    slower = _lap([(0, 118), (150, 138), (300, 68), (500, 138), (800, 88), (1000, 136), (1200, 108)])
    gaps = sector_time_gaps(ch, slower, find_corners(ch))
    assert [g[0] for g in gaps] == ["S/F", "1", "2"] and gaps[-1][1] == "S/F"
    total = time_delta(ch, slower)[1][-1]
    assert abs(sum(g[2] for g in gaps) - total) < 1e-6 and all(g[2] > 0 for g in gaps)


def test_lateral_g_landmarks():
    from ride_report.report import corner_rows

    ch = _lap([(0, 135), (150, 140), (300, 70), (500, 140), (1200, 135)])
    s = ch["s"]
    ch["throttle"] = np.where((s > 200) & (s < 320), 0.0, 100.0)  # closed at 200 m, open at 320 m
    # lateral G: rises from 240 m, peaks 1.2 G at 300 m, still 0.9 G at 320 m, gone by 400 m
    ch["ay"] = np.interp(s, [0, 240, 300, 320, 400, 1200], [0, 0, 1.2, 0.9, 0, 0])
    r = corner_rows(ch)[0]
    assert abs(r["peak_s"] - 300) < 3 and abs(r["peak_g"] - 1.2) < 0.01
    assert 255 < r["lean_s"] < 270  # 40% of the peak (0.48 G) is passed at 264 m
    assert abs(r["open_ratio"] - 0.75) < 0.05  # 0.9 G of 1.2 G when the throttle opens


def test_no_corners_no_callouts():
    ch = _lap([(0, 100), (1200, 100)])
    assert find_corners(ch) == []
    assert sector_top_speeds(ch, []) == []
