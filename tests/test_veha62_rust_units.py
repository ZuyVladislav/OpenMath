"""Milestone 62 (v0.9.9): Native Rust/PyO3 physical units engine (`openmath_units`).

Comprehensive verification covering:
- Native Rust backend availability, metadata (`Apache-2.0`, `#![forbid(unsafe_code)]`), and env toggles
- Full SI + 20 metric prefixes (Latin & Cyrillic GOST), Russian/EN GOST, and Imperial/USCS units
- Rational dimension exponents (`MPa * sqrt(m)` <-> `ksi * sqrt(in)`, `sqrt(m/s^2)`, `m^(2/3)`)
- Affine temperature scales (`°C`, `°F`, `K`, `°R`) and temperature intervals (`Δ°C`, `Δ°F`, `ΔK`)
- Compound engineering expression parser (`50*кН*м / (20*мм)^3 -> МПа`, Unicode powers `кН·м/мм³`)
- Vectorized `QuantityArray` / `QuantityMatrix` (`convert_batch`, `eval_batch_arith`, `dot`, `matmul`)
- Custom runtime unit definitions (`define_unit`, `define_base_unit`)
- Security guards (`NaN`/`Inf`, division by zero, incompatible dimensions, DoS length/depth/shape limits)
- 1-to-1 numerical parity across 55+ conversions against Pint
- Seamless integration with `openmath.units`, `openmath.unit_converter`, and `evaluate_worksheet`
"""

from __future__ import annotations

import math
import os

import numpy as np
import pytest

from openmath.engine.evaluator import evaluate_worksheet
from openmath.engine.units_rust import (
    convert_array,
    convert_batch,
    convert_value,
    dimension_signature,
    eval_batch_arith,
    eval_unit_expr,
    is_compatible,
    is_rust_units_available,
    matmul_units,
    parse_unit_spec,
    to_si,
    units_backend_info,
)
from openmath.models import Region, Worksheet
from openmath.units import get_ureg, normalize_unit_expr

_REQUIRE_RUST = os.environ.get("OPENMATH_REQUIRE_RUST_UNITS", "").strip() == "1"
_RUST_SKIP = pytest.mark.skipif(
    not is_rust_units_available() and not _REQUIRE_RUST,
    reason="Native openmath_units Rust wheel is not installed in this environment",
)


@_RUST_SKIP
def test_rust_units_backend_info_and_active_default() -> None:
    assert is_rust_units_available(), "OPENMATH_REQUIRE_RUST_UNITS=1 requires openmath_units wheel"
    info = units_backend_info()
    assert info["backend"] == "rust"
    assert info["available"] is True
    assert info["info"]["name"] == "openmath-units"
    assert info["info"]["license"] == "Apache-2.0"
    assert info["info"]["unsafe_code"] == "forbidden"
    assert info["info"]["features"]["rational_exponents"] is True
    assert info["info"]["features"]["affine_temperatures"] is True
    assert info["info"]["features"]["gost_ru"] is True
    assert info["info"]["features"]["imperial"] is True
    assert info["info"]["features"]["matrices"] is True


@_RUST_SKIP
def test_engineering_expression_parser_and_unicode_gost() -> None:
    res = eval_unit_expr("50*кН*м / (20*мм)^3", "МПа", backend="rust")
    assert res["backend"] == "rust"
    assert res["value"] == pytest.approx(6250.0, rel=1e-12)
    assert res["signature"] == "L^-1*M*T^-2"

    res_uni = eval_unit_expr("50 кН·м / (20 мм)³", "MPa", backend="rust")
    assert res_uni["value"] == pytest.approx(6250.0, rel=1e-12)

    beam_m = eval_unit_expr("(12 kN/m) * (4 m)^2 / 8", "kN*m", backend="rust")
    assert beam_m["value"] == pytest.approx(24.0, rel=1e-12)

    torque = eval_unit_expr("15 кВт / (2 * pi * 1500 об/мин)", "Н*м", backend="rust")
    assert torque["value"] == pytest.approx(15000.0 / (2.0 * math.pi * 25.0), rel=1e-12)

    # Compound thermal conductivity with Cyrillic and Unicode dot
    assert is_compatible("Вт/(м·К)", "кВт/(мм·К)", backend="rust")
    assert is_compatible("Вт/(м·°C)", "Вт/(м·К)", backend="rust")
    assert convert_value(50.0, "Вт/(м·К)", "кВт/(м·К)", backend="rust") == pytest.approx(0.05)


