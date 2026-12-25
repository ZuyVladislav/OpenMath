"""Engineering Monte Carlo tolerance analysis, reliability, and Tornado sensitivity module.

Built strictly on NumPy and SciPy (`scipy.stats`, BSD-3) with full Pint physical-unit
support and zero GPL dependencies.

Functions:
- `monte_carlo(fn, means, stds, n=2000, seed=42)` — stochastic sampling preserving Pint units
- `mc_stats(samples)` — `[mean, std, p05, p50, p95, min, max]` (Pint-unit preserving)
- `mc_prob_fail(samples, limit)` — failure probability P(X > limit) in [0, 1]
- `mc_reliability(samples, limit)` — reliability 1 - P_f = P(X <= limit) in [0, 1]
- `ci_mean(samples, alpha=0.05)` — two-sided Student-t confidence interval `[low, high]`
- `sensitivity_tornado(fn, names, nominal, delta_pct=10)` — sorted `[name, low, high, swing, impact_pct]`
"""

from __future__ import annotations

import math
import time
from typing import Any, Callable

import numpy as np
import pint
from scipy import stats as sp_stats

from openmath.units import get_ureg


def _as_scalar_float(val: Any) -> float:
    if isinstance(val, pint.Quantity):
        if val.dimensionless:
            return float(val.to(get_ureg().dimensionless).magnitude)
        return float(val.magnitude)
    return float(val)


def _as_param_list(val: Any) -> list[Any]:
    """Normalize scalar, Quantity-array, ndarray, or list into a flat list of parameter values."""
    ureg = get_ureg()
    if isinstance(val, pint.Quantity):
        mag = val.magnitude
        if isinstance(mag, np.ndarray):
            return [ureg.Quantity(float(x), val.units) for x in mag.ravel()]
        return [val]
    if isinstance(val, np.ndarray):
        return [x.item() if isinstance(x, np.generic) else x for x in val.ravel()]
    if isinstance(val, (list, tuple)):
        out: list[Any] = []
        for item in val:
            if isinstance(item, (list, tuple)) and len(item) == 1:
                out.append(item[0])
            else:
                out.append(item)
        return out
    return [val]


def _extract_output_unit_and_mag(val: Any, ref_unit: pint.Unit | None) -> tuple[float, pint.Unit | None]:
    if isinstance(val, pint.Quantity):
        if ref_unit is None:
            return float(val.magnitude), val.units
        return float(val.to(ref_unit).magnitude), ref_unit
    return float(val), ref_unit


