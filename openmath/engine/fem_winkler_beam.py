"""1D Euler-Bernoulli foundation beam on an elastic Winkler subgrade (FEM).

Solves the fourth-order differential equation:
    EI * d^4w/dx^4 + k_soil * w(x) = q(x)
using two-node Hermite beam elements with the consistent subgrade stiffness
matrix int_0^h k * N(x)^T N(x) dx assembled in scipy.sparse (CSR) format.
"""

from __future__ import annotations

import math
from typing import Any

import numpy as np
import pint
from scipy.sparse import lil_matrix
from scipy.sparse.linalg import spsolve

from openmath.units import get_ureg


def _to_si_length(val: Any) -> float:
    if isinstance(val, pint.Quantity):
        return float(val.to("m").magnitude)
    return float(val)


def _to_si_force(val: Any) -> float:
    if isinstance(val, pint.Quantity):
        return float(val.to("N").magnitude)
    return float(val)


def _to_si_moment(val: Any) -> float:
    if isinstance(val, pint.Quantity):
        return float(val.to("N * m").magnitude)
    return float(val)


def _to_si_udl(val: Any) -> float:
    if isinstance(val, pint.Quantity):
        return float(val.to("N / m").magnitude)
    return float(val)


def _to_si_ei(val: Any) -> float:
    if isinstance(val, pint.Quantity):
        return float(val.to("N * m**2").magnitude)
    return float(val)


def _to_si_k_line(val: Any, b_width_m: float) -> tuple[float, float]:
    """Convert subgrade stiffness to line stiffness k [N/m^2] and pressure factor [Pa/m].

    Accepts either:
    - line stiffness k = C_z * b [N/m^2 = Pa = kN/m^2] (standard 1D Winkler parameter),
    - or volumetric subgrade modulus C_z [N/m^3 = kN/m^3 = MN/m^3], automatically
      multiplied by b_width_m to form k_line = C_z * b_width_m.
    """
    if isinstance(val, pint.Quantity):
        ureg = get_ureg()
        try:
            k_line = float(val.to("N / m**2").magnitude)
            c_z = k_line / b_width_m
            return k_line, c_z
        except pint.DimensionalityError:
            c_z = float(val.to("N / m**3").magnitude)
            k_line = c_z * b_width_m
            return k_line, c_z
    k_line = float(val)
    return k_line, k_line / b_width_m


def _hermite_shapes(xi: float, h: float) -> np.ndarray:
    """Hermite cubic shape functions N(xi) on [0, 1] for [w1, theta1, w2, theta2]."""
    n1 = 1.0 - 3.0 * xi**2 + 2.0 * xi**3
    n2 = h * (xi - 2.0 * xi**2 + xi**3)
    n3 = 3.0 * xi**2 - 2.0 * xi**3
    n4 = h * (-(xi**2) + xi**3)
    return np.array([n1, n2, n3, n4], dtype=float)


def _hermite_dshapes(xi: float, h: float) -> np.ndarray:
    """First spatial derivatives dN/dx at local coordinate xi in [0, 1]."""
    dn1 = (-6.0 * xi + 6.0 * xi**2) / h
    dn2 = 1.0 - 4.0 * xi + 3.0 * xi**2
    dn3 = (6.0 * xi - 6.0 * xi**2) / h
    dn4 = -2.0 * xi + 3.0 * xi**2
    return np.array([dn1, dn2, dn3, dn4], dtype=float)


def _beam_stiffness(ei: float, h: float) -> np.ndarray:
    """4x4 Euler-Bernoulli beam element bending stiffness matrix."""
    c = ei / (h**3)
    return c * np.array(
        [
            [12.0, 6.0 * h, -12.0, 6.0 * h],
            [6.0 * h, 4.0 * h * h, -6.0 * h, 2.0 * h * h],
            [-12.0, -6.0 * h, 12.0, -6.0 * h],
            [6.0 * h, 2.0 * h * h, -6.0 * h, 4.0 * h * h],
        ],
        dtype=float,
    )


def _winkler_consistent_stiffness(k_line: float, h: float) -> np.ndarray:
    """4x4 consistent Winkler subgrade stiffness matrix int_0^h k N^T N dx."""
    c = (k_line * h) / 420.0
    return c * np.array(
        [
            [156.0, 22.0 * h, 54.0, -13.0 * h],
            [22.0 * h, 4.0 * h * h, 13.0 * h, -3.0 * h * h],
            [54.0, 13.0 * h, 156.0, -22.0 * h],
            [-13.0 * h, -3.0 * h * h, -22.0 * h, 4.0 * h * h],
        ],
        dtype=float,
    )


