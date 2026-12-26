"""Robotics kinematics, CNC ballscrew drives, and servo motion profiles with Pint units.

Provides:
- Planar 2R manipulator kinematics:
  * `robot_fk_2r(L1, L2, th1, th2, prop='xy')`
  * `robot_ik_2r(L1, L2, x, y, elbow='down', prop='angles')`
- Standard Denavit-Hartenberg 4x4 homogeneous transform:
  * `dh_transform(a, alpha_deg, d, theta_deg)`
- CNC ballscrew drive mechanics:
  * `ballscrew_calc(F_axial, lead, d0, n_rpm, eta=0.90, prop='T_drive')`
- Trapezoidal servo acceleration dynamics:
  * `servo_motion_profile(J_total, omega_max_rpm, t_accel, T_load=0, prop='T_peak')`

Zero external or GPL dependencies.
"""

from __future__ import annotations

import math
from typing import Any

import numpy as np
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


def _to_rad(val: Any) -> float:
    if isinstance(val, pint.Quantity):
        return float(val.to("rad").magnitude)
    return math.radians(float(val))


def robot_fk_2r(
    L1: Any,
    L2: Any,
    th1: Any,
    th2: Any,
    prop: str = "xy",
) -> list[float] | pint.Quantity:
    """Compute forward kinematics of a planar 2R robot arm (lengths in mm/m or bare float, angles in deg or Pint).

    Args:
        L1, L2: Link lengths (Pint length or bare float in consistent units).
        th1, th2: Joint angles (Pint deg/rad or bare float in degrees).
        prop: ``'xy'`` (returns `[x, y]` in link unit), ``'x'``, ``'y'``, or ``'r'`` (reach distance).
    """
    unit_out: str | None = None
    if isinstance(L1, pint.Quantity):
        unit_out = f"{L1.units:~}"
        l1 = float(L1.magnitude)
        l2 = float(L2.to(L1.units).magnitude) if isinstance(L2, pint.Quantity) else float(L2)
    elif isinstance(L2, pint.Quantity):
        unit_out = f"{L2.units:~}"
        l2 = float(L2.magnitude)
        l1 = float(L1)
    else:
        l1 = float(L1)
        l2 = float(L2)

    if l1 <= 0 or l2 <= 0:
        raise ValueError("Robot link lengths L1 and L2 must be strictly positive.")

    q1 = _to_rad(th1)
    q2 = _to_rad(th2)
    x = l1 * math.cos(q1) + l2 * math.cos(q1 + q2)
    y = l1 * math.sin(q1) + l2 * math.sin(q1 + q2)
    r = math.hypot(x, y)

    ureg = get_ureg()
    p = str(prop).strip().lower()
    if p == "xy":
        return [round(x, 6), round(y, 6)]
    if p == "x":
        return ureg.Quantity(round(x, 6), unit_out) if unit_out else round(x, 6)
    if p == "y":
        return ureg.Quantity(round(y, 6), unit_out) if unit_out else round(y, 6)
    if p == "r":
        return ureg.Quantity(round(r, 6), unit_out) if unit_out else round(r, 6)
    raise KeyError(f"Unknown robot_fk_2r property '{prop}'. Expected 'xy', 'x', 'y', or 'r'.")


