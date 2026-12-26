"""Tests for W46: Optics/photonics, cranes/rail (42 domains, 200 canonical functions!), 35-case Verification Book & SLM laser example."""

from __future__ import annotations

import math
import pathlib

import pytest

from openmath.audit_sheet import audit_worksheet
from openmath.checks import extract_design_checks
from openmath.engine.evaluator import evaluate_worksheet
from openmath.handbook_gen import collect_handbook_sections
from openmath.linter import lint_worksheet
from openmath.sdk import Sheet
from openmath.standards.optics_photonics import (
    fiber_link_budget,
    gaussian_beam_waist,
    thin_lens_system,
)
from openmath.standards.rail_mining_cranes import (
    crane_wheel_hertz_contact,
    train_traction_davis,
    wire_rope_safety_gost,
)
from openmath.verification import run_verification_benchmarks

REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent
EXAMPLES_DIR = REPO_ROOT / "examples"


def test_optics_photonics_lens_gaussian_and_fiber_link():
    # Thin lens: f=100 mm, s_obj=300 mm -> s_img=150 mm, M=-0.5, real
    assert thin_lens_system(100, 300, 10, "s_img").to("mm").magnitude == pytest.approx(150.0, rel=1e-5)
    assert thin_lens_system(100, 300, 10, "M") == pytest.approx(-0.5, rel=1e-5)
    assert thin_lens_system(100, 300, 10, "h_img").to("mm").magnitude == pytest.approx(-5.0, rel=1e-5)
    assert thin_lens_system(100, 300, 10, "is_real") is True
    assert thin_lens_system(100, 50, 10, "is_real") is False

    # Gaussian beam: w0=50 um, lambda=1000 nm -> z_R = 2.5*pi mm, w(z_R) = sqrt(2)*50 um
    zr = gaussian_beam_waist(50, 1000, 0, "z_R").to("mm").magnitude
    wz_r = gaussian_beam_waist(50, 1000, zr, "w_z").to("um").magnitude
    th = gaussian_beam_waist(50, 1000, 0, "theta_mrad")
    assert zr == pytest.approx(2.5 * math.pi, rel=1e-4)
    assert wz_r == pytest.approx(50.0 * math.sqrt(2.0), rel=1e-4)
    assert th == pytest.approx((1e-6 / (math.pi * 50e-6)) * 1000.0, rel=1e-4)

    # Fiber link budget: P_tx=0 dBm, 40 km * 0.22 = 8.8 dB + 2*0.5 + 4*0.1 = 10.2 dB -> P_rx=-10.2 dBm
    loss = fiber_link_budget(0.0, 40.0, 0.22, 2, 4, 3.0, -24.0, "loss_total_dB")
    prx = fiber_link_budget(0.0, 40.0, 0.22, 2, 4, 3.0, -24.0, "P_rx_dBm")
    pm = fiber_link_budget(0.0, 40.0, 0.22, 2, 4, 3.0, -24.0, "power_margin_dB")
    assert loss == pytest.approx(10.2, rel=1e-4)
    assert prx == pytest.approx(-10.2, rel=1e-4)
    assert pm == pytest.approx(10.8, rel=1e-4)
    assert fiber_link_budget(0.0, 40.0, 0.22, 2, 4, 3.0, -24.0, "ok") is True


