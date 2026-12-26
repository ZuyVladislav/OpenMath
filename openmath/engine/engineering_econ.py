"""Engineering economics (NPV, IRR, Payback, Annuity, LCOE) and system reliability
per GOST 27.002 (series/parallel/k-of-n, 2-parameter Weibull reliability, MTTF, rank regression).

Built strictly on NumPy and SciPy (`scipy.optimize`, `scipy.special`, BSD-3)
with Pint physical-unit support (`RUB`, `kRUB`, `kWh`, `hour`, `year`) and zero GPL.

Engineering Economics:
- `npv_cashflow(rate, cashflows)` — Net Present Value (preserves currency units)
- `irr_cashflow(cashflows)` — Internal Rate of Return via `brentq`
- `payback_period(cashflows, rate=0)` — simple or discounted payback period
- `annuity_payment(principal, rate, n_periods)` — fixed periodic annuity payment
- `lcoe_energy(capex, opex_annual, energy_annual, rate, life_years)` — Levelized Cost of Energy

System Reliability (GOST 27.002):
- `reliability_series(R_vec)` — series system reliability `prod(R_i)`
- `reliability_parallel(R_vec)` — parallel redundant system reliability `1 - prod(1 - R_i)`
- `reliability_k_of_n(k, n, R)` — k-out-of-n majority voting system reliability
- `weibull_reliability(t, beta, eta)` — `exp(-(t / eta)^beta)` (Pint time-unit aware)
- `weibull_mttf(beta, eta)` — `eta * Gamma(1 + 1 / beta)` (preserves Pint time unit)
- `weibull_fit(failure_times)` — Benard median-rank Weibull regression returning `[beta, eta, R2]`
"""

from __future__ import annotations

import math
from typing import Any

import numpy as np
import pint
from scipy import optimize as sp_opt
from scipy import special as sp_spec

from openmath.units import get_ureg, simplify_quantity


def _as_dimless(val: Any) -> float:
    if isinstance(val, pint.Quantity):
        if val.dimensionless:
            return float(val.to(get_ureg().dimensionless).magnitude)
        return float(val.magnitude)
    return float(val)


def _extract_1d_with_unit(seq: Any) -> tuple[np.ndarray, pint.Unit | None]:
    """Convert 1D array/list/Quantity into `(float_1d_array, common_unit_or_None)`."""
    if isinstance(seq, pint.Quantity):
        return np.asarray(seq.magnitude, dtype=float).ravel(), seq.units
    raw = list(np.asarray(seq, dtype=object).ravel())
    if not raw:
        return np.array([], dtype=float), None
    first_u: pint.Unit | None = None
    for item in raw:
        if isinstance(item, pint.Quantity):
            first_u = item.units
            break
    if first_u is not None:
        vals: list[float] = []
        for item in raw:
            if isinstance(item, pint.Quantity):
                vals.append(float(item.to(first_u).magnitude))
            else:
                vals.append(float(item))
        return np.asarray(vals, dtype=float), first_u
    return np.asarray([float(x) for x in raw], dtype=float), None


# ----------------------------------------------------------------------
# 1. Engineering Economics (TEO)
# ----------------------------------------------------------------------


def npv_cashflow(rate: Any, cashflows: Any) -> Any:
    """Compute Net Present Value `sum_{t=0..n} CF_t / (1 + rate)^t`, preserving currency units."""
    r = _as_dimless(rate)
    if r <= -1.0:
        raise ValueError("npv_cashflow requires discount rate > -1.")
    cfs, unit = _extract_1d_with_unit(cashflows)
    if cfs.size == 0:
        raise ValueError("npv_cashflow requires a non-empty cashflows vector.")
    t_idx = np.arange(cfs.size, dtype=float)
    npv_val = float(np.sum(cfs / ((1.0 + r) ** t_idx)))
    return get_ureg().Quantity(npv_val, unit) if unit is not None else npv_val


def irr_cashflow(cashflows: Any) -> float:
    """Compute Internal Rate of Return `r` solving `NPV(r, cashflows) = 0` via `brentq`."""
    cfs, _ = _extract_1d_with_unit(cashflows)
    if cfs.size < 2:
        raise ValueError("irr_cashflow requires at least 2 cashflow periods.")
    if not (np.any(cfs < 0.0) and np.any(cfs > 0.0)):
        raise ValueError("irr_cashflow requires at least one sign change in cashflows.")

    t_idx = np.arange(cfs.size, dtype=float)

    def _npv(r: float) -> float:
        return float(np.sum(cfs / ((1.0 + r) ** t_idx)))

    # Scan candidate brackets from economically realistic rates outward
    grid = [
        -0.999, -0.99, -0.95, -0.9, -0.8, -0.6, -0.4, -0.2, -0.1, -0.05, 0.0,
        0.02, 0.05, 0.1, 0.15, 0.2, 0.3, 0.5, 0.75, 1.0, 1.5, 2.0, 3.0, 5.0,
        10.0, 25.0, 50.0, 100.0,
    ]
    roots: list[float] = []
    for a, b in zip(grid[:-1], grid[1:]):
        fa, fb = _npv(a), _npv(b)
        if abs(fa) < 1e-12:
            roots.append(a)
        elif fa * fb < 0.0:
            try:
                roots.append(float(sp_opt.brentq(_npv, a, b, xtol=1e-12, maxiter=200)))
            except Exception:
                pass
    if not roots:
        raise ValueError("Could not bracket a real IRR in (-0.999, 100.0].")
    # Prefer positive root closest to standard engineering hurdle rate (or smallest |r|)
    pos = [r for r in roots if r >= 0.0]
    return float(min(pos) if pos else min(roots, key=abs))


