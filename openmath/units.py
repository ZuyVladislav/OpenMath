"""Engineering physical unit registry powered by Pint with SI and Russian GOST aliases."""

from __future__ import annotations

import math
import os
import re
from fractions import Fraction
from functools import lru_cache
from typing import Any

import pint

from openmath.engine.units_rust import (
    convert_array,
    convert_batch,
    convert_value as convert_units,
    dimension_signature,
    eval_unit_expr,
    is_compatible as is_compatible_units,
    is_rust_units_available,
    parse_unit_spec,
    to_si,
    units_backend_info,
)

# Russian & engineering aliases normalized to Pint-compatible ASCII tokens
UNIT_ALIASES: dict[str, str] = {
    # Length
    "мм": "mm",
    "см": "cm",
    "дм": "dm",
    "м": "m",
    "км": "km",
    "мкм": "um",
    "нм": "nm",
    "Angstrom": "angstrom",
    "Å": "angstrom",
    "in_v": "inch",
    # Mass
    "мг": "mg",
    "г": "g",
    "кг": "kg",
    "т": "metric_ton",
    "ton": "short_ton",
    "tonne": "metric_ton",
    "lbm": "lb",
    "gm": "g",
    # Time
    "мс": "ms",
    "с": "s",
    "сек": "s",
    "мин": "min",
    "ч": "hour",
    "час": "hour",
    "сут": "day",
    "смена": "shift",
    "смен": "shift",
    # Force
    "Н": "N",
    "кН": "kN",
    "МН": "MN",
    "ГН": "GN",
    "тс": "tf",
    "кгс": "kgf",
    # Pressure / Stress
    "Па": "Pa",
    "кПа": "kPa",
    "МПа": "MPa",
    "ГПа": "GPa",
    "бар": "bar",
    "атм": "atm",
    "мм_рт_ст": "mmHg",
    "in_Hg": "inHg",
    # Energy / Torque / Work
    "Дж": "J",
    "кДж": "kJ",
    "МДж": "MJ",
    "кВтч": "kWh",
    "Нм": "N*m",
    "кНм": "kN*m",
    # Power
    "Вт": "W",
    "кВт": "kW",
    "МВт": "MW",
    "лс": "horsepower",
    # Frequency / Rotation
    "Гц": "Hz",
    "кГц": "kHz",
    "МГц": "MHz",
    "об": "turn",
    "rev": "turn",
    "revolution": "turn",
    "revolutions": "turn",
    "rpm": "rpm",
    # Angle
    "рад": "rad",
    "град": "deg",
    "°": "deg",
    # Volume / Flow
    "л": "L",
    "мл": "mL",
    # Temperature (delta & absolute)
    "К": "K",
    "degC": "degC",
    "°C": "degC",
    "degF": "degF",
    "°F": "degF",
    "Δ°C": "delta_degC",
    "Δ°F": "delta_degF",
    # Electrical
    "А": "A",
    "мА": "mA",
    "В": "V",
    "кВ": "kV",
    "Ом": "ohm",
    "кОм": "kohm",
    "МОм": "Mohm",
    "Ω": "ohm",
    "kΩ": "kohm",
    "MΩ": "Mohm",
    "mΩ": "mohm",
    "μΩ": "uohm",
    "µΩ": "uohm",
    "Ф": "F",
    "мкФ": "uF",
    "Гн": "H",
    "Кл": "coulomb",
    "мКл": "mC",
    "мкКл": "uC",
    "Тл": "tesla",
    "См": "siemens",
    # Greek micro prefixes & PTC Mathcad unit aliases
    "μs": "us",
    "µs": "us",
    "μm": "um",
    "µm": "um",
    "μH": "uH",
    "µH": "uH",
    "μF": "uF",
    "µF": "uF",
    "μA": "uA",
    "µA": "uA",
    "μV": "uV",
    "µV": "uV",
    "μPa": "uPa",
    "µPa": "uPa",
    "μg": "ug",
    "µg": "ug",
    "μT": "uT",
    "µT": "uT",
    "μS": "uS",
    "µS": "uS",
    "μC": "uC",
    "µC": "uC",
    "tonnef": "tf",
    "tonf": "tf",
    "gm": "g",
    "BTU": "Btu",
    "newton": "N",
    "kph": "km / hour",
    "fps": "ft / s",
    # Amount of substance & thermal (RU)
    "моль": "mol",
    "кмоль": "kmol",
    "ммоль": "mmol",
    "мкмоль": "umol",
    "кал": "cal",
    "ккал": "kcal",
    # Construction / Labor (ENiR)
    "чел_ч": "man_hour",
    "челч": "man_hour",
    "маш_ч": "machine_hour",
    "машч": "machine_hour",
    "руб": "RUB",
    "тыс_руб": "kRUB",
}

