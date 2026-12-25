"""Milestone 4 tests — Double-click initial .mcdx opening & 10 real engineering DOCX reports."""

from __future__ import annotations

import pathlib
import zipfile

from fastapi.testclient import TestClient

from openmath.engine.evaluator import evaluate_worksheet
from openmath.exporters.docx_exporter import export_docx
from openmath.mcdx.reader import read_mcdx
from openmath.models import Region, Worksheet
from openmath.server import create_app

ROOT = pathlib.Path(__file__).resolve().parent.parent


def test_initial_file_endpoint_opens_mcdx_once(monkeypatch):
    mcdx_path = ROOT / "tests" / "fixtures" / "io.mcdx"
    monkeypatch.setenv("OPENMATH_INITIAL_FILE", str(mcdx_path))
    client = TestClient(create_app())

    r1 = client.get("/api/initial-file")
    assert r1.status_code == 200
    d1 = r1.json()
    assert d1["has_file"] is True
    assert d1["filename"] == "io.mcdx"
    assert len(d1["worksheet"]["regions"]) > 0

    # Consumed once so F5 reload doesn't overwrite user edits
    r2 = client.get("/api/initial-file")
    assert r2.status_code == 200
    assert r2.json()["has_file"] is False


def test_generate_10_diverse_engineering_docx_reports(tmp_path: pathlib.Path):
    """Verify 10 diverse real engineering reports export cleanly to OOXML DOCX with OMML equations."""
    worksheets: list[tuple[str, Worksheet]] = []

    # 1..4: All 4 shipped engineering examples
    for ex_file in sorted((ROOT / "examples").glob("*.omath.json")):
        worksheets.append((ex_file.stem.replace(".omath", ""), Worksheet.from_json(ex_file.read_text(encoding="utf-8"))))

    # 5..9: 5 real PTC Mathcad Prime .mcdx fixtures
    for mcdx_name in ("io.mcdx", "log-exp.mcdx", "trig.mcdx", "RC_torsion.mcdx", "breaks-sets-logic.mcdx"):
        worksheets.append((mcdx_name.replace(".mcdx", ""), read_mcdx(ROOT / "tests" / "fixtures" / mcdx_name)))

    # 10: ODE + Polar Complex + GOST Pipe/Bolt report
    worksheets.append(
        (
            "ode_gost_complex_report",
            Worksheet(
                title="ОДУ, комплексные цепи и ГОСТ-крепёж",
                regions=[
                    Region(id="t1", kind="text", y=10, text="1. Расчёт RC-цепи (Odesolve) и болтового соединения", text_style="heading"),
                    Region(id="m1", kind="math", y=25, expression="U := 220 V ∠ 30 deg"),
                    Region(id="m2", kind="math", y=40, expression='W_pipe := gost_pipe("159x5", "Wx")', result_unit="cm^3"),
                    Region(id="m3", kind="math", y=55, expression='N_b := gost_bolt("M20", "Abn") * gost_bolt_class("8.8", "Rbt")', result_unit="kN"),
                ],
            ),
        )
    )

    assert len(worksheets) == 10
    for name, ws in worksheets:
        ev = evaluate_worksheet(ws)
        out = export_docx(ev, tmp_path / f"{name}.docx")
        assert out.exists() and out.stat().st_size > 4_000
        with zipfile.ZipFile(out, "r") as zf:
            doc_xml = zf.read("word/document.xml").decode("utf-8")
            assert "<m:oMath" in doc_xml or "<w:tbl" in doc_xml
            assert "<w:shd" not in doc_xml
