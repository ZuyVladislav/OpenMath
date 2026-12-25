"""EN 1993-1-1 (Eurocode 3) structural steel profiles (IPE, HEA, HEB) and steel grades with Pint units."""

from __future__ import annotations

from typing import Any

import pint

from openmath.units import get_ureg

# EN 10365 / Euronorm 19-57 IPE beams:
# h, b, tw, tf, r [mm]; A [cm^2]; m [kg/m]; Iy, Iz [cm^4]; Wy (Wely), Wply, Wz (Welz) [cm^3]; iy [cm]
_IPE_PROFILES: dict[str, dict[str, float]] = {
    "80":  {"h": 80,  "b": 46,  "tw": 3.8,  "tf": 5.2,  "r": 5,  "A": 7.64,  "m": 6.0,   "Iy": 80.1,    "Wy": 20.0,   "Wply": 23.2,   "iy": 3.24, "Iz": 8.49,   "Wz": 3.69},
    "100": {"h": 100, "b": 55,  "tw": 4.1,  "tf": 5.7,  "r": 7,  "A": 10.3,  "m": 8.1,   "Iy": 171.0,   "Wy": 34.2,   "Wply": 39.4,   "iy": 4.07, "Iz": 15.9,   "Wz": 5.79},
    "120": {"h": 120, "b": 64,  "tw": 4.4,  "tf": 6.3,  "r": 7,  "A": 13.2,  "m": 10.4,  "Iy": 318.0,   "Wy": 53.0,   "Wply": 60.7,   "iy": 4.90, "Iz": 27.7,   "Wz": 8.65},
    "140": {"h": 140, "b": 73,  "tw": 4.7,  "tf": 6.9,  "r": 7,  "A": 16.4,  "m": 12.9,  "Iy": 541.0,   "Wy": 77.3,   "Wply": 88.3,   "iy": 5.74, "Iz": 44.9,   "Wz": 12.3},
    "160": {"h": 160, "b": 82,  "tw": 5.0,  "tf": 7.4,  "r": 9,  "A": 20.1,  "m": 15.8,  "Iy": 869.0,   "Wy": 109.0,  "Wply": 124.0,  "iy": 6.58, "Iz": 68.3,   "Wz": 16.7},
    "180": {"h": 180, "b": 91,  "tw": 5.3,  "tf": 8.0,  "r": 9,  "A": 23.9,  "m": 18.8,  "Iy": 1317.0,  "Wy": 146.0,  "Wply": 166.0,  "iy": 7.42, "Iz": 101.0,  "Wz": 22.2},
    "200": {"h": 200, "b": 100, "tw": 5.6,  "tf": 8.5,  "r": 12, "A": 28.5,  "m": 22.4,  "Iy": 1943.0,  "Wy": 194.0,  "Wply": 221.0,  "iy": 8.26, "Iz": 142.0,  "Wz": 28.5},
    "220": {"h": 220, "b": 110, "tw": 5.9,  "tf": 9.2,  "r": 12, "A": 33.4,  "m": 26.2,  "Iy": 2772.0,  "Wy": 252.0,  "Wply": 285.0,  "iy": 9.11, "Iz": 205.0,  "Wz": 37.3},
    "240": {"h": 240, "b": 120, "tw": 6.2,  "tf": 9.8,  "r": 15, "A": 39.1,  "m": 30.7,  "Iy": 3892.0,  "Wy": 324.0,  "Wply": 367.0,  "iy": 9.97, "Iz": 284.0,  "Wz": 47.3},
    "270": {"h": 270, "b": 135, "tw": 6.6,  "tf": 10.2, "r": 15, "A": 45.9,  "m": 36.1,  "Iy": 5790.0,  "Wy": 429.0,  "Wply": 484.0,  "iy": 11.2, "Iz": 420.0,  "Wz": 62.2},
    "300": {"h": 300, "b": 150, "tw": 7.1,  "tf": 10.7, "r": 15, "A": 53.8,  "m": 42.2,  "Iy": 8356.0,  "Wy": 557.0,  "Wply": 628.0,  "iy": 12.5, "Iz": 604.0,  "Wz": 80.5},
    "330": {"h": 330, "b": 160, "tw": 7.5,  "tf": 11.5, "r": 18, "A": 62.6,  "m": 49.1,  "Iy": 11770.0, "Wy": 713.0,  "Wply": 804.0,  "iy": 13.7, "Iz": 788.0,  "Wz": 98.5},
    "360": {"h": 360, "b": 170, "tw": 8.0,  "tf": 12.7, "r": 18, "A": 72.7,  "m": 57.1,  "Iy": 16270.0, "Wy": 904.0,  "Wply": 1019.0, "iy": 15.0, "Iz": 1043.0, "Wz": 123.0},
    "400": {"h": 400, "b": 180, "tw": 8.6,  "tf": 13.5, "r": 21, "A": 84.5,  "m": 66.3,  "Iy": 23130.0, "Wy": 1156.0, "Wply": 1307.0, "iy": 16.5, "Iz": 1318.0, "Wz": 146.0},
    "450": {"h": 450, "b": 190, "tw": 9.4,  "tf": 14.6, "r": 21, "A": 98.8,  "m": 77.6,  "Iy": 33740.0, "Wy": 1500.0, "Wply": 1702.0, "iy": 18.5, "Iz": 1676.0, "Wz": 176.0},
    "500": {"h": 500, "b": 200, "tw": 10.2, "tf": 16.0, "r": 21, "A": 116.0, "m": 90.7,  "Iy": 48200.0, "Wy": 1928.0, "Wply": 2194.0, "iy": 20.4, "Iz": 2142.0, "Wz": 214.0},
    "550": {"h": 550, "b": 210, "tw": 11.1, "tf": 17.2, "r": 24, "A": 134.0, "m": 106.0, "Iy": 67120.0, "Wy": 2441.0, "Wply": 2787.0, "iy": 22.3, "Iz": 2668.0, "Wz": 254.0},
    "600": {"h": 600, "b": 220, "tw": 12.0, "tf": 19.0, "r": 24, "A": 156.0, "m": 122.0, "Iy": 92080.0, "Wy": 3069.0, "Wply": 3512.0, "iy": 24.3, "Iz": 3387.0, "Wz": 308.0},
}

