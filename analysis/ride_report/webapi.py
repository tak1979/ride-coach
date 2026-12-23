"""Entry points for the browser version (Pyodide): CSV text in, report pages and a text summary out.

Nothing here touches the network. Everything is plain JSON-able data so JavaScript can call it.
"""
import base64
import json
import logging
import tempfile
from pathlib import Path

import matplotlib
import numpy as np
from matplotlib import font_manager

from . import aerial, sectors
from .fonts import find_japanese_font
from .gearing import estimate_gear, resolve_kappa
from .geo import lateral_g, to_xy
from .laps import best_lap, fmt_time, laps_by_column, laps_by_gate, reason_text
from .loader import load_text
from .courses import find_course, numbering_text
from .report import (PngSink, build_steps, CMP_COLOR, LEAN_G, MAX_CORNER_PAGES, REF_COLOR, REPORT_TITLE, TEXT, build_report, find_corners, lap_corner_rows, lap_peaks, pick_channels,
                     sector_time_gaps, sector_top_speeds)


def setup_fonts(paths_json):
    """Register the bundled font files and use the first Japanese one found. Returns its name."""
    for p in json.loads(paths_json):
        font_manager.fontManager.addfont(p)
    name = find_japanese_font()
    if name:
        # The on-screen SVG names these fonts and the phone draws the text with the first it has
        # (iPhone: Hiragino), so list phone fonts after the bundled one. Silence "not found" notes.
        logging.getLogger("matplotlib.font_manager").setLevel(logging.ERROR)
        matplotlib.rcParams["font.family"] = [name, "Hiragino Sans", "Noto Sans JP", "Noto Sans CJK JP", "sans-serif"]
    matplotlib.rcParams["pdf.fonttype"] = 42
    return name or ""


def text_metrics_status():
    """For the page's status line: does FreeType measure text on this device, and how often the report's
    layout had to measure from the font file instead (see textmetrics)."""
    from matplotlib.font_manager import FontProperties
    from . import textmetrics
    return json.dumps(textmetrics.status(FontProperties(size=10)))


_load = load_text  # CSV text -> (DataFrame, laps, origin); lives in loader so the video page need not import matplotlib


# a teacher lap farther than this from the analysed run is on another course: its riding line, distances and
# corners have nothing to compare with (the map would also be stretched to hold both courses)
SAME_COURSE_M = 1000.0


def course_distance_m(a, b):
    """Metres between the middles (median latitude / longitude) of two logs or laps."""
    la1, lo1 = np.radians(float(np.median(a.lat))), np.radians(float(np.median(a.lon)))
    la2, lo2 = np.radians(float(np.median(b.lat))), np.radians(float(np.median(b.lon)))
    h = np.sin((la2 - la1) / 2) ** 2 + np.cos(la1) * np.cos(la2) * np.sin((lo2 - lo1) / 2) ** 2
    return float(2 * 6371000.0 * np.arcsin(np.sqrt(h)))


def inspect(csv_text):
    """Quick look at a log (fills the lap pickers): laps, best lap, which channels exist."""
    df, laps, _ = _load(csv_text)
    best = best_lap(laps)
    photo = aerial.find(df.lat.values, df.lon.values, need_file=False)   # a stored aerial photo of this course (the page loads its file)
    course = find_course(df.lat.values, df.lon.values)
    return json.dumps({
        "aerial": {"id": photo["id"], "file": photo["file"]} if photo else None,
        "course": course["short"] if course else None,   # for the run list (groups)
        "course_name": course["name"] if course else None,
        "rows": int(len(df)),
        "preset": df.attrs.get("preset"),
        "has_rpm": "rpm" in df,
        "has_throttle": "throttle" in df,
        "best_no": best["no"] if best else None,
        "laps": [{"no": l["no"], "time": l["time"], "text": fmt_time(l["time"]), "valid": bool(l["valid"]),
                  "reason": l.get("reason"), "reason_text": reason_text(l),
                  "dist": round(l["dist"]) if l.get("dist") is not None else None}
                 for l in laps],
    })


