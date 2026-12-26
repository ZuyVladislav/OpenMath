"""Tests for SMath Studio (.sm) importer and standalone runnable Python (.py) exporter."""

from __future__ import annotations

import ast
import json
import os
import pathlib
import subprocess
import sys

import pytest
from fastapi.testclient import TestClient

from openmath import Sheet
from openmath.cli import main as cli_main
from openmath.exporters.python_exporter import export_python, worksheet_to_python
from openmath.importers.smath_reader import parse_smath_xml, read_smath
from openmath.server import app

ROOT = pathlib.Path(__file__).resolve().parents[1]

SAMPLE_SMATH_XML = """<?xml version="1.0" encoding="utf-8" standalone="yes"?>
<?application progid="SMath Studio Desktop" version="0.99.7822"?>
<worksheet xmlns="http://smath.info/schemas/worksheet/1.0">
  <settings ppi="96">
    <identity><title>SMath Beam &amp; Matrix Test</title></identity>
  </settings>
  <regions>
    <region left="90" top="60" width="400" height="24">
      <text lang="rus"><p>1. Исходные данные балки</p></text>
    </region>
    <region left="90" top="120" width="220" height="24">
      <math>
        <input>
          <e type="operand">L</e>
          <e type="operand">6</e>
          <e type="operand" style="unit">m</e>
          <e type="operator" args="2">*</e>
          <e type="operator" args="2">:</e>
        </input>
      </math>
    </region>
    <region left="90" top="180" width="240" height="24">
      <math>
        <input>
          <e type="operand">q</e>
          <e type="operand">20</e>
          <e type="operand" style="unit">kN</e>
          <e type="operator" args="2">*</e>
          <e type="operand" style="unit">m</e>
          <e type="operator" args="2">/</e>
          <e type="operator" args="2">:</e>
        </input>
      </math>
    </region>
    <region left="90" top="240" width="240" height="24">
      <math>
        <input>
          <e type="operand">W_x</e>
          <e type="operand">500</e>
          <e type="operand">'cm</e>
          <e type="operand">3</e>
          <e type="operator" args="2">^</e>
          <e type="operator" args="2">*</e>
          <e type="operator" args="2">:</e>
        </input>
      </math>
    </region>
    <region left="90" top="310" width="320" height="30">
      <math>
        <input>
          <e type="operand">M_max</e>
          <e type="operand">q</e>
          <e type="operand">L</e>
          <e type="operand">2</e>
          <e type="operator" args="2">^</e>
          <e type="operator" args="2">*</e>
          <e type="operand">8</e>
          <e type="operator" args="2">/</e>
          <e type="operator" args="2">:</e>
        </input>
        <contract>
          <e type="operand" style="unit">kN</e>
          <e type="operand" style="unit">m</e>
          <e type="operator" args="2">*</e>
        </contract>
        <result action="numeric"><e type="operand">90</e></result>
      </math>
    </region>
    <region left="90" top="380" width="300" height="30">
      <math>
        <input>
          <e type="operand">sigma</e>
          <e type="operand">M_max</e>
          <e type="operand">W_x</e>
          <e type="operator" args="2">/</e>
          <e type="operator" args="2">:</e>
        </input>
        <contract><e type="operand" style="unit">MPa</e></contract>
        <result action="numeric"><e type="operand">180</e></result>
      </math>
    </region>
    <region left="90" top="450" width="260" height="30">
      <math>
        <input>
          <e type="operand">r_val</e>
          <e type="operand">16</e>
          <e type="function" args="1">sqrt</e>
          <e type="operand">3</e>
          <e type="operator" args="2">+</e>
          <e type="operator" args="2">:</e>
        </input>
        <result action="numeric"><e type="operand">7</e></result>
      </math>
    </region>
    <region left="90" top="520" width="260" height="36">
      <math>
        <input>
          <e type="operand">K_mat</e>
          <e type="operand">2</e>
          <e type="operand">1</e>
          <e type="operand">1</e>
          <e type="operand">3</e>
          <e type="operand">2</e>
          <e type="operand">2</e>
          <e type="function" args="6">mat</e>
          <e type="operator" args="2">:</e>
        </input>
      </math>
    </region>
    <region left="90" top="590" width="220" height="28">
      <math>
        <input>
          <e type="operand">d_K</e>
          <e type="operand">K_mat</e>
          <e type="function" args="1">det</e>
          <e type="operator" args="2">:</e>
        </input>
        <result action="numeric"><e type="operand">5</e></result>
      </math>
    </region>
  </regions>
</worksheet>
"""


