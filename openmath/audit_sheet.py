"""Comprehensive engineering calculation quality audit (`openmath audit` & `POST /api/audit`).

Combines:
- Engineering linter (`lint_worksheet`: evaluation errors, layout bounds, overlaps, unused vars)
- Normative Design Checks (`extract_design_checks`: PASS/FAIL inequalities, utilization %, safety factors)
- Documentation completeness (title, description, explanatory text, plots/tables, GOST stamp fields)

Produces a scored verdict (`score 0..100`, `grade A/B/C/D`, `findings[]`, `recommendations[]`).
Zero external or GPL dependencies.
"""

from __future__ import annotations

import pathlib
from typing import Literal

from pydantic import BaseModel, Field

from openmath.batch import load_template
from openmath.checks import extract_design_checks
from openmath.engine.evaluator import evaluate_worksheet
from openmath.linter import lint_worksheet
from openmath.models import Worksheet


class AuditFinding(BaseModel):
    category: Literal["math", "checks", "layout", "documentation", "gost"]
    severity: Literal["error", "warning", "info"]
    code: str
    message: str


class AuditReport(BaseModel):
    ok: bool
    title: str
    score: int
    grade: Literal["A", "B", "C", "D"]
    regions_total: int
    math_errors: int
    lint_warnings: int
    checks_total: int
    checks_passed: int
    checks_failed: int
    checks_unknown: int = 0
    checks_errors: int = 0
    has_text_notes: bool
    has_visuals: bool
    gost_ready: bool
    findings: list[AuditFinding] = Field(default_factory=list)
    recommendations: list[str] = Field(default_factory=list)


