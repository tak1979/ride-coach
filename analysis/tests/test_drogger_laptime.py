"""Drogger logs: lap times come from the logger's LapTime column (1 ms), not from the row times.

Drogger writes the time of lap N (in ms) on the rows of lap N+1, writes rows every 0.02 s and updates the
position about 10 times a second. The made-up log below has three laps that tie at 0.1 s (45.701, 45.658,
45.707 s), like a real log where the tool used to pick the wrong one of the three.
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

VEHICLE = load_json(ROOT.parent / "vehicles" / "yz250f_2020.json")
LAPS = [46.339, 45.701, 46.205, 45.658, 45.866, 45.707, 46.036]  # lap 0..6; lap 3 is the fastest
R = 120.0  # made-up round course near 0, 0


def make_drogger(times, laptime=True, rate=50):
    """Rows like a Drogger dlogLap CSV: Lap, LapTime [ms] of the previous lap, RunTime [s], position."""
    rows = []
    t_end = np.cumsum(times)
    total = t_end[-1] + 5.0  # + part of an unfinished lap
    for k in range(int(total * rate)):
        t = 2.0 + k / rate  # Lap = -1 for the first 2 s
        tl = t - 2.0
        lap = -1 if tl < 0 else int(np.searchsorted(t_end, tl, side="right"))
        start = 0.0 if lap <= 0 else t_end[lap - 1]
        dur = times[lap] if 0 <= lap < len(times) else times[-1]
        tp = np.floor(max(tl, 0) * 10) / 10  # the position changes 10 times a second
        frac = ((tp - (0.0 if lap <= 0 else start)) / dur) % 1.0 if lap >= 0 else 0.0
        a = 2 * np.pi * frac
        lt = int(round(times[lap - 1] * 1000)) if laptime and lap >= 1 else 0
        rows.append({"Lap": lap, "Speed": 2 * np.pi * R / dur * 3.6, "ThrottolePos": 0,
                     "Latitude": 0.001 + R * np.sin(a) / 111320.0, "Longitude": 0.001 + R * (1 - np.cos(a)) / 111320.0,
                     "LapTime": lt, "LapRunTime": round(tl - start, 2) if lap >= 0 else 0.0, "RunTime": round(t, 2)})
    return pd.DataFrame(rows).to_csv(index=False)


def test_lap_times_are_the_loggers_to_the_millisecond():
    df, laps, _ = webapi._load(make_drogger(LAPS))
    got = {l["no"]: l["time"] for l in laps}
    assert got == {n: t for n, t in enumerate(LAPS)}  # the unfinished last lap is dropped
    assert all(l["time_src"] == "logger" for l in laps)
    info = json.loads(webapi.inspect(make_drogger(LAPS)))
    assert info["best_no"] == 3
    assert [l["text"] for l in info["laps"]][1:4] == ["0:45.701", "0:46.205", "0:45.658"]


def test_lap_starts_on_the_row_where_the_lap_number_changes():
    df, laps, _ = webapi._load(make_drogger(LAPS))
    # rows every 0.02 s with the position repeated in between: the row where Lap changes is kept even
    # though its position did not change, so the lap starts there and not up to 0.1 s later
    starts = [float(df.t.values[l["i0"]]) for l in laps]
    assert np.allclose(np.diff(starts), LAPS[:-1], atol=0.021)


def test_without_laptime_the_row_times_are_used():
    df, laps, _ = webapi._load(make_drogger(LAPS, laptime=False))
    assert all(l["time_src"] == "rows" for l in laps)
    assert all(abs(l["time"] - t) < 0.03 for l, t in zip(laps, LAPS))


def test_gaps_in_the_report_use_the_loggers_times():
    o = {"lang": "ja", "vehicle": VEHICLE, "rider": None, "image_format": "svg",
         "compare": {"kind": "teacher"}, "teacher": {"csv": make_drogger([t - 2.0 for t in LAPS]), "label": "T"}}
    r = json.loads(webapi.analyze(make_drogger(LAPS), json.dumps(o)))
    assert r["main_no"] == 3
    assert "ベストラップ: 0:45.658 (周 3)" in r["text"]
    assert "比較先: 教師データ T のベスト 0:43.658" in r["text"]
    speed_page = base64.b64decode(r["pages"][2]).decode("utf-8")
    assert "比較周との差 -2.000 秒" in speed_page  # headline, from the logger's lap times
