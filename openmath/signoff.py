"""Canonical SHA-256 engineering integrity sign-off & verification (`openmath sign` / `openmath verify`).

Uses only Python standard library (`hashlib`, `json`, `datetime`) — zero external or GPL dependencies.
Detects any tampering with formulas, input values, or cached numeric results in `.omath.json` / `.mcdx`
worksheets for technical review and regulatory sign-off (нормоконтроль / экспертиза).
"""

from __future__ import annotations

import copy
import datetime as dt
import hashlib
import json
import math
import pathlib
from typing import Any

from pydantic import BaseModel, Field

from openmath.batch import load_template
from openmath.engine.evaluator import evaluate_worksheet
from openmath.linter import lint_worksheet
from openmath.models import Worksheet

SIGNOFF_SCHEMA_VERSION = "openmath-signoff/1.0"


class SignoffStamp(BaseModel):
    """Canonical SHA-256 integrity stamp for an engineering calculation sheet."""

    schema_version: str = SIGNOFF_SCHEMA_VERSION
    algorithm: str = "SHA-256"
    author: str
    role: str = "Инженер-расчетчик"
    comment: str = ""
    signed_at_utc: str
    source_file: str = ""
    formulas_sha256: str
    inputs_sha256: str
    results_sha256: str
    combined_sha256: str


class VerifyReport(BaseModel):
    """Verification outcome returned by `verify_worksheet`."""

    ok: bool
    source: str = ""
    stamp_source: str = ""
    stamp: SignoffStamp | None = None
    formulas_match: bool = False
    inputs_match: bool = False
    results_match: bool = False
    recalculation_match: bool = False
    combined_match: bool = False
    issues: list[str] = Field(default_factory=list)
    computed_hashes: dict[str, str] = Field(default_factory=dict)


def _canonical_json_bytes(obj: Any) -> bytes:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")


def _sha256_hex(obj: Any) -> str:
    return hashlib.sha256(_canonical_json_bytes(obj)).hexdigest()


def _normalize_scalar_for_hash(val: Any) -> Any:
    if isinstance(val, bool) or val is None:
        return val
    if isinstance(val, (int, float)):
        f = float(val)
        if not math.isfinite(f):
            return str(f)
        # Round to 10 significant digits to stay invariant across JSON round-trip formatting
        return float(f"{f:.10g}")
    if isinstance(val, list):
        return [_normalize_scalar_for_hash(v) for v in val]
    if isinstance(val, dict):
        return {str(k): _normalize_scalar_for_hash(v) for k, v in sorted(val.items())}
    return str(val)


