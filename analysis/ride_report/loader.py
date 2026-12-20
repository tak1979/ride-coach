"""Read a GPS ride log (CSV) into a common table.

Common columns after loading:
    t          time from the start of the log [s]
    lat, lon   position [deg]
    speed      speed [km/h] (computed from positions when the log has none)
    rpm        engine speed (optional)
    throttle   throttle opening [%] (optional)
    lap        lap number from the logger (optional)
    laptime_ms lap time the logger measured [ms] (optional; Drogger writes the time of lap N on the
               rows of lap N+1, see laps.laps_by_column)
"""
import tempfile
from pathlib import Path

import numpy as np
import pandas as pd

from .geo import path_distance
from .laps import laps_by_column, laps_by_gate

# column name in the CSV -> common column name
PRESETS = {
    "generic": {
        "time": "t", "lat": "lat", "lon": "lon",
        "speed_kmh": "speed", "rpm": "rpm", "throttle": "throttle", "lap": "lap",
    },
    # Drogger-style lap timer export (dlogLap.dat.csv). RunTime is in seconds.
    "drogger": {
        "RunTime": "t", "Latitude": "lat", "Longitude": "lon",
        "Speed": "speed", "Rpm": "rpm", "ThrottolePos": "throttle", "Lap": "lap", "LapTime": "laptime_ms",
    },
}


def detect_preset(columns):
    cols = set(columns)
    if {"Latitude", "Longitude", "RunTime"} <= cols:
        return "drogger"
    return "generic"


def _to_seconds(col):
    """Accept seconds (numbers) or date-time strings."""
    num = pd.to_numeric(col, errors="coerce")
    if num.notna().mean() > 0.9:
        return num.astype(float)
    ts = pd.to_datetime(col, errors="coerce")
    if ts.notna().sum() == 0:
        raise ValueError("time column is neither seconds nor date-time")
    return (ts - ts.dropna().iloc[0]).dt.total_seconds()


def load_log(path, preset="auto"):
    path = Path(path)
    raw = pd.read_csv(path, encoding="utf-8-sig")
    raw.columns = [c.strip() for c in raw.columns]
    if preset == "auto":
        preset = detect_preset(raw.columns)
    if preset not in PRESETS:
        raise ValueError(f"unknown preset: {preset} (choose from {', '.join(PRESETS)})")
    mapping = {k: v for k, v in PRESETS[preset].items() if k in raw.columns}
    missing = [k for k, v in PRESETS[preset].items() if v in ("t", "lat", "lon") and k not in raw.columns]
    if missing:
        raise ValueError(f"{path.name}: required columns not found: {', '.join(missing)} (preset={preset})")

    df = raw[list(mapping)].rename(columns=mapping)
    for c in ("lat", "lon", *(c for c in ("speed", "rpm", "throttle", "laptime_ms") if c in df)):
        df[c] = pd.to_numeric(df[c], errors="coerce")
    df = df.dropna(subset=["lat", "lon"])
    df = df[~((df.lat == 0) & (df.lon == 0))]  # (0, 0) = no GPS fix yet on many loggers
    if len(df) < 10:
        raise ValueError(f"{path.name}: too few GPS points ({len(df)})")
    df = df.copy()
    df["t"] = _to_seconds(df["t"])
    df = df.dropna(subset=["t"]).sort_values("t", kind="stable")
    # Some loggers write rows faster than the GPS updates. Keep only rows where the position changed.
    moved = df[["lat", "lon"]].diff().abs().sum(axis=1) > 0
    if "lap" in df:  # keep the first row of each lap: the lap starts there, not at the next new position
        moved |= df["lap"].ne(df["lap"].shift())
    if len(moved):
        moved.iloc[0] = True
    df = df[moved].reset_index(drop=True)
    if len(df) < 10:
        raise ValueError(f"{path.name}: too few GPS points ({len(df)})")
    df.attrs["t0"] = float(df["t"].iloc[0])  # the log's own clock at t = 0 (Drogger: RunTime), for the video page
    df["t"] -= df["t"].iloc[0]

    if "speed" not in df:
        s = path_distance(df.lat.values, df.lon.values)
        df["speed"] = np.gradient(s, df.t.values) * 3.6
    df.attrs["preset"] = preset
    df.attrs["source"] = path.name
    df.attrs["dead_columns"] = dead_columns(raw)
    return df


def dead_columns(raw):
    """Numeric columns that are 0 in every row: the sensor is not connected or not logged."""
    out = []
    for c in raw.columns:
        v = pd.to_numeric(raw[c], errors="coerce")
        if v.notna().mean() > 0.9 and (v.fillna(0) == 0).all():
            out.append(c)
    return out


def load_text(csv_text):
    """CSV text -> (DataFrame, laps, origin). Drogger exports get their known quirks cleaned first."""
    with tempfile.TemporaryDirectory() as d:
        p = Path(d) / "log.csv"
        p.write_text(csv_text, encoding="utf-8")
        df = load_log(p)
    attrs = dict(df.attrs)
    if df.attrs.get("preset") == "drogger":
        if "lap" in df:
            df = df[df["lap"] >= 0].reset_index(drop=True)  # Lap = -1 is the time before the first lap
        if "throttle" in df:
            df["throttle"] = df["throttle"].clip(0, 100)
    for c in ("throttle", "rpm"):  # a channel that is 0 everywhere was not connected: treat it as missing
        if c in df and (df[c].fillna(0) == 0).all():
            df = df.drop(columns=c)
    df.attrs.update(attrs)
    if "lap" in df:
        return df, laps_by_column(df), None
    # No lap numbers: take the log's first point as the start/finish line.
    origin = (float(df.lat.iloc[0]), float(df.lon.iloc[0]))
    return df, laps_by_gate(df, origin), origin
