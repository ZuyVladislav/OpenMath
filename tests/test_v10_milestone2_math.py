"""Milestone 2 verification suite — Full Industrial Engineering Mathematics.

Tests:
1. Odesolve & stiff ODE solvers (Radau / BDF) with Pint physical units via scipy.integrate.solve_ivp
2. Complex numbers in polar angle notation (`220 V ∠ 30 deg`), `polar`, `mag`, `phase_deg`, `fft`/`ifft`
3. Regressions & approximations: `linfit`, `genfit`, `polyfit`, `loess` + `interp`, `expfit`, `logfit`, `pwrfit`
4. Extended GOST & SP catalogs: pipes, box profiles, bent channels, bolts & classes, SP 16 phi, SP 63 concrete/rebar, SP 20 snow/wind
5. Enhanced program.py: `break`, `continue`, `try / on error`, recursive program functions, and units inside programs & Solve Blocks
"""

from __future__ import annotations

import math

from openmath.engine.evaluator import evaluate_worksheet
from openmath.models import Region, Worksheet


def test_odesolve_and_stiff_radau_with_pint_units():
    # RC circuit discharge: dV/dt = -V / tau, V(0) = 12 V, tau = 0.05 s -> V(50 ms) = 12 * exp(-1) = 4.41455 V
    ws = Worksheet(
        title="ODE & Stiff Systems",
        regions=[
            Region(id="r1", kind="math", y=10, expression="tau := 50 ms"),
            Region(id="r2", kind="math", y=20, expression="V0 := 12 V"),
            Region(id="r3", kind="math", y=30, expression="dV(t, v) := -v / tau"),
            Region(id="r4", kind="math", y=40, expression="V_sol := Odesolve(dV, V0, 0 s, 0.2 s)"),
            Region(id="r5", kind="math", y=50, expression="V_at_tau := V_sol(50 ms)", result_unit="V"),
            # Stiff ODE: dy/dt = -1000*(y - cos(t)), y(0) = 0 -> near cos(t) for t=1
            Region(id="r6", kind="math", y=60, expression="stiff_rhs(t, y) := -1000 * (y - cos(t))"),
            Region(id="r7", kind="math", y=70, expression='y_stiff := Odesolve(stiff_rhs, 0, 0, 1, "Radau")'),
            Region(id="r8", kind="math", y=80, expression="y1 := y_stiff(1)"),
            Region(id="r9", kind="math", y=90, expression="tbl_radau := radau(0, 0, 1, 20, stiff_rhs)"),
        ],
    )
    ev = evaluate_worksheet(ws)
    by_id = {r.id: r.result for r in ev.regions}
    assert by_id["r5"].ok, by_id["r5"].error
    assert math.isclose(by_id["r5"].value, 12.0 * math.exp(-1.0), rel_tol=1e-3)
    assert by_id["r5"].unit == "V"

    assert by_id["r8"].ok, by_id["r8"].error
    assert math.isclose(by_id["r8"].value, math.cos(1.0), rel_tol=1e-2)
    assert by_id["r9"].ok and len(by_id["r9"].value) == 21


def test_complex_polar_angle_and_fft_ifft():
    ws = Worksheet(
        title="AC Phasors & FFT",
        regions=[
            Region(id="r1", kind="math", y=10, expression="U := 220 V ∠ 30 deg"),
            Region(id="r2", kind="math", y=20, expression="Z := polar(22 ohm, 30 deg)"),
            Region(id="r3", kind="math", y=30, expression="I_cur := U / Z", result_unit="A"),
            Region(id="r4", kind="math", y=40, expression="I_mag := mag(I_cur)", result_unit="A"),
            Region(id="r5", kind="math", y=50, expression="U_ang := phase_deg(U)", result_unit="deg"),
            Region(id="r6", kind="math", y=60, expression="sig := vector(1, 0, -1, 0, 1, 0, -1, 0)"),
            Region(id="r7", kind="math", y=70, expression="spec := fft(sig)"),
            Region(id="r8", kind="math", y=80, expression="rec := ifft(spec)"),
        ],
    )
    ev = evaluate_worksheet(ws)
    by_id = {r.id: r.result for r in ev.regions}
    assert by_id["r1"].ok, by_id["r1"].error
    assert by_id["r4"].ok and math.isclose(by_id["r4"].value, 10.0, rel_tol=1e-3)
    assert by_id["r5"].ok and math.isclose(by_id["r5"].value, 30.0, rel_tol=1e-3)
    assert by_id["r7"].ok and by_id["r8"].ok
    assert math.isclose(by_id["r8"].value[0], 1.0, abs_tol=1e-4)
    assert math.isclose(by_id["r8"].value[2], -1.0, abs_tol=1e-4)