def robot_ik_2r(
    L1: Any,
    L2: Any,
    x: Any,
    y: Any,
    elbow: str = "down",
    prop: str = "angles",
) -> list[float] | pint.Quantity:
    """Compute analytical inverse kinematics `[th1_deg, th2_deg]` for a planar 2R robot arm.

    Args:
        L1, L2: Link lengths.
        x, y: Target end-effector coordinates (same length units as L1, L2).
        elbow: ``'down'`` (th2 >= 0, default) or ``'up'`` (th2 <= 0).
        prop: ``'angles'`` (returns `[th1_deg, th2_deg]`), ``'th1'`` [deg], or ``'th2'`` [deg].
    """
    if isinstance(L1, pint.Quantity):
        u = L1.units
        l1 = float(L1.magnitude)
        l2 = float(L2.to(u).magnitude) if isinstance(L2, pint.Quantity) else float(L2)
        xv = float(x.to(u).magnitude) if isinstance(x, pint.Quantity) else float(x)
        yv = float(y.to(u).magnitude) if isinstance(y, pint.Quantity) else float(y)
    else:
        l1, l2, xv, yv = float(L1), float(L2), float(x), float(y)

    if l1 <= 0 or l2 <= 0:
        raise ValueError("Robot link lengths L1 and L2 must be strictly positive.")

    r2 = xv * xv + yv * yv
    r = math.sqrt(r2)
    if r > l1 + l2 + 1e-6 or r < abs(l1 - l2) - 1e-6:
        raise ValueError(f"Target ({xv:.3f}, {yv:.3f}) with r={r:.3f} is outside 2R workspace [{abs(l1 - l2):.3f}, {l1 + l2:.3f}].")

    c2 = max(-1.0, min(1.0, (r2 - l1 * l1 - l2 * l2) / (2.0 * l1 * l2)))
    s2_abs = math.sqrt(max(0.0, 1.0 - c2 * c2))
    elb = str(elbow).strip().lower()
    s2 = -s2_abs if elb in ("up", "вверх") else s2_abs

    q2 = math.atan2(s2, c2)
    q1 = math.atan2(yv, xv) - math.atan2(l2 * s2, l1 + l2 * c2)

    th1_deg = round(math.degrees(q1), 4)
    th2_deg = round(math.degrees(q2), 4)

    ureg = get_ureg()
    p = str(prop).strip().lower()
    if p in ("angles", "deg", "both"):
        return [th1_deg, th2_deg]
    if p in ("th1", "q1"):
        return ureg.Quantity(th1_deg, "deg")
    if p in ("th2", "q2"):
        return ureg.Quantity(th2_deg, "deg")
    raise KeyError(f"Unknown robot_ik_2r property '{prop}'. Expected 'angles', 'th1', or 'th2'.")


def dh_transform(a: Any, alpha_deg: Any, d: Any, theta_deg: Any) -> np.ndarray:
    """Compute standard 4x4 Denavit-Hartenberg homogeneous transformation matrix.

    Args:
        a: Link length (bare float or Pint converted to mm if mixed).
        alpha_deg: Link twist angle (deg or Pint angle).
        d: Link offset (same unit as a).
        theta_deg: Joint angle (deg or Pint angle).
    """
    a_v = _to_unit(a, "m") if isinstance(a, pint.Quantity) else float(a)
    d_v = _to_unit(d, "m") if isinstance(d, pint.Quantity) else float(d)
    al = _to_rad(alpha_deg)
    th = _to_rad(theta_deg)

    ct, st = math.cos(th), math.sin(th)
    ca, sa = math.cos(al), math.sin(al)

    mat = np.array(
        [
            [ct, -st * ca, st * sa, a_v * ct],
            [st, ct * ca, -ct * sa, a_v * st],
            [0.0, sa, ca, d_v],
            [0.0, 0.0, 0.0, 1.0],
        ],
        dtype=float,
    )
    mat[np.abs(mat) < 1e-12] = 0.0
    return mat


