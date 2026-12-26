"""Linear Elastic Buckling Analysis for 2D Pin-Jointed Trusses (Finite Element Method:
(K_e + lambda * K_g(N)) * phi = 0) with static preload solve, geometric stiffness matrix
K_g(N), symmetric Cholesky-reduced Hermitian eigensolver (`scipy.linalg.eigh`), and Pint support.

Built strictly on NumPy and SciPy (BSD-3) with zero GPL dependencies.

Functions:
- `fem_truss_buckling_2d(nodes, members, E, A, supports, loads, n_modes=3)`
  — perform linear static analysis to obtain axial member forces `N`, assemble geometric
    stiffness matrix `K_g(N)`, solve generalized buckling eigenproblem, and return positive
    critical load multipliers `load_factors`, `critical_factor`, static `N_members` [kN],
    and normalized buckling `modes`.
- `fem_buckling_factor(res)` — extract critical load factor (lambda_cr) from result dict.
"""

from __future__ import annotations

import math
from typing import Any

import numpy as np
import pint
from scipy import linalg as sp_linalg

from openmath.engine.fem_structural import _as_int, _as_si, _extract_rows


def _make_fem_buckling_2d_builtins(origin: int = 0) -> dict[str, Any]:
    def _per_member_si(val: Any, unit_si: str, count: int) -> list[float]:
        if isinstance(val, pint.Quantity) and isinstance(val.magnitude, np.ndarray):
            arr = np.asarray(val.to(unit_si).magnitude, dtype=float).ravel()
            return [float(arr[i]) if i < arr.size else float(arr[-1]) for i in range(count)]
        if isinstance(val, (list, tuple, np.ndarray)) and not isinstance(val, pint.Quantity):
            flat = list(np.asarray(val, dtype=object).ravel())
            return [_as_si(flat[i] if i < len(flat) else flat[-1], unit_si) for i in range(count)]
        v_si = _as_si(val, unit_si)
        return [v_si] * count

    def fem_truss_buckling_2d(
        nodes: Any,
        members: Any,
        E: Any,
        A: Any,
        supports: Any,
        loads: Any,
        n_modes: Any = 3,
    ) -> dict[str, Any]:
        """Compute linear buckling critical load factors and modes of a 2D truss.

        Parameters
        ----------
        nodes : `(N, 2)` node coordinates `[x, y]` (`m` or Pint length)
        members : `(M, 2)` connectivity `[node_i, node_j]` (or `[node_i, node_j, A_member]`)
        E : Young's modulus (`Pa` or Pint stress), scalar or per-member
        A : Cross-sectional area (`m^2` or Pint area), scalar or per-member
        supports : rows of `[node_idx, fix_x, fix_y]` (0/1) or `[node_idx, "pin"|"fixed"|"roller_x"|"roller_y"]`
        loads : rows of `[node_idx, Fx, Fy]` (`N` or Pint force)
        n_modes : number of lowest positive buckling modes to return (default 3)
        """
        node_rows = _extract_rows(nodes)
        n_nodes = len(node_rows)
        if n_nodes < 2:
            raise ValueError("fem_truss_buckling_2d requires at least 2 nodes.")
        coords = np.zeros((n_nodes, 2), dtype=float)
        for idx, row in enumerate(node_rows):
            if len(row) < 2:
                raise ValueError(f"2D node row {idx} must have [x, y] coordinates.")
            coords[idx, 0] = _as_si(row[0], "m")
            coords[idx, 1] = _as_si(row[1], "m")

        mem_rows = _extract_rows(members)
        n_mems = len(mem_rows)
        if n_mems < 1:
            raise ValueError("fem_truss_buckling_2d requires at least 1 member.")

        E_list = _per_member_si(E, "Pa", n_mems)
        A_list = _per_member_si(A, "m**2", n_mems)

        n_dof = 2 * n_nodes
        K_e = np.zeros((n_dof, n_dof), dtype=float)
        mem_info: list[tuple[int, int, float, float, float, float, float]] = []

        for m_idx, row in enumerate(mem_rows):
            if len(row) < 2:
                raise ValueError(f"Member {m_idx} must specify [node_i, node_j].")
            ni = _as_int(row[0]) - origin
            nj = _as_int(row[1]) - origin
            if not (0 <= ni < n_nodes and 0 <= nj < n_nodes):
                raise ValueError(f"Member {m_idx} node indices out of range (ORIGIN={origin}).")
            if ni == nj:
                raise ValueError(f"Member {m_idx} has zero length.")

            Em = E_list[m_idx]
            Am = _as_si(row[2], "m**2") if len(row) >= 3 else A_list[m_idx]
            if Em <= 0.0 or Am <= 0.0:
                raise ValueError(f"Member {m_idx} requires positive E and A.")

            dx = coords[nj, 0] - coords[ni, 0]
            dy = coords[nj, 1] - coords[ni, 1]
            L_m = math.hypot(dx, dy)
            if L_m <= 1e-12:
                raise ValueError(f"Member {m_idx} has zero geometric length.")
            c = dx / L_m
            s = dy / L_m
            k_ax = Em * Am / L_m
            Ke_elem = k_ax * np.array(
                [
                    [c * c, c * s, -c * c, -c * s],
                    [c * s, s * s, -c * s, -s * s],
                    [-c * c, -c * s, c * c, c * s],
                    [-c * s, -s * s, c * s, s * s],
                ],
                dtype=float,
            )
            dofs = [2 * ni, 2 * ni + 1, 2 * nj, 2 * nj + 1]
            for a_i in range(4):
                for b_j in range(4):
                    K_e[dofs[a_i], dofs[b_j]] += Ke_elem[a_i, b_j]

            mem_info.append((ni, nj, L_m, c, s, Em, Am))

        # Assemble nodal loads [N]
        F_vec = np.zeros(n_dof, dtype=float)
        if loads is not None:
            for l_row in _extract_rows(loads):
                if len(l_row) < 3:
                    raise ValueError("Each 2D load row must be [node_idx, Fx, Fy].")
                nid = _as_int(l_row[0]) - origin
                if not (0 <= nid < n_nodes):
                    raise ValueError(f"Load node index {nid} out of range.")
                F_vec[2 * nid] += _as_si(l_row[1], "N")
                F_vec[2 * nid + 1] += _as_si(l_row[2], "N")

        # Assemble supports
        fixed_dofs: set[int] = set()
        if supports is not None:
            for s_row in _extract_rows(supports):
                if len(s_row) < 2:
                    raise ValueError("Support row must specify [node_idx, fix_x, fix_y] or preset.")
                nid = _as_int(s_row[0]) - origin
                if not (0 <= nid < n_nodes):
                    raise ValueError(f"Support node index {nid} out of range.")
                if isinstance(s_row[1], str):
                    kind_s = s_row[1].strip().lower()
                    if kind_s in ("pin", "fixed", "hinge", "all"):
                        fixed_dofs.update((2 * nid, 2 * nid + 1))
                    elif kind_s == "roller_y":
                        fixed_dofs.add(2 * nid + 1)
                    elif kind_s == "roller_x":
                        fixed_dofs.add(2 * nid)
                    else:
                        raise ValueError(f"Unknown support preset {s_row[1]!r}.")
                else:
                    if len(s_row) < 3:
                        raise ValueError("Numeric support row must be [node_idx, fix_x, fix_y].")
                    if _as_int(s_row[1]) != 0:
                        fixed_dofs.add(2 * nid)
                    if _as_int(s_row[2]) != 0:
                        fixed_dofs.add(2 * nid + 1)

        free_dofs = [d for d in range(n_dof) if d not in fixed_dofs]
        if not free_dofs:
            raise ValueError("fem_truss_buckling_2d has no free DOFs.")

        K_eff = 0.5 * (K_e[np.ix_(free_dofs, free_dofs)] + K_e[np.ix_(free_dofs, free_dofs)].T)

        # 1) Static preload solve: K_e * u = F
        try:
            L_chol = sp_linalg.cholesky(K_eff, lower=True)
        except np.linalg.LinAlgError as exc:
            raise ValueError("2D truss elastic stiffness matrix is singular or not positive definite.") from exc

        u_free = sp_linalg.cho_solve((L_chol, True), F_vec[free_dofs])
        u_sol = np.zeros(n_dof, dtype=float)
        u_sol[free_dofs] = u_free

        # 2) Compute axial forces N [N] and assemble global geometric stiffness matrix K_g(N)
        K_g = np.zeros((n_dof, n_dof), dtype=float)
        n_members_kn: list[float] = []
        for ni, nj, L_m, c, s, Em, Am in mem_info:
            dux = u_sol[2 * nj] - u_sol[2 * ni]
            duy = u_sol[2 * nj + 1] - u_sol[2 * ni + 1]
            delta_ax = c * dux + s * duy
            N_force = (Em * Am / L_m) * delta_ax  # + tension, - compression [N]
            n_members_kn.append(float(N_force * 1e-3))

            # Transverse geometric stiffness in global axes: (N / L) * [n_vec; -n_vec] [n_vec^T, -n_vec^T]
            # where n_vec = (-s, c) is unit normal to bar axis
            g_fac = N_force / L_m
            Kg_elem = g_fac * np.array(
                [
                    [s * s, -c * s, -s * s, c * s],
                    [-c * s, c * c, c * s, -c * c],
                    [-s * s, c * s, s * s, -c * s],
                    [c * s, -c * c, -c * s, c * c],
                ],
                dtype=float,
            )
            dofs = [2 * ni, 2 * ni + 1, 2 * nj, 2 * nj + 1]
            for a_i in range(4):
                for b_j in range(4):
                    K_g[dofs[a_i], dofs[b_j]] += Kg_elem[a_i, b_j]

        K_gff = 0.5 * (K_g[np.ix_(free_dofs, free_dofs)] + K_g[np.ix_(free_dofs, free_dofs)].T)

        # 3) Solve (K_e + lambda * K_g) * phi = 0  <=>  (-K_g) * phi = mu * K_e * phi, lambda = 1 / mu
        # Using Cholesky factor K_e = L L^T -> standard symmetric eigenproblem A y = mu y,
        # where A = L^{-1} (-K_g) L^{-T} and phi = L^{-T} y.
        L_inv = sp_linalg.solve_triangular(L_chol, np.eye(len(free_dofs), dtype=float), lower=True)
        A_sym = L_inv @ (-K_gff) @ L_inv.T
        A_sym = 0.5 * (A_sym + A_sym.T)

        mu_vals, y_vecs = sp_linalg.eigh(A_sym)
        # Largest positive mu corresponds to smallest positive critical load factor lambda = 1 / mu
        pos_indices = [i for i in range(len(mu_vals) - 1, -1, -1) if float(mu_vals[i]) > 1e-12]

        n_req = max(1, int(round(float(n_modes.magnitude if isinstance(n_modes, pint.Quantity) else n_modes))))
        load_factors: list[float] = []
        modes_out: list[list[list[float]]] = []

        for idx in pos_indices[:n_req]:
            lam = 1.0 / float(mu_vals[idx])
            phi_f = sp_linalg.solve_triangular(L_chol.T, y_vecs[:, idx], lower=False)
            full_vec = np.zeros(n_dof, dtype=float)
            full_vec[free_dofs] = phi_f
            max_amp = float(np.max(np.abs(full_vec)))
            if max_amp > 1e-15:
                full_vec /= max_amp
            mode_nodes = [[float(full_vec[2 * i]), float(full_vec[2 * i + 1])] for i in range(n_nodes)]
            load_factors.append(float(lam))
            modes_out.append(mode_nodes)

        return {
            "kind": "fem_truss_buckling_2d",
            "n_nodes": n_nodes,
            "n_members": n_mems,
            "n_modes": len(load_factors),
            "load_factors": load_factors,
            "critical_factor": load_factors[0] if load_factors else float("inf"),
            "N_members": n_members_kn,
            "modes": modes_out,
        }

    def fem_buckling_factor(res: Any) -> float:
        """Return lowest positive critical buckling load factor lambda_cr."""
        if not isinstance(res, dict) or "critical_factor" not in res:
            raise TypeError("fem_buckling_factor expects a result dict from fem_truss_buckling_2d(...).")
        return float(res["critical_factor"])

    return {
        "fem_truss_buckling_2d": fem_truss_buckling_2d,
        "fem_buckling_factor": fem_buckling_factor,
    }


def make_fem_buckling_2d_builtins(origin: int = 0) -> dict[str, Any]:
    """Return 2D truss linear buckling FEM built-ins."""
    return _make_fem_buckling_2d_builtins(origin=origin)
