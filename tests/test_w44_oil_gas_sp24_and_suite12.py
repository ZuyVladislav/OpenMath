"""Tests for W44: Oil & gas (API 5C3 casing, Weymouth pipeline), SP 24 driven piles, 39-domain handbook (190 fns), 12-case official suite & migration guide."""

from __future__ import annotations

import pathlib

import pytest

from openmath.handbook_gen import collect_handbook_sections
from openmath.sdk import Sheet
from openmath.sheet_tester import run_sheet_tests
from openmath.standards.oil_gas_geo import (
    casing_burst_collapse,
    gas_pipeline_weymouth,
    sp24_driven_pile_capacity,
)

REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent
EXAMPLES_DIR = REPO_ROOT / "examples"


def test_oil_gas_casing_weymouth_and_sp24_piles():
    # API 5C3 casing: D=168.3 mm, wall=8.94 mm, Sy=552 MPa (N80), SF=1.1
    pb = casing_burst_collapse(168.3, 8.94, 552.0, 1.1, "P_burst").to("MPa").magnitude
    pa = casing_burst_collapse(168.3, 8.94, 552.0, 1.1, "P_allow").to("MPa").magnitude
    pc = casing_burst_collapse(168.3, 8.94, 552.0, 1.1, "P_collapse_elastic").to("MPa").magnitude
    dt = casing_burst_collapse(168.3, 8.94, 552.0, 1.1, "D_t_ratio")
    assert pb == pytest.approx(0.875 * 2.0 * 552.0 * 8.94 / 168.3, rel=1e-4)
    assert pa == pytest.approx(pb / 1.1, rel=1e-4)
    assert 60.0 < pc < 90.0
    assert dt == pytest.approx(168.3 / 8.94, rel=1e-4)

    # Weymouth gas pipeline: P1=5 MPa, P2=3.5 MPa, D=500 mm, L=50 km, T=288 K, Z=0.90, SG=0.60
    qh = gas_pipeline_weymouth(5.0, 3.5, 500.0, 50.0, 288.0, 0.90, 0.60, "Q_std_m3_h").to("m**3 / hour").magnitude
    qd = gas_pipeline_weymouth(5.0, 3.5, 500.0, 50.0, 288.0, 0.90, 0.60, "Q_std_m3_day").to("m**3 / day").magnitude
    vm = gas_pipeline_weymouth(5.0, 3.5, 500.0, 50.0, 288.0, 0.90, 0.60, "v_mean").to("m / s").magnitude
    assert qd == pytest.approx(qh * 24.0, rel=1e-4)
    assert 200_000.0 < qh < 350_000.0
    assert 5.0 < vm < 15.0

    # SP 24.13330 driven square pile 0.35 x 0.35 m, L=10 m, R_tip=4500 kPa, f_side=45 kPa
    f_tip = sp24_driven_pile_capacity(0.35, 10.0, 4500.0, 45.0, 1.0, 1.0, 1.0, "square", "F_tip").to("kN").magnitude
    f_side = sp24_driven_pile_capacity(0.35, 10.0, 4500.0, 45.0, 1.0, 1.0, 1.0, "square", "F_side").to("kN").magnitude
    f_d = sp24_driven_pile_capacity(0.35, 10.0, 4500.0, 45.0, 1.0, 1.0, 1.0, "square", "F_d").to("kN").magnitude
    n_al = sp24_driven_pile_capacity(0.35, 10.0, 4500.0, 45.0, 1.0, 1.0, 1.0, "square", "N_allow").to("kN").magnitude
    assert f_tip == pytest.approx(4500.0 * 0.35 * 0.35, rel=1e-4)
    assert f_side == pytest.approx(45.0 * (4.0 * 0.35) * 10.0, rel=1e-4)
    assert f_d == pytest.approx(f_tip + f_side, rel=1e-4)
    assert n_al == pytest.approx(f_d / 1.4, rel=1e-4)

    # Circular pile support
    f_d_circ = sp24_driven_pile_capacity(0.40, 10.0, 4500.0, 45.0, 1.0, 1.0, 1.0, "circle", "F_d").to("kN").magnitude
    assert f_d_circ > 1000.0

    # Engine invocation with Pint units & RU aliases
    s = (
        Sheet("Oil Gas & SP24 Pile")
        .define_eval("pb_v := обсадная_труба(168.3 mm, 8.94 mm, 552 MPa, 1.1, 'P_burst')", unit="MPa")
        .define_eval("qh_v := газопровод_веймут(5 MPa, 3.5 MPa, 500 mm, 50 km, 288 K, 0.90, 0.60, 'Q_std_m3_h')", unit="m^3/hr")
        .define_eval("na_v := сп24_свая(350 mm, 10 m, 4500 kPa, 45 kPa, 1.0, 1.0, 1.0, 'square', 'N_allow')", unit="kN")
        .evaluate()
    )
    assert s["pb_v"] == pytest.approx(pb, rel=1e-4)
    assert s["qh_v"] == pytest.approx(qh, rel=1e-3)
    assert s["na_v"] == pytest.approx(n_al, rel=1e-4)


def test_official_suite_12_cases_39_domains_and_migration_guide():
    suite_path = EXAMPLES_DIR / "official_suite.omath.test.json"
    rep = run_sheet_tests([suite_path])
    assert rep.ok is True
    assert rep.total_cases >= 12
    assert rep.passed_cases == rep.total_cases
    assert rep.failed_assertions == 0

    sections = collect_handbook_sections()
    assert len(sections) >= 39
    total_fns = sum(len(s["functions"]) for s in sections)
    assert total_fns >= 190
    mods = {s["module"] for s in sections}
    assert "openmath.standards.oil_gas_geo" in mods

    guide = REPO_ROOT / "docs" / "MIGRATION_FROM_MATHCAD.md"
    assert guide.is_file()
    txt = guide.read_text(encoding="utf-8")
    assert "PTC Mathcad Prime" in txt
    assert "openmath test" in txt
    assert "openmath verify-benchmarks" in txt
    assert "C:\\" not in txt and "F:\\" not in txt
