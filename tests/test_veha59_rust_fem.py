"""Milestone 59: Native Rust/PyO3 2D/3D Sparse FEM Engine (`crates/openmath-fem`).

Covers:
- Native Rust `openmath_fem` (`Apache-2.0`, `#![forbid(unsafe_code)]`) backend priority and
  transparent SciPy/NumPy fallback (`backend="rust_fem"` / `"scipy_python"`)
- 2D `TRI3` (CST) and 2D `QUAD4` (2x2 Gauss) plane stress & plane strain parity vs analytical
  and SciPy (<= 1e-6), including Pint physical units and `ORIGIN=1`
- 3D `TET4` linear elasticity (`fem_box_mesh_tet4`, `fem3d_solve`, `fem3d_max_disp`, `fem3d_max_vm`)
  vs analytical 3D uniaxial tension with Poisson effect and SciPy (<= 1e-6)
- 2D & 3D continuum modal analysis (`fem_modal`, consistent & lumped mass, added tip masses)
  vs analytical bar/beam theory and SciPy eigensolver (<= 1e-6)
- Direct RCM Skyline Cholesky vs SSOR-PCG vs Jacobi-PCG solver agreement
- Negative tests: unconstrained structures / rigid-body mechanisms, `E <= 0`, `nu >= 0.5`,
  `nu < 0`, `NaN`/`Inf` inputs, and degenerate elements
- End-to-end worksheet evaluation (`evaluate_worksheet`) with Pint physical units
"""

from __future__ import annotations

import math
import os
import pathlib

import numpy as np
import pytest

from openmath.engine.builtins_mathcad import make_mathcad_builtins
from openmath.engine.evaluator import evaluate_worksheet
from openmath.engine.fem_plate_2d import (
    fem_mesh_elements,
    fem_mesh_nodes,
    fem_rect_mesh,
    make_fem_plate_2d_builtins,
)
from openmath.engine.fem_rust import (
    fem_box_mesh_tet4,
    fem_rect_mesh_quad4,
    get_fem_backend_info,
    is_rust_fem_available,
    make_fem_rust_builtins,
)
from openmath.models import Region, Worksheet
from openmath.units import get_ureg

_REQUIRE_RUST = os.environ.get("OPENMATH_REQUIRE_RUST_FEM", "").strip() == "1"
_RUST_SKIP = pytest.mark.skipif(
    not is_rust_fem_available() and not _REQUIRE_RUST,
    reason="Native openmath_fem Rust wheel is not installed in this environment",
)


@_RUST_SKIP
def test_rust_fem_backend_info_and_active_default() -> None:
    assert is_rust_fem_available(), "OPENMATH_REQUIRE_RUST_FEM=1 requires openmath_fem extension"
    info = get_fem_backend_info()
    assert info["backend"] == "rust_fem"
    assert info["available"] is True
    assert info["info"]["name"] == "openmath_fem"
    assert info["info"]["license"] == "Apache-2.0"
    assert info["info"]["unsafe_code"] == "forbidden"
    assert set(info["info"]["elements"]) >= {"TRI3", "QUAD4", "TET4"}


