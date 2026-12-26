"""3D Space Frame Finite Element Method (Direct Stiffness Method, 6 DOF/node:
ux, uy, uz, rx, ry, rz) with full 12x12 local stiffness (axial, St-Venant torsion,
bi-axial Euler-Bernoulli bending), sparse linear algebra, and Pint unit support.

Built strictly on NumPy and SciPy (`scipy.sparse`, `scipy.sparse.linalg.spsolve`, BSD-3)
with zero GPL dependencies.

Functions:
- `fem_frame_3d(nodes_3d, members, E, G, A, Iy, Iz, J, supports_6dof, loads_6dof)`
  — assemble global 6-DOF/node 3D frame stiffness matrix, apply boundary conditions,
    solve nodal translations [mm] & rotations [rad], compute member forces (`N` [kN],
    `T_x` [kN*m], `M_y` [kN*m], `M_z` [kN*m]), `u_max` [mm], `M_max` [kN*m], `T_max` [kN*m],
    and support reactions. Result dict is compatible with `plot_type="truss3d"`.
- `fem_frame3d_max_disp(res)` — maximum resultant nodal displacement (`mm`).
- `fem_frame3d_max_moment(res)` — maximum resultant bending moment (`kN * m`).
- `fem_frame3d_max_torque(res)` — maximum absolute torsional moment (`kN * m`).
"""

from __future__ import annotations

import math
from typing import Any

import numpy as np
import pint
from scipy import sparse as sp_sparse
from scipy.sparse import linalg as sp_spla

from openmath.engine.fem_structural import _as_int, _as_si, _extract_rows
from openmath.units import get_ureg


def _local_stiffness_12x12(
    E: float,
    G: float,
    A: float,
    Iy: float,
    Iz: float,
    J: float,
    L: float,
) -> np.ndarray:
    """Return 12x12 Euler-Bernoulli + St-Venant torsion local frame stiffness matrix.

    Local DOF ordering per node: [u_x, u_y, u_z, theta_x, theta_y, theta_z].
    Right-handed frame:
    - x-y bending (v, theta_z = +dv/dx) governed by E * Iz
    - x-z bending (w, theta_y = -dw/dx) governed by E * Iy
    - axial (u_x) governed by E * A
    - torsion (theta_x) governed by G * J
    """
    k = np.zeros((12, 12), dtype=float)
    L2 = L * L
    L3 = L2 * L

    # Axial (DOF 0, 6)
    ka = E * A / L
    k[0, 0] = ka
    k[0, 6] = -ka
    k[6, 0] = -ka
    k[6, 6] = ka

    # Torsion (DOF 3, 9)
    kt = G * J / L
    k[3, 3] = kt
    k[3, 9] = -kt
    k[9, 3] = -kt
    k[9, 9] = kt

    # Bending in local x-y plane about z-axis (DOF 1=v1, 5=rz1, 7=v2, 11=rz2)
    ez = E * Iz
    k_xy = np.array(
        [
            [12.0 / L3, 6.0 / L2, -12.0 / L3, 6.0 / L2],
            [6.0 / L2, 4.0 / L, -6.0 / L2, 2.0 / L],
            [-12.0 / L3, -6.0 / L2, 12.0 / L3, -6.0 / L2],
            [6.0 / L2, 2.0 / L, -6.0 / L2, 4.0 / L],
        ],
        dtype=float,
    ) * ez
    idx_xy = [1, 5, 7, 11]
    for a in range(4):
        for b in range(4):
            k[idx_xy[a], idx_xy[b]] += k_xy[a, b]

    # Bending in local x-z plane about y-axis (DOF 2=w1, 4=ry1, 8=w2, 10=ry2)
    # Note: theta_y = -dw/dx -> signs on cross (w, ry) terms are inverted relative to (v, rz)
    ey = E * Iy
    k_xz = np.array(
        [
            [12.0 / L3, -6.0 / L2, -12.0 / L3, -6.0 / L2],
            [-6.0 / L2, 4.0 / L, 6.0 / L2, 2.0 / L],
            [-12.0 / L3, 6.0 / L2, 12.0 / L3, 6.0 / L2],
            [-6.0 / L2, 2.0 / L, 6.0 / L2, 4.0 / L],
        ],
        dtype=float,
    ) * ey
    idx_xz = [2, 4, 8, 10]
    for a in range(4):
        for b in range(4):
            k[idx_xz[a], idx_xz[b]] += k_xz[a, b]

    return k