def data_checks(df, laps, gap_s=1.0, dist_tol=0.05):
    """Things in the log worth a warning, as plain sentences (empty list = nothing found)."""
    notes = []
    dead = df.attrs.get("dead_columns") or []
    if dead:
        notes.append("全行が0の列（センサー未接続か記録なし。解析に使っていません）: " + ", ".join(dead))
    valid = [l for l in laps if l.get("valid")]
    dist = {}
    for l in valid:
        g = df.iloc[l["i0"]:l["i1"] + 1]
        dt = np.diff(g.t.values)
        if len(dt) and dt.max() > gap_s:
            notes.append(f"周 {l['no']}: 記録が {dt.max():.1f} 秒途切れています（その周の波形・タイム差は不正確な可能性）")
        x, y = to_xy(g.lat.values, g.lon.values)
        dist[l["no"]] = float(np.hypot(np.diff(x), np.diff(y)).sum())
    for l in laps:
        if l.get("reason") in ("short", "long"):
            med_all = float(np.median([x["dist"] for x in laps]))
            notes.append(f"周 {l['no']}: 走行距離 {l['dist']:.0f} m が中央値 {med_all:.0f} m と "
                         f"{100 * (l['dist'] / med_all - 1):+.0f}% 違うため除外しました"
                         "（コースの一部を通っていないか、周回の区切りずれ。タイムに関係なく比較に使いません）")
    if len(dist) >= 3:
        med = float(np.median(list(dist.values())))
        for no, d in dist.items():
            if med > 0 and abs(d / med - 1) > dist_tol:
                notes.append(f"周 {no}: 走行距離 {d:.0f} m が中央値 {med:.0f} m と {100 * (d / med - 1):+.0f}% 違います"
                             "（GPS の乱れか周回の区切りずれの可能性）")
    return notes


def _sg(x):
    """Signed whole number without "-0"."""
    n = int(round(x))
    return "±0" if n == 0 else f"{n:+d}"


def _pos(s):
    """Distance from the start/finish line; negative = that many metres before the line (end of the lap)."""
    return f"線の手前 {-s:.0f} m" if s < 0 else f"{s:.0f} m"


