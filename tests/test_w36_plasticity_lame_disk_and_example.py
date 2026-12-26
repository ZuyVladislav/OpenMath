"""Wave W36 tests: Thick-walled Lamé cylinder, rotating disk stresses, Ramberg-Osgood
elasto-plasticity, Neuber's notch rule, Timoshenko circular plate bending, and
official turbine disk / Lamé / Neuber worksheet example.
"""

from __future__ import annotations

import math
import pathlib

import pytest

from openmath.audit_sheet import audit_worksheet
from openmath.checks import extract_design_checks
from openmath.engine.evaluator import evaluate_worksheet
from openmath.engine.plasticity_shells import (
    circular_plate_bending,
    lame_thick_cylinder,
    neuber_notch_stress,
    ramberg_osgood_strain,
    ramberg_osgood_stress,
    rotating_disk_sigma_r,
    rotating_disk_sigma_theta,
    rotating_disk_stress,
)
from openmath.exporters.docx_exporter import export_docx
from openmath.exporters.pdf_exporter import export_pdf
from openmath.linter import lint_worksheet
from openmath.models import Worksheet
from openmath.units import get_ureg

EXAMPLES_DIR = pathlib.Path(__file__).resolve().parent.parent / "examples"


def test_lame_thick_cylinder_and_rotating_disk_analytical() -> None:
    """Verify Lamé thick-walled cylinder and Timoshenko solid/annular rotating disk formulas."""
    ureg = get_ureg()

    # Lamé cylinder: a=50 mm, b=100 mm (k=2), p_in=100 MPa, p_out=0 =>
    # sigma_theta_in = p_in * (k^2 + 1) / (k^2 - 1) = 100 * 5/3 = 166.6667 MPa
    # sigma_r_in = -100 MPa; sigma_vm_in = sqrt(166.6667^2 - 166.6667*(-100) + 100^2)
    lres = lame_thick_cylinder(50 * ureg.mm, 100 * ureg.mm, 100 * ureg.MPa, 0 * ureg.MPa, 0.3, 210 * ureg.GPa)
    assert lres["kind"] == "lame_thick_cylinder"
    st_in = 100.0 * 5.0 / 3.0
    sr_in = -100.0
    vm_in = math.sqrt(st_in ** 2 - st_in * sr_in + sr_in ** 2)
    u_in_exact = (50.0 / 210000.0) * (st_in - 0.3 * sr_in)

    assert lres["sigma_theta_in"].to("MPa").magnitude == pytest.approx(st_in, rel=1e-6)
    assert lres["sigma_r_in"].to("MPa").magnitude == pytest.approx(sr_in, rel=1e-6)
    assert lres["sigma_vm_in"].to("MPa").magnitude == pytest.approx(vm_in, rel=1e-6)
    assert lres["u_in"].to("mm").magnitude == pytest.approx(u_in_exact, rel=1e-6)
    assert lres["u_out"].to("mm").magnitude > 0.0

    # Rotating disk: solid (r_in=0) vs tiny central hole (r_in -> 0+) -> factor of 2 stress concentration!
    omega_rpm = 6000.0
    omega = omega_rpm * 2.0 * math.pi / 60.0
    rho = 7850.0
    nu = 0.3
    ro = 0.25
    d_solid = rotating_disk_stress(0.0, ro * ureg.m, omega_rpm * ureg.rpm, rho * ureg("kg/m^3"), nu)
    s_solid_exact = ((3.0 + nu) / 8.0) * rho * (omega ** 2) * (ro ** 2) * 1e-6
    assert d_solid["sigma_theta_max"].to("MPa").magnitude == pytest.approx(s_solid_exact, rel=1e-6)
    assert d_solid["v_tip"].to("m/s").magnitude == pytest.approx(omega * ro, rel=1e-6)

    d_hole = rotating_disk_stress(1e-4 * ureg.m, ro * ureg.m, omega_rpm * ureg.rpm, rho * ureg("kg/m^3"), nu)
    assert d_hole["sigma_theta_max"].to("MPa").magnitude == pytest.approx(2.0 * s_solid_exact, rel=1e-4)

    # Profile functions match boundary conditions: sigma_r(r_in) == 0, sigma_r(r_out) == 0
    ri_a = 0.05
    assert abs(rotating_disk_sigma_r(ri_a * ureg.m, ri_a * ureg.m, ro * ureg.m, omega_rpm, rho, nu).magnitude) < 1e-6
    assert abs(rotating_disk_sigma_r(ro * ureg.m, ri_a * ureg.m, ro * ureg.m, omega_rpm, rho, nu).magnitude) < 1e-6
    d_ann = rotating_disk_stress(ri_a * ureg.m, ro * ureg.m, omega_rpm, rho, nu)
    assert rotating_disk_sigma_theta(ri_a * ureg.m, ri_a * ureg.m, ro * ureg.m, omega_rpm, rho, nu).magnitude == pytest.approx(
        d_ann["sigma_theta_max"].to("MPa").magnitude, rel=1e-6
    )


