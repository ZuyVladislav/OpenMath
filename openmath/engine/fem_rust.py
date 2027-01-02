"""Native Rust/PyO3 2D/3D Sparse FEM backend (`openmath_fem`, Apache-2.0, `#![forbid(unsafe_code)]`)
with transparent NumPy/SciPy fallback and full Pint physical-unit support.

Supported finite elements:
- 2D Constant Strain Triangle (`TRI3`, plane stress & plane strain)
- 2D 4-Node Bilinear Quadrilateral (`QUAD4`, 2x2 Gauss quadrature, Barlow-point stress recovery)
- 3D 4-Node Linear Tetrahedron (`TET4`, 3D isotropic linear elasticity)

Supported analyses:
- Linear statics (`K * u = f`, RCM Skyline Cholesky / SSOR-PCG / Jacobi-PCG)
- Modal analysis (`K * phi = omega^2 * M * phi`, consistent / lumped / hybrid mass)
"""

from __future__ import annotations

import json
import math
import os
from typing import Any

import numpy as np
import pint
from scipy import linalg as sp_linalg
from scipy import sparse as sp_sparse
from scipy.sparse import linalg as sp_spla

from openmath.engine.fem_structural import _as_si, _extract_rows
from openmath.units import get_ureg

try:
    import openmath_fem as _rust_fem  # type: ignore[import-not-found]
except Exception:  # pragma: no cover - optional native wheel fallback
    _rust_fem = None

_INV_SQRT3 = 1.0 / math.sqrt(3.0)
_SQRT3 = math.sqrt(3.0)
_QUAD4_GP = (
    (-_INV_SQRT3, -_INV_SQRT3),
    (_INV_SQRT3, -_INV_SQRT3),
    (_INV_SQRT3, _INV_SQRT3),
    (-_INV_SQRT3, _INV_SQRT3),
)


def is_rust_fem_available() -> bool:
    """Return True when the native Rust `openmath_fem` PyO3 extension is loaded."""
    return _rust_fem is not None


def get_fem_backend_info() -> dict[str, Any]:
    """Return metadata about the active 2D/3D sparse FEM backend."""
    env_override = os.environ.get("OPENMATH_FEM_BACKEND", "auto").strip().lower()
    if _rust_fem is not None and env_override not in ("python", "scipy", "scipy_python"):
        try:
            info = json.loads(_rust_fem.engine_info())
        except Exception:
            info = {"name": "openmath_fem", "license": "Apache-2.0", "unsafe_code": "forbidden"}
        return {"backend": "rust_fem", "available": True, "info": info}
    return {
        "backend": "scipy_python",
        "available": _rust_fem is not None,
        "info": {
            "name": "openmath_scipy_fallback",
            "license": "Apache-2.0",
            "elements": ["TRI3", "QUAD4", "TET4"],
            "solvers": ["scipy_spsolve", "scipy_eigh"],
        },
    }


def should_use_rust_fem(backend: str = "auto") -> bool:
    """Decide whether to route FEM computation through native Rust `openmath_fem`."""
    req = (backend or "auto").strip().lower()
    if req in ("python", "scipy", "scipy_python"):
        return False
    if req in ("rust", "rust_fem", "native"):
        if _rust_fem is None:
            raise RuntimeError("Native Rust openmath_fem backend requested but not installed.")
        return True
    if req != "auto":
        raise ValueError(f"Unknown FEM backend {backend!r} (expected 'auto', 'rust_fem', or 'scipy').")
    env_override = os.environ.get("OPENMATH_FEM_BACKEND", "auto").strip().lower()
    if env_override in ("python", "scipy", "scipy_python"):
        return False
    return _rust_fem is not None


def _as_dimless(val: Any) -> float:
    if isinstance(val, pint.Quantity):
        if val.dimensionless:
            return float(val.to(get_ureg().dimensionless).magnitude)
        raise ValueError(f"Expected a dimensionless parameter, got quantity with units '{val.units}'.")
    return float(val)


def _parse_plane_mode(mode: Any) -> str:
    mode_l = str("stress" if mode is None else mode).strip().lower()
    if mode_l in ("stress", "plane_stress", "plane-stress"):
        return "stress"
    if mode_l in ("strain", "plane_strain", "plane-strain"):
        return "strain"
    raise ValueError(f"Unknown elasticity mode {mode!r}; expected 'stress' or 'strain'.")


def _strict_int(val: Any, label: str = "Index") -> int:
    """Strictly convert an integer index/count (rejects booleans, fractional floats, NaN/Inf, and huge ints)."""
    if isinstance(val, bool):
        raise ValueError(f"{label} must be an integer, got boolean.")
    if isinstance(val, pint.Quantity):
        if not val.dimensionless:
            raise ValueError(f"{label} must be dimensionless, got units '{val.units}'.")
        val = val.to(get_ureg().dimensionless).magnitude
    if isinstance(val, np.ndarray):
        if val.size != 1:
            raise ValueError(f"{label} must be a scalar integer.")
        val = val.item()
    if isinstance(val, (complex, np.complexfloating)):
        raise ValueError(f"{label} must be a real integer, got complex.")
    if isinstance(val, (int, np.integer)):
        iv = int(val)
        if abs(iv) > 1_000_000_000:
            raise ValueError(f"{label} {iv} exceeds maximum index range.")
        return iv
    try:
        fv = float(val)
    except (TypeError, ValueError, OverflowError) as exc:
        raise ValueError(f"{label} is not a valid finite integer: {val!r}") from exc
    if not math.isfinite(fv):
        raise ValueError(f"{label} must be finite.")
    if abs(fv) > 1_000_000_000.0:
        raise ValueError(f"{label} {fv:g} exceeds maximum index range.")
    if not fv.is_integer():
        raise ValueError(f"{label} must be an exact integer, got fractional value {fv!r}.")
    return int(fv)


def parse_coords_nd(nodes: Any, dim: int, min_nodes: int) -> np.ndarray:
    """Fast-path coordinate parser returning contiguous `(N, dim)` float64 in meters."""
    if isinstance(nodes, pint.Quantity):
        arr = np.asarray(nodes.to("m").magnitude, dtype=np.float64)
        if arr.ndim != 2 or arr.shape[1] < dim:
            raise ValueError(f"Nodes matrix must have shape (N, {dim}).")
        coords = np.ascontiguousarray(arr[:, :dim], dtype=np.float64)
    elif isinstance(nodes, np.ndarray) and nodes.dtype != object and nodes.ndim == 2:
        if nodes.shape[1] < dim:
            raise ValueError(f"Nodes matrix must have at least {dim} columns.")
        coords = np.ascontiguousarray(nodes[:, :dim], dtype=np.float64)
    else:
        node_rows = _extract_rows(nodes)
        coords = np.zeros((len(node_rows), dim), dtype=np.float64)
        for idx, row in enumerate(node_rows):
            if len(row) < dim:
                raise ValueError(f"Node row {idx} must have at least {dim} coordinates.")
            for c in range(dim):
                coords[idx, c] = _as_si(row[c], "m")

    if coords.shape[0] < min_nodes:
        raise ValueError(f"At least {min_nodes} nodes are required, got {coords.shape[0]}.")
    if not np.all(np.isfinite(coords)):
        raise ValueError("Node coordinates must be finite (no NaN or Inf).")
    return coords


def parse_elements_int(elements: Any, n_per_elem: int, n_nodes: int, origin: int = 0) -> np.ndarray:
    """Fast-path connectivity parser returning contiguous `(M, n_per_elem)` int32 (0-based)."""
    orig_i = _strict_int(origin, "ORIGIN")
    if isinstance(elements, np.ndarray) and elements.dtype != object and elements.ndim == 2:
        if elements.shape[1] < n_per_elem:
            raise ValueError(f"Elements matrix must have {n_per_elem} node columns.")
        raw = np.asarray(elements[:, :n_per_elem], dtype=np.float64)
        if not np.all(np.isfinite(raw)):
            raise ValueError("Element node indices must be finite.")
        if np.any(raw < -1_000_000_000.0) or np.any(raw > 1_000_000_000.0):
            raise ValueError(f"Element node indices out of range [0, {n_nodes}) (ORIGIN={orig_i}).")
        rounded = np.trunc(raw)
        if np.any(raw != rounded):
            raise ValueError("Element node indices must be exact integers (fractional index rejected).")
        conn = rounded.astype(np.int64) - orig_i
    else:
        elem_rows = _extract_rows(elements)
        conn = np.zeros((len(elem_rows), n_per_elem), dtype=np.int64)
        for idx, row in enumerate(elem_rows):
            if len(row) < n_per_elem:
                raise ValueError(f"Element {idx} must have {n_per_elem} node indices.")
            for c in range(n_per_elem):
                conn[idx, c] = _strict_int(row[c], "Element node index") - orig_i

    if conn.shape[0] < 1:
        raise ValueError("At least 1 finite element is required.")
    if int(np.min(conn)) < 0 or int(np.max(conn)) >= n_nodes:
        raise ValueError(f"Element node indices out of range [0, {n_nodes}) (ORIGIN={orig_i}).")
    return np.ascontiguousarray(conn, dtype=np.int32)


def _validate_elastic_params(e_si: float, nu_v: float, thickness_si: float | None = None) -> None:
    if not math.isfinite(e_si) or e_si <= 0.0:
        raise ValueError(f"Young's modulus E must be finite and positive, got {e_si}.")
    if not math.isfinite(nu_v) or not (0.0 <= nu_v < 0.5):
        raise ValueError(f"Poisson's ratio nu must be finite and in [0, 0.5), got {nu_v}.")
    if thickness_si is not None and (not math.isfinite(thickness_si) or thickness_si <= 0.0):
        raise ValueError(f"Thickness must be finite and positive, got {thickness_si}.")


def _constitutive_2d(e_si: float, nu_v: float, mode_norm: str) -> np.ndarray:
    if mode_norm == "stress":
        return (e_si / (1.0 - nu_v * nu_v)) * np.array(
            [[1.0, nu_v, 0.0], [nu_v, 1.0, 0.0], [0.0, 0.0, 0.5 * (1.0 - nu_v)]],
            dtype=np.float64,
        )
    return (e_si / ((1.0 + nu_v) * (1.0 - 2.0 * nu_v))) * np.array(
        [[1.0 - nu_v, nu_v, 0.0], [nu_v, 1.0 - nu_v, 0.0], [0.0, 0.0, 0.5 * (1.0 - 2.0 * nu_v)]],
        dtype=np.float64,
    )


def _constitutive_3d(e_si: float, nu_v: float) -> np.ndarray:
    lam = e_si * nu_v / ((1.0 + nu_v) * (1.0 - 2.0 * nu_v))
    mu = e_si / (2.0 * (1.0 + nu_v))
    d = lam + 2.0 * mu
    return np.array(
        [
            [d, lam, lam, 0.0, 0.0, 0.0],
            [lam, d, lam, 0.0, 0.0, 0.0],
            [lam, lam, d, 0.0, 0.0, 0.0],
            [0.0, 0.0, 0.0, mu, 0.0, 0.0],
            [0.0, 0.0, 0.0, 0.0, mu, 0.0],
            [0.0, 0.0, 0.0, 0.0, 0.0, mu],
        ],
        dtype=np.float64,
    )


