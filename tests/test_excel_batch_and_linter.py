"""Tests for Excel (.xlsx/.csv) batch I/O, summary.xlsx styling, engineering linter, and Docker on-premise files."""

from __future__ import annotations

import json
import pathlib
import zipfile

import yaml
from lxml import etree

from openmath.batch import batch_variants
from openmath.cli import main as cli_main
from openmath.engine.excel_io import read_xlsx_rows, write_excel_matrix
from openmath.excel_io import load_variants_file, write_summary_xlsx
from openmath.linter import (
    format_lint_report_text,
    levenshtein_distance,
    lint_worksheet,
    suggest_closest_name,
)
from openmath.models import EvalResult, PageSettings, Region, Worksheet

REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent
SHAFT_EXAMPLE = REPO_ROOT / "examples" / "shaft_machine_design.omath.json"
IO_MCDX = REPO_ROOT / "tests" / "fixtures" / "io.mcdx"


# ---------------------------------------------------------------------------
# 1. Excel (.xlsx / .csv) Batch Input & Business-Styled summary.xlsx Output
# ---------------------------------------------------------------------------


def test_batch_variants_from_xlsx_and_csv_generates_business_summary_xlsx(tmp_path: pathlib.Path) -> None:
    xlsx_in = tmp_path / "shaft_variants.xlsx"
    write_excel_matrix(
        xlsx_in,
        [
            ["Вариант", "P [kW]", "n [rpm]"],
            ["Вал 12 кВт", 12, 750],
            ["Вал 24 кВт", 24, 1000],
            ["Вал 36 кВт", 36, 750],
        ],
        sheet="Variants",
    )

    loaded = load_variants_file(xlsx_in, sheet="Variants")
    assert len(loaded) == 3
    assert loaded[0]["name"] == "Вал 12 кВт"
    assert loaded[0]["inputs"]["P"] == {"value": 12.0, "units": "kW"}
    assert loaded[1]["inputs"]["n"] == {"value": 1000.0, "units": "rpm"}

    out_dir = tmp_path / "batch_xlsx_out"
    summary = batch_variants(
        template=SHAFT_EXAMPLE,
        variants=xlsx_in,
        out_dir=out_dir,
        outputs=["d_calc", "d_std", "tau_fact"],
        formats=("omath",),
        variants_sheet="Variants",
    )
    assert len(summary) == 3
    summary_xlsx = out_dir / "summary.xlsx"
    assert summary_xlsx.is_file()
    assert (out_dir / "summary.csv").is_file()
    assert (out_dir / "summary.json").is_file()

    # Read back summary.xlsx and inspect structure + strict business styling
    rows = read_xlsx_rows(summary_xlsx)
    assert len(rows) == 4  # header + 3 variants
    assert rows[0][0] == "Вариант"
    assert any("d_std" in str(h) and "mm" in str(h) for h in rows[0])

    with zipfile.ZipFile(summary_xlsx, "r") as zf:
        styles_xml = zf.read("xl/styles.xml").decode("utf-8")
        sheet_xml = zf.read("xl/worksheets/sheet1.xml").decode("utf-8")
        # Classic business style: black font, bold header, thin black borders, no colored fill on cells
        assert 'rgb="FF000000"' in styles_xml
        assert 'style="thin"' in styles_xml
        assert 'patternType="solid"' not in styles_xml
        assert "<b/>" in styles_xml
        # Auto column widths & frozen top row
        assert 'customWidth="1"' in sheet_xml
        assert 'state="frozen"' in sheet_xml

    # CSV input test (Russian semicolon delimiter + decimal comma)
    csv_in = tmp_path / "variants.csv"
    csv_in.write_text(
        "variant;P [кВт];n [об/мин]\n"
        "Режим А;15,5;750\n"
        "Режим Б;22;1000\n",
        encoding="utf-8-sig",
    )
    csv_vars = load_variants_file(csv_in)
    assert len(csv_vars) == 2
    assert csv_vars[0]["inputs"]["P"] == {"value": 15.5, "units": "кВт"}


def test_cli_batch_positional_template_with_xlsx_variants(
    tmp_path: pathlib.Path,
    capsys,
) -> None:
    xlsx_in = tmp_path / "variants.xlsx"
    write_excel_matrix(
        xlsx_in,
        [
            ["name", "P [kW]"],
            ["V1", 10],
            ["V2", 25],
        ],
    )
    out_dir = tmp_path / "cli_out"
    rc = cli_main(
        [
            "batch",
            str(SHAFT_EXAMPLE),
            "--variants",
            str(xlsx_in),
            "--outputs",
            "d_std",
            "--formats",
            "omath",
            "--out-dir",
            str(out_dir),
        ]
    )
    assert rc == 0
    assert "Generated 2 variants" in capsys.readouterr().out
    assert (out_dir / "summary.xlsx").is_file()


# ---------------------------------------------------------------------------
# 2. Engineering Worksheet Linter Tests (`openmath/linter.py` + `openmath lint`)
# ---------------------------------------------------------------------------


def test_levenshtein_and_suggestion() -> None:
    assert levenshtein_distance("tau_adm", "tau_adm") == 0
    assert levenshtein_distance("tau_admm", "tau_adm") == 1
    assert suggest_closest_name("tau_admm", {"P", "n", "tau_adm", "omega"}) == "tau_adm"
    assert suggest_closest_name("completely_unrelated_xyz", {"P", "n"}) is None


def test_linter_passes_on_clean_shaft_example_and_mcdx_fixture() -> None:
    rep = lint_worksheet(SHAFT_EXAMPLE)
    assert rep.ok is True
    assert rep.error_count == 0
    assert "OpenMath Lint [PASS]" in format_lint_report_text(rep)

    rep_mcdx = lint_worksheet(IO_MCDX)
    assert rep_mcdx.ok is True
    assert rep_mcdx.error_count == 0


