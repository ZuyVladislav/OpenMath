"""Heat exchangers and convective heat transfer engineering library with Pint units.

Provides:
- Log-mean temperature difference (LMTD): `lmtd_counterflow`, `lmtd_parallel` [K]
- Effectiveness-NTU correlations: `hx_ntu_effectiveness(NTU, C_r, flow=...)`
  for `counterflow`, `parallel`, `shell_tube_1_2`, and `crossflow_unmixed`
- Turbulent internal pipe convection Nusselt number: `nusselt_pipe_turbulent(Re, Pr, heating=True, method='dittus_boelter')`
  (Dittus-Boelter & Gnielinski)
- Overall heat transfer coefficient `hx_overall_U` [W/(m^2*K)]
- Required heat transfer area `hx_area_required` [m^2]

Zero external or GPL dependencies.
"""

from __future__ import annotations

import math
from typing import Any

import pint

from openmath.units import get_ureg


def _to_temp_kelvin_or_scalar(val: Any) -> float:
    """Convert temperature to Kelvin (if Pint temperature) or plain float (assumed consistent °C/K scale)."""
    if isinstance(val, pint.Quantity):
        try:
            return float(val.to("K").magnitude)
        except Exception:
            return float(val.magnitude)
    return float(val)


def _to_delta_k(val: Any) -> float:
    if isinstance(val, pint.Quantity):
        try:
            return float(val.to("delta_degC").magnitude)
        except Exception:
            return float(val.to("K").magnitude)
    return float(val)


def _to_unit(val: Any, unit: str) -> float:
    if isinstance(val, pint.Quantity):
        return float(val.to(unit).magnitude)
    return float(val)


def _to_float(val: Any) -> float:
    if isinstance(val, pint.Quantity):
        return float(val.to_base_units().magnitude)
    return float(val)


def _lmtd_from_deltas(dt1: float, dt2: float) -> pint.Quantity:
    if dt1 <= 0 or dt2 <= 0:
        raise ValueError(
            f"Temperature differences must be strictly positive (got dT1={dt1:.3f}, dT2={dt2:.3f}; check temperature cross)."
        )
    if abs(dt1 - dt2) <= 1e-6 * max(dt1, dt2):
        val = 0.5 * (dt1 + dt2)
    else:
        val = (dt1 - dt2) / math.log(dt1 / dt2)
    return get_ureg().Quantity(val, "K")


def lmtd_counterflow(T_h_in: Any, T_h_out: Any, T_c_in: Any, T_c_out: Any) -> pint.Quantity:
    """Compute counter-flow Log-Mean Temperature Difference LMTD [K].

    End differences: ``dT1 = T_h_in - T_c_out``, ``dT2 = T_h_out - T_c_in``.
    """
    thi = _to_temp_kelvin_or_scalar(T_h_in)
    tho = _to_temp_kelvin_or_scalar(T_h_out)
    tci = _to_temp_kelvin_or_scalar(T_c_in)
    tco = _to_temp_kelvin_or_scalar(T_c_out)
    return _lmtd_from_deltas(thi - tco, tho - tci)


def lmtd_parallel(T_h_in: Any, T_h_out: Any, T_c_in: Any, T_c_out: Any) -> pint.Quantity:
    """Compute parallel-flow (co-current) Log-Mean Temperature Difference LMTD [K].

    End differences: ``dT1 = T_h_in - T_c_in``, ``dT2 = T_h_out - T_c_out``.
    """
    thi = _to_temp_kelvin_or_scalar(T_h_in)
    tho = _to_temp_kelvin_or_scalar(T_h_out)
    tci = _to_temp_kelvin_or_scalar(T_c_in)
    tco = _to_temp_kelvin_or_scalar(T_c_out)
    return _lmtd_from_deltas(thi - tci, tho - tco)


def hx_ntu_effectiveness(NTU: Any, C_r: Any, flow: str = "counterflow") -> float:
    """Compute heat exchanger effectiveness epsilon (0..1) via the epsilon-NTU method.

    Args:
        NTU: Number of Transfer Units ``U * A / C_min`` (>= 0).
        C_r: Heat capacity rate ratio ``C_min / C_max`` (0..1).
        flow: ``'counterflow'``, ``'parallel'``, ``'shell_tube_1_2'``, or ``'crossflow_unmixed'``.
    """
    ntu = _to_float(NTU)
    cr = _to_float(C_r)
    if ntu < 0:
        raise ValueError("NTU must be non-negative.")
    if cr < 0 or cr > 1.0 + 1e-9:
        raise ValueError(f"Capacity ratio C_r must lie in [0, 1], got {cr}.")
    cr = min(1.0, max(0.0, cr))
    if ntu == 0:
        return 0.0
    if cr <= 1e-12:
        # Phase change (condenser / evaporator): all flow arrangements collapse to 1 - exp(-NTU)
        return round(1.0 - math.exp(-ntu), 6)

    f = str(flow).strip().lower().replace("-", "_").replace(" ", "_")
    if f in ("counterflow", "counter", "противоток"):
        if abs(cr - 1.0) < 1e-7:
            eps = ntu / (1.0 + ntu)
        else:
            e_term = math.exp(-ntu * (1.0 - cr))
            eps = (1.0 - e_term) / (1.0 - cr * e_term)
    elif f in ("parallel", "cocurrent", "прямоток"):
        eps = (1.0 - math.exp(-ntu * (1.0 + cr))) / (1.0 + cr)
    elif f in ("shell_tube_1_2", "shell_tube", "кожухотрубный"):
        rad = math.sqrt(1.0 + cr * cr)
        e_term = math.exp(-ntu * rad)
        eps = 2.0 / (1.0 + cr + rad * (1.0 + e_term) / max(1e-12, 1.0 - e_term))
    elif f in ("crossflow_unmixed", "crossflow", "перекрестный"):
        # Standard Incropera-DeWitt correlation for both fluids unmixed
        eps = 1.0 - math.exp((ntu ** 0.22 / cr) * (math.exp(-cr * (ntu ** 0.78)) - 1.0))
    else:
        raise KeyError(
            f"Unknown flow arrangement '{flow}'. "
            "Expected 'counterflow', 'parallel', 'shell_tube_1_2', or 'crossflow_unmixed'."
        )
    return round(float(eps), 6)


