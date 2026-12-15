import json
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from ride_report.report import find_corners, sector_top_speeds  # noqa: E402


def _lap(speeds_at, length=1200.0, n=1200):
    """A made-up lap: speed is piecewise linear through (distance, km/h) points, 1 m per sample."""
    s = np.linspace(0, length, n)
    d, v = zip(*speeds_at)
    speed = np.interp(s, d, v)
    t = np.concatenate([[0.0], np.cumsum(np.diff(s) / (speed[1:] / 3.6))])
    return {"s": s, "t": t, "speed": speed}


def test_corners_and_sector_tops():
    # slows at 300 m and 800 m, still falling at the finish line (the next lap's first corner)
    ch = _lap([(0, 120), (150, 140), (300, 70), (500, 140), (800, 90), (1000, 138), (1200, 110)])
    corners = find_corners(ch)
    assert [round(c[1] / 50) * 50 for c in corners] == [300, 800]  # the dip at the finish line is not a corner
    tops = sector_top_speeds(ch, corners)
    assert len(tops) == len(corners)  # one top speed per stretch between corners, wrapping over the line
    got = sorted(round(ch["s"][i] / 50) * 50 for i, _ in tops)
    # 300->800 m tops out at 500 m; 800 m -> finish -> 300 m is one sector, fastest at 150 m (140 > 138)
    assert got == [150, 500]
    assert max(v for _, v in tops) > 139


def test_corner_rows_find_where_the_throttle_closed():
    from ride_report.report import corner_rows

    ch = _lap([(0, 120), (150, 140), (300, 70), (500, 140), (800, 90), (1000, 138), (1200, 110)])
    # throttle open except from 200 m to 300 m and from 700 m to 800 m
    ch["throttle"] = np.where(((ch["s"] > 200) & (ch["s"] < 300)) | ((ch["s"] > 700) & (ch["s"] < 800)), 0.0, 100.0)
    rows = corner_rows(ch)
    assert [r["n"] for r in rows] == [1, 2]
    assert abs(rows[0]["off_s"] - 200) < 3 and abs(rows[0]["off_m"] - 100) < 5
    assert abs(rows[1]["off_s"] - 700) < 3
    late = {**ch, "throttle": np.where(((ch["s"] > 230) & (ch["s"] < 300)) | ((ch["s"] > 700) & (ch["s"] < 800)),
                                       0.0, 100.0)}
    r2 = corner_rows(ch, late)
    assert 25 < r2[0]["cmp_off_s"] - r2[0]["off_s"] < 35  # the comparison closes the throttle about 30 m later


def test_throttle_closed_before_the_line_counts_for_the_first_corner():
    from ride_report.report import corner_rows

    ch = _lap([(0, 135), (100, 70), (400, 140), (1200, 135)])
    ch["throttle"] = np.where(ch["s"] > 1150, 0.0, 100.0)  # closed 50 m before the line, corner 100 m after it
    rows = corner_rows(ch)
    assert rows[0]["n"] == 1 and abs(rows[0]["off_s"] + 50) < 3  # negative = before the line
    assert abs(rows[0]["off_m"] - (rows[0]["s"] + 50)) < 1  # 50 m before the line plus the corner's distance


def test_throttle_open_ignores_a_short_blip_and_sector_gaps_add_up():
    from ride_report.report import corner_rows, sector_time_gaps, time_delta

    ch = _lap([(0, 120), (150, 140), (300, 70), (500, 140), (800, 90), (1000, 138), (1200, 110)])
    s = ch["s"]
    # closed at 200 m, a 5 m blip at 260 m (shorter than 0.5 s), opened for good at 310 m
    th = np.where((s > 200) & (s < 310), 0.0, 100.0)
    th[(s > 260) & (s < 265)] = 60.0
    th[(s > 700) & (s < 800)] = 0.0
    ch["throttle"] = th
    rows = corner_rows(ch)
    assert abs(rows[0]["on_s"] - 310) < 3 and rows[0]["on_m"] > 0
    slower = _lap([(0, 118), (150, 138), (300, 68), (500, 138), (800, 88), (1000, 136), (1200, 108)])
    gaps = sector_time_gaps(ch, slower, find_corners(ch))
    assert [g[0] for g in gaps] == ["S/F", "1", "2"] and gaps[-1][1] == "S/F"
    total = time_delta(ch, slower)[1][-1]
    assert abs(sum(g[2] for g in gaps) - total) < 1e-6 and all(g[2] > 0 for g in gaps)


