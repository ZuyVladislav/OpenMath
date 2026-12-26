"""Wave W27 tests: official 2D thermal FEM heatsink example (`examples/fem_thermal_2d_heatsink.omath.json`)
and applied numerical mathematics (`milp_solve`, `pchip_interp`, `num_derivative`, `stft_peak_track`).
"""

from __future__ import annotations

import pathlib

import numpy as np
import pytest

from openmath.audit_sheet import audit_worksheet
from openmath.checks import extract_design_checks
from openmath.engine.evaluator import evaluate_worksheet
from openmath.engine.numerical_pro import milp_solve, milp_val, milp_x, num_derivative, pchip_interp, stft_peak_track
from openmath.exporters.docx_exporter import export_docx
from openmath.exporters.pdf_exporter import export_pdf
from openmath.linter import lint_worksheet
from openmath.models import Region, Worksheet
from openmath.units import get_ureg

EXAMPLES_DIR = pathlib.Path(__file__).resolve().parent.parent / "examples"


def test_official_fem_thermal_2d_heatsink_example_audit_checks_and_exports(tmp_path: pathlib.Path) -> None:
    ex_path = EXAMPLES_DIR / "fem_thermal_2d_heatsink.omath.json"
    assert ex_path.is_file()

    lint_rep = lint_worksheet(ex_path, strict=True)
    assert lint_rep.error_count == 0, f"Lint errors: {lint_rep.issues}"
    assert lint_rep.warning_count == 0, f"Lint warnings: {lint_rep.issues}"

    ws = Worksheet.model_validate_json(ex_path.read_text(encoding="utf-8"))
    out = evaluate_worksheet(ws)
    for r in out.regions:
        if r.kind in ("math", "plot"):
            assert r.result is not None and r.result.ok, f"Region {r.id} failed: {r.result}"

    checks_rep = extract_design_checks(out)
    assert checks_rep.total_checks >= 2
    assert checks_rep.failed == 0

    audit_rep = audit_worksheet(ex_path)
    assert audit_rep.grade == "A", f"Expected Grade A, got {audit_rep.grade} ({audit_rep.score}): {audit_rep.findings}"
    assert audit_rep.score == 100

    plot_reg = next(r for r in out.regions if r.kind == "plot")
    assert plot_reg.plot_type == "mesh2d"
    assert plot_reg.result is not None
    svg = plot_reg.result.plot_svg or ""
    assert 'data-mesh2d-field="temperature"' in svg
    assert "T [°C]" in svg
    assert svg.count("data-mesh2d-elem=") == 150  # 2 * 15 * 5

    pdf_path = tmp_path / "heatsink_2d.pdf"
    docx_path = tmp_path / "heatsink_2d.docx"
    export_pdf(out, pdf_path)
    export_docx(out, docx_path)
    assert pdf_path.is_file() and pdf_path.stat().st_size > 2000
    assert docx_path.is_file() and docx_path.stat().st_size > 2000


def test_milp_solve_integer_selection_and_worksheet_integration() -> None:
    # Select integer count of pump units (x0, x1) minimizing cost 5*x0 + 8*x1
    # subject to capacity 2*x0 + 3*x1 >= 11  <=>  -2*x0 - 3*x1 <= -11, x0 <= 4, x1 <= 4
    # Optimal: x0=1, x1=3 -> capacity 11, cost = 5 + 24 = 29 (vs x0=4, x1=1 -> cost 28, capacity 11!)
    res = milp_solve(
        c=[5, 8],
        A_ub=[[-2, -3]],
        b_ub=[-11],
        bounds=[[0, 4], [0, 4]],
        integrality=[1, 1],
    )
    assert res["success"] is True
    x_opt = milp_x(res)
    assert np.allclose(x_opt, [4.0, 1.0], atol=1e-6)
    assert milp_val(res) == pytest.approx(28.0, rel=1e-6)

    # Verify via worksheet evaluator
    ws = Worksheet(
        title="MILP worksheet",
        regions=[
            Region(id="r1", kind="math", x=10, y=10, expression="mres := milp_solve([5, 8], [[-2, -3]], [-11], [[0, 4], [0, 4]], [1, 1])", operator="define"),
            Region(id="r2", kind="math", x=10, y=30, expression="cost_min := milp_val(mres)", operator="define_eval"),
            Region(id="r3", kind="math", x=10, y=50, expression="x_opt := milp_x(mres)", operator="define_eval"),
        ],
    )
    out = evaluate_worksheet(ws)
    by_id = {r.id: r for r in out.regions}
    assert by_id["r2"].result is not None and by_id["r2"].result.ok
    assert float(by_id["r2"].result.value) == pytest.approx(28.0, rel=1e-5)
    assert by_id["r3"].result is not None and by_id["r3"].result.ok
    assert by_id["r3"].result.value == pytest.approx([4.0, 1.0], abs=1e-5)


def test_pchip_interp_monotone_no_overshoot_and_pint_units() -> None:
    ureg = get_ureg()
    # Step-like GOST/SP table where cubic spline overshoots, PCHIP stays strictly within [0, 1]
    vx = np.array([0.0, 1.0, 2.0, 3.0, 4.0, 5.0]) * ureg.m
    vy = np.array([0.0, 0.0, 0.0, 1.0, 1.0, 1.0]) * ureg.MPa
    grid = np.linspace(0.0, 5.0, 101) * ureg.m
    yq = pchip_interp(vx, vy, grid)
    assert str(yq.units) == "megapascal"
    assert float(np.min(yq.magnitude)) >= -1e-12
    assert float(np.max(yq.magnitude)) <= 1.0 + 1e-12

    # Scalar query with unit conversion (cm -> m)
    y_mid = pchip_interp(vx, vy, 250.0 * ureg.cm)
    assert y_mid.to("MPa").magnitude == pytest.approx(0.5, abs=0.05)


def test_num_derivative_pint_units_and_stft_peak_track() -> None:
    ureg = get_ureg()
    # s(t) = 3 * t^2  =>  v(t) = 6 * t [m/s], a(t) = 6 [m/s^2]
    t = np.linspace(0.0, 4.0, 41) * ureg.s
    s = (3.0 * (t.magnitude ** 2)) * ureg.m
    v = num_derivative(t, s, order=1)
    a = num_derivative(t, s, order=2)
    assert v.to("m / s").magnitude[20] == pytest.approx(6.0 * 2.0, rel=1e-3)
    assert a.to("m / s**2").magnitude[20] == pytest.approx(6.0, rel=1e-2)

    # STFT peak frequency tracking of linear chirp (40 Hz -> 140 Hz over 2 s at fs=1000 Hz)
    fs = 1000.0
    t_c = np.arange(0, int(2.0 * fs)) / fs
    f0, f1 = 40.0, 140.0
    phase = 2.0 * np.pi * (f0 * t_c + 0.5 * (f1 - f0) / 2.0 * (t_c ** 2))
    chirp_sig = np.sin(phase)
    track = stft_peak_track(chirp_sig, fs * ureg.Hz, nperseg=128)
    assert track["kind"] == "stft_peak_track"
    assert track["n_frames"] >= 10
    # Interior frames should monotonically track from ~50 Hz up to ~130 Hz
    mid_freqs = track["peak_freqs"][2:-2]
    assert mid_freqs[0] < 65.0
    assert mid_freqs[-1] > 115.0
    assert mid_freqs[-1] > mid_freqs[0] + 50.0