def _normalize_loads(loads: Any) -> list[tuple[str, tuple[Any, ...]]]:
    """Parse flexible load specifications into tagged tuples."""
    if loads is None:
        return []
    if isinstance(loads, pint.Quantity):
        raise ValueError("loads must be a list or matrix of load entries")
    if isinstance(loads, np.ndarray):
        if loads.ndim == 1:
            rows: list[Any] = [loads.tolist()]
        elif loads.ndim == 2:
            rows = loads.tolist()
        else:
            raise ValueError("loads array must be 1D or 2D")
    elif isinstance(loads, (list, tuple)):
        if len(loads) == 0:
            return []
        if isinstance(loads[0], (str, int, float, pint.Quantity)) and not isinstance(loads[0], (list, tuple, np.ndarray)):
            rows = [list(loads)]
        else:
            rows = [list(r) if isinstance(r, (list, tuple, np.ndarray)) else [r] for r in loads]
    else:
        raise ValueError("loads must be a list or 2D matrix of load definitions")

    parsed: list[tuple[str, tuple[Any, ...]]] = []
    for row in rows:
        if len(row) == 0:
            continue
        first = row[0]
        if isinstance(first, str):
            tag = first.strip().lower()
            if tag in ("point", "force", "p"):
                if len(row) < 3:
                    raise ValueError("point load requires ['point', x_pos, P]")
                parsed.append(("point", (_to_si_length(row[1]), _to_si_force(row[2]))))
            elif tag in ("udl", "dist", "distributed", "q"):
                if len(row) == 2:
                    parsed.append(("udl_full", (_to_si_udl(row[1]),)))
                elif len(row) >= 4:
                    parsed.append(("udl", (_to_si_length(row[1]), _to_si_length(row[2]), _to_si_udl(row[3]))))
                else:
                    raise ValueError("udl load requires ['udl', x1, x2, q]")
            elif tag in ("moment", "m"):
                if len(row) < 3:
                    raise ValueError("moment load requires ['moment', x_pos, M]")
                parsed.append(("moment", (_to_si_length(row[1]), _to_si_moment(row[2]))))
            else:
                raise ValueError(f"Unsupported load type '{first}'")
        elif len(row) == 2:
            # Compact [x_pos, P] shorthand
            parsed.append(("point", (_to_si_length(row[0]), _to_si_force(row[1]))))
        elif len(row) == 3:
            # Compact [x1, x2, q] shorthand for distributed load
            parsed.append(("udl", (_to_si_length(row[0]), _to_si_length(row[1]), _to_si_udl(row[2]))))
        else:
            raise ValueError(f"Unrecognized load row with {len(row)} items")
    return parsed


def _apply_udl_segment(
    f_global: np.ndarray,
    x_nodes: np.ndarray,
    x1: float,
    x2: float,
    q_val: float,
) -> None:
    """Integrate distributed load q on [x1, x2] via 3-point Gauss quadrature."""
    xa, xb = min(x1, x2), max(x1, x2)
    if xb <= xa:
        return
    # 3-point Gauss-Legendre rule on [-1, 1] integrates degree <= 5 exactly (Hermite N is degree 3)
    gp = np.array([-math.sqrt(3.0 / 5.0), 0.0, math.sqrt(3.0 / 5.0)], dtype=float)
    gw = np.array([5.0 / 9.0, 8.0 / 9.0, 5.0 / 9.0], dtype=float)
    n_elem = len(x_nodes) - 1
    for e in range(n_elem):
        el_a = float(x_nodes[e])
        el_b = float(x_nodes[e + 1])
        ov_a = max(el_a, xa)
        ov_b = min(el_b, xb)
        if ov_b <= ov_a:
            continue
        h = el_b - el_a
        seg_len = ov_b - ov_a
        fe = np.zeros(4, dtype=float)
        for pt, wt in zip(gp, gw):
            x_g = 0.5 * (ov_a + ov_b) + 0.5 * seg_len * pt
            xi = (x_g - el_a) / h
            fe += (0.5 * seg_len * wt) * q_val * _hermite_shapes(xi, h)
        dofs = [2 * e, 2 * e + 1, 2 * e + 2, 2 * e + 3]
        f_global[dofs] += fe