def audit_worksheet(source: Worksheet | str | pathlib.Path) -> AuditReport:
    """Run a comprehensive engineering readiness audit on a calculation sheet."""
    ws_raw = source if isinstance(source, Worksheet) else load_template(source)
    ws = evaluate_worksheet(ws_raw)

    lint_rep = lint_worksheet(ws, source=ws.title or "worksheet", strict=False)
    chk_rep = extract_design_checks(ws, auto_evaluate=False)

    findings: list[AuditFinding] = []
    recommendations: list[str] = []
    score = 100

    # 1. Evaluation & layout lint issues
    math_errors = 0
    lint_warnings = 0
    for iss in lint_rep.issues:
        is_eval_err = iss.severity == "error" and "eval" in iss.code.lower()
        if iss.severity == "error":
            math_errors += 1
            score -= 25
            findings.append(
                AuditFinding(
                    category="math" if is_eval_err else "layout",
                    severity="error",
                    code=iss.code,
                    message=iss.message,
                )
            )
        else:
            lint_warnings += 1
            score -= 5
            findings.append(
                AuditFinding(
                    category="layout",
                    severity="warning",
                    code=iss.code,
                    message=iss.message,
                )
            )

    if math_errors > 0:
        recommendations.append("Исправьте ошибки вычислений и несоответствия физических размерностей Pint.")
    if lint_warnings > 0:
        recommendations.append("Устраните предупреждения верстки / неиспользуемые переменные (см. `openmath lint --strict`).")

    # 2. Normative design checks
    if chk_rep.failed > 0:
        score -= min(35, 15 * chk_rep.failed)
        findings.append(
            AuditFinding(
                category="checks",
                severity="error",
                code="DESIGN_CHECKS_FAILED",
                message=f"Провалено {chk_rep.failed} из {chk_rep.total_checks} нормативных проверок запаса.",
            )
        )
        recommendations.append("Пересмотрите сечения/материалы: часть нормативных неравенств или коэффициентов запаса не выполнена.")
    if chk_rep.errors > 0:
        score -= min(35, 15 * chk_rep.errors)
        findings.append(
            AuditFinding(
                category="checks",
                severity="error",
                code="DESIGN_CHECKS_ERROR",
                message=f"{chk_rep.errors} нормативных проверок завершились ошибкой вычисления.",
            )
        )
        recommendations.append("Устраните ошибки в выражениях нормативных проверок.")
    if chk_rep.unknown > 0:
        score -= min(16, 8 * chk_rep.unknown)
        findings.append(
            AuditFinding(
                category="checks",
                severity="warning",
                code="DESIGN_CHECKS_UNKNOWN",
                message=f"{chk_rep.unknown} текстовых заключений не распознаны (статус UNKNOWN — не засчитаны как PASS).",
            )
        )
        recommendations.append("Замените неоднозначные текстовые вердикты на явные числовые проверки или стандартные статусы PASS/FAIL.")
    if chk_rep.passed == 0 and chk_rep.failed == 0 and chk_rep.errors == 0:
        score -= 8
        findings.append(
            AuditFinding(
                category="checks",
                severity="info",
                code="NO_DESIGN_CHECKS",
                message="На листе не обнаружено подтвержденных проверочных неравенств (<=, >=) или коэффициентов запаса.",
            )
        )
        recommendations.append("Добавьте явную проверку прочности/запаса (например `ok_check := sigma <= R_y` или `k_safety := R_y / sigma`).")

    # 3. Documentation, visuals & explanatory structure
    text_regions = [r for r in ws.regions if r.kind == "text" and (r.text or "").strip()]
    has_text_notes = len(text_regions) > 0
    has_visuals = any(r.kind in ("plot", "table") for r in ws.regions)

    if not (ws.title or "").strip():
        score -= 5
        findings.append(AuditFinding(category="documentation", severity="warning", code="MISSING_TITLE", message="Не указано название расчета."))
    if not (ws.description or "").strip():
        score -= 4
        findings.append(AuditFinding(category="documentation", severity="info", code="MISSING_DESC", message="Отсутствует краткое описание расчета."))
        recommendations.append("Заполните поле описания расчета (description) для автоматического формирования аннотации и реестра.")
    if not has_text_notes:
        score -= 6
        findings.append(AuditFinding(category="documentation", severity="warning", code="NO_TEXT_SECTIONS", message="Отсутствуют текстовые заголовки и пояснения к формулам."))
        recommendations.append("Разбейте расчет на пронумерованные разделы с текстовыми пояснениями.")
    if not has_visuals:
        score -= 4
        findings.append(AuditFinding(category="documentation", severity="info", code="NO_PLOTS_OR_TABLES", message="На листе нет графиков или сводных таблиц."))

    # 4. GOST stamp / report settings readiness
    ps = ws.page_settings
    stamp = ps.gost_stamp
    gost_ready = bool(
        (stamp.title or ws.title or "").strip()
        and (stamp.author or ws.author or "").strip()
        and (stamp.document_code or "").strip()
    )
    if not gost_ready:
        score -= 5
        findings.append(
            AuditFinding(
                category="gost",
                severity="info",
                code="INCOMPLETE_GOST_STAMP",
                message="Штамп ГОСТ заполнен не полностью (рекомендуется указать автора, наименование и шифр документа).",
            )
        )
        recommendations.append("Заполните шифр документа и автора в `page_settings.gost_stamp` перед экспортом в PDF/DOCX.")

    score = max(0, min(100, int(score)))
    checks_blocking = chk_rep.failed > 0 or chk_rep.errors > 0
    if score >= 90 and math_errors == 0 and not checks_blocking and chk_rep.unknown == 0:
        grade: Literal["A", "B", "C", "D"] = "A"
    elif score >= 75 and math_errors == 0 and not checks_blocking:
        grade = "B"
    elif score >= 55:
        grade = "C"
    else:
        grade = "D"

    ok = math_errors == 0 and not checks_blocking
    return AuditReport(
        ok=ok,
        title=ws.title or "Без названия",
        score=score,
        grade=grade,
        regions_total=len(ws.regions),
        math_errors=math_errors,
        lint_warnings=lint_warnings,
        checks_total=chk_rep.total_checks,
        checks_passed=chk_rep.passed,
        checks_failed=chk_rep.failed,
        checks_unknown=chk_rep.unknown,
        checks_errors=chk_rep.errors,
        has_text_notes=has_text_notes,
        has_visuals=has_visuals,
        gost_ready=gost_ready,
        findings=findings,
        recommendations=recommendations,
    )


def format_audit_text(report: AuditReport) -> str:
    """Render a concise engineering audit summary for CLI `openmath audit`."""
    status = "PASS" if report.ok else "FAIL"
    lines = [
        f"OpenMath Audit [{status}] Grade {report.grade} ({report.score}/100) — {report.title}",
        "-" * 78,
        f"Regions: {report.regions_total} | Math errors: {report.math_errors} | Lint warnings: {report.lint_warnings}",
        f"Design checks: {report.checks_passed}/{report.checks_total} passed (failed: {report.checks_failed})",
        f"Documentation: text={'yes' if report.has_text_notes else 'no'}, visuals={'yes' if report.has_visuals else 'no'}, gost_stamp={'ready' if report.gost_ready else 'incomplete'}",
    ]
    if report.findings:
        lines.append("Findings:")
        for f in report.findings:
            lines.append(f"  [{f.severity.upper():<7s}] ({f.category}) {f.code}: {f.message}")
    if report.recommendations:
        lines.append("Recommendations:")
        for idx, rec in enumerate(report.recommendations, start=1):
            lines.append(f"  {idx}. {rec}")
    return "\n".join(lines)
