"""Snow and wind climatic loads per SP 20.13330.2016 (Russian Federation) with Pint units.

Provides:
- All 8 snow regions (I..VIII) per SP 20.13330 Table 10.1 (`Sg` in kPa)
- All 8 wind regions (Ia, I..VII) per SP 20.13330 Table 11.1 (`w0` in kPa)
- Terrain height factor `k(z_e)` for terrain categories A, B, C (Table 11.2, linear interpolation)
- Major Russian cities climatic load catalog (`sp20_city_loads`)

Zero external or GPL dependencies.
"""

from __future__ import annotations

from typing import Any

import pint

from openmath.units import get_ureg

# SP 20.13330.2016 Table 10.1: characteristic ground snow weight Sg [kPa]
_SNOW_REGIONS_KPA: dict[str, float] = {
    "I": 0.50,
    "II": 1.00,
    "III": 1.50,
    "IV": 2.00,
    "V": 2.50,
    "VI": 3.00,
    "VII": 3.50,
    "VIII": 4.00,
}

_SNOW_ALIASES: dict[str, str] = {
    "1": "I", "i": "I", "р1": "I",
    "2": "II", "ii": "II", "р2": "II",
    "3": "III", "iii": "III", "р3": "III",
    "4": "IV", "iv": "IV", "р4": "IV",
    "5": "V", "v": "V", "р5": "V",
    "6": "VI", "vi": "VI", "р6": "VI",
    "7": "VII", "vii": "VII", "р7": "VII",
    "8": "VIII", "viii": "VIII", "р8": "VIII",
}

# SP 20.13330.2016 Table 11.1: normative wind pressure w0 [kPa]
_WIND_REGIONS_KPA: dict[str, float] = {
    "Ia": 0.17,
    "I": 0.23,
    "II": 0.30,
    "III": 0.38,
    "IV": 0.48,
    "V": 0.60,
    "VI": 0.73,
    "VII": 0.85,
}

_WIND_ALIASES: dict[str, str] = {
    "0": "Ia", "ia": "Ia", "iа": "Ia", "1a": "Ia", "1а": "Ia",
    "1": "I", "i": "I",
    "2": "II", "ii": "II",
    "3": "III", "iii": "III",
    "4": "IV", "iv": "IV",
    "5": "V", "v": "V",
    "6": "VI", "vi": "VI",
    "7": "VII", "vii": "VII",
}

# SP 20.13330.2016 Table 11.2: height factor k(z_e) for terrain types A, B, C
_WIND_Z_GRID_M: tuple[float, ...] = (
    5.0, 10.0, 20.0, 40.0, 60.0, 80.0, 100.0, 150.0, 200.0, 250.0, 300.0, 350.0
)
_WIND_K_TABLE: dict[str, tuple[float, ...]] = {
    "A": (0.75, 1.00, 1.25, 1.50, 1.70, 1.85, 2.00, 2.25, 2.45, 2.65, 2.75, 2.75),
    "B": (0.50, 0.65, 0.85, 1.10, 1.30, 1.45, 1.60, 1.90, 2.10, 2.30, 2.50, 2.75),
    "C": (0.40, 0.40, 0.55, 0.80, 1.00, 1.15, 1.25, 1.55, 1.80, 2.00, 2.20, 2.35),
}

# Major Russian cities: (snow_region, wind_region) per SP 20.13330 Appendix E maps
_CITY_TABLE: dict[str, tuple[str, str]] = {
    "moscow": ("III", "I"),
    "saint_petersburg": ("III", "II"),
    "kazan": ("IV", "II"),
    "yekaterinburg": ("III", "II"),
    "novosibirsk": ("IV", "III"),
    "krasnodar": ("II", "III"),
    "sochi": ("I", "III"),
    "nizhny_novgorod": ("IV", "I"),
    "samara": ("IV", "III"),
    "rostov_on_don": ("II", "III"),
    "ufa": ("V", "II"),
    "perm": ("V", "II"),
    "krasnoyarsk": ("III", "II"),
    "vladivostok": ("II", "IV"),
    "murmansk": ("V", "IV"),
    "arkhangelsk": ("V", "III"),
    "yakutsk": ("II", "I"),
    "voronezh": ("III", "II"),
    "volgograd": ("II", "III"),
    "chelyabinsk": ("III", "II"),
    "omsk": ("III", "III"),
    "kaliningrad": ("II", "III"),
    "tyumen": ("III", "II"),
    "khabarovsk": ("III", "III"),
}