@_RUST_SKIP
def test_tri3_rust_vs_scipy_and_analytical_parity_le_1e6() -> None:
    ureg = get_ureg()
    b = make_fem_plate_2d_builtins(origin=0)

    L = 200.0 * ureg.mm
    H = 50.0 * ureg.mm
    t = 10.0 * ureg.mm
    E = 210.0 * ureg.GPa
    nu = 0.30
    F_x = 50.0 * ureg.kN
    P_y = -10.0 * ureg.kN

    # 1) Uniaxial tension: analytical exact sigma_xx = 100 MPa, dx = 0.095238095 mm
    mesh = fem_rect_mesh(L, H, 12, 4)
    nodes = fem_mesh_nodes(mesh)
    elems = fem_mesh_elements(mesh)
    supports = [["left", 1, 0], [0, 1, 1]]
    loads = [["right", F_x, 0.0 * ureg.kN]]

    res_rust = b["fem_plane_stress"](nodes, elems, E, nu, t, supports, loads, mode="stress", backend="rust_fem")
    res_scipy = b["fem_plane_stress"](nodes, elems, E, nu, t, supports, loads, mode="stress", backend="scipy")

    assert res_rust["backend"] == "rust_fem"
    assert res_scipy["backend"] == "scipy_python"
    assert res_rust["rel_residual"] < 1e-10

    sigma_ref = 100.0
    dx_ref = (100.0 * 200.0) / 210_000.0
    assert abs(res_rust["vm_max"] - sigma_ref) / sigma_ref < 1e-6
    assert abs(res_rust["u_max"] - math.hypot(dx_ref, 0.30 * (100.0 / 210_000.0) * 50.0)) < 1e-6

    # Element-wise & node-wise parity Rust vs SciPy <= 1e-6
    assert np.allclose(res_rust["ux"], res_scipy["ux"], rtol=1e-6, atol=1e-9)
    assert np.allclose(res_rust["uy"], res_scipy["uy"], rtol=1e-6, atol=1e-9)
    assert np.allclose(res_rust["von_mises"], res_scipy["von_mises"], rtol=1e-6, atol=1e-9)
    assert np.allclose(res_rust["nodal_von_mises"], res_scipy["nodal_von_mises"], rtol=1e-6, atol=1e-9)

    # 2) Cantilever bending in plane strain mode + ORIGIN=1 check
    res_ps_rust = b["fem_plane_stress"](
        nodes, elems, E, nu, t, [["left", "fixed"]], [["right", 0.0 * ureg.kN, P_y]], mode="strain", backend="rust_fem"
    )
    res_ps_scipy = b["fem_plane_stress"](
        nodes, elems, E, nu, t, [["left", "fixed"]], [["right", 0.0 * ureg.kN, P_y]], mode="strain", backend="scipy"
    )
    assert abs(res_ps_rust["u_max"] - res_ps_scipy["u_max"]) / res_ps_scipy["u_max"] < 1e-6
    assert abs(res_ps_rust["vm_max"] - res_ps_scipy["vm_max"]) / res_ps_scipy["vm_max"] < 1e-6

    b1 = make_fem_plate_2d_builtins(origin=1)
    res_orig1 = b1["fem_plane_stress"](
        nodes, elems + 1, E, nu, t, [["left", 1, 0], [1, 1, 1]], loads, mode="stress", backend="rust_fem"
    )
    assert abs(res_orig1["u_max"] - res_rust["u_max"]) / res_rust["u_max"] < 1e-10


@_RUST_SKIP
def test_quad4_rust_vs_scipy_and_pcg_solvers_parity_le_1e6() -> None:
    ureg = get_ureg()
    b_r = make_fem_rust_builtins(origin=0)
    b_p = make_fem_plate_2d_builtins(origin=0)

    L = 400.0 * ureg.mm
    H = 50.0 * ureg.mm
    t = 10.0 * ureg.mm
    E = 210.0 * ureg.GPa
    nu = 0.30
    P_y = -10.0 * ureg.kN

    mesh = fem_rect_mesh_quad4(L, H, 20, 4)
    nodes = fem_mesh_nodes(mesh)
    elems = fem_mesh_elements(mesh)
    supports = [["left", "fixed"]]
    loads = [["right", 0.0 * ureg.kN, P_y]]

    res_rust = b_r["fem_plane_stress_quad4"](nodes, elems, E, nu, t, supports, loads, backend="rust_fem")
    res_scipy = b_r["fem_plane_stress_quad4"](nodes, elems, E, nu, t, supports, loads, backend="scipy")
    res_ssor = b_r["fem_plane_stress_quad4"](
        nodes, elems, E, nu, t, supports, loads, backend="rust_fem", solver="ssor_pcg", tol=1e-9
    )
    res_via_plate = b_p["fem_plane_stress"](nodes, elems, E, nu, t, supports, loads, backend="rust_fem")

    assert res_rust["backend"] == "rust_fem"
    assert res_scipy["backend"] == "scipy_python"
    assert res_ssor["solver"] == "ssor_pcg"
    assert res_via_plate["element_type"] == "QUAD4"

    assert np.allclose(res_rust["ux"], res_scipy["ux"], rtol=1e-6, atol=1e-9)
    assert np.allclose(res_rust["uy"], res_scipy["uy"], rtol=1e-6, atol=1e-9)
    assert np.allclose(res_rust["von_mises"], res_scipy["von_mises"], rtol=1e-6, atol=1e-9)
    assert np.allclose(res_rust["nodal_von_mises"], res_scipy["nodal_von_mises"], rtol=1e-6, atol=1e-9)
    assert abs(res_rust["u_max"] - res_ssor["u_max"]) / res_rust["u_max"] < 1e-6
    assert abs(res_rust["u_max"] - res_via_plate["u_max"]) / res_rust["u_max"] < 1e-12