# Pretty formatting for display (English/International and optional Russian)
PRETTY_UNIT_MAP: dict[str, str] = {
    "millimeter": "mm",
    "centimeter": "cm",
    "decimeter": "dm",
    "meter": "m",
    "kilometer": "km",
    "micrometer": "µm",
    "kilogram": "kg",
    "gram": "g",
    "metric_ton": "t",
    "second": "s",
    "minute": "min",
    "hour": "h",
    "newton": "N",
    "kilonewton": "kN",
    "meganewton": "MN",
    "pascal": "Pa",
    "kilopascal": "kPa",
    "megapascal": "MPa",
    "gigapascal": "GPa",
    "joule": "J",
    "kilojoule": "kJ",
    "megajoule": "MJ",
    "watt": "W",
    "kilowatt": "kW",
    "megawatt": "MW",
    "hertz": "Hz",
    "radian": "rad",
    "degree": "deg",
    "revolutions_per_minute": "rpm",
    "liter": "L",
    "kelvin": "K",
    "tesla": "T",
    "siemens": "S",
    "standard_gravity": "g_0",
    "man_hour": "man·h",
    "machine_hour": "mach·h",
    "shift": "shift",
    "RUB": "RUB",
    "kRUB": "kRUB",
}

# Tokens recognized as bare unit symbols inside expressions
KNOWN_UNIT_SYMBOLS: set[str] = {
    # ASCII SI & engineering units
    "mm", "cm", "dm", "m", "km", "um", "nm", "Angstrom", "angstrom", "in", "inch", "ft", "yd", "mi", "mile",
    "mg", "g", "gm", "kg", "ton", "short_ton", "tonne", "metric_ton", "lb", "lbm", "slug",
    "ns", "us", "ms", "s", "min", "hr", "hour", "day", "yr", "year",
    "cN", "daN", "N", "newton", "kN", "MN", "GN", "lbf", "kip", "kgf", "tf", "tonnef", "tonf",
    "mph", "kph", "fps",
    "uPa", "Pa", "hPa", "kPa", "MPa", "GPa", "bar", "mbar", "atm", "torr", "mmHg", "inHg", "in_Hg",
    "stokes", "St", "mSt", "cSt", "poise", "cP",
    "psi", "ksi", "psf", "ksf", "pcf", "pci", "kci", "plf", "klf",
    "J", "kJ", "MJ", "GJ", "Wh", "kWh", "cal", "kcal", "Btu", "BTU", "eV", "keV", "MeV", "GeV",
    "mW", "W", "kW", "MW", "GW", "hp", "kVA", "MVA",
    "Hz", "kHz", "MHz", "GHz", "rpm",
    "rad", "deg", "turn", "rev",
    "L", "mL", "gal",
    "acre", "hectare", "ha",
    "K", "degC", "degF", "delta_degC", "delta_degF", "degR",
    "uA", "mA", "A", "uV", "mV", "V", "kV",
    "pC", "nC", "uC", "mC", "C", "coulomb", "tesla", "siemens",
    "T", "mT", "uT", "nT", "S", "mS", "uS", "mWb", "Bq", "Gy", "Sv",
    "mohm", "ohm", "kohm", "Mohm", "pF", "nF", "uF", "mF", "F", "nH", "uH", "mH", "H",
    "Wb", "mol", "kmol", "mmol", "umol", "cd", "lm", "lx",
    "man_hour", "machine_hour", "shift", "RUB", "kRUB",
} | set(UNIT_ALIASES.keys())


