"""Wave W40 pre-v2.0.0 stabilization gate:
1. Full quality gate across all 40 official shipped examples (0 eval errors, 0 strict lint errors,
   0 failed design checks, high audit rating, 0 NaN/Inf in evaluated outputs, clean .mcdx round-trip).
2. Engine & importer robustness against edge cases and malformed inputs without raw crashes or hangs.
"""

from __future__ import annotations

import math
import pathlib
import time
import zipfile
from typing import Any

import pytest

from openmath.audit_sheet import audit_worksheet
from openmath.checks import extract_design_checks
from openmath.engine.evaluator import evaluate_worksheet
from openmath.engine.excel_io import read_xlsx_rows
from openmath.importers.csv_reader import read_csv
from openmath.importers.matlab_reader import read_matlab
from openmath.importers.smath_reader import read_smath
from openmath.linter import lint_worksheet
from openmath.mcdx.reader import read_mcdx
from openmath.mcdx.validator import validate_mcdx_archive
from openmath.mcdx.writer import write_mcdx
from openmath.models import Region, Worksheet


ROOT = pathlib.Path(__file__).resolve().parent.parent
EXAMPLES_DIR = ROOT / "examples"
ALL_OFFICIAL_EXAMPLES = sorted(EXAMPLES_DIR.glob("*.omath.json"))


def _has_non_finite(val: Any) -> bool:
    if isinstance(val, bool) or val is None:
        return False
    if isinstance(val, (int, float)):
        return not math.isfinite(float(val))
    if isinstance(val, list):
        return any(_has_non_finite(el) for el in val)
    return False


def test_official_examples_count_at_least_40() -> None:
    """Release v2.0.0 ships at least 40 official engineering examples."""
    assert len(ALL_OFFICIAL_EXAMPLES) >= 40, f"Expected >= 40 examples, found {len(ALL_OFFICIAL_EXAMPLES)}"


@pytest.mark.parametrize("example_path", ALL_OFFICIAL_EXAMPLES, ids=lambda p: p.name)
def test_all_40_official_examples_quality_gate(example_path: pathlib.Path) -> None:
    """Every shipped example must evaluate cleanly, pass strict lint/checks, score >= 80 audit, and have no NaN/Inf."""
    ws = Worksheet.model_validate_json(example_path.read_text(encoding="utf-8"))
    ev = evaluate_worksheet(ws)

    for reg in ev.regions:
        if reg.kind in ("math", "plot", "solve", "program"):
            assert reg.result is not None and reg.result.ok is True, (
                f"{example_path.name} region '{reg.id}' failed: {reg.result}"
            )
            assert not _has_non_finite(reg.result.value), (
                f"{example_path.name} region '{reg.id}' produced NaN/Inf: {reg.result.value}"
            )
            if reg.kind == "plot":
                assert (reg.result.plot_svg or "").startswith("<svg"), (
                    f"{example_path.name} plot '{reg.id}' missing valid SVG"
                )

    lint_rep = lint_worksheet(example_path, strict=True)
    assert lint_rep.error_count == 0, f"{example_path.name} lint errors: {lint_rep.issues}"

    chk_rep = extract_design_checks(ev)
    assert chk_rep.failed == 0, f"{example_path.name} failed design checks: {chk_rep}"

    audit_rep = audit_worksheet(example_path)
    assert audit_rep.score >= 80, (
        f"{example_path.name} audit score {audit_rep.score} ({audit_rep.grade}) < 80: {audit_rep.findings}"
    )


def test_recent_examples_mcdx_roundtrip_xsd_gate(tmp_path: pathlib.Path) -> None:
    """Verify clean .mcdx OPC/XSD round-trip on the W37-W39 flagship examples."""
    for name in (
        "hertz_contact_and_heat_quench_pde.omath.json",
        "winkler_foundation_beam_fem.omath.json",
        "fem_plate_hole_stress_concentration.omath.json",
    ):
        ex_path = EXAMPLES_DIR / name
        ws = evaluate_worksheet(Worksheet.model_validate_json(ex_path.read_text(encoding="utf-8")))
        out_mcdx = tmp_path / f"{ex_path.stem}.mcdx"
        write_mcdx(ws, out_mcdx)
        val = validate_mcdx_archive(out_mcdx)
        assert val["valid"], f"XSD validation failed for {name}: {val['errors']}"
        ws_re = evaluate_worksheet(read_mcdx(out_mcdx))
        assert all(r.result and r.result.ok for r in ws_re.regions if r.kind in ("math", "plot"))


