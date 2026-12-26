"""Wave W47 tests: bidirectional Jupyter Notebook (.ipynb) exporter & GOST DOCX hardening."""

from __future__ import annotations

import json
import pathlib
import zipfile

import pytest
from fastapi.testclient import TestClient
from lxml import etree

from openmath import Sheet, import_jupyter_notebook
from openmath.checks import extract_design_checks
from openmath.cli import main as cli_main
from openmath.engine.evaluator import evaluate_worksheet
from openmath.exporters import (
    export_docx,
    export_ipynb,
    validate_docx_ooxml,
    worksheet_to_ipynb,
    worksheet_to_ipynb_dict,
)
from openmath.exporters.omml import M_NS, W_NS
from openmath.models import Worksheet
from openmath.server import create_app

REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent
BEAM_EXAMPLE = REPO_ROOT / "examples" / "beam_bending_sopromat.omath.json"
COLUMN_EXAMPLE = REPO_ROOT / "examples" / "steel_column_baseplate_sp16.omath.json"


def _load_example(path: pathlib.Path) -> Worksheet:
    raw = json.loads(path.read_text(encoding="utf-8"))
    return evaluate_worksheet(Worksheet.model_validate(raw))


class TestJupyterIpynbExporter:
    def test_nbformat45_structure_and_executable_code_cells(self, tmp_path: pathlib.Path) -> None:
        ws = _load_example(BEAM_EXAMPLE)
        nb = worksheet_to_ipynb_dict(ws, auto_evaluate=False)

        assert nb["nbformat"] == 4
        assert nb["nbformat_minor"] == 5
        assert nb["metadata"]["kernelspec"]["name"] == "python3"
        assert nb["metadata"]["language_info"]["name"] == "python"
        assert nb["metadata"]["openmath"]["title"] == ws.title

        cells = nb["cells"]
        assert len(cells) >= 5

        ids = [c["id"] for c in cells]
        assert len(ids) == len(set(ids)), "All nbformat 4.5 cell IDs must be unique"

        md_cells = [c for c in cells if c["cell_type"] == "markdown"]
        code_cells = [c for c in cells if c["cell_type"] == "code"]
        assert len(md_cells) >= 2
        assert len(code_cells) >= 2

        # Setup cell configures Pint (`openmath.units`)
        setup_src = "".join(code_cells[0]["source"])
        assert "openmath.units" in setup_src and "pint" in setup_src

        # Math code cells include LaTeX comments and execute cleanly in pure Python
        exec_ns: dict[str, object] = {}
        full_code_chunks: list[str] = []
        for c in code_cells:
            assert "execution_count" in c and "outputs" in c
            src = "".join(c["source"])
            full_code_chunks.append(src)
        combined_code = "\n\n".join(full_code_chunks)
        assert "# LaTeX:" in combined_code
        exec(compile(combined_code, "<openmath-ipynb>", "exec"), exec_ns)
        assert "results" in exec_ns and isinstance(exec_ns["results"], dict)
        assert len(exec_ns["results"]) >= 3
        assert callable(exec_ns.get("M")), "User function M(x) must export as callable Python function"

        # Final summary cell contains outputs table and Design Checks table
        summary_md = "".join(md_cells[-1]["source"])
        assert "Сводка результатов расчёта" in summary_md
        assert "Ведомость проверок расчёта (Design Checks)" in summary_md
        assert "PASS" in summary_md

        # File writer outputs valid UTF-8 JSON
        out_nb = export_ipynb(ws, tmp_path / "Beam Calc.ipynb", auto_evaluate=False)
        assert out_nb.is_file()
        parsed = json.loads(out_nb.read_text(encoding="utf-8"))
        assert parsed["nbformat"] == 4 and parsed["nbformat_minor"] == 5

    def test_roundtrip_export_then_import_jupyter_notebook(self, tmp_path: pathlib.Path) -> None:
        ws_orig = _load_example(BEAM_EXAMPLE)
        orig_sheet = Sheet.from_worksheet(ws_orig).evaluate()

        nb_path = tmp_path / "beam_roundtrip.ipynb"
        export_ipynb(ws_orig, nb_path, auto_evaluate=False)

        ws_reimported = import_jupyter_notebook(nb_path)
        assert ws_reimported.title == ws_orig.title
        re_sheet = Sheet.from_worksheet(ws_reimported).evaluate()

        # Verify zero evaluation errors and numerical agreement on key outputs
        for r in re_sheet.worksheet.regions:
            if r.kind == "math":
                assert r.result is not None and r.result.ok, (
                    f"Re-imported region {r.id} ({r.expression}) failed: {r.result.error if r.result else 'none'}"
                )

        assert re_sheet["M_max"] == pytest.approx(orig_sheet["M_max"], rel=1e-4)
        assert re_sheet["sigma"] == pytest.approx(orig_sheet["sigma"], rel=1e-4)
        assert re_sheet["k_zap"] == pytest.approx(orig_sheet["k_zap"], rel=1e-4)
        assert re_sheet["f_max"] == pytest.approx(orig_sheet["f_max"], rel=1e-4)

        # Also test stripping `openmath` cell metadata (plain Jupyter edit scenario)
        nb_plain = json.loads(nb_path.read_text(encoding="utf-8"))
        nb_plain["metadata"].pop("openmath", None)
        cleaned_cells = []
        for c in nb_plain["cells"]:
            role = (c.get("metadata") or {}).get("openmath", {}).get("role")
            if role in ("setup", "summary"):
                continue
            c["metadata"] = {}
            cleaned_cells.append(c)
        nb_plain["cells"] = cleaned_cells
        plain_path = tmp_path / "beam_plain.ipynb"
        plain_path.write_text(json.dumps(nb_plain, ensure_ascii=False, indent=2), encoding="utf-8")

        ws_plain = evaluate_worksheet(import_jupyter_notebook(plain_path))
        plain_sheet = Sheet.from_worksheet(ws_plain).evaluate()
        assert plain_sheet["M_max"] == pytest.approx(orig_sheet["M_max"], rel=1e-4)

    def test_sdk_cli_and_rest_api_ipynb_export(self, tmp_path: pathlib.Path) -> None:
        sheet = (
            Sheet("Проверка балки W47", author="Инженер")
            .heading("1. Исходные данные")
            .define("L := 6 m")
            .define("q := 15 kN/m")
            .define("R_y := 240 MPa")
            .define("W_x := 420 cm^3")
            .define_eval("M_max := q * L^2 / 8", unit="kN*m")
            .define_eval("sigma := M_max / W_x", unit="MPa")
            .define_eval("k_safety := R_y / sigma")
            .evaluate()
        )

        # SDK string & file
        nb_str = sheet.to_ipynb()
        assert isinstance(nb_str, str)
        nb_obj = json.loads(nb_str)
        assert nb_obj["nbformat"] == 4 and nb_obj["nbformat_minor"] == 5

        sdk_path = sheet.to_ipynb(tmp_path / "sdk_out.ipynb")
        assert isinstance(sdk_path, pathlib.Path) and sdk_path.is_file()

        # CLI export & convert
        cli_exp = tmp_path / "cli_export.ipynb"
        assert cli_main(["export", str(BEAM_EXAMPLE), "-o", str(cli_exp)]) == 0
        assert cli_exp.is_file()
        assert json.loads(cli_exp.read_text(encoding="utf-8"))["nbformat"] == 4

        cli_conv = tmp_path / "cli_convert.ipynb"
        assert cli_main(["convert", str(BEAM_EXAMPLE), str(cli_conv)]) == 0
        assert cli_conv.is_file()
        assert json.loads(cli_conv.read_text(encoding="utf-8"))["nbformat_minor"] == 5

        # REST API POST /api/export/ipynb
        client = TestClient(create_app())
        resp = client.post("/api/export/ipynb", json=sheet.worksheet.model_dump())
        assert resp.status_code == 200
        assert "application/x-ipynb+json" in resp.headers.get("content-type", "")
        assert "OpenMath Notebook.ipynb" in resp.headers.get("content-disposition", "")
        api_nb = resp.json()
        assert api_nb["nbformat"] == 4 and api_nb["nbformat_minor"] == 5
        assert len(api_nb["cells"]) >= 4


