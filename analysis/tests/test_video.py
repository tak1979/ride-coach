"""Data for the video page (ride_report.video): the series the overlay reads, lap times on the log's clock,
the estimated gear, and the plain-language errors for logs the page cannot use."""
import io
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from test_drogger_laptime import LAPS, VEHICLE, make_drogger  # noqa: E402

from ride_report import video  # noqa: E402


def csv_with(rpm=None, throttle=None, drop=()):
    df = pd.read_csv(io.StringIO(make_drogger(LAPS)))
    n = len(df)
    df["Rpm"] = rpm(df) if callable(rpm) else (8000.0 + 2000.0 * np.sin(np.arange(n) / 50.0) if rpm is None else rpm)
    if throttle is not None:
        df["ThrottolePos"] = throttle
    return df.drop(columns=list(drop)).to_csv(index=False)


def run(csv):
    return json.loads(video.video_data(csv, json.dumps({"vehicle": VEHICLE, "rider": None})))


def test_series_have_the_log_clock_and_matching_lengths():
    d = run(csv_with(throttle=50.0))
    n = len(d["rt"])
    assert n == len(d["rpm"]) == len(d["thr"]) == len(d["gear"])
    assert d["rt"][0] == pytest.approx(2.0) and np.all(np.diff(d["rt"]) > 0)  # RunTime as the logger wrote it
    g = d["gps"]
    assert len(g["t"]) == len(g["x"]) == len(g["y"]) == len(g["speed"]) == len(g["ay"]) == len(g["ax"]) == len(g["h"])
    # GPS rows are thinned to position changes: about 10 a second against 50 a second
    assert 0.15 < len(g["t"]) / n < 0.25
    assert d["gps_lead"] == 0.3


def test_laps_are_on_the_log_clock_with_the_loggers_times():
    d = run(csv_with())
    laps = {l["no"]: l for l in d["laps"]}
    assert d["best_no"] == 3
    assert [laps[k]["time"] for k in range(1, 4)] == LAPS[1:4]
    # lap k runs from its start to the start of lap k+1 on RunTime (the made-up log starts lap 0 at RunTime 2.0)
    starts = 2.0 + np.concatenate([[0.0], np.cumsum(LAPS)])
    for k in range(1, 5):
        assert laps[k]["start"] == pytest.approx(starts[k], abs=0.05)
        assert laps[k]["end"] == pytest.approx(starts[k + 1], abs=0.05)
    assert d["road"] and all(len(r["p"]) % 2 == 0 and len(r["p"]) > 20 for r in d["road"])
    assert {r["no"] for r in d["road"]} >= {1, 2, 3, 4}  # each lap's line is named, so the page can mark the current lap


def test_lap_clock_restart_is_preferred_over_the_lap_number_change():
    df = pd.read_csv(io.StringIO(csv_with()))
    # the lap number changes 0.2 s after the logger's lap clock restarts (as on the real logger)
    lap = df["Lap"].values.copy()
    shift = 10  # rows of 0.02 s
    lap[shift:] = df["Lap"].values[:-shift]
    lap[:shift] = -1
    df["Lap"] = lap
    d = run(df.to_csv(index=False))
    starts = 2.0 + np.concatenate([[0.0], np.cumsum(LAPS)])
    laps = {l["no"]: l for l in d["laps"]}
    for k in (2, 3):
        assert laps[k]["start"] == pytest.approx(starts[k], abs=0.03)  # not starts[k] + 0.2


def test_throttle_is_clipped_and_missing_when_all_zero():
    d = run(csv_with(throttle=101.5))
    assert max(d["thr"]) == 100
    assert run(csv_with())["thr"] is None  # make_drogger writes 0 everywhere: not connected


def test_gear_follows_the_rpm_per_speed_line_and_is_n_when_slow():
    n = 600
    speed = np.r_[np.full(100, 5.0), np.linspace(40, 120, n - 100)]
    k = np.array(VEHICLE["rpm_per_kmh"], dtype=float)
    want = np.where(np.arange(n) < 100, 0, np.where(np.arange(n) < 350, 3, 4))
    rpm = np.where(want == 0, 3000.0, k[np.maximum(want, 1) - 1] * speed)
    g = video.gear_series(rpm, speed, np.zeros(n), None, VEHICLE)
    assert np.mean(g[:90] == 0) == 1.0
    mid = slice(120, 330)
    assert np.mean(g[mid] == 3) > 0.95
    assert np.mean(g[370:] == 4) > 0.95


def test_gear_is_held_when_a_closed_throttle_point_is_off_the_lines():
    n = 400
    speed = np.full(n, 100.0)
    k = np.array(VEHICLE["rpm_per_kmh"], dtype=float)
    rpm = np.full(n, k[2] * 100.0)           # 3rd gear
    thr = np.full(n, 0.0)                     # closed all along
    rpm[150:230] = k[2] * 100.0 * 1.25        # the slipper clutch lets the rpm run up: between 3rd and 2nd lines
    g = video.gear_series(rpm, speed, np.zeros(n), thr, VEHICLE)
    assert np.all(g == 3)
    thr[:] = 100.0                            # with the throttle open the same rpm is taken at its word
    g = video.gear_series(rpm, speed, np.zeros(n), thr, VEHICLE)
    assert np.all(g[170:210] != 3)


def test_gear_uses_the_rider_kappa_in_the_lean():
    n = 300
    k = np.array(VEHICLE["rpm_per_kmh"], dtype=float)
    speed = np.full(n, 80.0)
    ay = np.full(n, 3.0)                      # leaned at about 72 degrees (the map's G is a made-up large value)
    rider = {"lean_kappa": 0.32}
    from ride_report.gearing import radius_factor
    rpm = np.full(n, k[2] * 80.0 / radius_factor(3.0, 0.32))  # what a κ=0.32 rider's engine does in 3rd
    assert np.all(video.gear_series(rpm, speed, ay, None, VEHICLE, rider)[50:250] == 3)
    # with the vehicle's κ=0.48 the same rpm reads as a lower gear
    assert not np.all(video.gear_series(rpm, speed, ay, None, VEHICLE)[50:250] == 3)


def test_errors_are_plain_sentences():
    with pytest.raises(ValueError, match="Drogger"):
        video.video_data("time,lat,lon\n" + "0,1,2\n" * 80, json.dumps({"vehicle": VEHICLE}))
    with pytest.raises(ValueError, match="回転数"):
        video.video_data(csv_with(drop=["Rpm"]), json.dumps({"vehicle": VEHICLE}))
    with pytest.raises(ValueError, match="すべて 0"):
        video.video_data(csv_with(rpm=0.0), json.dumps({"vehicle": VEHICLE}))