# EN 10365 / Euronorm 53-62 HEA wide-flange beams:
_HEA_PROFILES: dict[str, dict[str, float]] = {
    "100": {"h": 96,  "b": 100, "tw": 5.0,  "tf": 8.0,  "r": 12, "A": 21.2,  "m": 16.7,  "Iy": 349.0,   "Wy": 72.8,   "Wply": 83.0,   "iy": 4.06, "Iz": 134.0,  "Wz": 26.8},
    "120": {"h": 114, "b": 120, "tw": 5.0,  "tf": 8.0,  "r": 12, "A": 25.3,  "m": 19.9,  "Iy": 606.0,   "Wy": 106.0,  "Wply": 119.0,  "iy": 4.89, "Iz": 231.0,  "Wz": 38.5},
    "140": {"h": 133, "b": 140, "tw": 5.5,  "tf": 8.5,  "r": 12, "A": 31.4,  "m": 24.7,  "Iy": 1033.0,  "Wy": 155.0,  "Wply": 173.0,  "iy": 5.73, "Iz": 389.0,  "Wz": 55.6},
    "160": {"h": 152, "b": 160, "tw": 6.0,  "tf": 9.0,  "r": 15, "A": 38.8,  "m": 30.4,  "Iy": 1673.0,  "Wy": 220.0,  "Wply": 245.0,  "iy": 6.57, "Iz": 616.0,  "Wz": 76.9},
    "180": {"h": 171, "b": 180, "tw": 6.0,  "tf": 9.5,  "r": 15, "A": 45.3,  "m": 35.5,  "Iy": 2510.0,  "Wy": 294.0,  "Wply": 325.0,  "iy": 7.45, "Iz": 925.0,  "Wz": 103.0},
    "200": {"h": 190, "b": 200, "tw": 6.5,  "tf": 10.0, "r": 18, "A": 53.8,  "m": 42.3,  "Iy": 3692.0,  "Wy": 389.0,  "Wply": 429.0,  "iy": 8.28, "Iz": 1336.0, "Wz": 134.0},
    "220": {"h": 210, "b": 220, "tw": 7.0,  "tf": 11.0, "r": 18, "A": 64.3,  "m": 50.5,  "Iy": 5410.0,  "Wy": 515.0,  "Wply": 568.0,  "iy": 9.17, "Iz": 1955.0, "Wz": 178.0},
    "240": {"h": 230, "b": 240, "tw": 7.5,  "tf": 12.0, "r": 21, "A": 76.8,  "m": 60.3,  "Iy": 7763.0,  "Wy": 675.0,  "Wply": 745.0,  "iy": 10.1, "Iz": 2769.0, "Wz": 231.0},
    "260": {"h": 250, "b": 260, "tw": 7.5,  "tf": 12.5, "r": 24, "A": 86.8,  "m": 68.2,  "Iy": 10455.0, "Wy": 836.0,  "Wply": 920.0,  "iy": 11.0, "Iz": 3668.0, "Wz": 282.0},
    "280": {"h": 270, "b": 280, "tw": 8.0,  "tf": 13.0, "r": 24, "A": 97.3,  "m": 76.4,  "Iy": 13673.0, "Wy": 1013.0, "Wply": 1112.0, "iy": 11.9, "Iz": 4763.0, "Wz": 340.0},
    "300": {"h": 290, "b": 300, "tw": 8.5,  "tf": 14.0, "r": 27, "A": 112.5, "m": 88.3,  "Iy": 18263.0, "Wy": 1260.0, "Wply": 1383.0, "iy": 12.7, "Iz": 6310.0, "Wz": 421.0},
    "320": {"h": 310, "b": 300, "tw": 9.0,  "tf": 15.5, "r": 27, "A": 124.4, "m": 97.6,  "Iy": 22929.0, "Wy": 1479.0, "Wply": 1628.0, "iy": 13.6, "Iz": 6985.0, "Wz": 466.0},
    "340": {"h": 330, "b": 300, "tw": 9.5,  "tf": 16.5, "r": 27, "A": 133.5, "m": 105.0, "Iy": 27693.0, "Wy": 1678.0, "Wply": 1850.0, "iy": 14.4, "Iz": 7436.0, "Wz": 496.0},
    "360": {"h": 350, "b": 300, "tw": 10.0, "tf": 17.5, "r": 27, "A": 142.8, "m": 112.0, "Iy": 33090.0, "Wy": 1891.0, "Wply": 2088.0, "iy": 15.2, "Iz": 7887.0, "Wz": 526.0},
    "400": {"h": 390, "b": 300, "tw": 11.0, "tf": 19.0, "r": 27, "A": 159.0, "m": 125.0, "Iy": 45069.0, "Wy": 2311.0, "Wply": 2562.0, "iy": 16.8, "Iz": 8564.0, "Wz": 571.0},
}

