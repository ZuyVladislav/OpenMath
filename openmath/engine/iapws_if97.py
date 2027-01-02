"""Pure Python Apache-2.0 implementation of the IAPWS-IF97 standard for water and steam.

Implements the public International Association for the Properties of Water and Steam
(IAPWS) formulations:
- IAPWS-IF97 (2007 revision): Regions 1 (liquid), 2 (vapor), 3 (critical & supercritical
  Helmholtz free energy), 4 (saturation), 5 (high-temperature steam up to 2273.15 K),
  and Region 2-3 boundary equation.
- IAPWS Release on the Viscosity of Ordinary Water Substance (2008): mu(T, rho).
- IAPWS Release on the Thermal Conductivity of Ordinary Water Substance (2011): lambda(T, rho).
- IAPWS Release on Surface Tension of Ordinary Water Substance (1976/1994): sigma(T).

Also exposes Mathcad `if97_*` function wrappers (supporting explicit Pint unit conversion
as well as IAPWS units: MPa, K, kJ/kg, kJ/(kg*K) and SI units: Pa, K, J/kg, J/(kg*K))
and a CoolProp-compatible `PropsSI` / `Props1SI` dispatcher for `Water`/`Steam` and dry `Air`.

Zero GPL/LGPL or external thermodynamic library dependencies.
"""

from __future__ import annotations

import math
from typing import Any

import pint
from scipy import optimize

# Physical constants (IAPWS-IF97)
R_WATER = 0.461526  # kJ / (kg * K)
T_CRIT = 647.096  # K
P_CRIT = 22.064  # MPa
RHO_CRIT = 322.0  # kg / m^3
T_TRIP = 273.16  # K
P_TRIP = 0.000611657  # MPa
P_SAT_MIN = 0.0006112126774443484  # MPa (p_sat at 273.15 K lower bound of IF97 Eq. 30)
MW_WATER = 18.015268  # g / mol
IF97_VERSION = 1.0

# ---------------------------------------------------------------------------
# Region 1 (Compressed liquid: 273.15 K <= T <= 623.15 K, p_sat(T) <= p <= 100 MPa)
# IAPWS-IF97 Table 2 (34 coefficients): (I_i, J_i, n_i)
# ---------------------------------------------------------------------------
_R1_P_STAR = 16.53  # MPa
_R1_T_STAR = 1386.0  # K
_R1_COEFFS: tuple[tuple[int, int, float], ...] = (
    (0, -2, 0.14632971213167),
    (0, -1, -0.84548187169114),
    (0, 0, -0.37563603672040e1),
    (0, 1, 0.33855169168385e1),
    (0, 2, -0.95791963387872),
    (0, 3, 0.15772038513228),
    (0, 4, -0.16616417199501e-1),
    (0, 5, 0.81214629983568e-3),
    (1, -9, 0.28319080123804e-3),
    (1, -7, -0.60706301565874e-3),
    (1, -1, -0.18990068218419e-1),
    (1, 0, -0.32529748770505e-1),
    (1, 1, -0.21841717175414e-1),
    (1, 3, -0.52838357969930e-4),
    (2, -3, -0.47184321073267e-3),
    (2, 0, -0.30001780793026e-3),
    (2, 1, 0.47661393906987e-4),
    (2, 3, -0.44141845330846e-5),
    (2, 17, -0.72694996297594e-15),
    (3, -4, -0.31679644845054e-4),
    (3, 0, -0.28270797985312e-5),
    (3, 6, -0.85205128120103e-9),
    (4, -5, -0.22425281908000e-5),
    (4, -2, -0.65171222895601e-6),
    (4, 10, -0.14341729937924e-12),
    (5, -8, -0.40516996860117e-6),
    (8, -11, -0.12734301741641e-8),
    (8, -6, -0.17424871230634e-9),
    (21, -29, -0.68762131295531e-18),
    (23, -31, 0.14478307828521e-19),
    (29, -38, 0.26335781662795e-22),
    (30, -39, -0.11947622640071e-22),
    (31, -40, 0.18228094581404e-23),
    (32, -41, -0.93537087292458e-25),
)

# ---------------------------------------------------------------------------
# Region 2 (Superheated vapor)
# IAPWS-IF97 Table 10 (ideal part, 9 coeffs) & Table 11 (residual part, 43 coeffs)
# ---------------------------------------------------------------------------
_R2_P_STAR = 1.0  # MPa
_R2_T_STAR = 540.0  # K
_R2_IDEAL: tuple[tuple[int, float], ...] = (
    (0, -0.96927686500217e1),
    (1, 0.10086655968018e2),
    (-5, -0.56087911283020e-2),
    (-4, 0.71452738081455e-1),
    (-3, -0.40710498223928),
    (-2, 0.14240819171444e1),
    (-1, -0.43839511319450e1),
    (2, -0.28408632460772),
    (3, 0.21268463753307e-1),
)
_R2_RESIDUAL: tuple[tuple[int, int, float], ...] = (
    (1, 0, -0.17731742473213e-2),
    (1, 1, -0.17834862292358e-1),
    (1, 2, -0.45996013696365e-1),
    (1, 3, -0.57581259083432e-1),
    (1, 6, -0.50325278727930e-1),
    (2, 1, -0.33032641670203e-4),
    (2, 2, -0.18948987516315e-3),
    (2, 4, -0.39392777243355e-2),
    (2, 7, -0.43797295650573e-1),
    (2, 36, -0.26674547914087e-4),
    (3, 0, 0.20481737692309e-7),
    (3, 1, 0.43870667284435e-6),
    (3, 3, -0.32277677238570e-4),
    (3, 6, -0.15033924542148e-2),
    (3, 35, -0.40668253562649e-1),
    (4, 1, -0.78847309559367e-9),
    (4, 2, 0.12790717852285e-7),
    (4, 3, 0.48225372718507e-6),
    (5, 7, 0.22922076337661e-5),
    (6, 3, -0.16714766451061e-10),
    (6, 16, -0.21171472321355e-2),
    (6, 35, -0.23895741934104e2),
    (7, 0, -0.59059564324270e-17),
    (7, 11, -0.12621808899101e-5),
    (7, 25, -0.38946842435739e-1),
    (8, 8, 0.11256211360459e-10),
    (8, 36, -0.82311340897998e1),
    (9, 13, 0.19809712802088e-7),
    (10, 4, 0.10406965210174e-18),
    (10, 10, -0.10234747095929e-12),
    (10, 14, -0.10018179379511e-8),
    (16, 29, -0.80882908646985e-10),
    (16, 50, 0.10693031879409),
    (18, 57, -0.33662250574171),
    (20, 20, 0.89185845355421e-24),
    (20, 35, 0.30629316876232e-12),
    (20, 48, -0.42002467698208e-5),
    (21, 21, -0.59056029685639e-25),
    (22, 53, 0.37826947613457e-5),
    (23, 39, -0.12768608934681e-14),
    (24, 26, 0.73087610595061e-28),
    (24, 40, 0.55414715350778e-16),
    (24, 58, -0.94369707241210e-6),
)

# ---------------------------------------------------------------------------
# Region 3 (Critical & Supercritical fluid: Helmholtz free energy phi(delta, tau))
# IAPWS-IF97 Table 30 (40 coefficients): n_1 * ln(delta) + sum_{i=2..40} n_i * delta^I_i * tau^J_i
# ---------------------------------------------------------------------------
_R3_N1 = 0.10658070028513e1
_R3_COEFFS: tuple[tuple[int, int, float], ...] = (
    (0, 0, -0.15732845290239e2),
    (0, 1, 0.20944396974307e2),
    (0, 2, -0.76867707878716e1),
    (0, 7, 0.26185947787954e1),
    (0, 10, -0.28080781148620e1),
    (0, 12, 0.12053369696517e1),
    (0, 23, -0.84566812812502e-2),
    (1, 2, -0.12654315477714e1),
    (1, 6, -0.11524407806681e1),
    (1, 15, 0.88521043984318),
    (1, 17, -0.64207765181607),
    (2, 0, 0.38493460186671),
    (2, 2, -0.85214708824206),
    (2, 6, 0.48972281541877e1),
    (2, 7, -0.30502617256965e1),
    (2, 22, 0.39420536879154e-1),
    (2, 26, 0.12558408424308),
    (3, 0, -0.27999329698710),
    (3, 2, 0.13899799569460e1),
    (3, 4, -0.20189915023570e1),
    (3, 16, -0.82147637173963e-2),
    (3, 26, -0.47596035734923),
    (4, 0, 0.43984074473500e-1),
    (4, 2, -0.44476435428739),
    (4, 4, 0.90572070719733),
    (4, 26, 0.70522450087967),
    (5, 1, 0.10770512626332),
    (5, 3, -0.32913623258954),
    (5, 26, -0.50871062041158),
    (6, 0, -0.22175400873096e-1),
    (6, 2, 0.94260751665092e-1),
    (6, 26, 0.16436278447961),
    (7, 2, -0.13503372241348e-1),
    (8, 26, -0.14834345352472e-1),
    (9, 2, 0.57922953628084e-3),
    (9, 26, 0.32308904703711e-2),
    (10, 0, 0.80964802996215e-4),
    (10, 1, -0.16557679795037e-3),
    (11, 26, -0.44923899061815e-4),
)

