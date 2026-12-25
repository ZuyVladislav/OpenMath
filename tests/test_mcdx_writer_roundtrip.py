"""Comprehensive .mcdx writer 1-to-1 round-trip, `openmath convert` CLI, and JSON Schema validation tests."""

from __future__ import annotations

import json
import math
import pathlib
import zipfile

import pytest

from openmath.batch import extract_outputs, load_template
from openmath.cli import main as cli_main
from openmath.engine.evaluator import evaluate_worksheet
from openmath.mcdx.reader import read_mcdx
from openmath.mcdx.validator import validate_mcdx_archive
from openmath.mcdx.writer import write_mcdx
from openmath.models import PageSettings, Region, Worksheet

REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent
EXAMPLES_DIR = REPO_ROOT / "examples"
SCHEMA_PATH = REPO_ROOT / "schemas" / "omath.schema.json"
ALL_EXAMPLES = sorted(EXAMPLES_DIR.glob("*.omath.json"))


# ---------------------------------------------------------------------------
# 1. All 7 Official Examples: .omath.json -> .mcdx -> XSD -> read_mcdx -> eval
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("example_path", ALL_EXAMPLES, ids=lambda p: p.name)
def test_all_examples_mcdx_roundtrip_and_xsd_valid(
    example_path: pathlib.Path,
    tmp_path: pathlib.Path,
) -> None:
    ws_orig = evaluate_worksheet(load_template(example_path))
    out_orig = extract_outputs(ws_orig)
    assert out_orig, f"Expected evaluated outputs in {example_path.name}"

    mcdx_path = tmp_path / f"{example_path.stem}.mcdx"
    write_mcdx(ws_orig, mcdx_path)
    assert mcdx_path.is_file()

    # 1. Must pass full OPC + Mathcad Prime XSD validation
    val = validate_mcdx_archive(mcdx_path)
    assert val["valid"], f"XSD/OPC validation failed for {example_path.name}: {val['errors']}"

    # 2. Re-import via read_mcdx and re-evaluate -> all numeric outputs match within 1e-3
    ws_re = evaluate_worksheet(read_mcdx(mcdx_path))
    out_re = extract_outputs(ws_re)

    checked = 0
    for key, info0 in out_orig.items():
        val0 = info0.get("value")
        if not info0.get("ok") or not isinstance(val0, (int, float)) or isinstance(val0, bool):
            continue
        assert key in out_re, f"Output '{key}' missing after .mcdx round-trip of {example_path.name}"
        info1 = out_re[key]
        assert info1.get("ok"), f"Output '{key}' failed after round-trip: {info1.get('error')}"
        val1 = float(info1["value"])
        assert math.isclose(float(val0), val1, rel_tol=1e-3, abs_tol=1e-6), (
            f"{example_path.name} output '{key}': {val0} ({info0.get('unit')}) != {val1} ({info1.get('unit')})"
        )
        checked += 1
    assert checked >= 1


