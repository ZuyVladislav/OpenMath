"""Reusable MCDX corpus benchmark and Pareto failure-classification tool.

Evaluates a directory of PTC Mathcad Prime `.mcdx` worksheets against their
embedded `mathcad/result.xml` cached numerical values, classifies every
evaluation error or numeric mismatch into actionable engineering categories,
and emits a deterministic JSON report plus a console Pareto summary.
"""

from __future__ import annotations

import argparse
import collections
import json
import math
import multiprocessing as mp
import pathlib
import re
import sys
import time
import zipfile
from typing import Any

from lxml import etree

# Allow direct execution as `python tools/corpus_benchmark.py` from repo root
_REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from openmath.engine.evaluator import evaluate_worksheet
from openmath.mcdx.reader import read_mcdx

# Stable failure classification categories for Pareto tracking across waves
CATEGORIES: tuple[str, ...] = (
    "reader_xml_tags",
    "pint_units",
    "solve_block",
    "programs",
    "builtins",
    "matrices_vectors",
    "symbolic",
    "prng_or_define_cache",
    "cascading_dependency",
    "numeric_mismatch_other",
)

_PRNG_AND_HEURISTIC_RE = re.compile(
    r"\b("
    r"rnorm|runif|rbinom|rpois|rexp|rgam|rbeta|rcauchy|rchisq|rf|rgeom|"
    r"rlogis|rlnorm|rnbinom|rt|rweib|rnd|seed|Spline2|Binterp|DWS"
    r")\b",
    re.IGNORECASE,
)

_SOLVE_RE = re.compile(
    r"\b(Find|Minimize|Maximize|Minerr|Odesolve|Pdesolve|Given)\b",
    re.IGNORECASE,
)

_MATRIX_RE = re.compile(
    r"(\[[^\]]+\]|\bmatrix\s*\(|\bmatcol\s*\(|\bmatrow\s*\(|\btranspose\s*\("
    r"|\bdet\s*\(|\bcross\s*\(|\bvectorize\s*\(|\bmrange\s*\(|\bstack\s*\("
    r"|\baugment\s*\(|\bsubmatrix\s*\(|\brows\s*\(|\bcols\s*\(|\blength\s*\()",
    re.IGNORECASE,
)

_PINT_ERROR_RE = re.compile(
    r"(DimensionalityError|UndefinedUnitError|OffsetUnitCalculusError|"
    r"Cannot convert from|is not defined in the unit registry|"
    r"dimensionality|unit mismatch|incompatible unit|pint\.)",
    re.IGNORECASE,
)

_READER_TAG_RE = re.compile(
    r"\b(localDefine|globalDefine|boundVars|unitOverride|placeholder|symEval|"
    r"derivative|integral|nthRoot|absval|crossProduct|summation|product|"
    r"program|otherwise|tryOnError|onError|inlineEval|provenance|picture|"
    r"textBox|chart|plotEquation|ml:[A-Za-z0-9_]+)\s*\("
)

_UNDEF_NAME_RE = re.compile(
    r"(?:name ['\"]([^'\"]+)['\"] is not defined|"
    r"(?:Undefined|Unknown)\s+(?:variable(?:\s+or\s+unit)?|symbol|identifier|function)[:\s]+['\"]?([A-Za-zА-Яа-яΑ-Ωα-ω_][A-Za-zА-Яа-яΑ-Ωα-ω0-9_]*)['\"]?)",
    re.IGNORECASE,
)

_FUNC_CALL_RE = re.compile(r"\b([A-Za-zА-Яа-яΑ-Ωα-ω_][A-Za-zА-Яа-яΑ-Ωα-ω0-9_]*)\s*\(")

_EXTERNAL_FILE_IO_RE = re.compile(
    r"\b(READCSV|READEXCEL|READFILE|READPRN|READBIN|READBMP|READRGB|READWAV|READIMAGE|READTEXT|GETFILE)\s*\(",
    re.IGNORECASE,
)

_EXTERNAL_DLL_FN_RE = re.compile(
    r"\b(rp_[A-Za-z0-9_]+|REFPROP[A-Za-z0-9_]*|FluidProp|HAProp|HAPropsSI|PropsSI|CoolProp[A-Za-z0-9_]*)\s*\(",
    re.IGNORECASE,
)


