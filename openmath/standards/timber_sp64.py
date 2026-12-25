"""Timber structural design resistances per SP 64.13330.2017 (Tables 3 & 4) with Pint units.

Zero external or GPL dependencies.
"""

from __future__ import annotations

from typing import Any

import pint

from openmath.units import get_ureg

# SP 64.13330.2017 Table 3 (pine/spruce) & Table 4 (larch multiplier 1.2) + GL24h glulam:
# Ru (bending), Rc (compression ||), Rt (tension ||), Rsk (shear ||), Rcm90 (bearing perp) [MPa]
# E0 [GPa]; rho [kg/m^3]
_TIMBER_TABLE: dict[str, dict[str, float]] = {
    "pine_1":   {"Ru": 14.0, "Rc": 14.0, "Rt": 10.0, "Rsk": 1.80, "Rcm90": 1.80, "E0": 10.0, "rho": 500.0},
    "pine_2":   {"Ru": 13.0, "Rc": 13.0, "Rt": 7.0,  "Rsk": 1.60, "Rcm90": 1.80, "E0": 10.0, "rho": 500.0},
    "pine_3":   {"Ru": 8.5,  "Rc": 8.5,  "Rt": 4.5,  "Rsk": 1.50, "Rcm90": 1.80, "E0": 10.0, "rho": 500.0},
    "larch_1":  {"Ru": 16.8, "Rc": 16.8, "Rt": 12.0, "Rsk": 2.16, "Rcm90": 2.16, "E0": 11.0, "rho": 650.0},
    "larch_2":  {"Ru": 15.6, "Rc": 15.6, "Rt": 8.4,  "Rsk": 1.92, "Rcm90": 2.16, "E0": 11.0, "rho": 650.0},
    "larch_3":  {"Ru": 10.2, "Rc": 10.2, "Rt": 5.4,  "Rsk": 1.80, "Rcm90": 2.16, "E0": 11.0, "rho": 650.0},
    "glulam_1": {"Ru": 15.0, "Rc": 15.0, "Rt": 10.5, "Rsk": 1.80, "Rcm90": 2.00, "E0": 11.5, "rho": 520.0},
}

_TIMBER_ALIASES: dict[str, str] = {
    "1": "pine_1",
    "сорт1": "pine_1",
    "сосна1": "pine_1",
    "сосна_1": "pine_1",
    "ель1": "pine_1",
    "ель_1": "pine_1",
    "pine1": "pine_1",
    "pine_1": "pine_1",
    "spruce1": "pine_1",
    "spruce_1": "pine_1",
    "c24": "pine_1",
    "2": "pine_2",
    "сорт2": "pine_2",
    "сосна2": "pine_2",
    "сосна_2": "pine_2",
    "ель2": "pine_2",
    "ель_2": "pine_2",
    "pine2": "pine_2",
    "pine_2": "pine_2",
    "spruce2": "pine_2",
    "spruce_2": "pine_2",
    "c22": "pine_2",
    "3": "pine_3",
    "сорт3": "pine_3",
    "сосна3": "pine_3",
    "сосна_3": "pine_3",
    "ель3": "pine_3",
    "ель_3": "pine_3",
    "pine3": "pine_3",
    "pine_3": "pine_3",
    "spruce3": "pine_3",
    "spruce_3": "pine_3",
    "c16": "pine_3",
    "лиственница1": "larch_1",
    "лиственница_1": "larch_1",
    "larch1": "larch_1",
    "larch_1": "larch_1",
    "лиственница2": "larch_2",
    "лиственница_2": "larch_2",
    "larch2": "larch_2",
    "larch_2": "larch_2",
    "лиственница3": "larch_3",
    "лиственница_3": "larch_3",
    "larch3": "larch_3",
    "larch_3": "larch_3",
    "кдк1": "glulam_1",
    "кдк_1": "glulam_1",
    "glulam1": "glulam_1",
    "glulam_1": "glulam_1",
    "gl24h": "glulam_1",
}

_TIMBER_UNITS: dict[str, str] = {
    "Ru": "MPa",
    "Rc": "MPa",
    "Rt": "MPa",
    "Rsk": "MPa",
    "Rcm90": "MPa",
    "E0": "GPa",
    "rho": "kg / m**3",
}


def sp64_timber(grade: Any, prop: str = "Ru") -> pint.Quantity:
    """Return SP 64.13330.2017 timber design property with Pint units.

    Grades: ``pine_1``/``сосна_1``/``1``, ``pine_2``/``сосна_2``/``2``, ``pine_3``/``сосна_3``/``3``,
    ``larch_1``..``larch_3``/``лиственница_1``..``3``, ``glulam_1``/``GL24h``.
    Properties: ``Ru``, ``Rc``, ``Rt``, ``Rsk``, ``Rcm90`` [MPa], ``E0`` [GPa], ``rho`` [kg/m^3].
    """
    if isinstance(grade, pint.Quantity):
        grade = grade.magnitude
    if isinstance(grade, float) and grade.is_integer():
        raw = str(int(grade))
    else:
        raw = str(grade).strip().lower().replace(" ", "").replace("-", "_")

    canonical = _TIMBER_ALIASES.get(raw)
    if canonical is None:
        raise KeyError(
            f"SP 64.13330 timber grade '{grade}' not found. "
            f"Available: {', '.join(_TIMBER_TABLE.keys())} (or 'сосна_1', 'лиственница_2', '1'..'3', 'GL24h')"
        )

    row = _TIMBER_TABLE[canonical]
    p_s = str(prop).strip()
    if p_s in row:
        key = p_s
    elif p_s.lower() == "e":
        key = "E0"
    else:
        key = next((k for k in row if k.lower() == p_s.lower()), None)
        if key is None:
            raise KeyError(
                f"SP 64.13330 timber '{canonical}': unknown property '{prop}'. Available: {', '.join(row.keys())}"
            )
    return get_ureg().Quantity(row[key], _TIMBER_UNITS[key])