_CITY_ALIASES: dict[str, str] = {
    "москва": "moscow", "moscow": "moscow", "msk": "moscow",
    "санкт-петербург": "saint_petersburg", "санктпетербург": "saint_petersburg",
    "спб": "saint_petersburg", "петербург": "saint_petersburg",
    "spb": "saint_petersburg", "saintpetersburg": "saint_petersburg", "st_petersburg": "saint_petersburg",
    "казань": "kazan", "kazan": "kazan",
    "екатеринбург": "yekaterinburg", "екб": "yekaterinburg", "yekaterinburg": "yekaterinburg", "ekaterinburg": "yekaterinburg",
    "новосибирск": "novosibirsk", "нск": "novosibirsk", "novosibirsk": "novosibirsk",
    "краснодар": "krasnodar", "krasnodar": "krasnodar",
    "сочи": "sochi", "sochi": "sochi",
    "нижнийновгород": "nizhny_novgorod", "нижний_новгород": "nizhny_novgorod", "nizhnynovgorod": "nizhny_novgorod",
    "самара": "samara", "samara": "samara",
    "ростовнадону": "rostov_on_don", "ростов-на-дону": "rostov_on_don", "ростов": "rostov_on_don", "rostov": "rostov_on_don",
    "уфа": "ufa", "ufa": "ufa",
    "пермь": "perm", "perm": "perm",
    "красноярск": "krasnoyarsk", "krasnoyarsk": "krasnoyarsk",
    "владивосток": "vladivostok", "vladivostok": "vladivostok",
    "мурманск": "murmansk", "murmansk": "murmansk",
    "архангельск": "arkhangelsk", "arkhangelsk": "arkhangelsk",
    "якутск": "yakutsk", "yakutsk": "yakutsk",
    "воронеж": "voronezh", "voronezh": "voronezh",
    "волгоград": "volgograd", "volgograd": "volgograd",
    "челябинск": "chelyabinsk", "chelyabinsk": "chelyabinsk",
    "омск": "omsk", "omsk": "omsk",
    "калининград": "kaliningrad", "kaliningrad": "kaliningrad",
    "тюмень": "tyumen", "tyumen": "tyumen",
    "хабаровск": "khabarovsk", "khabarovsk": "khabarovsk",
}


def _to_float(val: Any) -> float:
    if isinstance(val, pint.Quantity):
        return float(val.to_base_units().magnitude)
    return float(val)


def _to_meters(val: Any) -> float:
    if isinstance(val, pint.Quantity):
        return float(val.to("m").magnitude)
    return float(val)


def _norm_snow_region(region: Any) -> str:
    if isinstance(region, pint.Quantity):
        region = region.magnitude
    if isinstance(region, float) and region.is_integer():
        raw = str(int(region))
    else:
        raw = str(region).strip().lower().replace(" ", "")
    key = _SNOW_ALIASES.get(raw)
    if key is None:
        raise KeyError(
            f"SP 20.13330 snow region '{region}' not found. Expected I..VIII or 1..8."
        )
    return key


def _norm_wind_region(region: Any) -> str:
    if isinstance(region, pint.Quantity):
        region = region.magnitude
    if isinstance(region, float) and region.is_integer():
        raw = str(int(region))
    else:
        raw = str(region).strip().lower().replace(" ", "")
    key = _WIND_ALIASES.get(raw)
    if key is None:
        raise KeyError(
            f"SP 20.13330 wind region '{region}' not found. Expected Ia, I..VII or 0..7."
        )
    return key


def _norm_terrain(terrain: Any) -> str:
    raw = str(terrain).strip().upper()
    mapping = {"A": "A", "А": "A", "B": "B", "В": "B", "Б": "B", "C": "C", "С": "C"}
    key = mapping.get(raw)
    if key is None:
        raise KeyError(f"SP 20.13330 terrain type '{terrain}' invalid. Expected 'A', 'B', or 'C'.")
    return key


