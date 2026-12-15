"""Every vehicle file: the keys the page and the analysis read, and gearing that agrees with its drivetrain."""
import sys
from pathlib import Path

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from ride_report.gearing import load_json, resolve_kappa  # noqa: E402

VEH_DIR = ROOT.parent / "vehicles"
FILES = sorted(VEH_DIR.glob("*.json"))


def test_the_four_bikes_are_there():
    assert {p.stem for p in FILES} >= {"yz250f_2020", "wr250x", "wr250r", "ktm690smcr"}


@pytest.mark.parametrize("path", FILES, ids=lambda p: p.stem)
def test_vehicle_file(path):
    v = load_json(path)
    assert {"name", "rev_limit", "shift_rpm", "rpm_per_kmh", "lean_kappa", "drivetrain", "note"} <= set(v)
    d = v["drivetrain"]
    k = np.array(v["rpm_per_kmh"], dtype=float)
    assert len(k) == len(d["gear_ratios"]) and np.all(np.diff(k) < 0)  # higher gear, fewer rpm per km/h
    assert resolve_kappa(v) == 0.48  # the provisional default for every bike (see *_sources.md)
    lo, hi = d["usable_rpm_range"]
    assert lo < hi <= v["rev_limit"] and v["shift_rpm"] <= v["rev_limit"]
    assert (VEH_DIR / f"{path.stem}_sources.md").exists()
    # step between gears = step between gear ratios, whatever the final drive and tyre (YZ250F K is measured: 3%)
    g = np.array(d["gear_ratios"], dtype=float)
    assert np.allclose(k[:-1] / k[1:], g[:-1] / g[1:], rtol=0.03)


def test_wr250x_is_computed_from_its_drivetrain():
    v = load_json(VEH_DIR / "wr250x.json")
    d = v["drivetrain"]
    k = 1000 / 60 * d["primary_ratio"] * np.array(d["gear_ratios"]) * d["final_rear_teeth"] / d["final_front_teeth"] \
        / d["rear_tire_circumference_m"]
    assert np.allclose(v["rpm_per_kmh"], k, rtol=0.005)


def test_estimates_are_marked():
    for stem in ("wr250x", "wr250r", "ktm690smcr"):
        v = load_json(VEH_DIR / f"{stem}.json")
        assert {"rev_limit", "shift_rpm", "usable_rpm_range", "lean_kappa"} <= set(v["estimated"]), stem


def test_only_yz250f_and_wr250x_for_the_analysed_run():
    """WR250R and 690 SMC R are the built-in teachers' bikes: teacher-only, not offered for the analysed run."""
    own = {p.stem for p in FILES if not load_json(p).get("teacher_only")}
    assert own == {"yz250f_2020", "wr250x"}
