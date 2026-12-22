"""Sector gates of the known courses, and the times a lap crosses them (the seek bar's 「揃える」).

A gate is a point plus the direction of travel (degrees from north, clockwise), as the logger apps give a sector
end. A lap crosses it when its position passes the line through the point at right angles to that direction,
within `HALF_WIDTH_M` of the point and travelling roughly along the direction.

GATES: course id (the aerial photo's id) -> the sector ends in lap order. Okegawa: from the user's own settings
(S1 end, S2 end, S3 end); the lap's start/finish is not listed here.
"""
import math

import numpy as np

from . import aerial
from .geo import EARTH_R

HALF_WIDTH_M = 25.0
GATES = {
    "okegawa": [(35.97338, 139.52589, 317.0), (35.973614, 139.525462, 14.0), (35.973887, 139.525148, 21.0)],
}


def gates_for(lat, lon):
    """(course id, gates) for a log's position, or (None, [])."""
    c = aerial.find(lat, lon, need_file=False)
    if c and c["id"] in GATES:
        return c["id"], GATES[c["id"]]
    return None, []


def crossing_times(t, lat, lon, gate):
    """Times (lap time, linear between samples) at which the track crosses the gate going its way."""
    glat, glon, hdg = gate
    k = math.cos(math.radians(glat))
    x = np.radians(np.asarray(lon, float) - glon) * EARTH_R * k
    y = np.radians(np.asarray(lat, float) - glat) * EARTH_R
    h = math.radians(hdg)
    fx, fy = math.sin(h), math.cos(h)              # forward
    along = x * fx + y * fy
    side = x * fy - y * fx                          # across the gate line
    t = np.asarray(t, float)
    out = []
    for i in range(len(t) - 1):
        a0, a1 = along[i], along[i + 1]
        if a0 < 0 <= a1:
            f = -a0 / (a1 - a0)
            if abs(side[i] + (side[i + 1] - side[i]) * f) <= HALF_WIDTH_M:
                out.append(float(t[i] + (t[i + 1] - t[i]) * f))
    return out


def lap_marks(ch, gates):
    """Lap time of each gate's first crossing, in lap order (None where the lap does not cross it).
    Each gate is searched after the previous one was crossed, so a gate crossed twice per lap counts once."""
    marks, after = [], 0.0
    for g in gates:
        ts = [v for v in crossing_times(ch["t"], ch["lat"], ch["lon"], g) if v > after]
        marks.append(round(ts[0], 3) if ts else None)
        if ts:
            after = ts[0]
    return marks