def _corner_section(ref, cmp, main, cmp_desc):
    """Corner-by-corner lines: slowest speed and where the throttle closed (brake input is not logged)."""
    rows = lap_corner_rows(ref, cmp)[0]
    if not rows:
        return []
    has_th = "throttle" in ref
    named = numbering_text(ref)
    out = ["", f"## コーナー別（周 {main['no']}）",
           (named + "速度が下がりきった点のうち登録したコーナーに近くないものは「?」です。" if named else
            "コーナー番号は、速度が下がりきった点に走った順で自動で付けた番号です（公式の番号ではありません）。")
           + "距離はスタート/フィニッシュ線からの走行距離(m)です。"]
    if has_th:
        out.append("ブレーキ操作はデータにありません。「アクセルを閉じた位置」＝スロットル開度が10%未満に下がった点で、"
                   "減速の始まりを代用しています（その後のブレーキの強さ・タイミングは分かりません）。"
                   "「開け始めた位置」＝閉じた後に開度が10%以上に戻り、0.5秒以上続いた点です"
                   "（減速中の短い煽りは数えません）。最低速の点より手前ならマイナスです。")
        out.append(f"横G は GPS から計算した推定値（約0.5秒の平滑化で数 m 遅れ、ピークは実際より小さめ）。"
                   f"「倒し込み開始（推定）」＝横G のピークから手前へ戻り {LEAN_G} G に達した点（ピークが0.6G未満のコーナーは出さない）。"
                   "「インの点」＝旋回半径（速度²÷横G）がいちばん小さい点。「開け足し」＝開け始めの後、開度20%以上が8m続く最初の点。"
                   "「開け始めの横G」がピークに近いほど、バイクを寝かせて横G を保ったままアクセルを開けています"
                   "（低いと、ラインをなぞって起こしてから開けている可能性）。")
        out.append("コーナー | 距離 | 最低速 | アクセルを閉じた位置 | 閉じてから最低速まで | 閉じてから倒し込み開始まで"
                   " | 閉じてから横Gピークまで | 横Gピーク | 倒し込み開始からインの点まで | 開け始めた位置（最低速の点から）"
                   " | 開け始め−インの点 | 開け始めの横G（ピーク比） | 開け始めから開け足しまで")
    else:
        out.append("このログにはスロットルの列がないため、アクセルの位置は分かりません（最低速と横Gのみ）。")
        out.append("コーナー | 距離 | 最低速 | 横Gピーク")
    for r in rows:
        cells = [f"{r['label']}", f"{r['s']:.0f} m", f"{r['vmin']:.0f} km/h"]
        if has_th:
            off = r["off_s"]
            cells += [_pos(off) if off is not None else "-",
                      f"{r['off_m']:.0f} m" if r["off_m"] is not None else "-",
                      f"{r['lean_s'] - off:.0f} m" if off is not None and r.get("lean_s") is not None else "-",
                      f"{r['peak_s'] - off:.0f} m" if off is not None and r.get("peak_s") is not None else "-",
                      f"{r['peak_g']:.2f} G" if r.get("peak_g") is not None else "-",
                      f"{r['in_s'] - r['lean_s']:.0f} m" if r.get("in_s") is not None and r.get("lean_s") is not None else "-",
                      f"{_sg(r['on_m'])} m" if r["on_m"] is not None else "-",
                      f"{_sg(r['open_in_m'])} m（{r['open_in_t']:+.2f}秒）" if r.get("open_in_m") is not None else "-",
                      f"{r['open_g']:.2f} G（{100 * r['open_ratio']:.0f}%）" if r.get("open_ratio") is not None else "-",
                      f"{r['add_t']:.1f}秒" if r.get("add_t") is not None else "-"]
        else:
            cells.append(f"{r['peak_g']:.2f} G" if r.get("peak_g") is not None else "-")
        out.append(" | ".join(cells))

    if cmp is not None:
        out += ["", f"## 比較周との違い（比較: {cmp_desc}）",
                "差はすべて 比較−周 " + f"{main['no']}" + "。比較周は全長を合わせて伸縮しています。"
                + ("閉じた位置・開け始めた位置の差が＋なら、比較周のほうが先（コース上で後ろ）で操作しています。" if has_th else "")]
        out.append("コーナー | 最低速の差 | 横Gピークの差" + (" | 閉じた位置の差 | 閉じてから横Gピークまでの差"
                                                      " | 開け始めた位置の差 | 開け始めの横G（ピーク比）の差" if has_th else ""))
        for r in rows:
            if "cmp_vmin" not in r:
                continue
            cells = [f"{r['label']}", f"{_sg(r['cmp_vmin'] - r['vmin'])} km/h",
                     f"{r['cmp_peak_g'] - r['peak_g']:+.2f} G" if r.get("cmp_peak_g") is not None and r.get("peak_g") is not None else "-"]
            if has_th:
                cells.append(f"{_sg(r['cmp_off_s'] - r['off_s'])} m"
                             if r.get("cmp_off_s") is not None and r.get("off_s") is not None else "-")
                ok = all(r.get(k) is not None for k in ("cmp_off_s", "cmp_peak_s", "off_s", "peak_s"))
                cells.append(f"{_sg((r['cmp_peak_s'] - r['cmp_off_s']) - (r['peak_s'] - r['off_s']))} m" if ok else "-")
                cells.append(f"{_sg(r['cmp_on_s'] - r['on_s'])} m"
                             if r.get("cmp_on_s") is not None and r.get("on_s") is not None else "-")
                cells.append(f"{_sg(100 * (r['cmp_open_ratio'] - r['open_ratio']))} ポイント"
                             if r.get("cmp_open_ratio") is not None and r.get("open_ratio") is not None else "-")
            out.append(" | ".join(cells))
        gaps = sector_time_gaps(ref, cmp, find_corners(ref))
        out += ["", "区間ごとのタイム差（＋＝比較周がその区間で遅い。区間はコーナーの最低速の点で区切り、S/F＝スタート/フィニッシュ線）:",
                ", ".join(f"{a}→{b} {d:+.2f}秒" for a, b, d in gaps)]
        worst = max(gaps, key=lambda g: g[2])
        if worst[2] > 0.02:
            out.append(f"比較周が一番失っている区間: {worst[0]}→{worst[1]}（{worst[2]:+.2f}秒）")
    tops = sector_top_speeds(ref, find_corners(ref))
    if tops:
        out.append("")
        labs = [r["label"] for r in rows]
        names = [f"コーナー{labs[k - 1]}→{labs[k]}" for k in range(1, len(tops))] + [f"コーナー{labs[-1]}→{labs[0]}（線をまたぐ）"]
        out.append("セクター最高速（コーナーとコーナーの間）: " +
                   ", ".join(f"{nm} {v:.0f} km/h（{ref['s'][i]:.0f} m 付近）" for nm, (i, v) in zip(names, tops)))
    return out


