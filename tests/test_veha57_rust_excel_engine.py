"""Milestone 57 PR #1: Native Rust/PyO3 Excel engine (`openmath_excel` / `ironcalc_base 0.9.1`).

Covers:
- Multi-sheet workbook recalculation (`Sheet1!A1:C10`, `'Лист 2'!B4`, 3D sheet ranges)
- Russian localized Excel functions (`СУММ`, `СРЗНАЧ`, `МИН`, `МАКС`, `ЕСЛИ`, `ВПР`, `ГПР`,
  `ИНДЕКС`, `ПОИСКПОЗ`, `СУММЕСЛИ`, `СЧЁТЕСЛИ`, `ЕСЛИОШИБКА`, `ОКРУГЛ`, `КОРЕНЬ`, `СТЕПЕНЬ`)
- Lookup/statistical/engineering formulas (`VLOOKUP`, `HLOOKUP`, `INDEX`, `MATCH`, `SUMIFS`, `COUNTIFS`, `XLOOKUP`)
- `DefinedName`, structured `Table` references, dynamic array `spill` (`SEQUENCE`, `FILTER`, `UNIQUE`)
- `R1C1` conversion and `NumberFormat/Locale` (`en-US`, `ru-RU`)
- Multi-sheet `.xlsx` round-trip, Pint physical units, and lossless `.mcdx` round-trip
- Negative tests: `#DIV/0!`, `#REF!`, `#NAME?`, cycles (`#CIRC!`), and formula-bomb limits
- Transparent pure-Python fallback compatibility when native backend is disabled
"""

from __future__ import annotations

import base64
import math
import os
import pathlib

import numpy as np
import pytest

from openmath.engine.evaluator import evaluate_worksheet
from openmath.engine.excel_component import (
    convert_r1c1_to_a1,
    evaluate_grid_excel_component,
    evaluate_workbook_excel,
    format_excel_value,
    get_excel_backend_info,
    is_rust_excel_available,
    recalculate_embedded_xlsx,
    workbook_to_xlsx_bytes,
    xlsx_bytes_to_grid,
)
from openmath.mcdx.reader import read_mcdx
from openmath.mcdx.writer import write_mcdx
from openmath.models import Region, Worksheet

_REQUIRE_RUST = os.environ.get("OPENMATH_REQUIRE_RUST_EXCEL", "").strip() == "1"
_RUST_SKIP = pytest.mark.skipif(
    not is_rust_excel_available() and not _REQUIRE_RUST,
    reason="Native openmath_excel Rust wheel is not installed in this environment",
)


@_RUST_SKIP
def test_rust_excel_backend_info_and_active_default() -> None:
    assert is_rust_excel_available(), "OPENMATH_REQUIRE_RUST_EXCEL=1 requires openmath_excel wheel"
    info = get_excel_backend_info()
    assert info["backend"] == "rust_ironcalc"
    assert info["available"] is True
    assert info["info"]["engine"] == "ironcalc_base"
    assert info["info"]["engine_version"] == "0.9.1"
    assert info["info"]["license"] == "Apache-2.0"
    assert info["info"]["unsafe_code"] == "forbidden"


