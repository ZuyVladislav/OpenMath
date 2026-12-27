"""v2.2 tests: MCDX-351 Pareto Pack 7 — systemic engine/unit/solver/program fixes."""

from __future__ import annotations

import math

import pytest

from openmath.engine.evaluator import evaluate_worksheet
from openmath.engine.program import execute_program_block
from openmath.models import Region, Worksheet
from openmath.units import make_quantity, simplify_quantity


class TestComplexAndUnitFormatting:
    def test_math_unary_supports_complex_arguments(self) -> None:
        ws = Worksheet(
            regions=[
                Region(id="r1", kind="math", expression="theta := 0.5880026", operator="define"),
                Region(id="r2", kind="math", expression="z := 3.605551275 * exp(1j * theta)", operator="define_eval"),
                Region(id="r3", kind="math", expression="s := sin(1j * 0.5)", operator="define_eval"),
                Region(id="r4", kind="math", expression="c := cos(1j * 0.5)", operator="define_eval"),
            ]
        )
        ev = evaluate_worksheet(ws)
        by_id = {r.id: r for r in ev.regions}
        assert by_id["r2"].result is not None and by_id["r2"].result.ok, by_id["r2"].result
        assert by_id["r2"].result.value["real"] == pytest.approx(3.0, rel=1e-3)
        assert by_id["r2"].result.value["imag"] == pytest.approx(2.0, rel=1e-3)
        assert by_id["r3"].result is not None and by_id["r3"].result.ok
        assert by_id["r3"].result.value["imag"] == pytest.approx(math.sinh(0.5), rel=1e-4)
        assert by_id["r4"].result is not None and by_id["r4"].result.ok
        assert by_id["r4"].result.value["real"] == pytest.approx(math.cosh(0.5), rel=1e-4)

    def test_g_unit_override_on_acceleration_uses_standard_gravity(self) -> None:
        q_acc = make_quantity(-9.80665, "m / s**2")
        res_acc = simplify_quantity(q_acc, "g")
        assert float(res_acc.magnitude) == pytest.approx(-1.0, rel=1e-6)

        q_acc2 = make_quantity(-0.700475, "m / s**2")
        res_acc2 = simplify_quantity(q_acc2, "g")
        assert float(res_acc2.magnitude) == pytest.approx(-0.700475 / 9.80665, rel=1e-5)

        # Mass unit `g` MUST remain gram!
        q_mass = make_quantity(2.5, "kg")
        res_mass = simplify_quantity(q_mass, "g")
        assert float(res_mass.magnitude) == pytest.approx(2500.0, rel=1e-6)

    def test_uscs_mixed_linear_load_collapses_to_force(self) -> None:
        q = make_quantity(6.0, "inch") * make_quantity(69.0, "plf")
        s_us = simplify_quantity(q, "", si_base_default=True, unit_system="us")
        assert float(s_us.magnitude) == pytest.approx(34.5, rel=1e-6)
        assert "pound" in str(s_us.units) or "lbf" in str(s_us.units)

    def test_dimensionless_percent_and_angle_overrides(self) -> None:
        ws = Worksheet(
            regions=[
                Region(id="r1", kind="math", expression="cv := 0.230604 / 7.483586", operator="eval", result_unit="((1) * 0.01)"),
                Region(id="r2", kind="math", expression="cv_q := (0.230604 * m / s**2) / (7.483586 * m / s**2)", operator="eval", result_unit="((1) * 0.01)"),
                Region(id="r3", kind="math", expression="ang := asinh(sinh(103.2 * deg))", operator="define_eval", result_unit="deg"),
            ]
        )
        ev = evaluate_worksheet(ws)
        by_id = {r.id: r for r in ev.regions}
        assert float(by_id["r1"].result.value) == pytest.approx(3.08146, rel=1e-3)
        assert float(by_id["r2"].result.value) == pytest.approx(3.08146, rel=1e-3)
        assert float(by_id["r3"].result.value) == pytest.approx(103.2, rel=1e-3)


class TestSymbolicDiffSolveAndPrograms:
    def test_symbolic_4arg_diff_keeps_variable_and_order(self) -> None:
        ws = Worksheet(
            regions=[
                Region(id="r1", kind="math", expression="h(x) := diff((x)**(2), x, x, 1) + 4 * x + 16 ->", operator="symbolic"),
                Region(id="r2", kind="math", expression="h(10)", operator="eval"),
            ]
        )
        ev = evaluate_worksheet(ws)
        by_id = {r.id: r for r in ev.regions}
        assert by_id["r2"].result is not None and by_id["r2"].result.ok, by_id["r2"].result
        assert float(by_id["r2"].result.value) == pytest.approx(76.0, rel=1e-5)

    def test_solve_block_strict_inequality_with_quantity_and_bare_zero(self) -> None:
        ws = Worksheet(
            regions=[
                Region(
                    id="sb1",
                    kind="solve",
                    solve_mode="find",
                    guesses={"t": "0.5 * hour"},
                    constraints=["10 * m + 10 * (m / s) * t - 0.5 * 9.8 * (m / s**2) * t**2 - 2 * m = 0", "t > 0"],
                    targets=["t"],
                    target_units={"t": "s"},
                ),
            ]
        )
        ev = evaluate_worksheet(ws)
        sb = ev.regions[0].result
        assert sb is not None and sb.ok, sb
        # Positive root of 4.9 t^2 - 10 t - 8 = 0 is t ≈ 2.6556 s
        assert float(sb.solved_variables["t"]["value"]) == pytest.approx(2.65561, rel=1e-3)

    def test_program_destructuring_row_and_conditional_locals(self) -> None:
        from openmath.engine.evaluator import _make_base_env

        base_env = _make_base_env(0)
        reg_row = Region(
            id="p1",
            kind="program",
            program_lang="mathcad",
            program_target="swap_pair(a, b)",
            program_code="matrix([[x, y]]) ← matrix([[b * 2, a + 1]])\nmatrix([[x], [y]])",
        )
        fn, _ = execute_program_block(reg_row, base_env)
        res = fn(3, 5)
        assert float(res[0, 0]) == pytest.approx(10.0)
        assert float(res[1, 0]) == pytest.approx(4.0)

        reg_cond = Region(
            id="p2",
            kind="program",
            program_lang="mathcad",
            program_target="pick_idx(v)",
            program_code=(
                "m ← v[0]\n"
                "for k in mrange(0, rows(v) - 1)\n"
                "    if v[k] < m\n"
                "        m ← v[k]\n"
                "        idx ← k\n"
                "idx"
            ),
        )
        fn2, _ = execute_program_block(reg_cond, base_env)
        # When v[0] is already minimum, `idx` defaults to 0 instead of UnboundLocalError!
        assert fn2([1.0, 2.0, 3.0]) == 0
        assert fn2([5.0, 2.0, 9.0]) == 1