def test_mcdx_writer_preserves_headers_footers_area_plot_solve_program_and_table(
    tmp_path: pathlib.Path,
) -> None:
    ws = Worksheet(
        title="Full Feature Round-Trip",
        author="Vladislav Zyuzin",
        description="Checks headers, footers, area, plot, solve, program, table, and unitOverride.",
        page_settings=PageSettings(
            gost_frame=True,
            header_text="OpenMath Engineering Header",
            footer_text="Confidential Technical Sheet",
            precision=4,
        ),
        regions=[
            Region(id="a1", kind="area", page=1, x=20, y=12, width=165, area_title="Input Parameters", area_collapsed=True),
            Region(id="m1", kind="math", page=1, x=20, y=28, width=80, expression="F := 20 kN", operator="define", alias="F", alias_role="input"),
            Region(id="m2", kind="math", page=1, x=110, y=28, width=80, expression="A := 250 mm^2", operator="define"),
            Region(id="m3", kind="math", page=1, x=20, y=46, width=120, expression="sigma := F / A", operator="define_eval", result_unit="MPa", alias="sigma", alias_role="output"),
            Region(
                id="p1",
                kind="program",
                page=1,
                x=20,
                y=68,
                width=165,
                program_lang="mathcad",
                program_target="grade",
                program_code="s ← sigma / MPa\nif s > 100\n    return 3\nelif s >= 50\n    return 2\nelse\n    return 1",
            ),
            Region(
                id="s1",
                kind="solve",
                page=1,
                x=20,
                y=120,
                width=165,
                solve_mode="find",
                guesses={"x_sol": "1"},
                constraints=["x_sol^2 = 9"],
                targets=["x_sol"],
            ),
            Region(
                id="pl1",
                kind="plot",
                page=1,
                x=20,
                y=170,
                width=165,
                plot_title="Quadratic Curve",
                plot_exprs=["x^2"],
                plot_var="x",
                x_min="0",
                x_max="5",
            ),
            Region(
                id="tb1",
                kind="table",
                page=2,
                x=20,
                y=20,
                width=160,
                table_name="Reference Data",
                headers=["Param", "Value"],
                rows=[["k1", "1.2"], ["k2", "1.5"]],
            ),
        ],
    )

    ws_eval = evaluate_worksheet(ws)
    mcdx_file = tmp_path / "full_features.mcdx"
    write_mcdx(ws_eval, mcdx_file)

    val = validate_mcdx_archive(mcdx_file)
    assert val["valid"], f"XSD validation failed: {val['errors']}"

    # Verify XML contains native <ws:Area>, <ws:plot>, <ws:solveblock>, and <ml:test>/<ml:then>
    with zipfile.ZipFile(mcdx_file, "r") as zf:
        ws_xml = zf.read("mathcad/worksheet.xml").decode("utf-8")
        assert ":Area " in ws_xml or "<Area " in ws_xml
        assert ":plot " in ws_xml or "<plot " in ws_xml
        assert ":solveblock" in ws_xml or "<solveblock" in ws_xml
        assert ":test>" in ws_xml and ":then>" in ws_xml
        assert "mathcad/_rels/header.xml.rels" in zf.namelist()
        assert "mathcad/_rels/footer.xml.rels" in zf.namelist()

    ws_re = evaluate_worksheet(read_mcdx(mcdx_file))
    assert ws_re.page_settings.header_text == "OpenMath Engineering Header"
    assert ws_re.page_settings.footer_text == "Confidential Technical Sheet"
    assert any(r.kind == "plot" and r.plot_title == "Quadratic Curve" for r in ws_re.regions)
    assert any(r.kind == "solve" for r in ws_re.regions)

    out_re = extract_outputs(ws_re)
    assert math.isclose(float(out_re["sigma"]["value"]), 80.0, rel_tol=1e-5)
    assert out_re["sigma"]["unit"] == "MPa"
    assert math.isclose(float(out_re["grade"]["value"]), 2.0, rel_tol=1e-5)
    assert math.isclose(float(out_re["x_sol"]["value"]), 3.0, rel_tol=1e-3)


# ---------------------------------------------------------------------------
# 2. Universal CLI `openmath convert <in> <out> [--lint]` Tests
# ---------------------------------------------------------------------------


