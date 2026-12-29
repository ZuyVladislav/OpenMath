"""Tests for Milestone 40 PR #1:
- Live inline ExcelComponent on A4 sheet: SUM, AVERAGE, MIN, MAX, IF, VLOOKUP, HLOOKUP, INDEX, MATCH, COUNT, COUNTA, IFERROR, SUMIF, COUNTIF
- Bidirectional worksheet input/output bindings with Pint physical units
- Bidirectional .xlsx export/import preserving formulas & lossless .mcdx round-trip
- REST endpoints /api/excel-component/export-xlsx and /api/excel-component/import-xlsx
"""

from __future__ import annotations

import math
import pathlib

from fastapi.testclient import TestClient

from openmath.engine.evaluator import evaluate_worksheet
from openmath.engine.excel_component import (
    evaluate_grid_excel_component,
    grid_to_xlsx_bytes,
    xlsx_bytes_to_grid,
)
from openmath.mcdx.reader import read_mcdx
from openmath.mcdx.writer import write_mcdx
from openmath.models import Region, Worksheet
from openmath.server import app


def test_excel_component_formula_engine_lookup_index_match_if() -> None:
    rows = [
        ["Profile", "W_x", "Area"],
        ["20B1", 184, 26.8],
        ["25B1", 290, 32.6],
        ["30B1", 418, 40.8],
        ["Sum", "=SUM(B2:B4)", "=AVERAGE(C2:C4)"],
        ["MinMax", "=MIN(B2:B4)", "=MAX(B2:B4)"],
        ["Count", "=COUNT(B2:B4)", "=COUNTA(A2:A4)"],
        ["Lookup", '=VLOOKUP("25B1", A2:C4, 2, FALSE)', '=INDEX(C2:C4, MATCH("30B1", A2:A4, 0))'],
        ["Cond", '=IF(B8>250, "PASS", "FAIL")', '=IFERROR(VLOOKUP("NOPE", A2:C4, 2, FALSE), -1)'],
        ["SumIf", '=SUMIF(B2:B4, ">200", C2:C4)', '=COUNTIF(B2:B4, ">=290")'],
    ]
    res = evaluate_grid_excel_component(
        rows,
        outputs=[
            {"name": "w_sum", "cell_range": "B5"},
            {"name": "a_avg", "cell_range": "C5"},
            {"name": "w_25b1", "cell_range": "B8"},
            {"name": "a_30b1", "cell_range": "C8"},
            {"name": "status", "cell_range": "B9"},
            {"name": "fallback", "cell_range": "C9"},
            {"name": "sumif_a", "cell_range": "B10"},
            {"name": "cntif", "cell_range": "C10"},
        ],
    )
    assert res["errors"] == []
    out = res["outputs"]
    assert math.isclose(out["w_sum"], 892.0, rel_tol=1e-9)
    assert math.isclose(out["a_avg"], (26.8 + 32.6 + 40.8) / 3.0, rel_tol=1e-9)
    assert math.isclose(out["w_25b1"], 290.0, rel_tol=1e-9)
    assert math.isclose(out["a_30b1"], 40.8, rel_tol=1e-9)
    assert out["status"] == "PASS"
    assert math.isclose(out["fallback"], -1.0, rel_tol=1e-9)
    assert math.isclose(out["sumif_a"], 32.6 + 40.8, rel_tol=1e-9)
    assert math.isclose(out["cntif"], 2.0, rel_tol=1e-9)


def test_live_excel_component_in_worksheet_with_pint_units_and_mcdx_roundtrip(tmp_path: pathlib.Path) -> None:
    ws = Worksheet(
        title="Beam ExcelComponent Sheet",
        regions=[
            Region(id="m1", kind="math", x=15, y=15, expression="F_in := 12 * kN", operator="define"),
            Region(id="m2", kind="math", x=15, y=30, expression="L_in := 6000 * mm", operator="define"),
            Region(
                id="xl1",
                kind="table",
                x=15,
                y=48,
                table_name="BeamCalcXL",
                headers=["Param", "Value"],
                column_units=["", ""],
                rows=[
                    ["F_kN", "0"],
                    ["L_m", "0"],
                    ["M_max", "=B1*B2/4"],
                    ["Check", '=IF(B3<=20, 1, 0)'],
                ],
                excel_inputs=[
                    {"cell": "B1", "expr": "F_in", "unit": "kN"},
                    {"cell": "B2", "expr": "L_in", "unit": "m"},
                ],
                excel_outputs=[
                    {"name": "M_xl", "cell_range": "B3", "unit": "kN*m"},
                    {"name": "ok_flag", "cell_range": "B4", "unit": ""},
                ],
            ),
            Region(
                id="m3",
                kind="math",
                x=15,
                y=120,
                expression="sigma_xl := M_xl / (200 * cm^3)",
                operator="define_eval",
                result_unit="MPa",
            ),
        ],
    )
    ev = evaluate_worksheet(ws)
    xl_r = next(r for r in ev.regions if r.id == "xl1")
    m3_r = next(r for r in ev.regions if r.id == "m3")

    # Original formula text must remain untouched while computed grid sits in result.value
    assert xl_r.rows[2][1] == "=B1*B2/4"
    assert xl_r.result is not None and xl_r.result.ok
    assert math.isclose(float(xl_r.result.value[2][1]), 18.0, rel_tol=1e-9)
    # Downstream formula uses exported Pint unit kN*m -> 18 kN*m / 200 cm^3 = 90 MPa
    assert m3_r.result is not None and m3_r.result.ok
    assert math.isclose(float(m3_r.result.value), 90.0, rel_tol=1e-6)
    assert m3_r.result.unit == "MPa"

    # Lossless .mcdx round-trip preserves formulas, inputs, and outputs
    mcdx_p = tmp_path / "excel_comp.mcdx"
    write_mcdx(ws, mcdx_p)
    reloaded = read_mcdx(mcdx_p)
    ev_rt = evaluate_worksheet(reloaded)
    m3_rt = next(r for r in ev_rt.regions if r.kind == "math" and "sigma_xl" in r.expression)
    assert m3_rt.result is not None and m3_rt.result.ok
    assert math.isclose(float(m3_rt.result.value), 90.0, rel_tol=1e-6)


def test_excel_component_xlsx_roundtrip_and_rest_api() -> None:
    rows = [
        ["Item", "Qty", "Price", "Total"],
        ["Bolt M12", 10, 2.5, "=B2*C2"],
        ["Nut M12", 10, 1.2, "=B3*C3"],
        ["Sum", "", "", "=SUM(D2:D3)"],
    ]
    raw_xlsx = grid_to_xlsx_bytes(rows, sheet_name="Spec")
    parsed = xlsx_bytes_to_grid(raw_xlsx)
    assert parsed["sheet_name"] == "Spec"
    assert parsed["formula_count"] == 3
    assert parsed["rows"][1][3] == "=B2*C2"
    assert parsed["rows"][3][3] == "=SUM(D2:D3)"

    client = TestClient(app)
    r_exp = client.post(
        "/api/excel-component/export-xlsx",
        json={"rows": rows, "sheet_name": "Spec"},
    )
    assert r_exp.status_code == 200
    assert r_exp.content[:2] == b"PK"

    r_imp = client.post(
        "/api/excel-component/import-xlsx",
        files={"file": ("Spec.xlsx", r_exp.content, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
    )
    assert r_imp.status_code == 200
    data = r_imp.json()
    assert data["formula_count"] == 3
    assert data["rows"][3][3] == "=SUM(D2:D3)"
    assert data["excel_xlsx_b64"]