@lru_cache(maxsize=1)
def get_ureg() -> pint.UnitRegistry:
    """Create and configure the singleton engineering Pint UnitRegistry."""
    ureg = pint.UnitRegistry(autoconvert_offset_to_baseunit=True)
    # Custom engineering & construction (ENiR + structural US/imperial) units
    ureg.define("tf = 1000 * kgf")
    ureg.define("daN = 10 * newton")
    ureg.define("cN = 0.01 * newton")
    for name, expr in (
        ("kip", "1000 * lbf"),
        ("ksi", "1000 * psi"),
        ("psf", "lbf / ft**2"),
        ("ksf", "1000 * lbf / ft**2"),
        ("pcf", "lbf / ft**3"),
        ("pci", "lbf / inch**3"),
        ("kci", "1000 * lbf / inch**3"),
        ("plf", "lbf / ft"),
        ("klf", "1000 * lbf / ft"),
    ):
        if name not in ureg:
            ureg.define(f"{name} = {expr}")
    ureg.define("man_hour = [labor]")
    ureg.define("machine_hour = [machine_time]")
    ureg.define("shift = 8 * hour")
    ureg.define("RUB = [currency]")
    ureg.define("kRUB = 1000 * RUB")
    ureg.define("rpm = 1 / minute")
    # Match PTC Mathcad / NIST tropical year definition for `yr` (365.24219878125 days = 31556925.9747 s)
    ureg.define("yr = 365.24219878125 * day")
    # Match PTC Mathcad / NIST international acre (43560 international ft^2 = 4046.8564224 m^2)
    ureg.define("acre = 43560 * ft ** 2")
    return ureg


def _snap_rational_exponent(exp_txt: str) -> str:
    """Snap rounded decimal unit exponents (e.g. '0.666667' -> '2/3') to exact low-denominator rationals."""
    s = exp_txt.strip()
    if "." not in s or "/" in s:
        return s
    try:
        dec_digits = len(s.split(".", 1)[1])
        if dec_digits < 4:
            return s
        val = float(s)
    except ValueError:
        return s
    if not math.isfinite(val):
        return s
    fr = Fraction(val).limit_denominator(24)
    if fr.denominator > 1 and abs(val - float(fr)) < 2e-5:
        return f"{fr.numerator}/{fr.denominator}"
    return s


def _is_terminating_decimal_denominator(den: int) -> bool:
    d = abs(int(den))
    if d <= 1:
        return True
    while d % 2 == 0:
        d //= 2
    while d % 5 == 0:
        d //= 5
    return d == 1