def monte_carlo(
    fn: Callable[..., Any],
    means: Any,
    stds: Any,
    n: Any = 2000,
    seed: Any = 42,
) -> Any:
    """Run Monte Carlo uncertainty propagation `fn(*X)` for independent normal inputs.

    Returns a 1D array of `n` samples (wrapped in `pint.Quantity` if `fn` returns a Quantity),
    directly compatible with `mc_stats`, `mc_prob_fail`, `mc_reliability`, `ci_mean`,
    and `plot_type="histogram"`.
    """
    if not callable(fn):
        raise TypeError("monte_carlo expects a callable function as its first argument.")
    ureg = get_ureg()
    n_samples = max(2, min(int(round(_as_scalar_float(n))), 100_000))
    seed_i = int(round(_as_scalar_float(seed)))
    rng = np.random.default_rng(seed_i)

    mean_list = _as_param_list(means)
    std_list = _as_param_list(stds)
    if len(mean_list) != len(std_list):
        raise ValueError(f"monte_carlo: len(means)={len(mean_list)} != len(stds)={len(std_list)}.")

    # Generate input sample vectors preserving each parameter's Pint unit
    param_units: list[pint.Unit | None] = []
    param_draws: list[np.ndarray] = []
    for mu, sd in zip(mean_list, std_list):
        u = mu.units if isinstance(mu, pint.Quantity) else (sd.units if isinstance(sd, pint.Quantity) else None)
        mu_f = float(mu.to(u).magnitude) if (u is not None and isinstance(mu, pint.Quantity)) else float(mu)
        sd_f = float(sd.to(u).magnitude) if (u is not None and isinstance(sd, pint.Quantity)) else float(sd)
        if sd_f < 0.0:
            raise ValueError("monte_carlo: standard deviations must be non-negative.")
        draws = rng.normal(loc=mu_f, scale=sd_f, size=n_samples) if sd_f > 0.0 else np.full(n_samples, mu_f, dtype=float)
        param_units.append(u)
        param_draws.append(draws)

    # Fast path: try vectorized evaluation when fn supports NumPy arrays directly
    vec_args = [
        ureg.Quantity(draws, u) if u is not None else draws
        for draws, u in zip(param_draws, param_units)
    ]
    try:
        vec_out = fn(*vec_args)
        out_u = vec_out.units if isinstance(vec_out, pint.Quantity) else None
        out_mag = np.asarray(vec_out.magnitude if isinstance(vec_out, pint.Quantity) else vec_out, dtype=float)
        if out_mag.ndim == 1 and out_mag.size == n_samples:
            return ureg.Quantity(out_mag, out_u) if out_u is not None else out_mag
    except Exception:
        pass

    # Fallback: element-wise evaluation (supports Mathcad programs with scalar if/for)
    t0 = time.monotonic()
    out_arr = np.empty(n_samples, dtype=float)
    out_u: pint.Unit | None = None
    for idx in range(n_samples):
        if (idx & 127) == 0 and (time.monotonic() - t0) > 8.0:
            raise RuntimeError("monte_carlo exceeded 8.0s evaluation budget; reduce n or vectorize fn.")
        row_args = [
            ureg.Quantity(float(draws[idx]), u) if u is not None else float(draws[idx])
            for draws, u in zip(param_draws, param_units)
        ]
        val = fn(*row_args)
        fval, out_u = _extract_output_unit_and_mag(val, out_u)
        out_arr[idx] = fval

    return ureg.Quantity(out_arr, out_u) if out_u is not None else out_arr


def mc_stats(samples: Any) -> Any:
    """Return summary statistics `[mean, std, p05, p50, p95, min, max]` preserving Pint units."""
    ureg = get_ureg()
    u = samples.units if isinstance(samples, pint.Quantity) else None
    arr = np.asarray(samples.magnitude if isinstance(samples, pint.Quantity) else samples, dtype=float).ravel()
    arr = arr[np.isfinite(arr)]
    if arr.size == 0:
        raise ValueError("mc_stats: samples must contain at least one finite value.")
    ddof = 1 if arr.size > 1 else 0
    stats_vec = np.array(
        [
            float(np.mean(arr)),
            float(np.std(arr, ddof=ddof)),
            float(np.percentile(arr, 5.0)),
            float(np.percentile(arr, 50.0)),
            float(np.percentile(arr, 95.0)),
            float(np.min(arr)),
            float(np.max(arr)),
        ],
        dtype=float,
    )
    return ureg.Quantity(stats_vec, u) if u is not None else stats_vec


def mc_prob_fail(samples: Any, limit: Any) -> float:
    """Compute empirical probability of exceedance P(X > limit) in [0, 1], unit-aware."""
    u = samples.units if isinstance(samples, pint.Quantity) else None
    arr = np.asarray(samples.magnitude if isinstance(samples, pint.Quantity) else samples, dtype=float).ravel()
    arr = arr[np.isfinite(arr)]
    if arr.size == 0:
        raise ValueError("mc_prob_fail: samples must contain at least one finite value.")
    if u is not None:
        if isinstance(limit, pint.Quantity):
            lim_f = float(limit.to(u).magnitude)
        else:
            lim_f = float(limit)
    else:
        lim_f = _as_scalar_float(limit)
    return float(np.mean(arr > lim_f))


def mc_reliability(samples: Any, limit: Any) -> float:
    """Compute empirical reliability R = 1 - P_f = P(X <= limit) in [0, 1], unit-aware."""
    return 1.0 - mc_prob_fail(samples, limit)