@_RUST_SKIP
def test_rational_exponents_fracture_toughness_and_roots() -> None:
    spec = parse_unit_spec("MPa * sqrt(m)", backend="rust")
    assert spec["signature"] == "L^(-1/2)*M*T^-2"
    assert spec["si_exponents"] == [(-1, 2), (1, 1), (-2, 1), (0, 1), (0, 1), (0, 1), (0, 1)]

    assert is_compatible("MPa * sqrt(m)", "Pa * m^(1/2)", backend="rust")
    assert is_compatible("MPa * sqrt(m)", "ksi * sqrt(in)", backend="rust")
    assert dimension_signature("sqrt(m/s^2)", backend="rust") == "L^(1/2)*T^-1"
    assert dimension_signature("cbrt(m^3)", backend="rust") == "L"
    assert dimension_signature("м⁰⋅⁵", backend="rust") == "L^(1/2)"

    # K_Ic conversion: 55 MPa*sqrt(m) -> ksi*sqrt(in)
    val = convert_value(55.0, "MPa*sqrt(m)", "ksi*sqrt(in)", backend="rust")
    expected = 55e6 / (6894757.293168361 * math.sqrt(0.0254))
    assert val == pytest.approx(expected, rel=1e-7)

    # Manning roughness rounded decimal snapping `m^0.666667` == `m^(2/3)`
    assert is_compatible("m^0.666667", "m^(2/3)", backend="rust")
    assert dimension_signature("m^0.666667", backend="rust") == "L^(2/3)"


@_RUST_SKIP
def test_affine_temperatures_and_strict_physics() -> None:
    # Exact affine conversions
    assert convert_value(0.0, "°C", "K", backend="rust") == pytest.approx(273.15, abs=1e-12)
    assert convert_value(0.0, "°C", "°F", backend="rust") == pytest.approx(32.0, abs=1e-12)
    assert convert_value(100.0, "°C", "K", backend="rust") == pytest.approx(373.15, abs=1e-12)
    assert convert_value(100.0, "°C", "°F", backend="rust") == pytest.approx(212.0, abs=1e-12)
    assert convert_value(-40.0, "°C", "°F", backend="rust") == pytest.approx(-40.0, abs=1e-12)
    assert convert_value(-40.0, "°F", "°C", backend="rust") == pytest.approx(-40.0, abs=1e-12)
    assert convert_value(0.0, "C_temp", "degF", backend="rust") == pytest.approx(32.0, abs=1e-12)
    assert convert_value(491.67, "°R", "°F", backend="rust") == pytest.approx(32.0, abs=1e-9)
    assert convert_value(10.0, "Δ°C", "Δ°F", backend="rust") == pytest.approx(18.0, abs=1e-12)
    assert convert_value(10.0, "Δ°C", "ΔK", backend="rust") == pytest.approx(10.0, abs=1e-12)

    # Valid temperature arithmetic
    r1 = eval_unit_expr("20 °C + 10 Δ°C", backend="rust")
    assert r1["value"] == pytest.approx(30.0, abs=1e-12)
    assert r1["is_offset"] is True

    r2 = eval_unit_expr("30 °C - 20 °C", backend="rust")
    assert r2["value"] == pytest.approx(10.0, abs=1e-12)
    assert r2["is_delta"] is True

    r3 = eval_unit_expr("212 °F - 32 °F", backend="rust")
    assert r3["value"] == pytest.approx(180.0, abs=1e-12)
    assert r3["is_delta"] is True

    r4 = eval_unit_expr("2 * 10 Δ°C", backend="rust")
    assert r4["value"] == pytest.approx(20.0, abs=1e-12)
    assert r4["is_delta"] is True

    # Invalid affine temperature operations must raise ValueError (OffsetUnitOperation)
    for bad_expr in ("20 °C + 20 °C", "20 °C / 10 K", "2 * 20 °C", "10 Δ°C - 20 °C"):
        with pytest.raises(ValueError, match="offset"):
            eval_unit_expr(bad_expr, backend="rust")

    with pytest.raises(ValueError, match="offset"):
        convert_value(10.0, "Δ°C", "°C", backend="rust")


