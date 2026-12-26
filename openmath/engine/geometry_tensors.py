"""3D Stress Tensor Principal Analysis, 2D Mohr's Circle, Arbitrary Polygon Section
Properties (Green's Theorem), Parametric Spline Arc Length, and Convex Hull Area.

Built strictly on NumPy and SciPy (`scipy.interpolate.CubicSpline`,
`scipy.integrate.quad`, `scipy.spatial.ConvexHull`, BSD-3) with Pint physical-unit
support and zero GPL dependencies.

Functions:
- `principal_stresses_3d(sxx, syy, szz, txy, tyz, tzx)`
  — eigenvalues sigma1 >= sigma2 >= sigma3, tau_max, von Mises, Tresca, I1, J2,
    stress triaxiality, and principal directions (Pint stress units, default MPa).
- `mohr_circle_2d(sxx, syy, txy)`
  — center, radius, sigma1, sigma2, tau_max, principal plane angle theta_p [deg].
- `polygon_section_props(vertices_xy)`
  — exact area, centroid (xc, yc), Ix, Iy, Ixy, principal I1/I2, theta_p [deg],
    section moduli Wx/Wy, and radii of gyration ix/iy for any simple closed polygon.
- `spline_arc_length(vx, vy)` — parametric cubic spline curve arc length.
- `convex_hull_area(points_xy)` — 2D convex hull area (Pint area if input has length units).
"""

from __future__ import annotations

import math
from typing import Any

import numpy as np
import pint
from scipy import integrate as sp_integrate
from scipy import interpolate as sp_interp
from scipy import spatial as sp_spatial

from openmath.units import get_ureg


def _as_float_scalar(val: Any) -> float:
    if isinstance(val, pint.Quantity):
        return float(val.magnitude)
    if isinstance(val, np.ndarray) and val.size == 1:
        return float(val.ravel()[0])
    return float(val)


def _extract_stress_mpa(vals: tuple[Any, ...]) -> tuple[list[float], pint.Unit | None]:
    """Convert 6 (or 3) stress inputs into a consistent unit (MPa if any Pint stress is provided)."""
    first_q = next((v for v in vals if isinstance(v, pint.Quantity)), None)
    if first_q is None:
        return [_as_float_scalar(v) for v in vals], None
    ureg = get_ureg()
    target_u = ureg.MPa
    out: list[float] = []
    for v in vals:
        if isinstance(v, pint.Quantity):
            out.append(float(v.to(target_u).magnitude))
        else:
            out.append(_as_float_scalar(v))
    return out, target_u


def _extract_xy_points(points: Any, name: str) -> tuple[np.ndarray, pint.Unit | None]:
    """Extract `(N, 2)` float array and optional Pint length unit from points/vertices."""
    unit: pint.Unit | None = None
    if isinstance(points, pint.Quantity):
        unit = points.units
        raw = np.asarray(points.magnitude, dtype=float)
    else:
        obj = np.asarray(points, dtype=object)
        if obj.ndim != 2 or obj.shape[1] < 2:
            raise ValueError(f"{name} must be a 2D array of [x, y] coordinate pairs.")
        # Detect first Pint Quantity if elements carry units
        for el in obj.ravel():
            if isinstance(el, pint.Quantity):
                unit = el.units
                break
        if unit is not None:
            pts = np.zeros((obj.shape[0], 2), dtype=float)
            for i in range(obj.shape[0]):
                for j in range(2):
                    cell = obj[i, j]
                    pts[i, j] = float(cell.to(unit).magnitude) if isinstance(cell, pint.Quantity) else _as_float_scalar(cell)
            raw = pts
        else:
            raw = np.asarray([[_as_float_scalar(obj[i, 0]), _as_float_scalar(obj[i, 1])] for i in range(obj.shape[0])], dtype=float)

    if raw.ndim != 2 or raw.shape[1] < 2 or raw.shape[0] < 2:
        raise ValueError(f"{name} must have shape (N, 2) with at least 2 points.")
    return raw[:, :2].astype(float), unit


