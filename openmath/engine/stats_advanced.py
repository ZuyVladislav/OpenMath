"""Engineering hypothesis testing, confidence intervals, Principal Component Analysis (PCA),
and Savitzky-Golay sensor signal smoothing.

Built strictly on NumPy and SciPy (`scipy.stats`, `scipy.signal`, BSD-3)
with Pint physical-unit support and zero GPL dependencies.

Functions:
- `anova_oneway(*groups)` — one-way ANOVA F-test
- `shapiro_test(x)` — Shapiro-Wilk normality test
- `mann_whitney(x, y, alternative="two-sided")` — Mann-Whitney U non-parametric test
- `ttest_welch(x, y, alternative="two-sided")` — Welch's two-sample unequal-variance t-test
- `chi2_gof(observed, expected=None)` — Pearson chi-square goodness-of-fit test
- `conf_interval_mean(x, confidence=0.95)` — Student-t confidence interval for sample mean
- `pca_decompose(X, n_components=2)` — SVD PCA (`components`, `explained_variance_ratio`, `scores`)
- `savgol_smooth(y, window_length=7, polyorder=2)` — Savitzky-Golay smoothing (preserves Pint units)
"""

from __future__ import annotations

import math
from typing import Any

import numpy as np
import pint
from scipy import signal as sp_signal
from scipy import stats as sp_stats

from openmath.units import get_ureg


def _as_dimless(val: Any) -> float:
    if isinstance(val, pint.Quantity):
        if val.dimensionless:
            return float(val.to(get_ureg().dimensionless).magnitude)
        return float(val.magnitude)
    return float(val)


def _as_1d_float(seq: Any, target_unit: pint.Unit | None = None) -> tuple[np.ndarray, pint.Unit | None]:
    if isinstance(seq, pint.Quantity):
        if target_unit is not None:
            return np.asarray(seq.to(target_unit).magnitude, dtype=float).ravel(), target_unit
        return np.asarray(seq.magnitude, dtype=float).ravel(), seq.units
    raw = np.asarray(seq, dtype=object).ravel()
    if raw.size > 0 and isinstance(raw[0], pint.Quantity):
        u0 = target_unit if target_unit is not None else raw[0].units
        return np.array([float(v.to(u0).magnitude) for v in raw], dtype=float), u0
    return np.asarray(seq, dtype=float).ravel(), target_unit


# ----------------------------------------------------------------------
# 1. Hypothesis Testing & Confidence Intervals
# ----------------------------------------------------------------------


def anova_oneway(*groups: Any) -> dict[str, Any]:
    """One-way ANOVA F-test across 2+ sample groups (`anova_oneway(g1, g2, ...)` or list of groups)."""
    raw_groups = list(groups)
    if len(raw_groups) == 1 and isinstance(raw_groups[0], (list, tuple)):
        if raw_groups[0] and isinstance(raw_groups[0][0], (list, tuple, np.ndarray, pint.Quantity)):
            raw_groups = list(raw_groups[0])
    if len(raw_groups) < 2:
        raise ValueError("anova_oneway requires at least 2 sample groups.")

    arrays: list[np.ndarray] = []
    common_u: pint.Unit | None = None
    for idx, grp in enumerate(raw_groups):
        arr, u = _as_1d_float(grp, target_unit=common_u)
        if idx == 0:
            common_u = u
        if arr.size < 2:
            raise ValueError(f"anova_oneway group {idx} must have at least 2 observations.")
        arrays.append(arr)

    res = sp_stats.f_oneway(*arrays)
    k = len(arrays)
    n_tot = sum(a.size for a in arrays)
    f_stat = float(res.statistic)
    p_val = float(res.pvalue)
    return {
        "kind": "anova_oneway",
        "F_stat": f_stat,
        "p_value": p_val,
        "df_between": int(k - 1),
        "df_within": int(n_tot - k),
        "significant_05": bool(p_val < 0.05),
    }


def shapiro_test(x: Any) -> dict[str, Any]:
    """Shapiro-Wilk normality test returning `W_stat`, `p_value`, and `normal_05`."""
    arr, _ = _as_1d_float(x)
    if arr.size < 3:
        raise ValueError("shapiro_test requires at least 3 observations.")
    res = sp_stats.shapiro(arr)
    w_stat = float(res.statistic)
    p_val = float(res.pvalue)
    return {
        "kind": "shapiro_test",
        "W_stat": w_stat,
        "p_value": p_val,
        "normal_05": bool(p_val >= 0.05),
    }


def mann_whitney(x: Any, y: Any, alternative: str = "two-sided") -> dict[str, Any]:
    """Non-parametric Mann-Whitney U rank test between two independent samples."""
    x_arr, u0 = _as_1d_float(x)
    y_arr, _ = _as_1d_float(y, target_unit=u0)
    if x_arr.size < 1 or y_arr.size < 1:
        raise ValueError("mann_whitney requires non-empty samples x and y.")
    alt = str(alternative or "two-sided").strip().lower()
    res = sp_stats.mannwhitneyu(x_arr, y_arr, alternative=alt)
    u_stat = float(res.statistic)
    p_val = float(res.pvalue)
    return {
        "kind": "mann_whitney",
        "U_stat": u_stat,
        "p_value": p_val,
        "significant_05": bool(p_val < 0.05),
    }