def _unpack_f64(raw: bytes, shape: tuple[int, ...] | None = None) -> np.ndarray:
    arr = np.frombuffer(raw, dtype="<f8").copy()
    return arr.reshape(shape) if shape is not None else arr


def _extract_ragged_rows(table: Any) -> list[list[Any]]:
    """Normalize ragged or uniform lists/arrays of rows without collapsing ragged rows."""
    if table is None:
        return []
    if isinstance(table, (list, tuple)) and table and all(
        isinstance(r, (list, tuple, np.ndarray)) and not isinstance(r, pint.Quantity) for r in table
    ):
        return [list(r) for r in table]
    return _extract_rows(table)


def _scipy_check_and_solve(k_ff: sp_sparse.csc_matrix, f_free: np.ndarray, tol: float) -> tuple[np.ndarray, float]:
    """Solve sparse SPD system via SciPy SuperLU with pivot singularity and residual verification."""
    n = k_ff.shape[0]
    if n == 0:
        return np.zeros(0, dtype=np.float64), 0.0
    diag = k_ff.diagonal()
    if not np.all(np.isfinite(diag)) or float(np.min(diag)) <= 0.0:
        raise ValueError("Stiffness matrix is singular or indefinite (non-positive diagonal).")
    try:
        lu = sp_spla.splu(k_ff.tocsc())
    except RuntimeError as exc:
        raise ValueError(f"Stiffness matrix is singular: {exc}") from exc
    u_diag = np.abs(lu.U.diagonal())
    max_u = float(np.max(u_diag)) if u_diag.size else 0.0
    if not np.all(np.isfinite(u_diag)) or max_u <= 0.0 or float(np.min(u_diag)) <= 1e-11 * max_u:
        raise ValueError("Stiffness matrix is singular or unconstrained (near-zero LU pivot detected).")

    f_norm = float(np.linalg.norm(f_free))
    if f_norm == 0.0:
        return np.zeros(n, dtype=np.float64), 0.0

    u_f = lu.solve(f_free)
    if not np.all(np.isfinite(u_f)):
        raise ValueError("Stiffness matrix is singular or ill-conditioned.")
    rel_res = float(np.linalg.norm(k_ff @ u_f - f_free)) / f_norm
    if not math.isfinite(rel_res) or rel_res > max(tol * 1e3, 1e-5):
        raise ValueError(f"Stiffness matrix is singular or ill-conditioned (rel_residual={rel_res:.3e}).")
    return u_f, rel_res


def solve_tri3_core(
    coords: np.ndarray,
    elems: np.ndarray,
    e_si: float,
    nu_v: float,
    t_si: float,
    mode_norm: str,
    fixed_dofs: list[int],
    loads: np.ndarray,
    backend: str = "auto",
    solver: str = "auto",
    tol: float = 1e-10,
) -> dict[str, Any]:
    """Solve 2D TRI3 elasticity in SI units using Rust `openmath_fem` or SciPy fallback."""
    _validate_elastic_params(e_si, nu_v, t_si)
    if not np.all(np.isfinite(loads)):
        raise ValueError("Load vector must contain finite numbers.")
    if len(set(fixed_dofs)) < 3:
        raise ValueError("2D plate mechanism detected: at least 3 constrained DOFs are required.")

    n_nodes = int(coords.shape[0])
    n_elems = int(elems.shape[0])

    if should_use_rust_fem(backend):
        raw = _rust_fem.solve_static_2d_bytes(
            "TRI3",
            np.ascontiguousarray(coords, dtype="<f8").tobytes(),
            np.ascontiguousarray(elems, dtype="<u4").tobytes(),
            float(e_si),
            float(nu_v),
            float(t_si),
            np.asarray(sorted(set(fixed_dofs)), dtype="<u4").tobytes(),
            np.ascontiguousarray(loads, dtype="<f8").tobytes(),
            mode_norm,
            solver,
            float(tol),
        )
        return {
            "backend": "rust_fem",
            "element_type": "TRI3",
            "solver": str(raw["solver"]),
            "iterations": int(raw["iterations"]),
            "rel_residual": float(raw["rel_residual"]),
            "ux": _unpack_f64(raw["ux"]),
            "uy": _unpack_f64(raw["uy"]),
            "u_max": float(raw["u_max"]),
            "elem_eps": _unpack_f64(raw["elem_eps"], (n_elems, 3)),
            "elem_sigma": _unpack_f64(raw["elem_sigma"], (n_elems, 3)),
            "elem_vm": _unpack_f64(raw["elem_vm"]),
            "nodal_eps": _unpack_f64(raw["nodal_eps"], (n_nodes, 3)),
            "nodal_sigma": _unpack_f64(raw["nodal_sigma"], (n_nodes, 3)),
            "nodal_vm": _unpack_f64(raw["nodal_vm"]),
            "vm_max": float(raw["vm_max"]),
        }

    # Transparent SciPy/NumPy fallback
    d_mat = _constitutive_2d(e_si, nu_v, mode_norm)
    n_dof = 2 * n_nodes
    rows_k = np.empty((n_elems, 36), dtype=np.int32)
    cols_k = np.empty((n_elems, 36), dtype=np.int32)
    vals_k = np.empty((n_elems, 36), dtype=np.float64)
    elem_b = np.empty((n_elems, 3, 6), dtype=np.float64)
    elem_area = np.empty(n_elems, dtype=np.float64)
    elem_conn = elems.copy()

    for e_idx in range(n_elems):
        n1, n2, n3 = int(elem_conn[e_idx, 0]), int(elem_conn[e_idx, 1]), int(elem_conn[e_idx, 2])
        x1, y1 = float(coords[n1, 0]), float(coords[n1, 1])
        x2, y2 = float(coords[n2, 0]), float(coords[n2, 1])
        x3, y3 = float(coords[n3, 0]), float(coords[n3, 1])
        det2 = (x2 - x1) * (y3 - y1) - (x3 - x1) * (y2 - y1)
        if det2 < 0.0:
            n2, n3 = n3, n2
            x2, y2, x3, y3 = x3, y3, x2, y2
            det2 = -det2
            elem_conn[e_idx, 1], elem_conn[e_idx, 2] = n2, n3
        area = 0.5 * det2
        max_edge_sq = max(
            (x2 - x1) ** 2 + (y2 - y1) ** 2,
            (x3 - x2) ** 2 + (y3 - y2) ** 2,
            (x1 - x3) ** 2 + (y1 - y3) ** 2,
        )
        if area <= 1e-18 or area <= 1e-12 * max_edge_sq:
            raise ValueError(f"Element {e_idx} is degenerate (zero or collinear area).")
        elem_area[e_idx] = area
        inv2a = 1.0 / (2.0 * area)
        b1, b2, b3 = (y2 - y3) * inv2a, (y3 - y1) * inv2a, (y1 - y2) * inv2a
        c1, c2, c3 = (x3 - x2) * inv2a, (x1 - x3) * inv2a, (x2 - x1) * inv2a
        b_mat = np.array(
            [[b1, 0.0, b2, 0.0, b3, 0.0], [0.0, c1, 0.0, c2, 0.0, c3], [c1, b1, c2, b2, c3, b3]],
            dtype=np.float64,
        )
        elem_b[e_idx] = b_mat
        ke = (t_si * area) * (b_mat.T @ d_mat @ b_mat)
        dofs = np.array([2 * n1, 2 * n1 + 1, 2 * n2, 2 * n2 + 1, 2 * n3, 2 * n3 + 1], dtype=np.int32)
        rows_k[e_idx] = np.repeat(dofs, 6)
        cols_k[e_idx] = np.tile(dofs, 6)
        vals_k[e_idx] = ke.ravel()

    k_full = sp_sparse.coo_matrix((vals_k.ravel(), (rows_k.ravel(), cols_k.ravel())), shape=(n_dof, n_dof)).tocsc()
    fixed_set = set(fixed_dofs)
    free_dofs = np.array([d for d in range(n_dof) if d not in fixed_set], dtype=np.int32)
    u = np.zeros(n_dof, dtype=np.float64)
    rel_res = 0.0
    if free_dofs.size > 0:
        u_f, rel_res = _scipy_check_and_solve(k_full[free_dofs, :][:, free_dofs], loads[free_dofs], tol)
        u[free_dofs] = u_f

    ux = u[0::2]
    uy = u[1::2]
    u_max = float(np.max(np.hypot(ux, uy)))

    elem_eps = np.empty((n_elems, 3), dtype=np.float64)
    elem_sigma = np.empty((n_elems, 3), dtype=np.float64)
    elem_vm = np.empty(n_elems, dtype=np.float64)
    nodal_eps_sum = np.zeros((n_nodes, 3), dtype=np.float64)
    nodal_sig_sum = np.zeros((n_nodes, 3), dtype=np.float64)
    nodal_w = np.zeros(n_nodes, dtype=np.float64)

    for e_idx in range(n_elems):
        n1, n2, n3 = int(elem_conn[e_idx, 0]), int(elem_conn[e_idx, 1]), int(elem_conn[e_idx, 2])
        ue = np.array([u[2 * n1], u[2 * n1 + 1], u[2 * n2], u[2 * n2 + 1], u[2 * n3], u[2 * n3 + 1]])
        eps = elem_b[e_idx] @ ue
        sig = d_mat @ eps
        sx, sy, txy = float(sig[0]), float(sig[1]), float(sig[2])
        if mode_norm == "stress":
            vm_sq = sx * sx - sx * sy + sy * sy + 3.0 * txy * txy
        else:
            sz = nu_v * (sx + sy)
            vm_sq = 0.5 * ((sx - sy) ** 2 + (sy - sz) ** 2 + (sz - sx) ** 2 + 6.0 * txy * txy)
        elem_eps[e_idx] = eps
        elem_sigma[e_idx] = sig
        elem_vm[e_idx] = math.sqrt(max(0.0, vm_sq))
        w = float(elem_area[e_idx])
        for ni in (n1, n2, n3):
            nodal_w[ni] += w
            nodal_eps_sum[ni] += w * eps
            nodal_sig_sum[ni] += w * sig

    denom_w = np.maximum(nodal_w[:, None], 1e-30)
    nodal_eps = nodal_eps_sum / denom_w
    nodal_sigma = nodal_sig_sum / denom_w
    if mode_norm == "stress":
        nodal_vm = np.sqrt(
            np.maximum(
                0.0,
                nodal_sigma[:, 0] ** 2
                - nodal_sigma[:, 0] * nodal_sigma[:, 1]
                + nodal_sigma[:, 1] ** 2
                + 3.0 * nodal_sigma[:, 2] ** 2,
            )
        )
    else:
        sz_n = nu_v * (nodal_sigma[:, 0] + nodal_sigma[:, 1])
        nodal_vm = np.sqrt(
            np.maximum(
                0.0,
                0.5
                * (
                    (nodal_sigma[:, 0] - nodal_sigma[:, 1]) ** 2
                    + (nodal_sigma[:, 1] - sz_n) ** 2
                    + (sz_n - nodal_sigma[:, 0]) ** 2
                    + 6.0 * nodal_sigma[:, 2] ** 2
                ),
            )
        )

    return {
        "backend": "scipy_python",
        "element_type": "TRI3",
        "solver": "scipy_spsolve",
        "iterations": 1,
        "rel_residual": rel_res,
        "ux": ux,
        "uy": uy,
        "u_max": u_max,
        "elem_eps": elem_eps,
        "elem_sigma": elem_sigma,
        "elem_vm": elem_vm,
        "nodal_eps": nodal_eps,
        "nodal_sigma": nodal_sigma,
        "nodal_vm": nodal_vm,
        "vm_max": float(np.max(elem_vm)),
    }


