"""Unit tests for chained symEval commands, symbolic matrix/coeffs functions, backtick identifiers, and builtins."""

from __future__ import annotations

import numpy as np

from openmath.engine.evaluator import evaluate_worksheet
from openmath.mcdx.reader import _sanitize_var_name
from openmath.models import Region, Worksheet


def test_sanitize_backtick_identifier() -> None:
    """Backtick suffixes used in engineering Mathcad Prime worksheets become valid Python identifiers."""
    clean = _sanitize_var_name("Xg`")
    assert clean.isidentifier()
    assert clean != _sanitize_var_name("Xg")


def test_symbolic_matrix_dot_det_and_coeffs_callable() -> None:
    """Symbolic user functions using matrix dot product, vector norm det(), and chained coeffs work."""
    ws = Worksheet(
        title="sym_matrix_coeffs",
        regions=[
            Region(
                id="r0",
                kind="math",
                operator="symbolic",
                expression=(
                    "GeoR(x, y, z, a, b, c, r) := "
                    "-((matrix([[x], [y], [z]]) * matrix([[a], [b], [c]]))**2) - r**2 + "
                    "(det(matrix([[x], [y], [z]])))**2 -> simplify"
                ),
            ),
            Region(
                id="r1",
                kind="math",
                operator="symbolic",
                expression="CoeffR(px, py, pz, l, m, n, a, b, c, r) := GeoR(px + l * t, py + m * t, pz + n * t, a, b, c, r) -> collect, t -> coeffs, t",
            ),
            Region(id="r2", kind="math", expression="c0 := CoeffR(0, 0, 0, 1, 0, 0, 0, 0, 1, 2)[0]"),
            Region(id="r3", kind="math", expression="c1 := CoeffR(0, 0, 0, 1, 0, 0, 0, 0, 1, 2)[1]"),
            Region(id="r4", kind="math", expression="c2 := CoeffR(0, 0, 0, 1, 0, 0, 0, 0, 1, 2)[2]"),
        ],
    )
    res = evaluate_worksheet(ws)
    by_id = {r.id: r.result for r in res.regions}
    assert by_id["r0"] is not None and by_id["r0"].ok
    assert by_id["r1"] is not None and by_id["r1"].ok
    assert by_id["r2"] is not None and by_id["r2"].ok and abs(by_id["r2"].value - (-4.0)) < 1e-9
    assert by_id["r3"] is not None and by_id["r3"].ok and abs(by_id["r3"].value - 0.0) < 1e-9
    assert by_id["r4"] is not None and by_id["r4"].ok and abs(by_id["r4"].value - 1.0) < 1e-9


def test_builtins_concat_kronecker_and_rkadapt_alias() -> None:
    """Mathcad built-ins concat(), kronecker(), and Rkadapt alias evaluate cleanly."""
    ws = Worksheet(
        title="builtins_veha23",
        regions=[
            Region(id="r1", kind="math", expression='s := concat("A", 1, "B")'),
            Region(id="r2", kind="math", expression="k1 := kronecker(2, 2)"),
            Region(id="r3", kind="math", expression="k0 := kronecker(2, 3)"),
            Region(id="r4", kind="math", expression="f(t, y) := y"),
            Region(id="r5", kind="math", expression="sol := Rkadapt(matrix([[1]]), 0, 1, 10, f)"),
        ],
    )
    res = evaluate_worksheet(ws)
    by_id = {r.id: r.result for r in res.regions}
    assert by_id["r1"] is not None and by_id["r1"].ok and by_id["r1"].value == "A1B"
    assert by_id["r2"] is not None and by_id["r2"].ok and abs(by_id["r2"].value - 1.0) < 1e-12
    assert by_id["r3"] is not None and by_id["r3"].ok and abs(by_id["r3"].value - 0.0) < 1e-12
    assert by_id["r5"] is not None and by_id["r5"].ok
    arr = np.asarray(by_id["r5"].value, dtype=float)
    assert abs(arr[-1, 1] - np.e) < 1e-3