def normalize_unit_expr(unit_str: str) -> str:
    """Normalize Russian/engineering unit notation to a Pint-parsable expression."""
    if not unit_str or not unit_str.strip():
        return ""
    s = unit_str.strip()
    # Convert general Unicode superscript exponents (including negative/decimal like ⁰⋅⁵, ⁻¹⋅⁵, ⁰⋅⁶⁶⁶⁶⁶⁷, ⁴)
    _sup_map = str.maketrans("⁰¹²³⁴⁵⁶⁷⁸⁹⁻⁺", "0123456789-+")

    def _sup_repl(m: re.Match[str]) -> str:
        exp_txt = m.group(0).translate(_sup_map).replace("⋅", ".").replace("·", ".")
        if not exp_txt:
            return ""
        exp_txt = _snap_rational_exponent(exp_txt)
        return f"**({exp_txt})" if ("." in exp_txt or "/" in exp_txt or "-" in exp_txt or "+" in exp_txt) else f"**{exp_txt}"

    s = re.sub(r"[⁻⁺]?[⁰¹²³⁴⁵⁶⁷⁸⁹]+(?:[⋅·][⁰¹²³⁴⁵⁶⁷⁸⁹]+)?", _sup_repl, s)
    # Replace unicode multiplication/power symbols and Cyrillic compound units
    s = s.replace("·", "*").replace("⋅", "*").replace("×", "*")
    s = s.replace("−", "-").replace("–", "-")
    s = s.replace("^", "**")
    # Also snap rounded decimal exponents written as `**(0.666667)` or `**0.666667`
    s = re.sub(
        r"\*\*\s*\(\s*([+-]?\d+\.\d{4,})\s*\)",
        lambda m: f"**({_snap_rational_exponent(m.group(1))})",
        s,
    )
    s = re.sub(
        r"\*\*\s*([+-]?\d+\.\d{4,})(?![0-9/])",
        lambda m: f"**({_snap_rational_exponent(m.group(1))})",
        s,
    )
    # Distinguish temperature intervals (delta_degC/delta_degF) in compound units from absolute temperatures
    s = s.replace("Δ°F", "delta_degF").replace("Δ°C", "delta_degC")
    s = re.sub(r"^\s*/\s*°F", "1/delta_degF", s)
    s = re.sub(r"^\s*/\s*°C", "1/delta_degC", s)
    s = re.sub(r"/\s*°F", "/delta_degF", s)
    s = re.sub(r"/\s*°C", "/delta_degC", s)
    if "/" in s or "*" in s:
        s = s.replace("°F", "delta_degF").replace("°C", "delta_degC")
    else:
        s = s.replace("°F", "degF").replace("°C", "degC")
    s = s.replace("µ", "u").replace("μ", "u")
    s = s.replace("Ω", "ohm")

    # Handle Russian compound idioms before token replacement
    s = re.sub(r"об\s*/\s*мин", "rpm", s)
    s = re.sub(r"чел\.\s*-?\s*ч", "man_hour", s)
    s = re.sub(r"чел\s*-\s*ч", "man_hour", s)
    s = re.sub(r"маш\.\s*-?\s*ч", "machine_hour", s)
    s = re.sub(r"маш\s*-\s*ч", "machine_hour", s)
    s = re.sub(r"тыс\.\s*руб\.?", "kRUB", s)
    s = re.sub(r"руб\.?", "RUB", s)
    s = re.sub(r"кН\s*\*\s*м", "kN*m", s)
    s = re.sub(r"МН\s*\*\s*м", "MN*m", s)
    s = re.sub(r"(?<![кМГ])Н\s*\*\s*м", "N*m", s)
    s = re.sub(r"мм\s*\*\*\s*4", "mm**4", s)
    s = re.sub(r"см\s*\*\*\s*4", "cm**4", s)
    s = re.sub(r"мм\s*\*\*\s*3", "mm**3", s)
    s = re.sub(r"см\s*\*\*\s*3", "cm**3", s)
    s = re.sub(r"мм\s*\*\*\s*2", "mm**2", s)
    s = re.sub(r"см\s*\*\*\s*2", "cm**2", s)

    # Replace individual unit tokens safely (longest first, word boundaries)
    # Match Unicode word tokens
    def _replace_tok(match: re.Match[str]) -> str:
        tok = match.group(0)
        if tok == "in":
            return "inch"
        return UNIT_ALIASES.get(tok, tok)

    s = re.sub(r"[A-Za-zА-Яа-яЁёΑ-Ωα-ω°ΩµμΔ_]+", _replace_tok, s)
    return s


@lru_cache(maxsize=1024)
def parse_unit(unit_str: str) -> pint.Unit:
    """Parse an engineering unit string into a Pint Unit object."""
    ureg = get_ureg()
    norm = normalize_unit_expr(unit_str)
    if not norm:
        return ureg.dimensionless
    return ureg.parse_units(norm)


def make_quantity(value: Any, unit_str: str = "") -> pint.Quantity:
    """Create a Pint Quantity from numeric/array value and unit string."""
    ureg = get_ureg()
    if isinstance(value, pint.Quantity):
        return value.to(parse_unit(unit_str)) if unit_str else value
    unit = parse_unit(unit_str)
    return ureg.Quantity(value, unit)


