"""Lightweight 2D Truss & 1D Euler-Bernoulli Beam Finite Element Method (FEM) solver.

Built strictly on NumPy and SciPy (`scipy.linalg`, BSD-3) with full Pint physical-unit
support and zero GPL dependencies.

2D Truss (Direct Stiffness Method, 2 DOF/node: ux, uy):
- `fem_truss_2d(nodes, elements, supports, loads)`
- `fem_truss_disp(res)` — nodal displacements [ux, uy] (m)
- `fem_truss_forces(res)` — axial member forces N (N; >0 tension, <0 compression)
- `fem_truss_stresses(res)` — axial member stresses sigma = N / A (Pa)
- `fem_truss_reactions(res)` — nodal support reactions [Rx, Ry] (N)
- `fem_truss_max_disp(res)` — maximum resultant nodal displacement (m)

1D Euler-Bernoulli Beam (Hermite cubic elements, 2 DOF/node: w, theta):
- `fem_beam_1d(L, E, I, supports, loads, n_elems=20)` — table [x, w, theta, M, Q]
- `fem_beam_max_deflection(res_or_L, ...)` — maximum transverse deflection |w| (m)
- `fem_beam_max_moment(res_or_L, ...)` — maximum bending moment |M| (N*m)
"""

from __future__ import annotations

import math
from typing import Any

import numpy as np
import pint
from scipy import linalg as sp_linalg
from scipy import sparse as sp_sparse
from scipy.sparse import linalg as sp_spla

from openmath.units import get_ureg


def _as_si(val: Any, target_unit: str) -> float:
    if isinstance(val, pint.Quantity):
        return float(val.to(target_unit).magnitude)
    return float(val)


def _as_int(val: Any) -> int:
    if isinstance(val, pint.Quantity):
        val = val.to(get_ureg().dimensionless).magnitude if val.dimensionless else val.magnitude
    return int(round(float(val)))


def _extract_rows(table: Any) -> list[list[Any]]:
    """Normalize a 2D array / Quantity-matrix / nested list into a list of row lists."""
    ureg = get_ureg()
    if isinstance(table, pint.Quantity):
        arr = np.asarray(table.magnitude)
        u = table.units
        if arr.ndim == 1:
            return [[ureg.Quantity(float(v), u) for v in arr]]
        return [[ureg.Quantity(float(v), u) for v in row] for row in arr]
    arr = np.asarray(table, dtype=object)
    if arr.ndim == 0:
        return [[arr.item()]]
    if arr.ndim == 1:
        return [list(arr)]
    return [list(row) for row in arr]


