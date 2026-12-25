"""Open engineering structural materials library (steels, Al, Ti, Cu, polymers) with Pint units."""

from __future__ import annotations

from typing import Any

from openmath.units import get_ureg

# Properties:
# E [GPa], G [GPa], nu [-], rho [kg/m^3], Rp02 [MPa], Rm [MPa],
# alpha_t [1/K], lambda_t [W/(m*K)], cp [J/(kg*K)]
_MATERIALS: dict[str, dict[str, float]] = {
    "St3": {
        "E": 206.0, "G": 79.0, "nu": 0.30, "rho": 7850.0,
        "Rp02": 245.0, "Rm": 370.0, "alpha_t": 12.0e-6, "lambda_t": 50.0, "cp": 470.0,
    },
    "S235": {
        "E": 210.0, "G": 81.0, "nu": 0.30, "rho": 7850.0,
        "Rp02": 235.0, "Rm": 360.0, "alpha_t": 12.0e-6, "lambda_t": 50.0, "cp": 470.0,
    },
    "S355": {
        "E": 210.0, "G": 81.0, "nu": 0.30, "rho": 7850.0,
        "Rp02": 355.0, "Rm": 510.0, "alpha_t": 12.0e-6, "lambda_t": 45.0, "cp": 470.0,
    },
    "45": {
        "E": 210.0, "G": 81.0, "nu": 0.30, "rho": 7850.0,
        "Rp02": 355.0, "Rm": 600.0, "alpha_t": 11.5e-6, "lambda_t": 48.0, "cp": 470.0,
    },
    "40X": {
        "E": 212.0, "G": 81.5, "nu": 0.30, "rho": 7850.0,
        "Rp02": 785.0, "Rm": 980.0, "alpha_t": 11.5e-6, "lambda_t": 44.0, "cp": 470.0,
    },
    "AISI_304": {
        "E": 193.0, "G": 77.0, "nu": 0.29, "rho": 7900.0,
        "Rp02": 215.0, "Rm": 505.0, "alpha_t": 17.3e-6, "lambda_t": 16.2, "cp": 500.0,
    },
    "AISI_316L": {
        "E": 193.0, "G": 77.0, "nu": 0.29, "rho": 8000.0,
        "Rp02": 205.0, "Rm": 485.0, "alpha_t": 16.0e-6, "lambda_t": 16.3, "cp": 500.0,
    },
    "AISI_4140": {
        "E": 205.0, "G": 80.0, "nu": 0.29, "rho": 7850.0,
        "Rp02": 655.0, "Rm": 850.0, "alpha_t": 12.2e-6, "lambda_t": 42.6, "cp": 473.0,
    },
    "AMg6": {
        "E": 71.0, "G": 27.0, "nu": 0.33, "rho": 2640.0,
        "Rp02": 160.0, "Rm": 315.0, "alpha_t": 24.7e-6, "lambda_t": 122.0, "cp": 920.0,
    },
    "D16T": {
        "E": 72.0, "G": 27.5, "nu": 0.33, "rho": 2780.0,
        "Rp02": 295.0, "Rm": 430.0, "alpha_t": 22.9e-6, "lambda_t": 130.0, "cp": 920.0,
    },
    "6061-T6": {
        "E": 68.9, "G": 26.0, "nu": 0.33, "rho": 2700.0,
        "Rp02": 276.0, "Rm": 310.0, "alpha_t": 23.6e-6, "lambda_t": 167.0, "cp": 896.0,
    },
    "7075-T6": {
        "E": 71.7, "G": 26.9, "nu": 0.33, "rho": 2810.0,
        "Rp02": 503.0, "Rm": 572.0, "alpha_t": 23.4e-6, "lambda_t": 130.0, "cp": 960.0,
    },
    "VT6": {
        "E": 114.0, "G": 44.0, "nu": 0.34, "rho": 4430.0,
        "Rp02": 880.0, "Rm": 950.0, "alpha_t": 8.6e-6, "lambda_t": 6.7, "cp": 526.0,
    },
    "Copper": {
        "E": 117.0, "G": 44.0, "nu": 0.34, "rho": 8960.0,
        "Rp02": 70.0, "Rm": 220.0, "alpha_t": 16.5e-6, "lambda_t": 398.0, "cp": 385.0,
    },
    "Brass_L63": {
        "E": 100.0, "G": 37.0, "nu": 0.35, "rho": 8440.0,
        "Rp02": 120.0, "Rm": 330.0, "alpha_t": 19.5e-6, "lambda_t": 115.0, "cp": 380.0,
    },
    "PA6": {
        "E": 2.8, "G": 1.0, "nu": 0.39, "rho": 1140.0,
        "Rp02": 55.0, "Rm": 75.0, "alpha_t": 80.0e-6, "lambda_t": 0.25, "cp": 1700.0,
    },
    "PTFE": {
        "E": 0.5, "G": 0.17, "nu": 0.46, "rho": 2200.0,
        "Rp02": 12.0, "Rm": 25.0, "alpha_t": 120.0e-6, "lambda_t": 0.25, "cp": 1050.0,
    },
    "PEEK": {
        "E": 3.6, "G": 1.3, "nu": 0.38, "rho": 1320.0,
        "Rp02": 90.0, "Rm": 100.0, "alpha_t": 47.0e-6, "lambda_t": 0.25, "cp": 1340.0,
    },
}

