"""Build the PDF report (matplotlib only, no browser needed).

The look follows the Drogger ride-analysis reports (A4 landscape): a dark numbered header with a
one-line takeaway in red, frameless legends, the course as a light grey band with numbered corner
boxes, and dotted corner lines on the distance graphs. Riders/laps are told apart by colour only.
"""
import io
import unicodedata

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
from matplotlib.backends.backend_pdf import PdfPages  # noqa: E402
from matplotlib.collections import LineCollection  # noqa: E402
from matplotlib.legend_handler import HandlerTuple  # noqa: E402
import matplotlib.patheffects as pe  # noqa: E402
from matplotlib.lines import Line2D  # noqa: E402
from matplotlib.patches import Rectangle  # noqa: E402

from . import aerial  # noqa: E402
from .courses import find_course, missing_registered, name_corners, numbering_text  # noqa: E402
from .geo import lateral_g, long_g, samples_for, smooth, to_xy  # noqa: E402
from .laps import REASONS, best_lap, compare_lap, fmt_time, reason_text  # noqa: E402
from . import textmetrics  # noqa: E402

textmetrics.install()  # on iPhone FreeType measures text as nothing: measure from the font file there

A4_LANDSCAPE = (11.69, 8.27)
# the analysed lap is warm (orange), the compared lap (teacher or another lap of the same run) cool (blue).
# Throttle is the same colour family in a lighter shade and dashed, so it stays apart from the lateral-G /
# speed line also for colour-blind readers (orange vs blue, and a clear lightness step inside each pair).
REF_COLOR = "#E8590C"    # analysed lap: speed, lateral G, radius, riding line
REF_DARK = "#A8380A"     # analysed lap: text, landmarks on the whole-lap graphs
REF_THR = "#F39C4A"      # analysed lap: throttle (dashed)
REF_TINT = "#FBE3D2"     # analysed lap: best-lap row
REF_BAR = "#F5B78A"      # analysed lap: the other valid laps' bars
CMP_COLOR = "#1F4E9E"    # compared lap / teacher
CMP_THR = "#5B9BD5"      # compared lap: throttle (dashed)
THR_LS = (0, (4, 1.6))   # throttle dash
CMP_MARK = 1.3           # the compared lap's control-point marks, drawn under the analysed lap's
RED = "#b30000"          # takeaways and gaps
INK = "#1d1d1f"
MUTE = "#666666"
COURSE = "#d9d9d9"
CARD_BG = "#f6f7f9"
REPORT_TITLE = {"ja": "YZ250F supermoto 走行解析", "en": "YZ250F supermoto ride analysis"}  # default title
OFF_LEVEL = 10.0         # throttle below this % = "throttle closed"
# Drogger logs put the GPS position about 0.3 s behind the engine data (cross-correlation of rpm and
# speed in the YZ250F Okegawa logs: 0.28-0.32 s); other loggers: no shift
THROTTLE_LEAD_S = {"drogger": 0.3}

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
    # room between axis labels and tick numbers: on a phone the SVG text may be drawn with a wider font
    # than the one the page was laid out with
    "axes.labelpad": 10.0,
}

