"""Tests for W34: Electrical power systems (PFC, IEC 60909 SC, transformers), auto-handbook generator, and GET /api/verify-benchmarks."""

from __future__ import annotations

import json
import pathlib

import pytest
from fastapi.testclient import TestClient

from openmath.cli import main as cli_main
from openmath.handbook_gen import collect_handbook_sections, generate_function_reference_markdown
from openmath.sdk import Sheet
from openmath.server import app
from openmath.standards.power_systems import (
    power_factor_correction,
    short_circuit_3ph,
    transformer_losses_efficiency,
)

REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent
client = TestClient(app)


def test_power_systems_pfc_short_circuit_and_transformer():
    # Power factor correction: 100 kW from cos=0.75 to cos=0.95 at 400 V / 50 Hz
    qc = power_factor_correction(100, 0.75, 0.95, 400, 50, "Q_c").to("kVA").magnitude
    c_delta = power_factor_correction(100, 0.75, 0.95, 400, 50, "C_delta").to("uF").magnitude
    c_star = power_factor_correction(100, 0.75, 0.95, 400, 50, "C_star").to("uF").magnitude
    i1 = power_factor_correction(100, 0.75, 0.95, 400, 50, "I_before").to("A").magnitude
    i2 = power_factor_correction(100, 0.75, 0.95, 400, 50, "I_after").to("A").magnitude
    assert qc == pytest.approx(55.324, rel=1e-2)
    assert c_star == pytest.approx(3.0 * c_delta, rel=1e-3)
    assert i1 > i2 > 140.0

    # 3-phase short-circuit behind 1000 kVA, 400 V, u_k=6% transformer
    # Z_tr = 0.06 * 400^2 / 1e6 = 9.6 mOhm; I_k3 ~ 1.05 * 400 / (sqrt(3) * 0.0096) ~ 25.26 kA
    ik3 = short_circuit_3ph(1000, 400, 6.0, 0, 0, "I_k3").to("kA").magnitude
    iud = short_circuit_3ph(1000, 400, 6.0, 0, 0, "i_ud").to("kA").magnitude
    ztot = short_circuit_3ph(1000, 400, 6.0, 0, 0, "Z_total").to("milliohm").magnitude
    assert ztot == pytest.approx(9.6, rel=1e-3)
    assert 24.0 < ik3 < 27.0
    assert iud > ik3 * 2.0

    # 1000 kVA transformer: P_0 = 1.8 kW, P_k = 10.5 kW, beta = 0.75
    ploss = transformer_losses_efficiency(1000, 1.8, 10.5, 0.75, 0.85, "P_loss").to("kW").magnitude
    eta = transformer_losses_efficiency(1000, 1.8, 10.5, 0.75, 0.85, "eta_pct")
    bopt = transformer_losses_efficiency(1000, 1.8, 10.5, 0.75, 0.85, "load_optimal")
    assert ploss == pytest.approx(1.8 + (0.75 ** 2) * 10.5, rel=1e-3)
    assert 98.0 < eta < 99.5
    assert bopt == pytest.approx((1.8 / 10.5) ** 0.5, rel=1e-3)

    # Engine invocation with Pint units & RU aliases
    s = (
        Sheet("Power Systems")
        .define_eval("Ik := ток_кз_3ф(1000 kVA, 400 V, 6, 0, 0, 'I_k3')", unit="kA")
        .define_eval("eta_tr := трансформатор_кпд(1000 kVA, 1.8 kW, 10.5 kW, 0.75, 0.85, 'eta_pct')")
        .evaluate()
    )
    assert s["Ik"] == pytest.approx(ik3, rel=1e-3)
    assert s["eta_tr"] == pytest.approx(eta, rel=1e-3)


def test_handbook_generator_cli_and_committed_doc(capsys):
    sections = collect_handbook_sections()
    assert len(sections) >= 25
    assert all(len(s["functions"]) >= 1 for s in sections)
    total_fns = sum(len(s["functions"]) for s in sections)
    assert total_fns >= 100

    # CLI `openmath handbook --json`
    assert cli_main(["handbook", "--json"]) == 0
    cli_data = json.loads(capsys.readouterr().out)
    assert len(cli_data["sections"]) == len(sections)

    # Committed docs/FUNCTION_REFERENCE.md must exist and match live generator cleanly
    doc_path = REPO_ROOT / "docs" / "FUNCTION_REFERENCE.md"
    assert doc_path.is_file(), "Missing docs/FUNCTION_REFERENCE.md"
    committed = doc_path.read_text(encoding="utf-8")
    assert "power_factor_correction" in committed
    assert "fem_plane_stress" in committed
    assert "steam_sat_pressure" in committed
    assert "C:\\" not in committed and "F:\\" not in committed
    assert committed == generate_function_reference_markdown()


def test_api_verify_benchmarks_endpoint():
    resp = client.get("/api/verify-benchmarks")
    assert resp.status_code == 200
    body = resp.json()
    assert body["ok"] is True
    assert body["total_cases"] >= 15
    assert body["passed_cases"] == body["total_cases"]
    assert body["failed_cases"] == 0
    assert body["max_rel_error_pct"] < 0.05
    assert len(body["cases"]) == body["total_cases"]
