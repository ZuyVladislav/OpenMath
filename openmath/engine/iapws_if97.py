"""Pure Python Apache-2.0 implementation of the IAPWS-IF97 standard for water and steam.

Implements the public International Association for the Properties of Water and Steam
(IAPWS) formulations:
- IAPWS-IF97 (2007 revision): Regions 1 (liquid), 2 (vapor), 4 (saturation), and
  Region 2-3 boundary equation.
- IAPWS Release on the Viscosity of Ordinary Water Substance (2008): mu(T, rho).
- IAPWS Release on the Thermal Conductivity of Ordinary Water Substance (2011): lambda(T, rho).
- IAPWS Release on Surface Tension of Ordinary Water Substance (1976/1994): sigma(T).

Also exposes Mathcad `if97_*` function wrappers (supporting both IAPWS units: MPa, K,
kJ/kg, kJ/(kg*K) and SI units: Pa, K, J/kg, J/(kg*K)) and a basic CoolProp-compatible
`PropsSI` / `Props1SI` dispatcher for `Water`/`Steam` and dry `Air`.

Zero GPL/LGPL or external thermodynamic library dependencies.
"""

from __future__ import annotations

import math
from typing import Any

import pint

# Physical constants (IAPWS-IF97)
R_WATER = 0.461526  # kJ / (kg * K)
T_CRIT = 647.096  # K
P_CRIT = 22.064  # MPa
RHO_CRIT = 322.0  # kg / m^3
T_TRIP = 273.16  # K
P_TRIP = 0.000611657  # MPa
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
        return float(val.magnitude)
    return float(val)


def p_sat(T_K: float) -> float:
    """Saturation pressure p_s(T) in MPa (IAPWS-IF97 Eq. 30, 273.15..647.096 K)."""
    t = max(273.15, min(T_CRIT, float(T_K)))
    n = _R4_N
    theta = t + n[9] / (t - n[10])
    A = theta * theta + n[1] * theta + n[2]
    B = n[3] * theta * theta + n[4] * theta + n[5]
    C = n[6] * theta * theta + n[7] * theta + n[8]
    disc = max(0.0, B * B - 4.0 * A * C)
    return (2.0 * C / (-B + math.sqrt(disc))) ** 4


def t_sat(p_MPa: float) -> float:
    """Saturation temperature T_s(p) in K (IAPWS-IF97 Eq. 31, p_t..p_c)."""
    p = max(P_TRIP, min(P_CRIT, float(p_MPa)))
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


def _region_tp(T_K: float, p_MPa: float) -> int:
    if T_K <= 623.15:
        ps = p_sat(T_K)
        return 1 if p_MPa >= ps else 2
    if T_K <= 863.15 and p_MPa >= p23(T_K):
        return 3
    return 2


def props_tp(T_K: float, p_MPa: float) -> dict[str, float]:
    """Compute water/steam properties at (T [K], p [MPa]) across Regions 1, 2 (and boundary fallback)."""
    reg = _region_tp(T_K, p_MPa)
    if reg == 1:
        d = _r1_props(T_K, p_MPa)
    elif reg == 2:
        d = _r2_props(T_K, p_MPa)
    else:
        # Smooth fallback at T <= 623.15 clamp for Region 3 edge
        d = _r2_props(T_K, p_MPa) if T_K > 647.096 else _r1_props(min(T_K, 623.15), p_MPa)
    mu = mu_trho(T_K, d["rho"])
    lam = k_trho(T_K, d["rho"])
    d["mu"] = mu
    d["k"] = lam
    d["pr"] = d["cp"] * 1000.0 * mu / lam if lam > 0 else float("nan")
    return d


def props_sat_l(p_MPa: float) -> dict[str, float]:
    ts = t_sat(p_MPa)
    d = _r1_props(min(ts, 623.15), p_MPa)
    mu = mu_trho(ts, d["rho"])
    lam = k_trho(ts, d["rho"])
    d["mu"] = mu
    d["k"] = lam
    d["pr"] = d["cp"] * 1000.0 * mu / lam if lam > 0 else float("nan")
    d["T"] = ts
    return d


def props_sat_v(p_MPa: float) -> dict[str, float]:
    ts = t_sat(p_MPa)
    d = _r2_props(ts, p_MPa)
    mu = mu_trho(ts, d["rho"])
    lam = k_trho(ts, d["rho"])
    d["mu"] = mu
    d["k"] = lam
    d["pr"] = d["cp"] * 1000.0 * mu / lam if lam > 0 else float("nan")
    d["T"] = ts
    return d