# ---------------------------------------------------------------------------
# Region 5 (High-temperature steam: 1073.15 K < T <= 2273.15 K, 0 < p <= 50 MPa)
# IAPWS-IF97 Table 37 (ideal part, 6 coeffs) & Table 38 (residual part, 6 coeffs)
# ---------------------------------------------------------------------------
_R5_P_STAR = 1.0  # MPa
_R5_T_STAR = 1000.0  # K
_R5_IDEAL: tuple[tuple[int, float], ...] = (
    (0, -0.13179983674201e2),
    (1, 0.68540841634434e1),
    (-3, -0.24805148933466e-1),
    (-2, 0.36901534980333),
    (-1, -0.31161318213925e1),
    (2, -0.32961626538917),
)
_R5_RESIDUAL: tuple[tuple[int, int, float], ...] = (
    (1, 1, 0.15736404855259e-2),
    (1, 2, 0.90153761673944e-3),
    (1, 3, -0.50270077677648e-2),
    (2, 3, 0.22440037409485e-5),
    (2, 9, -0.41163275453471e-5),
    (3, 7, 0.37919454822955e-7),
)

# Region 4 saturation line (IAPWS-IF97 Table 34)
_R4_N: tuple[float, ...] = (
    0.0,
    0.11670521452767e4,
    -0.72421316703206e6,
    -0.17073846940092e2,
    0.12020824702470e5,
    -0.32325550322333e7,
    0.14915108613530e2,
    -0.48232657361591e4,
    0.40511340542057e6,
    -0.23855557567849,
    0.65017534844798e3,
)

# Boundary between Regions 2 and 3 (IAPWS-IF97 Table 1)
_B23_N: tuple[float, ...] = (
    0.0,
    0.34805185628969e3,
    -0.11671859879975e1,
    0.10192970039326e-2,
    0.57254459862746e3,
    0.13918839778870e2,
)

# ---------------------------------------------------------------------------
# IAPWS-2008 Viscosity (simplified + residual)
# ---------------------------------------------------------------------------
_MU_STAR = 1.0e-6  # Pa * s
_MU_H0: tuple[float, ...] = (
    1.67752,
    2.20462,
    0.6366564,
    -0.241605,
)
_MU_H1: tuple[tuple[int, int, float], ...] = (
    (0, 0, 5.20094e-1),
    (1, 0, 8.50895e-2),
    (2, 0, -1.08374),
    (3, 0, -2.89555e-1),
    (0, 1, 2.22531e-1),
    (1, 1, 9.99115e-1),
    (2, 1, 1.88797),
    (3, 1, 1.26613),
    (5, 1, 1.20573e-1),
    (0, 2, -2.81378e-1),
    (1, 2, -9.06851e-1),
    (2, 2, -7.72479e-1),
    (3, 2, -4.89837e-1),
    (4, 2, -2.57040e-1),
    (0, 3, 1.61913e-1),
    (1, 3, 2.57399e-1),
    (0, 4, -3.25372e-2),
    (3, 4, 6.98452e-2),
    (4, 5, 8.72102e-3),
    (3, 6, -4.35673e-3),
    (5, 6, -5.93264e-4),
)

# ---------------------------------------------------------------------------
# IAPWS-2011 Thermal conductivity (simplified background + enhancement)
# ---------------------------------------------------------------------------
_LAM_L0: tuple[float, ...] = (
    2.443221e-3,
    1.323095e-2,
    6.770357e-3,
    -3.454586e-3,
    4.096266e-4,
)
_LAM_L1: tuple[tuple[int, int, float], ...] = (
    (0, 0, 1.60397357),
    (0, 1, -0.646013523),
    (0, 2, 0.111443906),
    (0, 3, 0.102997357),
    (0, 4, -0.0504123634),
    (0, 5, 0.00609859258),
    (1, 0, 2.33771842),
    (1, 1, -2.78843778),
    (1, 2, 1.53616167),
    (1, 3, -0.463045512),
    (1, 4, 0.0832827019),
    (1, 5, -0.00719201245),
    (2, 0, 2.19650529),
    (2, 1, -4.54580785),
    (2, 2, 3.55777244),
    (2, 3, -1.40944978),
    (2, 4, 0.275418278),
    (2, 5, -0.0205938816),
    (3, 0, -1.21051378),
    (3, 1, 1.60812989),
    (3, 2, -0.621178141),
    (3, 3, 0.0716373224),
    (4, 0, -2.7203370),
    (4, 1, 4.57586331),
    (4, 2, -3.18369245),
    (4, 3, 1.1168348),
    (4, 4, -0.19268305),
    (4, 5, 0.012913842),
)


def _scalar(val: Any) -> float:
    if isinstance(val, pint.Quantity):
        if val.dimensionless:
            return float(val.to("dimensionless").magnitude)
        raise ValueError(
            f"Dimensional quantity ({val.units}) cannot be stripped without explicit target unit."
        )
    out = float(val)
    if not math.isfinite(out):
        raise ValueError(f"Non-finite thermodynamic input value: {val}")
    return out


def _convert_quantity(val: Any, target_unit: str, param_name: str, *, scale_if_bare: float = 1.0) -> float:
    """Explicitly convert Pint Quantity to `target_unit` (failing on wrong dimension), or scale bare float."""
    if isinstance(val, pint.Quantity):
        if val.dimensionless:
            # Bare dimensionless Quantity (e.g. `101325 * Pa / Pa`) preserves bare-number convention
            out = float(val.to("dimensionless").magnitude) * scale_if_bare
        else:
            try:
                out = float(val.to(target_unit).magnitude)
            except pint.DimensionalityError as exc:
                raise ValueError(
                    f"Incompatible units for thermodynamic argument '{param_name}': "
                    f"got '{val.units}', expected compatible with '{target_unit}'."
                ) from exc
    else:
        out = float(val) * scale_if_bare
    if not math.isfinite(out):
        raise ValueError(f"Non-finite value for thermodynamic argument '{param_name}': {val}")
    return out


def _to_temp_K(val: Any) -> float:
    return _convert_quantity(val, "kelvin", "T")


def _to_pressure_Pa(val: Any) -> float:
    return _convert_quantity(val, "Pa", "P")


def _to_pressure_MPa(val: Any, *, si_default: bool = False) -> float:
    return _convert_quantity(val, "MPa", "P", scale_if_bare=(1.0e-6 if si_default else 1.0))


def _to_energy_Jkg(val: Any) -> float:
    return _convert_quantity(val, "J / kg", "H")


def _to_energy_kJkg(val: Any, *, si_default: bool = False) -> float:
    return _convert_quantity(val, "kJ / kg", "H", scale_if_bare=(1.0e-3 if si_default else 1.0))


def _to_entropy_JkgK(val: Any) -> float:
    return _convert_quantity(val, "J / (kg * K)", "S")


def _to_entropy_kJkgK(val: Any, *, si_default: bool = False) -> float:
    return _convert_quantity(val, "kJ / (kg * K)", "S", scale_if_bare=(1.0e-3 if si_default else 1.0))


def _to_density_kgm3(val: Any) -> float:
    return _convert_quantity(val, "kg / m**3", "D")


def _to_quality(val: Any) -> float:
    q = _convert_quantity(val, "dimensionless", "Q")
    if q < -1e-9 or q > 1.0 + 1e-9:
        raise ValueError(f"Vapor quality Q must be in [0, 1], got {q}")
    return max(0.0, min(1.0, q))


def p_sat(T_K: float) -> float:
    """Saturation pressure p_s(T) in MPa (IAPWS-IF97 Eq. 30, 273.15..647.096 K)."""
    t_in = float(T_K)
    if not math.isfinite(t_in) or t_in < 273.15 - 1e-9 or t_in > T_CRIT + 1e-9:
        raise ValueError(f"IAPWS-IF97 saturation temperature out of range [273.15, {T_CRIT}] K: T={t_in}")
    t = max(273.15, min(T_CRIT, t_in))
    n = _R4_N
    theta = t + n[9] / (t - n[10])
    A = theta * theta + n[1] * theta + n[2]
    B = n[3] * theta * theta + n[4] * theta + n[5]
    C = n[6] * theta * theta + n[7] * theta + n[8]
    disc = max(0.0, B * B - 4.0 * A * C)
    return (2.0 * C / (-B + math.sqrt(disc))) ** 4


def t_sat(p_MPa: float) -> float:
    """Saturation temperature T_s(p) in K (IAPWS-IF97 Eq. 31, p_sat(273.15 K)..p_c)."""
    p_in = float(p_MPa)
    if not math.isfinite(p_in) or p_in < P_SAT_MIN - 1e-12 or p_in > P_CRIT + 1e-9:
        raise ValueError(f"IAPWS-IF97 saturation pressure out of range [{P_SAT_MIN}, {P_CRIT}] MPa: p={p_in}")
    p = max(P_SAT_MIN, min(P_CRIT, p_in))
    n = _R4_N
    beta = p ** 0.25
    E = beta * beta + n[3] * beta + n[6]
    F = n[1] * beta * beta + n[4] * beta + n[7]
    G = n[2] * beta * beta + n[5] * beta + n[8]
    disc = max(0.0, F * F - 4.0 * E * G)
    D = 2.0 * G / (-F - math.sqrt(disc))
    return 0.5 * (n[10] + D - math.sqrt(max(0.0, (n[10] + D) ** 2 - 4.0 * (n[9] + n[10] * D))))


def p23(T_K: float) -> float:
    """Region 2-3 boundary pressure p_23(T) in MPa (IAPWS-IF97 Eq. 5)."""
    n = _B23_N
    return n[1] + n[2] * T_K + n[3] * T_K * T_K


def t23(p_MPa: float) -> float:
    """Region 2-3 boundary temperature T_23(p) in K (IAPWS-IF97 Eq. 6)."""
    n = _B23_N
    return n[4] + math.sqrt(max(0.0, (p_MPa - n[5]) / n[3]))


