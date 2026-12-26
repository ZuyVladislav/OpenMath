"""Tests for W21 engineering economics (TEO) and GOST 27.002 system reliability."""

from __future__ import annotations

import math

import numpy as np

from openmath.engine.engineering_econ import (
    annuity_payment,
    irr_cashflow,
    lcoe_energy,
    npv_cashflow,
    payback_period,
    reliability_k_of_n,
    reliability_parallel,
    reliability_series,
    weibull_fit,
    weibull_mttf,
    weibull_reliability,
)
from openmath.engine.evaluator import evaluate_worksheet
from openmath.models import Region, Worksheet
from openmath.units import get_ureg


def test_teo_npv_irr_payback_annuity_and_lcoe_with_pint():
    ureg = get_ureg()

    # Cashflows in kRUB: CAPEX -1000 kRUB, then +400 kRUB/yr for 4 years
    cfs = ureg.Quantity(np.array([-1000.0, 400.0, 400.0, 400.0, 400.0]), "kRUB")
    npv_10 = npv_cashflow(0.10, cfs)
    expected_npv = -1000.0 + sum(400.0 / (1.10 ** t) for t in range(1, 5))
    assert math.isclose(npv_10.to("kRUB").magnitude, expected_npv, rel_tol=1e-9)

    # IRR exact round-trip: NPV(IRR) == 0
    r_irr = irr_cashflow(cfs)
    assert 0.21 < r_irr < 0.23
    assert abs(npv_cashflow(r_irr, cfs).to("kRUB").magnitude) < 1e-6

    # Simple payback = 1000 / 400 = 2.5 years; discounted payback at 10% > 2.5
    pb_simple = payback_period(cfs, rate=0.0)
    pb_disc = payback_period(cfs, rate=0.10)
    assert math.isclose(pb_simple, 2.5, rel_tol=1e-9)
    assert pb_disc > pb_simple

    # Annuity payment: P = 1000 kRUB, r = 12%, n = 5 -> preserves kRUB
    pmt = annuity_payment(ureg.Quantity(1000.0, "kRUB"), 0.12, 5)
    crf_ref = (0.12 * (1.12 ** 5)) / ((1.12 ** 5) - 1.0)
    assert math.isclose(pmt.to("kRUB").magnitude, 1000.0 * crf_ref, rel_tol=1e-9)

    # LCOE: CAPEX = 50_000 kRUB, OPEX = 3_000 kRUB/yr, E = 2_000_000 kWh/yr, r = 10%, life = 20 yr
    lcoe = lcoe_energy(
        ureg.Quantity(50_000.0, "kRUB"),
        ureg.Quantity(3_000.0, "kRUB"),
        ureg.Quantity(2_000_000.0, "kWh"),
        0.10,
        20,
    )
    crf_20 = (0.10 * (1.10 ** 20)) / ((1.10 ** 20) - 1.0)
    expected_lcoe_rub_kwh = ((50_000.0 * crf_20 + 3_000.0) * 1000.0) / 2_000_000.0
    assert math.isclose(lcoe.to("RUB / kWh").magnitude, expected_lcoe_rub_kwh, rel_tol=1e-6)


def test_gost27002_series_parallel_k_of_n_reliability():
    # Series: 0.9 * 0.95 * 0.98 = 0.8379
    assert math.isclose(reliability_series([0.9, 0.95, 0.98]), 0.9 * 0.95 * 0.98, rel_tol=1e-12)
    # Parallel: 1 - (1 - 0.9) * (1 - 0.8) = 0.98
    assert math.isclose(reliability_parallel([0.9, 0.8]), 0.98, rel_tol=1e-12)
    # 2-of-3 TMR voting with R = 0.9: 3*(0.9^2)*(0.1) + 0.9^3 = 0.243 + 0.729 = 0.972
    assert math.isclose(reliability_k_of_n(2, 3, 0.9), 0.972, rel_tol=1e-12)
    # Edge cases: n-of-n == series, 1-of-n == parallel
    assert math.isclose(reliability_k_of_n(3, 3, 0.85), 0.85 ** 3, rel_tol=1e-12)
    assert math.isclose(reliability_k_of_n(1, 3, 0.85), 1.0 - (0.15 ** 3), rel_tol=1e-12)


def test_weibull_reliability_mttf_and_benard_fit():
    ureg = get_ureg()

    # Exact Pint time-unit conversion: t = 1 yr (~8765.8 h), eta = 20000 hour, beta = 2.0
    t_q = ureg.Quantity(10000.0, "hour")
    eta_q = ureg.Quantity(20000.0, "hour")
    r_val = weibull_reliability(t_q, 2.0, eta_q)
    assert math.isclose(r_val, math.exp(-0.25), rel_tol=1e-12)

    # MTTF for beta = 1 (exponential) equals eta; for beta = 2 equals eta * sqrt(pi) / 2
    mttf1 = weibull_mttf(1.0, eta_q)
    assert math.isclose(mttf1.to("hour").magnitude, 20000.0, rel_tol=1e-12)
    mttf2 = weibull_mttf(2.0, eta_q)
    assert math.isclose(mttf2.to("hour").magnitude, 20000.0 * math.sqrt(math.pi) / 2.0, rel_tol=1e-9)

    # Exact noiseless synthetic quantile sample from Weibull(beta=2.5, eta=1500) -> Benard fit recovers closely
    n_pts = 20
    ranks = (np.arange(1, n_pts + 1, dtype=float) - 0.3) / (n_pts + 0.4)
    beta_true, eta_true = 2.5, 1500.0
    times = eta_true * ((-np.log(1.0 - ranks)) ** (1.0 / beta_true))
    beta_hat, eta_hat, r2 = weibull_fit(times)
    assert math.isclose(beta_hat, beta_true, rel_tol=1e-9)
    assert math.isclose(eta_hat, eta_true, rel_tol=1e-9)
    assert math.isclose(r2, 1.0, abs_tol=1e-12)


def test_worksheet_engineering_econ_and_reliability_pipeline():
    ws = Worksheet(
        regions=[
            Region(id="r1", kind="math", y=10, expression="cf := [-1000 * kRUB, 400 * kRUB, 400 * kRUB, 400 * kRUB, 400 * kRUB]", operator="define"),
            Region(id="r2", kind="math", y=30, expression="NPV := npv_cashflow(0.1, cf)", operator="define_eval"),
            Region(id="r3", kind="math", y=50, expression="IRR := irr_cashflow(cf)", operator="define_eval"),
            Region(id="r4", kind="math", y=70, expression="PB := payback_period(cf, 0)", operator="define_eval"),
            Region(id="r5", kind="math", y=90, expression="R_tmr := reliability_k_of_n(2, 3, 0.9)", operator="define_eval"),
            Region(id="r6", kind="math", y=110, expression="MTTF := weibull_mttf(2, 10000 * hour)", operator="define_eval"),
            Region(id="r7", kind="math", y=130, expression="wf := weibull_fit([320, 510, 680, 890, 1120, 1450])", operator="define_eval"),
        ]
    )
    ev = evaluate_worksheet(ws)
    by_id = {r.id: r for r in ev.regions}
    for rid in ("r2", "r3", "r4", "r5", "r6", "r7"):
        assert by_id[rid].result and by_id[rid].result.ok, f"{rid} failed: {by_id[rid].result}"
    assert math.isclose(float(by_id["r4"].result.value), 2.5, rel_tol=1e-5)
    assert math.isclose(float(by_id["r5"].result.value), 0.972, rel_tol=1e-5)
    assert len(by_id["r7"].result.value) == 3
    assert len(ev.model_dump_json()) > 500