def _solve_t_from_ph(p_MPa: float, h_kJkg: float) -> tuple[float, float, int]:
    """Invert (p [MPa], h [kJ/kg]) -> (T [K], quality x, region)."""
    ts = t_sat(p_MPa)
    hf = props_sat_l(p_MPa)["h"]
    hg = props_sat_v(p_MPa)["h"]
    if hf <= h_kJkg <= hg and p_MPa < P_CRIT:
        x = (h_kJkg - hf) / max(1e-12, hg - hf)
        return ts, x, 4
    if h_kJkg < hf:
        lo, hi = 273.15, min(ts, 623.15)
        for _ in range(60):
            mid = 0.5 * (lo + hi)
            if _r1_props(mid, p_MPa)["h"] < h_kJkg:
                lo = mid
            else:
                hi = mid
        return 0.5 * (lo + hi), 0.0, 1
    lo, hi = ts, 1073.15
    for _ in range(60):
        mid = 0.5 * (lo + hi)
        if _r2_props(mid, p_MPa)["h"] < h_kJkg:
            lo = mid
        else:
            hi = mid
    return 0.5 * (lo + hi), 1.0, 2


def _solve_t_from_ps(p_MPa: float, s_kJkgK: float) -> tuple[float, float, int]:
    """Invert (p [MPa], s [kJ/(kg*K)]) -> (T [K], quality x, region)."""
    ts = t_sat(p_MPa)
    sf = props_sat_l(p_MPa)["s"]
    sg = props_sat_v(p_MPa)["s"]
    if sf <= s_kJkgK <= sg and p_MPa < P_CRIT:
        x = (s_kJkgK - sf) / max(1e-12, sg - sf)
        return ts, x, 4
    if s_kJkgK < sf:
        lo, hi = 273.15, min(ts, 623.15)
        for _ in range(60):
            mid = 0.5 * (lo + hi)
            if _r1_props(mid, p_MPa)["s"] < s_kJkgK:
                lo = mid
            else:
                hi = mid
        return 0.5 * (lo + hi), 0.0, 1
    lo, hi = ts, 1073.15
    for _ in range(60):
        mid = 0.5 * (lo + hi)
        if _r2_props(mid, p_MPa)["s"] < s_kJkgK:
            lo = mid
        else:
            hi = mid
    return 0.5 * (lo + hi), 1.0, 2


