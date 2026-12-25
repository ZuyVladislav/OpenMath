"""Engineering calculation project portfolio bundler (`openmath bundle <inputs...> -o <out>`).

Evaluates a collection of `.omath.json` / `.mcdx` sheets (files or directories), runs the
engineering linter, verifies SHA-256 sign-off stamps when present, and assembles a single
deliverable package (directory or `.zip`):
- `index.html`: classic monochrome business project register (OK/FAIL, lint, sign-off, key OUTs)
- `summary.xlsx`: multi-sheet business summary spreadsheet via `openmath.excel_io`
- `project_manifest.json`: machine-readable manifest with SHA-256 checksums for every sheet
- `pdfs/<sheet>.pdf` (optional with `include_pdf=True`)

Zero external or GPL dependencies.
"""

from __future__ import annotations

import hashlib
import html
import json
import pathlib
import tempfile
import zipfile
from collections.abc import Sequence
from datetime import datetime, timezone
from typing import Any

from openmath import __version__
from openmath.batch import load_template
from openmath.checks import extract_design_checks
from openmath.config import load_project_config, resolve_plugins_dir
from openmath.engine.evaluator import evaluate_worksheet
from openmath.plugins import load_plugins_from_dir
from openmath.excel_io import write_summary_xlsx
from openmath.exporters.pdf_exporter import export_pdf
from openmath.linter import lint_worksheet
from openmath.signoff import verify_worksheet

_SUPPORTED_SUFFIXES = frozenset({".json", ".mcdx"})


def collect_sheet_paths(inputs: Sequence[str | pathlib.Path]) -> list[pathlib.Path]:
    """Resolve a list of files and/or directories into a sorted list of unique `.omath.json` / `.mcdx` paths."""
    found: list[pathlib.Path] = []
    seen: set[pathlib.Path] = set()

    for raw in inputs:
        p = pathlib.Path(raw).resolve()
        if not p.exists():
            raise FileNotFoundError(f"Bundle input not found: {p}")
        if p.is_dir():
            candidates = sorted(
                list(p.glob("*.omath.json")) + list(p.glob("*.mcdx")),
                key=lambda x: x.name.lower(),
            )
            for c in candidates:
                rc = c.resolve()
                if rc not in seen:
                    seen.add(rc)
                    found.append(rc)
        else:
            if p.suffix.lower() not in _SUPPORTED_SUFFIXES:
                continue
            if p.name.lower().endswith(".sig.json"):
                continue
            if p not in seen:
                seen.add(p)
                found.append(p)

    if not found:
        raise ValueError("No .omath.json or .mcdx calculation sheets found in provided inputs.")
    return found