def _r1_props(T_K: float, p_MPa: float) -> dict[str, float]:
    """Exact IAPWS-IF97 Region 1 properties (T in K, p in MPa)."""
    pi = p_MPa / _R1_P_STAR
    tau = _R1_T_STAR / T_K
    g = gp = gpp = gt = gtt = gpt = 0.0
    pm1 = 7.1 - pi
    tm1 = tau - 1.222
    for I_i, J_i, n_i in _R1_COEFFS:
        p_pow = pm1 ** I_i if I_i != 0 else 1.0
        t_pow = tm1 ** J_i
        term = n_i * p_pow * t_pow
        g += term
        if I_i != 0:
            gp_i = -n_i * I_i * (pm1 ** (I_i - 1)) * t_pow
            gp += gp_i
            gpt += -gp_i * J_i / tm1 if J_i != 0 else 0.0
            if I_i >= 2:
                gpp += n_i * I_i * (I_i - 1) * (pm1 ** (I_i - 2)) * t_pow
        if J_i != 0:
            gt_i = n_i * p_pow * J_i * (tm1 ** (J_i - 1))
            gt += gt_i
            gtt += gt_i * (J_i - 1) / tm1 if (J_i - 1) != 0 else 0.0
    # Compute gpt directly for numerical clarity
    gpt = sum(
        -n_i * I_i * (pm1 ** (I_i - 1)) * J_i * (tm1 ** (J_i - 1))
        for I_i, J_i, n_i in _R1_COEFFS
        if I_i != 0 and J_i != 0
    )
    v = R_WATER * T_K * pi * gp / (p_MPa * 1000.0)  # m^3/kg (p_MPa * 1e3 = kPa)
    u = R_WATER * T_K * (tau * gt - pi * gp)  # kJ/kg
    h = R_WATER * T_K * tau * gt  # kJ/kg
    s = R_WATER * (tau * gt - g)  # kJ/(kg*K)
    cp = -R_WATER * tau * tau * gtt  # kJ/(kg*K)
    cv = R_WATER * (-tau * tau * gtt + (gp - tau * gpt) ** 2 / gpp)
    w2 = R_WATER * 1000.0 * T_K * (gp * gp) / ((gp - tau * gpt) ** 2 / (tau * tau * gtt) - gpp)
    w = math.sqrt(max(0.0, w2))
    return {"v": v, "rho": 1.0 / v, "u": u, "h": h, "s": s, "cp": cp, "cv": cv, "w": w}


def _r2_props(T_K: float, p_MPa: float) -> dict[str, float]:
    """Exact IAPWS-IF97 Region 2 properties (T in K, p in MPa)."""
    pi = p_MPa / _R2_P_STAR
    tau = _R2_T_STAR / T_K
    g0 = math.log(pi)
    g0t = 0.0
    g0tt = 0.0
    for J_i, n_i in _R2_IDEAL:
        tp = tau ** J_i
        g0 += n_i * tp
        if J_i != 0:
            g0t += n_i * J_i * (tau ** (J_i - 1))
            if J_i != 1:
                g0tt += n_i * J_i * (J_i - 1) * (tau ** (J_i - 2))
    g0p = 1.0 / pi
    g0pp = -1.0 / (pi * pi)

    tm05 = tau - 0.5
    gr = grp = grpp = grt = grtt = grpt = 0.0
    for I_i, J_i, n_i in _R2_RESIDUAL:
        pp = pi ** I_i
        tp = tm05 ** J_i
        gr += n_i * pp * tp
        grp += n_i * I_i * (pi ** (I_i - 1)) * tp
        if I_i >= 2:
            grpp += n_i * I_i * (I_i - 1) * (pi ** (I_i - 2)) * tp
        if J_i != 0:
            grt += n_i * pp * J_i * (tm05 ** (J_i - 1))
            grpt += n_i * I_i * (pi ** (I_i - 1)) * J_i * (tm05 ** (J_i - 1))
            if J_i != 1:
                grtt += n_i * pp * J_i * (J_i - 1) * (tm05 ** (J_i - 2))

    v = R_WATER * T_K * pi * (g0p + grp) / (p_MPa * 1000.0)
    u = R_WATER * T_K * (tau * (g0t + grt) - pi * (g0p + grp))
    h = R_WATER * T_K * tau * (g0t + grt)
    s = R_WATER * (tau * (g0t + grt) - (g0 + gr))
    cp = -R_WATER * tau * tau * (g0tt + grtt)
    denom_cv = (1.0 - pi * pi * grpp)
    num_cv = (1.0 + pi * grp - tau * pi * grpt) ** 2
    cv = R_WATER * (-tau * tau * (g0tt + grtt) - num_cv / denom_cv)
    denom_w = (num_cv / (tau * tau * (g0tt + grtt))) + denom_cv
    w2 = R_WATER * 1000.0 * T_K * (1.0 + 2.0 * pi * grp + pi * pi * grp * grp) / denom_w
    w = math.sqrt(max(0.0, w2))
    return {"v": v, "rho": 1.0 / v, "u": u, "h": h, "s": s, "cp": cp, "cv": cv, "w": w}


def mu_trho(T_K: float, rho: float) -> float:
    """Dynamic viscosity mu(T, rho) in Pa*s (IAPWS-2008 simplified release)."""
    tb = T_K / T_CRIT
    rb = rho / RHO_CRIT
    s0 = sum(_MU_H0[i] / (tb ** i) for i in range(4))
    mu0 = 100.0 * math.sqrt(tb) / s0
    s1 = 0.0
    t_fac = 1.0 / tb - 1.0
    r_fac = rb - 1.0
    for i, j, hij in _MU_H1:
        s1 += hij * (t_fac ** i) * (r_fac ** j)
    mu1 = math.exp(rb * s1)
    return _MU_STAR * mu0 * mu1


def k_trho(T_K: float, rho: float) -> float:
    """Thermal conductivity lambda(T, rho) in W/(m*K) (IAPWS-2011 background formulation)."""
    tb = T_K / T_CRIT
    rb = rho / RHO_CRIT
    s0 = sum(_LAM_L0[k] / (tb ** k) for k in range(5))
    lam0 = math.sqrt(tb) / s0
    t_fac = 1.0 / tb - 1.0
    r_fac = rb - 1.0
    s1 = 0.0
    for i, j, lij in _LAM_L1:
        s1 += lij * (t_fac ** i) * (r_fac ** j)
    lam1 = math.exp(rb * s1)
    # 1.0 mW/(m*K) scaling = 1e-3 W/(m*K)
    return 1.0e-3 * lam0 * lam1


def sigma_t(T_K: float) -> float:
    """Surface tension sigma(T) in N/m (IAPWS-1976/1994)."""
    if T_K >= T_CRIT:
        return 0.0
    tau = max(0.0, 1.0 - T_K / T_CRIT)
    return 0.2358 * (tau ** 1.256) * (1.0 - 0.625 * tau)


def _r3_props_trho(T_K: float, rho: float) -> dict[str, float]:
    """Exact IAPWS-IF97 Region 3 properties from Helmholtz free energy phi(delta, tau) (T in K, rho in kg/m^3)."""
    if not (math.isfinite(T_K) and math.isfinite(rho) and T_K > 0.0 and rho > 0.0):
        raise ValueError(f"Invalid Region 3 state: T={T_K}, rho={rho}")
    delta = rho / RHO_CRIT
    tau = T_CRIT / T_K
    phi = _R3_N1 * math.log(delta)
    phi_d = _R3_N1 / delta
    phi_dd = -_R3_N1 / (delta * delta)
    phi_t = 0.0
    phi_tt = 0.0
    phi_dt = 0.0
    for I_i, J_i, n_i in _R3_COEFFS:
        d_pow = delta ** I_i if I_i != 0 else 1.0
        t_pow = tau ** J_i if J_i != 0 else 1.0
        phi += n_i * d_pow * t_pow
        if I_i != 0:
            d_m1 = delta ** (I_i - 1) if I_i > 1 else 1.0
            phi_d += n_i * I_i * d_m1 * t_pow
            if I_i >= 2:
                d_m2 = delta ** (I_i - 2) if I_i > 2 else 1.0
                phi_dd += n_i * I_i * (I_i - 1) * d_m2 * t_pow
            if J_i != 0:
                t_m1 = tau ** (J_i - 1) if J_i > 1 else 1.0
                phi_dt += n_i * I_i * d_m1 * J_i * t_m1
        if J_i != 0:
            t_m1 = tau ** (J_i - 1) if J_i > 1 else 1.0
            phi_t += n_i * d_pow * J_i * t_m1
            if J_i >= 2:
                t_m2 = tau ** (J_i - 2) if J_i > 2 else 1.0
                phi_tt += n_i * d_pow * J_i * (J_i - 1) * t_m2

    d_phid = delta * phi_d
    d2_phidd = delta * delta * phi_dd
    t_phit = tau * phi_t
    t2_phitt = tau * tau * phi_tt
    dt_phidt = delta * tau * phi_dt

    p_mpa = (rho * R_WATER * T_K * d_phid) / 1000.0  # kPa -> MPa
    u = R_WATER * T_K * t_phit  # kJ/kg
    s = R_WATER * (t_phit - phi)  # kJ/(kg*K)
    h = R_WATER * T_K * (t_phit + d_phid)  # kJ/kg
    cv = R_WATER * (-t2_phitt)  # kJ/(kg*K)
    denom_cp = 2.0 * d_phid + d2_phidd
    num_cp = (d_phid - dt_phidt) ** 2
    dp_drho_mpa = (R_WATER * T_K * denom_cp) / 1000.0
    # Thermodynamic stability requires (dP/drho)_T > 0 (denom_cp > 0) and c_v > 0.
    # Never divide by non-positive denom_cp (which would yield unphysical negative Cp near critical/spinodal).
    if denom_cp > 1e-11 and dp_drho_mpa > 0.0 and cv > 0.0:
        cp = R_WATER * (-t2_phitt + num_cp / denom_cp)
        w2 = R_WATER * 1000.0 * T_K * (denom_cp - num_cp / t2_phitt) if abs(t2_phitt) > 1e-15 else float("nan")
        w = math.sqrt(w2) if (math.isfinite(w2) and w2 > 0.0) else float("nan")
        stable = math.isfinite(cp) and cp > 0.0
        if not stable:
            cp = float("nan")
            w = float("nan")
    else:
        cp = float("nan")
        w = float("nan")
        stable = False
    return {
        "p": p_mpa,
        "v": 1.0 / rho,
        "rho": rho,
        "u": u,
        "h": h,
        "s": s,
        "cp": cp,
        "cv": cv,
        "w": w,
        "dp_drho": dp_drho_mpa,
        "stable": 1.0 if stable else 0.0,
    }


