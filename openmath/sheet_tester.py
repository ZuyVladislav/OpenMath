"""Engineering calculation regression test runner (`openmath test`) with JUnit XML export.

Runs declarative `.omath.test.json` regression suites for engineering worksheets:
- Evaluates `.omath.json` / `.mcdx` sheets with optional input overrides
- Checks computed variable values against expected targets with Pint unit conversion & relative/absolute tolerance
- Checks design check status (`checks_pass`), quality audit minimum grade (`min_grade`), and strict lint (`strict_lint`)
- Exports standard JUnit XML (`--junit-xml`) for GitLab CI / GitHub Actions pipelines

Zero external or GPL dependencies.
"""

from __future__ import annotations

import json
import math
import pathlib
import time
from typing import Any

from lxml import etree
from pydantic import BaseModel, Field

from openmath.audit_sheet import audit_worksheet
from openmath.batch import load_template
from openmath.checks import extract_design_checks
from openmath.engine.evaluator import evaluate_worksheet
from openmath.linter import lint_worksheet
from openmath.units import get_ureg, normalize_unit_expr

_GRADE_RANK: dict[str, int] = {"A": 1, "B": 2, "C": 3, "D": 4, "F": 5}


class AssertionResult(BaseModel):
    name: str
    passed: bool
    expected: str = ""
    actual: str = ""
    message: str = ""


class SheetTestCaseResult(BaseModel):
    name: str
    spec_file: str
    sheet_path: str
    passed: bool
    elapsed_ms: float
    assertions: list[AssertionResult] = Field(default_factory=list)
    error: str | None = None


class SheetTestSuiteReport(BaseModel):
    ok: bool
    total_cases: int
    passed_cases: int
    failed_cases: int
    total_assertions: int
    failed_assertions: int
    elapsed_ms: float
    cases: list[SheetTestCaseResult] = Field(default_factory=list)


def _apply_input_overrides(ws: Any, overrides: dict[str, Any]) -> None:
    if not overrides:
        return
    for r in ws.regions:
        if r.kind != "math":
            continue
        key = r.alias or ""
        if not key and r.expression and ":=" in r.expression:
            key = r.expression.split(":=", 1)[0].strip()
        if key not in overrides:
            continue
        spec = overrides[key]
        if isinstance(spec, dict):
            val = spec["value"]
            unit = (spec.get("units") or spec.get("unit") or "").strip()
            r.expression = f"{key} := {val} {unit}".strip()
        else:
            r.expression = f"{key} := {spec}"


def _extract_var_result(ws: Any, var_name: str, target_unit: str | None = None) -> tuple[float, str]:
    ureg = get_ureg()
    found_region = None
    for r in ws.sorted_regions():
        if r.kind not in ("math", "solve", "program"):
            continue
        if r.alias == var_name:
            found_region = r
        elif r.expression and ":=" in r.expression and r.expression.split(":=", 1)[0].strip() == var_name:
            found_region = r
    if found_region is None or found_region.result is None or not found_region.result.ok:
        err = found_region.result.error if (found_region and found_region.result) else "variable not found"
        raise ValueError(f"Variable '{var_name}' unavailable: {err}")

    res = found_region.result
    raw_val = res.value
    unit_str = (res.unit or "").strip()

    if isinstance(raw_val, (int, float)):
        num = float(raw_val)
    else:
        num = float(str(raw_val))

    if target_unit:
        norm_tgt = normalize_unit_expr(target_unit)
        if unit_str:
            norm_src = normalize_unit_expr(unit_str)
            q = ureg.Quantity(num, norm_src).to(norm_tgt)
            return float(q.magnitude), target_unit
        return num, target_unit
    return num, unit_str


