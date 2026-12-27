"""Tests for multi-sheet Excel (.xlsx) exporter, `openmath new` scaffolding, and cross-section calculator."""

from __future__ import annotations

import json
import math
import pathlib
import zipfile

import pytest
from fastapi.testclient import TestClient
from lxml import etree

from openmath import Sheet
from openmath.cli import main as cli_main
from openmath.engine.excel_io import read_xlsx_rows
from openmath.exporters.xlsx_exporter import export_xlsx, worksheet_to_xlsx_bytes
from openmath.mcp_server import handle_jsonrpc_message
from openmath.scaffold import SCAFFOLD_CATALOG, scaffold_project
from openmath.server import app
from openmath.standards.sections import (
    section_annulus,
    section_box,
    section_circle,
    section_rect,
    section_tbeam,
)
from openmath.units import get_ureg

ROOT = pathlib.Path(__file__).resolve().parents[1]


class TestXlsxWorksheetExporter:
    def test_three_sheets_monochrome_business_style_and_tables(self, tmp_path: pathlib.Path) -> None:
        sheet = (
            Sheet("Расчет фланца (тест Excel)", gost_frame=True)
            .define("F := 40 kN")
            .define("A := 250 mm^2")
            .define_eval("sigma := F / A", unit="MPa")
            .table(
                "Нагрузки",
                headers=["Режим", "Сила"],
                rows=[["Номинал", 40.0], ["Пик", 55.0]],
                column_units=["", "kN"],
            )
            .evaluate()
        )
        out = export_xlsx(sheet.worksheet, tmp_path / "report.xlsx", auto_evaluate=False)
        assert zipfile.is_zipfile(out)

        with zipfile.ZipFile(out, "r") as zf:
            names = set(zf.namelist())
            assert {
                "xl/workbook.xml",
                "xl/styles.xml",
                "xl/worksheets/sheet1.xml",
                "xl/worksheets/sheet2.xml",
                "xl/worksheets/sheet3.xml",
            } <= names

            wb_root = etree.fromstring(zf.read("xl/workbook.xml"))
            sheet_titles = [el.get("name") for el in wb_root.findall(".//{*}sheet")]
            assert sheet_titles == ["Исходные данные", "Результаты расчета", "Таблицы", "Проверки"]

            # Classic monochrome business style: no colored solid fills
            styles_xml = zf.read("xl/styles.xml").decode("utf-8")
            assert 'patternType="solid"' not in styles_xml

        # Read each sheet back via OpenMath's pure-Python OOXML reader
        in_rows = read_xlsx_rows(out, sheet=0)
        res_rows = read_xlsx_rows(out, sheet=1)
        tbl_rows = read_xlsx_rows(out, sheet=2)

        assert in_rows[0][:3] == ["ID", "Параметр", "Формула"]
        assert any("F" in r for r in in_rows[1:])
        assert res_rows[0][:5] == ["ID", "Переменная", "Формула", "Значение", "Единица"]
        assert any("sigma" in r for r in res_rows[1:])
        assert any("Таблица 1: Нагрузки" in str(r[0]) for r in tbl_rows)
        assert any("Номинал" in r for r in tbl_rows)

    def test_xlsx_cli_rest_api_and_mcp_math_export(self, tmp_path: pathlib.Path) -> None:
        sample = str(ROOT / "examples" / "eurocode3_steel_beam.omath.json")

        # 1. CLI `openmath convert <in> out.xlsx`
        cli_xlsx = tmp_path / "ec3.xlsx"
        assert cli_main(["convert", sample, str(cli_xlsx)]) == 0
        assert zipfile.is_zipfile(cli_xlsx)

        # 2. REST `POST /api/export/xlsx`
        client = TestClient(app)
        ws_dict = json.loads(pathlib.Path(sample).read_text(encoding="utf-8"))
        resp = client.post("/api/export/xlsx", json=ws_dict)
        assert resp.status_code == 200
        assert resp.content[:2] == b"PK"
        assert "spreadsheetml" in resp.headers["content-type"]

        # 3. MCP `math_export(format="xlsx")`
        mcp_xlsx = tmp_path / "mcp_ec3.xlsx"
        rpc = handle_jsonrpc_message(
            {
                "jsonrpc": "2.0",
                "id": 99,
                "method": "tools/call",
                "params": {
                    "name": "math_export",
                    "arguments": {"path": sample, "format": "xlsx", "out_path": str(mcp_xlsx)},
                },
            }
        )
        assert rpc is not None and "result" in rpc
        assert not rpc["result"].get("isError", False)
        assert zipfile.is_zipfile(mcp_xlsx)


