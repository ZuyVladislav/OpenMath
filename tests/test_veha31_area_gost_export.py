"""Tests for collapsible calculation Areas and hiding intermediate formulas on GOST PDF/DOCX/HTML export."""

from __future__ import annotations

import pathlib
import zipfile

from lxml import etree

from openmath.engine.evaluator import evaluate_worksheet
from openmath.exporters.docx_exporter import export_docx, validate_docx_ooxml
from openmath.exporters.html_exporter import worksheet_to_html
from openmath.exporters.pdf_exporter import export_pdf
from openmath.models import GostStamp, PageSettings, Region, Worksheet


def _build_area_worksheet(*, collapsed: bool, hide_on_export: bool) -> Worksheet:
    return Worksheet(
        title="Проверка балки со скрытой вспомогательной областью",
        page_settings=PageSettings(
            gost_frame=True,
            gost_stamp=GostStamp(
                document_code="ОМ-ОБЛ-01",
                title="Расчет балки с областью",
                organization="OpenMath Engineering",
                author="Инженер",
            ),
        ),
        regions=[
            Region(id="r_q", kind="math", page=1, x=25, y=18, width=80, expression="q := 15 kN/m", operator="define"),
            Region(id="r_L", kind="math", page=1, x=110, y=18, width=80, expression="L := 6 m", operator="define"),
            Region(
                id="a_aux",
                kind="area",
                page=1,
                x=25,
                y=36,
                width=165,
                area_title="Вспомогательные расчёты жесткости",
                area_collapsed=collapsed,
                area_height_mm=50.0,
                area_hide_on_export=hide_on_export,
            ),
            Region(
                id="r_Maux",
                kind="math",
                page=1,
                x=25,
                y=50,
                width=165,
                expression="M_aux_secret := q * L^2 / 8",
                operator="define_eval",
                result_unit="kN*m",
            ),
            Region(
                id="r_Waux",
                kind="math",
                page=1,
                x=25,
                y=68,
                width=165,
                expression="W_aux_secret := 371 cm^3",
                operator="define",
            ),
            Region(
                id="r_sigma",
                kind="math",
                page=1,
                x=25,
                y=105,
                width=165,
                expression="sigma_out := M_aux_secret / W_aux_secret",
                operator="define_eval",
                result_unit="MPa",
            ),
        ],
    )


def _docx_stats(docx_path: pathlib.Path) -> tuple[str, int, int]:
    with zipfile.ZipFile(docx_path, "r") as zf:
        root = etree.fromstring(zf.read("word/document.xml"))
    compact = "".join(t.text or "" for t in root.iter() if t.tag.endswith("}t"))
    shd_count = len(root.xpath(".//*[local-name()='shd']"))
    omath_count = len(root.xpath(".//*[local-name()='oMath']"))
    return compact, shd_count, omath_count


def test_expanded_area_with_hide_on_export_keeps_math_and_hides_in_exports(tmp_path: pathlib.Path) -> None:
    ws_hidden = _build_area_worksheet(collapsed=False, hide_on_export=True)
    ev_hidden = evaluate_worksheet(ws_hidden)
    by_id = {r.id: r.result for r in ev_hidden.regions}

    # Intermediate formulas inside Area evaluate normally and feed downstream sigma_out
    assert by_id["r_Maux"].ok and abs(by_id["r_Maux"].value - 67.5) < 1e-6
    assert by_id["r_sigma"].ok and abs(by_id["r_sigma"].value - (67.5e3 / 371e-6 / 1e6)) < 0.05

    # Export to GOST 2.104 PDF, OMML DOCX, and standalone HTML
    pdf_path = export_pdf(ev_hidden, tmp_path / "area_hidden.pdf")
    docx_hidden = export_docx(ev_hidden, tmp_path / "area_hidden.docx")
    html_hidden = worksheet_to_html(ev_hidden, auto_evaluate=False)

    assert pdf_path.read_bytes().startswith(b"%PDF-")
    assert docx_hidden.is_file() and docx_hidden.stat().st_size > 2000

    # DOCX must pass strict OOXML + zero shading validation and omit hidden intermediate formulas
    ooxml_rep = validate_docx_ooxml(docx_hidden)
    assert ooxml_rep["ok"] is True
    assert ooxml_rep["word365_compatible"] is True

    compact_hidden, shd_count, omath_hidden = _docx_stats(docx_hidden)
    assert shd_count == 0
    assert "Вспомогательные расчёты жесткости" in compact_hidden
    assert "промежуточные вычисления скрыты" in compact_hidden
    assert "181.9" in compact_hidden

    # Compare against visible Area export: visible has 2 more OMML equations (r_Maux and r_Waux)
    ev_visible = evaluate_worksheet(_build_area_worksheet(collapsed=False, hide_on_export=False))
    docx_visible = export_docx(ev_visible, tmp_path / "area_visible.docx")
    compact_visible, shd_vis, omath_visible = _docx_stats(docx_visible)
    assert shd_vis == 0
    assert omath_visible == omath_hidden + 2
    assert "промежуточные вычисления скрыты" not in compact_visible

    # HTML report also hides intermediate formulas while showing Area header & final result
    assert "Вспомогательные расчёты жесткости" in html_hidden
    assert "промежуточные вычисления скрыты" in html_hidden
    assert "371" in html_hidden  # appears only in downstream substitution, not as W_aux_secret definition
    assert html_hidden.count('<div class="om-math-block">') == 3  # q, L, sigma_out only (2 intermediate omitted)

    html_visible = worksheet_to_html(ev_visible, auto_evaluate=False)
    assert html_visible.count('<div class="om-math-block">') == 5  # all 5 math blocks rendered when visible

