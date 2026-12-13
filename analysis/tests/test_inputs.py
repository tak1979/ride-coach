"""Edge cases: other loggers, odd inputs, and command line options."""
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))

import make_sample  # noqa: E402
from ride_report.__main__ import main  # noqa: E402
from ride_report.laps import _mark_valid, compare_lap, laps_by_column, laps_by_gate  # noqa: E402
from ride_report.loader import load_log  # noqa: E402


@pytest.fixture
def sample(tmp_path):
    p = tmp_path / "ride.csv"
    make_sample.make().to_csv(p, index=False)
    return p


def test_drogger_layout(tmp_path):
    # synthetic data in the Drogger column layout (no real log)
    n = 200
    df = pd.DataFrame({"RunTime": np.arange(n) * 0.1, "Latitude": np.linspace(0.001, 0.002, n),
                       "Longitude": np.full(n, 0.001), "Speed": 50.0, "Rpm": 8000,
                       "ThrottolePos": 30, "Lap": [1] * 100 + [2] * 100})
    p = tmp_path / "dlogLap.dat.csv"
    df.to_csv(p, index=False)
    d = load_log(p)
    assert d.attrs["preset"] == "drogger"
    assert {"t", "lat", "lon", "speed", "rpm", "throttle", "lap"} <= set(d.columns)
    assert [l["no"] for l in laps_by_column(d)] == [1]


def test_zero_rows_dropped_only_when_both_zero(tmp_path):
    n = 50
    lat = np.linspace(0.0, 0.001, n)  # lat is exactly 0 on the first row: a real place, keep it
    df = pd.DataFrame({"time": np.arange(n + 3) * 0.1,
                       "lat": [0.0, 0.0, 0.0] + list(lat), "lon": [0.0, 0.0, 0.0] + [0.002] * n})
    p = tmp_path / "z.csv"
    df.to_csv(p, index=False)
    d = load_log(p)
    assert len(d) == n  # the three (0, 0) "no fix" rows are gone, the lat=0 row stays
    assert d.t.iloc[0] == 0


@pytest.mark.parametrize("rows", [0, 5])
def test_too_few_points_is_a_clear_error(tmp_path, rows):
    p = tmp_path / "short.csv"
    pd.DataFrame({"time": np.arange(rows) * 0.1, "lat": 0.001 + np.arange(rows) * 1e-5,
                  "lon": np.full(rows, 0.001)}).to_csv(p, index=False)
    with pytest.raises(ValueError, match="too few"):
        load_log(p)


def test_text_in_numeric_columns(tmp_path):
    n = 40
    df = pd.DataFrame({"time": np.arange(n) * 0.1, "lat": 0.001 + np.arange(n) * 1e-5,
                       "lon": np.full(n, 0.001), "speed_kmh": 40.0})
    df = df.astype(object)
    df.loc[3, "lat"] = "NaN"
    df.loc[5, "speed_kmh"] = "---"
    p = tmp_path / "t.csv"
    df.to_csv(p, index=False)
    d = load_log(p)
    assert len(d) == n - 1 and d.lat.dtype.kind == "f"


def test_missing_columns_is_a_clear_error(tmp_path):
    p = tmp_path / "nolon.csv"
    pd.DataFrame({"time": np.arange(20) * 0.1, "lat": 0.001 + np.arange(20) * 1e-5}).to_csv(p, index=False)
    with pytest.raises(ValueError, match="required columns not found: lon"):
        load_log(p)


def test_rows_out_of_time_order_are_sorted(tmp_path):
    n = 30
    df = pd.DataFrame({"time": np.arange(n) * 0.1, "lat": 0.001 + np.arange(n) * 1e-5, "lon": np.full(n, 0.001)})
    p = tmp_path / "rev.csv"
    df.iloc[::-1].to_csv(p, index=False)  # written newest first
    d = load_log(p)
    assert d.t.is_monotonic_increasing and d.t.iloc[0] == 0
    assert d.lat.iloc[0] == pytest.approx(0.001)  # the earliest row comes first


def test_compare_without_valid_laps_is_an_error(sample, tmp_path, capsys):
    df = load_log(sample)
    assert compare_lap([], None) is None  # no laps and no --compare: nothing to compare, no error
    with pytest.raises(ValueError, match="no valid lap"):
        compare_lap(laps_by_gate(df, (0.01, 0.01)), None, 2)
    out = tmp_path / "r.pdf"
    assert main([str(sample), "--gate", "0.01,0.01", "--compare", "2", "--lang", "en", "-o", str(out)]) == 2
    assert not out.exists()
    assert "no valid lap" in capsys.readouterr().err


def test_valid_lap_bounds():
    laps = [{"no": i, "time": t} for i, t in enumerate([60, 61, 62, 60.5, 80, 30])]
    _mark_valid(laps, 1.15)
    assert [l["valid"] for l in laps] == [True, True, True, True, False, False]


def test_min_lap_and_radius(sample):
    df = load_log(sample)
    gate = (float(df.lat[0]), float(df.lon[0]))
    assert len(laps_by_gate(df, gate, min_lap_s=1e6)) == 0  # only one start found
    assert len(laps_by_gate(df, (0.01, 0.01), radius=15)) == 0  # gate far from the track


def test_compare_lap_choice(sample):
    df = load_log(sample)
    laps = laps_by_gate(df, (float(df.lat[0]), float(df.lon[0])))
    best = min((l for l in laps if l["valid"]), key=lambda l: l["time"])
    assert compare_lap(laps, best)["no"] == 5  # 2nd fastest (pace 0.98)
    assert compare_lap(laps, best, 2)["no"] == 2
    with pytest.raises(ValueError):
        compare_lap(laps, best, 99)
    with pytest.raises(ValueError):
        compare_lap(laps, best, best["no"])


def test_cli_errors_exit_2(sample, tmp_path, capsys):
    out = tmp_path / "r.pdf"
    assert main([str(tmp_path / "missing.csv"), "--lang", "en", "-o", str(out)]) == 2
    assert main([str(sample), "--gate", "0,0", "--compare", "99", "--lang", "en", "-o", str(out)]) == 2
    assert not out.exists()  # nothing written when --compare is wrong
    assert "error:" in capsys.readouterr().err


def test_cli_negative_gate_and_warning(sample, tmp_path, capsys):
    out = tmp_path / "r.pdf"
    assert main([str(sample), "--gate", "-0.01,-0.01", "--lang", "en", "-o", str(out)]) == 0
    assert "no laps found" in capsys.readouterr().err
    assert out.exists()