def test_engine_edge_cases_no_raw_crash_or_hang() -> None:
    """Division by zero, singular matrices, unit mismatches, infinite while, deep recursion, and NaN/Inf plots."""
    # 1. Division by zero, singular matrices, Pint dimensionality mismatch
    ws_math = Worksheet(
        title="Edge cases",
        regions=[
            Region(id="div0", kind="math", page=1, x=10, y=10, expression="1 / 0", operator="eval"),
            Region(id="sinv", kind="math", page=1, x=10, y=25, expression="inv(matrix([[1, 2], [2, 4]]))", operator="eval"),
            Region(id="slsv", kind="math", page=1, x=10, y=40, expression="lsolve(matrix([[1, 2], [2, 4]]), matrix([[1], [3]]))", operator="eval"),
            Region(id="umix", kind="math", page=1, x=10, y=55, expression="5 m + 3 kg", operator="eval"),
        ],
    )
    ev = evaluate_worksheet(ws_math)
    for r in ev.regions:
        assert r.result is not None and r.result.ok is False
        assert r.result.error and "Traceback" not in r.result.error

    # 2. Infinite while loop guard must terminate swiftly
    t0 = time.monotonic()
    ev_loop = evaluate_worksheet(
        Worksheet(
            title="Infinite while guard",
            regions=[
                Region(
                    id="w1",
                    kind="program",
                    page=1,
                    x=10,
                    y=10,
                    program_target="x",
                    program_code="k ← 0\nwhile 1 == 1\n    k ← k + 1\nk",
                    program_lang="mathcad",
                )
            ],
        )
    )
    assert (time.monotonic() - t0) < 10.0
    assert ev_loop.regions[0].result is not None and ev_loop.regions[0].result.ok is False
    assert "limit" in ev_loop.regions[0].result.error.lower() or "budget" in ev_loop.regions[0].result.error.lower()

    # 3. Unbounded recursion guard must fail cleanly without crashing the interpreter
    t1 = time.monotonic()
    ev_rec = evaluate_worksheet(
        Worksheet(
            title="Deep recursion guard",
            regions=[
                Region(id="fdef", kind="program", page=1, x=10, y=10, program_target="f(n)", program_code="f(n - 1) + 1", program_lang="mathcad"),
                Region(id="fcall", kind="math", page=1, x=10, y=30, expression="f(10)", operator="eval"),
            ],
        )
    )
    assert (time.monotonic() - t1) < 5.0
    assert ev_rec.regions[1].result is not None and ev_rec.regions[1].result.ok is False
    assert "recursion" in ev_rec.regions[1].result.error.lower()

    # 4. 2D & 3D plots with singularities / NaN / Inf still render valid SVG
    ev_plots = evaluate_worksheet(
        Worksheet(
            title="Singular plots",
            regions=[
                Region(
                    id="p2d",
                    kind="plot",
                    page=1,
                    x=10,
                    y=10,
                    width=120,
                    height=80,
                    plot_type="xy",
                    plot_exprs=["1 / x", "sqrt(x - 5)"],
                    plot_var="x",
                    x_min="-2",
                    x_max="2",
                    samples=40,
                ),
                Region(
                    id="p3d",
                    kind="plot",
                    page=1,
                    x=10,
                    y=100,
                    width=120,
                    height=80,
                    plot_type="surface3d",
                    plot_exprs=["1 / (x^2 + y^2)"],
                    plot_var="x",
                    plot_var_y="y",
                    x_min="-1",
                    x_max="1",
                    y_min="-1",
                    y_max="1",
                    samples=12,
                ),
            ],
        )
    )
    for r in ev_plots.regions:
        assert r.result is not None and r.result.ok is True
        assert (r.result.plot_svg or "").startswith("<svg")


def test_importers_reject_corrupt_bytes_cleanly(tmp_path: pathlib.Path) -> None:
    """Corrupt, empty, or truncated ZIP/XML payloads raise clean ValueError (or safe empty Worksheet for .m)."""
    garbage = b"\x00\xff\xfe\x89CORRUPT_BINARY_PAYLOAD\x01\x02"

    # Corrupt & empty .mcdx
    for fname, data in [("garbage.mcdx", garbage), ("empty.mcdx", b"")]:
        p = tmp_path / fname
        p.write_bytes(data)
        with pytest.raises(ValueError, match="Invalid .mcdx archive"):
            read_mcdx(p)

    # Valid ZIP missing mathcad/worksheet.xml, and ZIP with broken XML
    empty_zip = tmp_path / "missing_ws.mcdx"
    with zipfile.ZipFile(empty_zip, "w") as zf:
        zf.writestr("readme.txt", "not a worksheet")
    with pytest.raises(ValueError, match="Incomplete .mcdx archive"):
        read_mcdx(empty_zip)

    broken_xml_mcdx = tmp_path / "broken_xml.mcdx"
    with zipfile.ZipFile(broken_xml_mcdx, "w") as zf:
        zf.writestr("mathcad/worksheet.xml", "<worksheet><unclosed>")
    with pytest.raises(ValueError, match="Invalid .mcdx archive"):
        read_mcdx(broken_xml_mcdx)

    # Corrupt, empty, and incomplete .xlsx
    for fname, data in [("garbage.xlsx", garbage), ("empty.xlsx", b"")]:
        p = tmp_path / fname
        p.write_bytes(data)
        with pytest.raises(ValueError, match="Invalid .xlsx archive"):
            read_xlsx_rows(p)

    empty_xlsx = tmp_path / "missing_wb.xlsx"
    with zipfile.ZipFile(empty_xlsx, "w") as zf:
        zf.writestr("dummy.txt", "x")
    with pytest.raises(ValueError, match="Incomplete .xlsx archive"):
        read_xlsx_rows(empty_xlsx)

    # Corrupt & empty .sm and .csv
    for fname, data in [("garbage.sm", garbage), ("empty.sm", b"")]:
        p = tmp_path / fname
        p.write_bytes(data)
        with pytest.raises(ValueError):
            read_smath(p)

    for fname, data in [("garbage.csv", garbage), ("empty.csv", b"")]:
        p = tmp_path / fname
        p.write_bytes(data)
        with pytest.raises(ValueError):
            read_csv(p)

    # Corrupt & empty .m (must never hang or leak unhandled crash)
    p_m_bad = tmp_path / "garbage.m"
    p_m_bad.write_bytes(garbage)
    with pytest.raises((ValueError, UnicodeDecodeError)):
        read_matlab(p_m_bad)

    p_m_empty = tmp_path / "empty.m"
    p_m_empty.write_bytes(b"")
    ws_m = read_matlab(p_m_empty)
    assert isinstance(ws_m, Worksheet)