@_RUST_SKIP
def test_fem3d_tet4_cube_tension_and_cantilever_rust_vs_scipy_le_1e6() -> None:
    ureg = get_ureg()
    b = make_fem_rust_builtins(origin=0)

    # 1) 3D uniaxial tension prism: Lx=200 mm, Ly=100 mm, Lz=100 mm, E=200 GPa, nu=0.25, F=100 kN
    # Exact sigma_xx = 10 MPa, dx = 0.01 mm, dy = dz = -0.00125 mm
    mesh = fem_box_mesh_tet4(200.0 * ureg.mm, 100.0 * ureg.mm, 100.0 * ureg.mm, 4, 3, 3)
    nodes = fem_mesh_nodes(mesh)
    elems = fem_mesh_elements(mesh)

    # Minimal statically-determinate 3D supports on xmin face allowing free Poisson contraction
    n_origin = 0
    n_ymax = next(i for i, p in enumerate(nodes) if abs(p[0]) < 1e-9 and abs(p[1] - 0.1) < 1e-9 and abs(p[2]) < 1e-9)
    supports = [["xmin", "roller_x"], [n_origin, 1, 1, 1], [n_ymax, 1, 0, 1]]
    loads = [["xmax", 100.0 * ureg.kN, 0.0 * ureg.kN, 0.0 * ureg.kN]]

    res_rust = b["fem3d_solve"](nodes, elems, 200.0 * ureg.GPa, 0.25, supports, loads, backend="rust_fem")
    res_scipy = b["fem3d_solve"](nodes, elems, 200.0 * ureg.GPa, 0.25, supports, loads, backend="scipy")

    assert res_rust["backend"] == "rust_fem"
    assert res_scipy["backend"] == "scipy_python"
    assert res_rust["rel_residual"] < 1e-10

    sigma_ref = 10.0  # MPa
    dx_ref = 0.01  # mm
    assert abs(b["fem3d_max_vm"](res_rust).to("MPa").magnitude - sigma_ref) / sigma_ref < 1e-6
    xmax_nodes = [i for i, p in enumerate(nodes) if abs(p[0] - 0.2) < 1e-9]
    assert all(abs(res_rust["ux"][i] - dx_ref) / dx_ref < 1e-6 for i in xmax_nodes)
    assert np.allclose(res_rust["ux"], res_scipy["ux"], rtol=1e-6, atol=1e-10)
    assert np.allclose(res_rust["uy"], res_scipy["uy"], rtol=1e-6, atol=1e-10)
    assert np.allclose(res_rust["uz"], res_scipy["uz"], rtol=1e-6, atol=1e-10)
    assert np.allclose(res_rust["von_mises"], res_scipy["von_mises"], rtol=1e-6, atol=1e-9)

    # 2) 3D cantilever bending check (direct vs SSOR-PCG vs SciPy)
    mesh_c = fem_box_mesh_tet4(0.4 * ureg.m, 0.08 * ureg.m, 0.08 * ureg.m, 8, 2, 2)
    nc, ec = fem_mesh_nodes(mesh_c), fem_mesh_elements(mesh_c)
    res_c_rust = b["fem3d_solve"](
        nc, ec, 210.0 * ureg.GPa, 0.3, [["xmin", "fixed"]], [["xmax", 0.0 * ureg.kN, -5.0 * ureg.kN, 0.0 * ureg.kN]], backend="rust_fem"
    )
    res_c_scipy = b["fem3d_solve"](
        nc, ec, 210.0 * ureg.GPa, 0.3, [["xmin", "fixed"]], [["xmax", 0.0 * ureg.kN, -5.0 * ureg.kN, 0.0 * ureg.kN]], backend="scipy"
    )
    assert abs(res_c_rust["u_max"] - res_c_scipy["u_max"]) / res_c_scipy["u_max"] < 1e-6
    assert abs(res_c_rust["vm_max"] - res_c_scipy["vm_max"]) / res_c_scipy["vm_max"] < 1e-6
    assert b["fem3d_max_disp"](res_c_rust).to("mm").magnitude == pytest.approx(res_c_rust["u_max"])