def test_lateral_g_landmarks():
    from ride_report.report import corner_rows

    ch = _lap([(0, 135), (150, 140), (300, 70), (500, 140), (1200, 135)])
    s = ch["s"]
    ch["throttle"] = np.where((s > 200) & (s < 320), 0.0, 100.0)  # closed at 200 m, open at 320 m
    # lateral G: rises from 240 m, peaks 1.2 G at 300 m, still 0.9 G at 320 m, gone by 400 m
    ch["ay"] = np.interp(s, [0, 240, 300, 320, 400, 1200], [0, 0, 1.2, 0.9, 0, 0])
    r = corner_rows(ch)[0]
    assert abs(r["peak_s"] - 300) < 3 and abs(r["peak_g"] - 1.2) < 0.01
    assert 253 < r["lean_s"] < 259  # walking back from the peak, 0.3 G is reached at 255 m
    assert abs(r["open_ratio"] - 0.75) < 0.05  # 0.9 G of 1.2 G when the throttle opens
    # in-point = smallest radius v^2/(a g): 70 km/h at 1.2 G = 32 m, at the 300 m peak
    assert abs(r["in_s"] - 300) < 4 and 28 < r["in_r"] < 36
    assert abs(r["open_in_m"] - 20) < 4 and r["open_in_t"] > 0  # opened 20 m after the in-point
    assert abs(r["add_s"] - 320) < 3 and r["add_t"] < 0.1  # straight to 100 %: opened further at once


def test_no_lean_in_for_a_shallow_corner_and_opening_further_needs_8_m():
    from ride_report.report import corner_rows

    ch = _lap([(0, 135), (150, 140), (300, 90), (500, 140), (1200, 135)])
    s = ch["s"]
    ch["ay"] = np.interp(s, [0, 240, 300, 400, 1200], [0, 0, 0.5, 0, 0])  # peak 0.5 G (< 0.6 G)
    th = np.where((s > 200) & (s < 310), 0.0, 100.0)
    th[(s >= 310) & (s < 330)] = 15.0       # creeps open at 15 %
    th[(s >= 330) & (s < 334)] = 30.0       # 4 m at 30 % then back to 12 % -> not "opening further"
    th[(s >= 334) & (s < 350)] = 12.0
    th[(s >= 350) & (s < 400)] = 25.0       # 25 % held from 350 m -> opening further
    ch["throttle"] = th
    r = corner_rows(ch)[0]
    assert "lean_s" not in r and "in_s" not in r and abs(r["peak_g"] - 0.5) < 0.01
    assert abs(r["on_s"] - 310) < 3
    assert abs(r["add_s"] - 350) < 3 and r["add_t"] > 0


def test_corner_after_the_line_gets_its_approach_from_the_previous_lap():
    from ride_report import webapi
    from ride_report.report import TEXT, corner_rows, lap_corner_rows, pick_channels

    df, laps, origin = webapi._load((ROOT / "sample" / "sample_ride.csv").read_text(encoding="utf-8"))
    _, ref, _, cmp, _ = pick_channels(TEXT["ja"], df, laps, None, origin)
    plain = corner_rows(ref, cmp)
    rows, ref_x, cmp_x = lap_corner_rows(ref, cmp)
    assert ref_x["k0"] > 0 and ref_x["s"][0] < -200 and abs(ref_x["s"][ref_x["k0"]]) < 1e-9
    assert abs(ref_x["s"][-1] - ref["s"][-1]) < 1e-6  # lap distances unchanged
    assert [r["n"] for r in rows] == [r["n"] for r in plain]
    assert all(abs(a["s"] - b["s"]) < 1e-9 and abs(a["vmin"] - b["vmin"]) < 1e-9 for a, b in zip(rows, plain))
    # corner 1 is 62 m after the line and the throttle closed before the line: same point both ways
    assert rows[0]["off_s"] < 0 and abs(rows[0]["off_s"] - plain[0]["off_s"]) < 1.5
    assert rows[0]["cmp_off_s"] is not None


