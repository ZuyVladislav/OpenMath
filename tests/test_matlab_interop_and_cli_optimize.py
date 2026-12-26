"""Tests for W25: MATLAB/Octave (.m) interop and universal worksheet optimizer (CLI & REST API)."""

from __future__ import annotations

import json
import pathlib

import pytest
from fastapi.testclient import TestClient

from openmath.cli import main as cli_main
from openmath.engine.evaluator import evaluate_worksheet
from openmath.exporters.matlab_exporter import export_matlab, worksheet_to_matlab
from openmath.importers import parse_matlab_script, read_matlab
from openmath.optimize_sheet import (
    OptimizeConstraintSpec,
    OptimizeVarSpec,
    optimize_worksheet,
    parse_cli_var_spec,
)
from openmath.sdk import Sheet
from openmath.server import app

client = TestClient(app)


SAMPLE_MATLAB_SCRIPT = """\
%% Steel Beam Bending Check
% Simple engineering calculation in MATLAB / GNU Octave syntax
clear; clc;

L = 6; % [m] span length
q = 15; % [kN/m] uniform load
M_max = q .* L.^2 ./ 8; % [kN*m]

% Matrix determinant and range test
K = [2 1; 1 3];
det_K = det(K);
grid_x = 0:2:6;
nat_log = log(exp(2));
fprintf('M_max = %.2f\\n', M_max);
"""


def _build_beam_opt_sheet() -> Sheet:
    """Rectangular steel beam optimization worksheet (minimize cross-section mass)."""
    return (
        Sheet("Beam Section Optimization")
        .heading("1. Inputs")
        .define("L := 4 m")
        .define("q := 12 kN/m")
        .define("rho := 7850 kg/m^3")
        .define("E := 210 GPa")
        .define("b := 150 mm")
        .define("h := 350 mm")
        .heading("2. Mechanics & Checks")
        .define_eval("M_max := q * L^2 / 8", unit="kN*m")
        .define_eval("W_x := b * h^2 / 6", unit="cm^3")
        .define_eval("I_x := b * h^3 / 12", unit="cm^4")
        .define_eval("sigma_max := M_max / W_x", unit="MPa")
        .define_eval("delta_max := 5 * q * L^4 / (384 * E * I_x)", unit="mm")
        .define_eval("mass := rho * b * h * L", unit="kg")
        .evaluate()
    )


def test_parse_matlab_script_units_matrices_ranges_and_log():
    ws = evaluate_worksheet(parse_matlab_script(SAMPLE_MATLAB_SCRIPT))
    assert ws.title == "Steel Beam Bending Check"
    s = Sheet.from_worksheet(ws).evaluate()

    assert s["M_max"] == pytest.approx(67.5, rel=1e-4)
    assert s.result("M_max").unit == "kN·m" or "kN" in s.result("M_max").unit
    assert s["det_K"] == pytest.approx(5.0, rel=1e-6)
    assert s["grid_x"] == [0.0, 2.0, 4.0, 6.0]
    assert s["nat_log"] == pytest.approx(2.0, rel=1e-6)
    # Skipped MATLAB display commands should not appear as math regions
    exprs = [r.expression for r in ws.regions if r.kind == "math"]
    assert not any("fprintf" in e or "clear" in e for e in exprs)


def test_matlab_sdk_cli_and_rest_roundtrip(tmp_path: pathlib.Path):
    m_in = tmp_path / "beam.m"
    m_in.write_text(SAMPLE_MATLAB_SCRIPT, encoding="utf-8")

    # SDK Sheet.from_file(.m) & Sheet.to_matlab()
    s = Sheet.from_file(m_in).evaluate()
    assert s["M_max"] == pytest.approx(67.5, rel=1e-4)

    m_src = s.to_matlab()
    assert isinstance(m_src, str)
    assert "%% Steel Beam Bending Check" in m_src
    assert "fprintf(" in m_src
    assert "M_max" in m_src

    m_out = tmp_path / "exported.m"
    s.to_matlab(m_out)
    assert m_out.is_file()
    assert "L = 6;" in m_out.read_text(encoding="utf-8")

    # CLI convert .m -> .omath.json and .omath.json -> .m
    json_out = tmp_path / "from_matlab.omath.json"
    assert cli_main(["convert", str(m_in), str(json_out)]) == 0
    assert json_out.is_file()

    m_conv = tmp_path / "roundtrip.m"
    assert cli_main(["convert", str(json_out), str(m_conv)]) == 0
    assert m_conv.is_file()
    assert "M_max" in m_conv.read_text(encoding="utf-8")

    # CLI export -o .m
    m_exp = tmp_path / "exp_out.m"
    assert cli_main(["export", str(json_out), "-o", str(m_exp)]) == 0
    assert m_exp.is_file()

    # REST POST /api/import/matlab & POST /api/export/matlab
    resp_imp = client.post(
        "/api/import/matlab",
        files={"file": ("beam.m", SAMPLE_MATLAB_SCRIPT.encode("utf-8"), "text/plain")},
    )
    assert resp_imp.status_code == 200
    ws_data = resp_imp.json()
    m_region = next(r for r in ws_data["regions"] if r.get("alias") == "M_max")
    assert m_region["result"]["ok"] is True
    assert m_region["result"]["value"] == pytest.approx(67.5, rel=1e-4)

    resp_exp = client.post("/api/export/matlab", json=ws_data)
    assert resp_exp.status_code == 200
    assert "attachment" in resp_exp.headers.get("content-disposition", "")
    assert "%% " in resp_exp.text
    assert "fprintf(" in resp_exp.text


