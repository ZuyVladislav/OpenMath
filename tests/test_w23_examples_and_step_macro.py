"""Tests for W23 official GOST examples (pressure vessel & electrical PUE) and FreeCAD STEP AP214 macro generator."""

from __future__ import annotations

import ast
import json
import pathlib

import pytest

from openmath import Sheet
from openmath.cad.freecad_bridge import export_freecad_step_macro
from openmath.cad.stl_export import STL_PART_KINDS
from openmath.checks import extract_design_checks
from openmath.cli import main as cli_main
from openmath.linter import lint_worksheet

ROOT = pathlib.Path(__file__).resolve().parents[1]


class TestW23OfficialExamples:
    @pytest.mark.parametrize(
        "filename",
        [
            "pressure_vessel_gost34233.omath.json",
            "electrical_cable_pue_3ph.omath.json",
        ],
    )
    def test_examples_evaluate_pass_strict_lint_and_design_checks(self, filename: str) -> None:
        path = ROOT / "examples" / filename
        s = Sheet.from_file(path).evaluate()
        errors = [r for r in s.worksheet.regions if r.result and r.result.error]
        assert not errors, f"{filename} eval errors: {[(r.id, r.result.error) for r in errors]}"

        rep_lint = lint_worksheet(s.worksheet, strict=True)
        assert rep_lint.error_count == 0, f"{filename} lint errors: {rep_lint.issues}"
        assert rep_lint.warning_count == 0, f"{filename} lint warnings: {rep_lint.issues}"

        rep_chk = extract_design_checks(s.worksheet, auto_evaluate=False)
        assert rep_chk.ok is True, f"{filename} failed checks: {rep_chk.checks}"
        assert rep_chk.total_checks >= 4

    def test_pressure_vessel_physics(self) -> None:
        s = Sheet.from_file(ROOT / "examples" / "pressure_vessel_gost34233.omath.json").evaluate()
        assert 6.0 < s["s_shell"] < 7.0
        assert 6.0 < s["s_head"] < 7.0
        assert s["P_mawp"] > 2.5
        assert s["N_weld"] == pytest.approx(385.28, rel=1e-3)
        assert s["util_P"] < 0.7
        assert s["ok_shell"] == pytest.approx(1.0)
        assert s["ok_head"] == pytest.approx(1.0)

    def test_electrical_cable_pue_physics(self) -> None:
        s = Sheet.from_file(ROOT / "examples" / "electrical_cable_pue_3ph.omath.json").evaluate()
        assert s["I_load"] == pytest.approx(76.41, rel=1e-2)
        assert s["S_cable"] == pytest.approx(16.0)
        assert s["I_adm"] == pytest.approx(85.0)
        assert 1.5 < s["dU_pct"] < 5.0
        assert s["ok_dU"] == pytest.approx(1.0)
        assert s["f_res"] == pytest.approx(503.29, rel=1e-3)
        assert s["Z_res"] == pytest.approx(15.0, rel=1e-3)


class TestFreeCadStepMacro:
    @pytest.mark.parametrize("kind", STL_PART_KINDS)
    def test_step_macro_generates_valid_python_for_all_parts(
        self, kind: str, tmp_path: pathlib.Path
    ) -> None:
        macro_path = tmp_path / f"build_{kind}.FCMacro"
        info = export_freecad_step_macro(kind, macro_path)
        assert info["kind"] == kind
        assert info["schema"] == "STEP AP214"
        assert macro_path.is_file()

        src = macro_path.read_text(encoding="utf-8")
        # Must be syntactically valid Python
        ast.parse(src)
        assert "AP214IS" in src
        assert "Part.export" in src
        assert f"PART_KIND = {kind!r}" in src

    def test_cli_step_macro_pulls_dimensions_from_worksheet(self, tmp_path: pathlib.Path) -> None:
        flange_sheet = str(ROOT / "examples" / "gost_bolt_flange_joint.omath.json")
        out_macro = tmp_path / "flange_step.FCMacro"
        step_target = tmp_path / "flange_model.step"

        rc = cli_main(
            [
                "cad",
                "step-macro",
                "flange",
                "--sheet",
                flange_sheet,
                "--step-out",
                str(step_target),
                "-o",
                str(out_macro),
            ]
        )
        assert rc == 0
        src = out_macro.read_text(encoding="utf-8")
        ast.parse(src)
        assert "'D_outer': 220.0" in src
        assert "'d_bore': 108.0" in src
        assert "'n_bolts': 8.0" in src
        assert "flange_model.step" in src
