"""Tests for W42: Civil infrastructure (Rankine wall, SP 34 roads, Joukowsky water hammer), monochrome PDF diff report, 28-case Verification Book & example."""

from __future__ import annotations

import pathlib

import pytest

from openmath.audit_sheet import audit_worksheet
from openmath.checks import extract_design_checks
from openmath.cli import main as cli_main
from openmath.diff import diff_to_pdf, diff_worksheets
from openmath.diff_engine import diff_to_pdf as diff_engine_to_pdf
from openmath.engine.evaluator import evaluate_worksheet
from openmath.handbook_gen import collect_handbook_sections
from openmath.linter import lint_worksheet
from openmath.sdk import Sheet
from openmath.standards.civil_infra import (
    retaining_wall_rankine,
    road_curve_superelevation,
    road_stopping_distance,
    water_hammer_joukowsky,
)
from openmath.verification import run_verification_benchmarks

REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent
EXAMPLES_DIR = REPO_ROOT / "examples"


def test_civil_infra_rankine_roads_and_water_hammer():
    # Rankine retaining wall: H=4 m, gamma=18 kN/m^3, phi=30 deg -> Ka = 1/3, Ea_soil = 48 kN/m
    ka = retaining_wall_rankine(4.0, 18.0, 30.0, 2.8, 240.0, 0.45, 0.0, "K_a")
    ea = retaining_wall_rankine(4.0, 18.0, 30.0, 2.8, 240.0, 0.45, 0.0, "E_a").to("kN / m").magnitude
    fos_sl = retaining_wall_rankine(4.0, 18.0, 30.0, 2.8, 240.0, 0.45, 0.0, "FOS_sliding")
    fos_ot = retaining_wall_rankine(4.0, 18.0, 30.0, 2.8, 240.0, 0.45, 0.0, "FOS_overturning")
    ok_w = retaining_wall_rankine(4.0, 18.0, 30.0, 2.8, 240.0, 0.45, 0.0, "ok")
    assert ka == pytest.approx(1.0 / 3.0, rel=1e-5)
    assert ea == pytest.approx(48.0, rel=1e-4)
    assert fos_sl == pytest.approx(0.45 * 240.0 / 48.0, rel=1e-4)  # 2.25
    assert fos_ot == pytest.approx((240.0 * 1.4) / (48.0 * 4.0 / 3.0), rel=1e-4)  # 5.25
    assert ok_w is True

    # SP 34 highway curve & stopping distance
    i_req = road_curve_superelevation(100.0, 450.0, 0.15, 0.06, "i_req")
    r_min = road_curve_superelevation(100.0, 450.0, 0.15, 0.06, "R_min").to("m").magnitude
    ok_r = road_curve_superelevation(100.0, 450.0, 0.15, 0.06, "ok")
    assert 0.01 < i_req < 0.06 and 350.0 < r_min < 400.0 and ok_r is True

    s_stop = road_stopping_distance(90.0, 0.0, 0.40, 1.5).to("m").magnitude
    assert s_stop == pytest.approx(25.0 * 1.5 + (25.0 ** 2) / (2.0 * 9.80665 * 0.40), rel=1e-3)

    # Joukowsky direct & indirect water hammer
    dp_dir = water_hammer_joukowsky(2.0, 1200.0, 1000.0, 100.0, 0.1, "dP_max").to("MPa").magnitude
    t_ph = water_hammer_joukowsky(2.0, 1200.0, 1000.0, 100.0, 0.1, "T_phase").to("s").magnitude
    is_dir = water_hammer_joukowsky(2.0, 1200.0, 1000.0, 100.0, 0.1, "is_direct")
    assert dp_dir == pytest.approx(2.4, rel=1e-5)
    assert t_ph == pytest.approx(200.0 / 1200.0, rel=1e-4)
    assert is_dir is True

    dp_ind = water_hammer_joukowsky(2.0, 1200.0, 1000.0, 100.0, 0.5, "dP_max").to("MPa").magnitude
    is_ind = water_hammer_joukowsky(2.0, 1200.0, 1000.0, 100.0, 0.5, "is_direct")
    assert is_ind is False
    assert dp_ind == pytest.approx(2.4 * (t_ph / 0.5), rel=1e-4)

    # Engine invocation with Pint units & RU aliases
    s = (
        Sheet("Civil Infra")
        .define_eval("ka_r := подпорная_стена(4 m, 18 kN/m^3, 30 deg, 2.8 m, 240 kN/m, 0.45, 0, 'K_a')")
        .define_eval("dp_j := гидроудар_жуковский(2 m/s, 1200 m/s, 1000 kg/m^3, 100 m, 0.1 s, 'dP_max')", unit="MPa")
        .define_eval("ss := остановочный_путь(90 km/hr, 0, 0.40, 1.5 s)", unit="m")
        .evaluate()
    )
    assert s["ka_r"] == pytest.approx(1.0 / 3.0, rel=1e-4)
    assert s["dp_j"] == pytest.approx(2.4, rel=1e-4)
    assert s["ss"] == pytest.approx(s_stop, rel=1e-3)