def _run_single_case(spec_path: pathlib.Path, case: dict[str, Any]) -> SheetTestCaseResult:
    t0 = time.perf_counter()
    name = str(case.get("name") or spec_path.stem)
    inline_ws = case.get("worksheet")
    raw_sheet = str(case.get("sheet") or "").strip()
    if inline_ws is None and not raw_sheet:
        return SheetTestCaseResult(
            name=name,
            spec_file=str(spec_path),
            sheet_path="",
            passed=False,
            elapsed_ms=0.0,
            error="Missing required 'sheet' path or inline 'worksheet' in test specification.",
        )

    sheet_p = pathlib.Path(raw_sheet) if raw_sheet else pathlib.Path(f"{name}.omath.json")
    if inline_ws is None and not sheet_p.is_absolute():
        candidate = spec_path.parent / sheet_p
        sheet_p = candidate if candidate.exists() else sheet_p

    assertions: list[AssertionResult] = []
    try:
        if inline_ws is not None:
            from openmath.models import Worksheet

            ws = Worksheet.model_validate(inline_ws)
        else:
            ws = load_template(sheet_p)
        _apply_input_overrides(ws, case.get("inputs") or {})
        ws = evaluate_worksheet(ws)

        # Variable value assertions
        for idx, item in enumerate(case.get("assertions") or []):
            var_name = str(item["var"])
            unit = item.get("unit")
            rel_tol = float(item.get("rel_tol", 1e-3))
            abs_tol = float(item.get("abs_tol", 1e-9))
            try:
                actual_val, actual_u = _extract_var_result(ws, var_name, target_unit=unit)
                if "expected" in item and item["expected"] is not None:
                    exp_val = float(item["expected"])
                    ok = math.isclose(actual_val, exp_val, rel_tol=rel_tol, abs_tol=abs_tol)
                    assertions.append(
                        AssertionResult(
                            name=f"var:{var_name}",
                            passed=ok,
                            expected=f"{exp_val} {unit or actual_u}".strip(),
                            actual=f"{actual_val:.6g} {actual_u}".strip(),
                            message="" if ok else f"{var_name}={actual_val:.6g} != expected {exp_val} (rel_tol={rel_tol})",
                        )
                    )
                else:
                    lo = item.get("min")
                    hi = item.get("max")
                    ok = (lo is None or actual_val >= float(lo)) and (hi is None or actual_val <= float(hi))
                    assertions.append(
                        AssertionResult(
                            name=f"range:{var_name}#{idx}",
                            passed=ok,
                            expected=f"[{lo}, {hi}] {unit or actual_u}".strip(),
                            actual=f"{actual_val:.6g} {actual_u}".strip(),
                            message="" if ok else f"{var_name}={actual_val:.6g} out of range [{lo}, {hi}]",
                        )
                    )
            except Exception as exc:
                assertions.append(
                    AssertionResult(
                        name=f"var:{var_name}",
                        passed=False,
                        expected=str(item.get("expected", "")),
                        actual="ERROR",
                        message=str(exc),
                    )
                )

        # Design checks assertion
        if case.get("checks_pass"):
            chk = extract_design_checks(ws, auto_evaluate=False)
            ok = bool(chk.ok and chk.total_checks > 0)
            assertions.append(
                AssertionResult(
                    name="checks_pass",
                    passed=ok,
                    expected="all checks PASS",
                    actual=f"{chk.passed}/{chk.total_checks} PASS",
                    message="" if ok else f"Design checks failed: {chk.failed}/{chk.total_checks}",
                )
            )

        # Minimum audit grade assertion
        if case.get("min_grade"):
            req_g = str(case["min_grade"]).strip().upper()
            aud = audit_worksheet(ws)
            ok = _GRADE_RANK.get(aud.grade, 99) <= _GRADE_RANK.get(req_g, 99)
            assertions.append(
                AssertionResult(
                    name="min_grade",
                    passed=ok,
                    expected=f">= Grade {req_g}",
                    actual=f"Grade {aud.grade} ({aud.score}/100)",
                    message="" if ok else f"Audit grade {aud.grade} is below required {req_g}",
                )
            )

        # Strict lint assertion
        if case.get("strict_lint"):
            lrep = lint_worksheet(ws, source=sheet_p.name, strict=True)
            assertions.append(
                AssertionResult(
                    name="strict_lint",
                    passed=bool(lrep.ok),
                    expected="0 errors, 0 warnings",
                    actual=f"{lrep.error_count}E/{lrep.warning_count}W",
                    message="" if lrep.ok else f"Strict lint failed ({lrep.error_count}E/{lrep.warning_count}W)",
                )
            )

        passed = all(a.passed for a in assertions)
        return SheetTestCaseResult(
            name=name,
            spec_file=str(spec_path),
            sheet_path=str(sheet_p),
            passed=passed,
            elapsed_ms=round((time.perf_counter() - t0) * 1000.0, 2),
            assertions=assertions,
        )
    except Exception as exc:
        return SheetTestCaseResult(
            name=name,
            spec_file=str(spec_path),
            sheet_path=str(sheet_p),
            passed=False,
            elapsed_ms=round((time.perf_counter() - t0) * 1000.0, 2),
            assertions=assertions,
            error=str(exc),
        )


def discover_test_specs(paths: list[str | pathlib.Path]) -> list[pathlib.Path]:
    found: list[pathlib.Path] = []
    targets = paths or ["."]
    for raw in targets:
        p = pathlib.Path(raw)
        if p.is_file():
            found.append(p)
        elif p.is_dir():
            found.extend(sorted(p.rglob("*.omath.test.json")))
        else:
            raise FileNotFoundError(f"Test spec path not found: {p}")
    # Preserve order, deduplicate
    uniq: list[pathlib.Path] = []
    seen: set[pathlib.Path] = set()
    for f in found:
        rf = f.resolve()
        if rf not in seen:
            seen.add(rf)
            uniq.append(f)
    return uniq


