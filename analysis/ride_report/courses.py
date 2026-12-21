"""Known courses: corner names by GPS position, and one lap of the course with its edges.

The data (courses_data.py) is generated from the GetECU `tracks` collection by analysis/tools/import_tracks.py.

* find_course(lat, lon)      which registered course a log was ridden on (median position near the course)
* name_corners(ch, corners)  names for the corners the report found (speed minima): the nearest registered corner,
                             or "?" when none is near. Courses with a lap line compare positions along the lap
                             (so two lanes that pass close by are not mixed up); others compare distances.
* project_to_lap(course, lat, lon)
                             every logged position -> s_m (distance along the lap), offset_m (+ = right of the centre
                             line), distances to the left/right edge, and the nearest registered corner.
"""
import numpy as np

from .courses_data import DATA
from .geo import to_xy

MATCH_M = 45.0          # default: a speed minimum takes a registered name if one is this close (m); courses set their own
COURSES = DATA


def _usable(course):
    return [c for c in course["corners"] if c.get("usable", True)]


def find_course(lat, lon, courses=None):
    """The registered course a log was ridden on, or None. `lat`/`lon`: any sequence of positions."""
    lat = np.asarray(lat, dtype=float)
    lon = np.asarray(lon, dtype=float)
    ok = np.isfinite(lat) & np.isfinite(lon) & ((lat != 0) | (lon != 0))
    if not ok.any():
        return None
    mlat, mlon = float(np.median(lat[ok])), float(np.median(lon[ok]))
    best, best_d = None, None
    for c in COURSES if courses is None else courses:
        x, y = to_xy([mlat], [mlon], tuple(c["center"]))
        d = float(np.hypot(x[0], y[0]))
        if d <= c["radius_m"] and (best is None or d < best_d):
            best, best_d = c, d
    return best


def course_corners_xy(course, origin):
    """Registered corners as [(label, x, y)] in the metre frame of `origin` (the frame the channels use)."""
    cs = _usable(course)
    x, y = to_xy([c["lat"] for c in cs], [c["lon"] for c in cs], origin)
    return [(c["label"], float(a), float(b)) for c, a, b in zip(cs, x, y)]


