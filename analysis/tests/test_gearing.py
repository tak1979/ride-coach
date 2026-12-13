import sys
from pathlib import Path

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from ride_report.gearing import expected_rpm, load_json, radius_factor, resolve_kappa  # noqa: E402

REPO = ROOT.parent
VEHICLE = load_json(REPO / "vehicles" / "yz250f_2020.json")


def test_vehicle_default_is_048():
    assert resolve_kappa(VEHICLE) == 0.48
    assert resolve_kappa(VEHICLE, {"name": "x"}) == 0.48  # rider without kappa
    assert resolve_kappa(VEHICLE, {"lean_kappa": None}) == 0.48


def test_rider_overrides_vehicle():
    assert resolve_kappa(VEHICLE, {"lean_kappa": 0.32}) == 0.32


def test_neil_file_is_032():
    neil = load_json(REPO / "riders" / "neil.json")
    assert resolve_kappa(VEHICLE, neil) == 0.32
    assert neil["vehicle"] == "yz250f_2020"


def test_every_rider_file_has_no_stray_personal_keys():
    for p in (REPO / "riders").glob("*.json"):
        assert set(load_json(p)) <= {"name", "vehicle", "lean_kappa", "note"}, p.name


def test_missing_kappa_raises():
    with pytest.raises(KeyError):
        resolve_kappa({"rpm_per_kmh": [1]})


def test_upright_is_plain_k_times_speed():
    assert expected_rpm(100, 0.0, 5, VEHICLE) == pytest.approx(11000)


def test_formula_and_rider_effect():
    theta = np.arctan(1.0)  # 1 G -> 45 deg
    f48 = 1 - 0.48 * (1 - np.cos(theta))
    assert radius_factor(1.0, 0.48) == pytest.approx(f48)
    assert expected_rpm(80, 1.0, 3, VEHICLE) == pytest.approx(151 * 80 / f48)
    lo = expected_rpm(80, 1.0, 3, VEHICLE, {"lean_kappa": 0.32})
    assert lo < expected_rpm(80, 1.0, 3, VEHICLE)  # smaller kappa -> smaller rise
    assert lo == pytest.approx(151 * 80 / (1 - 0.32 * (1 - np.cos(theta))))


def test_lateral_g_sign_ignored():
    assert expected_rpm(60, -0.8, 2, VEHICLE) == pytest.approx(expected_rpm(60, 0.8, 2, VEHICLE))


def test_drivetrain_matches_rpm_per_kmh():
    """Gear/sprocket/tyre values in the vehicle file reproduce rpm_per_kmh within 4%."""
    d = VEHICLE["drivetrain"]
    for ratio, k in zip(d["gear_ratios"], VEHICLE["rpm_per_kmh"]):
        calc = 1000 / 60 * d["primary_ratio"] * ratio * d["final_rear_teeth"] / d["final_front_teeth"] / d["rear_tire_circumference_m"]
        assert calc == pytest.approx(k, rel=0.04)