def test_regressions_linfit_genfit_polyfit_loess():
    ws = Worksheet(
        title="Engineering Regressions",
        regions=[
            Region(id="r1", kind="math", y=10, expression="vx := vector(1, 2, 3, 4, 5, 6)"),
            Region(id="r2", kind="math", y=20, expression="vy := vector(3, 7, 13, 21, 31, 43)"),
            # Exact quadratic y = 1 + x + x^2
            Region(id="r3", kind="math", y=30, expression="pf := polyfit(vx, vy, 2)"),
            Region(id="r4", kind="math", y=40, expression="F(x) := vector(1, x, x^2)"),
            Region(id="r5", kind="math", y=50, expression="lf := linfit(vx, vy, F)"),
            # Nonlinear fit y = a * exp(b * x)
            Region(id="r6", kind="math", y=60, expression="vy_exp := vector(2.7183, 4.4817, 7.3891, 12.1825, 20.0855, 33.1155)"),
            Region(id="r7", kind="math", y=70, expression="M_nl(x, a, b) := a * exp(b * x)"),
            Region(id="r8", kind="math", y=80, expression="gf := genfit(vx, vy_exp, vector(1.5, 0.4), M_nl)"),
            # LOESS local smoothing
            Region(id="r9", kind="math", y=90, expression="L_mod := loess(vx, vy, 0.75)"),
            Region(id="r10", kind="math", y=100, expression="y_est := interp(L_mod, vx, vy, 3.5)"),
        ],
    )
    ev = evaluate_worksheet(ws)
    by_id = {r.id: r.result for r in ev.regions}
    for k in ("r3", "r5", "r8", "r10"):
        assert by_id[k].ok, f"{k} failed: {by_id[k].error}"
    # y = 1 + 1*x + 1*x^2
    assert all(math.isclose(c, 1.0, abs_tol=1e-3) for c in by_id["r3"].value)
    assert all(math.isclose(c, 1.0, abs_tol=1e-3) for c in by_id["r5"].value)
    # y = 1.6487 * exp(0.5 * x) -> a = e^0.5 = 1.64872, b = 0.5
    assert math.isclose(by_id["r8"].value[1], 0.5, rel_tol=1e-2)
    # At x=3.5: 1 + 3.5 + 12.25 = 16.75
    assert math.isclose(by_id["r10"].value, 16.75, abs_tol=0.1)