def _render_portfolio_html(manifest: dict[str, Any]) -> str:
    """Render a classic monochrome business HTML project register (zero fills, zero external assets)."""
    title = manifest.get("project_title") or "Реестр инженерных расчетов OpenMath"
    created = manifest.get("generated_at_utc") or ""
    sheets = manifest.get("sheets") or []
    passed = sum(1 for s in sheets if s.get("ok"))
    failed = len(sheets) - passed

    rows_html: list[str] = []
    for idx, item in enumerate(sheets, start=1):
        status = "OK" if item.get("ok") else "FAIL"
        lint_info = f"{item.get('lint_errors', 0)}E / {item.get('lint_warnings', 0)}W"
        sig_status = str(item.get("signoff_status") or "unsigned")
        sha_short = str(item.get("sha256") or "")[:12]
        dc = item.get("design_checks") or {}
        if dc.get("total_checks", 0) > 0:
            dc_cell = f"{dc.get('passed', 0)}/{dc.get('total_checks', 0)} ({'PASS' if dc.get('ok') else 'FAIL'})"
            if dc.get("max_utilization_pct") is not None:
                dc_cell += f"<br><small>max {dc['max_utilization_pct']:.1f}%</small>"
        else:
            dc_cell = "—"

        outs = item.get("outputs") or {}
        out_parts = []
        for k, v in list(outs.items())[:8]:
            disp = v.get("display") or str(v.get("value", ""))
            u = v.get("unit") or ""
            out_parts.append(f"<code>{html.escape(str(k))} = {html.escape(str(disp))}{(' ' + html.escape(str(u))) if u else ''}</code>")
        outs_cell = "<br>".join(out_parts) if out_parts else "—"

        pdf_rel = item.get("pdf_relpath")
        name_cell = f"<strong>{html.escape(str(item.get('title') or item.get('filename')))}</strong><br><small>{html.escape(str(item.get('filename')))}</small>"
        if pdf_rel:
            name_cell += f' <br><a href="{html.escape(str(pdf_rel))}">PDF</a>'

        rows_html.append(
            "<tr>"
            f"<td>{idx}</td>"
            f"<td>{name_cell}</td>"
            f"<td><strong>{status}</strong></td>"
            f"<td>{html.escape(lint_info)}</td>"
            f"<td>{dc_cell}</td>"
            f"<td>{html.escape(sig_status)}</td>"
            f"<td><code>{html.escape(sha_short)}</code></td>"
            f"<td>{outs_cell}</td>"
            "</tr>"
        )

    css = (
        "@page { size: A4 landscape; margin: 12mm; }"
        "body { font-family: 'Times New Roman', Georgia, serif; background: #ffffff; color: #000000; margin: 20px; font-size: 11pt; }"
        "h1 { font-size: 16pt; margin: 0 0 6px 0; border-bottom: 1.5px solid #000000; padding-bottom: 4px; }"
        ".meta { margin-bottom: 12px; font-size: 10pt; }"
        "table { width: 100%; border-collapse: collapse; margin-top: 8px; }"
        "th, td { border: 1px solid #000000; padding: 5px 7px; text-align: left; vertical-align: top; background: #ffffff; }"
        "th { font-weight: 700; }"
        "code { font-family: Consolas, monospace; font-size: 9.5pt; }"
        "a { color: #000000; text-decoration: underline; }"
    )

    return (
        "<!DOCTYPE html>\n"
        '<html lang="ru">\n'
        "<head>\n"
        '  <meta charset="utf-8">\n'
        f"  <title>{html.escape(str(title))}</title>\n"
        f"  <style>{css}</style>\n"
        "</head>\n"
        "<body>\n"
        f"  <h1>{html.escape(str(title))}</h1>\n"
        f'  <div class="meta">OpenMath v{html.escape(str(manifest.get("openmath_version", __version__)))} | '
        f"Сформировано: {html.escape(created)} | "
        f"Листов: <strong>{len(sheets)}</strong> (OK: {passed}, FAIL: {failed})</div>\n"
        "  <table>\n"
        "    <thead><tr>"
        "<th>№</th><th>Расчетный лист</th><th>Статус</th><th>Линт</th><th>Проверки</th><th>Подпись SHA-256</th><th>SHA-256</th><th>Ключевые результаты (OUT)</th>"
        "</tr></thead>\n"
        "    <tbody>\n      " + "\n      ".join(rows_html) + "\n    </tbody>\n"
        "  </table>\n"
        "</body>\n</html>\n"
    )


def _check_sheet_signoff(sheet_path: pathlib.Path, ws_raw: Any) -> str:
    has_embedded = bool((ws_raw.metadata or {}).get("signoff"))
    sidecar = sheet_path.with_suffix(".omath.sig.json")
    alt_sidecar = pathlib.Path(f"{sheet_path}.sig.json")
    if not has_embedded and not sidecar.is_file() and not alt_sidecar.is_file():
        return "unsigned"
    try:
        sig_arg = sidecar if sidecar.is_file() else (alt_sidecar if alt_sidecar.is_file() else None)
        rep = verify_worksheet(sheet_path, sig_path=sig_arg)
        return "verified" if rep.ok else "tampered"
    except Exception:
        return "tampered"