TEXT = {
    "ja": {
        "lang": "ja",
        "summary": "走行サマリー", "source": "ログ", "laps": "周回数（有効/全体）", "best": "ベストラップ",
        "top": "最高速", "latg": "最大横G", "decel": "最大減速G（エンブレ＋ブレーキ）", "lap": "周", "time": "ラップタイム",
        "diff": "ベストとの差", "vmax": "最高速 km/h", "vmin": "最低速 km/h",
        "note_invalid": "灰色の周（＊）は比較に使っていない周：距離不足・超過＝走行距離が中央値と5%以上違う\n"
                        "（コースの一部を通っていない等。タイムに関係なく除外）／遅い周＝アウトラップ・ピット等",
        "meta": "{n}周を記録（有効 {v} 周）／位置・速度は GPS、G は GPS から計算した推定値",
        "veh": "／車種: {main}", "veh_t": "（教師: {t}）",
        "missing": "比較の {label} には {what} のデータが\nないので、その線・値は描いていません。",
        "in_lap": "ベストラップ（周 {no}）",
        "m_thr": "アクセル開度", "m_latg": "横G（旋回半径も）", "m_sep": "・",
        "more": "ほか {n} 周は省略",
        "map": "走行ライン", "map_take": "最高速 {vmax:.0f} km/h ／ 最低速 {vmin:.0f} km/h",
        "speed_kmh": "速度 [km/h]",
        "map_note": "位置は始点からの相対距離（緯度経度は載せていません）。□の数字＝速度が下がりきった点（コーナー）に"
                    "走った順で自動で付けた番号で、公式のコーナー番号ではありません",
        "map_note_named": "位置は始点からの相対距離（緯度経度は載せていません）。□の数字＝速度が下がりきった点（コーナー）。{note}"
                          "登録したコーナーに近くない点は「?」です",
        "start": "スタート/フィニッシュ", "scale": "100 m",
        "top_callout": "吹き出し＝セクター（コーナーとコーナーの間）の最高速",
        "corner_tbl": "コーナーの最低速度", "corner": "コーナー", "cmp_short": "比較",
        "speed_title": "速度の比較（距離ごと）", "dist": "スタートからの距離 [m]（比較周は全長を合わせて伸縮）",
        "delta": "タイム差 [秒]", "delta_leg": "（＋＝比較周が遅い）", "throttle": "スロットル開度 [%]",
        "off": "アクセルを閉じた位置（開度 {lvl:.0f}% 未満）",
        "take_gap": "比較周との差 {d:+.3f} 秒", "take_nocmp": "比較する周がありません",
        "speed_note": "タイム差は周の全長を 1 として同じ割合の地点で比べた値。GPS 速度は約 0.3 秒遅れます。"
                      "ブレーキ操作はデータにないため、減速の始まりは「アクセルを閉じた位置」で示します",
        "gg": "G-G ダイアグラム", "gg_title": "G-G ダイアグラムとラップタイム",
        "lat_axis": "横G [G]（＋左 / −右）", "long_axis": "前後G [G]（＋加速 / −減速＝エンブレ＋ブレーキ）",
        "laptimes": "ラップタイムの推移", "valid": "有効な周", "invalid": "遅い周（除外）", "sec": "ラップタイム [秒]",
        "best_mark": "ベスト", "hidden": "除外した {n} 周は表示していません（{nos}）",
        "gap_lbl": "+{d:.3f}", "valid_gap": "有効な周\n（数字＝ベスト\nとの差 [秒]）", "gg_take": "最大横G {lat:.2f} G ／ 最大減速G {dec:.2f} G",
        "nolaps": "周回を分けられませんでした。--gate でスタート/フィニッシュ地点を指定してください。ログ全体を1本として描きます。",
        "nolaps_title": "周回を分けられませんでした",
        "tg_title": "アクセル開度と横G（距離ごと）", "tg_take": "開け始めの横G＝ピークの {p:.0f}%（中央値）",
        "abs_lat": "横Gの大きさ [G]", "on_mark": "開け始めた位置（10%以上が0.5秒続く）",
        "peak_mark": "横Gのピーク", "lean_mark": "倒し込み開始（推定）",
        "tg_note": "横G は GPS から計算した推定値（約 0.5 秒の平滑化で数 m 遅れ、ピークは実際より小さめ）。倒し込み開始＝横G のピークから手前へ戻り、"
                   "{g} G に達した点（推定。ピークが 0.6 G 未満のコーナーは出さない）。開け始めの横G がピークに近いほど、バイクを寝かせたまま（横G を保ったまま）アクセルを開けています",
        "cd_title": "コーナー {n} — 走行ラインと操作ポイント", "cd_take": "閉じる→寝かし始め {a} ／ 開け始め＝インの点の {b}",
        "mk_off": "閉じる（開度10%未満）", "mk_lean": "寝かし始め（横G 0.3G）", "mk_peak": "横Gピーク",
        "mk_in": "インの点（旋回半径が最小）", "mk_on": "開け始め（10%以上）", "mk_add": "開け足し（20%以上が8m）",
        "others": "ほかの有効な周の線", "radius": "旋回半径 [m]", "lat_short": "横G [G]",
        "cd_item": "項目", "cd_diff": "差（比較−）",
        "cd_vmin": "最低速 [km/h]", "cd_off_lean": "閉じる→寝かし始め [m]", "cd_lean_in": "寝かし始め→インの点 [m]",
        "cd_peak": "横Gピーク [G]", "cd_inr": "インの点の旋回半径 [m]", "cd_open_in": "開け始め−インの点 [m]（−＝手前）",
        "cd_open_ratio": "開け始めの横G（ピーク比）[%]", "cd_add_t": "開け始め→開け足し [秒]",
        "cd_note": "オレンジ系＝{ref}、青系＝比較（記号も同じ色）。走行ラインの実線＝加速、点線＝減速。灰色の細線＝ほかの有効な周の走行ライン（コース幅の使い方の目安）。"
                   "寝かし始め＝横Gのピークから手前へ戻って 0.3 G に達した点、インの点＝旋回半径（速度²÷横G）が最小の点、開け足し＝開度20%以上が8m続く最初の点。"
                   "位置は GPS（約1 m の誤差）、横G・半径は推定値。ブレーキ操作はデータにない{lead}",
        "cd_off_far": "◀ 閉じた位置はこの図より手前\n（最低速の点の {d:.0f} m 手前）",
        "cd_lead": "。Drogger のログは開度を 0.3 秒あとの GPS 位置に合わせて描いている（GPS の遅れ）",
        "cz_x": "最低速の点からの距離 [m]", "cz_fill": "淡い色の破線＝\nアクセル開度（右の軸）",
        "thr_leg": "破線＝アクセル開度",
        "cd_off_peak": "閉じる→横Gピーク [m]",
        "op_leg": "閉じる→横Gピーク\nの距離 [m]", "op_arrow": "閉じる→ピーク {d:.0f} m",
        "op_arrow_cmp": "比較: 閉じる→ピーク {d:.0f} m",
        "cd_off_far_cmp": "◀ 比較も図より手前で閉じた\n（最低速の点の {d:.0f} m 手前）",
        "whole": "ログ全体", "teacher": "教師",
        "g_note": "G は GPS の位置と速度から計算した推定値です（約 0.5 秒の平滑化のため、実際より小さめに出ます）",
    },
    "en": {
        "lang": "en",
        "summary": "Ride summary", "source": "Log", "laps": "Laps (valid/total)", "best": "Best lap",
        "top": "Top speed", "latg": "Max lateral G", "decel": "Max decel G (engine brake + brakes)", "lap": "Lap",
        "time": "Lap time", "diff": "Gap to best", "vmax": "Max km/h", "vmin": "Min km/h",
        "note_invalid": "Grey laps (*) are not used for comparisons: too short/long = distance 5% or more off the median\n"
                        "(part of the course cut; excluded whatever the time) / slow = out-lap, pit, ...",
        "meta": "{n} laps recorded ({v} valid) / position and speed from GPS, G estimated from GPS",
        "veh": " / bike: {main}", "veh_t": " (teacher: {t})",
        "missing": "The compared lap {label} has no {what} data,\nso those lines and values are not drawn.",
        "in_lap": "best lap (lap {no})",
        "m_thr": "throttle", "m_latg": "lateral G (nor path radius)", "m_sep": " or ",
        "more": "{n} more laps not shown",
        "map": "Riding line", "map_take": "Top {vmax:.0f} km/h / slowest {vmin:.0f} km/h",
        "speed_kmh": "Speed [km/h]",
        "map_note": "Positions are metres from the start point (no latitude/longitude shown). Boxed numbers mark where "
                    "the speed bottoms out (corners), numbered in riding order - not official corner numbers",
        "map_note_named": "Positions are metres from the start point (no latitude/longitude shown). Boxed numbers mark where "
                          "the speed bottoms out (corners). {note} A point with no registered corner near it shows \"?\"",
        "start": "Start/Finish", "scale": "100 m",
        "top_callout": "Callout = top speed of each sector (between corners)",
        "corner_tbl": "Corner minimum speed", "corner": "Corner", "cmp_short": "Compared",
        "speed_title": "Speed comparison by distance", "dist": "Distance from start [m] (compared lap scaled to the same length)",
        "delta": "Time gap [s]", "delta_leg": "(+ = compared lap slower)", "throttle": "Throttle [%]",
        "off": "Throttle closed (below {lvl:.0f}%)",
        "take_gap": "Gap to compared lap {d:+.3f} s", "take_nocmp": "No lap to compare",
        "speed_note": "The gap compares points at the same fraction of the lap length. GPS speed lags by about 0.3 s. "
                      "Brake input is not logged, so the start of slowing is shown as the point where the throttle closes",
        "gg": "G-G diagram", "gg_title": "G-G diagram and lap times",
        "lat_axis": "Lateral G (+left / -right)", "long_axis": "Longitudinal G (+accel / -decel = engine brake + brakes)",
        "laptimes": "Lap times", "valid": "Valid", "invalid": "Slow (excluded)", "sec": "Lap time [s]",
        "best_mark": "Best", "hidden": "{n} excluded lap(s) not shown ({nos})",
        "gap_lbl": "+{d:.3f}", "valid_gap": "Valid laps\n(number = gap\nto best [s])", "gg_take": "Max lateral {lat:.2f} G / max decel {dec:.2f} G",
        "nolaps": "Could not split into laps. Give the start/finish point with --gate. The whole log is drawn as one run.",
        "nolaps_title": "Could not split into laps",
        "tg_title": "Throttle and lateral G by distance", "tg_take": "Lateral G at throttle-open = {p:.0f}% of peak (median)",
        "abs_lat": "Lateral G (size) [G]", "on_mark": "Throttle opens (>=10% for 0.5 s)",
        "peak_mark": "Lateral G peak", "lean_mark": "Lean-in start (estimate)",
        "tg_note": "Lateral G is estimated from GPS (about 0.5 s smoothing: a few metres late, peaks read low). Lean-in start = walking back "
                   "from the corner's peak, where lateral G reaches {g} G (estimate; not shown when the peak is below 0.6 G). The closer the "
                   "lateral G at throttle-open is to the peak, the more the rider opens the throttle while still leaned over",
        "cd_title": "Corner {n} - riding line and control points", "cd_take": "Close -> lean-in {a} / opens {b} from the in-point",
        "mk_off": "Throttle closed (<10%)", "mk_lean": "Lean-in (lateral 0.3 G)", "mk_peak": "Lateral G peak",
        "mk_in": "In-point (smallest radius)", "mk_on": "Throttle opens (>=10%)", "mk_add": "Opens further (>=20% for 8 m)",
        "others": "Other valid laps", "radius": "Path radius [m]", "lat_short": "Lateral G [G]",
        "cd_item": "Item", "cd_diff": "Diff (cmp -)",
        "cd_vmin": "Slowest [km/h]", "cd_off_lean": "Close -> lean-in [m]", "cd_lean_in": "Lean-in -> in-point [m]",
        "cd_peak": "Lateral G peak [G]", "cd_inr": "Radius at in-point [m]", "cd_open_in": "Open - in-point [m] (- = before)",
        "cd_open_ratio": "Lat. G at open / peak [%]", "cd_add_t": "Open -> open further [s]",
        "cd_note": "Orange = {ref}, blue = compared (marks in the same colours). Riding line: solid = speeding up, dashed = slowing. Thin grey = the other valid laps (how much of the track width is used). Lean-in = walking back from the lateral-G peak, where it reaches 0.3 G; in-point = smallest "
                   "path radius (speed^2 / lateral G); opens further = first point with throttle >= 20% for 8 m. Positions from GPS (about 1 m "
                   "error), lateral G and radius estimated. Brake input is not logged{lead}",
        "cd_off_far": "< throttle closed before this view\n({d:.0f} m before the slowest point)",
        "cd_lead": ". Drogger logs: throttle drawn at the GPS position 0.3 s later (GPS lag)",
        "cz_x": "Distance from the slowest point [m]", "cz_fill": "Lighter dashed =\nthrottle (right axis)",
        "thr_leg": "Dashed = throttle",
        "cd_off_peak": "Close -> lateral G peak [m]",
        "op_leg": "Close -> lateral G\npeak distance [m]", "op_arrow": "Close -> peak {d:.0f} m",
        "op_arrow_cmp": "Compared: close -> peak {d:.0f} m",
        "cd_off_far_cmp": "< compared lap closed before too\n({d:.0f} m before the slowest point)",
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
    ch["origin"] = origin if origin is not None else (float(g.lat.values[0]), float(g.lon.values[0]))   # the frame x/y are in
    ch["lat"], ch["lon"] = g.lat.values.astype(float), g.lon.values.astype(float)
    ch["course"] = find_course(g.lat.values, g.lon.values)
    if "throttle" in g:
        th = g.throttle.values.astype(float)
        lead = THROTTLE_LEAD_S.get(df.attrs.get("preset"), 0.0)
        if lead:
            # the GPS position is logged later than the engine data: draw each throttle value where the bike
            # is shown `lead` seconds later (throttle at time t sits at the GPS position of t + lead)
            th = np.interp(t - lead, t, th)
        ch["throttle"] = th
        ch["throttle_lead"] = lead
    if df.attrs.get("no_lat_g"):
        # a log whose positions are not measured (placed along a line from speed alone): the lateral G from them
        # would be invented, so it is left out, and with it the path radius and the corner G landmarks
        ch["ay"] = None
    return ch


def time_delta(ref, cmp, n=1000):
    """Time gap of `cmp` against `ref` at the same fraction of the lap distance.

    Each lap's row times are stretched a little so the lap ends at its lap time (the logger's own, 1 ms,
    when it has one): the gap at the finish then equals the gap in lap time."""
    f = np.linspace(0, 1, n)

    def times(ch):
        t = ch["t"]
        k = ch["lap_time"] / t[-1] if ch.get("lap_time") and t[-1] > 0 else 1.0
        return np.interp(f, ch["s"] / ch["s"][-1], t * k)

    t_ref, t_cmp = times(ref), times(cmp)
    return f * ref["s"][-1], t_cmp - t_ref


class Corners(list):
    """The corners of a lap, [(index, distance, speed)] in riding order, plus `labels`: how each is named."""
    labels = None


def corner_labels(corners):
    """Names of the corners ("5" ...): the registered number on a known course, else the riding-order number."""
    lab = getattr(corners, "labels", None)
    return list(lab) if lab is not None and len(lab) == len(corners) else [str(k) for k in range(1, len(corners) + 1)]


def find_corners(ch, min_drop=8.0, window_m=60.0, lookback_m=250.0):
    """Points where the speed bottoms out, in riding order: list of (index, distance, speed).

    A point counts when it is the slowest within +-window_m and the speed fell at least min_drop km/h
    over the lookback_m before it. The speed is smoothed over about 1 s first.
    """
    s = ch["s"]
    if len(s) < 5 or s[-1] <= 0:
        return Corners()
    v = smooth(ch["speed"], samples_for(ch["t"], 1.0))
    lo = np.searchsorted(s, s - window_m)
    hi = np.searchsorted(s, s + window_m, side="right")
    back = np.searchsorted(s, s - lookback_m)
    out = Corners()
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
    out.labels = name_corners(ch, out)
    # every registered corner of a known course gets its own entry (and page), also where the speed does not
    # bottom out (a fast corner, or a bend taken flat): placed at the slowest point around where the lap passes it
    extra = missing_registered(ch, out.labels, [c[0] for c in out])
    if extra:
        items = list(zip(out, out.labels))
        taken = {c[0] for c in out}
        for i, label in extra:
            if i not in taken:
                items.append(((i, float(s[i]), float(ch["speed"][max(0, i - 3):i + 4].min())), label))
        items.sort(key=lambda it: it[0][1])
        out, labels = Corners(it[0] for it in items), [it[1] for it in items]
        out.labels = labels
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
    tt = fig.text(0.075, 0.944, title, fontsize=17, weight="bold", color=INK, va="center")
    if take:
        tk = fig.text(0.965, 0.944, take, fontsize=11.5, weight="bold", color=RED, va="center", ha="right")
        # keep a clear gap even if the text is drawn ~30% wider (phone fonts): shrink the takeaway if needed
        r = fig.canvas.get_renderer()
        w_t = tt.get_window_extent(r).width / fig.bbox.width
        w_k = tk.get_window_extent(r).width / fig.bbox.width
        room = (0.965 - 0.075) / 1.3 - w_t - 0.02
        if w_k > room:
            tk.set_fontsize(max(8.0, 11.5 * room / w_k))
    fig.add_artist(Line2D([0.035, 0.965], [0.912, 0.912], lw=2.5, color=INK, transform=fig.transFigure))


def _note(fig, text, y=0.025, width=0.85):
    """Small note at the foot of the page, wrapped to `width` of the page (not to its edge: browsers draw the
    text up to ~8 % wider than matplotlib laid it out, and a line ending at the edge then ran off the page)."""
    fs = 8
    unit = fs * 0.55  # points per `_units` unit (half a full-width character, a little over for Latin text)
    fig.text(0.035, y, _wrap_note(text, int(fig.get_figwidth() * 72 * width / unit)), fontsize=fs, color=MUTE,
             linespacing=1.3)


def _wrap_note(text, units):
    """Greedy wrap by drawn width (`_units`), breaking after a space or 、。 near the end of a line."""
    out = []
    for para in text.split("\n"):
        while _units(para) > units:
            cut, u = 0, 0
            for i, c in enumerate(para):
                u += _units(c)
                if u > units:
                    break
                cut = i + 1
            brk = max(para.rfind(ch, 0, cut) for ch in " 、。，")
            cut = brk + 1 if brk > cut * 3 // 4 else cut
            out.append(para[:cut].rstrip())
            para = para[cut:].lstrip()
        out.append(para)
    return "\n".join(out)


def _box(ax, x, y, label, fontsize=9, **kw):
    ax.text(x, y, label, ha="center", va="center", fontsize=fontsize, color=INK, zorder=6,
            bbox=dict(boxstyle="square,pad=0.25", fc="white", ec="#555555", lw=0.8), **kw)


def _corner_ticks(ax, corners, top=True):
    for lab, (_, s, _) in zip(corner_labels(corners), corners):
        ax.axvline(s, color="#c8c8c8", lw=0.7, ls=":", zorder=0)
        if top:
            ax.text(s, 1.0, lab, transform=ax.get_xaxis_transform(), ha="center", va="bottom", fontsize=7.5,
                    color=INK, bbox=dict(boxstyle="square,pad=0.15", fc="white", ec="#777777", lw=0.6))


def _card(fig, x, y, w, h, name, value, color, sub=None, sub_color=RED):
    fig.add_artist(Rectangle((x, y), w, h, transform=fig.transFigure, fc=CARD_BG, ec="none"))
    fig.add_artist(Rectangle((x, y), 0.007, h, transform=fig.transFigure, fc=color, ec="none"))
    fig.text(x + 0.02, y + h * 0.70, name, fontsize=10, color=INK, va="center")
    fig.text(x + 0.02, y + h * 0.32, value, fontsize=20, weight="bold", color=INK, va="center")
    if sub:
        fig.text(x + w - 0.015, y + h * 0.32, sub, fontsize=10, weight="bold", color=sub_color, va="center", ha="right")


def lap_peaks(df, lap=None):
    """(top speed km/h, max |lateral G|, max decel G) within `lap`'s rows, or over the whole log when lap is None.
    G is worked out over the whole log and then cut, so a lap's ends are smoothed as in the rest of the report."""
    ay = lateral_g(df.lat.values, df.lon.values, df.t.values)
    ax = long_g(df.speed.values, df.t.values)
    sl = slice(lap["i0"], lap["i1"] + 1) if lap else slice(None)
    return float(df.speed.values[sl].max()), float(np.abs(ay[sl]).max()), float(-ax[sl].min())


def _lines(fig, x, y, text, fontsize=8, color=MUTE, step=1.75):
    """Text of several lines, each drawn on its own at a set height (bottom line at `y`, figure fraction):
    one multi-line text was spaced by the font's measured height, and on iPhone the two lines landed on
    each other. `step` is the line pitch as a multiple of the font size."""
    rows = text.split("\n")
    dy = fontsize * step / (fig.get_figheight() * 72)
    for k, row in enumerate(rows):
        fig.text(x, y + (len(rows) - 1 - k) * dy, row, fontsize=fontsize, color=color, va="bottom")


# ---------------------------------------------------------------- pages

def _page_summary(pdf, T, df, laps, best, title, vehicles=None, missing=None):
    fig = plt.figure(figsize=A4_LANDSCAPE)
    fig.text(0.035, 0.935, f"{title}　{T['summary']}", fontsize=20, weight="bold", color=INK, va="center")
    valid = [l for l in laps if l.get("valid")]
    meta = T["meta"].format(n=len(laps), v=len(valid))
    if vehicles and vehicles[0]:
        meta += T["veh"].format(main=vehicles[0])
        if vehicles[1]:
            meta += T["veh_t"].format(t=vehicles[1])
    if df.attrs.get("show_source"):  # off by default: file names often contain dates and places
        meta += f"／{T['source']}: {df.attrs.get('source', '')}"
    fig.text(0.035, 0.885, meta, fontsize=9, color=MUTE, va="center")
    fig.add_artist(Line2D([0.035, 0.965], [0.86, 0.86], lw=1.0, color="#bbbbbb", transform=fig.transFigure))

    top, latg, decel = lap_peaks(df, best)  # from the best lap (the whole log only when there is none)
    in_lap = T["in_lap"].format(no=best["no"]) if best else None
    cards = [
        (T["best"] + (f"　{T['lap']} {best['no']}" if best else ""), fmt_time(best["time"]) if best else "-", REF_DARK, None),
        (T["top"], f"{top:.1f} km/h", INK, in_lap),
        (T["latg"], f"{latg:.2f} G", INK, in_lap),
        (T["decel"], f"{decel:.2f} G", INK, in_lap),
        (T["laps"], f"{len(valid)} / {len(laps)}", INK, None),
    ]
    h, gap, y = 0.115, 0.025, 0.72
    for name, value, color, sub in cards:
        _card(fig, 0.035, y, 0.36, h, name, value, color, sub=sub, sub_color=MUTE)
        y -= h + gap
    _note(fig, T["g_note"], y=0.03)
    if missing:  # a compared lap that lacks some channels (made from an onboard video's engine sound)
        label, what = missing
        _lines(fig, 0.035, 0.075, T["missing"].format(label=label, what=what), color=CMP_COLOR)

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
                                         fc=REF_TINT, ec="none"))
            gap_s = (f"+{l['time'] - best['time']:.3f}" if best and l["valid"] and not is_best
                     else "—" if is_best else (reason_text(l, T["lang"]) or "-"))
            vals = [f"{l['no']}" + ("" if l["valid"] else " *"), fmt_time(l["time"]), gap_s,
                    f"{g.speed.max():.1f}", f"{g.speed.min():.1f}"]
            for (label, f, ha), val in zip(cols, vals):
                bold = is_best and f in (0.16,)
                fig.text(cx(f), y, val, fontsize=9.5, color=color, ha=ha, va="center", weight="bold" if bold else "normal")
            if is_best:
                fig.text(cx(0.055), y, "●", fontsize=8, color=REF_COLOR, ha="left", va="center")
            fig.add_artist(Line2D([x0, x1], [y - rh / 2] * 2, lw=0.6, color="#e2e2e2", transform=fig.transFigure))
        if len(laps) > max_rows:
            fig.text(x0, top - (len(shown) + 1) * rh, T["more"].format(n=len(laps) - max_rows), fontsize=8.5, color=MUTE)
        _lines(fig, x0, 0.05, T["note_invalid"])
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
    for lab, ((i, _, _), (px, py)) in zip(corner_labels(corners), zip(corners, _corner_label_points(ch, [c[0] for c in corners], ext * 0.055))):
        ax.plot([ch["x"][i], px], [ch["y"][i], py], color="#888888", lw=0.6, zorder=4)
        _box(ax, px, py, lab)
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


