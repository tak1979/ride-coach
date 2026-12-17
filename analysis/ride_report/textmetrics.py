"""Text measuring that does not depend on FreeType's glyph outlines.

matplotlib lays out every legend, note, tick label and callout from the width / height / descent that the
renderer measures for a string, and the renderers get these from FreeType (glyph bounding boxes). On iPhone
(Pyodide in WebKit: Safari, Chrome and the Google app alike) the report pages came out as if every string
measured nothing: two-line texts drawn on one line, legend entries one line apart, axis names over the tick
numbers. Earlier, PNG pages drawn there (FreeType + Agg) had lost all their text. The same code is fine in
Chrome on a computer or on Android.

`install()` wraps the SVG, PDF and Agg renderers' measuring. When a measurement is impossible for a non-empty
string (no width or no height), it is replaced by one read straight from the font file's tables (advance
widths and each glyph's bounding box, as FreeType would give them unhinted), or, if the file cannot be read,
an estimate from the font size. Measurements that look right are kept, so nothing changes where FreeType works.
"""
import functools
import struct
import unicodedata

import matplotlib.backends.backend_agg as _agg
import matplotlib.backends.backend_pdf as _pdf
import matplotlib.backends.backend_svg as _svg
from matplotlib import font_manager

_FLAG = "_ride_report_metrics"
state = {"fallbacks": 0, "from_file": 0}


class TTFMetrics:
    """Advance widths and glyph boxes of a TrueType font (.ttf with a 'glyf' table), read with struct only."""

    def __init__(self, path):
        with open(path, "rb") as f:
            data = f.read()
        num = struct.unpack(">H", data[4:6])[0]
        tables = {}
        for i in range(num):
            tag, _, off, length = struct.unpack(">4sIII", data[12 + 16 * i: 28 + 16 * i])
            tables[tag.decode("latin-1")] = (off, length)
        self.data, self.t = data, tables
        head = tables["head"][0]
        self.upem = struct.unpack(">H", data[head + 18: head + 20])[0]
        self.loca_long = struct.unpack(">h", data[head + 50: head + 52])[0] == 1
        self.num_glyphs = struct.unpack(">H", data[tables["maxp"][0] + 4: tables["maxp"][0] + 6])[0]
        n_hm = struct.unpack(">H", data[tables["hhea"][0] + 34: tables["hhea"][0] + 36])[0]
        hm = tables["hmtx"][0]
        adv = [struct.unpack(">H", data[hm + 4 * i: hm + 4 * i + 2])[0] for i in range(n_hm)]
        self.adv = adv + [adv[-1]] * (self.num_glyphs - n_hm)
        self.cmap = self._read_cmap()

    def _read_cmap(self):
        d, base = self.data, self.t["cmap"][0]
        n = struct.unpack(">H", d[base + 2: base + 4])[0]
        subs = []
        for i in range(n):
            pid, eid, off = struct.unpack(">HHI", d[base + 4 + 8 * i: base + 12 + 8 * i])
            fmt = struct.unpack(">H", d[base + off: base + off + 2])[0]
            subs.append((fmt, pid, eid, base + off))
        cmap = {}
        for fmt, pid, eid, o in sorted(subs, key=lambda s: s[0] != 12):  # full Unicode first
            if fmt == 12:
                ngroups = struct.unpack(">I", d[o + 12: o + 16])[0]
                for g in range(ngroups):
                    start, end, gid = struct.unpack(">III", d[o + 16 + 12 * g: o + 28 + 12 * g])
                    for c in range(start, end + 1):
                        cmap.setdefault(c, gid + c - start)
            elif fmt == 4 and (pid, eid) in ((3, 1), (0, 3), (0, 4), (0, 1), (0, 0)):
                seg2 = struct.unpack(">H", d[o + 6: o + 8])[0]
                seg = seg2 // 2
                ends = struct.unpack(f">{seg}H", d[o + 14: o + 14 + seg2])
                starts = struct.unpack(f">{seg}H", d[o + 16 + seg2: o + 16 + 2 * seg2])
                deltas = struct.unpack(f">{seg}h", d[o + 16 + 2 * seg2: o + 16 + 3 * seg2])
                ro = o + 16 + 3 * seg2
                ranges = struct.unpack(f">{seg}H", d[ro: ro + seg2])
                for k in range(seg):
                    for c in range(starts[k], ends[k] + 1):
                        if c == 0xFFFF:
                            continue
                        if ranges[k] == 0:
                            gid = (c + deltas[k]) & 0xFFFF
                        else:
                            p = ro + 2 * k + ranges[k] + 2 * (c - starts[k])
                            gid = struct.unpack(">H", d[p: p + 2])[0]
                            gid = (gid + deltas[k]) & 0xFFFF if gid else 0
                        cmap.setdefault(c, gid)
        return cmap

    @functools.lru_cache(maxsize=4096)
    def glyph_box(self, gid):
        """(xMin, yMin, xMax, yMax) in font units, or None for an empty glyph (a space)."""
        d, loca = self.data, self.t["loca"][0]
        if self.loca_long:
            a, b = struct.unpack(">II", d[loca + 4 * gid: loca + 4 * gid + 8])
        else:
            a, b = (2 * x for x in struct.unpack(">HH", d[loca + 2 * gid: loca + 2 * gid + 4]))
        if b <= a:
            return None
        g = self.t["glyf"][0] + a
        return struct.unpack(">hhhh", d[g + 2: g + 10])

    def measure(self, s, size):
        """(width, height, descent) of one line at `size` (em in output units), as matplotlib's FreeType
        measuring gives them: the advance widths added up, and the box around the glyphs for the height."""
        scale = size / self.upem
        pen, x0, y0, x1, y1 = 0, None, None, None, None
        for ch in s:
            gid = self.cmap.get(ord(ch), 0)
            if gid >= self.num_glyphs:
                gid = 0
            box = self.glyph_box(gid)
            if box:
                bx0, by0, bx1, by1 = box
                x0 = pen + bx0 if x0 is None else min(x0, pen + bx0)
                x1 = pen + bx1 if x1 is None else max(x1, pen + bx1)
                y0 = by0 if y0 is None else min(y0, by0)
                y1 = by1 if y1 is None else max(y1, by1)
            pen += self.adv[gid]
        if x0 is None:
            return pen * scale, 0.0, 0.0
        # width as matplotlib's FreeType gives it: from the pen's start to its end (the advance widths),
        # widened only where a glyph reaches outside them
        return (max(pen, x1) - min(0, x0)) * scale, (y1 - y0) * scale, max(0.0, -y0 * scale)