def ci_mean(samples: Any, alpha: Any = 0.05) -> Any:
    """Two-sided (1 - alpha) Student-t confidence interval `[low, high]` for the mean."""
    ureg = get_ureg()
    u = samples.units if isinstance(samples, pint.Quantity) else None
    arr = np.asarray(samples.magnitude if isinstance(samples, pint.Quantity) else samples, dtype=float).ravel()
    arr = arr[np.isfinite(arr)]
    n = arr.size
    if n < 2:
        raise ValueError("ci_mean requires at least 2 finite samples.")
    a = _as_scalar_float(alpha)
    if not (0.0 < a < 1.0):
        raise ValueError("ci_mean requires 0 < alpha < 1.")
    mean_v = float(np.mean(arr))
    se = float(np.std(arr, ddof=1)) / math.sqrt(n)
    t_crit = float(sp_stats.t.ppf(1.0 - 0.5 * a, df=n - 1))
    bounds = np.array([mean_v - t_crit * se, mean_v + t_crit * se], dtype=float)
    return ureg.Quantity(bounds, u) if u is not None else bounds


def sensitivity_tornado(
    fn: Callable[..., Any],
    names: Any,
    nominal: Any,
    delta_pct: Any = 10.0,
) -> list[list[Any]]:
    """One-at-a-time Tornado sensitivity analysis sorted by descending impact.

    Perturbs each parameter by `+/- delta_pct %` around `nominal` and returns a 2D table
    with rows `[name, low_val, high_val, swing, impact_pct]` (numeric values expressed
    in the nominal output unit so rows are directly JSON-serializable and chart-ready).
    """
    if not callable(fn):
        raise TypeError("sensitivity_tornado expects a callable function as its first argument.")
    name_list = [str(x) for x in _as_param_list(names)]
    nom_list = _as_param_list(nominal)
    if len(name_list) != len(nom_list):
        raise ValueError(f"sensitivity_tornado: len(names)={len(name_list)} != len(nominal)={len(nom_list)}.")
    if not nom_list:
        raise ValueError("sensitivity_tornado requires at least one parameter.")

    frac = abs(_as_scalar_float(delta_pct)) / 100.0
    y_nom_raw = fn(*nom_list)
    _, out_u = _extract_output_unit_and_mag(y_nom_raw, None)

    rows_raw: list[tuple[str, float, float, float]] = []
    for idx, pname in enumerate(name_list):
        p_nom = nom_list[idx]
        p_lo = p_nom * (1.0 - frac)
        p_hi = p_nom * (1.0 + frac)
        args_lo = list(nom_list)
        args_lo[idx] = p_lo
        args_hi = list(nom_list)
        args_hi[idx] = p_hi
        y_lo, out_u = _extract_output_unit_and_mag(fn(*args_lo), out_u)
        y_hi, out_u = _extract_output_unit_and_mag(fn(*args_hi), out_u)
        swing = abs(y_hi - y_lo)
        rows_raw.append((pname, y_lo, y_hi, swing))

    total_swing = sum(r[3] for r in rows_raw)
    rows_raw.sort(key=lambda r: -r[3])
    result: list[list[Any]] = []
    for pname, y_lo, y_hi, swing in rows_raw:
        impact = (100.0 * swing / total_swing) if total_swing > 1e-15 else 0.0
        result.append([pname, round(y_lo, 6), round(y_hi, 6), round(swing, 6), round(impact, 2)])
    return result


def make_uncertainty_builtins() -> dict[str, Any]:
    """Return Monte Carlo, reliability, and sensitivity built-in functions."""
    return {
        "monte_carlo": monte_carlo,
        "mc_stats": mc_stats,
        "mc_prob_fail": mc_prob_fail,
        "mc_reliability": mc_reliability,
        "ci_mean": ci_mean,
        "sensitivity_tornado": sensitivity_tornado,
    }