def _quad4_shape(xi: float, eta: float) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    n = np.array(
        [
            0.25 * (1.0 - xi) * (1.0 - eta),
            0.25 * (1.0 + xi) * (1.0 - eta),
            0.25 * (1.0 + xi) * (1.0 + eta),
            0.25 * (1.0 - xi) * (1.0 + eta),
        ],
        dtype=np.float64,
    )
    dn_dxi = np.array(
        [-0.25 * (1.0 - eta), 0.25 * (1.0 - eta), 0.25 * (1.0 + eta), -0.25 * (1.0 + eta)],
        dtype=np.float64,
    )
    dn_deta = np.array(
        [-0.25 * (1.0 - xi), -0.25 * (1.0 + xi), 0.25 * (1.0 + xi), 0.25 * (1.0 - xi)],
        dtype=np.float64,
    )
    return n, dn_dxi, dn_deta


def solve_quad4_core(
    coords: np.ndarray,
    elems: np.ndarray,
    e_si: float,
    nu_v: float,
    t_si: float,
    mode_norm: str,
    fixed_dofs: list[int],
    loads: np.ndarray,
    backend: str = "auto",
    solver: str = "auto",
    tol: float = 1e-10,
) -> dict[str, Any]:
    """Solve 2D QUAD4 (2x2 Gauss) elasticity in SI units using Rust `openmath_fem` or SciPy."""
    _validate_elastic_params(e_si, nu_v, t_si)
    if not np.all(np.isfinite(loads)):
        raise ValueError("Load vector must contain finite numbers.")
    if len(set(fixed_dofs)) < 3:
        raise ValueError("2D QUAD4 mechanism detected: at least 3 constrained DOFs are required.")

    n_nodes = int(coords.shape[0])
    n_elems = int(elems.shape[0])

    if should_use_rust_fem(backend):
        raw = _rust_fem.solve_static_2d_bytes(
            "QUAD4",
            np.ascontiguousarray(coords, dtype="<f8").tobytes(),
            np.ascontiguousarray(elems, dtype="<u4").tobytes(),
            float(e_si),
            float(nu_v),
            float(t_si),
            np.asarray(sorted(set(fixed_dofs)), dtype="<u4").tobytes(),
            np.ascontiguousarray(loads, dtype="<f8").tobytes(),
            mode_norm,
            solver,
            float(tol),
        )
        return {
            "backend": "rust_fem",
            "element_type": "QUAD4",
            "solver": str(raw["solver"]),
            "iterations": int(raw["iterations"]),
            "rel_residual": float(raw["rel_residual"]),
            "ux": _unpack_f64(raw["ux"]),
            "uy": _unpack_f64(raw["uy"]),
            "u_max": float(raw["u_max"]),
            "elem_eps": _unpack_f64(raw["elem_eps"], (n_elems, 3)),
            "elem_sigma": _unpack_f64(raw["elem_sigma"], (n_elems, 3)),
            "elem_vm": _unpack_f64(raw["elem_vm"]),
            "nodal_eps": _unpack_f64(raw["nodal_eps"], (n_nodes, 3)),
            "nodal_sigma": _unpack_f64(raw["nodal_sigma"], (n_nodes, 3)),
            "nodal_vm": _unpack_f64(raw["nodal_vm"]),
            "vm_max": float(raw["vm_max"]),
        }

    # SciPy fallback
    d_mat = _constitutive_2d(e_si, nu_v, mode_norm)
    n_dof = 2 * n_nodes
    rows_k = np.empty((n_elems, 64), dtype=np.int32)
    cols_k = np.empty((n_elems, 64), dtype=np.int32)
    vals_k = np.empty((n_elems, 64), dtype=np.float64)
    elem_conn = elems.copy()
    gp_b_all = np.empty((n_elems, 4, 3, 8), dtype=np.float64)

    gp_dn = [np.vstack(_quad4_shape(xi, eta)[1:]) for xi, eta in _QUAD4_GP]
    center_dn = np.vstack(_quad4_shape(0.0, 0.0)[1:])

    for e_idx in range(n_elems):
        conn = elem_conn[e_idx]
        if len(set(int(v) for v in conn)) < 4:
            raise ValueError(f"QUAD4 element {e_idx} has duplicate vertex indices.")
        xe = coords[conn]
        jc = center_dn @ xe
        if float(jc[0, 0] * jc[1, 1] - jc[0, 1] * jc[1, 0]) < 0.0:
            conn = np.array([conn[0], conn[3], conn[2], conn[1]], dtype=np.int32)
            elem_conn[e_idx] = conn
            xe = coords[conn]
        max_edge_sq = max(
            float(np.sum((xe[(k_e + 1) % 4] - xe[k_e]) ** 2)) for k_e in range(4)
        )
        min_det_tol = max(1e-18, 1e-12 * max_edge_sq)
        for c_xi, c_eta in ((-1.0, -1.0), (1.0, -1.0), (1.0, 1.0), (-1.0, 1.0)):
            dn_c = np.vstack(_quad4_shape(c_xi, c_eta)[1:])
            j_c = dn_c @ xe
            det_c = float(j_c[0, 0] * j_c[1, 1] - j_c[0, 1] * j_c[1, 0])
            if not math.isfinite(det_c) or det_c <= min_det_tol:
                raise ValueError(f"QUAD4 element {e_idx} is non-convex or inverted (corner detJ={det_c:.3e}).")
        ke = np.zeros((8, 8), dtype=np.float64)
        for gp_i, dn_nat in enumerate(gp_dn):
            j = dn_nat @ xe
            det_j = float(j[0, 0] * j[1, 1] - j[0, 1] * j[1, 0])
            if det_j <= 1e-18:
                raise ValueError(f"QUAD4 element {e_idx} has non-positive Jacobian detJ={det_j:.3e}.")
            inv_det = 1.0 / det_j
            dn_dx = (j[1, 1] * dn_nat[0] - j[0, 1] * dn_nat[1]) * inv_det
            dn_dy = (-j[1, 0] * dn_nat[0] + j[0, 0] * dn_nat[1]) * inv_det
            b_mat = np.zeros((3, 8), dtype=np.float64)
            b_mat[0, 0::2] = dn_dx
            b_mat[1, 1::2] = dn_dy
            b_mat[2, 0::2] = dn_dy
            b_mat[2, 1::2] = dn_dx
            gp_b_all[e_idx, gp_i] = b_mat
            ke += (t_si * det_j) * (b_mat.T @ d_mat @ b_mat)
        dofs = np.empty(8, dtype=np.int32)
        dofs[0::2] = conn * 2
        dofs[1::2] = dofs[0::2] + 1
        rows_k[e_idx] = np.repeat(dofs, 8)
        cols_k[e_idx] = np.tile(dofs, 8)
        vals_k[e_idx] = ke.ravel()

    k_full = sp_sparse.coo_matrix((vals_k.ravel(), (rows_k.ravel(), cols_k.ravel())), shape=(n_dof, n_dof)).tocsc()
    fixed_set = set(fixed_dofs)
    free_dofs = np.array([d for d in range(n_dof) if d not in fixed_set], dtype=np.int32)
    u = np.zeros(n_dof, dtype=np.float64)
    rel_res = 0.0
    if free_dofs.size > 0:
        u_f, rel_res = _scipy_check_and_solve(k_full[free_dofs, :][:, free_dofs], loads[free_dofs], tol)
        u[free_dofs] = u_f

    ux, uy = u[0::2], u[1::2]
    u_max = float(np.max(np.hypot(ux, uy)))

    node_nat = ((-1.0, -1.0), (1.0, -1.0), (1.0, 1.0), (-1.0, 1.0))
    extrap = np.zeros((4, 4), dtype=np.float64)
    for k_n, (xn, yn) in enumerate(node_nat):
        rn, sn = xn * _SQRT3, yn * _SQRT3
        extrap[k_n] = [
            0.25 * (1.0 - rn) * (1.0 - sn),
            0.25 * (1.0 + rn) * (1.0 - sn),
            0.25 * (1.0 + rn) * (1.0 + sn),
            0.25 * (1.0 - rn) * (1.0 + sn),
        ]

    elem_eps = np.empty((n_elems, 3), dtype=np.float64)
    elem_sigma = np.empty((n_elems, 3), dtype=np.float64)
    elem_vm = np.empty(n_elems, dtype=np.float64)
    nodal_eps_sum = np.zeros((n_nodes, 3), dtype=np.float64)
    nodal_sig_sum = np.zeros((n_nodes, 3), dtype=np.float64)
    nodal_cnt = np.zeros(n_nodes, dtype=np.float64)

    for e_idx in range(n_elems):
        conn = elem_conn[e_idx]
        ue = np.array([u[d] for ni in conn for d in (2 * int(ni), 2 * int(ni) + 1)], dtype=np.float64)
        gp_eps = np.einsum("gij,j->gi", gp_b_all[e_idx], ue)
        gp_sig = gp_eps @ d_mat.T
        mean_eps = np.mean(gp_eps, axis=0)
        mean_sig = np.mean(gp_sig, axis=0)
        elem_eps[e_idx] = mean_eps
        elem_sigma[e_idx] = mean_sig
        sx, sy, txy = float(mean_sig[0]), float(mean_sig[1]), float(mean_sig[2])
        if mode_norm == "stress":
            vm_sq = sx * sx - sx * sy + sy * sy + 3.0 * txy * txy
        else:
            sz = nu_v * (sx + sy)
            vm_sq = 0.5 * ((sx - sy) ** 2 + (sy - sz) ** 2 + (sz - sx) ** 2 + 6.0 * txy * txy)
        elem_vm[e_idx] = math.sqrt(max(0.0, vm_sq))
        nod_e = extrap @ gp_eps
        nod_s = extrap @ gp_sig
        for loc_i, ni in enumerate(conn):
            nodal_cnt[int(ni)] += 1.0
            nodal_eps_sum[int(ni)] += nod_e[loc_i]
            nodal_sig_sum[int(ni)] += nod_s[loc_i]

    denom_c = np.maximum(nodal_cnt[:, None], 1.0)
    nodal_eps = nodal_eps_sum / denom_c
    nodal_sigma = nodal_sig_sum / denom_c
    if mode_norm == "stress":
        nodal_vm = np.sqrt(
            np.maximum(
                0.0,
                nodal_sigma[:, 0] ** 2
                - nodal_sigma[:, 0] * nodal_sigma[:, 1]
                + nodal_sigma[:, 1] ** 2
                + 3.0 * nodal_sigma[:, 2] ** 2,
            )
        )
    else:
        sz_n = nu_v * (nodal_sigma[:, 0] + nodal_sigma[:, 1])
        nodal_vm = np.sqrt(
            np.maximum(
                0.0,
                0.5
                * (
                    (nodal_sigma[:, 0] - nodal_sigma[:, 1]) ** 2
                    + (nodal_sigma[:, 1] - sz_n) ** 2
                    + (sz_n - nodal_sigma[:, 0]) ** 2
                    + 6.0 * nodal_sigma[:, 2] ** 2
                ),
            )
        )

    return {
        "backend": "scipy_python",
        "element_type": "QUAD4",
        "solver": "scipy_spsolve",
        "iterations": 1,
        "rel_residual": rel_res,
        "ux": ux,
        "uy": uy,
        "u_max": u_max,
        "elem_eps": elem_eps,
        "elem_sigma": elem_sigma,
        "elem_vm": elem_vm,
        "nodal_eps": nodal_eps,
        "nodal_sigma": nodal_sigma,
        "nodal_vm": nodal_vm,
        "vm_max": float(np.max(nodal_vm)),
    }


