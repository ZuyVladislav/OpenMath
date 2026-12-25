"""Tests for GOST title page + auto TOC in PDF/DOCX and SHA-256 sign-off REST API."""

from __future__ import annotations

import zipfile
from pathlib import Path

from fastapi.testclient import TestClient

from openmath.engine.evaluator import evaluate_worksheet
from openmath.exporters.docx_exporter import export_docx
from openmath.exporters.pdf_exporter import export_pdf
from openmath.models import GostStamp, PageSettings, Region, Worksheet
from openmath.server import create_app


def _make_sample_sheet(include_title_page: bool = True) -> Worksheet:
    return Worksheet(
        title="Расчет стальной балки покрытия",
        author="И. И. Иванов",
        description="Пояснительная записка с проверкой прочности и прогиба по СП 16.13330.",
        page_settings=PageSettings(
            gost_frame=True,
            include_title_page=include_title_page,
            header_date="2026",
            gost_stamp=GostStamp(
                document_code="КМ-2026-01",
                title="Расчет балки покрытия",
                organization="Проектный институт OpenMath",
                author="И. И. Иванов",
                checker="П. П. Петров",
            ),
        ),
        regions=[
            Region(
                id="h1",
                kind="text",
                page=1,
                x=20,
                y=15,
                width=165,
                text="1. Исходные данные",
                text_style="heading",
            ),
            Region(
                id="r_q",
                kind="math",
                page=1,
                x=20,
                y=30,
                width=80,
                expression="q := 15 kN/m",
                operator="define",
                alias="q",
                alias_role="input",
            ),
            Region(
                id="r_L",
                kind="math",
                page=1,
                x=105,
                y=30,
                width=80,
                expression="L := 6 m",
                operator="define",
                alias="L",
                alias_role="input",
            ),
            Region(
                id="h2",
                kind="text",
                page=1,
                x=20,
                y=50,
                width=165,
                text="2. Определение усилий",
                text_style="heading",
            ),
            Region(
                id="r_M",
                kind="math",
                page=1,
                x=20,
                y=65,
                width=165,
                expression="M_max := q * L^2 / 8",
                operator="define_eval",
                result_unit="kN*m",
                alias="M_max",
                alias_role="output",
            ),
        ],
    )


def test_gost_title_page_pdf_adds_cover_page(tmp_path: Path):
    ws_no_cover = evaluate_worksheet(_make_sample_sheet(include_title_page=False))
    ws_cover = evaluate_worksheet(_make_sample_sheet(include_title_page=True))

    pdf_no = export_pdf(ws_no_cover, tmp_path / "no_cover.pdf").read_bytes()
    pdf_yes = export_pdf(ws_cover, tmp_path / "with_cover.pdf").read_bytes()

    assert pdf_no.startswith(b"%PDF")
    assert pdf_yes.startswith(b"%PDF")
    # Title page adds an extra page object in ReportLab PDF stream
    pages_no = pdf_no.count(b"/Type /Page\n")
    pages_yes = pdf_yes.count(b"/Type /Page\n")
    assert pages_yes == pages_no + 1


def test_gost_title_page_docx_has_toc_signatures_and_no_shading(tmp_path: Path):
    ws = evaluate_worksheet(_make_sample_sheet(include_title_page=True))
    docx_path = export_docx(ws, tmp_path / "gost_cover.docx")
    assert docx_path.is_file()

    with zipfile.ZipFile(docx_path) as zf:
        doc_xml = zf.read("word/document.xml").decode("utf-8")

    assert "РАСЧЕТНО-ПОЯСНИТЕЛЬНАЯ ЗАПИСКА" in doc_xml
    assert "ПРОЕКТНЫЙ ИНСТИТУТ OPENMATH" in doc_xml
    assert "КМ-2026-01" in doc_xml
    assert "СОДЕРЖАНИЕ" in doc_xml
    assert "1. Исходные данные" in doc_xml
    assert "2. Определение усилий" in doc_xml
    assert "Разработал" in doc_xml
    assert "Проверил" in doc_xml
    assert 'w:type="page"' in doc_xml
    # Strict monochrome business style: zero colored shading fills
    assert "<w:shd" not in doc_xml


def test_sign_and_verify_rest_endpoints_detect_tampering():
    client = TestClient(create_app())
    ws = evaluate_worksheet(_make_sample_sheet(include_title_page=False))

    sign_res = client.post(
        "/api/sign",
        json={
            "worksheet": ws.model_dump(),
            "author": "В. Зюзин",
            "role": "Нормоконтроль",
            "comment": "Выпуск 1.0",
        },
    )
    assert sign_res.status_code == 200
    body = sign_res.json()
    assert "signoff" in body
    assert len(body["signoff"]["combined_sha256"]) == 64
    signed_ws = body["worksheet"]
    assert signed_ws["metadata"]["signoff"]["combined_sha256"] == body["signoff"]["combined_sha256"]

    # Clean verification passes
    ver_ok = client.post("/api/verify", json={"worksheet": signed_ws, "strict": False})
    assert ver_ok.status_code == 200
    ver_ok_data = ver_ok.json()
    assert ver_ok_data["ok"] is True
    assert ver_ok_data["formulas_match"] is True
    assert ver_ok_data["combined_match"] is True

    # Tamper with an input value -> verify MUST fail and flag modification
    tampered = dict(signed_ws)
    tampered_regions = [dict(r) for r in signed_ws["regions"]]
    for r in tampered_regions:
        if r["id"] == "r_q":
            r["expression"] = "q := 25 kN/m"
    tampered["regions"] = tampered_regions

    ver_bad = client.post("/api/verify", json={"worksheet": tampered, "strict": False})
    assert ver_bad.status_code == 200
    ver_bad_data = ver_bad.json()
    assert ver_bad_data["ok"] is False
    assert ver_bad_data["formulas_match"] is False
    assert len(ver_bad_data["issues"]) >= 1