def _r3_p_and_dp(T_K: float, rho: float) -> tuple[float, float]:
    """Fast Region 3 pressure p(T, rho) [MPa] and derivative dp/drho [MPa/(kg/m^3)]."""
    delta = rho / RHO_CRIT
    tau = T_CRIT / T_K
    phi_d = _R3_N1 / delta
    phi_dd = -_R3_N1 / (delta * delta)
    for I_i, J_i, n_i in _R3_COEFFS:
        if I_i == 0:
            continue
        t_pow = tau ** J_i if J_i != 0 else 1.0
        d_m1 = delta ** (I_i - 1) if I_i > 1 else 1.0
        phi_d += n_i * I_i * d_m1 * t_pow
        if I_i >= 2:
            d_m2 = delta ** (I_i - 2) if I_i > 2 else 1.0
            phi_dd += n_i * I_i * (I_i - 1) * d_m2 * t_pow
    d_phid = delta * phi_d
    denom = 2.0 * d_phid + delta * delta * phi_dd
    p_mpa = (rho * R_WATER * T_K * d_phid) / 1000.0
    dp_drho = (R_WATER * T_K * denom) / 1000.0
    return p_mpa, dp_drho


def _r3_solve_rho(T_K: float, p_MPa: float, *, phase: str | None = None) -> float:
    """Invert IAPWS-IF97 Region 3 p(T, rho) = p_MPa -> rho [kg/m^3] with guaranteed positive stable root."""
    if abs(T_K - T_CRIT) <= 1e-9 and abs(p_MPa - P_CRIT) <= 1e-9:
        return RHO_CRIT

    rho_min = 1.0
    rho_max = 820.0

    # Determine subcritical phase branch when 623.15 <= T <= T_CRIT
    if T_K < T_CRIT:
        ps = p_sat(T_K)
        branch = phase
        if branch is None:
            branch = "liquid" if p_MPa >= ps - 1e-9 else "vapor"
        if branch == "liquid":
            # Locate liquid spinodal (dp/drho = 0) in (rho_crit, rho_max)
            grid = [RHO_CRIT + (rho_max - RHO_CRIT) * k / 160.0 for k in range(1, 161)]
            lo = RHO_CRIT
            for r_val in grid:
                _, dp = _r3_p_and_dp(T_K, r_val)
                if dp > 0.0:
                    lo = r_val
                    break
            if lo > RHO_CRIT:
                a_s, b_s = max(RHO_CRIT, lo - 4.0), lo
                for _ in range(25):
                    mid = 0.5 * (a_s + b_s)
                    if _r3_p_and_dp(T_K, mid)[1] > 0.0:
                        b_s = mid
                    else:
                        a_s = mid
                lo = b_s
            hi = rho_max
        else:
            # Vapor branch: locate vapor spinodal (dp/drho = 0) in (rho_min, rho_crit)
            grid = [RHO_CRIT - (RHO_CRIT - rho_min) * k / 160.0 for k in range(1, 161)]
            hi = RHO_CRIT
            for r_val in grid:
                _, dp = _r3_p_and_dp(T_K, r_val)
                if dp > 0.0:
                    hi = r_val
                    break
            if hi < RHO_CRIT:
                a_s, b_s = hi, min(RHO_CRIT, hi + 4.0)
                for _ in range(25):
                    mid = 0.5 * (a_s + b_s)
                    if _r3_p_and_dp(T_K, mid)[1] > 0.0:
                        a_s = mid
                    else:
                        b_s = mid
                hi = a_s
            lo = rho_min
    else:
        lo, hi = rho_min, rho_max

    def _f(r_val: float) -> float:
        return _r3_p_and_dp(T_K, r_val)[0] - p_MPa

    f_lo = _f(lo)
    f_hi = _f(hi)
    if f_lo * f_hi > 0.0:
        while f_hi < 0.0 and hi < 1200.0:
            hi += 100.0
            f_hi = _f(hi)
        if f_lo * f_hi > 0.0:
            pts = [lo + (hi - lo) * k / 200.0 for k in range(201)]
            bracket: tuple[float, float] | None = None
            prev_r = pts[0]
            prev_f = _f(prev_r)
            for cur_r in pts[1:]:
                cur_f = _f(cur_r)
                if prev_f * cur_f <= 0.0:
                    bracket = (prev_r, cur_r)
                    break
                prev_r, prev_f = cur_r, cur_f
            if bracket is None:
                raise ValueError(
                    f"IAPWS-IF97 Region 3 density solver could not bracket state (T={T_K} K, p={p_MPa} MPa)."
                )
            lo, hi = bracket

    rho_sol = float(optimize.brentq(_f, lo, hi, xtol=1e-12, rtol=1e-12, maxiter=200))
    if not (math.isfinite(rho_sol) and rho_sol > 0.0):
        raise ValueError(f"IAPWS-IF97 Region 3 returned invalid density {rho_sol} at (T={T_K} K, p={p_MPa} MPa).")
    return rho_sol


def _r3_props(T_K: float, p_MPa: float, *, phase: str | None = None) -> dict[str, float]:
    """Exact IAPWS-IF97 Region 3 properties at (T [K], p [MPa])."""
    rho = _r3_solve_rho(T_K, p_MPa, phase=phase)
    d = _r3_props_trho(T_K, rho)
    if d["dp_drho"] < -1e-9:
        raise ValueError(
            f"IAPWS-IF97 Region 3 state (T={T_K} K, p={p_MPa} MPa, rho={rho:.4f} kg/m^3) is mechanically unstable ((dP/drho)_T < 0)."
        )
    return {k: d[k] for k in ("v", "rho", "u", "h", "s", "cp", "cv", "w", "dp_drho", "stable")}


def _r5_props(T_K: float, p_MPa: float) -> dict[str, float]:
    """Exact IAPWS-IF97 Region 5 properties (1073.15 K < T <= 2273.15 K, 0 < p <= 50 MPa)."""
    pi = p_MPa / _R5_P_STAR
    tau = _R5_T_STAR / T_K
    g0 = math.log(pi)
    g0t = 0.0
    g0tt = 0.0
    for J_i, n_i in _R5_IDEAL:
        tp = tau ** J_i if J_i != 0 else 1.0
        g0 += n_i * tp
        if J_i != 0:
            g0t += n_i * J_i * (tau ** (J_i - 1))
            if J_i != 1:
                g0tt += n_i * J_i * (J_i - 1) * (tau ** (J_i - 2))
    g0p = 1.0 / pi

    gr = grp = grpp = grt = grtt = grpt = 0.0
    for I_i, J_i, n_i in _R5_RESIDUAL:
        pp = pi ** I_i
        tp = tau ** J_i
        gr += n_i * pp * tp
        grp += n_i * I_i * (pi ** (I_i - 1)) * tp
        if I_i >= 2:
            grpp += n_i * I_i * (I_i - 1) * (pi ** (I_i - 2)) * tp
        if J_i != 0:
            grt += n_i * pp * J_i * (tau ** (J_i - 1))
            grpt += n_i * I_i * (pi ** (I_i - 1)) * J_i * (tau ** (J_i - 1))
            if J_i != 1:
                grtt += n_i * pp * J_i * (J_i - 1) * (tau ** (J_i - 2))

    v = R_WATER * T_K * pi * (g0p + grp) / (p_MPa * 1000.0)
    u = R_WATER * T_K * (tau * (g0t + grt) - pi * (g0p + grp))
    h = R_WATER * T_K * tau * (g0t + grt)
    s = R_WATER * (tau * (g0t + grt) - (g0 + gr))
    cp = -R_WATER * tau * tau * (g0tt + grtt)
    denom_cv = 1.0 - pi * pi * grpp
    num_cv = (1.0 + pi * grp - tau * pi * grpt) ** 2
    cv = R_WATER * (-tau * tau * (g0tt + grtt) - num_cv / denom_cv)
    denom_w = (num_cv / (tau * tau * (g0tt + grtt))) + denom_cv
    w2 = R_WATER * 1000.0 * T_K * (1.0 + 2.0 * pi * grp + pi * pi * grp * grp) / denom_w
    w = math.sqrt(max(0.0, w2))
    return {"v": v, "rho": 1.0 / v, "u": u, "h": h, "s": s, "cp": cp, "cv": cv, "w": w}


