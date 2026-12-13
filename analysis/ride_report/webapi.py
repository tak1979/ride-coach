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

from .fonts import find_japanese_font
from .gearing import estimate_gear, resolve_kappa
from .geo import lateral_g, long_g
from .laps import best_lap, fmt_time, laps_by_column, laps_by_gate
from .loader import load_log
from .report import (TEXT, build_report, corner_rows, find_corners, pick_channels, render_pngs,
                     sector_top_speeds)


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


def _load(csv_text):
    """CSV text -> (DataFrame, laps, origin). Drogger exports get their known quirks cleaned first."""
    with tempfile.TemporaryDirectory() as d:
        p = Path(d) / "log.csv"
        p.write_text(csv_text, encoding="utf-8")
        df = load_log(p)
    if df.attrs.get("preset") == "drogger":
        if "lap" in df:
            df = df[df["lap"] >= 0].reset_index(drop=True)  # Lap = -1 is the time before the first lap
        if "throttle" in df:
            df["throttle"] = df["throttle"].clip(0, 100)
    if "lap" in df:
        return df, laps_by_column(df), None
    # No lap numbers: take the log's first point as the start/finish line.
    origin = (float(df.lat.iloc[0]), float(df.lon.iloc[0]))
    return df, laps_by_gate(df, origin), origin


def inspect(csv_text):
    """Quick look at a log (fills the lap pickers): laps, best lap, which channels exist."""
    df, laps, _ = _load(csv_text)
    best = best_lap(laps)
    return json.dumps({
        "rows": int(len(df)),
        "preset": df.attrs.get("preset"),
        "has_rpm": "rpm" in df,
        "has_throttle": "throttle" in df,
        "best_no": best["no"] if best else None,
        "laps": [{"no": l["no"], "time": l["time"], "text": fmt_time(l["time"]), "valid": bool(l["valid"])}
                 for l in laps],
    })


def _pos(s):
    """Distance from the start/finish line; negative = that many metres before the line (end of the lap)."""
    return f"線の手前 {-s:.0f} m" if s < 0 else f"{s:.0f} m"


def _corner_section(ref, cmp, main, cmp_desc):
    """Corner-by-corner lines: slowest speed and where the throttle closed (brake input is not logged)."""
    rows = corner_rows(ref, cmp)
    if not rows:
        return []
    has_off = any(r["off_m"] is not None for r in rows)
    out = ["", f"## コーナー別（周 {main['no']} 基準／比較: {cmp_desc}）",
           "コーナー番号は、速度が下がりきった点に走った順で自動で付けた番号です（公式の番号ではありません）。"
           "距離はスタート/フィニッシュ線からの走行距離(m)で、比較周は全長を合わせて伸縮しています。"]
    if has_off:
        out.append("ブレーキ操作はデータにありません。「アクセルを閉じた位置」＝スロットル開度が10%未満に下がった点で、"
                   "減速の始まりを代用しています（その後のブレーキ強さ・タイミングは分かりません）。"
                   "比較の「差」は 比較−基準 で、閉じた位置の差が＋なら比較周のほうが遅く（コーナーに近づいてから）閉じています。")
        head = "コーナー | 距離 | 最低速 | アクセルを閉じた位置 | 閉じてから最低速まで"
    else:
        out.append("このログにはスロットルの列がないため、アクセルを閉じた位置は分かりません（最低速のみ）。")
        head = "コーナー | 距離 | 最低速"
    if cmp is not None:
        head += " | 比較の最低速(差) | " + ("比較の閉じた位置(差) | 比較の閉じてから最低速まで" if has_off else "")
    out.append(head.rstrip(" |"))
    for r in rows:
        cells = [f"{r['n']}", f"{r['s']:.0f} m", f"{r['vmin']:.0f} km/h"]
        if has_off:
            cells += [_pos(r["off_s"]) if r["off_s"] is not None else "-",
                      f"{r['off_m']:.0f} m" if r["off_m"] is not None else "-"]
        if cmp is not None:
            if "cmp_vmin" in r:
                cells.append(f"{r['cmp_vmin']:.0f} km/h ({r['cmp_vmin'] - r['vmin']:+.0f})")
                if has_off:
                    if r.get("cmp_off_s") is not None and r["off_s"] is not None:
                        d = r["cmp_off_s"] - r["off_s"]
                        cells += [f"{_pos(r['cmp_off_s'])} ({d:+.0f} m)", f"{r['cmp_off_m']:.0f} m"]
                    else:
                        cells += ["-", "-"]
            else:
                cells += ["-"] * (3 if has_off else 1)
        out.append(" | ".join(cells))
    tops = sector_top_speeds(ref, find_corners(ref))
    if tops:
        out.append("")
        n = len(rows)
        names = [f"コーナー{k}→{k + 1}" for k in range(1, len(tops))] + [f"コーナー{n}→1（線をまたぐ）"]
        out.append("セクター最高速（コーナーとコーナーの間）: " +
                   ", ".join(f"{nm} {v:.0f} km/h（{ref['s'][i]:.0f} m 付近）" for nm, (i, v) in zip(names, tops)))
    return out