@_RUST_SKIP
def test_multisheet_cross_refs_and_russian_formulas() -> None:
    sheets = {
        "Sheet1": [
            ["Марка", "Нагрузка", "Группа"],
            ["Ст3", 10.0, "A"],
            ["09Г2С", 20.0, "B"],
            ["10ХСНД", 30.0, "A"],
            ["40Х", 40.0, "B"],
        ],
        "Лист 2": [
            ["Метрика", "Значение"],
            ["Сумма", "=СУММ(Sheet1!B2:B5)"],
            ["Среднее", "=СРЗНАЧ(Sheet1!B2:B5)"],
            ["Мин", "=МИН(Sheet1!B2:B5)"],
            ["Макс", "=МАКС(Sheet1!B2:B5)"],
            ["Условие", '=ЕСЛИ(B2>90; "ВЫСОКАЯ"; "НОРМА")'],
            ["ВПР", '=ВПР("09Г2С"; Sheet1!A2:C5; 2; ЛОЖЬ)'],
            ["ИндексПоискПоз", '=ИНДЕКС(Sheet1!B2:B5; ПОИСКПОЗ("10ХСНД"; Sheet1!A2:A5; 0))'],
            ["СуммЕсли", '=СУММЕСЛИ(Sheet1!C2:C5; "A"; Sheet1!B2:B5)'],
            ["СчётЕслиЁ", '=СЧЁТЕСЛИ(Sheet1!C2:C5; "B")'],
            ["ЕслиОшибка", '=ЕСЛИОШИБКА(ВПР("НЕТ"; Sheet1!A2:B5; 2; 0); -99)'],
            ["ОкруглКореньСтепень", "=ОКРУГЛ(КОРЕНЬ(СТЕПЕНЬ(3; 2) + СТЕПЕНЬ(4; 2)) + 0,126; 2)"],
        ],
        "Итог": [
            ["КроссСсылка", "='Лист 2'!B2 + 'Лист 2'!B9"],
            ["ГПР", '=ГПР("Нагрузка"; Sheet1!A1:C5; 3; ЛОЖЬ)'],
        ],
    }

    res = evaluate_workbook_excel(
        sheets,
        outputs=[
            {"name": "sum_v", "cell_range": "'Лист 2'!B2"},
            {"name": "avg_v", "cell_range": "'Лист 2'!B3"},
            {"name": "min_v", "cell_range": "'Лист 2'!B4"},
            {"name": "max_v", "cell_range": "'Лист 2'!B5"},
            {"name": "cond_v", "cell_range": "'Лист 2'!B6"},
            {"name": "vpr_v", "cell_range": "'Лист 2'!B7"},
            {"name": "idx_v", "cell_range": "'Лист 2'!B8"},
            {"name": "sumif_v", "cell_range": "'Лист 2'!B9"},
            {"name": "cntif_v", "cell_range": "'Лист 2'!B10"},
            {"name": "iferr_v", "cell_range": "'Лист 2'!B11"},
            {"name": "math_v", "cell_range": "'Лист 2'!B12"},
            {"name": "cross_v", "cell_range": "Итог!B1"},
            {"name": "gpr_v", "cell_range": "Итог!B2"},
        ],
    )
    assert res["backend"] == "rust_ironcalc"
    assert res["errors"] == []
    out = res["outputs"]
    assert out["sum_v"] == pytest.approx(100.0)
    assert out["avg_v"] == pytest.approx(25.0)
    assert out["min_v"] == pytest.approx(10.0)
    assert out["max_v"] == pytest.approx(40.0)
    assert out["cond_v"] == "ВЫСОКАЯ"
    assert out["vpr_v"] == pytest.approx(20.0)
    assert out["idx_v"] == pytest.approx(30.0)
    assert out["sumif_v"] == pytest.approx(40.0)
    assert out["cntif_v"] == pytest.approx(2.0)
    assert out["iferr_v"] == pytest.approx(-99.0)
    assert out["math_v"] == pytest.approx(5.13)
    assert out["cross_v"] == pytest.approx(140.0)
    assert out["gpr_v"] == pytest.approx(20.0)


@_RUST_SKIP
def test_vlookup_index_match_sumifs_xlookup_and_3d_sum() -> None:
    sheets = {
        "Q1": [
            ["Region", "Type", "Load"],
            ["North", "Dead", 120.0],
            ["North", "Live", 80.0],
            ["South", "Dead", 150.0],
            ["South", "Live", 50.0],
        ],
        "Q2": [["Region", "Type", "Load"], ["North", "Dead", 30.0]],
        "Q3": [["Region", "Type", "Load"], ["North", "Dead", 50.0]],
        "Report": [
            ["SUMIFS", '=SUMIFS(Q1!C2:C5, Q1!A2:A5, "North", Q1!B2:B5, "Live")'],
            ["COUNTIFS", '=COUNTIFS(Q1!A2:A5, "South", Q1!C2:C5, ">=100")'],
            ["VLOOKUP", '=VLOOKUP("South", Q1!A2:C5, 3, FALSE)'],
            ["INDEX_MATCH", '=INDEX(Q1!C2:C5, MATCH("Live", Q1!B2:B5, 0))'],
            ["XLOOKUP", '=XLOOKUP("South", Q1!A2:A5, Q1!C2:C5, -1)'],
            ["SUM_3D", "=SUM(Q1:Q3!C2)"],
        ],
    }
    res = evaluate_workbook_excel(
        sheets,
        outputs=[
            {"name": "sumifs", "cell_range": "Report!B1"},
            {"name": "countifs", "cell_range": "Report!B2"},
            {"name": "vlookup", "cell_range": "Report!B3"},
            {"name": "idx_match", "cell_range": "Report!B4"},
            {"name": "xlookup", "cell_range": "Report!B5"},
            {"name": "sum_3d", "cell_range": "Report!B6"},
        ],
    )
    assert res["backend"] == "rust_ironcalc"
    assert res["errors"] == []
    out = res["outputs"]
    assert out["sumifs"] == pytest.approx(80.0)
    assert out["countifs"] == pytest.approx(1.0)
    assert out["vlookup"] == pytest.approx(150.0)
    assert out["idx_match"] == pytest.approx(80.0)
    assert out["xlookup"] == pytest.approx(150.0)
    assert out["sum_3d"] == pytest.approx(200.0)


