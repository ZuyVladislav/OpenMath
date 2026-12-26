"""Optics, laser photonics (Gaussian beams), and fiber-optic link budgets with Pint units.

Provides:
- Thin lens imaging equation (Gaussian optics):
  `thin_lens_system(f, s_obj, h_obj=10, prop='s_img')`
- Laser Gaussian beam caustic, Rayleigh range & far-field divergence:
  `gaussian_beam_waist(w0, wavelength, z=0, prop='w_z')`
- Optical fiber link power budget (ITU-T G.652):
  `fiber_link_budget(P_tx_dBm, fiber_len_km, alpha_dB_km=0.22, n_connectors=2, n_splices=2, margin_dB=3.0, rx_sens_dBm=-24.0, prop='power_margin_dB')`

Zero external or GPL dependencies.
"""

from __future__ import annotations

import math
from typing import Any

import pint

from openmath.units import get_ureg


def _to_unit(val: Any, unit: str) -> float:
    if isinstance(val, pint.Quantity):
        return float(val.to(unit).magnitude)
    return float(val)


def _to_float(val: Any) -> float:
    if isinstance(val, pint.Quantity):
        return float(val.to_base_units().magnitude)
    return float(val)


def thin_lens_system(
    f: Any,
    s_obj: Any,
    h_obj: Any = 10.0,
    prop: str = "s_img",
) -> pint.Quantity | float | bool:
    """Compute image distance, lateral magnification, image height, and real/virtual flag for a thin lens.

    Args:
        f: Focal length (>0 converging, <0 diverging; Pint mm/cm/m or bare float in mm).
        s_obj: Object distance from lens (>0; Pint mm/cm/m or bare float in mm).
        h_obj: Object height (Pint mm/cm/m or bare float in mm, default 10 mm).
        prop: ``s_img`` [mm], ``M`` (magnification), ``h_img`` [mm], or ``is_real`` (bool).
    """
    f_mm = _to_unit(f, "mm") if isinstance(f, pint.Quantity) else float(f)
    s_mm = _to_unit(s_obj, "mm") if isinstance(s_obj, pint.Quantity) else float(s_obj)
    h_mm = _to_unit(h_obj, "mm") if isinstance(h_obj, pint.Quantity) else float(h_obj)

    if abs(f_mm) <= 1e-12 or s_mm <= 0.0:
        raise ValueError("thin_lens_system requires non-zero focal length f and positive object distance s_obj.")
    if abs(s_mm - f_mm) <= 1e-12:
        raise ValueError("Object placed at focal plane (s_obj == f): image forms at infinity.")

    s_img_mm = (f_mm * s_mm) / (s_mm - f_mm)
    mag = -s_img_mm / s_mm
    h_img_mm = mag * h_mm
    is_real = bool(s_img_mm > 0.0)

    ureg = get_ureg()
    pr = str(prop).strip().lower()
    if pr in ("s_img", "s2", "di"):
        return ureg.Quantity(round(s_img_mm, 5), "mm")
    if pr in ("m", "mag", "magnification"):
        return round(mag, 6)
    if pr in ("h_img", "hi"):
        return ureg.Quantity(round(h_img_mm, 5), "mm")
    if pr in ("is_real", "real"):
        return is_real
    raise KeyError(f"Unknown thin_lens_system property '{prop}'. Expected 's_img', 'M', 'h_img', or 'is_real'.")


