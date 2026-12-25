"""Tests for pressure vessels (GOST 34233.2), geotechnics (SP 22.13330), and vibration/acoustics modules."""

from __future__ import annotations

import math

import pytest

from openmath import Sheet
from openmath.standards.geotechnics import (
    footing_edge_pressure,
    rankine_ka,
    rankine_kp,
    sp22_m_factors,
    sp22_soil_resistance,
)
from openmath.standards.pressure_vessels import (
    vessel_head_thickness,
    vessel_mawp,
    vessel_shell_thickness,
)
from openmath.standards.vibration import (
    db_sum,
    spl_db,
    vib_natural_freq,
    vib_transmissibility,
)
from openmath.units import get_ureg


class TestPressureVesselsGost34233:
    def test_shell_head_and_mawp_roundtrip(self) -> None:
        ureg = get_ureg()
        p = ureg.Quantity(1.6, "MPa")
        d = ureg.Quantity(1200, "mm")
        sig = ureg.Quantity(165, "MPa")
        c = ureg.Quantity(2, "mm")

        s_shell = vessel_shell_thickness(p, d, sig, phi_w=0.9, c=c)
        expected_s = (1.6 * 1200.0) / (2.0 * 165.0 * 0.9 - 1.6) + 2.0
        assert s_shell.to("mm").magnitude == pytest.approx(expected_s, rel=1e-6)

        # Exact inverse: MAWP computed at s_shell must equal design pressure P
        mawp = vessel_mawp(s_shell, d, sig, phi_w=0.9, c=c)
        assert mawp.to("MPa").magnitude == pytest.approx(1.6, rel=1e-6)

        # Elliptical head (standard H/D = 0.25 -> R = D)
        s_head = vessel_head_thickness(p, d, sig, phi_w=0.9, c=c)
        expected_head = (1.6 * 1200.0) / (2.0 * 165.0 * 0.9 - 0.5 * 1.6) + 2.0
        assert s_head.to("mm").magnitude == pytest.approx(expected_head, rel=1e-6)

    def test_vessel_errors(self) -> None:
        with pytest.raises(ValueError):
            vessel_mawp(2.0, 1000.0, 150.0, c=2.0)  # s - c == 0
        with pytest.raises(ValueError):
            vessel_shell_thickness(500.0, 1000.0, 150.0, phi_w=0.9)  # P > 2*sigma*phi


class TestGeotechnicsSp22:
    def test_m_factors_soil_resistance_rankine_and_footing(self) -> None:
        ureg = get_ureg()
        mg, mq, mc = sp22_m_factors(24.0)
        assert (mg, mq, mc) == pytest.approx((0.72, 3.87, 6.45))

        # Midpoint interpolation at 25 deg
        mg25, mq25, mc25 = sp22_m_factors(25.0)
        assert mg25 == pytest.approx(0.78)
        assert mq25 == pytest.approx(4.12)
        assert mc25 == pytest.approx(6.675)

        # SP 22.13330 design soil resistance R [kPa]
        r_soil = sp22_soil_resistance(
            b=ureg.Quantity(2.0, "m"),
            d=ureg.Quantity(1.8, "m"),
            gamma_II=ureg.Quantity(19.0, "kN / m**3"),
            gamma_II_prime=ureg.Quantity(18.5, "kN / m**3"),
            phi_II=ureg.Quantity(24.0, "deg"),
            c_II=ureg.Quantity(18.0, "kPa"),
        )
        expected_r = 1.2 * (0.72 * 2.0 * 19.0 + 3.87 * 1.8 * 18.5 + 6.45 * 18.0)
        assert r_soil.to("kPa").magnitude == pytest.approx(expected_r, rel=1e-5)

        # Rankine Ka * Kp == 1 identically, and at phi=30 deg Ka = 1/3, Kp = 3
        ka = rankine_ka(ureg.Quantity(30.0, "deg"))
        kp = rankine_kp(ureg.Quantity(30.0, "deg"))
        assert ka == pytest.approx(1.0 / 3.0, rel=1e-6)
        assert kp == pytest.approx(3.0, rel=1e-6)
        assert ka * kp == pytest.approx(1.0, rel=1e-9)

        # Footing edge pressure: N=600 kN, M=120 kN*m, b=2 m, l=3 m
        p_max = footing_edge_pressure(
            ureg.Quantity(600, "kN"),
            ureg.Quantity(120, "kN*m"),
            ureg.Quantity(2.0, "m"),
            ureg.Quantity(3.0, "m"),
            "max",
        )
        p_min = footing_edge_pressure(600, 120, 2.0, 3.0, "min")
        # p_mean = 600 / 6 = 100 kPa, dp = 6*120 / (3*4) = 60 kPa
        assert p_max.to("kPa").magnitude == pytest.approx(160.0, rel=1e-6)
        assert p_min.to("kPa").magnitude == pytest.approx(40.0, rel=1e-6)