@_RUST_SKIP
def test_defined_names_structured_tables_spills_r1c1_and_number_format() -> None:
    rows = [
        ["Item", "Qty", "Price", "LineTotal"],
        ["Beam", 2, 150.0, "=Loads[@Qty]*Loads[@Price]"],
        ["Column", 4, 200.0, "=Loads[@Qty]*Loads[@Price]"],
        ["TotalWithFactor", "=SUM(Loads[LineTotal])*SafetyFactor", "", ""],
        ["SpillSeq", "=SEQUENCE(3, 1, 10, 5)", "", ""],
    ]
    tables = [
        {
            "name": "Loads",
            "range": "A1:D3",
            "columns": ["Item", "Qty", "Price", "LineTotal"],
            "header_rows": 1,
            "totals_rows": 0,
        }
    ]
    defined_names = [{"name": "SafetyFactor", "scope": None, "expression": "1.2"}]

    res = evaluate_grid_excel_component(
        rows,
        sheet_name="Design",
        defined_names=defined_names,
        tables=tables,
        outputs=[
            {"name": "total", "cell_range": "B4"},
            {"name": "seq", "cell_range": "B5:B7"},
        ],
    )
    assert res["backend"] == "rust_ironcalc"
    assert res["errors"] == []
    assert res["outputs"]["total"] == pytest.approx((300.0 + 800.0) * 1.2)
    assert isinstance(res["outputs"]["seq"], np.ndarray)
    assert res["outputs"]["seq"].tolist() == pytest.approx([10.0, 15.0, 20.0])
    assert any(sp["anchor"] == "B5" and sp["range"] == "B5:B7" for sp in res["spills"])

    assert convert_r1c1_to_a1("=R[-1]C+R1C1", 3, 2) == "=B2+$A$1"
    ru_fmt = format_excel_value(12345.67, "#,##0.00", locale="ru-RU")
    assert ru_fmt["text"] == "12\u00a0345,67"
    en_neg = format_excel_value(-42.5, "#,##0.0;[Red]-#,##0.0", locale="en-US")
    assert en_neg["text"] == "-42.5"
    assert en_neg["color"] == "#ff0000"


@_RUST_SKIP
def test_multisheet_xlsx_roundtrip_pint_units_and_mcdx(tmp_path: pathlib.Path) -> None:
    xlsx_bytes = workbook_to_xlsx_bytes(
        {
            "Inputs": [
                ["Param", "Val"],
                ["F_kN", 10.0],
                ["L_m", 4.0],
            ],
            "Расчёт": [
                ["M_max", "=Inputs!B2*Inputs!B3/4*Coeff"],
                ["R_support", "=Inputs!B2/2"],
            ],
        },
        defined_names=[{"name": "Coeff", "scope": None, "expression": "1.1"}],
    )

    recalc = recalculate_embedded_xlsx(
        xlsx_bytes,
        inputs={"Inputs!B2": 20.0, "Inputs!B3": 6.0},
        outputs=[
            {"name": "M_out", "cell_range": "'Расчёт'!B1"},
            {"name": "R_out", "cell_range": "'Расчёт'!B2"},
        ],
    )
    assert recalc["backend"] == "rust_ironcalc"
    assert recalc["errors"] == []
    assert recalc["outputs"]["M_out"] == pytest.approx(20.0 * 6.0 / 4.0 * 1.1)
    assert recalc["outputs"]["R_out"] == pytest.approx(10.0)

    grid_info = xlsx_bytes_to_grid(base64.b64decode(recalc["xlsx_b64"]), sheet_name="Расчёт")
    assert grid_info["sheet_names"] == ["Inputs", "Расчёт"]
    assert grid_info["formula_count"] == 2

    ws = Worksheet(
        title="Rust ExcelComponent Pint Integration",
        regions=[
            Region(id="r_f", kind="math", x=10, y=10, expression="F_load := 25 * kN", operator="define"),
            Region(id="r_l", kind="math", x=10, y=22, expression="L_span := 8000 * mm", operator="define"),
            Region(
                id="r_xl",
                kind="table",
                x=10,
                y=36,
                table_name="MultiSheetBeam",
                headers=["Param", "Val"],
                rows=[["F_kN", "0"], ["L_m", "0"]],
                excel_xlsx_b64=base64.b64encode(xlsx_bytes).decode("ascii"),
                excel_inputs=[
                    {"sheet": "Inputs", "cell": "B2", "expr": "F_load", "unit": "kN"},
                    {"sheet": "Inputs", "cell": "B3", "expr": "L_span", "unit": "m"},
                ],
                excel_outputs=[
                    {"name": "M_beam", "sheet": "Расчёт", "cell_range": "B1", "unit": "kN*m"},
                    {"name": "R_beam", "sheet": "Расчёт", "cell_range": "B2", "unit": "kN"},
                ],
            ),
            Region(
                id="r_sig",
                kind="math",
                x=10,
                y=110,
                expression="sigma_b := M_beam / (500 * cm^3)",
                operator="define_eval",
                result_unit="MPa",
            ),
        ],
    )
    ev = evaluate_worksheet(ws)
    sig_r = next(r for r in ev.regions if r.id == "r_sig")
    assert sig_r.result is not None and sig_r.result.ok
    # M_beam = 25 * 8 / 4 * 1.1 = 55 kN*m -> 55 kN*m / 500 cm^3 = 110 MPa
    assert math.isclose(float(sig_r.result.value), 110.0, rel_tol=1e-6)
    assert sig_r.result.unit == "MPa"

    mcdx_path = tmp_path / "rust_excel_multisheet.mcdx"
    write_mcdx(ws, mcdx_path)
    reloaded = read_mcdx(mcdx_path)
    ev_rt = evaluate_worksheet(reloaded)
    sig_rt = next(r for r in ev_rt.regions if r.kind == "math" and "sigma_b" in r.expression)
    assert sig_rt.result is not None and sig_rt.result.ok
    assert math.isclose(float(sig_rt.result.value), 110.0, rel_tol=1e-6)


