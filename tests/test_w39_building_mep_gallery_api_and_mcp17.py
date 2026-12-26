"""Tests for W39: Building MEP (lighting SP 52, fire sprinklers SP 485, Manning channel), GET /api/gallery/html, MCP 17 tools & 22-case Verification Book."""

from __future__ import annotations

import math
import pathlib

import pytest
from fastapi.testclient import TestClient

from openmath.handbook_gen import collect_handbook_sections
from openmath.mcp_server import TOOLS_SPEC, dispatch_tool_call
from openmath.sdk import Sheet
from openmath.server import app
from openmath.standards.building_mep import (
    lighting_lumen_method,
    manning_open_channel,
    sprinkler_flow_calc,
)
from openmath.verification import run_verification_benchmarks

REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent
EXAMPLES_DIR = REPO_ROOT / "examples"
client = TestClient(app)


def test_building_mep_lighting_sprinkler_and_manning():
    # SP 52 Lighting: E_req=400 lx, A=120 m^2, 4800 lm/fixture, UF=0.65, MF=0.80 -> flux_req=92307.7 -> 20 fixtures
    n_fix = lighting_lumen_method(400, 120, 4800, 0.65, 0.80, "n_fixtures")
    e_act = lighting_lumen_method(400, 120, 4800, 0.65, 0.80, "E_actual").to("lux").magnitude
    flux_tot = lighting_lumen_method(400, 120, 4800, 0.65, 0.80, "flux_total").to("lumen").magnitude
    assert n_fix == 20
    assert e_act == pytest.approx((20 * 4800 * 0.65 * 0.80) / 120.0, rel=1e-4)
    assert e_act >= 400.0
    assert flux_tot == pytest.approx(96000.0, rel=1e-5)

    # Fire sprinklers: K=80 L/(min*bar^0.5), P=1.44 bar (sqrt=1.2), 12 heads, 60 min
    q_lps = sprinkler_flow_calc(80, 1.44, 12, 60, "Q_lps").to("L / s").magnitude
    q_m3h = sprinkler_flow_calc(80, 1.44, 12, 60, "Q_m3h").to("m**3 / hour").magnitude
    v_tank = sprinkler_flow_calc(80, 1.44, 12, 60, "V_tank").to("m**3").magnitude
    assert q_lps == pytest.approx(12 * 80 * 1.2 / 60.0, rel=1e-4)  # 19.2 L/s
    assert q_m3h == pytest.approx(q_lps * 3.6, rel=1e-4)
    assert v_tank == pytest.approx(q_m3h * 1.0, rel=1e-4)

    # Manning open channel: rectangular b=2 m, y=1 m, S=0.001, n=0.013 -> A=2, Rh=0.5, v=1.5319 m/s, Q=3.0638 m^3/s
    area = manning_open_channel(2.0, 1.0, 0.001, 0.013, 0.0, "A").to("m**2").magnitude
    rh = manning_open_channel(2.0, 1.0, 0.001, 0.013, 0.0, "R_h").to("m").magnitude
    vel = manning_open_channel(2.0, 1.0, 0.001, 0.013, 0.0, "v").to("m / s").magnitude
    q_ch = manning_open_channel(2.0, 1.0, 0.001, 0.013, 0.0, "Q").to("m**3 / s").magnitude
    fr = manning_open_channel(2.0, 1.0, 0.001, 0.013, 0.0, "Fr")
    regime = manning_open_channel(2.0, 1.0, 0.001, 0.013, 0.0, "regime")
    assert area == pytest.approx(2.0, rel=1e-5)
    assert rh == pytest.approx(0.5, rel=1e-5)
    assert vel == pytest.approx((1.0 / 0.013) * (0.5 ** (2.0 / 3.0)) * math.sqrt(0.001), rel=1e-4)
    assert q_ch == pytest.approx(2.0 * vel, rel=1e-4)
    assert 0.4 < fr < 0.6 and regime == "subcritical"

    # Engine invocation with Pint units & RU aliases
    s = (
        Sheet("Building MEP")
        .define_eval("n_l := освещение_люмен(400 lx, 120 m^2, 4800 lm, 0.65, 0.80, 'n_fixtures')")
        .define_eval("q_sp := спринклер_расход(80, 144 kPa, 12, 60 min, 'Q_lps')", unit="L/s")
        .define_eval("q_m := канал_маннинг(2 m, 1 m, 0.001, 0.013, 0, 'Q')", unit="m^3/s")
        .evaluate()
    )
    assert s["n_l"] == pytest.approx(20.0, rel=1e-5)
    assert s["q_sp"] == pytest.approx(19.2, rel=1e-3)
    assert s["q_m"] == pytest.approx(q_ch, rel=1e-3)


def test_rest_gallery_html_and_mcp_17_tools():
    # REST GET /api/gallery/html
    resp = client.get("/api/gallery/html")
    assert resp.status_code == 200
    assert "text/html" in resp.headers.get("content-type", "")
    body = resp.text
    assert "OpenMath Engineering Calculations Gallery" in body
    assert "<svg" in body
    assert "beam_bending_sopromat.omath.json" in body
    assert "cdn.jsdelivr.net" not in body and "unpkg.com" not in body

    # MCP server has >= 17 tools including audit_worksheet and verify_benchmarks
    assert len(TOOLS_SPEC) >= 17
    names = {t["name"] for t in TOOLS_SPEC}
    assert "audit_worksheet" in names and "verify_benchmarks" in names

    # Direct MCP dispatch calls
    aud = dispatch_tool_call(
        "audit_worksheet",
        {"path": str(EXAMPLES_DIR / "beam_bending_sopromat.omath.json")},
    )
    assert aud["ok"] is True and aud["passed"] is True and aud["grade"] == "A" and aud["score"] >= 90

    vb = dispatch_tool_call("verify_benchmarks", {})
    assert vb["ok"] is True and vb["total_cases"] >= 22 and vb["passed_cases"] == vb["total_cases"]

    # Streamable HTTP POST /mcp call for verify_benchmarks
    r_mcp = client.post(
        "/mcp",
        json={
            "jsonrpc": "2.0",
            "id": 39,
            "method": "tools/call",
            "params": {"name": "verify_benchmarks", "arguments": {}},
        },
    )
    assert r_mcp.status_code == 200
    sc = r_mcp.json()["result"]["structuredContent"]
    assert sc["ok"] is True and sc["total_cases"] >= 22


def test_verification_book_22_cases_and_34_handbook_domains():
    rep = run_verification_benchmarks()
    assert rep.ok is True
    assert rep.total_cases >= 22
    assert rep.passed_cases == rep.total_cases
    assert rep.failed_cases == 0
    assert rep.max_rel_error_pct < 0.05

    ids = {c.id for c in rep.cases}
    assert "VB-21" in ids and "VB-22" in ids

    vb_doc = (REPO_ROOT / "docs" / "VERIFICATION_BOOK.md").read_text(encoding="utf-8")
    assert "VB-21" in vb_doc and "VB-22" in vb_doc and f"{rep.total_cases}/{rep.total_cases} PASSED" in vb_doc

    sections = collect_handbook_sections()
    assert len(sections) >= 34
    mods = {s["module"] for s in sections}
    assert "openmath.standards.building_mep" in mods
