"""Comprehensive tests for Control Systems (TAU) and Digital Signal Processing (DSP) module."""

from __future__ import annotations

import json
import math
import pathlib

import numpy as np

from openmath.engine.control_dsp import (
    blackman_fn,
    butter_bandpass,
    butter_highpass,
    butter_lowpass,
    convolve_fn,
    hamming_fn,
    hanning_fn,
    kaiser_fn,
    psd_welch,
    tf_bode,
    tf_eval,
    tf_is_stable,
    tf_margins,
    tf_nyquist,
    tf_poles,
    tf_step,
    tf_step_info,
    tf_zeros,
    xcorr_fn,
)
from openmath.engine.evaluator import evaluate_worksheet
from openmath.linter import lint_worksheet
from openmath.models import Region, Worksheet
from openmath.units import get_ureg

REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent


def test_control_lti_poles_zeros_stability_bode_nyquist():
    # First-order lag G(s) = 2 / (s + 4) -> pole = -4, stable = 1, G(0) = 0.5, |G(j*4)| = 2 / sqrt(32)
    assert tf_is_stable([1, 4]) == 1
    assert tf_is_stable([1, -2, 5]) == 0  # RHP poles
    poles = tf_poles([1, 5, 6])
    assert np.allclose(poles, [-3.0, -2.0])
    zeros = tf_zeros([1, -1])
    assert np.allclose(zeros, [1.0])

    g_at_4 = tf_eval([2], [1, 4], 4.0)
    assert math.isclose(abs(g_at_4), 2.0 / math.sqrt(32.0), rel_tol=1e-9)

    # Pint Hz input: f = 1/(2*pi) Hz -> w = 1 rad/s -> G(j) = 1 / (1 + j)
    ureg = get_ureg()
    g_hz = tf_eval([1], [1, 1], ureg.Quantity(1.0 / (2.0 * math.pi), "Hz"))
    assert math.isclose(abs(g_hz), 1.0 / math.sqrt(2.0), rel_tol=1e-6)

    bode = tf_bode([1], [1, 1], 0.1, 10.0, 50)
    assert bode.shape == (50, 3)
    # At w = 1 rad/s: |G| = -3.01 dB, phase = -45 deg
    idx_1 = int(np.argmin(np.abs(bode[:, 0] - 1.0)))
    assert math.isclose(float(bode[idx_1, 1]), -3.0103, abs_tol=0.25)
    assert math.isclose(float(bode[idx_1, 2]), -45.0, abs_tol=2.0)

    nyq = tf_nyquist([1], [1, 1], 0.1, 10.0, 40)
    assert nyq.shape == (40, 3)
    assert np.all(nyq[:, 2] < 0.0)  # Lower half-plane semicircle


def test_control_margins_and_step_response_analytical():
    # Classic 3rd-order open-loop G(s) = 1 / (s + 1)^3 = 1 / (s^3 + 3s^2 + 3s + 1)
    # Phase = -180 deg at w_cg = sqrt(3), where |G(j*sqrt(3))| = 1 / 8 -> GM = 20*log10(8) = 18.0618 dB
    gm_db, pm_deg, w_cg, w_cp = tf_margins([1], [1, 3, 3, 1])
    assert math.isclose(float(w_cg), math.sqrt(3.0), rel_tol=1e-4)
    assert math.isclose(float(gm_db), 20.0 * math.log10(8.0), abs_tol=1e-3)
    assert math.isinf(float(pm_deg))  # |G| <= 1 everywhere, never crosses 0 dB

    # With gain K = 2: G(s) = 2 / (s + 1)^3 -> GM = 20*log10(4) = 12.0412 dB, finite positive PM
    gm2, pm2, w_cg2, w_cp2 = tf_margins([2], [1, 3, 3, 1])
    assert math.isclose(float(gm2), 20.0 * math.log10(4.0), abs_tol=1e-3)
    assert 30.0 < float(pm2) < 90.0
    assert 0.5 < float(w_cp2) < float(w_cg2)

    # Underdamped 2nd-order system: wn = 2 rad/s, zeta = 0.5 -> G(s) = 4 / (s^2 + 2s + 4)
    # Exact overshoot = exp(-pi * zeta / sqrt(1 - zeta^2)) * 100% = 16.303%
    tbl = tf_step([4], [1, 2, 4], 6.0, 200)
    assert tbl.shape == (200, 2)
    assert math.isclose(float(tbl[-1, 1]), 1.0, abs_tol=5e-3)

    y_ss, t_rise, t_peak, os_pct, t_settle = tf_step_info([4], [1, 2, 4])
    exact_os = 100.0 * math.exp(-math.pi * 0.5 / math.sqrt(1.0 - 0.25))
    exact_tp = math.pi / (2.0 * math.sqrt(1.0 - 0.25))
    assert math.isclose(float(y_ss), 1.0, rel_tol=1e-4)
    assert math.isclose(float(os_pct), exact_os, abs_tol=0.25)
    assert math.isclose(float(t_peak), exact_tp, abs_tol=0.05)
    assert 0.5 < float(t_rise) < float(t_peak) < float(t_settle) < 6.0