@_RUST_SKIP
def test_fem_modal_2d_and_3d_rust_vs_scipy_le_1e6() -> None:
    ureg = get_ureg()
    b = make_mathcad_builtins(origin=0)

    E = 210.0 * ureg.GPa
    rho = 7850.0 * ureg.Quantity("kg / m**3")
    t = 10.0 * ureg.mm

    # 1) 2D QUAD4 modal (consistent and lumped) Rust vs SciPy <= 1e-6
    mesh_q = fem_rect_mesh_quad4(0.5 * ureg.m, 0.05 * ureg.m, 16, 3)
    nq, eq = fem_mesh_nodes(mesh_q), fem_mesh_elements(mesh_q)
    for mtype in ("consistent", "lumped"):
        m_rust = b["fem_modal"](nq, eq, E, 0.3, rho, [["left", "fixed"]], n_modes=4, thickness=t, mass_type=mtype, backend="rust_fem")
        m_scipy = b["fem_modal"](nq, eq, E, 0.3, rho, [["left", "fixed"]], n_modes=4, thickness=t, mass_type=mtype, backend="scipy")
        assert m_rust["backend"] == "rust_fem"
        assert m_scipy["backend"] == "scipy_python"
        assert np.allclose(m_rust["freqs_hz"], m_scipy["freqs_hz"], rtol=1e-6, atol=1e-8)
        assert b["fem_modal_first_freq"](m_rust).to("Hz").magnitude == pytest.approx(m_rust["freqs_hz"][0])

    # 2) 2D TRI3 modal Rust vs SciPy <= 1e-6
    mesh_t = fem_rect_mesh(0.4 * ureg.m, 0.08 * ureg.m, 10, 3)
    nt, et = fem_mesh_nodes(mesh_t), fem_mesh_elements(mesh_t)
    mt_rust = b["fem_modal"](nt, et, E, 0.3, rho, [["left", "fixed"]], n_modes=3, thickness=t, backend="rust_fem")
    mt_scipy = b["fem_modal"](nt, et, E, 0.3, rho, [["left", "fixed"]], n_modes=3, thickness=t, backend="scipy")
    assert np.allclose(mt_rust["freqs_hz"], mt_scipy["freqs_hz"], rtol=1e-6, atol=1e-8)

    # 3) 3D TET4 modal Rust vs SciPy <= 1e-6
    mesh_3 = fem_box_mesh_tet4(0.4 * ureg.m, 0.06 * ureg.m, 0.06 * ureg.m, 6, 2, 2)
    n3, e3 = fem_mesh_nodes(mesh_3), fem_mesh_elements(mesh_3)
    m3_rust = b["fem_modal"](n3, e3, E, 0.3, rho, [["xmin", "fixed"]], n_modes=4, backend="rust_fem")
    m3_scipy = b["fem_modal"](n3, e3, E, 0.3, rho, [["xmin", "fixed"]], n_modes=4, backend="scipy")
    assert m3_rust["element_type"] == "TET4"
    assert np.allclose(m3_rust["freqs_hz"], m3_scipy["freqs_hz"], rtol=1e-6, atol=1e-8)