def _make_truss_and_beam_builtins(origin: int = 0) -> dict[str, Any]:
    ureg = get_ureg()

    # ------------------------------------------------------------------
    # 2D Truss Finite Element Solver
    # ------------------------------------------------------------------
    def fem_truss_2d(
        nodes: Any,
        elements: Any,
        supports: Any,
        loads: Any,
        E_default: Any = None,
        A_default: Any = None,
    ) -> dict[str, Any]:
        """Solve a 2D pin-jointed truss by the Direct Stiffness Method.

        Parameters
        ----------
        nodes : (n_nodes, 2) array/matrix of [x, y] coordinates (m or Pint length)
        elements : (n_elems, 4) array/matrix of [node_i, node_j, E, A] (or 2 cols with E_default/A_default)
        supports : (n_sup, 3) array/matrix of [node_idx, fix_x, fix_y] (1=fixed, 0=free)
                   or [node_idx, "pin"|"roller_y"|"roller_x"|"fixed"]
        loads : (n_loads, 3) array/matrix of [node_idx, Fx, Fy] (N or Pint force)
        """
        node_rows = _extract_rows(nodes)
        n_nodes = len(node_rows)
        if n_nodes < 2:
            raise ValueError("fem_truss_2d requires at least 2 nodes.")
        coords = np.zeros((n_nodes, 2), dtype=float)
        for idx, row in enumerate(node_rows):
            if len(row) < 2:
                raise ValueError(f"Node row {idx} must have [x, y] coordinates.")
            coords[idx, 0] = _as_si(row[0], "m")
            coords[idx, 1] = _as_si(row[1], "m")

        elem_rows = _extract_rows(elements)
        n_elems = len(elem_rows)
        if n_elems < 1:
            raise ValueError("fem_truss_2d requires at least 1 element.")

        e_def_si = _as_si(E_default, "Pa") if E_default is not None else None
        a_def_si = _as_si(A_default, "m**2") if A_default is not None else None

        n_dof = 2 * n_nodes
        rows_k = np.empty((n_elems, 16), dtype=np.int32)
        cols_k = np.empty((n_elems, 16), dtype=np.int32)
        vals_k = np.empty((n_elems, 16), dtype=float)
        elem_props: list[tuple[int, int, float, float, float, float, float]] = []

        for e_idx, row in enumerate(elem_rows):
            ni = _as_int(row[0]) - origin
            nj = _as_int(row[1]) - origin
            if not (0 <= ni < n_nodes and 0 <= nj < n_nodes) or ni == nj:
                raise ValueError(f"Invalid element {e_idx} node indices ({row[0]}, {row[1]}) for {n_nodes} nodes (ORIGIN={origin}).")
            if len(row) >= 4:
                E_si = _as_si(row[2], "Pa")
                A_si = _as_si(row[3], "m**2")
            else:
                if e_def_si is None or a_def_si is None:
                    raise ValueError("Elements must provide [i, j, E, A] or pass E_default and A_default.")
                E_si, A_si = e_def_si, a_def_si
            if E_si <= 0.0 or A_si <= 0.0:
                raise ValueError(f"Element {e_idx} requires positive E and A.")
            dx = coords[nj, 0] - coords[ni, 0]
            dy = coords[nj, 1] - coords[ni, 1]
            L_e = math.hypot(dx, dy)
            if L_e <= 1e-12:
                raise ValueError(f"Element {e_idx} has zero length.")
            c = dx / L_e
            s = dy / L_e
            k_axial = (E_si * A_si) / L_e
            ke = k_axial * np.array(
                [
                    [c * c, c * s, -c * c, -c * s],
                    [c * s, s * s, -c * s, -s * s],
                    [-c * c, -c * s, c * c, c * s],
                    [-c * s, -s * s, c * s, s * s],
                ],
                dtype=float,
            )
            dofs_arr = np.array([2 * ni, 2 * ni + 1, 2 * nj, 2 * nj + 1], dtype=np.int32)
            rows_k[e_idx] = np.repeat(dofs_arr, 4)
            cols_k[e_idx] = np.tile(dofs_arr, 4)
            vals_k[e_idx] = ke.ravel()
            elem_props.append((ni, nj, E_si, A_si, L_e, c, s))

        K_sparse = sp_sparse.coo_matrix(
            (vals_k.ravel(), (rows_k.ravel(), cols_k.ravel())),
            shape=(n_dof, n_dof),
        ).tocsc()

        # Parse supports
        fixed_dofs_set: set[int] = set()
        for row in _extract_rows(supports):
            if not row:
                continue
            n_i = _as_int(row[0]) - origin
            if not (0 <= n_i < n_nodes):
                raise ValueError(f"Support node index {row[0]} out of range (ORIGIN={origin}).")
            if len(row) == 2 and isinstance(row[1], str):
                kind = row[1].strip().lower()
                if kind in ("pin", "fixed", "xy"):
                    fixed_dofs_set.add(2 * n_i)
                    fixed_dofs_set.add(2 * n_i + 1)
                elif kind in ("roller", "roller_y", "y"):
                    fixed_dofs_set.add(2 * n_i + 1)
                elif kind in ("roller_x", "x"):
                    fixed_dofs_set.add(2 * n_i)
                else:
                    raise ValueError(f"Unknown support type: {row[1]!r}")
            elif len(row) >= 3:
                if _as_int(row[1]) != 0:
                    fixed_dofs_set.add(2 * n_i)
                if _as_int(row[2]) != 0:
                    fixed_dofs_set.add(2 * n_i + 1)

        if len(fixed_dofs_set) < 3:
            raise ValueError("Truss mechanism detected: at least 3 constrained DOFs are required for 2D equilibrium.")

        # Parse nodal loads
        F = np.zeros(n_dof, dtype=float)
        for row in _extract_rows(loads):
            if len(row) < 3:
                continue
            n_i = _as_int(row[0]) - origin
            if not (0 <= n_i < n_nodes):
                raise ValueError(f"Load node index {row[0]} out of range (ORIGIN={origin}).")
            F[2 * n_i] += _as_si(row[1], "N")
            F[2 * n_i + 1] += _as_si(row[2], "N")

        free_dofs = [d for d in range(n_dof) if d not in fixed_dofs_set]
        if not free_dofs:
            u = np.zeros(n_dof, dtype=float)
        else:
            K_ff = K_sparse[free_dofs, :][:, free_dofs].tocsc()
            F_f = F[free_dofs]
            if len(free_dofs) <= 120:
                cond_num = float(np.linalg.cond(K_ff.toarray()))
                if not math.isfinite(cond_num) or cond_num > 1e12:
                    raise ValueError(
                        f"Truss mechanism detected: reduced stiffness matrix is singular/ill-conditioned (cond={cond_num:.2e})."
                    )
            try:
                u_f = sp_spla.spsolve(K_ff, F_f)
            except Exception as exc:
                raise ValueError(f"Truss stiffness matrix is singular: {exc}") from exc
            if not np.all(np.isfinite(u_f)):
                raise ValueError("Truss mechanism detected: reduced stiffness matrix is singular/ill-conditioned.")
            u = np.zeros(n_dof, dtype=float)
            u[free_dofs] = u_f

        # Reactions R = K*u - F (non-zero only at constrained DOFs)
        R = K_sparse @ u - F
        R[free_dofs] = 0.0

        # Axial forces & stresses
        forces = np.zeros(n_elems, dtype=float)
        stresses = np.zeros(n_elems, dtype=float)
        for e_idx, (ni, nj, E_si, A_si, L_e, c, s) in enumerate(elem_props):
            du_axial = (u[2 * nj] - u[2 * ni]) * c + (u[2 * nj + 1] - u[2 * ni + 1]) * s
            n_force = (E_si * A_si / L_e) * du_axial
            forces[e_idx] = n_force
            stresses[e_idx] = n_force / A_si

        disp_mat = u.reshape(n_nodes, 2)
        react_mat = R.reshape(n_nodes, 2)
        max_d = float(np.max(np.hypot(disp_mat[:, 0], disp_mat[:, 1])))

        return {
            "kind": "fem_truss_2d",
            "disp": disp_mat.tolist(),
            "forces": forces.tolist(),
            "stresses": stresses.tolist(),
            "reactions": react_mat.tolist(),
            "max_disp": max_d,
            "units": {"disp": "m", "forces": "N", "stresses": "Pa", "reactions": "N"},
        }

    def fem_truss_disp(res: Any) -> Any:
        if not isinstance(res, dict) or "disp" not in res:
            raise TypeError("fem_truss_disp expects a result returned by fem_truss_2d(...).")
        return ureg.Quantity(np.asarray(res["disp"], dtype=float), "m")

    def fem_truss_forces(res: Any) -> Any:
        if not isinstance(res, dict) or "forces" not in res:
            raise TypeError("fem_truss_forces expects a result returned by fem_truss_2d(...).")
        return ureg.Quantity(np.asarray(res["forces"], dtype=float), "N")

    def fem_truss_stresses(res: Any) -> Any:
        if not isinstance(res, dict) or "stresses" not in res:
            raise TypeError("fem_truss_stresses expects a result returned by fem_truss_2d(...).")
        return ureg.Quantity(np.asarray(res["stresses"], dtype=float), "Pa")

    def fem_truss_reactions(res: Any) -> Any:
        if not isinstance(res, dict) or "reactions" not in res:
            raise TypeError("fem_truss_reactions expects a result returned by fem_truss_2d(...).")
        return ureg.Quantity(np.asarray(res["reactions"], dtype=float), "N")

    def fem_truss_max_disp(res: Any) -> Any:
        if not isinstance(res, dict) or "max_disp" not in res:
            raise TypeError("fem_truss_max_disp expects a result returned by fem_truss_2d(...).")
        return ureg.Quantity(float(res["max_disp"]), "m")

    # ------------------------------------------------------------------
    # 1D Euler-Bernoulli Beam Finite Element Solver (w, theta)
    # ------------------------------------------------------------------
    def fem_beam_1d(
        L: Any,
        E: Any,
        I: Any,
        supports: Any,
        loads: Any,
        n_elems: Any = 20,
    ) -> np.ndarray:
        """Solve a 1D Euler-Bernoulli beam (positive downward load -> positive downward deflection w).

        Parameters
        ----------
        L : total beam length (m or Pint length)
        E : Young's modulus (Pa or Pint stress)
        I : second moment of area (m^4 or Pint length^4)
        supports : rows of `[x, fix_w, fix_theta]` or `[x, "pin"|"fixed"|"roller"]`
        loads : rows of:
                - `["point", x, P]` or `[1, x, 0, P]` (downward point load P in N)
                - `["udl", x1, x2, q]` or `["udl", q]` or `[2, x1, x2, q]` (downward UDL q in N/m)
                - `["moment", x, M0]` or `[3, x, 0, M0]` (applied moment M0 in N*m)
        n_elems : target number of beam elements (default 20)

        Returns
        -------
        (n_nodes, 5) float64 array `[x (m), w (m), theta (rad), M (N*m), Q (N)]`
        """
        L_si = _as_si(L, "m")
        E_si = _as_si(E, "Pa")
        I_si = _as_si(I, "m**4")
        if L_si <= 0.0 or E_si <= 0.0 or I_si <= 0.0:
            raise ValueError("fem_beam_1d requires positive L, E, and I.")
        EI = E_si * I_si
        n_el_req = max(2, min(_as_int(n_elems), 500))

        # Parse supports
        parsed_sup: list[tuple[float, bool, bool]] = []
        key_xs: set[float] = {0.0, L_si}
        for row in _extract_rows(supports):
            if not row:
                continue
            xp = max(0.0, min(L_si, _as_si(row[0], "m")))
            key_xs.add(xp)
            if len(row) == 2 and isinstance(row[1], str):
                k = row[1].strip().lower()
                if k in ("fixed", "clamp", "clamped", "cantilever"):
                    parsed_sup.append((xp, True, True))
                elif k in ("pin", "pinned", "roller", "simple"):
                    parsed_sup.append((xp, True, False))
                else:
                    raise ValueError(f"Unknown beam support type: {row[1]!r}")
            elif len(row) >= 3:
                parsed_sup.append((xp, _as_int(row[1]) != 0, _as_int(row[2]) != 0))

        # Parse loads
        point_loads: list[tuple[float, float]] = []
        udl_loads: list[tuple[float, float, float]] = []
        moment_loads: list[tuple[float, float]] = []

        for row in _extract_rows(loads):
            if not row:
                continue
            tag = row[0]
            if isinstance(tag, str):
                tl = tag.strip().lower()
                if tl in ("point", "force", "p"):
                    xp = max(0.0, min(L_si, _as_si(row[1], "m")))
                    pv = _as_si(row[2], "N")
                    point_loads.append((xp, pv))
                    key_xs.add(xp)
                elif tl in ("udl", "dist", "q"):
                    if len(row) == 2:
                        x1, x2, qv = 0.0, L_si, _as_si(row[1], "N / m")
                    else:
                        x1 = max(0.0, min(L_si, _as_si(row[1], "m")))
                        x2 = max(0.0, min(L_si, _as_si(row[2], "m")))
                        qv = _as_si(row[3], "N / m")
                    if x2 < x1:
                        x1, x2 = x2, x1
                    udl_loads.append((x1, x2, qv))
                    key_xs.add(x1)
                    key_xs.add(x2)
                elif tl in ("moment", "m"):
                    xp = max(0.0, min(L_si, _as_si(row[1], "m")))
                    mv = _as_si(row[2], "N * m")
                    moment_loads.append((xp, mv))
                    key_xs.add(xp)
                else:
                    raise ValueError(f"Unknown beam load type: {tag!r}")
            else:
                code = _as_int(tag)
                if code == 1 and len(row) >= 4:
                    xp = max(0.0, min(L_si, _as_si(row[1], "m")))
                    pv = _as_si(row[3], "N")
                    point_loads.append((xp, pv))
                    key_xs.add(xp)
                elif code == 2 and len(row) >= 4:
                    x1 = max(0.0, min(L_si, _as_si(row[1], "m")))
                    x2 = max(0.0, min(L_si, _as_si(row[2], "m")))
                    qv = _as_si(row[3], "N / m")
                    if x2 < x1:
                        x1, x2 = x2, x1
                    udl_loads.append((x1, x2, qv))
                    key_xs.add(x1)
                    key_xs.add(x2)
                elif code == 3 and len(row) >= 4:
                    xp = max(0.0, min(L_si, _as_si(row[1], "m")))
                    mv = _as_si(row[3], "N * m")
                    moment_loads.append((xp, mv))
                    key_xs.add(xp)

        # Build mesh containing all key coordinates plus uniform refinement
        base_grid = np.linspace(0.0, L_si, n_el_req + 1).tolist()
        all_xs = sorted(base_grid + list(key_xs))
        xs_list: list[float] = []
        tol_x = L_si * 1e-9
        for xv in all_xs:
            if not xs_list or (xv - xs_list[-1]) > tol_x:
                xs_list.append(xv)
        xs = np.array(xs_list, dtype=float)
        n_nodes = len(xs)
        n_el = n_nodes - 1
        n_dof = 2 * n_nodes

        K = np.zeros((n_dof, n_dof), dtype=float)
        F = np.zeros(n_dof, dtype=float)
        elem_q = np.zeros(n_el, dtype=float)

        for e_i in range(n_el):
            xa, xb = float(xs[e_i]), float(xs[e_i + 1])
            le = xb - xa
            xm = 0.5 * (xa + xb)
            ke = (EI / (le ** 3)) * np.array(
                [
                    [12.0, 6.0 * le, -12.0, 6.0 * le],
                    [6.0 * le, 4.0 * le * le, -6.0 * le, 2.0 * le * le],
                    [-12.0, -6.0 * le, 12.0, -6.0 * le],
                    [6.0 * le, 2.0 * le * le, -6.0 * le, 4.0 * le * le],
                ],
                dtype=float,
            )
            dofs = [2 * e_i, 2 * e_i + 1, 2 * e_i + 2, 2 * e_i + 3]
            for r_i, dr in enumerate(dofs):
                for c_i, dc in enumerate(dofs):
                    K[dr, dc] += ke[r_i, c_i]

            q_tot = sum(qv for x1, x2, qv in udl_loads if x1 - tol_x <= xm <= x2 + tol_x)
            elem_q[e_i] = q_tot
            if abs(q_tot) > 0.0:
                fe = q_tot * le * np.array([0.5, le / 12.0, 0.5, -le / 12.0], dtype=float)
                for r_i, dr in enumerate(dofs):
                    F[dr] += fe[r_i]

        # Point loads and point moments mapped to closest exact node
        for xp, pv in point_loads:
            idx_n = int(np.argmin(np.abs(xs - xp)))
            F[2 * idx_n] += pv
        for xp, mv in moment_loads:
            idx_n = int(np.argmin(np.abs(xs - xp)))
            F[2 * idx_n + 1] += mv

        # Boundary conditions
        fixed_dofs_set: set[int] = set()
        for xp, fw, ft in parsed_sup:
            idx_n = int(np.argmin(np.abs(xs - xp)))
            if fw:
                fixed_dofs_set.add(2 * idx_n)
            if ft:
                fixed_dofs_set.add(2 * idx_n + 1)

        if len(fixed_dofs_set) < 2:
            raise ValueError("Beam mechanism detected: at least 2 constrained DOFs are required for 1D beam stability.")

        free_dofs = [d for d in range(n_dof) if d not in fixed_dofs_set]
        if not free_dofs:
            u = np.zeros(n_dof, dtype=float)
        else:
            K_ff = K[np.ix_(free_dofs, free_dofs)]
            cond_num = float(np.linalg.cond(K_ff))
            if not math.isfinite(cond_num) or cond_num > 1e14:
                raise ValueError(
                    f"Beam mechanism detected: reduced stiffness matrix is singular/unstable (cond={cond_num:.2e})."
                )
            u_f = sp_linalg.solve(K_ff, F[free_dofs], assume_a="sym")
            u = np.zeros(n_dof, dtype=float)
            u[free_dofs] = u_f

        w_nodes = u[0::2]
        th_nodes = u[1::2]

        # Recover nodal bending moment M and shear Q from element end forces:
        # For positive downward w: M(x) = -EI * w''(x) (sagging positive), Q(x) = -EI * w'''(x)
        M_acc = np.zeros(n_nodes, dtype=float)
        Q_acc = np.zeros(n_nodes, dtype=float)
        cnt = np.zeros(n_nodes, dtype=float)

        for e_i in range(n_el):
            le = float(xs[e_i + 1] - xs[e_i])
            ke = (EI / (le ** 3)) * np.array(
                [
                    [12.0, 6.0 * le, -12.0, 6.0 * le],
                    [6.0 * le, 4.0 * le * le, -6.0 * le, 2.0 * le * le],
                    [-12.0, -6.0 * le, 12.0, -6.0 * le],
                    [6.0 * le, 2.0 * le * le, -6.0 * le, 4.0 * le * le],
                ],
                dtype=float,
            )
            ue = np.array([u[2 * e_i], u[2 * e_i + 1], u[2 * e_i + 2], u[2 * e_i + 3]], dtype=float)
            q_tot = elem_q[e_i]
            fe_eq = q_tot * le * np.array([0.5, le / 12.0, 0.5, -le / 12.0], dtype=float)
            f_end = ke @ ue - fe_eq
            # At left end (x=0): Q_left = f_end[0], M_left = -f_end[1]
            # At right end (x=le): Q_right = -f_end[2], M_right = f_end[3]
            Q_acc[e_i] += f_end[0]
            M_acc[e_i] += -f_end[1]
            cnt[e_i] += 1.0
            Q_acc[e_i + 1] += -f_end[2]
            M_acc[e_i + 1] += f_end[3]
            cnt[e_i + 1] += 1.0

        M_nodes = M_acc / np.maximum(cnt, 1.0)
        Q_nodes = Q_acc / np.maximum(cnt, 1.0)
        return np.column_stack([xs, w_nodes, th_nodes, M_nodes, Q_nodes])

    def fem_beam_max_deflection(res_or_L: Any, *args: Any) -> pint.Quantity:
        """Maximum transverse beam deflection |w| in meters (accepts `fem_beam_1d` table or direct args)."""
        tbl = fem_beam_1d(res_or_L, *args) if args else np.asarray(res_or_L, dtype=float)
        return ureg.Quantity(float(np.max(np.abs(tbl[:, 1]))), "m")

    def fem_beam_max_moment(res_or_L: Any, *args: Any) -> pint.Quantity:
        """Maximum bending moment |M| in N*m (accepts `fem_beam_1d` table or direct args)."""
        tbl = fem_beam_1d(res_or_L, *args) if args else np.asarray(res_or_L, dtype=float)
        return ureg.Quantity(float(np.max(np.abs(tbl[:, 3]))), "N * m")

    return {
        "fem_truss_2d": fem_truss_2d,
        "fem_truss_disp": fem_truss_disp,
        "fem_truss_forces": fem_truss_forces,
        "fem_truss_stresses": fem_truss_stresses,
        "fem_truss_reactions": fem_truss_reactions,
        "fem_truss_max_disp": fem_truss_max_disp,
        "fem_beam_1d": fem_beam_1d,
        "fem_beam_max_deflection": fem_beam_max_deflection,
        "fem_beam_max_moment": fem_beam_max_moment,
    }


def make_fem_builtins(origin: int = 0) -> dict[str, Any]:
    """Return FEM structural mechanics built-ins configured for worksheet `ORIGIN`."""
    return _make_truss_and_beam_builtins(origin=origin)
