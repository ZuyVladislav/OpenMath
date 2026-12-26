"""Tests for Winkler foundation beam FEM, zero-phase DSP sensor filters, and sparse network solvers."""

from __future__ import annotations

import pathlib

import numpy as np
import pint
import pytest

from openmath.audit_sheet import audit_worksheet
from openmath.checks import extract_design_checks
from openmath.engine.dsp_graphs_pro import (
    bandpass_filter_signal,
    max_flow_network,
    notch_filter_signal,
    shortest_path_network,
)
from openmath.engine.evaluator import evaluate_worksheet
from openmath.engine.fem_winkler_beam import fem_winkler_beam
from openmath.exporters.docx_exporter import export_docx
from openmath.exporters.pdf_exporter import export_pdf
from openmath.linter import lint_worksheet
from openmath.models import Worksheet
from openmath.units import get_ureg


ROOT = pathlib.Path(__file__).resolve().parent.parent


def test_winkler_beam_analytical_infinite_beam_accuracy() -> None:
    """Long free-free beam under central point load matches closed-form Winkler solution (< 1%)."""
    ureg = get_ureg()
    L = 20.0 * ureg.m
    EI = 5.0e7 * ureg.N * ureg.m**2
    k_soil = 2.0e7 * ureg.N / ureg.m**2
    P = 100.0 * ureg.kN

    beta = (2.0e7 / (4.0 * 5.0e7)) ** 0.25
    w0_exact_mm = (100.0e3 * beta) / (2.0 * 2.0e7) * 1e3
    M0_exact_kNm = (100.0e3 / (4.0 * beta)) * 1e-3
    p0_exact_kPa = (2.0e7 * (w0_exact_mm * 1e-3)) * 1e-3

    res = fem_winkler_beam(L, EI, k_soil, [["point", 10.0 * ureg.m, P]], bc="free_free", n_elem=80)

    w_fem = float(res["w_max"].to("mm").magnitude)
    M_fem = float(res["M_max"].to("kN * m").magnitude)
    p_fem = float(res["p_max"].to("kPa").magnitude)

    assert abs(w_fem - w0_exact_mm) / w0_exact_mm < 0.01
    assert abs(M_fem - M0_exact_kNm) / M0_exact_kNm < 0.01
    assert abs(p_fem - p0_exact_kPa) / p0_exact_kPa < 0.01
    assert res["x_m"].shape == (81,)
    assert res["w_mm"].shape == (81,)
    assert res["M_kNm"].shape == (81,)
    assert res["Q_kN"].shape == (81,)
    assert res["p_kPa"].shape == (81,)


def test_winkler_beam_boundary_conditions_and_udl() -> None:
    """Verify simply_supported and cantilever BCs with UDL and volumetric C_z stiffness."""
    ureg = get_ureg()
    L = 6.0 * ureg.m
    EI = 1.0e7 * ureg.N * ureg.m**2
    q = 10.0 * ureg.kN / ureg.m

    # With k_soil = 0, simply supported beam under uniform q has exact w_max = 5 q L^4 / (384 EI)
    res_ss = fem_winkler_beam(L, EI, 0.0 * ureg.Pa, [["udl", 0.0, L, q]], bc="simply_supported", n_elem=40)
    w_exact_mm = (5.0 * 10e3 * (6.0**4) / (384.0 * 1.0e7)) * 1e3
    M_exact_kNm = (10.0 * 36.0 / 8.0)
    assert abs(float(res_ss["w_max"].to("mm").magnitude) - w_exact_mm) / w_exact_mm < 1e-3
    assert abs(float(res_ss["M_max"].to("kN * m").magnitude) - M_exact_kNm) / M_exact_kNm < 2e-3
    assert abs(res_ss["w_mm"][0]) < 1e-9
    assert abs(res_ss["w_mm"][-1]) < 1e-9

    # Cantilever with Winkler subgrade reduces tip deflection vs unsupported cantilever
    res_cant_free = fem_winkler_beam(L, EI, 0.0, [[6.0, 20000.0]], bc="cantilever", n_elem=30)
    res_cant_soil = fem_winkler_beam(
        L,
        EI,
        15.0 * ureg.MN / ureg.m**3,
        [[6.0, 20000.0]],
        bc="cantilever",
        n_elem=30,
        b_width=0.8 * ureg.m,
    )
    assert float(res_cant_soil["w_max"].magnitude) < float(res_cant_free["w_max"].magnitude)
    assert abs(res_cant_soil["w_mm"][0]) < 1e-9