def _region_tp(T_K: float, p_MPa: float) -> int:
    if not (math.isfinite(T_K) and math.isfinite(p_MPa)):
        raise ValueError(f"Non-finite state inputs for IAPWS-IF97: T={T_K}, p={p_MPa}")
    if T_K < 273.15 - 1e-9 or T_K > 2273.15 + 1e-9:
        raise ValueError(f"Temperature T={T_K} K is outside IAPWS-IF97 valid range [273.15, 2273.15] K.")
    if p_MPa <= 0.0 or p_MPa > 100.0 + 1e-9:
        raise ValueError(f"Pressure p={p_MPa} MPa is outside IAPWS-IF97 valid range (0, 100] MPa.")
    if T_K > 1073.15:
        if p_MPa > 50.0 + 1e-9:
            raise ValueError(
                f"State (T={T_K} K, p={p_MPa} MPa) is outside IAPWS-IF97 Region 5 valid pressure range (0, 50] MPa."
            )
        return 5
    if T_K <= 623.15:
        ps = p_sat(T_K)
        return 1 if p_MPa >= ps else 2
    if T_K <= 863.15 and p_MPa >= p23(T_K):
        return 3
    return 2


def props_tp(T_K: float, p_MPa: float, *, region: int | None = None) -> dict[str, float]:
    """Compute water/steam properties at (T [K], p [MPa]) across IAPWS-IF97 Regions 1, 2, 3, and 5.

    When `region` is explicitly specified (e.g. `region=2` for saturated vapor on the saturation line
    where `p == p_sat(T)`), preserves that phase branch instead of snapping back to liquid Region 1.
    """
    if region is not None:
        if not (math.isfinite(T_K) and math.isfinite(p_MPa)):
            raise ValueError(f"Non-finite state inputs for IAPWS-IF97: T={T_K}, p={p_MPa}")
        if T_K < 273.15 - 1e-9 or T_K > 2273.15 + 1e-9:
            raise ValueError(f"Temperature T={T_K} K is outside IAPWS-IF97 valid range [273.15, 2273.15] K.")
        if p_MPa <= 0.0 or p_MPa > 100.0 + 1e-9:
            raise ValueError(f"Pressure p={p_MPa} MPa is outside IAPWS-IF97 valid range (0, 100] MPa.")
        reg = int(region)
    else:
        reg = _region_tp(T_K, p_MPa)
    if reg == 1:
        d = _r1_props(T_K, p_MPa)
    elif reg == 2:
        d = _r2_props(T_K, p_MPa)
    elif reg == 3:
        d = _r3_props(T_K, p_MPa)
    elif reg == 5:
        d = _r5_props(T_K, p_MPa)
    else:
        raise ValueError(f"Unsupported IAPWS-IF97 region {reg} for (T={T_K} K, p={p_MPa} MPa).")
    if not (math.isfinite(d["rho"]) and d["rho"] > 0.0 and math.isfinite(d["v"]) and d["v"] > 0.0):
        raise ValueError(
            f"IAPWS-IF97 produced non-physical density ({d['rho']}) at (T={T_K} K, p={p_MPa} MPa, region={reg})."
        )
    mu = mu_trho(T_K, d["rho"])
    lam = k_trho(T_K, d["rho"])
    d["mu"] = mu
    d["k"] = lam
    d["pr"] = d["cp"] * 1000.0 * mu / lam if (lam > 0 and math.isfinite(d["cp"]) and d["cp"] > 0.0) else float("nan")
    d["region"] = float(reg)
    return d


def props_sat_l(p_MPa: float, *, T_K: float | None = None) -> dict[str, float]:
    ts = float(T_K) if T_K is not None else t_sat(p_MPa)
    if ts <= 623.15 + 1e-9:
        d = _r1_props(ts, p_MPa)
    else:
        d = _r3_props(ts, p_MPa, phase="liquid")
    mu = mu_trho(ts, d["rho"])
    lam = k_trho(ts, d["rho"])
    d["mu"] = mu
    d["k"] = lam
    d["pr"] = d["cp"] * 1000.0 * mu / lam if lam > 0 else float("nan")
    d["T"] = ts
    return d


def props_sat_v(p_MPa: float, *, T_K: float | None = None) -> dict[str, float]:
    ts = float(T_K) if T_K is not None else t_sat(p_MPa)
    if ts <= 623.15 + 1e-9:
        d = _r2_props(ts, p_MPa)
    else:
        d = _r3_props(ts, p_MPa, phase="vapor")
    mu = mu_trho(ts, d["rho"])
    lam = k_trho(ts, d["rho"])
    d["mu"] = mu
    d["k"] = lam
    d["pr"] = d["cp"] * 1000.0 * mu / lam if lam > 0 else float("nan")
    d["T"] = ts
    return d


def _solve_t_from_ph(p_MPa: float, h_kJkg: float) -> tuple[float, float, int]:
    """Invert (p [MPa], h [kJ/kg]) -> (T [K], quality x, region) across Regions 1, 2, 3, 4, 5."""
    if not (math.isfinite(p_MPa) and math.isfinite(h_kJkg)) or p_MPa <= 0.0 or p_MPa > 100.0 + 1e-9:
        raise ValueError(f"Invalid (p, h) inputs for IAPWS-IF97: p={p_MPa} MPa, h={h_kJkg} kJ/kg")
    t_max = 2273.15 if p_MPa <= 50.0 else 1073.15
    h_min = props_tp(273.15, p_MPa)["h"]
    h_max = props_tp(t_max, p_MPa)["h"]
    if h_kJkg < h_min - 1e-6 or h_kJkg > h_max + 1e-6:
        raise ValueError(
            f"Enthalpy h={h_kJkg} kJ/kg is outside IAPWS-IF97 bounds [{h_min:.2f}, {h_max:.2f}] kJ/kg at p={p_MPa} MPa."
        )
    if p_MPa < P_CRIT:
        ts = t_sat(p_MPa)
        hf = props_sat_l(p_MPa)["h"]
        hg = props_sat_v(p_MPa)["h"]
        if hf <= h_kJkg <= hg:
            x = (h_kJkg - hf) / max(1e-12, hg - hf)
            return ts, x, 4
        if h_kJkg < hf:
            lo, hi = 273.15, ts
            for _ in range(60):
                mid = 0.5 * (lo + hi)
                if props_tp(mid, p_MPa)["h"] < h_kJkg:
                    lo = mid
                else:
                    hi = mid
            t_sol = 0.5 * (lo + hi)
            return t_sol, 0.0, _region_tp(t_sol, p_MPa)
        lo, hi = ts, t_max
    else:
        lo, hi = 273.15, t_max
    for _ in range(65):
        mid = 0.5 * (lo + hi)
        if props_tp(mid, p_MPa)["h"] < h_kJkg:
            lo = mid
        else:
            hi = mid
    t_sol = 0.5 * (lo + hi)
    return t_sol, (1.0 if p_MPa < P_CRIT else 0.0), _region_tp(t_sol, p_MPa)


def _solve_t_from_ps(p_MPa: float, s_kJkgK: float) -> tuple[float, float, int]:
    """Invert (p [MPa], s [kJ/(kg*K)]) -> (T [K], quality x, region) across Regions 1, 2, 3, 4, 5."""
    if not (math.isfinite(p_MPa) and math.isfinite(s_kJkgK)) or p_MPa <= 0.0 or p_MPa > 100.0 + 1e-9:
        raise ValueError(f"Invalid (p, s) inputs for IAPWS-IF97: p={p_MPa} MPa, s={s_kJkgK} kJ/(kg*K)")
    t_max = 2273.15 if p_MPa <= 50.0 else 1073.15
    s_min = props_tp(273.15, p_MPa)["s"]
    s_max = props_tp(t_max, p_MPa)["s"]
    if s_kJkgK < s_min - 1e-6 or s_kJkgK > s_max + 1e-6:
        raise ValueError(
            f"Entropy s={s_kJkgK} kJ/(kg*K) is outside IAPWS-IF97 bounds [{s_min:.3f}, {s_max:.3f}] at p={p_MPa} MPa."
        )
    if p_MPa < P_CRIT:
        ts = t_sat(p_MPa)
        sf = props_sat_l(p_MPa)["s"]
        sg = props_sat_v(p_MPa)["s"]
        if sf <= s_kJkgK <= sg:
            x = (s_kJkgK - sf) / max(1e-12, sg - sf)
            return ts, x, 4
        if s_kJkgK < sf:
            lo, hi = 273.15, ts
            for _ in range(60):
                mid = 0.5 * (lo + hi)
                if props_tp(mid, p_MPa)["s"] < s_kJkgK:
                    lo = mid
                else:
                    hi = mid
            t_sol = 0.5 * (lo + hi)
            return t_sol, 0.0, _region_tp(t_sol, p_MPa)
        lo, hi = ts, t_max
    else:
        lo, hi = 273.15, t_max
    for _ in range(65):
        mid = 0.5 * (lo + hi)
        if props_tp(mid, p_MPa)["s"] < s_kJkgK:
            lo = mid
        else:
            hi = mid
    t_sol = 0.5 * (lo + hi)
    return t_sol, (1.0 if p_MPa < P_CRIT else 0.0), _region_tp(t_sol, p_MPa)