def _units(text):
    """Rough drawn width: full-width (Japanese) characters count 2, others 1."""
    return sum(2 if unicodedata.east_asian_width(c) in "WF" else 1 for c in text)


def _wrap(label, width=20):
    """Legend text in short lines for the narrow column beside the graphs.

    Breaks first at the bracket ('周 12 (0:45.700)' -> '周 12' / '(0:45.700)'), then any line still wider
    than `width` units at a space, '_' or '-' (or anywhere). On a phone the text may be drawn wider than it
    was laid out, so short lines in one column keep the entries apart and on the page."""
    lines = []
    for part in label.split("\n"):
        k = next((part.find(b) for b in ("（", " (") if part.find(b) > 0), -1)
        pieces = [part[:k].rstrip(), part[k:].lstrip()] if k > 0 and "\n" not in label else [part]
        for p in pieces:
            while _units(p) > width + 2:  # a closing bracket alone on a line looks broken
                cut, u = 0, 0
                for i, c in enumerate(p):
                    u += _units(c)
                    if u > width:
                        break
                    cut = i + 1
                brk = max(p.rfind(ch, 0, cut) for ch in " _-")
                cut = brk + 1 if brk > cut // 2 else cut
                lines.append(p[:cut].rstrip())
                p = p[cut:].lstrip()
            lines.append(p)
    return "\n".join(lines)


def _thr_handle(with_cmp):
    """Legend key for the throttle: the dashed lines (analysed lap, and the compared lap beside it)."""
    ref = Line2D([0], [0], color=REF_THR, lw=1.6, ls=THR_LS)
    return (ref, Line2D([0], [0], color=CMP_THR, lw=1.3, ls=THR_LS)) if with_cmp else ref


def _side_legend(ax, handles, labels=None, y=1.0, **kw):
    """One-column legend to the right of the axes (outside the plotting area)."""
    labels = [h.get_label() for h in handles] if labels is None else labels
    pair = any(isinstance(h, tuple) for h in handles)
    o = dict(loc="upper left", bbox_to_anchor=(1.012, y), ncol=1, fontsize=8, borderaxespad=0.0,
             handlelength=2.4 if pair else 1.6, labelspacing=0.7, frameon=False,
             handler_map={tuple: HandlerTuple(ndivide=None, pad=0.25)})
    o.update(kw)
    leg = ax.legend(handles, [_wrap(t) for t in labels], **o)
    _spaced(leg)
    return leg


def _spaced(leg):
    """A little more room between the lines of one legend entry (Japanese fonts draw tall on phones)."""
    for t in leg.get_texts():
        t.set_linespacing(1.35)
    return leg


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
    _scrub(fig, ax, "map")
    pos = ax.get_position()  # colourbar right under the drawn course
    cax = fig.add_axes([pos.x0 + pos.width * 0.2, max(0.07, pos.y0 - 0.035), pos.width * 0.6, 0.018])
    cb = fig.colorbar(lc, cax=cax, orientation="horizontal")
    cb.set_label(T["speed_kmh"], fontsize=8.5, labelpad=6)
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
        for (h, x, ha), col in zip(heads, (MUTE, REF_DARK, CMP_COLOR)):
            fig.text(x, y, h, fontsize=8.5, color=col, ha=ha, va="center", weight="normal" if col == MUTE else "bold")
        fig.add_artist(Line2D([tx0, tx1], [y - rh / 2] * 2, lw=0.8, color="#dddddd", transform=fig.transFigure))
        labs = corner_labels(corners)
        for n, (_, _, v) in enumerate(corners, start=1):
            y -= rh
            fig.text(tx0 + 0.012, y, labs[n - 1], fontsize=8.5, ha="center", va="center", color=INK,
                     bbox=dict(boxstyle="square,pad=0.2", fc="white", ec="#555555", lw=0.7))
            fig.text(tx0 + 0.13, y, f"{v:.0f} km/h", fontsize=9.5, ha="right", va="center", color=INK)
            if cmp_v is not None and np.isfinite(cmp_v[n - 1]):
                d = cmp_v[n - 1] - v
                fig.text(tx0 + 0.22, y, f"{cmp_v[n - 1]:.0f}", fontsize=9.5, ha="right", va="center", color=INK)
                fig.text(tx0 + 0.235, y, f"({d:+.0f})", fontsize=8.5, ha="left", va="center",
                         color=RED if abs(d) >= 3 else MUTE)
            fig.add_artist(Line2D([tx0, tx1], [y - rh / 2] * 2, lw=0.5, color="#e6e6e6", transform=fig.transFigure))
    _note(fig, T["map_note_named"].format(note=numbering_text(ch)) if ch.get("course") else T["map_note"])
    pdf.savefig(fig)
    plt.close(fig)