class TestSMathImporter:
    def test_parse_smath_xml_units_functions_and_matrices(self, tmp_path: pathlib.Path) -> None:
        sm_file = tmp_path / "beam.sm"
        sm_file.write_text(SAMPLE_SMATH_XML, encoding="utf-8")

        ws = read_smath(sm_file)
        assert ws.title == "SMath Beam & Matrix Test"
        assert any(r.kind == "text" and "Исходные данные" in r.text for r in ws.regions)

        s = Sheet.from_file(sm_file).evaluate()
        assert s["M_max"] == pytest.approx(90.0, rel=1e-4)
        assert s["sigma"] == pytest.approx(180.0, rel=1e-4)
        assert s["r_val"] == pytest.approx(7.0, rel=1e-4)
        assert s["d_K"] == pytest.approx(5.0, rel=1e-4)

    def test_cli_convert_smath_to_json_and_python(self, tmp_path: pathlib.Path) -> None:
        sm_file = tmp_path / "calc.sm"
        sm_file.write_text(SAMPLE_SMATH_XML, encoding="utf-8")

        out_json = tmp_path / "calc.omath.json"
        assert cli_main(["convert", str(sm_file), str(out_json)]) == 0
        assert Sheet.from_file(out_json).evaluate()["sigma"] == pytest.approx(180.0, rel=1e-4)

        out_py = tmp_path / "calc.py"
        assert cli_main(["convert", str(sm_file), str(out_py)]) == 0
        ast.parse(out_py.read_text(encoding="utf-8"))


class TestPythonExporter:
    def test_exported_python_script_executes_and_matches_openmath(self, tmp_path: pathlib.Path) -> None:
        ec3_path = ROOT / "examples" / "eurocode3_steel_beam.omath.json"
        sheet = Sheet.from_file(ec3_path).evaluate()

        py_path = sheet.to_python(tmp_path / "ec3_beam.py")
        assert isinstance(py_path, pathlib.Path)
        src = py_path.read_text(encoding="utf-8")
        ast.parse(src)

        env = dict(os.environ)
        env["PYTHONPATH"] = str(ROOT)
        proc = subprocess.run(
            [sys.executable, str(py_path)],
            capture_output=True,
            text=True,
            env=env,
            timeout=30,
            check=True,
        )
        stdout = proc.stdout
        assert "M_Ed = 81.25" in stdout
        assert "ipe_no = 220" in stdout
        assert "util_M =" in stdout

    def test_rest_import_smath_and_export_python(self) -> None:
        client = TestClient(app)

        r_imp = client.post(
            "/api/import/smath",
            files={"file": ("beam.sm", SAMPLE_SMATH_XML.encode("utf-8"), "application/xml")},
        )
        assert r_imp.status_code == 200
        ws_data = r_imp.json()
        by_alias = {r["alias"]: r["result"]["value"] for r in ws_data["regions"] if r.get("alias") and r.get("result")}
        assert by_alias["M_max"] == pytest.approx(90.0, rel=1e-4)
        assert by_alias["sigma"] == pytest.approx(180.0, rel=1e-4)

        r_py = client.post("/api/export/python", json=ws_data)
        assert r_py.status_code == 200
        assert "def run_calculation()" in r_py.text
        ast.parse(r_py.text)
