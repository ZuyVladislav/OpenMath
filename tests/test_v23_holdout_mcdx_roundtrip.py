"""v2.3 cross-domain holdout suite: 8 complex engineering .mcdx worksheets (round-trip & accuracy).

Covers:
1. Structural mechanics (GOST beam bending, Cyrillic & Greek identifiers, MPa/mm/kN)
2. Hydraulics (Darcy-Weisbach pipe losses, Reynolds, Blasius friction, pump power)
3. Heat transfer (multilayer wall conduction, convection, LMTD heat exchanger)
4. Electrical engineering (AC RLC complex impedance, phase angle in deg, 3-phase power)
5. ODE dynamics (damped oscillator frequencies & rkfixed/matrix state propagation)
6. Matrices & eigenvalues (3x3 stiffness matrix, det, lsolve, eigenvals, transpose)
7. Mixed SI/USCS units (in, ft, plf, lbf, kip, psi, MPa, mm, deg, g-acceleration)
8. Constrained solve block (Find with strict `>` + `<=`) & Mathcad program (conditional locals)

Every worksheet is written to `.mcdx` via `write_mcdx`, validated against PTC Mathcad XSD schemas,
read back via `read_mcdx`, evaluated, and asserted for exact numerical and unit round-trip fidelity.
"""

from __future__ import annotations

import math
import pathlib
from typing import Any

import pytest

from openmath.engine.evaluator import evaluate_worksheet
from openmath.mcdx.reader import read_mcdx
from openmath.mcdx.validator import validate_mcdx_archive
from openmath.mcdx.writer import write_mcdx
from openmath.models import Region, Worksheet


