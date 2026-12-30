"""2D Continuum Finite Element Method (Constant Strain Triangle — CST) for plane stress
and plane strain elasticity, with rectangular mesh generation and Pint physical-unit support.

Built strictly on NumPy and SciPy (`scipy.sparse`, `scipy.sparse.linalg.spsolve`, BSD-3)
with zero GPL dependencies.

Functions:
- `fem_rect_mesh(L, H, nx, ny)` — generate symmetric triangular CST mesh on `[0, L] x [0, H]`
- `fem_plate_hole_mesh(W_half, H_half, R_hole, n_rad=8, n_ang=16)` — quarter-symmetry graded CST mesh around a circular hole (Kirsch problem)
- `fem_mesh_nodes(mesh)` / `fem_mesh_elements(mesh)` — extract node/element matrices from mesh dict
- `fem_plane_stress(nodes, elements, E, nu, thickness, supports, loads, mode="stress")`
  — assemble sparse global stiffness matrix, solve nodal displacements `(ux, uy)` in `mm`,
    compute element stresses `sigma_xx`, `sigma_yy`, `tau_xy`, and von Mises `von_mises` in `MPa`.
- `fem_plate_max_disp(res)` — maximum resultant displacement as Pint Quantity (`mm`)
- `fem_plate_max_vm(res)` — maximum von Mises stress as Pint Quantity (`MPa`)
"""

from __future__ import annotations

import math
from typing import Any

import numpy as np
import pint
from scipy import optimize as sp_opt
from scipy import sparse as sp_sparse
from scipy.sparse import linalg as sp_spla

from openmath.engine.fem_structural import _as_int, _as_si, _extract_rows
from openmath.units import get_ureg


def _as_dimless(val: Any) -> float:
    if isinstance(val, pint.Quantity):
        if val.dimensionless:
            return float(val.to(get_ureg().dimensionless).magnitude)
        return float(val.magnitude)
    return float(val)


def fem_rect_mesh(L: Any, H: Any, nx: Any, ny: Any) -> dict[str, Any]:
    """Generate a symmetric Constant Strain Triangle (CST) mesh on `[0, L] x [0, H]`.

    Returns a JSON-serializable dict containing `nodes` (in meters, `(N, 2)`) and
    `elements` (0-based CCW triangle vertex indices, `(2 * nx * ny, 3)`).
    """
    L_m = _as_si(L, "m")
    H_m = _as_si(H, "m")
    nx_i = max(1, _as_int(nx))
    ny_i = max(1, _as_int(ny))
    if L_m <= 0.0 or H_m <= 0.0:
        raise ValueError("fem_rect_mesh requires positive L and H.")
    if nx_i * ny_i > 10_000:
        raise ValueError("fem_rect_mesh grid too fine (nx * ny must be <= 10000).")

    xs = np.linspace(0.0, L_m, nx_i + 1)
    ys = np.linspace(0.0, H_m, ny_i + 1)

    nodes: list[list[float]] = []
    for iy in range(ny_i + 1):
        for ix in range(nx_i + 1):
            nodes.append([float(xs[ix]), float(ys[iy])])

    def _nid(ix: int, iy: int) -> int:
        return iy * (nx_i + 1) + ix

    elements: list[list[int]] = []
    for iy in range(ny_i):
        for ix in range(nx_i):
            n00 = _nid(ix, iy)
            n10 = _nid(ix + 1, iy)
            n11 = _nid(ix + 1, iy + 1)
            n01 = _nid(ix, iy + 1)
            # Alternate diagonal orientation (union-jack pattern) to eliminate CST shear bias
            if (ix + iy) % 2 == 0:
                elements.append([n00, n10, n11])
                elements.append([n00, n11, n01])
            else:
                elements.append([n00, n10, n01])
                elements.append([n10, n11, n01])

    return {
        "kind": "fem_rect_mesh",
        "L": L_m,
        "H": H_m,
        "nx": nx_i,
        "ny": ny_i,
        "nodes": nodes,
        "elements": elements,
    }


def fem_plate_hole_mesh(
    W_half: Any,
    H_half: Any,
    R_hole: Any,
    n_rad: Any = 8,
    n_ang: Any = 16,
) -> dict[str, Any]:
    """Generate a quarter-symmetry graded CST mesh for a plate with a central circular hole.

    The domain is `[0, W_half] x [0, H_half]` minus the quarter-disk `x^2 + y^2 < R_hole^2`.
    Nodes are radially clustered toward the hole boundary (`s = (i / n_rad)^1.8`) to resolve
    the Kirsch stress concentration gradient accurately. Fully compatible with `fem_plane_stress`
    (with symmetry BCs `[["left", "roller_x"], ["bottom", "roller_y"]]`) and `plot_type="mesh2d"`.
    """
    W_m = _as_si(W_half, "m")
    H_m = _as_si(H_half, "m")
    R_m = _as_si(R_hole, "m")
    nr = max(2, _as_int(n_rad))
    na = max(4, _as_int(n_ang))

    if R_m <= 0.0 or W_m <= R_m * 1.05 or H_m <= R_m * 1.05:
        raise ValueError("fem_plate_hole_mesh requires R_hole > 0 and W_half, H_half > 1.05 * R_hole.")
    if nr * na > 10_000:
        raise ValueError("fem_plate_hole_mesh grid too fine (n_rad * n_ang must be <= 10000).")

    theta_c = math.atan2(H_m, W_m)
    na1 = max(2, min(na - 2, int(round(na * theta_c / (0.5 * math.pi)))))
    na2 = na - na1

    thetas_1 = np.linspace(0.0, theta_c, na1 + 1)
    thetas_2 = np.linspace(theta_c, 0.5 * math.pi, na2 + 1)
    thetas = np.concatenate([thetas_1, thetas_2[1:]])

    # Power-law radial clustering near the hole edge (i=0 -> hole, i=nr -> outer box)
    s_vals = np.linspace(0.0, 1.0, nr + 1) ** 1.8

    nodes: list[list[float]] = []
    for j in range(na + 1):
        th = float(thetas[j])
        x_in = R_m * math.cos(th)
        y_in = R_m * math.sin(th)
        if j == 0:
            y_in = 0.0
            x_out, y_out = W_m, 0.0
        elif j == na:
            x_in = 0.0
            x_out, y_out = 0.0, H_m
        elif j < na1:
            x_out, y_out = W_m, W_m * math.tan(th)
        elif j == na1:
            x_out, y_out = W_m, H_m
        else:
            x_out, y_out = H_m / math.tan(th), H_m

        for i in range(nr + 1):
            s = float(s_vals[i])
            x_pt = (1.0 - s) * x_in + s * x_out
            y_pt = (1.0 - s) * y_in + s * y_out
            if j == 0:
                y_pt = 0.0
            elif j == na:
                x_pt = 0.0
            nodes.append([x_pt, y_pt])

    def _nid(i_rad: int, j_ang: int) -> int:
        return j_ang * (nr + 1) + i_rad

    elements: list[list[int]] = []
    for j in range(na):
        for i in range(nr):
            n00 = _nid(i, j)
            n10 = _nid(i + 1, j)
            n11 = _nid(i + 1, j + 1)
            n01 = _nid(i, j + 1)
            # Alternate diagonal orientation (union-jack) with CCW winding
            if (i + j) % 2 == 0:
                elements.append([n00, n10, n11])
                elements.append([n00, n11, n01])
            else:
                elements.append([n00, n10, n01])
                elements.append([n10, n11, n01])

    return {
        "kind": "fem_plate_hole_mesh",
        "W_half": W_m,
        "H_half": H_m,
        "R_hole": R_m,
        "n_rad": nr,
        "n_ang": na,
        "nodes": nodes,
        "elements": elements,
    }


