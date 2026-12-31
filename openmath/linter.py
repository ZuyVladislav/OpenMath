"""Engineering calculation sheet linter (`openmath lint`) for `.omath.json` and `.mcdx` files.

Checks:
- E001_EVAL_ERROR        : Evaluation failure in a region
- E002_UNIT_ERROR        : Physical unit / dimensionality mismatch
- E003_NAN_INF           : NaN or Inf numeric result
- E004_UNDEFINED_VAR     : Reference to an undefined variable (with Levenshtein suggestion)
- W001_UNUSED_DEF        : Defined variable never used downstream and not evaluated/exported
- W002_DUPLICATE_ALIAS   : Duplicate automation alias across regions
- W003_OUT_OF_BOUNDS     : Region exceeds A4/Letter page printable area
- W004_GOST_STAMP_OVERLAP: Region overlaps the GOST 2.104 title block when gost_frame is enabled
- W005_EMPTY_MATH        : Empty math region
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
from openmath.units import KNOWN_UNIT_SYMBOLS

_IDENT_RE = re.compile(r"(?<![A-Za-zА-Яа-яЁё0-9_.])([A-Za-zА-Яа-яЁё_][A-Za-zА-Яа-яЁё0-9_]*)")
_STR_LITERAL_RE = re.compile(r"""(?:"[^"\\]*(?:\\.[^"\\]*)*"|'[^'\\]*(?:\\.[^'\\]*)*')""")
_UNDEF_ERR_RE = re.compile(
    r"(?:name\s+'([^']+)'\s+is\s+not\s+defined|undefined\s+(?:variable|symbol|name)\s*[:']?\s*([A-Za-zА-Яа-яЁё_][A-Za-zА-Яа-яЁё0-9_]*))",
    re.IGNORECASE,
)

_BUILTIN_AND_KEYWORDS: frozenset[str] = frozenset(
    {
        # Math constants & keywords
        "pi", "e", "i", "j", "inf", "nan", "true", "false", "True", "False", "None",
        "ORIGIN", "TOL", "CTOL", "PRNPRECISION",
        # Python / Mathcad program keywords
        "if", "else", "elif", "otherwise", "for", "while", "in", "return", "break", "continue",
        "and", "or", "not", "is", "lambda", "def", "pass", "try", "except", "range", "len",
        "int", "float", "str", "list", "dict", "tuple", "set", "bool", "enumerate", "zip",
        # Standard math & engineering functions
        "abs", "sign", "ceil", "floor", "round", "trunc", "mod", "min", "max", "sum", "prod",
        "sqrt", "cbrt", "exp", "log", "ln", "log10", "log2",
        "sin", "cos", "tan", "cot", "sec", "csc", "asin", "acos", "atan", "atan2",
        "sinh", "cosh", "tanh", "asinh", "acosh", "atanh",
        "Re", "Im", "arg", "conj", "angle", "hypot", "factorial", "gamma", "erf", "erfc",
        "matrix", "vector", "identity", "diag", "rows", "cols", "last", "length",
        "stack", "augment", "submatrix", "reverse", "sort", "csort", "rsort", "tr", "transpose",
        "det", "inv", "eigenvals", "eigenvecs", "lsolve", "rref", "rank", "norm", "cross", "dot",
        "mean", "median", "stdev", "Stdev", "var", "Var", "corr", "cov", "hist", "percentile",
        "linterp", "cspline", "lspline", "pspline", "interp", "linfit", "slope", "intercept",
        "polyfit", "regress", "predict", "fft", "ifft", "FFT", "IFFT", "cfft", "icfft",
        "lookup", "vlookup", "hlookup", "match", "Find", "Minimize", "Maximize", "root",
        "polyroots", "Odesolve", "rkfixed", "Rkadapt", "num2str", "str2num", "concat", "substr",
        "READEXCEL", "WRITEEXCEL", "READCSV", "WRITECSV",
        "READFILE", "WRITEFILE", "READTEXT", "WRITETEXT", "READPRN", "WRITEPRN", "APPENDPRN",
        "to", "magnitude", "units",
    }
)


def _load_extra_builtin_names() -> set[str]:
    """Collect additional engine builtin names (GOST/SP/Mathcad) without hard failure."""
    names: set[str] = set()
    try:
        from openmath.engine.builtins_mathcad import make_mathcad_builtins

        names.update(make_mathcad_builtins().keys())
    except Exception:
        pass
    try:
        from openmath.engine.gost_catalog import make_gost_builtins

        names.update(make_gost_builtins().keys())
    except Exception:
        pass
    return names


def levenshtein_distance(a: str, b: str) -> int:
    """Compute Levenshtein edit distance between two identifier strings."""
    if a == b:
        return 0
    if not a:
        return len(b)
    if not b:
        return len(a)
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, start=1):
        curr = [i] + [0] * len(b)
        for j, cb in enumerate(b, start=1):
            cost = 0 if ca == cb else 1
            curr[j] = min(prev[j] + 1, curr[j - 1] + 1, prev[j - 1] + cost)
        prev = curr
    return prev[-1]


def suggest_closest_name(target: str, candidates: set[str] | list[str]) -> str | None:
    """Suggest the closest defined variable name using Levenshtein distance."""
    if not target or not candidates:
        return None
    max_dist = max(2, len(target) // 2)
    best: tuple[int, str] | None = None
    low_target = target.lower()
    for cand in sorted(set(candidates)):
        if cand == target:
            continue
        dist = levenshtein_distance(low_target, cand.lower())
        if dist <= max_dist:
            if best is None or dist < best[0]:
                best = (dist, cand)
    return best[1] if best is not None else None


def _extract_identifiers(expr: str) -> list[str]:
    if not expr:
        return []
    cleaned = _STR_LITERAL_RE.sub(" ", expr)
    return [m.group(1) for m in _IDENT_RE.finditer(cleaned)]


def _contains_nan_or_inf(val: Any) -> bool:
    if isinstance(val, bool) or val is None:
        return False
    if isinstance(val, (int, float)):
        return math.isnan(float(val)) or math.isinf(float(val))
    if isinstance(val, (list, tuple)):
        return any(_contains_nan_or_inf(v) for v in val)
    if isinstance(val, dict):
        return any(_contains_nan_or_inf(v) for v in val.values())
    return False


def _estimate_region_height_mm(region: Region) -> float:
    if region.height is not None and region.height > 0:
        return float(region.height)
    if region.kind == "plot":
        return 65.0
    if region.kind == "table":
        return 12.0 + 7.0 * max(1, len(region.rows))
    if region.kind == "area":
        return 12.0 if region.area_collapsed else float(region.area_height_mm or 70.0)
    if region.kind == "program":
        lines = max(2, len((region.program_code or "").splitlines()))
        return 10.0 + 5.0 * lines
    if region.kind == "solve":
        return 18.0 + 6.0 * (len(region.guesses) + len(region.constraints))
    return 10.0


class LintIssue(BaseModel):
    """Single lint finding on an OpenMath calculation sheet."""

    code: str
    severity: Literal["error", "warning", "info"]
    region_id: str = ""
    page: int = 1
    message: str
    suggestion: str = ""


class LintReport(BaseModel):
    """Complete linter report for an engineering calculation worksheet."""

    source: str = ""
    title: str = ""
    ok: bool = True
    error_count: int = 0
    warning_count: int = 0
    info_count: int = 0
    region_count: int = 0
    issues: list[LintIssue] = Field(default_factory=list)


def lint_worksheet(
    worksheet: Worksheet | str | pathlib.Path,
    *,
    source: str = "",
    auto_evaluate: bool = True,
    strict: bool = False,
) -> LintReport:
    """Lint an OpenMath `.omath.json` or `.mcdx` worksheet for engineering & layout issues."""
    if isinstance(worksheet, Worksheet):
        ws = worksheet
        src_label = source or ws.title
    else:
        p = pathlib.Path(worksheet).resolve()
        ws = load_template(p)
        src_label = source or str(p)

    if auto_evaluate:
        ws = evaluate_worksheet(ws)

    known_symbols = set(_BUILTIN_AND_KEYWORDS) | set(KNOWN_UNIT_SYMBOLS) | _load_extra_builtin_names()
    regions = ws.sorted_regions()
    issues: list[LintIssue] = []

    # Track definitions (name -> first Region), usages, and aliases
    defined_order: list[tuple[str, Region]] = []
    defined_names: set[str] = set()
    used_names: set[str] = set()
    alias_first_seen: dict[str, str] = {}

    ps = ws.page_settings
    page_w = float(ps.height_mm if ps.orientation == "landscape" else ps.width_mm)
    page_h = float(ps.width_mm if ps.orientation == "landscape" else ps.height_mm)

    for region in regions:
        # 1. Duplicate alias check
        if region.alias and region.alias.strip():
            al = region.alias.strip()
            if al in alias_first_seen:
                issues.append(
                    LintIssue(
                        code="W002_DUPLICATE_ALIAS",
                        severity="warning",
                        region_id=region.id,
                        page=region.page,
                        message=f"Duplicate automation alias '{al}' (already defined on region '{alias_first_seen[al]}').",
                        suggestion="Assign a unique alias per input/output region.",
                    )
                )
            else:
                alias_first_seen[al] = region.id

        # 2. Page geometry & GOST stamp overlap checks
        est_h = _estimate_region_height_mm(region)
        right_edge = float(region.x) + float(region.width)
        bottom_edge = float(region.y) + est_h
        max_x = page_w - float(ps.margin_right_mm) + 1.5
        max_y = page_h - float(ps.margin_bottom_mm) + 1.5

        if float(region.x) < 0 or float(region.y) < 0 or right_edge > max_x or bottom_edge > max_y:
            issues.append(
                LintIssue(
                    code="W003_OUT_OF_BOUNDS",
                    severity="warning",
                    region_id=region.id,
                    page=region.page,
                    message=(
                        f"Region '{region.id}' ({region.x:.1f}..{right_edge:.1f} mm x "
                        f"{region.y:.1f}..{bottom_edge:.1f} mm) exceeds printable page bounds "
                        f"({page_w:.0f}x{page_h:.0f} mm)."
                    ),
                    suggestion="Reduce region width or move it inside page margins.",
                )
            )

        if ps.gost_frame:
            # GOST 2.104-2006 Form 2 (40 mm height on page 1), Form 2a (15 mm height on page > 1)
            stamp_top = page_h - 5.0 - (40.0 if region.page == 1 else 15.0)
            if bottom_edge > stamp_top and right_edge > 20.0:
                issues.append(
                    LintIssue(
                        code="W004_GOST_STAMP_OVERLAP",
                        severity="warning",
                        region_id=region.id,
                        page=region.page,
                        message=(
                            f"Region '{region.id}' (bottom {bottom_edge:.1f} mm) overlaps the "
                            f"GOST 2.104 title block (starts at y={stamp_top:.1f} mm)."
                        ),
                        suggestion="Move the region upward or onto the next page.",
                    )
                )

        # 3. Collect definitions and references per region kind
        local_params: set[str] = set()
        rhs_texts: list[str] = []
        defined_here: list[str] = []

        if region.kind == "math":
            expr = (region.expression or "").strip()
            if not expr:
                issues.append(
                    LintIssue(
                        code="W005_EMPTY_MATH",
                        severity="warning",
                        region_id=region.id,
                        page=region.page,
                        message=f"Math region '{region.id}' has an empty expression.",
                    )
                )
            elif ":=" in expr:
                lhs, rhs = expr.split(":=", 1)
                lhs = lhs.strip()
                rhs_texts.append(rhs)
                if "(" in lhs and lhs.endswith(")"):
                    fname = lhs.split("(", 1)[0].strip()
                    p_str = lhs.split("(", 1)[1][:-1]
                    local_params.update(p.strip() for p in p_str.split(",") if p.strip())
                    if fname:
                        defined_here.append(fname)
                elif "[" in lhs:
                    base_var = lhs.split("[", 1)[0].strip()
                    idx_part = lhs.split("[", 1)[1].rstrip("]")
                    rhs_texts.append(idx_part)
                    if base_var:
                        defined_here.append(base_var)
                else:
                    if lhs:
                        defined_here.append(lhs)
            else:
                rhs_texts.append(expr.rstrip("= "))

        elif region.kind == "table":
            if region.table_name and region.table_name.strip():
                defined_here.append(region.table_name.strip())

        elif region.kind == "plot":
            local_params.add(region.plot_var or "x")
            if region.plot_var_y:
                local_params.add(region.plot_var_y)
            rhs_texts.extend(region.plot_exprs)
            rhs_texts.extend(region.plot_secondary_exprs)
            rhs_texts.extend(region.plot_markers)
            rhs_texts.extend([region.x_min, region.x_max, region.y_min, region.y_max])

        elif region.kind == "solve":
            for gk in region.guesses.keys():
                gk_base = gk.split("(", 1)[0].split("[", 1)[0].strip()
                if gk_base:
                    local_params.add(gk_base)
            sf_nm = (region.solve_func_name or "").strip()
            is_mat_ds = bool(sf_nm and (sf_nm == "matrix" or sf_nm.startswith("matrix(")))
            if is_mat_ds:
                for sfp in region.solve_func_params:
                    for cell_nm in _extract_identifiers(sfp):
                        if cell_nm != "matrix":
                            defined_here.append(cell_nm)
            else:
                local_params.update(p.strip() for p in region.solve_func_params if p.strip())
                if sf_nm:
                    defined_here.append(sf_nm)
            solve_lhs = (
                region.solve_target
                or (region.alias if region.alias_role not in ("input", "output") else "")
                or ""
            ).strip()
            if solve_lhs:
                defined_here.append(solve_lhs)
            rhs_texts.extend(region.guesses.values())
            rhs_texts.extend(region.constraints)
            if region.objective:
                rhs_texts.append(region.objective)
            if not is_mat_ds and not (sf_nm and region.solve_func_params):
                defined_here.extend(t.strip() for t in region.targets if t.strip())

        elif region.kind == "program":
            code = region.program_code or ""
            # Collect local program assignments (x <- ..., x := ..., for x in ...)
            for line in code.splitlines():
                m_for = re.match(r"^\s*for\s+([A-Za-zА-Яа-яЁё_][A-Za-zА-Яа-яЁё0-9_]*)\s+in\b", line)
                if m_for:
                    local_params.add(m_for.group(1))
                m_ass = re.match(r"^\s*([A-Za-zА-Яа-яЁё_][A-Za-zА-Яа-яЁё0-9_]*)\s*(?:←|<-|:=|=[^=])", line)
                if m_ass:
                    local_params.add(m_ass.group(1))
            rhs_texts.append(code)
            if region.program_target and region.program_target.strip():
                pt = region.program_target.strip()
                if pt.startswith("matrix(") and pt.endswith(")"):
                    for cell_nm in _extract_identifiers(pt):
                        if cell_nm != "matrix":
                            defined_here.append(cell_nm)
                elif "(" in pt and not pt.startswith("("):
                    fn_base, fn_rest = pt.split("(", 1)
                    if fn_base.strip():
                        defined_here.append(fn_base.strip())
                    for arg_nm in _extract_identifiers(fn_rest):
                        local_params.add(arg_nm)
                elif "[" in pt:
                    arr_base, idx_rest = pt.split("[", 1)
                    arr_base_c = arr_base.strip().lstrip("(").rstrip(")")
                    if arr_base_c:
                        defined_here.append(arr_base_c)
                    rhs_texts.append(idx_rest)
                else:
                    defined_here.append(pt)

        # Record identifier references
        undef_reported_here: set[str] = set()
        for text in rhs_texts:
            for ident in _extract_identifiers(text):
                if ident in defined_names:
                    used_names.add(ident)
                elif (
                    ident not in known_symbols
                    and ident not in local_params
                    and ident not in defined_here
                    and ident not in undef_reported_here
                ):
                    # Report undefined variable only if evaluation also failed or region is math/plot/solve
                    if region.result and not region.result.ok:
                        undef_reported_here.add(ident)
                        closest = suggest_closest_name(ident, defined_names)
                        suggestion = f"Did you mean '{closest}'?" if closest else "Define this variable before using it."
                        issues.append(
                            LintIssue(
                                code="E004_UNDEFINED_VAR",
                                severity="error",
                                region_id=region.id,
                                page=region.page,
                                message=f"Undefined variable '{ident}' referenced in region '{region.id}'.",
                                suggestion=suggestion,
                            )
                        )

        # 4. Evaluation errors & NaN/Inf checks
        if region.result is not None:
            if not region.result.ok:
                err_txt = str(region.result.error or "Evaluation error")
                low_err = err_txt.lower()
                m_undef = _UNDEF_ERR_RE.search(err_txt)
                if m_undef:
                    missing_name = m_undef.group(1) or m_undef.group(2) or ""
                    if missing_name and missing_name not in undef_reported_here:
                        undef_reported_here.add(missing_name)
                        closest = suggest_closest_name(missing_name, defined_names)
                        suggestion = f"Did you mean '{closest}'?" if closest else "Define this variable before using it."
                        issues.append(
                            LintIssue(
                                code="E004_UNDEFINED_VAR",
                                severity="error",
                                region_id=region.id,
                                page=region.page,
                                message=f"Undefined variable '{missing_name}' in region '{region.id}': {err_txt}",
                                suggestion=suggestion,
                            )
                        )
                elif any(tok in low_err for tok in ("dimensionality", "cannot convert", "incompatible unit", "размерност")):
                    issues.append(
                        LintIssue(
                            code="E002_UNIT_ERROR",
                            severity="error",
                            region_id=region.id,
                            page=region.page,
                            message=f"Unit mismatch in region '{region.id}': {err_txt}",
                            suggestion="Verify physical units of operands and result_unit.",
                        )
                    )
                elif not undef_reported_here:
                    issues.append(
                        LintIssue(
                            code="E001_EVAL_ERROR",
                            severity="error",
                            region_id=region.id,
                            page=region.page,
                            message=f"Evaluation error in region '{region.id}': {err_txt}",
                        )
                    )
            else:
                if _contains_nan_or_inf(region.result.value) or _contains_nan_or_inf(region.result.solved_variables):
                    issues.append(
                        LintIssue(
                            code="E003_NAN_INF",
                            severity="error",
                            region_id=region.id,
                            page=region.page,
                            message=f"Region '{region.id}' evaluated to NaN or Inf ({region.result.display_value}).",
                            suggestion="Check for division by zero or invalid domain arguments.",
                        )
                    )

        # Register definitions after evaluating RHS (so self-reference before def is caught)
        for dname in defined_here:
            if dname not in defined_names:
                defined_names.add(dname)
                defined_order.append((dname, region))

    # 5. Unused definitions check (only bare `define` blocks not marked output and never referenced)
    for dname, reg in defined_order:
        if dname in used_names:
            continue
        if reg.alias_role == "output":
            continue
        if reg.kind == "math" and reg.operator in ("eval", "define_eval", "symbolic"):
            continue
        if reg.kind in ("program", "solve"):
            continue
        issues.append(
            LintIssue(
                code="W001_UNUSED_DEF",
                severity="warning",
                region_id=reg.id,
                page=reg.page,
                message=f"Variable '{dname}' is defined in region '{reg.id}' but never used downstream.",
                suggestion="Remove unused definition or mark it as an evaluated output.",
            )
        )

    err_cnt = sum(1 for i in issues if i.severity == "error")
    warn_cnt = sum(1 for i in issues if i.severity == "warning")
    info_cnt = sum(1 for i in issues if i.severity == "info")
    is_ok = (err_cnt == 0 and warn_cnt == 0) if strict else (err_cnt == 0)

    return LintReport(
        source=src_label,
        title=ws.title,
        ok=is_ok,
        error_count=err_cnt,
        warning_count=warn_cnt,
        info_count=info_cnt,
        region_count=len(regions),
        issues=issues,
    )


def format_lint_report_text(report: LintReport) -> str:
    """Format a LintReport as concise human-readable terminal output."""
    status = "PASS" if report.ok else "FAIL"
    lines = [
        f"OpenMath Lint [{status}] {report.title or report.source}",
        f"Regions: {report.region_count} | Errors: {report.error_count} | Warnings: {report.warning_count}",
    ]
    for issue in report.issues:
        loc = f"[p.{issue.page} {issue.region_id}]" if issue.region_id else f"[p.{issue.page}]"
        lines.append(f"  {issue.severity.upper():7s} {issue.code} {loc} {issue.message}")
        if issue.suggestion:
            lines.append(f"          hint: {issue.suggestion}")
    return "\n".join(lines)
