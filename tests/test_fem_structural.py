"""Verification tests for 2D Truss & 1D Euler-Bernoulli Beam FEM solver (`fem_structural.py`)."""

from __future__ import annotations

import json
import math
import pathlib

import numpy as np
import pytest

from openmath.engine.evaluator import evaluate_worksheet
from openmath.engine.fem_structural import make_fem_builtins
from openmath.linter import lint_worksheet
from openmath.models import Worksheet
from openmath.units import get_ureg

REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent


def test_fem_truss_2d_three_bar_triangle_matches_statics_with_pint():
    """Equilateral-height symmetric 3-bar triangular truss: L=4m, h=2m, vertical load P=-100 kN at apex.

    Exact statics:
    - Reactions: R_0y = R_1y = +50 kN, R_0x = 0
    - Inclined bars (45 deg): N = -50 * sqrt(2) = -70.7107 kN (compression)
    - Bottom tie bar: N = +50 kN (tension)
    """
    ureg = get_ureg()
    fem = make_fem_builtins(origin=0)
    E = ureg.Quantity(210.0, "GPa")
    A = ureg.Quantity(10.0, "cm**2")
    nodes = ureg.Quantity(np.array([[0.0, 0.0], [4.0, 0.0], [2.0, 2.0]]), "m")
    elements = [
        [0, 1, E, A],
        [0, 2, E, A],
        [1, 2, E, A],
    ]
    supports = [[0, "pin"], [1, "roller_y"]]
    loads = [[2, ureg.Quantity(0.0, "kN"), ureg.Quantity(-100.0, "kN")]]

    res = fem["fem_truss_2d"](nodes, elements, supports, loads)
    forces_kn = fem["fem_truss_forces"](res).to("kN").magnitude
    stresses_mpa = fem["fem_truss_stresses"](res).to("MPa").magnitude
    reactions_kn = fem["fem_truss_reactions"](res).to("kN").magnitude
    max_disp_mm = float(fem["fem_truss_max_disp"](res).to("mm").magnitude)

    assert math.isclose(float(forces_kn[0]), 50.0, rel_tol=1e-6)
    assert math.isclose(float(forces_kn[1]), -50.0 * math.sqrt(2.0), rel_tol=1e-6)
    assert math.isclose(float(forces_kn[2]), -50.0 * math.sqrt(2.0), rel_tol=1e-6)
    # sigma = 50 kN / 10 cm^2 = 50 MPa
    assert math.isclose(float(stresses_mpa[0]), 50.0, rel_tol=1e-6)
    assert math.isclose(float(reactions_kn[0, 1]), 50.0, rel_tol=1e-6)
    assert math.isclose(float(reactions_kn[1, 1]), 50.0, rel_tol=1e-6)
    # Analytical displacements by Castigliano (node 0 pinned, node 1 roller -> bottom bar elongates +delta_x):
    EA = 210e9 * 10e-4
    disp_mm = fem["fem_truss_disp"](res).to("mm").magnitude
    u_x_apex_mm = (50e3 * 4.0 / (2.0 * EA)) * 1000.0
    u_y_apex_mm = (100e3 / EA) * (0.25 * 4.0 + 0.5 * 2.0 * math.sqrt(2.0) * 2.0) * 1000.0
    assert math.isclose(float(disp_mm[2, 0]), u_x_apex_mm, rel_tol=1e-6)
    assert math.isclose(float(disp_mm[2, 1]), -u_y_apex_mm, rel_tol=1e-6)
    assert math.isclose(max_disp_mm, math.hypot(u_x_apex_mm, u_y_apex_mm), rel_tol=1e-6)


def test_fem_truss_2d_detects_unstable_mechanism():
    fem = make_fem_builtins(origin=0)
    nodes = [[0.0, 0.0], [2.0, 0.0], [2.0, 2.0], [0.0, 2.0]]
    # Unbraced 4-bar square -> unstable mechanism!
    elements = [[0, 1, 2e11, 1e-3], [1, 2, 2e11, 1e-3], [2, 3, 2e11, 1e-3], [3, 0, 2e11, 1e-3]]
    supports = [[0, 1, 1], [1, 0, 1]]
    loads = [[2, 1000.0, 0.0]]
    with pytest.raises(ValueError, match="(?i)mechanism|singular"):
        fem["fem_truss_2d"](nodes, elements, supports, loads)


