"""Tests for OpenMath Python Fluent SDK (`Sheet`), Jupyter integration (.ipynb + _repr_html_), and plugin system."""

from __future__ import annotations

import json
import pathlib
import zipfile
from types import SimpleNamespace

import pytest

from openmath import (
    Sheet,
    import_jupyter_notebook,
    list_plugins,
    load_entry_point_plugins,
    load_plugins_from_dir,
    register_plugin_function,
)
from openmath.cli import main as cli_main
from openmath.plugins import clear_plugins, unregister_plugin_function


@pytest.fixture(autouse=True)
def _clean_plugin_registry():
    """Keep plugin registry isolated between test cases."""
    clear_plugins()
    yield
    clear_plugins()


class TestPythonFluentSdk:
    def test_fluent_builder_evaluate_lint_and_all_exporters(self, tmp_path: pathlib.Path) -> None:
        sheet = (
            Sheet("Расчет консольной балки", author="Инженер", gost_frame=True)
            .heading("1. Исходные данные")
            .define("L := 2.5 m")
            .define("F := 12 kN")
            .define("W_x := 250 cm^3")
            .heading("2. Проверка прочности")
            .define_eval("M_max := F * L", unit="kN*m")
            .define_eval("sigma_max := M_max / W_x", unit="MPa")
            .table(
                "",
                headers=["Параметр", "Значение"],
                rows=[["Сила 1", 12.0], ["Сила 2", 8.0]],
                column_units=["", "kN"],
            )
            .area("Примечания к расчету")
            .plot("F * (L - x)", var="x", x_min="0 m", x_max="2.5 m", title="Эпюра M(x)", y_unit="kN*m")
            .evaluate()
        )

        # Direct value access & Pint Quantity access
        assert "M_max" in sheet
        assert "sigma_max" in sheet
        assert sheet["M_max"] == pytest.approx(30.0, rel=1e-4)
        assert sheet["sigma_max"] == pytest.approx(120.0, rel=1e-4)
        assert sheet.quantity("sigma_max").to("MPa").magnitude == pytest.approx(120.0, rel=1e-4)

        # Strict lint must pass cleanly with automatic A4 pagination
        report = sheet.lint(strict=True)
        assert report.error_count == 0, f"Unexpected lint errors: {report.issues}"
        assert report.warning_count == 0, f"Unexpected lint warnings: {report.issues}"

        # All exporters work directly from fluent Sheet
        pdf_p = sheet.to_pdf(tmp_path / "beam.pdf")
        docx_p = sheet.to_docx(tmp_path / "beam.docx")
        mcdx_p = sheet.to_mcdx(tmp_path / "beam.mcdx")
        html_p = sheet.to_html(tmp_path / "beam.html")
        tex_p = sheet.to_latex(tmp_path / "beam.tex")
        md_p = sheet.to_markdown(tmp_path / "beam.md")
        json_p = sheet.to_json(tmp_path / "beam.omath.json")

        assert pdf_p.read_bytes().startswith(b"%PDF")
        assert zipfile.is_zipfile(docx_p)
        assert zipfile.is_zipfile(mcdx_p)
        assert "<math" in html_p.read_text(encoding="utf-8")
        assert "\\documentclass" in tex_p.read_text(encoding="utf-8")
        assert "Расчет консольной балки" in md_p.read_text(encoding="utf-8")

        # Round-trip reload via Sheet.from_file
        reloaded = Sheet.from_file(json_p).evaluate()
        assert reloaded["sigma_max"] == pytest.approx(120.0, rel=1e-4)

    def test_jupyter_repr_html(self) -> None:
        sheet = (
            Sheet("Jupyter inline test")
            .define("a := 6 m")
            .define("b := 4 m")
            .define_eval("area_rect := a * b", unit="m^2")
        )
        html_frag = sheet._repr_html_()
        assert '<div class="openmath-jupyter-cell">' in html_frag
        assert "<math" in html_frag
        assert "24" in html_frag