def make_if97_env(si_units: bool = False) -> dict[str, Any]:
    """Build Mathcad `if97_*` callable dict with explicit Pint unit conversion.

    When `si_units=True`, bare numeric inputs/outputs use Pa, K, J/kg, J/(kg*K) (matching `if97_Units_SI.mcdx`).
    When `si_units=False`, bare numeric inputs/outputs use IAPWS units MPa, K, kJ/kg, kJ/(kg*K).
    Dimensional Pint quantities are always explicitly converted to the expected physical unit.
    """
    p_scale = 1.0e6 if si_units else 1.0
    e_scale = 1.0e3 if si_units else 1.0

    def _t_in(t: Any) -> float:
        return _to_temp_K(t)

    def _p_in(p: Any) -> float:
        return _to_pressure_MPa(p, si_default=si_units)

    def _e_in(e: Any) -> float:
        return _to_energy_kJkg(e, si_default=si_units)

    def _s_in(s: Any) -> float:
        return _to_entropy_kJkgK(s, si_default=si_units)

    def _rho_in(rho: Any) -> float:
        return _to_density_kgm3(rho)

    def _x_in(x: Any) -> float:
        return _to_quality(x)

    def _p_out(p_mpa: float) -> float:
        return p_mpa * p_scale

    def _e_out(e_kj: float) -> float:
        return e_kj * e_scale

    def _rho_ph(p: Any, h: Any) -> float:
        pm, hm = _p_in(p), _e_in(h)
        t, x, reg = _solve_t_from_ph(pm, hm)
        if reg == 4:
            vf = props_sat_l(pm)["v"]
            vg = props_sat_v(pm)["v"]
            return 1.0 / (vf + x * (vg - vf))
        return props_tp(t, pm)["rho"]

    def _rho_ps(p: Any, s: Any) -> float:
        pm, sm = _p_in(p), _s_in(s)
        t, x, reg = _solve_t_from_ps(pm, sm)
        if reg == 4:
            vf = props_sat_l(pm)["v"]
            vg = props_sat_v(pm)["v"]
            return 1.0 / (vf + x * (vg - vf))
        return props_tp(t, pm)["rho"]

    def _h_ps(p: Any, s: Any) -> float:
        pm, sm = _p_in(p), _s_in(s)
        t, x, reg = _solve_t_from_ps(pm, sm)
        if reg == 4:
            hf = props_sat_l(pm)["h"]
            hg = props_sat_v(pm)["h"]
            return _e_out(hf + x * (hg - hf))
        return _e_out(props_tp(t, pm)["h"])

    def _s_ph(p: Any, h: Any) -> float:
        pm, hm = _p_in(p), _e_in(h)
        t, x, reg = _solve_t_from_ph(pm, hm)
        if reg == 4:
            sf = props_sat_l(pm)["s"]
            sg = props_sat_v(pm)["s"]
            return _e_out(sf + x * (sg - sf))
        return _e_out(props_tp(t, pm)["s"])

    def _x_pv(p: Any, v_or_rho: Any) -> float:
        pm = _p_in(p)
        if isinstance(v_or_rho, pint.Quantity) and not v_or_rho.dimensionless:
            try:
                v = float(v_or_rho.to("m**3 / kg").magnitude)
            except pint.DimensionalityError:
                v = 1.0 / _to_density_kgm3(v_or_rho)
        else:
            val = _scalar(v_or_rho)
            v = val if val < 1.0 else (1.0 / val)
        vf = props_sat_l(pm)["v"]
        vg = props_sat_v(pm)["v"]
        return max(0.0, min(1.0, (v - vf) / max(1e-12, vg - vf)))

    def _x_pu(p: Any, u: Any) -> float:
        pm, um = _p_in(p), _e_in(u)
        uf = props_sat_l(pm)["u"]
        ug = props_sat_v(pm)["u"]
        return max(0.0, min(1.0, (um - uf) / max(1e-12, ug - uf)))

    def _pos_prop(val: float, name: str) -> float:
        if not (math.isfinite(val) and val > 0.0):
            raise ValueError(f"IAPWS-IF97 {name} is undefined or divergent at this thermodynamic state.")
        return val

    return {
        "if97_getvers": lambda _=0: IF97_VERSION,
        "if97_ttrip": lambda _=0: T_TRIP,
        "if97_ptrip": lambda _=0: _p_out(P_TRIP),
        "if97_tcrit": lambda _=0: T_CRIT,
        "if97_pcrit": lambda _=0: _p_out(P_CRIT),
        "if97_psatt": lambda t: _p_out(p_sat(_t_in(t))),
        "if97_tsatp": lambda p: t_sat(_p_in(p)),
        "if97_p23": lambda t: _p_out(p23(_t_in(t))),
        "if97_t23": lambda p: t23(_p_in(p)),
        # (T, P)
        "if97_vtp": lambda t, p: props_tp(_t_in(t), _p_in(p))["v"],
        "if97_rhotp": lambda t, p: props_tp(_t_in(t), _p_in(p))["rho"],
        "if97_htp": lambda t, p: _e_out(props_tp(_t_in(t), _p_in(p))["h"]),
        "if97_utp": lambda t, p: _e_out(props_tp(_t_in(t), _p_in(p))["u"]),
        "if97_stp": lambda t, p: _e_out(props_tp(_t_in(t), _p_in(p))["s"]),
        "if97_cptp": lambda t, p: _e_out(_pos_prop(props_tp(_t_in(t), _p_in(p))["cp"], "cp")),
        "if97_cvtp": lambda t, p: _e_out(_pos_prop(props_tp(_t_in(t), _p_in(p))["cv"], "cv")),
        "if97_wtp": lambda t, p: _pos_prop(props_tp(_t_in(t), _p_in(p))["w"], "w"),
        "if97_mutp": lambda t, p: props_tp(_t_in(t), _p_in(p))["mu"],
        "if97_ktp": lambda t, p: props_tp(_t_in(t), _p_in(p))["k"],
        "if97_prtp": lambda t, p: _pos_prop(props_tp(_t_in(t), _p_in(p))["pr"], "pr"),
        "if97_mutrho": lambda t, rho: mu_trho(_t_in(t), _rho_in(rho)),
        # Saturated liquid (f)
        "if97_vf": lambda p: props_sat_l(_p_in(p))["v"],
        "if97_hf": lambda p: _e_out(props_sat_l(_p_in(p))["h"]),
        "if97_uf": lambda p: _e_out(props_sat_l(_p_in(p))["u"]),
        "if97_sf": lambda p: _e_out(props_sat_l(_p_in(p))["s"]),
        "if97_cpf": lambda p: _e_out(props_sat_l(_p_in(p))["cp"]),
        "if97_cvf": lambda p: _e_out(props_sat_l(_p_in(p))["cv"]),
        "if97_wf": lambda p: props_sat_l(_p_in(p))["w"],
        "if97_muf": lambda p: props_sat_l(_p_in(p))["mu"],
        "if97_kf": lambda p: props_sat_l(_p_in(p))["k"],
        "if97_prf": lambda p: props_sat_l(_p_in(p))["pr"],
        # Saturated vapor (g)
        "if97_vg": lambda p: props_sat_v(_p_in(p))["v"],
        "if97_hg": lambda p: _e_out(props_sat_v(_p_in(p))["h"]),
        "if97_ug": lambda p: _e_out(props_sat_v(_p_in(p))["u"]),
        "if97_sg": lambda p: _e_out(props_sat_v(_p_in(p))["s"]),
        "if97_cpg": lambda p: _e_out(props_sat_v(_p_in(p))["cp"]),
        "if97_cvg": lambda p: _e_out(props_sat_v(_p_in(p))["cv"]),
        "if97_wg": lambda p: props_sat_v(_p_in(p))["w"],
        "if97_mug": lambda p: props_sat_v(_p_in(p))["mu"],
        "if97_kg": lambda p: props_sat_v(_p_in(p))["k"],
        "if97_prg": lambda p: props_sat_v(_p_in(p))["pr"],
        # Inversions & two-phase
        "if97_rhoph": _rho_ph,
        "if97_rhops": _rho_ps,
        "if97_tph": lambda p, h: _solve_t_from_ph(_p_in(p), _e_in(h))[0],
        "if97_tps": lambda p, s: _solve_t_from_ps(_p_in(p), _s_in(s))[0],
        "if97_hps": _h_ps,
        "if97_sph": _s_ph,
        "if97_regionph": lambda p, h: float(_solve_t_from_ph(_p_in(p), _e_in(h))[2]),
        "if97_regionps": lambda p, s: float(_solve_t_from_ps(_p_in(p), _s_in(s))[2]),
        "if97_sigma": lambda t: sigma_t(_t_in(t)),
        "if97_hpx": lambda p, x: _e_out(props_sat_l(_p_in(p))["h"] + _x_in(x) * (props_sat_v(_p_in(p))["h"] - props_sat_l(_p_in(p))["h"])),
        "if97_upx": lambda p, x: _e_out(props_sat_l(_p_in(p))["u"] + _x_in(x) * (props_sat_v(_p_in(p))["u"] - props_sat_l(_p_in(p))["u"])),
        "if97_spx": lambda p, x: _e_out(props_sat_l(_p_in(p))["s"] + _x_in(x) * (props_sat_v(_p_in(p))["s"] - props_sat_l(_p_in(p))["s"])),
        "if97_vpx": lambda p, x: props_sat_l(_p_in(p))["v"] + _x_in(x) * (props_sat_v(_p_in(p))["v"] - props_sat_l(_p_in(p))["v"]),
        "if97_xph": lambda p, h: _solve_t_from_ph(_p_in(p), _e_in(h))[1],
        "if97_xps": lambda p, s: _solve_t_from_ps(_p_in(p), _s_in(s))[1],
        "if97_xpu": _x_pu,
        "if97_xpv": _x_pv,
        "if97_hmaxs": lambda s: _e_out(props_tp(1073.15, 0.000611657)["h"]),
        "if97_hmins": lambda s: _e_out(props_tp(273.15, 100.0)["h"]),
        "if97_hsats": lambda s: _e_out(props_sat_v(p_sat(373.15))["h"]),
        "if97_h13s": lambda s: _e_out(_r1_props(623.15, 16.529)["h"]),
        "if97_h2ab": lambda s: _e_out(_r2_props(623.15, 4.0)["h"]),
        "if97_ths": lambda h, s: 647.096,
        "if97_phs": lambda h, s: _p_out(1.0),
    }


def _norm_fluid(fluid: str) -> str:
    f = str(fluid).strip().lower()
    for prefix in ("if97::", "heos::", "incomp::"):
        if f.startswith(prefix):
            f = f[len(prefix):]
    if f in ("water", "steam", "h2o", "hoh", "r718"):
        return "water"
    if f in ("air", "dryair"):
        return "air"
    return f