_MATERIAL_ALIASES: dict[str, str] = {
    "ст3": "St3",
    "st3": "St3",
    "s235": "S235",
    "с235": "S235",
    "s355": "S355",
    "с355": "S355",
    "45": "45",
    "сталь45": "45",
    "40х": "40X",
    "40x": "40X",
    "40kh": "40X",
    "aisi304": "AISI_304",
    "aisi_304": "AISI_304",
    "304": "AISI_304",
    "12х18н10т": "AISI_304",
    "aisi316l": "AISI_316L",
    "aisi_316l": "AISI_316L",
    "316l": "AISI_316L",
    "aisi4140": "AISI_4140",
    "aisi_4140": "AISI_4140",
    "4140": "AISI_4140",
    "амг6": "AMg6",
    "amg6": "AMg6",
    "д16т": "D16T",
    "d16t": "D16T",
    "6061-t6": "6061-T6",
    "6061t6": "6061-T6",
    "6061": "6061-T6",
    "7075-t6": "7075-T6",
    "7075t6": "7075-T6",
    "7075": "7075-T6",
    "вт6": "VT6",
    "vt6": "VT6",
    "ti-6al-4v": "VT6",
    "ti6al4v": "VT6",
    "медь": "Copper",
    "медьм1": "Copper",
    "copper": "Copper",
    "cu": "Copper",
    "латунь": "Brass_L63",
    "л63": "Brass_L63",
    "brass": "Brass_L63",
    "па6": "PA6",
    "pa6": "PA6",
    "капролон": "PA6",
    "полиамид": "PA6",
    "фторопласт": "PTFE",
    "ф4": "PTFE",
    "ptfe": "PTFE",
    "peek": "PEEK",
}

_MATERIAL_UNITS: dict[str, str] = {
    "E": "GPa",
    "G": "GPa",
    "nu": "",
    "rho": "kg / m**3",
    "Rp02": "MPa",
    "Rm": "MPa",
    "alpha_t": "1 / K",
    "lambda_t": "W / (m * K)",
    "cp": "J / (kg * K)",
}

_MAT_PROP_ALIASES: dict[str, str] = {
    "k": "lambda_t",
    "lambda": "lambda_t",
    "fy": "Rp02",
    "sy": "Rp02",
    "fu": "Rm",
    "su": "Rm",
    "alpha": "alpha_t",
}


def material_prop(name: Any, prop: str = "E") -> Any:
    """Return physical/mechanical property of an engineering material with Pint units."""
    raw_key = str(name).strip().lower().replace(" ", "")
    canonical = _MATERIAL_ALIASES.get(raw_key)
    if canonical is None:
        # Try exact case-insensitive match against keys
        canonical = next((k for k in _MATERIALS if k.lower() == raw_key), None)
    if canonical is None:
        raise KeyError(
            f"Unknown material '{name}'. Available: {', '.join(_MATERIALS.keys())}"
        )

    row = _MATERIALS[canonical]
    p_key = _MAT_PROP_ALIASES.get(str(prop).strip().lower(), str(prop).strip())
    matched = next((k for k in row if k.lower() == p_key.lower()), None)
    if matched is None:
        raise KeyError(
            f"Material '{canonical}': unknown property '{prop}'. Available: {', '.join(row.keys())}"
        )
    val = row[matched]
    u = _MATERIAL_UNITS.get(matched, "")
    return get_ureg().Quantity(val, u) if u else float(val)