def detect_external_dependencies(
    path: pathlib.Path,
    ws_raw: Any,
    failures: list[dict[str, Any]],
) -> list[str]:
    """Detect non-self-contained external dependencies (includes, missing files, external DLLs)."""
    reasons: set[str] = set()

    # 1. Inspect raw worksheet XML for external <include>/<reference> / <oleObject> references
    try:
        with zipfile.ZipFile(path, "r") as zf:
            if "mathcad/worksheet.xml" in zf.namelist():
                raw_xml = zf.read("mathcad/worksheet.xml")
                root = etree.fromstring(raw_xml)
                for el in root.iter():
                    if not isinstance(el.tag, str):
                        continue
                    ln = el.tag.rsplit("}", 1)[-1]
                    if ln == "include" or (ln == "reference" and (el.get("href") or el.get("item-idref"))):
                        reasons.add("external_include")
                    elif ln in ("oleObject", "scriptableObject") and failures:
                        reasons.add("external_com_ole")
    except Exception:
        pass

    # 2. Scan worksheet expressions & program blocks for external DLL wrappers / file readers
    has_file_io_call = False
    for reg in getattr(ws_raw, "regions", []):
        text = " ".join(
            part
            for part in (
                getattr(reg, "expression", "") or "",
                getattr(reg, "program_code", "") or "",
            )
            if part
        )
        if not text:
            continue
        if _EXTERNAL_DLL_FN_RE.search(text):
            reasons.add("external_dll_addin")
        if _EXTERNAL_FILE_IO_RE.search(text):
            has_file_io_call = True

    if has_file_io_call:
        # Mark external_file_io when the worksheet actually depends on unbundled local files
        # (indicated by a failure on READ* or missing file error, or any unresolved file path)
        for fl in failures:
            expr = fl.get("expression", "") or ""
            err = (fl.get("error", "") or "").lower()
            detail = fl.get("detail", "") or ""
            if (
                _EXTERNAL_FILE_IO_RE.search(expr)
                or "filenotfounderror" in err
                or "no such file" in err
                or "cannot open" in err
                or "does not exist" in err
                or detail.startswith("missing_fn:READ")
            ):
                reasons.add("external_file_io")
                break
        else:
            # Even if READ* itself had no cached resultRef, downstream failures may cascade from it
            if any(
                fl.get("category") in ("cascading_dependency", "builtins")
                for fl in failures
            ):
                reasons.add("external_file_io")

    return sorted(reasons)


def first_numeric(val: Any) -> float | None:
    """Extract the first numeric scalar from an evaluated OpenMath value."""
    if isinstance(val, bool):
        return 1.0 if val else 0.0
    if isinstance(val, (int, float)):
        return float(val)
    if isinstance(val, dict) and "real" in val:
        try:
            return float(val["real"])
        except (TypeError, ValueError):
            return None
    if isinstance(val, list):
        for item in val:
            num = first_numeric(item)
            if num is not None:
                return num
    return None


def values_match(got: float | None, expected: float, rel_tol: float = 1e-2, abs_tol: float = 1e-3) -> bool:
    """Compare computed value against PTC Mathcad Prime cached float."""
    if got is None or not isinstance(got, (int, float)):
        return False
    if math.isnan(got) or math.isnan(expected):
        return False
    if math.isinf(got) and abs(expected) >= 1e300:
        return True
    if math.isinf(got) or math.isinf(expected):
        return False
    return math.isclose(got, expected, rel_tol=rel_tol, abs_tol=abs_tol)


def _is_unit_scale_mismatch(got: float | None, expected: float) -> bool:
    """Detect common metric/angle/imperial unit-scaling ratios when units are attached."""
    if got is None or abs(expected) < 1e-12 or abs(got) < 1e-12:
        return False
    ratio = abs(got / expected)
    common_factors = (
        1e-9, 1e-6, 1e-3, 1e-2, 1e-1, 1e1, 1e2, 1e3, 1e6, 1e9,
        180.0 / math.pi, math.pi / 180.0,
        25.4, 1.0 / 25.4, 0.0254, 1.0 / 0.0254,
        0.3048, 1.0 / 0.3048, 12.0, 1.0 / 12.0,
        4.4482216, 1.0 / 4.4482216, 0.45359237, 1.0 / 0.45359237,
        6894.757, 1.0 / 6894.757, 9.80665, 1.0 / 9.80665,
        3600.0, 1.0 / 3600.0, 60.0, 1.0 / 60.0,
    )
    return any(math.isclose(ratio, f, rel_tol=2e-2) for f in common_factors)