def _kappa_text(vehicle, rider):
    kappa = resolve_kappa(vehicle, rider)
    who = f"ライダー設定 {rider.get('name')}" if rider and rider.get("lean_kappa") is not None else "車種の初期値"
    return f"{kappa:.2f} ({who})"


def _rpm_lines(df, vehicle, rider, who=""):
    """Max rpm, share of the usable rpm range and estimated gear share, each with this run's own vehicle.
    `who` prefixes each line ("教師データの" for the teacher). No lines when the log has no rpm."""
    if "rpm" not in df or not df.rpm.notna().any():
        return []
    ay = np.zeros(len(df)) if df.attrs.get("no_lat_g") else lateral_g(df.lat.values, df.lon.values, df.t.values)
    out = [f"{who}最高回転: {df.rpm.max():.0f} rpm"]
    moving = df.speed > 30
    rng = vehicle.get("drivetrain", {}).get("usable_rpm_range")
    if rng:
        r = df.rpm[moving].dropna()
        if len(r):
            out.append(f"{who}使いたい回転の幅 {rng[0]}-{rng[1]} rpm に入っていた割合: "
                       f"{100 * ((r >= rng[0]) & (r <= rng[1])).mean():.0f}% / {rng[1]} rpm 超: {100 * (r > rng[1]).mean():.0f}%")
    if vehicle.get("rpm_per_kmh") and moving.any():
        ok = moving & df.rpm.notna()
        g = estimate_gear(df.rpm[ok].values, df.speed[ok].values, ay[ok.values], vehicle, rider)
        share = ", ".join(f"{n}速 {100 * (g == n).mean():.0f}%"
                          for n in range(1, len(vehicle["rpm_per_kmh"]) + 1) if (g == n).any())
        out.append(f"{who}推定ギアの時間割合(30km/h超): {share}")
    return out