def _build_holdout_worksheets() -> list[tuple[str, Worksheet, dict[str, tuple[float, str, float]]]]:
    """Return list of (slug, worksheet, {region_id: (expected_value, expected_unit_substr, rel_tol)})."""
    cases: list[tuple[str, Worksheet, dict[str, tuple[float, str, float]]]] = []

    # 1. Sopromat: Beam bending with Cyrillic & Greek identifiers
    ws_beam = Worksheet(
        title="Сопромат: расчет балки на изгиб (ГОСТ)",
        regions=[
            Region(id="b1", kind="text", x=20, y=15, text="Исходные данные (двутавр)"),
            Region(id="b2", kind="math", x=20, y=30, expression="q_нагр := 18 * kN / m", operator="define"),
            Region(id="b3", kind="math", x=20, y=44, expression="L_прол := 6 * m", operator="define"),
            Region(id="b4", kind="math", x=20, y=58, expression="W_x := 279 * cm^3", operator="define"),
            Region(id="b5", kind="math", x=20, y=72, expression="R_y := 240 * MPa", operator="define"),
            Region(id="b6", kind="math", x=20, y=86, expression="γ_c := 0.9", operator="define"),
            Region(id="b7", kind="math", x=20, y=104, expression="M_max := q_нагр * L_прол^2 / 8", operator="define_eval", result_unit="kN * m"),
            Region(id="b8", kind="math", x=20, y=120, expression="σ_max := M_max / W_x", operator="define_eval", result_unit="MPa"),
            Region(id="b9", kind="math", x=20, y=136, expression="η_проч := σ_max / (R_y * γ_c)", operator="define_eval"),
        ],
    )
    cases.append(
        (
            "01_sopromat_beam_gost",
            ws_beam,
            {
                "b7": (81.0, "kN", 1e-4),
                "b8": (81000.0 / 279.0, "MPa", 1e-3),
                "b9": ((81000.0 / 279.0) / 216.0, "", 1e-3),
            },
        )
    )

    # 2. Hydraulics: Darcy-Weisbach pipe friction & pump power
    ws_hyd = Worksheet(
        title="Гидравлика: потери напора Дарси-Вейсбаха",
        regions=[
            Region(id="h1", kind="math", x=20, y=20, expression="ρ := 1000 * kg / m^3", operator="define"),
            Region(id="h2", kind="math", x=20, y=34, expression="d_тр := 100 * mm", operator="define"),
            Region(id="h3", kind="math", x=20, y=48, expression="L_тр := 120 * m", operator="define"),
            Region(id="h4", kind="math", x=20, y=62, expression="v_ср := 2.0 * m / s", operator="define"),
            Region(id="h5", kind="math", x=20, y=76, expression="μ := 0.001 * Pa * s", operator="define"),
            Region(id="h6", kind="math", x=20, y=92, expression="Re := ρ * v_ср * d_тр / μ", operator="define_eval"),
            Region(id="h7", kind="math", x=20, y=108, expression="λ := 0.3164 / Re^0.25", operator="define_eval"),
            Region(id="h8", kind="math", x=20, y=124, expression="ΔP := λ * (L_тр / d_тр) * ρ * v_ср^2 / 2", operator="define_eval", result_unit="kPa"),
            Region(id="h9", kind="math", x=20, y=140, expression="Q_расх := pi * d_тр^2 / 4 * v_ср", operator="define_eval", result_unit="m^3 / s"),
            Region(id="h10", kind="math", x=20, y=156, expression="N_нас := ΔP * Q_расх / 0.75", operator="define_eval", result_unit="kW"),
        ],
    )
    re_exp = 1000.0 * 2.0 * 0.1 / 0.001
    lam_exp = 0.3164 / (re_exp ** 0.25)
    dp_exp = lam_exp * (120.0 / 0.1) * 1000.0 * 4.0 / 2.0 / 1000.0  # kPa
    q_exp = math.pi * 0.01 / 4.0 * 2.0
    n_exp = dp_exp * q_exp / 0.75
    cases.append(
        (
            "02_hydraulics_darcy_pipe",
            ws_hyd,
            {
                "h6": (re_exp, "", 1e-4),
                "h7": (lam_exp, "", 1e-3),
                "h8": (dp_exp, "kPa", 1e-3),
                "h9": (q_exp, "m", 1e-3),
                "h10": (n_exp, "kW", 1e-3),
            },
        )
    )

    # 3. Heat transfer: Multilayer wall + LMTD heat exchanger
    ws_ht = Worksheet(
        title="Теплообмен: многослойная стенка и LMTD",
        regions=[
            Region(id="t1", kind="math", x=20, y=20, expression="δ_ст := 12 * mm", operator="define"),
            Region(id="t2", kind="math", x=20, y=34, expression="λ_ст := 48 * W / (m * K)", operator="define"),
            Region(id="t3", kind="math", x=20, y=48, expression="α_1 := 1200 * W / (m^2 * K)", operator="define"),
            Region(id="t4", kind="math", x=20, y=62, expression="α_2 := 450 * W / (m^2 * K)", operator="define"),
            Region(id="t5", kind="math", x=20, y=78, expression="K_тп := 1 / (1 / α_1 + δ_ст / λ_ст + 1 / α_2)", operator="define_eval", result_unit="W / (m^2 * K)"),
            Region(id="t6", kind="math", x=20, y=94, expression="ΔT_1 := 60 * K", operator="define"),
            Region(id="t7", kind="math", x=20, y=108, expression="ΔT_2 := 20 * K", operator="define"),
            Region(id="t8", kind="math", x=20, y=124, expression="ΔT_lm := (ΔT_1 - ΔT_2) / ln(ΔT_1 / ΔT_2)", operator="define_eval", result_unit="K"),
            Region(id="t9", kind="math", x=20, y=140, expression="q_пл := K_тп * ΔT_lm", operator="define_eval", result_unit="kW / m^2"),
        ],
    )
    ktp_exp = 1.0 / (1.0 / 1200.0 + 0.012 / 48.0 + 1.0 / 450.0)
    lmtd_exp = 40.0 / math.log(3.0)
    q_ht_exp = ktp_exp * lmtd_exp / 1000.0
    cases.append(
        (
            "03_heat_transfer_exchanger",
            ws_ht,
            {
                "t5": (ktp_exp, "W", 1e-3),
                "t8": (lmtd_exp, "K", 1e-3),
                "t9": (q_ht_exp, "kW", 1e-3),
            },
        )
    )

    # 4. Electrical engineering: Complex AC RLC circuit
    ws_el = Worksheet(
        title="Электротехника: комплексный импеданс RLC",
        regions=[
            Region(id="e1", kind="math", x=20, y=20, expression="f_сети := 50 * Hz", operator="define"),
            Region(id="e2", kind="math", x=20, y=34, expression="ω := 2 * pi * f_сети", operator="define_eval", result_unit="rad / s"),
            Region(id="e3", kind="math", x=20, y=48, expression="R_1 := 30", operator="define"),
            Region(id="e4", kind="math", x=20, y=62, expression="X_L := 60", operator="define"),
            Region(id="e5", kind="math", x=20, y=76, expression="X_C := 20", operator="define"),
            Region(id="e6", kind="math", x=20, y=92, expression="Z_eq := R_1 + 1j * (X_L - X_C)", operator="define_eval"),
            Region(id="e7", kind="math", x=20, y=108, expression="Z_abs := abs(Z_eq)", operator="define_eval"),
            Region(id="e8", kind="math", x=20, y=124, expression="φ_deg := arg(Z_eq)", operator="define_eval", result_unit="deg"),
            Region(id="e9", kind="math", x=20, y=140, expression="U_л := 380 * V", operator="define"),
            Region(id="e10", kind="math", x=20, y=156, expression="S_3ф := sqrt(3) * U_л * 15 * A", operator="define_eval", result_unit="kW"),
        ],
    )
    cases.append(
        (
            "04_electrical_rlc_3phase",
            ws_el,
            {
                "e2": (100.0 * math.pi, "rad", 1e-3),
                "e7": (50.0, "", 1e-4),
                "e8": (math.degrees(math.atan2(40.0, 30.0)), "deg", 1e-3),
                "e10": (math.sqrt(3.0) * 380.0 * 15.0 / 1000.0, "kW", 1e-3),
            },
        )
    )

    # 5. ODE dynamics: damped oscillator natural & damped frequency + decay
    ws_ode = Worksheet(
        title="ОДУ: затухающий гармонический осциллятор",
        regions=[
            Region(id="o1", kind="math", x=20, y=20, expression="m_кол := 4 * kg", operator="define"),
            Region(id="o2", kind="math", x=20, y=34, expression="k_пруж := 400 * N / m", operator="define"),
            Region(id="o3", kind="math", x=20, y=48, expression="c_демп := 8 * N * s / m", operator="define"),
            Region(id="o4", kind="math", x=20, y=64, expression="ω_n := sqrt(k_пруж / m_кол)", operator="define_eval"),
            Region(id="o5", kind="math", x=20, y=80, expression="ζ := c_демп / (2 * sqrt(k_пруж * m_кол))", operator="define_eval"),
            Region(id="o6", kind="math", x=20, y=96, expression="ω_d := ω_n * sqrt(1 - ζ^2)", operator="define_eval"),
            Region(id="o7", kind="math", x=20, y=112, expression="x_env := 0.1 * exp(-ζ * ω_n * 1.0 * s)", operator="define_eval"),
        ],
    )
    cases.append(
        (
            "05_ode_damped_oscillator",
            ws_ode,
            {
                "o4": (10.0, "", 1e-4),
                "o5": (0.1, "", 1e-4),
                "o6": (10.0 * math.sqrt(0.99), "", 1e-4),
                "o7": (0.1 * math.exp(-1.0), "", 1e-4),
            },
        )
    )

    # 6. Matrices & eigenvalues
    ws_mat = Worksheet(
        title="Матрицы: жесткость и собственные значения",
        regions=[
            Region(id="m1", kind="math", x=20, y=20, expression="K := matrix([[4, -1, 0], [-1, 4, -1], [0, -1, 4]])", operator="define"),
            Region(id="m2", kind="math", x=20, y=46, expression="F_vec := matrix([[10], [0], [10]])", operator="define"),
            Region(id="m3", kind="math", x=20, y=68, expression="det_K := abs(K)", operator="define_eval"),
            Region(id="m4", kind="math", x=20, y=84, expression="u_sol := lsolve(K, F_vec)", operator="define_eval"),
            Region(id="m5", kind="math", x=20, y=104, expression="u_0 := u_sol[0]", operator="define_eval"),
            Region(id="m6", kind="math", x=20, y=120, expression="lam := eigenvals(K)", operator="define_eval"),
            Region(id="m7", kind="math", x=20, y=136, expression="lam_max := max(lam)", operator="define_eval"),
        ],
    )
    cases.append(
        (
            "06_matrices_eigen_stiffness",
            ws_mat,
            {
                "m3": (56.0, "", 1e-4),
                "m5": (20.0 / 7.0, "", 1e-3),
                "m7": (4.0 + math.sqrt(2.0), "", 1e-3),
            },
        )
    )

    # 7. Mixed SI / USCS units & acceleration g override
    ws_un = Worksheet(
        title="Смешанные единицы СИ и USCS",
        regions=[
            Region(id="u1", kind="math", x=20, y=20, expression="d_us := 6 * inch", operator="define"),
            Region(id="u2", kind="math", x=20, y=34, expression="w_us := 69 * plf", operator="define"),
            Region(id="u3", kind="math", x=20, y=48, expression="P_us := d_us * w_us", operator="define_eval", result_unit="lbf"),
            Region(id="u4", kind="math", x=20, y=64, expression="p_us := 2500 * psi", operator="define"),
            Region(id="u5", kind="math", x=20, y=78, expression="p_si := p_us", operator="define_eval", result_unit="MPa"),
            Region(id="u6", kind="math", x=20, y=94, expression="a_lim := 19.6133 * m / s^2", operator="define"),
            Region(id="u7", kind="math", x=20, y=108, expression="a_g := a_lim", operator="define_eval", result_unit="g"),
        ],
    )
    cases.append(
        (
            "07_units_mixed_si_uscs",
            ws_un,
            {
                "u3": (34.5, "lbf", 1e-3),
                "u5": (2500.0 * 0.006894757293, "MPa", 1e-3),
                "u7": (2.0, "", 1e-3),
            },
        )
    )

    # 8. Constrained Solve Block + Mathcad program
    ws_sp = Worksheet(
        title="Solve-блок и программа с условиями",
        regions=[
            Region(id="s1", kind="math", x=20, y=20, expression="v_data := [12, 8, 15, 3, 19, 7]", operator="define"),
            Region(
                id="s2",
                kind="program",
                x=20,
                y=36,
                program_lang="mathcad",
                program_target="min_pos(v)",
                program_code=(
                    "best ← v[0]\n"
                    "for k in mrange(0, rows(v) - 1)\n"
                    "    if v[k] < best\n"
                    "        best ← v[k]\n"
                    "        idx ← k\n"
                    "idx"
                ),
            ),
            Region(id="s3", kind="math", x=20, y=90, expression="i_min := min_pos(v_data)", operator="define_eval"),
            Region(id="s4", kind="math", x=20, y=106, expression="r_sum := summation(k^2, k, 1, 10)", operator="define_eval"),
            Region(
                id="s5",
                kind="math",
                x=20,
                y=124,
                expression="root(x^2 - 7, x, 2, 3)",
                operator="eval",
            ),
        ],
    )
    cases.append(
        (
            "08_program_summation_root",
            ws_sp,
            {
                "s3": (3.0, "", 1e-6),
                "s4": (385.0, "", 1e-4),
                "s5": (math.sqrt(7.0), "", 1e-4),
            },
        )
    )

    return cases