def fem_winkler_beam(
    L: Any,
    EI: Any,
    k_soil: Any,
    loads: Any,
    bc: str = "free_free",
    n_elem: int = 40,
    b_width: Any = 1.0,
) -> dict[str, Any]:
    """Solve a 1D foundation beam on an elastic Winkler foundation using FEM.

    Parameters
    ----------
    L : float or Quantity [m]
        Total beam length.
    EI : float or Quantity [N*m^2]
        Flexural rigidity E*I.
    k_soil : float or Quantity [N/m^2 or N/m^3]
        Winkler subgrade stiffness k = C_z * b [N/m^2 = Pa], or volumetric subgrade
        modulus C_z [N/m^3] (scaled automatically by b_width).
    loads : list or 2D matrix
        Collection of point/distributed/moment loads, e.g.:
        ``[[2.5, 350000], [7.5, 420000]]`` or ``[["point", 2.5*m, 350*kN], ["udl", 0, 10*m, 20*kN/m]]``.
    bc : str
        Boundary conditions: ``"free_free"`` (default), ``"simply_supported"``,
        ``"cantilever"``, or ``"fixed_fixed"``.
    n_elem : int
        Number of finite elements (default 40, clamped to >= 4).
    b_width : float or Quantity [m]
        Foundation footing width used to compute contact pressure p(x) = k*w/b (default 1.0 m).

    Returns
    -------
    dict
        ``x_m``, ``w_mm``, ``M_kNm``, ``Q_kN``, ``p_kPa`` (1D numpy arrays),
        ``w_max`` [mm], ``M_max`` [kN*m], ``p_max`` [kPa], ``beta`` [1/m] (Pint Quantities).
    """
    ureg = get_ureg()
    L_m = _to_si_length(L)
    EI_si = _to_si_ei(EI)
    b_m = _to_si_length(b_width)
    k_line, c_z = _to_si_k_line(k_soil, b_m)
    ne = int(round(float(n_elem.magnitude if isinstance(n_elem, pint.Quantity) else n_elem)))

    if L_m <= 0.0:
        raise ValueError("Beam length L must be positive")
    if EI_si <= 0.0:
        raise ValueError("Flexural rigidity EI must be positive")
    if k_line < 0.0:
        raise ValueError("Subgrade stiffness k_soil must be non-negative")
    if b_m <= 0.0:
        raise ValueError("Footing width b_width must be positive")
    if ne < 4:
        raise ValueError("n_elem must be at least 4")

    bc_norm = str(bc).strip().lower()
    if bc_norm not in ("free_free", "simply_supported", "cantilever", "fixed_fixed"):
        raise ValueError(f"Unsupported bc '{bc}'; use free_free, simply_supported, cantilever, or fixed_fixed")
    if bc_norm == "free_free" and k_line <= 0.0:
        raise ValueError("free_free beam requires positive k_soil > 0 for static stability")

    n_nodes = ne + 1
    n_dof = 2 * n_nodes
    x_nodes = np.linspace(0.0, L_m, n_nodes)
    h = L_m / ne

    k_beam_e = _beam_stiffness(EI_si, h)
    k_soil_e = _winkler_consistent_stiffness(k_line, h)
    k_elem = k_beam_e + k_soil_e

    K = lil_matrix((n_dof, n_dof), dtype=float)
    for e in range(ne):
        dofs = [2 * e, 2 * e + 1, 2 * e + 2, 2 * e + 3]
        for i_loc, gi in enumerate(dofs):
            for j_loc, gj in enumerate(dofs):
                K[gi, gj] += k_elem[i_loc, j_loc]

    f_vec = np.zeros(n_dof, dtype=float)
    for kind, params in _normalize_loads(loads):
        if kind == "point":
            x_p, p_val = params
            x_c = min(max(x_p, 0.0), L_m)
            e_idx = min(int(math.floor(x_c / h)), ne - 1)
            xi = (x_c - x_nodes[e_idx]) / h
            fe = p_val * _hermite_shapes(xi, h)
            dofs = [2 * e_idx, 2 * e_idx + 1, 2 * e_idx + 2, 2 * e_idx + 3]
            f_vec[dofs] += fe
        elif kind == "moment":
            x_m, m_val = params
            x_c = min(max(x_m, 0.0), L_m)
            e_idx = min(int(math.floor(x_c / h)), ne - 1)
            xi = (x_c - x_nodes[e_idx]) / h
            fe = m_val * _hermite_dshapes(xi, h)
            dofs = [2 * e_idx, 2 * e_idx + 1, 2 * e_idx + 2, 2 * e_idx + 3]
            f_vec[dofs] += fe
        elif kind == "udl_full":
            _apply_udl_segment(f_vec, x_nodes, 0.0, L_m, params[0])
        elif kind == "udl":
            _apply_udl_segment(f_vec, x_nodes, params[0], params[1], params[2])

    fixed_dofs: list[int] = []
    if bc_norm == "simply_supported":
        fixed_dofs = [0, 2 * (n_nodes - 1)]
    elif bc_norm == "cantilever":
        fixed_dofs = [0, 1]
    elif bc_norm == "fixed_fixed":
        fixed_dofs = [0, 1, 2 * (n_nodes - 1), 2 * (n_nodes - 1) + 1]

    free_dofs = np.array([d for d in range(n_dof) if d not in fixed_dofs], dtype=int)
    K_csr = K.tocsr()
    u_full = np.zeros(n_dof, dtype=float)
    u_full[free_dofs] = spsolve(K_csr[free_dofs, :][:, free_dofs], f_vec[free_dofs])

    w_m = u_full[0::2]
    # Nodal bending moment M(x) = -EI * w''(x) and shear Q(x) = -EI * w'''(x)
    # Using local bending nodal reactions f_b = K_beam_e @ u_e = [V_1, M_1_nodal, V_2, M_2_nodal]:
    # Under downward positive w, internal bending moment causing tension at bottom fiber is
    # M(x_left) = -EI * w''(0) = M_1_nodal, M(x_right) = -EI * w''(h) = -M_2_nodal.
    M_sum = np.zeros(n_nodes, dtype=float)
    M_cnt = np.zeros(n_nodes, dtype=float)
    Q_sum = np.zeros(n_nodes, dtype=float)
    Q_cnt = np.zeros(n_nodes, dtype=float)
    M_peak_abs = 0.0

    for e in range(ne):
        u_e = u_full[2 * e : 2 * e + 4]
        f_b = k_beam_e @ u_e
        m_left = float(f_b[1])
        m_right = float(-f_b[3])
        q_left = float(f_b[0])
        q_right = float(-f_b[2])
        M_sum[e] += m_left
        M_cnt[e] += 1.0
        M_sum[e + 1] += m_right
        M_cnt[e + 1] += 1.0
        Q_sum[e] += q_left
        Q_cnt[e] += 1.0
        Q_sum[e + 1] += q_right
        Q_cnt[e + 1] += 1.0
        M_peak_abs = max(M_peak_abs, abs(m_left), abs(m_right))

    M_Nm = M_sum / np.maximum(M_cnt, 1.0)
    Q_N = Q_sum / np.maximum(Q_cnt, 1.0)
    p_Pa = c_z * w_m

    w_mm = w_m * 1e3
    M_kNm = M_Nm * 1e-3
    Q_kN = Q_N * 1e-3
    p_kPa = p_Pa * 1e-3

    w_max_mm = float(np.max(np.abs(w_mm)))
    M_max_kNm = float(max(M_peak_abs * 1e-3, float(np.max(np.abs(M_kNm)))))
    p_max_kPa = float(np.max(np.abs(p_kPa)))
    beta_val = (k_line / (4.0 * EI_si)) ** 0.25 if k_line > 0.0 else 0.0

    return {
        "x_m": x_nodes,
        "w_mm": w_mm,
        "M_kNm": M_kNm,
        "Q_kN": Q_kN,
        "p_kPa": p_kPa,
        "w_max": ureg.Quantity(w_max_mm, "mm"),
        "M_max": ureg.Quantity(M_max_kNm, "kN * m"),
        "p_max": ureg.Quantity(p_max_kPa, "kPa"),
        "beta": ureg.Quantity(beta_val, "1 / m"),
        "n_elem": ne,
        "bc": bc_norm,
    }