def compute_worksheet_canonical_hashes(worksheet: Worksheet) -> dict[str, str]:
    """Compute canonical SHA-256 digests over formulas, inputs, and evaluated results."""
    formulas_payload: list[dict[str, Any]] = []
    inputs_payload: list[dict[str, Any]] = []
    results_payload: list[dict[str, Any]] = []

    for r in worksheet.sorted_regions():
        if r.kind == "math":
            formulas_payload.append(
                {
                    "id": r.id,
                    "kind": r.kind,
                    "expression": " ".join((r.expression or "").split()),
                    "operator": r.operator,
                    "result_unit": (r.result_unit or "").strip(),
                    "alias": r.alias or "",
                    "alias_role": r.alias_role or "",
                }
            )
            if r.alias_role == "input" or r.operator == "define":
                inputs_payload.append(
                    {
                        "id": r.id,
                        "alias": r.alias or "",
                        "expression": " ".join((r.expression or "").split()),
                    }
                )
        elif r.kind == "table":
            formulas_payload.append(
                {
                    "id": r.id,
                    "kind": r.kind,
                    "table_name": r.table_name,
                    "headers": r.headers,
                    "column_units": r.column_units,
                    "rows": r.rows,
                }
            )
            inputs_payload.append(
                {
                    "id": r.id,
                    "table_name": r.table_name,
                    "rows": r.rows,
                }
            )
        elif r.kind == "solve":
            formulas_payload.append(
                {
                    "id": r.id,
                    "kind": r.kind,
                    "solve_mode": r.solve_mode,
                    "guesses": r.guesses,
                    "constraints": r.constraints,
                    "objective": r.objective,
                    "targets": r.targets,
                    "target_units": r.target_units,
                }
            )
        elif r.kind == "program":
            formulas_payload.append(
                {
                    "id": r.id,
                    "kind": r.kind,
                    "program_lang": r.program_lang,
                    "program_target": r.program_target,
                    "program_code": r.program_code,
                    "program_result_unit": r.program_result_unit,
                }
            )
        elif r.kind == "plot":
            formulas_payload.append(
                {
                    "id": r.id,
                    "kind": r.kind,
                    "plot_type": r.plot_type,
                    "plot_exprs": r.plot_exprs,
                    "plot_var": r.plot_var,
                    "x_min": r.x_min,
                    "x_max": r.x_max,
                }
            )

        if r.kind in ("math", "solve", "program"):
            res = r.result
            results_payload.append(
                {
                    "id": r.id,
                    "ok": bool(res.ok) if res is not None else None,
                    "value": _normalize_scalar_for_hash(res.value) if res is not None else None,
                    "unit": (res.unit or "").strip() if res is not None else "",
                    "solved_variables": (
                        _normalize_scalar_for_hash(res.solved_variables)
                        if (res is not None and res.solved_variables)
                        else None
                    ),
                }
            )

    formulas_h = _sha256_hex(formulas_payload)
    inputs_h = _sha256_hex(inputs_payload)
    results_h = _sha256_hex(results_payload)
    combined_h = _sha256_hex(
        {
            "schema_version": SIGNOFF_SCHEMA_VERSION,
            "title": worksheet.title,
            "origin": worksheet.page_settings.origin,
            "formulas_sha256": formulas_h,
            "inputs_sha256": inputs_h,
            "results_sha256": results_h,
        }
    )
    return {
        "formulas_sha256": formulas_h,
        "inputs_sha256": inputs_h,
        "results_sha256": results_h,
        "combined_sha256": combined_h,
    }


def default_sidecar_sig_path(sheet_path: str | pathlib.Path) -> pathlib.Path:
    """Return standard sidecar signature path `<sheet>.omath.sig.json`."""
    p = pathlib.Path(sheet_path).resolve()
    name = p.name
    if name.endswith(".omath.json"):
        base = name[: -len(".omath.json")]
    else:
        base = p.stem
    return p.parent / f"{base}.omath.sig.json"


def sign_worksheet(
    source: Worksheet | str | pathlib.Path,
    *,
    author: str,
    role: str = "Инженер-расчетчик",
    comment: str = "",
    embed: bool = True,
    save_sheet: bool = False,
    sidecar_path: str | pathlib.Path | None = None,
    write_sidecar: bool = True,
) -> tuple[Worksheet, SignoffStamp, pathlib.Path | None]:
    """Evaluate a worksheet and produce a canonical SHA-256 SignoffStamp.

    Supports both embedded `worksheet.metadata["signoff"]` and sidecar `.omath.sig.json`.
    """
    src_path: pathlib.Path | None = None
    if isinstance(source, Worksheet):
        ws = copy.deepcopy(source)
        src_name = ws.title
    else:
        src_path = pathlib.Path(source).resolve()
        ws = load_template(src_path)
        src_name = src_path.name

    ws_eval = evaluate_worksheet(ws)
    hashes = compute_worksheet_canonical_hashes(ws_eval)
    stamp = SignoffStamp(
        author=author.strip() or ws_eval.author or "Unknown Author",
        role=role.strip() or "Инженер-расчетчик",
        comment=comment.strip(),
        signed_at_utc=dt.datetime.now(dt.timezone.utc).replace(microsecond=0).isoformat(),
        source_file=src_name,
        **hashes,
    )

    if embed:
        ws_eval.metadata = dict(ws_eval.metadata or {})
        ws_eval.metadata["signoff"] = stamp.model_dump()
        if save_sheet and src_path is not None and src_path.suffix.lower() == ".json":
            src_path.write_text(ws_eval.to_json(indent=2), encoding="utf-8")

    sig_written: pathlib.Path | None = None
    if write_sidecar:
        target_sig = (
            pathlib.Path(sidecar_path).resolve()
            if sidecar_path is not None
            else (default_sidecar_sig_path(src_path) if src_path is not None else None)
        )
        if target_sig is not None:
            target_sig.parent.mkdir(parents=True, exist_ok=True)
            target_sig.write_text(stamp.model_dump_json(indent=2) + "\n", encoding="utf-8")
            sig_written = target_sig

    return ws_eval, stamp, sig_written


