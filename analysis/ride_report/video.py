"""Data for the video page: everything the overlay needs from a Drogger log, as plain JSON-able lists.

The page (web/video.js) draws the meters, the map and the G circle itself; this module only turns the log into
series. It imports no matplotlib, so the browser loads numpy and pandas only.

Time axis: the log's own clock (Drogger `RunTime`, seconds). The page maps a video time t to log time
T = t + offset (offset found from the engine sound, see web/videolib.js). GPS-derived values (speed, G,
position) are written about 0.3 s late by the logger, so the page reads them at T + GPS_LEAD.
"""
import io
import json

import numpy as np
import pandas as pd

from .gearing import radius_factor, resolve_kappa
from .courses import course_corners_xy, find_course
from .geo import lateral_g, long_g, smooth, to_xy
from .laps import best_lap
from .loader import load_text

GPS_LEAD = 0.3          # [s] the logger writes GPS-derived values this late
GEAR_WINDOW = 25        # rows (0.5 s at 50 Hz) over which the estimated gear is made steady
GEAR_LINE_TOL = 0.04    # with the throttle closed, a point counts only if it is within 4 % of a gear's line
THROTTLE_CLOSED = 10.0  # [%]
MIN_GEAR_KMH = 12.0     # below this speed the gear shows as N


def _raw(csv_text):
    raw = pd.read_csv(io.StringIO(csv_text))
    raw.columns = [str(c).strip().lstrip("\ufeff") for c in raw.columns]
    need = [c for c in ("RunTime", "Latitude", "Longitude") if c not in raw.columns]
    if need:
        raise ValueError("Drogger の CSV（*_dlogLap.dat.csv）を選んでください。見つからない列: " + ", ".join(need))
    if "Rpm" not in raw.columns:
        raise ValueError("回転数（Rpm）の列がありません。エンジン音で時刻を合わせるには回転数が必要です")
    for c in raw.columns:
        raw[c] = pd.to_numeric(raw[c], errors="coerce")
    raw = raw.dropna(subset=["RunTime"]).sort_values("RunTime", kind="stable")
    raw = raw.drop_duplicates("RunTime").reset_index(drop=True)
    if len(raw) < 50:
        raise ValueError("行が少なすぎます")
    if (raw["Rpm"].fillna(0) == 0).all():
        raise ValueError("回転数（Rpm）の列がすべて 0 です。回転数が記録されていない走行では、エンジン音で時刻を合わせられません")
    return raw


def _refine(t, resets):
    """The logger's lap clock restarts on a row of its own; the lap number changes up to 0.2 s later.
    Take the restart nearest to t (within 1 s) when the log has one."""
    if resets is None or not len(resets):
        return t
    i = int(np.argmin(np.abs(resets - t)))
    return float(resets[i]) if abs(resets[i] - t) <= 1.0 else t


def gear_series(rpm, speed, lat_g, thr, vehicle, rider=None):
    """Estimated gear (0 = N) for each row: the gear whose rpm-per-km/h line is nearest after the lean correction.

    With the throttle closed the slipper clutch can slip, so a point counts only when it sits on a gear's line
    (within GEAR_LINE_TOL); the others keep the previous gear. A 0.5 s mode filter makes it steady."""
    k = np.asarray(vehicle["rpm_per_kmh"], dtype=float)
    kappa = resolve_kappa(vehicle, rider)
    ratio = np.asarray(rpm, dtype=float) / np.maximum(np.asarray(speed, dtype=float), 1.0)
    ratio = ratio * radius_factor(lat_g, kappa)
    rel = ratio[:, None] / k[None, :]
    g = np.argmin(np.abs(np.log(np.maximum(rel, 1e-6))), axis=1)
    err = np.abs(rel[np.arange(len(g)), g] - 1.0)
    gf = g.astype(float)
    if thr is not None:
        low = pd.Series(thr).rolling(31, center=True, min_periods=1).min().values < THROTTLE_CLOSED
        gf[low & (err >= GEAR_LINE_TOL)] = np.nan
    gf = pd.Series(gf).ffill().bfill().values
    gi = np.nan_to_num(gf, nan=0).astype(int)
    onehot = np.zeros((len(k), len(gi)))
    onehot[gi, np.arange(len(gi))] = 1.0
    kern = np.ones(GEAR_WINDOW)
    counts = np.stack([np.convolve(row, kern, mode="same") for row in onehot])
    out = counts.argmax(axis=0) + 1
    out[np.asarray(speed) < MIN_GEAR_KMH] = 0
    return out


