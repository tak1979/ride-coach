"""Build the PDF report (matplotlib only, no browser needed).

The look follows the Drogger ride-analysis reports (A4 landscape): a dark numbered header with a
one-line takeaway in red, frameless legends, the course as a light grey band with numbered corner
boxes, and dotted corner lines on the distance graphs. Riders/laps are told apart by colour only.
"""
import io

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
from matplotlib.backends.backend_pdf import PdfPages  # noqa: E402
from matplotlib.collections import LineCollection  # noqa: E402
from matplotlib.lines import Line2D  # noqa: E402
from matplotlib.patches import Rectangle  # noqa: E402

from .geo import lateral_g, long_g, samples_for, smooth, to_xy  # noqa: E402
from .laps import best_lap, compare_lap, fmt_time  # noqa: E402

A4_LANDSCAPE = (11.69, 8.27)
BEST_COLOR = "#3AB4E6"   # main lap (light blue)
CMP_COLOR = "#1F3A93"    # compared lap / teacher (navy)
RED = "#b30000"          # takeaways and gaps
INK = "#1d1d1f"
MUTE = "#666666"
COURSE = "#d9d9d9"
CARD_BG = "#f6f7f9"
OFF_LEVEL = 10.0         # throttle below this % = "throttle closed"

STYLE = {
    "font.size": 10,
    "axes.spines.top": False,
    "axes.spines.right": False,
    "axes.edgecolor": "#888888",
    "axes.titlesize": 11,
    "axes.grid": True,
    "grid.color": "#e6e6e6",
    "grid.linewidth": 0.6,
    "legend.frameon": False,
    "legend.fontsize": 8.5,
    "xtick.color": "#444444",
    "ytick.color": "#444444",
}

TEXT = {
    "ja": {
        "summary": "走行サマリー", "source": "ログ", "laps": "周回数（有効/全体）", "best": "ベストラップ",
        "top": "最高速", "latg": "最大横G", "decel": "最大減速G（エンブレ＋ブレーキ）", "lap": "周", "time": "ラップタイム",
        "diff": "ベストとの差", "vmax": "最高速 km/h", "vmin": "最低速 km/h",
        "note_invalid": "灰色の周（＊）は遅い周（アウトラップ・ピット等）で、比較に使っていません",
        "meta": "{n}周を記録（有効 {v} 周）／位置・速度は GPS、G は GPS から計算した推定値",
        "more": "ほか {n} 周は省略",
        "map": "走行ライン", "map_take": "最高速 {vmax:.0f} km/h ／ 最低速 {vmin:.0f} km/h",
        "speed_kmh": "速度 [km/h]",
        "map_note": "位置は始点からの相対距離（緯度経度は載せていません）。□の数字＝速度が下がりきった点（コーナー）に"
                    "走った順で自動で付けた番号で、公式のコーナー番号ではありません",
        "start": "スタート/フィニッシュ", "scale": "100 m",
        "top_callout": "吹き出し＝セクター（コーナーとコーナーの間）の最高速",
        "corner_tbl": "コーナーの最低速度", "corner": "コーナー", "cmp_short": "比較",
        "speed_title": "速度の比較（距離ごと）", "dist": "スタートからの距離 [m]（比較周は全長を合わせて伸縮）",
        "delta": "タイム差 [秒]", "delta_leg": "（＋＝比較周が遅い）", "throttle": "スロットル開度 [%]",
        "off": "アクセルを閉じた位置（開度 {lvl:.0f}% 未満）",
        "take_gap": "比較周との差 {d:+.2f} 秒", "take_nocmp": "比較する周がありません",
        "speed_note": "タイム差は周の全長を 1 として同じ割合の地点で比べた値。GPS 速度は約 0.3 秒遅れます。"
                      "ブレーキ操作はデータにないため、減速の始まりは「アクセルを閉じた位置」で示します",
        "gg": "G-G ダイアグラム", "gg_title": "G-G ダイアグラムとラップタイム",
        "lat_axis": "横G [G]（＋左 / −右）", "long_axis": "前後G [G]（＋加速 / −減速＝エンブレ＋ブレーキ）",
        "laptimes": "ラップタイムの推移", "valid": "有効な周", "invalid": "遅い周（除外）", "sec": "ラップタイム [秒]",
        "best_mark": "ベスト", "hidden": "遅い周 {n} 周（{nos}）は除外して表示していません",
        "gap_lbl": "+{d:.2f}", "valid_gap": "有効な周（数字＝ベストとの差 [秒]）", "gg_take": "最大横G {lat:.2f} G ／ 最大減速G {dec:.2f} G",
        "nolaps": "周回を分けられませんでした。--gate でスタート/フィニッシュ地点を指定してください。ログ全体を1本として描きます。",
        "nolaps_title": "周回を分けられませんでした",
        "tg_title": "アクセル開度と横G（距離ごと）", "tg_take": "開け始めの横G＝ピークの {p:.0f}%（中央値）",
        "abs_lat": "横Gの大きさ [G]", "on_mark": "開け始めた位置（10%以上が0.5秒続く）",
        "peak_mark": "横Gのピーク", "lean_mark": "倒し込み開始（推定）",
        "tg_note": "横G は GPS から計算した推定値（約 0.5 秒の平滑化で数 m 遅れ、ピークは実際より小さめ）。倒し込み開始＝横G がピークの {p}% を"
                   "超え始めた点（推定）。開け始めの横G がピークに近いほど、バイクを寝かせたまま（横G を保ったまま）アクセルを開けています",
        "cz_title": "コーナーごとの横Gとアクセル", "cz_take": "横Gを保ったまま開けられているか",
        "cz_panel": "コーナー {n}（最低速 {v:.0f} km/h）", "cz_x": "最低速の点からの距離 [m]",
        "cz_off_peak": "閉じてから横Gピークまで {d:.0f} m", "cz_open": "開け始めの横G＝ピークの {p:.0f}%",
        "cz_fill": "塗り＝アクセル開度（右の軸）",
        "whole": "ログ全体", "teacher": "教師",
        "g_note": "G は GPS の位置と速度から計算した推定値です（約 0.5 秒の平滑化のため、実際より小さめに出ます）",
    },
    "en": {
        "summary": "Ride summary", "source": "Log", "laps": "Laps (valid/total)", "best": "Best lap",
        "top": "Top speed", "latg": "Max lateral G", "decel": "Max decel G (engine brake + brakes)", "lap": "Lap",
        "time": "Lap time", "diff": "Gap to best", "vmax": "Max km/h", "vmin": "Min km/h",
        "note_invalid": "Grey laps (*) are slow laps (out-lap, pit, ...) and are not used for comparisons",
        "meta": "{n} laps recorded ({v} valid) / position and speed from GPS, G estimated from GPS",
        "more": "{n} more laps not shown",
        "map": "Riding line", "map_take": "Top {vmax:.0f} km/h / slowest {vmin:.0f} km/h",
        "speed_kmh": "Speed [km/h]",
        "map_note": "Positions are metres from the start point (no latitude/longitude shown). Boxed numbers mark where "
                    "the speed bottoms out (corners), numbered in riding order - not official corner numbers",
        "start": "Start/Finish", "scale": "100 m",
        "top_callout": "Callout = top speed of each sector (between corners)",
        "corner_tbl": "Corner minimum speed", "corner": "Corner", "cmp_short": "Compared",
        "speed_title": "Speed comparison by distance", "dist": "Distance from start [m] (compared lap scaled to the same length)",
        "delta": "Time gap [s]", "delta_leg": "(+ = compared lap slower)", "throttle": "Throttle [%]",
        "off": "Throttle closed (below {lvl:.0f}%)",
        "take_gap": "Gap to compared lap {d:+.2f} s", "take_nocmp": "No lap to compare",
        "speed_note": "The gap compares points at the same fraction of the lap length. GPS speed lags by about 0.3 s. "
                      "Brake input is not logged, so the start of slowing is shown as the point where the throttle closes",
        "gg": "G-G diagram", "gg_title": "G-G diagram and lap times",
        "lat_axis": "Lateral G (+left / -right)", "long_axis": "Longitudinal G (+accel / -decel = engine brake + brakes)",
        "laptimes": "Lap times", "valid": "Valid", "invalid": "Slow (excluded)", "sec": "Lap time [s]",
        "best_mark": "Best", "hidden": "{n} slow lap(s) ({nos}) excluded and not shown",
        "gap_lbl": "+{d:.2f}", "valid_gap": "Valid laps (number = gap to best [s])", "gg_take": "Max lateral {lat:.2f} G / max decel {dec:.2f} G",
        "nolaps": "Could not split into laps. Give the start/finish point with --gate. The whole log is drawn as one run.",
        "nolaps_title": "Could not split into laps",
        "tg_title": "Throttle and lateral G by distance", "tg_take": "Lateral G at throttle-open = {p:.0f}% of peak (median)",
        "abs_lat": "Lateral G (size) [G]", "on_mark": "Throttle opens (>=10% for 0.5 s)",
        "peak_mark": "Lateral G peak", "lean_mark": "Lean-in start (estimate)",
        "tg_note": "Lateral G is estimated from GPS (about 0.5 s smoothing: a few metres late, peaks read low). Lean-in start = where lateral G "
                   "passes {p}% of the corner's peak (estimate). The closer the lateral G at throttle-open is to the peak, the more the "
                   "rider opens the throttle while still leaned over",
        "cz_title": "Lateral G and throttle per corner", "cz_take": "Opening the throttle while keeping the lateral G?",
        "cz_panel": "Corner {n} (min {v:.0f} km/h)", "cz_x": "Distance from the slowest point [m]",
        "cz_off_peak": "Close -> G peak {d:.0f} m", "cz_open": "Lateral G at open = {p:.0f}% of peak",
        "cz_fill": "Shaded = throttle (right axis)",
        "whole": "Whole log", "teacher": "Teacher",
        "g_note": "G values are estimated from GPS position and speed (about 0.5 s smoothing, so they read low)",
    },
}