def verify_worksheet(
    source: Worksheet | str | pathlib.Path,
    *,
    sig_path: str | pathlib.Path | None = None,
    strict: bool = False,
) -> VerifyReport:
    """Verify integrity of a signed worksheet against its embedded or sidecar SHA-256 stamp.

    Detects:
    - Formula or structure modification (`FORMULAS_MODIFIED`)
    - Input value modification (`INPUTS_MODIFIED`)
    - Manual tampering with stored cached results (`RESULTS_MODIFIED`)
    - Divergence between freshly recalculated results and the signed stamp (`RECALC_MISMATCH`)
    """
    src_path: pathlib.Path | None = None
    if isinstance(source, Worksheet):
        ws_loaded = copy.deepcopy(source)
        src_label = ws_loaded.title
    else:
        src_path = pathlib.Path(source).resolve()
        ws_loaded = load_template(src_path)
        src_label = str(src_path)

    stamp: SignoffStamp | None = None
    stamp_source = ""

    # 1. Explicit sig_path -> 2. default sidecar -> 3. embedded metadata.signoff
    if sig_path is not None:
        sp = pathlib.Path(sig_path).resolve()
        if not sp.is_file():
            return VerifyReport(ok=False, source=src_label, issues=[f"Signature file not found: {sp}"])
        stamp = SignoffStamp.model_validate_json(sp.read_text(encoding="utf-8"))
        stamp_source = str(sp)
    elif src_path is not None and default_sidecar_sig_path(src_path).is_file():
        sp = default_sidecar_sig_path(src_path)
        stamp = SignoffStamp.model_validate_json(sp.read_text(encoding="utf-8"))
        stamp_source = str(sp)
    elif isinstance(ws_loaded.metadata, dict) and ws_loaded.metadata.get("signoff"):
        stamp = SignoffStamp.model_validate(ws_loaded.metadata["signoff"])
        stamp_source = "metadata.signoff"

    if stamp is None:
        return VerifyReport(
            ok=False,
            source=src_label,
            issues=["No sign-off stamp found (expected sidecar .omath.sig.json or metadata.signoff)."],
        )

    # Check stored sheet hashes (if results are already present in the file)
    has_stored_results = any(
        r.kind in ("math", "solve", "program") and r.result is not None for r in ws_loaded.regions
    )
    stored_hashes = compute_worksheet_canonical_hashes(ws_loaded) if has_stored_results else None

    # Always recalculate freshly to verify mathematical reproducibility
    ws_recalc = evaluate_worksheet(copy.deepcopy(ws_loaded))
    recalc_hashes = compute_worksheet_canonical_hashes(ws_recalc)

    formulas_match = recalc_hashes["formulas_sha256"] == stamp.formulas_sha256
    inputs_match = recalc_hashes["inputs_sha256"] == stamp.inputs_sha256
    recalc_match = recalc_hashes["results_sha256"] == stamp.results_sha256
    results_match = (
        stored_hashes["results_sha256"] == stamp.results_sha256
        if stored_hashes is not None
        else recalc_match
    )
    combined_match = recalc_hashes["combined_sha256"] == stamp.combined_sha256

    issues: list[str] = []
    if not formulas_match:
        issues.append("FORMULAS_MODIFIED: Worksheet formulas or structure differ from signed stamp.")
    if not inputs_match:
        issues.append("INPUTS_MODIFIED: Input parameter values differ from signed stamp.")
    if not results_match:
        issues.append("RESULTS_MODIFIED: Stored cached results in file were tampered with.")
    if not recalc_match:
        issues.append("RECALC_MISMATCH: Freshly recalculated results do not match signed stamp.")
    if not combined_match and not issues:
        issues.append("COMBINED_HASH_MISMATCH: Worksheet metadata (title/origin) differs from signed stamp.")

    if strict:
        lint_rep = lint_worksheet(ws_recalc, auto_evaluate=False, strict=False)
        if not lint_rep.ok:
            issues.append(f"STRICT_LINT_FAILED: Worksheet has {lint_rep.error_count} lint error(s).")

    return VerifyReport(
        ok=len(issues) == 0,
        source=src_label,
        stamp_source=stamp_source,
        stamp=stamp,
        formulas_match=formulas_match,
        inputs_match=inputs_match,
        results_match=results_match,
        recalculation_match=recalc_match,
        combined_match=combined_match,
        issues=issues,
        computed_hashes=recalc_hashes,
    )