class TestJupyterNotebookImport:
    def _write_sample_ipynb(self, path: pathlib.Path) -> pathlib.Path:
        nb = {
            "nbformat": 4,
            "nbformat_minor": 5,
            "metadata": {"language_info": {"name": "python"}},
            "cells": [
                {
                    "cell_type": "markdown",
                    "metadata": {},
                    "source": ["# Beam Bending Notebook\n", "## 1. Input Data\n", "Simple supported beam.\n"],
                },
                {
                    "cell_type": "code",
                    "metadata": {},
                    "outputs": [],
                    "execution_count": 1,
                    "source": [
                        "import math\n",
                        "L = 6.0  # [m]\n",
                        "q = 20.0  # [kN/m]\n",
                        "M_max = q * L**2 / 8  # [kN*m]\n",
                        "d_eq = math.sqrt(16)  # [mm]\n",
                        "print(M_max)\n",
                    ],
                },
            ],
        }
        path.write_text(json.dumps(nb, ensure_ascii=False, indent=2), encoding="utf-8")
        return path

    def test_import_jupyter_notebook_and_evaluate(self, tmp_path: pathlib.Path) -> None:
        nb_path = self._write_sample_ipynb(tmp_path / "beam.ipynb")
        ws = import_jupyter_notebook(nb_path, gost_frame=True)
        assert ws.title == "Beam Bending Notebook"

        s = Sheet.from_worksheet(ws).evaluate()
        assert s["M_max"] == pytest.approx(90.0, rel=1e-4)
        assert s["d_eq"] == pytest.approx(4.0, rel=1e-4)
        assert s.quantity("M_max").to("kN*m").magnitude == pytest.approx(90.0, rel=1e-4)

    def test_cli_convert_ipynb_to_omath_json(self, tmp_path: pathlib.Path) -> None:
        nb_path = self._write_sample_ipynb(tmp_path / "calc.ipynb")
        out_json = tmp_path / "calc.omath.json"
        rc = cli_main(["convert", str(nb_path), str(out_json)])
        assert rc == 0
        assert out_json.is_file()
        loaded = Sheet.from_file(out_json).evaluate()
        assert loaded["M_max"] == pytest.approx(90.0, rel=1e-4)


class TestPluginSystem:
    def test_runtime_plugin_registration_in_worksheet_and_lint(self) -> None:
        def bolt_torque(f_preload, d_bolt, k_nut=0.2):
            return k_nut * f_preload * d_bolt

        meta = register_plugin_function(
            "bolt_torque",
            bolt_torque,
            description="Bolt tightening torque T = k*F*d",
            category="Fasteners",
        )
        assert meta["name"] == "bolt_torque"
        assert any(p["name"] == "bolt_torque" for p in list_plugins())

        s = (
            Sheet("Bolt torque check")
            .define("F_p := 45 kN")
            .define("d_b := 20 mm")
            .define_eval("T_b := bolt_torque(F_p, d_b, 0.2)", unit="N*m")
            .evaluate()
        )
        assert s["T_b"] == pytest.approx(180.0, rel=1e-4)
        assert s.lint(strict=True).ok

        assert unregister_plugin_function("bolt_torque") is True
        assert unregister_plugin_function("bolt_torque") is False

    def test_load_plugins_from_dir_and_cli_list(self, tmp_path: pathlib.Path, capsys: pytest.CaptureFixture[str]) -> None:
        plugin_file = tmp_path / "hydraulics_custom.py"
        plugin_file.write_text(
            "from openmath.plugins import plugin_function\n\n"
            "@plugin_function('darcy_head', description='Darcy head loss factor', category='Hydraulics')\n"
            "def darcy_head(f_fric, L_pipe, D_pipe):\n"
            "    return f_fric * (L_pipe / D_pipe)\n\n"
            "def pipe_area(d):\n"
            "    return 3.141592653589793 * d * d / 4.0\n\n"
            "OPENMATH_PLUGINS = {'pipe_area_custom': (pipe_area, 'Circular pipe area', 'Hydraulics')}\n",
            encoding="utf-8",
        )

        loaded = load_plugins_from_dir(tmp_path)
        names = {p["name"] for p in loaded}
        assert {"darcy_head", "pipe_area_custom"} <= names

        s = (
            Sheet("Plugin dir eval")
            .define("L_p := 100 m")
            .define("D_p := 200 mm")
            .define_eval("zeta_f := darcy_head(0.02, L_p, D_p)")
            .define_eval("A_p := pipe_area_custom(D_p)", unit="cm^2")
            .evaluate()
        )
        assert s["zeta_f"] == pytest.approx(10.0, rel=1e-4)
        assert s["A_p"] == pytest.approx(314.159, rel=1e-3)

        # CLI `openmath plugins list --json`
        rc = cli_main(["plugins", "list", "--json"])
        assert rc == 0
        out = json.loads(capsys.readouterr().out)
        cli_names = {p["name"] for p in out["plugins"]}
        assert {"darcy_head", "pipe_area_custom"} <= cli_names

    def test_load_entry_point_plugins_mocked(self, monkeypatch: pytest.MonkeyPatch) -> None:
        def custom_safety(sigma_allow, sigma_actual):
            return sigma_allow / sigma_actual

        class _FakeEntryPoints:
            def select(self, *, group: str):
                if group == "openmath.plugins":
                    return [SimpleNamespace(name="ep_safety_factor", group=group, load=lambda: custom_safety)]
                return []

        monkeypatch.setattr("importlib.metadata.entry_points", lambda: _FakeEntryPoints())
        loaded = load_entry_point_plugins()
        assert len(loaded) == 1
        assert loaded[0]["name"] == "ep_safety_factor"

        s = (
            Sheet("EP plugin test")
            .define("s_y := 355 MPa")
            .define("s_act := 142 MPa")
            .define_eval("k_sf := ep_safety_factor(s_y, s_act)")
            .evaluate()
        )
        assert s["k_sf"] == pytest.approx(2.5, rel=1e-4)
