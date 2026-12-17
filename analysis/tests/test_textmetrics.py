"""Text measuring when FreeType gives nothing (as on iPhone): the layout still spaces lines and entries."""
import sys
from pathlib import Path

import matplotlib
import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
from matplotlib.font_manager import FontProperties  # noqa: E402
from matplotlib.textpath import TextToPath  # noqa: E402

from ride_report import textmetrics  # noqa: E402
from ride_report.report import _build  # noqa: E402  (installs the wrapper)

MPL_TTF = Path(matplotlib.get_data_path()) / "fonts" / "ttf"


def _zero(self, s, prop, ismath):
    return 0.0, 0.0, 0.0


@pytest.fixture
def freetype_gives_nothing(monkeypatch):
    """Every renderer's own measuring returns 0 (what the iPhone layout looked like); the wrapper on top."""
    textmetrics.uninstall()
    for cls in textmetrics.RENDERERS:
        monkeypatch.setattr(cls, "get_text_width_height_descent", _zero)
    textmetrics.install()
    yield
    textmetrics.uninstall()
    monkeypatch.undo()
    textmetrics.install()


@pytest.mark.parametrize("name", ["DejaVuSans.ttf", "DejaVuSans-Bold.ttf"])
def test_font_file_measures_like_freetype(name):
    m = textmetrics.TTFMetrics(str(MPL_TTF / name))
    prop = FontProperties(fname=str(MPL_TTF / name), size=10)
    for s in ("lp", "Hello, world", "0.5", "-80", "Max lateral G (best lap)", "1.24 G"):
        w, h, d = TextToPath().get_text_width_height_descent(s, prop, False)
        mw, mh, md = m.measure(s, 10.0)
        # FreeType adds kerning, the file reading does not: a few % on width; boxes match closely
        assert mw == pytest.approx(w, rel=0.04, abs=0.3), (s, mw, w)
        assert mh == pytest.approx(h, abs=0.3) and md == pytest.approx(d, abs=0.3), (s, mh, h, md, d)


def test_japanese_font_file_if_there_is_one():
    from matplotlib import font_manager
    ttf = [f.fname for f in font_manager.fontManager.ttflist
           if f.fname.lower().endswith(".ttf") and any(k in f.name for k in ("M PLUS", "IPA", "Takao", "Noto Sans JP"))]
    if not ttf:
        pytest.skip("no Japanese .ttf on this computer (the web page bundles M PLUS 1p)")
    m = textmetrics.TTFMetrics(ttf[0])
    prop = FontProperties(fname=ttf[0], size=10)
    for s in ("横Gピーク", "周 10", "（開度10%未満）"):
        w, h, d = TextToPath().get_text_width_height_descent(s, prop, False)
        mw, mh, md = m.measure(s, 10.0)
        assert mw == pytest.approx(w, rel=0.04, abs=0.3) and mh == pytest.approx(h, abs=0.3), (s, mw, w, mh, h)


def _legend_heights():
    """Drawn heights (px) of a one-line and a two-line legend entry text, and the gap between the entries."""
    fig = plt.figure(figsize=(6, 3))
    ax = fig.add_axes([0.1, 0.1, 0.5, 0.8])
    ax.plot([0, 1], label="one line")
    ax.plot([1, 0], label="first line\nsecond line")
    ax.plot([0, 0], label="after")
    leg = ax.legend(loc="upper left", bbox_to_anchor=(1.0, 1.0), fontsize=8)
    fig.canvas.draw()
    r = fig.canvas.get_renderer()
    one, two, after = (t.get_window_extent(r) for t in leg.get_texts())
    plt.close(fig)
    return one.height, two.height, two.y0 - after.y1


def test_layout_without_freetype_matches_layout_with_it(freetype_gives_nothing):
    one, two, gap = _legend_heights()
    assert two > 1.8 * one and gap > 0  # two lines are two lines high, and the next entry is below them
    assert textmetrics.state["from_file"] > 0  # measured from the font file, not guessed


def _report_layout(lang):
    """Every text of the made-up sample report with a teacher: (page, text, box rounded to 2 px), and the
    overlap check's findings."""
    import test_report as tr
    from matplotlib.text import Text
    from ride_report import webapi
    from ride_report.laps import best_lap

    class Sink(tr._OverlapSink):
        def __init__(self):
            super().__init__()
            self.boxes = []

        def savefig(self, fig):
            super().savefig(fig)
            r = fig.canvas.get_renderer()
            for t in fig.findobj(Text):
                if t.get_visible() and t.get_text().strip():
                    b = t.get_window_extent(r)
                    self.boxes.append((self.pages, t.get_text(), tuple(round(v / 2) for v in (b.x0, b.y0, b.x1, b.y1))))

    df, laps, origin = webapi._load((ROOT / "sample" / "sample_ride.csv").read_text(encoding="utf-8"))
    sink = Sink()
    _build(sink, df, laps, "t", lang, None, origin, teacher={"df": df, "lap": best_lap(laps), "label": "WRR-tomin"})
    return sink


def test_whole_report_without_freetype_is_laid_out_as_with_it(monkeypatch):
    """The full report (made-up sample log, with a teacher) laid out with FreeType giving nothing comes out as
    with FreeType: the same texts in nearly the same places, and no overlap that FreeType's layout does not have.
    (Whether two-line texts collapse without the wrapper depends on matplotlib's version; the page's, in
    Pyodide 0.27 = matplotlib 3.8, was checked in the browser.)"""
    good = _report_layout("en")
    textmetrics.uninstall()
    try:
        for cls in textmetrics.RENDERERS:
            monkeypatch.setattr(cls, "get_text_width_height_descent", _zero)
        textmetrics.install()
        bad = _report_layout("en")
    finally:
        textmetrics.uninstall()
        monkeypatch.undo()
        textmetrics.install()
    assert good.pages == bad.pages == 9
    assert sorted(bad.problems) == sorted(good.problems)
    assert [b[:2] for b in bad.boxes] == [b[:2] for b in good.boxes]
    # every text within 8 px (Agg at 110 dpi; 1 unit = 2 px) of where FreeType put it, or 6 % of its width;
    # a two-line text drawn on one line would be ~20 px short
    # (Agg's FreeType snaps glyph widths to the pixel grid, the font file's widths are not snapped; the
    # SVG and PDF pages are not snapped either)
    far = [(g[1][:30], g[2], b[2]) for g, b in zip(good.boxes, bad.boxes)
           if max(abs(x - y) for x, y in zip(g[2], b[2])) > max(4, 0.06 * (g[2][2] - g[2][0]))]
    assert not far, far[:10]


def test_good_measurements_are_kept():
    textmetrics.install()
    prop = FontProperties(fname=str(MPL_TTF / "DejaVuSans.ttf"), size=10)
    before = textmetrics.state["fallbacks"]
    fig = plt.figure()
    t = fig.text(0.1, 0.5, "two\nlines", fontproperties=prop)
    fig.canvas.draw()
    assert t.get_window_extent().height > 15
    plt.close(fig)
    assert textmetrics.state["fallbacks"] == before
