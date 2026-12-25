"""Integration tests for FastAPI REST API endpoints."""

from __future__ import annotations

import math
import pathlib
import zipfile
import io

from fastapi.testclient import TestClient

from openmath.server import create_app

ROOT = pathlib.Path(__file__).resolve().parent.parent
client = TestClient(create_app())


def test_health_and_examples_api():
    r = client.get("/api/health")
    assert r.status_code == 200
    assert r.json()["status"] == "ok"

    ex = client.get("/api/examples")
    assert ex.status_code == 200
    ids = [item["id"] for item in ex.json()]
    assert "beam_bending_sopromat" in ids
    assert "shaft_machine_design" in ids
    assert "enir_construction_earthwork" in ids

    beam = client.get("/api/examples/beam_bending_sopromat")
    assert beam.status_code == 200
    data = beam.json()
    sigma_reg = next(reg for reg in data["regions"] if reg["id"] == "r_sigma")
    assert sigma_reg["result"]["ok"] is True
    assert sigma_reg["result"]["unit"] == "MPa"


def test_import_and_export_mcdx_pdf_docx_api():
    io_mcdx = ROOT / "tests" / "fixtures" / "io.mcdx"
    with io_mcdx.open("rb") as f:
        r_imp = client.post("/api/import/mcdx", files={"file": ("io.mcdx", f, "application/octet-stream")})
    assert r_imp.status_code == 200
    ws_data = r_imp.json()
    assert len(ws_data["regions"]) >= 6

    r_mcdx = client.post("/api/export/mcdx", json=ws_data)
    assert r_mcdx.status_code == 200
    assert r_mcdx.content[:2] == b"PK"

    r_pdf = client.post("/api/export/pdf", json=ws_data)
    assert r_pdf.status_code == 200
    assert r_pdf.content.startswith(b"%PDF-")

    r_docx = client.post("/api/export/docx", json=ws_data)
    assert r_docx.status_code == 200
    assert r_docx.content[:2] == b"PK"
    with zipfile.ZipFile(io.BytesIO(r_docx.content)) as zf:
        assert "word/document.xml" in zf.namelist()


def test_batch_zip_and_preview_api():
    beam = client.get("/api/examples/beam_bending_sopromat").json()
    payload = {
        "worksheet": beam,
        "variants": [
            {"name": "Вариант 1", "inputs": {"q": {"value": 10, "units": "kN/m"}, "L": {"value": 4, "units": "m"}}},
            {"name": "Вариант 2", "inputs": {"q": {"value": 20, "units": "kN/m"}, "L": {"value": 4, "units": "m"}}},
        ],
        "outputs": ["M_max", "sigma"],
        "formats": ["mcdx", "pdf"],
    }
    r_prev = client.post("/api/batch/preview", json=payload)
    assert r_prev.status_code == 200
    rows = r_prev.json()
    assert len(rows) == 2
    assert math.isclose(rows[0]["outputs"]["M_max"]["value"], 20.0, rel_tol=1e-4)
    assert math.isclose(rows[1]["outputs"]["M_max"]["value"], 40.0, rel_tol=1e-4)

    r_zip = client.post("/api/batch/zip", json=payload)
    assert r_zip.status_code == 200
    with zipfile.ZipFile(io.BytesIO(r_zip.content)) as zf:
        names = set(zf.namelist())
        assert "summary.csv" in names
        assert "summary.json" in names
        assert any(n.endswith(".mcdx") for n in names)
        assert any(n.endswith(".pdf") for n in names)
