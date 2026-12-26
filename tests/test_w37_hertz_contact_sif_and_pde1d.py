"""Wave W37 tests: Hertzian contact mechanics (`hertz_contact_sphere`, `hertz_contact_cylinder`),
Mode-I fracture mechanics (`sif_mode1_plate`), 1D transient PDEs (`pde_heat_1d` Crank-Nicolson,
`pde_wave_1d` CFL-guarded), and official Hertz/SIF/quench PDE example.
"""

from __future__ import annotations

import math
import pathlib

import numpy as np
import pytest

from openmath.audit_sheet import audit_worksheet
from openmath.checks import extract_design_checks
from openmath.engine.contact_fracture_pro import (
    hertz_contact_cylinder,
    hertz_contact_sphere,
    sif_mode1_plate,
)
from openmath.engine.evaluator import evaluate_worksheet
from openmath.engine.pde_1d_solvers import pde_heat_1d, pde_wave_1d
from openmath.exporters.docx_exporter import export_docx
from openmath.exporters.pdf_exporter import export_pdf
from openmath.linter import lint_worksheet
from openmath.models import Worksheet
from openmath.units import get_ureg

EXAMPLES_DIR = pathlib.Path(__file__).resolve().parent.parent / "examples"


def test_hertz_contact_sphere_and_cylinder_analytical() -> None:
    """Verify Hertz sphere-on-flat and cylinder-on-cylinder contact formulas against exact closed form."""
    ureg = get_ureg()
    E = 210e9
    nu = 0.3
    E_star = E / (2.0 * (1.0 - nu * nu))

    # 1) Steel sphere R=10 mm on steel flat under F=1000 N
    F = 1000.0
    R = 0.01
    hs = hertz_contact_sphere(F * ureg.N, R * ureg.m, 0, E * ureg.Pa, nu, E * ureg.Pa, nu)
    a_ex = ((3.0 * F * R) / (4.0 * E_star)) ** (1.0 / 3.0)
    p_ex = (3.0 * F) / (2.0 * math.pi * a_ex * a_ex)
    d_ex = a_ex * a_ex / R

    assert hs["kind"] == "hertz_contact_sphere"
    assert hs["E_star"].to("MPa").magnitude == pytest.approx(E_star * 1e-6, rel=1e-6)
    assert hs["a_radius"].to("mm").magnitude == pytest.approx(a_ex * 1e3, rel=1e-6)
    assert hs["p_max"].to("MPa").magnitude == pytest.approx(p_ex * 1e-6, rel=1e-6)
    assert hs["delta"].to("um").magnitude == pytest.approx(d_ex * 1e6, rel=1e-6)
    assert hs["tau_max"].to("MPa").magnitude == pytest.approx(0.31 * p_ex * 1e-6, rel=1e-6)
    assert hs["z_tau"].to("mm").magnitude == pytest.approx(0.48 * a_ex * 1e3, rel=1e-6)

    # 2) Two identical steel cylinders R1=R2=20 mm, L=50 mm under F=5000 N -> R* = 10 mm
    F_c = 5000.0
    L_c = 0.05
    R_c = 0.02
    R_star_c = 0.01
    hc = hertz_contact_cylinder(
        F_c * ureg.N, L_c * ureg.m, R_c * ureg.m, R_c * ureg.m, E * ureg.Pa, nu, E * ureg.Pa, nu
    )
    b_ex = math.sqrt((4.0 * F_c * R_star_c) / (math.pi * L_c * E_star))
    pc_ex = (2.0 * F_c) / (math.pi * b_ex * L_c)
    assert hc["kind"] == "hertz_contact_cylinder"
    assert hc["b_halfwidth"].to("mm").magnitude == pytest.approx(b_ex * 1e3, rel=1e-6)
    assert hc["p_max"].to("MPa").magnitude == pytest.approx(pc_ex * 1e-6, rel=1e-6)
    assert hc["tau_max"].to("MPa").magnitude == pytest.approx(0.30 * pc_ex * 1e-6, rel=1e-6)


