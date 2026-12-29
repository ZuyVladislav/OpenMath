"""2D Continuum Steady-State Thermal Finite Element Method (Constant Strain / Linear Triangle)
with Dirichlet temperature boundary conditions, Robin convective heat transfer boundaries,
internal volumetric heat generation, and Pint physical-unit support.

Built strictly on NumPy and SciPy (`scipy.sparse`, `scipy.sparse.linalg.spsolve`, BSD-3)
with zero GPL dependencies.

Functions:
- `fem_thermal_2d(nodes, elements, k_thermal, thickness, bc_temp, q_gen=0, bc_conv=None)`
  — assemble global thermal conductance matrix `K` and heat load vector `f`, solve nodal
    temperatures `T [degC]`, compute element heat-flux vectors `(qx, qy)` and `|q| [W/m^2]`.
- `fem_thermal_t_max(res)` — maximum nodal temperature as Pint Quantity (`degC`)
- `fem_thermal_t_min(res)` — minimum nodal temperature as Pint Quantity (`degC`)
- `fem_thermal_flux_max(res)` — maximum element heat flux magnitude as Pint Quantity (`W/m^2`)
"""

from __future__ import annotations

import math
from typing import Any

import numpy as np
import pint
from scipy import sparse as sp_sparse
from scipy.sparse import linalg as sp_spla

from openmath.engine.fem_plate_2d import _edge_node_indices
from openmath.engine.fem_structural import _as_int, _as_si, _extract_rows
from openmath.units import get_ureg


def _as_temp_c(val: Any) -> float:
    """Convert a temperature value (plain number assumed degC, or Pint degC/K/degF) to degC."""
    if isinstance(val, pint.Quantity):
        try:
            return float(val.to("degC").magnitude)
        except Exception:
            try:
                return float(val.to("kelvin").magnitude) - 273.15
            except Exception:
                return float(val.magnitude)
    return float(val)


def _as_k_thermal(val: Any) -> float:
    """Convert thermal conductivity to W / (m * K)."""
    if isinstance(val, pint.Quantity):
        return float(val.to("W / (m * K)").magnitude)
    return float(val)


def _as_h_conv(val: Any) -> float:
    """Convert convective heat transfer coefficient to W / (m^2 * K)."""
    if isinstance(val, pint.Quantity):
        return float(val.to("W / (m**2 * K)").magnitude)
    return float(val)


def _as_q_gen(val: Any) -> float:
    """Convert volumetric heat generation rate to W / m^3."""
    if isinstance(val, pint.Quantity):
        if val.dimensionless:
            return float(val.to("dimensionless").magnitude)
        return float(val.to("W / m**3").magnitude)
    return float(val)