def summary_text(df, laps, vehicle, rider, main, cmp_desc, ref=None, cmp=None, teacher=None):
    """The same shape every time, meant to be pasted into a chat with an AI coach.

    teacher: dict(df=, vehicle=, rider=) when the comparison is a teacher log; its vehicle may differ from `vehicle`.
    """
    best = best_lap(laps)
    top, latg, decel = lap_peaks(df, best)  # from the best lap, as on the summary page
    where = f"（ベストラップ 周 {best['no']}）" if best else ""
    out = [f"# {REPORT_TITLE['ja']}：走行データ要約", ""]
    out.append(f"車種: {vehicle.get('name', '-')}")
    out.append(f"κ(バンク時の回転上昇係数): {_kappa_text(vehicle, rider)}")
    if teacher is not None:
        out.append(f"教師データの車種: {teacher['vehicle'].get('name', '-')}")
        out.append(f"教師データの κ: {_kappa_text(teacher['vehicle'], teacher.get('rider'))}")
        lack = [w for w, gone in (("アクセル開度", "throttle" not in teacher["df"]),
                                  ("横G・旋回半径", teacher["df"].attrs.get("no_lat_g"))) if gone]
        if lack:
            out.append(f"教師データの注意: 車載動画のエンジン音などから作ったデータで、{'・'.join(lack)}はありません"
                       "（比較の表の「-」はそのため）。車速・回転数も推定値です")
    valid = [l for l in laps if l.get("valid")]
    out.append(f"周回数(有効/全体): {len(valid)} / {len(laps)}")
    out.append(f"ベストラップ: {fmt_time(best['time'])} (周 {best['no']})" if best else "ベストラップ: -")
    if len(valid) >= 3:
        vt = np.array([l["time"] for l in valid])
        out.append(f"有効な周のばらつき: 中央値 {fmt_time(float(np.median(vt)))}（ベスト +{np.median(vt) - best['time']:.3f}秒）"
                   f"、標準偏差 {vt.std(ddof=1):.3f}秒、ベスト+0.5秒以内 {int((vt <= best['time'] + 0.5).sum())}/{len(vt)} 周")
    if main is not None:
        out.append(f"解析した周: 周 {main['no']} ({fmt_time(main['time'])})")
    out.append(f"比較先: {cmp_desc}")
    out.append(f"最高速{where}: {top:.1f} km/h")
    out.append(f"最大横G{where}: {latg:.2f} G (GPS推定、実際より小さめ)")
    out.append(f"最大減速G{where}: {decel:.2f} G (GPS推定)")
    out += _rpm_lines(df, vehicle, rider)
    if teacher is not None:
        out += _rpm_lines(teacher["df"], teacher["vehicle"], teacher.get("rider"), "教師データの")
    out.append("")
    out.append("## 周回表")
    out.append("周 | タイム | ベスト差 | 最高速 | 最低速 | 有効")
    for l in laps[:40]:
        g = df.iloc[l["i0"]:l["i1"] + 1]
        gap = f"+{l['time'] - best['time']:.3f}" if best and l["valid"] else "-"
        ok = "○" if l["valid"] else f"×(除外: {reason_text(l)})"
        out.append(f"{l['no']} | {fmt_time(l['time'])} | {gap} | {g.speed.max():.1f} | {g.speed.min():.1f} | {ok}")
    if ref is not None and main is not None:
        out += _corner_section(ref, cmp, main, cmp_desc)
    notes = data_checks(df, laps)
    out += ["", "## データの注意点"] + ([f"- {n}" for n in notes] if notes else ["- 気になる点は見つかりませんでした"])
    out.append("")
    out.append("上のデータを見て、走りの改善点を3つ、優先度順に教えてください。"
               "ブレーキの位置はデータにないので、アクセルを閉じた位置・開け始めた位置と最低速から判断し、"
               "推測の部分はそう書いてください。どのコーナー（番号）の話かも書いてください。"
               "特に、アクセルを閉じてから倒し込み・横Gピークまでの距離（短いほど空走が少ない）と、"
               "ラインをなぞるのではなくコース幅を使って横Gを最大に保ったままアクセルを開けられているか"
               "（開け始めの横Gのピーク比）に注目してください。")
    return "\n".join(out)


def _series(values, digits):
    """A list for JSON: rounded, None where there is no number (JSON has no NaN)."""
    if values is None:
        return None
    a = np.asarray(values, dtype=float)
    return [round(float(v), digits) if np.isfinite(v) else None for v in a]


def _rpm_of(ch):
    """The lap's rpm per row (None when the log has no rpm)."""
    src = ch.get("src")
    if src is None:
        return None
    df, i0, i1, _ = src
    if "rpm" not in df or not df.rpm.iloc[i0:i1 + 1].notna().any():
        return None
    return df.rpm.values[i0:i1 + 1]


def _scrub_lap(ch):
    return {"t": _series(ch["t"], 3), "s": _series(ch["s"], 1), "x": _series(ch["x"], 1), "y": _series(ch["y"], 1),
            "speed": _series(ch["speed"], 1), "rpm": _series(_rpm_of(ch), 0), "throttle": _series(ch.get("throttle"), 0),
            "ay": _series(ch.get("ay"), 2), "ax": _series(ch.get("ax"), 2), "len": round(float(ch["s"][-1]), 1)}


def _sector_marks(ref, cmp):
    """Lap time of each sector end (the course's gates) on both laps, for 「揃える」; None unless the course has
    gates and both laps cross every one of them."""
    if cmp is None or "lat" not in ref or "lat" not in cmp:
        return None
    _, gates = sectors.gates_for(ref["lat"], ref["lon"])
    if not gates:
        return None
    a, b = sectors.lap_marks(ref, gates), sectors.lap_marks(cmp, gates)
    if None in a or None in b:
        return None
    return {"ref": a, "cmp": b}


