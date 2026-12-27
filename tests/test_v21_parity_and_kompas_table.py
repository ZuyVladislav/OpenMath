"""v2.1 tests: MCDX-351 parity fixes (vector linterp, Grubbs/ThreeSigma) and KOMPAS-3D CSV/XLSX round-trip."""

from __future__ import annotations

import json
import pathlib
import zipfile

import numpy as np
import pytest
from fastapi.testclient import TestClient

from openmath.cad.kompas_table import (
    export_kompas_variables_table,
    import_kompas_variables_table,
    parse_kompas_variables_csv,
    parse_kompas_variables_xlsx,
)
from openmath.cli import main as cli_main
from openmath.engine.evaluator import evaluate_worksheet
from openmath.models import Region, Worksheet
from openmath.server import app


def _sample_shaft_sheet() -> Worksheet:
    ws = Worksheet(
        title="Вал редуктора КОМПАС-3D",
        regions=[
            Region(
                id="r1",
                kind="math",
                x=25,
                y=20,
                expression="d_shaft := 40 * mm",
                operator="define",
                alias="d_shaft",
                alias_role="input",
                result_unit="mm",
                comment="Диаметр шейки вала",
            ),
            Region(
                id="r2",
                kind="math",
                x=25,
                y=36,
                expression="L_total := 0.5 * m",
                operator="define",
                alias="L_total",
                alias_role="input",
                result_unit="m",
            ),
            Region(
                id="t2",
                kind="text",
                x=110,
                y=36,
                text="Полная длина вала",
            ),
            Region(
                id="r3",
                kind="math",
                x=25,
                y=52,
                expression="phi_key := 30 * deg",
                operator="define",
                alias="phi_key",
                alias_role="input",
                result_unit="deg",
                comment="Угол расположения шпонки",
            ),
            Region(
                id="r4",
                kind="math",
                x=25,
                y=68,
                expression="F_rad := 12 * kN",
                operator="define",
                alias="F_rad",
                alias_role="input",
                result_unit="kN",
                comment="Радиальная нагрузка",
            ),
            Region(
                id="r5",
                kind="math",
                x=25,
                y=84,
                expression="A_sec := pi * d_shaft^2 / 4",
                operator="define_eval",
                alias="A_sec",
                alias_role="output",
                result_unit="mm^2",
            ),
        ],
    )
    return evaluate_worksheet(ws)


class TestVectorLinterpAndStatsParity:
    def test_linterp_and_cspline_accept_vector_query_longer_than_table(self) -> None:
        ws = Worksheet(
            regions=[
                Region(id="r1", kind="math", expression="tx := [0, 10, 20, 40]", operator="define"),
                Region(id="r2", kind="math", expression="ty := [1.0, 2.0, 3.0, 5.0]", operator="define"),
                Region(id="r3", kind="math", expression="xq := [0, 2.5, 5, 10, 15, 20, 30, 40]", operator="define"),
                Region(id="r4", kind="math", expression="yq_l := linterp(tx, ty, xq)", operator="define_eval"),
                Region(id="r5", kind="math", expression="yq_c := cspline(tx, ty, xq)", operator="define_eval"),
                Region(id="r6", kind="math", expression="last_l := yq_l[7]", operator="define_eval"),
            ]
        )
        ev = evaluate_worksheet(ws)
        by_id = {r.id: r for r in ev.regions}
        assert by_id["r4"].result is not None and by_id["r4"].result.ok, by_id["r4"].result
        assert len(by_id["r4"].result.value) == 8
        assert float(by_id["r4"].result.value[1]) == pytest.approx(1.25)
        assert float(by_id["r4"].result.value[6]) == pytest.approx(4.0)
        assert by_id["r5"].result is not None and by_id["r5"].result.ok, by_id["r5"].result
        assert len(by_id["r5"].result.value) == 8
        assert float(by_id["r6"].result.value) == pytest.approx(5.0)

    def test_grubbs_and_three_sigma_match_mathcad_prime_contract(self) -> None:
        ws = Worksheet(
            regions=[
                Region(
                    id="r1",
                    kind="math",
                    expression="v := [12.1, 11.8, 12.4, 12.0, 11.9, 12.3, 12.2, 11.7, 12.5, 12.1, 11.95, 12.05, 12.35, 11.85, 12.15, 12.25, 11.75, 12.45, 12.6, 13.3]",
                    operator="define",
                ),
                Region(id="r2", kind="math", expression="g999 := Grubbs(v, 0.999)", operator="define_eval"),
                Region(id="r3", kind="math", expression="g95 := Grubbs(v, 0.95)", operator="define_eval"),
                Region(id="r4", kind="math", expression="ts := ThreeSigma(v)", operator="define_eval"),
                Region(
                    id="r5",
                    kind="math",
                    expression="M := matrix([[0, 12.1], [1, 11.8], [2, 12.4]])",
                    operator="define",
                ),
                Region(id="r6", kind="math", expression="gm := Grubbs(M, 0.95)", operator="define_eval"),
            ]
        )
        ev = evaluate_worksheet(ws)
        by_id = {r.id: r for r in ev.regions}
        g999 = by_id["r2"].result.value[0]
        assert float(g999[0]) == pytest.approx(19.0)
        assert float(g999[1]) == pytest.approx(3.113177304499952, rel=1e-3)
        assert float(g999[2]) == pytest.approx(0.20059827471560387, rel=2e-2)

        g95 = by_id["r3"].result.value[0]
        assert float(g95[0]) == pytest.approx(19.0)
        assert float(g95[2]) == pytest.approx(-0.4049316586941907, rel=2e-2)

        ts = by_id["r4"].result.value[0]
        assert float(ts[0]) == pytest.approx(19.0)
        assert float(ts[1]) == pytest.approx(3.113177304499952, rel=1e-3)

        gm = by_id["r6"].result.value[0]
        assert np.asarray(gm[0], dtype=float).shape == (2, 1)


