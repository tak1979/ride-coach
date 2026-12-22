"""The seek bar on the web page: what the analysis hands over (graph boxes per page, the lap by time)."""
import base64
import json
import re
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from ride_report import webapi  # noqa: E402
from ride_report.gearing import load_json  # noqa: E402

REPO = ROOT.parent
SAMPLE = (ROOT / "sample" / "sample_ride.csv").read_text(encoding="utf-8")
VEHICLE = load_json(REPO / "vehicles" / "yz250f_2020.json")


def run(**over):
    o = {"lang": "en", "vehicle": VEHICLE, "rider": None, "image_format": "svg"}
    o.update(over)
    return json.loads(webapi.analyze(SAMPLE, json.dumps(o)))


def axes_boxes(svg):
    """Each axes background as written in the SVG: [x0, y0(top), x1, y1(bottom)] in SVG units."""
    out = []
    for m in re.finditer(r'<g id="axes_\d+">\s*<g id="patch_\d+">\s*<path d="([^"]*)"', svg):
        pts = [tuple(float(v) for v in p) for p in re.findall(r"[ML] ([-\d.]+) ([-\d.]+)", m.group(1))]
        xs, ys = [p[0] for p in pts], [p[1] for p in pts]
        out.append([min(xs), min(ys), max(xs), max(ys)])
    return out


def test_png_has_no_scrub_data():
    assert run(image_format="png")["scrub"] is None


def test_scrub_has_the_lap_by_time_and_a_box_list_per_page():
    r = run()
    sc = r["scrub"]
    assert len(sc["pages"]) == len(r["pages"])
    ref, cmp = sc["ref"], sc["cmp"]
    for ch in (ref, cmp):
        n = len(ch["t"])
        assert n > 10 and all(len(ch[k]) == n for k in ("t", "s", "x", "y", "speed", "throttle", "ay", "ax"))
        assert all(a < b for a, b in zip(ch["t"], ch["t"][1:])) and ch["t"][0] == 0
        assert ch["len"] == ch["s"][-1]
    assert sc["colors"]["ref"].startswith("#") and sc["colors"]["cmp"].startswith("#")
    json.dumps(sc, allow_nan=False)  # JSON.parse in the browser rejects NaN


def test_pages_that_show_the_lap_carry_graph_boxes():
    pages = run()["scrub"]["pages"]
    kinds = [sorted(b["kind"] for b in p) for p in pages]
    assert kinds[0] == []                                  # the summary
    assert kinds[1] == ["map"]                             # the course map
    assert kinds[2] == ["dist"] * 3                        # speed, gap to the compared lap, throttle
    assert kinds[3] == ["dist"] * 2                        # throttle, lateral G
    assert kinds[4] == ["gg"]                              # the G-G diagram (the lap-time bars are not a time axis)
    assert all(k == ["dist", "dist", "dist", "map"] for k in kinds[5:])   # one page per corner
    assert all(b["off"] == 0 for p in pages[2:4] for b in p)
    assert all(b["off"] > 0 for p in pages[5:] for b in p if b["kind"] == "dist")   # distance from the slowest point


def test_boxes_sit_where_the_svg_draws_the_axes():
    """The seek bar's cursor is placed from these boxes, so they have to be the axes' real place in the SVG."""
    r = run()
    for svg_b64, boxes in zip(r["pages"], r["scrub"]["pages"]):
        svg = base64.b64decode(svg_b64).decode()
        vb = [float(v) for v in re.search(r'viewBox="([^"]+)"', svg).group(1).split()]
        drawn = axes_boxes(svg)
        for b in boxes:
            x0, y0, x1, y1 = b["bbox"]
            assert 0 <= x0 < x1 <= vb[2] + 0.01 and 0 <= y0 < y1 <= vb[3] + 0.01
            if b["kind"] == "dist":
                assert any(np.allclose([x0, y0, x1, y1], d, atol=0.05) for d in drawn), (b, drawn)
            assert b["xlim"][0] < b["xlim"][1] and b["ylim"][0] < b["ylim"][1]


def test_no_comparison_lap_gives_no_cmp():
    sc = run(compare={"kind": "none"})["scrub"]
    assert sc["cmp"] is None and sc["ref"]["len"] > 0
    assert [sorted(b["kind"] for b in p) for p in sc["pages"]][2] == ["dist", "dist"]


def test_rpm_is_carried_when_the_log_has_it():
    # the sample has no rpm: the series is absent, not zeros
    assert run()["scrub"]["ref"]["rpm"] is None


def test_scrub_marks_a_teacher_comparison_lap():
    cmp = run()["scrub"]["cmp"]
    assert cmp["teacher"] is False                      # the default comparison is the run's own second-fastest lap