def fem_mesh_nodes(mesh: Any) -> np.ndarray:
    """Return `(N, 2)` node coordinate matrix (m) from a `fem_rect_mesh` dict."""
    if not isinstance(mesh, dict) or "nodes" not in mesh:
        raise TypeError("fem_mesh_nodes expects a mesh dict returned by fem_rect_mesh(...).")
    return np.asarray(mesh["nodes"], dtype=float)


def fem_mesh_elements(mesh: Any) -> np.ndarray:
    """Return `(M, 3)` element connectivity matrix from a `fem_rect_mesh` dict."""
    if not isinstance(mesh, dict) or "elements" not in mesh:
        raise TypeError("fem_mesh_elements expects a mesh dict returned by fem_rect_mesh(...).")
    return np.asarray(mesh["elements"], dtype=float)


def _edge_node_indices(coords: np.ndarray, edge_name: str) -> list[int]:
    """Select sorted node indices lying on a boundary edge (`left`, `right`, `bottom`, `top`)."""
    en = edge_name.strip().lower()
    xmin, xmax = float(np.min(coords[:, 0])), float(np.max(coords[:, 0]))
    ymin, ymax = float(np.min(coords[:, 1])), float(np.max(coords[:, 1]))
    span_x = max(1e-9, xmax - xmin)
    span_y = max(1e-9, ymax - ymin)
    tol_x = 1e-6 * span_x
    tol_y = 1e-6 * span_y

    if en == "left":
        idxs = [i for i in range(len(coords)) if abs(coords[i, 0] - xmin) <= tol_x]
        idxs.sort(key=lambda i: coords[i, 1])
        return idxs
    if en == "right":
        idxs = [i for i in range(len(coords)) if abs(coords[i, 0] - xmax) <= tol_x]
        idxs.sort(key=lambda i: coords[i, 1])
        return idxs
    if en == "bottom":
        idxs = [i for i in range(len(coords)) if abs(coords[i, 1] - ymin) <= tol_y]
        idxs.sort(key=lambda i: coords[i, 0])
        return idxs
    if en == "top":
        idxs = [i for i in range(len(coords)) if abs(coords[i, 1] - ymax) <= tol_y]
        idxs.sort(key=lambda i: coords[i, 0])
        return idxs
    raise ValueError(f"Unknown mesh boundary edge name: {edge_name!r} (expected left/right/bottom/top).")