# EN 10365 / Euronorm 53-62 HEB heavy wide-flange beams:
_HEB_PROFILES: dict[str, dict[str, float]] = {
    "100": {"h": 100, "b": 100, "tw": 6.0,  "tf": 10.0, "r": 12, "A": 26.0,  "m": 20.4,  "Iy": 450.0,   "Wy": 89.9,   "Wply": 104.0,  "iy": 4.16, "Iz": 167.0,   "Wz": 33.5},
    "120": {"h": 120, "b": 120, "tw": 6.5,  "tf": 11.0, "r": 12, "A": 34.0,  "m": 26.7,  "Iy": 864.0,   "Wy": 144.0,  "Wply": 165.0,  "iy": 5.04, "Iz": 318.0,   "Wz": 52.9},
    "140": {"h": 140, "b": 140, "tw": 7.0,  "tf": 12.0, "r": 12, "A": 43.0,  "m": 33.7,  "Iy": 1509.0,  "Wy": 216.0,  "Wply": 245.0,  "iy": 5.93, "Iz": 550.0,   "Wz": 78.5},
    "160": {"h": 160, "b": 160, "tw": 8.0,  "tf": 13.0, "r": 15, "A": 54.3,  "m": 42.6,  "Iy": 2492.0,  "Wy": 311.0,  "Wply": 354.0,  "iy": 6.78, "Iz": 889.0,   "Wz": 111.0},
    "180": {"h": 180, "b": 180, "tw": 8.5,  "tf": 14.0, "r": 15, "A": 65.3,  "m": 51.2,  "Iy": 3831.0,  "Wy": 426.0,  "Wply": 481.0,  "iy": 7.66, "Iz": 1363.0,  "Wz": 151.0},
    "200": {"h": 200, "b": 200, "tw": 9.0,  "tf": 15.0, "r": 18, "A": 78.1,  "m": 61.3,  "Iy": 5696.0,  "Wy": 570.0,  "Wply": 643.0,  "iy": 8.54, "Iz": 2003.0,  "Wz": 200.0},
    "220": {"h": 220, "b": 220, "tw": 9.5,  "tf": 16.0, "r": 18, "A": 91.0,  "m": 71.5,  "Iy": 8091.0,  "Wy": 736.0,  "Wply": 827.0,  "iy": 9.43, "Iz": 2843.0,  "Wz": 258.0},
    "240": {"h": 240, "b": 240, "tw": 10.0, "tf": 17.0, "r": 21, "A": 106.0, "m": 83.2,  "Iy": 11260.0, "Wy": 938.0,  "Wply": 1053.0, "iy": 10.3, "Iz": 3923.0,  "Wz": 327.0},
    "260": {"h": 260, "b": 260, "tw": 10.0, "tf": 17.5, "r": 24, "A": 118.4, "m": 93.0,  "Iy": 14919.0, "Wy": 1148.0, "Wply": 1283.0, "iy": 11.2, "Iz": 5135.0,  "Wz": 395.0},
    "280": {"h": 280, "b": 280, "tw": 10.5, "tf": 18.0, "r": 24, "A": 131.4, "m": 103.0, "Iy": 19270.0, "Wy": 1376.0, "Wply": 1534.0, "iy": 12.1, "Iz": 6595.0,  "Wz": 471.0},
    "300": {"h": 300, "b": 300, "tw": 11.0, "tf": 19.0, "r": 27, "A": 149.1, "m": 117.0, "Iy": 25166.0, "Wy": 1678.0, "Wply": 1869.0, "iy": 13.0, "Iz": 8563.0,  "Wz": 571.0},
    "320": {"h": 320, "b": 300, "tw": 11.5, "tf": 20.5, "r": 27, "A": 161.3, "m": 127.0, "Iy": 30824.0, "Wy": 1926.0, "Wply": 2149.0, "iy": 13.8, "Iz": 9239.0,  "Wz": 616.0},
    "340": {"h": 340, "b": 300, "tw": 12.0, "tf": 21.5, "r": 27, "A": 170.9, "m": 134.0, "Iy": 36656.0, "Wy": 2156.0, "Wply": 2408.0, "iy": 14.6, "Iz": 9690.0,  "Wz": 646.0},
    "360": {"h": 360, "b": 300, "tw": 12.5, "tf": 22.5, "r": 27, "A": 180.6, "m": 142.0, "Iy": 43193.0, "Wy": 2400.0, "Wply": 2683.0, "iy": 15.5, "Iz": 10141.0, "Wz": 676.0},
    "400": {"h": 400, "b": 300, "tw": 13.5, "tf": 24.0, "r": 27, "A": 197.8, "m": 155.0, "Iy": 57680.0, "Wy": 2884.0, "Wply": 3232.0, "iy": 17.1, "Iz": 10819.0, "Wz": 721.0},
}

