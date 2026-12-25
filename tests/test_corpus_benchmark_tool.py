"""Unit tests for the reusable MCDX corpus benchmark tool (`tools/corpus_benchmark.py`)."""

from __future__ import annotations

import json
import pathlib
import sys
import zipfile

_REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from tools.corpus_benchmark import (
    CATEGORIES,
    classify_failure,
    evaluate_corpus_dir,
    evaluate_single_mcdx,
    first_numeric,
    format_console_summary,
    main,
    values_match,
)

FIXTURES = pathlib.Path(__file__).resolve().parent / "fixtures"


def _make_minimal_mcdx(path: pathlib.Path, worksheet_xml: str, result_xml: str) -> pathlib.Path:
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("mathcad/worksheet.xml", worksheet_xml.encode("utf-8"))
        zf.writestr("mathcad/result.xml", result_xml.encode("utf-8"))
    return path


def test_first_numeric_and_values_match():
    assert first_numeric(42) == 42.0
    assert first_numeric(True) == 1.0
    assert first_numeric({"real": 3.5, "imag": 1.0}) == 3.5
    assert first_numeric([[1.25, 2.0]]) == 1.25
    assert first_numeric("text") is None

    assert values_match(10.005, 10.0, rel_tol=1e-2, abs_tol=1e-3)
    assert values_match(float("inf"), 1e307)
    assert not values_match(float("nan"), 1.0)
    assert not values_match(None, 1.0)
    assert not values_match(20.0, 10.0)


def test_classify_failure_covers_key_categories():
    base = dict(
        operator="eval",
        got=None,
        expected=10.0,
        cached_unit="",
        result_unit="",
        defined_vars=set(),
        failed_vars=set(),
        has_solve_block=False,
        has_program_block=False,
        sheet_uses_prng=False,
    )

    cat, _ = classify_failure(expression="", error="empty", **base)
    assert cat == "reader_xml_tags"

    cat, _ = classify_failure(expression="1 + * 2", error="SyntaxError: invalid syntax", **base)
    assert cat == "reader_xml_tags"

    cat, _ = classify_failure(expression="x -> simplify", operator="symbolic", error="sym error", **{k: v for k, v in base.items() if k != "operator"})
    assert cat == "symbolic"

    cat, _ = classify_failure(expression="rnorm(5, 0, 1)", error=None, **{**base, "got": 0.42})
    assert cat == "prng_or_define_cache"

    cat, _ = classify_failure(expression="1*m + 2*s", error="DimensionalityError: Cannot convert", **base)
    assert cat == "pint_units"

    cat, _ = classify_failure(expression="Find(x, y)", error="solver failed", **base)
    assert cat == "solve_block"

    cat, detail = classify_failure(expression="unknownFn(5)", error="name 'unknownFn' is not defined", **base)
    assert cat == "builtins" and detail == "missing_fn:unknownFn"

    cat, _ = classify_failure(
        expression="a + 1",
        error="name 'a' is not defined",
        **{**base, "defined_vars": {"a"}, "failed_vars": {"a"}},
    )
    assert cat == "cascading_dependency"

    cat, _ = classify_failure(expression="M[5, 2]", error="IndexError: index 5 is out of bounds", **base)
    assert cat == "matrices_vectors"

    cat, _ = classify_failure(
        expression="val",
        error=None,
        **{**base, "got": 1000.0, "expected": 1.0, "cached_unit": "m", "result_unit": "mm"},
    )
    assert cat == "pint_units"

    cat, _ = classify_failure(expression="x + 1", error=None, **{**base, "got": 7.0, "expected": 9.0})
    assert cat == "numeric_mismatch_other"

    assert len(CATEGORIES) == 10


def test_evaluate_single_mcdx_and_corrupt_archive(tmp_path: pathlib.Path):
    ok_res = evaluate_single_mcdx(FIXTURES / "Constants.mcdx")
    assert ok_res["status"] == "ok"
    assert ok_res["total"] > 0
    assert ok_res["matched"] == ok_res["total"]
    assert ok_res["match_rate_pct"] == 100.0
    assert ok_res["read_ms"] >= 0.0
    assert ok_res["eval_ms"] >= 0.0

    bad = tmp_path / "broken.mcdx"
    bad.write_bytes(b"not-a-zip")
    bad_res = evaluate_single_mcdx(bad)
    assert bad_res["status"] == "read_error"
    assert bad_res["category_counts"].get("reader_xml_tags") == 1