def test_matlab_export_helper_si_conversion(tmp_path: pathlib.Path):
    s = _build_beam_opt_sheet()
    out_m = export_matlab(s.worksheet, tmp_path / "beam_si.m")
    src = out_m.read_text(encoding="utf-8")
    # b = 150 mm -> 0.15 m in base SI
    assert "b = 0.15;" in src
    assert "[mm]" in src
    assert "mass" in src


def test_optimize_worksheet_minimize_mass_with_constraints():
    s = _build_beam_opt_sheet()
    res = optimize_worksheet(
        s.worksheet,
        objective="mass",
        sense="minimize",
        variables=[
            OptimizeVarSpec(name="b", low=40, high=200),
            OptimizeVarSpec(name="h", low=100, high=400),
        ],
        constraints=[
            OptimizeConstraintSpec(expr="sigma_max <= 160"),
            OptimizeConstraintSpec(expr="delta_max <= 12"),
        ],
    )

    assert res.ok is True
    assert res.feasible is True
    assert res.initial_objective is not None
    assert res.optimal_objective is not None
    assert res.optimal_objective < res.initial_objective * 0.5
    assert res.improvement_pct is not None and res.improvement_pct > 50.0
    assert len(res.history) >= 2
    assert all(c.satisfied for c in res.constraints)
    assert res.var_units["b"] == "mm"
    assert res.var_units["h"] == "mm"
    assert res.optimized_worksheet is not None

    # Verify optimized worksheet retains Pint units and satisfies constraints on re-evaluation
    opt_sheet = Sheet.from_worksheet(res.optimized_worksheet).evaluate()
    assert opt_sheet["sigma_max"] <= 160.1
    assert opt_sheet["delta_max"] <= 12.1
    assert opt_sheet["mass"] == pytest.approx(res.optimal_objective, rel=1e-3)


def test_optimize_worksheet_maximize_objective():
    s = (
        Sheet("Max Load Study")
        .define("x := 2")
        .define_eval("f := 10 * x - x^2")
        .define_eval("g := x")
        .evaluate()
    )
    res = optimize_worksheet(
        s.worksheet,
        objective="f",
        sense="maximize",
        variables=[OptimizeVarSpec(name="x", low=0, high=10)],
        constraints=[OptimizeConstraintSpec(expr="g <= 4")],
    )
    assert res.ok is True
    assert res.feasible is True
    # Maximum of 10x - x^2 on [0, 4] is at x=4 => f=24
    assert res.optimal_vars["x"] == pytest.approx(4.0, abs=0.05)
    assert res.optimal_objective == pytest.approx(24.0, abs=0.1)


def test_cli_optimize_and_json_output(tmp_path: pathlib.Path, capsys):
    s = _build_beam_opt_sheet()
    in_file = tmp_path / "beam.omath.json"
    out_file = tmp_path / "beam_opt.omath.json"
    s.to_json(in_file)

    rc = cli_main(
        [
            "optimize",
            str(in_file),
            "--var",
            "b=40:200",
            "--var",
            "h=100:400",
            "--minimize",
            "mass",
            "--constraint",
            "sigma_max <= 160",
            "--constraint",
            "delta_max <= 12",
            "-o",
            str(out_file),
            "--json",
        ]
    )
    assert rc == 0
    assert out_file.is_file()
    payload = json.loads(capsys.readouterr().out)
    assert payload["ok"] is True
    assert payload["feasible"] is True
    assert payload["optimal_objective"] < payload["initial_objective"]
    assert payload["output_path"]

    saved_sheet = Sheet.from_file(out_file).evaluate()
    assert saved_sheet["mass"] == pytest.approx(payload["optimal_objective"], rel=1e-3)


def test_api_optimize_endpoint_and_validation_errors():
    s = _build_beam_opt_sheet()
    resp = client.post(
        "/api/optimize",
        json={
            "worksheet": s.worksheet.model_dump(),
            "objective": "mass",
            "sense": "minimize",
            "variables": [
                {"name": "b", "low": 40, "high": 200},
                {"name": "h", "low": 100, "high": 400},
            ],
            "constraints": [
                {"expr": "sigma_max <= 160"},
                {"expr": "delta_max <= 12"},
            ],
            "method": "auto",
            "max_iter": 60,
        },
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["ok"] is True
    assert body["feasible"] is True
    assert body["optimal_objective"] < body["initial_objective"]
    assert body["optimized_worksheet"] is not None
    assert len(body["constraints"]) == 2
    assert all(c["satisfied"] for c in body["constraints"])

    # Unknown variable -> HTTP 400
    bad = client.post(
        "/api/optimize",
        json={
            "worksheet": s.worksheet.model_dump(),
            "objective": "mass",
            "sense": "minimize",
            "variables": [{"name": "nonexistent_var", "low": 1, "high": 10}],
        },
    )
    assert bad.status_code == 400

    # CLI var spec parser sanity
    vs = parse_cli_var_spec("h=100:400:mm")
    assert vs.name == "h" and vs.low == 100.0 and vs.high == 400.0 and vs.unit == "mm"
    with pytest.raises(ValueError):
        parse_cli_var_spec("invalid_spec")