def _tet4_b_and_vol(coords: np.ndarray, conn_row: np.ndarray) -> tuple[np.ndarray, float, np.ndarray]:
    c = conn_row.copy()
    p0, p1, p2, p3 = coords[c[0]], coords[c[1]], coords[c[2]], coords[c[3]]
    e1, e2, e3 = p1 - p0, p2 - p0, p3 - p0
    det6 = float(np.dot(e1, np.cross(e2, e3)))
    if det6 < 0.0:
        c[2], c[3] = c[3], c[2]
        e2, e3 = e3, e2
        det6 = -det6
    vol = det6 / 6.0
    pts_t = (p0, p1, p2, p3)
    max_edge_sq = max(
        float(np.sum((pts_t[b_i] - pts_t[a_i]) ** 2)) for a_i in range(4) for b_i in range(a_i + 1, 4)
    )
    max_edge_cubed = max_edge_sq * math.sqrt(max_edge_sq)
    if not math.isfinite(vol) or vol <= 1e-24 or vol <= 1e-15 * max_edge_cubed:
        raise ValueError("TET4 element is degenerate (zero or coplanar volume).")
    inv_det = 1.0 / det6
    g1 = np.cross(e2, e3) * inv_det
    g2 = np.cross(e3, e1) * inv_det
    g3 = np.cross(e1, e2) * inv_det
    g0 = -(g1 + g2 + g3)
    grads = (g0, g1, g2, g3)
    b_mat = np.zeros((6, 12), dtype=np.float64)
    for a, g in enumerate(grads):
        col = 3 * a
        gx, gy, gz = float(g[0]), float(g[1]), float(g[2])
        b_mat[0, col] = gx
        b_mat[1, col + 1] = gy
        b_mat[2, col + 2] = gz
        b_mat[3, col] = gy
        b_mat[3, col + 1] = gx
        b_mat[4, col + 1] = gz
        b_mat[4, col + 2] = gy
        b_mat[5, col] = gz
        b_mat[5, col + 2] = gx
    return b_mat, vol, c


def solve_tet4_core(
    coords: np.ndarray,
    elems: np.ndarray,
    e_si: float,
    nu_v: float,
    fixed_dofs: list[int],
    loads: np.ndarray,
    backend: str = "auto",
    solver: str = "auto",
    tol: float = 1e-10,
) -> dict[str, Any]:
    """Solve 3D TET4 elasticity in SI units using Rust `openmath_fem` or SciPy fallback."""
    _validate_elastic_params(e_si, nu_v)
    if not np.all(np.isfinite(loads)):
        raise ValueError("Load vector must contain finite numbers.")
    if len(set(fixed_dofs)) < 6:
        raise ValueError("3D solid mechanism detected: at least 6 constrained DOFs are required.")

    n_nodes = int(coords.shape[0])
    n_elems = int(elems.shape[0])

    if should_use_rust_fem(backend):
        raw = _rust_fem.solve_static_3d_bytes(
            np.ascontiguousarray(coords, dtype="<f8").tobytes(),
            np.ascontiguousarray(elems, dtype="<u4").tobytes(),
            float(e_si),
            float(nu_v),
            np.asarray(sorted(set(fixed_dofs)), dtype="<u4").tobytes(),
            np.ascontiguousarray(loads, dtype="<f8").tobytes(),
            solver,
            float(tol),
        )
        return {
            "backend": "rust_fem",
            "element_type": "TET4",
            "solver": str(raw["solver"]),
            "iterations": int(raw["iterations"]),
            "rel_residual": float(raw["rel_residual"]),
            "ux": _unpack_f64(raw["ux"]),
            "uy": _unpack_f64(raw["uy"]),
            "uz": _unpack_f64(raw["uz"]),
            "u_max": float(raw["u_max"]),
            "elem_eps": _unpack_f64(raw["elem_eps"], (n_elems, 6)),
            "elem_sigma": _unpack_f64(raw["elem_sigma"], (n_elems, 6)),
            "elem_vm": _unpack_f64(raw["elem_vm"]),
            "nodal_eps": _unpack_f64(raw["nodal_eps"], (n_nodes, 6)),
            "nodal_sigma": _unpack_f64(raw["nodal_sigma"], (n_nodes, 6)),
            "nodal_vm": _unpack_f64(raw["nodal_vm"]),
            "vm_max": float(raw["vm_max"]),
        }

    # SciPy fallback
    d_mat = _constitutive_3d(e_si, nu_v)
    n_dof = 3 * n_nodes
    rows_k = np.empty((n_elems, 144), dtype=np.int32)
    cols_k = np.empty((n_elems, 144), dtype=np.int32)
    vals_k = np.empty((n_elems, 144), dtype=np.float64)
    elem_b = np.empty((n_elems, 6, 12), dtype=np.float64)
    elem_vol = np.empty(n_elems, dtype=np.float64)
    elem_conn = elems.copy()

    for e_idx in range(n_elems):
        b_mat, vol, c = _tet4_b_and_vol(coords, elem_conn[e_idx])
        elem_conn[e_idx] = c
        elem_b[e_idx] = b_mat
        elem_vol[e_idx] = vol
        ke = vol * (b_mat.T @ d_mat @ b_mat)
        dofs = np.array(
            [
                3 * c[0], 3 * c[0] + 1, 3 * c[0] + 2,
                3 * c[1], 3 * c[1] + 1, 3 * c[1] + 2,
                3 * c[2], 3 * c[2] + 1, 3 * c[2] + 2,
                3 * c[3], 3 * c[3] + 1, 3 * c[3] + 2,
            ],
            dtype=np.int32,
        )
        rows_k[e_idx] = np.repeat(dofs, 12)
        cols_k[e_idx] = np.tile(dofs, 12)
        vals_k[e_idx] = ke.ravel()

    k_full = sp_sparse.coo_matrix((vals_k.ravel(), (rows_k.ravel(), cols_k.ravel())), shape=(n_dof, n_dof)).tocsc()
    fixed_set = set(fixed_dofs)
    free_dofs = np.array([d for d in range(n_dof) if d not in fixed_set], dtype=np.int32)
    u = np.zeros(n_dof, dtype=np.float64)
    rel_res = 0.0
    if free_dofs.size > 0:
        u_f, rel_res = _scipy_check_and_solve(k_full[free_dofs, :][:, free_dofs], loads[free_dofs], tol)
        u[free_dofs] = u_f

    ux, uy, uz = u[0::3], u[1::3], u[2::3]
    u_max = float(np.max(np.sqrt(ux * ux + uy * uy + uz * uz)))

    elem_eps = np.empty((n_elems, 6), dtype=np.float64)
    elem_sigma = np.empty((n_elems, 6), dtype=np.float64)
    elem_vm = np.empty(n_elems, dtype=np.float64)
    nodal_eps_sum = np.zeros((n_nodes, 6), dtype=np.float64)
    nodal_sig_sum = np.zeros((n_nodes, 6), dtype=np.float64)
    nodal_vol = np.zeros(n_nodes, dtype=np.float64)

    for e_idx in range(n_elems):
        c = elem_conn[e_idx]
        ue = np.array(
            [
                u[3 * c[0]], u[3 * c[0] + 1], u[3 * c[0] + 2],
                u[3 * c[1]], u[3 * c[1] + 1], u[3 * c[1] + 2],
                u[3 * c[2]], u[3 * c[2] + 1], u[3 * c[2] + 2],
                u[3 * c[3]], u[3 * c[3] + 1], u[3 * c[3] + 2],
            ],
            dtype=np.float64,
        )
        eps = elem_b[e_idx] @ ue
        sig = d_mat @ eps
        vm_sq = (
            0.5 * ((sig[0] - sig[1]) ** 2 + (sig[1] - sig[2]) ** 2 + (sig[2] - sig[0]) ** 2)
            + 3.0 * (sig[3] ** 2 + sig[4] ** 2 + sig[5] ** 2)
        )
        elem_eps[e_idx] = eps
        elem_sigma[e_idx] = sig
        elem_vm[e_idx] = math.sqrt(max(0.0, float(vm_sq)))
        w = float(elem_vol[e_idx])
        for ni in c:
            nodal_vol[int(ni)] += w
            nodal_eps_sum[int(ni)] += w * eps
            nodal_sig_sum[int(ni)] += w * sig

    denom_v = np.maximum(nodal_vol[:, None], 1e-30)
    nodal_eps = nodal_eps_sum / denom_v
    nodal_sigma = nodal_sig_sum / denom_v
    nodal_vm = np.sqrt(
        np.maximum(
            0.0,
            0.5
            * (
                (nodal_sigma[:, 0] - nodal_sigma[:, 1]) ** 2
                + (nodal_sigma[:, 1] - nodal_sigma[:, 2]) ** 2
                + (nodal_sigma[:, 2] - nodal_sigma[:, 0]) ** 2
            )
            + 3.0 * (nodal_sigma[:, 3] ** 2 + nodal_sigma[:, 4] ** 2 + nodal_sigma[:, 5] ** 2),
        )
    )

    return {
        "backend": "scipy_python",
        "element_type": "TET4",
        "solver": "scipy_spsolve",
        "iterations": 1,
        "rel_residual": rel_res,
        "ux": ux,
        "uy": uy,
        "uz": uz,
        "u_max": u_max,
        "elem_eps": elem_eps,
        "elem_sigma": elem_sigma,
        "elem_vm": elem_vm,
        "nodal_eps": nodal_eps,
        "nodal_sigma": nodal_sigma,
        "nodal_vm": nodal_vm,
        "vm_max": float(np.max(elem_vm)),
    }


