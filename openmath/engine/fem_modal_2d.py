"""2D Truss Modal Analysis (Finite Element Method: K * phi = omega^2 * M * phi)
with consistent and lumped mass matrices, generalized Hermitian eigensolver
(`scipy.linalg.eigh`), and Pint physical-unit support.

Built strictly on NumPy and SciPy (BSD-3) with zero GPL dependencies.

Functions:
- `fem_truss_modal_2d(nodes, members, E, A, rho, supports, n_modes=3, mass_type="consistent", added_masses=None)`
  — assemble global stiffness K and mass M matrices, solve generalized eigenproblem,
    return natural frequencies `freqs_hz` [Hz], periods `periods_s` [s], angular frequencies
    `omega_rad_s` [rad/s], and normalized mode shapes `modes`.
- `fem_modal_first_freq(res)` — fundamental natural frequency f1 as Pint Quantity (`Hz`).
"""

from __future__ import annotations

import math
from typing import Any

import numpy as np
import pint
from scipy import linalg as sp_linalg

from openmath.engine.fem_structural import _as_int, _as_si, _extract_rows
from openmath.units import get_ureg


def _make_fem_modal_2d_builtins(origin: int = 0) -> dict[str, Any]:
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

    def fem_truss_modal_2d(
        nodes: Any,
        members: Any,
        E: Any,
        A: Any,
        rho: Any,
        supports: Any,
        n_modes: Any = 3,
        mass_type: Any = "consistent",
        added_masses: Any = None,
    ) -> dict[str, Any]:
        """Compute natural frequencies and mode shapes of a 2D pin-jointed truss.

        Parameters
        ----------
        nodes : `(N, 2)` node coordinates `[x, y]` (`m` or Pint length)
        members : `(M, 2)` connectivity `[node_i, node_j]` (or `[node_i, node_j, A_member]`)
        E : Young's modulus (`Pa` or Pint stress), scalar or per-member
        A : Cross-sectional area (`m^2` or Pint area), scalar or per-member
        rho : Material density (`kg/m^3` or Pint density), scalar or per-member
        supports : rows of `[node_idx, fix_x, fix_y]` (0/1) or `[node_idx, "pin"|"fixed"|"roller_x"|"roller_y"]`
        n_modes : number of lowest modes to return (default 3)
        mass_type : `"consistent"` (default), `"lumped"`, or `"hybrid"` (50/50)
        added_masses : optional rows of `[node_idx, mass_kg]` (`kg` or Pint mass)
        """
        node_rows = _extract_rows(nodes)
        n_nodes = len(node_rows)
        if n_nodes < 2:
            raise ValueError("fem_truss_modal_2d requires at least 2 nodes.")
        coords = np.zeros((n_nodes, 2), dtype=float)
        for idx, row in enumerate(node_rows):
            if len(row) < 2:
                raise ValueError(f"2D node row {idx} must have [x, y] coordinates.")
            coords[idx, 0] = _as_si(row[0], "m")
            coords[idx, 1] = _as_si(row[1], "m")

        mem_rows = _extract_rows(members)
        n_mems = len(mem_rows)
        if n_mems < 1:
            raise ValueError("fem_truss_modal_2d requires at least 1 member.")

        E_list = _per_member_si(E, "Pa", n_mems)
        A_list = _per_member_si(A, "m**2", n_mems)
        rho_list = _per_member_si(rho, "kg / m**3", n_mems)

        mass_mode = str(mass_type or "consistent").strip().lower()
        if mass_mode not in ("consistent", "lumped", "hybrid"):
            raise ValueError("mass_type must be 'consistent', 'lumped', or 'hybrid'.")

        n_dof = 2 * n_nodes
        K_glob = np.zeros((n_dof, n_dof), dtype=float)
        M_glob = np.zeros((n_dof, n_dof), dtype=float)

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
            rhom = rho_list[m_idx]
            if Em <= 0.0 or Am <= 0.0 or rhom < 0.0:
                raise ValueError(f"Member {m_idx} requires positive E, A and non-negative rho.")

            dx = coords[nj, 0] - coords[ni, 0]
            dy = coords[nj, 1] - coords[ni, 1]
            L_m = math.hypot(dx, dy)
            if L_m <= 1e-12:
                raise ValueError(f"Member {m_idx} has zero geometric length.")
            c = dx / L_m
            s = dy / L_m

            k_ax = Em * Am / L_m
            Ke = k_ax * np.array(
                [
                    [c * c, c * s, -c * c, -c * s],
                    [c * s, s * s, -c * s, -s * s],
                    [-c * c, -c * s, c * c, c * s],
                    [-c * s, -s * s, c * s, s * s],
                ],
                dtype=float,
            )

            m_elem = rhom * Am * L_m
            Me_cons = (m_elem / 6.0) * np.array(
                [
                    [2.0, 0.0, 1.0, 0.0],
                    [0.0, 2.0, 0.0, 1.0],
                    [1.0, 0.0, 2.0, 0.0],
                    [0.0, 1.0, 0.0, 2.0],
                ],
                dtype=float,
            )
            Me_lump = (m_elem / 2.0) * np.eye(4, dtype=float)
            if mass_mode == "consistent":
                Me = Me_cons
            elif mass_mode == "lumped":
                Me = Me_lump
            else:
                Me = 0.5 * (Me_cons + Me_lump)

            dofs = [2 * ni, 2 * ni + 1, 2 * nj, 2 * nj + 1]
            for a_i in range(4):
                for b_j in range(4):
                    K_glob[dofs[a_i], dofs[b_j]] += Ke[a_i, b_j]
                    M_glob[dofs[a_i], dofs[b_j]] += Me[a_i, b_j]

        # Optional concentrated nodal masses [node_idx, mass_kg]
        if added_masses is not None:
            for am_row in _extract_rows(added_masses):
                if len(am_row) < 2:
                    raise ValueError("Each added_masses row must be [node_idx, mass].")
                nid = _as_int(am_row[0]) - origin
                if not (0 <= nid < n_nodes):
                    raise ValueError(f"Added mass node index {nid} out of range.")
                m_add = _as_si(am_row[1], "kg")
                if m_add < 0.0:
                    raise ValueError("Added mass must be non-negative.")
                M_glob[2 * nid, 2 * nid] += m_add
                M_glob[2 * nid + 1, 2 * nid + 1] += m_add

        # Boundary conditions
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
            raise ValueError("fem_truss_modal_2d has no free DOFs.")

        K_ff = 0.5 * (K_glob[np.ix_(free_dofs, free_dofs)] + K_glob[np.ix_(free_dofs, free_dofs)].T)
        M_ff = 0.5 * (M_glob[np.ix_(free_dofs, free_dofs)] + M_glob[np.ix_(free_dofs, free_dofs)].T)

        if float(np.max(np.abs(M_ff))) <= 1e-18:
            raise ValueError("Mass matrix on free DOFs is zero (provide positive rho or added_masses).")

        eigvals, eigvecs = sp_linalg.eigh(K_ff, M_ff)
        n_req = max(1, min(int(round(float(n_modes.magnitude if isinstance(n_modes, pint.Quantity) else n_modes))), len(free_dofs)))

        freqs_hz: list[float] = []
        omega_list: list[float] = []
        periods_s: list[float] = []
        modes_out: list[list[list[float]]] = []

        for k_i in range(n_req):
            lam = float(eigvals[k_i])
            omega = math.sqrt(max(lam, 0.0))
            freq = omega / (2.0 * math.pi)
            period = (1.0 / freq) if freq > 1e-12 else float("inf")

            full_vec = np.zeros(n_dof, dtype=float)
            full_vec[free_dofs] = eigvecs[:, k_i]
            max_amp = float(np.max(np.abs(full_vec)))
            if max_amp > 1e-15:
                full_vec /= max_amp
            mode_nodes = [[float(full_vec[2 * i]), float(full_vec[2 * i + 1])] for i in range(n_nodes)]

            freqs_hz.append(float(freq))
            omega_list.append(float(omega))
            periods_s.append(float(period))
            modes_out.append(mode_nodes)

        return {
            "kind": "fem_truss_modal_2d",
            "n_nodes": n_nodes,
            "n_members": n_mems,
            "n_modes": len(freqs_hz),
            "mass_type": mass_mode,
            "freqs_hz": freqs_hz,
            "omega_rad_s": omega_list,
            "periods_s": periods_s,
            "modes": modes_out,
            "first_freq_hz": freqs_hz[0] if freqs_hz else 0.0,
        }

    def fem_modal_first_freq(res: Any) -> pint.Quantity:
        """Return fundamental natural frequency f1 from `fem_truss_modal_2d` (`Hz`)."""
        if not isinstance(res, dict) or "first_freq_hz" not in res:
            raise TypeError("fem_modal_first_freq expects a result dict from fem_truss_modal_2d(...).")
        return ureg.Quantity(float(res["first_freq_hz"]), "Hz")

    return {
        "fem_truss_modal_2d": fem_truss_modal_2d,
        "fem_modal_first_freq": fem_modal_first_freq,
    }


def make_fem_modal_2d_builtins(origin: int = 0) -> dict[str, Any]:
    """Return 2D truss modal FEM built-ins."""
    return _make_fem_modal_2d_builtins(origin=origin)
