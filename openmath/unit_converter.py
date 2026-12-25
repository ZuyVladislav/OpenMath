"""Engineering unit converter & unit catalog for CLI (`openmath units`) and REST (`/api/units/*`).

Supports SI, GOST Russian aliases, and USCS/imperial compound units via Pint.
"""

from __future__ import annotations

import math
import re
from typing import Any

import pint

from openmath.units import UNIT_ALIASES, format_unit_short, get_ureg, unit_to_latex

_NUM_UNIT_RE = re.compile(
    r"^\s*([+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?)\s*(.*?)\s*$"
)

# Extra engineering & USCS aliases on top of openmath.units.UNIT_ALIASES
_EXTRA_ALIASES: dict[str, str] = {
    "°C": "degC",
    "°F": "degF",
    "C": "degC",
    "F": "degF",
    "м3/ч": "m**3/hour",
    "м³/ч": "m**3/hour",
    "л/с": "L/s",
    "л/мин": "L/min",
    "об/мин": "rpm",
    "кгс/см2": "kgf/cm**2",
    "кгс/см^2": "kgf/cm**2",
    "кгс/мм2": "kgf/mm**2",
    "тс/м2": "tf/m**2",
    "кВт*ч": "kWh",
    "psi": "psi",
    "ksi": "ksi",
    "lbf": "lbf",
    "ft": "ft",
    "in": "inch",
    "inch": "inch",
    "hp": "horsepower",
    "cfm": "ft**3/min",
    "gpm": "gallon/min",
}

UNITS_CATALOG: list[dict[str, Any]] = [
    {"category": "Длина / Length", "units": ["mm", "cm", "m", "km", "um", "inch", "ft", "mile"]},
    {"category": "Площадь / Area", "units": ["mm^2", "cm^2", "m^2", "inch^2", "ft^2"]},
    {"category": "Объем и момент сопротивления / Volume", "units": ["mm^3", "cm^3", "m^3", "L", "mL", "gallon"]},
    {"category": "Момент инерции / Second Moment", "units": ["mm^4", "cm^4", "m^4", "inch^4"]},
    {"category": "Масса / Mass", "units": ["mg", "g", "kg", "metric_ton", "lb"]},
    {"category": "Сила / Force", "units": ["N", "kN", "MN", "kgf", "tf", "lbf"]},
    {"category": "Давление и напряжение / Pressure & Stress", "units": ["Pa", "kPa", "MPa", "GPa", "bar", "atm", "kgf/cm^2", "psi", "ksi", "mmHg"]},
    {"category": "Момент и энергия / Torque & Energy", "units": ["N*m", "kN*m", "J", "kJ", "MJ", "kWh", "BTU"]},
    {"category": "Мощность / Power", "units": ["W", "kW", "MW", "horsepower"]},
    {"category": "Скорость и расход / Velocity & Flow", "units": ["m/s", "km/h", "m^3/h", "m^3/s", "L/s", "L/min", "ft^3/min"]},
    {"category": "Частота и угол / Frequency & Angle", "units": ["Hz", "kHz", "MHz", "rpm", "rad/s", "deg", "rad"]},
    {"category": "Температура / Temperature", "units": ["K", "degC", "degF"]},
    {"category": "Электротехника / Electrical", "units": ["V", "kV", "A", "mA", "ohm", "kohm", "H", "mH", "uH", "F", "uF", "nF"]},
]


def _normalize_unit_str(unit_raw: str) -> str:
    s = (unit_raw or "").strip()
    if not s:
        return ""
    s = s.replace("·", "*").replace("×", "*").replace("²", "**2").replace("³", "**3").replace("⁴", "**4")
    s = s.replace("^", "**")

    # Apply exact multi-token aliases first
    if s in _EXTRA_ALIASES:
        return _EXTRA_ALIASES[s]
    if s in UNIT_ALIASES:
        return UNIT_ALIASES[s]

    # Replace Russian / custom unit tokens safely on identifier boundaries
    merged = {**UNIT_ALIASES, **_EXTRA_ALIASES}
    # Sort longer keys first so 'кН' matches before 'Н', 'МПа' before 'Па'
    for src in sorted(merged.keys(), key=len, reverse=True):
        if any(ord(ch) > 127 for ch in src) or src in ("cfm", "gpm", "in"):
            pattern = rf"(?<![A-Za-zА-Яа-яЁё_]){re.escape(src)}(?![A-Za-zА-Яа-яЁё_])"
            s = re.sub(pattern, merged[src], s)
    return s


def _parse_input_quantity(expr: str) -> pint.Quantity:
    ureg = get_ureg()
    raw = (expr or "").strip()
    if not raw:
        raise ValueError("Input expression must not be empty.")

    m = _NUM_UNIT_RE.match(raw)
    if m:
        val = float(m.group(1))
        unit_part = _normalize_unit_str(m.group(2))
        if not unit_part:
            return ureg.Quantity(val, "dimensionless")
        return ureg.Quantity(val, unit_part)

    # Fallback: parse compound expression directly
    norm = _normalize_unit_str(raw)
    parsed = ureg.parse_expression(norm)
    if isinstance(parsed, pint.Quantity):
        return parsed
    return ureg.Quantity(float(parsed), "dimensionless")


def convert_unit_expression(expr: str, target_unit: str) -> dict[str, Any]:
    """Convert an engineering quantity expression (e.g. '150 kPa', '2500 кгс/см2', '100 degC') to ``target_unit``."""
    ureg = get_ureg()
    src_qty = _parse_input_quantity(expr)
    dst_norm = _normalize_unit_str(target_unit)
    if not dst_norm:
        raise ValueError("Target unit (--to) must not be empty.")

    try:
        dst_qty = src_qty.to(dst_norm)
    except pint.errors.DimensionalityError as exc:
        raise ValueError(
            f"Incompatible units: cannot convert '{expr}' ({src_qty.dimensionality}) "
            f"to '{target_unit}' ({ureg.Unit(dst_norm).dimensionality})."
        ) from exc
    except Exception as exc:
        raise ValueError(f"Unit conversion failed for '{expr}' -> '{target_unit}': {exc}") from exc

    mag = float(dst_qty.magnitude)
    if not math.isfinite(mag):
        raise ValueError("Conversion produced non-finite result.")

    short_u = format_unit_short(dst_qty.units)
    disp_val = f"{mag:.6g}"
    u_tex = unit_to_latex(short_u) if short_u else ""
    latex_str = f"{disp_val}\\,{u_tex}" if u_tex else disp_val

    return {
        "ok": True,
        "input_expr": expr,
        "input_value": float(src_qty.magnitude),
        "input_unit": format_unit_short(src_qty.units),
        "target_unit": target_unit,
        "value": mag,
        "display_value": disp_val,
        "unit": short_u,
        "latex": latex_str,
        "dimensionality": str(dst_qty.dimensionality),
    }


def get_units_catalog() -> list[dict[str, Any]]:
    """Return categorized engineering unit catalog for UI/CLI/REST discovery."""
    return UNITS_CATALOG