def solve_modal_core(
    element_type: str,
    coords: np.ndarray,
    elems: np.ndarray,
    e_si: float,
    nu_v: float,
    rho_si: float,
    fixed_dofs: list[int],
    n_modes: int = 5,
    thickness_si: float = 1.0,
    mode_norm: str = "stress",
    mass_mode: str = "consistent",
    added_masses: list[tuple[int, float]] | None = None,
    backend: str = "auto",
) -> dict[str, Any]:
    """Solve 2D/3D continuum modal eigenproblem `K * phi = omega^2 * M * phi` in SI units."""
    etype = element_type.strip().upper()
    dim = 3 if etype == "TET4" else 2
    _validate_elastic_params(e_si, nu_v, thickness_si if dim == 2 else None)
    mode_norm = _parse_plane_mode(mode_norm)
    if not math.isfinite(rho_si) or rho_si < 0.0:
        raise ValueError(f"Density rho must be finite and non-negative, got {rho_si}.")
    n_modes_i = _strict_int(n_modes, "n_modes")
    if n_modes_i < 1 or n_modes_i > 64:
        raise ValueError(f"Requested n_modes={n_modes_i} must be in 1..=64.")
    min_fixed = 6 if dim == 3 else 3
    if len(set(fixed_dofs)) < min_fixed:
        raise ValueError(f"Modal model requires at least {min_fixed} constrained DOFs.")
    if mass_mode not in ("consistent", "lumped", "hybrid"):
        raise ValueError(f"Unknown mass_type {mass_mode!r}.")

    am_list = added_masses or []
    n_nodes = int(coords.shape[0])
    n_elems = int(elems.shape[0])
    n_dof = dim * n_nodes

    for d_idx in fixed_dofs:
        if d_idx < 0 or d_idx >= n_dof:
            raise ValueError(f"Fixed DOF {d_idx} out of range [0, {n_dof}).")
    for ni, mass_kg in am_list:
        if not (0 <= ni < n_nodes):
            raise ValueError(f"Added mass node {ni} out of range [0, {n_nodes}).")
        if not math.isfinite(mass_kg) or mass_kg < 0.0:
            raise ValueError(f"Added mass must be finite and non-negative, got {mass_kg}.")

    if should_use_rust_fem(backend):
        am_nodes_b = np.asarray([n for n, _ in am_list], dtype="<u4").tobytes() if am_list else None
        am_vals_b = np.asarray([m for _, m in am_list], dtype="<f8").tobytes() if am_list else None
        raw = _rust_fem.solve_modal_bytes(
            etype,
            np.ascontiguousarray(coords, dtype="<f8").tobytes(),
            np.ascontiguousarray(elems, dtype="<u4").tobytes(),
            float(e_si),
            float(nu_v),
            float(rho_si),
            np.asarray(sorted(set(fixed_dofs)), dtype="<u4").tobytes(),
            n_modes_i,
            float(thickness_si),
            mode_norm,
            mass_mode,
            am_nodes_b,
            am_vals_b,
        )
        n_out = int(raw["n_modes"])
        modes_flat = _unpack_f64(raw["modes_flat"]).reshape((n_out, n_nodes, dim))
        return {
            "backend": "rust_fem",
            "element_type": etype,
            "dim": dim,
            "solver": str(raw["solver"]),
            "iterations": int(raw["iterations"]),
            "max_eigen_residual": float(raw["max_eigen_residual"]),
            "eigenvalues": _unpack_f64(raw["eigenvalues"]),
            "omega_rad_s": _unpack_f64(raw["omega_rad_s"]),
            "freqs_hz": _unpack_f64(raw["freqs_hz"]),
            "periods_s": _unpack_f64(raw["periods_s"]),
            "modes": modes_flat,
        }

    # SciPy fallback
    rows_k: list[np.ndarray] = []
    cols_k: list[np.ndarray] = []
    vals_k: list[np.ndarray] = []
    vals_m: list[np.ndarray] = []

    if etype == "TRI3":
        d_mat = _constitutive_2d(e_si, nu_v, mode_norm)
        for e_idx in range(n_elems):
            n1, n2, n3 = int(elems[e_idx, 0]), int(elems[e_idx, 1]), int(elems[e_idx, 2])
            x1, y1 = coords[n1]
            x2, y2 = coords[n2]
            x3, y3 = coords[n3]
            det2 = (x2 - x1) * (y3 - y1) - (x3 - x1) * (y2 - y1)
            if det2 < 0.0:
                n2, n3 = n3, n2
                x2, y2, x3, y3 = x3, y3, x2, y2
                det2 = -det2
            area = 0.5 * det2
            if area <= 1e-18:
                raise ValueError(f"TRI3 element {e_idx} is degenerate.")
            inv2a = 1.0 / (2.0 * area)
            b1, b2, b3 = (y2 - y3) * inv2a, (y3 - y1) * inv2a, (y1 - y2) * inv2a
            c1, c2, c3 = (x3 - x2) * inv2a, (x1 - x3) * inv2a, (x2 - x1) * inv2a
            b_mat = np.array(
                [[b1, 0.0, b2, 0.0, b3, 0.0], [0.0, c1, 0.0, c2, 0.0, c3], [c1, b1, c2, b2, c3, b3]]
            )
            ke = (thickness_si * area) * (b_mat.T @ d_mat @ b_mat)
            m_e = rho_si * thickness_si * area
            m_lump = (m_e / 3.0) * np.eye(6)
            m_cons = (m_e / 12.0) * np.kron(np.ones((3, 3)) + np.eye(3), np.eye(2))
            me = m_cons if mass_mode == "consistent" else (m_lump if mass_mode == "lumped" else 0.5 * (m_cons + m_lump))
            dofs = np.array([2 * n1, 2 * n1 + 1, 2 * n2, 2 * n2 + 1, 2 * n3, 2 * n3 + 1], dtype=np.int32)
            rows_k.append(np.repeat(dofs, 6))
            cols_k.append(np.tile(dofs, 6))
            vals_k.append(ke.ravel())
            vals_m.append(me.ravel())
    elif etype == "QUAD4":
        d_mat = _constitutive_2d(e_si, nu_v, mode_norm)
        gp_shapes = [_quad4_shape(xi, eta) for xi, eta in _QUAD4_GP]
        corner_dns = [np.vstack(_quad4_shape(cx, ce)[1:]) for cx, ce in ((-1.0, -1.0), (1.0, -1.0), (1.0, 1.0), (-1.0, 1.0))]
        center_dn = np.vstack(_quad4_shape(0.0, 0.0)[1:])
        for e_idx in range(n_elems):
            conn = elems[e_idx].copy()
            xe = coords[conn]
            max_edge_sq = float(np.max(np.sum((xe - np.roll(xe, -1, axis=0)) ** 2, axis=1)))
            if max_edge_sq <= 1e-30:
                raise ValueError(f"QUAD4 element {e_idx} is degenerate.")
            jc = center_dn @ xe
            if float(jc[0, 0] * jc[1, 1] - jc[0, 1] * jc[1, 0]) < 0.0:
                conn = np.array([conn[0], conn[3], conn[2], conn[1]], dtype=np.int32)
                xe = coords[conn]
            for c_dn in corner_dns:
                j_c = c_dn @ xe
                det_c = float(j_c[0, 0] * j_c[1, 1] - j_c[0, 1] * j_c[1, 0])
                if det_c <= 1e-12 * max_edge_sq:
                    raise ValueError(f"QUAD4 element {e_idx} is non-convex or inverted (corner det(J)={det_c:.3e}).")
            ke = np.zeros((8, 8), dtype=np.float64)
            m_cons = np.zeros((8, 8), dtype=np.float64)
            m_lump_n = np.zeros(4, dtype=np.float64)
            for n_s, dn_dxi, dn_deta in gp_shapes:
                dn_nat = np.vstack([dn_dxi, dn_deta])
                j = dn_nat @ xe
                det_j = float(j[0, 0] * j[1, 1] - j[0, 1] * j[1, 0])
                if det_j <= 1e-18:
                    raise ValueError(f"QUAD4 element {e_idx} is degenerate.")
                inv_det = 1.0 / det_j
                dn_dx = (j[1, 1] * dn_dxi - j[0, 1] * dn_deta) * inv_det
                dn_dy = (-j[1, 0] * dn_dxi + j[0, 0] * dn_deta) * inv_det
                b_mat = np.zeros((3, 8), dtype=np.float64)
                b_mat[0, 0::2] = dn_dx
                b_mat[1, 1::2] = dn_dy
                b_mat[2, 0::2] = dn_dy
                b_mat[2, 1::2] = dn_dx
                ke += (thickness_si * det_j) * (b_mat.T @ d_mat @ b_mat)
                w = rho_si * thickness_si * det_j
                m_cons += w * np.kron(np.outer(n_s, n_s), np.eye(2))
                m_lump_n += w * n_s
            m_lump = np.diag(np.repeat(m_lump_n, 2))
            me = m_cons if mass_mode == "consistent" else (m_lump if mass_mode == "lumped" else 0.5 * (m_cons + m_lump))
            dofs = np.empty(8, dtype=np.int32)
            dofs[0::2] = conn * 2
            dofs[1::2] = dofs[0::2] + 1
            rows_k.append(np.repeat(dofs, 8))
            cols_k.append(np.tile(dofs, 8))
            vals_k.append(ke.ravel())
            vals_m.append(me.ravel())
    elif etype == "TET4":
        d_mat = _constitutive_3d(e_si, nu_v)
        for e_idx in range(n_elems):
            b_mat, vol, c = _tet4_b_and_vol(coords, elems[e_idx])
            ke = vol * (b_mat.T @ d_mat @ b_mat)
            m_e = rho_si * vol
            m_lump = (0.25 * m_e) * np.eye(12)
            m_cons = (m_e / 20.0) * np.kron(np.ones((4, 4)) + np.eye(4), np.eye(3))
            me = m_cons if mass_mode == "consistent" else (m_lump if mass_mode == "lumped" else 0.5 * (m_cons + m_lump))
            dofs = np.array(
                [
                    3 * c[0], 3 * c[0] + 1, 3 * c[0] + 2,
                    3 * c[1], 3 * c[1] + 1, 3 * c[1] + 2,
                    3 * c[2], 3 * c[2] + 1, 3 * c[2] + 2,
                    3 * c[3], 3 * c[3] + 1, 3 * c[3] + 2,
                ],
                dtype=np.int32,
            )
            rows_k.append(np.repeat(dofs, 12))
            cols_k.append(np.tile(dofs, 12))
            vals_k.append(ke.ravel())
            vals_m.append(me.ravel())
    else:
        raise ValueError(f"Unsupported element type {etype!r}.")

    r_all = np.concatenate(rows_k)
    c_all = np.concatenate(cols_k)
    k_full = sp_sparse.coo_matrix((np.concatenate(vals_k), (r_all, c_all)), shape=(n_dof, n_dof)).tocsc()
    m_full = sp_sparse.coo_matrix((np.concatenate(vals_m), (r_all, c_all)), shape=(n_dof, n_dof)).tocsc()

    if am_list:
        add_diag = np.zeros(n_dof, dtype=np.float64)
        for ni, mass_kg in am_list:
            if not (0 <= ni < n_nodes):
                raise ValueError(f"Added mass node {ni} out of range.")
            if not math.isfinite(mass_kg) or mass_kg < 0.0:
                raise ValueError(f"Added mass must be non-negative, got {mass_kg}.")
            for c_i in range(dim):
                add_diag[dim * ni + c_i] += mass_kg
        m_full = (m_full + sp_sparse.diags(add_diag)).tocsc()

    fixed_set = set(fixed_dofs)
    free_dofs = np.array([d for d in range(n_dof) if d not in fixed_set], dtype=np.int32)
    n_free = int(free_dofs.size)
    if n_free == 0:
        raise ValueError("Modal model has no free DOFs.")

    k_ff = k_full[free_dofs, :][:, free_dofs]
    m_ff = m_full[free_dofs, :][:, free_dofs]
    if float(np.max(np.abs(m_ff.diagonal()))) <= 1e-30:
        raise ValueError("Mass matrix on free DOFs is zero.")

    if n_modes_i > n_free:
        raise ValueError(
            f"Requested n_modes={n_modes_i} exceeds number of free DOFs ({n_free})."
        )
    n_req = n_modes_i
    m_diag = np.asarray(m_ff.diagonal(), dtype=np.float64)
    nz_mass_dofs = np.flatnonzero(m_diag > 1e-13 * max(float(np.max(m_diag)), 1e-30))
    if n_free <= 350 or n_req >= n_free - 1:
        kd = 0.5 * (k_ff.toarray() + k_ff.toarray().T)
        md = 0.5 * (m_ff.toarray() + m_ff.toarray().T)
        try:
            eigvals, eigvecs = sp_linalg.eigh(kd, md, subset_by_index=[0, n_req - 1])
        except sp_linalg.LinAlgError:
            # Semi-definite mass matrix (e.g. rho == 0 with concentrated added_masses):
            # dynamic flexibility / Guyan-Schur condensation G = M^{1/2} K^{-1} M^{1/2}
            m_vals, v_m = sp_linalg.eigh(md)
            max_m = float(np.max(m_vals)) if m_vals.size else 0.0
            keep = np.flatnonzero(m_vals > 1e-13 * max(max_m, 1e-30))
            if keep.size < n_req:
                raise ValueError(
                    f"Mass matrix rank ({keep.size}) is smaller than requested n_modes={n_req}."
                ) from None
            s_m = v_m[:, keep] * np.sqrt(m_vals[keep])[None, :]
            z_mat = sp_linalg.solve(kd, s_m, assume_a="pos")
            g_mat = 0.5 * (s_m.T @ z_mat + (s_m.T @ z_mat).T)
            mu_g, u_g = sp_linalg.eigh(g_mat)
            idx_desc = np.argsort(mu_g)[::-1][:n_req]
            mu_sel = np.maximum(mu_g[idx_desc], 1e-300)
            eigvals = 1.0 / mu_sel
            eigvecs = z_mat @ u_g[:, idx_desc]
        solver_name = "scipy_eigh"
    elif nz_mass_dofs.size < n_free and nz_mass_dofs.size <= 350:
        # Sparse semi-definite mass matrix (concentrated masses on large mesh)
        m_sub = m_ff[nz_mass_dofs, :][:, nz_mass_dofs].toarray()
        m_sub = 0.5 * (m_sub + m_sub.T)
        m_vals, v_m = sp_linalg.eigh(m_sub)
        max_m = float(np.max(m_vals)) if m_vals.size else 0.0
        keep = np.flatnonzero(m_vals > 1e-13 * max(max_m, 1e-30))
        if keep.size < n_req:
            raise ValueError(
                f"Mass matrix rank ({keep.size}) is smaller than requested n_modes={n_req}."
            )
        s_sub = v_m[:, keep] * np.sqrt(m_vals[keep])[None, :]
        s_full = np.zeros((n_free, keep.size), dtype=np.float64)
        s_full[nz_mass_dofs, :] = s_sub
        lu_k = sp_spla.splu(k_ff.tocsc())
        z_mat = lu_k.solve(s_full)
        g_mat = 0.5 * (s_full.T @ z_mat + (s_full.T @ z_mat).T)
        mu_g, u_g = sp_linalg.eigh(g_mat)
        idx_desc = np.argsort(mu_g)[::-1][:n_req]
        mu_sel = np.maximum(mu_g[idx_desc], 1e-300)
        eigvals = 1.0 / mu_sel
        eigvecs = z_mat @ u_g[:, idx_desc]
        solver_name = "scipy_schur_eigh"
    else:
        eigvals, eigvecs = sp_spla.eigsh(k_ff, k=n_req, M=m_ff, sigma=0.0, which="LM")
        order = np.argsort(eigvals)
        eigvals = eigvals[order]
        eigvecs = eigvecs[:, order]
        solver_name = "scipy_eigsh"

    eigvals = np.maximum(np.real(eigvals), 0.0)
    omega = np.sqrt(eigvals)
    freqs = omega / (2.0 * math.pi)
    periods = np.where(freqs > 1e-12, 1.0 / np.maximum(freqs, 1e-30), math.inf)

    modes_out = np.zeros((n_req, n_nodes, dim), dtype=np.float64)
    max_res = 0.0
    for k_i in range(n_req):
        phi = np.real(eigvecs[:, k_i])
        k_phi = k_ff @ phi
        m_phi = m_ff @ phi
        res = float(np.linalg.norm(k_phi - float(eigvals[k_i]) * m_phi)) / max(float(np.linalg.norm(k_phi)), 1e-30)
        max_res = max(max_res, res)
        full = np.zeros(n_dof, dtype=np.float64)
        full[free_dofs] = phi
        max_amp = float(np.max(np.abs(full)))
        if max_amp > 1e-15:
            full /= max_amp
        modes_out[k_i] = full.reshape((n_nodes, dim))

    if not math.isfinite(max_res) or max_res > 1e-6:
        raise ValueError(
            f"SciPy modal solver eigenresidual too large or non-finite: max_eigen_residual={max_res:.3e} (limit 1e-6)."
        )

    return {
        "backend": "scipy_python",
        "element_type": etype,
        "dim": dim,
        "solver": solver_name,
        "iterations": 1,
        "max_eigen_residual": max_res,
        "eigenvalues": eigvals,
        "omega_rad_s": omega,
        "freqs_hz": freqs,
        "periods_s": periods,
        "modes": modes_out,
    }