def test_ramberg_osgood_and_neuber_notch_stress() -> None:
    """Verify Ramberg-Osgood forward/inverse round-trip and Neuber hyperbola identity."""
    ureg = get_ureg()
    E = 210.0 * ureg.GPa
    sy = 400.0 * ureg.MPa
    n_h = 8.0

    # At sigma = sigma_y, total strain = sigma_y / E + 0.002
    eps_y = ramberg_osgood_strain(sy, E, sy, n_h)
    assert eps_y == pytest.approx(400.0 / 210000.0 + 0.002, rel=1e-9)
    s_inv = ramberg_osgood_stress(eps_y, E, sy, n_h)
    assert s_inv.to("MPa").magnitude == pytest.approx(400.0, rel=1e-7)

    # Negative (compressive) round-trip
    eps_neg = ramberg_osgood_strain(-350.0 * ureg.MPa, E, sy, n_h)
    assert ramberg_osgood_stress(eps_neg, E, sy, n_h).to("MPa").magnitude == pytest.approx(-350.0, rel=1e-7)

    # Neuber's rule: sigma_loc * eps_loc == (Kt * sigma_nom)^2 / E, and sigma_loc < Kt * sigma_nom
    s_nom = 250.0 * ureg.MPa
    Kt = 2.5
    nres = neuber_notch_stress(s_nom, Kt, E, sy, n_h)
    assert nres["kind"] == "neuber_notch_result"
    s_loc = nres["sigma_loc"].to("MPa").magnitude
    eps_loc = nres["eps_loc"]
    assert s_loc < Kt * 250.0
    assert s_loc * eps_loc == pytest.approx((Kt * 250.0) ** 2 / 210000.0, rel=1e-8)
    assert eps_loc == pytest.approx(ramberg_osgood_strain(s_loc, 210000.0, 400.0, n_h), rel=1e-8)


def test_circular_plate_bending_timoshenko_exact() -> None:
    """Verify Timoshenko clamped & simply-supported circular plate bending (uniform & center loads)."""
    ureg = get_ureg()
    R = 0.5  # m
    h = 0.02  # m
    E = 210e9  # Pa
    nu = 0.3
    q = 50_000.0  # 50 kPa
    D = E * (h ** 3) / (12.0 * (1.0 - nu ** 2))

    # Uniform load, clamped
    res_c = circular_plate_bending(R * ureg.m, h * ureg.m, q * ureg.Pa, 210 * ureg.GPa, nu, "clamped", "uniform")
    assert res_c["w_max"].to("mm").magnitude == pytest.approx((q * R ** 4 / (64.0 * D)) * 1e3, rel=1e-6)
    assert res_c["sigma_max"].to("MPa").magnitude == pytest.approx((0.75 * q * (R / h) ** 2) * 1e-6, rel=1e-6)

    # Uniform load, simply supported (deflection strictly larger than clamped)
    res_ss = circular_plate_bending(
        R * ureg.m, h * ureg.m, q * ureg.Pa, 210 * ureg.GPa, nu, "simply_supported", "uniform"
    )
    w_ss_exact = ((5.0 + nu) / (64.0 * (1.0 + nu))) * q * (R ** 4) / D * 1e3
    assert res_ss["w_max"].to("mm").magnitude == pytest.approx(w_ss_exact, rel=1e-6)
    assert res_ss["w_max"].magnitude > 3.5 * res_c["w_max"].magnitude

    # Center concentrated force, clamped
    P = 10_000.0  # 10 kN
    res_p = circular_plate_bending(R * ureg.m, h * ureg.m, P * ureg.N, 210 * ureg.GPa, nu, "clamped", "center")
    assert res_p["w_max"].to("mm").magnitude == pytest.approx((P * R ** 2 / (16.0 * math.pi * D)) * 1e3, rel=1e-6)
    assert res_p["sigma_max"].to("MPa").magnitude > 0.0


def test_turbine_disk_lame_and_neuber_example_audit_checks_and_exports(tmp_path: pathlib.Path) -> None:
    """Official turbine disk + Lamé + Neuber example: 0E/0W lint, 3/3 checks PASS, Grade A 100/100, PDF & DOCX."""
    ex_path = EXAMPLES_DIR / "turbine_disk_lame_and_neuber.omath.json"
    assert ex_path.is_file()

    lint_rep = lint_worksheet(ex_path, strict=True)
    assert lint_rep.error_count == 0, f"Lint errors: {lint_rep.issues}"
    assert lint_rep.warning_count == 0, f"Lint warnings: {lint_rep.issues}"

    ws = Worksheet.model_validate_json(ex_path.read_text(encoding="utf-8"))
    ev = evaluate_worksheet(ws)
    for r in ev.regions:
        if r.kind in ("math", "plot"):
            assert r.result is not None and r.result.ok is True, f"Region {r.id} failed: {r.result}"

    plot_r = next(r for r in ev.regions if r.id == "r_plot_r")
    assert plot_r.result is not None and (plot_r.result.plot_svg or "").startswith("<svg")

    checks_rep = extract_design_checks(ev)
    assert checks_rep.total_checks >= 3
    assert checks_rep.failed == 0

    audit_rep = audit_worksheet(ex_path)
    assert audit_rep.grade == "A", f"Expected Grade A, got {audit_rep.grade} ({audit_rep.score}): {audit_rep.findings}"
    assert audit_rep.score == 100

    pdf_path = tmp_path / "turbine_disk.pdf"
    docx_path = tmp_path / "turbine_disk.docx"
    export_pdf(ev, pdf_path)
    export_docx(ev, docx_path)
    assert pdf_path.is_file() and pdf_path.stat().st_size > 5000
    assert docx_path.is_file() and docx_path.stat().st_size > 5000