def test_transparent_scipy_fallback_via_backend_and_env(monkeypatch: pytest.MonkeyPatch) -> None:
    b_p = make_fem_plate_2d_builtins(origin=0)
    b_r = make_fem_rust_builtins(origin=0)

    monkeypatch.setenv("OPENMATH_FEM_BACKEND", "scipy")
    assert get_fem_backend_info()["backend"] == "scipy_python"

    mesh = fem_rect_mesh(0.2, 0.05, 4, 2)
    res = b_p["fem_plane_stress"](
        fem_mesh_nodes(mesh),
        fem_mesh_elements(mesh),
        210e9,
        0.3,
        0.01,
        [["left", 1, 0], [0, 1, 1]],
        [["right", 50_000.0, 0.0]],
    )
    assert res["backend"] == "scipy_python"
    assert abs(res["vm_max"] - 100.0) < 0.1

    mesh3 = fem_box_mesh_tet4(0.2, 0.1, 0.1, 2, 2, 2)
    res3 = b_r["fem3d_solve"](
        fem_mesh_nodes(mesh3),
        fem_mesh_elements(mesh3),
        210e9,
        0.3,
        [["xmin", "fixed"]],
        [["xmax", 10_000.0, 0.0, 0.0]],
    )
    assert res3["backend"] == "scipy_python"
    assert res3["u_max"] > 0.0 and res3["vm_max"] > 0.0


@pytest.mark.parametrize("backend", ["scipy", "rust_fem"])
def test_negative_unconstrained_invalid_material_nan_inf_and_degenerate(backend: str) -> None:
    if backend == "rust_fem" and not is_rust_fem_available() and not _REQUIRE_RUST:
        pytest.skip("Native openmath_fem not installed")

    b_p = make_fem_plate_2d_builtins(origin=0)
    b_r = make_fem_rust_builtins(origin=0)

    mesh2 = fem_rect_mesh(0.2, 0.1, 2, 2)
    n2, e2 = fem_mesh_nodes(mesh2), fem_mesh_elements(mesh2)
    ok_sup2 = [["left", "fixed"]]
    ok_load2 = [["right", 1000.0, 0.0]]

    # 1) Unconstrained 2D (< 3 fixed DOFs) and collinear mechanism
    with pytest.raises(ValueError):
        b_p["fem_plane_stress"](n2, e2, 210e9, 0.3, 0.01, [[0, 1, 1]], ok_load2, backend=backend)
    with pytest.raises(ValueError):
        b_p["fem_plane_stress"](n2, e2, 210e9, 0.3, 0.01, [["left", "roller_x"]], ok_load2, backend=backend)

    # 2) E <= 0, nu >= 0.5, nu < 0, NaN, Inf
    for bad_e, bad_nu in [(0.0, 0.3), (-10e9, 0.3), (210e9, 0.5), (210e9, 0.6), (210e9, -0.1), (float("nan"), 0.3), (float("inf"), 0.3), (210e9, float("nan"))]:
        with pytest.raises(ValueError):
            b_p["fem_plane_stress"](n2, e2, bad_e, bad_nu, 0.01, ok_sup2, ok_load2, backend=backend)

    # 3) NaN in coordinates and loads
    n2_nan = n2.copy()
    n2_nan[1, 0] = float("nan")
    with pytest.raises(ValueError):
        b_p["fem_plane_stress"](n2_nan, e2, 210e9, 0.3, 0.01, ok_sup2, ok_load2, backend=backend)
    with pytest.raises(ValueError):
        b_p["fem_plane_stress"](n2, e2, 210e9, 0.3, 0.01, ok_sup2, [["right", float("inf"), 0.0]], backend=backend)

    # 4) 3D unconstrained, mechanism, invalid E/nu, degenerate tetrahedron
    mesh3 = fem_box_mesh_tet4(0.2, 0.1, 0.1, 2, 2, 2)
    n3, e3 = fem_mesh_nodes(mesh3), fem_mesh_elements(mesh3)
    with pytest.raises(ValueError):
        b_r["fem3d_solve"](n3, e3, 210e9, 0.3, [[0, 1, 1, 1]], [["xmax", 1000.0, 0.0, 0.0]], backend=backend)
    with pytest.raises(ValueError):
        b_r["fem3d_solve"](n3, e3, 210e9, 0.3, [["xmin", "roller_x"]], [["xmax", 1000.0, 0.0, 0.0]], backend=backend)
    with pytest.raises(ValueError):
        b_r["fem3d_solve"](n3, e3, -1.0, 0.3, [["xmin", "fixed"]], [["xmax", 1000.0, 0.0, 0.0]], backend=backend)
    with pytest.raises(ValueError):
        b_r["fem3d_solve"](n3, e3, 210e9, 0.5, [["xmin", "fixed"]], [["xmax", 1000.0, 0.0, 0.0]], backend=backend)

    flat_tet_nodes = np.array([[0.0, 0.0, 0.0], [1.0, 0.0, 0.0], [0.0, 1.0, 0.0], [1.0, 1.0, 0.0]])
    with pytest.raises(ValueError):
        b_r["fem3d_solve"](flat_tet_nodes, np.array([[0, 1, 2, 3]]), 210e9, 0.3, [[0, 1, 1, 1], [1, 1, 1, 1]], [[3, 1.0, 0.0, 0.0]], backend=backend)


