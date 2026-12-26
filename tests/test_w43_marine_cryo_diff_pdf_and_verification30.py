"""Tests for W43: Marine stability GM, cryo LNG boil-off, radiation shields, POST /api/diff/pdf, 30-case Verification Book & cryo example."""

from __future__ import annotations

import pathlib

import pytest
from fastapi.testclient import TestClient

from openmath.audit_sheet import audit_worksheet
from openmath.checks import extract_design_checks
from openmath.engine.evaluator import evaluate_worksheet
from openmath.handbook_gen import collect_handbook_sections
from openmath.linter import lint_worksheet
from openmath.sdk import Sheet
from openmath.server import app
from openmath.standards.marine_cryo_shield import (
    cryo_boiloff_rate,
    radiation_heat_transfer,
    vessel_stability_gm,
)
from openmath.verification import run_verification_benchmarks

REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent
EXAMPLES_DIR = REPO_ROOT / "examples"
client = TestClient(app)


def test_marine_stability_cryo_boiloff_and_radiation_shields():
    # Rectangular barge: V=240 m^3, I_wp=360 m^4, KB=1.0 m, KG=1.5 m -> BM=1.5 m, GM=1.0 m
    bm = vessel_stability_gm(240, 360, 1.0, 1.5, 1025, "BM").to("m").magnitude
    gm = vessel_stability_gm(240, 360, 1.0, 1.5, 1025, "GM").to("m").magnitude
    mt = vessel_stability_gm(240, 360, 1.0, 1.5, 1025, "mass_t").to("metric_ton").magnitude
    assert bm == pytest.approx(1.5, rel=1e-5)
    assert gm == pytest.approx(1.0, rel=1e-5)
    assert mt == pytest.approx(246.0, rel=1e-5)
    assert vessel_stability_gm(240, 360, 1.0, 1.5, 1025, "is_stable") is True
    assert vessel_stability_gm(240, 360, 1.0, 3.0, 1025, "is_stable") is False

    # Cryogenic LNG tank boil-off
    q_lk = cryo_boiloff_rate(120, 0.25, 0.022, 293, 111, 510, 50000, "Q_leak").to("W").magnitude
    m_day = cryo_boiloff_rate(120, 0.25, 0.022, 293, 111, 510, 50000, "boiloff_kg_day").to("kg / day").magnitude
    bor = cryo_boiloff_rate(120, 0.25, 0.022, 293, 111, 510, 50000, "BOR_pct_day")
    assert q_lk == pytest.approx(0.022 * 120 * 182 / 0.25, rel=1e-4)
    assert m_day == pytest.approx(q_lk * 86400 / 510000, rel=1e-4)
    assert bor == pytest.approx(m_day / 50000 * 100, rel=1e-4)

    # Radiation heat transfer with 0, 1, 8 shields
    q0 = radiation_heat_transfer(600, 300, 2.0, 0.80, 0.80, 0, "Q_rad").to("W").magnitude
    q1 = radiation_heat_transfer(600, 300, 2.0, 0.80, 0.80, 1, "Q_rad").to("W").magnitude
    q8 = radiation_heat_transfer(600, 300, 2.0, 0.80, 0.80, 8, "Q_rad").to("W").magnitude
    sf1 = radiation_heat_transfer(600, 300, 2.0, 0.80, 0.80, 1, "shield_factor")
    assert q1 / q0 == pytest.approx(0.5, rel=1e-5)
    assert q8 / q0 == pytest.approx(1.0 / 9.0, rel=1e-5)
    assert sf1 == pytest.approx(0.5, rel=1e-5)

    # Engine invocation with Pint units & RU aliases
    s = (
        Sheet("Marine Cryo Shield")
        .define_eval("gm_v := остойчивость_судна(240 m^3, 360 m^4, 1 m, 1.5 m, 1025 kg/m^3, 'GM')", unit="m")
        .define_eval("bor_v := крио_испаряемость(120 m^2, 250 mm, 0.022 W/(m*K), 293 K, 111 K, 510 kJ/kg, 50000 kg, 'BOR_pct_day')")
        .define_eval("sf_v := лучистый_теплообмен(600 K, 300 K, 2 m^2, 0.80, 0.80, 1, 'shield_factor')")
        .evaluate()
    )
    assert s["gm_v"] == pytest.approx(1.0, rel=1e-5)
    assert s["bor_v"] == pytest.approx(bor, rel=1e-4)
    assert s["sf_v"] == pytest.approx(0.5, rel=1e-5)


def test_rest_post_api_diff_pdf():
    ws_old = (
        Sheet("Rev A")
        .define("F := 10 kN", alias="F")
        .define_eval("M := F * 2 m", unit="kN*m", alias="M")
        .worksheet
    )
    ws_new = (
        Sheet("Rev B")
        .define("F := 15 kN", alias="F")
        .define_eval("M := F * 2 m", unit="kN*m", alias="M")
        .worksheet
    )
    resp = client.post(
        "/api/diff/pdf",
        json={
            "old_worksheet": ws_old.model_dump(),
            "new_worksheet": ws_new.model_dump(),
            "include_unchanged": True,
        },
    )
    assert resp.status_code == 200
    assert resp.headers.get("content-type") == "application/pdf"
    assert resp.content.startswith(b"%PDF-") and len(resp.content) > 1500


def test_verification_book_30_cases_38_domains_and_cryo_example():
    rep = run_verification_benchmarks()
    assert rep.ok is True
    assert rep.total_cases >= 30
    assert rep.passed_cases == rep.total_cases
    assert rep.failed_cases == 0
    assert rep.max_rel_error_pct < 0.05

    ids = {c.id for c in rep.cases}
    assert "VB-29" in ids and "VB-30" in ids

    vb_doc = (REPO_ROOT / "docs" / "VERIFICATION_BOOK.md").read_text(encoding="utf-8")
    assert "VB-29" in vb_doc and "VB-30" in vb_doc and f"{rep.total_cases}/{rep.total_cases} PASSED" in vb_doc

    sections = collect_handbook_sections()
    assert len(sections) >= 38
    total_fns = sum(len(s["functions"]) for s in sections)
    assert total_fns >= 187
    mods = {s["module"] for s in sections}
    assert "openmath.standards.marine_cryo_shield" in mods

    fpath = EXAMPLES_DIR / "cryo_lng_tank_and_radiation_shield.omath.json"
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
    assert chk.total_checks >= 2 and chk.ok
    aud = audit_worksheet(ws)
    assert aud.ok is True and aud.grade == "A" and aud.score >= 95