class TestKompas3DVariablesTableRoundTrip:
    def test_csv_roundtrip_preserves_units_and_comments(self, tmp_path: pathlib.Path) -> None:
        ws = _sample_shaft_sheet()
        csv_bytes, meta = export_kompas_variables_table(ws, file_format="csv", role="all")
        assert meta["count"] == 5
        assert csv_bytes.startswith(b"\xef\xbb\xbf")  # UTF-8 BOM for KOMPAS-3D / Excel
        text = csv_bytes.decode("utf-8-sig")
        assert "Имя;Выражение;Значение;Ед. изм.;Внешняя;Комментарий" in text
        assert "Диаметр шейки вала" in text
        assert "Полная длина вала" in text  # picked up from adjacent text region

        records = parse_kompas_variables_csv(csv_bytes)
        by_name = {r["name"]: r for r in records}
        assert by_name["L_total"]["value"] == pytest.approx(500.0)  # converted m -> mm for CAD
        assert by_name["L_total"]["unit"] == "mm"
        assert by_name["phi_key"]["unit"] == "deg"
        assert by_name["d_shaft"]["comment"] == "Диаметр шейки вала"

        # Modify d_shaft 40 -> 50 mm and L_total 500 -> 750 mm, import back & recalculate
        modified = text.replace("d_shaft;40;40;мм", "d_shaft;50;50;мм").replace(
            "L_total;500;500;мм", "L_total;750;750;мм"
        )
        ws2, report = import_kompas_variables_table(
            ws, modified.encode("utf-8-sig"), file_format="csv", only_inputs=True
        )
        assert set(report["updated"]) == {"d_shaft", "L_total", "phi_key", "F_rad"}
        assert "A_sec" in report["skipped"]
        by_id = {r.id: r for r in ws2.regions}
        assert float(by_id["r2"].result.value) == pytest.approx(0.75)  # converted back mm -> m
        assert by_id["r2"].comment == "Полная длина вала"
        expected_area = np.pi * (50.0 ** 2) / 4.0
        assert float(by_id["r5"].result.value) == pytest.approx(expected_area, rel=1e-4)

        # Also verify cp1251 CSV import (Windows-1251 safe superscript replacement)
        cp_path = tmp_path / "kompas_cp1251.csv"
        cp_path.write_bytes(modified.replace("²", "^2").encode("cp1251"))
        ws3, report3 = import_kompas_variables_table(ws, cp_path, only_inputs=True)
        assert "d_shaft" in report3["updated"]
        assert float({r.id: r for r in ws3.regions}["r1"].result.value) == pytest.approx(50.0)

    def test_xlsx_roundtrip_is_monochrome_and_lossless(self) -> None:
        ws = _sample_shaft_sheet()
        xlsx_bytes, meta = export_kompas_variables_table(ws, file_format="xlsx", role="all")
        assert meta["file_format"] == "xlsx"
        assert xlsx_bytes[:2] == b"PK"

        # Verify classic business monochrome OOXML (no color fills in styles)
        with zipfile.ZipFile(__import__("io").BytesIO(xlsx_bytes), "r") as zf:
            styles = zf.read("xl/styles.xml").decode("utf-8")
            assert 'fgColor rgb="FF' not in styles or 'fgColor rgb="FFFFFFFF"' in styles

        records = parse_kompas_variables_xlsx(xlsx_bytes)
        by_name = {r["name"]: r for r in records}
        assert by_name["d_shaft"]["value"] == pytest.approx(40.0)
        assert by_name["L_total"]["value"] == pytest.approx(500.0)
        assert by_name["d_shaft"]["comment"] == "Диаметр шейки вала"

        ws2, report = import_kompas_variables_table(ws, xlsx_bytes, file_format="xlsx", only_inputs=True, add_missing=False)
        assert "d_shaft" in report["updated"]
        assert float({r.id: r for r in ws2.regions}["r2"].result.value) == pytest.approx(0.5)

    def test_rest_api_and_cli_kompas_table(self, tmp_path: pathlib.Path, capsys: pytest.CaptureFixture[str]) -> None:
        ws = _sample_shaft_sheet()
        client = TestClient(app)

        # REST CSV export
        r_exp = client.post(
            "/api/cad/kompas/table/export",
            json={"worksheet": ws.model_dump(mode="json"), "file_format": "csv", "role": "all"},
        )
        assert r_exp.status_code == 200
        assert "text/csv" in r_exp.headers["content-type"]
        csv_data = r_exp.content

        # REST XLSX export
        r_xlsx = client.post(
            "/api/cad/kompas/table/export",
            json={"worksheet": ws.model_dump(mode="json"), "file_format": "xlsx", "role": "all"},
        )
        assert r_xlsx.status_code == 200
        assert r_xlsx.content[:2] == b"PK"

        # REST CSV import
        r_imp = client.post(
            "/api/cad/kompas/table/import",
            data={"worksheet_json": ws.model_dump_json(), "only_inputs": "true"},
            files={"file": ("kompas.csv", csv_data, "text/csv")},
        )
        assert r_imp.status_code == 200
        body = r_imp.json()
        assert "d_shaft" in body["report"]["updated"]

        # CLI kompas-export + kompas-import
        sheet_in = tmp_path / "sheet.omath.json"
        tbl_out = tmp_path / "kompas_vars.xlsx"
        sheet_out = tmp_path / "sheet_after.omath.json"
        sheet_in.write_text(ws.to_json(indent=2), encoding="utf-8")

        assert cli_main(["cad", "kompas-export", str(sheet_in), "-o", str(tbl_out)]) == 0
        assert tbl_out.is_file()
        assert cli_main(["cad", "kompas-import", str(sheet_in), "-s", str(tbl_out), "-o", str(sheet_out), "--only-inputs"]) == 0
        out_data = json.loads(capsys.readouterr().out.strip().splitlines()[-1]) if False else json.loads(sheet_out.read_text(encoding="utf-8"))
        assert len(out_data["regions"]) == len(ws.regions)


class TestGostDocxAndPdfComplexPlots:
    def test_mesh2d_and_truss3d_embed_in_docx_and_pdf(self, tmp_path: pathlib.Path) -> None:
        from openmath.batch import load_template
        from openmath.exporters.docx_exporter import export_docx, validate_docx_ooxml
        from openmath.exporters.pdf_exporter import export_pdf

        repo = pathlib.Path(__file__).resolve().parent.parent
        for name in (
            "fem_plate_hole_stress_concentration.omath.json",
            "fem_frame_3d_gantry_crane.omath.json",
        ):
            ws = evaluate_worksheet(load_template(repo / "examples" / name))
            stem = name.replace(".omath.json", "")
            docx_p = tmp_path / f"{stem}.docx"
            pdf_p = tmp_path / f"{stem}.pdf"
            export_docx(ws, docx_p, include_checks_summary=True)
            export_pdf(ws, pdf_p, signed=True)
            assert validate_docx_ooxml(docx_p)["ok"] is True
            with zipfile.ZipFile(docx_p) as zf:
                assert "word/media/plot_1.png" in zf.namelist()
            assert pdf_p.stat().st_size > 80_000