def test_dsp_windows_butterworth_filters_psd_convolve_xcorr_with_pint():
    ureg = get_ureg()
    assert hanning_fn(16).shape == (16,)
    assert hamming_fn(16).shape == (16,)
    assert blackman_fn(16).shape == (16,)
    assert kaiser_fn(16, 8.6).shape == (16,)

    # Two-tone signal: 50 Hz + 400 Hz sampled at 2 kHz
    fs_q = ureg.Quantity(2.0, "kHz")
    t = np.arange(0, 1000) / 2000.0
    sig_low = np.sin(2.0 * math.pi * 50.0 * t)
    sig_hi = np.sin(2.0 * math.pi * 400.0 * t)
    sig_mix = ureg.Quantity(sig_low + sig_hi, "V")

    # Low-pass at 150 Hz keeps 50 Hz and rejects 400 Hz
    lp = butter_lowpass(sig_mix, ureg.Quantity(150.0, "Hz"), fs_q, order=6)
    assert isinstance(lp, type(sig_mix)) and str(lp.units) == "volt"
    assert float(np.sqrt(np.mean((lp.magnitude[100:-100] - sig_low[100:-100]) ** 2))) < 0.05

    # High-pass at 200 Hz keeps 400 Hz and rejects 50 Hz
    hp = butter_highpass(sig_mix, ureg.Quantity(200.0, "Hz"), fs_q, order=6)
    assert float(np.sqrt(np.mean((hp.magnitude[100:-100] - sig_hi[100:-100]) ** 2))) < 0.05

    # Band-pass 300..500 Hz isolates 400 Hz
    bp = butter_bandpass(sig_mix, ureg.Quantity(300.0, "Hz"), ureg.Quantity(500.0, "Hz"), fs_q, order=4)
    assert float(np.sqrt(np.mean((bp.magnitude[100:-100] - sig_hi[100:-100]) ** 2))) < 0.08

    # Welch PSD detects peak at 400 Hz in high-passed signal
    psd = psd_welch(hp.magnitude, fs_q, nperseg=256)
    f_peak = float(psd[int(np.argmax(psd[:, 1])), 0])
    assert abs(f_peak - 400.0) < 15.0

    # Convolution & cross-correlation
    c = convolve_fn([1, 2, 3], [0, 1, 0.5])
    assert np.allclose(c, [0.0, 1.0, 2.5, 4.0, 1.5])
    xc = xcorr_fn([1, 2, 3])
    assert math.isclose(float(np.max(xc)), 14.0, rel_tol=1e-9)


def test_control_pid_bode_example_evaluates_and_lints_cleanly():
    ex_path = REPO_ROOT / "examples" / "control_pid_bode_stability.omath.json"
    assert ex_path.exists()
    ws = Worksheet.model_validate(json.loads(ex_path.read_text(encoding="utf-8")))
    ev = evaluate_worksheet(ws)
    by_id = {r.id: r for r in ev.regions}

    # Every math & plot region must succeed without errors
    for reg in ev.regions:
        if reg.kind in ("math", "plot"):
            assert reg.result is not None and reg.result.ok, f"Region {reg.id} failed: {reg.result}"

    assert float(by_id["r_stable"].result.value) == 1.0
    assert float(by_id["r_GM"].result.value) > 6.0  # Finite positive gain margin > 6 dB
    assert float(by_id["r_PM"].result.value) > 35.0  # Healthy phase margin > 35 deg
    assert float(by_id["r_wcg"].result.value) > float(by_id["r_wcp"].result.value) > 0.5
    assert 0.0 <= float(by_id["r_os"].result.value) < 40.0
    assert 0.1 < float(by_id["r_ts"].result.value) < 10.0
    assert by_id["r_plot_bode"].result.plot_svg
    assert by_id["r_plot_cl"].result.plot_svg

    # Strict linter: 0 errors, 0 warnings
    report = lint_worksheet(ev)
    assert report.error_count == 0, f"Lint errors: {report.issues}"
    assert report.warning_count == 0, f"Lint warnings: {report.issues}"


def test_worksheet_dsp_expression_pipeline():
    ws = Worksheet(
        regions=[
            Region(id="r1", kind="math", y=10, expression="w := hamming(8)", operator="define"),
            Region(id="r2", kind="math", y=20, expression="length(w)", operator="eval"),
            Region(id="r3", kind="math", y=30, expression="max(xcorr([1, 2, 1]))", operator="eval"),
        ]
    )
    ev = evaluate_worksheet(ws)
    by_id = {r.id: r for r in ev.regions}
    assert float(by_id["r2"].result.value) == 8.0
    assert math.isclose(float(by_id["r3"].result.value), 6.0, rel_tol=1e-9)