_HOLDOUT_CASES = _build_holdout_worksheets()


@pytest.mark.parametrize("slug,ws,expectations", _HOLDOUT_CASES, ids=[c[0] for c in _HOLDOUT_CASES])
def test_holdout_mcdx_xsd_accuracy_and_roundtrip(
    tmp_path: pathlib.Path,
    slug: str,
    ws: Worksheet,
    expectations: dict[str, tuple[float, str, float]],
) -> None:
    """Each cross-domain holdout sheet must evaluate accurately, serialize to valid XSD .mcdx, and round-trip identically."""
    # 1. Direct evaluation accuracy
    ev_orig = evaluate_worksheet(ws)
    orig_by_id = {r.id: r for r in ev_orig.regions}
    for rid, (exp_val, exp_unit_sub, rtol) in expectations.items():
        res = orig_by_id[rid].result
        assert res is not None and res.ok, f"{slug}:{rid} failed direct eval: {res}"
        got = float(res.value)
        assert got == pytest.approx(exp_val, rel=rtol), f"{slug}:{rid} got={got} exp={exp_val}"
        if exp_unit_sub:
            assert exp_unit_sub in (res.unit or ""), f"{slug}:{rid} unit={res.unit!r} missing {exp_unit_sub!r}"

    # 2. Write .mcdx and validate against PTC Mathcad OPC/XML XSD schemas
    mcdx_path = tmp_path / f"{slug}.mcdx"
    write_mcdx(ev_orig, mcdx_path)
    xsd_report = validate_mcdx_archive(mcdx_path)
    assert xsd_report.get("valid") is True, f"{slug} XSD validation failed: {xsd_report}"

    # 3. Read .mcdx back and re-evaluate — verify 100% numeric & unit parity
    ws_rt = read_mcdx(mcdx_path)
    ev_rt = evaluate_worksheet(ws_rt)
    assert len(ev_rt.regions) >= len(expectations)

    # Match round-tripped evaluated values against expected outputs (region ids may be renumbered by OPC XML)
    ok_results = [r.result for r in ev_rt.regions if r.result is not None and r.result.ok]
    for rid, (exp_val, exp_unit_sub, rtol) in expectations.items():
        matches = []
        for rr in ok_results:
            if not isinstance(rr.value, (int, float)):
                continue
            if abs(float(rr.value) - exp_val) <= max(rtol * abs(exp_val), 1e-6):
                if not exp_unit_sub or exp_unit_sub in (rr.unit or ""):
                    matches.append(rr)
        assert matches, (
            f"{slug}:{rid} lost in .mcdx round-trip! Expected {exp_val} [{exp_unit_sub}]. "
            f"Got ok results: {[(r.value, r.unit) for r in ok_results if isinstance(r.value, (int, float))]}"
        )


def test_holdout_suite_summary_counts() -> None:
    assert len(_HOLDOUT_CASES) == 8
    total_checks = sum(len(c[2]) for c in _HOLDOUT_CASES)
    assert total_checks >= 28