def classify_failure(
    *,
    expression: str,
    operator: str,
    error: str | None,
    got: float | None,
    expected: float,
    cached_unit: str,
    result_unit: str,
    defined_vars: set[str],
    failed_vars: set[str],
    has_solve_block: bool,
    has_program_block: bool,
    sheet_uses_prng: bool,
) -> tuple[str, str]:
    """Classify a single region failure into (category, detail_tag)."""
    err = (error or "").strip()
    expr = (expression or "").strip()

    # 1. Reader / XML parse issues
    if not expr:
        return "reader_xml_tags", "empty_expression"
    if err:
        if any(tok in err for tok in ("SyntaxError", "invalid syntax", "unexpected EOF", "unmatched", "was never closed")):
            return "reader_xml_tags", "syntax_error"
    m_rtag = _READER_TAG_RE.search(expr)
    if m_rtag and err:
        return "reader_xml_tags", f"xml_tag:{m_rtag.group(1)}"

    # 2. Symbolic evaluation
    if operator == "symbolic" or "->" in expr:
        return "symbolic", "sym_eval"

    # 3. Proprietary PRNG / Spline2 / define-only cache
    if _PRNG_AND_HEURISTIC_RE.search(expr):
        return "prng_or_define_cache", "prng_or_spline2"
    if operator == "define" and not err and got is None:
        return "prng_or_define_cache", "define_cache_no_eval"

    # 4. Pint / physical units errors
    if err and _PINT_ERROR_RE.search(err):
        return "pint_units", "pint_exception"

    # 5. Solve blocks
    if _SOLVE_RE.search(expr):
        return "solve_block", "solve_expr"

    # 6. Undefined name -> distinguish builtin function vs cascading variable failure
    if err:
        m_undef = _UNDEF_NAME_RE.search(err)
        if m_undef:
            sym = m_undef.group(1) or m_undef.group(2) or ""
            called_funcs = set(_FUNC_CALL_RE.findall(expr))
            if sym in failed_vars:
                if has_solve_block and sym in failed_vars:
                    return "cascading_dependency", f"dep:{sym}"
                return "cascading_dependency", f"dep:{sym}"
            if sym in called_funcs:
                return "builtins", f"missing_fn:{sym}"
            if sym in defined_vars:
                return "cascading_dependency", f"dep:{sym}"
            # Could be an unrecognized unit symbol or builtin constant
            if cached_unit or result_unit:
                return "pint_units", f"missing_unit_or_sym:{sym}"
            return "builtins", f"missing_sym:{sym}"

    # 7. Matrix / vector / indexing / shape errors
    if err and any(
        tok in err
        for tok in (
            "IndexError",
            "shapes",
            "broadcast",
            "not subscriptable",
            "dimension",
            "index",
            "axis",
            "LinAlgError",
            "singular matrix",
            "array",
            "matrix",
            "sequence",
        )
    ):
        return "matrices_vectors", "matrix_exception"

    # 8. Builtin function argument / domain errors
    if err and any(
        tok in err
        for tok in (
            "TypeError",
            "takes",
            "positional argument",
            "math domain error",
            "not callable",
            "ZeroDivisionError",
            "OverflowError",
        )
    ):
        # Check if expression involves matrix indexing or program call
        if _MATRIX_RE.search(expr):
            return "matrices_vectors", "matrix_type_err"
        return "builtins", "builtin_call_err"

    # 9. Program / solve dependency on non-error or generic error
    if has_program_block and any(v in expr for v in failed_vars):
        return "programs", "program_dep"
    if has_solve_block and any(v in expr for v in failed_vars):
        return "solve_block", "solve_dep"

    # 10. Non-error numeric mismatch diagnostics
    if not err:
        if sheet_uses_prng:
            return "prng_or_define_cache", "prng_downstream"
        if (cached_unit or result_unit) and _is_unit_scale_mismatch(got, expected):
            return "pint_units", "unit_scale_mismatch"
        if cached_unit and not result_unit and got is not None and abs(got) > 0:
            # Frequently happens when unitOverride was missing or base SI differs from cached display unit
            if _is_unit_scale_mismatch(got, expected):
                return "pint_units", "unit_display_mismatch"
        if _MATRIX_RE.search(expr):
            return "matrices_vectors", "matrix_value_mismatch"
        if operator == "define":
            return "prng_or_define_cache", "define_cache_mismatch"
        if has_program_block:
            return "programs", "program_value_mismatch"
        if has_solve_block:
            return "solve_block", "solve_value_mismatch"
        return "numeric_mismatch_other", "numeric_diff"

    # Generic fallback for remaining evaluation errors
    if has_program_block:
        return "programs", "program_err"
    if has_solve_block:
        return "solve_block", "solve_err"
    return "builtins", "eval_err_other"


def _inspect_raw_xml_tags(path: pathlib.Path) -> list[str]:
    """Scan worksheet.xml for math tags that may indicate unsupported constructs."""
    try:
        with zipfile.ZipFile(path, "r") as zf:
            if "mathcad/worksheet.xml" not in zf.namelist():
                return []
            root = etree.fromstring(zf.read("mathcad/worksheet.xml"))
            tags: set[str] = set()
            for el in root.iter():
                if isinstance(el.tag, str) and "}" in el.tag:
                    ns, ln = el.tag[1:].split("}", 1)
                    if "math" in ns.lower():
                        tags.add(ln)
            return sorted(tags)
    except Exception:
        return []


