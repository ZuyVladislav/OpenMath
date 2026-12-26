"""Zero-phase DSP sensor filters and sparse engineering network solvers.

Provides:
- notch_filter_signal(x, fs, f0=50.0, Q_factor=30.0): zero-phase IIR notch filter (50/60 Hz hum rejection)
- bandpass_filter_signal(x, fs, f_low, f_high, order=4): zero-phase Butterworth SOS bandpass filter
- shortest_path_network(adj_matrix, start_idx, end_idx): Dijkstra shortest path via scipy.sparse.csgraph
- max_flow_network(cap_matrix, source_idx, sink_idx): maximum flow via scipy.sparse.csgraph

All functions preserve Pint physical units where supplied.
"""

from __future__ import annotations

import math
from typing import Any

import numpy as np
import pint
from scipy import signal as sp_signal
from scipy.sparse import csr_matrix
from scipy.sparse.csgraph import dijkstra, maximum_flow

from openmath.units import get_ureg


def _to_hz(val: Any) -> float:
    if isinstance(val, pint.Quantity):
        return float(val.to("Hz").magnitude)
    return float(val)


def _to_scalar_float(val: Any) -> float:
    if isinstance(val, pint.Quantity):
        return float(val.magnitude)
    return float(val)


def _to_scalar_int(val: Any) -> int:
    return int(round(_to_scalar_float(val)))


def _extract_signal_1d(x: Any) -> tuple[np.ndarray, pint.Unit | None]:
    """Extract a 1D float numpy array and optional Pint unit from signal input."""
    if isinstance(x, pint.Quantity):
        arr = np.asarray(x.magnitude, dtype=float).ravel()
        return arr, x.units
    if isinstance(x, (list, tuple)) and len(x) > 0 and isinstance(x[0], pint.Quantity):
        unit0 = x[0].units
        arr = np.array([float(v.to(unit0).magnitude) for v in x], dtype=float)
        return arr, unit0
    if isinstance(x, np.ndarray) and x.dtype == object and x.size > 0:
        flat = x.ravel()
        if isinstance(flat[0], pint.Quantity):
            unit0 = flat[0].units
            arr = np.array([float(v.to(unit0).magnitude) for v in flat], dtype=float)
            return arr, unit0
    arr = np.asarray(x, dtype=float).ravel()
    return arr, None


def _extract_matrix_2d(mat: Any) -> tuple[np.ndarray, pint.Unit | None]:
    """Extract a 2D square float numpy array and optional Pint unit."""
    if isinstance(mat, pint.Quantity):
        arr = np.asarray(mat.magnitude, dtype=float)
        unit = mat.units
    elif isinstance(mat, np.ndarray) and mat.dtype == object and mat.size > 0:
        first_q = next((el for el in mat.ravel() if isinstance(el, pint.Quantity)), None)
        if first_q is not None:
            unit = first_q.units
            arr = np.array(
                [
                    [float(el.to(unit).magnitude) if isinstance(el, pint.Quantity) else float(el) for el in row]
                    for row in mat
                ],
                dtype=float,
            )
        else:
            unit = None
            arr = np.asarray(mat, dtype=float)
    else:
        unit = None
        arr = np.asarray(mat, dtype=float)

    if arr.ndim != 2 or arr.shape[0] != arr.shape[1] or arr.shape[0] < 2:
        raise ValueError("Network matrix must be a square 2D matrix of size at least 2x2")
    return arr, unit


def notch_filter_signal(
    x: Any,
    fs: Any,
    f0: Any = 50.0,
    Q_factor: Any = 30.0,
) -> Any:
    """Apply a zero-phase IIR notch filter to remove narrowband interference (e.g. 50/60 Hz).

    Preserves Pint units of the input signal ``x``.
    """
    arr, unit = _extract_signal_1d(x)
    fs_hz = _to_hz(fs)
    f0_hz = _to_hz(f0)
    q_val = _to_scalar_float(Q_factor)

    if arr.size < 12:
        raise ValueError("Signal length must be at least 12 samples for zero-phase notch filtering")
    if fs_hz <= 0.0:
        raise ValueError("Sampling frequency fs must be positive")
    if not (0.0 < f0_hz < 0.5 * fs_hz):
        raise ValueError(f"Notch frequency f0={f0_hz} Hz must lie strictly inside (0, fs/2={0.5 * fs_hz} Hz)")
    if q_val <= 0.0:
        raise ValueError("Quality factor Q_factor must be positive")

    b, a = sp_signal.iirnotch(w0=f0_hz, Q=q_val, fs=fs_hz)
    y = sp_signal.filtfilt(b, a, arr)
    if unit is not None:
        return get_ureg().Quantity(y, unit)
    return y


