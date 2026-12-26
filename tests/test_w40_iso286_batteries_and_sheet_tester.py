"""Tests for W40: ISO 286 / GOST 25346 fits, battery pack design, `openmath test` runner (+ JUnit XML), 24-case Verification Book & EV battery example."""

from __future__ import annotations

import json
import pathlib
from xml.etree import ElementTree as ET

import pytest

from openmath.audit_sheet import audit_worksheet
from openmath.checks import extract_design_checks
from openmath.cli import main as cli_main
from openmath.engine.evaluator import evaluate_worksheet
from openmath.handbook_gen import collect_handbook_sections
from openmath.linter import lint_worksheet
from openmath.sdk import Sheet
from openmath.sheet_tester import run_sheet_tests, write_junit_xml
from openmath.standards.fits_and_batteries import battery_pack_design, iso286_fit
from openmath.verification import run_verification_benchmarks

REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent
EXAMPLES_DIR = REPO_ROOT / "examples"


def test_iso286_fits_gost25346_and_battery_pack_design():
    # Ø50 H7/g6 per GOST 25346 / ISO 286-2: ES=+25, EI=0, es=-9, ei=-25, S_max=+50, S_min=+9 um
    assert iso286_fit(50, "H7", "g6", "ES").to("um").magnitude == pytest.approx(25.0, abs=1e-6)
    assert iso286_fit(50, "H7", "g6", "EI").to("um").magnitude == pytest.approx(0.0, abs=1e-6)
    assert iso286_fit(50, "H7", "g6", "es").to("um").magnitude == pytest.approx(-9.0, abs=1e-6)
    assert iso286_fit(50, "H7", "g6", "ei").to("um").magnitude == pytest.approx(-25.0, abs=1e-6)
    assert iso286_fit(50, "H7", "g6", "S_max").to("um").magnitude == pytest.approx(50.0, abs=1e-6)
    assert iso286_fit(50, "H7", "g6", "S_min").to("um").magnitude == pytest.approx(9.0, abs=1e-6)
    assert iso286_fit(50, "H7", "g6", "fit_type") == "clearance"

    # Transition fit Ø50 H7/k6 and interference fit Ø50 H7/p6 & Ø50 H7/s6
    assert iso286_fit(50, "H7", "k6", "fit_type") == "transition"
    assert iso286_fit(50, "H7", "p6", "fit_type") == "interference"
    assert iso286_fit(50, "H7", "s6", "N_min").to("um").magnitude == pytest.approx(18.0, abs=1e-6)

    # Battery pack 14S4P (3.6 V, 5.0 Ah, 2C, 68 g, 18 mOhm)
    v_p = battery_pack_design(3.6, 5.0, 14, 4, 2.0, 68, 18, "V_pack").to("V").magnitude
    e_p = battery_pack_design(3.6, 5.0, 14, 4, 2.0, 68, 18, "E_kWh").to("kWh").magnitude
    i_l = battery_pack_design(3.6, 5.0, 14, 4, 2.0, 68, 18, "I_load").to("A").magnitude
    p_l = battery_pack_design(3.6, 5.0, 14, 4, 2.0, 68, 18, "P_load").to("kW").magnitude
    m_p = battery_pack_design(3.6, 5.0, 14, 4, 2.0, 68, 18, "m_pack").to("kg").magnitude
    e_sp = battery_pack_design(3.6, 5.0, 14, 4, 2.0, 68, 18, "E_spec").to("Wh / kg").magnitude
    p_ht = battery_pack_design(3.6, 5.0, 14, 4, 2.0, 68, 18, "P_heat").to("W").magnitude
    dv = battery_pack_design(3.6, 5.0, 14, 4, 2.0, 68, 18, "dV_load").to("V").magnitude

    assert v_p == pytest.approx(50.4, rel=1e-5)
    assert e_p == pytest.approx(1.008, rel=1e-5)
    assert i_l == pytest.approx(40.0, rel=1e-5)
    assert m_p == pytest.approx(3.808, rel=1e-5)
    assert e_sp == pytest.approx(1008.0 / 3.808, rel=1e-3)
    assert dv == pytest.approx(40.0 * (14 / 4) * 0.018, rel=1e-4)  # 2.52 V
    assert p_ht == pytest.approx((40.0 ** 2) * (14 / 4) * 0.018, rel=1e-4)  # 100.8 W
    assert p_l == pytest.approx((50.4 - 2.52) * 40.0 / 1000.0, rel=1e-4)

    # Engine invocation with Pint units & RU aliases
    s = (
        Sheet("Fits & EV Battery")
        .define_eval("smax := посадка_исо286(50 mm, 'H7', 'g6', 'S_max')", unit="um")
        .define_eval("ep := акб_сборка(3.6 V, 5.0, 14, 4, 2.0, 68 g, 18 mohm, 'E_kWh')", unit="kWh")
        .evaluate()
    )
    assert s["smax"] == pytest.approx(50.0, rel=1e-5)
    assert s["ep"] == pytest.approx(1.008, rel=1e-5)