def _element_rotation_3x3(d_vec: np.ndarray, L: float) -> np.ndarray:
    """Build 3x3 orthogonal rotation matrix R (rows = local unit axes [ex; ey; ez]).

    For horizontal members along +X, R equals the identity matrix I_3.
    """
    ex = d_vec / L
    if abs(float(ex[2])) < 0.9999:
        v_ref = np.array([0.0, 0.0, 1.0], dtype=float)
        ey = np.cross(v_ref, ex)
        ey /= float(np.linalg.norm(ey))
        ez = np.cross(ex, ey)
    else:
        # Vertical member along +-Z: align local y with global +Y
        v_ref = np.array([0.0, 1.0, 0.0], dtype=float)
        ez = np.cross(ex, v_ref)
        ez /= float(np.linalg.norm(ez))
        ey = np.cross(ez, ex)
    return np.vstack([ex, ey, ez])


def _make_fem_frame_3d_builtins(origin: int = 0) -> dict[str, Any]:
    ureg = get_ureg()

    def _per_member_si(val: Any, unit_si: str, count: int) -> list[float]:
        if isinstance(val, pint.Quantity) and isinstance(val.magnitude, np.ndarray):
            arr = np.asarray(val.to(unit_si).magnitude, dtype=float).ravel()
            return [float(arr[i]) if i < arr.size else float(arr[-1]) for i in range(count)]
        if isinstance(val, (list, tuple, np.ndarray)) and not isinstance(val, pint.Quantity):
            flat = list(np.asarray(val, dtype=object).ravel())
            return [_as_si(flat[i] if i < len(flat) else flat[-1], unit_si) for i in range(count)]
        v_si = _as_si(val, unit_si)
        return [v_si] * count

    def fem_frame_3d(
        nodes_3d: Any,
        members: Any,
        E: Any,
        G: Any,
        A: Any,
        Iy: Any,
        Iz: Any,
        J: Any,
        supports_6dof: Any,
        loads_6dof: Any,
    ) -> dict[str, Any]:
        """Solve a 3D space frame (6 DOFs per node: ux, uy, uz, rx, ry, rz).

        Parameters
        ----------
        nodes_3d : `(N, 3)` node coordinates `[x, y, z]` (`m` or Pint length)
        members : `(M, 2)` connectivity `[node_i, node_j]`
        E : Young's modulus (`Pa` or Pint stress), scalar or per-member vector
        G : Shear modulus (`Pa` or Pint stress), scalar or per-member vector
        A : Cross-sectional area (`m^2` or Pint area)
        Iy : Second moment of area about local y-axis (`m^4` or Pint `L^4`, x-z bending)
        Iz : Second moment of area about local z-axis (`m^4` or Pint `L^4`, x-y bending)
        J : Torsional constant (`m^4` or Pint `L^4`, twisting about local x-axis)
        supports_6dof : rows of `[node_idx, fx, fy, fz, rx, ry, rz]` (0/1) or
            `[node_idx, "fixed"|"pin"|"roller_z"]`
        loads_6dof : rows of `[node_idx, Fx, Fy, Fz, Mx, My, Mz]` (forces in `N`, moments in `N*m`;
            4-element rows `[node_idx, Fx, Fy, Fz]` imply zero nodal moments)
        """
        node_rows = _extract_rows(nodes_3d)
        n_nodes = len(node_rows)
        if n_nodes < 2:
            raise ValueError("fem_frame_3d requires at least 2 nodes.")
        coords = np.zeros((n_nodes, 3), dtype=float)
        for idx, row in enumerate(node_rows):
            if len(row) < 3:
                raise ValueError(f"3D frame node row {idx} must have [x, y, z] coordinates.")
            coords[idx, 0] = _as_si(row[0], "m")
            coords[idx, 1] = _as_si(row[1], "m")
            coords[idx, 2] = _as_si(row[2], "m")

        mem_rows = _extract_rows(members)
        n_mems = len(mem_rows)
        if n_mems < 1:
            raise ValueError("fem_frame_3d requires at least 1 frame member.")

        E_list = _per_member_si(E, "Pa", n_mems)
        G_list = _per_member_si(G, "Pa", n_mems)
        A_list = _per_member_si(A, "m**2", n_mems)
        Iy_list = _per_member_si(Iy, "m**4", n_mems)
        Iz_list = _per_member_si(Iz, "m**4", n_mems)
        J_list = _per_member_si(J, "m**4", n_mems)

        n_dof = 6 * n_nodes
        rows_k: list[int] = []
        cols_k: list[int] = []
        vals_k: list[float] = []
        mem_cache: list[tuple[int, int, np.ndarray, np.ndarray, float]] = []

        for m_idx, row in enumerate(mem_rows):
            if len(row) < 2:
                raise ValueError(f"Member {m_idx} must specify [node_i, node_j].")
            ni = _as_int(row[0]) - origin
            nj = _as_int(row[1]) - origin
            if not (0 <= ni < n_nodes and 0 <= nj < n_nodes):
                raise ValueError(f"Member {m_idx} node indices out of range (ORIGIN={origin}).")
            if ni == nj:
                raise ValueError(f"Member {m_idx} has zero length (identical end nodes).")

            Em, Gm, Am = E_list[m_idx], G_list[m_idx], A_list[m_idx]
            Iym, Izm, Jm = Iy_list[m_idx], Iz_list[m_idx], J_list[m_idx]
            if min(Em, Gm, Am, Iym, Izm, Jm) <= 0.0:
                raise ValueError(f"Member {m_idx} requires positive E, G, A, Iy, Iz, J.")

            d_vec = coords[nj] - coords[ni]
            L_m = float(np.linalg.norm(d_vec))
            if L_m <= 1e-12:
                raise ValueError(f"Member {m_idx} has zero geometric length.")

            R3 = _element_rotation_3x3(d_vec, L_m)
            T = np.zeros((12, 12), dtype=float)
            for blk in range(4):
                T[3 * blk : 3 * blk + 3, 3 * blk : 3 * blk + 3] = R3

            k_loc = _local_stiffness_12x12(Em, Gm, Am, Iym, Izm, Jm, L_m)
            k_glob = T.T @ k_loc @ T

            dofs = (
                6 * ni, 6 * ni + 1, 6 * ni + 2, 6 * ni + 3, 6 * ni + 4, 6 * ni + 5,
                6 * nj, 6 * nj + 1, 6 * nj + 2, 6 * nj + 3, 6 * nj + 4, 6 * nj + 5,
            )
            for a_i in range(12):
                for b_j in range(12):
                    v = float(k_glob[a_i, b_j])
                    if abs(v) > 0.0:
                        rows_k.append(dofs[a_i])
                        cols_k.append(dofs[b_j])
                        vals_k.append(v)

            mem_cache.append((ni, nj, k_loc, T, Am))

        # Assemble nodal loads [N, N, N, N*m, N*m, N*m]
        F_vec = np.zeros(n_dof, dtype=float)
        if loads_6dof is not None:
            for l_row in _extract_rows(loads_6dof):
                if len(l_row) < 4:
                    raise ValueError("Each 3D frame load row must be [node_idx, Fx, Fy, Fz(, Mx, My, Mz)].")
                nid = _as_int(l_row[0]) - origin
                if not (0 <= nid < n_nodes):
                    raise ValueError(f"Load node index {nid} out of range.")
                F_vec[6 * nid] += _as_si(l_row[1], "N")
                F_vec[6 * nid + 1] += _as_si(l_row[2], "N")
                F_vec[6 * nid + 2] += _as_si(l_row[3], "N")
                if len(l_row) >= 5:
                    F_vec[6 * nid + 3] += _as_si(l_row[4], "N*m")
                if len(l_row) >= 6:
                    F_vec[6 * nid + 4] += _as_si(l_row[5], "N*m")
                if len(l_row) >= 7:
                    F_vec[6 * nid + 5] += _as_si(l_row[6], "N*m")

        # Assemble boundary conditions (supports)
        fixed_dofs: set[int] = set()
        if supports_6dof is not None:
            for s_row in _extract_rows(supports_6dof):
                if len(s_row) < 2:
                    raise ValueError("Each 3D frame support row must specify node_idx and constraints.")
                nid = _as_int(s_row[0]) - origin
                if not (0 <= nid < n_nodes):
                    raise ValueError(f"Support node index {nid} out of range.")
                if isinstance(s_row[1], str):
                    kind_s = s_row[1].strip().lower()
                    if kind_s in ("fixed", "clamp", "clamped", "all"):
                        fixed_dofs.update(range(6 * nid, 6 * nid + 6))
                    elif kind_s in ("pin", "hinge", "ball"):
                        fixed_dofs.update((6 * nid, 6 * nid + 1, 6 * nid + 2))
                    elif kind_s == "roller_z":
                        fixed_dofs.add(6 * nid + 2)
                    elif kind_s == "roller_y":
                        fixed_dofs.add(6 * nid + 1)
                    elif kind_s == "roller_x":
                        fixed_dofs.add(6 * nid)
                    else:
                        raise ValueError(f"Unknown 3D frame support preset {s_row[1]!r}.")
                else:
                    if len(s_row) < 7:
                        raise ValueError(
                            "Numeric 3D frame support row must be [node_idx, fx, fy, fz, rx, ry, rz]."
                        )
                    for d_off in range(6):
                        if _as_int(s_row[1 + d_off]) != 0:
                            fixed_dofs.add(6 * nid + d_off)

        if not fixed_dofs:
            raise ValueError("fem_frame_3d requires boundary supports to prevent rigid-body motion.")

        free_dofs = [d for d in range(n_dof) if d not in fixed_dofs]
        K_mat = sp_sparse.coo_matrix((vals_k, (rows_k, cols_k)), shape=(n_dof, n_dof)).tocsc()
        u_sol = np.zeros(n_dof, dtype=float)
        if free_dofs:
            K_ff = K_mat[free_dofs, :][:, free_dofs].tocsc()
            u_free = sp_spla.spsolve(K_ff, F_vec[free_dofs])
            if not np.all(np.isfinite(u_free)):
                raise ValueError("3D frame stiffness matrix is singular (mechanism or insufficient supports).")
            u_sol[free_dofs] = u_free

        # Support reactions R = K * u - F ([kN, kN, kN, kN*m, kN*m, kN*m])
        R_si = K_mat @ u_sol - F_vec
        reactions: list[list[float]] = []
        for i in range(n_nodes):
            reactions.append([float(R_si[6 * i + d] * 1e-3) for d in range(6)])

        ux_mm = [float(u_sol[6 * i] * 1e3) for i in range(n_nodes)]
        uy_mm = [float(u_sol[6 * i + 1] * 1e3) for i in range(n_nodes)]
        uz_mm = [float(u_sol[6 * i + 2] * 1e3) for i in range(n_nodes)]
        rx_rad = [float(u_sol[6 * i + 3]) for i in range(n_nodes)]
        ry_rad = [float(u_sol[6 * i + 4]) for i in range(n_nodes)]
        rz_rad = [float(u_sol[6 * i + 5]) for i in range(n_nodes)]
        u_mag_mm = [float(math.sqrt(a * a + b * b + c * c)) for a, b, c in zip(ux_mm, uy_mm, uz_mm)]
        u_max_mm = float(max(u_mag_mm)) if u_mag_mm else 0.0
        disp_m = [[float(u_sol[6 * i]), float(u_sol[6 * i + 1]), float(u_sol[6 * i + 2])] for i in range(n_nodes)]

        # Member internal forces in local coordinates
        N_kn: list[float] = []
        Tx_knm: list[float] = []
        My_knm: list[list[float]] = []
        Mz_knm: list[list[float]] = []
        sigma_axial_mpa: list[float] = []
        m_max_knm = 0.0
        t_max_knm = 0.0

        for ni, nj, k_loc, T, Am in mem_cache:
            u_elem = np.concatenate([u_sol[6 * ni : 6 * ni + 6], u_sol[6 * nj : 6 * nj + 6]])
            f_loc = k_loc @ (T @ u_elem)
            n_val = float(f_loc[6] * 1e-3)  # + tension, - compression [kN]
            tx_val = float(f_loc[9] * 1e-3)  # torsional moment [kN*m]
            my_pair = [float(-f_loc[4] * 1e-3), float(f_loc[10] * 1e-3)]
            mz_pair = [float(-f_loc[5] * 1e-3), float(f_loc[11] * 1e-3)]
            N_kn.append(n_val)
            Tx_knm.append(tx_val)
            My_knm.append(my_pair)
            Mz_knm.append(mz_pair)
            sigma_axial_mpa.append(float((f_loc[6] / Am) * 1e-6))

            m_end_i = math.hypot(my_pair[0], mz_pair[0])
            m_end_j = math.hypot(my_pair[1], mz_pair[1])
            m_max_knm = max(m_max_knm, m_end_i, m_end_j)
            t_max_knm = max(t_max_knm, abs(tx_val))

        sigma_max_mpa = float(max((abs(s) for s in sigma_axial_mpa), default=0.0))

        return {
            "kind": "fem_frame_3d",
            "n_nodes": n_nodes,
            "n_members": n_mems,
            "nodes": coords.tolist(),
            "members": [[ni, nj] for ni, nj, *_ in mem_cache],
            "ux": ux_mm,
            "uy": uy_mm,
            "uz": uz_mm,
            "rx": rx_rad,
            "ry": ry_rad,
            "rz": rz_rad,
            "u_mag": u_mag_mm,
            "disp": disp_m,
            "u_max": u_max_mm,
            "N": N_kn,
            "N_members": N_kn,
            "T_x": Tx_knm,
            "M_y": My_knm,
            "M_z": Mz_knm,
            "M_max": float(m_max_knm),
            "T_max": float(t_max_knm),
            "sigma_members": sigma_axial_mpa,
            "sigma_max": sigma_max_mpa,
            "reactions": reactions,
        }

    def fem_frame3d_max_disp(res: Any) -> pint.Quantity:
        """Return maximum resultant nodal translation from `fem_frame_3d` (`mm`)."""
        if not isinstance(res, dict) or "u_max" not in res:
            raise TypeError("fem_frame3d_max_disp expects a result dict from fem_frame_3d(...).")
        return ureg.Quantity(float(res["u_max"]), "mm")

    def fem_frame3d_max_moment(res: Any) -> pint.Quantity:
        """Return maximum resultant bending moment from `fem_frame_3d` (`kN * m`)."""
        if not isinstance(res, dict) or "M_max" not in res:
            raise TypeError("fem_frame3d_max_moment expects a result dict from fem_frame_3d(...).")
        return ureg.Quantity(float(res["M_max"]), "kN * m")

    def fem_frame3d_max_torque(res: Any) -> pint.Quantity:
        """Return maximum absolute torsional moment from `fem_frame_3d` (`kN * m`)."""
        if not isinstance(res, dict) or "T_max" not in res:
            raise TypeError("fem_frame3d_max_torque expects a result dict from fem_frame_3d(...).")
        return ureg.Quantity(float(res["T_max"]), "kN * m")

    return {
        "fem_frame_3d": fem_frame_3d,
        "fem_frame3d_max_disp": fem_frame3d_max_disp,
        "fem_frame3d_max_moment": fem_frame3d_max_moment,
        "fem_frame3d_max_torque": fem_frame3d_max_torque,
    }


def make_fem_frame_3d_builtins(origin: int = 0) -> dict[str, Any]:
    """Return 3D space frame FEM built-ins for OpenMath worksheets."""
    return _make_fem_frame_3d_builtins(origin=origin)