def payback_period(cashflows: Any, rate: Any = 0.0) -> float:
    """Compute simple (`rate=0`) or discounted (`rate>0`) payback period with linear interpolation."""
    r = _as_dimless(rate)
    if r <= -1.0:
        raise ValueError("payback_period requires discount rate > -1.")
    cfs, _ = _extract_1d_with_unit(cashflows)
    if cfs.size == 0:
        raise ValueError("payback_period requires a non-empty cashflows vector.")
    t_idx = np.arange(cfs.size, dtype=float)
    disc_cfs = cfs / ((1.0 + r) ** t_idx)
    cum = np.cumsum(disc_cfs)
    if cum[0] >= 0.0:
        return 0.0
    for t in range(1, cfs.size):
        if cum[t] >= 0.0:
            prev = float(cum[t - 1])
            step = float(cum[t] - prev)
            if step <= 0.0:
                return float(t)
            return float((t - 1) + (-prev / step))
    raise ValueError("Project does not pay back within the given cashflow horizon.")


def annuity_payment(principal: Any, rate: Any, n_periods: Any) -> Any:
    """Compute fixed periodic annuity payment `A = P * r * (1+r)^n / ((1+r)^n - 1)`."""
    r = _as_dimless(rate)
    n = _as_dimless(n_periods)
    if n <= 0.0:
        raise ValueError("annuity_payment requires n_periods > 0.")
    if r < 0.0:
        raise ValueError("annuity_payment requires non-negative rate.")
    unit = principal.units if isinstance(principal, pint.Quantity) else None
    p_val = float(principal.magnitude) if isinstance(principal, pint.Quantity) else float(principal)
    if abs(r) < 1e-15:
        pmt = p_val / n
    else:
        fac = (1.0 + r) ** n
        pmt = p_val * (r * fac) / (fac - 1.0)
    return get_ureg().Quantity(float(pmt), unit) if unit is not None else float(pmt)


def lcoe_energy(
    capex: Any,
    opex_annual: Any,
    energy_annual: Any,
    rate: Any,
    life_years: Any,
) -> Any:
    """Compute Levelized Cost of Energy `LCOE = (CAPEX * CRF(r, N) + OPEX_annual) / E_annual`.

    Supports Pint currency and energy units (e.g. `kRUB` / `RUB` and `kWh` / `MWh`).
    """
    r = _as_dimless(rate)
    n = _as_dimless(life_years)
    if n <= 0.0 or r < 0.0:
        raise ValueError("lcoe_energy requires life_years > 0 and rate >= 0.")
    if abs(r) < 1e-15:
        crf = 1.0 / n
    else:
        fac = (1.0 + r) ** n
        crf = (r * fac) / (fac - 1.0)

    # Preserve Pint arithmetic cleanly when units are provided
    has_q = any(isinstance(x, pint.Quantity) for x in (capex, opex_annual, energy_annual))
    if has_q:
        annual_cost = capex * crf + opex_annual
        res = annual_cost / energy_annual
        return simplify_quantity(res) if isinstance(res, pint.Quantity) else float(res)

    e_val = float(energy_annual)
    if e_val <= 0.0:
        raise ValueError("lcoe_energy requires positive energy_annual.")
    return float((float(capex) * crf + float(opex_annual)) / e_val)


# ----------------------------------------------------------------------
# 2. System Reliability (GOST 27.002)
# ----------------------------------------------------------------------


def _validate_probs(arr: np.ndarray, fn_name: str) -> None:
    if arr.size == 0:
        raise ValueError(f"{fn_name} requires a non-empty vector of probabilities.")
    if np.any(arr < -1e-12) or np.any(arr > 1.0 + 1e-12):
        raise ValueError(f"{fn_name} requires all reliability values in [0, 1].")


def reliability_series(R_vec: Any) -> float:
    """Compute series system reliability `R_sys = prod(R_i)`."""
    arr, _ = _extract_1d_with_unit(R_vec)
    _validate_probs(arr, "reliability_series")
    return float(np.prod(np.clip(arr, 0.0, 1.0)))


def reliability_parallel(R_vec: Any) -> float:
    """Compute active parallel redundant system reliability `R_sys = 1 - prod(1 - R_i)`."""
    arr, _ = _extract_1d_with_unit(R_vec)
    _validate_probs(arr, "reliability_parallel")
    return float(1.0 - np.prod(1.0 - np.clip(arr, 0.0, 1.0)))


