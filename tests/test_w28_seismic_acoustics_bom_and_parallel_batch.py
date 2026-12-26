"""Tests for W28: SP 14 seismic, SP 51 acoustics, GOST BOM exporter (CLI/REST), and parallel batch --merge-pdf."""

from __future__ import annotations

import pathlib

import pytest
from fastapi.testclient import TestClient

from openmath.batch import batch_variants
from openmath.cli import main as cli_main
from openmath.exporters.bom_exporter import export_bom, extract_bom
from openmath.sdk import Sheet
from openmath.server import app
from openmath.standards.acoustics_sp51 import (
    db_sum,
    sabine_reverb_time,
    sound_attenuation_distance,
    sound_insulation_mass_law,
)
from openmath.standards.seismic_sp14 import (
    sp14_beta,
    sp14_response_spectrum,
    sp14_seismic_force,
)

EXAMPLES_DIR = pathlib.Path(__file__).resolve().parent.parent / "examples"
client = TestClient(app)


def test_sp14_seismic_spectral_method():
    # Plateau for soil II (0.1..0.4 s) and soil III (0.1..0.8 s)
    assert sp14_beta(0.0, "II") == pytest.approx(1.0)
    assert sp14_beta(0.25, "II") == pytest.approx(2.5)
    assert sp14_beta(0.7, "III") == pytest.approx(2.5)
    assert sp14_beta(1.0, "II") == pytest.approx(2.5 * (0.4 ** 0.5), rel=1e-4)
    assert sp14_beta(10.0, "II") == pytest.approx(0.8)  # Lower bound 0.8

    # Seismic force with Pint units via engine
    s = (
        Sheet("SP14 Seismic")
        .define("m_floor := 50000 kg")
        .define("T1 := 0.35 s")
        .define_eval("S_seis := sp14_seismic_force(m_floor, T1, 8, 'II', 0.25, 1.0, 1.0)", unit="kN")
        .define_eval("spec := sp14_response_spectrum([0.1, 0.3, 1.0], 8, 'II')")
        .evaluate()
    )
    # 50000 kg * 9.80665 * 0.2 * 2.5 * 0.25 / 1000 = 61.2916 kN
    assert s["S_seis"] == pytest.approx(61.2916, rel=1e-3)
    assert len(s["spec"]) == 3 and s["spec"][1] > s["spec"][2]

    # Direct helper check for intensity 9
    f9 = sp14_seismic_force(50_000, 0.3, intensity=9, soil="III", K1=0.25)
    assert f9.to("kN").magnitude == pytest.approx(122.583, rel=1e-3)


def test_sp51_acoustics_functions():
    assert db_sum(70, 70) == pytest.approx(73.0103, rel=1e-4)
    # Doubling distance drops SPL by ~6.02 dB
    assert sound_attenuation_distance(85, 2, 1) == pytest.approx(78.9794, rel=1e-3)
    assert sound_attenuation_distance(85, 10, 1) == pytest.approx(65.0, rel=1e-3)
    # Mass law for 250 kg/m^2 concrete wall at 500 Hz (~54.7 dB)
    r_db = sound_insulation_mass_law(250, 500)
    assert 50.0 < r_db < 60.0
    # Sabine T60 = 0.161 * 300 / 45 = 1.0733 s
    t60 = sabine_reverb_time(300, 45)
    assert t60.to("s").magnitude == pytest.approx(1.0733, rel=1e-3)

    # Engine invocation with Pint units & Russian aliases
    s = (
        Sheet("SP51 Acoustics")
        .define_eval("T60 := реверберация_сэбин(300 m^3, 45 m^2)", unit="s")
        .define_eval("R_wall := звукоизоляция_масса(250 kg/m^2, 500 Hz)")
        .evaluate()
    )
    assert s["T60"] == pytest.approx(1.0733, rel=1e-3)
    assert s["R_wall"] == pytest.approx(r_db, rel=1e-3)


