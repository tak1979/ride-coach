"""Glue between web/replay-worker.js (Pyodide) and replay_core: every array goes back as raw bytes."""
import io
import json

import numpy as np
import pandas as pd

import replay_core as core

# what the page draws from the course file (the distance fields stay on the Python side)
SCENE = ("ground_tri", "ground_color", "left", "right", "barrier_box", "barrier_color", "barrier_tire",
         "terrain_quad", "terrain_color")


def _flatten(v, name, out):
    """Nested dicts and lists -> {"bikes.0.line.rear": [dtype, shape, bytes]}."""
    if isinstance(v, dict):
        for k, x in v.items():
            _flatten(x, f"{name}.{k}" if name else str(k), out)
    elif isinstance(v, list):
        for i, x in enumerate(v):
            _flatten(x, f"{name}.{i}", out)
    else:
        a = np.ascontiguousarray(v)
        out[name] = [a.dtype.name, list(a.shape), a.tobytes()]
    return out


def _check(info, arrays):
    """Everything the page and core.to_browser will take from the file is there and fits together."""
    float(info["origin"]["lat"]), float(info["origin"]["lon"]), float(info["length_m"]), str(info["name"])
    shapes = dict(ground_tri=[(3, 2), ("ground_color", (3,))], barrier_box=[(8, 3), ("barrier_color", (5, 3)), ("barrier_tire", ())],
                  terrain_quad=[(4, 3), ("terrain_color", (3,))])
    assert "ground_tri" in arrays
    for name, (shape, *others) in shapes.items():
        if name not in arrays:
            continue
        n = arrays[name].size // int(np.prod(shape))
        assert arrays[name].size == n * int(np.prod(shape))
        for other, per in others:
            assert arrays[other].size == n * int(np.prod(per)) and arrays[other].dtype == np.uint8
    for name, key in (("shift_dist", "shift"), ("line_dist", "line")):
        if name in info["arrays"]:
            g = info["fields"][key]
            float(g["res"]), float(g["unit"]), float(g["lo"][0]), float(g["lo"][1])
    assert ("line_dist" in info["arrays"]) == ("line_dir" in info["arrays"])


def course(data):
    """Check a course file and take out what is drawn."""
    info, arrays = core.read_course(data, SCENE)
    try:
        _check(info, arrays)
    except (KeyError, TypeError, AssertionError) as ex:
        raise ValueError("コースファイルに必要な内容がありません") from ex
    keep = {k: info.get(k) for k in ("course_id", "name", "attribution", "control_line_xy", "corners")}
    return dict(info=json.dumps(keep, ensure_ascii=False), arrays=_flatten(arrays, "", {}))


def _read(csv_text):
    try:
        return pd.read_csv(io.StringIO(csv_text.lstrip("\ufeff")))
    except (pd.errors.ParserError, pd.errors.EmptyDataError) as ex:
        raise ValueError("走行ログを CSV として読めません") from ex


def _answer(res):
    meta = res.pop("meta")
    return dict(meta=json.dumps(meta, ensure_ascii=False), arrays=_flatten(res, "", {}))


_own = {}  # the lap on screen: what a teacher lap is matched to


def lap(csv_text, course_data, settings_text, pose_text, lap_no=None):
    """One lap of a ride log -> the values of every frame (replay_core.to_browser)."""
    _own.clear()
    return _answer(core.to_browser(_read(csv_text), course_data, json.loads(settings_text), json.loads(pose_text), lap_no, _own))


def ghost(csv_text, course_data, settings_text, pose_text, lap_no=None, align="sector"):
    """One lap of another ride, matched to the lap made last (replay_core.to_browser_ghost)."""
    if not _own:
        raise ValueError("先に本人の周を読み込んでください")
    return _answer(core.to_browser_ghost(_own, _read(csv_text), course_data, json.loads(settings_text),
                                         json.loads(pose_text), lap_no, align))