def evaluate_single_mcdx(
    path: pathlib.Path,
    *,
    rel_tol: float = 1e-2,
    abs_tol: float = 1e-3,
) -> dict[str, Any]:
    """Evaluate one `.mcdx` worksheet against its cached `result.xml`."""
    t0 = time.perf_counter()
    p = pathlib.Path(path)

    try:
        t_read0 = time.perf_counter()
        ws_raw = read_mcdx(p)
        read_ms = round((time.perf_counter() - t_read0) * 1000, 1)
    except Exception as exc:
        read_ms = round((time.perf_counter() - t0) * 1000, 1)
        return {
            "filename": p.name,
            "status": "read_error",
            "error": f"{type(exc).__name__}: {exc}",
            "duration_ms": read_ms,
            "read_ms": read_ms,
            "eval_ms": 0.0,
            "total": 0,
            "matched": 0,
            "errored": 1,
            "mismatched": 0,
            "match_rate_pct": 0.0,
            "eval_only_total": 0,
            "eval_only_matched": 0,
            "is_self_contained": True,
            "external_dependency_reasons": [],
            "category_counts": {"reader_xml_tags": 1},
            "missing_functions": {},
            "failures": [
                {
                    "region_id": "file",
                    "category": "reader_xml_tags",
                    "detail": f"read_mcdx:{type(exc).__name__}",
                    "expression": "",
                    "operator": "",
                    "expected": None,
                    "got": None,
                    "error": f"{type(exc).__name__}: {exc}"[:240],
                }
            ],
        }

    # Collect cached numeric expectations from math regions
    cached_by_id: dict[str, tuple[float, str]] = {}
    for reg in ws_raw.regions:
        if reg.kind == "math" and reg.result and reg.result.display_value:
            try:
                expected = float(reg.result.display_value)
                if not math.isnan(expected):
                    cached_by_id[reg.id] = (expected, reg.result.unit or "")
            except (TypeError, ValueError):
                pass

    has_solve_block = any(r.kind == "solve" for r in ws_raw.regions)
    has_program_block = any(r.kind == "program" for r in ws_raw.regions)
    sheet_uses_prng = any(
        _PRNG_AND_HEURISTIC_RE.search(r.expression or "")
        for r in ws_raw.regions
        if r.kind == "math"
    )

    try:
        t_eval0 = time.perf_counter()
        ws_eval = evaluate_worksheet(ws_raw)
        eval_ms = round((time.perf_counter() - t_eval0) * 1000, 1)
    except Exception as exc:
        eval_ms = round((time.perf_counter() - t_eval0) * 1000, 1)
        n_total = max(1, len(cached_by_id))
        return {
            "filename": p.name,
            "status": "eval_crash",
            "error": f"{type(exc).__name__}: {exc}",
            "duration_ms": round((time.perf_counter() - t0) * 1000, 1),
            "read_ms": read_ms,
            "eval_ms": eval_ms,
            "total": len(cached_by_id),
            "matched": 0,
            "errored": n_total,
            "mismatched": 0,
            "match_rate_pct": 0.0,
            "eval_only_total": 0,
            "eval_only_matched": 0,
            "is_self_contained": True,
            "external_dependency_reasons": [],
            "category_counts": {"builtins": n_total},
            "missing_functions": {},
            "failures": [
                {
                    "region_id": "worksheet",
                    "category": "builtins",
                    "detail": f"evaluate_worksheet:{type(exc).__name__}",
                    "expression": "",
                    "operator": "",
                    "expected": None,
                    "got": None,
                    "error": f"{type(exc).__name__}: {exc}"[:240],
                }
            ],
        }

    ev_by_id = {r.id: r for r in ws_eval.regions}

    # Track defined and failed variables in sheet evaluation order for dependency classification
    defined_vars: set[str] = set()
    failed_vars: set[str] = set()
    for reg in ws_eval.sorted_regions():
        if reg.kind == "program" and reg.program_target:
            lhs = reg.program_target.split("(", 1)[0].strip()
            defined_vars.add(lhs)
            if not reg.result or not reg.result.ok:
                failed_vars.add(lhs)
        elif reg.kind == "solve":
            for t in reg.targets:
                defined_vars.add(t.strip())
                if not reg.result or not reg.result.ok:
                    failed_vars.add(t.strip())
            if reg.solve_func_name:
                defined_vars.add(reg.solve_func_name.strip())
                if not reg.result or not reg.result.ok:
                    failed_vars.add(reg.solve_func_name.strip())
        elif reg.kind == "math" and ":=" in (reg.expression or ""):
            lhs = reg.expression.split(":=", 1)[0].split("(", 1)[0].split("[", 1)[0].strip()
            if lhs:
                defined_vars.add(lhs)
                if not reg.result or not reg.result.ok:
                    failed_vars.add(lhs)

    total = 0
    matched = 0
    errored = 0
    mismatched = 0
    eval_only_total = 0
    eval_only_matched = 0
    cat_counts: collections.Counter[str] = collections.Counter()
    missing_fns: collections.Counter[str] = collections.Counter()
    failures: list[dict[str, Any]] = []

    for rid, (expected, cached_unit) in cached_by_id.items():
        reg = ev_by_id.get(rid)
        if reg is None:
            continue
        total += 1
        is_eval_op = reg.operator in ("eval", "define_eval", "symbolic")
        if is_eval_op:
            eval_only_total += 1

        ok = bool(reg.result and reg.result.ok)
        err_msg = (reg.result.error if reg.result else "missing_result") if not ok else None
        got = first_numeric(reg.result.value) if (ok and reg.result) else None

        if ok and values_match(got, expected, rel_tol=rel_tol, abs_tol=abs_tol):
            matched += 1
            if is_eval_op:
                eval_only_matched += 1
            continue

        if not ok:
            errored += 1
        else:
            mismatched += 1

        cat, detail = classify_failure(
            expression=reg.expression,
            operator=reg.operator,
            error=err_msg,
            got=got,
            expected=expected,
            cached_unit=cached_unit,
            result_unit=reg.result_unit,
            defined_vars=defined_vars,
            failed_vars=failed_vars,
            has_solve_block=has_solve_block,
            has_program_block=has_program_block,
            sheet_uses_prng=sheet_uses_prng,
        )
        cat_counts[cat] += 1
        if detail.startswith("missing_fn:"):
            missing_fns[detail.split(":", 1)[1]] += 1

        failures.append(
            {
                "region_id": rid,
                "category": cat,
                "detail": detail,
                "operator": reg.operator,
                "expression": (reg.expression or "")[:180],
                "cached_unit": cached_unit,
                "result_unit": reg.result_unit,
                "expected": expected,
                "got": got,
                "error": (err_msg or "")[:220],
            }
        )

    ext_reasons = detect_external_dependencies(p, ws_raw, failures)
    rate = round(100.0 * matched / total, 2) if total > 0 else 100.0
    return {
        "filename": p.name,
        "status": "ok",
        "duration_ms": round((time.perf_counter() - t0) * 1000, 1),
        "read_ms": read_ms,
        "eval_ms": eval_ms,
        "total": total,
        "matched": matched,
        "errored": errored,
        "mismatched": mismatched,
        "match_rate_pct": rate,
        "eval_only_total": eval_only_total,
        "eval_only_matched": eval_only_matched,
        "has_solve_block": has_solve_block,
        "has_program_block": has_program_block,
        "is_self_contained": len(ext_reasons) == 0,
        "external_dependency_reasons": ext_reasons,
        "category_counts": dict(cat_counts),
        "missing_functions": dict(missing_fns),
        "failures": failures,
    }


