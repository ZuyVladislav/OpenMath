"""Pre-release security, numerical edge-case, XSD round-trip, and linter audit tests for v0.9.4."""

from __future__ import annotations

import io
import math
import pathlib
import zipfile

from lxml import etree

from openmath.cad.kompas_table import parse_kompas_variables_xlsx
from openmath.engine.evaluator import evaluate_worksheet
from openmath.exporters.docx_exporter import _rasterize_plot_svg_png
from openmath.exporters.html_exporter import export_html
from openmath.linter import lint_worksheet
from openmath.mcdx.reader import read_mcdx
from openmath.mcdx.validator import validate_mcdx_archive
from openmath.mcdx.writer import write_mcdx
from openmath.models import EvalResult, Region, Worksheet


def test_inv_solve_branch_respects_vectorize_context_and_sec_min_units() -> None:
    """`vectorize(f(A, B))` must stay elementwise, `sec^(-1) * 5` must resolve unit `s`, and string/singular matrices must fail cleanly."""
    ws = Worksheet(
        title="Inv Solve Branch Edge Audit",
        regions=[
            Region(id="r1", kind="math", x=10, y=10, expression="A := matrix([[2, 4], [5, 10]])", operator="define"),
            Region(id="r2", kind="math", x=10, y=25, expression="B := matrix([[6, 8], [15, 20]])", operator="define"),
            Region(id="r3", kind="math", x=10, y=40, expression="f_inv(X, Y) := (X)^(-1) * Y", operator="define"),
            Region(id="r4", kind="math", x=10, y=55, expression="V_el := vectorize(f_inv(A, B))", operator="define_eval"),
            Region(id="r5", kind="math", x=10, y=70, expression="freq_s := (sec)^(-1) * 5", operator="define_eval", result_unit="Hz"),
            Region(id="r6", kind="math", x=10, y=85, expression="freq_m := (min)^(-1) * 60", operator="define_eval", result_unit="Hz"),
            Region(
                id="r7",
                kind="math",
                x=10,
                y=100,
                expression="C_real := ((1 + 1j) * matrix([[2, 0], [0, 4]]))^(-1) * ((1 + 1j) * matrix([[6], [8]]))",
                operator="define_eval",
            ),
            Region(
                id="r8",
                kind="math",
                x=10,
                y=115,
                expression='S_bad := (matrix([["1", "2"], ["3", "4"]]))^(-1) * matrix([["5"], ["6"]])',
                operator="eval",
            ),
            Region(
                id="r9",
                kind="math",
                x=10,
                y=130,
                expression="Sing_bad := (matrix([[1, 2], [2, 4]]))^(-1) * matrix([[3], [6]])",
                operator="eval",
            ),
        ],
    )
    ev = evaluate_worksheet(ws)
    by_id = {r.id: r.result for r in ev.regions}

    # `A` is singular (`[[2, 4], [5, 10]]`), so matrix solve would fail, whereas elementwise `(1/A)*B` is `[[3, 2], [3, 2]]`
    assert by_id["r4"] is not None and by_id["r4"].ok
    assert by_id["r4"].value == [[3.0, 2.0], [3.0, 2.0]]

    assert by_id["r5"] is not None and by_id["r5"].ok and math.isclose(float(by_id["r5"].value), 5.0, rel_tol=1e-12)
    assert by_id["r6"] is not None and by_id["r6"].ok and math.isclose(float(by_id["r6"].value), 1.0, rel_tol=1e-12)

    # Cancelled complex factor `(1+1j)` should snap back to plain real floats `[3.0, 2.0]`
    assert by_id["r7"] is not None and by_id["r7"].ok
    assert by_id["r7"].value == [[3.0], [2.0]]

    # Non-numeric string matrix and singular numeric matrix must fail cleanly
    assert by_id["r8"] is not None and not by_id["r8"].ok
    assert by_id["r9"] is not None and not by_id["r9"].ok