def test_drogger_throttle_is_drawn_0_3_s_later():
    import pandas as pd
    from ride_report.report import lap_channels

    t = np.arange(0, 20, 0.1)
    df = pd.DataFrame({"t": t, "lat": 35 + t * 1e-4, "lon": 139 + 0 * t, "speed": 80.0,
                       "throttle": np.where(t < 10, 100.0, 0.0)})
    df.attrs["preset"] = "drogger"
    ch = lap_channels(df, 0, len(df) - 1, (35.0, 139.0))
    assert ch["throttle_lead"] == 0.3
    assert ch["throttle"][np.searchsorted(t, 10.2)] > 30 and ch["throttle"][np.searchsorted(t, 10.4)] == 0
    df.attrs["preset"] = "generic"
    ch = lap_channels(df, 0, len(df) - 1, (35.0, 139.0))
    assert ch["throttle"][np.searchsorted(t, 10.05)] == 0


def _drawn_ticklabels(axis):
    """(label, location) of the major ticks, on the side they are drawn (a twin axes uses the right side)."""
    return [(tk.label2 if tk.label2.get_visible() and not tk.label1.get_visible() else tk.label1, loc)
            for tk, loc in zip(axis.get_major_ticks(), axis.get_majorticklocs())]


class _OverlapSink:
    """Stands in for PdfPages: draws each page and records axis labels that touch their tick numbers.

    The tick numbers are widened by `grow` first (40 %): on a phone the SVG text may be drawn with a wider
    font than the one the page was laid out with, and the labels must still clear them."""

    def __init__(self, grow=0.4):
        self.grow, self.pages, self.problems, self.callouts, self.ops = grow, 0, [], [], []

    def savefig(self, fig):
        from matplotlib.transforms import Bbox

        self.pages += 1
        fig.canvas.draw()
        r = fig.canvas.get_renderer()
        for ax in fig.axes:
            for axis, kind in ((ax.yaxis, "y"), (ax.xaxis, "x")):
                lab = axis.label
                if not lab.get_visible() or not lab.get_text():
                    continue
                lb = lab.get_window_extent(r)
                fb = fig.bbox
                if lb.x0 < fb.x0 + 2 or lb.x1 > fb.x1 - 2 or lb.y0 < fb.y0 + 2:  # pushed off the page
                    self.problems.append((self.pages, lab.get_text(), "off the page"))
                lo, hi = sorted(axis.get_view_interval())
                for t, loc in _drawn_ticklabels(axis):
                    if not t.get_visible() or not t.get_text() or not lo <= loc <= hi:
                        continue
                    tb = t.get_window_extent(r)
                    if kind == "y":
                        w = tb.width * self.grow
                        tb = Bbox([[tb.x0 - w, tb.y0], [tb.x1 + w, tb.y1]])
                    else:
                        h = tb.height * self.grow
                        tb = Bbox([[tb.x0, tb.y0 - h], [tb.x1, tb.y1 + h]])
                    if lb.overlaps(tb):
                        self.problems.append((self.pages, lab.get_text(), t.get_text()))
        self._texts_apart(fig, r)
        self._legends_clear(fig, r)
        self._callouts_clear(fig, r)

    def _callouts_clear(self, fig, r):
        """The lateral-G peak callouts and the close -> peak distances sit off the curves (G and throttle)."""
        from matplotlib.text import Text
        from matplotlib.transforms import Bbox

        found = [t for t in fig.findobj(Text) if t.get_gid() in ("peak_callout", "op_arrow")]
        self.callouts.append(sum(t.get_gid() == "peak_callout" for t in found))
        self.ops.append(sum(t.get_gid() == "op_arrow" for t in found))
        for t in found:
            b0 = t.get_bbox_patch().get_window_extent(r)
            gw, gh = b0.width * 0.15, b0.height * 0.15   # drawn up to 30 % larger on a phone
            bb = Bbox([[b0.x0 - gw, b0.y0 - gh], [b0.x1 + gw, b0.y1 + gh]])
            for ax in fig.axes:
                if ax.bbox.bounds != t.axes.bbox.bounds:  # its panel and the twin (throttle) axes
                    continue
                for ln in ax.get_lines():
                    xy = ln.get_xydata()
                    pts = ln.get_transform().transform(xy)
                    if len(xy) < 3:
                        # a mark (peak, lean-in ...): its whole symbol stays off the callout; guide lines are skipped
                        if ln.get_marker() in (None, "None", "") or len(xy) != 1:
                            continue
                        rad = ln.get_markersize() * fig.dpi / 72 / 2 + 1
                        (px, py), = pts
                        if bb.x0 - rad < px < bb.x1 + rad and bb.y0 - rad < py < bb.y1 + rad:
                            self.problems.append((self.pages, t.get_text(), "callout on a mark"))
                        continue
                    inside = ((pts[:, 0] > bb.x0) & (pts[:, 0] < bb.x1) & (pts[:, 1] > bb.y0) & (pts[:, 1] < bb.y1))
                    if inside.any():
                        self.problems.append((self.pages, t.get_text(), "callout on a line"))

    def _legends_clear(self, fig, r):
        """Every legend stays off the maps and graphs other than its own (they sit beside them)."""
        legs = [(lg, None) for lg in fig.legends] + [(ax.get_legend(), ax) for ax in fig.axes if ax.get_legend()]
        for lg, own in legs:
            lb = lg.get_window_extent(r)
            for ax in fig.axes:
                if ax is own or (own is not None and ax.bbox.bounds == own.bbox.bounds):  # itself / its twin
                    continue
                if lb.overlaps(ax.get_window_extent(r)):
                    self.problems.append((self.pages, "legend", lg.get_texts()[0].get_text()[:20], "on an axes"))

    def _texts_apart(self, fig, r, grow=0.3):
        """No two texts on the page touch (legend entries, callouts, table cells, notes ...), each widened by
        `grow` on the side it grows to (its alignment), and none runs off the page."""
        from matplotlib.text import Text
        from matplotlib.transforms import Bbox

        hidden = set()  # tick labels that are not drawn: out of the view, minor, or of an axes turned off
        for ax in fig.axes:
            for axis in (ax.xaxis, ax.yaxis):
                lo, hi = sorted(axis.get_view_interval())
                for t, loc in _drawn_ticklabels(axis):
                    if not ax.axison or not lo - 1e-9 <= loc <= hi + 1e-9:
                        hidden.add(id(t))
                hidden.update(id(t) for t in axis.get_minorticklabels())
        boxes = []
        for t in fig.findobj(Text):
            if id(t) in hidden or not t.get_visible() or not t.get_text().strip() or t.get_text().startswith("$"):
                continue
            bb = t.get_window_extent(r)
            if bb.width < 1:
                continue
            fb = fig.bbox
            # browsers draw the text up to ~8 % wider than it was laid out (font size snapped to the screen's
            # pixels; measured 0.85-1.00 of the page for a note laid out at 0.93), so 10 % more must still fit
            w, ha = bb.width * 0.10, t.get_horizontalalignment()
            ex0, ex1 = (0, w) if ha == "left" else (w, 0) if ha == "right" else (w / 2, w / 2)
            if bb.x0 - ex0 < fb.x0 or bb.x1 + ex1 > fb.x1 or bb.y0 < fb.y0 or bb.y1 > fb.y1:
                self.problems.append((self.pages, t.get_text()[:30], "off the page"))
            w, ha = bb.width * grow, t.get_horizontalalignment()
            dx0, dx1 = (0, w) if ha == "left" else (w, 0) if ha == "right" else (w / 2, w / 2)
            boxes.append((t.get_text(), Bbox([[bb.x0 - dx0, bb.y0], [bb.x1 + dx1, bb.y1]]), bb))
        for i in range(len(boxes)):
            for j in range(i + 1, len(boxes)):
                (ta, ga, ba), (tb_, gb, bb_) = boxes[i], boxes[j]
                if ga.overlaps(bb_) or gb.overlaps(ba):
                    self.problems.append((self.pages, ta, tb_))


