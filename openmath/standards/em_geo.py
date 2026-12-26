"""Electromagnetics, RF, optics, WGS-84 geodesy, and 3D rigid-body kinematics with Pint units.

Provides:
- RF & Electromagnetics:
  * `em_skin_depth(freq, sigma=5.96e7, mu_r=1.0)` [mm]
  * `em_microstrip_z0(w, h, eps_r)` [ohm] (Hammerstad-Jensen synthesis formula)
  * `em_antenna_friis(Pt_dBm, Gt_dBi, Gr_dBi, freq, distance, prop='Pr_dBm')` [dBm / dB]
- Optics:
  * `optics_airy_resolution(wavelength, aperture)` [rad]
- WGS-84 Geodesy:
  * `geo_wgs84_distance(lat1, lon1, lat2, lon2)` [km] (Vincenty ellipsoid inverse)
  * `geo_wgs84_bearing(lat1, lon1, lat2, lon2)` [deg] (initial azimuth 0..360 deg)
- 3D Kinematics:
  * `rot_matrix_3d(axis, angle_deg)` (3x3 orthogonal rotation matrix)
  * `quaternion_mul(q1, q2)` (Hamilton product `[w, x, y, z]`)

Zero external or GPL dependencies.
"""

from __future__ import annotations

import math
from typing import Any

import numpy as np
import pint

from openmath.units import get_ureg

_MU0 = 4.0e-7 * math.pi  # H/m
_C0 = 299_792_458.0  # m/s

# WGS-84 ellipsoid constants
_WGS84_A = 6_378_137.0  # semi-major axis [m]
_WGS84_F = 1.0 / 298.257223563
_WGS84_B = _WGS84_A * (1.0 - _WGS84_F)


def _to_unit(val: Any, unit: str) -> float:
    if isinstance(val, pint.Quantity):
        return float(val.to(unit).magnitude)
    return float(val)


def _to_float(val: Any) -> float:
    if isinstance(val, pint.Quantity):
        return float(val.to_base_units().magnitude)
    return float(val)


def em_skin_depth(freq: Any, sigma: Any = 5.96e7, mu_r: Any = 1.0) -> pint.Quantity:
    """Compute electromagnetic skin depth delta [mm] in a good conductor: ``1 / sqrt(pi * f * mu0 * mu_r * sigma)``.

    Args:
        freq: Signal frequency (Pint Hz/kHz/MHz/GHz or bare float in Hz).
        sigma: Electrical conductivity [S/m] (default copper 5.96e7 S/m).
        mu_r: Relative magnetic permeability (default 1.0).
    """
    f_hz = _to_unit(freq, "Hz") if isinstance(freq, pint.Quantity) else float(freq)
    sig_sm = _to_unit(sigma, "S / m") if isinstance(sigma, pint.Quantity) else float(sigma)
    mur = _to_float(mu_r)
    if f_hz <= 0 or sig_sm <= 0 or mur <= 0:
        raise ValueError("em_skin_depth requires freq > 0, sigma > 0, and mu_r > 0.")

    delta_m = 1.0 / math.sqrt(math.pi * f_hz * _MU0 * mur * sig_sm)
    return get_ureg().Quantity(delta_m * 1000.0, "mm")


def em_microstrip_z0(w: Any, h: Any, eps_r: Any) -> pint.Quantity:
    """Compute characteristic impedance Z0 [ohm] of a microstrip transmission line (Hammerstad-Jensen).

    Args:
        w: Trace width (Pint length or mm).
        h: Dielectric substrate height (Pint length or mm).
        eps_r: Relative permittivity of the substrate (>= 1).
    """
    w_m = _to_unit(w, "m") if isinstance(w, pint.Quantity) else float(w)
    h_m = _to_unit(h, "m") if isinstance(h, pint.Quantity) else float(h)
    er = _to_float(eps_r)
    if w_m <= 0 or h_m <= 0 or er < 1.0:
        raise ValueError("em_microstrip_z0 requires w > 0, h > 0, and eps_r >= 1.")

    u = w_m / h_m
    if u < 1.0:
        eps_eff = 0.5 * (er + 1.0) + 0.5 * (er - 1.0) * ((1.0 + 12.0 / u) ** -0.5 + 0.04 * ((1.0 - u) ** 2))
        z0 = (60.0 / math.sqrt(eps_eff)) * math.log(8.0 / u + 0.25 * u)
    else:
        eps_eff = 0.5 * (er + 1.0) + 0.5 * (er - 1.0) * ((1.0 + 12.0 / u) ** -0.5)
        z0 = (120.0 * math.pi) / (math.sqrt(eps_eff) * (u + 1.393 + 0.667 * math.log(u + 1.444)))
    return get_ureg().Quantity(round(z0, 4), "ohm")


