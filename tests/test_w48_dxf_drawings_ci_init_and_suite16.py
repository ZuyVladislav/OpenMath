"""Wave W48 tests: layered 2D DXF R12 drawings, `openmath ci-init`, 16-case official suite & 10-sheet DOCX OOXML audit."""

from __future__ import annotations

import json
import pathlib

import pytest
import yaml
from fastapi.testclient import TestClient

from openmath.cad.base import CadBridgeError
from openmath.cad.dxf_exporter import (
    DXF_PROFILE_KINDS,
    DXF_STANDARD_LAYERS,
    build_beam_elevation_dxf,
    build_flange_drawing_dxf,
    export_beam_elevation_dxf,
    export_flange_drawing_dxf,
    list_dxf_layers,
)
from openmath.ci_templates import CI_PROVIDERS, generate_ci_config
from openmath.cli import main as cli_main
from openmath.engine.evaluator import evaluate_worksheet
from openmath.exporters import export_docx, validate_docx_ooxml
from openmath.models import Worksheet
from openmath.server import create_app
from openmath.sheet_tester import run_sheet_tests

REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent
EXAMPLES_DIR = REPO_ROOT / "examples"
OFFICIAL_SUITE = EXAMPLES_DIR / "official_suite.omath.test.json"


class TestLayeredDxfDrawings:
    def test_flange_drawing_dxf_layers_geometry_and_validation(self, tmp_path: pathlib.Path) -> None:
        assert "flange_drawing" in DXF_PROFILE_KINDS
        dxf_text, meta = build_flange_drawing_dxf(D=260.0, d=125.0, D1=210.0, n=8, d_hole=20.0, b=24.0)

        assert meta["kind"] == "flange_drawing"
        assert meta["dxf_version"] == "AC1009"
        assert meta["dimensions_mm"]["D"] == 260.0
        assert meta["dimensions_mm"]["D1"] == 210.0
        assert meta["dimensions_mm"]["n"] == 8.0
        assert meta["entity_count"] >= 30

        assert "AC1009" in dxf_text and "EOF" in dxf_text
        assert dxf_text.count("\nCIRCLE\n") == 11  # outer + inner + bolt circle + 8 holes
        assert "8 holes D20" in dxf_text

        used_layers = list_dxf_layers(dxf_text)
        for req_layer in DXF_STANDARD_LAYERS:
            assert req_layer in used_layers, f"Missing layer {req_layer} in flange_drawing DXF"
            assert req_layer in meta["layers"]

        out_file = tmp_path / "flange_gost33259.dxf"
        info = export_flange_drawing_dxf(out_file, D=220.0, d=108.0, D1=180.0, n=8, d_hole=18.0)
        assert out_file.is_file() and info["size_bytes"] > 1000

        with pytest.raises(CadBridgeError):
            build_flange_drawing_dxf(D=100.0, d=120.0, D1=110.0)

    def test_beam_elevation_dxf_supports_loads_dimensions_cli_and_api(self, tmp_path: pathlib.Path) -> None:
        assert "beam_elevation" in DXF_PROFILE_KINDS
        dxf_text, meta = build_beam_elevation_dxf(L=6000.0, h=300.0, q=18.5, P=45.0, a=2500.0)

        assert meta["kind"] == "beam_elevation"
        assert meta["dxf_version"] == "AC1009"
        assert meta["dimensions_mm"]["L"] == 6000.0
        assert meta["dimensions_mm"]["q"] == 18.5
        assert "q = 18.5 kN/m" in dxf_text
        assert "P = 45 kN" in dxf_text
        assert "L = 6000 mm" in dxf_text
        assert "h = 300 mm" in dxf_text
        assert dxf_text.count("\nPOLYLINE\n") >= 3  # beam body + pin triangle + roller triangle
        assert dxf_text.count("\nCIRCLE\n") >= 2  # roller support wheels

        used_layers = list_dxf_layers(dxf_text)
        for req_layer in DXF_STANDARD_LAYERS:
            assert req_layer in used_layers, f"Missing layer {req_layer} in beam_elevation DXF"

        out_file = tmp_path / "beam_scheme.dxf"
        export_beam_elevation_dxf(out_file, L=4500.0, h=240.0, q=14.0)
        assert out_file.is_file()

        # CLI `openmath cad dxf`
        cli_flange = tmp_path / "cli_flange.dxf"
        assert cli_main(["cad", "dxf", "flange_drawing", "--set", "D=240,d=114,D1=195,n=6,d_hole=18", "-o", str(cli_flange)]) == 0
        assert cli_flange.is_file()
        assert {"CONTOUR", "AXIS", "DIMENSIONS", "TEXT"}.issubset(list_dxf_layers(cli_flange.read_text(encoding="utf-8")))

        cli_beam = tmp_path / "cli_beam.dxf"
        assert cli_main(["cad", "dxf", "beam_elevation", "--set", "L=5000,h=260,q=16", "-o", str(cli_beam)]) == 0
        assert cli_beam.is_file()

        # REST API `POST /api/cad/dxf`
        client = TestClient(create_app())
        r_fl = client.post(
            "/api/cad/dxf",
            json={
                "kind": "flange_drawing",
                "params": {"D": 220.0, "d": 108.0, "D1": 180.0, "n": 8.0, "d_hole": 18.0},
                "response_format": "json",
            },
        )
        assert r_fl.status_code == 200
        fl_json = r_fl.json()
        assert fl_json["kind"] == "flange_drawing"
        assert set(DXF_STANDARD_LAYERS).issubset(set(fl_json["layers"]))

        r_bm = client.post(
            "/api/cad/dxf",
            json={
                "kind": "beam_elevation",
                "params": {"L": 6000.0, "h": 300.0, "q": 14.0},
                "response_format": "dxf",
            },
        )
        assert r_bm.status_code == 200
        assert "application/dxf" in r_bm.headers.get("content-type", "")
        assert "L = 6000 mm" in r_bm.text


