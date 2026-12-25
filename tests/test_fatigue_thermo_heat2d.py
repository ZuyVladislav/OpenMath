"""Tests for W18 fatigue/fracture mechanics, HVAC psychrometrics, gas dynamics, and 2D heat conduction."""

from __future__ import annotations

import math

import numpy as np

from openmath.engine.evaluator import evaluate_worksheet
from openmath.engine.fatigue_fracture import (
    goodman_safety,
    miner_damage,
    paris_crack_life,
    sn_cycles,
    soderberg_safety,
    stress_intensity_ki,
)
from openmath.engine.thermo_fluids import (
    heat_plate_2d,
    heat_plate_max,
    isentropic_P_ratio,
    isentropic_T_ratio,
    mach_number,
    normal_shock_M2,
    psychro_dewpoint,
    psychro_enthalpy,
    psychro_humidity_ratio,
    psychro_psat,
)
from openmath.models import Region, Worksheet
from openmath.units import get_ureg


def test_fatigue_sn_miner_goodman_soderberg():
    ureg = get_ureg()

    # Wohler S-N: sigma_a = 250 MPa, sigma_e = 200 MPa, N0 = 2e6, m = 9 -> 2e6 * (0.8)^9
    N_fail = sn_cycles(ureg.Quantity(250, "MPa"), ureg.Quantity(200, "MPa"), N0=2e6, m=9)
    assert math.isclose(N_fail, 2e6 * (0.8 ** 9), rel_tol=1e-9)

    # Palmgren-Miner damage sum
    D = miner_damage([1e5, 5e4], [5e5, 2e5])
    assert math.isclose(D, 0.45, rel_tol=1e-9)

    # Goodman & Soderberg safety factors (Soderberg is strictly more conservative when sigma_y < sigma_u)
    sa = ureg.Quantity(80, "MPa")
    sm = ureg.Quantity(120, "MPa")
    se = ureg.Quantity(240, "MPa")
    su = ureg.Quantity(600, "MPa")
    sy = ureg.Quantity(400, "MPa")
    n_g = goodman_safety(sa, sm, se, su)
    n_s = soderberg_safety(sa, sm, se, sy)
    # 1 / (80/240 + 120/600) = 1 / (1/3 + 1/5) = 15/8 = 1.875
    assert math.isclose(n_g, 1.875, rel_tol=1e-9)
    # 1 / (80/240 + 120/400) = 1 / (1/3 + 0.3) = 1 / (19/30) = 30/19
    assert math.isclose(n_s, 30.0 / 19.0, rel_tol=1e-9)
    assert n_s < n_g


def test_fracture_stress_intensity_and_paris_law():
    ureg = get_ureg()

    # K_I = 1.12 * 100 MPa * sqrt(pi * 0.01 m) = 19.8515 MPa*m^0.5
    ki = stress_intensity_ki(ureg.Quantity(100, "MPa"), ureg.Quantity(10, "mm"), Y=1.12)
    expected_ki = 1.12 * 100.0 * math.sqrt(math.pi * 0.01)
    assert math.isclose(ki.to("MPa * m**0.5").magnitude, expected_ki, rel_tol=1e-6)

    # Paris law m=3: analytical integral check
    a0 = ureg.Quantity(2.0, "mm")
    ac = ureg.Quantity(20.0, "mm")
    dsigma = ureg.Quantity(120.0, "MPa")
    C = 1.0e-11
    m = 3.0
    Y = 1.12
    n_paris = paris_crack_life(a0, ac, dsigma, C, m, Y=Y)
    # N = (ac^-0.5 - a0^-0.5) / (C * (Y*ds*sqrt(pi))^3 * (-0.5))
    ref = ((0.02 ** -0.5) - (0.002 ** -0.5)) / (C * ((Y * 120.0 * math.sqrt(math.pi)) ** 3) * (-0.5))
    assert math.isclose(n_paris, ref, rel_tol=1e-9)

    # Special case m=2 (logarithmic integral)
    n_m2 = paris_crack_life(a0, ac, dsigma, 1.0e-10, 2.0, Y=1.0)
    ref_m2 = math.log(0.02 / 0.002) / (1.0e-10 * ((120.0 * math.sqrt(math.pi)) ** 2))
    assert math.isclose(n_m2, ref_m2, rel_tol=1e-9)


