import base64
import html
import json
import re
import sys
from pathlib import Path

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from ride_report import webapi  # noqa: E402
from ride_report.gearing import estimate_gear, load_json  # noqa: E402

REPO = ROOT.parent
SAMPLE = (ROOT / "sample" / "sample_ride.csv").read_text(encoding="utf-8")
VEHICLE = load_json(REPO / "vehicles" / "yz250f_2020.json")
PNG = b"\x89PNG"


def run(**over):
    o = {"lang": "en", "vehicle": VEHICLE, "rider": None}
    o.update(over)
    return json.loads(webapi.analyze(SAMPLE, json.dumps(o)))


def test_inspect_lists_laps():
    info = json.loads(webapi.inspect(SAMPLE))
    assert info["best_no"] and len(info["laps"]) >= 5
    assert info["preset"] == "generic" and not info["has_rpm"]


def test_png_pages_and_text():
    r = run()
    # summary, map, speed, throttle+lateral G, G-G + lap times, then one page per corner (4)
    assert len(r["pages"]) == 9
    assert all(base64.b64decode(p)[:4] == PNG for p in r["pages"])
    assert r["pdf"] is None
    assert "κ" in r["text"] and "0.48" in r["text"] and "周回表" in r["text"]


def test_text_lists_corners_and_says_brake_is_not_logged():
    t = run()["text"]
    assert "## コーナー別" in t and "アクセルを閉じた位置" in t
    assert "ブレーキ操作はデータにありません" in t and "セクター最高速" in t
    assert "## 比較周との違い" in t and "最低速の差" in t
    assert "## 比較周との違い" not in run(compare={"kind": "none"})["text"]


def test_text_has_spread_throttle_open_and_sector_gaps():
    t = run()["text"]
    assert "有効な周のばらつき" in t and "標準偏差" in t
    assert "開け始めた位置" in t
    assert "区間ごとのタイム差" in t and "S/F→1" in t
    assert "## データの注意点" in t and "気になる点は見つかりませんでした" in t
    assert "閉じてから倒し込み開始まで" in t and "閉じてから横Gピークまで" in t and "開け始めの横G（ピーク比）" in t


def test_data_checks_flag_dead_columns_and_gaps():
    lines = SAMPLE.strip().splitlines()
    head, rows = lines[0], lines[1:]
    rows = rows[:900] + rows[960:]  # 6 s missing inside a lap
    text = "\n".join([head + ",AFR"] + [r + ",0" for r in rows]) + "\n"
    t = json.loads(webapi.analyze(text, json.dumps({"lang": "en", "vehicle": VEHICLE, "rider": None})))["text"]
    assert "全行が0の列" in t and "AFR" in t
    assert "記録が" in t and "途切れています" in t


def test_svg_pages_for_the_phone():
    r = run(image_format="svg")
    assert r["image_format"] == "svg" and len(r["pages"]) == 9
    svgs = [base64.b64decode(p).decode() for p in r["pages"]]
    corner = svgs[5]  # the first corner page
    assert "Corner 1" in corner and "In-point" in corner and "Lean-in" in corner
    assert "Close -&gt; lateral G peak" in corner and "Throttle [%]" in corner  # G and throttle on the corner page
    assert not any("Lateral G and throttle per corner" in s for s in svgs)  # the all-corners page is gone
    assert "YZ250F supermoto ride analysis" in svgs[0]  # default report title
    svg = base64.b64decode(r["pages"][2]).decode()
    assert svg.lstrip().startswith("<?xml") and "<svg" in svg and "<path" in svg
    assert "<text" in svg  # labels are real text, drawn by the browser's own fonts
    with pytest.raises(ValueError):
        run(image_format="gif")


def test_pdf_on_request():
    r = run(pdf=True)
    assert base64.b64decode(r["pdf"])[:4] == b"%PDF"


def test_rider_kappa_shows_in_text():
    r = run(rider={"name": "neil", "lean_kappa": 0.32})
    assert "0.32" in r["text"] and "neil" in r["text"]