def summary_text(df, laps, vehicle, rider, main, cmp_desc, ref=None, cmp=None):
    """The same shape every time, meant to be pasted into a chat with an AI coach."""
    best = best_lap(laps)
    ay = lateral_g(df.lat.values, df.lon.values, df.t.values)
    ax = long_g(df.speed.values, df.t.values)
    kappa = resolve_kappa(vehicle, rider)
    who = f"ライダー設定 {rider.get('name')}" if rider and rider.get("lean_kappa") is not None else "車種の初期値"
    out = ["# 走行データ要約 (ride-coach)", ""]
    out.append(f"車種: {vehicle.get('name', '-')}")
    out.append(f"κ(バンク時の回転上昇係数): {kappa:.2f} ({who})")
    valid = [l for l in laps if l.get("valid")]
    out.append(f"周回数(有効/全体): {len(valid)} / {len(laps)}")
    out.append(f"ベストラップ: {fmt_time(best['time'])} (周 {best['no']})" if best else "ベストラップ: -")
    if main is not None:
        out.append(f"解析した周: 周 {main['no']} ({fmt_time(main['time'])})")
    out.append(f"比較先: {cmp_desc}")
    out.append(f"最高速: {df.speed.max():.1f} km/h")
    out.append(f"最大横G: {np.abs(ay).max():.2f} G (GPS推定、実際より小さめ)")
    out.append(f"最大減速G: {-ax.min():.2f} G (GPS推定)")
    if "rpm" in df and df.rpm.notna().any():
        rng = vehicle.get("drivetrain", {}).get("usable_rpm_range")
        out.append(f"最高回転: {df.rpm.max():.0f} rpm")
        moving = df.speed > 30
        if rng:
            r = df.rpm[moving].dropna()
            if len(r):
                out.append(f"使いたい回転の幅 {rng[0]}-{rng[1]} rpm に入っていた割合: "
                           f"{100 * ((r >= rng[0]) & (r <= rng[1])).mean():.0f}% / {rng[1]} rpm 超: {100 * (r > rng[1]).mean():.0f}%")
        if vehicle.get("rpm_per_kmh") and moving.any():
            g = estimate_gear(df.rpm[moving].values, df.speed[moving].values, ay[moving.values], vehicle, rider)
            share = ", ".join(f"{n}速 {100 * (g == n).mean():.0f}%"
                              for n in range(1, len(vehicle["rpm_per_kmh"]) + 1) if (g == n).any())
            out.append(f"推定ギアの時間割合(30km/h超): {share}")
    out.append("")
    out.append("## 周回表")
    out.append("周 | タイム | ベスト差 | 最高速 | 最低速 | 有効")
    for l in laps[:40]:
        g = df.iloc[l["i0"]:l["i1"] + 1]
        gap = f"+{l['time'] - best['time']:.3f}" if best and l["valid"] else "-"
        out.append(f"{l['no']} | {fmt_time(l['time'])} | {gap} | {g.speed.max():.1f} | {g.speed.min():.1f} | "
                   f"{'○' if l['valid'] else '×(除外)'}")
    if ref is not None and main is not None:
        out += _corner_section(ref, cmp, main, cmp_desc)
    out.append("")
    out.append("上のデータを見て、走りの改善点を3つ、優先度順に教えてください。"
               "ブレーキの位置はデータにないので、アクセルを閉じた位置と最低速から判断し、推測の部分はそう書いてください。")
    return "\n".join(out)


def analyze(csv_text, options_json):
    """Run one analysis.

    options: {lang, title, vehicle, rider, main_no, compare: {kind: auto|lap|teacher|none, no},
              teacher: {csv, label}, pdf: bool}
    Returns JSON: {pages: [base64 PNG], pdf: base64 | null, text, main_no}
    """
    o = json.loads(options_json)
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
    cmp_desc = "同じ走行の2番目に速い周"
    if kind == "none":
        kw["no_compare"] = True
        cmp_desc = "なし"
    elif kind == "lap":
        compare_no = int(cmp_opt["no"])
        cmp_desc = f"同じ走行の周 {compare_no}"
    elif kind == "teacher":
        t = o["teacher"]
        tdf, tlaps, _ = _load(t["csv"])
        tbest = best_lap(tlaps)
        if tbest is None:
            raise ValueError("教師データから有効な周を取り出せませんでした")
        kw["teacher"] = {"df": tdf, "lap": tbest, "label": t.get("label", "")}
        cmp_desc = f"教師データ {t.get('label', '')} のベスト {fmt_time(tbest['time'])}"
    title = o.get("title") or ("走行レポート" if lang == "ja" else "Ride report")
    fmt = o.get("image_format", "png")
    if fmt not in ("png", "svg"):
        raise ValueError(f"image_format: {fmt}")
    pages = render_pngs(df, laps, title, lang, compare_no, origin, fmt=fmt, **kw)
    pdf_b64 = None
    if o.get("pdf"):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "r.pdf"
            build_report(df, laps, p, title, lang, compare_no, origin, **kw)
            pdf_b64 = base64.b64encode(p.read_bytes()).decode()
    ref = cmp = None
    if main is not None:
        _, ref, _, cmp, _ = pick_channels(TEXT[lang], df, laps, compare_no, origin, **kw)
    return json.dumps({
        "pages": [base64.b64encode(b).decode() for b in pages],
        "image_format": fmt,
        "pdf": pdf_b64,
        "text": summary_text(df, laps, vehicle, rider, main, cmp_desc, ref, cmp),
        "main_no": main["no"] if main else None,
    })