class TestCiInitGenerator:
    @pytest.mark.parametrize("provider", CI_PROVIDERS)
    def test_ci_templates_valid_yaml_and_cli(self, provider: str, tmp_path: pathlib.Path) -> None:
        out_path = tmp_path / (".github/workflows/openmath-check.yml" if provider == "github" else ".gitlab-ci.yml")
        rc = cli_main(
            [
                "ci-init",
                "--provider",
                provider,
                "-o",
                str(out_path),
                "--sheets-dir",
                "calcs",
                "--suite",
                "calcs/regression.omath.test.json",
                "--project-name",
                "Bridge Project",
            ]
        )
        assert rc == 0
        assert out_path.is_file()

        raw = out_path.read_text(encoding="utf-8")
        parsed = yaml.safe_load(raw)
        assert isinstance(parsed, dict)

        for required_cmd in ("openmath lint --strict", "openmath test", "--junit-xml", "openmath audit", "openmath bundle"):
            assert required_cmd in raw, f"Missing '{required_cmd}' in {provider} CI config"

        if provider == "github":
            assert "jobs" in parsed and "verify-calculations" in parsed["jobs"]
            assert parsed["jobs"]["verify-calculations"]["timeout-minutes"] <= 30
            assert "concurrency" in parsed
        else:
            assert parsed["stages"] == ["lint", "test", "audit", "bundle"]
            assert "openmath-test" in parsed and "reports" in parsed["openmath-test"]["artifacts"]

        # Direct API without writing
        mem = generate_ci_config(provider, write=False)
        assert mem["written"] is False and mem["size_bytes"] > 500


class TestOfficialSuite16AndDocxAudit10:
    def test_official_suite_16_cases_pass(self) -> None:
        raw = json.loads(OFFICIAL_SUITE.read_text(encoding="utf-8"))
        cases = raw["cases"]
        sheets = [c["sheet"] for c in cases]
        assert len(cases) >= 16
        assert len(set(sheets)) == len(cases), "Official suite must contain unique example sheets"

        for required_sheet in (
            "fem_frame_3d_gantry_crane.omath.json",
            "fem_truss_3d_tripod_tower.omath.json",
            "slm_laser_additive_and_weldability.omath.json",
            "steel_column_baseplate_sp16.omath.json",
        ):
            assert required_sheet in sheets

        rep = run_sheet_tests([str(OFFICIAL_SUITE)])
        assert rep.ok, f"Official suite failures: {[c.model_dump() for c in rep.cases if not c.ok]}"
        assert rep.total_cases >= 16
        assert rep.passed_cases == rep.total_cases
        assert rep.failed_cases == 0

    def test_docx_ooxml_purity_across_10_diverse_official_examples(self, tmp_path: pathlib.Path) -> None:
        sample_sheets = [
            "beam_bending_sopromat.omath.json",
            "steel_column_baseplate_sp16.omath.json",
            "fem_plate_2d_von_mises.omath.json",
            "fem_thermal_2d_heatsink.omath.json",
            "fem_frame_3d_gantry_crane.omath.json",
            "fem_truss_3d_tripod_tower.omath.json",
            "slm_laser_additive_and_weldability.omath.json",
            "pressure_vessel_gost34233.omath.json",
            "ev_battery_pack_and_cooling.omath.json",
            "cryo_lng_tank_and_radiation_shield.omath.json",
        ]
        assert len(sample_sheets) == 10

        for fname in sample_sheets:
            src = EXAMPLES_DIR / fname
            assert src.is_file(), f"Missing example: {src}"
            ws = evaluate_worksheet(Worksheet.model_validate(json.loads(src.read_text(encoding="utf-8"))))
            out_docx = export_docx(ws, tmp_path / f"{src.stem}.docx")
            audit = validate_docx_ooxml(out_docx)

            assert audit["ok"], f"{fname} OOXML audit failed: {audit['errors']}"
            assert audit["word365_compatible"] is True
            assert audit["shading_count"] == 0, f"{fname} contains <w:shd> fills!"
            assert audit["omath_count"] >= 5, f"{fname} missing native <m:oMath> formulas"
            assert audit["tables_with_blank_after"] == audit["table_count"]
            assert audit["figures_with_blank_after"] == audit["figure_count"]
            assert audit["tbl_header_count"] == audit["table_count"]
            assert audit["metadata"]["Application"] == "Microsoft Office Word"
            assert audit["metadata"]["AppVersion"] == "16.0000"
            assert audit["metadata"]["description"] == ""