def _build_into_directory(
    sheet_paths: list[pathlib.Path],
    target_dir: pathlib.Path,
    *,
    include_pdf: bool,
    strict: bool,
    project_title: str,
) -> dict[str, Any]:
    target_dir.mkdir(parents=True, exist_ok=True)
    pdf_dir = target_dir / "pdfs"
    if include_pdf:
        pdf_dir.mkdir(parents=True, exist_ok=True)

    sheet_entries: list[dict[str, Any]] = []
    xlsx_summary_rows: list[dict[str, Any]] = []

    for sp in sheet_paths:
        raw_bytes = sp.read_bytes()
        sha256_hex = hashlib.sha256(raw_bytes).hexdigest()
        ws_raw = load_template(sp)
        ws_eval = evaluate_worksheet(ws_raw)
        lint_rep = lint_worksheet(ws_eval, source=str(sp), strict=strict)
        checks_rep = extract_design_checks(ws_eval, auto_evaluate=False)
        sig_status = _check_sheet_signoff(sp, ws_raw)

        eval_errors = [r.id for r in ws_eval.regions if r.result and not r.result.ok]
        outputs: dict[str, dict[str, Any]] = {}
        for r in ws_eval.sorted_regions():
            if r.kind == "math" and r.alias and r.alias_role == "output" and r.result and r.result.ok:
                outputs[r.alias] = {
                    "value": r.result.value,
                    "display": r.result.display_value,
                    "unit": r.result.unit,
                }

        pdf_rel: str | None = None
        if include_pdf:
            stem = sp.name.replace(".omath.json", "").replace(".mcdx", "").replace(".json", "")
            pdf_file = pdf_dir / f"{stem}.pdf"
            export_pdf(ws_eval, pdf_file)
            pdf_rel = f"pdfs/{pdf_file.name}"

        sheet_ok = (len(eval_errors) == 0) and lint_rep.ok and checks_rep.ok and (sig_status != "tampered")
        entry: dict[str, Any] = {
            "filename": sp.name,
            "title": ws_eval.title or sp.stem,
            "sha256": sha256_hex,
            "ok": sheet_ok,
            "eval_errors": len(eval_errors),
            "lint_errors": lint_rep.error_count,
            "lint_warnings": lint_rep.warning_count,
            "design_checks": {
                "total_checks": checks_rep.total_checks,
                "passed": checks_rep.passed,
                "failed": checks_rep.failed,
                "ok": checks_rep.ok,
                "max_utilization_pct": checks_rep.max_utilization_pct,
            },
            "signoff_status": sig_status,
            "region_count": len(ws_eval.regions),
            "outputs": outputs,
            "pdf_relpath": pdf_rel,
        }
        sheet_entries.append(entry)
        xlsx_summary_rows.append(
            {
                "variant": ws_eval.title or sp.name,
                "inputs": {
                    "Файл": sp.name,
                    "Статус": "OK" if sheet_ok else "FAIL",
                    "Ошибки_линта": lint_rep.error_count,
                    "Предупреждения": lint_rep.warning_count,
                    "Подпись": sig_status,
                    "SHA256": sha256_hex[:12],
                },
                "outputs": outputs,
            }
        )

    manifest: dict[str, Any] = {
        "schema": "openmath.project_bundle/1.0",
        "openmath_version": __version__,
        "project_title": project_title,
        "generated_at_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "strict": strict,
        "include_pdf": include_pdf,
        "sheet_count": len(sheet_entries),
        "passed_count": sum(1 for e in sheet_entries if e["ok"]),
        "failed_count": sum(1 for e in sheet_entries if not e["ok"]),
        "ok": all(e["ok"] for e in sheet_entries),
        "sheets": sheet_entries,
    }

    (target_dir / "project_manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2),
        encoding="utf-8",
        newline="\n",
    )
    (target_dir / "index.html").write_text(
        _render_portfolio_html(manifest),
        encoding="utf-8",
        newline="\n",
    )
    write_summary_xlsx(target_dir / "summary.xlsx", xlsx_summary_rows, sheet_name="ProjectSummary")
    return manifest


def build_project_bundle(
    inputs: Sequence[str | pathlib.Path],
    output_path: str | pathlib.Path,
    *,
    include_pdf: bool = False,
    strict: bool = False,
    project_title: str = "Реестр инженерных расчетов OpenMath",
) -> dict[str, Any]:
    """Assemble a calculation project bundle into either a directory or a `.zip` archive."""
    sheet_paths = collect_sheet_paths(inputs)
    out = pathlib.Path(output_path).resolve()
    cfg = load_project_config(sheet_paths[0].parent if sheet_paths else out.parent)
    pdir = resolve_plugins_dir(cfg)
    if pdir is not None:
        load_plugins_from_dir(pdir)
    eff_title = project_title
    if cfg.organization and project_title == "Реестр инженерных расчетов OpenMath":
        eff_title = f"{project_title} ({cfg.organization})"
    is_zip = out.suffix.lower() == ".zip"

    if is_zip:
        out.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(prefix="openmath_bundle_") as tmp:
            tmp_dir = pathlib.Path(tmp)
            manifest = _build_into_directory(
                sheet_paths,
                tmp_dir,
                include_pdf=include_pdf,
                strict=strict,
                project_title=eff_title,
            )
            with zipfile.ZipFile(out, "w", compression=zipfile.ZIP_DEFLATED) as zf:
                for fpath in sorted(tmp_dir.rglob("*")):
                    if fpath.is_file():
                        zf.write(fpath, fpath.relative_to(tmp_dir).as_posix())
    else:
        manifest = _build_into_directory(
            sheet_paths,
            out,
            include_pdf=include_pdf,
            strict=strict,
            project_title=eff_title,
        )

    if cfg.organization:
        manifest["organization"] = cfg.organization
    if cfg.source_path:
        manifest["config_path"] = cfg.source_path
    manifest["output_path"] = str(out)
    manifest["is_zip"] = is_zip
    return manifest
