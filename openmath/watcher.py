"""File-watching auto-rebuild engine for OpenMath (`openmath watch <sheet> --to <out1> [--to <out2>]`).

Pure Python stdlib (0 external dependencies): monitors `.omath.json` / `.mcdx` changes by
mtime + size + SHA-256 content hash, recalculates the sheet, runs optional strict linting,
and exports to PDF, DOCX, HTML, XLSX, MCDX, LaTeX, Markdown, or JSON.
"""

from __future__ import annotations

import hashlib
import pathlib
import sys
import time
from collections.abc import Callable, Sequence
from datetime import datetime
from typing import Any

from openmath.batch import load_template
from openmath.engine.evaluator import evaluate_worksheet
from openmath.exporters.docx_exporter import export_docx
from openmath.exporters.html_exporter import export_html
from openmath.exporters.latex_exporter import export_latex
from openmath.exporters.markdown_exporter import export_markdown
from openmath.exporters.pdf_exporter import export_pdf
from openmath.exporters.xlsx_exporter import export_xlsx
from openmath.linter import lint_worksheet
from openmath.mcdx.writer import write_mcdx
from openmath.models import Worksheet


def _file_fingerprint(path: pathlib.Path) -> tuple[int, int, str]:
    st = path.stat()
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    return (st.st_mtime_ns, st.st_size, digest)


def export_sheet_to_target(ws: Worksheet, target_path: str | pathlib.Path) -> pathlib.Path:
    """Export an already-evaluated OpenMath ``Worksheet`` to ``target_path`` based on file extension."""
    out = pathlib.Path(target_path).resolve()
    out.parent.mkdir(parents=True, exist_ok=True)
    suf = out.suffix.lower()

    if suf == ".pdf":
        export_pdf(ws, out)
    elif suf == ".docx":
        export_docx(ws, out)
    elif suf in (".html", ".htm"):
        export_html(ws, out, auto_evaluate=False)
    elif suf == ".xlsx":
        export_xlsx(ws, out, auto_evaluate=False)
    elif suf == ".mcdx":
        write_mcdx(ws, out)
    elif suf == ".tex":
        export_latex(ws, out, auto_evaluate=False)
    elif suf == ".md":
        export_markdown(ws, out, auto_evaluate=False)
    elif suf == ".json":
        out.write_text(ws.to_json(indent=2), encoding="utf-8", newline="\n")
    else:
        raise ValueError(
            f"Unsupported watch target extension '{suf}'. "
            "Supported: .pdf, .docx, .html, .xlsx, .mcdx, .tex, .md, .json."
        )
    return out


def run_watch_build_once(
    sheet_path: str | pathlib.Path,
    targets: Sequence[str | pathlib.Path],
    *,
    run_lint: bool = False,
    strict_lint: bool = False,
) -> dict[str, Any]:
    """Perform a single recalculate + optional lint + multi-target export cycle."""
    t0 = time.perf_counter()
    src = pathlib.Path(sheet_path).resolve()
    ts = datetime.now().strftime("%H:%M:%S")
    result: dict[str, Any] = {
        "timestamp": ts,
        "source": str(src),
        "ok": False,
        "outputs": [],
        "lint_errors": 0,
        "lint_warnings": 0,
        "error": None,
        "elapsed_ms": 0.0,
    }
    try:
        ws_raw = load_template(src)
        ws_eval = evaluate_worksheet(ws_raw)
        if run_lint or strict_lint:
            rep = lint_worksheet(ws_eval, source=str(src), strict=strict_lint)
            result["lint_errors"] = rep.error_count
            result["lint_warnings"] = rep.warning_count
            if not rep.ok:
                result["error"] = f"Lint failed: {rep.error_count} error(s), {rep.warning_count} warning(s)"
                result["elapsed_ms"] = round((time.perf_counter() - t0) * 1000.0, 1)
                return result

        built: list[str] = []
        for target in targets:
            built_path = export_sheet_to_target(ws_eval, target)
            built.append(str(built_path))
        result["outputs"] = built
        result["ok"] = True
    except Exception as exc:
        result["error"] = str(exc)

    result["elapsed_ms"] = round((time.perf_counter() - t0) * 1000.0, 1)
    return result


def format_watch_event(event: dict[str, Any]) -> str:
    """Format a compact single-line status message for a watch rebuild cycle."""
    ts = event.get("timestamp", "--:--:--")
    ms = event.get("elapsed_ms", 0.0)
    if event.get("ok"):
        outs = event.get("outputs") or []
        names = ", ".join(pathlib.Path(p).name for p in outs) or "eval-only"
        lint_tag = f" | lint {event.get('lint_errors', 0)}E/{event.get('lint_warnings', 0)}W"
        return f"[{ts}] [OK] {names} ({ms:.1f} ms{lint_tag})"
    return f"[{ts}] [FAIL] {event.get('error')} ({ms:.1f} ms)"


def watch_worksheet(
    sheet_path: str | pathlib.Path,
    targets: Sequence[str | pathlib.Path],
    *,
    run_lint: bool = False,
    strict_lint: bool = False,
    interval: float = 0.5,
    once: bool = False,
    max_iterations: int | None = None,
    on_build: Callable[[dict[str, Any]], None] | None = None,
    quiet: bool = False,
) -> list[dict[str, Any]]:
    """Watch ``sheet_path`` for modifications and rebuild ``targets`` automatically."""
    src = pathlib.Path(sheet_path).resolve()
    if not src.is_file():
        raise FileNotFoundError(f"Worksheet file not found: {src}")

    poll_s = max(0.05, float(interval))
    events: list[dict[str, Any]] = []

    def _emit(ev: dict[str, Any]) -> None:
        events.append(ev)
        if on_build is not None:
            on_build(ev)
        elif not quiet:
            print(format_watch_event(ev), flush=True)

    last_fp = _file_fingerprint(src)
    _emit(run_watch_build_once(src, targets, run_lint=run_lint, strict_lint=strict_lint))
    if once:
        return events

    iters = 0
    try:
        while max_iterations is None or iters < max_iterations:
            time.sleep(poll_s)
            iters += 1
            if not src.is_file():
                continue
            cur_fp = _file_fingerprint(src)
            if cur_fp != last_fp:
                last_fp = cur_fp
                _emit(run_watch_build_once(src, targets, run_lint=run_lint, strict_lint=strict_lint))
    except KeyboardInterrupt:
        if not quiet:
            print("OpenMath watch stopped.", file=sys.stderr)

    return events