def _persistent_worker_loop(
    in_q: mp.Queue,
    out_q: mp.Queue,
    rel_tol: float,
    abs_tol: float,
) -> None:
    """Long-lived worker process that imports openmath once and evaluates files sequentially."""
    out_q.put("__READY__")
    while True:
        path_str = in_q.get()
        if path_str is None:
            break
        try:
            res = evaluate_single_mcdx(pathlib.Path(path_str), rel_tol=rel_tol, abs_tol=abs_tol)
            out_q.put(res)
        except Exception as exc:
            out_q.put(
                {
                    "filename": pathlib.Path(path_str).name,
                    "status": "worker_crash",
                    "error": f"{type(exc).__name__}: {exc}",
                    "duration_ms": 0.0,
                    "total": 0,
                    "matched": 0,
                    "errored": 1,
                    "mismatched": 0,
                    "match_rate_pct": 0.0,
                    "eval_only_total": 0,
                    "eval_only_matched": 0,
                    "category_counts": {"builtins": 1},
                    "missing_functions": {},
                    "failures": [],
                }
            )


class _PersistentEvalWorker:
    """Reusable subprocess worker with per-file hard timeout and automatic respawn."""

    def __init__(self, rel_tol: float, abs_tol: float) -> None:
        self.rel_tol = rel_tol
        self.abs_tol = abs_tol
        self._ctx = mp.get_context("spawn")
        self._in_q: mp.Queue | None = None
        self._out_q: mp.Queue | None = None
        self._proc: mp.Process | None = None

    def _ensure_started(self) -> None:
        if self._proc is not None and self._proc.is_alive():
            return
        self._in_q = self._ctx.Queue(maxsize=1)
        self._out_q = self._ctx.Queue(maxsize=1)
        self._proc = self._ctx.Process(
            target=_persistent_worker_loop,
            args=(self._in_q, self._out_q, self.rel_tol, self.abs_tol),
        )
        self._proc.start()
        try:
            self._out_q.get(timeout=90.0)
        except Exception:
            self._kill()
            raise RuntimeError("Benchmark worker failed to initialize within 90s")

    def _kill(self) -> None:
        if self._proc is not None:
            if self._proc.is_alive():
                self._proc.terminate()
                self._proc.join(timeout=2.0)
            self._proc = None
        self._in_q = None
        self._out_q = None

    def close(self) -> None:
        if self._proc is not None and self._proc.is_alive() and self._in_q is not None:
            try:
                self._in_q.put(None, timeout=1.0)
                self._proc.join(timeout=2.0)
            except Exception:
                pass
        self._kill()

    def evaluate(self, path: pathlib.Path, timeout_sec: float) -> dict[str, Any]:
        self._ensure_started()
        assert self._in_q is not None and self._out_q is not None and self._proc is not None
        self._in_q.put(str(path))
        try:
            return self._out_q.get(timeout=timeout_sec)
        except Exception:
            self._kill()
            return {
                "filename": path.name,
                "status": "timeout",
                "error": f"Evaluation exceeded {timeout_sec}s timeout",
                "duration_ms": round(timeout_sec * 1000, 1),
                "total": 0,
                "matched": 0,
                "errored": 1,
                "mismatched": 0,
                "match_rate_pct": 0.0,
                "eval_only_total": 0,
                "eval_only_matched": 0,
                "category_counts": {"solve_block": 1},
                "missing_functions": {},
                "failures": [
                    {
                        "region_id": "file",
                        "category": "solve_block",
                        "detail": "timeout",
                        "operator": "",
                        "expression": "",
                        "expected": None,
                        "got": None,
                        "error": f"Timeout after {timeout_sec}s",
                    }
                ],
            }