def lap_channels(df, i0, i1, origin):
    """Channels for rows i0..i1 (inclusive): time, distance, speed, G, x/y."""
    g = df.iloc[i0:i1 + 1]
    t = g.t.values - g.t.values[0]
    x, y = to_xy(g.lat.values, g.lon.values, origin)
    s = np.concatenate([[0.0], np.cumsum(np.hypot(np.diff(x), np.diff(y)))])
    ch = {"t": t, "s": s, "x": x, "y": y, "speed": g.speed.values.astype(float),
          "ax": long_g(g.speed.values, g.t.values), "ay": lateral_g(g.lat.values, g.lon.values, g.t.values)}
    if "throttle" in g:
        ch["throttle"] = g.throttle.values.astype(float)
    return ch


def time_delta(ref, cmp, n=1000):
    """Time gap of `cmp` against `ref` at the same fraction of the lap distance."""
    f = np.linspace(0, 1, n)
    t_ref = np.interp(f, ref["s"] / ref["s"][-1], ref["t"])
    t_cmp = np.interp(f, cmp["s"] / cmp["s"][-1], cmp["t"])
    return f * ref["s"][-1], t_cmp - t_ref


def find_corners(ch, min_drop=8.0, window_m=60.0, lookback_m=250.0):
    """Points where the speed bottoms out, in riding order: list of (index, distance, speed).

    A point counts when it is the slowest within +-window_m and the speed fell at least min_drop km/h
    over the lookback_m before it. The speed is smoothed over about 1 s first.
    """
    s = ch["s"]
    if len(s) < 5 or s[-1] <= 0:
        return []
    v = smooth(ch["speed"], samples_for(ch["t"], 1.0))
    lo = np.searchsorted(s, s - window_m)
    hi = np.searchsorted(s, s + window_m, side="right")
    back = np.searchsorted(s, s - lookback_m)
    out = []
    for i in range(len(s)):
        # a dip right at the start/finish line is only the edge of the lap (the speed keeps falling into
        # the next lap's first corner), not a corner
        if s[i] < window_m or s[i] > s[-1] - window_m:
            continue
        if v[i] > v[lo[i]:hi[i]].min():
            continue
        if v[back[i]:i + 1].max() - v[i] < min_drop:
            continue
        if out and s[i] - out[-1][1] < window_m:
            continue
        out.append((i, float(s[i]), float(ch["speed"][max(0, i - 3):i + 4].min())))
    return out


def sector_top_speeds(ch, corners):
    """Fastest point between neighbouring corners: list of (index, speed), in riding order.

    The stretch after the last corner and the one before the first corner are one straight across the
    start/finish line, so they are counted as one sector.
    """
    n = len(ch["speed"])
    if not corners or n < 2:
        return []
    cuts = [c[0] for c in corners]
    segs = [(cuts[k], cuts[k + 1]) for k in range(len(cuts) - 1)]
    wrap = [(cuts[-1], n - 1), (0, cuts[0])]
    out = []
    for a, b in segs:
        if b > a:
            i = a + int(np.argmax(ch["speed"][a:b + 1]))
            out.append((i, float(ch["speed"][i])))
    best = max(((a + int(np.argmax(ch["speed"][a:b + 1])),) for a, b in wrap if b > a),
               key=lambda t: ch["speed"][t[0]], default=None)
    if best is not None:
        out.append((best[0], float(ch["speed"][best[0]])))
    return out


def throttle_off_points(ch, level=OFF_LEVEL):
    """Indices where the throttle falls below `level` % (after being above it)."""
    if "throttle" not in ch:
        return np.array([], dtype=int)
    th = ch["throttle"]
    return np.where((th[1:] < level) & (th[:-1] >= level))[0] + 1