def test_cranes_hertz_wheel_and_train_traction_davis():
    # Wire rope GOST 33709 / ISO 4308-1: Q=100 kN, 4 falls, F_break=150 kN, M5 (Z_p_min=4.5), eta=1.0
    s_max = wire_rope_safety_gost(100, 4, 150, "M5", 1.0, "S_max").to("kN").magnitude
    zp = wire_rope_safety_gost(100, 4, 150, "M5", 1.0, "Z_p")
    zp_min = wire_rope_safety_gost(100, 4, 150, "M5", 1.0, "Z_p_min")
    assert s_max == pytest.approx(25.0, rel=1e-5)
    assert zp == pytest.approx(6.0, rel=1e-5)
    assert zp_min == 4.5
    assert wire_rope_safety_gost(100, 4, 150, "M5", 1.0, "ok") is True

    # Crane wheel Hertz contact: F=120 kN, D=500 mm, b=60 mm, E=210000 MPa
    sig_h = crane_wheel_hertz_contact(120, 500, 60, 210000, "sigma_H").to("MPa").magnitude
    a_c = crane_wheel_hertz_contact(120, 500, 60, 210000, "a_contact").to("mm").magnitude
    assert 500.0 < sig_h < 600.0
    assert 1.5 < a_c < 4.0

    # Train traction Davis: 2000 t at 80 km/h on 5 permille grade, a=0
    w_tot = train_traction_davis(2000, 80, 5.0, 0.0, "W_total").to("kN").magnitude
    f_tr = train_traction_davis(2000, 80, 5.0, 0.0, "F_tr").to("kN").magnitude
    p_rim = train_traction_davis(2000, 80, 5.0, 0.0, "P_rim").to("kW").magnitude
    assert w_tot == pytest.approx(f_tr, rel=1e-5)
    assert 150.0 < f_tr < 250.0
    assert p_rim == pytest.approx(f_tr * (80.0 / 3.6), rel=1e-4)

    # Engine invocation with Pint units & RU aliases
    s = (
        Sheet("Optics & Cranes")
        .define_eval("si := тонкая_линза(100 mm, 300 mm, 10 mm, 's_img')", unit="mm")
        .define_eval("zr := гауссов_пучок(50 um, 1000 nm, 0 mm, 'z_R')", unit="mm")
        .define_eval("zp := канат_запас(100 kN, 4, 150 kN, 'M5', 1.0, 'Z_p')")
        .evaluate()
    )
    assert s["si"] == pytest.approx(150.0, rel=1e-5)
    assert s["zr"] == pytest.approx(2.5 * math.pi, rel=1e-4)
    assert s["zp"] == pytest.approx(6.0, rel=1e-5)


def test_42_domains_200_canonical_functions_35_benchmarks_and_slm_example():
    sections = collect_handbook_sections()
    assert len(sections) >= 42
    total_fns = sum(len(s["functions"]) for s in sections)
    assert total_fns >= 200
    mods = {s["module"] for s in sections}
    assert "openmath.standards.optics_photonics" in mods
    assert "openmath.standards.rail_mining_cranes" in mods

    rep = run_verification_benchmarks()
    assert rep.ok is True
    assert rep.total_cases >= 35
    assert rep.passed_cases == rep.total_cases
    assert rep.failed_cases == 0
    assert rep.max_rel_error_pct < 0.05

    ids = {c.id for c in rep.cases}
    assert {"VB-33", "VB-34", "VB-35"}.issubset(ids)
    vb_doc = (REPO_ROOT / "docs" / "VERIFICATION_BOOK.md").read_text(encoding="utf-8")
    assert "VB-35" in vb_doc and f"{rep.total_cases}/{rep.total_cases} PASSED" in vb_doc

    fpath = EXAMPLES_DIR / "slm_laser_additive_and_weldability.omath.json"
    assert fpath.is_file()
    ws = evaluate_worksheet(Sheet.from_file(fpath).worksheet)
    for r in ws.regions:
        if r.kind in ("math", "plot"):
            assert r.result is not None and r.result.ok, (
                f"Region {r.id} ({r.expression}) failed: {r.result.error if r.result else 'no result'}"
            )
    plots = [r for r in ws.regions if r.kind == "plot"]
    assert len(plots) == 1 and plots[0].result is not None and plots[0].result.plot_svg

    assert lint_worksheet(ws, source=fpath.name, strict=True).ok
    chk = extract_design_checks(ws, auto_evaluate=False)
    assert chk.total_checks >= 3 and chk.ok
    aud = audit_worksheet(ws)
    assert aud.ok is True and aud.grade == "A" and aud.score >= 95