def test_vectorized_1d_float64_range_enforces_max_index_cap() -> None:
    """Vectorized 1D range fast path (`size >= 32`) must enforce `_MAX_RANGE_ASSIGN_INDEX` without huge allocation."""
    ws = Worksheet(
        title="Range Cap Audit",
        regions=[
            Region(id="r1", kind="math", x=10, y=10, expression="i := mrange(2500000, 2500040)", operator="define"),
            Region(id="r2", kind="math", x=10, y=25, expression="X[i] := i * 2", operator="define"),
        ],
    )
    ev = evaluate_worksheet(ws)
    r2 = next(r for r in ev.regions if r.id == "r2")
    assert r2.result is not None and not r2.result.ok
    assert "safety limit" in (r2.result.error or "").lower()


def test_solve_target_blocks_dunder_and_invalid_identifiers_and_normalizes_nfkc() -> None:
    """`solve_target` / `solve_func_name` / destructuring must reject internal `__` / `_om_` / XSS strings and normalize NFKC."""
    ws = Worksheet(
        title="Solve Target Security Audit",
        regions=[
            Region(
                id="sb_dunder",
                kind="solve",
                x=10,
                y=10,
                operator="define",
                solve_mode="find",
                solve_target="__vectorize_mode__",
                guesses={"x": "1"},
                constraints=["x = 1"],
                targets=["x"],
            ),
            Region(
                id="sb_internal",
                kind="solve",
                x=10,
                y=25,
                operator="define",
                solve_mode="find",
                solve_target="_om_int_deadline",
                guesses={"x": "1"},
                constraints=["x = 999999"],
                targets=["x"],
            ),
            Region(
                id="sb_xss",
                kind="solve",
                x=10,
                y=40,
                operator="define",
                solve_mode="find",
                solve_target="<script>alert(1)</script>",
                guesses={"x": "1"},
                constraints=["x = 2"],
                targets=["x"],
            ),
            # Matrix multiplication must remain unaffected by the rejected `__vectorize_mode__` injection above
            Region(
                id="mat_chk",
                kind="math",
                x=10,
                y=55,
                expression="matrix([[1, 2], [3, 4]]) * matrix([[1], [1]])",
                operator="eval",
            ),
            # Unicode Mathematical Italic Small C (`\U0001d450`) in solve_target normalizes to ASCII `c`
            Region(
                id="sb_nfkc",
                kind="solve",
                x=10,
                y=70,
                operator="define",
                solve_mode="find",
                solve_target="\U0001d450",
                guesses={"z": "2"},
                constraints=["z^2 = 25"],
                targets=["z"],
            ),
            Region(id="c_chk", kind="math", x=10, y=85, expression="c", operator="eval"),
            # Flat 1D matrix destructuring `[u1, u2]`
            Region(
                id="sb_flat",
                kind="solve",
                x=10,
                y=100,
                operator="define",
                solve_mode="find",
                solve_func_name="matrix",
                solve_func_params=["[u1, u2]"],
                guesses={"p": "1", "q": "1"},
                constraints=["p + q = 7", "p - q = 3"],
                targets=["p", "q"],
            ),
            Region(id="flat_chk", kind="math", x=10, y=115, expression="u1 * 10 + u2", operator="eval"),
        ],
    )
    ev = evaluate_worksheet(ws)
    by_id = {r.id: r.result for r in ev.regions}

    assert by_id["sb_dunder"] is not None and not by_id["sb_dunder"].ok
    assert "disallowed" in (by_id["sb_dunder"].error or "").lower()
    assert by_id["sb_internal"] is not None and not by_id["sb_internal"].ok
    assert by_id["sb_xss"] is not None and not by_id["sb_xss"].ok

    assert by_id["mat_chk"] is not None and by_id["mat_chk"].ok
    assert by_id["mat_chk"].value == [[3.0], [7.0]]

    assert by_id["c_chk"] is not None and by_id["c_chk"].ok
    assert math.isclose(float(by_id["c_chk"].value), 5.0, rel_tol=1e-5)

    assert by_id["flat_chk"] is not None and by_id["flat_chk"].ok
    assert math.isclose(float(by_id["flat_chk"].value), 52.0, rel_tol=1e-5)