def evaluate_corpus_dir(
    corpus_dir: pathlib.Path,
    *,
    rel_tol: float = 1e-2,
    abs_tol: float = 1e-3,
    timeout_sec: float | None = None,
    max_examples_per_category: int = 8,
) -> dict[str, Any]:
    """Run benchmark across all `.mcdx` files in `corpus_dir` and build Pareto summary."""
    t_all = time.perf_counter()
    cdir = pathlib.Path(corpus_dir)
    files = sorted(p for p in cdir.glob("*.mcdx") if p.is_file())

    per_file: list[dict[str, Any]] = []
    agg_cats: collections.Counter[str] = collections.Counter()
    cat_files: dict[str, set[str]] = collections.defaultdict(set)
    cat_examples: dict[str, list[dict[str, Any]]] = collections.defaultdict(list)
    cat_details: dict[str, collections.Counter[str]] = collections.defaultdict(collections.Counter)
    missing_fns: collections.Counter[str] = collections.Counter()

    total_numeric = 0
    total_matched = 0
    total_errored = 0
    total_mismatched = 0
    eval_only_total = 0
    eval_only_matched = 0
    readable_files = 0
    exact_100pct_files = 0
    timed_out_files = 0

    sc_files = 0
    sc_readable = 0
    sc_exact_100 = 0
    sc_total_numeric = 0
    sc_matched = 0
    sc_eval_only_total = 0
    sc_eval_only_matched = 0
    sc_prng_count = 0
    ext_excluded_files = 0
    ext_reasons_counter: collections.Counter[str] = collections.Counter()

    worker = _PersistentEvalWorker(rel_tol=rel_tol, abs_tol=abs_tol) if (timeout_sec and timeout_sec > 0) else None
    try:
        for idx, fpath in enumerate(files, start=1):
            if worker is not None:
                res = worker.evaluate(fpath, timeout_sec=timeout_sec)  # type: ignore[arg-type]
            else:
                res = evaluate_single_mcdx(fpath, rel_tol=rel_tol, abs_tol=abs_tol)
            per_file.append(res)

            if res["status"] == "ok":
                readable_files += 1
            elif res["status"] == "timeout":
                timed_out_files += 1

            total_numeric += res["total"]
            total_matched += res["matched"]
            total_errored += res["errored"]
            total_mismatched += res["mismatched"]
            eval_only_total += res.get("eval_only_total", 0)
            eval_only_matched += res.get("eval_only_matched", 0)

            is_exact = res["status"] == "ok" and res["total"] > 0 and res["matched"] == res["total"]
            if is_exact:
                exact_100pct_files += 1

            if res.get("is_self_contained", True):
                sc_files += 1
                if res["status"] == "ok":
                    sc_readable += 1
                if is_exact:
                    sc_exact_100 += 1
                sc_total_numeric += res["total"]
                sc_matched += res["matched"]
                sc_eval_only_total += res.get("eval_only_total", 0)
                sc_eval_only_matched += res.get("eval_only_matched", 0)
                sc_prng_count += res.get("category_counts", {}).get("prng_or_define_cache", 0)
            else:
                ext_excluded_files += 1
                for rsn in res.get("external_dependency_reasons", []):
                    ext_reasons_counter[rsn] += 1

            for cat, cnt in res.get("category_counts", {}).items():
                agg_cats[cat] += cnt
                cat_files[cat].add(res["filename"])

            for fn_name, cnt in res.get("missing_functions", {}).items():
                missing_fns[fn_name] += cnt

            for fail in res.get("failures", []):
                cat = fail["category"]
                cat_details[cat][fail.get("detail", "")] += 1
                if len(cat_examples[cat]) < max_examples_per_category:
                    cat_examples[cat].append(
                        {
                            "file": res["filename"],
                            "region_id": fail.get("region_id"),
                            "detail": fail.get("detail"),
                            "expression": fail.get("expression"),
                            "expected": fail.get("expected"),
                            "got": fail.get("got"),
                            "error": fail.get("error"),
                        }
                    )
    finally:
        if worker is not None:
            worker.close()

    total_failures = sum(agg_cats.values())
    pareto: list[dict[str, Any]] = []
    cumulative = 0
    for cat, cnt in agg_cats.most_common():
        cumulative += cnt
        pareto.append(
            {
                "category": cat,
                "failures": cnt,
                "share_of_failures_pct": round(100.0 * cnt / total_failures, 2) if total_failures else 0.0,
                "cumulative_pct": round(100.0 * cumulative / total_failures, 2) if total_failures else 0.0,
                "files_affected": len(cat_files[cat]),
                "top_details": dict(cat_details[cat].most_common(6)),
                "examples": cat_examples[cat],
            }
        )

    match_rate = round(100.0 * total_matched / total_numeric, 2) if total_numeric > 0 else 0.0
    eval_only_rate = round(100.0 * eval_only_matched / eval_only_total, 2) if eval_only_total > 0 else 0.0
    prng_count = agg_cats.get("prng_or_define_cache", 0)
    adj_total = max(0, total_numeric - prng_count)
    adj_rate = round(100.0 * total_matched / adj_total, 2) if adj_total > 0 else 0.0

    sc_match_rate = round(100.0 * sc_matched / sc_total_numeric, 2) if sc_total_numeric > 0 else 0.0
    sc_eval_rate = round(100.0 * sc_eval_only_matched / sc_eval_only_total, 2) if sc_eval_only_total > 0 else 0.0
    sc_adj_total = max(0, sc_total_numeric - sc_prng_count)
    sc_adj_rate = round(100.0 * sc_matched / sc_adj_total, 2) if sc_adj_total > 0 else 0.0

    # Timing breakdown (read_ms vs eval_ms) and slowest files profiling
    total_read_ms = round(sum(float(f.get("read_ms", 0.0)) for f in per_file), 1)
    total_eval_ms = round(sum(float(f.get("eval_ms", 0.0)) for f in per_file), 1)
    durs = sorted(float(f.get("duration_ms", 0.0)) for f in per_file)
    median_ms = round(durs[len(durs) // 2], 1) if durs else 0.0
    p95_ms = round(durs[min(len(durs) - 1, int(0.95 * len(durs)))], 1) if durs else 0.0
    slowest_files = [
        {
            "filename": f["filename"],
            "status": f["status"],
            "duration_ms": f.get("duration_ms", 0.0),
            "read_ms": f.get("read_ms", 0.0),
            "eval_ms": f.get("eval_ms", 0.0),
            "matched": f.get("matched", 0),
            "total": f.get("total", 0),
        }
        for f in sorted(per_file, key=lambda x: float(x.get("duration_ms", 0.0)), reverse=True)[:10]
    ]

    return {
        "schema_version": "1.2",
        "corpus_name": cdir.name,
        "tolerances": {"rel_tol": rel_tol, "abs_tol": abs_tol},
        "elapsed_sec": round(time.perf_counter() - t_all, 2),
        "summary": {
            "total_files": len(files),
            "readable_files": readable_files,
            "timed_out_files": timed_out_files,
            "exact_100pct_files": exact_100pct_files,
            "total_numeric_cached": total_numeric,
            "matched": total_matched,
            "mismatched": total_mismatched,
            "errored": total_errored,
            "match_rate_pct": match_rate,
            "eval_only_total": eval_only_total,
            "eval_only_matched": eval_only_matched,
            "eval_only_match_rate_pct": eval_only_rate,
            "non_prng_adjusted_total": adj_total,
            "non_prng_adjusted_match_rate_pct": adj_rate,
            "timing": {
                "total_read_ms": total_read_ms,
                "total_eval_ms": total_eval_ms,
                "median_ms": median_ms,
                "p95_ms": p95_ms,
                "slowest_files": slowest_files,
            },
            "self_contained": {
                "total_files": sc_files,
                "readable_files": sc_readable,
                "exact_100pct_files": sc_exact_100,
                "excluded_external_files": ext_excluded_files,
                "excluded_reasons": dict(ext_reasons_counter),
                "total_numeric_cached": sc_total_numeric,
                "matched": sc_matched,
                "match_rate_pct": sc_match_rate,
                "eval_only_total": sc_eval_only_total,
                "eval_only_matched": sc_eval_only_matched,
                "eval_only_match_rate_pct": sc_eval_rate,
                "non_prng_adjusted_total": sc_adj_total,
                "non_prng_adjusted_match_rate_pct": sc_adj_rate,
            },
        },
        "pareto_categories": pareto,
        "top_missing_functions": dict(missing_fns.most_common(30)),
        "per_file": per_file,
    }


def format_console_summary(report: dict[str, Any], top_n: int = 10) -> str:
    """Render a compact human-readable Pareto table from a benchmark report."""
    s = report["summary"]
    sc = s.get("self_contained")
    lines = [
        f"=== MCDX Corpus Benchmark: {report['corpus_name']} ===",
        (
            f"Files: {s['total_files']} total | {s['readable_files']} readable | "
            f"{s['exact_100pct_files']} exact 100% | {s['timed_out_files']} timeouts"
        ),
        (
            f"Parity (all cached):   {s['matched']}/{s['total_numeric_cached']} "
            f"({s['match_rate_pct']}%) | errored={s['errored']} | mismatched={s['mismatched']}"
        ),
        (
            f"Parity (eval only):    {s['eval_only_matched']}/{s['eval_only_total']} "
            f"({s['eval_only_match_rate_pct']}%)"
        ),
        (
            f"Parity (excl. PRNG):   {s['matched']}/{s['non_prng_adjusted_total']} "
            f"({s['non_prng_adjusted_match_rate_pct']}%)"
        ),
    ]
    if sc is not None:
        lines.append(
            f"Self-contained:        {sc['matched']}/{sc['total_numeric_cached']} "
            f"({sc['match_rate_pct']}%) | files={sc['total_files']}/{s['total_files']} "
            f"({sc['exact_100pct_files']} exact 100%, excluded_ext={sc['excluded_external_files']})"
        )
        lines.append(
            f"Self-cont (excl.PRNG): {sc['matched']}/{sc['non_prng_adjusted_total']} "
            f"({sc['non_prng_adjusted_match_rate_pct']}%)"
        )
    lines.extend(["", f"Top-{top_n} Pareto Failure Categories:"])
    for idx, item in enumerate(report["pareto_categories"][:top_n], start=1):
        lines.append(
            f"  {idx:>2}. {item['category']:<24} {item['failures']:>5} "
            f"({item['share_of_failures_pct']:>5.1f}%, cum {item['cumulative_pct']:>5.1f}%) "
            f"| files={item['files_affected']}"
        )
    if report.get("top_missing_functions"):
        top_fns = ", ".join(
            f"{k}({v})" for k, v in list(report["top_missing_functions"].items())[:12]
        )
        lines.append(f"\nTop missing functions: {top_fns}")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Benchmark OpenMath against cached PTC Mathcad Prime result.xml values."
    )
    parser.add_argument("--dir", required=True, type=pathlib.Path, help="Directory with .mcdx files")
    parser.add_argument("--out", type=pathlib.Path, default=None, help="Output JSON report path")
    parser.add_argument("--rel-tol", type=float, default=1e-2, help="Relative numerical tolerance")
    parser.add_argument("--abs-tol", type=float, default=1e-3, help="Absolute numerical tolerance")
    parser.add_argument(
        "--timeout-sec",
        type=float,
        default=0.0,
        help="Per-file timeout in seconds (0 = in-process without subprocess spawn)",
    )
    parser.add_argument("--top", type=int, default=10, help="Number of Pareto categories to print")
    args = parser.parse_args(argv)

    report = evaluate_corpus_dir(
        args.dir,
        rel_tol=args.rel_tol,
        abs_tol=args.abs_tol,
        timeout_sec=args.timeout_sec if args.timeout_sec > 0 else None,
    )
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")

    print(format_console_summary(report, top_n=args.top))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