# ---------------------------------------------------------------- one lap: distance along it, edges
class Lap:
    """The lap line of a course in metres, with the width at every point."""

    def __init__(self, course):
        lap = course["lap"]
        a = np.array(lap["points"], dtype=float)
        self.origin = (float(a[0, 1]), float(a[0, 2]))
        self.s = a[:, 0]
        self.length = float(lap["length_m"])
        self.x, self.y = to_xy(a[:, 1], a[:, 2], self.origin)
        self.left, self.right, self.capped = a[:, 3], a[:, 4], a[:, 5] > 0
        d = np.diff(np.c_[self.x, self.y], axis=0)
        self.seg_len = np.hypot(d[:, 0], d[:, 1])
        self.seg_dir = d / np.maximum(self.seg_len, 1e-9)[:, None]

    def _candidates(self, px, py, k=8, reach=40.0):
        """Up to k places on the lap line near (px, py), one per stretch of line: (s, signed offset, distance)."""
        ax, ay = self.x[:-1], self.y[:-1]
        dx, dy = self.seg_dir[:, 0], self.seg_dir[:, 1]
        L = self.seg_len
        along = np.clip((px - ax) * dx + (py - ay) * dy, 0.0, L)
        cx, cy = ax + along * dx, ay + along * dy
        d = np.hypot(px - cx, py - cy)
        local_min = (d <= np.roll(d, 1)) & (d <= np.roll(d, -1))          # nearest per stretch: lanes side by side stay apart
        ids = np.flatnonzero(local_min & (d <= reach))
        if len(ids) == 0:
            ids = np.array([int(np.argmin(d))])
        ids = ids[np.argsort(d[ids])][:k]
        s = self.s[ids] + along[ids]
        off = (px - cx[ids]) * dy[ids] - (py - cy[ids]) * dx[ids]          # + = right of the direction of travel
        return s, off, d[ids]

    def project(self, lat, lon, sigma=4.0):
        """s_m, offset_m (+ right) and the distances to the left/right edge for each position, in riding order.

        A position can be near two lanes of the line at once (hairpins, lanes side by side), so each is matched to
        the whole ride at once: the way that fits the positions and the distance actually covered between them.
        Positions that are not finite get the value of the one before."""
        x, y = to_xy(lat, lon, self.origin)
        n = len(x)
        s_out, off_out = np.full(n, np.nan), np.full(n, np.nan)
        good = np.flatnonzero(np.isfinite(x) & np.isfinite(y))
        if len(good) == 0:
            return self._edges(s_out, off_out)
        K = 8
        S = np.full((len(good), K), np.nan)
        O = np.zeros((len(good), K))
        E = np.full((len(good), K), np.inf)                                   # emission cost of each candidate
        for r, i in enumerate(good):
            cs, co, cd = self._candidates(x[i], y[i], K)
            S[r, :len(cs)], O[r, :len(cs)], E[r, :len(cs)] = cs, co, cd ** 2 / (2 * sigma ** 2)
        step = np.concatenate([[0.0], np.hypot(np.diff(x[good]), np.diff(y[good]))])   # how far the bike really moved
        cost = E[0].copy()
        back = np.zeros((len(good), K), dtype=int)
        half = self.length / 2
        for r in range(1, len(good)):
            ds = (S[r][None, :] - S[r - 1][:, None] + half) % self.length - half   # candidate k at r from candidate j at r-1
            width = max(4.0, 0.4 * step[r])
            trans = np.abs(ds - step[r]) / width
            trans = np.where(np.isnan(trans), np.inf, trans)
            tot = cost[:, None] + trans
            back[r] = np.argmin(tot, axis=0)
            cost = tot[back[r], np.arange(K)] + E[r]
            cost = np.where(np.isfinite(cost), cost, np.inf)
        k = int(np.argmin(cost))
        pick = np.zeros(len(good), dtype=int)
        for r in range(len(good) - 1, -1, -1):
            pick[r] = k
            k = back[r][k]
        s_out[good] = S[np.arange(len(good)), pick]
        off_out[good] = O[np.arange(len(good)), pick]
        for i in range(1, n):                                                  # a missing fix: the one before
            if np.isnan(s_out[i]):
                s_out[i], off_out[i] = s_out[i - 1], off_out[i - 1]
        return self._edges(s_out, off_out)

    def _edges(self, s_out, off_out):
        left = np.interp(s_out, self.s, self.left)
        right = np.interp(s_out, self.s, self.right)
        return {"s_m": s_out, "offset_m": off_out, "to_left_edge_m": left + off_out, "to_right_edge_m": right - off_out,
                "width_m": left + right}


_laps = {}


def lap_of(course):
    """The Lap of a course, or None when it has no lap line."""
    if "lap" not in course:
        return None
    if course["id"] not in _laps:
        _laps[course["id"]] = Lap(course)
    return _laps[course["id"]]


def project_to_lap(course, lat, lon):
    """Position along the lap, offset and edge distances for a log (see Lap.project), plus the nearest registered
    corner: names[i] and corner_m[i] (distance along the lap, m; None without a lap line or corners)."""
    lap = lap_of(course)
    if lap is None:
        raise ValueError(f"{course['short']} には1周の形状データがありません")
    out = lap.project(np.asarray(lat, dtype=float), np.asarray(lon, dtype=float))
    cs = [c for c in _usable(course) if "s_m" in c]
    if cs:
        cs_s = np.array([c["s_m"] for c in cs])
        diff = np.abs(out["s_m"][:, None] - cs_s[None, :])
        diff = np.minimum(diff, lap.length - diff)            # around the start/finish line
        k = np.argmin(diff, axis=1)
        out["corner"] = [cs[j]["label"] for j in k]
        out["corner_m"] = diff[np.arange(len(k)), k]
    return out