def test_dsp_filters_preserve_pint_units_and_reject_noise() -> None:
    """Zero-phase notch and bandpass filters preserve Pint units and strongly attenuate out-of-band hum."""
    ureg = get_ureg()
    fs = 1000.0
    t = np.arange(0.0, 2.0, 1.0 / fs)
    clean = np.sin(2.0 * np.pi * 12.0 * t)
    hum = 0.8 * np.sin(2.0 * np.pi * 50.0 * t)
    hf = 0.5 * np.sin(2.0 * np.pi * 180.0 * t)

    sig_notch_in = (clean + hum) * ureg.mV
    y_notch = notch_filter_signal(sig_notch_in, fs * ureg.Hz, f0=50.0 * ureg.Hz, Q_factor=30.0)
    assert isinstance(y_notch, pint.Quantity)
    assert y_notch.units == ureg.mV
    # Measure 50 Hz spectral attenuation in the steady interior
    interior = slice(300, -300)
    err_notch = float(np.sqrt(np.mean((y_notch.magnitude[interior] - clean[interior]) ** 2)))
    assert err_notch < 0.05

    sig_bp_in = (clean + hum + hf) * ureg.mV
    y_bp = bandpass_filter_signal(sig_bp_in, fs * ureg.Hz, f_low=5.0 * ureg.Hz, f_high=25.0 * ureg.Hz, order=4)
    assert isinstance(y_bp, pint.Quantity)
    assert y_bp.units == ureg.mV
    err_bp = float(np.sqrt(np.mean((y_bp.magnitude[interior] - clean[interior]) ** 2)))
    assert err_bp < 0.05


def test_network_shortest_path_and_max_flow() -> None:
    """Verify Dijkstra shortest path and Dinic/Edmonds-Karp max flow with Pint units and float capacities."""
    ureg = get_ureg()
    adj = (
        np.array(
            [
                [0.0, 4.0, 2.0, 0.0, 0.0],
                [0.0, 0.0, 5.0, 10.0, 0.0],
                [0.0, 0.0, 0.0, 3.0, 0.0],
                [0.0, 0.0, 0.0, 0.0, 1.0],
                [0.0, 0.0, 0.0, 0.0, 0.0],
            ],
            dtype=float,
        )
        * ureg.km
    )
    sp = shortest_path_network(adj, 0, 4)
    assert sp["reachable"] is True
    assert isinstance(sp["distance"], pint.Quantity)
    assert abs(float(sp["distance"].to("km").magnitude) - 6.0) < 1e-9
    assert sp["path"].tolist() == [0.0, 2.0, 3.0, 4.0]

    # Classic CLRS max-flow network (exact optimum = 23) scaled by 0.5 to test fractional float capacities (11.5)
    cap = (
        np.array(
            [
                [0, 16, 13, 0, 0, 0],
                [0, 0, 10, 12, 0, 0],
                [0, 4, 0, 0, 14, 0],
                [0, 0, 9, 0, 0, 20],
                [0, 0, 0, 7, 0, 4],
                [0, 0, 0, 0, 0, 0],
            ],
            dtype=float,
        )
        * 0.5
        * (ureg.m**3 / ureg.s)
    )
    mf = max_flow_network(cap, 0, 5)
    assert isinstance(mf["max_flow"], pint.Quantity)
    assert abs(float(mf["max_flow"].to("m**3 / s").magnitude) - 11.5) < 1e-6
    assert mf["flow_matrix"].magnitude.shape == (6, 6)
    # Flow conservation at source equals max_flow
    assert abs(float(np.sum(mf["flow_matrix"].magnitude[0, :])) - 11.5) < 1e-6


def test_winkler_foundation_beam_official_example_audit_and_exports(tmp_path: pathlib.Path) -> None:
    """Official example passes lint --strict, checks --strict, audit Grade A (100/100), and PDF/DOCX exports."""
    ex_path = ROOT / "examples" / "winkler_foundation_beam_fem.omath.json"
    assert ex_path.is_file()

    ws = Worksheet.model_validate_json(ex_path.read_text(encoding="utf-8"))
    ev = evaluate_worksheet(ws)
    for r in ev.regions:
        if r.kind in ("math", "plot"):
            assert r.result is not None and r.result.ok is True, f"Region {r.id} failed: {r.result}"

    lint_rep = lint_worksheet(ex_path, strict=True)
    assert lint_rep.error_count == 0 and lint_rep.warning_count == 0

    chk_rep = extract_design_checks(ev)
    assert chk_rep.total_checks == 3 and chk_rep.failed == 0

    audit_rep = audit_worksheet(ex_path)
    assert audit_rep.grade == "A" and audit_rep.score == 100

    pdf_out = tmp_path / "winkler_beam.pdf"
    docx_out = tmp_path / "winkler_beam.docx"
    export_pdf(ev, pdf_out)
    export_docx(ev, docx_out)
    assert pdf_out.is_file() and pdf_out.stat().st_size > 2000
    assert docx_out.is_file() and docx_out.stat().st_size > 2000