def scrub_data(ref, cmp, ref_label, cmp_label, boxes, cmp_is_teacher=False):
    """What the page's seek bar needs: the analysed lap (and the comparison lap) by lap time, and where each
    graph sits on each page. The bar runs over the time within the lap, 0 .. the lap's length in seconds; the
    comparison lap is read at the same lap time, and drawn on the distance axes at its own distance scaled to
    the analysed lap's length (as the graphs draw it)."""
    return {"ref": {**_scrub_lap(ref), "label": ref_label},
            "cmp": {**_scrub_lap(cmp), "label": cmp_label, "teacher": bool(cmp_is_teacher)} if cmp is not None else None,
            "colors": {"ref": REF_COLOR, "cmp": CMP_COLOR},
            "marks": _sector_marks(ref, cmp),
            "pages": boxes}


def _prepare(csv_text, o):
    """The parts analyze and report_pdf share: the log, and what build_report / render_pngs are given."""
    lang = o.get("lang", "ja")
    vehicle, rider = o["vehicle"], o.get("rider")
    df, laps, origin = _load(csv_text)
    cmp_opt = o.get("compare") or {"kind": "auto"}
    kind = cmp_opt.get("kind", "auto")
    kw = {"main_no": o.get("main_no")}
    best = best_lap(laps)
    main = None
    if best is not None:
        main = best if kw["main_no"] is None else next((l for l in laps if l["no"] == kw["main_no"]), None)
        if main is None:
            raise ValueError(f"周 {kw['main_no']} が見つかりません")
    compare_no = None
    tinfo = None
    cmp_desc = "同じ走行の2番目に速い周" if main is None or main["no"] == best["no"] else "同じ走行の最速の周"
    if kind == "none":
        kw["no_compare"] = True
        cmp_desc = "なし"
    elif kind == "lap":
        compare_no = int(cmp_opt["no"])
        cmp_desc = f"同じ走行の周 {compare_no}"
    elif kind == "teacher":
        t = o["teacher"]
        tdf, tlaps, _ = _load(t["csv"])
        # a log made from an onboard video's engine sound: its throttle is a dummy value and its positions are
        # placed along a line, so the lateral G from them would be invented
        if t.get("no_throttle") and "throttle" in tdf:
            tdf = tdf.drop(columns="throttle")
        if t.get("no_lat_g"):
            tdf.attrs["no_lat_g"] = True
        tbest = best_lap(tlaps)
        if tbest is None:
            raise ValueError("教師データから有効な周を取り出せませんでした")
        apart = course_distance_m(df, tdf.iloc[tbest["i0"]:tbest["i1"] + 1])
        if apart > SAME_COURSE_M:
            km = apart / 1000
            raise ValueError(f"教師データ {t.get('label', '')} は別のコースの走行です（解析する走行から約 "
                             f"{km:.{0 if km >= 10 else 1}f} km 離れています）。"
                             "「比べる相手」で同じコースのものを選んでください")
        kw["teacher"] = {"df": tdf, "lap": tbest, "label": t.get("label", "")}
        tinfo = {"df": tdf, "vehicle": t.get("vehicle") or vehicle, "rider": t.get("rider")}
        cmp_desc = f"教師データ {t.get('label', '')} のベスト {fmt_time(tbest['time'])}"
    title = o.get("title") or REPORT_TITLE.get(lang, REPORT_TITLE["en"])
    kw["vehicles"] = (vehicle.get("name"), tinfo["vehicle"].get("name") if tinfo else None)
    return dict(df=df, laps=laps, origin=origin, lang=lang, vehicle=vehicle, rider=rider, kind=kind, kw=kw,
                main=main, compare_no=compare_no, cmp_desc=cmp_desc, tinfo=tinfo, title=title)


def _pdf_b64(p):
    with tempfile.TemporaryDirectory() as d:
        path = Path(d) / "r.pdf"
        build_report(p["df"], p["laps"], path, p["title"], p["lang"], p["compare_no"], p["origin"], **p["kw"])
        return base64.b64encode(path.read_bytes()).decode()