@_RUST_SKIP
def test_si_all_20_prefixes_and_russian_gost_prefixes() -> None:
    latin_prefixes = [
        ("ym", 1e-24), ("zm", 1e-21), ("am", 1e-18), ("fm", 1e-15), ("pm", 1e-12),
        ("nm", 1e-9), ("um", 1e-6), ("μm", 1e-6), ("µm", 1e-6), ("mm", 1e-3),
        ("cm", 1e-2), ("dm", 1e-1), ("dam", 1e1), ("hm", 1e2), ("km", 1e3),
        ("Mm", 1e6), ("Gm", 1e9), ("Tm", 1e12), ("Pm", 1e15), ("Em", 1e18),
        ("Zm", 1e21), ("Ym", 1e24),
    ]
    for sym, expected_m in latin_prefixes:
        assert convert_value(1.0, sym, "m", backend="rust") == pytest.approx(expected_m, rel=1e-12)

    gost_ru_prefixes = [
        ("пм", 1e-12), ("нм", 1e-9), ("мкм", 1e-6), ("мм", 1e-3), ("см", 1e-2),
        ("дм", 1e-1), ("дам", 1e1), ("гм", 1e2), ("км", 1e3), ("Мм", 1e6),
        ("Гм", 1e9), ("Тм", 1e12),
    ]
    for sym, expected_m in gost_ru_prefixes:
        assert convert_value(1.0, sym, "м", backend="rust") == pytest.approx(expected_m, rel=1e-12)


@_RUST_SKIP
def test_pyo3_objects_registry_quantity_and_arrays() -> None:
    import openmath_units as ou

    # Custom runtime unit definitions
    reg = ou.UnitRegistry()
    assert reg.unit_count() >= 250
    reg.define_unit("bar_custom", "100 kPa")
    assert reg.convert(3.5, "bar_custom", "MPa") == pytest.approx(0.35, rel=1e-12)

    reg.define_base_unit("WIDGET")
    reg.define_unit("kWIDGET", "1000 WIDGET")
    assert reg.convert(2.0, "kWIDGET", "WIDGET") == pytest.approx(2000.0)
    assert reg.is_compatible("WIDGET", "m") is False

    # Quantity operators in Python
    f = ou.Quantity(10.0, "kN")
    a = ou.Quantity(500.0, "mm^2")
    sigma = (f / a).to("MPa")
    assert sigma.value == pytest.approx(20.0, rel=1e-12)
    assert sigma.dimension_signature == "L^-1*M*T^-2"

    # QuantityArray vector & matrix operations
    arr_f = ou.QuantityArray([10.0, 20.0, 30.0, 40.0], "kN", [2, 2])
    arr_d = ou.QuantityArray([1.0, 2.0, 3.0, 4.0], "m", [2, 2])
    prod = arr_f.matmul(arr_d).to("kJ")
    assert prod.shape == [2, 2]
    assert prod.values() == pytest.approx([70.0, 100.0, 150.0, 220.0], rel=1e-12)

    # Batch and NumPy adapters
    batch = convert_batch([0.0, 25.0, 100.0], "°C", "°F", backend="rust")
    assert batch == pytest.approx([32.0, 77.0, 212.0], rel=1e-12)

    mat_out, u_sym = convert_array(np.array([[1.0, 2.0], [3.0, 4.0]]), "MPa", "kPa", backend="rust")
    assert mat_out.shape == (2, 2)
    assert u_sym == "kPa"
    assert np.allclose(mat_out, [[1000.0, 2000.0], [3000.0, 4000.0]])

    vals_add, _ = eval_batch_arith([1.0, 2.0], "m", "+", [500.0, 1500.0], "mm", target_unit="cm", backend="rust")
    assert vals_add == pytest.approx([150.0, 350.0], rel=1e-12)

    mm_res, mm_unit = matmul_units(
        np.array([[1.0, 2.0], [3.0, 4.0]]),
        np.array([[2.0, 0.0], [1.0, 2.0]]),
        "kN",
        "mm",
        target_unit="J",
        backend="rust",
    )
    assert mm_unit == "J"
    assert np.allclose(mm_res, [[4.0, 4.0], [10.0, 8.0]])