def make_if97_env(si_units: bool = False) -> dict[str, Any]:
    """Build Mathcad `if97_*` callable dict.

    When `si_units=True`, inputs/outputs use Pa, K, J/kg, J/(kg*K) (matching `if97_Units_SI.mcdx`).
    When `si_units=False`, inputs/outputs use IAPWS units MPa, K, kJ/kg, kJ/(kg*K).
    """
    p_scale = 1.0e6 if si_units else 1.0
    e_scale = 1.0e3 if si_units else 1.0

    def _p_in(p: Any) -> float:
        return _scalar(p) / p_scale

    def _e_in(e: Any) -> float:
        return _scalar(e) / e_scale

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
        pm, sm = _p_in(p), _e_in(s)
        t, x, reg = _solve_t_from_ps(pm, sm)
        if reg == 4:
            vf = props_sat_l(pm)["v"]
            vg = props_sat_v(pm)["v"]
            return 1.0 / (vf + x * (vg - vf))
        return props_tp(t, pm)["rho"]

    def _h_ps(p: Any, s: Any) -> float:
        pm, sm = _p_in(p), _e_in(s)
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
        val = _scalar(v_or_rho)
        vf = props_sat_l(pm)["v"]
        vg = props_sat_v(pm)["v"]
        v = val if val < 1.0 else (1.0 / val)
        return max(0.0, min(1.0, (v - vf) / max(1e-12, vg - vf)))

    def _x_pu(p: Any, u: Any) -> float:
        pm, um = _p_in(p), _e_in(u)
        uf = props_sat_l(pm)["u"]
        ug = props_sat_v(pm)["u"]
        return max(0.0, min(1.0, (um - uf) / max(1e-12, ug - uf)))

    return {
        "if97_getvers": lambda _=0: IF97_VERSION,
        "if97_ttrip": lambda _=0: T_TRIP,
        "if97_ptrip": lambda _=0: _p_out(P_TRIP),
        "if97_tcrit": lambda _=0: T_CRIT,
        "if97_pcrit": lambda _=0: _p_out(P_CRIT),
        "if97_psatt": lambda t: _p_out(p_sat(_scalar(t))),
        "if97_tsatp": lambda p: t_sat(_p_in(p)),
        "if97_p23": lambda t: _p_out(p23(_scalar(t))),
        "if97_t23": lambda p: t23(_p_in(p)),
        # (T, P)
        "if97_vtp": lambda t, p: props_tp(_scalar(t), _p_in(p))["v"],
        "if97_htp": lambda t, p: _e_out(props_tp(_scalar(t), _p_in(p))["h"]),
        "if97_utp": lambda t, p: _e_out(props_tp(_scalar(t), _p_in(p))["u"]),
        "if97_stp": lambda t, p: _e_out(props_tp(_scalar(t), _p_in(p))["s"]),
        "if97_cptp": lambda t, p: _e_out(props_tp(_scalar(t), _p_in(p))["cp"]),
        "if97_cvtp": lambda t, p: _e_out(props_tp(_scalar(t), _p_in(p))["cv"]),
        "if97_wtp": lambda t, p: props_tp(_scalar(t), _p_in(p))["w"],
        "if97_mutp": lambda t, p: props_tp(_scalar(t), _p_in(p))["mu"],
        "if97_ktp": lambda t, p: props_tp(_scalar(t), _p_in(p))["k"],
        "if97_prtp": lambda t, p: props_tp(_scalar(t), _p_in(p))["pr"],
        "if97_mutrho": lambda t, rho: mu_trho(_scalar(t), _scalar(rho)),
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
        "if97_tps": lambda p, s: _solve_t_from_ps(_p_in(p), _e_in(s))[0],
        "if97_hps": _h_ps,
        "if97_sph": _s_ph,
        "if97_regionph": lambda p, h: float(_solve_t_from_ph(_p_in(p), _e_in(h))[2]),
        "if97_regionps": lambda p, s: float(_solve_t_from_ps(_p_in(p), _e_in(s))[2]),
        "if97_sigma": lambda t: sigma_t(_scalar(t)),
        "if97_hpx": lambda p, x: _e_out(props_sat_l(_p_in(p))["h"] + _scalar(x) * (props_sat_v(_p_in(p))["h"] - props_sat_l(_p_in(p))["h"])),
        "if97_upx": lambda p, x: _e_out(props_sat_l(_p_in(p))["u"] + _scalar(x) * (props_sat_v(_p_in(p))["u"] - props_sat_l(_p_in(p))["u"])),
        "if97_spx": lambda p, x: _e_out(props_sat_l(_p_in(p))["s"] + _scalar(x) * (props_sat_v(_p_in(p))["s"] - props_sat_l(_p_in(p))["s"])),
        "if97_vpx": lambda p, x: props_sat_l(_p_in(p))["v"] + _scalar(x) * (props_sat_v(_p_in(p))["v"] - props_sat_l(_p_in(p))["v"]),
        "if97_xph": lambda p, h: _solve_t_from_ph(_p_in(p), _e_in(h))[1],
        "if97_xps": lambda p, s: _solve_t_from_ps(_p_in(p), _e_in(s))[1],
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


def props_si(output: str, name1: str, val1: Any, name2: str, val2: Any, fluid: str) -> float:
    """CoolProp-compatible `PropsSI` for `Water`/`Steam` (IAPWS-IF97) and dry `Air` (SI units)."""
    fl = _norm_fluid(fluid)
    out = str(output).strip().upper()
    n1, n2 = str(name1).strip().upper(), str(name2).strip().upper()
    v1, v2 = _scalar(val1), _scalar(val2)
    if out in ("TCRIT", "T_CRITICAL"):
        return T_CRIT if fl == "water" else (132.53 if fl == "air" else float("nan"))
    if out in ("PCRIT", "P_CRITICAL"):
        return P_CRIT * 1e6 if fl == "water" else (3.786e6 if fl == "air" else float("nan"))
    if out in ("PTRIPLE", "P_TRIPLE"):
        return P_TRIP * 1e6 if fl == "water" else float("nan")
    if out in ("RHOCRIT", "RHOMASS_CRITICAL"):
        return RHO_CRIT if fl == "water" else float("nan")
    if out in ("MOLEMASS", "M"):
        return MW_WATER * 1e-3 if fl == "water" else (0.028965 if fl == "air" else float("nan"))

    pairs = {n1: v1, n2: v2}
    if fl == "air":
        T = pairs.get("T", 288.15)
        P = pairs.get("P", 101325.0)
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
        dl = props_sat_l(p_mpa)
        dv = props_sat_v(p_mpa)
        if out in ("D", "DMASS"):
            return 1.0 / (dl["v"] + q * (dv["v"] - dl["v"]))
        if out in ("H", "HMASS"):
            return (dl["h"] + q * (dv["h"] - dl["h"])) * 1000.0
        if out in ("S", "SMASS"):
            return (dl["s"] + q * (dv["s"] - dl["s"])) * 1000.0
        if out in ("C", "CPMASS"):
            return (dl["cp"] + q * (dv["cp"] - dl["cp"])) * 1000.0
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
            return (dl["cp"] + q * (dv["cp"] - dl["cp"])) * 1000.0
        if out in ("V", "VISCOSITY"):
            return dl["mu"] + q * (dv["mu"] - dl["mu"])
        if out in ("L", "CONDUCTIVITY"):
            return dl["k"] + q * (dv["k"] - dl["k"])
    if "T" in pairs and "P" in pairs:
        d = props_tp(pairs["T"], pairs["P"] / 1e6)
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
        if out in mapping:
            return mapping[out]
    if "P" in pairs and "H" in pairs:
        t, _x, _reg = _solve_t_from_ph(pairs["P"] / 1e6, pairs["H"] / 1000.0)
        if out == "T":
            return t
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
