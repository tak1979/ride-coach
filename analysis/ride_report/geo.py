"""Small geometry helpers: local x/y in metres, distance, smoothing and G forces."""
import numpy as np

EARTH_R = 6371000.0
G = 9.81


def to_xy(lat, lon, origin=None):
    """Latitude/longitude -> metres east (x) and north (y) of origin (default: first point)."""
    lat = np.asarray(lat, dtype=float)
    lon = np.asarray(lon, dtype=float)
    lat0, lon0 = origin if origin is not None else (lat[0], lon[0])
    x = np.radians(lon - lon0) * EARTH_R * np.cos(np.radians(lat0))
    y = np.radians(lat - lat0) * EARTH_R
    return x, y


def path_distance(lat, lon):
    """Cumulative distance along the path [m]."""
    x, y = to_xy(lat, lon)
    return np.concatenate([[0.0], np.cumsum(np.hypot(np.diff(x), np.diff(y)))])


def smooth(v, n):
    """Moving average over n samples (edges padded)."""
    n = max(1, int(n))
    if n == 1:
        return np.asarray(v, dtype=float)
    pad = np.pad(np.asarray(v, dtype=float), (n // 2, n - 1 - n // 2), mode="edge")
    return np.convolve(pad, np.ones(n) / n, mode="valid")


def samples_for(t, seconds):
    """Number of samples covering about `seconds`, from the median sample interval."""
    dt = float(np.median(np.diff(t))) if len(t) > 1 else 0.1
    return max(1, int(round(seconds / max(dt, 1e-3))))


def long_g(speed_kmh, t):
    """Longitudinal G from GPS speed (+ accelerating, - decelerating)."""
    v = smooth(np.asarray(speed_kmh, dtype=float) / 3.6, samples_for(t, 0.5))
    return smooth(np.gradient(v, t), samples_for(t, 0.3)) / G


def lateral_g(lat, lon, t):
    """Lateral G = speed x yaw rate, from positions (+ left, - right)."""
    x, y = to_xy(lat, lon)
    w = samples_for(t, 0.7)
    xs, ys = smooth(x, w), smooth(y, w)
    vx, vy = np.gradient(xs, t), np.gradient(ys, t)
    yaw = smooth(np.gradient(np.unwrap(np.arctan2(vy, vx)), t), samples_for(t, 0.5))
    return np.hypot(vx, vy) * yaw / G