def test_openmath_sheet_tester_cli_and_junit_xml(tmp_path: pathlib.Path, capsys):
    spec_ok = tmp_path / "ev_pack.omath.test.json"
    spec_ok.write_text(
        json.dumps(
            {
                "name": "EV Battery 14S4P Regression",
                "sheet": str(EXAMPLES_DIR / "ev_battery_pack_and_cooling.omath.json"),
                "checks_pass": True,
                "min_grade": "A",
                "strict_lint": True,
                "assertions": [
                    {"var": "E_pack", "expected": 1.008, "unit": "kWh", "rel_tol": 1e-3},
                    {"var": "P_heat", "expected": 100.8, "unit": "W", "rel_tol": 1e-3},
                    {"var": "S_max", "expected": 50.0, "unit": "um", "rel_tol": 1e-4},
                ],
            },
            indent=2,
        ),
        encoding="utf-8",
    )

    rep = run_sheet_tests([spec_ok])
    assert rep.ok is True
    assert rep.total_cases == 1 and rep.passed_cases == 1 and rep.failed_assertions == 0

    junit_file = tmp_path / "junit.xml"
    rc = cli_main(["test", str(spec_ok), "--junit-xml", str(junit_file), "--json"])
    assert rc == 0
    cli_payload = json.loads(capsys.readouterr().out)
    assert cli_payload["ok"] is True and cli_payload["passed_cases"] == 1
    assert junit_file.is_file()

    tree = ET.parse(junit_file)
    root = tree.getroot()
    assert root.tag == "testsuites"
    assert root.attrib["tests"] == "1" and root.attrib["failures"] == "0"

    # Negative regression test: intentionally wrong expected value must return exit code 1 and write <failure>
    spec_fail = tmp_path / "bad.omath.test.json"
    spec_fail.write_text(
        json.dumps(
            {
                "name": "Intentional Failure",
                "sheet": str(EXAMPLES_DIR / "ev_battery_pack_and_cooling.omath.json"),
                "assertions": [{"var": "E_pack", "expected": 99.0, "unit": "kWh", "rel_tol": 1e-3}],
            }
        ),
        encoding="utf-8",
    )
    junit_fail = tmp_path / "junit_fail.xml"
    rc_fail = cli_main(["test", str(spec_fail), "--junit-xml", str(junit_fail)])
    assert rc_fail == 1
    assert "<failure" in junit_fail.read_text(encoding="utf-8")


def test_verification_book_24_cases_35_domains_and_ev_example():
    rep = run_verification_benchmarks()
    assert rep.ok is True
    assert rep.total_cases >= 24
    assert rep.passed_cases == rep.total_cases
    assert rep.failed_cases == 0
    assert rep.max_rel_error_pct < 0.05

    ids = {c.id for c in rep.cases}
    assert "VB-23" in ids and "VB-24" in ids

    vb_doc = (REPO_ROOT / "docs" / "VERIFICATION_BOOK.md").read_text(encoding="utf-8")
    assert "VB-23" in vb_doc and "VB-24" in vb_doc and f"{rep.total_cases}/{rep.total_cases} PASSED" in vb_doc

    sections = collect_handbook_sections()
    assert len(sections) >= 35
    mods = {s["module"] for s in sections}
    assert "openmath.standards.fits_and_batteries" in mods

    fpath = EXAMPLES_DIR / "ev_battery_pack_and_cooling.omath.json"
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