# ---------------------------------------------------------------- page furniture

def _header(fig, no, title, take=None):
    """Numbered dark badge + title + red takeaway, with a heavy rule under them."""
    fig.text(0.035, 0.944, f" {no} ", fontsize=12, color="white", weight="bold", va="center",
             bbox=dict(boxstyle="square,pad=0.25", fc=INK, ec="none"))
    fig.text(0.075, 0.944, title, fontsize=17, weight="bold", color=INK, va="center")
    if take:
        fig.text(0.965, 0.944, take, fontsize=11.5, weight="bold", color=RED, va="center", ha="right")
    fig.add_artist(Line2D([0.035, 0.965], [0.912, 0.912], lw=2.5, color=INK, transform=fig.transFigure))


def _note(fig, text, y=0.025):
    fig.text(0.035, y, text, fontsize=8, color=MUTE, wrap=True)


def _box(ax, x, y, label, fontsize=9, **kw):
    ax.text(x, y, label, ha="center", va="center", fontsize=fontsize, color=INK, zorder=6,
            bbox=dict(boxstyle="square,pad=0.25", fc="white", ec="#555555", lw=0.8), **kw)


def _corner_ticks(ax, corners, top=True):
    for n, (_, s, _) in enumerate(corners, start=1):
        ax.axvline(s, color="#c8c8c8", lw=0.7, ls=":", zorder=0)
        if top:
            ax.text(s, 1.0, str(n), transform=ax.get_xaxis_transform(), ha="center", va="bottom", fontsize=7.5,
                    color=INK, bbox=dict(boxstyle="square,pad=0.15", fc="white", ec="#777777", lw=0.6))


def _card(fig, x, y, w, h, name, value, color, sub=None):
    fig.add_artist(Rectangle((x, y), w, h, transform=fig.transFigure, fc=CARD_BG, ec="none"))
    fig.add_artist(Rectangle((x, y), 0.007, h, transform=fig.transFigure, fc=color, ec="none"))
    fig.text(x + 0.02, y + h * 0.70, name, fontsize=10, color=INK, va="center")
    fig.text(x + 0.02, y + h * 0.32, value, fontsize=20, weight="bold", color=INK, va="center")
    if sub:
        fig.text(x + w - 0.015, y + h * 0.32, sub, fontsize=10, weight="bold", color=RED, va="center", ha="right")


# ---------------------------------------------------------------- pages

def _page_summary(pdf, T, df, laps, best, title):
    fig = plt.figure(figsize=A4_LANDSCAPE)
    fig.text(0.035, 0.935, f"{title}　{T['summary']}", fontsize=20, weight="bold", color=INK, va="center")
    valid = [l for l in laps if l.get("valid")]
    meta = T["meta"].format(n=len(laps), v=len(valid))
    if df.attrs.get("show_source"):  # off by default: file names often contain dates and places
        meta += f"／{T['source']}: {df.attrs.get('source', '')}"
    fig.text(0.035, 0.885, meta, fontsize=9, color=MUTE, va="center")
    fig.add_artist(Line2D([0.035, 0.965], [0.86, 0.86], lw=1.0, color="#bbbbbb", transform=fig.transFigure))

    ay = lateral_g(df.lat.values, df.lon.values, df.t.values)
    ax = long_g(df.speed.values, df.t.values)
    cards = [
        (T["best"] + (f"　{T['lap']} {best['no']}" if best else ""), fmt_time(best["time"]) if best else "-", BEST_COLOR),
        (T["top"], f"{df.speed.max():.1f} km/h", INK),
        (T["latg"], f"{np.abs(ay).max():.2f} G", INK),
        (T["decel"], f"{-ax.min():.2f} G", INK),
        (T["laps"], f"{len(valid)} / {len(laps)}", INK),
    ]
    h, gap, y = 0.115, 0.025, 0.72
    for name, value, color in cards:
        _card(fig, 0.035, y, 0.36, h, name, value, color)
        y -= h + gap
    _note(fig, T["g_note"], y=0.03)

    if laps:
        x0, x1 = 0.44, 0.965
        cols = [(T["lap"], 0.0, "left"), (T["time"], 0.16, "left"), (T["diff"], 0.38, "left"),
                (T["vmax"], 0.70, "right"), (T["vmin"], 0.92, "right")]
        max_rows = 26
        shown = laps[:max_rows]
        top, bottom = 0.825, 0.10
        rh = min(0.038, (top - bottom) / (len(shown) + 1))

        def cx(f):
            return x0 + f * (x1 - x0)

        for label, f, ha in cols:
            fig.text(cx(f), top, label, fontsize=8.5, color=MUTE, ha=ha, va="center")
        fig.add_artist(Line2D([x0, x1], [top - rh / 2] * 2, lw=0.8, color="#dddddd", transform=fig.transFigure))
        for r, l in enumerate(shown, start=1):
            y = top - r * rh
            g = df.iloc[l["i0"]:l["i1"] + 1]
            is_best = best is not None and l["no"] == best["no"]
            color = INK if l["valid"] else "#a0a0a0"
            if is_best:
                fig.add_artist(Rectangle((x0, y - rh / 2), x1 - x0, rh, transform=fig.transFigure,
                                         fc="#e8f6fc", ec="none"))
            gap_s = f"+{l['time'] - best['time']:.3f}" if best and l["valid"] and not is_best else ("—" if is_best else "-")
            vals = [f"{l['no']}" + ("" if l["valid"] else " *"), fmt_time(l["time"]), gap_s,
                    f"{g.speed.max():.1f}", f"{g.speed.min():.1f}"]
            for (label, f, ha), val in zip(cols, vals):
                bold = is_best and f in (0.16,)
                fig.text(cx(f), y, val, fontsize=9.5, color=color, ha=ha, va="center", weight="bold" if bold else "normal")
            if is_best:
                fig.text(cx(0.055), y, "●", fontsize=8, color=BEST_COLOR, ha="left", va="center")
            fig.add_artist(Line2D([x0, x1], [y - rh / 2] * 2, lw=0.6, color="#e2e2e2", transform=fig.transFigure))
        if len(laps) > max_rows:
            fig.text(x0, top - (len(shown) + 1) * rh, T["more"].format(n=len(laps) - max_rows), fontsize=8.5, color=MUTE)
        fig.text(x0, 0.06, T["note_invalid"], fontsize=8, color=MUTE)
    pdf.savefig(fig)
    plt.close(fig)


def _corner_label_points(ch, idx, offset):
    """Label positions for the points `idx`, pushed out from the course, away from its centre."""
    cxm, cym = np.mean(ch["x"]), np.mean(ch["y"])
    pts = []
    for i in idx:
        j0, j1 = max(0, i - 3), min(len(ch["x"]) - 1, i + 3)
        tx, ty = ch["x"][j1] - ch["x"][j0], ch["y"][j1] - ch["y"][j0]
        nrm = np.hypot(tx, ty) or 1.0
        nx, ny = -ty / nrm, tx / nrm
        px, py = ch["x"][i], ch["y"][i]
        if (px - cxm) * nx + (py - cym) * ny < 0:
            nx, ny = -nx, -ny
        pts.append((px + nx * offset, py + ny * offset))
    return pts