# EN 1993-1-1 Table 3.1 nominal values of yield strength fy and ultimate tensile strength fu (t <= 40 mm)
_EC3_STEELS: dict[str, dict[str, float]] = {
    "S235": {"fy": 235.0, "fu": 360.0, "E": 210.0, "G": 81.0, "nu": 0.3, "rho": 7850.0, "gamma_M0": 1.0, "gamma_M1": 1.0, "gamma_M2": 1.25},
    "S275": {"fy": 275.0, "fu": 430.0, "E": 210.0, "G": 81.0, "nu": 0.3, "rho": 7850.0, "gamma_M0": 1.0, "gamma_M1": 1.0, "gamma_M2": 1.25},
    "S355": {"fy": 355.0, "fu": 510.0, "E": 210.0, "G": 81.0, "nu": 0.3, "rho": 7850.0, "gamma_M0": 1.0, "gamma_M1": 1.0, "gamma_M2": 1.25},
    "S420": {"fy": 420.0, "fu": 520.0, "E": 210.0, "G": 81.0, "nu": 0.3, "rho": 7850.0, "gamma_M0": 1.0, "gamma_M1": 1.0, "gamma_M2": 1.25},
    "S460": {"fy": 460.0, "fu": 540.0, "E": 210.0, "G": 81.0, "nu": 0.3, "rho": 7850.0, "gamma_M0": 1.0, "gamma_M1": 1.0, "gamma_M2": 1.25},
}

