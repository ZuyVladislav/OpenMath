"""2D Frame FEM (3 DOF/node), Beam Modal Analysis (eigenfrequencies), and Linear Euler Buckling.

Built strictly on NumPy and SciPy (`scipy.linalg`, BSD-3) with full Pint physical-unit
support and zero GPL dependencies.

2D Frame (Direct Stiffness Method, 3 DOF/node: ux, uy, rz):
- `fem_frame_2d(nodes, elements, supports, loads, E_default=None, A_default=None, I_default=None)`
- `fem_frame_disp(res)` — nodal displacements `[ux (mm), uy (mm), rz (rad)]`
- `fem_frame_forces(res)` — member end forces `[N (kN), Q_i (kN), M_i (kN*m), Q_j (kN), M_j (kN*m)]`
- `fem_frame_reactions(res)` — nodal support reactions `[Rx (kN), Ry (kN), Mz (kN*m)]`
- `fem_frame_max_disp(res)` — maximum resultant nodal displacement (`mm`)
- `fem_frame_max_moment(res)` — maximum bending moment magnitude |M| (`kN * m`)

1D Beam Modal Analysis (consistent mass matrix, `scipy.linalg.eigh`):
- `fem_beam_modes(L, E, I, rho, A, supports, n_modes=3, n_elems=20)` — natural frequencies (`Hz`)

1D Beam Linear Buckling (geometric stiffness matrix `Kg`, `scipy.linalg.eigh`):
- `fem_beam_buckling(L, E, I, supports, n_elems=20, n_modes=1)` — Euler critical load(s) (`kN`)
"""

from __future__ import annotations

import math
from typing import Any

import numpy as np
import pint
from scipy import linalg as sp_linalg
from scipy import sparse as sp_sparse
from scipy.sparse import linalg as sp_spla

from openmath.engine.fem_structural import _as_int, _as_si, _extract_rows
from openmath.units import get_ureg


def _parse_beam_supports(supports: Any, L_si: float) -> list[tuple[float, bool, bool]]:
    """Parse beam boundary conditions from a table or convenient preset name."""
    if isinstance(supports, str):
        preset = supports.strip().lower().replace("_", "-").replace(" ", "-")
        if preset in ("pinned-pinned", "pin-pin", "simply-supported", "simple", "ss"):
            return [(0.0, True, False), (L_si, True, False)]
        if preset in ("cantilever", "fixed-free", "clamped-free", "cf"):
            return [(0.0, True, True)]
        if preset in ("free-fixed", "free-clamped"):
            return [(L_si, True, True)]
        if preset in ("fixed-fixed", "clamped-clamped", "cc"):
            return [(0.0, True, True), (L_si, True, True)]
        if preset in ("fixed-pinned", "clamped-pinned", "propped", "cp"):
            return [(0.0, True, True), (L_si, True, False)]
        if preset in ("pinned-fixed", "pinned-clamped"):
            return [(0.0, True, False), (L_si, True, True)]
        raise ValueError(f"Unknown beam support preset: {supports!r}")

    parsed: list[tuple[float, bool, bool]] = []
    for row in _extract_rows(supports):
        if not row:
            continue
        xp = max(0.0, min(L_si, _as_si(row[0], "m")))
        if len(row) == 2 and isinstance(row[1], str):
            kind = row[1].strip().lower()
            if kind in ("fixed", "clamp", "clamped", "cantilever"):
                parsed.append((xp, True, True))
            elif kind in ("pin", "pinned", "roller", "simple"):
                parsed.append((xp, True, False))
            else:
                raise ValueError(f"Unknown beam support type: {row[1]!r}")
        elif len(row) >= 3:
            parsed.append((xp, _as_int(row[1]) != 0, _as_int(row[2]) != 0))
    return parsed


def _build_beam_mesh(L_si: float, parsed_sup: list[tuple[float, bool, bool]], n_elems: int) -> np.ndarray:
    key_xs = {0.0, L_si}
    for xp, _, _ in parsed_sup:
        key_xs.add(xp)
    base_grid = np.linspace(0.0, L_si, n_elems + 1).tolist()
    all_xs = sorted(base_grid + list(key_xs))
    xs_list: list[float] = []
    tol_x = L_si * 1e-9
    for xv in all_xs:
        if not xs_list or (xv - xs_list[-1]) > tol_x:
            xs_list.append(xv)
    return np.array(xs_list, dtype=float)


