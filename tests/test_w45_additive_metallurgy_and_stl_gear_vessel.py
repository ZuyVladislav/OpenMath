"""Tests for W45: 40th domain Additive/Metallurgy, watertight 3D STL spur_gear & pressure_vessel (CLI + REST), and 32-case Verification Book."""

from __future__ import annotations

import json
import pathlib

import pytest
from fastapi.testclient import TestClient

from openmath.cad.stl_exporter import STL_PART_KINDS, build_gost_part_stl
from openmath.cli import main as cli_main
from openmath.handbook_gen import collect_handbook_sections
from openmath.sdk import Sheet
from openmath.server import app
from openmath.standards.additive_metallurgy import (
    fdm_print_estimate,
    hardness_to_uts,
    slm_energy_density,
    steel_carbon_equivalent,
)
from openmath.verification import run_verification_benchmarks

REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent
client = TestClient(app)


def test_additive_slm_fdm_and_metallurgy_cev_hardness():
    # SLM: P=200 W, v=800 mm/s, hatch=0.10 mm, layer=0.03 mm -> E_v = 83.3333 J/mm^3, build_rate = 8.64 cm^3/h
    ev = slm_energy_density(200, 800, 0.10, 0.03, "E_v").to("J / mm**3").magnitude
    br = slm_energy_density(200, 800, 0.10, 0.03, "build_rate").to("cm**3 / hour").magnitude
    reg = slm_energy_density(200, 800, 0.10, 0.03, "regime")
    assert ev == pytest.approx(200.0 / 2.4, rel=1e-4)
    assert br == pytest.approx(2.4 * 3.6, rel=1e-4)
    assert reg == "optimal_conduction"

    # FDM: 100 cm^3 at 100% infill PLA (1.24 g/cm^3), flow 10 mm^3/s, $25/kg
    m_g = fdm_print_estimate(100.0, 100.0, 1.24, 10.0, 25.0, "mass_g").to("g").magnitude
    t_h = fdm_print_estimate(100.0, 100.0, 1.24, 10.0, 25.0, "time_h").to("hour").magnitude
    cost = fdm_print_estimate(100.0, 100.0, 1.24, 10.0, 25.0, "cost")
    assert m_g == pytest.approx(124.0, rel=1e-4)
    assert t_h == pytest.approx(100_000.0 / 10.0 / 3600.0, rel=1e-4)
    assert cost == pytest.approx(0.124 * 25.0, rel=1e-4)

    # IIW Carbon Equivalent: C=0.18, Mn=1.20, Cr=0.25, Mo=0.10, V=0.05, Ni=0.30, Cu=0.15 -> CEV = 0.49
    cev = steel_carbon_equivalent(0.18, 1.20, 0.25, 0.10, 0.05, 0.30, 0.15, "CEV")
    pcm = steel_carbon_equivalent(0.18, 1.20, 0.25, 0.10, 0.05, 0.30, 0.15, "Pcm")
    weld = steel_carbon_equivalent(0.18, 1.20, 0.25, 0.10, 0.05, 0.30, 0.15, "weldability")
    t_pre = steel_carbon_equivalent(0.18, 1.20, 0.25, 0.10, 0.05, 0.30, 0.15, "T_preheat_C")
    assert cev == pytest.approx(0.49, rel=1e-5)
    assert 0.20 < pcm < 0.35
    assert weld == "fair_preheat"
    assert t_pre == pytest.approx(350.0 * (0.09 ** 0.5), rel=1e-3)

    # ASTM E140 hardness <-> UTS
    rm_200hb = hardness_to_uts(200, "HB", "Rm").to("MPa").magnitude
    hv_30hrc = hardness_to_uts(30, "HRC", "HV")
    hb_back = hardness_to_uts(965, "Rm", "HB")
    assert rm_200hb == pytest.approx(680.0, rel=1e-3)
    assert hv_30hrc == pytest.approx(302.0, rel=1e-3)
    assert hb_back == pytest.approx(286.0, rel=1e-2)

    # Engine invocation with Pint units & RU aliases
    s = (
        Sheet("Additive & Metallurgy")
        .define_eval("ev_v := слм_энергия(200 W, 800 mm/s, 100 um, 30 um, 'E_v')", unit="J/mm^3")
        .define_eval("cev_v := углерод_эквивалент(0.18, 1.20, 0.25, 0.10, 0.05, 0.30, 0.15, 'CEV')")
        .define_eval("rm_v := твердость_предел(200, 'HB', 'Rm')", unit="MPa")
        .evaluate()
    )
    assert s["ev_v"] == pytest.approx(83.3333, rel=1e-4)
    assert s["cev_v"] == pytest.approx(0.49, rel=1e-5)
    assert s["rm_v"] == pytest.approx(680.0, rel=1e-3)