@lru_cache(maxsize=1024)
def format_unit_short(unit: pint.Unit | str) -> str:
    """Format a Pint unit cleanly for engineering display (e.g. 'MPa', 'kN·m', 'mm⁴')."""
    if isinstance(unit, str):
        if not unit.strip() or unit.strip() == "dimensionless":
            return ""
        try:
            unit = parse_unit(unit)
        except Exception:
            return unit.strip()

    if unit == get_ureg().dimensionless:
        return ""

    # Preserve exact rational fractional powers (e.g. m^(2/3)) instead of rounded 6-digit decimals (`m⁰⋅⁶⁶⁶⁶⁶⁷`)
    # which lose Pint dimensionality equality on round-trip parsing.
    u_dict = getattr(unit, "_units", None)
    if u_dict:
        has_repeating_frac = False
        for pw in u_dict.values():
            pf = float(pw)
            if abs(pf - round(pf)) > 1e-9:
                fr = Fraction(pf).limit_denominator(24)
                if abs(pf - float(fr)) < 1e-6 and not _is_terminating_decimal_denominator(fr.denominator):
                    has_repeating_frac = True
                    break
        if has_repeating_frac:
            ureg = get_ureg()
            num_parts: list[str] = []
            den_parts: list[str] = []
            for uname, pw in u_dict.items():
                sym = PRETTY_UNIT_MAP.get(str(uname)) or f"{ureg.Unit(uname):~P}"
                pf = float(pw)
                abs_pf = abs(pf)
                if abs(abs_pf - 1.0) < 1e-9:
                    tok = sym
                elif abs(abs_pf - round(abs_pf)) < 1e-9:
                    tok = f"{sym}^{int(round(abs_pf))}"
                else:
                    fr = Fraction(abs_pf).limit_denominator(24)
                    if abs(abs_pf - float(fr)) < 1e-6 and fr.denominator > 1:
                        tok = f"{sym}^({fr.numerator}/{fr.denominator})"
                    else:
                        tok = f"{sym}^{abs_pf:g}"
                if pf >= 0:
                    num_parts.append(tok)
                else:
                    den_parts.append(tok)
            num_s = "·".join(num_parts) if num_parts else "1"
            if den_parts:
                den_s = "·".join(den_parts)
                return f"{num_s}/({den_s})" if len(den_parts) > 1 else f"{num_s}/{den_s}"
            return num_s

    # Use Pint compact format '~P' and polish symbols
    s = f"{unit:~P}"
    if s in ("", "dimensionless"):
        return ""
    s = s.replace("metric_ton", "t")
    s = s.replace("man_hour", "man·h")
    s = s.replace("machine_hour", "mach·h")
    s = s.replace("revolutions_per_minute", "rpm")
    s = s.replace(" / ", "/")
    s = s.replace(" * ", "·")
    return s


def unit_to_latex(unit: pint.Unit | str) -> str:
    """Convert a unit string or Pint Unit to clean LaTeX upright mathrm notation."""
    short = format_unit_short(unit)
    if not short:
        return ""
    sup_map = {
        "²": "^{2}",
        "³": "^{3}",
        "⁴": "^{4}",
        "⁻¹": "^{-1}",
        "⁻²": "^{-2}",
        "⁻³": "^{-3}",
        "⁻⁴": "^{-4}",
    }
    if "/" in short and short.count("/") == 1:
        num, den = short.split("/", 1)
        return rf"\frac{{{unit_to_latex(num)}}}{{{unit_to_latex(den)}}}"

    parts = [p.strip() for p in short.split("·") if p.strip()]
    latex_parts = []
    for part in parts:
        p = part
        exp = ""
        for k, v in sup_map.items():
            if p.endswith(k):
                p = p[: -len(k)]
                exp = v
                break
        if "**" in p:
            base, pw = p.split("**", 1)
            p = base
            exp = f"^{{{pw.strip('()')}}}"
        elif "^" in p:
            base, pw = p.split("^", 1)
            p = base
            exp = f"^{{{pw.strip('{}')}}}"
        p_clean = p.replace("_", r"\_")
        latex_parts.append(rf"\mathrm{{{p_clean}}}{exp}")
    return r"\cdot ".join(latex_parts)