def test_cli_convert_all_formats_and_lint_gate(tmp_path: pathlib.Path, capsys) -> None:
    flange = EXAMPLES_DIR / "gost_bolt_flange_joint.omath.json"

    out_mcdx = tmp_path / "flange.mcdx"
    out_json = tmp_path / "flange_back.omath.json"
    out_pdf = tmp_path / "flange.pdf"
    out_docx = tmp_path / "flange.docx"
    out_scad = tmp_path / "flange.scad"

    # .omath.json -> .mcdx with --lint --strict
    assert cli_main(["convert", str(flange), str(out_mcdx), "--lint", "--strict"]) == 0
    assert out_mcdx.is_file()
    assert validate_mcdx_archive(out_mcdx)["valid"] is True

    # .mcdx -> .omath.json
    assert cli_main(["convert", str(out_mcdx), str(out_json)]) == 0
    assert out_json.is_file()
    ws_back = Worksheet.from_json(out_json.read_text(encoding="utf-8"))
    assert any(r.alias == "k_safety" and r.result and r.result.ok for r in ws_back.regions)

    # .omath.json -> .pdf
    assert cli_main(["convert", str(flange), str(out_pdf)]) == 0
    assert out_pdf.read_bytes().startswith(b"%PDF-")

    # .omath.json -> .docx
    assert cli_main(["convert", str(flange), str(out_docx)]) == 0
    with zipfile.ZipFile(out_docx, "r") as zf:
        assert "word/document.xml" in zf.namelist()

    # .omath.json -> .scad
    assert cli_main(["convert", str(flange), str(out_scad), "--scad-template", "flange"]) == 0
    assert "module openmath_flange()" in out_scad.read_text(encoding="utf-8")

    # --lint blocks conversion on faulty worksheet
    bad_ws = Worksheet(
        title="Broken Sheet",
        regions=[Region(id="b1", kind="math", x=25, y=20, width=80, expression="z := 10 m + 5 kg", operator="define_eval")],
    )
    bad_in = tmp_path / "broken.omath.json"
    bad_in.write_text(bad_ws.to_json(indent=2), encoding="utf-8")
    blocked_out = tmp_path / "should_not_exist.pdf"
    assert cli_main(["convert", str(bad_in), str(blocked_out), "--lint"]) == 1
    assert not blocked_out.exists()
    capsys.readouterr()


# ---------------------------------------------------------------------------
# 3. Official JSON Schema (`schemas/omath.schema.json`) Validation Tests
# ---------------------------------------------------------------------------


def test_omath_json_schema_matches_model_and_validates_all_examples() -> None:
    assert SCHEMA_PATH.is_file(), f"Missing JSON Schema: {SCHEMA_PATH}"
    schema = json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))
    assert schema["$schema"] == "https://json-schema.org/draft/2020-12/schema"
    assert "$defs" in schema and "Region" in schema["$defs"]

    # Verify schema stays synchronized with Pydantic Worksheet model
    live_schema = Worksheet.model_json_schema()
    assert set(schema["properties"].keys()) == set(live_schema["properties"].keys())
    assert set(schema["$defs"]["Region"]["properties"].keys()) == set(
        live_schema["$defs"]["Region"]["properties"].keys()
    )

    # Validate every example .omath.json against the schema properties & enums + Pydantic
    region_props = schema["$defs"]["Region"]["properties"]
    valid_kinds = set(region_props["kind"]["enum"])
    valid_operators = set(region_props["operator"]["enum"])
    valid_plot_types = set(region_props["plot_type"]["enum"])

    assert len(ALL_EXAMPLES) >= 7
    for ex_path in ALL_EXAMPLES:
        raw = json.loads(ex_path.read_text(encoding="utf-8"))
        # Top-level keys must exist in schema
        unknown_top = set(raw.keys()) - set(schema["properties"].keys())
        assert not unknown_top, f"{ex_path.name} has unknown top-level keys: {unknown_top}"
        for reg in raw.get("regions", []):
            unknown_reg = set(reg.keys()) - set(region_props.keys())
            assert not unknown_reg, f"{ex_path.name} region '{reg.get('id')}' has unknown keys: {unknown_reg}"
            if "kind" in reg:
                assert reg["kind"] in valid_kinds
            if "operator" in reg:
                assert reg["operator"] in valid_operators
            if "plot_type" in reg:
                assert reg["plot_type"] in valid_plot_types
        # Full Pydantic structural validation
        Worksheet.model_validate(raw)
