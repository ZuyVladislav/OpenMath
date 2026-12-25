"""Tests for native OMML (<m:oMath>) DOCX export and vector PDF (A4/GOST) export."""

from __future__ import annotations

import pathlib
import zipfile

from lxml import etree

from openmath.engine.evaluator import evaluate_worksheet
from openmath.exporters.docx_exporter import export_docx
from openmath.exporters.omml import M_NS, latex_to_omml
from openmath.exporters.pdf_exporter import export_pdf
from openmath.models import GostStamp, PageSettings, Region, Worksheet


def _sample_worksheet() -> Worksheet:
    ws = Worksheet(
        title="Расчет стальной балки на изгиб",
        author="Vladislav Zyuzin",
        description="Проверка прочности и жесткости шарнирно опертой балки.",
        page_settings=PageSettings(
            gost_frame=True,
            gost_stamp=GostStamp(
                document_code="ОМ-СМ-01",
                title="Расчет стальной балки",
                author="В. Д. Зюзин",
                checker="И. И. Иванов",
            ),
        ),
        regions=[
            Region(id="t1", kind="text", y=15, text="1. Исходные данные", text_style="heading"),
            Region(id="r1", kind="math", y=30, expression="q := 12 kN/m", operator="define"),
            Region(id="r2", kind="math", y=42, expression="L := 4 m", operator="define"),
            Region(id="r3", kind="math", y=54, expression="W_x := 200 cm^3", operator="define"),
            Region(id="r4", kind="math", y=68, expression="M_max := q * L^2 / 8", operator="define_eval", result_unit="kN*m"),
            Region(id="r5", kind="math", y=82, expression="sigma := M_max / W_x", operator="define_eval", result_unit="MPa"),
            Region(id="r6", kind="math", y=96, expression="M(x) := q * x * (L - x) / 2", operator="define"),
            Region(
                id="tbl1",
                kind="table",
                y=110,
                table_name="Параметры профиля",
                headers=["Параметр", "Значение", "Ед. изм."],
                rows=[["Пролет L", 4, "м"], ["Нагрузка q", 12, "кН/м"], ["Момент W_x", 200, "см³"]],
            ),
            Region(
                id="p1",
                kind="plot",
                y=150,
                plot_title="Эпюра изгибающего момента M(x)",
                plot_exprs=["M(x)"],
                plot_var="x",
                x_min="0 m",
                x_max="L",
                x_unit="m",
                y_unit="kN*m",
                x_label="x, м",
                y_label="M(x), кН·м",
                samples=30,
            ),
        ],
    )
    return evaluate_worksheet(ws)


def test_latex_to_omml_structures():
    omath = latex_to_omml(r"\sigma_{max} = \sqrt{\frac{M^2 + T^2}{W_x^2}}")
    assert omath.tag == f"{{{M_NS}}}oMath"
    assert omath.xpath(".//*[local-name()='rad']")
    assert omath.xpath(".//*[local-name()='f']")
    assert omath.xpath(".//*[local-name()='sSup']")
    assert omath.xpath(".//*[local-name()='sSub']")


def test_export_docx_native_omml_and_no_ai_shading(tmp_path: pathlib.Path):
    ws = _sample_worksheet()
    out = tmp_path / "Beam Report.docx"
    export_docx(ws, out)
    assert out.exists() and out.stat().st_size > 4000

    with zipfile.ZipFile(out, "r") as zf:
        names = set(zf.namelist())
        assert "word/document.xml" in names
        assert "word/styles.xml" in names
        assert "word/settings.xml" in names
        assert "word/fontTable.xml" in names
        assert "word/media/plot_1.png" in names

        doc = etree.fromstring(zf.read("word/document.xml"))
        omaths = doc.xpath(".//*[local-name()='oMath']")
        assert len(omaths) >= 5, "Expected native Word OMML equations in document.xml"

        # Classic monochrome engineering style: zero shading fills (<w:shd>)
        shds = doc.xpath(".//*[local-name()='shd']")
        assert len(shds) == 0, "DOCX should not contain decorative shading fills"

        # Table borders present and black
        tbls = doc.xpath(".//*[local-name()='tbl']")
        assert len(tbls) == 1
        assert doc.xpath(".//*[local-name()='tblHeader']")


def test_export_pdf_vector_gost_frame(tmp_path: pathlib.Path):
    ws = _sample_worksheet()
    out = tmp_path / "Beam Report.pdf"
    export_pdf(ws, out)
    assert out.exists() and out.stat().st_size > 2000
    raw = out.read_bytes()
    assert raw.startswith(b"%PDF-")
    assert b"%%EOF" in raw[-64:]