def simplify_quantity(
    q: pint.Quantity,
    target_unit: str = "",
    *,
    si_base_default: bool = False,
    unit_system: str = "si",
    strict: bool = False,
) -> pint.Quantity:
    """Convert a quantity to target_unit or auto-simplify compound SI/USCS units."""
    ureg = get_ureg()
    if target_unit and target_unit.strip():
        tu = target_unit.strip()
        # In PTC Mathcad Prime, unitOverride `g` on an acceleration quantity means standard gravity (g_0), not gram.
        if tu == "g":
            try:
                if q.dimensionality == (ureg.m / ureg.s ** 2).dimensionality:
                    return q.to("standard_gravity")
            except Exception:
                pass
        try:
            u = parse_unit(target_unit)
        except Exception:
            if strict:
                raise ValueError(f"Unknown or invalid target unit '{target_unit}'.")
            u = None
        if u is not None:
            # Fast native Rust scalar conversion path when active (non-complex finite scalars).
            if (
                is_rust_units_available()
                and os.environ.get("OPENMATH_UNITS_BACKEND", "auto").strip().lower() != "pint"
                and isinstance(q.magnitude, (int, float))
                and not isinstance(q.magnitude, bool)
                and math.isfinite(float(q.magnitude))
            ):
                src_short = format_unit_short(q.units) or "1"
                try:
                    converted_mag = convert_units(float(q.magnitude), src_short, tu, backend="rust")
                    return ureg.Quantity(converted_mag, u)
                except Exception:
                    pass
            try:
                return q.to(u)
            except pint.DimensionalityError:
                # Temperature-interval conversion (e.g. `20 degC - 0 degC` = `20 delta_degC` converted to `degF` -> `36 delta_degF`,
                # never dividing by the offset unit `1 degF = 255.93 K` which would yield `0.078 °F`).
                u_str_t = str(u)
                is_offset_target = any(
                    tok in u_str_t for tok in ("degree_Celsius", "degree_Fahrenheit", "degC", "degF")
                )
                if q.dimensionality == ureg.K.dimensionality and is_offset_target:
                    if "Fahrenheit" in u_str_t or "degF" in u_str_t:
                        return q.to("delta_degF")
                    if "Celsius" in u_str_t or "degC" in u_str_t:
                        return q.to("delta_degC")
                if strict or is_offset_target:
                    raise
                # PTC Mathcad Prime partial unitOverride semantics (e.g. `mA` on `mA * V` = `W`):
                # scale by `u` and keep remaining base SI units (`mA * V` -> magnitude in `mA`, units `mA * V`).
                try:
                    u_q = ureg.Quantity(1.0, u)
                    if not u_q.dimensionless:
                        residual = (q / u_q).to_base_units()
                        return ureg.Quantity(residual.magnitude, u * residual.units)
                except Exception:
                    pass
                raise

    # Try reducing to clean compact units if dimensionless or base compound
    try:
        q_red = q.to_reduced_units()
    except Exception:
        q_red = q

    # Collapse mixed USCS linear/area load units (e.g. `inch * plf` -> `lbf`, `inch * klf` -> `kip`)
    u_str_red = str(q_red.units)
    if any(tok in u_str_red for tok in ("plf", "klf", "psf", "ksf")):
        try:
            dim_chk = q_red.dimensionality
            if dim_chk == ureg.N.dimensionality:
                q_red = q_red.to("kip" if "klf" in u_str_red or "ksf" in u_str_red else "lbf")
            elif dim_chk == ureg.Pa.dimensionality:
                q_red = q_red.to("ksi" if "ksf" in u_str_red else "psi")
            elif dim_chk == (ureg.N * ureg.m).dimensionality:
                q_red = q_red.to("kip * ft" if "klf" in u_str_red else "lbf * ft")
        except Exception:
            pass

    if q_red.dimensionless:
        return q_red.to(ureg.dimensionless)

    if si_base_default:
        usys = (unit_system or "si").lower()
        if usys in ("us", "uscs"):
            # Preserve reduced USCS units (ft, in, lbf, kip, psi, plf) instead of forcing meters/Newtons
            return q_red
        # Mathcad Prime without an explicit unitOverride outputs coherent SI base units
        try:
            return q_red.to_base_units()
        except Exception:
            return q_red

    # Smart engineering auto-unit mapping by dimensionality
    dim = q_red.dimensionality
    preferred = [
        (ureg.Pa.dimensionality, "Pa", [(1e9, "GPa"), (1e6, "MPa"), (1e3, "kPa"), (0, "Pa")]),
        (ureg.N.dimensionality, "N", [(1e6, "MN"), (1e3, "kN"), (0, "N")]),
        (ureg.W.dimensionality, "W", [(1e6, "MW"), (1e3, "kW"), (0, "W")]),
        (ureg.J.dimensionality, "J", [(1e6, "MJ"), (1e3, "kJ"), (0, "J")]),
    ]
    for target_dim, base_u, tiers in preferred:
        if dim == target_dim:
            try:
                base_q = q_red.to(base_u)
                mag = abs(float(base_q.magnitude)) if not hasattr(base_q.magnitude, "__len__") else None
                if mag is not None and math.isfinite(mag) and mag > 0:
                    for threshold, u_name in tiers:
                        if mag >= threshold:
                            return base_q.to(u_name)
                return base_q
            except Exception:
                pass
    return q_red
