"""Wave W51 tests: GOST 2.104 DXF FRAME + title block, BOM GOST DOCX, 42-case Verification Book & 500+ pytest milestone."""

from __future__ import annotations

import json
import pathlib
import zipfile

import pytest
from fastapi.testclient import TestClient
from lxml import etree

from openmath.cad.dxf_exporter import (
    DXF_FRAME_LAYER,
    DXF_STANDARD_LAYERS,
    build_dxf_drawing,
    list_dxf_layers,
)
from openmath.cli import main as cli_main
from openmath.engine.evaluator import evaluate_worksheet
from openmath.exporters import validate_docx_ooxml
from openmath.exporters.bom_exporter import bom_to_docx_bytes, export_bom, extract_bom
from openmath.exporters.omml import W_NS
from openmath.models import Worksheet
from openmath.server import create_app
from openmath.verification import run_verification_benchmarks

REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent
EXAMPLES_DIR = REPO_ROOT / "examples"
BEAM_EXAMPLE = EXAMPLES_DIR / "beam_bending_sopromat.omath.json"
FLANGE_EXAMPLE = EXAMPLES_DIR / "gost_bolt_flange_joint.omath.json"


class TestDxfGostFrame:
    @pytest.mark.parametrize("kind", ["flange_drawing", "beam_elevation", "ibeam", "flange"])
    def test_dxf_gost_frame_layer_and_title_block(self, kind: str, tmp_path: pathlib.Path) -> None:
        meta_in = {
            "title": f"Чертеж {kind}",
            "designation": "КБ-2026.001 СБ",
            "material": "Сталь 09Г2С",
            "author": "Иванов И.И.",
        }
        dxf_text, meta = build_dxf_drawing(kind, include_gost_frame=True, gost_frame_meta=meta_in)

        assert meta["dxf_version"] == "AC1009"
        assert "gost_frame" in meta
        assert meta["gost_frame"]["format"] in ("A4", "A3")
        assert meta["gost_frame"]["margins_mm"] == {"left": 20, "top": 5, "right": 5, "bottom": 5}
        assert DXF_FRAME_LAYER in meta["layers"]

        used_layers = list_dxf_layers(dxf_text)
        assert DXF_FRAME_LAYER in used_layers
        assert "CONTOUR" in used_layers
        assert "TEXT" in used_layers
        assert "КБ-2026.001 СБ" in dxf_text
        assert "Сталь 09Г2С" in dxf_text
        assert "Масштаб" in dxf_text
        if kind in ("flange_drawing", "beam_elevation"):
            assert set(DXF_STANDARD_LAYERS).issubset(used_layers)

        # CLI `openmath cad dxf ... --gost-frame`
        out_dxf = tmp_path / f"{kind}_framed.dxf"
        rc = cli_main(
            [
                "cad",
                "dxf",
                kind,
                "-o",
                str(out_dxf),
                "--gost-frame",
                "--designation",
                "OM-TEST-01",
                "--material",
                "Сталь С255",
                "--author",
                "Петров П.П.",
            ]
        )
        assert rc == 0 and out_dxf.is_file()
        raw_cli = out_dxf.read_text(encoding="utf-8")
        assert DXF_FRAME_LAYER in list_dxf_layers(raw_cli)
        assert "OM-TEST-01" in raw_cli

    def test_dxf_gost_frame_rest_api(self) -> None:
        client = TestClient(create_app())
        resp = client.post(
            "/api/cad/dxf",
            json={
                "kind": "flange_drawing",
                "params": {"D": 220.0, "d": 108.0, "D1": 180.0, "n": 8.0, "d_hole": 18.0},
                "include_gost_frame": True,
                "gost_frame_meta": {"designation": "FL-DN100-PN16", "material": "Сталь 20"},
                "response_format": "json",
            },
        )
        assert resp.status_code == 200
        body = resp.json()
        assert body["gost_frame"]["designation"] == "FL-DN100-PN16"
        assert DXF_FRAME_LAYER in body["layers"]
        assert "FL-DN100-PN16" in body["dxf_text"]