def _page_speed(pdf, T, ref, ref_label, cmp=None, cmp_label=None, corners=None, no=2):
    corners = find_corners(ref) if corners is None else corners
    has_thr = "throttle" in ref
    n = 1 + (cmp is not None) + has_thr
    ratios = [3] + [1.4] * (n - 1)
    take = None
    if cmp is not None:
        lt = lambda ch: ch.get("lap_time", ch["t"][-1])
        take = T["take_gap"].format(d=lt(cmp) - lt(ref))
    fig = plt.figure(figsize=A4_LANDSCAPE)
    _header(fig, no, T["speed_title"], take or T["take_nocmp"])
    # right edge leaves a column for the legends beside the graphs
    gs = fig.add_gridspec(n, 1, height_ratios=ratios, left=0.085, right=0.83, top=0.84, bottom=0.12, hspace=0.25)
    axes = [fig.add_subplot(gs[0])]
    for k in range(1, n):
        axes.append(fig.add_subplot(gs[k], sharex=axes[0]))
    scale = ref["s"][-1] / cmp["s"][-1] if cmp is not None else 1.0
    off = throttle_off_points(ref)

    a = axes[0]
    a.plot(ref["s"], ref["speed"], color=REF_COLOR, lw=1.8, label=ref_label)
    if cmp is not None:
        a.plot(cmp["s"] * scale, cmp["speed"], color=CMP_COLOR, lw=1.4, label=cmp_label)
    for k, (i, s, v) in enumerate(corners, start=1):
        a.text(min(s, ref["s"][-1] * 0.985), v - 4, f"{v:.0f}", ha="center", va="top", fontsize=7.5, color=REF_DARK, weight="bold")
    a.set_ylabel(T["speed_kmh"])
    lo = min(np.nanmin(ref["speed"]), np.nanmin(cmp["speed"]) if cmp is not None else np.inf)
    a.set_ylim(lo - 12, a.get_ylim()[1])
    _corner_ticks(a, corners)
    _side_legend(a, a.get_lines()[:2 if cmp is not None else 1], fontsize=8.5)
    k = 1
    if cmp is not None:
        s, dt = time_delta(ref, cmp)
        h = axes[k].plot(s, dt, color=REF_COLOR, lw=1.4)[0]
        axes[k].fill_between(s, 0, dt, where=dt > 0, color=RED, alpha=0.10, lw=0)
        axes[k].axhline(0, color="#888888", lw=0.8)
        axes[k].set_ylabel(T["delta"], fontsize=9)
        short = lambda lb: lb.split(" (")[0]
        _spaced(axes[k].legend([h], [_wrap(f"{short(cmp_label)}\n− {short(ref_label)}\n{T['delta_leg']}")], loc="upper left",
                       bbox_to_anchor=(1.012, 1.0), fontsize=8, borderaxespad=0.0, handlelength=1.6, frameon=False))
        _corner_ticks(axes[k], corners, top=False)
        k += 1
    if has_thr:
        t = axes[k]
        t.plot(ref["s"], ref["throttle"], color=REF_THR, lw=1.5, ls=THR_LS, label=ref_label)
        if cmp is not None and "throttle" in cmp:
            t.plot(cmp["s"] * scale, cmp["throttle"], color=CMP_THR, lw=1.2, ls=THR_LS, label=cmp_label)
        if len(off):
            t.plot(ref["s"][off], np.full(len(off), 103), "v", color=REF_DARK, ms=6, clip_on=False,
                   label=T["off"].format(lvl=OFF_LEVEL))
        t.set_ylabel(T["throttle"], fontsize=9)
        t.set_ylim(-5, 108)
        # lap colours are in the top legend; here the dashed throttle lines and the marker
        hs, ls = [_thr_handle(cmp is not None and "throttle" in cmp)], [T["thr_leg"]]
        if len(off):
            hs.append(t.get_lines()[-1])
            ls.append(T["off"].format(lvl=OFF_LEVEL))
        _side_legend(t, hs, ls)
        _corner_ticks(t, corners, top=False)
    for x in axes[:-1]:
        x.tick_params(labelbottom=False)
    axes[-1].set_xlabel(T["dist"])
    axes[0].set_xlim(0, ref["s"][-1])
    for x in axes:
        _scrub(fig, x, "dist", off=0.0)
    _note(fig, T["speed_note"])
    pdf.savefig(fig)
    plt.close(fig)


def _lap_bar_labels(fig, ax, shown, best, room_pt=14.0):
    """Indices of the bars that get their lap number (and gap) written: every one when the bars are wide enough,
    else every n-th, so neighbouring numbers keep apart even drawn ~30 % larger on a phone. The best lap is
    always labelled, and a regular label too close to it is dropped.

    room_pt: width a label needs [pt] -- a 2-digit lap number at 8 pt, or an upright gap number at 7.5 pt, is
    about 9 pt, +30 % on a phone, + a small gap."""
    n = len(shown)
    digits = len(str(max(l["no"] for l in shown)))
    need = max(room_pt, digits * 0.6 * 8 * 1.3 + 4)
    per = ax.get_position().width * fig.get_figwidth() * 72 / n
    step = max(1, int(np.ceil(need / per)))
    ib = next(k for k, l in enumerate(shown) if l["no"] == best["no"])
    return {ib} | {k for k in range(0, n, step) if abs(k - ib) >= step}


def _page_gg_laptimes(pdf, T, ch, laps, no=3):
    fig = plt.figure(figsize=A4_LANDSCAPE)
    _header(fig, no, T["gg_title"],
            T["gg_take"].format(lat=float(np.abs(ch["ay"]).max()), dec=float(-ch["ax"].min())))
    a = fig.add_axes([0.085, 0.20, 0.38, 0.64])
    sc = a.scatter(ch["ay"], ch["ax"], c=ch["speed"], cmap="turbo", s=7, lw=0)
    lim = max(1.0, float(np.ceil(max(np.abs(ch["ay"]).max(), np.abs(ch["ax"]).max()) * 4) / 4))
    for r in np.arange(0.5, lim + 0.01, 0.5):
        a.add_patch(plt.Circle((0, 0), r, fill=False, ls=":", lw=0.7, color="#999999"))
        a.text(r * 0.707, r * 0.707, f"{r:.1f}G", fontsize=7, color="#888888")
    a.set_xlim(-lim, lim)
    a.set_ylim(-lim, lim)
    # the lowest y number would sit on the lowest x number in the bottom-left corner
    a.set_yticks([v for v in a.get_yticks() if -lim + 1e-9 < v <= lim + 1e-9])
    a.set_aspect("equal")
    a.axhline(0, color="#888888", lw=0.8)
    a.axvline(0, color="#888888", lw=0.8)
    a.set_xlabel(T["lat_axis"])
    a.set_ylabel(T["long_axis"], fontsize=9, labelpad=12)
    a.set_title(T["gg"], loc="left", weight="bold")
    _scrub(fig, a, "gg")
    cax = fig.add_axes([0.13, 0.105, 0.28, 0.016])
    cb = fig.colorbar(sc, cax=cax, orientation="horizontal")
    cb.set_label(T["speed_kmh"], fontsize=8.5, labelpad=6)
    cb.outline.set_visible(False)

    b = fig.add_axes([0.56, 0.18, 0.28, 0.66])  # legend in the column to its right
    shown = [l for l in laps if l["valid"]]
    if shown:
        # only the valid laps: slow laps (out-lap, pit) would stretch the scale and hide the gaps that matter
        best = best_lap(laps)
        times = [l["time"] for l in shown]
        x = range(len(shown))
        colors = [REF_COLOR if l["no"] == best["no"] else REF_BAR for l in shown]
        b.bar(x, times, color=colors, width=0.7)
        labelled = _lap_bar_labels(fig, b, shown, best)
        b.set_xticks(list(x))
        b.set_xticklabels([l["no"] if k in labelled else "" for k, l in enumerate(shown)], fontsize=8)
        lo, hi = min(times), max(times)
        span = max(hi - lo, 0.5)
        # more than a few bars: the numbers (0.001 s) stand on end so neighbours do not run into each other,
        # and the tallest bar keeps room above it for its number
        side = len(shown) > 6
        ymin = lo - span * 0.6
        b.set_ylim(ymin, ymin + (hi - ymin) / 0.78 if side else hi + span * 0.35)
        pad = (b.get_ylim()[1] - ymin) * 0.012
        for k, l in enumerate(shown):
            if l["no"] == best["no"]:
                txt = f"{T['best_mark']} {fmt_time(l['time'])}" if side else f"{T['best_mark']}\n{fmt_time(l['time'])}"
                b.text(k, l["time"] + pad, txt, ha="center", va="bottom", fontsize=8 if side else 8.5, color=REF_DARK,
                       weight="bold", rotation=90 if side else 0)
            elif k in labelled:
                b.text(k, l["time"] + pad, T["gap_lbl"].format(d=l["time"] - best["time"]), ha="center",
                       va="bottom", fontsize=7.5, color=INK, rotation=90 if side else 0)
        b.set_xlabel(T["lap"])
        b.set_ylabel(T["sec"], labelpad=14)  # lap-time ticks (e.g. 36.25) are the widest numbers in the report
        b.set_title(T["laptimes"], loc="left", weight="bold")
        _spaced(b.legend(handles=[Rectangle((0, 0), 1, 1, color=REF_COLOR), Rectangle((0, 0), 1, 1, color=REF_BAR)],
                 labels=[T["best_mark"], T["valid_gap"]], loc="upper left", bbox_to_anchor=(1.02, 1.0), ncol=1,
                 fontsize=8, borderaxespad=0.0, labelspacing=0.9, frameon=False))
        b.grid(False, axis="x")
        hidden = [l for l in laps if not l["valid"]]
        if hidden:
            # grouped by reason, so the line stays short: "距離不足 11, 15, 17 / 遅い周 3"
            groups = {}
            for l in hidden:
                groups.setdefault(REASONS[T["lang"]].get(l.get("reason"), "-"), []).append(str(l["no"]))
            nos = " / ".join(f"{k} {', '.join(v[:6])}{'…' if len(v) > 6 else ''}" for k, v in groups.items())
            b.text(0.0, -0.13, T["hidden"].format(n=len(hidden), nos=nos), transform=b.transAxes, fontsize=8, color=MUTE)
    else:
        b.axis("off")
    _note(fig, T["g_note"])
    pdf.savefig(fig)
    plt.close(fig)




