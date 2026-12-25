"""Tests for batch_variants (25 variants generation in .omath.json, .mcdx, .pdf, .docx + summary.csv) and examples."""

from __future__ import annotations

import csv
import json
import math
import pathlib

from openmath.batch import batch_variants, load_template
from openmath.engine.evaluator import evaluate_worksheet

ROOT = pathlib.Path(__file__).resolve().parent.parent
EXAMPLES = ROOT / "examples"


def test_all_builtin_engineering_examples_evaluate_cleanly():
    for fname in (
        "beam_bending_sopromat.omath.json",
        "shaft_machine_design.omath.json",
        "enir_construction_earthwork.omath.json",
    ):
        ws = load_template(EXAMPLES / fname)
        res = evaluate_worksheet(ws)
        errors = [
            f"{r.id}: {r.result.error}"
            for r in res.regions
            if r.result and not r.result.ok
        ]
        assert not errors, f"Example {fname} had evaluation errors: {errors}"


def test_batch_25_variants_full_pipeline(tmp_path: pathlib.Path):
    variants = json.loads((EXAMPLES / "beam_25_variants.json").read_text(encoding="utf-8"))
    assert len(variants) == 25

    summary = batch_variants(
        template=EXAMPLES / "beam_bending_sopromat.omath.json",
        variants=variants,
        out_dir=tmp_path,
        outputs=["M_max", "sigma", "k_zap", "f_max"],
        formats=("omath", "mcdx", "pdf", "docx"),
    )

    assert len(summary) == 25
    assert (tmp_path / "summary.json").exists()
    assert (tmp_path / "summary.csv").exists()

    # Check deliverables count and human-readable filenames (no underscores, <= 64 UTF-8 bytes)
    for ext in (".omath.json", ".mcdx", ".pdf", ".docx"):
        files = [p for p in tmp_path.iterdir() if p.name.endswith(ext)]
        assert len(files) == 25, f"Expected 25 {ext} files, got {len(files)}"
        for f in files:
            assert "_" not in f.name
            assert len(f.name.encode("utf-8")) <= 64

    # Check physics of Variant 01: q=10 kN/m, L=3.5 m, W_x=180 cm^3
    # M_max = 10 * 12.25 / 8 = 15.3125 kN*m; sigma = 15312.5 / 180e-6 = 85.0694 MPa
    v1 = summary[0]["outputs"]
    assert math.isclose(v1["M_max"]["value"], 15.3125, rel_tol=1e-4)
    assert math.isclose(v1["sigma"]["value"], 85.0694, rel_tol=1e-3)
    assert v1["sigma"]["unit"] == "MPa"

    # Check summary.csv parses cleanly with ';' delimiter
    with (tmp_path / "summary.csv").open("r", encoding="utf-8-sig") as f:
        rows = list(csv.DictReader(f, delimiter=";"))
    assert len(rows) == 25
    assert rows[0]["variant"] == "Вариант 01"


def test_batch_directly_from_mcdx_template(tmp_path: pathlib.Path):
    """Batch recalculation directly from a real PTC Mathcad Prime .mcdx template!"""
    tpl = ROOT / "tests" / "fixtures" / "io.mcdx"
    variants = [
        {"name": "Case 1", "inputs": {"x": {"value": 2, "units": "m"}, "y": {"value": 5, "units": "m"}}},
        {"name": "Case 2", "inputs": {"x": {"value": 4, "units": "m"}, "y": {"value": 5, "units": "m"}}},
    ]
    summary = batch_variants(
        template=tpl,
        variants=variants,
        out_dir=tmp_path,
        outputs=["out", "out_0"],
        formats=("mcdx", "pdf"),
    )
    # A = 2*x*y => 20 m^2 and 40 m^2; sigma = 10 MN / A => 0.5 MPa and 0.25 MPa
    assert math.isclose(summary[0]["outputs"]["out"]["value"], 20.0, rel_tol=1e-5)
    assert math.isclose(summary[0]["outputs"]["out_0"]["value"], 0.5, rel_tol=1e-5)
    assert math.isclose(summary[1]["outputs"]["out"]["value"], 40.0, rel_tol=1e-5)
    assert math.isclose(summary[1]["outputs"]["out_0"]["value"], 0.25, rel_tol=1e-5)