class TestScaffoldNew:
    @pytest.mark.parametrize("tpl", tuple(SCAFFOLD_CATALOG.keys()))
    def test_all_scaffold_templates_evaluate_and_pass_strict_lint(
        self, tpl: str, tmp_path: pathlib.Path
    ) -> None:
        out_dir = tmp_path / tpl
        info = scaffold_project(tpl, out_dir / f"{tpl}.omath.json")
        sheet_path = pathlib.Path(info["sheet_path"])
        assert sheet_path.is_file()

        s = Sheet.from_file(sheet_path).evaluate()
        errors = [r for r in s.worksheet.regions if r.result and r.result.error]
        assert not errors, f"Scaffold '{tpl}' eval errors: {[(r.id, r.result.error) for r in errors]}"

        rep = s.lint(strict=True)
        assert rep.error_count == 0, f"Scaffold '{tpl}' lint errors: {rep.issues}"
        assert rep.warning_count == 0, f"Scaffold '{tpl}' lint warnings: {rep.issues}"

        if tpl == "batch-study":
            vpath = pathlib.Path(info["variants_path"])
            assert vpath.is_file() and zipfile.is_zipfile(vpath)
            rows = read_xlsx_rows(vpath)
            assert len(rows) == 4  # Header + 3 variants

    def test_cli_new_list_and_generate(self, tmp_path: pathlib.Path, capsys: pytest.CaptureFixture[str]) -> None:
        assert cli_main(["new", "--list"]) == 0
        payload = json.loads(capsys.readouterr().out)
        names = {t["name"] for t in payload["templates"]}
        assert {"gost-report", "sopromat-beam", "cad-part", "batch-study"} <= names

        out_file = tmp_path / "my_calc.omath.json"
        assert cli_main(["new", "gost-report", "-o", str(out_file), "--title", "Проверка стойки"]) == 0
        assert out_file.is_file()
        assert Sheet.from_file(out_file).worksheet.title == "Проверка стойки"


class TestCrossSectionCalculator:
    def test_rect_circle_annulus_tbeam_box_with_pint_units(self) -> None:
        ureg = get_ureg()

        # Rectangle 100 x 200 mm (0.1 m x 200 mm)
        assert section_rect(ureg.Quantity(0.1, "m"), ureg.Quantity(200, "mm"), "A").to("mm**2").magnitude == pytest.approx(20000.0)
        assert section_rect(100, 200, "Ix").to("cm**4").magnitude == pytest.approx(100 * 200**3 / 12 / 1e4, rel=1e-6)
        assert section_rect(100, 200, "Wx").to("cm**3").magnitude == pytest.approx(100 * 200**2 / 6 / 1e3, rel=1e-6)
        assert section_rect(100, 200, "ix").to("mm").magnitude == pytest.approx(200 / math.sqrt(12), rel=1e-6)
        assert section_rect(100, 200, "y_c").to("mm").magnitude == pytest.approx(100.0)

        # Solid circle d = 40 mm
        assert section_circle(40, "A").to("mm**2").magnitude == pytest.approx(math.pi * 400.0, rel=1e-6)
        assert section_circle(40, "Ix").to("cm**4").magnitude == pytest.approx(math.pi * 40**4 / 64 / 1e4, rel=1e-6)
        assert section_circle(40, "Wp").to("cm**3").magnitude == pytest.approx(math.pi * 40**3 / 16 / 1e3, rel=1e-6)
        assert section_circle(40, "ix").to("mm").magnitude == pytest.approx(10.0)

        # Annulus D = 100 mm, d = 80 mm
        assert section_annulus(100, 80, "A").to("mm**2").magnitude == pytest.approx(math.pi * (100**2 - 80**2) / 4, rel=1e-6)
        assert section_annulus(100, 80, "Ip").to("cm**4").magnitude == pytest.approx(math.pi * (100**4 - 80**4) / 32 / 1e4, rel=1e-6)

        # T-beam: flange 200x20 mm on top of web 180x10 mm (total H=200 mm)
        a_t = 200 * 20 + 180 * 10
        yc_t = (180 * 10 * 90 + 200 * 20 * 190) / a_t
        ix_t = (
            10 * 180**3 / 12 + 180 * 10 * (yc_t - 90) ** 2
            + 200 * 20**3 / 12 + 200 * 20 * (190 - yc_t) ** 2
        ) / 1e4
        assert section_tbeam(200, 20, 180, 10, "A").to("mm**2").magnitude == pytest.approx(a_t)
        assert section_tbeam(200, 20, 180, 10, "y_c").to("mm").magnitude == pytest.approx(yc_t, rel=1e-6)
        assert section_tbeam(200, 20, 180, 10, "Ix").to("cm**4").magnitude == pytest.approx(ix_t, rel=1e-6)
        assert section_tbeam(200, 20, 180, 10, "Wx").to("cm**3").magnitude == pytest.approx(ix_t * 10.0 / yc_t, rel=1e-6)

        # Box section: 100 x 150 mm, wall t = 5 mm
        a_box = 100 * 150 - 90 * 140
        ix_box = (100 * 150**3 - 90 * 140**3) / 12 / 1e4
        assert section_box(100, 150, 5, "A").to("mm**2").magnitude == pytest.approx(a_box)
        assert section_box(100, 150, 5, "Ix").to("cm**4").magnitude == pytest.approx(ix_box, rel=1e-6)
        assert section_box(100, 150, 5, "Wp").to("cm**3").magnitude == pytest.approx(2 * 5 * 95 * 145 / 1e3, rel=1e-6)

    def test_sections_work_inside_worksheet_formulas(self) -> None:
        s = (
            Sheet("Section formula test")
            .define("b_s := 120 mm")
            .define("h_s := 240 mm")
            .define_eval("Wx_r := section_rect(b_s, h_s, 'Wx')", unit="cm^3")
            .define_eval("Wp_c := section_circle(50 mm, 'Wp')", unit="cm^3")
            .define_eval("Ix_b := section_box(100 mm, 160 mm, 6 mm, 'Ix')", unit="cm^4")
            .evaluate()
        )
        assert s["Wx_r"] == pytest.approx(120 * 240**2 / 6 / 1e3, rel=1e-4)
        assert s["Wp_c"] == pytest.approx(math.pi * 50**3 / 16 / 1e3, rel=1e-4)
        assert s["Ix_b"] == pytest.approx((100 * 160**3 - 88 * 148**3) / 12 / 1e4, rel=1e-4)
        assert s.lint(strict=True).ok