def sp20_wind_k(z_e: Any, terrain: str = "B") -> float:
    """Return SP 20.13330 Table 11.2 wind height factor k(z_e) with linear interpolation."""
    z = _to_meters(z_e)
    if z < 0:
        raise ValueError("Equivalent height z_e must be non-negative.")
    t_key = _norm_terrain(terrain)
    vals = _WIND_K_TABLE[t_key]
    if z <= _WIND_Z_GRID_M[0]:
        return vals[0]
    if z >= _WIND_Z_GRID_M[-1]:
        return vals[-1]
    for i in range(len(_WIND_Z_GRID_M) - 1):
        z0, z1 = _WIND_Z_GRID_M[i], _WIND_Z_GRID_M[i + 1]
        if z0 <= z <= z1:
            frac = (z - z0) / (z1 - z0)
            return round(vals[i] + frac * (vals[i + 1] - vals[i]), 6)
    return vals[-1]


def sp20_snow_load(
    region: Any,
    mu: Any = 1.0,
    c_e: Any = 1.0,
    c_t: Any = 1.0,
    gamma_f: Any = 1.4,
) -> pint.Quantity:
    """Compute design (or normative when gamma_f=1.0) snow load per SP 20.13330.2016 [kPa].

    Formula: ``S = gamma_f * c_e * c_t * mu * S_g`` (Section 10.1–10.2, Table 10.1).
    """
    reg_key = _norm_snow_region(region)
    sg = _SNOW_REGIONS_KPA[reg_key]
    val = _to_float(gamma_f) * _to_float(c_e) * _to_float(c_t) * _to_float(mu) * sg
    return get_ureg().Quantity(val, "kPa")


def sp20_wind_load(
    region: Any,
    z_e: Any = 10.0,
    terrain: str = "B",
    c_aero: Any = 0.8,
    gamma_f: Any = 1.4,
) -> pint.Quantity:
    """Compute mean component of design wind pressure per SP 20.13330.2016 [kPa].

    Formula: ``w = gamma_f * w_0 * k(z_e) * c_aero`` (Section 11.1.4, Tables 11.1 & 11.2).
    """
    reg_key = _norm_wind_region(region)
    w0 = _WIND_REGIONS_KPA[reg_key]
    k_z = sp20_wind_k(z_e, terrain=terrain)
    val = _to_float(gamma_f) * w0 * k_z * _to_float(c_aero)
    return get_ureg().Quantity(val, "kPa")


def sp20_city_loads(city: Any, prop: str = "Sg") -> pint.Quantity | str:
    """Look up SP 20.13330 snow and wind climatic data for major Russian cities.

    Properties:
    - ``Sg`` (characteristic ground snow load [kPa])
    - ``S_design`` (design flat-roof snow load 1.4 * Sg [kPa])
    - ``w0`` (characteristic wind pressure [kPa])
    - ``snow_region`` (Roman numeral I..VIII)
    - ``wind_region`` (Ia, I..VII)
    """
    raw = str(city).strip().lower().replace(" ", "").replace("-", "_")
    canonical = _CITY_ALIASES.get(raw) or _CITY_ALIASES.get(str(city).strip().lower().replace(" ", ""))
    if canonical is None:
        raise KeyError(
            f"City '{city}' not found in SP 20.13330 catalog. "
            f"Available: {', '.join(sorted(_CITY_TABLE.keys()))} (RU/EN)."
        )
    snow_reg, wind_reg = _CITY_TABLE[canonical]
    p = str(prop).strip().lower()
    ureg = get_ureg()
    if p in ("sg", "s_g", "snow", "s0"):
        return ureg.Quantity(_SNOW_REGIONS_KPA[snow_reg], "kPa")
    if p in ("s_design", "sd", "s"):
        return ureg.Quantity(1.4 * _SNOW_REGIONS_KPA[snow_reg], "kPa")
    if p in ("w0", "w_0", "wind"):
        return ureg.Quantity(_WIND_REGIONS_KPA[wind_reg], "kPa")
    if p in ("snow_region", "snow_zone"):
        return snow_reg
    if p in ("wind_region", "wind_zone"):
        return wind_reg
    raise KeyError(
        f"Unknown sp20_city_loads property '{prop}'. Expected 'Sg', 'S_design', 'w0', 'snow_region', or 'wind_region'."
    )