@_RUST_SKIP
def test_security_dos_nan_and_incompatible_guards() -> None:
    import openmath_units as ou

    for bad_val in (float("nan"), float("inf"), float("-inf")):
        with pytest.raises(ValueError, match="non-finite"):
            convert_value(bad_val, "m", "mm", backend="rust")

    with pytest.raises(ValueError, match="incompatible"):
        convert_value(10.0, "m", "kg", backend="rust")

    with pytest.raises(ZeroDivisionError):
        eval_unit_expr("10 m / 0 s", backend="rust")

    with pytest.raises(ValueError, match="limit exceeded"):
        parse_unit_spec("m*" * 3000, backend="rust")

    with pytest.raises(ValueError, match="limit exceeded"):
        parse_unit_spec("(" * 80 + "m" + ")" * 80, backend="rust")

    with pytest.raises(ValueError, match="shape mismatch"):
        ou.QuantityArray([1.0, 2.0, 3.0], "m", [2, 2])

    with pytest.raises(ValueError, match="non-finite"):
        convert_batch([1.0, float("nan"), 3.0], "m", "mm", backend="rust")


# 55+ cross-domain conversions checked 1-to-1 against Pint
_PINT_PARITY_CASES: list[tuple[float, str, str, float]] = [
    # Length (SI / GOST / Imperial)
    (250.0, "mm", "m", 1e-12),
    (12.5, "см", "мм", 1e-12),
    (3.2, "км", "м", 1e-12),
    (150.0, "мкм", "мм", 1e-12),
    (10.0, "inch", "mm", 1e-12),
    (6.0, "ft", "m", 1e-12),
    (5.0, "yd", "m", 1e-12),
    (2.5, "mi", "km", 1e-12),
    (40.0, "thou", "mm", 1e-12),
    # Mass
    (2.5, "кг", "г", 1e-12),
    (1.25, "т", "кг", 1e-12),
    (10.0, "lb", "kg", 1e-12),
    (16.0, "oz", "lb", 1e-12),
    (2.0, "slug", "kg", 1e-11),
    (1.0, "short_ton", "kg", 1e-11),
    # Time
    (120.0, "с", "мин", 1e-12),
    (2.5, "ч", "с", 1e-12),
    (1.0, "сут", "ч", 1e-12),
    (500.0, "мс", "с", 1e-12),
    # Force
    (12.0, "кН", "Н", 1e-12),
    (0.5, "МН", "кН", 1e-12),
    (100.0, "кгс", "Н", 1e-11),
    (5.0, "тс", "кН", 1e-11),
    (1e6, "dyn", "N", 1e-12),
    (100.0, "lbf", "N", 1e-11),
    (10.0, "kip", "kN", 1e-11),
    # Pressure & Stress
    (250.0, "кПа", "МПа", 1e-12),
    (210.0, "ГПа", "МПа", 1e-12),
    (5.0, "бар", "кПа", 1e-12),
    (2.0, "атм", "Па", 1e-12),
    (760.0, "torr", "atm", 1e-11),
    (760.0, "mmHg", "Pa", 1e-10),
    (29.92, "inHg", "kPa", 1e-9),
    (100.0, "MPa", "psi", 1e-9),
    (36.0, "ksi", "MPa", 1e-9),
    (50.0, "psf", "Pa", 1e-9),
    (10.0, "кгс/см^2", "МПа", 1e-10),
    # Energy, Torque, Heat, Power
    (2.5, "кДж", "Дж", 1e-12),
    (1.0, "кВт*ч", "МДж", 1e-12),
    (100.0, "кал", "Дж", 1e-11),
    (500.0, "ккал", "кДж", 1e-11),
    (1.0, "eV", "J", 1e-11),
    (10.0, "Btu", "kJ", 1e-9),
    (1.0, "therm", "MJ", 1e-9),
    (50.0, "кВт", "hp", 1e-9),
    (100.0, "lbf*ft", "N*m", 1e-10),
    # Frequency, Speed, Angle
    (1500.0, "rpm", "Hz", 1e-12),
    (60.0, "mph", "m/s", 1e-12),
    (20.0, "knot", "m/s", 1e-11),
    (180.0, "deg", "rad", 1e-12),
    (60.0, "arcmin", "deg", 1e-11),
    # Volume, Area, Viscosity
    (250.0, "мл", "л", 1e-12),
    (10.0, "gal", "L", 1e-10),
    (4.0, "qt", "gal", 1e-11),
    (8.0, "pt", "gal", 1e-11),
    (1.0, "acre", "m^2", 1e-11),
    (2.5, "ha", "m^2", 1e-12),
    (10.0, "cP", "Pa*s", 1e-12),
    (100.0, "cSt", "m^2/s", 1e-12),
    # Electrical, Info & Temperatures
    (2.2, "kohm", "ohm", 1e-12),
    (470.0, "uF", "F", 1e-12),
    (10.0, "mH", "H", 1e-12),
    (1.0, "kilobyte", "bit", 1e-12),
    (1.0, "KiB", "bit", 1e-12),
    (25.0, "degC", "degF", 1e-11),
    (100.0, "degC", "K", 1e-11),
    (-40.0, "degF", "degC", 1e-11),
    (15.0, "delta_degC", "delta_degF", 1e-11),
]