def _draw_course(ax, ch, corners, lw_base=12):
    ax.plot(ch["x"], ch["y"], color=COURSE, lw=lw_base, solid_capstyle="round", zorder=1)
    ext = max(np.ptp(ch["x"]), np.ptp(ch["y"]), 1.0)
    for n, ((i, _, _), (px, py)) in enumerate(zip(corners, _corner_label_points(ch, [c[0] for c in corners], ext * 0.055)), start=1):
        ax.plot([ch["x"][i], px], [ch["y"][i], py], color="#888888", lw=0.6, zorder=4)
        _box(ax, px, py, str(n))
    # start/finish: a bar across the track and an arrow in the riding direction
    j = min(len(ch["x"]) - 1, 5)
    tx, ty = ch["x"][j] - ch["x"][0], ch["y"][j] - ch["y"][0]
    nrm = np.hypot(tx, ty) or 1.0
    tx, ty = tx / nrm, ty / nrm
    x0, y0 = ch["x"][0], ch["y"][0]
    bar = ext * 0.025
    ax.plot([x0 - ty * bar, x0 + ty * bar], [y0 + tx * bar, y0 - tx * bar], color="black", lw=2.2, zorder=5)
    ax.annotate("", xy=(x0 + tx * ext * 0.07 + ty * bar * 1.6, y0 + ty * ext * 0.07 - tx * bar * 1.6),
                xytext=(x0 + ty * bar * 1.6, y0 - tx * bar * 1.6),
                arrowprops=dict(arrowstyle="->", lw=1.3, color="black"), zorder=5)
    return ext


def _page_map(pdf, T, ch, label, cmp=None, cmp_label=None, corners=None, no=1):
    corners = find_corners(ch) if corners is None else corners
    fig = plt.figure(figsize=A4_LANDSCAPE)
    _header(fig, no, f"{T['map']} — {label}",
            T["map_take"].format(vmax=np.nanmax(ch["speed"]), vmin=np.nanmin(ch["speed"])))
    ax = fig.add_axes([0.035, 0.13, 0.62, 0.76])
    ext = _draw_course(ax, ch, corners)
    pts = np.column_stack([ch["x"], ch["y"]]).reshape(-1, 1, 2)
    seg = np.concatenate([pts[:-1], pts[1:]], axis=1)
    lc = LineCollection(seg, cmap="turbo", linewidth=4, zorder=2, capstyle="round")
    lc.set_array(ch["speed"][:-1])
    ax.add_collection(lc)
    ax.set_aspect("equal")
    ax.autoscale()
    ax.margins(0.10)
    ax.axis("off")
    # callouts: fastest point of each sector (between neighbouring corners)
    tops = sector_top_speeds(ch, corners)
    for (i, v), (px, py) in zip(tops, _corner_label_points(ch, [t[0] for t in tops], ext * 0.10)):
        ax.plot([ch["x"][i], px], [ch["y"][i], py], color="#999999", lw=0.6, zorder=4)
        ax.plot(ch["x"][i], ch["y"][i], "o", ms=3.5, color=INK, zorder=5)
        ax.text(px, py, f"{v:.0f} km/h", ha="center", va="center", fontsize=8.5, weight="bold", color=INK, zorder=7,
                bbox=dict(boxstyle="round,pad=0.3", fc="white", ec="#999999", lw=0.6))
    ax.plot([], [], color="black", lw=2.2, label=T["start"])
    if tops:
        ax.plot([], [], "o", ms=3.5, color=INK, label=T["top_callout"])
    ax.legend(loc="lower right", fontsize=8.5)
    # 100 m scale bar under the course
    xl, yl = ax.get_xlim(), ax.get_ylim()
    sx, sy = xl[0] + (xl[1] - xl[0]) * 0.02, yl[0] + (yl[1] - yl[0]) * 0.02
    ax.plot([sx, sx + 100], [sy, sy], color=INK, lw=2)
    ax.text(sx + 50, sy + ext * 0.012, T["scale"], ha="center", va="bottom", fontsize=8, color=INK)
    ax.apply_aspect()
    pos = ax.get_position()  # colourbar right under the drawn course
    cax = fig.add_axes([pos.x0 + pos.width * 0.2, max(0.07, pos.y0 - 0.035), pos.width * 0.6, 0.018])
    cb = fig.colorbar(lc, cax=cax, orientation="horizontal")
    cb.set_label(T["speed_kmh"], fontsize=8.5)
    cb.outline.set_visible(False)

    if corners:
        tx0, tx1, top = 0.69, 0.965, 0.86
        fig.text(tx0, top, T["corner_tbl"], fontsize=11.5, weight="bold", color=INK, va="center")
        fig.add_artist(Rectangle((tx0 - 0.008, top - 0.022), 0.005, 0.044, transform=fig.transFigure, fc=INK, ec="none"))
        cmp_v = None
        if cmp is not None:
            scale = ch["s"][-1] / cmp["s"][-1]
            cs = cmp["s"] * scale
            cmp_v = [float(cmp["speed"][(cs > s - 40) & (cs < s + 40)].min()) if np.any((cs > s - 40) & (cs < s + 40))
                     else np.nan for _, s, _ in corners]
        heads = [(T["corner"], tx0, "left"), (label.split(" (")[0], tx0 + 0.13, "right")]
        if cmp_v is not None:
            heads.append((T["cmp_short"], tx0 + 0.22, "right"))
        rh = min(0.034, 0.70 / (len(corners) + 1))
        y = top - 0.05
        for h, x, ha in heads:
            fig.text(x, y, h, fontsize=8.5, color=MUTE, ha=ha, va="center")
        fig.add_artist(Line2D([tx0, tx1], [y - rh / 2] * 2, lw=0.8, color="#dddddd", transform=fig.transFigure))
        for n, (_, _, v) in enumerate(corners, start=1):
            y -= rh
            fig.text(tx0 + 0.012, y, str(n), fontsize=8.5, ha="center", va="center", color=INK,
                     bbox=dict(boxstyle="square,pad=0.2", fc="white", ec="#555555", lw=0.7))
            fig.text(tx0 + 0.13, y, f"{v:.0f} km/h", fontsize=9.5, ha="right", va="center", color=INK)
            if cmp_v is not None and np.isfinite(cmp_v[n - 1]):
                d = cmp_v[n - 1] - v
                fig.text(tx0 + 0.22, y, f"{cmp_v[n - 1]:.0f}", fontsize=9.5, ha="right", va="center", color=INK)
                fig.text(tx0 + 0.235, y, f"({d:+.0f})", fontsize=8.5, ha="left", va="center",
                         color=RED if abs(d) >= 3 else MUTE)
            fig.add_artist(Line2D([tx0, tx1], [y - rh / 2] * 2, lw=0.5, color="#e6e6e6", transform=fig.transFigure))
    _note(fig, T["map_note"])
    pdf.savefig(fig)
    plt.close(fig)