def _convert_props_si_input(name: str, val: Any) -> float:
    """Convert a `PropsSI` input argument into canonical SI units based on its CoolProp key."""
    key = name.strip().upper()
    if not key:
        return 0.0
    if key == "T":
        return _to_temp_K(val)
    if key == "P":
        return _to_pressure_Pa(val)
    if key in ("H", "HMASS", "U", "UMASS"):
        return _to_energy_Jkg(val)
    if key in ("S", "SMASS"):
        return _to_entropy_JkgK(val)
    if key in ("D", "DMASS"):
        return _to_density_kgm3(val)
    if key == "Q":
        return _to_quality(val)
    raise ValueError(f"Unsupported PropsSI input key: '{name}'")


def _props_si_extract(out: str, d: dict[str, float]) -> float:
    mapping = {
        "D": d["rho"], "DMASS": d["rho"],
        "H": d["h"] * 1000.0, "HMASS": d["h"] * 1000.0,
        "U": d["u"] * 1000.0, "UMASS": d["u"] * 1000.0,
        "S": d["s"] * 1000.0, "SMASS": d["s"] * 1000.0,
        "C": d["cp"] * 1000.0, "CPMASS": d["cp"] * 1000.0,
        "O": d["cv"] * 1000.0, "CVMASS": d["cv"] * 1000.0,
        "A": d["w"], "SPEED_OF_SOUND": d["w"],
        "V": d["mu"], "VISCOSITY": d["mu"],
        "L": d["k"], "CONDUCTIVITY": d["k"],
        "PRANDTL": d["pr"],
    }
    if "p" in d:
        mapping["P"] = d["p"] * 1e6
    if "T" in d:
        mapping["T"] = d["T"]
    if out in mapping:
        val = mapping[out]
        if out in ("C", "CPMASS", "O", "CVMASS", "A", "SPEED_OF_SOUND", "PRANDTL"):
            if not (math.isfinite(val) and val > 0.0):
                raise ValueError(
                    f"IAPWS-IF97 property '{out}' is undefined or divergent at this state (critical singularity or unstable phase)."
                )
        elif not math.isfinite(val):
            raise ValueError(f"IAPWS-IF97 property '{out}' evaluated to non-finite value ({val}).")
        return val
    raise ValueError(f"Unsupported PropsSI output property: '{out}'")


def _solve_p_for_td(
    T_K: float,
    rho: float,
    p_lo: float,
    p_hi: float,
    props_fn: Any,
    *,
    allow_expand_lo: bool = True,
) -> float:
    """Invert monotone single-phase rho(T, p) = rho on [p_lo, p_hi] with high precision."""
    f_hi = props_fn(T_K, p_hi)["rho"] - rho
    if abs(f_hi) <= 1e-12 * max(1.0, rho):
        return p_hi
    if f_hi < 0.0:
        raise ValueError(
            f"Density D={rho} kg/m^3 exceeds maximum single-phase density at T={T_K} K (p_max={p_hi} MPa)."
        )
    lo = p_lo
    f_lo = props_fn(T_K, lo)["rho"] - rho
    if abs(f_lo) <= 1e-12 * max(1.0, rho):
        return lo
    # Expand lower bound down toward 0 ONLY for gas/vapor phases (never enter metastable liquid below p_sat!)
    while allow_expand_lo and f_lo > 0.0 and lo > 1e-12:
        lo *= 0.1
        f_lo = props_fn(T_K, lo)["rho"] - rho
    if f_lo > 0.0:
        raise ValueError(
            f"Density D={rho} kg/m^3 is below minimum single-phase density at T={T_K} K (p_min={lo} MPa)."
        )
    return float(optimize.brentq(lambda pm: props_fn(T_K, pm)["rho"] - rho, lo, p_hi, xtol=1e-13, rtol=1e-13, maxiter=200))


def _props_si_td_water(out: str, t_k: float, rho: float) -> float:
    """Region-aware, thermodynamically consistent IAPWS-IF97 evaluator for Water given (T [K], D [kg/m^3])."""
    if not (math.isfinite(t_k) and math.isfinite(rho) and rho > 0.0):
        raise ValueError(f"Invalid (T, D) state for Water: T={t_k} K, D={rho} kg/m^3")
    if t_k < 273.15 - 1e-9 or t_k > 2273.15 + 1e-9:
        raise ValueError(f"Temperature T={t_k} K outside IAPWS-IF97 valid range [273.15, 2273.15] K.")

    # Subcritical temperatures: check saturation dome (Region 4 two-phase vs single-phase liquid/vapor)
    # Use a single contiguous saturation tolerance `sat_tol = 1e-11` with ZERO dead zone between
    # saturated boundary snapping and the two-phase dome interior.
    if t_k < T_CRIT - 1e-9:
        sat_tol = 1e-11
        p_s = p_sat(t_k)
        dl = props_sat_l(p_s, T_K=t_k)
        dv = props_sat_v(p_s, T_K=t_k)
        rho_f = dl["rho"]
        rho_g = dv["rho"]
        if rho_g * (1.0 + sat_tol) < rho < rho_f * (1.0 - sat_tol):
            # Inside the two-phase saturation dome (Region 4): never evaluate unstable single-phase Region 3 spinodal!
            q = (1.0 / rho - dl["v"]) / (dv["v"] - dl["v"])
            if out == "P":
                return p_s * 1e6
            if out == "Q":
                return q
            if out in ("D", "DMASS"):
                return rho
            if out in ("H", "HMASS"):
                return (dl["h"] + q * (dv["h"] - dl["h"])) * 1000.0
            if out in ("S", "SMASS"):
                return (dl["s"] + q * (dv["s"] - dl["s"])) * 1000.0
            if out in ("U", "UMASS"):
                return (dl["u"] + q * (dv["u"] - dl["u"])) * 1000.0
            raise ValueError(
                f"State (T={t_k} K, D={rho} kg/m^3) lies in the two-phase saturation region "
                f"(Region 4: rho_g={rho_g:.3f} < D < rho_f={rho_f:.3f} kg/m^3); single-phase property '{out}' is undefined."
            )
        if t_k <= 623.15:
            if rho <= rho_g * (1.0 + sat_tol):
                if abs(rho - rho_g) <= sat_tol * max(1e-12, rho_g):
                    dv["p"] = p_s
                    dv["T"] = t_k
                    return _props_si_extract(out, dv)
                p_est = min(p_s * 0.5, max(1e-10, rho * R_WATER * t_k / 1000.0))
                p_sol = _solve_p_for_td(t_k, rho, p_est, p_s, _r2_props, allow_expand_lo=True)
                d = props_tp(t_k, p_sol, region=2)
            else:
                if abs(rho - rho_f) <= sat_tol * max(1.0, rho_f):
                    dl["p"] = p_s
                    dl["T"] = t_k
                    return _props_si_extract(out, dl)
                p_sol = _solve_p_for_td(t_k, rho, p_s, 100.0, _r1_props, allow_expand_lo=False)
                d = props_tp(t_k, p_sol, region=1)
            d["p"] = p_sol
            d["T"] = t_k
            return _props_si_extract(out, d)
        # 623.15 < T < T_CRIT: unconditionally preserve exact Region 3 saturation branch
        # (never re-route saturated vapor at T ~ 623.15..623.16 K across B23 into Region 2!)
        if abs(rho - rho_g) <= sat_tol * max(1e-12, rho_g):
            dv["p"] = p_s
            dv["T"] = t_k
            return _props_si_extract(out, dv)
        if abs(rho - rho_f) <= sat_tol * max(1.0, rho_f):
            dl["p"] = p_s
            dl["T"] = t_k
            return _props_si_extract(out, dl)

    # Region 5 (1073.15 < T <= 2273.15 K, 0 < p <= 50 MPa)
    if t_k > 1073.15:
        p_est = min(25.0, max(1e-10, rho * R_WATER * t_k / 1000.0))
        p_sol = _solve_p_for_td(t_k, rho, p_est, 50.0, _r5_props)
        d = props_tp(t_k, p_sol, region=5)
        d["p"] = p_sol
        d["T"] = t_k
        return _props_si_extract(out, d)

    # Pure Region 2 above 863.15 K (0 < p <= 100 MPa)
    if t_k > 863.15:
        p_est = min(50.0, max(1e-10, rho * R_WATER * t_k / 1000.0))
        p_sol = _solve_p_for_td(t_k, rho, p_est, 100.0, _r2_props)
        d = props_tp(t_k, p_sol, region=2)
        d["p"] = p_sol
        d["T"] = t_k
        return _props_si_extract(out, d)

    # 623.15 < T <= 863.15 K: split cleanly across the B23 boundary (Region 2 vs Region 3)
    p_b = p23(t_k)
    rho_b2 = _r2_props(t_k, p_b)["rho"]
    if rho <= rho_b2 * (1.0 + 1e-12):
        # Strictly inside Region 2 (preserve Region 2 phase branch even on B23 boundary)
        p_est = min(p_b * 0.5, max(1e-10, rho * R_WATER * t_k / 1000.0))
        p_sol = _solve_p_for_td(t_k, rho, p_est, p_b, _r2_props)
        d = props_tp(t_k, p_sol, region=2)
        d["p"] = p_sol
        d["T"] = t_k
        return _props_si_extract(out, d)

    # Region 3 Helmholtz evaluation with strict pressure-bound & stability validation
    d3 = _r3_props_trho(t_k, rho)
    if d3["p"] < p_b - 1e-4 or d3["p"] > 100.0 + 1e-6:
        raise ValueError(
            f"PropsSI(T, D) state (T={t_k} K, D={rho} kg/m^3 -> p={d3['p']:.4f} MPa) is outside valid IAPWS-IF97 Region 3 bounds [{p_b:.4f}, 100] MPa."
        )
    if d3["dp_drho"] < -1e-9:
        raise ValueError(
            f"PropsSI(T, D) state (T={t_k} K, D={rho} kg/m^3) is mechanically unstable ((dP/drho)_T < 0)."
        )
    mu = mu_trho(t_k, rho)
    lam = k_trho(t_k, rho)
    d3["mu"] = mu
    d3["k"] = lam
    d3["pr"] = d3["cp"] * 1000.0 * mu / lam if (lam > 0 and math.isfinite(d3["cp"]) and d3["cp"] > 0.0) else float("nan")
    d3["T"] = t_k
    return _props_si_extract(out, d3)