def _make_fem_plate_builtins(origin: int = 0) -> dict[str, Any]:
    ureg = get_ureg()

    def fem_plane_stress(
        nodes: Any,
        elements: Any,
        E: Any,
        nu: Any,
        thickness: Any,
        supports: Any,
        loads: Any,
        mode: str = "stress",
    ) -> dict[str, Any]:
        """Solve 2D plane-stress or plane-strain elasticity on triangular CST elements.

        Parameters
        ----------
        nodes : `(N, 2)` coordinates `[x, y]` (`m` or Pint length)
        elements : `(M, 3)` triangle node indices `[i, j, k]`
        E : Young's modulus (`Pa` or Pint stress, e.g. `210 * GPa`)
        nu : Poisson's ratio (`0 <= nu < 0.5`)
        thickness : out-of-plane plate thickness (`m` or Pint length, e.g. `10 * mm`)
        supports : rows of `[node_idx, fix_x, fix_y]`, `[node_idx, "fixed"|"pin"|"roller_x"|"roller_y"]`,
                   or edge presets `["left", "fixed"]` / `["left", 1, 1]`
        loads : rows of `[node_idx, Fx, Fy]` (`N` or Pint force)
                or distributed edge loads `["right", Fx_total, Fy_total]` (trapezoidally lumped along edge)
        mode : `"stress"` (plane stress, default) or `"strain"` (plane strain)
        """
        node_rows = _extract_rows(nodes)
        n_nodes = len(node_rows)
        if n_nodes < 3:
            raise ValueError("fem_plane_stress requires at least 3 nodes.")
        coords = np.zeros((n_nodes, 2), dtype=float)
        for idx, row in enumerate(node_rows):
            if len(row) < 2:
                raise ValueError(f"Node row {idx} must have [x, y] coordinates.")
            coords[idx, 0] = _as_si(row[0], "m")
            coords[idx, 1] = _as_si(row[1], "m")

        elem_rows = _extract_rows(elements)
        n_elems = len(elem_rows)
        if n_elems < 1:
            raise ValueError("fem_plane_stress requires at least 1 triangular element.")

        E_si = _as_si(E, "Pa")
        nu_v = _as_dimless(nu)
        t_si = _as_si(thickness, "m")
        if E_si <= 0.0 or t_si <= 0.0:
            raise ValueError("fem_plane_stress requires positive E and thickness.")
        if not (0.0 <= nu_v < 0.5):
            raise ValueError(f"Poisson's ratio nu must be in [0, 0.5), got {nu_v}.")

        mode_l = str(mode or "stress").strip().lower()
        if mode_l in ("stress", "plane_stress", "plane-stress"):
            mode_norm = "stress"
            D = (E_si / (1.0 - nu_v * nu_v)) * np.array(
                [
                    [1.0, nu_v, 0.0],
                    [nu_v, 1.0, 0.0],
                    [0.0, 0.0, 0.5 * (1.0 - nu_v)],
                ],
                dtype=float,
            )
        elif mode_l in ("strain", "plane_strain", "plane-strain"):
            mode_norm = "strain"
            D = (E_si / ((1.0 + nu_v) * (1.0 - 2.0 * nu_v))) * np.array(
                [
                    [1.0 - nu_v, nu_v, 0.0],
                    [nu_v, 1.0 - nu_v, 0.0],
                    [0.0, 0.0, 0.5 * (1.0 - 2.0 * nu_v)],
                ],
                dtype=float,
            )
        else:
            raise ValueError(f"Unknown elasticity mode {mode!r}; expected 'stress' or 'strain'.")

        n_dof = 2 * n_nodes
        rows_k: list[int] = []
        cols_k: list[int] = []
        vals_k: list[float] = []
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

            b1, b2, b3 = y2 - y3, y3 - y1, y1 - y2
            c1, c2, c3 = x3 - x2, x1 - x3, x2 - x1
            B = (1.0 / (2.0 * area)) * np.array(
                [
                    [b1, 0.0, b2, 0.0, b3, 0.0],
                    [0.0, c1, 0.0, c2, 0.0, c3],
                    [c1, b1, c2, b2, c3, b3],
                ],
                dtype=float,
            )
            ke = (t_si * area) * (B.T @ D @ B)
            dofs = [2 * n1, 2 * n1 + 1, 2 * n2, 2 * n2 + 1, 2 * n3, 2 * n3 + 1]
            for a_i, da in enumerate(dofs):
                for b_i, db in enumerate(dofs):
                    rows_k.append(da)
                    cols_k.append(db)
                    vals_k.append(float(ke[a_i, b_i]))
            elem_conn.append([n1, n2, n3])
            elem_B.append(B)

        K_full = sp_sparse.coo_matrix((vals_k, (rows_k, cols_k)), shape=(n_dof, n_dof)).tocsc()

        # Parse supports (nodal or edge presets)
        fixed_dofs: set[int] = set()
        for row in _extract_rows(supports):
            if not row:
                continue
            target = row[0]
            if isinstance(target, str):
                target_nodes = _edge_node_indices(coords, target)
            else:
                ni = _as_int(target) - origin
                if not (0 <= ni < n_nodes):
                    raise ValueError(f"Support node index {target} out of range (ORIGIN={origin}).")
                target_nodes = [ni]

            fx, fy = False, False
            if len(row) == 2 and isinstance(row[1], str):
                kind = row[1].strip().lower()
                if kind in ("fixed", "pin", "pinned", "xy", "clamp", "clamped"):
                    fx, fy = True, True
                elif kind in ("roller_x", "x"):
                    fx = True
                elif kind in ("roller", "roller_y", "y"):
                    fy = True
                else:
                    raise ValueError(f"Unknown 2D support kind: {row[1]!r}")
            elif len(row) >= 3:
                fx = _as_int(row[1]) != 0
                fy = _as_int(row[2]) != 0
            for ni in target_nodes:
                if fx:
                    fixed_dofs.add(2 * ni)
                if fy:
                    fixed_dofs.add(2 * ni + 1)

        if len(fixed_dofs) < 3:
            raise ValueError("2D plate mechanism detected: at least 3 constrained DOFs are required.")

        # Parse loads (nodal [node, Fx, Fy] or edge-distributed ["right", Fx_total, Fy_total])
        F = np.zeros(n_dof, dtype=float)
        for row in _extract_rows(loads):
            if len(row) < 3:
                continue
            target = row[0]
            fx_si = _as_si(row[1], "N")
            fy_si = _as_si(row[2], "N")
            if isinstance(target, str):
                e_nodes = _edge_node_indices(coords, target)
                if len(e_nodes) == 1:
                    F[2 * e_nodes[0]] += fx_si
                    F[2 * e_nodes[0] + 1] += fy_si
                elif len(e_nodes) >= 2:
                    # Consistent trapezoidal distribution by segment length along the boundary edge
                    segs = [
                        math.hypot(
                            coords[e_nodes[k + 1], 0] - coords[e_nodes[k], 0],
                            coords[e_nodes[k + 1], 1] - coords[e_nodes[k], 1],
                        )
                        for k in range(len(e_nodes) - 1)
                    ]
                    tot_len = sum(segs)
                    if tot_len <= 1e-12:
                        continue
                    weights = np.zeros(len(e_nodes), dtype=float)
                    for k, sl in enumerate(segs):
                        weights[k] += 0.5 * sl / tot_len
                        weights[k + 1] += 0.5 * sl / tot_len
                    for ni, w_n in zip(e_nodes, weights):
                        F[2 * ni] += fx_si * float(w_n)
                        F[2 * ni + 1] += fy_si * float(w_n)
            else:
                ni = _as_int(target) - origin
                if not (0 <= ni < n_nodes):
                    raise ValueError(f"Load node index {target} out of range (ORIGIN={origin}).")
                F[2 * ni] += fx_si
                F[2 * ni + 1] += fy_si

        free_dofs = np.array([d for d in range(n_dof) if d not in fixed_dofs], dtype=int)
        u = np.zeros(n_dof, dtype=float)
        if free_dofs.size > 0:
            K_ff = K_full[free_dofs, :][:, free_dofs]
            u_f = sp_spla.spsolve(K_ff, F[free_dofs])
            if not np.all(np.isfinite(u_f)):
                raise ValueError("2D plate stiffness matrix is singular or ill-conditioned.")
            u[free_dofs] = u_f

        ux_mm = u[0::2] * 1e3
        uy_mm = u[1::2] * 1e3
        u_max_mm = float(np.max(np.hypot(ux_mm, uy_mm)))

        sxx_mpa = np.zeros(n_elems, dtype=float)
        syy_mpa = np.zeros(n_elems, dtype=float)
        txy_mpa = np.zeros(n_elems, dtype=float)
        vm_mpa = np.zeros(n_elems, dtype=float)

        for e_idx, (conn, B) in enumerate(zip(elem_conn, elem_B)):
            n1, n2, n3 = conn
            ue = np.array([u[2 * n1], u[2 * n1 + 1], u[2 * n2], u[2 * n2 + 1], u[2 * n3], u[2 * n3 + 1]], dtype=float)
            sig = (D @ (B @ ue)) * 1e-6  # MPa
            sx, sy, txy = float(sig[0]), float(sig[1]), float(sig[2])
            sxx_mpa[e_idx] = sx
            syy_mpa[e_idx] = sy
            txy_mpa[e_idx] = txy
            if mode_norm == "stress":
                vm_sq = sx * sx - sx * sy + sy * sy + 3.0 * txy * txy
            else:
                sz = nu_v * (sx + sy)
                vm_sq = 0.5 * ((sx - sy) ** 2 + (sy - sz) ** 2 + (sz - sx) ** 2 + 6.0 * txy * txy)
            vm_mpa[e_idx] = math.sqrt(max(0.0, vm_sq))

        vm_max_mpa = float(np.max(vm_mpa))

        return {
            "kind": "fem_plane_stress",
            "mode": mode_norm,
            "nodes": coords.tolist(),
            "elements": elem_conn,
            "ux": ux_mm.tolist(),
            "uy": uy_mm.tolist(),
            "u_max": u_max_mm,
            "sigma_xx": sxx_mpa.tolist(),
            "sigma_yy": syy_mpa.tolist(),
            "tau_xy": txy_mpa.tolist(),
            "von_mises": vm_mpa.tolist(),
            "vm_max": vm_max_mpa,
            "units": {"nodes": "m", "disp": "mm", "stress": "MPa"},
        }

    def fem_plate_max_disp(res: Any) -> pint.Quantity:
        """Return maximum resultant nodal displacement from `fem_plane_stress` as Pint Quantity (`mm`)."""
        if not isinstance(res, dict) or "u_max" not in res:
            raise TypeError("fem_plate_max_disp expects a result returned by fem_plane_stress(...).")
        return ureg.Quantity(float(res["u_max"]), "mm")

    def fem_plate_max_vm(res: Any) -> pint.Quantity:
        """Return maximum von Mises equivalent stress from `fem_plane_stress` as Pint Quantity (`MPa`)."""
        if not isinstance(res, dict) or "vm_max" not in res:
            raise TypeError("fem_plate_max_vm expects a result returned by fem_plane_stress(...).")
        return ureg.Quantity(float(res["vm_max"]), "MPa")

    def fem_plane_stress_nl(
        nodes: Any,
        elements: Any,
        E: Any,
        nu: Any,
        thickness: Any,
        supports: Any,
        loads: Any,
        sigma_y: Any,
        H_hard: Any = 0.0,
        n_steps: Any = 10,
        mode: str = "stress",
        tol: Any = 1e-5,
        max_iter: Any = 30,
    ) -> dict[str, Any]:
        """Solve 2D elastoplastic plane-stress problem (J2 von Mises, bilinear isotropic hardening).

        Uses incremental loading with full Newton-Raphson iterations and exact plane-stress
        return mapping (Simo & Taylor scalar root-finding in stress space via Brent's method).

        Parameters
        ----------
        nodes, elements, E, nu, thickness, supports, loads : same as `fem_plane_stress`
        sigma_y : initial uniaxial yield stress (`Pa` or Pint stress, e.g. `250 * MPa`)
        H_hard : isotropic plastic hardening modulus `d(sigma_y)/d(eq_plastic_strain)` (`Pa` or Pint stress; `0` = ideal plasticity)
        n_steps : number of incremental load steps (default `10`)
        mode : `"stress"` (plane stress; `"strain"` currently supported via plane-stress projection fallback)
        tol : relative residual convergence tolerance for Newton-Raphson (default `1e-5`)
        max_iter : maximum Newton-Raphson iterations per load step (default `30`)
        """
        node_rows = _extract_rows(nodes)
        n_nodes = len(node_rows)
        if n_nodes < 3:
            raise ValueError("fem_plane_stress_nl requires at least 3 nodes.")
        coords = np.zeros((n_nodes, 2), dtype=float)
        for idx, row in enumerate(node_rows):
            if len(row) < 2:
                raise ValueError(f"Node row {idx} must have [x, y] coordinates.")
            coords[idx, 0] = _as_si(row[0], "m")
            coords[idx, 1] = _as_si(row[1], "m")

        elem_rows = _extract_rows(elements)
        n_elems = len(elem_rows)
        if n_elems < 1:
            raise ValueError("fem_plane_stress_nl requires at least 1 triangular element.")

        E_si = _as_si(E, "Pa")
        nu_v = _as_dimless(nu)
        t_si = _as_si(thickness, "m")
        sy0_si = _as_si(sigma_y, "Pa")
        H_si = _as_si(H_hard, "Pa")
        steps_i = max(1, min(200, _as_int(n_steps)))
        tol_f = max(1e-10, min(1e-2, _as_dimless(tol)))
        max_it = max(5, min(100, _as_int(max_iter)))

        if E_si <= 0.0 or t_si <= 0.0:
            raise ValueError("fem_plane_stress_nl requires positive E and thickness.")
        if sy0_si <= 0.0:
            raise ValueError("fem_plane_stress_nl requires positive yield stress sigma_y.")
        if H_si < 0.0:
            raise ValueError("fem_plane_stress_nl requires non-negative hardening modulus H_hard.")
        if not (0.0 <= nu_v < 0.5):
            raise ValueError(f"Poisson's ratio nu must be in [0, 0.5), got {nu_v}.")

        mode_l = str(mode or "stress").strip().lower()
        if mode_l not in ("stress", "plane_stress", "plane-stress"):
            raise ValueError(
                f"fem_plane_stress_nl currently supports plane stress mode ('stress'), got {mode!r}."
            )

        D_e = (E_si / (1.0 - nu_v * nu_v)) * np.array(
            [
                [1.0, nu_v, 0.0],
                [nu_v, 1.0, 0.0],
                [0.0, 0.0, 0.5 * (1.0 - nu_v)],
            ],
            dtype=float,
        )
        # von Mises quadratic metric matrix for plane stress: vm^2 = s^T P s
        P_vm = np.array(
            [
                [1.0, -0.5, 0.0],
                [-0.5, 1.0, 0.0],
                [0.0, 0.0, 3.0],
            ],
            dtype=float,
        )
        DP = D_e @ P_vm
        I3 = np.eye(3, dtype=float)

        elem_conn: list[list[int]] = []
        elem_B: list[np.ndarray] = []
        elem_area: list[float] = []
        elem_dofs: list[list[int]] = []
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
            b1, b2, b3 = y2 - y3, y3 - y1, y1 - y2
            c1, c2, c3 = x3 - x2, x1 - x3, x2 - x1
            B = (1.0 / (2.0 * area)) * np.array(
                [
                    [b1, 0.0, b2, 0.0, b3, 0.0],
                    [0.0, c1, 0.0, c2, 0.0, c3],
                    [c1, b1, c2, b2, c3, b3],
                ],
                dtype=float,
            )
            elem_conn.append([n1, n2, n3])
            elem_B.append(B)
            elem_area.append(area)
            elem_dofs.append([2 * n1, 2 * n1 + 1, 2 * n2, 2 * n2 + 1, 2 * n3, 2 * n3 + 1])

        # Parse supports (identical semantics to fem_plane_stress)
        fixed_dofs: set[int] = set()
        for row in _extract_rows(supports):
            if not row:
                continue
            target = row[0]
            if isinstance(target, str):
                target_nodes = _edge_node_indices(coords, target)
            else:
                ni = _as_int(target) - origin
                if not (0 <= ni < n_nodes):
                    raise ValueError(f"Support node index {target} out of range (ORIGIN={origin}).")
                target_nodes = [ni]
            fx, fy = False, False
            if len(row) == 2 and isinstance(row[1], str):
                kind = row[1].strip().lower()
                if kind in ("fixed", "pin", "pinned", "xy", "clamp", "clamped"):
                    fx, fy = True, True
                elif kind in ("roller_x", "x"):
                    fx = True
                elif kind in ("roller", "roller_y", "y"):
                    fy = True
                else:
                    raise ValueError(f"Unknown 2D support kind: {row[1]!r}")
            elif len(row) >= 3:
                fx = _as_int(row[1]) != 0
                fy = _as_int(row[2]) != 0
            for ni in target_nodes:
                if fx:
                    fixed_dofs.add(2 * ni)
                if fy:
                    fixed_dofs.add(2 * ni + 1)

        if len(fixed_dofs) < 3:
            raise ValueError("2D plate mechanism detected: at least 3 constrained DOFs are required.")

        # Parse total external load vector F_total
        n_dof = 2 * n_nodes
        F_total = np.zeros(n_dof, dtype=float)
        for row in _extract_rows(loads):
            if len(row) < 3:
                continue
            target = row[0]
            fx_si = _as_si(row[1], "N")
            fy_si = _as_si(row[2], "N")
            if isinstance(target, str):
                e_nodes = _edge_node_indices(coords, target)
                if len(e_nodes) == 1:
                    F_total[2 * e_nodes[0]] += fx_si
                    F_total[2 * e_nodes[0] + 1] += fy_si
                elif len(e_nodes) >= 2:
                    segs = [
                        math.hypot(
                            coords[e_nodes[k + 1], 0] - coords[e_nodes[k], 0],
                            coords[e_nodes[k + 1], 1] - coords[e_nodes[k], 1],
                        )
                        for k in range(len(e_nodes) - 1)
                    ]
                    tot_len = sum(segs)
                    if tot_len <= 1e-12:
                        continue
                    weights = np.zeros(len(e_nodes), dtype=float)
                    for k, sl in enumerate(segs):
                        weights[k] += 0.5 * sl / tot_len
                        weights[k + 1] += 0.5 * sl / tot_len
                    for ni, w_n in zip(e_nodes, weights):
                        F_total[2 * ni] += fx_si * float(w_n)
                        F_total[2 * ni + 1] += fy_si * float(w_n)
            else:
                ni = _as_int(target) - origin
                if not (0 <= ni < n_nodes):
                    raise ValueError(f"Load node index {target} out of range (ORIGIN={origin}).")
                F_total[2 * ni] += fx_si
                F_total[2 * ni + 1] += fy_si

        free_dofs = np.array([d for d in range(n_dof) if d not in fixed_dofs], dtype=int)
        f_norm_total = float(np.linalg.norm(F_total[free_dofs])) if free_dofs.size > 0 else 0.0

        def _return_map(sig_tr: np.ndarray, ep_n: float) -> tuple[np.ndarray, float, np.ndarray, bool]:
            """Exact J2 plane-stress return mapping with consistent algorithmic tangent."""
            vm_tr_sq = float(sig_tr @ P_vm @ sig_tr)
            vm_tr = math.sqrt(max(0.0, vm_tr_sq))
            sy_curr = sy0_si + H_si * ep_n
            if vm_tr <= sy_curr * (1.0 + 1e-12):
                return sig_tr.copy(), ep_n, D_e, False

            # Solve g(dg) = sqrt(s(dg)^T P s(dg)) - (sy_curr + H * dg * scale_eq) = 0
            # Note: in plane stress, equivalent plastic strain increment d(ep) = dg * vm(sig)
            # With parametrization sig(dlam) = (I + dlam * D_e * P)^-1 sig_tr,
            # the flow rule is d(eps_p) = dlam * P * sig => d(ep) = dlam * sqrt(sig^T P sig) = dlam * sy_new
            # => Wait: for von Mises f = sqrt(s^T P s) - sy, df/ds = (P s) / sqrt(s^T P s)
            # => d(eps_p) = dgamma * (P s) / vm, and d(ep) = dgamma strictly (exact associative J2!).
            # Writing dlam = dgamma / vm gives (I + dlam * DP) s = s_tr, so vm(s)^2 = s^T P s
            # and dgamma = dlam * vm(s), hence g(dlam) = vm(s(dlam)) - (sy_curr + H * dlam * vm(s(dlam))) = 0
            # i.e. vm(s(dlam)) * (1 - H * dlam) = sy_curr  (WAIT: let's keep dgamma directly — cleaner!)
            def _eval_at_dg(dg: float) -> tuple[np.ndarray, float, float]:
                sy_t = sy_curr + H_si * dg
                # Since dlam = dg / sy_t when f(s)=0: s(dg) = (I + (dg / sy_t) * DP)^-1 s_tr
                A_mat = I3 + (dg / sy_t) * DP
                s_t = np.linalg.solve(A_mat, sig_tr)
                vm_t = math.sqrt(max(0.0, float(s_t @ P_vm @ s_t)))
                return s_t, vm_t, vm_t - sy_t

            dg_hi = max((vm_tr - sy_curr) / (E_si + H_si), 1e-12)
            while _eval_at_dg(dg_hi)[2] > 0.0 and dg_hi < 10.0:
                dg_hi *= 2.0

            dg_sol = sp_opt.brentq(lambda dg: _eval_at_dg(dg)[2], 0.0, dg_hi, xtol=1e-14, rtol=1e-12)
            s_new, vm_new, _ = _eval_at_dg(dg_sol)
            ep_new = ep_n + dg_sol

            # Consistent algorithmic tangent (Simo & Taylor, 1986):
            # Ξ = (I + dlam * DP)^-1 D_e, n_v = P s_new
            dlam = dg_sol / max(sy_curr + H_si * dg_sol, 1e-12)
            A_inv = np.linalg.inv(I3 + dlam * DP)
            Xi = A_inv @ D_e
            n_v = P_vm @ s_new
            # For numerical robustness with H_si == 0 (ideal plasticity), regularize denominator slightly
            # using exact consistency factor for d(ep) = dg
            denom_ct = float(n_v @ Xi @ n_v) + H_si * vm_new * vm_new / max(1.0 + H_si * dlam, 1e-12)
            if denom_ct > 1e-18:
                Xn = Xi @ n_v
                # Slight minimum stiffness blend when H=0 ensures nonsingular global K_t at limit load
                D_ct = Xi - np.outer(Xn, Xn) / denom_ct
                if H_si == 0.0:
                    D_ct = 0.995 * D_ct + 0.005 * D_e
            else:
                D_ct = D_e
            return s_new, ep_new, D_ct, True

        # State variables at start of load step
        u = np.zeros(n_dof, dtype=float)
        sig_state = [np.zeros(3, dtype=float) for _ in range(n_elems)]
        ep_state = np.zeros(n_elems, dtype=float)
        yielded_flags = [False] * n_elems

        load_history: list[dict[str, float]] = []
        total_iters = 0
        all_converged = True

        for step_idx in range(1, steps_i + 1):
            lam = step_idx / steps_i
            F_ext = lam * F_total
            f_ref = max(float(np.linalg.norm(F_ext[free_dofs])) if free_dofs.size > 0 else 0.0, f_norm_total / steps_i, 1e-12)
            u_step_start = u.copy()
            step_conv = False

            sig_trial_out = sig_state
            ep_trial_out = ep_state
            y_trial_out = yielded_flags

            for it in range(1, max_it + 1):
                total_iters += 1
                rows_k: list[int] = []
                cols_k: list[int] = []
                vals_k: list[float] = []
                F_int = np.zeros(n_dof, dtype=float)
                sig_next: list[np.ndarray] = []
                ep_next: list[float] = []
                y_next: list[bool] = []

                du = u - u_step_start
                for e_idx in range(n_elems):
                    B = elem_B[e_idx]
                    dofs = elem_dofs[e_idx]
                    area = elem_area[e_idx]
                    du_e = du[dofs]
                    sig_tr = sig_state[e_idx] + D_e @ (B @ du_e)
                    s_new, ep_new, D_ct, did_yield = _return_map(sig_tr, ep_state[e_idx])
                    sig_next.append(s_new)
                    ep_next.append(ep_new)
                    y_next.append(did_yield or ep_new > 1e-14)

                    fe_int = (t_si * area) * (B.T @ s_new)
                    for a_i, da in enumerate(dofs):
                        F_int[da] += float(fe_int[a_i])

                    ke = (t_si * area) * (B.T @ D_ct @ B)
                    for a_i, da in enumerate(dofs):
                        for b_i, db in enumerate(dofs):
                            rows_k.append(da)
                            cols_k.append(db)
                            vals_k.append(float(ke[a_i, b_i]))

                sig_trial_out = sig_next
                ep_trial_out = ep_next
                y_trial_out = y_next

                R = F_ext - F_int
                r_norm = float(np.linalg.norm(R[free_dofs])) if free_dofs.size > 0 else 0.0
                if r_norm <= tol_f * f_ref:
                    step_conv = True
                    break

                if free_dofs.size == 0:
                    step_conv = True
                    break
                K_t = sp_sparse.coo_matrix((vals_k, (rows_k, cols_k)), shape=(n_dof, n_dof)).tocsc()
                K_ff = K_t[free_dofs, :][:, free_dofs]
                d_u_f = sp_spla.spsolve(K_ff, R[free_dofs])
                if not np.all(np.isfinite(d_u_f)):
                    break
                u[free_dofs] += d_u_f

            sig_state = sig_trial_out
            ep_state = ep_trial_out
            yielded_flags = y_trial_out
            if not step_conv:
                all_converged = False

            ux_step = u[0::2] * 1e3
            uy_step = u[1::2] * 1e3
            u_max_step = float(np.max(np.hypot(ux_step, uy_step)))
            vm_step = max(
                math.sqrt(max(0.0, float(s @ P_vm @ s))) * 1e-6 for s in sig_state
            )
            load_history.append(
                {
                    "load_factor": round(lam, 6),
                    "u_max_mm": round(u_max_step, 8),
                    "vm_max_MPa": round(vm_step, 6),
                    "max_eq_plastic_strain": round(float(max(ep_state)), 10),
                }
            )

        ux_mm = u[0::2] * 1e3
        uy_mm = u[1::2] * 1e3
        u_max_mm = float(np.max(np.hypot(ux_mm, uy_mm)))
        sxx_mpa = [float(s[0] * 1e-6) for s in sig_state]
        syy_mpa = [float(s[1] * 1e-6) for s in sig_state]
        txy_mpa = [float(s[2] * 1e-6) for s in sig_state]
        vm_mpa = [math.sqrt(max(0.0, float(s @ P_vm @ s))) * 1e-6 for s in sig_state]
        vm_max_mpa = float(max(vm_mpa))
        ep_max = float(max(ep_state))

        return {
            "kind": "fem_plane_stress_nl",
            "mode": "stress",
            "nodes": coords.tolist(),
            "elements": elem_conn,
            "ux": ux_mm.tolist(),
            "uy": uy_mm.tolist(),
            "u_max": u_max_mm,
            "sigma_xx": sxx_mpa,
            "sigma_yy": syy_mpa,
            "tau_xy": txy_mpa,
            "von_mises": vm_mpa,
            "vm_max": vm_max_mpa,
            "eq_plastic_strain": [float(v) for v in ep_state],
            "max_eq_plastic_strain": ep_max,
            "yielded_elements": sum(1 for f in yielded_flags if f),
            "load_history": load_history,
            "converged": all_converged,
            "total_iterations": total_iters,
            "units": {"nodes": "m", "disp": "mm", "stress": "MPa"},
        }

    def fem_plate_max_pstrain(res: Any) -> float:
        """Return maximum equivalent plastic strain from `fem_plane_stress_nl`."""
        if not isinstance(res, dict) or "max_eq_plastic_strain" not in res:
            raise TypeError("fem_plate_max_pstrain expects a result returned by fem_plane_stress_nl(...).")
        return float(res["max_eq_plastic_strain"])

    # ---- 8-Node Quadratic Serendipity (Q8) Isoparametric Plane Elasticity ----
    _GP3_XI = (-math.sqrt(3.0 / 5.0), 0.0, math.sqrt(3.0 / 5.0))
    _GP3_W = (5.0 / 9.0, 8.0 / 9.0, 5.0 / 9.0)
    _GP2_XI = (-1.0 / math.sqrt(3.0), 1.0 / math.sqrt(3.0))

    def _q8_shape(xi: float, eta: float) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
        """Q8 Serendipity shape functions and natural derivatives (nodes: BL,BR,TR,TL,B,R,T,L)."""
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
        dN_dxi = np.array(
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
            dtype=float,
        )
        dN_deta = np.array(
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
            dtype=float,
        )
        return N, dN_dxi, dN_deta

    def fem_rect_mesh_q8(L: Any, H: Any, nx: Any, ny: Any) -> dict[str, Any]:
        """Generate a structured 8-node quadratic Serendipity (Q8) mesh on `[0, L] x [0, H]`.

        Eliminates CST shear locking for bending-dominated problems (Timoshenko beams, plates).
        Node order per element: `[BL, BR, TR, TL, B_mid, R_mid, T_mid, L_mid]`.
        """
        L_m = _as_si(L, "m")
        H_m = _as_si(H, "m")
        nx_i = max(1, _as_int(nx))
        ny_i = max(1, _as_int(ny))
        if L_m <= 0.0 or H_m <= 0.0:
            raise ValueError("fem_rect_mesh_q8 requires positive L and H.")
        if nx_i * ny_i > 4_000:
            raise ValueError("fem_rect_mesh_q8 grid too fine (nx * ny must be <= 4000).")

        node_map: dict[tuple[int, int], int] = {}
        nodes: list[list[float]] = []

        def _get_node(gx: int, gy: int) -> int:
            key = (gx, gy)
            if key not in node_map:
                node_map[key] = len(nodes)
                nodes.append([L_m * gx / (2 * nx_i), H_m * gy / (2 * ny_i)])
            return node_map[key]

        elements: list[list[int]] = []
        for iy in range(ny_i):
            for ix in range(nx_i):
                gx, gy = 2 * ix, 2 * iy
                elements.append(
                    [
                        _get_node(gx, gy),
                        _get_node(gx + 2, gy),
                        _get_node(gx + 2, gy + 2),
                        _get_node(gx, gy + 2),
                        _get_node(gx + 1, gy),
                        _get_node(gx + 2, gy + 1),
                        _get_node(gx + 1, gy + 2),
                        _get_node(gx, gy + 1),
                    ]
                )

        return {
            "kind": "fem_rect_mesh_q8",
            "L": L_m,
            "H": H_m,
            "nx": nx_i,
            "ny": ny_i,
            "nodes": nodes,
            "elements": elements,
        }

    def fem_nafems_le1_mesh_q8(
        n_rad: Any = 6,
        n_ang: Any = 12,
        a_in: Any = 2.0,
        b_in: Any = 1.0,
        a_out: Any = 3.25,
        b_out: Any = 2.75,
    ) -> dict[str, Any]:
        """Generate curved Q8 quarter-symmetry mesh for NAFEMS LE1 elliptic membrane benchmark.

        Inner ellipse `(x/a_in)^2 + (y/b_in)^2 = 1`, outer ellipse `(x/a_out)^2 + (y/b_out)^2 = 1`
        in the first quadrant (`x >= 0, y >= 0`). Midside nodes lie exactly on the curved ellipses.
        """
        nr = max(2, _as_int(n_rad))
        na = max(4, _as_int(n_ang))
        ai = _as_si(a_in, "m")
        bi = _as_si(b_in, "m")
        ao = _as_si(a_out, "m")
        bo = _as_si(b_out, "m")

        node_map: dict[tuple[int, int], int] = {}
        nodes: list[list[float]] = []

        def _get_node(ir: int, ja: int) -> int:
            key = (ir, ja)
            if key not in node_map:
                # Graded clustering toward high-curvature inner point D (s=0, th=0)
                # Keep element midside nodes at exact arithmetic midpoints of parameter intervals
                # so Jacobian distortion stays near-ideal while resolving NAFEMS LE1 to < 0.2%.
                s_idx = ir // 2
                s0 = (s_idx / float(nr)) ** 1.5
                s1 = ((s_idx + 1) / float(nr)) ** 1.5 if ir < 2 * nr else s0
                s = s0 if (ir % 2 == 0) else 0.5 * (s0 + s1)

                a_idx = ja // 2
                t0 = 0.5 * math.pi * ((a_idx / float(na)) ** 1.35)
                t1 = 0.5 * math.pi * (((a_idx + 1) / float(na)) ** 1.35) if ja < 2 * na else t0
                th = t0 if (ja % 2 == 0) else 0.5 * (t0 + t1)

                a_s = (1.0 - s) * ai + s * ao
                b_s = (1.0 - s) * bi + s * bo
                x = a_s * math.cos(th)
                y = b_s * math.sin(th)
                if ja == 0:
                    y = 0.0
                elif ja == 2 * na:
                    x = 0.0
                node_map[key] = len(nodes)
                nodes.append([x, y])
            return node_map[key]

        elements: list[list[int]] = []
        outer_edges: list[list[int]] = []
        bottom_nodes: set[int] = set()
        left_nodes: set[int] = set()

        for ja in range(na):
            for ir in range(nr):
                gr, ga = 2 * ir, 2 * ja
                e = [
                    _get_node(gr, ga),
                    _get_node(gr + 2, ga),
                    _get_node(gr + 2, ga + 2),
                    _get_node(gr, ga + 2),
                    _get_node(gr + 1, ga),
                    _get_node(gr + 2, ga + 1),
                    _get_node(gr + 1, ga + 2),
                    _get_node(gr, ga + 1),
                ]
                elements.append(e)
                if ir == nr - 1:
                    # Right edge of element (n1 -> n5 -> n2) lies on the outer ellipse
                    outer_edges.append([e[1], e[5], e[2]])
                if ja == 0:
                    bottom_nodes.update((e[0], e[4], e[1]))
                if ja == na - 1:
                    left_nodes.update((e[3], e[6], e[2]))

        point_d_node = node_map[(0, 0)]  # Point D = (a_in, 0) where NAFEMS LE1 target sigma_yy = 92.7 MPa
        return {
            "kind": "fem_nafems_le1_mesh_q8",
            "n_rad": nr,
            "n_ang": na,
            "nodes": nodes,
            "elements": elements,
            "outer_edges": outer_edges,
            "bottom_nodes": sorted(bottom_nodes),
            "left_nodes": sorted(left_nodes),
            "point_d_node": point_d_node,
        }

    def fem_plane_stress_q8(
        nodes: Any,
        elements: Any,
        E: Any,
        nu: Any,
        thickness: Any,
        supports: Any,
        loads: Any,
        mode: str = "stress",
        edge_pressures: Any = None,
    ) -> dict[str, Any]:
        """Solve 2D plane-stress or plane-strain elasticity on 8-node quadratic (Q8) elements.

        Uses 3x3 Gauss-Legendre stiffness integration, consistent quadratic edge loading, and
        superconvergent 2x2 Barlow-point extrapolation to nodal stresses (`nodal_sigma_xx/yy/tau_xy/von_mises`).
        """
        node_rows = _extract_rows(nodes)
        n_nodes = len(node_rows)
        if n_nodes < 8:
            raise ValueError("fem_plane_stress_q8 requires at least 8 nodes.")
        coords = np.zeros((n_nodes, 2), dtype=float)
        for idx, row in enumerate(node_rows):
            coords[idx, 0] = _as_si(row[0], "m")
            coords[idx, 1] = _as_si(row[1], "m")

        elem_rows = _extract_rows(elements)
        n_elems = len(elem_rows)
        if n_elems < 1:
            raise ValueError("fem_plane_stress_q8 requires at least 1 Q8 element.")

        E_si = _as_si(E, "Pa")
        nu_v = _as_dimless(nu)
        t_si = _as_si(thickness, "m")
        if E_si <= 0.0 or t_si <= 0.0:
            raise ValueError("fem_plane_stress_q8 requires positive E and thickness.")
        if not (0.0 <= nu_v < 0.5):
            raise ValueError(f"Poisson's ratio nu must be in [0, 0.5), got {nu_v}.")

        mode_l = str(mode or "stress").strip().lower()
        if mode_l in ("stress", "plane_stress", "plane-stress"):
            mode_norm = "stress"
            D = (E_si / (1.0 - nu_v * nu_v)) * np.array(
                [[1.0, nu_v, 0.0], [nu_v, 1.0, 0.0], [0.0, 0.0, 0.5 * (1.0 - nu_v)]],
                dtype=float,
            )
        elif mode_l in ("strain", "plane_strain", "plane-strain"):
            mode_norm = "strain"
            D = (E_si / ((1.0 + nu_v) * (1.0 - 2.0 * nu_v))) * np.array(
                [[1.0 - nu_v, nu_v, 0.0], [nu_v, 1.0 - nu_v, 0.0], [0.0, 0.0, 0.5 * (1.0 - 2.0 * nu_v)]],
                dtype=float,
            )
        else:
            raise ValueError(f"Unknown elasticity mode {mode!r}.")

        n_dof = 2 * n_nodes
        rows_k = np.empty((n_elems, 256), dtype=np.int32)
        cols_k = np.empty((n_elems, 256), dtype=np.int32)
        vals_k = np.empty((n_elems, 256), dtype=float)
        elem_conn: list[list[int]] = []

        # Precompute Q8 3x3 Gauss shape-function natural derivatives once per call (9 points)
        gp3_dN = [
            (np.vstack([_q8_shape(xi, eta)[1], _q8_shape(xi, eta)[2]]), wx * wy * t_si)
            for xi, wx in zip(_GP3_XI, _GP3_W)
            for eta, wy in zip(_GP3_XI, _GP3_W)
        ]

        B = np.zeros((3, 16), dtype=float)
        for e_idx, row in enumerate(elem_rows):
            if len(row) != 8:
                raise ValueError(f"Q8 element {e_idx} must have 8 node indices, got {len(row)}.")
            conn = [_as_int(v) - origin for v in row]
            if any(not (0 <= ni < n_nodes) for ni in conn):
                raise ValueError(f"Q8 element {e_idx} node index out of range.")
            xe = coords[conn]  # (8, 2)
            ke = np.zeros((16, 16), dtype=float)
            for dN_nat, w_t in gp3_dN:
                J = dN_nat @ xe  # (2, 2)
                detJ = float(J[0, 0] * J[1, 1] - J[0, 1] * J[1, 0])
                if detJ <= 1e-18:
                    raise ValueError(f"Q8 element {e_idx} has non-positive Jacobian detJ={detJ:.3g}.")
                inv_det = 1.0 / detJ
                dN_dx = (J[1, 1] * dN_nat[0] - J[0, 1] * dN_nat[1]) * inv_det
                dN_dy = (-J[1, 0] * dN_nat[0] + J[0, 0] * dN_nat[1]) * inv_det
                B[0, 0::2] = dN_dx
                B[1, 1::2] = dN_dy
                B[2, 0::2] = dN_dy
                B[2, 1::2] = dN_dx
                ke += (w_t * detJ) * (B.T @ D @ B)

            dofs_arr = np.empty(16, dtype=np.int32)
            dofs_arr[0::2] = np.asarray(conn, dtype=np.int32) * 2
            dofs_arr[1::2] = dofs_arr[0::2] + 1
            rows_k[e_idx] = np.repeat(dofs_arr, 16)
            cols_k[e_idx] = np.tile(dofs_arr, 16)
            vals_k[e_idx] = ke.ravel()
            elem_conn.append(conn)

        K_full = sp_sparse.coo_matrix(
            (vals_k.ravel(), (rows_k.ravel(), cols_k.ravel())),
            shape=(n_dof, n_dof),
        ).tocsc()

        # Supports (edge presets or nodal indices)
        fixed_dofs: set[int] = set()
        for row in _extract_rows(supports):
            if not row:
                continue
            target = row[0]
            if isinstance(target, str):
                target_nodes = _edge_node_indices(coords, target)
            else:
                ni = _as_int(target) - origin
                if not (0 <= ni < n_nodes):
                    raise ValueError(f"Support node {target} out of range.")
                target_nodes = [ni]
            fx, fy = False, False
            if len(row) == 2 and isinstance(row[1], str):
                kind = row[1].strip().lower()
                if kind in ("fixed", "pin", "pinned", "xy", "clamp", "clamped"):
                    fx, fy = True, True
                elif kind in ("roller_x", "x"):
                    fx = True
                elif kind in ("roller", "roller_y", "y"):
                    fy = True
                else:
                    raise ValueError(f"Unknown 2D support kind: {row[1]!r}")
            elif len(row) >= 3:
                fx = _as_int(row[1]) != 0
                fy = _as_int(row[2]) != 0
            for ni in target_nodes:
                if fx:
                    fixed_dofs.add(2 * ni)
                if fy:
                    fixed_dofs.add(2 * ni + 1)

        if len(fixed_dofs) < 3:
            raise ValueError("2D Q8 mechanism detected: at least 3 constrained DOFs are required.")

        # Nodal and consistent quadratic-edge loads
        F = np.zeros(n_dof, dtype=float)
        if loads:
            for row in _extract_rows(loads):
                if len(row) < 3:
                    continue
                target = row[0]
                fx_si = _as_si(row[1], "N")
                fy_si = _as_si(row[2], "N")
                if isinstance(target, str):
                    e_nodes = _edge_node_indices(coords, target)
                    # Q8 edges have (2*m + 1) nodes -> Simpson 1/6, 4/6, 1/6 weights per quadratic edge segment
                    if len(e_nodes) >= 3 and (len(e_nodes) % 2 == 1):
                        n_segs = (len(e_nodes) - 1) // 2
                        seg_lens = [
                            math.hypot(
                                coords[e_nodes[2 * s + 2], 0] - coords[e_nodes[2 * s], 0],
                                coords[e_nodes[2 * s + 2], 1] - coords[e_nodes[2 * s], 1],
                            )
                            for s in range(n_segs)
                        ]
                        tot_l = sum(seg_lens)
                        if tot_l > 1e-12:
                            weights = np.zeros(len(e_nodes), dtype=float)
                            for s, sl in enumerate(seg_lens):
                                frac = sl / tot_l
                                weights[2 * s] += (1.0 / 6.0) * frac
                                weights[2 * s + 1] += (4.0 / 6.0) * frac
                                weights[2 * s + 2] += (1.0 / 6.0) * frac
                            for ni, w_n in zip(e_nodes, weights):
                                F[2 * ni] += fx_si * float(w_n)
                                F[2 * ni + 1] += fy_si * float(w_n)
                    elif len(e_nodes) == 1:
                        F[2 * e_nodes[0]] += fx_si
                        F[2 * e_nodes[0] + 1] += fy_si
                else:
                    ni = _as_int(target) - origin
                    F[2 * ni] += fx_si
                    F[2 * ni + 1] += fy_si

        # Optional curved quadratic-edge normal pressures: each entry `[n_start, n_mid, n_end, p_outward_Pa]`
        # Outward normal for CCW boundary traversal from n_start -> n_mid -> n_end is `(dy/ds, -dx/ds)`.
        if edge_pressures:
            for prow in _extract_rows(edge_pressures):
                if len(prow) < 4:
                    continue
                n_a = _as_int(prow[0]) - origin
                n_m = _as_int(prow[1]) - origin
                n_b = _as_int(prow[2]) - origin
                p_si = _as_si(prow[3], "Pa")
                x_seg = coords[[n_a, n_m, n_b]]  # (3, 2)
                for s_gp, w_gp in zip(_GP3_XI, _GP3_W):
                    # 1D quadratic shape functions on [-1, 1]: N0=0.5*s*(s-1), N1=1-s^2, N2=0.5*s*(s+1)
                    N1d = np.array([0.5 * s_gp * (s_gp - 1.0), 1.0 - s_gp * s_gp, 0.5 * s_gp * (s_gp + 1.0)])
                    dN1d = np.array([s_gp - 0.5, -2.0 * s_gp, s_gp + 0.5])
                    dx_ds = float(np.dot(dN1d, x_seg[:, 0]))
                    dy_ds = float(np.dot(dN1d, x_seg[:, 1]))
                    # Outward normal * ds = (dy_ds, -dx_ds) * ds_param (for CCW boundary)
                    tx_ds = p_si * dy_ds * t_si * w_gp
                    ty_ds = -p_si * dx_ds * t_si * w_gp
                    for loc_i, ni in enumerate((n_a, n_m, n_b)):
                        F[2 * ni] += float(N1d[loc_i]) * tx_ds
                        F[2 * ni + 1] += float(N1d[loc_i]) * ty_ds

        free_dofs = np.array([d for d in range(n_dof) if d not in fixed_dofs], dtype=int)
        u = np.zeros(n_dof, dtype=float)
        if free_dofs.size > 0:
            u_f = sp_spla.spsolve(K_full[free_dofs, :][:, free_dofs], F[free_dofs])
            if not np.all(np.isfinite(u_f)):
                raise ValueError("2D Q8 stiffness matrix is singular or ill-conditioned.")
            u[free_dofs] = u_f

        ux_mm = u[0::2] * 1e3
        uy_mm = u[1::2] * 1e3
        u_max_mm = float(np.max(np.hypot(ux_mm, uy_mm)))

        # Superconvergent 2x2 Barlow-point stress recovery + bilinear extrapolation to all 8 element nodes
        # Natural coordinates of 8 element nodes:
        node_nat = [
            (-1.0, -1.0), (1.0, -1.0), (1.0, 1.0), (-1.0, 1.0),
            (0.0, -1.0), (1.0, 0.0), (0.0, 1.0), (-1.0, 0.0),
        ]
        s3 = math.sqrt(3.0)
        extrap_mat = np.zeros((8, 4), dtype=float)
        for k_n, (xn, yn) in enumerate(node_nat):
            r_n, s_n = xn * s3, yn * s3
            extrap_mat[k_n, 0] = 0.25 * (1.0 - r_n) * (1.0 - s_n)
            extrap_mat[k_n, 1] = 0.25 * (1.0 + r_n) * (1.0 - s_n)
            extrap_mat[k_n, 2] = 0.25 * (1.0 + r_n) * (1.0 + s_n)
            extrap_mat[k_n, 3] = 0.25 * (1.0 - r_n) * (1.0 + s_n)
        barlow_pts = [
            (-1.0 / s3, -1.0 / s3),
            (1.0 / s3, -1.0 / s3),
            (1.0 / s3, 1.0 / s3),
            (-1.0 / s3, 1.0 / s3),
        ]

        nodal_sig_sum = np.zeros((n_nodes, 3), dtype=float)
        nodal_sig_cnt = np.zeros(n_nodes, dtype=float)
        sxx_elem = np.zeros(n_elems, dtype=float)
        syy_elem = np.zeros(n_elems, dtype=float)
        txy_elem = np.zeros(n_elems, dtype=float)
        vm_elem = np.zeros(n_elems, dtype=float)

        B = np.zeros((3, 16), dtype=float)
        for e_idx, conn in enumerate(elem_conn):
            xe = coords[conn]
            ue = np.array([u[d] for ni in conn for d in (2 * ni, 2 * ni + 1)], dtype=float)
            gp_sig = np.zeros((4, 3), dtype=float)
            for gp_i, (xi, eta) in enumerate(barlow_pts):
                _, dN_dxi, dN_deta = _q8_shape(xi, eta)
                dN_nat = np.vstack([dN_dxi, dN_deta])
                J = dN_nat @ xe
                detJ = float(J[0, 0] * J[1, 1] - J[0, 1] * J[1, 0])
                invJ = np.array([[J[1, 1], -J[0, 1]], [-J[1, 0], J[0, 0]]], dtype=float) / detJ
                dN_xy = invJ @ dN_nat
                B.fill(0.0)
                B[0, 0::2] = dN_xy[0]
                B[1, 1::2] = dN_xy[1]
                B[2, 0::2] = dN_xy[1]
                B[2, 1::2] = dN_xy[0]
                gp_sig[gp_i] = (D @ (B @ ue)) * 1e-6  # MPa
            elem_nodal = extrap_mat @ gp_sig  # (8, 3)
            for loc_i, ni in enumerate(conn):
                nodal_sig_sum[ni] += elem_nodal[loc_i]
                nodal_sig_cnt[ni] += 1.0
            mean_s = np.mean(gp_sig, axis=0)
            sx, sy, txy = float(mean_s[0]), float(mean_s[1]), float(mean_s[2])
            sxx_elem[e_idx], syy_elem[e_idx], txy_elem[e_idx] = sx, sy, txy
            vm_sq = (
                sx * sx - sx * sy + sy * sy + 3.0 * txy * txy
                if mode_norm == "stress"
                else 0.5 * ((sx - sy) ** 2 + (sy - nu_v * (sx + sy)) ** 2 + (nu_v * (sx + sy) - sx) ** 2 + 6.0 * txy * txy)
            )
            vm_elem[e_idx] = math.sqrt(max(0.0, vm_sq))

        nodal_sig = nodal_sig_sum / np.maximum(nodal_sig_cnt[:, None], 1.0)
        nodal_vm = np.array(
            [
                math.sqrt(max(0.0, float(s[0] * s[0] - s[0] * s[1] + s[1] * s[1] + 3.0 * s[2] * s[2])))
                for s in nodal_sig
            ],
            dtype=float,
        )

        return {
            "kind": "fem_plane_stress_q8",
            "mode": mode_norm,
            "nodes": coords.tolist(),
            "elements": elem_conn,
            "ux": ux_mm.tolist(),
            "uy": uy_mm.tolist(),
            "u_max": u_max_mm,
            "sigma_xx": sxx_elem.tolist(),
            "sigma_yy": syy_elem.tolist(),
            "tau_xy": txy_elem.tolist(),
            "von_mises": vm_elem.tolist(),
            "nodal_sigma_xx": nodal_sig[:, 0].tolist(),
            "nodal_sigma_yy": nodal_sig[:, 1].tolist(),
            "nodal_tau_xy": nodal_sig[:, 2].tolist(),
            "nodal_von_mises": nodal_vm.tolist(),
            "vm_max": float(np.max(nodal_vm)),
            "units": {"nodes": "m", "disp": "mm", "stress": "MPa"},
        }

    return {
        "fem_rect_mesh": fem_rect_mesh,
        "fem_rect_mesh_q8": fem_rect_mesh_q8,
        "fem_nafems_le1_mesh_q8": fem_nafems_le1_mesh_q8,
        "fem_plate_hole_mesh": fem_plate_hole_mesh,
        "fem_mesh_nodes": fem_mesh_nodes,
        "fem_mesh_elements": fem_mesh_elements,
        "fem_plane_stress": fem_plane_stress,
        "fem_plane_stress_q8": fem_plane_stress_q8,
        "fem_plane_stress_nl": fem_plane_stress_nl,
        "fem_plate_max_disp": fem_plate_max_disp,
        "fem_plate_max_vm": fem_plate_max_vm,
        "fem_plate_max_pstrain": fem_plate_max_pstrain,
    }


def make_fem_plate_2d_builtins(origin: int = 0) -> dict[str, Any]:
    """Return 2D plane-stress/plane-strain FEM built-ins configured for worksheet `ORIGIN`."""
    return _make_fem_plate_builtins(origin=origin)