def gaussian_beam_waist(
    w0: Any,
    wavelength: Any,
    z: Any = 0.0,
    prop: str = "w_z",
) -> pint.Quantity | float:
    """Compute Gaussian laser beam spot radius w(z), Rayleigh length z_R, and half-angle divergence.

    Args:
        w0: Beam waist radius at z=0 (Pint um/mm/m or bare float in um).
        wavelength: Laser wavelength lambda (Pint nm/um/m or bare float in nm).
        z: Axial distance from beam waist (Pint mm/m/um or bare float in mm, default 0).
        prop: ``w_z`` [um], ``z_R`` [mm], or ``theta_mrad`` [mrad float].
    """
    w0_m = _to_unit(w0, "m") if isinstance(w0, pint.Quantity) else float(w0) * 1e-6
    lam_m = _to_unit(wavelength, "m") if isinstance(wavelength, pint.Quantity) else float(wavelength) * 1e-9
    z_m = _to_unit(z, "m") if isinstance(z, pint.Quantity) else float(z) * 1e-3

    if w0_m <= 0.0 or lam_m <= 0.0:
        raise ValueError("gaussian_beam_waist requires strictly positive w0 and wavelength.")

    z_r_m = (math.pi * (w0_m ** 2)) / lam_m
    w_z_m = w0_m * math.sqrt(1.0 + (z_m / z_r_m) ** 2)
    theta_mrad = (lam_m / (math.pi * w0_m)) * 1000.0

    ureg = get_ureg()
    pr = str(prop).strip().lower()
    if pr in ("w_z", "wz", "w"):
        return ureg.Quantity(round(w_z_m * 1e6, 5), "um")
    if pr in ("z_r", "zr", "rayleigh"):
        return ureg.Quantity(round(z_r_m * 1e3, 5), "mm")
    if pr in ("theta_mrad", "theta", "divergence"):
        return round(theta_mrad, 5)
    raise KeyError(f"Unknown gaussian_beam_waist property '{prop}'. Expected 'w_z', 'z_R', or 'theta_mrad'.")


def fiber_link_budget(
    P_tx_dBm: Any,
    fiber_len_km: Any,
    alpha_dB_km: Any = 0.22,
    n_connectors: Any = 2,
    n_splices: Any = 2,
    margin_dB: Any = 3.0,
    rx_sens_dBm: Any = -24.0,
    prop: str = "power_margin_dB",
) -> float | bool:
    """Compute optical fiber transmission link loss, received power, power margin, and feasibility.

    Args:
        P_tx_dBm: Transmitter launch power [dBm].
        fiber_len_km: Fiber cable length (Pint km/m or bare float in km).
        alpha_dB_km: Fiber attenuation coefficient [dB/km] (default 0.22 at 1550 nm).
        n_connectors: Number of optical connectors (0.5 dB/connector).
        n_splices: Number of fusion splices (0.1 dB/splice).
        margin_dB: Required system safety margin [dB] (default 3.0 dB).
        rx_sens_dBm: Receiver sensitivity threshold [dBm] (default -24.0 dBm).
        prop: ``loss_total_dB``, ``P_rx_dBm``, ``power_margin_dB``, or ``ok`` (bool).
    """
    p_tx = _to_float(P_tx_dBm)
    l_km = _to_unit(fiber_len_km, "km") if isinstance(fiber_len_km, pint.Quantity) else float(fiber_len_km)
    alpha = _to_float(alpha_dB_km)
    n_c = int(round(_to_float(n_connectors)))
    n_s = int(round(_to_float(n_splices)))
    m_db = _to_float(margin_dB)
    rx_s = _to_float(rx_sens_dBm)

    if l_km < 0 or alpha < 0 or n_c < 0 or n_s < 0 or m_db < 0:
        raise ValueError("fiber_link_budget requires non-negative length, attenuation, counts, and margin.")

    loss_tot = alpha * l_km + 0.5 * n_c + 0.1 * n_s
    p_rx = p_tx - loss_tot
    power_margin = p_rx - rx_s - m_db
    is_ok = bool(power_margin >= 0.0)

    pr = str(prop).strip().lower()
    if pr in ("loss_total_db", "loss"):
        return round(loss_tot, 4)
    if pr in ("p_rx_dbm", "p_rx"):
        return round(p_rx, 4)
    if pr in ("power_margin_db", "margin"):
        return round(power_margin, 4)
    if pr == "ok":
        return is_ok
    raise KeyError(
        f"Unknown fiber_link_budget property '{prop}'. Expected 'loss_total_dB', 'P_rx_dBm', 'power_margin_dB', or 'ok'."
    )