def _page_speed(pdf, T, ref, ref_label, cmp=None, cmp_label=None, corners=None, no=2):
    corners = find_corners(ref) if corners is None else corners
    has_thr = "throttle" in ref
    n = 1 + (cmp is not None) + has_thr
    ratios = [3] + [1.4] * (n - 1)
    take = None
    if cmp is not None:
        take = T["take_gap"].format(d=cmp["t"][-1] - ref["t"][-1])
    fig = plt.figure(figsize=A4_LANDSCAPE)
    _header(fig, no, T["speed_title"], take or T["take_nocmp"])
    gs = fig.add_gridspec(n, 1, height_ratios=ratios, left=0.085, right=0.97, top=0.84, bottom=0.12, hspace=0.25)
    axes = [fig.add_subplot(gs[0])]
    for k in range(1, n):
        axes.append(fig.add_subplot(gs[k], sharex=axes[0]))
    scale = ref["s"][-1] / cmp["s"][-1] if cmp is not None else 1.0
    off = throttle_off_points(ref)

    a = axes[0]
    a.plot(ref["s"], ref["speed"], color=BEST_COLOR, lw=1.8, label=ref_label)
    if cmp is not None:
        a.plot(cmp["s"] * scale, cmp["speed"], color=CMP_COLOR, lw=1.4, label=cmp_label)
    for k, (i, s, v) in enumerate(corners, start=1):
        a.text(min(s, ref["s"][-1] * 0.985), v - 4, f"{v:.0f}", ha="center", va="top", fontsize=7.5, color=BEST_COLOR, weight="bold")
    a.set_ylabel(T["speed_kmh"])
    lo = min(np.nanmin(ref["speed"]), np.nanmin(cmp["speed"]) if cmp is not None else np.inf)
    a.set_ylim(lo - 12, a.get_ylim()[1])
    _corner_ticks(a, corners)
    a.legend(loc="lower left", bbox_to_anchor=(0.0, 1.04), ncol=2)
    k = 1
    if cmp is not None:
        s, dt = time_delta(ref, cmp)
        axes[k].plot(s, dt, color=CMP_COLOR, lw=1.4, label=f"{cmp_label} − {ref_label}  {T['delta_leg']}")
        axes[k].fill_between(s, 0, dt, where=dt > 0, color=RED, alpha=0.10, lw=0)
        axes[k].axhline(0, color="#888888", lw=0.8)
        axes[k].set_ylabel(T["delta"], fontsize=9)
        axes[k].legend(loc="upper left")
        _corner_ticks(axes[k], corners, top=False)
        k += 1
    if has_thr:
        t = axes[k]
        t.plot(ref["s"], ref["throttle"], color=BEST_COLOR, lw=1.4, label=ref_label)
        if cmp is not None and "throttle" in cmp:
            t.plot(cmp["s"] * scale, cmp["throttle"], color=CMP_COLOR, lw=1.1, label=cmp_label)
        if len(off):
            t.plot(ref["s"][off], np.full(len(off), 103), "v", color=RED, ms=6, clip_on=False,
                   label=T["off"].format(lvl=OFF_LEVEL))
        t.set_ylabel(T["throttle"], fontsize=9)
        t.set_ylim(-5, 108)
        if len(off):  # colours are in the top legend; here only the marker
            t.legend(handles=t.get_lines()[-1:], loc="lower right", bbox_to_anchor=(1.0, 1.0), fontsize=8)
        _corner_ticks(t, corners, top=False)
    for x in axes[:-1]:
        x.tick_params(labelbottom=False)
    axes[-1].set_xlabel(T["dist"])
    axes[0].set_xlim(0, ref["s"][-1])
    _note(fig, T["speed_note"])
    pdf.savefig(fig)
    plt.close(fig)


def _page_gg_laptimes(pdf, T, ch, laps, no=3):
    fig = plt.figure(figsize=A4_LANDSCAPE)
    _header(fig, no, T["gg_title"],
            T["gg_take"].format(lat=float(np.abs(ch["ay"]).max()), dec=float(-ch["ax"].min())))
    a = fig.add_axes([0.06, 0.20, 0.40, 0.64])
    sc = a.scatter(ch["ay"], ch["ax"], c=ch["speed"], cmap="turbo", s=7, lw=0)
    lim = max(1.0, float(np.ceil(max(np.abs(ch["ay"]).max(), np.abs(ch["ax"]).max()) * 4) / 4))
    for r in np.arange(0.5, lim + 0.01, 0.5):
        a.add_patch(plt.Circle((0, 0), r, fill=False, ls=":", lw=0.7, color="#999999"))
        a.text(r * 0.707, r * 0.707, f"{r:.1f}G", fontsize=7, color="#888888")
    a.set_xlim(-lim, lim)
    a.set_ylim(-lim, lim)
    a.set_aspect("equal")
    a.axhline(0, color="#888888", lw=0.8)
    a.axvline(0, color="#888888", lw=0.8)
    a.set_xlabel(T["lat_axis"])
    a.set_ylabel(T["long_axis"], fontsize=9)
    a.set_title(T["gg"], loc="left", weight="bold")
    cax = fig.add_axes([0.12, 0.09, 0.28, 0.016])
    cb = fig.colorbar(sc, cax=cax, orientation="horizontal")
    cb.set_label(T["speed_kmh"], fontsize=8.5)
    cb.outline.set_visible(False)

    b = fig.add_axes([0.56, 0.18, 0.41, 0.66])
    shown = [l for l in laps if l["valid"]]
    if shown:
        # only the valid laps: slow laps (out-lap, pit) would stretch the scale and hide the gaps that matter
        best = best_lap(laps)
        times = [l["time"] for l in shown]
        x = range(len(shown))
        colors = [CMP_COLOR if l["no"] == best["no"] else BEST_COLOR for l in shown]
        b.bar(x, times, color=colors, width=0.7)
        b.set_xticks(list(x))
        b.set_xticklabels([l["no"] for l in shown], fontsize=8)
        lo, hi = min(times), max(times)
        span = max(hi - lo, 0.5)
        b.set_ylim(lo - span * 0.6, hi + span * 0.35)
        for k, l in enumerate(shown):
            if l["no"] == best["no"]:
                b.text(k, l["time"] + span * 0.04, f"{T['best_mark']}\n{fmt_time(l['time'])}", ha="center",
                       va="bottom", fontsize=8.5, color=RED, weight="bold")
            elif len(shown) <= 30:
                b.text(k, l["time"] + span * 0.03, T["gap_lbl"].format(d=l["time"] - best["time"]), ha="center",
                       va="bottom", fontsize=7.5, color=INK, rotation=90 if len(shown) > 15 else 0)
        b.set_xlabel(T["lap"])
        b.set_ylabel(T["sec"])
        b.set_title(T["laptimes"], loc="left", weight="bold")
        b.legend(handles=[Rectangle((0, 0), 1, 1, color=CMP_COLOR), Rectangle((0, 0), 1, 1, color=BEST_COLOR)],
                 labels=[T["best_mark"], T["valid_gap"]], loc="upper right", ncol=2)
        b.grid(False, axis="x")
        hidden = [l for l in laps if not l["valid"]]
        if hidden:
            nos = ", ".join(str(l["no"]) for l in hidden[:8]) + ("…" if len(hidden) > 8 else "")
            b.text(0.0, -0.13, T["hidden"].format(n=len(hidden), nos=nos), transform=b.transAxes, fontsize=8, color=MUTE)
    else:
        b.axis("off")
    _note(fig, T["g_note"])
    pdf.savefig(fig)
    plt.close(fig)