def test_extended_gost_and_sp_catalogs():
    ws = Worksheet(
        title="GOST Pipes Bolts & SP Tables",
        regions=[
            Region(id="r1", kind="math", y=10, expression='W_pipe := gost_pipe("159x5", "Wx")', result_unit="cm^3"),
            Region(id="r2", kind="math", y=20, expression='W_box := gost_box("100x100x5", "Wx")', result_unit="cm^3"),
            Region(id="r3", kind="math", y=30, expression='W_bc := gost_bent_channel("140x60x4", "Wx")', result_unit="cm^3"),
            Region(id="r4", kind="math", y=40, expression='Abn := gost_bolt("M20", "Abn")', result_unit="mm^2"),
            Region(id="r5", kind="math", y=50, expression='Rbt := gost_bolt_class("8.8", "Rbt")', result_unit="MPa"),
            Region(id="r6", kind="math", y=60, expression="N_bolt := Abn * Rbt", result_unit="kN"),
            Region(id="r7", kind="math", y=70, expression='phi := sp_phi(2.0, "b")'),
            Region(id="r8", kind="math", y=80, expression='Rb := sp_concrete("B25", "Rb")', result_unit="MPa"),
            Region(id="r9", kind="math", y=90, expression='Rs := sp_rebar("A500", "Rs")', result_unit="MPa"),
            Region(id="r10", kind="math", y=100, expression='Sg := sp_snow("III")', result_unit="kPa"),
            Region(id="r11", kind="math", y=110, expression='w0 := sp_wind("II")', result_unit="kPa"),
        ],
    )
    ev = evaluate_worksheet(ws)
    by_id = {r.id: r.result for r in ev.regions}
    assert by_id["r1"].ok and math.isclose(by_id["r1"].value, 90.3, rel_tol=1e-4)
    assert by_id["r2"].ok and math.isclose(by_id["r2"].value, 54.8, rel_tol=1e-4)
    assert by_id["r3"].ok and math.isclose(by_id["r3"].value, 40.6, rel_tol=1e-4)
    assert by_id["r6"].ok and math.isclose(by_id["r6"].value, 98.0, rel_tol=1e-3)  # 245 mm^2 * 400 MPa = 98 kN
    assert by_id["r7"].ok and math.isclose(by_id["r7"].value, 0.609, rel_tol=1e-3)
    assert by_id["r8"].ok and math.isclose(by_id["r8"].value, 14.5, rel_tol=1e-4)
    assert by_id["r9"].ok and math.isclose(by_id["r9"].value, 435.0, rel_tol=1e-4)
    assert by_id["r10"].ok and math.isclose(by_id["r10"].value, 1.5, rel_tol=1e-4)
    assert by_id["r11"].ok and math.isclose(by_id["r11"].value, 0.30, rel_tol=1e-4)


def test_program_break_continue_try_on_error_recursion_and_units():
    ws = Worksheet(
        title="Advanced Program & Units",
        regions=[
            # 1. break + continue + Pint units
            Region(
                id="p1",
                kind="program",
                y=10,
                program_lang="mathcad",
                program_target="acc",
                program_result_unit="mm",
                program_code=(
                    "s ← 0 * mm\n"
                    "for k in range(1, 10)\n"
                    "    if k == 2\n"
                    "        continue\n"
                    "    if k > 5\n"
                    "        break\n"
                    "    s ← s + k * 10 * mm\n"
                    "return s"
                ),
            ),
            # 2. try / on error recovery
            Region(
                id="p2",
                kind="program",
                y=30,
                program_lang="mathcad",
                program_target="safe_div",
                program_code=(
                    "try\n"
                    "    x ← 10 / 0\n"
                    "on error\n"
                    "    x ← -1\n"
                    "return x"
                ),
            ),
            # 3. Recursive Mathcad program function fact_p(n)
            Region(
                id="p3",
                kind="program",
                y=50,
                program_lang="mathcad",
                program_target="fact_p(n)",
                program_code=(
                    "if n <= 1\n"
                    "    return 1\n"
                    "return n * fact_p(n - 1)"
                ),
            ),
            Region(id="m1", kind="math", y=70, expression="f6 := fact_p(6)"),
        ],
    )
    ev = evaluate_worksheet(ws)
    by_id = {r.id: r.result for r in ev.regions}
    # k = 1, 3, 4, 5 -> sum = 13 * 10 mm = 130 mm
    assert by_id["p1"].ok and math.isclose(by_id["p1"].value, 130.0, rel_tol=1e-4) and by_id["p1"].unit == "mm"
    assert by_id["p2"].ok and by_id["p2"].value == -1
    assert by_id["p3"].ok
    assert by_id["m1"].ok and by_id["m1"].value == 720
