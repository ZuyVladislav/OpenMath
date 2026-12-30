"""Tests for Full Symbolic CAS Parity (PR 1, v0.8.4):
- Laplace / Inverse Laplace, Fourier / Inverse Fourier, Z-transform / Inverse Z-transform
- `assume` (x>0, x<0, real, positive, integer)
- `parfrac`, `collect`, `coeffs`, `rewrite(exp/sin/cos/ln)`
- Chained modifiers (`simplify, assume, x>0, float, 4`, `parfrac, s, invlaplace, s, t`, etc.)
- Symbolic matrices (`det`, `inv`, `eigenvals`) with parameters and Pint physical units
- REST `/api/symbolic` and MCP tool `math_symbolic`
"""

from __future__ import annotations

import math

import sympy as sp
from fastapi.testclient import TestClient

from openmath.engine.evaluator import evaluate_worksheet
from openmath.engine.symbolic_transforms import (
    fourier_transform,
    inv_fourier_transform,
    inv_laplace_transform,
    inv_z_transform,
    laplace_transform,
    partial_fractions,
    rewrite_symbolic,
    sym_det,
    sym_eigenvals,
    sym_inv,
    z_transform,
)
from openmath.mcp_server import TOOLS_SPEC, dispatch_tool_call
from openmath.models import Region, Worksheet
from openmath.server import create_app


def _eval_single_sym(expr: str, setup: list[str] | None = None):
    regions = []
    for i, s_expr in enumerate(setup or [], 1):
        regions.append(Region(id=f"s{i}", kind="math", operator="define", expression=s_expr, page=1, x=20, y=10 + i * 12))
    regions.append(Region(id="sym", kind="math", operator="symbolic", expression=expr, page=1, x=20, y=120))
    ws = evaluate_worksheet(Worksheet(title="sym_cas_test", regions=regions))
    res = ws.regions[-1].result
    assert res is not None and res.ok, f"Failed for {expr!r}: {res.error if res else 'no result'}"
    return res


def test_laplace_fourier_and_z_transforms_direct():
    s, t, w, n, z, a = sp.symbols("s t w n z a")

    # Laplace & inverse Laplace
    L1 = laplace_transform("exp(-a*t)*sin(w*t)", "t", "s")
    assert sp.simplify(L1 - w / ((s + a) ** 2 + w**2)) == 0
    iL1 = inv_laplace_transform("1 / (s * (s + 2))", "s", "t")
    assert sp.simplify(iL1 - (sp.Rational(1, 2) - sp.exp(-2 * t) / 2)) == 0

    # Fourier & inverse Fourier (angular frequency convention)
    F1 = fourier_transform("exp(-a*abs(t))", "t", "w")
    assert sp.simplify(F1 - 2 * a / (a**2 + w**2)) == 0
    iF1 = inv_fourier_transform("2*a / (a^2 + w^2)", "w", "t")
    assert sp.simplify(iF1 - sp.exp(-a * sp.Abs(t))) == 0

    F2 = fourier_transform("exp(-a*t^2)", "t", "w")
    a_pos = sp.Symbol("a", positive=True)
    assert sp.simplify(F2.subs(a, a_pos) - sp.sqrt(sp.pi / a_pos) * sp.exp(-(w**2) / (4 * a_pos))) == 0

    F3 = fourier_transform("exp(-a*t)*Heaviside(t)", "t", "w")
    assert sp.simplify(F3 - 1 / (a + sp.I * w)) == 0
    iF3 = inv_fourier_transform("1 / (a + I*w)", "w", "t")
    assert sp.simplify(iF3 - sp.exp(-a * t) * sp.Heaviside(t)) == 0

    # Z-transform & inverse Z-transform
    Z1 = z_transform("a^n", "n", "z")
    assert sp.simplify(Z1 - z / (z - a)) == 0
    iZ1 = inv_z_transform("z / (z - a)", "z", "n")
    assert sp.simplify(iZ1 - a**n) == 0

    Z2 = z_transform("n * a^n", "n", "z")
    assert sp.simplify(Z2 - a * z / (z - a) ** 2) == 0
    iZ2 = inv_z_transform("z / (z - 1)^2", "z", "n")
    assert sp.simplify(iZ2 - n) == 0

    Z3 = z_transform("cos(w*n)", "n", "z")
    assert sp.simplify(Z3 - z * (z - sp.cos(w)) / (z**2 - 2 * z * sp.cos(w) + 1)) == 0
    iZ3 = inv_z_transform("z*(z - cos(w)) / (z^2 - 2*z*cos(w) + 1)", "z", "n")
    assert sp.simplify(iZ3 - sp.cos(w * n)) == 0


