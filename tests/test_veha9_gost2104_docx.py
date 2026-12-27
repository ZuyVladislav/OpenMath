"""Веха 9: тесты ГОСТ 2.104 / ЕСКД-экспорта пояснительной записки DOCX."""

from __future__ import annotations

import zipfile

from lxml import etree

from openmath.engine.evaluator import evaluate_worksheet
from openmath.exporters.docx_exporter import export_docx
from openmath.models import GostStamp, PageSettings, Region, Worksheet


def test_gost_2104_docx_form2_numbered_omml_zero_shading(tmp_path) -> None:
    ws = Worksheet(
        title="Расчет балки на изгиб",
        description="Контрольный расчет прочности и прогиба по СП 16.13330.",
        page_settings=PageSettings(
            gost_frame=True,
            include_title_page=True,
            gost_stamp=GostStamp(
                document_code="КБ-2026-01 РР",
                title="Балка двутавровая 30Б1",
                organization="ООО ПроектИнжиниринг",
                author="Иванов И.И.",
                checker="Петров П.П.",
                sheet_number=1,
                sheets_total=3,
            ),
        ),
        regions=[
            Region(id="h1", kind="text", page=1, x=20, y=15, text="1. Исходные данные", text_style="heading"),
            Region(id="m1", kind="math", page=1, x=20, y=28, expression="q := 12 * kN/m", operator="define"),
            Region(id="m2", kind="math", page=1, x=20, y=42, expression="L := 6 * m", operator="define"),
            Region(id="h2", kind="text", page=1, x=20, y=58, text="2. Расчет усилий", text_style="heading"),
            Region(id="m3", kind="math", page=1, x=20, y=72, expression="M_max := q * L^2 / 8", operator="define_eval", result_unit="kN*m"),
            Region(
                id="t1",
                kind="table",
                page=1,
                x=20,
                y=92,
                table_name="Нагрузки",
                headers=["q", "L"],
                column_units=["кН/м", "м"],
                rows=[["12", "6"]],
            ),
            Region(
                id="p1",
                kind="plot",
                page=1,
                x=20,
                y=120,
                plot_type="xy",
                plot_title="Эпюра моментов",
                plot_exprs=["12 * x * (6 - x) / 2"],
                x_min="0",
                x_max="6",
                x_label="x, м",
                y_label="M, кН·м",
            ),
        ],
    )
    ev = evaluate_worksheet(ws)
    out = tmp_path / "gost_note.docx"
    export_docx(ev, out, stamp_form="form2")
    assert out.is_file() and out.stat().st_size > 2000

    with zipfile.ZipFile(out, "r") as zf:
        doc_xml = zf.read("word/document.xml").decode("utf-8")

    # Zero colored/gray shading fills anywhere in document.xml
    assert "<w:shd" not in doc_xml
    # Native OMML math objects
    assert "<m:oMath>" in doc_xml
    # Auto TOC, numbered equations, table/figure captions, and GOST 2.104 Form 2 stamp
    root = etree.fromstring(doc_xml.encode("utf-8"))
    all_text = " ".join(t.text or "" for t in root.iter() if t.tag.endswith("}t"))
    assert "СОДЕРЖАНИЕ" in all_text
    assert "(1)" in all_text and "(2)" in all_text and "(3)" in all_text
    assert "Таблица 1 — Нагрузки" in all_text
    assert "Рисунок 1 — Эпюра моментов" in all_text
    assert "ГОСТ 2.104-2006 (Форма 2)" in all_text
    assert "КБ-2026-01 РР" in all_text


def test_gost_2104_docx_form2a_compact_stamp(tmp_path) -> None:
    ws = Worksheet(
        title="Лист продолжения",
        page_settings=PageSettings(
            gost_frame=True,
            include_title_page=False,
            gost_stamp=GostStamp(document_code="КБ-2026-02 РР", sheet_number=2, sheets_total=3),
        ),
        regions=[
            Region(id="m1", kind="math", page=1, x=20, y=20, expression="a := 10 * mm", operator="define_eval", result_unit="mm"),
        ],
    )
    ev = evaluate_worksheet(ws)
    out = tmp_path / "gost_form2a.docx"
    export_docx(ev, out, stamp_form="form2a")
    with zipfile.ZipFile(out, "r") as zf:
        doc_xml = zf.read("word/document.xml").decode("utf-8")
    assert "<w:shd" not in doc_xml
    assert "Обозначение документа" in doc_xml
    assert "КБ-2026-02 РР" in doc_xml
    assert "(1)" in doc_xml