def _make_fem_thermal_2d_builtins(origin: int = 0) -> dict[str, Any]:
    ureg = get_ureg()

    def fem_thermal_2d(
        nodes: Any,
        elements: Any,
        k_thermal: Any,
        thickness: Any,
        bc_temp: Any,
        q_gen: Any = 0.0,
        bc_conv: Any = None,
    ) -> dict[str, Any]:
        """Solve 2D steady-state heat conduction on linear triangular (CST) finite elements.

        Parameters
        ----------
        nodes : `(N, 2)` node coordinates `[x, y]` (`m` or Pint length)
        elements : `(M, 3)` triangle vertex node indices `[i, j, k]`
        k_thermal : isotropic thermal conductivity (`W/(m*K)` or Pint Quantity)
        thickness : out-of-plane thickness (`m` or Pint length, e.g. `10 * mm`)
        bc_temp : list/matrix of Dirichlet temperature BCs:
                  - edge preset `["left"|"right"|"top"|"bottom", T_val]`
                  - nodal entry `[node_idx, T_val]` (`degC` or Pint temperature)
        q_gen : uniform volumetric heat generation (`W/m^3` or Pint Quantity, default `0`)
        bc_conv : optional list/matrix of Robin convective BCs:
                  - edge preset `["left"|"right"|"top"|"bottom", h_conv, T_inf]`
                  - segment entry `[node_i, node_j, h_conv, T_inf]`
        """
        node_rows = _extract_rows(nodes)
        n_nodes = len(node_rows)
        if n_nodes < 3:
            raise ValueError("fem_thermal_2d requires at least 3 nodes.")
        coords = np.zeros((n_nodes, 2), dtype=float)
        for idx, row in enumerate(node_rows):
            if len(row) < 2:
                raise ValueError(f"Node row {idx} must have [x, y] coordinates.")
            coords[idx, 0] = _as_si(row[0], "m")
            coords[idx, 1] = _as_si(row[1], "m")

        elem_rows = _extract_rows(elements)
        n_elems = len(elem_rows)
        if n_elems < 1:
            raise ValueError("fem_thermal_2d requires at least 1 triangular element.")

        k_si = _as_k_thermal(k_thermal)
        t_si = _as_si(thickness, "m")
        q_si = _as_q_gen(q_gen)
        if k_si <= 0.0 or t_si <= 0.0:
            raise ValueError("fem_thermal_2d requires positive thermal conductivity k_thermal and thickness.")

        rows_k: list[int] = []
        cols_k: list[int] = []
        vals_k: list[float] = []
        f_vec = np.zeros(n_nodes, dtype=float)
        elem_conn: list[list[int]] = []
        elem_B: list[np.ndarray] = []

        for e_idx, row in enumerate(elem_rows):
            if len(row) < 3:
                raise ValueError(f"Element {e_idx} must have 3 node indices [i, j, k].")
            n1 = _as_int(row[0]) - origin
            n2 = _as_int(row[1]) - origin
            n3 = _as_int(row[2]) - origin
            if not (0 <= n1 < n_nodes and 0 <= n2 < n_nodes and 0 <= n3 < n_nodes):
                raise ValueError(f"Element {e_idx} node indices out of range (ORIGIN={origin}).")

            x1, y1 = coords[n1, 0], coords[n1, 1]
            x2, y2 = coords[n2, 0], coords[n2, 1]
            x3, y3 = coords[n3, 0], coords[n3, 1]
            det2 = (x2 - x1) * (y3 - y1) - (x3 - x1) * (y2 - y1)
            if det2 < 0.0:
                n2, n3 = n3, n2
                x2, y2, x3, y3 = x3, y3, x2, y2
                det2 = -det2
            area = 0.5 * det2
            if area <= 1e-18:
                raise ValueError(f"Element {e_idx} is degenerate (zero area).")

            # Gradient matrix B (2 x 3): [dN/dx; dN/dy]
            b1, b2, b3 = y2 - y3, y3 - y1, y1 - y2
            c1, c2, c3 = x3 - x2, x1 - x3, x2 - x1
            B = (1.0 / (2.0 * area)) * np.array(
                [
                    [b1, b2, b3],
                    [c1, c2, c3],
                ],
                dtype=float,
            )
            Ke = (k_si * t_si * area) * (B.T @ B)
            dofs = (n1, n2, n3)
            for a_i in range(3):
                for b_j in range(3):
                    rows_k.append(dofs[a_i])
                    cols_k.append(dofs[b_j])
                    vals_k.append(float(Ke[a_i, b_j]))

            if abs(q_si) > 0.0:
                fq_node = (q_si * t_si * area) / 3.0
                f_vec[n1] += fq_node
                f_vec[n2] += fq_node
                f_vec[n3] += fq_node

            elem_conn.append([n1, n2, n3])
            elem_B.append(B)

        # Robin convective boundary conditions: K_c += (h * t * L / 6) * [[2, 1], [1, 2]], f_c += (h * t * L * T_inf / 2) * [1, 1]
        if bc_conv is not None:
            conv_rows = _extract_rows(bc_conv)
            for c_row in conv_rows:
                if len(c_row) < 3:
                    raise ValueError("Each bc_conv row must be [edge_name, h, T_inf] or [node_i, node_j, h, T_inf].")
                if isinstance(c_row[0], str):
                    e_nodes = _edge_node_indices(coords, c_row[0])
                    h_si = _as_h_conv(c_row[1])
                    t_inf_c = _as_temp_c(c_row[2])
                    seg_pairs = list(zip(e_nodes[:-1], e_nodes[1:]))
                else:
                    if len(c_row) < 4:
                        raise ValueError("Nodal bc_conv row must be [node_i, node_j, h, T_inf].")
                    ni = _as_int(c_row[0]) - origin
                    nj = _as_int(c_row[1]) - origin
                    if not (0 <= ni < n_nodes and 0 <= nj < n_nodes):
                        raise ValueError(f"bc_conv node indices ({ni}, {nj}) out of range.")
                    h_si = _as_h_conv(c_row[2])
                    t_inf_c = _as_temp_c(c_row[3])
                    seg_pairs = [(ni, nj)]

                if h_si < 0.0:
                    raise ValueError(f"Convective heat transfer coefficient must be non-negative, got {h_si}.")
                for ni, nj in seg_pairs:
                    seg_len = float(math.hypot(coords[nj, 0] - coords[ni, 0], coords[nj, 1] - coords[ni, 1]))
                    if seg_len <= 1e-15:
                        continue
                    kc = h_si * t_si * seg_len / 6.0
                    rows_k.extend([ni, ni, nj, nj])
                    cols_k.extend([ni, nj, ni, nj])
                    vals_k.extend([2.0 * kc, kc, kc, 2.0 * kc])
                    fc = h_si * t_si * seg_len * t_inf_c / 2.0
                    f_vec[ni] += fc
                    f_vec[nj] += fc

        # Parse Dirichlet temperature boundary conditions
        dirichlet: dict[int, float] = {}
        if bc_temp is not None:
            temp_rows = _extract_rows(bc_temp)
            for t_row in temp_rows:
                if len(t_row) < 2:
                    raise ValueError("Each bc_temp row must be [edge_name, T_val] or [node_idx, T_val].")
                t_val_c = _as_temp_c(t_row[1])
                if isinstance(t_row[0], str):
                    for nid in _edge_node_indices(coords, t_row[0]):
                        dirichlet[nid] = t_val_c
                else:
                    nid = _as_int(t_row[0]) - origin
                    if not (0 <= nid < n_nodes):
                        raise ValueError(f"bc_temp node index {nid} out of range.")
                    dirichlet[nid] = t_val_c

        if not dirichlet and bc_conv is None:
            raise ValueError("fem_thermal_2d requires at least one Dirichlet temperature or convective BC.")

        K_mat = sp_sparse.coo_matrix((vals_k, (rows_k, cols_k)), shape=(n_nodes, n_nodes)).tocsc()

        if dirichlet:
            fixed_mask = np.zeros(n_nodes, dtype=bool)
            T_fixed = np.zeros(n_nodes, dtype=float)
            for nid, tv in dirichlet.items():
                fixed_mask[nid] = True
                T_fixed[nid] = tv
            free_dofs = np.where(~fixed_mask)[0]
            T_sol = T_fixed.copy()
            if len(free_dofs) > 0:
                rhs_free = f_vec[free_dofs] - K_mat[free_dofs, :] @ T_fixed
                K_ff = K_mat[free_dofs, :][:, free_dofs].tocsc()
                T_free = sp_spla.spsolve(K_ff, rhs_free)
                if not np.all(np.isfinite(T_free)):
                    raise ValueError("Thermal stiffness matrix is singular; check mesh connectivity and BCs.")
                T_sol[free_dofs] = T_free
        else:
            T_sol = sp_spla.spsolve(K_mat, f_vec)
            if not np.all(np.isfinite(T_sol)):
                raise ValueError("Thermal stiffness matrix is singular; check convective BCs and mesh.")

        # Compute element average temperatures and heat flux vectors q = -k * grad(T) [W/m^2]
        elem_temp: list[float] = []
        flux_x: list[float] = []
        flux_y: list[float] = []
        flux_mag: list[float] = []
        for (n1, n2, n3), B in zip(elem_conn, elem_B):
            t_e = np.array([T_sol[n1], T_sol[n2], T_sol[n3]], dtype=float)
            elem_temp.append(float(np.mean(t_e)))
            grad_t = B @ t_e
            qx = float(-k_si * grad_t[0])
            qy = float(-k_si * grad_t[1])
            qm = float(math.hypot(qx, qy))
            flux_x.append(qx)
            flux_y.append(qy)
            flux_mag.append(qm)

        t_min = float(np.min(T_sol))
        t_max = float(np.max(T_sol))
        q_max = float(max(flux_mag)) if flux_mag else 0.0

        return {
            "kind": "fem_thermal_2d",
            "n_nodes": n_nodes,
            "n_elements": n_elems,
            "k_thermal": k_si,
            "thickness": t_si,
            "q_gen": q_si,
            "nodes": coords.tolist(),
            "elements": elem_conn,
            "temperature": [float(v) for v in T_sol.tolist()],
            "elem_temp": elem_temp,
            "t_min": t_min,
            "t_max": t_max,
            "flux_x": flux_x,
            "flux_y": flux_y,
            "flux_mag": flux_mag,
            "flux_max": q_max,
        }

    def fem_thermal_t_max(res: Any) -> pint.Quantity:
        """Return maximum nodal temperature from a `fem_thermal_2d` result dict (`degC`)."""
        if not isinstance(res, dict) or "t_max" not in res:
            raise TypeError("fem_thermal_t_max expects a result dict from fem_thermal_2d(...).")
        return ureg.Quantity(float(res["t_max"]), "degC")

    def fem_thermal_t_min(res: Any) -> pint.Quantity:
        """Return minimum nodal temperature from a `fem_thermal_2d` result dict (`degC`)."""
        if not isinstance(res, dict) or "t_min" not in res:
            raise TypeError("fem_thermal_t_min expects a result dict from fem_thermal_2d(...).")
        return ureg.Quantity(float(res["t_min"]), "degC")

    def fem_thermal_flux_max(res: Any) -> pint.Quantity:
        """Return maximum element heat flux magnitude from a `fem_thermal_2d` result dict (`W/m^2`)."""
        if not isinstance(res, dict) or "flux_max" not in res:
            raise TypeError("fem_thermal_flux_max expects a result dict from fem_thermal_2d(...).")
        return ureg.Quantity(float(res["flux_max"]), "W / m**2")

    def fem_thermal_2d_q8(
        nodes: Any,
        elements: Any,
        k_thermal: Any,
        thickness: Any,
        bc_temp: Any,
        q_gen: Any = 0.0,
        bc_conv: Any = None,
    ) -> dict[str, Any]:
        """Solve 2D steady-state heat conduction on 8-node quadratic Serendipity (Q8) elements.

        Supports Dirichlet temperatures, volumetric heat generation `q_gen`, and Robin convective
        boundaries `bc_conv` integrated consistently via 3-point Gauss quadrature (NAFEMS T4 < 0.2%).
        """
        node_rows = _extract_rows(nodes)
        n_nodes = len(node_rows)
        if n_nodes < 8:
            raise ValueError("fem_thermal_2d_q8 requires at least 8 nodes.")
        coords = np.zeros((n_nodes, 2), dtype=float)
        for idx, row in enumerate(node_rows):
            coords[idx, 0] = _as_si(row[0], "m")
            coords[idx, 1] = _as_si(row[1], "m")

        elem_rows = _extract_rows(elements)
        n_elems = len(elem_rows)
        if n_elems < 1:
            raise ValueError("fem_thermal_2d_q8 requires at least 1 Q8 element.")

        k_si = _as_k_thermal(k_thermal)
        t_si = _as_si(thickness, "m")
        q_si = _as_q_gen(q_gen)
        if k_si <= 0.0 or t_si <= 0.0:
            raise ValueError("fem_thermal_2d_q8 requires positive k_thermal and thickness.")

        gp3_xi = (-math.sqrt(3.0 / 5.0), 0.0, math.sqrt(3.0 / 5.0))
        gp3_w = (5.0 / 9.0, 8.0 / 9.0, 5.0 / 9.0)

        def _q8_N(xi: float, eta: float) -> tuple[np.ndarray, np.ndarray]:
            N = np.array(
                [
                    0.25 * (1.0 - xi) * (1.0 - eta) * (-xi - eta - 1.0),
                    0.25 * (1.0 + xi) * (1.0 - eta) * (xi - eta - 1.0),
                    0.25 * (1.0 + xi) * (1.0 + eta) * (xi + eta - 1.0),
                    0.25 * (1.0 - xi) * (1.0 + eta) * (-xi + eta - 1.0),
                    0.5 * (1.0 - xi * xi) * (1.0 - eta),
                    0.5 * (1.0 + xi) * (1.0 - eta * eta),
                    0.5 * (1.0 - xi * xi) * (1.0 + eta),
                    0.5 * (1.0 - xi) * (1.0 - eta * eta),
                ],
                dtype=float,
            )
            dN = np.array(
                [
                    [
                        0.25 * (1.0 - eta) * (2.0 * xi + eta),
                        0.25 * (1.0 - eta) * (2.0 * xi - eta),
                        0.25 * (1.0 + eta) * (2.0 * xi + eta),
                        0.25 * (1.0 + eta) * (2.0 * xi - eta),
                        -xi * (1.0 - eta),
                        0.5 * (1.0 - eta * eta),
                        -xi * (1.0 + eta),
                        -0.5 * (1.0 - eta * eta),
                    ],
                    [
                        0.25 * (1.0 - xi) * (xi + 2.0 * eta),
                        0.25 * (1.0 + xi) * (-xi + 2.0 * eta),
                        0.25 * (1.0 + xi) * (xi + 2.0 * eta),
                        0.25 * (1.0 - xi) * (-xi + 2.0 * eta),
                        -0.5 * (1.0 - xi * xi),
                        -eta * (1.0 + xi),
                        0.5 * (1.0 - xi * xi),
                        -eta * (1.0 - xi),
                    ],
                ],
                dtype=float,
            )
            return N, dN

        rows_k: list[int] = []
        cols_k: list[int] = []
        vals_k: list[float] = []
        f_vec = np.zeros(n_nodes, dtype=float)
        elem_conn: list[list[int]] = []

        for e_idx, row in enumerate(elem_rows):
            if len(row) != 8:
                raise ValueError(f"Q8 thermal element {e_idx} must have 8 nodes.")
            conn = [_as_int(v) - origin for v in row]
            xe = coords[conn]
            ke = np.zeros((8, 8), dtype=float)
            fe = np.zeros(8, dtype=float)
            for xi, wx in zip(gp3_xi, gp3_w):
                for eta, wy in zip(gp3_xi, gp3_w):
                    N, dN_nat = _q8_N(xi, eta)
                    J = dN_nat @ xe
                    detJ = float(J[0, 0] * J[1, 1] - J[0, 1] * J[1, 0])
                    if detJ <= 1e-18:
                        raise ValueError(f"Q8 thermal element {e_idx} has non-positive Jacobian.")
                    invJ = np.array([[J[1, 1], -J[0, 1]], [-J[1, 0], J[0, 0]]], dtype=float) / detJ
                    B = invJ @ dN_nat  # (2, 8)
                    w_vol = wx * wy * detJ * t_si
                    ke += (k_si * w_vol) * (B.T @ B)
                    if q_si != 0.0:
                        fe += (q_si * w_vol) * N
            for a_i, na in enumerate(conn):
                f_vec[na] += float(fe[a_i])
                for b_j, nb in enumerate(conn):
                    rows_k.append(na)
                    cols_k.append(nb)
                    vals_k.append(float(ke[a_i, b_j]))
            elem_conn.append(conn)

        # Robin convective boundaries on quadratic 3-node boundary segments
        if bc_conv:
            for row in _extract_rows(bc_conv):
                if len(row) < 3:
                    continue
                if isinstance(row[0], str):
                    e_nodes = _edge_node_indices(coords, row[0])
                    h_si = _as_h_conv(row[1])
                    t_inf = _as_temp_c(row[2])
                    if len(e_nodes) >= 3 and (len(e_nodes) % 2 == 1):
                        for s_idx in range((len(e_nodes) - 1) // 2):
                            seg = [e_nodes[2 * s_idx], e_nodes[2 * s_idx + 1], e_nodes[2 * s_idx + 2]]
                            xs_seg = coords[seg]
                            for s_gp, w_gp in zip(gp3_xi, gp3_w):
                                N1d = np.array([0.5 * s_gp * (s_gp - 1.0), 1.0 - s_gp * s_gp, 0.5 * s_gp * (s_gp + 1.0)])
                                dN1d = np.array([s_gp - 0.5, -2.0 * s_gp, s_gp + 0.5])
                                ds = math.hypot(float(np.dot(dN1d, xs_seg[:, 0])), float(np.dot(dN1d, xs_seg[:, 1])))
                                w_c = h_si * t_si * ds * w_gp
                                for a_i, na in enumerate(seg):
                                    f_vec[na] += w_c * float(N1d[a_i]) * t_inf
                                    for b_j, nb in enumerate(seg):
                                        rows_k.append(na)
                                        cols_k.append(nb)
                                        vals_k.append(w_c * float(N1d[a_i] * N1d[b_j]))

        K_full = sp_sparse.coo_matrix((vals_k, (rows_k, cols_k)), shape=(n_nodes, n_nodes)).tocsc()

        # Dirichlet temperature BCs
        fixed_T: dict[int, float] = {}
        for row in _extract_rows(bc_temp):
            if len(row) < 2:
                continue
            tv = _as_temp_c(row[1])
            if isinstance(row[0], str):
                for ni in _edge_node_indices(coords, row[0]):
                    fixed_T[ni] = tv
            else:
                ni = _as_int(row[0]) - origin
                fixed_T[ni] = tv

        if not fixed_T:
            raise ValueError("fem_thermal_2d_q8 requires at least one Dirichlet temperature BC.")

        fixed_idx = np.array(sorted(fixed_T.keys()), dtype=int)
        fixed_vals = np.array([fixed_T[i] for i in fixed_idx], dtype=float)
        free_idx = np.array([i for i in range(n_nodes) if i not in fixed_T], dtype=int)
        T_sol = np.zeros(n_nodes, dtype=float)
        T_sol[fixed_idx] = fixed_vals
        if free_idx.size > 0:
            rhs_free = f_vec[free_idx] - K_full[free_idx, :][:, fixed_idx].dot(fixed_vals)
            T_sol[free_idx] = sp_spla.spsolve(K_full[free_idx, :][:, free_idx], rhs_free)

        return {
            "kind": "fem_thermal_2d_q8",
            "n_nodes": n_nodes,
            "n_elements": n_elems,
            "k_thermal": k_si,
            "thickness": t_si,
            "q_gen": q_si,
            "nodes": coords.tolist(),
            "elements": elem_conn,
            "temperature": [float(v) for v in T_sol.tolist()],
            "t_min": float(np.min(T_sol)),
            "t_max": float(np.max(T_sol)),
        }

    return {
        "fem_thermal_2d": fem_thermal_2d,
        "fem_thermal_2d_q8": fem_thermal_2d_q8,
        "fem_thermal_t_max": fem_thermal_t_max,
        "fem_thermal_t_min": fem_thermal_t_min,
        "fem_thermal_flux_max": fem_thermal_flux_max,
    }


def make_fem_thermal_2d_builtins(origin: int = 0) -> dict[str, Any]:
    """Return 2D steady-state thermal FEM built-in functions for OpenMath worksheets."""
    return _make_fem_thermal_2d_builtins(origin=origin)
