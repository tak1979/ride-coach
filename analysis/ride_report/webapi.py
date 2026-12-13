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
from .report import build_report, render_pngs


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


def summary_text(df, laps, vehicle, rider, main, cmp_desc):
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
    out.append("")
    out.append("上のデータを見て、走りの改善点を3つ、優先度順に教えてください。")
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
    return json.dumps({
        "pages": [base64.b64encode(b).decode() for b in pages],
        "image_format": fmt,
        "pdf": pdf_b64,
        "text": summary_text(df, laps, vehicle, rider, main, cmp_desc),
        "main_no": main["no"] if main else None,
    })
