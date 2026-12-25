"""Tests for project portfolio bundler (`openmath bundle`), SP 16 welds, GOST 13765 springs, and unified version."""

from __future__ import annotations

import json
import math
import pathlib
import tomllib
import zipfile

import pytest
from fastapi.testclient import TestClient

from openmath import Sheet, __version__
from openmath.cli import main as cli_main
from openmath.engine.excel_io import read_xlsx_rows
from openmath.portfolio import build_project_bundle
from openmath.server import app
from openmath.signoff import sign_worksheet
from openmath.standards.welds_springs import (
    spring_natural_freq,
    spring_shear_stress,
    spring_stiffness,
    spring_wahl_factor,
    weld_fillet_capacity,
    weld_fillet_leg,
)
from openmath.units import get_ureg

ROOT = pathlib.Path(__file__).resolve().parents[1]


class TestWeldsAndSprings:
    def test_sp16_fillet_weld_roundtrip(self) -> None:
        ureg = get_ureg()
        # kf=8 mm, lw=200 mm, Rwf=215 MPa, beta_f=0.7 -> N = 0.7 * 8 * 200 * 215 / 1000 = 240.8 kN
        cap = weld_fillet_capacity(
            ureg.Quantity(8, "mm"),
            ureg.Quantity(200, "mm"),
            ureg.Quantity(215, "MPa"),
            beta_f=0.7,
        )
        assert cap.to("kN").magnitude == pytest.approx(240.8, rel=1e-6)

        # Exact inverse: weld_fillet_leg must recover 8.0 mm
        kf_req = weld_fillet_leg(cap, ureg.Quantity(0.2, "m"), ureg.Quantity(215, "MPa"), beta_f=0.7)
        assert kf_req.to("mm").magnitude == pytest.approx(8.0, rel=1e-6)

    def test_gost13765_helical_spring_formulas(self) -> None:
        ureg = get_ureg()
        g = ureg.Quantity(78.5, "GPa")
        d = ureg.Quantity(4, "mm")
        d_mean = ureg.Quantity(32, "mm")
        n = 10

        # C = 32 / 4 = 8 -> K_W = (32-1)/(32-4) + 0.615/8 = 31/28 + 0.076875 = 1.184018
        kw = spring_wahl_factor(d_mean, d)
        assert kw == pytest.approx(31.0 / 28.0 + 0.615 / 8.0, rel=1e-6)

        # c = 78500 * 4^4 / (8 * 32^3 * 10) = 7.6660 N/mm
        c_stiff = spring_stiffness(g, d, d_mean, n)
        assert c_stiff.to("N/mm").magnitude == pytest.approx(78500.0 * 256.0 / (8.0 * 32768.0 * 10.0), rel=1e-6)

        # tau_max at F = 500 N
        tau = spring_shear_stress(ureg.Quantity(500, "N"), d, d_mean)
        expected_tau = kw * 8.0 * 500.0 * 32.0 / (math.pi * 64.0)
        assert tau.to("MPa").magnitude == pytest.approx(expected_tau, rel=1e-5)

        # Surge frequency f1 = (d / (2*pi*D^2*n)) * sqrt(G / (2*rho))
        f1 = spring_natural_freq(d, d_mean, n, g, ureg.Quantity(7850, "kg/m**3"))
        expected_f1 = (0.004 / (2.0 * math.pi * (0.032**2) * 10.0)) * math.sqrt(78.5e9 / (2.0 * 7850.0))
        assert f1.to("Hz").magnitude == pytest.approx(expected_f1, rel=1e-5)

    def test_welds_and_springs_inside_worksheet(self) -> None:
        s = (
            Sheet("Welds & Springs check")
            .define("kf := 8 mm")
            .define("lw := 200 mm")
            .define("Rwf := 215 MPa")
            .define_eval("N_weld := weld_fillet_capacity(kf, lw, Rwf, 0.7)", unit="kN")
            .define_eval("c_spr := spring_stiffness(78.5 GPa, 4 mm, 32 mm, 10)", unit="N/mm")
            .define_eval("tau_spr := spring_shear_stress(500 N, 4 mm, 32 mm)", unit="MPa")
            .define_eval("f1_spr := spring_natural_freq(4 mm, 32 mm, 10)", unit="Hz")
            .evaluate()
        )
        assert s["N_weld"] == pytest.approx(240.8, rel=1e-4)
        assert s["c_spr"] == pytest.approx(7.666, rel=1e-3)
        assert s["tau_spr"] > 700.0
        assert s["f1_spr"] > 100.0
        assert s.lint(strict=True).ok