def reliability_k_of_n(k: Any, n: Any, R: Any) -> float:
    """Compute k-out-of-n system reliability `sum_{i=k..n} C(n, i) * R^i * (1 - R)^(n - i)`."""
    k_i = int(round(_as_dimless(k)))
    n_i = int(round(_as_dimless(n)))
    r_v = _as_dimless(R)
    if n_i < 1 or k_i < 0 or k_i > n_i:
        raise ValueError(f"reliability_k_of_n requires 0 <= k <= n and n >= 1, got k={k_i}, n={n_i}.")
    if not (-1e-12 <= r_v <= 1.0 + 1e-12):
        raise ValueError(f"reliability_k_of_n requires R in [0, 1], got {r_v}.")
    r_c = min(max(r_v, 0.0), 1.0)
    total = 0.0
    for i in range(k_i, n_i + 1):
        total += math.comb(n_i, i) * (r_c ** i) * ((1.0 - r_c) ** (n_i - i))
    return float(min(max(total, 0.0), 1.0))


def weibull_reliability(t: Any, beta: Any, eta: Any) -> float:
    """Compute 2-parameter Weibull reliability `R(t) = exp(-(t / eta)^beta)` (Pint time-aware)."""
    b_v = _as_dimless(beta)
    if b_v <= 0.0:
        raise ValueError("weibull_reliability requires shape parameter beta > 0.")
    if isinstance(t, pint.Quantity) and isinstance(eta, pint.Quantity):
        ratio = float((t / eta).to(get_ureg().dimensionless).magnitude)
    else:
        t_v = _as_dimless(t)
        eta_v = _as_dimless(eta)
        if eta_v <= 0.0:
            raise ValueError("weibull_reliability requires scale parameter eta > 0.")
        ratio = t_v / eta_v
    if ratio < 0.0:
        raise ValueError("weibull_reliability requires t >= 0 and eta > 0.")
    return float(math.exp(-(ratio ** b_v)))


def weibull_mttf(beta: Any, eta: Any) -> Any:
    """Compute 2-parameter Weibull Mean Time To Failure `MTTF = eta * Gamma(1 + 1 / beta)`."""
    b_v = _as_dimless(beta)
    if b_v <= 0.0:
        raise ValueError("weibull_mttf requires shape parameter beta > 0.")
    gamma_fac = float(sp_spec.gamma(1.0 + 1.0 / b_v))
    if isinstance(eta, pint.Quantity):
        if eta.magnitude <= 0.0:
            raise ValueError("weibull_mttf requires scale parameter eta > 0.")
        return get_ureg().Quantity(float(eta.magnitude) * gamma_fac, eta.units)
    eta_v = float(eta)
    if eta_v <= 0.0:
        raise ValueError("weibull_mttf requires scale parameter eta > 0.")
    return float(eta_v * gamma_fac)


def weibull_fit(failure_times: Any) -> list[float]:
    """Fit 2-parameter Weibull `(beta, eta)` via Benard median-rank regression.

    Returns JSON-serializable `[beta, eta, R2]`.
    """
    arr, _ = _extract_1d_with_unit(failure_times)
    if arr.size < 2:
        raise ValueError("weibull_fit requires at least 2 failure time observations.")
    if np.any(arr <= 0.0):
        raise ValueError("weibull_fit requires strictly positive failure times.")

    t_sorted = np.sort(arr)
    n = t_sorted.size
    ranks = (np.arange(1, n + 1, dtype=float) - 0.3) / (n + 0.4)
    x = np.log(t_sorted)
    y = np.log(-np.log(1.0 - ranks))

    # Ordinary least squares y = beta * x + intercept
    x_mean = float(np.mean(x))
    y_mean = float(np.mean(y))
    s_xx = float(np.sum((x - x_mean) ** 2))
    if s_xx <= 1e-18:
        raise ValueError("weibull_fit requires non-identical failure times.")
    beta_hat = float(np.sum((x - x_mean) * (y - y_mean)) / s_xx)
    intercept = y_mean - beta_hat * x_mean
    if beta_hat <= 0.0:
        raise ValueError("weibull_fit failed to estimate positive shape parameter beta.")
    eta_hat = float(math.exp(-intercept / beta_hat))

    y_pred = beta_hat * x + intercept
    ss_res = float(np.sum((y - y_pred) ** 2))
    ss_tot = float(np.sum((y - y_mean) ** 2))
    r2 = 1.0 - (ss_res / ss_tot) if ss_tot > 1e-18 else 1.0
    return [beta_hat, eta_hat, float(r2)]


def make_engineering_econ_builtins() -> dict[str, Any]:
    """Return engineering economics (TEO) and GOST 27.002 reliability built-ins."""
    return {
        "npv_cashflow": npv_cashflow,
        "irr_cashflow": irr_cashflow,
        "payback_period": payback_period,
        "annuity_payment": annuity_payment,
        "lcoe_energy": lcoe_energy,
        "reliability_series": reliability_series,
        "reliability_parallel": reliability_parallel,
        "reliability_k_of_n": reliability_k_of_n,
        "weibull_reliability": weibull_reliability,
        "weibull_mttf": weibull_mttf,
        "weibull_fit": weibull_fit,
    }