class TestVibrationAndAcoustics:
    def test_natural_freq_transmissibility_spl_and_db_sum(self) -> None:
        ureg = get_ureg()
        # k = 100 kN/m, m = 250 kg -> f_n = sqrt(400) / (2*pi) = 20 / (2*pi) = 3.1831 Hz
        fn = vib_natural_freq(ureg.Quantity(100, "kN/m"), ureg.Quantity(250, "kg"))
        assert fn.to("Hz").magnitude == pytest.approx(20.0 / (2.0 * math.pi), rel=1e-5)

        # Universal isolator crossover point: r = sqrt(2) -> T_R == 1.0 for ANY damping zeta
        assert vib_transmissibility(math.sqrt(2.0), 0.05) == pytest.approx(1.0, rel=1e-6)
        assert vib_transmissibility(math.sqrt(2.0), 0.30) == pytest.approx(1.0, rel=1e-6)
        # Isolation zone r = 3.0 -> T_R < 0.2
        assert vib_transmissibility(3.0, 0.05) < 0.2

        # Acoustics: 20 uPa -> 0 dB, 1 Pa -> 93.9794 dB
        assert spl_db(ureg.Quantity(20, "uPa")) == pytest.approx(0.0, abs=1e-6)
        assert spl_db(ureg.Quantity(1.0, "Pa")) == pytest.approx(20.0 * math.log10(1.0 / 20e-6), rel=1e-5)

        # Energetic sum of two equal 70 dB sources -> 73.0103 dB
        assert db_sum([70.0, 70.0]) == pytest.approx(70.0 + 10.0 * math.log10(2.0), rel=1e-5)
        assert db_sum(70.0, 70.0) == pytest.approx(70.0 + 10.0 * math.log10(2.0), rel=1e-5)


def test_geo_vessels_vib_inside_worksheet_formulas() -> None:
    s = (
        Sheet("Industrial engineering smoke")
        .define("P_v := 1.6 MPa")
        .define("D_v := 1200 mm")
        .define("sig_v := 165 MPa")
        .define_eval("s_wall := vessel_shell_thickness(P_v, D_v, sig_v, 0.9, 2 mm)", unit="mm")
        .define_eval("p_mawp := vessel_mawp(s_wall, D_v, sig_v, 0.9, 2 mm)", unit="MPa")
        .define_eval("R_soil := sp22_soil_resistance(2 m, 1.8 m, 19 kN/m^3, 18.5 kN/m^3, 24 deg, 18 kPa)", unit="kPa")
        .define_eval("f_nat := vib_natural_freq(100 kN/m, 250 kg)", unit="Hz")
        .define_eval("L_sum := db_sum(70, 70)")
        .evaluate()
    )
    assert s["p_mawp"] == pytest.approx(1.6, rel=1e-4)
    assert s["R_soil"] > 300.0
    assert s["f_nat"] == pytest.approx(3.1831, rel=1e-3)
    assert s["L_sum"] == pytest.approx(73.0103, rel=1e-3)
    assert s.lint(strict=True).ok