def _abs_g(ch):
    """|lateral G|; all NaN (nothing drawn) for a lap without lateral G."""
    return np.full(len(ch["s"]), np.nan) if ch.get("ay") is None else np.abs(ch["ay"])


def _page_throttle_g(pdf, T, ref, ref_label, cmp, cmp_label, corners, rows, no=3):
    """Whole lap: throttle and |lateral G| on the same distance axis, with the corner landmarks."""
    fig = plt.figure(figsize=A4_LANDSCAPE)
    ratios = [r["open_ratio"] for r in rows if r.get("open_ratio") is not None]
    take = T["tg_take"].format(p=100 * float(np.median(ratios))) if ratios else None
    _header(fig, no, T["tg_title"], take)
    gs = fig.add_gridspec(2, 1, height_ratios=[1, 1.25], left=0.085, right=0.83, top=0.84, bottom=0.14, hspace=0.22)
    th = fig.add_subplot(gs[0])
    g = fig.add_subplot(gs[1], sharex=th)
    scale = ref["s"][-1] / cmp["s"][-1] if cmp is not None else 1.0
    if "throttle" in ref:
        th.plot(ref["s"], ref["throttle"], color=REF_THR, lw=1.6, ls=THR_LS, label=ref_label)
        if cmp is not None and "throttle" in cmp:
            th.plot(cmp["s"] * scale, cmp["throttle"], color=CMP_THR, lw=1.3, ls=THR_LS, label=cmp_label)
    g.plot(ref["s"], _abs_g(ref), color=REF_COLOR, lw=1.5, label=ref_label)
    if cmp is not None:
        g.plot(cmp["s"] * scale, _abs_g(cmp), color=CMP_COLOR, lw=1.1, label=cmp_label)
    marks = []
    off = [r["off_s"] for r in rows if r.get("off_s") is not None and r["off_s"] >= 0]
    on = [r["on_s"] for r in rows if r.get("on_s") is not None]
    if off and "throttle" in ref:
        marks.append(th.plot(off, np.full(len(off), 104), "v", color=REF_DARK, ms=6, clip_on=False,
                             label=T["off"].format(lvl=OFF_LEVEL))[0])
    if on and "throttle" in ref:
        marks.append(th.plot(on, np.interp(on, ref["s"], ref["throttle"]), "D", mfc="white", mec=REF_DARK, mew=1.4, ms=5, lw=0,
                             label=T["on_mark"])[0])
    pk = [(r["peak_s"], r["peak_g"]) for r in rows if "peak_s" in r]
    if pk:
        g.plot(*zip(*pk), "o", color=REF_DARK, ms=5, zorder=5, label=T["peak_mark"])
    ln = [r["lean_s"] for r in rows if "lean_s" in r]
    if ln:
        g.plot(ln, np.interp(ln, ref["s"], _abs_g(ref)), "|", color=REF_DARK, ms=14, mew=2, zorder=5,
               label=T["lean_mark"])
    th.set_ylabel(T["throttle"], fontsize=9)
    th.set_ylim(-5, 108)
    g.set_ylabel(T["abs_lat"], fontsize=9)
    g.set_ylim(0, max(0.5, float(_abs_g(ref).max()) * 1.15))
    _corner_ticks(th, corners)
    _corner_ticks(g, corners, top=False)
    # throttle closed -> lateral G peak, written on the G graph for each corner
    span = []
    for r in rows:
        if r.get("off_s") is not None and r["off_s"] >= 0 and r.get("peak_s") is not None and "throttle" in ref:
            span.append((r["off_s"], r["peak_s"]))
    if span:
        tr = g.get_xaxis_transform()  # x = distance, y = fraction of the axes height
        for a_, b_ in span:
            g.annotate("", xy=(b_, 0.93), xytext=(a_, 0.93), xycoords=tr, textcoords=tr,
                       arrowprops=dict(arrowstyle="<->", color=REF_DARK, lw=0.9, shrinkA=0, shrinkB=0))
            g.text((a_ + b_) / 2, 0.955, f"{b_ - a_:.0f} m", transform=tr, ha="center", va="bottom", fontsize=7.5,
                   color=REF_DARK, weight="bold")
        g.plot([], [], color=REF_DARK, lw=0.9, marker=r"$\leftrightarrow$", ms=12, label=T["op_leg"])
    # legends in the column to the right of the graphs
    laps_h = g.get_lines()[:2 if cmp is not None else 1]
    if "throttle" in ref:
        _side_legend(th, laps_h + [_thr_handle(cmp is not None and "throttle" in cmp)] + marks,
                     [h.get_label() for h in laps_h] + [T["thr_leg"]] + [h.get_label() for h in marks])
    else:
        _side_legend(th, laps_h)
    _side_legend(g, [h for h in g.get_lines() if h.get_label() in (T["peak_mark"], T["lean_mark"], T["op_leg"])])
    th.tick_params(labelbottom=False)
    g.set_xlabel(T["dist"])
    th.set_xlim(0, ref["s"][-1])
    _scrub(fig, th, "dist", off=0.0)
    _scrub(fig, g, "dist", off=0.0)
    _note(fig, T["tg_note"].format(g=LEAN_G))
    pdf.savefig(fig)
    plt.close(fig)


MAX_CORNER_PAGES = 24
# landmark -> (row key, marker, marker size, legend text key)
MARKS = [("off_s", "v", 9, "mk_off"), ("lean_s", "s", 8, "mk_lean"), ("peak_s", "o", 8, "mk_peak"),
         ("in_s", "*", 13, "mk_in"), ("on_s", "D", 7.5, "mk_on"), ("add_s", "P", 9, "mk_add")]


def _at(ch, s_key_values, s=None):
    """x/y on the lap's line at the given distances (s = the distance axis to use, default ch['s'])."""
    s = ch["s"] if s is None else s
    v = np.asarray(s_key_values, dtype=float)
    return np.interp(v, s, ch["x"]), np.interp(v, s, ch["y"])


def _fmt(v, f="{:.0f}"):
    return "-" if v is None or not np.isfinite(v) else f.format(v)


# corner G / throttle panel, as fractions of its height: the lines stay below 1 / HEAD; above them, in rows,
# the peak callouts, the compared lap's close -> peak arrow and the analysed lap's one
HEAD = 2.0
CALLOUT_Y = 0.64     # well clear of the peak marks below (phones draw the text larger)
OP_ROWS = {"cmp_": 0.75, "": 0.87}   # arrow height; its text sits just above


def _peak_callouts(gg, r, s0, back, ahead, with_cmp):
    """The lateral-G peak value of each lap in a callout above the lines, with a leader to the peak mark:
    warm for the analysed lap, cool for the compared one. Two peaks close together are pushed apart."""
    pts = []
    for pre, col in (("", REF_DARK), ("cmp_", CMP_COLOR)) if with_cmp else (("", REF_DARK),):
        v, g = r.get(pre + "peak_s"), r.get(pre + "peak_g")
        if v is not None and g is not None and -back <= v - s0 <= ahead:
            pts.append([v - s0, g, col])
    if not pts:
        return
    w = back + ahead
    lo, hi = -back + 0.10 * w, ahead - 0.10 * w   # a callout is about 0.15 of the panel wide
    for p in pts:
        p.append(min(max(p[0], lo), hi))
    if len(pts) == 2:
        pts.sort(key=lambda p: p[0])
        gap = 0.24 * w
        if pts[1][3] - pts[0][3] < gap:
            mid = min(max((pts[0][3] + pts[1][3]) / 2, lo + gap / 2), hi - gap / 2)
            pts[0][3], pts[1][3] = mid - gap / 2, mid + gap / 2
    tr = gg.get_xaxis_transform()
    for x, g, col, tx in pts:
        gg.annotate("", xy=(x, g), xycoords="data", xytext=(tx, CALLOUT_Y), textcoords=tr, zorder=7,
                    arrowprops=dict(arrowstyle="-", color=col, lw=0.8, shrinkA=0, shrinkB=4))
        gg.text(tx, CALLOUT_Y, f"{g:.2f} G", transform=tr, ha="center", va="center", fontsize=8, weight="bold",
                color=col, zorder=8, gid="peak_callout",
                bbox=dict(boxstyle="round,pad=0.25", fc="white", ec=col, lw=0.9))


def _op_arrows(gg, T, r, s0, back, ahead, with_cmp):
    """Throttle closed -> lateral-G peak of each lap, as an arrow with its distance, one row per lap above
    the peak callouts (from the left edge when the close is before the view)."""
    tr = gg.get_xaxis_transform()
    w = back + ahead
    laps = [("", REF_DARK, T["op_arrow"])] + ([("cmp_", CMP_COLOR, T["op_arrow_cmp"])] if with_cmp else [])
    for pre, col, txt in laps:
        off, pk = r.get(pre + "off_s"), r.get(pre + "peak_s")
        if off is None or pk is None or not -back <= pk - s0 <= ahead:
            continue
        y = OP_ROWS[pre]
        xa, xb = max(off - s0, -back), pk - s0
        gg.annotate("", xy=(xb, y), xytext=(xa, y), xycoords=tr, textcoords=tr, zorder=7,
                    arrowprops=dict(arrowstyle="<->" if xa > -back else "-|>", color=col, lw=1.1, shrinkA=0, shrinkB=0))
        # the words over the middle of the arrow, kept inside the panel when the arrow is near an edge
        mid = (xa + xb) / 2
        f = (mid + back) / w
        x, ha = (xa, "left") if f < 0.25 else (xb, "right") if f > 0.75 else (mid, "center")
        if ha == "left" and (xb + back) / w > 0.75:
            x, ha = mid, "center"
        gg.text(x, y + 0.02, txt.format(d=pk - off), transform=tr, ha=ha, va="bottom", fontsize=8, color=col,
                weight="bold", zorder=7, gid="op_arrow",
                bbox=dict(boxstyle="round,pad=0.15", fc="white", ec="none", alpha=0.85))


