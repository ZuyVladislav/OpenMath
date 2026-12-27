"""Wave W53 tests: 50-case Verification Book milestone, Excel 'Проверки' sheet with live formulas & docs/COOKBOOK.md."""

from __future__ import annotations

import json
import pathlib
import re
import zipfile

import pytest
from lxml import etree

from openmath.engine.evaluator import evaluate_worksheet
from openmath.exporters.xlsx_exporter import export_xlsx, worksheet_to_xlsx_bytes
from openmath.models import Worksheet
from openmath.verification import run_verification_benchmarks

REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent
DOCS_DIR = REPO_ROOT / "docs"
BEAM_EXAMPLE = REPO_ROOT / "examples" / "beam_bending_sopromat.omath.json"
COLUMN_EXAMPLE = REPO_ROOT / "examples" / "steel_column_baseplate_sp16.omath.json"


class TestVerificationBook50Milestone:
    def test_milestone_50_analytical_benchmarks_all_pass(self) -> None:
        rep = run_verification_benchmarks()
        assert rep.ok is True, f"Failed benchmarks: {[c.model_dump() for c in rep.cases if not c.passed]}"
        assert rep.total_cases >= 50
        assert rep.passed_cases == rep.total_cases
        assert rep.failed_cases == 0

        by_id = {c.id: c for c in rep.cases}
        for cid in ("VB-46", "VB-47", "VB-48", "VB-49", "VB-50"):
            assert cid in by_id, f"Missing {cid} in Verification Book"
            assert by_id[cid].passed is True

        assert by_id["VB-46"].rel_error_pct <= 0.5
        assert by_id["VB-47"].rel_error_pct <= 0.01
        assert by_id["VB-48"].rel_error_pct <= 0.1
        assert by_id["VB-49"].computed == pytest.approx(6.0, rel=1e-6)
        assert by_id["VB-50"].computed == pytest.approx(23.0, rel=1e-6)

        doc = (DOCS_DIR / "VERIFICATION_BOOK.md").read_text(encoding="utf-8")
        for cid in ("VB-46", "VB-47", "VB-48", "VB-49", "VB-50"):
            assert cid in doc
        assert f"{rep.passed_cases}/{rep.total_cases} PASSED" in doc


class TestXlsxChecksSheetLiveFormulas:
    @pytest.mark.parametrize("example_path", [BEAM_EXAMPLE, COLUMN_EXAMPLE])
    def test_xlsx_contains_monochrome_checks_sheet_with_live_excel_formulas(
        self,
        example_path: pathlib.Path,
        tmp_path: pathlib.Path,
    ) -> None:
        ws = evaluate_worksheet(Worksheet.model_validate(json.loads(example_path.read_text(encoding="utf-8"))))
        out_xlsx = export_xlsx(ws, tmp_path / f"{example_path.stem}.xlsx", auto_evaluate=False)
        assert out_xlsx.is_file() and zipfile.is_zipfile(out_xlsx)

        raw_bytes = worksheet_to_xlsx_bytes(ws, auto_evaluate=False)
        assert len(raw_bytes) > 1500

        with zipfile.ZipFile(out_xlsx, "r") as zf:
            wb_root = etree.fromstring(zf.read("xl/workbook.xml"))
            sheet_names = [el.get("name") for el in wb_root.findall(".//{*}sheet")]
            assert sheet_names == ["Исходные данные", "Результаты расчета", "Таблицы", "Проверки"]

            # Strict monochrome: zero solid colored fills in xl/styles.xml
            styles_xml = zf.read("xl/styles.xml").decode("utf-8")
            assert 'patternType="solid"' not in styles_xml

            # Inspect 4th worksheet ('Проверки') for live OOXML <f> formulas
            sheet4_root = etree.fromstring(zf.read("xl/worksheets/sheet4.xml"))
            formulas = [f.text or "" for f in sheet4_root.findall(".//{*}f")]
            assert len(formulas) >= 2, f"Expected live Excel formulas in Проверки sheet, got {formulas}"
            assert any(f.startswith("IF(") for f in formulas), f"Missing =IF(...) formula in {formulas}"
            assert any("COUNTIF(" in f for f in formulas), f"Missing =IF(COUNTIF(...)) verdict formula in {formulas}"
            assert any(f.startswith("MAX(") for f in formulas), f"Missing =MAX(...) utilization formula in {formulas}"


class TestCookbookDocumentation:
    def test_cookbook_exists_has_8_recipes_and_passes_hygiene(self) -> None:
        cookbook = DOCS_DIR / "COOKBOOK.md"
        assert cookbook.is_file()
        txt = cookbook.read_text(encoding="utf-8")

        recipes = re.findall(r"^##\s+Рецепт\s+\d+\.", txt, flags=re.MULTILINE)
        assert len(recipes) == 8, f"Expected 8 cookbook recipes, found {len(recipes)}"

        for snippet in (
            "from openmath import Sheet",
            "openmath batch",
            "openmath optimize",
            "fem_winkler_beam",
            "openmath convert-dir",
            "openmath ci-init",
            "openmath test",
            "openmath cad dxf",
            "--gost-frame",
            "openmath cad stl",
            "openmath cad step-macro",
            "openmath bom",
        ):
            assert snippet in txt, f"Missing '{snippet}' in docs/COOKBOOK.md"

        # Zero local developer paths & zero broken relative links
        assert not re.search(r"(?:[A-Za-z]:\\|/Users/|/home/|file://)", txt)
        stripped = re.sub(r"```.*?```", "", txt, flags=re.DOTALL)
        for m in re.finditer(r"\[[^\]]+\]\(([^)]+)\)", stripped):
            target = m.group(1).strip().split("#", 1)[0]
            if target and not target.startswith(("http://", "https://")):
                assert (cookbook.parent / target).resolve().exists(), f"Broken link in COOKBOOK.md: {target}"
