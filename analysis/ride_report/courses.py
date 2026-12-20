"""Known courses and their corner names, keyed by GPS position.

A log is matched to a course by where it was ridden (the median position is within `radius_m` of the course
centre). The corners the report finds (speed minima) are then named after the nearest registered corner, so
"5" on a map or in a table is the same corner in every log of that course. A corner that has no registered
corner within MATCH_M keeps no number and is shown as "?".

Coordinates are of public race tracks (corner apexes, taken from the author's own best laps), not of anyone's home.
To add a course: append an entry to COURSES. `numbering` is "official" when the numbers are the ones on the
circuit's own map, "provisional" when they only follow the riding order from the control line.
"""
import numpy as np

from .geo import to_xy

MATCH_M = 45.0          # a detected corner takes a registered name if one is this close (m) to its slowest point

COURSES = [
    {
        "id": "okegawa_full",
        "name": "桶川スポーツランド ロードコース（フルコース）",
        "short": "桶川",
        "numbering": "official",
        "numbering_note": "公式コース図（2025/8 更新版）の□付き数字",
        "center": (35.9733, 139.5255),
        "radius_m": 1500.0,
        "corners": [
            {"no": 1, "lat": 35.9725959, "lon": 139.526108, "note": "26R/32R の高速コーナー"},
            {"no": 2, "lat": 35.9726904, "lon": 139.526589, "note": "9R ヘアピン"},
            {"no": 3, "lat": 35.9734134, "lon": 139.5256342, "note": "10R ヘアピン"},
            {"no": 4, "lat": 35.9728252, "lon": 139.5259518, "note": "10R ヘアピン"},
            {"no": 5, "lat": 35.9735416, "lon": 139.5254269, "note": "15R。手前に 8R の小さな切り返し"},
            {"no": 6, "lat": 35.9737499, "lon": 139.5254225, "note": "16R。6・7 は切り返しの S 字"},
            {"no": 7, "lat": 35.9737261, "lon": 139.5251256, "note": "8R"},
            {"no": 8, "lat": 35.9741091, "lon": 139.525046, "note": "15R"},
            {"no": 9, "lat": 35.973717, "lon": 139.524484, "note": "8R ヘアピン"},
            {"no": 10, "lat": 35.9736279, "lon": 139.5249411, "note": "12R。メインストレートへの立ち上がり"},
        ],
    },
    {
        "id": "tomin_a",
        "name": "トミンモーターランド Aコース",
        "short": "トミン",
        "numbering": "provisional",
        "numbering_note": "コントロールラインから走る順の暫定番号（公式コース図の番号は未確認）",
        "center": (36.1122, 140.3202),
        "radius_m": 1500.0,
        "corners": [
            {"no": 1, "lat": 36.1127482, "lon": 140.3204791, "note": "R21 の右中速コーナー（134°）"},
            {"no": 2, "lat": 36.1117588, "lon": 140.3207293, "note": "R10 の右ヘアピン（195°）。最遅"},
            {"no": 3, "lat": 36.1124056, "lon": 140.3204591, "note": "R12 の左ヘアピン（145°）"},
            {"no": 4, "lat": 36.1115928, "lon": 140.3196354, "note": "R11 の右ヘアピン（181°）。メインストレートへの立ち上がり"},
        ],
    },
]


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
        x, y = to_xy([mlat], [mlon], c["center"])
        d = float(np.hypot(x[0], y[0]))
        if d <= c["radius_m"] and (best is None or d < best_d):
            best, best_d = c, d
    return best


def course_corners_xy(course, origin):
    """Registered corners as [(no, x, y)] in the metre frame of `origin` (the frame the channels use)."""
    x, y = to_xy([c["lat"] for c in course["corners"]], [c["lon"] for c in course["corners"]], origin)
    return [(c["no"], float(a), float(b)) for c, a, b in zip(course["corners"], x, y)]


def name_corners(ch, corners):
    """Labels for the corners found in a lap, in riding order: the registered number, "?" or the riding-order number.

    `ch` is a lap's channels (needs x, y and, when a course was matched, ch["course"] and ch["origin"]).
    `corners`: the (index, distance, speed) tuples from find_corners. Each registered corner is given to at most
    one detected corner (the closest pair first).
    """
    course = ch.get("course")
    if course is None or ch.get("origin") is None:
        return [str(k) for k in range(1, len(corners) + 1)]
    reg = course_corners_xy(course, ch["origin"])
    pairs = []
    for k, (i, _, _) in enumerate(corners):
        for no, rx, ry in reg:
            d = float(np.hypot(ch["x"][i] - rx, ch["y"][i] - ry))
            if d <= MATCH_M:
                pairs.append((d, k, no))
    labels = ["?"] * len(corners)
    used_k, used_no = set(), set()
    for d, k, no in sorted(pairs):
        if k in used_k or no in used_no:
            continue
        labels[k] = str(no)
        used_k.add(k)
        used_no.add(no)
    return labels


def numbering_text(ch):
    """One sentence for the report about what the corner numbers mean, or None without a matched course."""
    course = ch.get("course")
    if course is None:
        return None
    return f"{course['short']}のコーナー番号は{course['numbering_note']}です。"