def fem_rect_mesh_quad4(L: Any, H: Any, nx: Any, ny: Any) -> dict[str, Any]:
    """Generate a structured 4-node bilinear quadrilateral (`QUAD4`) mesh on `[0, L] x [0, H]`."""
    l_m = _as_si(L, "m")
    h_m = _as_si(H, "m")
    nx_i = _strict_int(nx, "nx")
    ny_i = _strict_int(ny, "ny")
    if not math.isfinite(l_m) or not math.isfinite(h_m) or l_m <= 0.0 or h_m <= 0.0:
        raise ValueError("fem_rect_mesh_quad4 requires finite positive L and H.")
    if nx_i < 1 or ny_i < 1:
        raise ValueError("fem_rect_mesh_quad4 requires positive integer subdivisions nx, ny >= 1.")
    if nx_i * ny_i > 50_000:
        raise ValueError("fem_rect_mesh_quad4 grid too fine (nx * ny must be <= 50000).")

    xs = np.linspace(0.0, l_m, nx_i + 1)
    ys = np.linspace(0.0, h_m, ny_i + 1)
    nodes = [[float(xs[ix]), float(ys[iy])] for iy in range(ny_i + 1) for ix in range(nx_i + 1)]

    def _nid(ix: int, iy: int) -> int:
        return iy * (nx_i + 1) + ix

    elements = [
        [_nid(ix, iy), _nid(ix + 1, iy), _nid(ix + 1, iy + 1), _nid(ix, iy + 1)]
        for iy in range(ny_i)
        for ix in range(nx_i)
    ]
    return {
        "kind": "fem_rect_mesh_quad4",
        "L": l_m,
        "H": h_m,
        "nx": nx_i,
        "ny": ny_i,
        "nodes": nodes,
        "elements": elements,
    }


def fem_box_mesh_tet4(Lx: Any, Ly: Any, Lz: Any, nx: Any, ny: Any, nz: Any) -> dict[str, Any]:
    """Generate a conforming 6-tetrahedra-per-cell Kuhn `TET4` mesh on `[0, Lx] x [0, Ly] x [0, Lz]`."""
    lx_m = _as_si(Lx, "m")
    ly_m = _as_si(Ly, "m")
    lz_m = _as_si(Lz, "m")
    nx_i = _strict_int(nx, "nx")
    ny_i = _strict_int(ny, "ny")
    nz_i = _strict_int(nz, "nz")
    if (
        not math.isfinite(lx_m)
        or not math.isfinite(ly_m)
        or not math.isfinite(lz_m)
        or lx_m <= 0.0
        or ly_m <= 0.0
        or lz_m <= 0.0
    ):
        raise ValueError("fem_box_mesh_tet4 requires finite positive Lx, Ly, Lz.")
    if nx_i < 1 or ny_i < 1 or nz_i < 1:
        raise ValueError("fem_box_mesh_tet4 requires positive integer subdivisions nx, ny, nz >= 1.")
    if nx_i * ny_i * nz_i > 50_000:
        raise ValueError("fem_box_mesh_tet4 grid too fine (nx * ny * nz must be <= 50000).")

    xs = np.linspace(0.0, lx_m, nx_i + 1)
    ys = np.linspace(0.0, ly_m, ny_i + 1)
    zs = np.linspace(0.0, lz_m, nz_i + 1)
    nodes = [
        [float(xs[ix]), float(ys[iy]), float(zs[iz])]
        for iz in range(nz_i + 1)
        for iy in range(ny_i + 1)
        for ix in range(nx_i + 1)
    ]

    def _nid(ix: int, iy: int, iz: int) -> int:
        return (iz * (ny_i + 1) + iy) * (nx_i + 1) + ix

    elements: list[list[int]] = []
    for iz in range(nz_i):
        for iy in range(ny_i):
            for ix in range(nx_i):
                v000 = _nid(ix, iy, iz)
                v100 = _nid(ix + 1, iy, iz)
                v010 = _nid(ix, iy + 1, iz)
                v110 = _nid(ix + 1, iy + 1, iz)
                v001 = _nid(ix, iy, iz + 1)
                v101 = _nid(ix + 1, iy, iz + 1)
                v011 = _nid(ix, iy + 1, iz + 1)
                v111 = _nid(ix + 1, iy + 1, iz + 1)
                elements.extend(
                    [
                        [v000, v100, v110, v111],
                        [v000, v110, v010, v111],
                        [v000, v010, v011, v111],
                        [v000, v011, v001, v111],
                        [v000, v001, v101, v111],
                        [v000, v101, v100, v111],
                    ]
                )

    return {
        "kind": "fem_box_mesh_tet4",
        "Lx": lx_m,
        "Ly": ly_m,
        "Lz": lz_m,
        "nx": nx_i,
        "ny": ny_i,
        "nz": nz_i,
        "nodes": nodes,
        "elements": elements,
    }


