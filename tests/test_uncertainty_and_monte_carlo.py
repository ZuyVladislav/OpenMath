"""Tests for Monte Carlo uncertainty propagation, reliability, and Tornado sensitivity."""

from __future__ import annotations

import math

from openmath.engine.evaluator import evaluate_worksheet
from openmath.engine.uncertainty import (
    ci_mean,
    mc_prob_fail,
    mc_reliability,
    mc_stats,
    monte_carlo,
    sensitivity_tornado,
)
from openmath.models import Region, Worksheet
from openmath.units import get_ureg


def test_monte_carlo_pint_units_stats_reliability_and_ci():
    """Beam stress sigma = M / W with uncertain M ~ N(100, 10) kN*m and W ~ N(500, 25) cm^3."""
    ureg = get_ureg()

    def stress_fn(M, W):
        return (M / W).to("MPa")

    samples = monte_carlo(
        stress_fn,
        means=[ureg.Quantity(100.0, "kN * m"), ureg.Quantity(500.0, "cm**3")],
        stds=[ureg.Quantity(10.0, "kN * m"), ureg.Quantity(25.0, "cm**3")],
        n=4000,
        seed=42,
    )
    assert str(samples.units) == "megapascal"
    assert samples.magnitude.shape == (4000,)

    # Nominal stress = 100e3 / 500e-6 = 200 MPa; combined rel std ~ sqrt(0.1^2 + 0.05^2) = 11.18% -> ~22.4 MPa
    st = mc_stats(samples)
    mean_v, std_v, p05, p50, p95, vmin, vmax = st.to("MPa").magnitude
    assert math.isclose(float(mean_v), 200.5, abs_tol=3.0)
    assert 19.0 < float(std_v) < 26.0
    assert vmin < p05 < p50 < p95 < vmax

    # Probability of exceeding 245 MPa (yield strength of S255 steel) — small but positive (~2-4%)
    pf = mc_prob_fail(samples, ureg.Quantity(245.0, "MPa"))
    rel = mc_reliability(samples, ureg.Quantity(245.0, "MPa"))
    assert 0.01 < pf < 0.08
    assert math.isclose(pf + rel, 1.0, abs_tol=1e-12)
    # Unit conversion inside mc_prob_fail (Pa vs MPa)
    assert math.isclose(mc_prob_fail(samples, ureg.Quantity(245e6, "Pa")), pf, abs_tol=1e-12)

    # 95% confidence interval for the mean contains the sample mean and is narrow (~ +/- 0.7 MPa)
    lo, hi = ci_mean(samples, alpha=0.05).to("MPa").magnitude
    assert lo < mean_v < hi
    assert (hi - lo) < 2.0


def test_sensitivity_tornado_ranking_and_sum_of_impacts():
    """Deflection w = 5 * q * L^4 / (384 * E * I): L^4 must dominate Tornado sensitivity (~4x q/E/I)."""
    ureg = get_ureg()

    def defl(q, L, E, I):
        return (5.0 * q * (L ** 4) / (384.0 * E * I)).to("mm")

    tbl = sensitivity_tornado(
        defl,
        names=["q", "L", "E", "I"],
        nominal=[
            ureg.Quantity(15.0, "kN / m"),
            ureg.Quantity(6.0, "m"),
            ureg.Quantity(210.0, "GPa"),
            ureg.Quantity(4000.0, "cm**4"),
        ],
        delta_pct=10.0,
    )
    assert len(tbl) == 4
    # Length L has 4th power -> must rank #1 with >50% of total swing
    assert tbl[0][0] == "L"
    assert tbl[0][4] > 50.0
    # Monotonically sorted descending by swing
    swings = [row[3] for row in tbl]
    assert swings == sorted(swings, reverse=True)
    # Total impact percentages sum to 100%
    assert math.isclose(sum(row[4] for row in tbl), 100.0, abs_tol=0.1)


def test_worksheet_monte_carlo_program_fallback_and_tornado():
    ws = Worksheet(
        regions=[
            Region(id="r1", kind="math", y=10, expression="f_load(P, A) := P / A", operator="define"),
            Region(
                id="r2",
                kind="math",
                y=20,
                expression="S := monte_carlo(f_load, [100 kN, 5 cm^2], [5 kN, 0.2 cm^2], 1000, 7)",
                operator="define",
            ),
            Region(id="r3", kind="math", y=30, expression="st := mc_stats(S)", operator="define"),
            Region(id="r4", kind="math", y=40, expression="s_mean := st[0]", operator="define_eval", result_unit="MPa"),
            Region(id="r5", kind="math", y=50, expression="R_rel := mc_reliability(S, 240 MPa)", operator="define_eval"),
            Region(
                id="r6",
                kind="math",
                y=60,
                expression='torn := sensitivity_tornado(f_load, ["P", "A"], [100 kN, 5 cm^2], 10)',
                operator="define",
            ),
            Region(id="r7", kind="math", y=70, expression="ci := ci_mean(S, 0.05)", operator="define"),
        ]
    )
    ev = evaluate_worksheet(ws)
    by_id = {r.id: r for r in ev.regions}
    assert by_id["r4"].result and by_id["r4"].result.ok
    assert math.isclose(float(by_id["r4"].result.value), 200.0, abs_tol=4.0)
    assert by_id["r5"].result and by_id["r5"].result.ok
    assert float(by_id["r5"].result.value) > 0.95
    assert by_id["r6"].result and by_id["r6"].result.ok
    # Must serialize cleanly to JSON for FastAPI/UI
    assert len(ev.model_dump_json()) > 500