@functools.lru_cache(maxsize=16)
def _font_file(path):
    try:
        return TTFMetrics(path) if path.lower().endswith(".ttf") else None
    except Exception:  # not a plain TrueType file: estimate instead
        return None


def estimate(s, em):
    """Without the font file: a full-width (Japanese) character is 1 em wide, others about 0.55 em."""
    width = sum(em if unicodedata.east_asian_width(c) in "WF" else 0.55 * em for c in s)
    return width, 1.0 * em, 0.22 * em


def broken(s, em, w, h):
    """The measured size is impossible for this text: narrower than 0.1 em per visible character (a real
    glyph is about 0.25 em or more) or no height at all (a lone dash or dot is still over 0.02 em high)."""
    shown = sum(1 for c in s if not c.isspace())
    return shown > 0 and (not w > 0.1 * em * shown or not h >= 0.02 * em)


def from_file(s, prop, em):
    """Measure `s` from the font file that matplotlib would use for `prop`; None if that file cannot be read."""
    try:
        path = font_manager.findfont(prop, fallback_to_default=True)
    except Exception:
        return None
    m = _font_file(path)
    return m.measure(s, em) if m else None


def _wrap(orig):
    def measure(self, s, prop, ismath):
        w, h, d = orig(self, s, prop, ismath)
        if ismath or not s:
            return w, h, d
        em = prop.get_size_in_points() * getattr(self, "dpi", 72.0) / 72.0
        if broken(s, em, w, h):
            state["fallbacks"] += 1
            got = from_file(s, prop, em)
            if got and not broken(s, em, got[0], got[1]):
                state["from_file"] += 1
                return got
            return estimate(s, em)
        return w, h, d
    measure.__wrapped__ = orig
    setattr(measure, _FLAG, True)
    return measure


RENDERERS = (_svg.RendererSVG, _pdf.RendererPdf, _agg.RendererAgg)


def install():
    """Wrap the renderers' text measuring (once)."""
    for cls in RENDERERS:
        orig = cls.get_text_width_height_descent
        if not getattr(orig, _FLAG, False):
            cls.get_text_width_height_descent = _wrap(orig)


def uninstall():
    for cls in RENDERERS:
        cur = cls.get_text_width_height_descent
        if getattr(cur, _FLAG, False):
            cls.get_text_width_height_descent = cur.__wrapped__


def status(prop=None):
    """What FreeType measures on this device, for the page's status line."""
    from matplotlib.font_manager import FontProperties
    from matplotlib.textpath import TextToPath

    prop = prop or FontProperties(size=10)
    w, h, _ = TextToPath().get_text_width_height_descent("テストlp", prop, False)
    em = prop.get_size_in_points()
    return {"freetype_ok": not broken("テストlp", em, w, h), "w": round(float(w), 2), "h": round(float(h), 2),
            "fallbacks": state["fallbacks"], "from_file": state["from_file"]}