class TestBomGostDocxExporter:
    def test_bom_docx_ooxml_purity_cli_and_rest_api(self, tmp_path: pathlib.Path) -> None:
        ws = evaluate_worksheet(Worksheet.model_validate(json.loads(FLANGE_EXAMPLE.read_text(encoding="utf-8"))))
        rep = extract_bom(ws, auto_evaluate=False)
        assert rep.total_items >= 1

        docx_bytes = bom_to_docx_bytes(rep, author="Инженер КБ")
        assert len(docx_bytes) > 1500

        out_path = tmp_path / "Flange BOM.docx"
        saved_path, _ = export_bom(ws, out_path, auto_evaluate=False)
        assert saved_path.is_file()

        audit = validate_docx_ooxml(saved_path)
        assert audit["ok"], f"BOM DOCX OOXML errors: {audit['errors']}"
        assert audit["word365_compatible"] is True
        assert audit["shading_count"] == 0
        assert audit["table_count"] == 1
        assert audit["tbl_header_count"] == 1
        assert audit["cant_split_count"] >= 2
        assert audit["tables_with_blank_after"] == 1
        assert audit["metadata"]["Application"] == "Microsoft Office Word"
        assert audit["metadata"]["AppVersion"] == "16.0000"

        with zipfile.ZipFile(saved_path, "r") as zf:
            doc_root = etree.fromstring(zf.read("word/document.xml"))
            text = "\n".join(t.text or "" for t in doc_root.findall(f".//{{{W_NS}}}t"))
            assert "СПЕЦИФИКАЦИЯ (ВЕДОМОСТЬ МАТЕРИАЛОВ)" in text
            assert "Обозначение / ГОСТ" in text

        # CLI `openmath bom ... -o out.docx` and `--format docx`
        cli_docx = tmp_path / "cli_bom.docx"
        assert cli_main(["bom", str(FLANGE_EXAMPLE), "-o", str(cli_docx), "--format", "docx"]) == 0
        assert cli_docx.is_file() and validate_docx_ooxml(cli_docx)["ok"]

        # REST API `POST /api/export/bom?format=docx`
        client = TestClient(create_app())
        r = client.post("/api/export/bom?format=docx", json=ws.model_dump())
        assert r.status_code == 200
        assert "wordprocessingml.document" in r.headers.get("content-type", "")
        assert "OpenMath BOM.docx" in r.headers.get("content-disposition", "")
        api_docx = tmp_path / "api_bom.docx"
        api_docx.write_bytes(r.content)
        assert validate_docx_ooxml(api_docx)["ok"]


class TestVerificationBook42:
    def test_verification_book_42_cases_lame_and_circular_plate(self) -> None:
        rep = run_verification_benchmarks()
        assert rep.ok is True, f"Failed cases: {[c.model_dump() for c in rep.cases if not c.passed]}"
        assert rep.total_cases >= 42
        assert rep.passed_cases == rep.total_cases
        assert rep.failed_cases == 0

        by_id = {c.id: c for c in rep.cases}
        assert "VB-41" in by_id and by_id["VB-41"].passed is True
        assert by_id["VB-41"].computed == pytest.approx(166.666667, rel=1e-4)
        assert by_id["VB-41"].rel_error_pct == 0.0

        assert "VB-42" in by_id and by_id["VB-42"].passed is True
        assert by_id["VB-42"].rel_error_pct <= 0.001

        doc = (REPO_ROOT / "docs" / "VERIFICATION_BOOK.md").read_text(encoding="utf-8")
        assert "VB-41" in doc and "VB-42" in doc
        assert f"{rep.passed_cases}/{rep.total_cases} PASSED" in doc


class TestAll10OutputFormatsMatrix:
    @pytest.mark.parametrize(
        "ext",
        [".mcdx", ".pdf", ".docx", ".xlsx", ".ipynb", ".tex", ".md", ".html", ".py", ".m"],
    )
    def test_end_to_end_export_matrix_all_10_formats(self, ext: str, tmp_path: pathlib.Path) -> None:
        out = tmp_path / f"beam_export{ext}"
        assert cli_main(["export", str(BEAM_EXAMPLE), "-o", str(out)]) == 0
        assert out.is_file() and out.stat().st_size > 200

        if ext in (".mcdx", ".docx", ".xlsx"):
            assert zipfile.is_zipfile(out)
        elif ext == ".pdf":
            assert out.read_bytes().startswith(b"%PDF-")
        elif ext == ".ipynb":
            nb = json.loads(out.read_text(encoding="utf-8"))
            assert nb["nbformat"] == 4 and nb["nbformat_minor"] == 5
        elif ext == ".tex":
            assert r"\begin{document}" in out.read_text(encoding="utf-8")
        elif ext == ".html":
            assert "<html" in out.read_text(encoding="utf-8").lower()
        elif ext == ".py":
            assert "def run_calculation" in out.read_text(encoding="utf-8")
        elif ext == ".m":
            assert "M_max" in out.read_text(encoding="utf-8")
        elif ext == ".md":
            md_text = out.read_text(encoding="utf-8")
            assert md_text.startswith("# ") and "$$" in md_text and "35.44" in md_text