def test_mcdx_writer_matrix_destructuring_in_math_program_and_solveblock_xsd(tmp_path: pathlib.Path) -> None:
    """`matrix([[a], [b]])` LHS in math/program/localDefine and function guesses in `<solveblock>` must emit XSD-valid `.mcdx`."""
    ws = Worksheet(
        title="Matrix LHS & Solve Function Guess XSD",
        regions=[
            Region(
                id="r1",
                kind="math",
                x=10,
                y=10,
                expression="matrix([[m], [s]]) := matrix([[12], [34]])",
                operator="define",
            ),
            Region(id="r2", kind="math", x=10, y=28, expression="m + s", operator="eval"),
            Region(
                id="p1",
                kind="program",
                x=10,
                y=48,
                program_lang="mathcad",
                program_target="matrix([[F_out], [g]])",
                program_code="matrix([[c], [V]]) ← matrix([[3], [4]])\nmatrix([[c + V], [c * V]])",
            ),
            Region(id="r3", kind="math", x=10, y=90, expression="F_out + g", operator="eval"),
            Region(
                id="sb_min",
                kind="solve",
                x=10,
                y=115,
                operator="define",
                solve_mode="minimize",
                solve_target="x_opt",
                guesses={"W(x)": "(x - 3)^2 + 1", "x": "0"},
                constraints=["x >= 0"],
                targets=["W", "x"],
            ),
            Region(id="r4", kind="math", x=10, y=200, expression="x_opt", operator="eval"),
        ],
    )
    out = tmp_path / "matrix_lhs_xsd.mcdx"
    write_mcdx(ws, out)

    val = validate_mcdx_archive(out)
    assert val["valid"], f"XSD validation failed: {val['errors']}"

    with zipfile.ZipFile(out, "r") as zf:
        xml_txt = zf.read("mathcad/worksheet.xml").decode("utf-8")
    assert ">[[m]<" not in xml_txt
    assert ">[[F_out]<" not in xml_txt
    assert 'labels="UNIT">m<' not in xml_txt
    assert 'labels="UNIT">V<' not in xml_txt

    ws_rt = evaluate_worksheet(read_mcdx(out))
    vals = {r.expression: r.result.value for r in ws_rt.regions if r.kind == "math" and r.result and r.result.ok}
    assert math.isclose(float(vals["m + s"]), 46.0, rel_tol=1e-9)
    # `g` defined by program matrix destructuring must not be rewritten to gravity `g_0`
    assert "F_out + g" in vals and math.isclose(float(vals["F_out + g"]), 19.0, rel_tol=1e-9)
    assert math.isclose(float(vals["x_opt"]), 3.0, rel_tol=1e-4)


def test_linter_recognizes_solve_target_matrix_destructuring_and_indexed_program() -> None:
    """Strict linter must track `solve_target`, solve matrix destructuring, and indexed `program_target` without false warnings."""
    ws = Worksheet(
        title="Linter v0.9.4 Parity",
        regions=[
            Region(id="r0", kind="math", x=20, y=15, width=60, expression="t := mrange(0, 1)", operator="define"),
            Region(id="r1", kind="math", x=90, y=15, width=60, expression="p := mrange(0, 1)", operator="define"),
            Region(
                id="p1",
                kind="program",
                x=20,
                y=32,
                width=120,
                program_lang="mathcad",
                program_target="N[t, p]",
                program_code="if t == p\n    return 5\nelse\n    return 1",
            ),
            Region(
                id="sb1",
                kind="solve",
                x=20,
                y=68,
                width=120,
                operator="define",
                solve_mode="find",
                solve_target="c_sol",
                guesses={"z": "1"},
                constraints=["z^2 = 9"],
                targets=["z"],
            ),
            Region(
                id="sb2",
                kind="solve",
                x=20,
                y=115,
                width=120,
                operator="define",
                solve_mode="find",
                solve_func_name="matrix",
                solve_func_params=["[[a_sol]", "[b_sol]]"],
                guesses={"x": "1", "y": "1"},
                constraints=["x + y = 5", "x - y = 1"],
                targets=["x", "y"],
            ),
            Region(
                id="r_out",
                kind="math",
                x=20,
                y=170,
                width=120,
                expression="det(N) + c_sol + a_sol + b_sol",
                operator="eval",
            ),
        ],
    )
    rep = lint_worksheet(ws, strict=True)
    assert rep.ok, f"Unexpected lint issues: {rep.issues}"
    assert rep.error_count == 0 and rep.warning_count == 0


