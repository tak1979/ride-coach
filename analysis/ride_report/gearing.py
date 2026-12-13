"""Expected engine rpm while leaning, and where the lean coefficient kappa comes from.

expected_rpm = K[gear] * speed_kmh / (1 - kappa * (1 - cos(theta))),  theta = atan(lateral_g)

kappa is looked up rider first, then vehicle: a rider file may override the
vehicle's default `lean_kappa`.
"""
import json
from pathlib import Path

import numpy as np


def load_json(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def resolve_kappa(vehicle, rider=None):
    """Rider's `lean_kappa` if set, otherwise the vehicle's. Raises if neither has one."""
    for src in (rider, vehicle):
        if src and src.get("lean_kappa") is not None:
            return float(src["lean_kappa"])
    raise KeyError("lean_kappa is set in neither the rider nor the vehicle file")


def radius_factor(lat_g, kappa):
    """Rolling-radius ratio r(theta)/r0 = 1 - kappa (1 - cos theta)."""
    theta = np.arctan(np.abs(np.asarray(lat_g, dtype=float)))
    return 1.0 - kappa * (1.0 - np.cos(theta))


def estimate_gear(rpm, speed_kmh, lat_g, vehicle, rider=None):
    """Nearest gear (1-based) for each sample: rpm/speed corrected for the lean, compared with K[gear] on a log scale."""
    k = np.asarray(vehicle["rpm_per_kmh"], dtype=float)
    ratio = np.asarray(rpm, dtype=float) / np.maximum(np.asarray(speed_kmh, dtype=float), 1.0)
    ratio = ratio * radius_factor(lat_g, resolve_kappa(vehicle, rider))
    return np.argmin(np.abs(np.log(np.maximum(ratio, 1e-3)[:, None] / k[None, :])), axis=1) + 1


def expected_rpm(speed_kmh, lat_g, gear, vehicle, rider=None):
    """Expected rpm for gear (1-based) at speed_kmh with lateral G lat_g."""
    k = float(vehicle["rpm_per_kmh"][gear - 1])
    kappa = resolve_kappa(vehicle, rider)
    return k * np.asarray(speed_kmh, dtype=float) / radius_factor(lat_g, kappa)
