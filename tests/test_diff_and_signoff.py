"""Tests for semantic worksheet diff (`openmath/diff.py`) and SHA-256 sign-off (`openmath/signoff.py`)."""

from __future__ import annotations

import copy
import json
import math
import pathlib

from fastapi.testclient import TestClient

from openmath.batch import load_template
from openmath.cli import main as cli_main
from openmath.diff import diff_to_html, diff_to_markdown, diff_worksheets, format_diff_text
from openmath.mcdx.writer import write_mcdx
from openmath.mcp_server import handle_jsonrpc_message
from openmath.models import Region, Worksheet
from openmath.server import create_app
from openmath.signoff import sign_worksheet, verify_worksheet

REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent
SHAFT_EXAMPLE = REPO_ROOT / "examples" / "shaft_machine_design.omath.json"


# ---------------------------------------------------------------------------
# 1. Semantic Engineering Diff Tests
# ---------------------------------------------------------------------------


def test_semantic_diff_detects_all_status_categories() -> None:
    ws_old = Worksheet(
        title="Rev 1",
        regions=[
            Region(id="r1", kind="math", x=20, y=20, expression="F := 10 kN", operator="define", alias="F", alias_role="input"),
            Region(id="r2", kind="math", x=20, y=40, expression="A := 100 mm^2", operator="define", alias="A", alias_role="input"),
            Region(id="r3", kind="math", x=20, y=60, expression="sigma := F / A", operator="define_eval", result_unit="MPa", alias="sigma", alias_role="output"),
            Region(id="r4", kind="math", x=20, y=80, expression="L := 2 m", operator="define_eval", result_unit="m", alias="L"),
            Region(id="r5", kind="math", x=20, y=100, expression="k_old := 1.5", operator="define_eval", alias="k_old"),
            Region(id="r6", kind="math", x=20, y=120, expression="broken := 10 m + 5 kg", operator="define_eval", alias="broken"),
            Region(id="r7", kind="math", x=20, y=140, expression="ok_then_err := 5 * 2", operator="define_eval", alias="ok_then_err"),
            Region(id="r8", kind="math", x=20, y=160, expression="const_c := 42", operator="define_eval", alias="const_c"),
        ],
    )

    ws_new = Worksheet(
        title="Rev 2",
        regions=[
            Region(id="r1", kind="math", x=20, y=20, expression="F := 15 kN", operator="define", alias="F", alias_role="input"),  # formula_changed (+50%)
            Region(id="r2", kind="math", x=20, y=40, expression="A := 100 mm^2", operator="define", alias="A", alias_role="input"),  # unchanged
            Region(id="r3", kind="math", x=20, y=60, expression="sigma := F / A", operator="define_eval", result_unit="MPa", alias="sigma", alias_role="output"),  # value_changed (100 -> 150 MPa, +50%)
            Region(id="r4", kind="math", x=20, y=80, expression="L := 2.5 m", operator="define_eval", result_unit="mm", alias="L"),  # unit_changed (2 m -> 2500 mm, delta +500 mm)
            Region(id="r6", kind="math", x=20, y=120, expression="broken := 10 m + 5 m", operator="define_eval", alias="broken"),  # error_fixed
            Region(id="r7", kind="math", x=20, y=140, expression="ok_then_err := 10 m + 1 s", operator="define_eval", alias="ok_then_err"),  # error_introduced
            Region(id="r8", kind="math", x=20, y=160, expression="const_c := 42", operator="define_eval", alias="const_c"),  # unchanged
            Region(id="r9", kind="math", x=20, y=180, expression="extra := 99", operator="define_eval", alias="extra"),  # added
        ],
    )

    rep = diff_worksheets(ws_old, ws_new)
    by_label = {it.label: it for it in rep.items}

    assert by_label["F"].status == "formula_changed"
    assert math.isclose(by_label["F"].delta_abs or 0.0, 5.0, rel_tol=1e-6)
    assert math.isclose(by_label["F"].delta_pct or 0.0, 50.0, rel_tol=1e-4)

    assert by_label["sigma"].status == "value_changed"
    assert math.isclose(by_label["sigma"].delta_abs or 0.0, 50.0, rel_tol=1e-6)
    assert math.isclose(by_label["sigma"].delta_pct or 0.0, 50.0, rel_tol=1e-4)

    assert by_label["L"].status == "unit_changed"
    assert math.isclose(by_label["L"].delta_abs or 0.0, 500.0, rel_tol=1e-6)  # 2500 mm - 2000 mm

    assert by_label["k_old"].status == "removed"
    assert by_label["extra"].status == "added"
    assert by_label["broken"].status == "error_fixed"
    assert by_label["ok_then_err"].status == "error_introduced"
    assert by_label["const_c"].status == "unchanged"

    # Markdown, HTML (monochrome, no CDN), and text renderers
    md = diff_to_markdown(rep)
    assert "| `sigma` | `value_changed`" in md
    html_out = diff_to_html(rep)
    assert html_out.startswith("<!DOCTYPE html>")
    assert "http://" not in html_out and "https://" not in html_out
    assert "border: 1px solid #000000" in html_out
    assert "OpenMath Diff:" in format_diff_text(rep)


