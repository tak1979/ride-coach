"""Sector gates (the seek bar's 「揃える」): crossing times and the marks the page gets."""
import math
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from ride_report import sectors  # noqa: E402
from ride_report.webapi import _sector_marks  # noqa: E402

G = sectors.GATES["okegawa"]


def _run(gate, speed=20.0, back=60.0, fwd=60.0, off=0.0, dt=0.1, reverse=False):
    """A straight run through the gate along its heading (m/s), `off` metres to the side."""
    glat, glon, hdg = gate
    h = math.radians(hdg + (180 if reverse else 0))
    n = int((back + fwd) / speed / dt)
    t = np.arange(n) * dt
    d = -back + speed * t
    x = d * math.sin(h) + off * math.cos(h)
    y = d * math.cos(h) - off * math.sin(h)
    lat = glat + np.degrees(y / 6371000.0)
    lon = glon + np.degrees(x / (6371000.0 * math.cos(math.radians(glat))))
    return t, lat, lon


def test_crossing_time_is_where_the_line_meets_the_gate():
    t, lat, lon = _run(G[0])
    (c,) = sectors.crossing_times(t, lat, lon, G[0])
    assert abs(c - 60.0 / 20.0) < 0.06                 # 60 m before the gate at 20 m/s


def test_wrong_way_or_far_to_the_side_is_not_a_crossing():
    assert sectors.crossing_times(*_run(G[0], reverse=True), G[0]) == []
    assert sectors.crossing_times(*_run(G[0], off=40.0), G[0]) == []
    assert len(sectors.crossing_times(*_run(G[0], off=15.0), G[0])) == 1


def test_okegawa_is_found_and_marks_need_both_laps_to_cross_every_gate():
    cid, gates = sectors.gates_for([G[1][0]], [G[1][1]])
    assert cid == "okegawa" and len(gates) == 3
    assert sectors.gates_for([0.0], [0.0]) == (None, [])
    # one lap through all three gates in order
    pts = [_run(g, back=30, fwd=30) for g in G]
    t = np.concatenate([p[0] + 20 * i for i, p in enumerate(pts)])
    lat = np.concatenate([p[1] for p in pts])
    lon = np.concatenate([p[2] for p in pts])
    lap = {"t": t, "lat": lat, "lon": lon}
    marks = sectors.lap_marks(lap, G)
    assert None not in marks and marks == sorted(marks)
    assert _sector_marks(lap, lap)["ref"] == marks
    assert _sector_marks(lap, None) is None
    short = {"t": t[: len(t) // 3], "lat": lat[: len(t) // 3], "lon": lon[: len(t) // 3]}   # misses gates 2, 3
    assert _sector_marks(lap, short) is None