def principal_stresses_3d(
    sxx: Any,
    syy: Any,
    szz: Any,
    txy: Any,
    tyz: Any,
    tzx: Any,
    field: Any = None,
) -> Any:
    """Compute 3D principal stresses, invariants, von Mises, Tresca, and stress triaxiality."""
    ureg = get_ureg()
    vals, u_stress = _extract_stress_mpa((sxx, syy, szz, txy, tyz, tzx))
    sx, sy, sz, xy, yz, zx = vals
    u_out = u_stress if u_stress is not None else ureg.MPa

    T = np.array(
        [
            [sx, xy, zx],
            [xy, sy, yz],
            [zx, yz, sz],
        ],
        dtype=float,
    )
    eigvals, eigvecs = np.linalg.eigh(T)
    # Sort descending: sigma1 >= sigma2 >= sigma3
    order = np.argsort(eigvals)[::-1]
    s1, s2, s3 = (float(eigvals[order[0]]), float(eigvals[order[1]]), float(eigvals[order[2]]))
    dirs = eigvecs[:, order].T.tolist()

    I1 = s1 + s2 + s3
    s_mean = I1 / 3.0
    J2 = ((s1 - s2) ** 2 + (s2 - s3) ** 2 + (s3 - s1) ** 2) / 6.0
    vm = math.sqrt(max(3.0 * J2, 0.0))
    tresca = s1 - s3
    tau_max = 0.5 * tresca
    triaxiality = (s_mean / vm) if vm > 1e-12 else 0.0

    out: dict[str, Any] = {
        "kind": "principal_stresses_3d",
        "sigma1": ureg.Quantity(s1, u_out),
        "sigma2": ureg.Quantity(s2, u_out),
        "sigma3": ureg.Quantity(s3, u_out),
        "tau_max": ureg.Quantity(tau_max, u_out),
        "von_mises": ureg.Quantity(vm, u_out),
        "tresca": ureg.Quantity(tresca, u_out),
        "I1": ureg.Quantity(I1, u_out),
        "J2": ureg.Quantity(J2, u_out ** 2),
        "hydrostatic": ureg.Quantity(s_mean, u_out),
        "triaxiality": float(triaxiality),
        "principal_directions": dirs,
    }
    if field is not None and str(field).strip():
        key = str(field).strip()
        if key not in out:
            raise ValueError(f"Unknown field '{key}' for principal_stresses_3d.")
        return out[key]
    return out


def mohr_circle_2d(sxx: Any, syy: Any, txy: Any) -> dict[str, Any]:
    """Compute 2D Mohr's circle parameters, principal stresses, and principal angle [deg]."""
    ureg = get_ureg()
    vals, u_stress = _extract_stress_mpa((sxx, syy, txy))
    sx, sy, xy = vals
    u_out = u_stress if u_stress is not None else ureg.MPa

    center = 0.5 * (sx + sy)
    half_diff = 0.5 * (sx - sy)
    radius = math.hypot(half_diff, xy)
    s1 = center + radius
    s2 = center - radius
    theta_p_deg = 0.5 * math.degrees(math.atan2(2.0 * xy, sx - sy))

    return {
        "kind": "mohr_circle_2d",
        "center": ureg.Quantity(center, u_out),
        "radius": ureg.Quantity(radius, u_out),
        "sigma1": ureg.Quantity(s1, u_out),
        "sigma2": ureg.Quantity(s2, u_out),
        "tau_max": ureg.Quantity(radius, u_out),
        "theta_p": ureg.Quantity(theta_p_deg, "deg"),
    }


def polygon_section_props(vertices_xy: Any, field: Any = None) -> Any:
    """Compute exact geometric section properties of an arbitrary simple closed polygon via Green's theorem.

    Returns `area`, `xc`, `yc`, `Ix`, `Iy`, `Ixy`, `I1`, `I2`, `theta_p` [deg],
    `Wx`, `Wy`, `ix`, `iy` (preserving Pint length units if present on `vertices_xy`).
    """
    ureg = get_ureg()
    pts, u_len = _extract_xy_points(vertices_xy, "vertices_xy")
    # Drop duplicate closing vertex if explicitly provided
    if pts.shape[0] >= 2 and np.allclose(pts[0], pts[-1], atol=1e-12):
        pts = pts[:-1]
    if pts.shape[0] < 3:
        raise ValueError("polygon_section_props requires at least 3 distinct vertices.")

    x = pts[:, 0]
    y = pts[:, 1]
    xn = np.roll(x, -1)
    yn = np.roll(y, -1)
    cross = x * yn - xn * y
    signed_area = 0.5 * float(np.sum(cross))
    if abs(signed_area) <= 1e-15:
        raise ValueError("Polygon has zero area (collinear vertices).")

    # Enforce counter-clockwise orientation so moments of inertia are positive
    if signed_area < 0.0:
        pts = pts[::-1].copy()
        x = pts[:, 0]
        y = pts[:, 1]
        xn = np.roll(x, -1)
        yn = np.roll(y, -1)
        cross = x * yn - xn * y
        signed_area = -signed_area

    area = signed_area
    xc = float(np.sum((x + xn) * cross)) / (6.0 * area)
    yc = float(np.sum((y + yn) * cross)) / (6.0 * area)

    # Shift to centroidal axes for maximum numerical accuracy
    xi = x - xc
    yi = y - yc
    xin = np.roll(xi, -1)
    yin = np.roll(yi, -1)
    c_cent = xi * yin - xin * yi

    Ix = float(np.sum((yi * yi + yi * yin + yin * yin) * c_cent)) / 12.0
    Iy = float(np.sum((xi * xi + xi * xin + xin * xin) * c_cent)) / 12.0
    Ixy = float(np.sum((xi * yin + 2.0 * xi * yi + 2.0 * xin * yin + xin * yi) * c_cent)) / 24.0

    I_avg = 0.5 * (Ix + Iy)
    I_rad = math.hypot(0.5 * (Ix - Iy), Ixy)
    I1 = I_avg + I_rad
    I2 = max(0.0, I_avg - I_rad)
    theta_p_deg = 0.5 * math.degrees(math.atan2(-2.0 * Ixy, Ix - Iy))

    y_max = float(np.max(np.abs(yi)))
    x_max = float(np.max(np.abs(xi)))
    Wx = Ix / y_max if y_max > 1e-15 else 0.0
    Wy = Iy / x_max if x_max > 1e-15 else 0.0
    ix_rad = math.sqrt(max(Ix / area, 0.0))
    iy_rad = math.sqrt(max(Iy / area, 0.0))

    def _q(v: float, p: int) -> Any:
        if u_len is None:
            return float(v)
        return ureg.Quantity(float(v), u_len ** p)

    out: dict[str, Any] = {
        "kind": "polygon_section_props",
        "n_vertices": int(pts.shape[0]),
        "area": _q(area, 2),
        "xc": _q(xc, 1),
        "yc": _q(yc, 1),
        "Ix": _q(Ix, 4),
        "Iy": _q(Iy, 4),
        "Ixy": _q(Ixy, 4),
        "I1": _q(I1, 4),
        "I2": _q(I2, 4),
        "theta_p": ureg.Quantity(theta_p_deg, "deg"),
        "Wx": _q(Wx, 3),
        "Wy": _q(Wy, 3),
        "ix": _q(ix_rad, 1),
        "iy": _q(iy_rad, 1),
    }
    if field is not None and str(field).strip():
        key = str(field).strip()
        if key not in out:
            raise ValueError(f"Unknown field '{key}' for polygon_section_props.")
        return out[key]
    return out