def test_linter_detects_units_undefined_unused_duplicate_and_gost_overlap() -> None:
    ws = Worksheet(
        title="Faulty Engineering Sheet",
        page_settings=PageSettings(gost_frame=True),
        regions=[
            Region(id="r1", kind="math", page=1, x=25, y=20, width=80, expression="tau_adm := 25 MPa", operator="define", alias="tau_adm", alias_role="input"),
            Region(id="r2", kind="math", page=1, x=25, y=35, width=80, expression="unused_val := 42", operator="define"),
            Region(id="r3", kind="math", page=1, x=25, y=50, width=80, expression="bad_sum := 10 m + 5 kg", operator="define_eval"),
            Region(id="r4", kind="math", page=1, x=25, y=65, width=80, expression="ratio := tau_admm / 2", operator="define_eval"),
            Region(id="r5", kind="math", page=1, x=25, y=80, width=80, expression="dup := 10", operator="define_eval", alias="tau_adm"),
            Region(id="r6", kind="math", page=1, x=150, y=95, width=90, expression="wide := 1", operator="define_eval"),
            Region(id="r7", kind="math", page=1, x=25, y=262, width=100, expression="stamp_hit := 2", operator="define_eval"),
            Region(id="r8", kind="math", page=1, x=25, y=110, width=80, expression="nan_val := float('nan')", operator="define_eval"),
        ],
    )

    rep = lint_worksheet(ws)
    codes = {i.code for i in rep.issues}
    assert rep.ok is False
    assert "E002_UNIT_ERROR" in codes
    assert "E004_UNDEFINED_VAR" in codes
    assert "W001_UNUSED_DEF" in codes
    assert "W002_DUPLICATE_ALIAS" in codes
    assert "W003_OUT_OF_BOUNDS" in codes
    assert "W004_GOST_STAMP_OVERLAP" in codes

    undef_issues = [i for i in rep.issues if i.code == "E004_UNDEFINED_VAR"]
    assert any("tau_adm" in i.suggestion for i in undef_issues)

    # Explicit NaN / Inf check
    nan_ws = Worksheet(
        title="NaN/Inf Check",
        regions=[
            Region(
                id="n1",
                kind="math",
                x=25,
                y=20,
                width=80,
                expression="x := 1",
                operator="define_eval",
                result=EvalResult(ok=True, value=float("nan"), display_value="nan"),
            ),
            Region(
                id="n2",
                kind="math",
                x=25,
                y=40,
                width=80,
                expression="y := 1",
                operator="define_eval",
                result=EvalResult(ok=True, value=float("inf"), display_value="inf"),
            ),
        ],
    )
    nan_rep = lint_worksheet(nan_ws, auto_evaluate=False)
    assert nan_rep.ok is False
    assert sum(1 for i in nan_rep.issues if i.code == "E003_NAN_INF") == 2


def test_cli_lint_json_and_strict_mode(tmp_path: pathlib.Path, capsys) -> None:
    # Clean sheet passes
    rc_ok = cli_main(["lint", str(SHAFT_EXAMPLE), "--json"])
    assert rc_ok == 0
    data_ok = json.loads(capsys.readouterr().out)
    assert data_ok["ok"] is True
    assert data_ok["error_count"] == 0

    # Sheet with only a warning passes normal mode, fails --strict
    warn_ws = Worksheet(
        title="Warning Only",
        regions=[
            Region(id="w1", kind="math", page=1, x=25, y=20, width=80, expression="unused_x := 5", operator="define"),
            Region(id="w2", kind="math", page=1, x=25, y=40, width=80, expression="ok_y := 10", operator="define_eval"),
        ],
    )
    warn_file = tmp_path / "warn.omath.json"
    warn_file.write_text(warn_ws.to_json(indent=2), encoding="utf-8")

    assert cli_main(["lint", str(warn_file)]) == 0
    assert "W001_UNUSED_DEF" in capsys.readouterr().out

    assert cli_main(["lint", str(warn_file), "--strict"]) == 1
    assert "FAIL" in capsys.readouterr().out


# ---------------------------------------------------------------------------
# 3. On-Premise Docker Stack Validation
# ---------------------------------------------------------------------------


def test_dockerfile_compose_and_dockerignore_validity() -> None:
    dockerfile = REPO_ROOT / "Dockerfile"
    compose_file = REPO_ROOT / "docker-compose.yml"
    dockerignore = REPO_ROOT / ".dockerignore"

    assert dockerfile.is_file()
    assert compose_file.is_file()
    assert dockerignore.is_file()

    df_txt = dockerfile.read_text(encoding="utf-8")
    assert "FROM node:22-alpine AS frontend-builder" in df_txt
    assert "FROM python:3.12-slim AS runtime" in df_txt
    assert "USER openmath" in df_txt
    assert "HEALTHCHECK" in df_txt
    assert "/api/health" in df_txt

    compose_data = yaml.safe_load(compose_file.read_text(encoding="utf-8"))
    assert "services" in compose_data and "openmath" in compose_data["services"]
    svc = compose_data["services"]["openmath"]
    assert "healthcheck" in svc
    assert "no-new-privileges:true" in (svc.get("security_opt") or [])

    di_lines = {ln.strip() for ln in dockerignore.read_text(encoding="utf-8").splitlines() if ln.strip()}
    assert ".git" in di_lines
    assert ".venv" in di_lines
    assert ".cache" in di_lines
    assert "web/node_modules" in di_lines