def test_fem_beam_1d_matches_exact_analytical_deflection_and_moment():
    ureg = get_ureg()
    fem = make_fem_builtins(origin=0)
    L = ureg.Quantity(6.0, "m")
    E = ureg.Quantity(210.0, "GPa")
    I = ureg.Quantity(4000.0, "cm**4")
    EI_si = float((E * I).to("N * m**2").magnitude)
    L_si = 6.0

    # 1) Simply supported beam with UDL q = 15 kN/m:
    # Exact w_max = 5 * q * L^4 / (384 * EI), M_max = q * L^2 / 8
    q = ureg.Quantity(15.0, "kN / m")
    tbl_udl = fem["fem_beam_1d"](L, E, I, [[0.0, "pin"], [L, "roller"]], [["udl", 0.0, L, q]], 24)
    w_udl = float(fem["fem_beam_max_deflection"](tbl_udl).to("m").magnitude)
    M_udl = float(fem["fem_beam_max_moment"](tbl_udl).to("N * m").magnitude)
    assert math.isclose(w_udl, 5.0 * 15e3 * (L_si ** 4) / (384.0 * EI_si), rel_tol=1e-4)
    assert math.isclose(M_udl, 15e3 * (L_si ** 2) / 8.0, rel_tol=1e-4)

    # 2) Simply supported beam with midspan point load P = 40 kN:
    # Exact w_max = P * L^3 / (48 * EI), M_max = P * L / 4
    P = ureg.Quantity(40.0, "kN")
    tbl_pt = fem["fem_beam_1d"](L, E, I, [[0.0, 1, 0], [L, 1, 0]], [["point", ureg.Quantity(3.0, "m"), P]], 20)
    w_pt = float(fem["fem_beam_max_deflection"](tbl_pt).to("m").magnitude)
    M_pt = float(fem["fem_beam_max_moment"](tbl_pt).to("N * m").magnitude)
    assert math.isclose(w_pt, 40e3 * (L_si ** 3) / (48.0 * EI_si), rel_tol=1e-4)
    assert math.isclose(M_pt, 40e3 * L_si / 4.0, rel_tol=1e-4)

    # 3) Cantilever fixed at x=0 with tip load P = 10 kN:
    # Exact w_max = P * L^3 / (3 * EI), M_max = P * L
    P_cant = ureg.Quantity(10.0, "kN")
    tbl_c = fem["fem_beam_1d"](L, E, I, [[0.0, "fixed"]], [["point", L, P_cant]], 20)
    w_c = float(fem["fem_beam_max_deflection"](tbl_c).to("m").magnitude)
    M_c = float(fem["fem_beam_max_moment"](tbl_c).to("N * m").magnitude)
    assert math.isclose(w_c, 10e3 * (L_si ** 3) / (3.0 * EI_si), rel_tol=1e-4)
    assert math.isclose(M_c, 10e3 * L_si, rel_tol=1e-4)


def test_fem_truss_2d_bridge_example_evaluates_and_lints_cleanly():
    ex_path = REPO_ROOT / "examples" / "fem_truss_2d_bridge.omath.json"
    assert ex_path.exists()
    ws = Worksheet.model_validate(json.loads(ex_path.read_text(encoding="utf-8")))
    ev = evaluate_worksheet(ws)
    by_id = {r.id: r for r in ev.regions}

    for reg in ev.regions:
        if reg.kind in ("math", "plot"):
            assert reg.result is not None and reg.result.ok, f"Region {reg.id} failed: {reg.result}"

    # 3 loads of 60 kN -> symmetric vertical support reaction R_A = 90 kN
    assert math.isclose(float(by_id["r_R0y"].result.value), 90.0, rel_tol=1e-4)
    assert 0.5 < float(by_id["r_fmax"].result.value) < float(by_id["r_flim"].result.value)
    assert float(by_id["r_ks"].result.value) > 1.5
    # Beam FEM matches analytical 5*q*L^4/(384*EI) and q*L^2/8
    assert math.isclose(float(by_id["r_w_fem"].result.value), float(by_id["r_w_an"].result.value), rel_tol=1e-4)
    assert math.isclose(float(by_id["r_M_fem"].result.value), float(by_id["r_M_an"].result.value), rel_tol=1e-4)
    assert by_id["r_plot_beam"].result.plot_svg
    # Must serialize cleanly to JSON for FastAPI REST responses (no raw Quantity inside dict)
    assert len(ev.model_dump_json()) > 1000

    report = lint_worksheet(ev)
    assert report.error_count == 0, f"Lint errors: {report.issues}"
    assert report.warning_count == 0, f"Lint warnings: {report.issues}"
