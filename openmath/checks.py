"""Automatic Engineering Design Checks summary extractor (`openmath checks` / `POST /api/checks`).

Inspects an evaluated OpenMath ``Worksheet`` and extracts all normative verification checks:
1. Explicit inequality expressions (`<=`, `<`, `>=`, `>`, `≤`, `≥`)
2. Conditional verdict formulas (`if_cond(..., "OK"/"ГОДЕН", ...)`)
3. Utilization ratio outputs (`util_*`, `k_isp*`) where ``0 <= value <= 1.0``
4. Safety factor outputs (`k_safety*`, `k_def*`, `k_H*`, `k_F*`, `k_z*`, `k_sf*`, `SF*`, `FOS*`) where ``value >= 1.0``

Zero external or GPL dependencies.
"""

from __future__ import annotations

import math
import pathlib
import re
from typing import Any, Literal

from pydantic import BaseModel, Field

from openmath.batch import load_template
from openmath.engine.evaluator import evaluate_worksheet
from openmath.models import Region, Worksheet

_INEQ_RE = re.compile(r"(<=|>=|≤|≥|<|>)")
_LHS_RE = re.compile(r"^\s*([A-Za-zА-Яа-яЁё_][A-Za-zА-Яа-яЁё0-9_]*)\s*:=")

_UTIL_PREFIXES = ("util", "k_isp", "eta_load", "load_ratio")
_SAFETY_PREFIXES = (
    "k_safety",
    "k_def",
    "k_sf",
    "k_st",
    "k_z",
    "k_h",
    "k_f",
    "n_safety",
    "sf_",
    "fos",
    "safety_factor",
)
_PASS_STR_TOKENS = ("ok", "pass", "годен", "проходит", "выполнено", "обеспечена", "допустимо", "да", "true")
_FAIL_STR_TOKENS = ("fail", "не годен", "не проходит", "не выполнено", "перегруз", "превыш", "ошибка", "нет", "false")


class DesignCheck(BaseModel):
    """A single normative engineering verification check extracted from a worksheet."""

    id: str
    label: str
    expression: str
    kind: Literal["inequality", "verdict", "utilization", "safety_factor"]
    status: Literal["PASS", "FAIL"]
    value: Any = None
    display_value: str = ""
    unit: str = ""
    utilization_pct: float | None = None
    margin: float | None = None
    message: str = ""


class DesignChecksReport(BaseModel):
    """Structured summary table of all normative Design Checks in a calculation sheet."""

    title: str = ""
    total_checks: int = 0
    passed: int = 0
    failed: int = 0
    ok: bool = True
    max_utilization_pct: float | None = None
    checks: list[DesignCheck] = Field(default_factory=list)


def _var_label(r: Region) -> str:
    if r.alias:
        return r.alias
    m = _LHS_RE.match(r.expression or "")
    if m:
        return m.group(1)
    return r.id


def _is_utilization_name(name: str) -> bool:
    low = name.strip().lower()
    return any(low == p or low.startswith(f"{p}_") or low.startswith(p) for p in _UTIL_PREFIXES)


def _is_safety_name(name: str) -> bool:
    low = name.strip().lower()
    if low in ("sf", "fos", "k_h", "k_f", "k_z", "k_def", "k_sf", "k_safety"):
        return True
    return any(low.startswith(p) for p in _SAFETY_PREFIXES)


def _classify_string_verdict(text: str) -> Literal["PASS", "FAIL"] | None:
    low = text.strip().lower()
    if not low:
        return None
    # Check FAIL tokens first because "не годен" contains "годен"
    for tok in _FAIL_STR_TOKENS:
        if tok in low:
            return "FAIL"
    for tok in _PASS_STR_TOKENS:
        if tok in low:
            return "PASS"
    return None


def _numeric_value(val: Any) -> float | None:
    if isinstance(val, bool):
        return 1.0 if val else 0.0
    if isinstance(val, (int, float)) and math.isfinite(float(val)):
        return float(val)
    return None