def ballscrew_calc(
    F_axial: Any,
    lead: Any,
    d0: Any,
    n_rpm: Any,
    eta: Any = 0.90,
    prop: str = "T_drive",
) -> pint.Quantity:
    """Compute CNC ballscrew drive torque, linear feed velocity, drive power, and helix lead angle.

    Args:
        F_axial: Axial thrust/cutting load (Pint N/kN or bare float in N).
        lead: Screw lead / pitch per revolution (Pint mm/m or bare float in mm).
        d0: Nominal ballscrew pitch diameter (Pint mm/m or bare float in mm).
        n_rpm: Screw rotational speed (Pint rpm or bare float in rpm).
        eta: Mechanical efficiency (default 0.90).
        prop: ``T_drive`` [N*m], ``v_lin`` [mm/s], ``P_drive`` [W], or ``lead_angle`` [deg].
    """
    f_n = _to_unit(F_axial, "N") if isinstance(F_axial, pint.Quantity) else float(F_axial)
    lead_mm = _to_unit(lead, "mm") if isinstance(lead, pint.Quantity) else float(lead)
    d0_mm = _to_unit(d0, "mm") if isinstance(d0, pint.Quantity) else float(d0)
    rpm = _to_unit(n_rpm, "rpm") if isinstance(n_rpm, pint.Quantity) else float(n_rpm)
    eta_f = _to_float(eta)

    if f_n < 0 or lead_mm <= 0 or d0_mm <= 0 or rpm < 0 or not (0.0 < eta_f <= 1.0):
        raise ValueError("Invalid ballscrew parameters: require F >= 0, lead > 0, d0 > 0, n >= 0, 0 < eta <= 1.")

    lead_m = lead_mm / 1000.0
    t_drive_nm = (f_n * lead_m) / (2.0 * math.pi * eta_f)
    v_lin_mms = (lead_mm * rpm) / 60.0
    omega_rads = (2.0 * math.pi * rpm) / 60.0
    p_drive_w = t_drive_nm * omega_rads
    lead_angle_deg = math.degrees(math.atan(lead_mm / (math.pi * d0_mm)))

    ureg = get_ureg()
    pr = str(prop).strip().lower()
    if pr in ("t_drive", "t", "torque"):
        return ureg.Quantity(round(t_drive_nm, 4), "N*m")
    if pr in ("v_lin", "v", "feed"):
        return ureg.Quantity(round(v_lin_mms, 4), "mm / s")
    if pr in ("p_drive", "p", "power"):
        return ureg.Quantity(round(p_drive_w, 4), "W")
    if pr in ("lead_angle", "psi", "helix"):
        return ureg.Quantity(round(lead_angle_deg, 4), "deg")
    raise KeyError(
        f"Unknown ballscrew_calc property '{prop}'. Expected 'T_drive', 'v_lin', 'P_drive', or 'lead_angle'."
    )


def servo_motion_profile(
    J_total: Any,
    omega_max_rpm: Any,
    t_accel: Any,
    T_load: Any = 0.0,
    prop: str = "T_peak",
) -> pint.Quantity:
    """Compute trapezoidal servo motor acceleration dynamics (`alpha`, `T_accel`, `T_peak`, `P_peak`).

    Args:
        J_total: Reflected total rotor + load inertia (Pint kg*m^2 or bare float in kg*m^2).
        omega_max_rpm: Maximum motor speed (Pint rpm or bare float in rpm).
        t_accel: Ramp acceleration time (Pint s/ms or bare float in s).
        T_load: Constant external load + friction torque (Pint N*m or bare float in N*m).
        prop: ``alpha`` [rad/s^2], ``T_accel`` [N*m], ``T_peak`` [N*m], or ``P_peak`` [W].
    """
    j_si = _to_unit(J_total, "kg * m**2") if isinstance(J_total, pint.Quantity) else float(J_total)
    rpm = _to_unit(omega_max_rpm, "rpm") if isinstance(omega_max_rpm, pint.Quantity) else float(omega_max_rpm)
    t_s = _to_unit(t_accel, "s") if isinstance(t_accel, pint.Quantity) else float(t_accel)
    t_load_nm = _to_unit(T_load, "N*m") if isinstance(T_load, pint.Quantity) else float(T_load)

    if j_si <= 0 or rpm <= 0 or t_s <= 0 or t_load_nm < 0:
        raise ValueError("servo_motion_profile requires J_total > 0, omega_max_rpm > 0, t_accel > 0, T_load >= 0.")

    omega_rads = (2.0 * math.pi * rpm) / 60.0
    alpha_rads2 = omega_rads / t_s
    t_accel_nm = j_si * alpha_rads2
    t_peak_nm = t_accel_nm + t_load_nm
    p_peak_w = t_peak_nm * omega_rads

    ureg = get_ureg()
    pr = str(prop).strip().lower()
    if pr in ("alpha", "accel"):
        return ureg.Quantity(round(alpha_rads2, 4), "rad / s**2")
    if pr in ("t_accel", "t_dyn"):
        return ureg.Quantity(round(t_accel_nm, 4), "N*m")
    if pr in ("t_peak", "t_max", "peak"):
        return ureg.Quantity(round(t_peak_nm, 4), "N*m")
    if pr in ("p_peak", "p_max", "power"):
        return ureg.Quantity(round(p_peak_w, 4), "W")
    raise KeyError(
        f"Unknown servo_motion_profile property '{prop}'. Expected 'alpha', 'T_accel', 'T_peak', or 'P_peak'."
    )