OPEN_COLOR = "#2E8B57"   # throttle opens again
LEAN_COLOR = "#7A4FA0"   # lean-in start (estimate)


def _abs_g(ch):
    return np.abs(ch["ay"])


def _page_throttle_g(pdf, T, ref, ref_label, cmp, cmp_label, corners, rows, no=3):
    """Whole lap: throttle and |lateral G| on the same distance axis, with the corner landmarks."""
    fig = plt.figure(figsize=A4_LANDSCAPE)
    ratios = [r["open_ratio"] for r in rows if r.get("open_ratio") is not None]
    take = T["tg_take"].format(p=100 * float(np.median(ratios))) if ratios else None
    _header(fig, no, T["tg_title"], take)
    gs = fig.add_gridspec(2, 1, height_ratios=[1, 1.25], left=0.085, right=0.97, top=0.84, bottom=0.12, hspace=0.22)
    th = fig.add_subplot(gs[0])
    g = fig.add_subplot(gs[1], sharex=th)
    scale = ref["s"][-1] / cmp["s"][-1] if cmp is not None else 1.0
    if "throttle" in ref:
        th.plot(ref["s"], ref["throttle"], color=BEST_COLOR, lw=1.5, label=ref_label)
        if cmp is not None and "throttle" in cmp:
            th.plot(cmp["s"] * scale, cmp["throttle"], color=CMP_COLOR, lw=1.1, label=cmp_label)
    g.plot(ref["s"], _abs_g(ref), color=BEST_COLOR, lw=1.5, label=ref_label)
    if cmp is not None:
        g.plot(cmp["s"] * scale, _abs_g(cmp), color=CMP_COLOR, lw=1.1, label=cmp_label)
    marks = []
    off = [r["off_s"] for r in rows if r.get("off_s") is not None and r["off_s"] >= 0]
    on = [r["on_s"] for r in rows if r.get("on_s") is not None]
    if off and "throttle" in ref:
        marks.append(th.plot(off, np.full(len(off), 104), "v", color=RED, ms=6, clip_on=False,
                             label=T["off"].format(lvl=OFF_LEVEL))[0])
    if on and "throttle" in ref:
        marks.append(th.plot(on, np.interp(on, ref["s"], ref["throttle"]), "D", color=OPEN_COLOR, ms=5,
                             label=T["on_mark"])[0])
    pk = [(r["peak_s"], r["peak_g"]) for r in rows if "peak_s" in r]
    if pk:
        g.plot(*zip(*pk), "o", color=RED, ms=5, zorder=5, label=T["peak_mark"])
    ln = [r["lean_s"] for r in rows if "lean_s" in r]
    if ln:
        g.plot(ln, np.interp(ln, ref["s"], _abs_g(ref)), "|", color=LEAN_COLOR, ms=14, mew=2, zorder=5,
               label=T["lean_mark"])
    th.set_ylabel(T["throttle"], fontsize=9)
    th.set_ylim(-5, 108)
    g.set_ylabel(T["abs_lat"], fontsize=9)
    g.set_ylim(0, max(0.5, float(_abs_g(ref).max()) * 1.15))
    _corner_ticks(th, corners)
    _corner_ticks(g, corners, top=False)
    laps_leg = th.legend(handles=g.get_lines()[:2 if cmp is not None else 1], loc="lower left",
                         bbox_to_anchor=(0.0, 1.06), ncol=2)
    if marks:
        th.add_artist(laps_leg)
        th.legend(handles=marks, loc="lower right", bbox_to_anchor=(1.0, 1.06), ncol=2, fontsize=8)
    g.legend(handles=[h for h in g.get_lines() if h.get_label() in (T["peak_mark"], T["lean_mark"])],
             loc="upper right", ncol=2, fontsize=8)
    th.tick_params(labelbottom=False)
    g.set_xlabel(T["dist"])
    th.set_xlim(0, ref["s"][-1])
    _note(fig, T["tg_note"].format(p=int(LEAN_SHARE * 100)))
    pdf.savefig(fig)
    plt.close(fig)