def em_antenna_friis(
    Pt_dBm: Any,
    Gt_dBi: Any,
    Gr_dBi: Any,
    freq: Any,
    distance: Any,
    prop: str = "Pr_dBm",
) -> float:
    """Compute Friis free-space link budget (`Pr_dBm` or `FSPL_dB`).

    Formula:
        ``FSPL_dB = 20 * log10(4 * pi * d * f / c0)``
        ``Pr_dBm  = Pt_dBm + Gt_dBi + Gr_dBi - FSPL_dB``
    """
    pt = _to_float(Pt_dBm)
    gt = _to_float(Gt_dBi)
    gr = _to_float(Gr_dBi)
    f_hz = _to_unit(freq, "Hz") if isinstance(freq, pint.Quantity) else float(freq)
    d_m = _to_unit(distance, "m") if isinstance(distance, pint.Quantity) else float(distance)
    if f_hz <= 0 or d_m <= 0:
        raise ValueError("em_antenna_friis requires strictly positive freq and distance.")

    fspl_db = 20.0 * math.log10((4.0 * math.pi * d_m * f_hz) / _C0)
    pr_dbm = pt + gt + gr - fspl_db

    p = str(prop).strip().lower()
    if p in ("pr_dbm", "pr", "rx"):
        return round(pr_dbm, 4)
    if p in ("fspl_db", "fspl", "loss"):
        return round(fspl_db, 4)
    raise KeyError(f"Unknown em_antenna_friis property '{prop}'. Expected 'Pr_dBm' or 'FSPL_dB'.")


def optics_airy_resolution(wavelength: Any, aperture: Any) -> pint.Quantity:
    """Compute Rayleigh / Airy disk angular resolution limit ``theta = 1.22 * lambda / D`` [rad]."""
    lam_m = _to_unit(wavelength, "m") if isinstance(wavelength, pint.Quantity) else float(wavelength)
    d_m = _to_unit(aperture, "m") if isinstance(aperture, pint.Quantity) else float(aperture)
    if lam_m <= 0 or d_m <= 0:
        raise ValueError("optics_airy_resolution requires wavelength > 0 and aperture > 0.")
    theta_rad = 1.22 * lam_m / d_m
    return get_ureg().Quantity(theta_rad, "rad")


def _to_deg(val: Any) -> float:
    if isinstance(val, pint.Quantity):
        return float(val.to("deg").magnitude)
    return float(val)


def geo_wgs84_distance(lat1: Any, lon1: Any, lat2: Any, lon2: Any) -> pint.Quantity:
    """Compute geodesic surface distance [km] on the WGS-84 ellipsoid via Vincenty's inverse formula."""
    phi1 = math.radians(_to_deg(lat1))
    phi2 = math.radians(_to_deg(lat2))
    lam1 = math.radians(_to_deg(lon1))
    lam2 = math.radians(_to_deg(lon2))

    if abs(phi1 - phi2) < 1e-12 and abs(lam1 - lam2) < 1e-12:
        return get_ureg().Quantity(0.0, "km")

    u1 = math.atan((1.0 - _WGS84_F) * math.tan(phi1))
    u2 = math.atan((1.0 - _WGS84_F) * math.tan(phi2))
    sin_u1, cos_u1 = math.sin(u1), math.cos(u1)
    sin_u2, cos_u2 = math.sin(u2), math.cos(u2)
    L = lam2 - lam1
    lam = L

    converged = False
    sin_sigma = cos_sigma = sigma = sin_alpha = cos2_alpha = cos_2sm = 0.0
    for _ in range(100):
        sin_lam, cos_lam = math.sin(lam), math.cos(lam)
        sin_sigma = math.hypot(cos_u2 * sin_lam, cos_u1 * sin_u2 - sin_u1 * cos_u2 * cos_lam)
        if sin_sigma == 0.0:
            return get_ureg().Quantity(0.0, "km")
        cos_sigma = sin_u1 * sin_u2 + cos_u1 * cos_u2 * cos_lam
        sigma = math.atan2(sin_sigma, cos_sigma)
        sin_alpha = cos_u1 * cos_u2 * sin_lam / sin_sigma
        cos2_alpha = 1.0 - sin_alpha * sin_alpha
        cos_2sm = (cos_sigma - 2.0 * sin_u1 * sin_u2 / cos2_alpha) if cos2_alpha > 1e-12 else 0.0
        C = (_WGS84_F / 16.0) * cos2_alpha * (4.0 + _WGS84_F * (4.0 - 3.0 * cos2_alpha))
        lam_prev = lam
        lam = L + (1.0 - C) * _WGS84_F * sin_alpha * (
            sigma + C * sin_sigma * (cos_2sm + C * cos_sigma * (-1.0 + 2.0 * cos_2sm * cos_2sm))
        )
        if abs(lam - lam_prev) < 1e-12:
            converged = True
            break

    if not converged:
        # Antipodal fallback: Haversine with mean Earth radius 6371.0088 km
        dphi = phi2 - phi1
        dlam = lam2 - lam1
        a = math.sin(dphi / 2.0) ** 2 + math.cos(phi1) * math.cos(phi2) * math.sin(dlam / 2.0) ** 2
        dist_km = 2.0 * 6371.0088 * math.asin(min(1.0, math.sqrt(a)))
        return get_ureg().Quantity(round(dist_km, 6), "km")

    u_sq = cos2_alpha * ((_WGS84_A ** 2 - _WGS84_B ** 2) / (_WGS84_B ** 2))
    A = 1.0 + (u_sq / 16384.0) * (4096.0 + u_sq * (-768.0 + u_sq * (320.0 - 175.0 * u_sq)))
    B = (u_sq / 1024.0) * (256.0 + u_sq * (-128.0 + u_sq * (74.0 - 47.0 * u_sq)))
    delta_sigma = B * sin_sigma * (
        cos_2sm
        + (B / 4.0)
        * (
            cos_sigma * (-1.0 + 2.0 * cos_2sm * cos_2sm)
            - (B / 6.0) * cos_2sm * (-3.0 + 4.0 * sin_sigma * sin_sigma) * (-3.0 + 4.0 * cos_2sm * cos_2sm)
        )
    )
    dist_m = _WGS84_B * A * (sigma - delta_sigma)
    return get_ureg().Quantity(round(dist_m / 1000.0, 6), "km")