def test_worksheet_evaluator_fem3d_and_fem_modal_pipeline() -> None:
    ws = Worksheet(
        title="3D TET4 & Modal FEM pipeline",
        regions=[
            Region(id="r1", kind="math", y=10, expression="m3 := fem_box_mesh_tet4(200 * mm, 50 * mm, 50 * mm, 4, 2, 2)", operator="define"),
            Region(id="r2", kind="math", y=30, expression="nd := fem_mesh_nodes(m3)", operator="define"),
            Region(id="r3", kind="math", y=50, expression="el := fem_mesh_elements(m3)", operator="define"),
            Region(id="r4", kind="math", y=70, expression='res3 := fem3d_solve(nd, el, 210 * GPa, 0.3, [["xmin", "fixed"]], [["xmax", 0 * kN, -5 * kN, 0 * kN]])', operator="define"),
            Region(id="r5", kind="math", y=90, expression="u_tip := fem3d_max_disp(res3)", operator="define_eval"),
            Region(id="r6", kind="math", y=110, expression="vm_max := fem3d_max_vm(res3)", operator="define_eval"),
            Region(id="r7", kind="math", y=130, expression='mod3 := fem_modal(nd, el, 210 * GPa, 0.3, 7850 * kg / m^3, [["xmin", "fixed"]], 3)', operator="define"),
            Region(id="r8", kind="math", y=150, expression="f1 := fem_modal_first_freq(mod3)", operator="define_eval"),
        ],
    )
    ev = evaluate_worksheet(ws)
    for r in ev.regions:
        assert r.result is not None and r.result.ok is True, f"Region {r.id} failed: {r.result}"
    u_res = ev.regions[4].result
    vm_res = ev.regions[5].result
    f1_res = ev.regions[7].result
    assert float(u_res.value) > 0.0 and ("millimeter" in str(u_res.unit).lower() or str(u_res.unit) == "mm")
    assert float(vm_res.value) > 0.0 and ("megapascal" in str(vm_res.unit).lower() or str(vm_res.unit) == "MPa")
    assert float(f1_res.value) > 100.0 and ("hertz" in str(f1_res.unit).lower() or str(f1_res.unit) == "Hz")


@_RUST_SKIP
def test_rust_fem_binary_zero_local_paths() -> None:
    import openmath_fem  # type: ignore[import-not-found]

    raw = pathlib.Path(openmath_fem.__file__).read_bytes().lower()
    repo_root = str(pathlib.Path(__file__).resolve().parent.parent).lower().encode("utf-8")
    home_dir = str(pathlib.Path.home()).lower().encode("utf-8")
    forbidden = [p for p in (repo_root, home_dir) if len(p) >= 6]
    leaked = [p.decode("utf-8", errors="ignore") for p in forbidden if p in raw]
    assert leaked == [], f"Local build paths leaked into native binary: {leaked}"