def test_psychrometrics_ashrae_reference_values():
    ureg = get_ureg()
    T = ureg.Quantity(20.0, "degC")
    RH = 0.50
    P = ureg.Quantity(101.325, "kPa")

    # ASHRAE 20 degC saturation vapor pressure ~ 2.339 kPa
    psat = psychro_psat(T).to("kPa").magnitude
    assert math.isclose(psat, 2.339, rel_tol=1e-3)

    # Dewpoint at 20 degC, 50% RH ~ 9.27 degC; exact round-trip psat(T_dp) == 0.5 * psat(T)
    tdp = psychro_dewpoint(T, 50)
    assert math.isclose(tdp.to("degC").magnitude, 9.27, abs_tol=0.05)
    assert math.isclose(psychro_psat(tdp).to("kPa").magnitude, 0.5 * psat, rel_tol=1e-6)

    # Humidity ratio W ~ 7.26 g/kg, enthalpy h ~ 38.56 kJ/kg
    W = psychro_humidity_ratio(T, RH, P=P).to("g / kg").magnitude
    assert math.isclose(W, 7.264, rel_tol=5e-3)

    h = psychro_enthalpy(T, RH, P=P).to("kJ / kg").magnitude
    assert math.isclose(h, 38.56, rel_tol=5e-3)


def test_compressible_gas_dynamics_reference_values():
    ureg = get_ureg()
    # Speed of sound in air at 288.15 K (15 degC) is ~340.29 m/s
    M = mach_number(ureg.Quantity(340.294, "m / s"), ureg.Quantity(15.0, "degC"))
    assert math.isclose(M, 1.0, rel_tol=1e-4)

    # Critical isentropic ratios at M = 1, k = 1.4
    assert math.isclose(isentropic_T_ratio(1.0, 1.4), 1.0 / 1.2, rel_tol=1e-9)
    assert math.isclose(isentropic_P_ratio(1.0, 1.4), (1.2) ** (-3.5), rel_tol=1e-9)

    # Normal shock at M1 = 2.0, k = 1.4 -> M2 = 1/sqrt(3) = 0.57735027
    assert math.isclose(normal_shock_M2(2.0, 1.4), 1.0 / math.sqrt(3.0), rel_tol=1e-9)


def test_heat_plate_2d_symmetry_poisson_and_worksheet_pipeline():
    # 1) Laplace symmetry: 3 sides at 0, top side at 100 -> exact center temperature = 25.0
    T_lap = heat_plate_2d(1.0, 1.0, 21, 21, 0.0, 0.0, 0.0, 100.0, q_gen=0.0, k=50.0)
    assert T_lap.shape == (21, 21)
    assert math.isclose(float(T_lap[10, 10]), 25.0, abs_tol=1e-9)
    assert math.isclose(heat_plate_max(T_lap), 100.0, abs_tol=1e-9)

    # 2) Poisson benchmark: unit square with zero Dirichlet BCs and uniform q_gen
    # Exact series solution at center: T_max = 0.07367135 * q_gen * L^2 / k
    q_gen = 1.0e5
    k_val = 50.0
    T_pois = heat_plate_2d(1.0, 1.0, 41, 41, 0.0, 0.0, 0.0, 0.0, q_gen=q_gen, k=k_val)
    t_max_ref = 0.07367135 * q_gen / k_val
    assert abs(heat_plate_max(T_pois) - t_max_ref) / t_max_ref < 0.005

    # 3) End-to-end Worksheet evaluation & JSON serialization
    ws = Worksheet(
        regions=[
            Region(id="r1", kind="math", y=10, expression="N_sn := sn_cycles(250 * MPa, 200 * MPa, 2000000, 9)", operator="define_eval"),
            Region(id="r2", kind="math", y=30, expression="n_g := goodman_safety(80 * MPa, 120 * MPa, 240 * MPa, 600 * MPa)", operator="define_eval"),
            Region(id="r3", kind="math", y=50, expression="K_I := stress_intensity_ki(100 * MPa, 10 * mm, 1.12)", operator="define_eval"),
            Region(id="r4", kind="math", y=70, expression="T_dp := psychro_dewpoint(20 * degC, 50)", operator="define_eval"),
            Region(id="r5", kind="math", y=90, expression="M_2 := normal_shock_M2(2.0, 1.4)", operator="define_eval"),
            Region(id="r6", kind="math", y=110, expression="T_grid := heat_plate_2d(1 * m, 1 * m, 11, 11, 20, 20, 20, 100, 0, 50)", operator="define"),
            Region(id="r7", kind="math", y=130, expression="T_max := heat_plate_max(T_grid)", operator="define_eval"),
        ]
    )
    ev = evaluate_worksheet(ws)
    by_id = {r.id: r for r in ev.regions}
    for rid in ("r1", "r2", "r3", "r4", "r5", "r6", "r7"):
        assert by_id[rid].result and by_id[rid].result.ok, f"{rid} failed: {by_id[rid].result}"
    assert math.isclose(float(by_id["r2"].result.value), 1.875, rel_tol=1e-6)
    assert math.isclose(float(by_id["r5"].result.value), 1.0 / math.sqrt(3.0), rel_tol=1e-6)
    assert math.isclose(float(by_id["r7"].result.value), 100.0, rel_tol=1e-6)
    assert len(ev.model_dump_json()) > 500