def test_sif_mode1_plate_center_and_edge_cracks() -> None:
    """Verify Mode-I SIF K_I, Feddersen/Tada Y factor, safety factor, and critical crack size."""
    ureg = get_ureg()

    # Center crack: a=10 mm (2a=20 mm), W=200 mm, sigma=200 MPa, K_Ic=60 MPa*m^0.5
    sc = sif_mode1_plate(200 * ureg.MPa, 10 * ureg.mm, 200 * ureg.mm, "center", 60.0)
    Y_c = 1.0 / math.sqrt(math.cos(math.pi * 10.0 / 200.0))
    KI_c = 200.0 * Y_c * math.sqrt(math.pi * 0.01)
    assert sc["Y"] == pytest.approx(Y_c, rel=1e-6)
    assert sc["K_I"].to("MPa * m**0.5").magnitude == pytest.approx(KI_c, rel=1e-6)
    assert sc["safety_factor"] == pytest.approx(60.0 / KI_c, rel=1e-6)
    # Re-evaluating at a = a_crit must yield K_I == K_Ic
    sc_at_crit = sif_mode1_plate(200 * ureg.MPa, sc["a_crit"], 200 * ureg.mm, "center", 60.0)
    assert sc_at_crit["K_I"].to("MPa * m**0.5").magnitude == pytest.approx(60.0, rel=1e-4)

    # Small edge crack: Y -> 1.12
    se = sif_mode1_plate(150 * ureg.MPa, 1.0 * ureg.mm, 500 * ureg.mm, "edge", 50.0)
    assert se["Y"] == pytest.approx(1.12, abs=0.005)
    assert se["safety_factor"] > 5.0


def test_pde_heat_1d_fourier_mode_and_pde_wave_1d_standing_wave() -> None:
    """Verify 1D Crank-Nicolson heat (< 0.5% vs exact Fourier decay) and 1D wave (< 1% vs standing wave)."""
    ureg = get_ureg()

    # 1) Heat equation: T(x,0) = sin(pi*x/L), T(0)=T(L)=0 => T(L/2, t) = exp(-alpha*(pi/L)^2 * t)
    L = 1.0
    alpha = 0.01
    t_end = 5.0
    hres = pde_heat_1d(L * ureg.m, alpha * ureg("m^2/s"), lambda x: math.sin(math.pi * x / L), 0.0, 0.0, t_end * ureg.s, 40, 80)
    assert hres["kind"] == "pde_heat_1d_result"
    T_mid_exact = math.exp(-alpha * ((math.pi / L) ** 2) * t_end)
    assert hres["T_center_end"] == pytest.approx(T_mid_exact, rel=0.005)

    # 2) Wave equation: u(x,0) = sin(pi*x/L), du/dt=0 => u(x, t) = sin(pi*x/L) * cos(pi*c*t/L)
    c_w = 2.0
    t_w = 0.35
    x_init = np.linspace(0.0, L, 51)
    u0 = np.sin(math.pi * x_init / L)
    wres = pde_wave_1d(L * ureg.m, c_w * ureg("m/s"), u0, t_w * ureg.s, 50)
    assert wres["kind"] == "pde_wave_1d_result"
    assert wres["cfl"] <= 0.9001
    u_exact = np.sin(math.pi * np.asarray(wres["x"]) / L) * math.cos(math.pi * c_w * t_w / L)
    assert np.max(np.abs(np.asarray(wres["u_final"]) - u_exact)) < 0.01


def test_hertz_contact_and_heat_quench_pde_example_audit_checks_and_exports(tmp_path: pathlib.Path) -> None:
    """Official Hertz + SIF + quench PDE example: 0E/0W lint, 3/3 checks PASS, Grade A 100/100, PDF & DOCX."""
    ex_path = EXAMPLES_DIR / "hertz_contact_and_heat_quench_pde.omath.json"
    assert ex_path.is_file()

    lint_rep = lint_worksheet(ex_path, strict=True)
    assert lint_rep.error_count == 0, f"Lint errors: {lint_rep.issues}"
    assert lint_rep.warning_count == 0, f"Lint warnings: {lint_rep.issues}"

    ws = Worksheet.model_validate_json(ex_path.read_text(encoding="utf-8"))
    ev = evaluate_worksheet(ws)
    for r in ev.regions:
        if r.kind in ("math", "plot"):
            assert r.result is not None and r.result.ok is True, f"Region {r.id} failed: {r.result}"

    plot_r = next(r for r in ev.regions if r.id == "r_plot_T")
    assert plot_r.result is not None and (plot_r.result.plot_svg or "").startswith("<svg")

    checks_rep = extract_design_checks(ev)
    assert checks_rep.total_checks >= 3
    assert checks_rep.failed == 0

    audit_rep = audit_worksheet(ex_path)
    assert audit_rep.grade == "A", f"Expected Grade A, got {audit_rep.grade} ({audit_rep.score}): {audit_rep.findings}"
    assert audit_rep.score == 100

    pdf_path = tmp_path / "hertz_quench.pdf"
    docx_path = tmp_path / "hertz_quench.docx"
    export_pdf(ev, pdf_path)
    export_docx(ev, docx_path)
    assert pdf_path.is_file() and pdf_path.stat().st_size > 5000
    assert docx_path.is_file() and docx_path.stat().st_size > 5000