def test_bom_exporter_cli_and_rest_api(tmp_path: pathlib.Path):
    # Extract BOM from flagship gearbox example (motor + bearing) + steel beam example (IPE + mass)
    gb_path = EXAMPLES_DIR / "gearbox_reducer_gost21354.omath.json"
    beam_path = EXAMPLES_DIR / "eurocode3_steel_beam.omath.json"

    rep_gb = extract_bom(Sheet.from_file(gb_path).worksheet)
    assert rep_gb.total_items >= 2
    joined = " ".join(it.name + " " + it.designation for it in rep_gb.items)
    assert "АИР" in joined and "8338" in joined

    # Also test explicit BOM table extraction + CSV/XLSX export
    s_bom = (
        Sheet("Assembly BOM Test")
        .define_eval("D_fl := gost_flange(100, 16, 'D')", unit="mm")
        .table(
            "Спецификация",
            ["Обозначение", "Наименование", "Кол-во", "Масса ед., кг", "Примечание"],
            [["ОМ-001", "Корпус редуктора", 1, 18.5, "Чугун СЧ20"]],
        )
        .evaluate()
    )
    csv_out, rep_csv = export_bom(s_bom.worksheet, tmp_path / "spec.csv")
    xlsx_out, rep_xlsx = export_bom(s_bom.worksheet, tmp_path / "spec.xlsx")
    assert csv_out.is_file() and "Корпус редуктора" in csv_out.read_text(encoding="utf-8-sig")
    assert xlsx_out.is_file() and xlsx_out.read_bytes()[:2] == b"PK"
    assert rep_csv.total_items >= 2 and rep_xlsx.total_mass_kg == pytest.approx(18.5)

    # CLI `openmath bom`
    cli_csv = tmp_path / "cli_bom.csv"
    assert cli_main(["bom", str(beam_path), "-o", str(cli_csv)]) == 0
    assert cli_csv.is_file()
    assert "Eurocode 3" in cli_csv.read_text(encoding="utf-8-sig")

    # REST `POST /api/export/bom` (xlsx, csv, json)
    ws_json = Sheet.from_file(beam_path).worksheet.model_dump()
    r_xlsx = client.post("/api/export/bom?format=xlsx", json=ws_json)
    assert r_xlsx.status_code == 200 and r_xlsx.content[:2] == b"PK"

    r_csv = client.post("/api/export/bom?format=csv", json=ws_json)
    assert r_csv.status_code == 200 and "Поз." in r_csv.text

    r_json = client.post("/api/export/bom?format=json", json=ws_json)
    assert r_json.status_code == 200 and r_json.json()["total_items"] >= 1


def test_parallel_batch_workers_and_merge_pdf(tmp_path: pathlib.Path):
    tpl = (
        Sheet("Parametric Beam")
        .define("L := 4 m")
        .define("q := 10 kN/m")
        .define_eval("M_max := q * L^2 / 8", unit="kN*m")
        .evaluate()
    )
    tpl_path = tmp_path / "tpl.omath.json"
    tpl.to_json(tpl_path)

    variants = [
        {"name": f"Var {i:02d}", "inputs": {"L": {"value": 3 + i * 0.2, "units": "m"}, "q": {"value": 10 + i, "units": "kN/m"}}}
        for i in range(1, 26)
    ]

    out_dir = tmp_path / "batch_out"
    rows = batch_variants(
        tpl_path,
        variants,
        out_dir=out_dir,
        outputs=["M_max"],
        formats=("omath",),
        workers=4,
        merge_pdf=True,
    )
    # Deterministic variant ordering preserved across 25 parallel jobs
    assert len(rows) == 25
    assert [r["variant"] for r in rows] == [f"Var {i:02d}" for i in range(1, 26)]
    assert rows[0]["outputs"]["M_max"]["value"] < rows[-1]["outputs"]["M_max"]["value"]

    # Combined PDF album created and valid multi-page PDF with bookmarks
    album_pdf = out_dir / "Batch Album.pdf"
    assert album_pdf.is_file()
    pdf_bytes = album_pdf.read_bytes()
    assert pdf_bytes.startswith(b"%PDF-")
    assert pdf_bytes.count(b"/Type /Page") >= 25
    assert b"/Outlines" in pdf_bytes

    # CLI `openmath batch --workers 2 --merge-pdf`
    var_json = tmp_path / "vars.json"
    var_json.write_text(
        '[{"name":"A","inputs":{"L":{"value":4,"units":"m"}}},{"name":"B","inputs":{"L":{"value":6,"units":"m"}}}]',
        encoding="utf-8",
    )
    cli_out = tmp_path / "cli_batch"
    assert (
        cli_main(
            [
                "batch",
                str(tpl_path),
                "--variants",
                str(var_json),
                "--formats",
                "omath",
                "--workers",
                "2",
                "--merge-pdf",
                "--out-dir",
                str(cli_out),
            ]
        )
        == 0
    )
    assert (cli_out / "Batch Album.pdf").is_file()