_EC3_UNITS: dict[str, str] = {
    "h": "mm",
    "b": "mm",
    "tw": "mm",
    "tf": "mm",
    "r": "mm",
    "A": "cm**2",
    "m": "kg / m",
    "Iy": "cm**4",
    "Iz": "cm**4",
    "Wy": "cm**3",
    "Wely": "cm**3",
    "Wply": "cm**3",
    "Wz": "cm**3",
    "Welz": "cm**3",
    "iy": "cm",
    "fy": "MPa",
    "fu": "MPa",
    "E": "GPa",
    "G": "GPa",
    "rho": "kg / m**3",
    "nu": "",
    "gamma_M0": "",
    "gamma_M1": "",
    "gamma_M2": "",
}

_PROP_ALIASES = {
    "wely": "Wy",
    "welz": "Wz",
    "wx": "Wy",
    "ix": "Iy",
}


def _norm_size_key(size: Any, prefix: str) -> str:
    if isinstance(size, pint.Quantity):
        size = size.magnitude
    if isinstance(size, float) and size.is_integer():
        return str(int(size))
    s = str(size).strip().upper()
    if s.startswith(prefix):
        s = s[len(prefix) :].strip()
    return s


def _lookup_ec3(table: dict[str, dict[str, float]], key: str, prop: str, name: str) -> Any:
    if key not in table:
        raise KeyError(f"{name}: size '{key}' not found. Available: {', '.join(table.keys())}")
    row = table[key]
    prop_s = str(prop).strip()
    if prop_s in row:
        matched = prop_s
    else:
        p_low = prop_s.lower()
        canonical = _PROP_ALIASES.get(p_low, prop_s)
        matched = next((k for k in row if k.lower() == canonical.lower()), None)
    if matched is None:
        raise KeyError(f"{name} '{key}': unknown property '{prop}'. Available: {', '.join(row.keys())}")
    val = row[matched]
    u = _EC3_UNITS.get(matched, "")
    return get_ureg().Quantity(val, u) if u else float(val)


def eurocode_ipe(size: Any, prop: str = "Wy") -> Any:
    """Return EN 10365 IPE section property with Pint physical units."""
    return _lookup_ec3(_IPE_PROFILES, _norm_size_key(size, "IPE"), prop, "Eurocode 3 IPE")


def eurocode_hea(size: Any, prop: str = "Wy") -> Any:
    """Return EN 10365 HEA section property with Pint physical units."""
    return _lookup_ec3(_HEA_PROFILES, _norm_size_key(size, "HEA"), prop, "Eurocode 3 HEA")


def eurocode_heb(size: Any, prop: str = "Wy") -> Any:
    """Return EN 10365 HEB section property with Pint physical units."""
    return _lookup_ec3(_HEB_PROFILES, _norm_size_key(size, "HEB"), prop, "Eurocode 3 HEB")


def eurocode_pick_ipe(w_req: Any, mode: str = "plastic") -> float:
    """Select the smallest standard IPE beam whose Wply (plastic) or Wy (elastic) >= w_req."""
    if isinstance(w_req, pint.Quantity):
        w_cm3 = float(w_req.to("cm**3").magnitude)
    else:
        w_cm3 = float(w_req)
    key_col = "Wy" if str(mode).strip().lower().startswith("el") else "Wply"
    for size_key, row in _IPE_PROFILES.items():
        if row[key_col] >= w_cm3:
            return float(size_key)
    raise ValueError(f"Eurocode 3 IPE: required {key_col}={w_cm3:.1f} cm^3 exceeds IPE 600")


def eurocode_steel(grade: Any, prop: str = "fy") -> Any:
    """Return EN 1993-1-1 structural steel grade property (S235, S275, S355, S420, S460)."""
    key = str(grade).strip().upper().replace("С", "S")
    if not key.startswith("S"):
        key = f"S{key}"
    return _lookup_ec3(_EC3_STEELS, key, prop, "Eurocode 3 Steel")