def _face_node_indices_3d(coords: np.ndarray, face_name: str) -> list[int]:
    fn = face_name.strip().lower()
    xmin, xmax = float(np.min(coords[:, 0])), float(np.max(coords[:, 0]))
    ymin, ymax = float(np.min(coords[:, 1])), float(np.max(coords[:, 1]))
    zmin, zmax = float(np.min(coords[:, 2])), float(np.max(coords[:, 2]))
    tol_x = 1e-6 * max(1e-9, xmax - xmin)
    tol_y = 1e-6 * max(1e-9, ymax - ymin)
    tol_z = 1e-6 * max(1e-9, zmax - zmin)

    if fn in ("xmin", "left", "x0"):
        return [i for i in range(len(coords)) if abs(coords[i, 0] - xmin) <= tol_x]
    if fn in ("xmax", "right", "x1"):
        return [i for i in range(len(coords)) if abs(coords[i, 0] - xmax) <= tol_x]
    if fn in ("ymin", "bottom", "y0"):
        return [i for i in range(len(coords)) if abs(coords[i, 1] - ymin) <= tol_y]
    if fn in ("ymax", "top", "y1"):
        return [i for i in range(len(coords)) if abs(coords[i, 1] - ymax) <= tol_y]
    if fn in ("zmin", "back", "z0"):
        return [i for i in range(len(coords)) if abs(coords[i, 2] - zmin) <= tol_z]
    if fn in ("zmax", "front", "z1"):
        return [i for i in range(len(coords)) if abs(coords[i, 2] - zmax) <= tol_z]
    raise ValueError(
        f"Unknown 3D face name {face_name!r} (expected xmin/xmax/ymin/ymax/zmin/zmax or left/right/bottom/top/back/front)."
    )


def _consistent_3d_face_weights(coords: np.ndarray, elems: np.ndarray, face_nodes: list[int]) -> dict[int, float]:
    """Compute exact area-consistent nodal load weights for TET4 triangular faces lying on a boundary."""
    face_set = set(face_nodes)
    weights: dict[int, float] = {ni: 0.0 for ni in face_nodes}
    total_area = 0.0
    # 4 triangular faces of each tetrahedron
    tet_faces = ((0, 1, 2), (0, 1, 3), (0, 2, 3), (1, 2, 3))
    for row in elems:
        n0, n1, n2, n3 = int(row[0]), int(row[1]), int(row[2]), int(row[3])
        verts = (n0, n1, n2, n3)
        in_count = (n0 in face_set) + (n1 in face_set) + (n2 in face_set) + (n3 in face_set)
        if in_count < 3:
            continue
        for a, b, c in tet_faces:
            va, vb, vc = verts[a], verts[b], verts[c]
            if va in face_set and vb in face_set and vc in face_set:
                area = 0.5 * float(np.linalg.norm(np.cross(coords[vb] - coords[va], coords[vc] - coords[va])))
                if area > 0.0:
                    total_area += area
                    share = area / 3.0
                    weights[va] += share
                    weights[vb] += share
                    weights[vc] += share
    if total_area > 1e-24:
        return {ni: w / total_area for ni, w in weights.items() if w > 0.0}
    inv_n = 1.0 / max(len(face_nodes), 1)
    return {ni: inv_n for ni in face_nodes}


def _edge_node_indices_2d(coords: np.ndarray, edge_name: str) -> list[int]:
    en = edge_name.strip().lower()
    xmin, xmax = float(np.min(coords[:, 0])), float(np.max(coords[:, 0]))
    ymin, ymax = float(np.min(coords[:, 1])), float(np.max(coords[:, 1]))
    tol_x = 1e-6 * max(1e-9, xmax - xmin)
    tol_y = 1e-6 * max(1e-9, ymax - ymin)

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
    raise ValueError(f"Unknown 2D mesh edge name: {edge_name!r} (expected left/right/bottom/top).")


def _parse_supports_2d(coords: np.ndarray, supports: Any, origin: int) -> list[int]:
    n_nodes = len(coords)
    fixed_dofs: set[int] = set()
    for row in _extract_ragged_rows(supports):
        if not row:
            continue
        target = row[0]
        if isinstance(target, str):
            target_nodes = _edge_node_indices_2d(coords, target)
        else:
            ni = _strict_int(target, "Support node index") - origin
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
            fx = _strict_int(row[1], "Support flag fx") != 0
            fy = _strict_int(row[2], "Support flag fy") != 0
        for ni in target_nodes:
            if fx:
                fixed_dofs.add(2 * ni)
            if fy:
                fixed_dofs.add(2 * ni + 1)
    return sorted(fixed_dofs)


def _parse_loads_2d(coords: np.ndarray, loads: Any, origin: int) -> np.ndarray:
    n_nodes = len(coords)
    f_vec = np.zeros(2 * n_nodes, dtype=np.float64)
    for row in _extract_ragged_rows(loads):
        if len(row) < 3:
            continue
        target = row[0]
        fx_si = _as_si(row[1], "N")
        fy_si = _as_si(row[2], "N")
        if not (math.isfinite(fx_si) and math.isfinite(fy_si)):
            raise ValueError("2D nodal load values must be finite.")
        if isinstance(target, str):
            e_nodes = _edge_node_indices_2d(coords, target)
            if len(e_nodes) == 1:
                f_vec[2 * e_nodes[0]] += fx_si
                f_vec[2 * e_nodes[0] + 1] += fy_si
            elif len(e_nodes) >= 2:
                segs = [
                    math.hypot(
                        float(coords[e_nodes[k + 1], 0] - coords[e_nodes[k], 0]),
                        float(coords[e_nodes[k + 1], 1] - coords[e_nodes[k], 1]),
                    )
                    for k in range(len(e_nodes) - 1)
                ]
                tot_len = sum(segs)
                if tot_len <= 1e-12:
                    continue
                weights = np.zeros(len(e_nodes), dtype=np.float64)
                for k, sl in enumerate(segs):
                    weights[k] += 0.5 * sl / tot_len
                    weights[k + 1] += 0.5 * sl / tot_len
                for ni, w_n in zip(e_nodes, weights):
                    f_vec[2 * ni] += fx_si * float(w_n)
                    f_vec[2 * ni + 1] += fy_si * float(w_n)
        else:
            ni = _strict_int(target, "Load node index") - origin
            if not (0 <= ni < n_nodes):
                raise ValueError(f"Load node index {target} out of range (ORIGIN={origin}).")
            f_vec[2 * ni] += fx_si
            f_vec[2 * ni + 1] += fy_si
    return f_vec


def _parse_supports_3d(coords: np.ndarray, supports: Any, origin: int) -> list[int]:
    n_nodes = len(coords)
    fixed_dofs: set[int] = set()
    for row in _extract_ragged_rows(supports):
        if not row:
            continue
        target = row[0]
        if isinstance(target, str):
            target_nodes = _face_node_indices_3d(coords, target)
        else:
            ni = _strict_int(target, "3D support node index") - origin
            if not (0 <= ni < n_nodes):
                raise ValueError(f"3D support node index {target} out of range (ORIGIN={origin}).")
            target_nodes = [ni]
        fx, fy, fz = False, False, False
        if len(row) == 2 and isinstance(row[1], str):
            kind = row[1].strip().lower()
            if kind in ("fixed", "pin", "pinned", "xyz", "clamp", "clamped", "all"):
                fx, fy, fz = True, True, True
            elif kind in ("roller_x", "x"):
                fx = True
            elif kind in ("roller_y", "y"):
                fy = True
            elif kind in ("roller_z", "z"):
                fz = True
            elif kind == "xy":
                fx, fy = True, True
            elif kind == "yz":
                fy, fz = True, True
            elif kind == "xz":
                fx, fz = True, True
            else:
                raise ValueError(f"Unknown 3D support kind: {row[1]!r}")
        elif len(row) >= 4:
            fx = _strict_int(row[1], "Support flag fx") != 0
            fy = _strict_int(row[2], "Support flag fy") != 0
            fz = _strict_int(row[3], "Support flag fz") != 0
        else:
            raise ValueError("3D support row must be [node_or_face, preset] or [node_or_face, fx, fy, fz].")
        for ni in target_nodes:
            if fx:
                fixed_dofs.add(3 * ni)
            if fy:
                fixed_dofs.add(3 * ni + 1)
            if fz:
                fixed_dofs.add(3 * ni + 2)
    return sorted(fixed_dofs)


def _parse_loads_3d(coords: np.ndarray, elems: np.ndarray, loads: Any, origin: int) -> np.ndarray:
    n_nodes = len(coords)
    f_vec = np.zeros(3 * n_nodes, dtype=np.float64)
    for row in _extract_ragged_rows(loads):
        if len(row) < 4:
            continue
        target = row[0]
        fx_si = _as_si(row[1], "N")
        fy_si = _as_si(row[2], "N")
        fz_si = _as_si(row[3], "N")
        if not (math.isfinite(fx_si) and math.isfinite(fy_si) and math.isfinite(fz_si)):
            raise ValueError("3D load values must be finite.")
        if isinstance(target, str):
            f_nodes = _face_node_indices_3d(coords, target)
            weights = _consistent_3d_face_weights(coords, elems, f_nodes)
            for ni, w in weights.items():
                f_vec[3 * ni] += fx_si * w
                f_vec[3 * ni + 1] += fy_si * w
                f_vec[3 * ni + 2] += fz_si * w
        else:
            ni = _strict_int(target, "3D load node index") - origin
            if not (0 <= ni < n_nodes):
                raise ValueError(f"3D load node index {target} out of range (ORIGIN={origin}).")
            f_vec[3 * ni] += fx_si
            f_vec[3 * ni + 1] += fy_si
            f_vec[3 * ni + 2] += fz_si
    return f_vec


