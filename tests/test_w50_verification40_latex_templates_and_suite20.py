"""Wave W50 tests: 40-case Verification Book, LaTeX publication templates (article/gost/ieee) & 20-case official suite."""

from __future__ import annotations

import json
import pathlib

import pytest
from fastapi.testclient import TestClient

from openmath import Sheet
from openmath.cli import main as cli_main
from openmath.engine.evaluator import evaluate_worksheet
from openmath.exporters import LATEX_TEMPLATES, export_latex, worksheet_to_latex
from openmath.models import Worksheet
from openmath.server import create_app
from openmath.sheet_tester import run_sheet_tests
from openmath.verification import _extract_numeric_field_from_repr, run_verification_benchmarks

REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent
EXAMPLES_DIR = REPO_ROOT / "examples"
BEAM_EXAMPLE = EXAMPLES_DIR / "beam_bending_sopromat.omath.json"
OFFICIAL_SUITE = EXAMPLES_DIR / "official_suite.omath.test.json"


class TestVerificationBook40:
    def test_milestone_40_analytical_benchmarks_all_pass(self) -> None:
        rep = run_verification_benchmarks()
        assert rep.ok is True, f"Failed cases: {[c.model_dump() for c in rep.cases if not c.passed]}"
        assert rep.total_cases >= 40
        assert rep.passed_cases == rep.total_cases
        assert rep.failed_cases == 0
        assert rep.max_rel_error_pct < 0.05

        by_id = {c.id: c for c in rep.cases}
        assert "VB-39" in by_id and by_id["VB-39"].passed is True
        assert by_id["VB-39"].computed == pytest.approx(130.0, rel=1e-4)

        assert "VB-40" in by_id and by_id["VB-40"].passed is True
        assert by_id["VB-40"].computed == pytest.approx(10.0 * (20.0 ** 3) / 12.0, rel=1e-4)

        doc = (REPO_ROOT / "docs" / "VERIFICATION_BOOK.md").read_text(encoding="utf-8")
        assert "VB-39" in doc and "VB-40" in doc
        assert f"{rep.passed_cases}/{rep.total_cases} PASSED" in doc

    def test_numpy2_repr_field_extractor_without_literal_eval(self) -> None:
        np2_repr = (
            "{'kind': 'principal_stresses_3d', "
            "'sigma1': <Quantity(np.float64(130.0), 'megapascal')>, "
            "'Ix': np.float64(6666.666666666667), "
            "'u_max': np.float64(1.9999985), "
            "'vectors': array([[1.0, 0.0], [0.0, 1.0]])}"
        )
        assert _extract_numeric_field_from_repr(np2_repr, "sigma1") == pytest.approx(130.0)
        assert _extract_numeric_field_from_repr(np2_repr, "Ix") == pytest.approx(6666.6666667, rel=1e-6)
        assert _extract_numeric_field_from_repr(np2_repr, "u_max") == pytest.approx(1.9999985, rel=1e-6)


class TestLatexPublicationTemplates:
    def test_article_gost_and_ieee_templates_sdk_cli_and_api(self, tmp_path: pathlib.Path) -> None:
        assert LATEX_TEMPLATES == ("article", "gost", "ieee")
        ws = evaluate_worksheet(Worksheet.model_validate(json.loads(BEAM_EXAMPLE.read_text(encoding="utf-8"))))

        # 1. Default article template
        tex_art, _ = worksheet_to_latex(ws, template="article", auto_evaluate=False)
        assert r"\documentclass[12pt,a4paper]{article}" in tex_art
        assert r"\begin{document}" in tex_art and r"\end{document}" in tex_art

        # 2. GOST 14pt A4 template with 30/15/20/20 margins & booktabs Design Checks table
        tex_gost, _ = worksheet_to_latex(ws, template="gost", auto_evaluate=False)
        assert r"\documentclass[14pt,a4paper]{extarticle}" in tex_gost
        assert r"left=30mm,right=15mm,top=20mm,bottom=20mm" in tex_gost
        assert r"\usepackage[russian]{babel}" in tex_gost
        assert r"\usepackage{booktabs}" in tex_gost
        assert "Ведомость проверок расчёта (ГОСТ)" in tex_gost
        assert r"\toprule" in tex_gost and r"\bottomrule" in tex_gost

        # 3. IEEE two-column conference template
        tex_ieee, _ = worksheet_to_latex(ws, template="ieee", auto_evaluate=False)
        assert r"\documentclass[conference]{IEEEtran}" in tex_ieee
        assert r"\IEEEoverridecommandlockouts" in tex_ieee
        assert r"\columnwidth" in tex_ieee

        # Invalid template rejected
        with pytest.raises(ValueError):
            worksheet_to_latex(ws, template="unknown_style", auto_evaluate=False)

        # CLI `openmath export ... --latex-template gost|ieee`
        out_gost = tmp_path / "beam_gost.tex"
        out_ieee = tmp_path / "beam_ieee.tex"
        assert cli_main(["export", str(BEAM_EXAMPLE), "-o", str(out_gost), "--latex-template", "gost"]) == 0
        assert cli_main(["export", str(BEAM_EXAMPLE), "-o", str(out_ieee), "--latex-template", "ieee"]) == 0
        assert r"left=30mm,right=15mm,top=20mm,bottom=20mm" in out_gost.read_text(encoding="utf-8")
        assert r"\documentclass[conference]{IEEEtran}" in out_ieee.read_text(encoding="utf-8")

        # SDK `Sheet.to_latex(template=...)`
        s = Sheet.from_worksheet(ws)
        sdk_ieee = s.to_latex(template="ieee")
        assert isinstance(sdk_ieee, str) and r"\documentclass[conference]{IEEEtran}" in sdk_ieee
        sdk_gost_path = s.to_latex(tmp_path / "sdk_gost.tex", template="gost")
        assert isinstance(sdk_gost_path, pathlib.Path) and sdk_gost_path.is_file()

        # REST API `POST /api/export/latex?template=gost|ieee`
        client = TestClient(create_app())
        r_g = client.post("/api/export/latex?template=gost", json=ws.model_dump())
        assert r_g.status_code == 200
        assert r"left=30mm,right=15mm,top=20mm,bottom=20mm" in r_g.text

        r_i = client.post("/api/export/latex?template=ieee", json=ws.model_dump())
        assert r_i.status_code == 200
        assert r"\documentclass[conference]{IEEEtran}" in r_i.text

        r_bad = client.post("/api/export/latex?template=bogus", json=ws.model_dump())
        assert r_bad.status_code == 400


class TestOfficialSuite20:
    def test_official_suite_20_cases_and_100_plus_assertions_pass(self) -> None:
        raw = json.loads(OFFICIAL_SUITE.read_text(encoding="utf-8"))
        cases = raw["cases"]
        sheets = [c["sheet"] for c in cases]
        assert len(cases) == 20
        assert len(set(sheets)) == 20, "Official suite must contain 20 unique example sheets"

        for required in (
            "newmark_seismic_mdof_response.omath.json",
            "aerospace_isa_and_orbital_mission.omath.json",
            "cnc_ballscrew_servo_drive.omath.json",
            "pv_wind_hybrid_microgrid.omath.json",
            "seismic_building_sp14_analysis.omath.json",
        ):
            assert required in sheets

        rep = run_sheet_tests([str(OFFICIAL_SUITE)])
        assert rep.ok is True, f"Suite failures: {[c.model_dump() for c in rep.cases if not c.ok]}"
        assert rep.total_cases == 20
        assert rep.passed_cases == 20
        assert rep.failed_cases == 0
        assert rep.total_assertions >= 100
