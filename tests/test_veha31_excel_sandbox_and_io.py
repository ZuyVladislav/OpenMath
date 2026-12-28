"""Unit and security tests for READEXCEL, WRITEEXCEL, READCSV and path-traversal sandboxing."""

from __future__ import annotations

import pathlib

import pytest
from fastapi.testclient import TestClient

from openmath.engine.evaluator import evaluate_worksheet
from openmath.engine.excel_io import (
    excel_sandbox_context,
    read_csv_matrix,
    read_excel_matrix,
    resolve_sandboxed_io_path,
    write_csv_matrix,
    write_excel_matrix,
)
from openmath.models import Region, Worksheet
from openmath.server import create_app


def test_readexcel_shorthand_sheet_bang_and_range_only(tmp_path: pathlib.Path) -> None:
    xlsx_path = tmp_path / "beam_loads.xlsx"
    write_excel_matrix(
        xlsx_path,
        [[10.0, 20.0, 30.0], [40.0, 50.0, 60.0]],
        sheet="Loads",
        start_cell="B2",
    )

    m_bang = read_excel_matrix(xlsx_path, "Loads!B2:D3")
    assert m_bang.shape == (2, 3)
    assert m_bang[0, 0] == pytest.approx(10.0)
    assert m_bang[1, 2] == pytest.approx(60.0)

    m_range = read_excel_matrix(xlsx_path, "B2:D3")
    assert m_range.shape == (2, 3)
    assert m_range[1, 0] == pytest.approx(40.0)


def test_readexcel_writeexcel_readcsv_live_in_worksheet_sandbox(tmp_path: pathlib.Path) -> None:
    # Seed CSV inside sandbox
    csv_path = tmp_path / "sensors.csv"
    write_csv_matrix(csv_path, [[2.0, 4.0], [6.0, 8.0]], delimiter=";")

    ws = Worksheet(
        title="Excel & CSV Sandbox Round-Trip",
        regions=[
            Region(id="r1", kind="math", y=10, expression='A := READCSV("sensors.csv")', operator="define_eval"),
            Region(id="r2", kind="math", y=30, expression="B := A * 10 kN", operator="define_eval"),
            Region(
                id="r3",
                kind="math",
                y=50,
                expression='p_out := WRITEEXCEL("out/results.xlsx", B, "Forces", "B2")',
                operator="define",
            ),
            Region(
                id="r4",
                kind="math",
                y=70,
                expression='C := READEXCEL("out/results.xlsx", "Forces!B2:C3")',
                operator="define_eval",
            ),
            Region(id="r5", kind="math", y=90, expression="s := mean(C)", operator="define_eval"),
        ],
    )
    with excel_sandbox_context(tmp_path):
        ev = evaluate_worksheet(ws)

    by_id = {r.id: r.result for r in ev.regions}
    assert by_id["r1"].ok and by_id["r1"].value == [[2.0, 4.0], [6.0, 8.0]]
    assert by_id["r4"].ok and by_id["r4"].value == [[20.0, 40.0], [60.0, 80.0]]
    assert by_id["r5"].ok and by_id["r5"].value == pytest.approx(50.0)
    assert (tmp_path / "out" / "results.xlsx").is_file()


def test_sandbox_blocks_path_traversal_unc_and_disallowed_extensions(tmp_path: pathlib.Path) -> None:
    secret_csv = tmp_path / "secret.csv"
    write_csv_matrix(secret_csv, [[99, 100]])
    sandbox = tmp_path / "sandbox"
    sandbox.mkdir()
    (sandbox / "notes.py").write_text("SECRET = 1\n", encoding="utf-8")

    with excel_sandbox_context(sandbox):
        # Traversal outside sandbox
        with pytest.raises(PermissionError, match="sandbox"):
            read_csv_matrix("../secret.csv")
        with pytest.raises(PermissionError, match="sandbox"):
            write_excel_matrix("../evil.xlsx", [[1]])
        # Absolute path outside sandbox
        with pytest.raises(PermissionError, match="sandbox"):
            read_csv_matrix(str(secret_csv))
        # Disallowed file extension inside sandbox
        with pytest.raises(PermissionError, match="extension"):
            read_csv_matrix("notes.py")
        with pytest.raises(PermissionError, match="extension"):
            write_excel_matrix("payload.exe", [[1]])
        # UNC path and NUL byte
        with pytest.raises(PermissionError, match="UNC"):
            resolve_sandboxed_io_path(r"\\fileserver\share\data.xlsx")
        with pytest.raises(PermissionError, match="NUL"):
            resolve_sandboxed_io_path("data.csv\x00.xlsx")

    # Even without explicit sandbox_root, '..' traversal is blocked
    with pytest.raises(PermissionError, match="traversal"):
        read_csv_matrix("../secret.csv")


def test_api_evaluate_enforces_excel_sandbox(tmp_path: pathlib.Path) -> None:
    outside_csv = tmp_path / "outside.csv"
    write_csv_matrix(outside_csv, [[7, 8]])

    sandbox = tmp_path / "workspace"
    sandbox.mkdir()
    inside_csv = sandbox / "inside.csv"
    write_csv_matrix(inside_csv, [[3, 4], [5, 6]])

    client = TestClient(create_app(data_root=sandbox))

    # Allowed relative read inside sandbox
    ok_ws = Worksheet(
        title="API Sandbox OK",
        regions=[
            Region(id="r1", kind="math", y=10, expression='M := READCSV("inside.csv")', operator="define_eval"),
            Region(id="r2", kind="math", y=30, expression="t := mean(M)", operator="define_eval"),
        ],
    )
    resp_ok = client.post("/api/evaluate", json=ok_ws.model_dump())
    assert resp_ok.status_code == 200
    body_ok = resp_ok.json()
    assert body_ok["regions"][1]["result"]["ok"] is True
    assert body_ok["regions"][1]["result"]["value"] == pytest.approx(4.5)

    # Blocked traversal escape via HTTP API
    bad_ws = Worksheet(
        title="API Sandbox Escape Attempt",
        regions=[
            Region(id="r1", kind="math", y=10, expression='M := READCSV("../outside.csv")', operator="define_eval"),
        ],
    )
    resp_bad = client.post("/api/evaluate", json=bad_ws.model_dump())
    assert resp_bad.status_code == 200
    res_bad = resp_bad.json()["regions"][0]["result"]
    assert res_bad["ok"] is False
    assert "Access denied" in (res_bad.get("error") or "")