# ---------------------------------------------------------------- naming the corners of a lap
def name_corners(ch, corners):
    """Labels for the corners found in a lap, in riding order: the registered label, "?" or the riding-order number.

    `ch` is a lap's channels (x, y, and for a matched course ch["course"], ch["origin"], ch["lat"], ch["lon"]).
    `corners`: the (index, distance, speed) tuples from find_corners. Each registered corner is given to at most
    one detected corner (the closest pair first).
    """
    course = ch.get("course")
    if course is None or ch.get("origin") is None or not corners:
        return [str(k) for k in range(1, len(corners) + 1)]
    tol = float(course.get("match_m", MATCH_M))
    lap = lap_of(course)
    cs = _usable(course)
    pairs = []
    if lap is not None and ch.get("lat") is not None and all("s_m" in c for c in cs):
        proj = lap.project(np.asarray(ch["lat"], dtype=float), np.asarray(ch["lon"], dtype=float))
        for k, (i, _, _) in enumerate(corners):
            for c in cs:
                d = abs(proj["s_m"][i] - c["s_m"])
                d = min(d, lap.length - d)
                if d <= tol:
                    pairs.append((d, k, c["label"]))
    else:
        for k, (i, _, _) in enumerate(corners):
            for label, rx, ry in course_corners_xy(course, ch["origin"]):
                d = float(np.hypot(ch["x"][i] - rx, ch["y"][i] - ry))
                if d <= tol:
                    pairs.append((d, k, label))
    labels = ["?"] * len(corners)
    used_k, used_l = set(), set()
    for d, k, label in sorted(pairs):
        if k in used_k or label in used_l:
            continue
        labels[k] = label
        used_k.add(k)
        used_l.add(label)
    return labels


def missing_registered(ch, labels, taken=()):
    """Registered corners of the matched course that the speed minima did not name: [(index, label)].

    A corner is where the lap passes it (within the course's match distance), at the slowest sample within 25 m
    along the lap of that place (`taken`: sample indexes that already belong to a found corner). Corners the lap does not pass (a partial lap) are left out."""
    course = ch.get("course")
    if course is None or ch.get("origin") is None or len(ch["x"]) < 5:
        return []
    have = set(labels)
    todo = [c for c in _usable(course) if c["label"] not in have]
    if not todo:
        return []
    tol = float(course.get("match_m", MATCH_M))
    lap = lap_of(course)
    out = []
    if lap is not None and ch.get("lat") is not None and all("s_m" in c for c in todo):
        along = lap.project(np.asarray(ch["lat"], dtype=float), np.asarray(ch["lon"], dtype=float))["s_m"]
        for c in todo:
            d = np.abs(along - c["s_m"])
            d = np.minimum(d, lap.length - d)
            i0 = int(np.argmin(d))
            if d[i0] <= tol:
                out.append((i0, c["label"]))
    else:
        xy = {label: (x, y) for label, x, y in course_corners_xy(course, ch["origin"])}
        for c in todo:
            d = np.hypot(ch["x"] - xy[c["label"]][0], ch["y"] - xy[c["label"]][1])
            i0 = int(np.argmin(d))
            if d[i0] <= tol:
                out.append((i0, c["label"]))
    # the slowest sample around the place, within 25 m but never past half the way to the next registered corner
    # (corners 30 m apart, as on a small course, must not pick the same sample); samples already used are skipped
    all_s = sorted(c["s_m"] for c in course["corners"] if c.get("usable", True) and "s_m" in c) if lap is not None else []
    by_label = {c["label"]: c for c in todo}
    found, used = [], set(taken)
    for i0, label in sorted(out, key=lambda o: ch["s"][o[0]]):
        reach = 25.0
        c = by_label[label]
        if "s_m" in c and len(all_s) > 1:
            gaps = [abs(c["s_m"] - o) for o in all_s if o != c["s_m"]]
            gaps += [lap.length - g for g in gaps]
            reach = min(reach, 0.45 * min(g for g in gaps if g > 0))
        idx = [j for j in np.flatnonzero(np.abs(ch["s"] - ch["s"][i0]) <= reach) if j not in used]
        i = int(idx[int(np.argmin(ch["speed"][idx]))]) if idx else i0
        used.add(i)
        found.append((i, label))
    return found


def numbering_text(ch):
    """One sentence for the report about what the corner names mean, or None without a matched course."""
    course = ch.get("course")
    if course is None:
        return None
    return f"{course['short']}のコーナー名は{course['numbering_note']}です。"