class TestGostDocxHardening:
    @pytest.mark.parametrize("example_path", [BEAM_EXAMPLE, COLUMN_EXAMPLE])
    def test_docx_gost_checks_table_and_ooxml_purity(
        self,
        example_path: pathlib.Path,
        tmp_path: pathlib.Path,
    ) -> None:
        ws = _load_example(example_path)
        checks_rep = extract_design_checks(ws, auto_evaluate=False)
        assert checks_rep.total_checks >= 1

        out_docx = export_docx(ws, tmp_path / f"{example_path.stem}.docx")
        assert out_docx.is_file() and out_docx.stat().st_size > 2000

        audit = validate_docx_ooxml(out_docx)
        assert audit["ok"], f"OOXML audit errors: {audit['errors']}"
        assert audit["word365_compatible"] is True
        assert audit["xml_parts"] >= 9
        assert audit["omath_count"] >= 5
        assert audit["shading_count"] == 0, "Classic GOST DOCX must have zero <w:shd> color/gray fills"
        assert audit["table_count"] >= 1
        assert audit["tbl_header_count"] == audit["table_count"]
        assert audit["cant_split_count"] >= audit["table_count"] * 2
        assert audit["tables_with_blank_after"] == audit["table_count"]
        assert audit["figures_with_blank_after"] == audit["figure_count"]
        assert audit["metadata"]["Application"] == "Microsoft Office Word"
        assert audit["metadata"]["AppVersion"] == "16.0000"
        assert audit["metadata"]["description"] == ""

        # Verify GOST checks section title and verdict rows exist in word/document.xml
        with zipfile.ZipFile(out_docx, "r") as zf:
            doc_root = etree.fromstring(zf.read("word/document.xml"))
            all_text = "\n".join(t.text or "" for t in doc_root.findall(f".//{{{W_NS}}}t"))
            assert "Ведомость проверок расчёта (ГОСТ)" in all_text
            assert "Коэф. исп. / Запас" in all_text
            assert "Выполнено (PASS)" in all_text or "Нарушено (FAIL)" in all_text
            # Native OMML nodes present
            assert len(doc_root.findall(f".//{{{M_NS}}}oMath")) >= 5

    def test_docx_checks_summary_can_be_disabled_and_title_page_has_blank_after_table(
        self,
        tmp_path: pathlib.Path,
    ) -> None:
        ws = _load_example(BEAM_EXAMPLE)
        ws.page_settings.include_title_page = True

        out_no_chk = export_docx(ws, tmp_path / "no_checks.docx", include_checks_summary=False)
        audit = validate_docx_ooxml(out_no_chk)
        assert audit["ok"], f"OOXML audit errors with title page: {audit['errors']}"
        assert audit["shading_count"] == 0
        assert audit["tables_with_blank_after"] == audit["table_count"]

        with zipfile.ZipFile(out_no_chk, "r") as zf:
            doc_root = etree.fromstring(zf.read("word/document.xml"))
            all_text = "\n".join(t.text or "" for t in doc_root.findall(f".//{{{W_NS}}}t"))
            assert "Ведомость проверок расчёта (ГОСТ)" not in all_text