def test_assume_parfrac_collect_coeffs_and_rewrite_modifiers():
    # assume modifiers genuinely affect SymPy simplification
    r_pos = _eval_single_sym("sqrt(x^2) -> simplify, assume, x>0")
    assert r_pos.display_value == "x"

    r_neg = _eval_single_sym("sqrt(x^2) -> simplify, assume, x<0")
    assert r_neg.display_value == "-x"

    r_int = _eval_single_sym("sin(n*pi) -> simplify, assume, n=integer")
    assert r_int.display_value == "0"

    r_abs = _eval_single_sym("abs(a) + sqrt(a^2) -> simplify, assume, positive")
    assert r_abs.display_value == "2*a"

    # parfrac
    r_pf = _eval_single_sym("1 / (s * (s + 2)) -> parfrac, s")
    s_sym = sp.Symbol("s")
    assert sp.simplify(sp.sympify(r_pf.display_value) - (1 / (2 * s_sym) - 1 / (2 * (s_sym + 2)))) == 0
    assert sp.simplify(partial_fractions("1/(s*(s+3))", "s") - (1 / (3 * s_sym) - 1 / (3 * (s_sym + 3)))) == 0

    # collect & coeffs
    r_col = _eval_single_sym("(a + b)*x^2 + c*x + d*x^2 + 2 -> collect, x")
    assert "x**2" in r_col.display_value and "(a + b + d)" in r_col.display_value

    r_coeffs = _eval_single_sym("(x + 2)^3 -> expand, coeffs, x")
    assert r_coeffs.value == [[8.0], [12.0], [6.0], [1.0]]

    # rewrite(exp/sin/cos/ln) — both comma and call style
    r_rw_exp = _eval_single_sym("cos(x) -> rewrite(exp)")
    assert "exp" in r_rw_exp.display_value

    r_rw_sin = _eval_single_sym("tan(x) -> rewrite, sin")
    assert "sin" in r_rw_sin.display_value

    r_rw_cos = _eval_single_sym("sin(x)^2 -> rewrite, cos")
    assert "cos" in r_rw_cos.display_value

    r_rw_ln = _eval_single_sym("asinh(x) -> rewrite(ln)")
    assert "log" in r_rw_ln.display_value
    assert "log" in str(rewrite_symbolic("atanh(x)", "ln"))


def test_chained_modifiers_and_transforms_on_sheet():
    # Exact required chain: simplify, assume, x>0, float, 4
    r_chain1 = _eval_single_sym("sqrt(2)*sqrt(x^2) -> simplify, assume, x>0, float, 4")
    assert "1.414" in r_chain1.display_value and "x" in r_chain1.display_value and "sqrt" not in r_chain1.display_value

    # Laplace -> partial fractions
    r_chain2 = _eval_single_sym("1 - exp(-2*t) -> laplace, t, s, parfrac, s")
    s_sym = sp.Symbol("s")
    assert sp.simplify(sp.sympify(r_chain2.display_value) - (1 / s_sym - 1 / (s_sym + 2))) == 0

    # Partial fractions -> inverse Laplace
    r_chain3 = _eval_single_sym("2 / (s*(s + 2)) -> parfrac, s, invlaplace, s, t")
    t_sym = sp.Symbol("t")
    assert sp.simplify(sp.sympify(r_chain3.display_value) - (1 - sp.exp(-2 * t_sym))) == 0

    # Fourier & Z-transform via `->`
    r_ft = _eval_single_sym("exp(-3*abs(t)) -> fourier, t, w")
    w_sym = sp.Symbol("w")
    assert sp.simplify(sp.sympify(r_ft.display_value) - 6 / (w_sym**2 + 9)) == 0

    r_zt = _eval_single_sym("2^n -> ztrans, n, z")
    z_sym = sp.Symbol("z")
    assert sp.simplify(sp.sympify(r_zt.display_value) - z_sym / (z_sym - 2)) == 0

    r_izt = _eval_single_sym("z / (z - 3) -> invztrans, z, n")
    n_sym = sp.Symbol("n")
    assert sp.simplify(sp.sympify(r_izt.display_value) - 3**n_sym) == 0


