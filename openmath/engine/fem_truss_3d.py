"""3D Space Truss Finite Element Method (Direct Stiffness Method, 3 DOF/node: ux, uy, uz)
with sparse linear algebra and Pint physical-unit support.

Built strictly on NumPy and SciPy (`scipy.sparse`, `scipy.sparse.linalg.spsolve`, BSD-3)
with zero GPL dependencies.

Functions:
- `fem_truss_3d(nodes_3d, members, E, A, supports_3d, loads_3d)`
  — assemble 3D global stiffness matrix, apply nodal pin/roller boundary conditions, solve
    displacements `(ux, uy, uz)` [mm], compute axial member forces `N_members` [kN], axial
    stresses `sigma_members` [MPa], reactions [kN], `u_max` [mm], and `sigma_max` [MPa].
- `fem_truss3d_max_disp(res)` — maximum resultant displacement as Pint Quantity (`mm`)
- `fem_truss3d_max_stress(res)` — maximum absolute axial stress as Pint Quantity (`MPa`)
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


def _make_fem_truss_3d_builtins(origin: int = 0) -> dict[str, Any]:
    ureg = get_ureg()

    def fem_truss_3d(
        nodes_3d: Any,
        members: Any,
        E: Any,
        A: Any,
        supports_3d: Any,
        loads_3d: Any,
    ) -> dict[str, Any]:
        """Solve a 3D pin-jointed space truss (3 translational DOFs per node: ux, uy, uz).

        Parameters
        ----------
        nodes_3d : `(N, 3)` node coordinates `[x, y, z]` (`m` or Pint length)
        members : `(M, 2)` connectivity `[node_i, node_j]` (or `[node_i, node_j, A_member]`)
        E : Young's modulus (`Pa` or Pint stress, e.g. `210 * GPa`), scalar or per-member vector
        A : cross-sectional area (`m^2` or Pint area, e.g. `10 * cm^2`), scalar or per-member vector
        supports_3d : rows of `[node_idx, fix_x, fix_y, fix_z]` (0/1) or `[node_idx, "pin"|"fixed"]`
        loads_3d : rows of `[node_idx, Fx, Fy, Fz]` (`N` or Pint force)
        """
        node_rows = _extract_rows(nodes_3d)
        n_nodes = len(node_rows)
        if n_nodes < 2:
            raise ValueError("fem_truss_3d requires at least 2 nodes.")
        coords = np.zeros((n_nodes, 3), dtype=float)
        for idx, row in enumerate(node_rows):
            if len(row) < 3:
                raise ValueError(f"3D node row {idx} must have [x, y, z] coordinates.")
            coords[idx, 0] = _as_si(row[0], "m")
            coords[idx, 1] = _as_si(row[1], "m")
            coords[idx, 2] = _as_si(row[2], "m")

        mem_rows = _extract_rows(members)
        n_mems = len(mem_rows)
        if n_mems < 1:
            raise ValueError("fem_truss_3d requires at least 1 truss member.")

        def _per_member_si(val: Any, unit_si: str, count: int) -> list[float]:
            if isinstance(val, pint.Quantity) and isinstance(val.magnitude, np.ndarray):
                arr = np.asarray(val.to(unit_si).magnitude, dtype=float).ravel()
                return [float(arr[i]) if i < arr.size else float(arr[-1]) for i in range(count)]
            if isinstance(val, (list, tuple, np.ndarray)) and not isinstance(val, pint.Quantity):
                flat = list(np.asarray(val, dtype=object).ravel())
                return [_as_si(flat[i] if i < len(flat) else flat[-1], unit_si) for i in range(count)]
            v_si = _as_si(val, unit_si)
            return [v_si] * count

        E_list = _per_member_si(E, "Pa", n_mems)
        A_list = _per_member_si(A, "m**2", n_mems)

        n_dof = 3 * n_nodes
        rows_k: list[int] = []
        cols_k: list[int] = []
        vals_k: list[float] = []
        mem_data: list[tuple[int, int, float, np.ndarray, float, float]] = []

        for m_idx, row in enumerate(mem_rows):
            if len(row) < 2:
                raise ValueError(f"Member {m_idx} must specify [node_i, node_j].")
            ni = _as_int(row[0]) - origin
            nj = _as_int(row[1]) - origin
            if not (0 <= ni < n_nodes and 0 <= nj < n_nodes):
                raise ValueError(f"Member {m_idx} node indices out of range (ORIGIN={origin}).")
            if ni == nj:
                raise ValueError(f"Member {m_idx} has zero length (identical end nodes).")

            Em = E_list[m_idx]
            Am = _as_si(row[2], "m**2") if len(row) >= 3 else A_list[m_idx]
            if Em <= 0.0 or Am <= 0.0:
                raise ValueError(f"Member {m_idx} requires positive E and A.")

            d_vec = coords[nj] - coords[ni]
            L_m = float(np.linalg.norm(d_vec))
            if L_m <= 1e-12:
                raise ValueError(f"Member {m_idx} has zero geometric length.")
            c_dir = d_vec / L_m  # (cx, cy, cz)
            cc = np.outer(c_dir, c_dir)
            k_ax = Em * Am / L_m
            Ke = np.zeros((6, 6), dtype=float)
            Ke[:3, :3] = k_ax * cc
            Ke[:3, 3:] = -k_ax * cc
            Ke[3:, :3] = -k_ax * cc
            Ke[3:, 3:] = k_ax * cc

            dofs = (3 * ni, 3 * ni + 1, 3 * ni + 2, 3 * nj, 3 * nj + 1, 3 * nj + 2)
            for a_i in range(6):
                for b_j in range(6):
                    v = float(Ke[a_i, b_j])
                    if abs(v) > 0.0:
                        rows_k.append(dofs[a_i])
                        cols_k.append(dofs[b_j])
                        vals_k.append(v)

            mem_data.append((ni, nj, L_m, c_dir, Em, Am))

        # Assemble nodal loads [N]
        F_vec = np.zeros(n_dof, dtype=float)
        if loads_3d is not None:
            for l_row in _extract_rows(loads_3d):
                if len(l_row) < 4:
                    raise ValueError("Each 3D load row must be [node_idx, Fx, Fy, Fz].")
                nid = _as_int(l_row[0]) - origin
                if not (0 <= nid < n_nodes):
                    raise ValueError(f"Load node index {nid} out of range.")
                F_vec[3 * nid] += _as_si(l_row[1], "N")
                F_vec[3 * nid + 1] += _as_si(l_row[2], "N")
                F_vec[3 * nid + 2] += _as_si(l_row[3], "N")

        # Assemble fixed DOFs
        fixed_dofs: set[int] = set()
        if supports_3d is not None:
            for s_row in _extract_rows(supports_3d):
                if len(s_row) < 2:
                    raise ValueError("Each 3D support row must be [node_idx, fix_x, fix_y, fix_z] or [node_idx, 'pin'].")
                nid = _as_int(s_row[0]) - origin
                if not (0 <= nid < n_nodes):
                    raise ValueError(f"Support node index {nid} out of range.")
                if isinstance(s_row[1], str):
                    kind_s = s_row[1].strip().lower()
                    if kind_s in ("pin", "fixed", "hinge", "all"):
                        fixed_dofs.update((3 * nid, 3 * nid + 1, 3 * nid + 2))
                    elif kind_s == "roller_z":
                        fixed_dofs.add(3 * nid + 2)
                    elif kind_s == "roller_y":
                        fixed_dofs.add(3 * nid + 1)
                    elif kind_s == "roller_x":
                        fixed_dofs.add(3 * nid)
                    else:
                        raise ValueError(f"Unknown 3D support preset {s_row[1]!r}.")
                else:
                    if len(s_row) < 4:
                        raise ValueError("Numeric 3D support row must be [node_idx, fix_x, fix_y, fix_z].")
                    if _as_int(s_row[1]) != 0:
                        fixed_dofs.add(3 * nid)
                    if _as_int(s_row[2]) != 0:
                        fixed_dofs.add(3 * nid + 1)
                    if _as_int(s_row[3]) != 0:
                        fixed_dofs.add(3 * nid + 2)

        free_dofs = [d for d in range(n_dof) if d not in fixed_dofs]
        if not fixed_dofs:
            raise ValueError("fem_truss_3d requires boundary supports to prevent rigid-body motion.")

        K_mat = sp_sparse.coo_matrix((vals_k, (rows_k, cols_k)), shape=(n_dof, n_dof)).tocsc()
        u_sol = np.zeros(n_dof, dtype=float)
        if free_dofs:
            K_ff = K_mat[free_dofs, :][:, free_dofs].tocsc()
            u_free = sp_spla.spsolve(K_ff, F_vec[free_dofs])
            if not np.all(np.isfinite(u_free)):
                raise ValueError("3D truss stiffness matrix is singular (mechanism or insufficient supports).")
            u_sol[free_dofs] = u_free

        # Compute reactions R = K * u - F [kN]
        R_n = K_mat @ u_sol - F_vec
        reactions_kn: list[list[float]] = []
        for i in range(n_nodes):
            reactions_kn.append([
                float(R_n[3 * i] * 1e-3),
                float(R_n[3 * i + 1] * 1e-3),
                float(R_n[3 * i + 2] * 1e-3),
            ])

        ux_mm = [float(u_sol[3 * i] * 1e3) for i in range(n_nodes)]
        uy_mm = [float(u_sol[3 * i + 1] * 1e3) for i in range(n_nodes)]
        uz_mm = [float(u_sol[3 * i + 2] * 1e3) for i in range(n_nodes)]
        u_mag_mm = [float(math.sqrt(a * a + b * b + c * c)) for a, b, c in zip(ux_mm, uy_mm, uz_mm)]
        u_max_mm = float(max(u_mag_mm)) if u_mag_mm else 0.0

        # Axial forces [kN] and stresses [MPa] (positive = tension, negative = compression)
        n_members_kn: list[float] = []
        sigma_members_mpa: list[float] = []
        for ni, nj, L_m, c_dir, Em, Am in mem_data:
            ui = u_sol[3 * ni : 3 * ni + 3]
            uj = u_sol[3 * nj : 3 * nj + 3]
            delta_ax = float(np.dot(c_dir, uj - ui))
            strain = delta_ax / L_m
            stress_pa = Em * strain
            force_n = stress_pa * Am
            n_members_kn.append(float(force_n * 1e-3))
            sigma_members_mpa.append(float(stress_pa * 1e-6))

        sigma_max_mpa = float(max((abs(s) for s in sigma_members_mpa), default=0.0))

        return {
            "kind": "fem_truss_3d",
            "n_nodes": n_nodes,
            "n_members": n_mems,
            "nodes": coords.tolist(),
            "members": [[ni, nj] for ni, nj, *_ in mem_data],
            "ux": ux_mm,
            "uy": uy_mm,
            "uz": uz_mm,
            "u_mag": u_mag_mm,
            "u_max": u_max_mm,
            "N_members": n_members_kn,
            "sigma_members": sigma_members_mpa,
            "sigma_max": sigma_max_mpa,
            "reactions": reactions_kn,
        }

    def fem_truss3d_max_disp(res: Any) -> pint.Quantity:
        """Return maximum resultant nodal displacement from `fem_truss_3d` (`mm`)."""
        if not isinstance(res, dict) or "u_max" not in res:
            raise TypeError("fem_truss3d_max_disp expects a result dict from fem_truss_3d(...).")
        return ureg.Quantity(float(res["u_max"]), "mm")

    def fem_truss3d_max_stress(res: Any) -> pint.Quantity:
        """Return maximum absolute member axial stress from `fem_truss_3d` (`MPa`)."""
        if not isinstance(res, dict) or "sigma_max" not in res:
            raise TypeError("fem_truss3d_max_stress expects a result dict from fem_truss_3d(...).")
        return ureg.Quantity(float(res["sigma_max"]), "MPa")

    return {
        "fem_truss_3d": fem_truss_3d,
        "fem_truss3d_max_disp": fem_truss3d_max_disp,
        "fem_truss3d_max_stress": fem_truss3d_max_stress,
    }


def make_fem_truss_3d_builtins(origin: int = 0) -> dict[str, Any]:
    """Return 3D space truss FEM built-ins for OpenMath worksheets."""
    return _make_fem_truss_3d_builtins(origin=origin)