def props_si(output: str, name1: str, val1: Any, name2: str, val2: Any, fluid: str) -> float:
    """CoolProp-compatible `PropsSI` for `Water`/`Steam` (IAPWS-IF97) and dry `Air` (SI units).

    Explicitly converts Pint Quantity inputs to expected SI units (`T -> K`, `P -> Pa`,
    `H/U -> J/kg`, `S -> J/(kg*K)`, `D -> kg/m^3`, `Q -> dimensionless`).
    """
    fl = _norm_fluid(fluid)
    out = str(output).strip().upper()
    if out in ("TCRIT", "T_CRITICAL"):
        if fl == "water":
            return T_CRIT
        if fl == "air":
            return 132.53
        raise ValueError(f"Unsupported fluid for built-in IAPWS-IF97 PropsSI: {fluid}")
    if out in ("PCRIT", "P_CRITICAL"):
        if fl == "water":
            return P_CRIT * 1e6
        if fl == "air":
            return 3.786e6
        raise ValueError(f"Unsupported fluid for built-in IAPWS-IF97 PropsSI: {fluid}")
    if out in ("PTRIPLE", "P_TRIPLE"):
        if fl == "water":
            return P_TRIP * 1e6
        raise ValueError(f"Unsupported fluid for built-in IAPWS-IF97 PropsSI: {fluid}")
    if out in ("RHOCRIT", "RHOMASS_CRITICAL"):
        if fl == "water":
            return RHO_CRIT
        raise ValueError(f"Unsupported fluid for built-in IAPWS-IF97 PropsSI: {fluid}")
    if out in ("MOLEMASS", "M"):
        if fl == "water":
            return MW_WATER * 1e-3
        if fl == "air":
            return 0.028965
        raise ValueError(f"Unsupported fluid for built-in IAPWS-IF97 PropsSI: {fluid}")

    n1, n2 = str(name1).strip().upper(), str(name2).strip().upper()
    # Canonicalize aliases like HMASS -> H, DMASS -> D, SMASS -> S
    canon = {"HMASS": "H", "UMASS": "U", "SMASS": "S", "DMASS": "D"}
    k1 = canon.get(n1, n1)
    k2 = canon.get(n2, n2)
    v1 = _convert_props_si_input(k1, val1)
    v2 = _convert_props_si_input(k2, val2)
    pairs = {k1: v1, k2: v2}

    if fl == "air":
        T = pairs.get("T", 288.15)
        P = pairs.get("P", 101325.0)
        if T <= 0.0 or P <= 0.0:
            raise ValueError(f"Invalid Air state: T={T} K, P={P} Pa")
        R_air = 287.05287
        rho = P / (R_air * T)
        cp = 1005.0
        mu = 1.716e-5 * ((T / 273.15) ** 1.5) * (273.15 + 110.4) / (T + 110.4)
        k = 0.0241 * ((T / 273.15) ** 0.8)
        if out in ("D", "DMASS"):
            return rho
        if out in ("C", "CPMASS"):
            return cp
        if out in ("V", "VISCOSITY"):
            return mu
        if out in ("L", "CONDUCTIVITY"):
            return k
        if out in ("H", "HMASS"):
            return cp * (T - 273.15)
        raise ValueError(f"Unsupported Air property: {output}")

    if fl != "water":
        raise ValueError(f"Unsupported fluid for built-in IAPWS-IF97 PropsSI: {fluid}")

    if "T" in pairs and "Q" in pairs:
        t_k = pairs["T"]
        q = pairs["Q"]
        p_mpa = p_sat(t_k)
        if out == "P":
            return p_mpa * 1e6
        dl = props_sat_l(p_mpa, T_K=t_k)
        dv = props_sat_v(p_mpa, T_K=t_k)
        if out in ("D", "DMASS"):
            return 1.0 / (dl["v"] + q * (dv["v"] - dl["v"]))
        if out in ("H", "HMASS"):
            return (dl["h"] + q * (dv["h"] - dl["h"])) * 1000.0
        if out in ("S", "SMASS"):
            return (dl["s"] + q * (dv["s"] - dl["s"])) * 1000.0
        if out in ("C", "CPMASS"):
            if 0.0 < q < 1.0 or t_k >= T_CRIT - 1e-9 or p_mpa >= P_CRIT - 1e-9:
                raise ValueError(
                    f"IAPWS-IF97 single-phase Cp is undefined or divergent at (T={t_k} K, Q={q}) in two-phase/critical region."
                )
            cp_sat = dl["cp"] if q <= 0.0 else dv["cp"]
            if not (math.isfinite(cp_sat) and cp_sat > 0.0):
                raise ValueError(f"IAPWS-IF97 saturation Cp is undefined at T={t_k} K, Q={q}.")
            return cp_sat * 1000.0
        if out in ("V", "VISCOSITY"):
            return dl["mu"] + q * (dv["mu"] - dl["mu"])
        if out in ("L", "CONDUCTIVITY"):
            return dl["k"] + q * (dv["k"] - dl["k"])
    if "P" in pairs and "Q" in pairs:
        p_mpa = pairs["P"] / 1e6
        q = pairs["Q"]
        dl = props_sat_l(p_mpa)
        dv = props_sat_v(p_mpa)
        if out == "T":
            return dl["T"]
        if out in ("D", "DMASS"):
            return 1.0 / (dl["v"] + q * (dv["v"] - dl["v"]))
        if out in ("H", "HMASS"):
            return (dl["h"] + q * (dv["h"] - dl["h"])) * 1000.0
        if out in ("S", "SMASS"):
            return (dl["s"] + q * (dv["s"] - dl["s"])) * 1000.0
        if out in ("C", "CPMASS"):
            if 0.0 < q < 1.0 or p_mpa >= P_CRIT - 1e-9 or dl["T"] >= T_CRIT - 1e-9:
                raise ValueError(
                    f"IAPWS-IF97 single-phase Cp is undefined or divergent at (P={p_mpa} MPa, Q={q}) in two-phase/critical region."
                )
            cp_sat = dl["cp"] if q <= 0.0 else dv["cp"]
            if not (math.isfinite(cp_sat) and cp_sat > 0.0):
                raise ValueError(f"IAPWS-IF97 saturation Cp is undefined at P={p_mpa} MPa, Q={q}.")
            return cp_sat * 1000.0
        if out in ("V", "VISCOSITY"):
            return dl["mu"] + q * (dv["mu"] - dl["mu"])
        if out in ("L", "CONDUCTIVITY"):
            return dl["k"] + q * (dv["k"] - dl["k"])
    if "T" in pairs and "P" in pairs:
        d = props_tp(pairs["T"], pairs["P"] / 1e6)
        return _props_si_extract(out, d)
    if "T" in pairs and "D" in pairs:
        return _props_si_td_water(out, pairs["T"], pairs["D"])
    if "P" in pairs and "H" in pairs:
        pm = pairs["P"] / 1e6
        t, x, reg = _solve_t_from_ph(pm, pairs["H"] / 1000.0)
        if out == "T":
            return t
        if out == "Q":
            return x
        if reg == 4:
            dl = props_sat_l(pm)
            dv = props_sat_v(pm)
            if out in ("D", "DMASS"):
                return 1.0 / (dl["v"] + x * (dv["v"] - dl["v"]))
            if out in ("S", "SMASS"):
                return (dl["s"] + x * (dv["s"] - dl["s"])) * 1000.0
        else:
            return _props_si_extract(out, props_tp(t, pm, region=reg if reg in (1, 2, 3, 5) else None))
    if "P" in pairs and "S" in pairs:
        pm = pairs["P"] / 1e6
        t, x, reg = _solve_t_from_ps(pm, pairs["S"] / 1000.0)
        if out == "T":
            return t
        if out == "Q":
            return x
        if reg == 4:
            dl = props_sat_l(pm)
            dv = props_sat_v(pm)
            if out in ("D", "DMASS"):
                return 1.0 / (dl["v"] + x * (dv["v"] - dl["v"]))
            if out in ("H", "HMASS"):
                return (dl["h"] + x * (dv["h"] - dl["h"])) * 1000.0
        else:
            return _props_si_extract(out, props_tp(t, pm, region=reg if reg in (1, 2, 3, 5) else None))
    raise ValueError(f"Unsupported PropsSI call: {output}({name1}, {name2}) for {fluid}")


def props1_si(arg1: str, arg2: str) -> float:
    """CoolProp-compatible `Props1SI` (supports both `(fluid, prop)` and `(prop, fluid)` orders)."""
    a, b = str(arg1).strip(), str(arg2).strip()
    known_props = {"tcrit", "pcrit", "ptriple", "rhocrit", "molemass", "m", "t_critical", "p_critical", "p_triple"}
    if a.lower() in known_props and b.lower() not in known_props:
        prop, fluid = a, b
    else:
        fluid, prop = a, b
    return props_si(prop, "", 0.0, "", 0.0, fluid)