@_RUST_SKIP
def test_negative_errors_cycles_and_formula_bomb_limits() -> None:
    # 1. Standard Excel error propagation (#DIV/0!, #REF!, #NAME?)
    err_rows = [
        ["=1/0", "=NoSuchSheet!A1", "=NONEXISTENT_FN(42)"],
    ]
    res_err = evaluate_grid_excel_component(err_rows)
    assert res_err["backend"] == "rust_ironcalc"
    assert res_err["computed_rows"][0][0] == "#DIV/0!"
    assert res_err["computed_rows"][0][1] == "#REF!"
    assert res_err["computed_rows"][0][2] == "#NAME?"
    joined_errs = " | ".join(res_err["errors"])
    assert "#DIV/0!" in joined_errs
    assert "#REF!" in joined_errs
    assert "#NAME?" in joined_errs

    # 2. Direct & functional circular references (#CIRC!)
    cyc_rows = [
        ["=B1+1", "=A1+1"],
    ]
    res_cyc = evaluate_grid_excel_component(cyc_rows)
    assert res_cyc["circular_cells"] >= 2
    assert res_cyc["computed_rows"][0][0] == "#CIRC!"
    assert any("#CIRC!" in e for e in res_cyc["errors"])

    # 3. Formula-bomb & resource limits (max_formula_len, max_cells, max_sheets, max_range_cells)
    long_f = "=1" + "+1" * 200
    res_len = evaluate_grid_excel_component([[long_f]], limits={"max_formula_len": 64})
    assert any("length limit" in e for e in res_len["errors"])

    res_cells = evaluate_grid_excel_component([[1, 2], [3, 4]], limits={"max_cells": 2})
    assert any("cell limit" in e for e in res_cells["errors"])

    res_sheets = evaluate_workbook_excel(
        {"S1": [[1]], "S2": [[2]], "S3": [[3]]},
        limits={"max_sheets": 2},
    )
    assert any("worksheet count limit" in e for e in res_sheets["errors"])

    res_rng = evaluate_grid_excel_component([["=SUM(A1:Z500)"]], limits={"max_range_cells": 100})
    assert any("range cell limit" in e for e in res_rng["errors"])

    res_seq_bomb = evaluate_grid_excel_component([["=SEQUENCE(5000, 5000)"]], limits={"max_range_cells": 1000})
    assert res_seq_bomb["computed_rows"][0][0] == "#NUM!"


def test_transparent_python_fallback_compatibility(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("OPENMATH_EXCEL_BACKEND", "python")
    info = get_excel_backend_info()
    assert info["backend"] == "python"

    rows = [
        ["A", "B"],
        [10, "=A2*3"],
        [20, "=SUM(A2:A3)"],
    ]
    res = evaluate_grid_excel_component(
        rows,
        outputs=[{"name": "p", "cell_range": "B2"}, {"name": "s", "cell_range": "B3"}],
    )
    assert res["backend"] == "python"
    assert res["errors"] == []
    assert res["outputs"]["p"] == pytest.approx(30.0)
    assert res["outputs"]["s"] == pytest.approx(30.0)