class TestProjectPortfolioBundle:
    def test_bundle_directory_and_zip_with_pdf_and_signoff(self, tmp_path: pathlib.Path) -> None:
        src_dir = tmp_path / "project_sheets"
        src_dir.mkdir()

        s1 = src_dir / "beam.omath.json"
        s2 = src_dir / "weld.omath.json"
        (
            Sheet("Балка 1", gost_frame=True)
            .define("L := 4 m")
            .define("q := 15 kN/m")
            .define_eval("M_max := q * L^2 / 8", unit="kN*m")
            .to_json(s1)
        )
        (
            Sheet("Сварной узел 2", gost_frame=True)
            .define("kf := 6 mm")
            .define("lw := 150 mm")
            .define_eval("N_cap := weld_fillet_capacity(kf, lw, 215 MPa, 0.7)", unit="kN")
            .to_json(s2)
        )
        # Sign s1 with embedded SHA-256 stamp
        sign_worksheet(s1, author="ГИП", role="Проверил", embed=True, save_sheet=True, write_sidecar=False)

        # 1. Build into directory with PDF copies
        out_dir = tmp_path / "deliverable_dir"
        manifest = build_project_bundle([src_dir], out_dir, include_pdf=True, strict=True)
        assert manifest["ok"] is True
        assert manifest["sheet_count"] == 2
        assert manifest["passed_count"] == 2
        assert (out_dir / "index.html").is_file()
        assert (out_dir / "summary.xlsx").is_file()
        assert (out_dir / "project_manifest.json").is_file()
        assert (out_dir / "pdfs" / "beam.pdf").read_bytes().startswith(b"%PDF")
        assert (out_dir / "pdfs" / "weld.pdf").read_bytes().startswith(b"%PDF")

        by_file = {item["filename"]: item for item in manifest["sheets"]}
        assert by_file["beam.omath.json"]["signoff_status"] == "verified"
        assert by_file["weld.omath.json"]["signoff_status"] == "unsigned"
        assert len(by_file["beam.omath.json"]["sha256"]) == 64

        rows = read_xlsx_rows(out_dir / "summary.xlsx")
        assert len(rows) == 3  # Header + 2 sheets

        # 2. Build into single .zip archive via CLI `openmath bundle`
        out_zip = tmp_path / "project_bundle.zip"
        rc = cli_main(["bundle", str(s1), str(s2), "-o", str(out_zip), "--strict"])
        assert rc == 0
        assert zipfile.is_zipfile(out_zip)
        with zipfile.ZipFile(out_zip, "r") as zf:
            names = set(zf.namelist())
            assert {"index.html", "summary.xlsx", "project_manifest.json"} <= names


class TestSingleSourceOfVersion:
    def test_version_matches_pyproject_health_and_cli(self, capsys: pytest.CaptureFixture[str]) -> None:
        pyproject = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
        assert __version__ == pyproject["project"]["version"]

        client = TestClient(app)
        resp = client.get("/api/health")
        assert resp.status_code == 200
        assert resp.json()["version"] == __version__

        with pytest.raises(SystemExit) as exc:
            cli_main(["--version"])
        assert exc.value.code == 0
        assert __version__ in capsys.readouterr().out