def extract_design_checks(
    source: Worksheet | str | pathlib.Path,
    *,
    auto_evaluate: bool = True,
) -> DesignChecksReport:
    """Evaluate (if needed) and extract all normative Design Checks from an OpenMath worksheet."""
    ws = source if isinstance(source, Worksheet) else load_template(source)
    ws_eval = evaluate_worksheet(ws) if auto_evaluate else ws

    checks: list[DesignCheck] = []
    for r in ws_eval.sorted_regions():
        if r.kind != "math" or r.result is None:
            continue
        expr = (r.expression or "").strip()
        label = _var_label(r)
        res = r.result

        # Strip optional LHS 'var :=' when scanning for inequality operators
        rhs = expr.split(":=", 1)[1].strip() if ":=" in expr else expr
        rhs_clean = rhs.rstrip("=").strip()

        # 1. Conditional verdict via if_cond(...) or explicit string verdict
        if "if_cond" in rhs_clean or isinstance(res.value, str):
            verdict_text = str(res.value if isinstance(res.value, str) else res.display_value)
            verdict = _classify_string_verdict(verdict_text)
            if verdict is not None:
                checks.append(
                    DesignCheck(
                        id=r.id,
                        label=label,
                        expression=expr,
                        kind="verdict",
                        status=verdict,
                        value=res.value,
                        display_value=res.display_value,
                        unit=res.unit,
                        message=f"Условие '{label}': {verdict_text}",
                    )
                )
                continue

        # 2. Explicit inequality expression (e.g. `sigma <= R_y` or `ok_def := delta <= delta_lim`)
        if _INEQ_RE.search(rhs_clean) and not any(op in rhs_clean for op in ("==", "!=")):
            num = _numeric_value(res.value)
            if res.ok and num is not None:
                passed = num > 0.5
                checks.append(
                    DesignCheck(
                        id=r.id,
                        label=label,
                        expression=expr,
                        kind="inequality",
                        status="PASS" if passed else "FAIL",
                        value=res.value,
                        display_value=res.display_value,
                        unit=res.unit,
                        message=f"Неравенство {rhs_clean}: {'выполнено' if passed else 'нарушено'}",
                    )
                )
                continue

        # Skip pure input definitions for ratio/safety-factor heuristics
        if r.alias_role == "input" or r.operator == "define":
            continue
        if not res.ok:
            continue

        num = _numeric_value(res.value)
        if num is None or res.unit:
            continue

        # 3. Utilization ratio (`util_* <= 1.0`)
        if _is_utilization_name(label):
            passed = 0.0 <= num <= 1.0 + 1e-9
            util_pct = round(num * 100.0, 2)
            margin = round(1.0 - num, 4)
            checks.append(
                DesignCheck(
                    id=r.id,
                    label=label,
                    expression=expr,
                    kind="utilization",
                    status="PASS" if passed else "FAIL",
                    value=num,
                    display_value=res.display_value,
                    unit="",
                    utilization_pct=util_pct,
                    margin=margin,
                    message=f"Коэффициент использования {label} = {util_pct:.1f}% ({'<= 100%' if passed else '> 100%'})",
                )
            )
            continue

        # 4. Safety factor (`k_safety >= 1.0`, `k_def >= 1.0`, `k_H >= 1.0`, etc.)
        if _is_safety_name(label):
            passed = num >= 1.0 - 1e-9
            util_pct = round(100.0 / num, 2) if num > 1e-9 else None
            margin = round(num - 1.0, 4)
            checks.append(
                DesignCheck(
                    id=r.id,
                    label=label,
                    expression=expr,
                    kind="safety_factor",
                    status="PASS" if passed else "FAIL",
                    value=num,
                    display_value=res.display_value,
                    unit="",
                    utilization_pct=util_pct,
                    margin=margin,
                    message=f"Коэффициент запаса {label} = {num:.3g} ({'>= 1.0' if passed else '< 1.0'})",
                )
            )

    passed_cnt = sum(1 for c in checks if c.status == "PASS")
    failed_cnt = len(checks) - passed_cnt
    utils = [c.utilization_pct for c in checks if c.utilization_pct is not None]
    max_util = round(max(utils), 2) if utils else None

    return DesignChecksReport(
        title=ws_eval.title or "Расчетный лист",
        total_checks=len(checks),
        passed=passed_cnt,
        failed=failed_cnt,
        ok=(failed_cnt == 0),
        max_utilization_pct=max_util,
        checks=checks,
    )


def format_design_checks_text(report: DesignChecksReport) -> str:
    """Format DesignChecksReport as a clean plain-text summary table for CLI output."""
    status_tag = "PASS" if report.ok else "FAIL"
    max_u = f" | Max utilization: {report.max_utilization_pct:.1f}%" if report.max_utilization_pct is not None else ""
    lines = [
        f"OpenMath Design Checks [{status_tag}] {report.title}",
        f"Total: {report.total_checks} | Passed: {report.passed} | Failed: {report.failed}{max_u}",
    ]
    if report.checks:
        lines.append("-" * 88)
        lines.append(f"{'Check':<18} {'Kind':<14} {'Status':<7} {'Util%':<8} {'Margin':<10} Expression")
        lines.append("-" * 88)
        for ch in report.checks:
            u_str = f"{ch.utilization_pct:.1f}%" if ch.utilization_pct is not None else "-"
            m_str = f"{ch.margin:+.3g}" if ch.margin is not None else "-"
            lines.append(f"{ch.label:<18} {ch.kind:<14} {ch.status:<7} {u_str:<8} {m_str:<10} {ch.expression}")
    return "\n".join(lines)