def test_main_lap_and_compare_choices():
    laps = json.loads(webapi.inspect(SAMPLE))["laps"]
    a, b = laps[1]["no"], laps[2]["no"]
    r = run(main_no=a, compare={"kind": "lap", "no": b})
    assert r["main_no"] == a and f"周 {b}" in r["text"]
    assert len(run(compare={"kind": "none"})["pages"]) == 9
    with pytest.raises(ValueError):
        run(main_no=999)


def test_teacher_comparison():
    r = run(compare={"kind": "teacher"}, teacher={"csv": SAMPLE, "label": "T"})
    assert len(r["pages"]) == 9 and "教師データ T" in r["text"]


def moved(csv_text, dlat):
    """The same made-up ride shifted north by `dlat` degrees (about 111 km per degree)."""
    lines = csv_text.strip().splitlines()
    cols = lines[0].split(",")
    i = next(k for k, c in enumerate(cols) if c.strip().lower() in ("lat", "latitude"))
    out = [lines[0]]
    for row in lines[1:]:
        f = row.split(",")
        f[i] = f"{float(f[i]) + dlat:.7f}"
        out.append(",".join(f))
    return "\n".join(out) + "\n"


def test_teacher_from_another_course_is_refused():
    # a teacher 0.5 degrees away (about 55 km) would squeeze both courses into one map, each a dot
    with pytest.raises(ValueError, match=r"別のコース.*約 56 km"):
        run(compare={"kind": "teacher"}, teacher={"csv": moved(SAMPLE, 0.5), "label": "T"})
    with pytest.raises(ValueError, match=r"約 2\.2 km"):
        run(compare={"kind": "teacher"}, teacher={"csv": moved(SAMPLE, 0.02), "label": "T"})
    # a few metres of GPS drift on the same course is still compared
    r = run(compare={"kind": "teacher"}, teacher={"csv": moved(SAMPLE, 0.00005), "label": "T"})
    assert "教師データ T" in r["text"]