def _line_by_pace(ax, ch, mask, color, lw):
    """The riding line drawn solid where the speed is rising and dashed where it is falling (speed 0.15 s later against
    0.15 s earlier; constant speed counts as rising), whatever any cursor does."""
    t, v = np.asarray(ch["t"], float), np.asarray(ch["speed"], float)
    acc = np.interp(t + 0.15, t, v) - np.interp(t - 0.15, t, v) >= 0
    idx = np.flatnonzero(mask)
    if len(idx) < 2:
        return
    a = acc[idx]
    cuts = np.flatnonzero(a[1:] != a[:-1]) + 1
    for lo, hi in zip(np.r_[0, cuts], np.r_[cuts, len(idx)]):
        seg = idx[lo:min(hi + 1, len(idx))]      # one sample shared with the next run, so the line stays whole
        ax.plot(ch["x"][seg], ch["y"][seg], color=color, lw=lw, zorder=3, solid_capstyle="butt" if not a[lo] else "round",
                ls="-" if a[lo] else (0, (2.2, 1.6)))


def _page_corner_detail(pdf, T, ref, ref_label, cmp, cmp_label, r, others, no):
    """One corner on one page (after the BMC / Okegawa corner analysis): the riding line with the control
    points on the left, speed / lateral G / throttle / path radius by distance on the right, and the numbers."""
    s0 = r["s"]
    off = r.get("off_s")
    back = float(np.clip(s0 - off + 25, 70, 220)) if off is not None and off > 0 else 120.0
    last = max([v for v in (r.get("add_s"), r.get("on_s")) if v is not None], default=None)
    ahead = float(np.clip(last - s0 + 30, 50, 160)) if last is not None else 80.0
    scale = ref["s"][-1] / cmp["s"][-1] if cmp is not None else 1.0
    cs = cmp["s"] * scale if cmp is not None else None
    has_th = "throttle" in ref

    fig = plt.figure(figsize=A4_LANDSCAPE)
    a = r["lean_s"] - off if off is not None and r.get("lean_s") is not None else None
    b = r.get("open_in_m")
    take = T["cd_take"].format(a=f"{a:.0f} m", b=f"{b:+.0f} m") if has_th and a is not None and b is not None else None
    _header(fig, no, T["cd_title"].format(n=r["n"]), take)

    # ---- left: the riding line around the corner
    # map on the left, the legend in a column between the map and the graphs, graphs on the right
    ax = fig.add_axes([0.035, 0.32, 0.33, 0.57])
    photo = aerial.find(ref["lat"], ref["lon"])   # a stored aerial photo of this course, or None
    win = lambda s: (s >= s0 - back) & (s <= s0 + ahead)
    for o in others:
        os_ = o["s"] * (ref["s"][-1] / o["s"][-1])
        m = win(os_)
        ax.plot(o["x"][m], o["y"][m], color="#ffffff" if photo is not None else "#bdbdbd",
                alpha=0.55 if photo is not None else 1.0, lw=0.7, zorder=1)
    m = win(ref["s"])
    _line_by_pace(ax, ref, m, REF_COLOR, 2.8)
    if cmp is not None:
        mc = win(cs)
        _line_by_pace(ax, cmp, mc, CMP_COLOR, 1.8)
    sets = [(ref, ref["s"], r, "", REF_COLOR, True)]
    if cmp is not None:
        sets.append((cmp, cs, r, "cmp_", CMP_COLOR, False))
    for ch, s, row, pre, col, filled in sets:
        for key, mk, ms, _ in MARKS:
            v = row.get(pre + key)
            if v is None or not (s0 - back <= v <= s0 + ahead):
                continue
            x, y = _at(ch, [v], s)
            ax.plot(x, y, mk, ms=ms if filled else ms * CMP_MARK, mfc=col, mec="white", mew=1.2,
                    zorder=6 if filled else 5)
    # riding direction and a 20 m scale bar
    i0 = int(np.flatnonzero(m)[0])
    i1 = min(i0 + 6, len(ref["x"]) - 1)
    ax.annotate("", xy=(ref["x"][i1], ref["y"][i1]), xytext=(ref["x"][i0], ref["y"][i0]),
                arrowprops=dict(arrowstyle="-|>", color=REF_COLOR, lw=1.5, mutation_scale=14), zorder=4)
    ax.set_aspect("equal")
    ax.autoscale()
    ax.margins(0.08)
    ax.axis("off")
    xl, yl = ax.get_xlim(), ax.get_ylim()
    if photo is not None:
        # the aerial photo under the lines, cut to what the map shows (the lines keep their limits)
        img, ext = aerial.render(photo, ref["origin"], xl, yl)
        ax.imshow(img, extent=ext, origin="upper", zorder=0, interpolation="bilinear", aspect="equal")
        ax.set_xlim(xl)
        ax.set_ylim(yl)
        ax.text(xl[1] - (xl[1] - xl[0]) * 0.015, yl[0] + (yl[1] - yl[0]) * 0.012, aerial.CREDIT[T["lang"]], ha="right",
                va="bottom", fontsize=6.5, color=INK, zorder=8, bbox=dict(boxstyle="round,pad=0.15", fc="white", ec="none", alpha=0.8))
        halo = [pe.withStroke(linewidth=4.6, foreground="white", alpha=0.85)]
        for ln in ax.get_lines():
            if ln.get_zorder() == 3:   # the analysed and compared lap: a white edge so they stand out on the photo
                ln.set_path_effects(halo)
    sx, sy = xl[0] + (xl[1] - xl[0]) * 0.02, yl[0] + (yl[1] - yl[0]) * 0.02
    ax.plot([sx, sx + 20], [sy, sy], color=INK, lw=2,
            path_effects=[pe.withStroke(linewidth=4.2, foreground="white")] if photo is not None else None)
    ax.text(sx + 10, sy + (yl[1] - yl[0]) * 0.012, "20 m", ha="center", va="bottom", fontsize=8, color=INK, zorder=8,
            bbox=dict(boxstyle="round,pad=0.15", fc="white", ec="none", alpha=0.85))
    handles = [Line2D([0], [0], color=REF_COLOR, lw=2.6)]
    labels = [ref_label]
    if cmp is not None:
        handles.append(Line2D([0], [0], color=CMP_COLOR, lw=1.8))
        labels.append(cmp_label)
    if others:
        handles.append(Line2D([0], [0], color="#bdbdbd", lw=0.9))
        labels.append(T["others"])
    if has_th:
        handles.append(_thr_handle(cmp is not None and "throttle" in cmp))
        labels.append(T["cz_fill"])
    for key, mk, ms, tk in MARKS:
        if r.get(key) is not None:
            handles.append(Line2D([0], [0], marker=mk, color="#555555", lw=0, ms=ms * 0.8))
            labels.append(T[tk])
    op = (r["peak_s"] - off) if has_th and off is not None and r.get("peak_s") is not None else None
    if op is not None:
        arr = lambda c: Line2D([0], [0], color=c, lw=0, marker=r"$\leftrightarrow$", ms=12)
        cmp_op = cmp is not None and r.get("cmp_off_s") is not None and r.get("cmp_peak_s") is not None
        handles.append((arr(REF_DARK), arr(CMP_COLOR)) if cmp_op else arr(REF_DARK))
        labels.append(T["op_leg"])
    _spaced(fig.legend(handles, [_wrap(t, 20) for t in labels], loc="upper left", bbox_to_anchor=(0.385, 0.885),
                       fontsize=7.5, ncol=1, handlelength=2.4, handler_map={tuple: HandlerTuple(ndivide=None, pad=0.25)}, labelspacing=0.5, borderaxespad=0.0, frameon=False))

    # ---- right: by distance from the slowest point
    # lateral G and throttle share one panel (G = solid, left axis; throttle = lighter dashed, right axis), so it shows at a
    # glance whether the throttle opens while the lateral G is still up
    gs = fig.add_gridspec(3, 1, height_ratios=[0.85, 2.0, 0.85], left=0.60, right=0.925, top=0.87, bottom=0.165,
                          hspace=0.12)
    axs = [fig.add_subplot(gs[0])]
    axs += [fig.add_subplot(gs[k], sharex=axs[0]) for k in (1, 2)]
    sp, gg, rr = axs
    th = gg.twinx()
    lines = [(ref, ref["s"], REF_COLOR, REF_THR, 1.6, "", True)]
    if cmp is not None:
        lines.append((cmp, cs, CMP_COLOR, CMP_THR, 1.2, "cmp_", False))
    rmax = 40.0
    for ch, s, col, tcol, lw, pre, filled in lines:
        x = s - s0
        mm = (x >= -back) & (x <= ahead)
        rad = _turn_radius(ch)
        sp.plot(x[mm], ch["speed"][mm], color=col, lw=lw)
        gg.plot(x[mm], _abs_g(ch)[mm], color=col, lw=lw, zorder=3)
        if "throttle" in ch:
            th.plot(x[mm], ch["throttle"][mm], color=tcol, lw=lw, ls=THR_LS)
        rr.plot(x[mm], rad[mm], color=col, lw=lw)
        if r.get(pre + "in_r") is not None:
            rmax = max(rmax, min(200.0, 4 * r[pre + "in_r"]))
        mk = dict(mfc=col, mec="white", mew=1.0, lw=0, zorder=6 if filled else 5.5, clip_on=False)
        for key, marker, ms, _ in MARKS:
            v = r.get(pre + key)
            if v is None or not (-back <= v - s0 <= ahead):
                continue
            if key in ("off_s", "on_s", "add_s") and "throttle" in ch:
                tgt, yv = th, np.interp(v, s, ch["throttle"])
            elif key == "in_s":
                tgt, yv = rr, r[pre + "in_r"]
            elif key == "peak_s":
                tgt, yv = gg, r[pre + "peak_g"]
            elif key == "lean_s":
                tgt, yv = gg, np.interp(v, s, _abs_g(ch))
            else:
                continue
            tgt.plot([v - s0], [yv], marker, ms=ms * (0.8 if filled else 0.8 * CMP_MARK), **mk)
            if filled:
                for axx in axs:
                    axx.axvline(v - s0, color="#bbbbbb", lw=0.6, ls="--", zorder=0)
    for axx in axs:
        axx.axvline(0, color="#777777", lw=0.7, ls=":", zorder=0)
        axx.tick_params(labelsize=8)
    th.tick_params(labelsize=8)
    gg.axhline(LEAN_G, color="#999999", lw=0.7, ls=":")
    sp.set_ylabel(T["speed_kmh"], fontsize=8.5)
    gg.set_ylabel(T["lat_short"], fontsize=8.5)
    # the lines keep to the lower two thirds; the band above holds the peak callouts and the close -> peak arrow
    gtop = float(_abs_g(ref)[win(ref["s"])].max())
    if cmp is not None and np.any(win(cs)):
        cg = _abs_g(cmp)[win(cs)]
        if np.isfinite(cg).any():
            gtop = max(gtop, float(np.nanmax(cg)))
    gg.set_ylim(0, max(0.6, gtop) * HEAD)
    gg.set_zorder(th.get_zorder() + 1)   # G line and its marks above the throttle lines
    gg.patch.set_visible(False)
    th.set_ylabel(T["throttle"], fontsize=8.5, labelpad=12)  # clear of "100" drawn wider on a phone
    th.set_ylim(0, 100 * HEAD)
    th.set_yticks(range(0, 101, 20))
    th.grid(False)
    th.spines["right"].set_visible(True)
    rr.set_ylabel(T["radius"], fontsize=8.5)
    rr.set_ylim(0, rmax)
    for axx in axs[:-1]:
        axx.tick_params(labelbottom=False)
    rr.set_xlabel(T["cz_x"], fontsize=8.5)
    sp.set_xlim(-back, ahead)
    _scrub(fig, ax, "map")
    for axx in axs:
        _scrub(fig, axx, "dist", off=float(s0))   # x = distance from the slowest point
    if not has_th:
        th.text(0.5, 0.5, "-", transform=th.transAxes, ha="center", va="center", color=MUTE)
    else:
        # a close before the left edge: said in words, in the lap's colour (the arrow starts at the edge)
        far = [(T["cd_off_far"], off, REF_DARK, 0.48)]
        if cmp is not None:
            far.append((T["cd_off_far_cmp"], r.get("cmp_off_s"), CMP_COLOR, 0.33))
        for txt, o, col, y in far:
            if o is not None and o - s0 < -back:
                th.text(0.01, y, txt.format(d=s0 - o), transform=th.transAxes, fontsize=8, color=col, va="center",
                        zorder=8, bbox=dict(boxstyle="round,pad=0.2", fc="white", ec="none", alpha=0.85))
    _peak_callouts(gg, r, s0, back, ahead, cmp is not None)
    if has_th:
        _op_arrows(gg, T, r, s0, back, ahead, cmp is not None and "throttle" in cmp)

    # ---- numbers under the map
    def diff(key_fn):
        a_, b_ = key_fn(""), key_fn("cmp_")
        return a_, b_, (b_ - a_ if a_ is not None and b_ is not None else None)

    def dist(k1, k2):
        return lambda p: (r[p + k2] - r[p + k1]) if r.get(p + k1) is not None and r.get(p + k2) is not None else None

    get = lambda k, f=1.0: (lambda p: r[p + k] * f if r.get(p + k) is not None else None)
    items = [(T["cd_vmin"], get("vmin"), "{:.0f}")]
    if has_th:
        items += [(T["cd_off_lean"], dist("off_s", "lean_s"), "{:.0f}"), (T["cd_off_peak"], dist("off_s", "peak_s"), "{:.0f}")]
    items += [(T["cd_lean_in"], dist("lean_s", "in_s"), "{:.0f}"), (T["cd_peak"], get("peak_g"), "{:.2f}"),
              (T["cd_inr"], get("in_r"), "{:.0f}")]
    if has_th:
        items += [(T["cd_open_in"], get("open_in_m"), "{:+.0f}"), (T["cd_open_ratio"], get("open_ratio", 100.0), "{:.0f}"),
                  (T["cd_add_t"], get("add_t"), "{:.1f}")]
    x0, top = 0.045, 0.285
    cols = [x0 + 0.25, x0 + 0.33, x0 + 0.42]  # room after the item names, even if drawn wider on a phone
    rh = min(0.026, 0.215 / (len(items) + 1))
    fig.text(x0, top, T["cd_item"], fontsize=8, color=MUTE, va="center")
    fig.text(cols[0], top, ref_label.split(" (")[0], fontsize=8, color=REF_DARK, weight="bold", ha="right", va="center")
    if cmp is not None:
        fig.text(cols[1], top, T["cmp_short"], fontsize=8, color=CMP_COLOR, weight="bold", ha="right", va="center")
        fig.text(cols[2], top, T["cd_diff"], fontsize=8, color=MUTE, ha="right", va="center")
    fig.add_artist(Line2D([x0, cols[2] + 0.01], [top - rh / 2] * 2, lw=0.8, color="#cccccc", transform=fig.transFigure))
    y = top
    table = []
    for label, fn, f in items:
        y -= rh
        mine, theirs, d = diff(fn)
        cells = [_fmt(mine, f)]
        if cmp is not None:
            cells += [_fmt(theirs, f), _fmt(d, f.replace("{:", "{:+") if "+" not in f else f)]
        table.append([label] + cells)
        fig.text(x0, y, label, fontsize=8.5, color=INK, va="center")
        fig.text(cols[0], y, cells[0], fontsize=9, color=INK, ha="right", va="center")
        if cmp is not None:
            fig.text(cols[1], y, cells[1], fontsize=9, color=INK, ha="right", va="center")
            fig.text(cols[2], y, cells[2], fontsize=9, color=MUTE, ha="right", va="center")
        fig.add_artist(Line2D([x0, cols[2] + 0.01], [y - rh / 2] * 2, lw=0.4, color="#e6e6e6", transform=fig.transFigure))
    lead = T["cd_lead"] if ref.get("throttle_lead") else ""
    note = T["cd_note"].format(ref=ref_label.split(" (")[0], lead=lead)
    if photo is not None:   # the other laps are drawn white on the photo
        note = note.replace("灰色の細線", "白い細線").replace("Thin grey", "Thin white")
    _note(fig, note, y=0.018)
    # for the web page's corner screen (see _corner_view)
    fig._view = {"label": str(r["label"]), "take": take, "table": table,
                 "marks": [[mk, T[tk]] for key, mk, _, tk in MARKS if r.get(key) is not None],
                 "credit": aerial.CREDIT[T["lang"]] if photo is not None else None}
    pdf.savefig(fig)
    plt.close(fig)


