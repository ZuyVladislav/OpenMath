"""Wave W49 tests: CSV/TSV sensor importer, `openmath convert-dir` parallel migrator & Verification Book 38/38."""

from __future__ import annotations

import json
import pathlib
import shutil

import pytest
from fastapi.testclient import TestClient

from openmath import Sheet
from openmath.cli import convert_directory, main as cli_main
from openmath.engine.evaluator import evaluate_worksheet
from openmath.importers import parse_csv_bytes, parse_csv_text, read_csv
from openmath.models import Worksheet
from openmath.server import create_app
from openmath.verification import run_verification_benchmarks

REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent
EXAMPLES_DIR = REPO_ROOT / "examples"


class TestCsvSensorImporter:
    def test_csv_and_tsv_delimiters_bom_units_stats_and_plot(self, tmp_path: pathlib.Path) -> None:
        # Semicolon-separated UTF-8 BOM CSV with European decimal commas & units
        csv_text = (
            "\ufeffTime [s];Force (kN);Temp [degC]\n"
            "0,0;0,0;20,0\n"
            "1,0;10,5;22,5\n"
            "2,0;24,0;26,0\n"
            "3,0;18,2;25,5\n"
            "4,0;5,1;21,0\n"
        )
        csv_file = tmp_path / "tensile_test.csv"
        csv_file.write_bytes(csv_text.encode("utf-8"))

        ws = evaluate_worksheet(read_csv(csv_file))
        assert ws.title == "tensile test"

        tables = [r for r in ws.regions if r.kind == "table"]
        assert len(tables) == 1
        assert tables[0].headers == ["Time", "Force", "Temp"]
        assert tables[0].column_units == ["s", "kN", "degC"]
        assert len(tables[0].rows) == 5

        s = Sheet.from_worksheet(ws).evaluate()
        assert s["Force_mean"] == pytest.approx(11.56, rel=1e-4)
        assert s["Force_max"] == pytest.approx(24.0, rel=1e-4)
        assert s["Force_stdev"] == pytest.approx(8.664, rel=1e-3)
        assert s.quantity("Force_max").to("kN").magnitude == pytest.approx(24.0, rel=1e-4)

        plots = [r for r in ws.regions if r.kind == "plot"]
        assert len(plots) == 1
        assert plots[0].result is not None and plots[0].result.ok is True
        assert plots[0].result.plot_svg

        # TSV auto-detection
        tsv_data = b"x [mm]\tDeflection (mm)\n0\t0.0\n100\t1.2\n200\t2.8\n300\t4.5\n"
        ws_tsv = evaluate_worksheet(parse_csv_bytes(tsv_data, title="Deflection TSV", delimiter="\t"))
        st = Sheet.from_worksheet(ws_tsv).evaluate()
        assert st["Deflection_max"] == pytest.approx(4.5, rel=1e-4)

        # Sheet.from_file supports .csv
        s_from_file = Sheet.from_file(csv_file).evaluate()
        assert s_from_file["Force_max"] == pytest.approx(24.0, rel=1e-4)

    def test_cli_convert_csv_and_rest_api_import_csv(self, tmp_path: pathlib.Path) -> None:
        csv_src = (
            "Time [s],Stress (MPa)\n"
            "0,10.0\n"
            "1,45.0\n"
            "2,120.0\n"
            "3,85.0\n"
        )
        src_path = tmp_path / "strain_gauge.csv"
        src_path.write_text(csv_src, encoding="utf-8")

        out_omath = tmp_path / "strain_gauge.omath.json"
        out_docx = tmp_path / "strain_gauge.docx"
        assert cli_main(["convert", str(src_path), str(out_omath)]) == 0
        assert cli_main(["convert", str(src_path), str(out_docx)]) == 0
        assert out_omath.is_file() and out_docx.is_file() and out_docx.stat().st_size > 2000

        # REST API POST /api/import/csv
        client = TestClient(create_app())
        resp = client.post(
            "/api/import/csv",
            files={"file": ("sensor_log.csv", csv_src.encode("utf-8"), "text/csv")},
        )
        assert resp.status_code == 200
        ws = Worksheet.model_validate(resp.json())
        assert any(r.kind == "table" for r in ws.regions)
        assert any(r.kind == "plot" and r.result and r.result.plot_svg for r in ws.regions)
        s = Sheet.from_worksheet(ws).evaluate()
        assert s["Stress_max"] == pytest.approx(120.0, rel=1e-4)

        with pytest.raises(ValueError):
            parse_csv_text("   \n# only comments\n")


class TestConvertDirMigrator:
    def test_convert_dir_recursive_parallel_omath_html_and_docx(self, tmp_path: pathlib.Path) -> None:
        src = tmp_path / "legacy_kb"
        sub = src / "sub_dept"
        sub.mkdir(parents=True)

        # Populate heterogeneous engineering files: .csv, .m (MATLAB), .omath.json
        (src / "sensor.csv").write_text("t [s],P (kPa)\n0,100\n1,150\n2,210\n", encoding="utf-8")
        (sub / "calc_shaft.m").write_text("T = 250; % [N*m]\nd = 0.04; % [m]\ntau = 16 * T / (pi * d^3); % [MPa]\n", encoding="utf-8")
        shutil.copy2(EXAMPLES_DIR / "beam_bending_sopromat.omath.json", sub / "beam.omath.json")

        out_omath = tmp_path / "out_omath"
        rep = convert_directory(src, out_omath, to_format="omath", workers=2)
        assert rep["total"] == 3
        assert rep["converted"] == 3
        assert rep["failed"] == 0
        assert rep["elapsed_ms"] >= 0.0
        assert (out_omath / "sensor.omath.json").is_file()
        assert (out_omath / "sub_dept" / "calc_shaft.omath.json").is_file()
        assert (out_omath / "sub_dept" / "beam.omath.json").is_file()

        # CLI `openmath convert-dir ... --to html --workers 2 --json`
        out_html = tmp_path / "out_html"
        assert cli_main(["convert-dir", str(src), str(out_html), "--to", "html", "--workers", "2", "--json"]) == 0
        assert (out_html / "sensor.html").is_file()
        assert (out_html / "sub_dept" / "beam.html").is_file()

        # CLI `--to docx`
        out_docx = tmp_path / "out_docx"
        assert cli_main(["convert-dir", str(src), str(out_docx), "--to", "docx", "--workers", "2"]) == 0
        assert (out_docx / "sub_dept" / "beam.docx").is_file()


class TestVerificationBook38:
    def test_verification_book_38_cases_including_newmark_buckling_frame3d(self) -> None:
        rep = run_verification_benchmarks()
        assert rep.ok is True, f"Failed cases: {[c.model_dump() for c in rep.cases if not c.passed]}"
        assert rep.total_cases >= 38
        assert rep.passed_cases == rep.total_cases
        assert rep.failed_cases == 0

        by_id = {c.id: c for c in rep.cases}
        for cid in ("VB-36", "VB-37", "VB-38"):
            assert cid in by_id, f"Missing {cid} in Verification Book"
            assert by_id[cid].passed is True
            assert by_id[cid].rel_error_pct <= by_id[cid].tolerance_pct

        assert by_id["VB-36"].computed == pytest.approx(2.0, rel=2e-3)
        assert by_id["VB-37"].computed == pytest.approx(150.0, rel=1e-3)
        assert by_id["VB-38"].computed == pytest.approx(45.0, rel=1e-3)
