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


def test_no_corners_no_callouts():
    ch = _lap([(0, 100), (1200, 100)])
    assert find_corners(ch) == []
    assert sector_top_speeds(ch, []) == []