def spline_arc_length(vx: Any, vy: Any) -> Any:
    """Compute exact arc length of a smooth parametric cubic spline through (vx, vy)."""
    ureg = get_ureg()
    u_x = vx.units if isinstance(vx, pint.Quantity) else None
    u_y = vy.units if isinstance(vy, pint.Quantity) else None
    u_len = u_x or u_y

    x_arr = np.asarray(vx.to(u_len).magnitude if (u_len and isinstance(vx, pint.Quantity)) else (vx.magnitude if isinstance(vx, pint.Quantity) else vx), dtype=float).ravel()
    y_arr = np.asarray(vy.to(u_len).magnitude if (u_len and isinstance(vy, pint.Quantity)) else (vy.magnitude if isinstance(vy, pint.Quantity) else vy), dtype=float).ravel()
    if x_arr.size != y_arr.size or x_arr.size < 2:
        raise ValueError("spline_arc_length requires matching vx and vy vectors with at least 2 points.")

    ds = np.hypot(np.diff(x_arr), np.diff(y_arr))
    if np.all(ds <= 1e-15):
        return ureg.Quantity(0.0, u_len) if u_len is not None else 0.0

    # Remove consecutive duplicate points
    keep = np.concatenate([[True], ds > 1e-15])
    x_c = x_arr[keep]
    y_c = y_arr[keep]
    if x_c.size == 2:
        L_seg = float(math.hypot(x_c[1] - x_c[0], y_c[1] - y_c[0]))
        return ureg.Quantity(L_seg, u_len) if u_len is not None else L_seg

    t = np.concatenate([[0.0], np.cumsum(np.hypot(np.diff(x_c), np.diff(y_c)))])
    cs_x = sp_interp.CubicSpline(t, x_c)
    cs_y = sp_interp.CubicSpline(t, y_c)
    dx_dt = cs_x.derivative()
    dy_dt = cs_y.derivative()

    total_len = 0.0
    for i in range(t.size - 1):
        seg_len, _ = sp_integrate.quad(
            lambda tau: math.hypot(float(dx_dt(tau)), float(dy_dt(tau))),
            float(t[i]),
            float(t[i + 1]),
            epsrel=1e-9,
        )
        total_len += float(seg_len)

    return ureg.Quantity(total_len, u_len) if u_len is not None else float(total_len)


def convex_hull_area(points_xy: Any) -> Any:
    """Compute area of the 2D convex hull of `points_xy` via `scipy.spatial.ConvexHull`."""
    ureg = get_ureg()
    pts, u_len = _extract_xy_points(points_xy, "points_xy")
    if pts.shape[0] < 3:
        raise ValueError("convex_hull_area requires at least 3 2D points.")
    hull = sp_spatial.ConvexHull(pts)
    # In 2D, scipy.spatial.ConvexHull.volume is the enclosed area
    area = float(hull.volume)
    return ureg.Quantity(area, u_len ** 2) if u_len is not None else area


def make_geometry_tensors_builtins() -> dict[str, Any]:
    """Return 3D stress tensor, 2D Mohr circle, polygon section, spline length, and hull built-ins."""
    return {
        "principal_stresses_3d": principal_stresses_3d,
        "mohr_circle_2d": mohr_circle_2d,
        "polygon_section_props": polygon_section_props,
        "spline_arc_length": spline_arc_length,
        "convex_hull_area": convex_hull_area,
    }
