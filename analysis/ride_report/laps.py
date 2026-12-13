"""Split a log into laps.

Two ways:
  * gate   : you give the start/finish point (lat, lon). A lap starts each time the rider
             passes closest to that point (within `radius` metres).
  * column : the logger already wrote a lap number per row.

A lap is complete when the next lap has started, so the final in-lap is dropped.
Laps much slower than the median (out-laps, pit stops, crashes) or much shorter (the log
started or stopped mid-lap) are kept in the table
but marked valid=False and are not used for the best lap or comparisons.
"""
import numpy as np

from .geo import to_xy


def _make_laps(df, starts):
    t = df.t.values
    laps = []
    for no, (a, b) in enumerate(zip(starts[:-1], starts[1:]), start=1):
        laps.append({"no": no, "i0": int(a), "i1": int(b), "time": float(t[b] - t[a])})
    return laps


def _mark_valid(laps, slow_factor):
    if not laps:
        return laps
    med = float(np.median([l["time"] for l in laps]))
    for l in laps:  # too slow (pit, out-lap) or too short (log started/stopped mid-lap)
        l["valid"] = med * 0.85 <= l["time"] <= med * slow_factor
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
    return _mark_valid(_make_laps(df, starts), slow_factor)


def laps_by_column(df, slow_factor=1.15):
    if "lap" not in df:
        return []
    lap = df["lap"].values
    starts = [0] + [int(i) for i in np.flatnonzero(np.diff(lap) != 0) + 1]
    laps = _make_laps(df, starts)
    for l in laps:  # keep the logger's own lap numbers
        l["no"] = int(lap[l["i0"]])
    return _mark_valid(laps, slow_factor)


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