def test_diff_to_pdf_monochrome_report_and_cli(tmp_path: pathlib.Path):
    a_path = tmp_path / "rev_a.omath.json"
    b_path = tmp_path / "rev_b.omath.json"
    (
        Sheet("Опорная балка v1")
        .define("q := 10 kN/m", alias="q")
        .define("L := 4 m", alias="L")
        .define_eval("M_max := q * L^2 / 8", unit="kN*m", alias="M_max")
        .to_json(a_path)
    )
    (
        Sheet("Опорная балка v2")
        .define("q := 14 kN/m", alias="q")
        .define("L := 4 m", alias="L")
        .define_eval("M_max := q * L^2 / 8", unit="kN*m", alias="M_max")
        .to_json(b_path)
    )

    rep = diff_worksheets(a_path, b_path)
    assert rep.changed_count >= 2
    assert len(rep.old_sha256) == 64 and len(rep.new_sha256) == 64 and rep.old_sha256 != rep.new_sha256

    pdf_a = tmp_path / "diff_direct.pdf"
    diff_to_pdf(rep, pdf_a)
    assert pdf_a.is_file() and pdf_a.read_bytes().startswith(b"%PDF-") and pdf_a.stat().st_size > 1500

    pdf_b = tmp_path / "diff_engine.pdf"
    diff_engine_to_pdf(rep, pdf_b)
    assert pdf_b.is_file() and pdf_b.read_bytes().startswith(b"%PDF-")

    # CLI `openmath diff A B --pdf out.pdf`
    pdf_cli = tmp_path / "diff_cli.pdf"
    rc = cli_main(["diff", str(a_path), str(b_path), "--pdf", str(pdf_cli)])
    assert rc == 0
    assert pdf_cli.is_file() and pdf_cli.read_bytes().startswith(b"%PDF-")


def test_verification_book_28_cases_37_domains_and_retaining_wall_example():
    rep = run_verification_benchmarks()
    assert rep.ok is True
    assert rep.total_cases >= 28
    assert rep.passed_cases == rep.total_cases
    assert rep.failed_cases == 0
    assert rep.max_rel_error_pct < 0.05

    ids = {c.id for c in rep.cases}
    assert "VB-27" in ids and "VB-28" in ids

    vb_doc = (REPO_ROOT / "docs" / "VERIFICATION_BOOK.md").read_text(encoding="utf-8")
    assert "VB-27" in vb_doc and "VB-28" in vb_doc and f"{rep.total_cases}/{rep.total_cases} PASSED" in vb_doc

    sections = collect_handbook_sections()
    assert len(sections) >= 37
    total_fns = sum(len(s["functions"]) for s in sections)
    assert total_fns >= 184
    mods = {s["module"] for s in sections}
    assert "openmath.standards.civil_infra" in mods

    fpath = EXAMPLES_DIR / "retaining_wall_and_water_hammer.omath.json"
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