def _beam_fixed_dofs(xs: np.ndarray, parsed_sup: list[tuple[float, bool, bool]]) -> set[int]:
    fixed: set[int] = set()
    for xp, fw, ft in parsed_sup:
        idx_n = int(np.argmin(np.abs(xs - xp)))
        if fw:
            fixed.add(2 * idx_n)
        if ft:
            fixed.add(2 * idx_n + 1)
    return fixed


def _assemble_beam_stiffness(xs: np.ndarray, EI: float) -> np.ndarray:
    n_nodes = len(xs)
    n_dof = 2 * n_nodes
    K = np.zeros((n_dof, n_dof), dtype=float)
    for e_i in range(n_nodes - 1):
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
        dofs = [2 * e_i, 2 * e_i + 1, 2 * e_i + 2, 2 * e_i + 3]
        for r_i, dr in enumerate(dofs):
            for c_i, dc in enumerate(dofs):
                K[dr, dc] += ke[r_i, c_i]
    return K


def _make_frame_modal_builtins(origin: int = 0) -> dict[str, Any]:
    ureg = get_ureg()

    # ------------------------------------------------------------------
    # 1. 2D Frame Finite Element Solver (3 DOF/node: ux, uy, rz)
    # ------------------------------------------------------------------
    def fem_frame_2d(
        nodes: Any,
        elements: Any,
        supports: Any,
        loads: Any,
        E_default: Any = None,
        A_default: Any = None,
        I_default: Any = None,
    ) -> dict[str, Any]:
        """Solve a 2D rigid-jointed frame by the Direct Stiffness Method (ux, uy, rz).

        Parameters
        ----------
        nodes : (n_nodes, 2) array/matrix of `[x, y]` coordinates (`m` or Pint length)
        elements : (n_elems, 5) array/matrix of `[i, j, E, A, I]`
                   (or 2 cols `[i, j]` with `E_default`, `A_default`, `I_default`)
        supports : rows of `[node, fix_x, fix_y, fix_rz]` (1=fixed, 0=free)
                   or `[node, "fixed"|"pin"|"roller_y"|"roller_x"]`
        loads : rows of `[node, Fx, Fy, Mz]` (`N`, `N`, `N*m` or Pint equivalents)
        """
        node_rows = _extract_rows(nodes)
        n_nodes = len(node_rows)
        if n_nodes < 2:
            raise ValueError("fem_frame_2d requires at least 2 nodes.")
        coords = np.zeros((n_nodes, 2), dtype=float)
        for idx, row in enumerate(node_rows):
            if len(row) < 2:
                raise ValueError(f"Node row {idx} must have [x, y] coordinates.")
            coords[idx, 0] = _as_si(row[0], "m")
            coords[idx, 1] = _as_si(row[1], "m")

        elem_rows = _extract_rows(elements)
        n_elems = len(elem_rows)
        if n_elems < 1:
            raise ValueError("fem_frame_2d requires at least 1 element.")

        e_def_si = _as_si(E_default, "Pa") if E_default is not None else None
        a_def_si = _as_si(A_default, "m**2") if A_default is not None else None
        i_def_si = _as_si(I_default, "m**4") if I_default is not None else None

        n_dof = 3 * n_nodes
        rows_k = np.empty((n_elems, 36), dtype=np.int32)
        cols_k = np.empty((n_elems, 36), dtype=np.int32)
        vals_k = np.empty((n_elems, 36), dtype=float)
        elem_data: list[tuple[int, int, np.ndarray, np.ndarray]] = []

        for e_idx, row in enumerate(elem_rows):
            ni = _as_int(row[0]) - origin
            nj = _as_int(row[1]) - origin
            if not (0 <= ni < n_nodes and 0 <= nj < n_nodes) or ni == nj:
                raise ValueError(
                    f"Invalid element {e_idx} node indices ({row[0]}, {row[1]}) for {n_nodes} nodes (ORIGIN={origin})."
                )
            if len(row) >= 5:
                E_si = _as_si(row[2], "Pa")
                A_si = _as_si(row[3], "m**2")
                I_si = _as_si(row[4], "m**4")
            else:
                if e_def_si is None or a_def_si is None or i_def_si is None:
                    raise ValueError(
                        "Elements must provide [i, j, E, A, I] or pass E_default, A_default, and I_default."
                    )
                E_si, A_si, I_si = e_def_si, a_def_si, i_def_si
            if E_si <= 0.0 or A_si <= 0.0 or I_si <= 0.0:
                raise ValueError(f"Element {e_idx} requires positive E, A, and I.")

            dx = coords[nj, 0] - coords[ni, 0]
            dy = coords[nj, 1] - coords[ni, 1]
            L_e = math.hypot(dx, dy)
            if L_e <= 1e-12:
                raise ValueError(f"Element {e_idx} has zero length.")
            c = dx / L_e
            s = dy / L_e

            ka = (E_si * A_si) / L_e
            kb = (E_si * I_si) / (L_e ** 3)
            k_loc = np.array(
                [
                    [ka, 0.0, 0.0, -ka, 0.0, 0.0],
                    [0.0, 12.0 * kb, 6.0 * L_e * kb, 0.0, -12.0 * kb, 6.0 * L_e * kb],
                    [0.0, 6.0 * L_e * kb, 4.0 * L_e * L_e * kb, 0.0, -6.0 * L_e * kb, 2.0 * L_e * L_e * kb],
                    [-ka, 0.0, 0.0, ka, 0.0, 0.0],
                    [0.0, -12.0 * kb, -6.0 * L_e * kb, 0.0, 12.0 * kb, -6.0 * L_e * kb],
                    [0.0, 6.0 * L_e * kb, 2.0 * L_e * L_e * kb, 0.0, -6.0 * L_e * kb, 4.0 * L_e * L_e * kb],
                ],
                dtype=float,
            )
            T = np.array(
                [
                    [c, s, 0.0, 0.0, 0.0, 0.0],
                    [-s, c, 0.0, 0.0, 0.0, 0.0],
                    [0.0, 0.0, 1.0, 0.0, 0.0, 0.0],
                    [0.0, 0.0, 0.0, c, s, 0.0],
                    [0.0, 0.0, 0.0, -s, c, 0.0],
                    [0.0, 0.0, 0.0, 0.0, 0.0, 1.0],
                ],
                dtype=float,
            )
            k_glob = T.T @ k_loc @ T
            dofs_arr = np.array([3 * ni, 3 * ni + 1, 3 * ni + 2, 3 * nj, 3 * nj + 1, 3 * nj + 2], dtype=np.int32)
            rows_k[e_idx] = np.repeat(dofs_arr, 6)
            cols_k[e_idx] = np.tile(dofs_arr, 6)
            vals_k[e_idx] = k_glob.ravel()
            elem_data.append((ni, nj, k_loc, T))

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
                if kind in ("fixed", "clamp", "clamped"):
                    fixed_dofs_set.update((3 * n_i, 3 * n_i + 1, 3 * n_i + 2))
                elif kind in ("pin", "pinned", "hinge", "xy"):
                    fixed_dofs_set.update((3 * n_i, 3 * n_i + 1))
                elif kind in ("roller", "roller_y", "y"):
                    fixed_dofs_set.add(3 * n_i + 1)
                elif kind in ("roller_x", "x"):
                    fixed_dofs_set.add(3 * n_i)
                else:
                    raise ValueError(f"Unknown frame support type: {row[1]!r}")
            elif len(row) >= 4:
                if _as_int(row[1]) != 0:
                    fixed_dofs_set.add(3 * n_i)
                if _as_int(row[2]) != 0:
                    fixed_dofs_set.add(3 * n_i + 1)
                if _as_int(row[3]) != 0:
                    fixed_dofs_set.add(3 * n_i + 2)
            elif len(row) == 3:
                if _as_int(row[1]) != 0:
                    fixed_dofs_set.add(3 * n_i)
                if _as_int(row[2]) != 0:
                    fixed_dofs_set.add(3 * n_i + 1)

        if len(fixed_dofs_set) < 3:
            raise ValueError("Frame mechanism detected: at least 3 constrained DOFs are required for 2D stability.")

        # Parse nodal loads [node, Fx, Fy, Mz]
        F = np.zeros(n_dof, dtype=float)
        for row in _extract_rows(loads):
            if len(row) < 3:
                continue
            n_i = _as_int(row[0]) - origin
            if not (0 <= n_i < n_nodes):
                raise ValueError(f"Load node index {row[0]} out of range (ORIGIN={origin}).")
            F[3 * n_i] += _as_si(row[1], "N")
            F[3 * n_i + 1] += _as_si(row[2], "N")
            if len(row) >= 4:
                F[3 * n_i + 2] += _as_si(row[3], "N * m")

        free_dofs = [d for d in range(n_dof) if d not in fixed_dofs_set]
        if not free_dofs:
            u = np.zeros(n_dof, dtype=float)
        else:
            K_ff = K_sparse[free_dofs, :][:, free_dofs].tocsc()
            if len(free_dofs) <= 120:
                cond_num = float(np.linalg.cond(K_ff.toarray()))
                if not math.isfinite(cond_num) or cond_num > 1e14:
                    raise ValueError(
                        f"Frame mechanism detected: reduced stiffness matrix is singular/unstable (cond={cond_num:.2e})."
                    )
            try:
                u_f = sp_spla.spsolve(K_ff, F[free_dofs])
            except Exception as exc:
                raise ValueError(f"Frame stiffness matrix is singular: {exc}") from exc
            if not np.all(np.isfinite(u_f)):
                raise ValueError("Frame mechanism detected: reduced stiffness matrix is singular/unstable.")
            u = np.zeros(n_dof, dtype=float)
            u[free_dofs] = u_f

        # Reactions R = K*u - F (non-zero only at constrained DOFs)
        R = K_sparse @ u - F
        R[free_dofs] = 0.0

        # Member internal forces [N (tension > 0), Q_i, M_i, Q_j, M_j] in SI (N, N*m)
        forces_si = np.zeros((n_elems, 5), dtype=float)
        for e_idx, (ni, nj, k_loc, T) in enumerate(elem_data):
            dofs = [3 * ni, 3 * ni + 1, 3 * ni + 2, 3 * nj, 3 * nj + 1, 3 * nj + 2]
            u_e = u[dofs]
            f_loc = k_loc @ (T @ u_e)
            N_ax = float(f_loc[3])
            Q_i = float(f_loc[1])
            M_i = float(-f_loc[2])
            Q_j = float(-f_loc[4])
            M_j = float(f_loc[5])
            forces_si[e_idx] = [N_ax, Q_i, M_i, Q_j, M_j]

        disp_mat = u.reshape(n_nodes, 3)
        react_mat = R.reshape(n_nodes, 3)
        max_d = float(np.max(np.hypot(disp_mat[:, 0], disp_mat[:, 1])))
        max_m = float(np.max(np.abs(forces_si[:, [2, 4]])))

        return {
            "kind": "fem_frame_2d",
            "disp": disp_mat.tolist(),
            "forces": forces_si.tolist(),
            "reactions": react_mat.tolist(),
            "max_disp": max_d,
            "max_moment": max_m,
            "units": {
                "disp": ["mm", "mm", "rad"],
                "forces": ["kN", "kN", "kN*m", "kN", "kN*m"],
                "reactions": ["kN", "kN", "kN*m"],
                "max_disp": "mm",
                "max_moment": "kN*m",
            },
        }

    def fem_frame_disp(res: Any) -> np.ndarray:
        """Return `(n_nodes, 3)` nodal displacements `[ux (mm), uy (mm), rz (rad)]`."""
        if not isinstance(res, dict) or "disp" not in res:
            raise TypeError("fem_frame_disp expects a result returned by fem_frame_2d(...).")
        arr = np.asarray(res["disp"], dtype=float).copy()
        arr[:, 0] *= 1e3
        arr[:, 1] *= 1e3
        return arr

    def fem_frame_forces(res: Any) -> np.ndarray:
        """Return `(n_elems, 5)` internal forces `[N (kN), Q_i (kN), M_i (kN*m), Q_j (kN), M_j (kN*m)]`."""
        if not isinstance(res, dict) or "forces" not in res:
            raise TypeError("fem_frame_forces expects a result returned by fem_frame_2d(...).")
        return np.asarray(res["forces"], dtype=float) * 1e-3

    def fem_frame_reactions(res: Any) -> np.ndarray:
        """Return `(n_nodes, 3)` nodal reactions `[Rx (kN), Ry (kN), Mz (kN*m)]`."""
        if not isinstance(res, dict) or "reactions" not in res:
            raise TypeError("fem_frame_reactions expects a result returned by fem_frame_2d(...).")
        return np.asarray(res["reactions"], dtype=float) * 1e-3

    def fem_frame_max_disp(res: Any) -> pint.Quantity:
        """Return maximum resultant nodal translation displacement as Pint Quantity (`mm`)."""
        if not isinstance(res, dict) or "max_disp" not in res:
            raise TypeError("fem_frame_max_disp expects a result returned by fem_frame_2d(...).")
        return ureg.Quantity(float(res["max_disp"]) * 1e3, "mm")

    def fem_frame_max_moment(res: Any) -> pint.Quantity:
        """Return maximum bending moment magnitude |M| as Pint Quantity (`kN * m`)."""
        if not isinstance(res, dict) or "max_moment" not in res:
            raise TypeError("fem_frame_max_moment expects a result returned by fem_frame_2d(...).")
        return ureg.Quantity(float(res["max_moment"]) * 1e-3, "kN * m")

    # ------------------------------------------------------------------
    # 2. 1D Beam Modal Analysis (Consistent Mass Matrix, eigenfrequencies in Hz)
    # ------------------------------------------------------------------
    def fem_beam_modes(
        L: Any,
        E: Any,
        I: Any,
        rho: Any,
        A: Any,
        supports: Any,
        n_modes: Any = 3,
        n_elems: Any = 20,
    ) -> pint.Quantity:
        """Compute natural transverse vibration frequencies `[f1, f2, ...]` in Hz.

        Solves generalized symmetric eigenvalue problem `K_ff * phi = omega^2 * M_ff * phi`
        using Euler-Bernoulli Hermite elements and the consistent mass matrix.
        """
        L_si = _as_si(L, "m")
        E_si = _as_si(E, "Pa")
        I_si = _as_si(I, "m**4")
        rho_si = _as_si(rho, "kg / m**3")
        A_si = _as_si(A, "m**2")
        if L_si <= 0.0 or E_si <= 0.0 or I_si <= 0.0 or rho_si <= 0.0 or A_si <= 0.0:
            raise ValueError("fem_beam_modes requires positive L, E, I, rho, and A.")

        n_m = max(1, _as_int(n_modes))
        n_el = max(4, min(_as_int(n_elems), 400))
        parsed_sup = _parse_beam_supports(supports, L_si)
        xs = _build_beam_mesh(L_si, parsed_sup, n_el)
        n_nodes = len(xs)
        n_dof = 2 * n_nodes

        K = _assemble_beam_stiffness(xs, E_si * I_si)
        M = np.zeros((n_dof, n_dof), dtype=float)
        m_lin = rho_si * A_si
        for e_i in range(n_nodes - 1):
            le = float(xs[e_i + 1] - xs[e_i])
            me = (m_lin * le / 420.0) * np.array(
                [
                    [156.0, 22.0 * le, 54.0, -13.0 * le],
                    [22.0 * le, 4.0 * le * le, 13.0 * le, -3.0 * le * le],
                    [54.0, 13.0 * le, 156.0, -22.0 * le],
                    [-13.0 * le, -3.0 * le * le, -22.0 * le, 4.0 * le * le],
                ],
                dtype=float,
            )
            dofs = [2 * e_i, 2 * e_i + 1, 2 * e_i + 2, 2 * e_i + 3]
            for r_i, dr in enumerate(dofs):
                for c_i, dc in enumerate(dofs):
                    M[dr, dc] += me[r_i, c_i]

        fixed = _beam_fixed_dofs(xs, parsed_sup)
        if len(fixed) < 2:
            raise ValueError("fem_beam_modes requires at least 2 constrained DOFs to prevent rigid-body modes.")
        free = [d for d in range(n_dof) if d not in fixed]
        if len(free) < n_m:
            raise ValueError(f"Requested {n_m} modes, but mesh has only {len(free)} free DOFs.")

        K_ff = K[np.ix_(free, free)]
        M_ff = M[np.ix_(free, free)]
        eigvals = sp_linalg.eigh(K_ff, M_ff, eigvals_only=True, subset_by_index=[0, n_m - 1])
        freqs_hz = np.sqrt(np.maximum(eigvals, 0.0)) / (2.0 * math.pi)
        return ureg.Quantity(freqs_hz, "Hz")

    # ------------------------------------------------------------------
    # 3. 1D Beam Linear Euler Buckling (Geometric Stiffness Matrix Kg, kN)
    # ------------------------------------------------------------------
    def fem_beam_buckling(
        L: Any,
        E: Any,
        I: Any,
        supports: Any,
        n_elems: Any = 20,
        n_modes: Any = 1,
    ) -> pint.Quantity:
        """Compute Euler critical axial buckling load P_cr in kN.

        Solves `K_g * phi = (1 / P_cr) * K * phi` via `scipy.linalg.eigh(Kg_ff, K_ff)`
        so that `K_ff` is strictly SPD and positive eigenvalues directly yield `P_cr = 1 / mu`.
        """
        L_si = _as_si(L, "m")
        E_si = _as_si(E, "Pa")
        I_si = _as_si(I, "m**4")
        if L_si <= 0.0 or E_si <= 0.0 or I_si <= 0.0:
            raise ValueError("fem_beam_buckling requires positive L, E, and I.")

        n_el = max(4, min(_as_int(n_elems), 400))
        n_m = max(1, _as_int(n_modes))
        parsed_sup = _parse_beam_supports(supports, L_si)
        xs = _build_beam_mesh(L_si, parsed_sup, n_el)
        n_nodes = len(xs)
        n_dof = 2 * n_nodes

        K = _assemble_beam_stiffness(xs, E_si * I_si)
        Kg = np.zeros((n_dof, n_dof), dtype=float)
        for e_i in range(n_nodes - 1):
            le = float(xs[e_i + 1] - xs[e_i])
            kge = (1.0 / (30.0 * le)) * np.array(
                [
                    [36.0, 3.0 * le, -36.0, 3.0 * le],
                    [3.0 * le, 4.0 * le * le, -3.0 * le, -le * le],
                    [-36.0, -3.0 * le, 36.0, -3.0 * le],
                    [3.0 * le, -le * le, -3.0 * le, 4.0 * le * le],
                ],
                dtype=float,
            )
            dofs = [2 * e_i, 2 * e_i + 1, 2 * e_i + 2, 2 * e_i + 3]
            for r_i, dr in enumerate(dofs):
                for c_i, dc in enumerate(dofs):
                    Kg[dr, dc] += kge[r_i, c_i]

        fixed = _beam_fixed_dofs(xs, parsed_sup)
        if len(fixed) < 2:
            raise ValueError("fem_beam_buckling requires at least 2 constrained DOFs.")
        free = [d for d in range(n_dof) if d not in fixed]
        if len(free) < n_m:
            raise ValueError(f"Requested {n_m} buckling modes, but mesh has only {len(free)} free DOFs.")

        K_ff = K[np.ix_(free, free)]
        Kg_ff = Kg[np.ix_(free, free)]
        # Largest positive mu = 1 / P_cr corresponds to smallest positive P_cr
        mu_vals = sp_linalg.eigh(Kg_ff, K_ff, eigvals_only=True)
        pos_mu = np.sort(mu_vals[mu_vals > 1e-18])[::-1]
        if len(pos_mu) < n_m:
            raise RuntimeError("No positive buckling load found for the given boundary conditions.")
        p_cr_kn = (1.0 / pos_mu[:n_m]) * 1e-3
        if n_m == 1:
            return ureg.Quantity(float(p_cr_kn[0]), "kN")
        return ureg.Quantity(p_cr_kn, "kN")

    return {
        "fem_frame_2d": fem_frame_2d,
        "fem_frame_disp": fem_frame_disp,
        "fem_frame_forces": fem_frame_forces,
        "fem_frame_reactions": fem_frame_reactions,
        "fem_frame_max_disp": fem_frame_max_disp,
        "fem_frame_max_moment": fem_frame_max_moment,
        "fem_beam_modes": fem_beam_modes,
        "fem_beam_buckling": fem_beam_buckling,
    }


def make_fem_frame_modal_builtins(origin: int = 0) -> dict[str, Any]:
    """Return 2D frame, modal, and buckling FEM built-ins configured for worksheet `ORIGIN`."""
    return _make_frame_modal_builtins(origin=origin)