def run_inline_sheet_tests(
    cases: list[dict[str, Any]],
    *,
    base_dir: str | pathlib.Path | None = None,
) -> SheetTestSuiteReport:
    """Execute inline engineering test case definitions (used by REST API and MCP tools)."""
    t0 = time.perf_counter()
    anchor = (pathlib.Path(base_dir) if base_dir else pathlib.Path.cwd()) / "inline.omath.test.json"
    case_results = [_run_single_case(anchor, c) for c in cases]
    total_cases = len(case_results)
    passed_cases = sum(1 for c in case_results if c.passed)
    failed_cases = total_cases - passed_cases
    total_asserts = sum(len(c.assertions) for c in case_results)
    failed_asserts = sum(sum(1 for a in c.assertions if not a.passed) for c in case_results)
    return SheetTestSuiteReport(
        ok=(total_cases > 0 and failed_cases == 0),
        total_cases=total_cases,
        passed_cases=passed_cases,
        failed_cases=failed_cases,
        total_assertions=total_asserts,
        failed_assertions=failed_asserts,
        elapsed_ms=round((time.perf_counter() - t0) * 1000.0, 2),
        cases=case_results,
    )


def run_sheet_tests(paths: list[str | pathlib.Path]) -> SheetTestSuiteReport:
    """Execute one or more `.omath.test.json` engineering regression specifications."""
    t0 = time.perf_counter()
    specs = discover_test_specs(paths)
    case_results: list[SheetTestCaseResult] = []

    for sp in specs:
        raw = json.loads(sp.read_text(encoding="utf-8"))
        if isinstance(raw, list):
            cases = raw
        elif isinstance(raw, dict) and isinstance(raw.get("cases"), list):
            cases = raw["cases"]
        elif isinstance(raw, dict):
            cases = [raw]
        else:
            raise ValueError(f"Invalid test spec JSON structure in {sp}")
        for c in cases:
            case_results.append(_run_single_case(sp, c))

    total_cases = len(case_results)
    passed_cases = sum(1 for c in case_results if c.passed)
    failed_cases = total_cases - passed_cases
    total_asserts = sum(len(c.assertions) for c in case_results)
    failed_asserts = sum(sum(1 for a in c.assertions if not a.passed) for c in case_results)

    return SheetTestSuiteReport(
        ok=(total_cases > 0 and failed_cases == 0),
        total_cases=total_cases,
        passed_cases=passed_cases,
        failed_cases=failed_cases,
        total_assertions=total_asserts,
        failed_assertions=failed_asserts,
        elapsed_ms=round((time.perf_counter() - t0) * 1000.0, 2),
        cases=case_results,
    )


def format_sheet_tests_text(report: SheetTestSuiteReport) -> str:
    status = "PASS" if report.ok else "FAIL"
    lines = [
        f"OpenMath Engineering Test Runner [{status}] "
        f"{report.passed_cases}/{report.total_cases} cases | "
        f"{report.total_assertions - report.failed_assertions}/{report.total_assertions} assertions | "
        f"{report.elapsed_ms:.1f} ms",
    ]
    for c in report.cases:
        st = "PASS" if c.passed else "FAIL"
        lines.append(f"  [{st}] {c.name} ({c.elapsed_ms:.1f} ms)")
        if c.error:
            lines.append(f"         ERROR: {c.error}")
        for a in c.assertions:
            if not a.passed:
                lines.append(f"         FAIL {a.name}: {a.message} (expected={a.expected}, actual={a.actual})")
    return "\n".join(lines)


def write_junit_xml(report: SheetTestSuiteReport, out_path: str | pathlib.Path) -> pathlib.Path:
    """Export test suite results to standard JUnit XML for CI/CD (GitLab CI, GitHub Actions, Jenkins)."""
    root = etree.Element(
        "testsuites",
        name="openmath-engineering-tests",
        tests=str(report.total_cases),
        failures=str(report.failed_cases),
        time=f"{report.elapsed_ms / 1000.0:.4f}",
    )
    suite = etree.SubElement(
        root,
        "testsuite",
        name="openmath",
        tests=str(report.total_cases),
        failures=str(report.failed_cases),
        time=f"{report.elapsed_ms / 1000.0:.4f}",
    )
    for c in report.cases:
        tc = etree.SubElement(
            suite,
            "testcase",
            classname=pathlib.Path(c.sheet_path).stem or "openmath",
            name=c.name,
            time=f"{c.elapsed_ms / 1000.0:.4f}",
        )
        if not c.passed:
            msgs: list[str] = []
            if c.error:
                msgs.append(c.error)
            for a in c.assertions:
                if not a.passed:
                    msgs.append(f"{a.name}: {a.message or f'expected {a.expected}, got {a.actual}'}")
            fail_el = etree.SubElement(tc, "failure", message=msgs[0] if msgs else "Assertion failed")
            fail_el.text = "\n".join(msgs)

    dst = pathlib.Path(out_path)
    dst.parent.mkdir(parents=True, exist_ok=True)
    xml_bytes = etree.tostring(root, xml_declaration=True, encoding="UTF-8", pretty_print=True)
    dst.write_bytes(xml_bytes)
    return dst