def bandpass_filter_signal(
    x: Any,
    fs: Any,
    f_low: Any,
    f_high: Any,
    order: Any = 4,
) -> Any:
    """Apply a zero-phase Butterworth SOS bandpass filter to a 1D sensor signal.

    Preserves Pint units of the input signal ``x``.
    """
    arr, unit = _extract_signal_1d(x)
    fs_hz = _to_hz(fs)
    fl_hz = _to_hz(f_low)
    fh_hz = _to_hz(f_high)
    ord_i = _to_scalar_int(order)

    if arr.size < 16:
        raise ValueError("Signal length must be at least 16 samples for zero-phase bandpass filtering")
    if fs_hz <= 0.0:
        raise ValueError("Sampling frequency fs must be positive")
    if not (0.0 < fl_hz < fh_hz < 0.5 * fs_hz):
        raise ValueError(
            f"Passband [{fl_hz}, {fh_hz}] Hz must satisfy 0 < f_low < f_high < fs/2 ({0.5 * fs_hz} Hz)"
        )
    if ord_i < 1 or ord_i > 12:
        raise ValueError("Filter order must be between 1 and 12")

    sos = sp_signal.butter(ord_i, [fl_hz, fh_hz], btype="bandpass", fs=fs_hz, output="sos")
    y = sp_signal.sosfiltfilt(sos, arr)
    if unit is not None:
        return get_ureg().Quantity(y, unit)
    return y


def shortest_path_network(
    adj_matrix: Any,
    start_idx: Any,
    end_idx: Any,
) -> dict[str, Any]:
    """Find the shortest directed path in a weighted engineering network (Dijkstra).

    Zero entries in ``adj_matrix`` denote absence of an edge.
    """
    arr, unit = _extract_matrix_2d(adj_matrix)
    n = arr.shape[0]
    s = _to_scalar_int(start_idx)
    t = _to_scalar_int(end_idx)

    if not (0 <= s < n and 0 <= t < n):
        raise ValueError(f"start_idx={s} and end_idx={t} must be in range [0, {n - 1}]")
    if np.any(arr < 0.0):
        raise ValueError("Dijkstra shortest_path_network requires non-negative edge weights")

    graph = csr_matrix(arr)
    dist_vec, preds = dijkstra(graph, directed=True, indices=s, return_predecessors=True)
    dist_val = float(dist_vec[t])

    if not math.isfinite(dist_val):
        path_nodes: list[int] = []
        reachable = False
    else:
        reachable = True
        path_nodes = [t]
        cur = t
        while cur != s:
            prev = int(preds[cur])
            if prev < 0:
                path_nodes = []
                reachable = False
                break
            path_nodes.append(prev)
            cur = prev
        path_nodes.reverse()

    dist_out: Any = get_ureg().Quantity(dist_val, unit) if unit is not None else dist_val
    return {
        "distance": dist_out,
        "path": np.array(path_nodes, dtype=float),
        "reachable": reachable,
    }


def max_flow_network(
    cap_matrix: Any,
    source_idx: Any,
    sink_idx: Any,
) -> dict[str, Any]:
    """Compute maximum flow through a directed capacitated network (Dinic / Edmonds-Karp).

    Supports both integer and floating-point capacities while preserving Pint units.
    """
    arr, unit = _extract_matrix_2d(cap_matrix)
    n = arr.shape[0]
    s = _to_scalar_int(source_idx)
    t = _to_scalar_int(sink_idx)

    if not (0 <= s < n and 0 <= t < n):
        raise ValueError(f"source_idx={s} and sink_idx={t} must be in range [0, {n - 1}]")
    if s == t:
        raise ValueError("source_idx and sink_idx must be distinct")
    if np.any(arr < 0.0):
        raise ValueError("Capacity matrix must have non-negative entries")

    is_exact_int = bool(np.all(np.abs(arr - np.round(arr)) <= 1e-12))
    max_cap = float(np.max(arr)) if arr.size else 0.0
    if is_exact_int or max_cap == 0.0:
        scale = 1.0
        int_arr = np.round(arr).astype(np.int64)
    else:
        # Scale floats cleanly without risking int64 overflow (max_cap * scale <= 1e12)
        scale = min(1e6, 1e12 / max(max_cap, 1.0))
        int_arr = np.round(arr * scale).astype(np.int64)

    res = maximum_flow(csr_matrix(int_arr), s, t)
    flow_val = float(res.flow_value) / scale
    flow_mat = res.flow.toarray().astype(float) / scale
    # Clip residual reverse-edge signs to show positive directed flow on each arc
    flow_pos = np.maximum(flow_mat, 0.0)

    if unit is not None:
        ureg = get_ureg()
        return {
            "max_flow": ureg.Quantity(flow_val, unit),
            "flow_matrix": ureg.Quantity(flow_pos, unit),
        }
    return {
        "max_flow": flow_val,
        "flow_matrix": flow_pos,
    }


def network_distance(res: Any) -> Any:
    if not isinstance(res, dict) or "distance" not in res:
        raise ValueError("Expected shortest_path_network result dict")
    return res["distance"]


def network_path(res: Any) -> Any:
    if not isinstance(res, dict) or "path" not in res:
        raise ValueError("Expected shortest_path_network result dict")
    return res["path"]


def network_max_flow(res: Any) -> Any:
    if not isinstance(res, dict) or "max_flow" not in res:
        raise ValueError("Expected max_flow_network result dict")
    return res["max_flow"]


def make_dsp_graphs_pro_builtins() -> dict[str, Any]:
    return {
        "notch_filter_signal": notch_filter_signal,
        "bandpass_filter_signal": bandpass_filter_signal,
        "shortest_path_network": shortest_path_network,
        "max_flow_network": max_flow_network,
        "network_distance": network_distance,
        "network_path": network_path,
        "network_max_flow": network_max_flow,
    }