def video_data(csv_text, options_json):
    """options: {vehicle: <vehicle json>, rider: <rider json> | None}. Returns a JSON string."""
    o = json.loads(options_json)
    vehicle, rider = o["vehicle"], o.get("rider")
    raw = _raw(csv_text)

    # 50 Hz rows
    rt = raw["RunTime"].values.astype(float)
    rpm = raw["Rpm"].fillna(0).values.astype(float)
    thr = None
    if "ThrottolePos" in raw and not (raw["ThrottolePos"].fillna(0) == 0).all():
        thr = raw["ThrottolePos"].fillna(0).clip(0, 100).values.astype(float)  # the logger writes 101-102 % at full open

    # GPS rows (the position changes about 10 times a second)
    pos = raw[(raw["Latitude"].fillna(0) != 0) | (raw["Longitude"].fillna(0) != 0)]
    chg = (pos[["Latitude", "Longitude"]].diff().abs().sum(axis=1) > 0).values.copy()
    chg[0] = True
    pos = pos[chg]
    if len(pos) < 20:
        raise ValueError("GPS の位置が少なすぎます")
    tg = pos["RunTime"].values.astype(float)
    lat, lon = pos["Latitude"].values, pos["Longitude"].values
    x, y = to_xy(lat, lon)
    if "Speed" in pos and pos["Speed"].notna().any():
        speed = pos["Speed"].fillna(0).values.astype(float)
    else:
        step = np.concatenate([[0.0], np.hypot(np.diff(x), np.diff(y))])
        speed = np.gradient(np.cumsum(step), tg) * 3.6
    ay = lateral_g(lat, lon, tg)
    ax = long_g(speed, tg)
    xs, ys = smooth(x, 5), smooth(y, 5)
    vx, vy = smooth(np.gradient(xs, tg), 3), smooth(np.gradient(ys, tg), 3)
    heading = np.arctan2(vy, vx)

    v50 = np.interp(rt + GPS_LEAD, tg, speed)
    ay50 = np.interp(rt + GPS_LEAD, tg, ay)
    gear = gear_series(rpm, v50, ay50, thr, vehicle, rider)

    # laps: the same list and validity as the report, with times on the log's clock
    df, laps, _ = load_text(csv_text)
    t0 = float(df.attrs["t0"])
    resets = None
    if "LapRunTime" in raw:
        lr = raw["LapRunTime"].fillna(0).values
        resets = rt[np.flatnonzero(np.diff(lr) < -1.0) + 1]
    out_laps = []
    for l in laps:
        a, b = t0 + float(df.t.values[l["i0"]]), t0 + float(df.t.values[l["i1"]])
        out_laps.append({"no": int(l["no"]), "start": round(_refine(a, resets), 3), "end": round(_refine(b, resets), 3),
                         "time": round(float(l["time"]), 3), "valid": bool(l["valid"]), "reason": l.get("reason") or ""})
    best = best_lap(laps)

    # the road: every lap's line, thinned to about 3 m between points (drawn grey behind the rider)
    road = []
    for l in out_laps:
        m = (tg >= l["start"]) & (tg <= l["end"])
        if m.sum() < 3:
            continue
        px, py = x[m], y[m]
        keep = [0]
        for i in range(1, len(px)):
            if np.hypot(px[i] - px[keep[-1]], py[i] - py[keep[-1]]) >= 3.0:
                keep.append(i)
        road.append({"no": l["no"], "p": np.round(np.c_[px[keep], py[keep]].ravel(), 1).tolist()})

    course = find_course(lat, lon)
    course_out = None if course is None else {
        "name": course["name"], "short": course["short"], "numbering": course["numbering"],
        "corners": [{"label": lab, "x": round(cx, 1), "y": round(cy, 1)} for lab, cx, cy in course_corners_xy(course, (lat[0], lon[0]))],
    }

    r = lambda a, n: np.round(np.asarray(a, dtype=float), n).tolist()  # noqa: E731
    return json.dumps({
        "rt": r(rt, 3), "rpm": r(rpm, 0), "thr": None if thr is None else r(thr, 0), "gear": gear.astype(int).tolist(),
        "gps": {"t": r(tg, 3), "x": r(x, 2), "y": r(y, 2), "speed": r(speed, 1), "ay": r(ay, 3), "ax": r(ax, 3),
                "h": r(heading, 3)},
        "laps": out_laps, "best_no": best["no"] if best else None, "road": road, "course": course_out, "gps_lead": GPS_LEAD,
    }, separators=(",", ":"))