def test_symbolic_matrices_with_parameters_and_units():
    # Direct parametric symbolic matrix: det, inv, eigenvals
    r_det = _eval_single_sym("det(matrix([[2*k, -k], [-k, 2*k]])) -> simplify")
    k_sym = sp.Symbol("k")
    assert sp.simplify(sp.sympify(r_det.display_value) - 3 * k_sym**2) == 0

    r_inv = _eval_single_sym("matrix([[a, 0], [0, b]]) -> inv")
    assert "1/a" in r_inv.display_value and "1/b" in r_inv.display_value

    r_eig = _eval_single_sym("matrix([[2*k, -k], [-k, 2*k]]) -> eigenvals")
    assert "3*k" in r_eig.display_value and "k" in r_eig.display_value

    # Matrix defined in worksheet with Pint physical units (kN/m) -> det / inv / eigenvals preserve units!
    r_u_det = _eval_single_sym("det(K) -> simplify", setup=["K := matrix([[2, 0], [0, 3]]) * kN / m"])
    assert "6" in r_u_det.display_value and "kN" in r_u_det.display_value and "m" in r_u_det.display_value

    r_u_inv = _eval_single_sym("K -> inv", setup=["K := matrix([[2, 0], [0, 4]]) * MPa"])
    assert "1/(2*MPa)" in r_u_inv.display_value and "1/(4*MPa)" in r_u_inv.display_value

    r_u_eig = _eval_single_sym("K -> eigenvals", setup=["K := matrix([[2, -1], [-1, 2]]) * kN / m"])
    assert "3*kN/m" in r_u_eig.display_value and "kN/m" in r_u_eig.display_value

    # Direct Python helpers with Pint Quantity matrix
    from openmath.units import get_ureg

    ureg = get_ureg()
    q_mat = [[2, 0], [0, 5]] * ureg("N / mm")
    d_q = sym_det(q_mat)
    assert "10" in str(d_q) and "N" in str(d_q) and "mm" in str(d_q)
    inv_q = sym_inv(q_mat)
    assert inv_q.shape == (2, 2)
    eig_q = sym_eigenvals(q_mat)
    assert eig_q.shape == (2, 1)


def test_symbolic_rest_api_and_mcp_tool():
    tool_names = [t["name"] for t in TOOLS_SPEC]
    assert "math_symbolic" in tool_names

    mcp_res = dispatch_tool_call(
        "math_symbolic",
        {
            "expression": "sqrt(2)*sqrt(x^2)",
            "modifiers": ["simplify", "assume", "x>0", "float", "4"],
        },
    )
    assert mcp_res["ok"] is True
    assert "1.414" in mcp_res["result_text"] and "x" in mcp_res["result_text"]

    mcp_mat = dispatch_tool_call(
        "math_symbolic",
        {
            "expression": "K -> eigenvals",
            "variables": {"K": "matrix([[2, -1], [-1, 2]]) * kN / m"},
        },
    )
    assert mcp_mat["ok"] is True
    assert "3*kN/m" in mcp_mat["result_text"]

    app = create_app()
    client = TestClient(app)
    resp = client.post(
        "/api/symbolic",
        json={
            "expression": "exp(-a*abs(t))",
            "modifiers": "fourier, t, w",
        },
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["ok"] is True
    a_sym, w_sym = sp.symbols("a w")
    assert sp.simplify(sp.sympify(body["result_text"]) - 2 * a_sym / (a_sym**2 + w_sym**2)) == 0

    resp_num = client.post(
        "/api/symbolic",
        json={"expression": "det(matrix([[3, 1], [1, 2]])) -> simplify"},
    )
    assert resp_num.status_code == 200
    assert math.isclose(resp_num.json()["numeric_value"], 5.0, rel_tol=1e-9)