def test_evaluate_corpus_dir_and_cli_json_output(tmp_path: pathlib.Path):
    ws_xml = """<?xml version="1.0" encoding="utf-8"?>
    <worksheet xmlns="http://schemas.mathsoft.com/worksheet50"
               xmlns:ml="http://schemas.mathsoft.com/math50">
      <regions>
        <region region-id="0" left="10" top="10" width="200">
          <math>
            <ml:define><ml:id>a</ml:id><ml:real>6</ml:real></ml:define>
          </math>
        </region>
        <region region-id="1" left="10" top="40" width="200">
          <math resultRef="1">
            <ml:eval><ml:apply><ml:mult/><ml:id>a</ml:id><ml:real>7</ml:real></ml:apply></ml:eval>
          </math>
        </region>
        <region region-id="2" left="10" top="70" width="200">
          <math resultRef="2">
            <ml:eval><ml:apply><ml:id>missingCustomFn</ml:id><ml:id>a</ml:id></ml:apply></ml:eval>
          </math>
        </region>
      </regions>
    </worksheet>"""
    res_xml = """<?xml version="1.0" encoding="utf-8"?>
    <results xmlns="http://schemas.mathsoft.com/result50"
             xmlns:ml="http://schemas.mathsoft.com/math50">
      <resultData result-id="1"><ml:real>42</ml:real></resultData>
      <resultData result-id="2"><ml:real>99</ml:real></resultData>
    </results>"""

    corpus_dir = tmp_path / "mini_corpus"
    corpus_dir.mkdir()
    _make_minimal_mcdx(corpus_dir / "sample.mcdx", ws_xml, res_xml)

    out_json = tmp_path / "report.json"
    rc = main(["--dir", str(corpus_dir), "--out", str(out_json), "--top", "5"])
    assert rc == 0
    assert out_json.exists()

    report = json.loads(out_json.read_text(encoding="utf-8"))
    assert report["summary"]["total_files"] == 1
    assert "timing" in report["summary"]
    assert report["summary"]["timing"]["total_read_ms"] >= 0.0
    assert report["summary"]["timing"]["total_eval_ms"] >= 0.0
    assert report["summary"]["matched"] == 1
    assert report["summary"]["total_numeric_cached"] == 2
    assert report["summary"]["errored"] == 1
    assert report["top_missing_functions"].get("missingCustomFn") == 1
    summary_text = format_console_summary(report, top_n=5)
    assert "MCDX Corpus Benchmark" in summary_text
    assert "builtins" in summary_text
    assert "Self-contained:" in summary_text


def test_self_contained_excludes_external_dll_csv_and_include(tmp_path: pathlib.Path):
    corpus_dir = tmp_path / "ext_corpus"
    corpus_dir.mkdir()

    # 1) Pure self-contained worksheet (1/1 = 100%)
    ws_pure = """<?xml version="1.0" encoding="utf-8"?>
    <worksheet xmlns="http://schemas.mathsoft.com/worksheet50"
               xmlns:ml="http://schemas.mathsoft.com/math50">
      <regions>
        <region region-id="0" left="10" top="10" width="200">
          <math resultRef="1">
            <ml:eval><ml:apply><ml:plus/><ml:real>20</ml:real><ml:real>22</ml:real></ml:apply></ml:eval>
          </math>
        </region>
      </regions>
    </worksheet>"""
    res_pure = """<?xml version="1.0" encoding="utf-8"?>
    <results xmlns="http://schemas.mathsoft.com/result50"
             xmlns:ml="http://schemas.mathsoft.com/math50">
      <resultData result-id="1"><ml:real>42</ml:real></resultData>
    </results>"""
    _make_minimal_mcdx(corpus_dir / "pure.mcdx", ws_pure, res_pure)

    # 2) External DLL worksheet (REFPROP rp_REFPROP)
    ws_dll = """<?xml version="1.0" encoding="utf-8"?>
    <worksheet xmlns="http://schemas.mathsoft.com/worksheet50"
               xmlns:ml="http://schemas.mathsoft.com/math50">
      <regions>
        <region region-id="0" left="10" top="10" width="200">
          <math resultRef="1">
            <ml:eval><ml:apply><ml:id>rp_REFPROP</ml:id><ml:real>300</ml:real></ml:apply></ml:eval>
          </math>
        </region>
      </regions>
    </worksheet>"""
    _make_minimal_mcdx(corpus_dir / "ext_dll.mcdx", ws_dll, res_pure)

    # 3) External <reference href="..."/> worksheet (Mathcad Prime Include Worksheet)
    ws_inc = """<?xml version="1.0" encoding="utf-8"?>
    <worksheet xmlns="http://schemas.mathsoft.com/worksheet50"
               xmlns:ml="http://schemas.mathsoft.com/math50">
      <regions>
        <region region-id="0" left="10" top="10" width="200">
          <reference item-idref="R1" href="shared_library.mcdx"/>
        </region>
        <region region-id="1" left="10" top="40" width="200">
          <math resultRef="1">
            <ml:eval><ml:id>ext_const</ml:id></ml:eval>
          </math>
        </region>
      </regions>
    </worksheet>"""
    _make_minimal_mcdx(corpus_dir / "ext_inc.mcdx", ws_inc, res_pure)

    # 4) Missing local READCSV worksheet
    ws_csv = """<?xml version="1.0" encoding="utf-8"?>
    <worksheet xmlns="http://schemas.mathsoft.com/worksheet50"
               xmlns:ml="http://schemas.mathsoft.com/math50">
      <regions>
        <region region-id="0" left="10" top="10" width="200">
          <math resultRef="1">
            <ml:eval><ml:apply><ml:id>READCSV</ml:id><ml:str>nonexistent_data.csv</ml:str></ml:apply></ml:eval>
          </math>
        </region>
      </regions>
    </worksheet>"""
    _make_minimal_mcdx(corpus_dir / "ext_csv.mcdx", ws_csv, res_pure)

    report = evaluate_corpus_dir(corpus_dir)
    s = report["summary"]
    sc = s["self_contained"]

    assert s["total_files"] == 4
    assert s["matched"] == 1
    assert s["total_numeric_cached"] == 4

    assert sc["total_files"] == 1
    assert sc["excluded_external_files"] == 3
    assert sc["exact_100pct_files"] == 1
    assert sc["matched"] == 1
    assert sc["total_numeric_cached"] == 1
    assert sc["match_rate_pct"] == 100.0
    assert sc["excluded_reasons"]["external_dll_addin"] == 1
    assert sc["excluded_reasons"]["external_include"] == 1
    assert sc["excluded_reasons"]["external_file_io"] == 1

    txt = format_console_summary(report, top_n=5)
    assert "Self-contained:" in txt
    assert "excluded_ext=3" in txt