def ttest_welch(x: Any, y: Any, alternative: str = "two-sided") -> dict[str, Any]:
    """Welch's two-sample unequal-variance t-test (Pint-aware)."""
    x_arr, u0 = _as_1d_float(x)
    y_arr, _ = _as_1d_float(y, target_unit=u0)
    if x_arr.size < 2 or y_arr.size < 2:
        raise ValueError("ttest_welch requires at least 2 observations in each sample.")
    alt = str(alternative or "two-sided").strip().lower()
    res = sp_stats.ttest_ind(x_arr, y_arr, equal_var=False, alternative=alt)
    t_stat = float(res.statistic)
    p_val = float(res.pvalue)
    return {
        "kind": "ttest_welch",
        "t_stat": t_stat,
        "p_value": p_val,
        "mean_diff": float(np.mean(x_arr) - np.mean(y_arr)),
        "significant_05": bool(p_val < 0.05),
    }


def chi2_gof(observed: Any, expected: Any = None) -> dict[str, Any]:
    """Pearson chi-square goodness-of-fit test (`expected=None` tests uniform distribution)."""
    obs, _ = _as_1d_float(observed)
    if obs.size < 2:
        raise ValueError("chi2_gof requires at least 2 frequency bins.")
    if expected is None:
        res = sp_stats.chisquare(obs)
    else:
        exp_arr, _ = _as_1d_float(expected)
        if exp_arr.size != obs.size:
            raise ValueError(f"chi2_gof length mismatch: observed={obs.size} vs expected={exp_arr.size}.")
        res = sp_stats.chisquare(obs, f_exp=exp_arr)
    chi2_s = float(res.statistic)
    p_val = float(res.pvalue)
    return {
        "kind": "chi2_gof",
        "chi2_stat": chi2_s,
        "p_value": p_val,
        "df": int(obs.size - 1),
        "significant_05": bool(p_val < 0.05),
    }


def conf_interval_mean(x: Any, confidence: Any = 0.95) -> dict[str, Any]:
    """Student-t confidence interval for the population mean."""
    arr, u0 = _as_1d_float(x)
    n = int(arr.size)
    if n < 2:
        raise ValueError("conf_interval_mean requires at least 2 observations.")
    conf = _as_dimless(confidence)
    if not (0.0 < conf < 1.0):
        raise ValueError(f"confidence must be strictly between 0 and 1, got {conf}.")
    mean_v = float(np.mean(arr))
    sem = float(np.std(arr, ddof=1) / math.sqrt(n))
    t_crit = float(sp_stats.t.ppf(0.5 * (1.0 + conf), df=n - 1))
    hw = t_crit * sem
    return {
        "kind": "conf_interval_mean",
        "mean": mean_v,
        "lower": mean_v - hw,
        "upper": mean_v + hw,
        "half_width": hw,
        "confidence": conf,
        "n": n,
        "unit": str(u0) if u0 is not None else "",
    }


# ----------------------------------------------------------------------
# 2. Principal Component Analysis (SVD) & Savitzky-Golay Smoothing
# ----------------------------------------------------------------------


def pca_decompose(X: Any, n_components: Any = 2) -> dict[str, Any]:
    """Principal Component Analysis via centered SVD (`X = mean + scores @ components`).

    Returns JSON-serializable dict with `components`, `explained_variance`,
    `explained_variance_ratio`, `scores`, and `mean`.
    """
    raw = X.magnitude if isinstance(X, pint.Quantity) else X
    arr = np.asarray(raw, dtype=float)
    if arr.ndim != 2 or arr.shape[0] < 2 or arr.shape[1] < 1:
        raise ValueError("pca_decompose expects a 2D data matrix with at least 2 rows and 1 column.")
    n_samples, n_features = arr.shape
    k = max(1, min(int(round(_as_dimless(n_components))), min(n_samples, n_features)))

    mean_vec = np.mean(arr, axis=0)
    Xc = arr - mean_vec
    U, s, Vt = np.linalg.svd(Xc, full_matrices=False)

    exp_var_all = (s ** 2) / max(1, n_samples - 1)
    tot_var = float(np.sum(exp_var_all))
    exp_ratio_all = exp_var_all / tot_var if tot_var > 1e-18 else np.zeros_like(exp_var_all)

    components = Vt[:k, :]
    scores = U[:, :k] * s[:k]
    return {
        "kind": "pca_decompose",
        "n_components": k,
        "components": components.tolist(),
        "explained_variance": exp_var_all[:k].tolist(),
        "explained_variance_ratio": exp_ratio_all[:k].tolist(),
        "scores": scores.tolist(),
        "mean": mean_vec.tolist(),
    }


def savgol_smooth(y: Any, window_length: Any = 7, polyorder: Any = 2) -> Any:
    """Smooth noisy 1D sensor data via Savitzky-Golay polynomial filter (preserves Pint units)."""
    arr, u0 = _as_1d_float(y)
    if arr.size < 3:
        raise ValueError("savgol_smooth requires a signal of length >= 3.")
    win = int(round(_as_dimless(window_length)))
    poly = int(round(_as_dimless(polyorder)))
    if win % 2 == 0:
        win += 1
    if win > arr.size:
        win = arr.size if (arr.size % 2 == 1) else (arr.size - 1)
    if win < 3 or poly < 0 or poly >= win:
        raise ValueError(f"Invalid Savitzky-Golay parameters: window_length={win}, polyorder={poly} for len={arr.size}.")
    smoothed = np.asarray(sp_signal.savgol_filter(arr, window_length=win, polyorder=poly), dtype=float)
    return get_ureg().Quantity(smoothed, u0) if u0 is not None else smoothed


def make_stats_advanced_builtins() -> dict[str, Any]:
    """Return advanced statistics, hypothesis tests, PCA, and sensor-smoothing built-ins."""
    return {
        "anova_oneway": anova_oneway,
        "shapiro_test": shapiro_test,
        "mann_whitney": mann_whitney,
        "ttest_welch": ttest_welch,
        "chi2_gof": chi2_gof,
        "conf_interval_mean": conf_interval_mean,
        "pca_decompose": pca_decompose,
        "savgol_smooth": savgol_smooth,
    }