def drogger_csv():
    rows = ["RunTime,Latitude,Longitude,Speed,Rpm,ThrottolePos,Lap"]
    th = np.linspace(0, 2 * np.pi * 3, 600)
    for i, a in enumerate(th):
        lap = -1 if i < 20 else int((a - th[20]) // (2 * np.pi))
        rows.append(f"{i * 0.1:.1f},{35 + 0.001 * np.sin(a):.7f},{139 + 0.001 * np.cos(a):.7f},"
                    f"{60 + 20 * np.sin(2 * a):.1f},{9000 + 1500 * np.sin(2 * a):.0f},{140 if i % 7 == 0 else 50},{lap}")
    return "\n".join(rows)


def test_drogger_cleaning_and_rpm_summary():
    csv = drogger_csv()
    info = json.loads(webapi.inspect(csv))
    assert info["preset"] == "drogger" and info["has_rpm"]
    r = json.loads(webapi.analyze(csv, json.dumps({"lang": "en", "vehicle": VEHICLE})))
    assert "最高回転" in r["text"] and "推定ギア" in r["text"]
    df, laps, _ = webapi._load(csv)
    assert df.throttle.max() == 100 and df.lap.min() >= 0  # clipped; Lap = -1 rows removed


def test_teacher_has_its_own_vehicle():
    """Teacher and analysed run on different bikes: the teacher's gear estimate uses the teacher's vehicle."""
    csv = drogger_csv()  # made-up log with rpm, used for both runs
    wr = load_json(REPO / "vehicles" / "wr250x.json")
    o = {"lang": "en", "vehicle": VEHICLE, "image_format": "svg", "compare": {"kind": "teacher"},
         "teacher": {"csv": csv, "label": "T", "vehicle": wr}}
    r = json.loads(webapi.analyze(csv, json.dumps(o)))
    text = r["text"]
    assert f"車種: {VEHICLE['name']}" in text and f"教師データの車種: {wr['name']}" in text
    df, _, _ = webapi._load(csv)
    own = [l for l in webapi._rpm_lines(df, wr, None, "教師データの") if "推定ギア" in l]
    as_main = [l for l in webapi._rpm_lines(df, VEHICLE, None, "教師データの") if "推定ギア" in l]
    assert own and own[0] in text and own[0] != as_main[0]
    assert as_main[0] not in text
    # the summary page names both vehicles
    page1 = base64.b64decode(r["pages"][0]).decode()
    assert VEHICLE["name"] in page1 and wr["name"] in page1

    # no teacher vehicle given -> the analysed run's vehicle; no teacher -> no teacher lines
    o["teacher"].pop("vehicle")
    text = json.loads(webapi.analyze(csv, json.dumps(o)))["text"]
    assert f"教師データの車種: {VEHICLE['name']}" in text and as_main[0] in text
    text = json.loads(webapi.analyze(csv, json.dumps({"lang": "en", "vehicle": wr})))["text"]
    assert "教師データ" not in text


def test_teacher_without_throttle_and_lateral_g():
    """A teacher made from an onboard video's sound: its dummy throttle and invented lateral G are left out."""
    from ride_report.laps import best_lap
    from ride_report.report import TEXT, lap_corner_rows, pick_channels
    csv = drogger_csv()  # made-up log, used for both runs
    o = {"lang": "ja", "vehicle": VEHICLE, "image_format": "svg", "compare": {"kind": "teacher"},
         "teacher": {"csv": csv, "label": "T", "no_throttle": True, "no_lat_g": True}}
    r = json.loads(webapi.analyze(csv, json.dumps(o)))
    assert "教師データの注意" in r["text"] and "アクセル開度・横G・旋回半径はありません" in r["text"]
    page1 = base64.b64decode(r["pages"][0]).decode()
    assert "比較の T には アクセル開度・横G（旋回半径も） のデータが" in page1
    assert json.loads(webapi.analyze(csv, json.dumps({**o, "lang": "en", "pdf": True})))["pdf"]

    df, laps, origin = webapi._load(csv)
    tdf = df.drop(columns="throttle")
    tdf.attrs["no_lat_g"] = True
    teacher = {"df": tdf, "lap": best_lap(laps), "label": "T"}
    _, ref, _, cmp, _ = pick_channels(TEXT["ja"], df, laps, None, origin, teacher=teacher)
    assert cmp["ay"] is None and "throttle" not in cmp and ref["ay"] is not None
    rows, _, _ = lap_corner_rows(ref, cmp)
    assert rows and any("cmp_vmin" in row for row in rows)  # speeds are still compared
    assert not any(row.get(k) is not None for row in rows for k in ("cmp_peak_g", "cmp_off_s", "cmp_in_r"))
    assert any(row.get("peak_g") is not None for row in rows)  # the analysed lap keeps its own


def test_estimate_gear_lean_correction():
    # Upright 4th gear, and the same wheel speed leaning: rpm is higher but the gear stays 4th.
    up = estimate_gear([126 * 100], [100], [0.0], VEHICLE)
    assert up[0] == 4
    lean = estimate_gear([126 * 100 / (1 - 0.48 * (1 - np.cos(np.arctan(1.0))))], [100], [1.0], VEHICLE)
    assert lean[0] == 4
    # The same rpm without the lean correction (upright) reads as the lower gear (higher K).
    assert estimate_gear([126 * 100 / (1 - 0.48 * (1 - np.cos(np.arctan(1.0))))], [100], [0.0], VEHICLE)[0] == 3


def test_a_chosen_lap_is_analysed_and_compared_with_the_best_or_another():
    """The page's lap lists: main_no = any lap; automatic compare is then the fastest other lap."""
    csv = (REPO / "analysis" / "sample" / "sample_ride.csv").read_text(encoding="utf-8")
    info = json.loads(webapi.inspect(csv))
    best = info["best_no"]
    other = next(l["no"] for l in info["laps"] if l["valid"] and l["no"] != best)

    def run(**over):
        o = {"lang": "ja", "vehicle": VEHICLE, "rider": None, "image_format": "svg", "main_no": other}
        o.update(over)
        return json.loads(webapi.analyze(csv, json.dumps(o)))

    auto = run()
    assert auto["main_no"] == other and f"周 {best}" in auto["scrub"]["cmp"]["label"]
    assert "比較先: 同じ走行の最速の周" in auto["text"]
    assert f"周 {best}" in run(compare={"kind": "lap", "no": best})["scrub"]["cmp"]["label"]
    assert run(compare={"kind": "none"})["scrub"]["cmp"] is None


def test_inspect_names_the_course_for_the_run_list():
    assert json.loads(webapi.inspect(SAMPLE))["course"] is None   # the sample is on no registered course
    lines = SAMPLE.strip().splitlines()
    head = lines[0].split(",")
    i, j = head.index("lat"), head.index("lon")
    rows = [r.split(",") for r in lines[1:]]
    for r in rows:   # the same loop moved to Okegawa
        r[i], r[j] = str(float(r[i]) + 35.9734), str(float(r[j]) + 139.525473)
    text = "\n".join([lines[0]] + [",".join(r) for r in rows]) + "\n"
    assert json.loads(webapi.inspect(text))["course"] == "桶川"


def test_corner_labels_name_the_last_pages():
    r = run(image_format="svg")
    assert r["corners"] == ["1", "2", "3", "4"]
    assert len(r["pages"]) - len(r["corners"]) == 5   # the overview pages come first
    last = base64.b64decode(r["pages"][-1]).decode()
    assert "Corner 4" in last


def test_report_pdf_alone_uses_the_options_of_the_analysis():
    o = {"lang": "en", "vehicle": VEHICLE, "rider": None, "compare": {"kind": "none"}}
    pdf = base64.b64decode(json.loads(webapi.report_pdf(SAMPLE, json.dumps(o)))["pdf"])
    assert pdf[:5] == b"%PDF-"
    with pytest.raises(ValueError):
        webapi.report_pdf(SAMPLE, json.dumps({**o, "main_no": 999}))


def test_corner_views_carry_the_numbers_of_the_corner_pages():
    r = run(image_format="svg")
    views = r["views"]
    assert len(views) == len(r["pages"]) and views[:5] == [None] * 5
    assert [v["label"] for v in views[5:]] == r["corners"]
    v = views[5]
    page = html.unescape(base64.b64decode(r["pages"][5]).decode())
    for row in v["table"]:
        assert len(row) == 4 and all(f">{cell}<" in page for cell in row)   # the same strings as on the page
    assert v["marks"] and v["crop_x"][0] < v["crop_x"][1] and v["credit"] is None
    # the graphs the screen cuts out lie inside that column
    for box in r["scrub"]["pages"][5][1:]:
        assert v["crop_x"][0] <= box["bbox"][0] and box["bbox"][2] <= v["crop_x"][1]
    alone = run(image_format="svg", compare={"kind": "none"})
    assert all(len(row) == 2 for row in alone["views"][5]["table"])


def test_analysis_page_by_page_is_the_same_report():
    """The page draws the first pages, then one corner page per call: together they are what analyze returns."""
    o = {"lang": "en", "vehicle": VEHICLE, "rider": None, "image_format": "svg"}
    whole = run(image_format="svg")
    head = json.loads(webapi.analyze_begin(SAMPLE, json.dumps(o)))
    assert len(head["pages"]) == webapi.HEAD_PAGES and head["total"] == len(whole["pages"])
    assert len(head["scrub"]["pages"]) == webapi.HEAD_PAGES and head["corners"] == whole["corners"]
    steps = []
    while True:
        step = json.loads(webapi.analyze_next())
        if step.get("done"):
            break
        steps.append(step)
    assert len(head["pages"]) + len(steps) == head["total"]
    assert [s["view"]["label"] for s in steps] == head["corners"]
    assert [s["boxes"] for s in steps] == whole["scrub"]["pages"][webapi.HEAD_PAGES:]
    assert json.loads(webapi.analyze_next()) == {"done": True}
    # the PDF still has every page
    pdf = base64.b64decode(json.loads(webapi.report_pdf(SAMPLE, json.dumps(o)))["pdf"])
    assert len(re.findall(rb"/Type /Page\b", pdf)) == head["total"]


def test_a_log_with_no_lap_is_complete_with_the_first_pages():
    short = "\n".join(SAMPLE.splitlines()[:120])   # 12 s: not one lap
    head = json.loads(webapi.analyze_begin(short, json.dumps({"lang": "en", "vehicle": VEHICLE, "image_format": "svg"})))
    assert head["total"] == len(head["pages"]) == webapi.HEAD_PAGES and head["scrub"] is None
    assert json.loads(webapi.analyze_next()) == {"done": True}