def test_watertight_stl_spur_gear_and_pressure_vessel_cli_and_api(tmp_path: pathlib.Path, capsys):
    assert "spur_gear" in STL_PART_KINDS and "pressure_vessel" in STL_PART_KINDS

    # Direct builder: spur_gear (ASCII & Binary)
    gear_bytes, gear_meta = build_gost_part_stl(
        "spur_gear",
        params={"m": 4.0, "z": 20.0, "b_w": 28.0, "d_bore": 24.0},
        binary=False,
    )
    assert gear_meta["is_watertight"] is True and gear_meta["open_edges"] == 0
    assert gear_meta["volume_mm3"] > 0 and gear_meta["degenerate_triangles"] == 0
    assert gear_bytes.startswith(b"solid openmath_spur_gear")

    # Direct builder: pressure_vessel (Binary STL)
    ves_bytes, ves_meta = build_gost_part_stl(
        "pressure_vessel",
        params={"D_in": 800.0, "L_cyl": 1600.0, "s_wall": 12.0},
        binary=True,
        segments=24,
    )
    assert ves_meta["is_watertight"] is True and ves_meta["open_edges"] == 0
    assert ves_meta["volume_mm3"] > 0 and ves_meta["degenerate_triangles"] == 0
    assert len(ves_bytes) == 84 + 50 * ves_meta["triangle_count"]

    # CLI `openmath cad stl spur_gear`
    cli_stl = tmp_path / "gear.stl"
    rc = cli_main(["cad", "stl", "spur_gear", "--set", "m=3,z=18,b_w=22,d_bore=16", "-o", str(cli_stl)])
    assert rc == 0 and cli_stl.is_file()
    cli_meta = json.loads(capsys.readouterr().out)
    assert cli_meta["is_watertight"] is True and cli_meta["kind"] == "spur_gear"

    # REST POST /api/cad/stl for pressure_vessel
    r_api = client.post(
        "/api/cad/stl",
        json={
            "kind": "pressure_vessel",
            "params": {"D_in": 600.0, "L_cyl": 1200.0, "s_wall": 10.0},
            "binary": True,
            "response_format": "json",
        },
    )
    assert r_api.status_code == 200
    body = r_api.json()
    assert body["is_watertight"] is True and body["open_edges"] == 0 and body["stl_base64"]


def test_40_domains_194_functions_and_32_verification_benchmarks():
    sections = collect_handbook_sections()
    assert len(sections) >= 40
    total_fns = sum(len(s["functions"]) for s in sections)
    assert total_fns >= 194
    mods = {s["module"] for s in sections}
    assert "openmath.standards.additive_metallurgy" in mods

    rep = run_verification_benchmarks()
    assert rep.ok is True
    assert rep.total_cases >= 32
    assert rep.passed_cases == rep.total_cases
    assert rep.failed_cases == 0
    assert rep.max_rel_error_pct < 0.05

    ids = {c.id for c in rep.cases}
    assert "VB-31" in ids and "VB-32" in ids
    vb_doc = (REPO_ROOT / "docs" / "VERIFICATION_BOOK.md").read_text(encoding="utf-8")
    assert "VB-31" in vb_doc and "VB-32" in vb_doc and f"{rep.total_cases}/{rep.total_cases} PASSED" in vb_doc