def report_pdf(csv_text, options_json):
    """Only the PDF of an analysis (same options as analyze): the page makes it from the result on screen."""
    return json.dumps({"pdf": _pdf_b64(_prepare(csv_text, json.loads(options_json)))})


# the analysis the page is drawing: the pages after the first ones are asked for one at a time
HEAD_PAGES = 5   # summary, map, speed, throttle, G-G (or their stand-ins for a log with no lap)
_job = None


def analyze_end():
    """Drop the analysis in progress (if any)."""
    global _job
    if _job is not None:
        _job[1].close()
        _job = None


def analyze_begin(csv_text, options_json):
    """The first pages of an analysis, with everything else analyze returns. "total" is the number of pages the
    report will have; get the others with analyze_next(). pages / views / scrub["pages"] hold the first ones only."""
    global _job
    analyze_end()
    o = json.loads(options_json)
    p = _prepare(csv_text, o)
    df, laps, origin, lang, title, kw = (p[k] for k in ("df", "laps", "origin", "lang", "title", "kw"))
    vehicle, rider, kind, main = (p[k] for k in ("vehicle", "rider", "kind", "main"))
    compare_no, cmp_desc, tinfo = (p[k] for k in ("compare_no", "cmp_desc", "tinfo"))
    fmt = o.get("image_format", "png")
    if fmt not in ("png", "svg"):
        raise ValueError(f"image_format: {fmt}")
    sink = PngSink(110, fmt)
    steps = build_steps(sink, df, laps, title, lang, compare_no, origin, **kw)
    for _ in range(HEAD_PAGES):
        next(steps)
    ref = cmp = None
    scrub = None
    corners = []
    if main is not None:
        _, ref, ref_label, cmp, cmp_label = pick_channels(TEXT[lang], df, laps, compare_no, origin,
                                                          **{k: v for k, v in kw.items() if k != "vehicles"})
        # the labels of the corner pages, in page order: they are the last pages of the report
        corners = [str(r["label"]) for r in lap_corner_rows(ref, cmp)[0][:MAX_CORNER_PAGES]]
        if fmt == "svg":
            scrub = scrub_data(ref, cmp, ref_label, cmp_label, list(sink.scrub), cmp_is_teacher=(kind == "teacher"))
    _job = (sink, steps)
    return json.dumps({
        "pages": [base64.b64encode(b).decode() for b in sink.pages],
        "total": len(sink.pages) + len(corners),
        "image_format": fmt,
        "scrub": scrub,
        "pdf": _pdf_b64(p) if o.get("pdf") else None,
        "text": summary_text(df, laps, vehicle, rider, main, cmp_desc, ref, cmp, tinfo),
        "main_no": main["no"] if main else None,
        "corners": corners,
        "views": list(sink.views),
    })


def analyze_next():
    """The next page of the analysis begun: {page, boxes, view}, or {done: true} when there is none left."""
    if _job is None:
        return json.dumps({"done": True})
    sink, steps = _job
    before = len(sink.pages)
    for _ in steps:
        break
    if len(sink.pages) == before:
        analyze_end()
        return json.dumps({"done": True})
    return json.dumps({"page": base64.b64encode(sink.pages[-1]).decode(), "boxes": sink.scrub[-1], "view": sink.views[-1]})


def analyze(csv_text, options_json):
    """Run one analysis.

    options: {lang, title, vehicle, rider, main_no, compare: {kind: auto|lap|teacher|none, no},
              teacher: {csv, label, vehicle?, rider?, no_throttle?, no_lat_g?}, pdf: bool}
    The teacher's vehicle (default: the same as the analysed run's) is used for the teacher's gear estimate.
    Returns JSON: {pages: [base64 PNG or SVG], pdf: base64 | null, text, main_no, corners, views, image_format, scrub}
    """
    res = json.loads(analyze_begin(csv_text, options_json))
    del res["total"]
    while True:
        step = json.loads(analyze_next())
        if step.get("done"):
            return json.dumps(res)
        res["pages"].append(step["page"])
        res["views"].append(step["view"])
        if res["scrub"]:
            res["scrub"]["pages"].append(step["boxes"])