def _corner_view(fig):
    """A corner page's content as data, for the web page to set out in one column (None for other pages). The graphs
    themselves are cut out of the page's SVG: crop_x = the column they and their tick labels are in (SVG units)."""
    view = getattr(fig, "_view", None)
    if view is None:
        return None
    w = fig.get_figwidth() * 72
    return {**view, "crop_x": [round(0.575 * w, 1), round(0.957 * w, 1)]}


def _scrub(fig, ax, kind, **info):
    """Mark an axes for the seek bar on the web page. The page draws a cursor over it at the lap time the bar is at:
    kind "dist" = x is a distance (off = metres subtracted from the lap distance), "map" = x/y are the lap's metres,
    "gg" = x lateral G, y longitudinal G. Only the SVG pages carry this (see _scrub_boxes)."""
    if not hasattr(fig, "_scrub"):
        fig._scrub = []
    fig._scrub.append((ax, {"kind": kind, **info}))


def _scrub_boxes(fig):
    """The marked axes of a finished page: box in SVG units (matplotlib writes the SVG in points, y down) and the
    data limits, enough for the page to turn a data value into a position."""
    w, h = fig.get_figwidth() * 72, fig.get_figheight() * 72
    out = []
    for ax, info in getattr(fig, "_scrub", []):
        ax.apply_aspect()
        p = ax.get_position()
        xl, yl = ax.get_xlim(), ax.get_ylim()
        out.append({**info, "bbox": [round(p.x0 * w, 2), round((1 - p.y1) * h, 2), round(p.x1 * w, 2), round((1 - p.y0) * h, 2)],
                    "xlim": [float(xl[0]), float(xl[1])], "ylim": [float(yl[0]), float(yl[1])]})
    return out


class PngSink:
    """Stands in for PdfPages: keeps every page as image bytes (used by the browser version).

    fmt "svg" draws without matplotlib's Agg rasteriser (on iPhone the PNG pages lost their lines and text).
    """

    def __init__(self, dpi=110, fmt="png"):
        self.dpi = dpi
        self.fmt = fmt
        self.pages = []
        self.scrub = []   # per page: where its graphs sit in the SVG (see _scrub), for the seek bar
        self.views = []   # per page: what a corner page shows (see _corner_view), else None

    def savefig(self, fig):
        self.scrub.append(_scrub_boxes(fig) if self.fmt == "svg" else [])
        self.views.append(_corner_view(fig) if self.fmt == "svg" else None)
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
    ref["lap_time"] = main["time"]  # the logger's lap time when it has one (1 ms), else the row times
    ref_label = f"{T['lap']} {main['no']} ({fmt_time(main['time'])})"
    cmp = cmp_label = None
    if teacher is not None:
        tl = teacher["lap"]
        cmp = lap_channels(teacher["df"], tl["i0"], tl["i1"], o)
        cmp["lap_time"] = tl["time"]
        cmp_label = f"{T['teacher']} {teacher['label']} ({fmt_time(tl['time'])})"
    elif not no_compare:
        cmp_lap = compare_lap(laps, main, compare_no)
        if cmp_lap is not None:
            cmp = lap_channels(df, cmp_lap["i0"], cmp_lap["i1"], o)
            cmp["lap_time"] = cmp_lap["time"]
            cmp_label = f"{T['lap']} {cmp_lap['no']} ({fmt_time(cmp_lap['time'])})"
            cmp["src"] = (df, cmp_lap["i0"], cmp_lap["i1"], o)
    ref["src"] = (df, main["i0"], main["i1"], o)
    if teacher is not None:
        cmp["src"] = (teacher["df"], tl["i0"], tl["i1"], o)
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
    # a negative close before a lap that starts at 0 = closed at the end of the lap (wrap): search from 0
    a = int(np.searchsorted(s, close_s)) if close_s is not None and close_s >= s[0] else 0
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
    names = ["S/F"] + corner_labels(corners) + ["S/F"]
    return [(names[k], names[k + 1], float(at[k + 1] - at[k])) for k in range(len(cuts) - 1)]


# Corner landmarks follow the BMC_beginners / Okegawa corner analyses (YZ250F Okegawa project):
LEAN_G = 0.3       # lean-in starts where |lateral G| passes 0.3 G on the way to the corner's peak
MIN_PEAK_G = 0.6   # below this peak a corner gets no lean-in or in-point (the bike is hardly leaned)
ADD_LEVEL = 20.0   # "opening further": throttle >= 20 % ...
ADD_HOLD = 15.0    # ... and still >= 15 % for the next ADD_HOLD_M metres
ADD_HOLD_M = 8.0
G0 = 9.81


def _turn_radius(ch):
    """Radius of the path [m] = v^2 / (|lateral G| * g); NaN where |lateral G| <= LEAN_G (nearly straight)."""
    a = _abs_g(ch)
    v = ch["speed"] / 3.6
    with np.errstate(divide="ignore", invalid="ignore"):
        return np.where(a > LEAN_G, v ** 2 / (np.maximum(a, 1e-3) * G0), np.nan)