def _page_corners(pdf, T, ref, ref_label, cmp, cmp_label, rows, no=4, back=150.0, ahead=110.0):
    """One small panel per corner: |lateral G| (line) and throttle (shaded), distance from the slowest point."""
    rows = rows[:8]
    if not rows:
        return
    fig = plt.figure(figsize=A4_LANDSCAPE)
    _header(fig, no, T["cz_title"], T["cz_take"])
    ncol = min(4, len(rows))
    nrow = int(np.ceil(len(rows) / ncol))
    gs = fig.add_gridspec(nrow, ncol, left=0.06, right=0.94, top=0.76 if nrow == 1 else 0.78, bottom=0.13,
                          wspace=0.35, hspace=0.75)
    scale = ref["s"][-1] / cmp["s"][-1] if cmp is not None else 1.0
    gmax = max(0.5, float(_abs_g(ref).max()) * 1.15)
    laps = [(ref, ref["s"], BEST_COLOR, ref_label)]
    if cmp is not None:
        laps.append((cmp, cmp["s"] * scale, CMP_COLOR, cmp_label))
    for k, r in enumerate(rows):
        ax = fig.add_subplot(gs[k // ncol, k % ncol])
        tx = ax.twinx()
        for ch, s, col, _ in laps:
            x = s - r["s"]
            m = (x >= -back) & (x <= ahead)
            ax.plot(x[m], _abs_g(ch)[m], color=col, lw=1.4, zorder=3)
            if "throttle" in ch:
                if ch is ref:
                    tx.fill_between(x[m], 0, ch["throttle"][m], color=col, alpha=0.12, lw=0)
                tx.plot(x[m], ch["throttle"][m], color=col, lw=0.7, alpha=0.7)
        if r.get("off_s") is not None and -back <= r["off_s"] - r["s"] <= ahead:
            tx.plot(r["off_s"] - r["s"], 103, "v", color=RED, ms=5)
        if r.get("lean_s") is not None:
            ax.axvline(r["lean_s"] - r["s"], color=LEAN_COLOR, lw=1.0, ls="--")
        if r.get("peak_s") is not None:
            ax.plot(r["peak_s"] - r["s"], r["peak_g"], "o", color=RED, ms=4.5, zorder=5)
        if r.get("on_s") is not None:
            tx.plot(r["on_s"] - r["s"], np.interp(r["on_s"], ref["s"], ref["throttle"]), "D", color=OPEN_COLOR,
                    ms=4.5, zorder=6)
        ax.axvline(0, color="#999999", lw=0.7, ls=":")
        ax.set_xlim(-back, ahead)
        ax.set_ylim(0, gmax)
        tx.set_ylim(0, 108)
        tx.grid(False)
        tx.spines["right"].set_visible(True)
        ax.annotate(T["cz_panel"].format(n=r["n"], v=r["vmin"]), (0, 1), xycoords="axes fraction", xytext=(0, 24),
                    textcoords="offset points", fontsize=9.5, weight="bold", color=INK, va="bottom")
        info = []
        if r.get("off_s") is not None and r.get("peak_s") is not None:
            info.append(T["cz_off_peak"].format(d=r["peak_s"] - r["off_s"]))
        if r.get("open_ratio") is not None:
            info.append(T["cz_open"].format(p=100 * r["open_ratio"]))
        if info:
            ax.annotate("\n".join(info), (0, 1), xycoords="axes fraction", xytext=(0, 3), textcoords="offset points",
                        fontsize=7.5, va="bottom", color=MUTE)
        ax.tick_params(labelsize=7.5)
        tx.tick_params(labelsize=7.5)
        if k % ncol == 0:
            ax.set_ylabel(T["abs_lat"], fontsize=8)
        if k % ncol == ncol - 1 or k == len(rows) - 1:
            tx.set_ylabel(T["throttle"], fontsize=8)
        if k // ncol == nrow - 1:
            ax.set_xlabel(T["cz_x"], fontsize=8)
    handles = [Line2D([0], [0], color=c, lw=1.6) for _, _, c, _ in laps]
    labels = [lb for _, _, _, lb in laps]
    handles += [Rectangle((0, 0), 1, 1, color=BEST_COLOR, alpha=0.2),
                Line2D([0], [0], marker="v", color=RED, lw=0, ms=6),
                Line2D([0], [0], color=LEAN_COLOR, lw=1.0, ls="--"),
                Line2D([0], [0], marker="o", color=RED, lw=0, ms=5),
                Line2D([0], [0], marker="D", color=OPEN_COLOR, lw=0, ms=5)]
    labels += [T["cz_fill"], T["off"].format(lvl=OFF_LEVEL), T["lean_mark"], T["peak_mark"], T["on_mark"]]
    fig.legend(handles, labels, loc="upper center", bbox_to_anchor=(0.5, 0.895), ncol=4, fontsize=8, frameon=False)
    _note(fig, T["tg_note"].format(p=int(LEAN_SHARE * 100)))
    pdf.savefig(fig)
    plt.close(fig)


class PngSink:
    """Stands in for PdfPages: keeps every page as image bytes (used by the browser version).

    fmt "svg" draws without matplotlib's Agg rasteriser (on iPhone the PNG pages lost their lines and text).
    """

    def __init__(self, dpi=110, fmt="png"):
        self.dpi = dpi
        self.fmt = fmt
        self.pages = []

    def savefig(self, fig):
        buf = io.BytesIO()
        # SVG: write text as <text> for the browser to draw with its own fonts. Turning glyphs into
        # paths left every label empty on iPhone (Pyodide), while lines and the PDF were fine.
        with matplotlib.rc_context({"svg.fonttype": "none"}):
            fig.savefig(buf, format=self.fmt, dpi=self.dpi)
        self.pages.append(buf.getvalue())


def pick_channels(T, df, laps, compare_no, origin, main_no=None, teacher=None, no_compare=False):
    """Main lap and its comparison lap as channels: (main, ref, ref_label, cmp, cmp_label).

    main_no    : lap number to treat as the main lap (default: the best lap)
    teacher    : dict(df=, lap=, label=) -> compare the main lap with this lap of another log
    no_compare : no comparison lap
    """
    main = best_lap(laps)
    if main_no is not None:
        main = next((l for l in laps if l["no"] == main_no), None)
        if main is None:
            raise ValueError(f"main lap {main_no}: no such lap (laps: {', '.join(str(l['no']) for l in laps)})")
    o = origin if origin is not None else (df.lat.values[main["i0"]], df.lon.values[main["i0"]])
    ref = lap_channels(df, main["i0"], main["i1"], o)
    ref_label = f"{T['lap']} {main['no']} ({fmt_time(main['time'])})"
    cmp = cmp_label = None
    if teacher is not None:
        tl = teacher["lap"]
        cmp = lap_channels(teacher["df"], tl["i0"], tl["i1"], o)
        cmp_label = f"{T['teacher']} {teacher['label']} ({fmt_time(tl['time'])})"
    elif not no_compare:
        cmp_lap = compare_lap(laps, main, compare_no)
        if cmp_lap is not None:
            cmp = lap_channels(df, cmp_lap["i0"], cmp_lap["i1"], o)
            cmp_label = f"{T['lap']} {cmp_lap['no']} ({fmt_time(cmp_lap['time'])})"
    return main, ref, ref_label, cmp, cmp_label


def _throttle_off_before(ch, i, lookback_m=400.0):
    """Distance of the last throttle-closed point before sample i (within lookback_m), or None.

    A corner just after the start/finish line may have its throttle-close at the end of the lap, so that is
    searched too and returned as a negative distance (metres before the line).
    """
    off = throttle_off_points(ch)
    if not len(off):
        return None
    s, total = ch["s"], ch["s"][-1]
    here = off[(off <= i) & (s[i] - s[off] <= lookback_m)]
    if len(here):
        return float(s[here[-1]])
    wrap = off[(s[i] + (total - s[off])) <= lookback_m]
    wrap = wrap[wrap > i]
    return float(s[wrap[-1]] - total) if len(wrap) else None


def _throttle_on_after(ch, i, close_s=None, hold_s=0.5, ahead_m=300.0):
    """Distance where the throttle opens again for this corner (>= OFF_LEVEL % and held for hold_s), or None.

    The search starts at the throttle-close point (or the lap start) and ends ahead_m past the slowest
    point i. A short blip while braking (shorter than hold_s) does not count.
    """
    if "throttle" not in ch:
        return None
    s, t, th = ch["s"], ch["t"], ch["throttle"]
    a = int(np.searchsorted(s, close_s)) if close_s is not None and close_s > 0 else 0
    b = int(np.searchsorted(s, s[i] + ahead_m))
    up = th >= OFF_LEVEL
    for j in range(max(a, 1), min(b, len(s))):
        if up[j] and not up[j - 1]:
            k = int(np.searchsorted(t, t[j] + hold_s))
            if k <= len(t) and up[j:k].all():
                return float(s[j])
    return None


def sector_time_gaps(ref, cmp, corners):
    """Time gained/lost by the comparison lap in each stretch between corners: list of (from, to, seconds).

    Stretches are start -> corner 1 -> ... -> last corner -> finish. + = the comparison lap is slower there.
    """
    s, dt = time_delta(ref, cmp)
    cuts = [0.0] + [c[1] for c in corners] + [float(s[-1])]
    at = np.interp(cuts, s, dt)
    names = ["S/F"] + [str(n) for n in range(1, len(corners) + 1)] + ["S/F"]
    return [(names[k], names[k + 1], float(at[k + 1] - at[k])) for k in range(len(cuts) - 1)]


LEAN_SHARE = 0.4   # lean-in starts where |lateral G| rises past this share of the corner's peak


def _corner_g(ch, i, off_s, on_s, back_m=150.0, ahead_m=120.0):
    """Lateral-G landmarks of one corner: dict(lean_s, peak_s, peak_g, open_g, open_ratio).

    peak : the largest |lateral G| from the throttle close (or back_m before the slowest point i) to
           ahead_m after it.
    lean : the start of the lean-in, estimated as the last point before the peak where |lateral G| is
           still below LEAN_SHARE of the peak (GPS lateral G is smoothed over about 0.5 s, so this is late
           by a few metres; treat it as an estimate).
    open : |lateral G| where the throttle opens again, and its share of the peak.
    """
    if ch.get("ay") is None:
        return {}
    s, ay = ch["s"], np.abs(ch["ay"])
    a = int(np.searchsorted(s, off_s if off_s is not None and off_s > 0 else max(0.0, s[i] - back_m)))
    b = int(np.searchsorted(s, s[i] + ahead_m))
    if b - a < 3:
        return {}
    p = a + int(np.argmax(ay[a:b]))
    peak = float(ay[p])
    out = {"peak_s": float(s[p]), "peak_g": peak}
    below = np.flatnonzero(ay[a:p] < LEAN_SHARE * peak)
    if len(below):
        out["lean_s"] = float(s[min(a + int(below[-1]) + 1, p)])
    if on_s is not None and peak > 0:
        g = float(np.interp(on_s, s, ay))
        out["open_g"], out["open_ratio"] = g, g / peak
    return out


def corner_rows(ref, cmp=None, window_m=40.0):
    """One row per corner of the main lap, for the AI text.

    Each row: n, s (distance of the slowest point), vmin, off_m (how far before the slowest point the throttle
    closed, None without a throttle channel), and for the comparison lap the same values (cmp_*) with distances
    scaled to the main lap's length. dvmin = cmp - main; doff_s = comparison closes the throttle this many metres
    later (+) or earlier (-) than the main lap.
    """
    rows = []
    scale = ref["s"][-1] / cmp["s"][-1] if cmp is not None else 1.0
    for n, (i, s, v) in enumerate(find_corners(ref), start=1):
        off = _throttle_off_before(ref, i)
        on = _throttle_on_after(ref, i, off)
        row = {"n": n, "i": i, "s": s, "vmin": v, "off_s": off,
               "off_m": float(s - off) if off is not None else None,
               "on_s": on, "on_m": float(on - s) if on is not None else None}
        row.update(_corner_g(ref, i, off, on))
        if cmp is not None:
            cs = cmp["s"] * scale
            m = (cs > s - window_m) & (cs < s + window_m)
            if m.any():
                k = int(np.flatnonzero(m)[int(np.argmin(cmp["speed"][m]))])
                row["cmp_vmin"] = float(cmp["speed"][k])
                cch = {**cmp, "s": cs}
                off_k = _throttle_off_before(cch, k)
                row["cmp_off_s"] = off_k
                row["cmp_off_m"] = float(cs[k] - off_k) if off_k is not None else None
                on_k = _throttle_on_after(cch, k, off_k)
                row["cmp_on_s"] = on_k
                row.update({f"cmp_{key}": val for key, val in _corner_g(cch, k, off_k, on_k).items()})
        rows.append(row)
    return rows


def _build(pdf, df, laps, title, lang, compare_no, origin, main_no=None, teacher=None, no_compare=False):
    with matplotlib.rc_context(STYLE):
        _build_pages(pdf, df, laps, title, lang, compare_no, origin, main_no, teacher, no_compare)


def _build_pages(pdf, df, laps, title, lang, compare_no, origin, main_no=None, teacher=None, no_compare=False):
    """Write the pages to `pdf` (PdfPages or PngSink).

    main_no    : lap number to treat as the main lap (default: the best lap)
    teacher    : dict(df=, lap=, label=) -> compare the main lap with this lap of another log
    no_compare : draw no comparison lap
    """
    T = TEXT[lang]
    best = best_lap(laps)
    _page_summary(pdf, T, df, laps, best, title)
    if best is None:
        ch = lap_channels(df, 0, len(df) - 1, origin)
        fig = plt.figure(figsize=A4_LANDSCAPE)
        _header(fig, "!", T["nolaps_title"])
        fig.text(0.05, 0.6, T["nolaps"], fontsize=12, wrap=True)
        pdf.savefig(fig)
        plt.close(fig)
        _page_map(pdf, T, ch, T["whole"])
        _page_speed(pdf, T, ch, T["whole"])
        _page_gg_laptimes(pdf, T, ch, [])
        return
    _, ref, ref_label, cmp, cmp_label = pick_channels(T, df, laps, compare_no, origin, main_no, teacher, no_compare)
    corners = find_corners(ref)
    rows = corner_rows(ref, cmp)
    _page_map(pdf, T, ref, ref_label, cmp, cmp_label, corners)
    _page_speed(pdf, T, ref, ref_label, cmp, cmp_label, corners)
    _page_throttle_g(pdf, T, ref, ref_label, cmp, cmp_label, corners, rows)
    _page_corners(pdf, T, ref, ref_label, cmp, cmp_label, rows)
    _page_gg_laptimes(pdf, T, ref, laps, no=5 if rows else 4)


def build_report(df, laps, out_path, title, lang="ja", compare_no=None, origin=None, **kw):
    with PdfPages(out_path) as pdf:
        _build(pdf, df, laps, title, lang, compare_no, origin, **kw)


def render_pngs(df, laps, title, lang="ja", compare_no=None, origin=None, dpi=110, fmt="png", **kw):
    sink = PngSink(dpi, fmt)
    _build(sink, df, laps, title, lang, compare_no, origin, **kw)
    return sink.pages