def format_verify_report_text(report: VerifyReport) -> str:
    """Format VerifyReport for CLI terminal display."""
    status = "VALID" if report.ok else "INVALID"
    lines = [f"OpenMath Sign-Off Verify [{status}] {report.source}"]
    if report.stamp:
        lines.append(
            f"  Signed by : {report.stamp.author} ({report.stamp.role}) at {report.stamp.signed_at_utc}"
        )
        lines.append(f"  Stamp     : {report.stamp_source}")
        lines.append(f"  SHA-256   : {report.stamp.combined_sha256}")
    lines.append(
        f"  Checks    : formulas={report.formulas_match}, inputs={report.inputs_match}, "
        f"results={report.results_match}, recalc={report.recalculation_match}"
    )
    for issue in report.issues:
        lines.append(f"  ISSUE     : {issue}")
    return "\n".join(lines)


def sha256_barcode_bits(hex_digest: str, *, max_bytes: int = 16) -> list[int]:
    """Deterministically encode a SHA-256 hex digest into a monochrome 1D barcode bit sequence (pure Python)."""
    clean = "".join(ch for ch in (hex_digest or "").lower() if ch in "0123456789abcdef")
    if len(clean) < 2:
        clean = "00" * max_bytes
    raw = bytes.fromhex(clean[: max_bytes * 2])
    # Start guard `10110`, payload bits with 1-bit parity per byte, stop guard `1101`
    bits: list[int] = [1, 0, 1, 1, 0]
    for b in raw:
        ones = 0
        for shift in range(7, -1, -1):
            bit = (b >> shift) & 1
            bits.append(bit)
            ones += bit
        bits.append(1 if (ones % 2 == 0) else 0)
    bits.extend([1, 1, 0, 1])
    return bits


def build_integrity_stamp_summary(worksheet: Worksheet) -> dict[str, Any]:
    """Compute SHA-256 integrity hashes, Design Checks status, and Audit Grade for signed PDF/HTML reports."""
    # Lazy imports avoid circular dependency chains (exporters <-> audit_sheet <-> batch)
    from openmath.audit_sheet import audit_worksheet
    from openmath.checks import extract_design_checks

    hashes = compute_worksheet_canonical_hashes(worksheet)
    checks_rep = extract_design_checks(worksheet, auto_evaluate=False)
    audit_rep = audit_worksheet(worksheet)

    now_utc = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    author = (worksheet.author or worksheet.page_settings.gost_stamp.author or "").strip()
    return {
        "combined_sha256": hashes["combined_sha256"],
        "formulas_sha256": hashes["formulas_sha256"],
        "inputs_sha256": hashes["inputs_sha256"],
        "results_sha256": hashes["results_sha256"],
        "signed_at_utc": now_utc,
        "author": author,
        "checks_total": checks_rep.total_checks,
        "checks_passed": checks_rep.passed,
        "checks_failed": checks_rep.failed,
        "checks_ok": checks_rep.ok,
        "audit_grade": audit_rep.grade,
        "audit_score": audit_rep.score,
    }
