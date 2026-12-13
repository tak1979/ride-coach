"""Build the PDF report (matplotlib only, no browser needed)."""
import io

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
from matplotlib.backends.backend_pdf import PdfPages  # noqa: E402
from matplotlib.collections import LineCollection  # noqa: E402

from .geo import lateral_g, long_g, to_xy  # noqa: E402
from .laps import best_lap, compare_lap, fmt_time  # noqa: E402

A4_LANDSCAPE = (11.69, 8.27)
BEST_COLOR = "#1F77B4"
CMP_COLOR = "#FF7F0E"

TEXT = {
    "ja": {
        "summary": "走行サマリー", "source": "ログ", "laps": "周回数（有効/全体）", "best": "ベストラップ",
        "top": "最高速", "latg": "最大横G", "decel": "最大減速G", "lap": "周", "time": "ラップタイム",
        "diff": "ベストとの差", "vmax": "最高速 [km/h]", "vmin": "最低速 [km/h]", "note_invalid": "* 遅い周（アウトラップ・ピット等）は比較に使っていません",
        "map": "走行ライン（ベストラップ、色＝速度）", "east": "東西 [m]", "north": "南北 [m]",
        "speed_kmh": "速度 [km/h]", "map_note": "位置は始点からの相対距離です（緯度経度は載せていません）",
        "start": "スタート/フィニッシュ", "speed_title": "速度の比較（距離ごと）", "dist": "スタートからの距離 [m]",
        "delta": "タイム差 [s]\n（＋＝比較周が遅い）", "throttle": "スロットル開度 [%]",
        "gg": "G-G ダイアグラム（ベストラップ）", "lat_axis": "横G [G]（＋左 / −右）", "long_axis": "前後G [G]（＋加速 / −減速）",
        "laptimes": "ラップタイムの推移", "valid": "有効な周", "invalid": "遅い周（除外）", "sec": "ラップタイム [s]",
        "nolaps": "周回を分けられませんでした。--gate でスタート/フィニッシュ地点を指定してください。ログ全体を1本として描きます。",
        "whole": "ログ全体", "teacher": "教師", "g_note": "G は GPS の位置と速度から計算した推定値です（約0.5秒の平滑化、実際より小さめに出ます）",
    },
    "en": {
        "summary": "Ride summary", "source": "Log", "laps": "Laps (valid/total)", "best": "Best lap",
        "top": "Top speed", "latg": "Max lateral G", "decel": "Max braking G", "lap": "Lap", "time": "Lap time",
        "diff": "Gap to best", "vmax": "Max [km/h]", "vmin": "Min [km/h]", "note_invalid": "* Slow laps (out-lap, pit, ...) are not used for comparisons",
        "map": "Riding line (best lap, colour = speed)", "east": "East-West [m]", "north": "North-South [m]",
        "speed_kmh": "Speed [km/h]", "map_note": "Positions are metres from the start point (no latitude/longitude shown)",
        "start": "Start/Finish", "speed_title": "Speed comparison by distance", "dist": "Distance from start [m]",
        "delta": "Time gap [s]\n(+ = compared lap slower)", "throttle": "Throttle [%]",
        "gg": "G-G diagram (best lap)", "lat_axis": "Lateral G (+left / -right)", "long_axis": "Longitudinal G (+accel / -brake)",
        "laptimes": "Lap times", "valid": "Valid", "invalid": "Slow (excluded)", "sec": "Lap time [s]",
        "nolaps": "Could not split into laps. Give the start/finish point with --gate. The whole log is drawn as one run.",
        "whole": "Whole log", "teacher": "Teacher", "g_note": "G values are estimated from GPS position and speed (about 0.5 s smoothing, so they read low)",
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


def _page_summary(pdf, T, df, laps, best, title):
    fig = plt.figure(figsize=A4_LANDSCAPE)
    fig.text(0.05, 0.93, title, fontsize=20, weight="bold")
    if df.attrs.get("show_source"):  # off by default: file names often contain dates and places
        fig.text(0.05, 0.89, f"{T['source']}: {df.attrs.get('source', '')}", fontsize=10, color="#555")
    ay = lateral_g(df.lat.values, df.lon.values, df.t.values)
    ax = long_g(df.speed.values, df.t.values)
    valid = [l for l in laps if l.get("valid")]
    rows = [
        (T["laps"], f"{len(valid)} / {len(laps)}"),
        (T["best"], f"{fmt_time(best['time'])} ({T['lap']} {best['no']})" if best else "-"),
        (T["top"], f"{df.speed.max():.1f} km/h"),
        (T["latg"], f"{np.abs(ay).max():.2f} G"),
        (T["decel"], f"{-ax.min():.2f} G"),
    ]
    for k, (a, b) in enumerate(rows):
        fig.text(0.05, 0.80 - k * 0.05, a, fontsize=13)
        fig.text(0.25, 0.80 - k * 0.05, b, fontsize=13, weight="bold")
    fig.text(0.05, 0.50, T["g_note"], fontsize=9, color="#555")

    if laps:
        tbl = fig.add_axes([0.50, 0.08, 0.45, 0.80])
        tbl.axis("off")
        shown = laps[:30]
        cells = []
        for l in shown:
            g = df.iloc[l["i0"]:l["i1"] + 1]
            gap = f"+{l['time'] - best['time']:.3f}" if best and l["valid"] else "-"
            mark = "" if l["valid"] else " *"
            cells.append([f"{l['no']}{mark}", fmt_time(l["time"]), gap, f"{g.speed.max():.1f}", f"{g.speed.min():.1f}"])
        t = tbl.table(cellText=cells, colLabels=[T["lap"], T["time"], T["diff"], T["vmax"], T["vmin"]],
                      loc="upper center", cellLoc="center")
        t.auto_set_font_size(False)
        t.set_fontsize(9)
        t.scale(1, 1.25)
        for r, l in enumerate(shown, start=1):
            if best and l["no"] == best["no"]:
                for c in range(5):
                    t[r, c].set_facecolor("#DCEBFA")
            elif not l["valid"]:
                for c in range(5):
                    t[r, c].get_text().set_color("#999")
        fig.text(0.50, 0.04, T["note_invalid"], fontsize=9, color="#555")
    pdf.savefig(fig)
    plt.close(fig)


def _page_map(pdf, T, ch, label):
    fig, ax = plt.subplots(figsize=A4_LANDSCAPE)
    pts = np.column_stack([ch["x"], ch["y"]]).reshape(-1, 1, 2)
    seg = np.concatenate([pts[:-1], pts[1:]], axis=1)
    lc = LineCollection(seg, cmap="turbo", linewidth=3)
    lc.set_array(ch["speed"][:-1])
    ax.add_collection(lc)
    ax.plot(ch["x"][0], ch["y"][0], "k^", markersize=12, label=T["start"])
    ax.set_aspect("equal")
    ax.autoscale()
    ax.margins(0.08)
    ax.set_xlabel(T["east"])
    ax.set_ylabel(T["north"])
    ax.set_title(f"{T['map']} — {label}")
    ax.grid(alpha=0.3)
    ax.legend(loc="upper right")
    fig.colorbar(lc, ax=ax, label=T["speed_kmh"], shrink=0.8)
    fig.text(0.05, 0.03, T["map_note"], fontsize=9, color="#555")
    pdf.savefig(fig)
    plt.close(fig)


def _page_speed(pdf, T, ref, ref_label, cmp=None, cmp_label=None):
    has_thr = "throttle" in ref
    n = 1 + (cmp is not None) + has_thr
    ratios = [3] + [1.4] * (n - 1)
    fig, axes = plt.subplots(n, 1, figsize=A4_LANDSCAPE, sharex=True, gridspec_kw={"height_ratios": ratios})
    axes = np.atleast_1d(axes)
    a = axes[0]
    a.plot(ref["s"], ref["speed"], color=BEST_COLOR, label=ref_label)
    if cmp is not None:
        a.plot(cmp["s"] * ref["s"][-1] / cmp["s"][-1], cmp["speed"], color=CMP_COLOR, label=cmp_label)
    a.set_ylabel(T["speed_kmh"])
    a.set_title(T["speed_title"])
    a.legend(loc="lower right")
    a.grid(alpha=0.3)
    k = 1
    if cmp is not None:
        s, dt = time_delta(ref, cmp)
        axes[k].plot(s, dt, color=CMP_COLOR, label=f"{cmp_label} − {ref_label}")
        axes[k].axhline(0, color="#888", lw=0.8)
        axes[k].set_ylabel(T["delta"])
        axes[k].legend(loc="upper left")
        axes[k].grid(alpha=0.3)
        k += 1
    if has_thr:
        axes[k].plot(ref["s"], ref["throttle"], color=BEST_COLOR, label=ref_label)
        if cmp is not None and "throttle" in cmp:
            axes[k].plot(cmp["s"] * ref["s"][-1] / cmp["s"][-1], cmp["throttle"], color=CMP_COLOR, label=cmp_label)
        axes[k].set_ylabel(T["throttle"])
        axes[k].set_ylim(-5, 105)
        axes[k].legend(loc="lower right")
        axes[k].grid(alpha=0.3)
    axes[-1].set_xlabel(T["dist"])
    fig.tight_layout()
    pdf.savefig(fig)
    plt.close(fig)


def _page_gg_laptimes(pdf, T, ch, laps):
    fig, (a, b) = plt.subplots(1, 2, figsize=A4_LANDSCAPE)
    sc = a.scatter(ch["ay"], ch["ax"], c=ch["speed"], cmap="turbo", s=6)
    lim = max(1.0, float(np.ceil(max(np.abs(ch["ay"]).max(), np.abs(ch["ax"]).max()) * 4) / 4))
    a.set_xlim(-lim, lim)
    a.set_ylim(-lim, lim)
    a.set_aspect("equal")
    a.axhline(0, color="#888", lw=0.8)
    a.axvline(0, color="#888", lw=0.8)
    a.set_xlabel(T["lat_axis"])
    a.set_ylabel(T["long_axis"])
    a.set_title(T["gg"])
    a.grid(alpha=0.3)
    fig.colorbar(sc, ax=a, label=T["speed_kmh"], shrink=0.7)
    if laps:
        nos = [l["no"] for l in laps]
        times = [l["time"] for l in laps]
        colors = [BEST_COLOR if l["valid"] else "#BBBBBB" for l in laps]
        b.bar(range(len(laps)), times, color=colors)
        b.set_xticks(range(len(laps)))
        b.set_xticklabels(nos, fontsize=8)
        valid_t = [l["time"] for l in laps if l["valid"]]
        if valid_t:
            b.set_ylim(min(valid_t) * 0.97, max(times) * 1.02)
        b.set_xlabel(T["lap"])
        b.set_ylabel(T["sec"])
        b.set_title(T["laptimes"])
        b.bar([0], [0], color=BEST_COLOR, label=T["valid"])
        b.bar([0], [0], color="#BBBBBB", label=T["invalid"])
        b.legend(loc="upper right")
        b.grid(alpha=0.3, axis="y")
    else:
        b.axis("off")
    fig.text(0.05, 0.03, T["g_note"], fontsize=9, color="#555")
    fig.tight_layout(rect=(0, 0.05, 1, 1))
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


def _build(pdf, df, laps, title, lang, compare_no, origin, main_no=None, teacher=None, no_compare=False):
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
        fig.text(0.05, 0.5, T["nolaps"], fontsize=12, wrap=True)
        pdf.savefig(fig)
        plt.close(fig)
        _page_map(pdf, T, ch, T["whole"])
        _page_speed(pdf, T, ch, T["whole"])
        _page_gg_laptimes(pdf, T, ch, [])
        return
    main = best
    if main_no is not None:
        main = next((l for l in laps if l["no"] == main_no), None)
        if main is None:
            raise ValueError(f"main lap {main_no}: no such lap (laps: {', '.join(str(l['no']) for l in laps)})")
    o = origin if origin is not None else (df.lat.values[main["i0"]], df.lon.values[main["i0"]])
    ref = lap_channels(df, main["i0"], main["i1"], o)
    ref_label = f"{T['lap']} {main['no']} ({fmt_time(main['time'])})"
    _page_map(pdf, T, ref, ref_label)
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
    _page_speed(pdf, T, ref, ref_label, cmp, cmp_label)
    _page_gg_laptimes(pdf, T, ref, laps)


def build_report(df, laps, out_path, title, lang="ja", compare_no=None, origin=None, **kw):
    with PdfPages(out_path) as pdf:
        _build(pdf, df, laps, title, lang, compare_no, origin, **kw)


def render_pngs(df, laps, title, lang="ja", compare_no=None, origin=None, dpi=110, fmt="png", **kw):
    sink = PngSink(dpi, fmt)
    _build(sink, df, laps, title, lang, compare_no, origin, **kw)
    return sink.pages