@_RUST_SKIP
@pytest.mark.parametrize("val,src,dst,rtol", _PINT_PARITY_CASES)
def test_1_to_1_parity_against_pint(val: float, src: str, dst: str, rtol: float) -> None:
    ureg = get_ureg()
    pint_val = float(ureg.Quantity(val, normalize_unit_expr(src)).to(normalize_unit_expr(dst)).magnitude)
    rust_val = convert_value(val, src, dst, backend="rust")
    assert rust_val == pytest.approx(pint_val, rel=rtol, abs=1e-12)


@_RUST_SKIP
def test_openmath_worksheet_integration_and_to_si() -> None:
    si_val, si_u = to_si(100.0, "МПа", backend="rust")
    assert si_val == pytest.approx(1e8, rel=1e-12)
    assert "kg" in si_u and "m" in si_u and "s" in si_u

    ws = Worksheet(
        title="Rust Units Integration",
        regions=[
            Region(id="r1", kind="math", y=10, expression="M := 50 кН*м", operator="define"),
            Region(id="r2", kind="math", y=25, expression="W := (20 мм)^3", operator="define"),
            Region(id="r3", kind="math", y=40, expression="sigma := M / W", operator="define_eval", result_unit="МПа"),
            Region(id="r4", kind="math", y=55, expression="K_Ic := 55 МПа * sqrt(1 м)", operator="define_eval", result_unit="MPa*m^(1/2)"),
        ],
    )
    res = evaluate_worksheet(ws)
    by_id = {r.id: r.result for r in res.regions}
    assert by_id["r3"].ok
    assert by_id["r3"].value == pytest.approx(6250.0, rel=1e-9)
    assert by_id["r3"].unit == "MPa"
    assert by_id["r4"].ok
    assert by_id["r4"].value == pytest.approx(55.0, rel=1e-9)


def test_pint_backend_fallback_switch(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("OPENMATH_REQUIRE_RUST_UNITS", raising=False)
    monkeypatch.setenv("OPENMATH_UNITS_BACKEND", "pint")
    info = units_backend_info()
    assert info["backend"] == "pint"
    assert convert_value(1.0, "MPa", "kPa") == pytest.approx(1000.0)
    assert is_compatible("N*m", "J") is True