def test_axis_labels_clear_the_tick_numbers():
    import matplotlib
    from ride_report import webapi
    from ride_report.fonts import find_japanese_font
    from ride_report.report import _build

    df, laps, origin = webapi._load((ROOT / "sample" / "sample_ride.csv").read_text(encoding="utf-8"))
    langs = ["en"]
    font = find_japanese_font()
    if font:
        langs.append("ja")
    for lang in langs:
        with matplotlib.rc_context({"font.family": font} if lang == "ja" else {}):
            sink = _OverlapSink()
            _build(sink, df, laps, "t", lang, None, origin)
        assert sink.pages == 9
        assert sink.problems == [], (lang, sink.problems)
        assert sink.callouts[5:] == [2, 2, 2, 2]  # each corner page: the lap and the compared lap
        assert sink.ops[5:] == [2, 2, 2, 2]
    # a long teacher name in the legends beside the graphs
    from ride_report.laps import best_lap
    t = {"df": df, "lap": best_lap(laps), "label": "長い名前のライダー2026-11-01_5_dlogLap"}
    with matplotlib.rc_context({"font.family": font} if font else {}):
        sink = _OverlapSink()
        _build(sink, df, laps, "t", "ja" if font else "en", None, origin, teacher=t)
    assert sink.problems == [], sink.problems
    # a Drogger log adds a sentence to the corner-page note (throttle drawn 0.3 s later): with the longest
    # teacher name, in both languages, the note still clears the graphs and stays on the page
    from ride_report.report import THROTTLE_LEAD_S
    dg, dl, do = webapi._load((ROOT / "sample" / "sample_ride.csv").read_text(encoding="utf-8"))
    dg.attrs["preset"] = next(k for k, v in THROTTLE_LEAD_S.items() if v)
    for lang in langs:
        with matplotlib.rc_context({"font.family": font} if lang == "ja" else {}):
            sink = _OverlapSink()
            _build(sink, dg, dl, "t", lang, None, do, teacher=dict(t, df=dg))
        assert sink.problems == [], (lang, sink.problems)
    # many laps (15 valid of 18) in the lap-time bars, numbers to 0.001 s
    import test_lap_distance as many
    df, laps, origin = webapi._load(many._csv(many.make_log([t + 0.123 for t in many.RIDER], many.RIDER_CUT)))
    with matplotlib.rc_context({"font.family": font} if font else {}):
        sink = _OverlapSink()
        _build(sink, df, laps, "t", "ja" if font else "en", None, origin)
    assert sink.problems == [], sink.problems