def _throttle_add_after(ch, on_s):
    """Where the throttle is opened further after it first opened: >= ADD_LEVEL % and still >= ADD_HOLD %
    for ADD_HOLD_M metres. Returns (distance, seconds after the first opening) or (None, None)."""
    if on_s is None or "throttle" not in ch:
        return None, None
    s, t, th = ch["s"], ch["t"], ch["throttle"]
    j0 = int(np.searchsorted(s, on_s))
    j1 = int(np.searchsorted(s, on_s + 150.0))
    for j in range(j0, min(j1, len(s))):
        if th[j] >= ADD_LEVEL:
            k = int(np.searchsorted(s, s[j] + ADD_HOLD_M))
            if k < len(s) and th[j:k + 1].min() >= ADD_HOLD:
                return float(s[j]), float(t[j] - np.interp(on_s, s, t))
    return None, None


def _corner_g(ch, i, off_s, on_s, window_m=60.0, lean_back_m=90.0, in_window_m=30.0):
    """Lateral-G landmarks of one corner (BMC / Okegawa corner analysis method).

    peak : the largest |lateral G| within window_m of the slowest point i (not before the throttle close).
    lean : lean-in start = walking back from the peak, the first point where |lateral G| reaches LEAN_G
           (0.3 G). Only when the peak is at least MIN_PEAK_G. GPS lateral G is smoothed, so it reads a
           little late; treat it as an estimate.
    in   : the in-point = the smallest path radius (v^2 / lateral G) within in_window_m of i.
    open : |lateral G| where the throttle opens again and its share of the peak; how far / how long after
           the in-point that is (- = before the in-point).
    Returns dict(peak_s, peak_g, lean_s, in_s, in_r, open_g, open_ratio, open_in_m, open_in_t).
    """
    if ch.get("ay") is None:
        return {}
    s, t, ay = ch["s"], ch["t"], np.abs(ch["ay"])
    lo = s[i] - window_m
    if off_s is not None and off_s > lo:
        lo = off_s
    a = int(np.searchsorted(s, max(s[0], lo)))
    b = int(np.searchsorted(s, s[i] + window_m))
    if b - a < 3:
        return {}
    p = a + int(np.argmax(ay[a:b]))
    peak = float(ay[p])
    out = {"peak_s": float(s[p]), "peak_g": peak}
    if peak >= MIN_PEAK_G:
        stop = int(np.searchsorted(s, s[p] - lean_back_m))
        j = p
        while j > stop and ay[j - 1] >= LEAN_G:
            j -= 1
        if j > stop:
            out["lean_s"] = float(s[j])
        r = _turn_radius(ch)
        m = (s >= s[i] - in_window_m) & (s <= s[i] + in_window_m) & np.isfinite(r)
        if m.any():
            k = int(np.flatnonzero(m)[int(np.nanargmin(r[m]))])
            out["in_s"], out["in_r"] = float(s[k]), float(r[k])
    if on_s is not None and peak > 0:
        g = float(np.interp(on_s, s, ay))
        out["open_g"], out["open_ratio"] = g, g / peak
        if "in_s" in out:
            out["open_in_m"] = float(on_s - out["in_s"])
            out["open_in_t"] = float(np.interp(on_s, s, t) - np.interp(out["in_s"], s, t))
    return out


def lap_with_lead_in(df, i0, i1, origin, before_m=250.0, max_gap_s=2.0):
    """Channels for lap rows i0..i1 plus up to before_m of the log just before the lap (the end of the
    previous lap), so a corner right after the start/finish line has its approach. Distance and time are
    shifted so the lap still starts at 0 (the lead-in has negative distance); ch["k0"] = index of the lap start."""
    j0 = max(0, i0 - 3000)
    x, y = to_xy(df.lat.values[j0:i0 + 1], df.lon.values[j0:i0 + 1], origin)
    back = np.concatenate([np.cumsum(np.hypot(np.diff(x), np.diff(y))[::-1])[::-1], [0.0]])
    tt = df.t.values[j0:i0 + 1]
    gap = np.flatnonzero(np.diff(tt) > max_gap_s)          # stop at a break in the log
    first = int(gap[-1]) + 1 if len(gap) else 0
    far = np.flatnonzero(back[first:] >= before_m)
    start = j0 + first + (int(far[-1]) if len(far) else 0)
    ch = lap_channels(df, start, i1, origin)
    k = i0 - start
    ch["s"] = ch["s"] - ch["s"][k]
    ch["t"] = ch["t"] - ch["t"][k]
    ch["k0"] = k
    return ch


def lap_corner_rows(ref, cmp=None, corners=None):
    """corner_rows on the laps with their approach (lap_with_lead_in) when the channels know where they came
    from (pick_channels sets ch["src"]); returns (rows, ref_ext, cmp_ext). Distances stay lap distances."""
    corners = find_corners(ref) if corners is None else corners
    if "src" not in ref:
        return corner_rows(ref, cmp, corners=corners), ref, cmp
    ref_x = lap_with_lead_in(*ref["src"])
    cmp_x = lap_with_lead_in(*cmp["src"]) if cmp is not None and "src" in cmp else cmp
    shifted = Corners((i + ref_x["k0"], s, v) for i, s, v in corners)
    shifted.labels = getattr(corners, "labels", None)
    rows = corner_rows(ref_x, cmp_x, corners=shifted)
    return rows, ref_x, cmp_x


def corner_rows(ref, cmp=None, window_m=40.0, corners=None):
    """One row per corner of the main lap, for the AI text.

    Each row: n, s (distance of the slowest point), vmin, off_m (how far before the slowest point the throttle
    closed, None without a throttle channel), and for the comparison lap the same values (cmp_*) with distances
    scaled to the main lap's length. dvmin = cmp - main; doff_s = comparison closes the throttle this many metres
    later (+) or earlier (-) than the main lap.
    """
    rows = []
    scale = ref["s"][-1] / cmp["s"][-1] if cmp is not None else 1.0
    corners = find_corners(ref) if corners is None else corners
    labs = corner_labels(corners)
    for n, (i, s, v) in enumerate(corners, start=1):
        off = _throttle_off_before(ref, i)
        on = _throttle_on_after(ref, i, off)
        row = {"n": n, "label": labs[n - 1], "i": i, "s": s, "vmin": v, "off_s": off,
               "off_m": float(s - off) if off is not None else None,
               "on_s": on, "on_m": float(on - s) if on is not None else None}
        row.update(_corner_g(ref, i, off, on))
        row["add_s"], row["add_t"] = _throttle_add_after(ref, on)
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
                row["cmp_i"] = k
                row.update({f"cmp_{key}": val for key, val in _corner_g(cch, k, off_k, on_k).items()})
                row["cmp_add_s"], row["cmp_add_t"] = _throttle_add_after(cch, on_k)
        rows.append(row)
    return rows


def _missing_text(T, teacher):
    """(label, what is missing) for a teacher log without throttle or lateral G, else None."""
    if teacher is None:
        return None
    tdf = teacher["df"]
    what = []
    if "throttle" not in tdf:
        what.append(T["m_thr"])
    if tdf.attrs.get("no_lat_g"):
        what.append(T["m_latg"])
    return (teacher["label"], T["m_sep"].join(what)) if what else None


def build_steps(pdf, df, laps, title, lang="ja", compare_no=None, origin=None, main_no=None, teacher=None,
                no_compare=False, vehicles=None):
    """Draw the report one page per step (a generator): the web page shows the first pages while the rest are drawn.
    The style is set for each step only, so nothing else drawn between two steps sees it."""
    pages = _build_pages(pdf, df, laps, title, lang, compare_no, origin, main_no, teacher, no_compare, vehicles)
    while True:
        with matplotlib.rc_context(STYLE):
            try:
                next(pages)
            except StopIteration:
                return
        yield


def _build(pdf, df, laps, title, lang, compare_no, origin, **kw):
    for _ in build_steps(pdf, df, laps, title, lang, compare_no, origin, **kw):
        pass


def _build_pages(pdf, df, laps, title, lang, compare_no, origin, main_no=None, teacher=None, no_compare=False,
                 vehicles=None):
    """Write the pages to `pdf` (PdfPages or PngSink).

    main_no    : lap number to treat as the main lap (default: the best lap)
    teacher    : dict(df=, lap=, label=) -> compare the main lap with this lap of another log
    no_compare : draw no comparison lap
    vehicles   : (analysed run's vehicle name, teacher's vehicle name or None), shown on the summary page
    """
    T = TEXT[lang]
    best = best_lap(laps)
    _page_summary(pdf, T, df, laps, best, title, vehicles, _missing_text(T, teacher))
    yield
    if best is None:
        ch = lap_channels(df, 0, len(df) - 1, origin)
        fig = plt.figure(figsize=A4_LANDSCAPE)
        _header(fig, "!", T["nolaps_title"])
        fig.text(0.05, 0.6, T["nolaps"], fontsize=12, wrap=True)
        pdf.savefig(fig)
        plt.close(fig)
        yield
        _page_map(pdf, T, ch, T["whole"])
        yield
        _page_speed(pdf, T, ch, T["whole"])
        yield
        _page_gg_laptimes(pdf, T, ch, [])
        yield
        return
    main, ref, ref_label, cmp, cmp_label = pick_channels(T, df, laps, compare_no, origin, main_no, teacher, no_compare)
    corners = find_corners(ref)
    rows, ref_x, cmp_x = lap_corner_rows(ref, cmp, corners)
    _page_map(pdf, T, ref, ref_label, cmp, cmp_label, corners)
    yield
    _page_speed(pdf, T, ref, ref_label, cmp, cmp_label, corners)
    yield
    _page_throttle_g(pdf, T, ref, ref_label, cmp, cmp_label, corners, rows)
    yield
    no = 4
    _page_gg_laptimes(pdf, T, ref, laps, no=no)
    yield
    if rows:
        others = [lap_with_lead_in(df, l["i0"], l["i1"], ref["src"][3]) for l in laps
                  if l.get("valid") and l["no"] != main["no"]][:20]
        for k, r in enumerate(rows[:MAX_CORNER_PAGES], start=1):
            _page_corner_detail(pdf, T, ref_x, ref_label, cmp_x, cmp_label, r, others, no=no + k)
            yield


def build_report(df, laps, out_path, title, lang="ja", compare_no=None, origin=None, **kw):
    with PdfPages(out_path) as pdf:
        _build(pdf, df, laps, title, lang, compare_no, origin, **kw)


def render_pngs(df, laps, title, lang="ja", compare_no=None, origin=None, dpi=110, fmt="png", scrub_out=None,
                view_out=None, **kw):
    """scrub_out: a list to fill with, per page, the graph boxes for the seek bar (SVG only; see _scrub).
    view_out: the same for what each corner page shows (see _corner_view)."""
    sink = PngSink(dpi, fmt)
    _build(sink, df, laps, title, lang, compare_no, origin, **kw)
    if scrub_out is not None:
        scrub_out.extend(sink.scrub)
    if view_out is not None:
        view_out.extend(sink.views)
    return sink.pages