def nusselt_pipe_turbulent(
    Re: Any,
    Pr: Any,
    heating: Any = True,
    method: str = "dittus_boelter",
) -> float:
    """Compute turbulent internal pipe flow Nusselt number Nu (Dittus-Boelter or Gnielinski).

    Args:
        Re: Reynolds number (recommended Re >= 3000 for Gnielinski, >= 10000 for Dittus-Boelter).
        Pr: Prandtl number (> 0).
        heating: True/1 for fluid heating (n=0.4), False/0 for cooling (n=0.3).
        method: ``'dittus_boelter'`` (default) or ``'gnielinski'``.
    """
    re_f = _to_float(Re)
    pr_f = _to_float(Pr)
    if re_f <= 0 or pr_f <= 0:
        raise ValueError("Reynolds number Re and Prandtl number Pr must be strictly positive.")

    is_heat = bool(heating.magnitude) if isinstance(heating, pint.Quantity) else bool(heating)
    m = str(method).strip().lower()
    if m in ("gnielinski", "гнилински"):
        if re_f <= 1000.0:
            raise ValueError("Gnielinski correlation requires Re > 1000.")
        f_darcy = (0.790 * math.log(re_f) - 1.64) ** (-2.0)
        num = (f_darcy / 8.0) * (re_f - 1000.0) * pr_f
        den = 1.0 + 12.7 * math.sqrt(f_darcy / 8.0) * ((pr_f ** (2.0 / 3.0)) - 1.0)
        return round(num / den, 4)

    n_exp = 0.4 if is_heat else 0.3
    return round(0.023 * (re_f ** 0.8) * (pr_f ** n_exp), 4)


def hx_overall_U(
    h_in: Any,
    h_out: Any,
    wall_thick: Any = 0.0,
    k_wall: Any = 16.0,
    R_foul_in: Any = 0.0,
    R_foul_out: Any = 0.0,
) -> pint.Quantity:
    """Compute overall heat transfer coefficient U [W/(m^2*K)] across a heat exchanger wall.

    Formula: ``1 / U = 1/h_in + R_foul_in + wall_thick/k_wall + R_foul_out + 1/h_out``.
    """
    hi = _to_unit(h_in, "W / (m**2 * K)") if isinstance(h_in, pint.Quantity) else float(h_in)
    ho = _to_unit(h_out, "W / (m**2 * K)") if isinstance(h_out, pint.Quantity) else float(h_out)
    tw = _to_unit(wall_thick, "m") if isinstance(wall_thick, pint.Quantity) else float(wall_thick)
    kw = _to_unit(k_wall, "W / (m * K)") if isinstance(k_wall, pint.Quantity) else float(k_wall)
    rfi = _to_unit(R_foul_in, "m**2 * K / W") if isinstance(R_foul_in, pint.Quantity) else float(R_foul_in)
    rfo = _to_unit(R_foul_out, "m**2 * K / W") if isinstance(R_foul_out, pint.Quantity) else float(R_foul_out)

    if hi <= 0 or ho <= 0 or kw <= 0:
        raise ValueError("Convective coefficients h_in, h_out and wall conductivity k_wall must be positive.")
    if tw < 0 or rfi < 0 or rfo < 0:
        raise ValueError("Wall thickness and fouling resistances must be non-negative.")

    r_tot = (1.0 / hi) + rfi + (tw / kw) + rfo + (1.0 / ho)
    return get_ureg().Quantity(1.0 / r_tot, "W / (m**2 * K)")


def hx_area_required(
    Q_dot: Any,
    U: Any,
    dT_lm: Any,
    F_corr: Any = 1.0,
) -> pint.Quantity:
    """Compute required heat transfer surface area A_req [m^2]: ``A = Q_dot / (U * F_corr * dT_lm)``."""
    q_w = _to_unit(Q_dot, "W") if isinstance(Q_dot, pint.Quantity) else float(Q_dot)
    u_si = _to_unit(U, "W / (m**2 * K)") if isinstance(U, pint.Quantity) else float(U)
    dt_k = _to_delta_k(dT_lm)
    fc = _to_float(F_corr)

    if q_w < 0 or u_si <= 0 or dt_k <= 0 or fc <= 0:
        raise ValueError("hx_area_required needs Q_dot >= 0, U > 0, dT_lm > 0, and F_corr > 0.")
    return get_ureg().Quantity(q_w / (u_si * fc * dt_k), "m**2")