def _make_fem_rust_builtins(origin: int = 0) -> dict[str, Any]:
    ureg = get_ureg()

    def fem_plane_stress_quad4(
        nodes: Any,
        elements: Any,
        E: Any,
        nu: Any,
        thickness: Any,
        supports: Any,
        loads: Any,
        mode: str = "stress",
        backend: str = "auto",
        solver: str = "auto",
        tol: Any = 1e-10,
    ) -> dict[str, Any]:
        """Solve 2D plane-stress or plane-strain elasticity on 4-node bilinear QUAD4 elements."""
        coords = parse_coords_nd(nodes, 2, min_nodes=4)
        elems = parse_elements_int(elements, 4, len(coords), origin=origin)
        e_si = _as_si(E, "Pa")
        nu_v = _as_dimless(nu)
        t_si = _as_si(thickness, "m")
        tol_f = _as_dimless(tol)
        mode_norm = _parse_plane_mode(mode)

        fixed_dofs = _parse_supports_2d(coords, supports, origin)
        f_vec = _parse_loads_2d(coords, loads, origin)
        core = solve_quad4_core(
            coords, elems, e_si, nu_v, t_si, mode_norm, fixed_dofs, f_vec, backend=backend, solver=solver, tol=tol_f
        )
        return {
            "kind": "fem_plane_stress_quad4",
            "element_type": "QUAD4",
            "backend": core["backend"],
            "solver": core["solver"],
            "iterations": core["iterations"],
            "rel_residual": core["rel_residual"],
            "mode": mode_norm,
            "nodes": coords.tolist(),
            "elements": elems.tolist(),
            "ux": (core["ux"] * 1e3).tolist(),
            "uy": (core["uy"] * 1e3).tolist(),
            "u_max": core["u_max"] * 1e3,
            "eps_xx": core["elem_eps"][:, 0].tolist(),
            "eps_yy": core["elem_eps"][:, 1].tolist(),
            "gamma_xy": core["elem_eps"][:, 2].tolist(),
            "sigma_xx": (core["elem_sigma"][:, 0] * 1e-6).tolist(),
            "sigma_yy": (core["elem_sigma"][:, 1] * 1e-6).tolist(),
            "tau_xy": (core["elem_sigma"][:, 2] * 1e-6).tolist(),
            "von_mises": (core["elem_vm"] * 1e-6).tolist(),
            "nodal_sigma_xx": (core["nodal_sigma"][:, 0] * 1e-6).tolist(),
            "nodal_sigma_yy": (core["nodal_sigma"][:, 1] * 1e-6).tolist(),
            "nodal_tau_xy": (core["nodal_sigma"][:, 2] * 1e-6).tolist(),
            "nodal_von_mises": (core["nodal_vm"] * 1e-6).tolist(),
            "vm_max": core["vm_max"] * 1e-6,
            "units": {"nodes": "m", "disp": "mm", "stress": "MPa"},
        }

    def fem3d_solve(
        nodes: Any,
        elements: Any,
        E: Any,
        nu: Any,
        supports: Any,
        loads: Any,
        backend: str = "auto",
        solver: str = "auto",
        tol: Any = 1e-10,
    ) -> dict[str, Any]:
        """Solve 3D linear elasticity on 4-node tetrahedral (`TET4`) elements with Pint unit support.

        Parameters
        ----------
        nodes : `(N, 3)` node coordinates `[x, y, z]` (`m` or Pint length)
        elements : `(M, 4)` tetrahedron connectivity `[n0, n1, n2, n3]`
        E : Young's modulus (`Pa` or Pint stress, e.g. `210 * GPa`)
        nu : Poisson's ratio (`0 <= nu < 0.5`)
        supports : rows of `[node_or_face, "fixed"|"roller_x"|"roller_y"|"roller_z"|...]` or `[target, fx, fy, fz]`
        loads : rows of `[node_or_face, Fx, Fy, Fz]` (`N` or Pint force); face loads use area-consistent traction weights
        """
        coords = parse_coords_nd(nodes, 3, min_nodes=4)
        elems = parse_elements_int(elements, 4, len(coords), origin=origin)
        e_si = _as_si(E, "Pa")
        nu_v = _as_dimless(nu)
        tol_f = _as_dimless(tol)
        fixed_dofs = _parse_supports_3d(coords, supports, origin)
        f_vec = _parse_loads_3d(coords, elems, loads, origin)

        core = solve_tet4_core(
            coords, elems, e_si, nu_v, fixed_dofs, f_vec, backend=backend, solver=solver, tol=tol_f
        )
        return {
            "kind": "fem3d_solve",
            "element_type": "TET4",
            "backend": core["backend"],
            "solver": core["solver"],
            "iterations": core["iterations"],
            "rel_residual": core["rel_residual"],
            "n_nodes": len(coords),
            "n_elems": len(elems),
            "nodes": coords.tolist(),
            "elements": elems.tolist(),
            "ux": (core["ux"] * 1e3).tolist(),
            "uy": (core["uy"] * 1e3).tolist(),
            "uz": (core["uz"] * 1e3).tolist(),
            "u_max": core["u_max"] * 1e3,
            "eps_xx": core["elem_eps"][:, 0].tolist(),
            "eps_yy": core["elem_eps"][:, 1].tolist(),
            "eps_zz": core["elem_eps"][:, 2].tolist(),
            "gamma_xy": core["elem_eps"][:, 3].tolist(),
            "gamma_yz": core["elem_eps"][:, 4].tolist(),
            "gamma_zx": core["elem_eps"][:, 5].tolist(),
            "sigma_xx": (core["elem_sigma"][:, 0] * 1e-6).tolist(),
            "sigma_yy": (core["elem_sigma"][:, 1] * 1e-6).tolist(),
            "sigma_zz": (core["elem_sigma"][:, 2] * 1e-6).tolist(),
            "tau_xy": (core["elem_sigma"][:, 3] * 1e-6).tolist(),
            "tau_yz": (core["elem_sigma"][:, 4] * 1e-6).tolist(),
            "tau_zx": (core["elem_sigma"][:, 5] * 1e-6).tolist(),
            "von_mises": (core["elem_vm"] * 1e-6).tolist(),
            "nodal_von_mises": (core["nodal_vm"] * 1e-6).tolist(),
            "vm_max": core["vm_max"] * 1e-6,
            "units": {"nodes": "m", "disp": "mm", "stress": "MPa"},
        }

    def fem3d_max_disp(res: Any) -> pint.Quantity:
        """Return maximum resultant 3D nodal displacement from `fem3d_solve` as Pint Quantity (`mm`)."""
        if not isinstance(res, dict) or "u_max" not in res:
            raise TypeError("fem3d_max_disp expects a result returned by fem3d_solve(...).")
        return ureg.Quantity(float(res["u_max"]), "mm")

    def fem3d_max_vm(res: Any) -> pint.Quantity:
        """Return maximum 3D von Mises equivalent stress from `fem3d_solve` as Pint Quantity (`MPa`)."""
        if not isinstance(res, dict) or "vm_max" not in res:
            raise TypeError("fem3d_max_vm expects a result returned by fem3d_solve(...).")
        return ureg.Quantity(float(res["vm_max"]), "MPa")

    def fem_modal(
        nodes: Any,
        elements: Any,
        E: Any,
        nu: Any,
        rho: Any,
        supports: Any,
        n_modes: Any = 5,
        thickness: Any = None,
        mode: str = "stress",
        mass_type: str = "consistent",
        added_masses: Any = None,
        backend: str = "auto",
    ) -> dict[str, Any]:
        """Compute lowest natural frequencies and mode shapes (`K * phi = omega^2 * M * phi`)
        for 2D (`TRI3`, `QUAD4`) or 3D (`TET4`) continuum meshes with Pint physical-unit support.
        """
        # Detect spatial dimension from nodes shape
        if isinstance(nodes, pint.Quantity):
            n_cols = int(np.asarray(nodes.magnitude).shape[1])
        elif isinstance(nodes, np.ndarray) and nodes.ndim == 2:
            n_cols = int(nodes.shape[1])
        else:
            sample_rows = _extract_rows(nodes)
            n_cols = len(sample_rows[0]) if sample_rows else 0
        if n_cols not in (2, 3):
            raise ValueError(f"fem_modal expects 2D or 3D node coordinates, got {n_cols} columns.")

        # Detect element node count
        if isinstance(elements, np.ndarray) and elements.ndim == 2:
            e_cols = int(elements.shape[1])
        else:
            e_rows = _extract_rows(elements)
            e_cols = len(e_rows[0]) if e_rows else 0

        if n_cols == 2 and e_cols == 3:
            etype = "TRI3"
        elif n_cols == 2 and e_cols == 4:
            etype = "QUAD4"
        elif n_cols == 3 and e_cols == 4:
            etype = "TET4"
        else:
            raise ValueError(
                f"fem_modal supports 2D TRI3 (N,2)+(M,3), 2D QUAD4 (N,2)+(M,4), or 3D TET4 (N,3)+(M,4); "
                f"got nodes col={n_cols}, elements col={e_cols}."
            )

        coords = parse_coords_nd(nodes, n_cols, min_nodes=e_cols)
        elems = parse_elements_int(elements, e_cols, len(coords), origin=origin)
        e_si = _as_si(E, "Pa")
        nu_v = _as_dimless(nu)
        rho_si = _as_si(rho, "kg / m**3")
        t_si = _as_si(thickness, "m") if thickness is not None else 1.0
        n_modes_i = _strict_int(n_modes, "n_modes")
        if n_modes_i < 1 or n_modes_i > 64:
            raise ValueError(f"Requested n_modes={n_modes_i} must be in 1..=64.")
        mode_norm = _parse_plane_mode(mode)
        mass_mode = str(mass_type or "consistent").strip().lower()

        fixed_dofs = _parse_supports_3d(coords, supports, origin) if n_cols == 3 else _parse_supports_2d(coords, supports, origin)

        am_pairs: list[tuple[int, float]] = []
        if added_masses is not None:
            for am_row in _extract_rows(added_masses):
                if len(am_row) < 2:
                    raise ValueError("Each added_masses row must be [node_idx, mass].")
                nid = _strict_int(am_row[0], "Added mass node index") - origin
                mass_kg = _as_si(am_row[1], "kg")
                am_pairs.append((nid, mass_kg))

        core = solve_modal_core(
            etype,
            coords,
            elems,
            e_si,
            nu_v,
            rho_si,
            fixed_dofs,
            n_modes=n_modes_i,
            thickness_si=t_si,
            mode_norm=mode_norm,
            mass_mode=mass_mode,
            added_masses=am_pairs,
            backend=backend,
        )
        freqs_list = [float(v) for v in core["freqs_hz"]]
        return {
            "kind": "fem_modal",
            "element_type": etype,
            "dim": n_cols,
            "backend": core["backend"],
            "solver": core["solver"],
            "mass_type": mass_mode,
            "n_nodes": len(coords),
            "n_elems": len(elems),
            "n_modes": len(freqs_list),
            "eigenvalues": [float(v) for v in core["eigenvalues"]],
            "omega_rad_s": [float(v) for v in core["omega_rad_s"]],
            "freqs_hz": freqs_list,
            "periods_s": [float(v) for v in core["periods_s"]],
            "modes": core["modes"].tolist(),
            "first_freq_hz": freqs_list[0] if freqs_list else 0.0,
            "max_eigen_residual": core["max_eigen_residual"],
            "iterations": core["iterations"],
            "units": {"freq": "Hz", "omega": "rad/s", "period": "s"},
        }

    return {
        "fem_rect_mesh_quad4": fem_rect_mesh_quad4,
        "fem_plane_stress_quad4": fem_plane_stress_quad4,
        "fem_box_mesh_tet4": fem_box_mesh_tet4,
        "fem3d_solve": fem3d_solve,
        "fem3d_max_disp": fem3d_max_disp,
        "fem3d_max_vm": fem3d_max_vm,
        "fem_modal": fem_modal,
        "fem_backend_info": get_fem_backend_info,
    }


def make_fem_rust_builtins(origin: int = 0) -> dict[str, Any]:
    """Return Rust-accelerated 2D QUAD4, 3D TET4, and continuum modal FEM built-ins."""
    return _make_fem_rust_builtins(origin=origin)
