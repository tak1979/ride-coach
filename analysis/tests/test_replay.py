"""The chase view: copies match their manifest, and a made-up lap goes through the Python side."""
import hashlib
import json
from pathlib import Path

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parent.parent
REPO = ROOT.parent
REPLAY = ROOT / "replay3d"


def test_copied_files_match_the_manifest():
    listed = json.loads((REPLAY / "files.json").read_text(encoding="utf-8"))
    assert set(listed) == {"replay_core.py", "web_settings.json", "pose.json"}
    for name, sha in listed.items():
        # newlines normalised: git may check the files out with CRLF
        data = (REPLAY / name).read_bytes().replace(b"\r\n", b"\n")
        assert hashlib.sha256(data).hexdigest() == sha, f"{name} was edited here; export it again from the source"


def test_no_places_in_the_replay_files():
    """A latitude of Japan with many decimals would be a real place."""
    import re
    files = [*REPLAY.glob("*"), *(REPO / "web").glob("replay*"), *(REPO / "web" / "tests").glob("replay*"), Path(__file__)]
    for p in files:
        if p.is_file():
            hit = re.search(r"\b(?:3[0-9]|4[0-5])\.\d{4,}\b.{0,40}\b1[2-4]\d\.\d{4,}", p.read_text(encoding="utf-8"))
            assert not hit, f"{p.name}: {hit.group(0)}"


def made_up_course(core):
    """A square of road, one barrier and one mound, around lat 0 / lon 0."""
    tri = np.array([[[-5, -35], [5, -35], [5, 35]], [[-5, -35], [5, 35], [-5, 35]]], np.float32)
    info = dict(course_id="made-up", name="made-up", origin=dict(lat=0.0, lon=0.0), length_m=2 * np.pi * 30,
                control_line_xy=[30.0, 0.0], corners=[], attribution="", fields={})
    return core.pack_course(info, dict(ground_tri=tri, ground_color=np.full((2, 3), 88, np.uint8)))


def made_up_log():
    """Two and a half laps of a circle of 30 m at 54 km/h, 50 Hz rows with a 10 Hz GPS."""
    r, v = 30.0, 15.0
    lap_s = 2 * np.pi * r / v
    t = np.arange(0, 2.5 * lap_s, 0.02)
    gps = np.floor(t / 0.1) * 0.1
    lat, lon = (np.degrees(r * f(v * gps / r) / 6371000.0) for f in (np.sin, np.cos))
    lap = (t // lap_s).astype(int)
    ms = np.where(lap > 0, round(lap_s * 1000), 0)  # the time of a lap is written on the rows of the next one
    head = "Lap,LapTime,RunTime,Latitude,Longitude,Speed,Rpm,ThrottolePos"
    rows = [f"{a},{b},{c:.2f},{d:.8f},{e:.8f},{v * 3.6:.1f},{v * 3.6 * 180:.0f},40" for a, b, c, d, e in zip(lap, ms, t, lat, lon)]
    return "\ufeff" + "\n".join([head, *rows]) + "\n"


def test_a_made_up_lap_gives_frames(monkeypatch):
    pytest.importorskip("scipy")  # in Pyodide for the page; not needed by the analysis itself
    monkeypatch.syspath_prepend(str(REPLAY))
    import bridge
    import replay_core as core

    data = made_up_course(core)
    scene = bridge.course(data)
    assert set(scene["arrays"]) == {"ground_tri", "ground_color"}
    settings, pose = ((REPLAY / n).read_text(encoding="utf-8") for n in ("web_settings.json", "pose.json"))
    res = bridge.lap(made_up_log(), data, settings, pose)
    meta = json.loads(res["meta"])
    a = res["arrays"]
    n = meta["n"]
    assert n > 60 * 12
    for name, shape in (("cam.pos", [n, 3]), ("cam.R", [n, 9]), ("cam.K", [n, 4]), ("bikes.0.pos", [n, 2]),
                        ("bikes.0.phi", [n]), ("bikes.0.pose.torso_pitch", [n])):
        assert a[name][1] == shape, name
    with pytest.raises(ValueError, match="必要な列"):
        bridge.lap("a,b\n1,2\n", data, settings, pose)
    short = core.pack_course(dict(origin=dict(lat=0.0, lon=0.0), name="x", length_m=1.0),
                             dict(ground_tri=np.zeros((2, 3, 2), np.float32)))  # no colours
    with pytest.raises(ValueError, match="必要な内容"):
        bridge.course(short)
    with pytest.raises(ValueError, match="コースファイルではありません"):
        bridge.course(b"not a course")
