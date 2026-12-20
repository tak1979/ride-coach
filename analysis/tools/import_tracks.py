"""Build analysis/ride_report/courses_data.py from the GetECU `tracks` collection (shapes, corners, edges).

    python analysis/tools/import_tracks.py /path/to/GetECU/tracks

Reads   shapes/corners.csv                      corner names and positions of every course
        shapes/gsi/<course>_lap_trace_width.csv (or <course>_width.csv)   one lap: s_m, lat, lon, left_m, right_m, capped
Writes  analysis/ride_report/courses_data.py    a generated module (the browser loads .py files only)

Only Geospatial Information Authority of Japan (GSI) based shapes are taken; the older OpenStreetMap shapes are not
copied (ODbL). The lap line is thinned to one point every STEP_M metres. Never put a ride log's own positions here.
"""
import csv
import json
import math
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
OUT = HERE.parent / "ride_report" / "courses_data.py"
STEP_M = 2.0
EARTH_R = 6371000.0
ROUTE_TOL_M = 15.0      # a corner farther than this from the lap line is not on the route (kept in the data, not used for names)

# per course: how the numbers are meant and how far a speed minimum may be from the corner to take its name (m)
COURSES = {
    "okegawa": dict(id="okegawa_full", name="桶川スポーツランド ロードコース（フルコース）", short="桶川", numbering="official",
                    note="公式コース図（2025/8 更新版）の□付き数字", tol=45, lap=None),
    "tomin_a": dict(id="tomin_a", name="トミンモーターランド Aコース", short="トミン", numbering="provisional",
                    note="コントロールラインから走る順の暫定番号 C1〜C4（公式名称なし）", tol=45, lap=None),
    "shiraito": dict(id="shiraito", name="白糸スピードランド", short="白糸", numbering="official",
                     note="BOBL の MAP の番号（周回順）。位置は空撮から目視（±10m）", tol=30, lap="shiraito_width.csv"),
    "tsukuba_tc1000": dict(id="tsukuba_tc1000", name="筑波サーキット コース1000", short="TC1000", numbering="official",
                           note="コース図の名称。位置は空撮との対応づけ（±20m、暫定）", tol=35, lap="tsukuba_tc1000_lap_trace_width.csv"),
    "tsukuba_tc2000": dict(id="tsukuba_tc2000", name="筑波サーキット コース2000", short="TC2000", numbering="official",
                           note="公式コースガイドの名称。位置は OSM の曲がり角からの推定（±数十m）", tol=70, lap=None),
}


def label_of(course, row):
    """Short text for a box on a map: the number where the course has numbers, else the name without 「コーナー」."""
    if course in ("okegawa", "shiraito"):
        return row["no"]
    if course == "tomin_a":
        return row["name"]                                  # C1 ... C4
    return row["name"].replace("コーナー", "").replace("（2輪専用）", "").replace("（4輪専用）", "")


def xy(lat, lon, lat0, lon0):
    return (math.radians(lon - lon0) * EARTH_R * math.cos(math.radians(lat0)), math.radians(lat - lat0) * EARTH_R)


def read_lap(path):
    rows = list(csv.DictReader(open(path, encoding="utf-8-sig")))
    pts, last = [], -1e9
    for r in rows:
        s = float(r["s_m"])
        if s - last >= STEP_M - 1e-9 or r is rows[-1]:
            pts.append([round(s, 1), round(float(r["lat"]), 7), round(float(r["lon"]), 7),
                        round(float(r["left_m"]), 1), round(float(r["right_m"]), 1), int(r["capped"])])
            last = s
    return pts


def project_s(lap, lat, lon):
    """(s of the nearest lap point, distance to the lap line in m): the nearest segment, good enough for a corner."""
    lat0, lon0 = lap[0][1], lap[0][2]
    px, py = xy(lat, lon, lat0, lon0)
    best = (1e18, 0.0)
    for a, b in zip(lap, lap[1:]):
        ax, ay = xy(a[1], a[2], lat0, lon0)
        bx, by = xy(b[1], b[2], lat0, lon0)
        dx, dy = bx - ax, by - ay
        L2 = dx * dx + dy * dy
        t = 0.0 if L2 == 0 else max(0.0, min(1.0, ((px - ax) * dx + (py - ay) * dy) / L2))
        d = math.hypot(px - ax - t * dx, py - ay - t * dy)
        if d < best[0]:
            best = (d, a[0] + t * (b[0] - a[0]))
    return best[1], best[0]


def main(tracks):
    tracks = Path(tracks)
    shapes = tracks / "shapes"
    rows = list(csv.DictReader(open(shapes / "corners.csv", encoding="utf-8-sig")))
    data = []
    for key, c in COURSES.items():
        cs = [r for r in rows if r["course_id"] == key]
        lap = read_lap(shapes / "gsi" / c["lap"]) if c["lap"] else None
        corners = []
        for r in cs:
            if not r["lat"] or not r["lon"]:
                continue                                    # e.g. the two-wheel-only MC corner has no position
            e = dict(no=int(r["no"]), name=r["name"], label=label_of(key, r), lat=float(r["lat"]), lon=float(r["lon"]),
                     note=r["description"], usable=True)
            if r["turn"] == "直線":
                e["usable"], e["why"] = False, "直線（速度の谷にならない）"
            if lap:
                s, d = project_s(lap, e["lat"], e["lon"])
                e["s_m"], e["off_route_m"] = round(s, 1), round(d, 1)
                if d > ROUTE_TOL_M and e["usable"]:
                    e["usable"], e["why"] = False, f"1周の線から {d:.0f} m 離れている（位置が暫定）"
            elif r["s_m"]:
                e["s_m"] = float(r["s_m"])
            corners.append(e)
        lats = [e["lat"] for e in corners]
        lons = [e["lon"] for e in corners]
        course = dict(id=c["id"], name=c["name"], short=c["short"], numbering=c["numbering"], numbering_note=c["note"],
                      match_m=c["tol"], center=[round(sum(lats) / len(lats), 6), round(sum(lons) / len(lons), 6)],
                      radius_m=1500.0, corners=corners)
        if lap:
            course["lap"] = {"length_m": lap[-1][0], "columns": ["s_m", "lat", "lon", "left_m", "right_m", "capped"], "points": lap}
        data.append(course)
        print(key, len(corners), "corners", [e["label"] for e in corners if not e["usable"]], "unusable;", "lap" if lap else "no lap")
    body = json.dumps(data, ensure_ascii=False, separators=(",", ":"))
    OUT.write_text('"""GENERATED by analysis/tools/import_tracks.py from the GetECU tracks collection. Do not edit by hand.\n\n'
                   'Corner names/positions of the registered courses and, for some, one lap of the course with the distance\n'
                   'to the left/right edge (shapes from Geospatial Information Authority of Japan aerial photos).\n"""\n'
                   'import json\n\nCOURSES_JSON = r\'\'\'' + body + "'''\nDATA = json.loads(COURSES_JSON)\n", encoding="utf-8")
    print("wrote", OUT, OUT.stat().st_size // 1024, "KB")


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    main(sys.argv[1])