def _extract_winkler_field(res: Any, key: str) -> Any:
    if not isinstance(res, dict) or key not in res:
        raise ValueError(f"Expected fem_winkler_beam result dict with key '{key}'")
    return res[key]


def winkler_w_max(res: Any) -> Any:
    return _extract_winkler_field(res, "w_max")


def winkler_M_max(res: Any) -> Any:
    return _extract_winkler_field(res, "M_max")


def winkler_p_max(res: Any) -> Any:
    return _extract_winkler_field(res, "p_max")


def winkler_x_m(res: Any) -> Any:
    return _extract_winkler_field(res, "x_m")


def winkler_w_mm(res: Any) -> Any:
    return _extract_winkler_field(res, "w_mm")


def winkler_M_kNm(res: Any) -> Any:
    return _extract_winkler_field(res, "M_kNm")


def winkler_Q_kN(res: Any) -> Any:
    return _extract_winkler_field(res, "Q_kN")


def winkler_p_kPa(res: Any) -> Any:
    return _extract_winkler_field(res, "p_kPa")


def make_fem_winkler_beam_builtins() -> dict[str, Any]:
    return {
        "fem_winkler_beam": fem_winkler_beam,
        "winkler_w_max": winkler_w_max,
        "winkler_M_max": winkler_M_max,
        "winkler_p_max": winkler_p_max,
        "winkler_x_m": winkler_x_m,
        "winkler_w_mm": winkler_w_mm,
        "winkler_M_kNm": winkler_M_kNm,
        "winkler_Q_kN": winkler_Q_kN,
        "winkler_p_kPa": winkler_p_kPa,
    }
