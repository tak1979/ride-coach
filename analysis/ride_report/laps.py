"""Split a log into laps.

Two ways:
  * gate   : you give the start/finish point (lat, lon). A lap starts each time the rider
             passes closest to that point (within `radius` metres).
  * column : the logger already wrote a lap number per row.

A lap is complete when the next lap has started, so the final in-lap is dropped.
Laps that are not a full, normal lap are kept in the table but marked valid=False (with a
`reason`) and are not used for the best lap or comparisons:
  * distance 5% or more off the median (part of the course cut, or the lap split in the
    wrong place) -- whatever the lap time,
  * much slower than the median (out-laps, pit stops, crashes) or much quicker (the log
    started or stopped mid-lap).
"""
import numpy as np

from .geo import to_xy


def _make_laps(df, starts):
    t = df.t.values
    laps = []
    for no, (a, b) in enumerate(zip(starts[:-1], starts[1:]), start=1):
        laps.append({"no": no, "i0": int(a), "i1": int(b), "time": float(t[b] - t[a])})
    return laps


DIST_TOL = 0.05  # a lap whose distance is this far (or more) from the median did not ride the whole course

# why a lap is not valid -> short label for tables
REASONS = {
    "ja": {"short": "距離不足", "long": "距離超過", "slow": "遅い周", "fast": "短すぎる周"},
    "en": {"short": "too short", "long": "too long", "slow": "slow lap", "fast": "too quick"},
}


def lap_distance(df, i0, i1):
    """Distance ridden from row i0 to row i1 [m] (sum of the GPS steps)."""
    g = df.iloc[i0:i1 + 1]
    x, y = to_xy(g.lat.values, g.lon.values)
    return float(np.hypot(np.diff(x), np.diff(y)).sum())


def reason_text(lap, lang="ja"):
    """'距離不足 542 m' / '遅い周' / '' for a valid lap."""
    r = lap.get("reason")
    if not r:
        return ""
    t = REASONS[lang][r]
    if r in ("short", "long") and lap.get("dist") is not None:
        t += f" {lap['dist']:.0f} m"
    return t


def _mark_valid(laps, slow_factor, df=None, dist_tol=DIST_TOL):
    """valid=False and a reason for laps that are not a full, normal lap.

    distance : a lap whose distance differs from the median by dist_tol or more cut part of the course
               (or the lap was split in the wrong place) -> 'short' / 'long', whatever its time.
    time     : much slower than the median (pit, out-lap) -> 'slow'; much quicker (log started or
               stopped mid-lap) -> 'fast'.
    """
    if not laps:
        return laps
    med = float(np.median([l["time"] for l in laps]))
    dmed = dfull = None
    if df is not None and {"lat", "lon"} <= set(df.columns):
        for l in laps:
            l["dist"] = lap_distance(df, l["i0"], l["i1"])
        if len(laps) >= 3:
            dmed = float(np.median([l["dist"] for l in laps]))
        else:
            # with one or two laps there is no "usual" lap: the longest one is taken as the full course, and the
            # quickest lap of full length as the usual time (a log of one full lap plus the part before the line
            # would otherwise have its full lap called slow against a median of the two)
            dfull = max(l["dist"] for l in laps)
            full = [l["time"] for l in laps if l["dist"] >= dfull * (1 - dist_tol)]
            med = min(full) if dfull > 0 else med
    for l in laps:
        reason = None
        if dfull and l["dist"] < dfull * (1 - dist_tol):
            reason = "short"
        elif dmed and abs(l["dist"] / dmed - 1) >= dist_tol:
            reason = "short" if l["dist"] < dmed else "long"
        elif l["time"] > med * slow_factor:
            reason = "slow"
        elif l["time"] < med * 0.85:
            reason = "fast"
        l["reason"] = reason
        l["valid"] = reason is None
    return laps


def laps_by_gate(df, gate, radius=15.0, min_lap_s=20.0, slow_factor=1.15):
    x, y = to_xy(df.lat.values, df.lon.values, origin=gate)
    d = np.hypot(x, y)
    t = df.t.values
    starts, i, n = [], 0, len(d)
    while i < n:
        if d[i] < radius:
            j = i
            while j < n and d[j] < radius:
                j += 1
            k = i + int(np.argmin(d[i:j]))  # closest approach in this pass
            if not starts or t[k] - t[starts[-1]] >= min_lap_s:
                starts.append(k)
            i = j
        else:
            i += 1
    return _mark_valid(_make_laps(df, starts), slow_factor, df)


def laps_by_column(df, slow_factor=1.15):
    """Laps from the logger's lap numbers.

    The lap time is the logger's own (column laptime_ms, 1 ms): Drogger writes the time of lap N on the
    rows of lap N+1, so it is read from the first row of the next lap. Without it (or 0) the time is the
    difference of the row times (as accurate as the row spacing)."""
    if "lap" not in df:
        return []
    lap = df["lap"].values
    starts = [0] + [int(i) for i in np.flatnonzero(np.diff(lap) != 0) + 1]
    laps = _make_laps(df, starts)
    lt = df["laptime_ms"].values if "laptime_ms" in df else None
    for l in laps:  # keep the logger's own lap numbers
        l["no"] = int(lap[l["i0"]])
        # trust it only when it agrees with the rows (a logger that writes it on another row would not)
        if lt is not None and np.isfinite(lt[l["i1"]]) and lt[l["i1"]] > 0                 and abs(lt[l["i1"]] / 1000.0 - l["time"]) < 1.0:
            l["time"] = float(lt[l["i1"]]) / 1000.0
            l["time_src"] = "logger"
        else:
            l["time_src"] = "rows"
    return _mark_valid(laps, slow_factor, df)


def best_lap(laps):
    valid = [l for l in laps if l.get("valid")]
    return min(valid, key=lambda l: l["time"]) if valid else None


def compare_lap(laps, best, compare_no=None):
    """The lap to compare with the best lap: `compare_no`, or the 2nd fastest valid lap."""
    if best is None:
        if compare_no is not None:  # do not drop the option silently
            raise ValueError(f"--compare {compare_no}: no valid lap to compare with (check --gate / --radius)")
        return None
    if compare_no is None:
        others = sorted((l for l in laps if l.get("valid") and l["no"] != best["no"]), key=lambda l: l["time"])
        return others[0] if others else None
    lap = next((l for l in laps if l["no"] == compare_no), None)
    if lap is None:
        raise ValueError(f"--compare {compare_no}: no such lap (laps: {', '.join(str(l['no']) for l in laps)})")
    if lap["no"] == best["no"]:
        raise ValueError(f"--compare {compare_no}: that is the best lap itself; choose another lap")
    return lap


def gate_min_distance(df, gate):
    """How close the log ever comes to the gate [m]. Helps when no laps are found."""
    x, y = to_xy(df.lat.values, df.lon.values, origin=gate)
    return float(np.hypot(x, y).min())


def fmt_time(sec):
    m, s = divmod(sec, 60)
    return f"{int(m)}:{s:06.3f}"