def test_kompas_xlsx_and_docx_svg_block_xxe_and_raster_dos(tmp_path: pathlib.Path) -> None:
    """XLSX variable importer and DOCX SVG rasterizer must block XXE entities and cap raster dimensions."""
    secret_file = tmp_path / "secret_probe.txt"
    secret_file.write_text("TOP_SECRET_MARKER_941", encoding="utf-8")
    sec_uri = secret_file.as_uri()

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr(
            "xl/sharedStrings.xml",
            f'<?xml version="1.0" encoding="UTF-8"?>'
            f'<!DOCTYPE sst [<!ENTITY xxe SYSTEM "{sec_uri}">]>'
            f'<sst xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
            f"<si><t>&xxe;</t></si><si><t>Name</t></si><si><t>Expression</t></si></sst>",
        )
        zf.writestr(
            "xl/worksheets/sheet1.xml",
            '<?xml version="1.0" encoding="UTF-8"?>'
            '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
            "<sheetData>"
            '<row r="1"><c r="A1" t="s"><v>1</v></c><c r="B1" t="s"><v>2</v></c></row>'
            '<row r="2"><c r="A2" t="s"><v>0</v></c><c r="B2" t="n"><v>42</v></c></row>'
            "</sheetData></worksheet>",
        )
    rows = parse_kompas_variables_xlsx(buf.getvalue())
    dumped = str(rows)
    assert "TOP_SECRET_MARKER_941" not in dumped

    xxe_svg = (
        f'<!DOCTYPE svg [<!ENTITY xxe SYSTEM "{sec_uri}">]>'
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 2000000 2000000">'
        '<text x="10" y="30">&xxe;</text></svg>'
    )
    png_bytes = _rasterize_plot_svg_png(xxe_svg, scale=2.0)
    if png_bytes is not None:
        # PNG IHDR width and height (bytes 16..24) must be clamped to <= 4096
        w_px = int.from_bytes(png_bytes[16:20], "big")
        h_px = int.from_bytes(png_bytes[20:24], "big")
        assert w_px <= 4096 and h_px <= 4096


def test_html_exporter_sanitizes_malicious_plot_svg(tmp_path: pathlib.Path) -> None:
    """`export_html(..., evaluate=False)` must strip scripts, foreignObject, event handlers, and javascript: URIs from `plot_svg`."""
    malicious_svg = (
        '<!DOCTYPE svg [<!ENTITY x "1">]>'
        '<svg viewBox="0 0 100 60" onload="alert(1)">'
        "<script>window.pwned = true;</script>"
        '<foreignObject><iframe src="javascript:alert(2)"></iframe></foreignObject>'
        '<line x1="0" y1="0" x2="100" y2="60" stroke="black" onclick="evil()"/>'
        "</svg>"
    )
    ws = Worksheet(
        title="SVG Sanitization Audit",
        regions=[
            Region(
                id="p1",
                kind="plot",
                x=10,
                y=10,
                plot_title="Beam Plot",
                result=EvalResult(ok=True, plot_svg=malicious_svg),
            )
        ],
    )
    out_html = tmp_path / "sanitized.html"
    export_html(ws, out_html, auto_evaluate=False)
    txt = out_html.read_text(encoding="utf-8")
    assert "<script" not in txt.lower()
    assert "<foreignobject" not in txt.lower()
    assert "<iframe" not in txt.lower()
    assert "onload=" not in txt.lower()
    assert "onclick=" not in txt.lower()
    assert "javascript:" not in txt.lower()
    assert "<!doctype svg" not in txt.lower()
    assert "<svg" in txt
