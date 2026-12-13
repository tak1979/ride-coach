"""Make a synthetic ride log on a made-up track near latitude 0, longitude 0 (in the ocean).

No real place and no real ride: the track shape is a formula and the speeds come from a
simple grip/accel/brake model. Usage:  python tools/make_sample.py [out.csv]
"""
import sys
from pathlib import Path

import numpy as np
import pandas as pd

G = 9.81
R0 = 6371000.0
ORIGIN = (0.0, 0.0)  # "Null Island" -- deliberately not a real circuit


def track(step=1.0):
    th = np.linspace(0, 2 * np.pi, 4000, endpoint=False)
    r = 200 + 60 * np.sin(2 * th) + 30 * np.sin(3 * th + 1.0)
    x, y = r * np.cos(th), 0.7 * r * np.sin(th)
    x, y = np.append(x, x[0]), np.append(y, y[0])
    s = np.concatenate([[0], np.cumsum(np.hypot(np.diff(x), np.diff(y)))])
    grid = np.arange(0, s[-1], step)
    x, y = np.interp(grid, s, x), np.interp(grid, s, y)
    x, y = x - x[0], y - y[0]  # start/finish exactly at ORIGIN, so --gate 0,0 works
    dx, dy = np.gradient(x), np.gradient(y)
    ddx, ddy = np.gradient(dx), np.gradient(dy)
    curv = np.abs(dx * ddy - dy * ddx) / np.maximum((dx ** 2 + dy ** 2) ** 1.5, 1e-9)
    curv = np.convolve(np.pad(curv, 10, mode="wrap"), np.ones(21) / 21, mode="valid")
    return x, y, curv, step


def speed_profile(curv, step, lat_g, vmax=140 / 3.6, acc_g=0.45, brk_g=0.9):
    v = np.minimum(vmax, np.sqrt(lat_g * G / np.maximum(curv, 1e-6)))
    n = len(v)
    for _ in range(2):  # twice, so the profile wraps around the lap
        for i in range(1, 2 * n):
            a, b = (i - 1) % n, i % n
            v[b] = min(v[b], np.sqrt(v[a] ** 2 + 2 * acc_g * G * step))
        for i in range(2 * n - 2, -1, -1):
            a, b = (i + 1) % n, i % n
            v[b] = min(v[b], np.sqrt(v[a] ** 2 + 2 * brk_g * G * step))
    return v


def make(seed=1, hz=10):
    rng = np.random.default_rng(seed)
    x, y, curv, step = track()
    paces = [0.4, 0.92, 0.97, 1.0, 0.98, 0.95, 0.6]  # out-lap, 5 laps, in-lap
    xs, ys, vs = [], [], []
    for k, p in enumerate(paces):
        v = speed_profile(curv, step, lat_g=1.0 * p * rng.uniform(0.99, 1.01))
        n = len(v) if k < len(paces) - 1 else len(v) // 2  # in-lap stops halfway
        xs.append(x[:n]); ys.append(y[:n]); vs.append(v[:n])
    x, y, v = np.concatenate(xs), np.concatenate(ys), np.concatenate(vs)
    for i in range(1, len(v)):  # no speed jumps where one lap's pace changes to the next
        v[i] = min(v[i], np.sqrt(v[i - 1] ** 2 + 2 * 0.45 * G * step))
    for i in range(len(v) - 2, -1, -1):
        v[i] = min(v[i], np.sqrt(v[i + 1] ** 2 + 2 * 0.9 * G * step))
    t =np.concatenate([[0], np.cumsum(step / np.maximum(v[:-1], 1.0))])
    ts = np.arange(0, t[-1], 1 / hz)
    X, Y, V = np.interp(ts, t, x), np.interp(ts, t, y), np.interp(ts, t, v)
    X += rng.normal(0, 0.3, len(X)); Y += rng.normal(0, 0.3, len(Y))  # GPS noise
    acc = np.gradient(V, ts)
    thr = np.clip(np.where(acc > 0.3, 40 + 60 * acc / max(acc.max(), 1e-6), 3), 0, 100)
    lat = ORIGIN[0] + np.degrees(Y / R0)
    lon = ORIGIN[1] + np.degrees(X / (R0 * np.cos(np.radians(ORIGIN[0]))))
    return pd.DataFrame({
        "time": ts.round(2), "lat": lat.round(7), "lon": lon.round(7),
        "speed_kmh": (V * 3.6 + rng.normal(0, 0.3, len(V))).round(1), "throttle": thr.round(0),
    })


if __name__ == "__main__":
    out = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).resolve().parent.parent / "sample" / "sample_ride.csv"
    out.parent.mkdir(parents=True, exist_ok=True)
    df = make()
    df.to_csv(out, index=False)
    print(f"wrote {out} ({len(df)} rows). Start/finish gate: --gate {df.lat[0]:.7f},{df.lon[0]:.7f}")