def geo_wgs84_bearing(lat1: Any, lon1: Any, lat2: Any, lon2: Any) -> pint.Quantity:
    """Compute initial forward bearing (azimuth, 0..360 deg clockwise from North) from point 1 to point 2."""
    phi1 = math.radians(_to_deg(lat1))
    phi2 = math.radians(_to_deg(lat2))
    dlam = math.radians(_to_deg(lon2) - _to_deg(lon1))
    y = math.sin(dlam) * math.cos(phi2)
    x = math.cos(phi1) * math.sin(phi2) - math.sin(phi1) * math.cos(phi2) * math.cos(dlam)
    brng = (math.degrees(math.atan2(y, x)) + 360.0) % 360.0
    return get_ureg().Quantity(round(brng, 4), "deg")


def rot_matrix_3d(axis: Any, angle_deg: Any) -> np.ndarray:
    """Return a 3x3 orthogonal rotation matrix about axis ('x', 'y', or 'z') by `angle_deg`."""
    ax = str(axis).strip().lower()
    if isinstance(angle_deg, pint.Quantity):
        rad = float(angle_deg.to("rad").magnitude)
    else:
        rad = math.radians(float(angle_deg))
    c, s = math.cos(rad), math.sin(rad)

    if ax == "x":
        m = np.array([[1.0, 0.0, 0.0], [0.0, c, -s], [0.0, s, c]], dtype=float)
    elif ax == "y":
        m = np.array([[c, 0.0, s], [0.0, 1.0, 0.0], [-s, 0.0, c]], dtype=float)
    elif ax == "z":
        m = np.array([[c, -s, 0.0], [s, c, 0.0], [0.0, 0.0, 1.0]], dtype=float)
    else:
        raise KeyError(f"Unknown rotation axis '{axis}'. Expected 'x', 'y', or 'z'.")
    # Clean near-zero floating noise for crisp display
    m[np.abs(m) < 1e-12] = 0.0
    return m


def quaternion_mul(q1: Any, q2: Any) -> list[float]:
    """Multiply two quaternions ``[w, x, y, z]`` via the Hamilton product."""
    a = np.asarray(q1, dtype=float).ravel()
    b = np.asarray(q2, dtype=float).ravel()
    if a.size != 4 or b.size != 4:
        raise ValueError("quaternion_mul expects two 4-element quaternions [w, x, y, z].")
    w1, x1, y1, z1 = a
    w2, x2, y2, z2 = b
    return [
        round(float(w1 * w2 - x1 * x2 - y1 * y2 - z1 * z2), 8),
        round(float(w1 * x2 + x1 * w2 + y1 * z2 - z1 * y2), 8),
        round(float(w1 * y2 - x1 * z2 + y1 * w2 + z1 * x2), 8),
        round(float(w1 * z2 + x1 * y2 - y1 * x2 + z1 * w2), 8),
    ]
