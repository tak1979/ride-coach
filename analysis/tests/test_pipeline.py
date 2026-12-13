import sys
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))

import make_sample  # noqa: E402
from ride_report.__main__ import main  # noqa: E402
from ride_report.laps import best_lap, laps_by_column, laps_by_gate  # noqa: E402
from ride_report.loader import load_log  # noqa: E402


def sample_csv(tmp_path):
    p = tmp_path / "ride.csv"
    make_sample.make().to_csv(p, index=False)
    return p


def test_gate_finds_laps(tmp_path):
    p = sample_csv(tmp_path)
    df = load_log(p)
    laps = laps_by_gate(df, (float(df.lat[0]), float(df.lon[0])))
    assert len(laps) == 6  # out-lap + 5 laps; the half in-lap is dropped
    assert not laps[0]["valid"]  # slow out-lap is excluded
    assert best_lap(laps)["no"] == 4  # pace 1.0 lap in the sample


def test_lap_column(tmp_path):
    df = pd.DataFrame({"time": np.arange(100) * 0.1,
                       "lat": np.linspace(0, 0.001, 100), "lon": np.zeros(100) + 0.001,
                       "lap": [0] * 30 + [1] * 30 + [2] * 30 + [3] * 10})
    p = tmp_path / "laps.csv"
    df.to_csv(p, index=False)
    laps = laps_by_column(load_log(p))
    assert [l["no"] for l in laps] == [0, 1, 2]
    assert abs(laps[1]["time"] - 3.0) < 1e-6


def test_speed_computed_when_missing(tmp_path):
    n = 50
    df = pd.DataFrame({"time": np.arange(n) * 1.0,
                       "lat": 0.001 + np.arange(n) * (10 / 6371000.0) * 180 / np.pi,  # 10 m/s north
                       "lon": np.full(n, 0.001)})
    p = tmp_path / "nospeed.csv"
    df.to_csv(p, index=False)
    out = load_log(p)
    assert np.allclose(out.speed[5:-5], 36.0, atol=0.5)


def test_pdf_written_en(tmp_path):
    p = sample_csv(tmp_path)
    out = tmp_path / "r.pdf"
    df = pd.read_csv(p)
    rc = main([str(p), "-o", str(out), "--lang", "en", "--gate", f"{df.lat[0]},{df.lon[0]}"])
    assert rc == 0
    assert out.stat().st_size > 10000
    assert out.read_bytes()[:4] == b"%PDF"


def test_pdf_without_laps(tmp_path):
    p = sample_csv(tmp_path)
    out = tmp_path / "r2.pdf"
    assert main([str(p), "-o", str(out), "--lang", "en"]) == 0
    assert out.exists()
