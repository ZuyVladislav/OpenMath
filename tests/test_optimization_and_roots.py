"""Tests for W19 constrained/global optimization, guaranteed root-finding, and Pareto front."""

from __future__ import annotations

import math

import numpy as np

from openmath.engine.evaluator import evaluate_worksheet
from openmath.engine.optimization import (
    find_all_roots,
    global_minimize,
    minimize_constrained,
    pareto_front,
    pareto_indices,
    root_brent,
)
from openmath.models import Region, Worksheet
from openmath.units import get_ureg


def test_minimize_constrained_beam_mass_with_stress_and_deflection_limits():
    # Minimize rectangular beam cross-section area A = b * h (proportional to mass)
    # Subject to:
    #   1) Bending stress sigma = 6*M / (b*h^2) <= sigma_adm  -> sigma_adm - 6*M/(b*h^2) >= 0
    #   2) Aspect ratio h <= 3*b                              -> 3*b - h >= 0
    #   Bounds: b in [20, 200] mm, h in [40, 400] mm
    M = 20.0e6  # N*mm (20 kN*m)
    sigma_adm = 160.0  # MPa (N/mm^2)

    def area(b, h):
        return b * h

    def constraints(b, h):
        sigma = 6.0 * M / (b * h * h)
        return [sigma_adm - sigma, 3.0 * b - h]

    opt = minimize_constrained(area, [100.0, 200.0], [20.0, 40.0], [200.0, 400.0], ineq_fn=constraints)
    b_opt, h_opt = float(opt[0]), float(opt[1])

    # Analytical optimum on active constraints h = 3*b and 6*M / (9*b^3) = sigma_adm:
    # b* = (6*M / (9*sigma_adm))^(1/3) = (20e6 / 240)^(1/3) = 43.679 mm, h* = 131.037 mm
    b_ref = (6.0 * M / (9.0 * sigma_adm)) ** (1.0 / 3.0)
    h_ref = 3.0 * b_ref
    assert math.isclose(b_opt, b_ref, rel_tol=1e-3)
    assert math.isclose(h_opt, h_ref, rel_tol=1e-3)


def test_global_minimize_rastrigin_escapes_local_minima():
    # 2D Rastrigin function has many local minima; global min is uniquely at (0, 0)
    def rastrigin(x):
        return 20.0 + (x[0] ** 2 - 10.0 * np.cos(2.0 * np.pi * x[0])) + (x[1] ** 2 - 10.0 * np.cos(2.0 * np.pi * x[1]))

    opt = global_minimize(rastrigin, [-5.12, -5.12], [5.12, 5.12], seed=42)
    assert np.allclose(opt, [0.0, 0.0], atol=1e-5)

    # 1D Pint-unit global minimization: f(x) = (x - 35 mm)^2 + 2*(1 - cos(2*pi*(x - 35 mm)/(10 mm)))
    ureg = get_ureg()

    def f_pint(x):
        dx = (x - ureg.Quantity(35.0, "mm")).to("mm").magnitude
        return dx ** 2 + 2.0 * (1.0 - math.cos(2.0 * math.pi * dx / 10.0))

    x_best = global_minimize(f_pint, ureg.Quantity(0.0, "mm"), ureg.Quantity(100.0, "mm"), seed=42)
    assert math.isclose(x_best.to("mm").magnitude, 35.0, abs_tol=1e-4)


def test_root_brent_and_find_all_roots_with_pint_units():
    ureg = get_ureg()

    # Single root with Pint length units: x^2 - 25 cm^2 = 0 on [1 cm, 10 cm] -> 5 cm
    r1 = root_brent(lambda x: x ** 2 - ureg.Quantity(25.0, "cm**2"), ureg.Quantity(1.0, "cm"), ureg.Quantity(10.0, "cm"))
    assert math.isclose(r1.to("cm").magnitude, 5.0, rel_tol=1e-9)

    # All roots of sin(x) on [0.1, 10.0]: pi, 2*pi, 3*pi
    roots = find_all_roots(math.sin, 0.1, 10.0, n_scan=100)
    assert len(roots) == 3
    assert np.allclose(roots, [math.pi, 2.0 * math.pi, 3.0 * math.pi], atol=1e-8)

    # All roots with Pint units: cos(2*pi*t / (10 ms)) = 0 on [0 ms, 10 ms] -> 2.5 ms, 7.5 ms
    T = ureg.Quantity(10.0, "ms")
    t_roots = find_all_roots(
        lambda t: math.cos(2.0 * math.pi * (t / T).to("dimensionless").magnitude),
        ureg.Quantity(0.0, "ms"),
        ureg.Quantity(10.0, "ms"),
        n_scan=100,
    )
    assert len(t_roots) == 2
    assert np.allclose(t_roots.to("ms").magnitude, [2.5, 7.5], atol=1e-7)


def test_pareto_front_extraction_mass_vs_cost():
    # Candidate designs: [mass_kg, cost_rub]
    M = np.array(
        [
            [10.0, 500.0],  # Pareto optimal
            [12.0, 600.0],  # Dominated by row 0
            [15.0, 300.0],  # Pareto optimal
            [20.0, 400.0],  # Dominated by row 2
            [25.0, 200.0],  # Pareto optimal
            [15.0, 350.0],  # Dominated by row 2
        ]
    )
    pf = pareto_front(M)
    idxs = pareto_indices(M)
    assert pf.shape == (3, 2)
    assert np.allclose(pf, [[10.0, 500.0], [15.0, 300.0], [25.0, 200.0]])
    assert np.allclose(idxs, [0.0, 2.0, 4.0])


def test_worksheet_optimization_roots_and_pareto_pipeline():
    ws = Worksheet(
        regions=[
            Region(id="r1", kind="math", y=10, expression="f(x) := (x - 3)^2 + 1", operator="define"),
            Region(id="r2", kind="math", y=30, expression="x_opt := minimize_constrained(f, 0, -10, 10)", operator="define_eval"),
            Region(id="r3", kind="math", y=50, expression="g(x) := sin(x)", operator="define"),
            Region(id="r4", kind="math", y=70, expression="r_pi := root_brent(g, 2, 4)", operator="define_eval"),
            Region(id="r5", kind="math", y=90, expression="all_r := find_all_roots(g, 0.5, 10, 100)", operator="define_eval"),
            Region(id="r6", kind="math", y=110, expression="M_obj := [[10, 500], [12, 600], [15, 300], [25, 200]]", operator="define"),
            Region(id="r7", kind="math", y=130, expression="PF := pareto_front(M_obj)", operator="define_eval"),
        ]
    )
    ev = evaluate_worksheet(ws)
    by_id = {r.id: r for r in ev.regions}
    for rid in ("r2", "r4", "r5", "r7"):
        assert by_id[rid].result and by_id[rid].result.ok, f"{rid} failed: {by_id[rid].result}"
    assert math.isclose(float(by_id["r2"].result.value), 3.0, abs_tol=1e-5)
    assert math.isclose(float(by_id["r4"].result.value), math.pi, abs_tol=1e-5)
    assert len(by_id["r5"].result.value) == 3
    assert len(by_id["r7"].result.value) == 3
    assert len(ev.model_dump_json()) > 500