def test_lap_numbers_under_many_bars_stay_apart():
    """28 and 60 valid laps (made up): the lap numbers under the bars do not touch, even 30 % wider on a phone,
    in both languages; the best lap keeps its number."""
    import matplotlib
    import test_lap_distance as many
    from ride_report import webapi
    from ride_report.fonts import find_japanese_font
    from ride_report.laps import best_lap
    from ride_report.report import _build

    font = find_japanese_font()
    for n in (28, 60):
        times = [46.0 + 0.37 * ((k * 7) % 11) / 10 for k in range(n)]
        times[n // 2] = 45.5
        df, laps, origin = webapi._load(many._csv(many.make_log(times, set())))
        assert sum(l["valid"] for l in laps) == n
        for lang in ["en"] + (["ja"] if font else []):
            with matplotlib.rc_context({"font.family": font} if lang == "ja" else {}):
                sink = _LapBarsSink()
                _build(sink, df, laps, "t", lang, None, origin)
            assert sink.problems == [], (n, lang, sink.problems)
            assert str(best_lap(laps)["no"]) in sink.lap_labels, (n, sink.lap_labels)
            assert len(sink.lap_labels) >= 6  # still a scale to read


class _LapBarsSink(_OverlapSink):
    """Only the lap-time page (5th): all its texts apart, and the lap numbers drawn under the bars."""

    def savefig(self, fig):
        self.pages += 1
        if self.pages != 5:
            return
        fig.canvas.draw()
        r = fig.canvas.get_renderer()
        self._texts_apart(fig, r)
        bars = fig.axes[-1]
        lo, hi = bars.get_xlim()
        self.lap_labels = [t.get_text() for t, loc in _drawn_ticklabels(bars.xaxis)
                           if t.get_visible() and t.get_text() and lo <= loc <= hi]


def test_no_corners_no_callouts():
    ch = _lap([(0, 100), (1200, 100)])
    assert find_corners(ch) == []
    assert sector_top_speeds(ch, []) == []


class _SummarySink:
    """Only the summary page (1st): its texts, and pairs of small texts (notes) that touch when each is drawn
    20 % taller (a phone's font may sit higher or lower in its line than the one the page was laid out with)."""

    def __init__(self):
        self.pages, self.texts, self.problems = 0, [], []

    def savefig(self, fig):
        from matplotlib.text import Text
        from matplotlib.transforms import Bbox

        self.pages += 1
        if self.pages != 1:
            return
        fig.canvas.draw()
        r = fig.canvas.get_renderer()
        found = [t for t in fig.findobj(Text) if t.get_visible() and t.get_text().strip()]
        self.texts = [t.get_text() for t in found]
        # baseline-to-baseline pitch (pt) of every pair of texts drawn one above the other at the same x
        h = fig.get_figheight() * 72
        self.pitch = {(u.get_text(), v.get_text()): abs(u.get_position()[1] - v.get_position()[1]) * h
                      for u in found for v in found if u is not v and u.get_position()[0] == v.get_position()[0]}
        boxes = []
        for t in found:
            if t.get_fontsize() > 8.5:
                continue
            bb = t.get_window_extent(r)
            g = bb.height * 0.1
            boxes.append((t.get_text(), Bbox([[bb.x0, bb.y0 - g], [bb.x1, bb.y1 + g]])))
        for i in range(len(boxes)):
            for j in range(i + 1, len(boxes)):
                if boxes[i][1].overlaps(boxes[j][1]):
                    self.problems.append((boxes[i][0][:20], boxes[j][0][:20]))


def test_summary_page_cards_come_from_the_best_lap_and_its_notes_stay_apart():
    """Made-up log: a slower lap has a faster top speed and a harder stop than the best lap. The summary page's
    top speed / lateral G / decel cards show the best lap's values (named as such), not the whole log's; the
    note about a teacher without throttle and lateral G keeps its two lines apart."""
    import matplotlib
    import test_webapi as tw
    from ride_report import webapi
    from ride_report.fonts import find_japanese_font
    from ride_report.laps import best_lap
    from ride_report.report import TEXT, _build, lap_peaks

    df, laps, origin = webapi._load(tw.drogger_csv())
    best = best_lap(laps)
    other = next(l for l in laps if l["valid"] and l["no"] != best["no"])
    k = (other["i0"] + other["i1"]) // 2
    df.loc[df.index[k], "speed"] = 150.0  # a spike in the other lap only
    whole, in_best = lap_peaks(df), lap_peaks(df, best)
    assert whole[0] == 150.0 and in_best[0] < 100 and whole[2] > in_best[2]
    seg = df.iloc[best["i0"]:best["i1"] + 1]
    assert in_best[0] == seg.speed.max()

    tdf = df.drop(columns="throttle")
    tdf.attrs["no_lat_g"] = True
    teacher = {"df": tdf, "lap": best, "label": "SMR-tomin"}
    font = find_japanese_font()
    for lang in ["en"] + (["ja"] if font else []):
        T = TEXT[lang]
        with matplotlib.rc_context({"font.family": font} if lang == "ja" else {}):
            sink = _SummarySink()
            _build(sink, df, laps, "t", lang, None, origin, teacher=teacher)
        assert f"{in_best[0]:.1f} km/h" in sink.texts and "150.0 km/h" not in sink.texts, lang
        assert f"{in_best[1]:.2f} G" in sink.texts and f"{in_best[2]:.2f} G" in sink.texts, lang
        assert sink.texts.count(T["in_lap"].format(no=best["no"])) == 3, lang
        first, second = T["missing"].split("\n")
        top_line = next(t for t in sink.texts if t.startswith(first.split("{")[0]))
        assert second in sink.texts, lang  # each line a text of its own, placed at a set height
        # a set pitch, not one measured from the font (the iPhone drew them on each other)
        assert sink.pitch[(top_line, second)] >= 8 * 1.6, (lang, sink.pitch[(top_line, second)])
        assert sink.problems == [], (lang, sink.problems)

    text = json.loads(webapi.analyze(tw.drogger_csv(), json.dumps({"lang": "ja", "vehicle": tw.VEHICLE})))["text"]
    assert f"最高速（ベストラップ 周 {best['no']}）:" in text