def test_diff_cli_rest_mcp_and_mcdx_comparison(tmp_path: pathlib.Path, capsys) -> None:
    ws1 = load_template(SHAFT_EXAMPLE)
    ws2 = copy.deepcopy(ws1)
    for r in ws2.regions:
        if r.alias == "P":
            r.expression = "P := 27 кВт"

    f1 = tmp_path / "rev1.mcdx"
    f2 = tmp_path / "rev2.omath.json"
    write_mcdx(ws1, f1)
    f2.write_text(ws2.to_json(indent=2), encoding="utf-8")

    html_file = tmp_path / "diff.html"
    md_file = tmp_path / "diff.md"

    # CLI openmath diff (.mcdx vs .omath.json)
    assert cli_main(["diff", str(f1), str(f2), "--json", "--html", str(html_file), "--md", str(md_file)]) == 0
    cli_data = json.loads(capsys.readouterr().out)
    assert cli_data["changed_count"] >= 3
    assert html_file.is_file() and "<!DOCTYPE html>" in html_file.read_text(encoding="utf-8")
    assert md_file.is_file() and "d_calc" in md_file.read_text(encoding="utf-8")

    # REST POST /api/diff
    client = TestClient(create_app())
    r_json = client.post("/api/diff", json={"old_worksheet": ws1.model_dump(), "new_worksheet": ws2.model_dump()})
    assert r_json.status_code == 200
    assert r_json.json()["changed_count"] >= 3

    r_html = client.post(
        "/api/diff",
        json={"old_worksheet": ws1.model_dump(), "new_worksheet": ws2.model_dump(), "format": "html"},
    )
    assert r_html.status_code == 200
    assert "<!DOCTYPE html>" in r_html.text

    # MCP diff_worksheets tool
    mcp_resp = handle_jsonrpc_message(
        {
            "jsonrpc": "2.0",
            "id": 77,
            "method": "tools/call",
            "params": {
                "name": "diff_worksheets",
                "arguments": {"old_path": str(f1), "new_path": str(f2), "format": "markdown"},
            },
        }
    )
    assert mcp_resp is not None and not mcp_resp["result"]["isError"]
    sc = mcp_resp["result"]["structuredContent"]
    assert sc["ok"] is True
    assert sc["report"]["changed_count"] >= 3
    assert "markdown" in sc


# ---------------------------------------------------------------------------
# 2. Cryptographic SHA-256 Sign-Off & Tamper Detection Tests
# ---------------------------------------------------------------------------


def test_sign_and_verify_worksheet_detects_formula_input_and_result_tampering(
    tmp_path: pathlib.Path,
    capsys,
) -> None:
    sheet_path = tmp_path / "shaft_signed.omath.json"
    sheet_path.write_text(SHAFT_EXAMPLE.read_text(encoding="utf-8"), encoding="utf-8")

    # 1. Sign via CLI (sidecar + embedded)
    rc = cli_main(
        [
            "sign",
            str(sheet_path),
            "--author",
            "И. И. Иванов",
            "--role",
            "Нормоконтролер",
            "--comment",
            "Согласовано в производство",
            "--embed",
        ]
    )
    assert rc == 0
    signed_payload = json.loads(capsys.readouterr().out)
    sig_path = pathlib.Path(signed_payload["sidecar_path"])
    assert sig_path.is_file()
    assert len(signed_payload["stamp"]["combined_sha256"]) == 64

    # 2. Verify clean signed sheet (both normal and --strict)
    assert cli_main(["verify", str(sheet_path), "--strict", "--json"]) == 0
    ver_ok = json.loads(capsys.readouterr().out)
    assert ver_ok["ok"] is True
    assert ver_ok["formulas_match"] is True
    assert ver_ok["inputs_match"] is True
    assert ver_ok["results_match"] is True
    assert ver_ok["recalculation_match"] is True

    # 3. Tamper with cached numeric result directly in JSON (without changing formulas!)
    raw = json.loads(sheet_path.read_text(encoding="utf-8"))
    for reg in raw["regions"]:
        if reg.get("alias") == "tau_fact" and reg.get("result"):
            reg["result"]["value"] = 5.0  # falsified low stress!
    tampered_res_file = tmp_path / "tampered_result.omath.json"
    tampered_res_file.write_text(json.dumps(raw, ensure_ascii=False, indent=2), encoding="utf-8")

    rep_res = verify_worksheet(tampered_res_file, sig_path=sig_path)
    assert rep_res.ok is False
    assert rep_res.formulas_match is True
    assert rep_res.results_match is False
    assert any("RESULTS_MODIFIED" in i for i in rep_res.issues)

    # 4. Tamper with an input value (P := 18 кВт -> 25 кВт)
    ws_tampered_in = Worksheet.from_json(sheet_path.read_text(encoding="utf-8"))
    for reg in ws_tampered_in.regions:
        if reg.alias == "P":
            reg.expression = "P := 25 кВт"
    tampered_in_file = tmp_path / "tampered_input.omath.json"
    tampered_in_file.write_text(ws_tampered_in.to_json(indent=2), encoding="utf-8")

    rep_in = verify_worksheet(tampered_in_file, sig_path=sig_path)
    assert rep_in.ok is False
    assert rep_in.formulas_match is False
    assert rep_in.inputs_match is False
    assert rep_in.recalculation_match is False
    assert cli_main(["verify", str(tampered_in_file), "--sig", str(sig_path)]) == 1
    capsys.readouterr()

    # 5. Embedded-only verification (delete sidecar -> still verifies via metadata.signoff)
    sig_path.unlink()
    rep_emb = verify_worksheet(sheet_path)
    assert rep_emb.ok is True
    assert rep_emb.stamp_source == "metadata.signoff"
