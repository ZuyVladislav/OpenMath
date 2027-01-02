"""Command-line interface (`openmath`) for evaluation, .mcdx conversion, export, batch generation, and web server."""

from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
import json
import pathlib
import sys
import time
from typing import Any

from openmath import __version__
from openmath.audit_sheet import audit_worksheet, format_audit_text
from openmath.batch import batch_variants, load_template
from openmath.cad.cli import handle_cad_command, register_cad_subparser
from openmath.cad.openscad_bridge import generate_openscad_from_worksheet
from openmath.checks import extract_design_checks, format_design_checks_text
from openmath.ci_templates import CI_PROVIDERS, generate_ci_config
from openmath.config import init_project_config
from openmath.diff import diff_to_html, diff_to_markdown, diff_to_pdf, diff_worksheets, format_diff_text
from openmath.doctor import format_doctor_text, run_doctor
from openmath.engine.evaluator import evaluate_worksheet
from openmath.excel_io import load_variants_file
from openmath.exporters.bom_exporter import export_bom, extract_bom
from openmath.exporters.docx_exporter import export_docx
from openmath.exporters.gallery_exporter import build_gallery_html
from openmath.exporters.html_exporter import export_html
from openmath.exporters.ipynb_exporter import export_ipynb
from openmath.exporters.latex_exporter import LATEX_TEMPLATES, export_latex
from openmath.exporters.markdown_exporter import export_markdown
from openmath.exporters.matlab_exporter import export_matlab
from openmath.exporters.pdf_exporter import export_pdf
from openmath.exporters.python_exporter import export_python
from openmath.exporters.xlsx_exporter import export_xlsx
from openmath.handbook_gen import (
    collect_handbook_sections,
    generate_function_reference_markdown,
    write_function_reference,
)
from openmath.importers.csv_reader import read_csv
from openmath.importers.matlab_reader import read_matlab
from openmath.importers.smath_reader import read_smath
from openmath.importers.xlsx_reader import read_xlsx
from openmath.linter import format_lint_report_text, lint_worksheet
from openmath.mcdx.reader import inspect_mcdx
from openmath.mcdx.validator import validate_mcdx_archive
from openmath.mcdx.writer import write_mcdx
from openmath.xmcd.reader import read_xmcd
from openmath.optimize_sheet import (
    OptimizeConstraintSpec,
    optimize_worksheet,
    parse_cli_var_spec,
)
from openmath.plugins import (
    format_plugins_table,
    list_plugins,
    load_entry_point_plugins,
    load_plugins_from_dir,
)
from openmath.portfolio import build_project_bundle
from openmath.sbom import format_sbom_summary_text, generate_sbom, summarize_sbom
from openmath.scaffold import SCAFFOLD_CATALOG, list_scaffold_templates, scaffold_project
from openmath.sdk import import_jupyter_notebook
from openmath.sheet_tester import format_sheet_tests_text, run_sheet_tests, write_junit_xml
from openmath.signoff import format_verify_report_text, sign_worksheet, verify_worksheet
from openmath.unit_converter import convert_unit_expression, get_units_catalog
from openmath.verification import (
    format_verification_text,
    run_verification_benchmarks,
    write_verification_book_doc,
)
from openmath.watcher import watch_worksheet

_CONVERT_DIR_EXTS = (".mcdx", ".xmcd", ".sm", ".m", ".xlsx", ".ipynb", ".csv", ".tsv", ".omath.json")
_CONVERT_DIR_TARGET_EXT: dict[str, str] = {
    "omath": ".omath.json",
    "pdf": ".pdf",
    "docx": ".docx",
    "html": ".html",
    "mcdx": ".mcdx",
    "ipynb": ".ipynb",
}


def _load_any_supported_sheet(in_path: pathlib.Path) -> Any:
    in_suf = in_path.suffix.lower()
    if in_suf == ".xmcd":
        return read_xmcd(in_path)
    if in_suf == ".ipynb":
        return import_jupyter_notebook(in_path)
    if in_suf == ".sm":
        return read_smath(in_path)
    if in_suf == ".m":
        return read_matlab(in_path)
    if in_suf == ".xlsx":
        return read_xlsx(in_path)
    if in_suf in (".csv", ".tsv"):
        return read_csv(in_path)
    return load_template(in_path)


def _strip_sheet_suffix(rel_path: pathlib.Path) -> pathlib.Path:
    name = rel_path.name
    if name.lower().endswith(".omath.json"):
        return rel_path.with_name(name[:-11])
    return rel_path.with_suffix("")


def convert_directory(
    src_dir: str | pathlib.Path,
    out_dir: str | pathlib.Path,
    *,
    to_format: str = "omath",
    workers: int = 1,
) -> dict[str, Any]:
    """Recursively batch-convert a directory of engineering calculation/data files into target format."""
    t0 = time.perf_counter()
    src_root = pathlib.Path(src_dir).resolve()
    out_root = pathlib.Path(out_dir).resolve()
    if not src_root.is_dir():
        raise FileNotFoundError(f"Source directory not found: {src_root}")

    fmt = (to_format or "omath").strip().lower()
    if fmt not in _CONVERT_DIR_TARGET_EXT:
        raise ValueError(
            f"Unsupported target format '{to_format}'. Expected one of: {', '.join(_CONVERT_DIR_TARGET_EXT)}."
        )
    target_ext = _CONVERT_DIR_TARGET_EXT[fmt]

    sources: list[pathlib.Path] = []
    for p in sorted(src_root.rglob("*")):
        if not p.is_file():
            continue
        low = p.name.lower()
        if low.endswith(".omath.test.json"):
            continue
        if any(low.endswith(ext) for ext in _CONVERT_DIR_EXTS):
            sources.append(p)

    out_root.mkdir(parents=True, exist_ok=True)

    def _convert_one(src_path: pathlib.Path) -> dict[str, Any]:
        rel = src_path.relative_to(src_root)
        stem_rel = _strip_sheet_suffix(rel)
        dst = out_root / f"{stem_rel.as_posix()}{target_ext}"
        t_item = time.perf_counter()
        try:
            ws = evaluate_worksheet(_load_any_supported_sheet(src_path))
            dst.parent.mkdir(parents=True, exist_ok=True)
            if fmt == "omath":
                dst.write_text(ws.to_json(indent=2), encoding="utf-8", newline="\n")
            elif fmt == "pdf":
                export_pdf(ws, dst)
            elif fmt == "docx":
                export_docx(ws, dst)
            elif fmt == "html":
                export_html(ws, dst)
            elif fmt == "mcdx":
                write_mcdx(ws, dst)
            elif fmt == "ipynb":
                export_ipynb(ws, dst, auto_evaluate=False)
            return {
                "source": rel.as_posix(),
                "output": dst.relative_to(out_root).as_posix(),
                "ok": True,
                "error": "",
                "elapsed_ms": round((time.perf_counter() - t_item) * 1000.0, 2),
            }
        except Exception as exc:
            return {
                "source": rel.as_posix(),
                "output": "",
                "ok": False,
                "error": str(exc),
                "elapsed_ms": round((time.perf_counter() - t_item) * 1000.0, 2),
            }

    n_workers = max(1, int(workers))
    items: list[dict[str, Any]] = []
    if n_workers == 1 or len(sources) <= 1:
        items = [_convert_one(s) for s in sources]
    else:
        with ThreadPoolExecutor(max_workers=n_workers) as pool:
            futs = [pool.submit(_convert_one, s) for s in sources]
            for fut in as_completed(futs):
                items.append(fut.result())
        items.sort(key=lambda r: r["source"])

    converted_n = sum(1 for it in items if it["ok"])
    failed_n = len(items) - converted_n
    elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 2)
    return {
        "source_dir": str(src_root),
        "output_dir": str(out_root),
        "target_format": fmt,
        "workers": n_workers,
        "total": len(items),
        "converted": converted_n,
        "failed": failed_n,
        "elapsed_ms": elapsed_ms,
        "files": items,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="openmath",
        description="OpenMath — Open Source engineering calculation notebook & .mcdx engine",
    )
    parser.add_argument(
        "-V",
        "--version",
        action="version",
        version=f"openmath {__version__}",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    # serve
    p_serve = sub.add_parser("serve", help="Start the OpenMath web server and API")
    p_serve.add_argument("--host", default="127.0.0.1")
    p_serve.add_argument("--port", type=int, default=8000)

    # eval
    p_eval = sub.add_parser("eval", help="Evaluate an .omath.json or .mcdx file and print results")
    p_eval.add_argument("input", help="Path to .omath.json or .mcdx")
    p_eval.add_argument("-o", "--output", help="Save evaluated .omath.json")

    # inspect-mcdx
    p_insp = sub.add_parser("inspect-mcdx", help="Inspect and validate a Mathcad Prime .mcdx archive")
    p_insp.add_argument("mcdx_path", help="Path to .mcdx")
    p_insp.add_argument("--validate", action="store_true", help="Run XSD/OPC validation")

    # export
    p_exp = sub.add_parser("export", help="Export an .omath.json or .mcdx sheet to .mcdx/.pdf/.docx/.xlsx/.ipynb/.tex/.md/.html/.py/.m/.omath.json")
    p_exp.add_argument("input", help="Input .omath.json or .mcdx")
    p_exp.add_argument("-o", "--output", required=True, help="Output file path (.mcdx, .pdf, .docx, .xlsx, .ipynb, .tex, .md, .html, .py, .m, .json)")
    p_exp.add_argument(
        "--latex-template",
        dest="latex_template",
        default="article",
        choices=LATEX_TEMPLATES,
        help="LaTeX publication template when exporting to .tex: article, gost, ieee (default: article)",
    )
    p_exp.add_argument(
        "--signed",
        action="store_true",
        help="Append monochrome SHA-256 integrity & verification barcode stamp to exported .pdf or .html",
    )

    # convert
    p_conv = sub.add_parser(
        "convert",
        help="Convert .mcdx, .omath.json, SMath .sm, MATLAB .m, Excel .xlsx, CSV/TSV, or Jupyter .ipynb into .omath.json, .mcdx, .pdf, .docx, .xlsx, .ipynb, .tex, .md, .html, .py, .m, or .scad",
    )
    p_conv.add_argument("input", help="Input .omath.json, .mcdx, SMath .sm, MATLAB .m, Excel .xlsx, CSV/TSV, or Jupyter .ipynb")
    p_conv.add_argument("output", help="Output path (.omath.json, .json, .mcdx, .pdf, .docx, .xlsx, .ipynb, .tex, .md, .html, .py, .m, .scad)")
    p_conv.add_argument("--lint", action="store_true", help="Run engineering linter before converting")
    p_conv.add_argument("--strict", action="store_true", help="With --lint, fail conversion on warnings as well")
    p_conv.add_argument(
        "--scad-template",
        default="generic",
        choices=("generic", "shaft", "flange", "ibeam", "plate"),
        help="OpenSCAD geometry template when converting to .scad (default: generic)",
    )
    p_conv.add_argument(
        "--latex-template",
        dest="latex_template",
        default="article",
        choices=LATEX_TEMPLATES,
        help="LaTeX publication template when converting to .tex: article, gost, ieee (default: article)",
    )
    p_conv.add_argument(
        "--signed",
        action="store_true",
        help="Append monochrome SHA-256 integrity & verification barcode stamp when converting to .pdf or .html",
    )

    # convert-dir (recursive parallel directory migrator)
    p_cdir = sub.add_parser(
        "convert-dir",
        help="Recursively convert a directory of .mcdx/.sm/.m/.xlsx/.ipynb/.csv/.omath.json files in parallel",
    )
    p_cdir.add_argument("src_dir", help="Source directory to scan recursively")
    p_cdir.add_argument("out_dir", help="Output directory for converted files")
    p_cdir.add_argument(
        "--to",
        dest="to_format",
        default="omath",
        choices=tuple(_CONVERT_DIR_TARGET_EXT.keys()),
        help="Target output format: omath, pdf, docx, html, mcdx, ipynb (default: omath)",
    )
    p_cdir.add_argument("--workers", type=int, default=4, help="Number of parallel worker threads (default: 4)")
    p_cdir.add_argument("--json", dest="as_json", action="store_true", help="Print migration summary as JSON")

    # batch
    p_batch = sub.add_parser(
        "batch",
        help="Batch-recalculate N variants from a template and variants (.json, .csv, or .xlsx)",
    )
    p_batch.add_argument("template_pos", nargs="?", help="Template .omath.json or .mcdx (positional)")
    p_batch.add_argument("--template", dest="template_opt", help="Template .omath.json or .mcdx")
    p_batch.add_argument("--variants", required=True, help="Variants file (.json, .csv, or .xlsx)")
    p_batch.add_argument("--sheet", default="", help="Optional Excel sheet name/index when --variants is .xlsx")
    p_batch.add_argument("--outputs", default="", help="Comma-separated output variable/alias names")
    p_batch.add_argument("--formats", default="omath,mcdx,pdf,docx", help="Comma-separated formats: omath,mcdx,pdf,docx")
    p_batch.add_argument("--workers", type=int, default=1, help="Number of parallel worker threads (default: 1)")
    p_batch.add_argument("--merge-pdf", dest="merge_pdf", action="store_true", help="Assemble all variant sheets into a single Batch Album.pdf")
    p_batch.add_argument("--out-dir", required=True, help="Output directory")

    # bom (GOST Bill of Materials / Specification)
    p_bom = sub.add_parser(
        "bom",
        help="Extract GOST Bill of Materials / Specification from a calculation sheet (.csv, .xlsx, .docx, or .json)",
    )
    p_bom.add_argument("input", help="Path to .omath.json or .mcdx calculation sheet")
    p_bom.add_argument("-o", "--output", help="Optional output file path (.csv, .xlsx, .docx, or .json)")
    p_bom.add_argument(
        "--format",
        dest="bom_format",
        default="",
        choices=("", "csv", "xlsx", "docx", "json"),
        help="Optional output format when generating BOM file (csv, xlsx, docx, json)",
    )
    p_bom.add_argument("--json", dest="as_json", action="store_true", help="Print BOM report as JSON")

    # doctor (environment & calculation engine diagnostics)
    p_doc = sub.add_parser(
        "doctor",
        help="Run environment, package, CAD bridge, plugin, and calculation engine self-test diagnostics",
    )
    p_doc.add_argument("--json", dest="as_json", action="store_true", help="Output diagnostics report as JSON")

    # audit (comprehensive calculation readiness quality audit)
    p_aud = sub.add_parser(
        "audit",
        help="Run comprehensive engineering readiness audit (lint + checks + docs + GOST stamp -> score 0..100 & grade A..D)",
    )
    p_aud.add_argument("input", help="Path to .omath.json or .mcdx calculation sheet")
    p_aud.add_argument("--json", dest="as_json", action="store_true", help="Output audit report as JSON")

    # lint
    p_lint = sub.add_parser("lint", help="Lint an .omath.json or .mcdx calculation sheet for engineering/layout issues")
    p_lint.add_argument("input", help="Path to .omath.json or .mcdx")
    p_lint.add_argument("--json", dest="as_json", action="store_true", help="Output report as JSON")
    p_lint.add_argument("--strict", action="store_true", help="Treat warnings as failures (non-zero exit code)")

    # checks (normative design checks summary)
    p_chk = sub.add_parser(
        "checks",
        help="Extract normative Design Checks summary table (inequalities, verdicts, utilization, safety factors)",
    )
    p_chk.add_argument("input", help="Path to .omath.json or .mcdx")
    p_chk.add_argument("--strict", action="store_true", help="Return non-zero exit code if zero checks are found or any check fails")
    p_chk.add_argument("--json", dest="as_json", action="store_true", help="Output Design Checks report as JSON")

    # diff
    p_diff = sub.add_parser("diff", help="Semantic engineering diff between two revisions (.omath.json / .mcdx)")
    p_diff.add_argument("old", help="Baseline .omath.json or .mcdx")
    p_diff.add_argument("new", help="New revision .omath.json or .mcdx")
    p_diff.add_argument("--json", dest="as_json", action="store_true", help="Output diff report as JSON")
    p_diff.add_argument("--html", dest="html_out", help="Write monochrome HTML diff report to file")
    p_diff.add_argument("--md", dest="md_out", help="Write Markdown diff report to file")
    p_diff.add_argument("--pdf", dest="pdf_out", help="Write monochrome business PDF diff report (ReportLab) to file")
    p_diff.add_argument("--changed-only", action="store_true", help="Include only changed/added/removed regions")

    # sign
    p_sign = sub.add_parser("sign", help="Create a canonical SHA-256 integrity sign-off stamp for a calculation sheet")
    p_sign.add_argument("input", help="Path to .omath.json or .mcdx")
    p_sign.add_argument("--author", required=True, help="Engineer/reviewer name")
    p_sign.add_argument("--role", default="Инженер-расчетчик", help="Reviewer role (e.g. Нормоконтролер)")
    p_sign.add_argument("--comment", default="", help="Optional sign-off note")
    p_sign.add_argument("--sig-out", help="Optional custom sidecar .omath.sig.json output path")
    p_sign.add_argument("--embed", action="store_true", help="Also embed stamp into metadata.signoff for .omath.json")

    # verify
    p_ver = sub.add_parser("verify", help="Verify SHA-256 sign-off stamp and calculation reproducibility")
    p_ver.add_argument("input", help="Path to .omath.json or .mcdx")
    p_ver.add_argument("--sig", dest="sig_path", help="Explicit path to .omath.sig.json")
    p_ver.add_argument("--strict", action="store_true", help="Also fail if worksheet has lint errors")
    p_ver.add_argument("--json", dest="as_json", action="store_true", help="Output verification report as JSON")

    # verify-benchmarks (Engineering Verification Book — 15 classical analytical benchmarks)
    p_vb = sub.add_parser(
        "verify-benchmarks",
        help="Run the 15-case Engineering Verification Book against closed-form analytical benchmarks",
    )
    p_vb.add_argument("--json", dest="as_json", action="store_true", help="Output verification results as JSON")
    p_vb.add_argument("--write-doc", dest="write_doc", default="", help="Optional path to write Markdown Verification Book")

    # handbook (auto-generate Engineering Function Reference)
    p_hb = sub.add_parser(
        "handbook",
        help="Generate the categorized OpenMath Engineering Function Reference (docs/FUNCTION_REFERENCE.md)",
    )
    p_hb.add_argument("--write-doc", dest="write_doc", default="", help="Write Markdown handbook to target file path")
    p_hb.add_argument("--json", dest="as_json", action="store_true", help="Output structured sections catalog as JSON")

    # init (create openmath.toml project configuration)
    p_init = sub.add_parser(
        "init",
        help="Initialize an openmath.toml engineering project configuration in the target directory",
    )
    p_init.add_argument("--dir", dest="target_dir", default=".", help="Target directory (default: current directory)")
    p_init.add_argument("--org", dest="organization", default="", help="Default GOST stamp organization")
    p_init.add_argument("--author", default="", help="Default GOST stamp author")
    p_init.add_argument("--checker", default="", help="Default GOST stamp reviewer/checker")
    p_init.add_argument("--title-page", dest="include_title_page", action="store_true", help="Enable GOST title page by default")
    p_init.add_argument("--plugins-dir", default="", help="Relative path to project custom plugins directory")
    p_init.add_argument("--force", action="store_true", help="Overwrite existing openmath.toml")

    # new (project/sheet scaffolding)
    p_new = sub.add_parser(
        "new",
        help="Scaffold a new GOST calculation sheet from a built-in engineering template",
    )
    p_new.add_argument(
        "template",
        nargs="?",
        choices=tuple(SCAFFOLD_CATALOG.keys()),
        help="Template name: gost-report, sopromat-beam, cad-part, batch-study, fem, control, thermal, optimization",
    )
    p_new.add_argument("-o", "--output", help="Output .omath.json path or target directory")
    p_new.add_argument("--title", default=None, help="Custom calculation title")
    p_new.add_argument("--author", default=None, help="Custom author name")
    p_new.add_argument("--list", dest="list_templates", action="store_true", help="List available templates")

    # watch (auto-rebuild on save)
    p_watch = sub.add_parser(
        "watch",
        help="Watch an .omath.json or .mcdx sheet and auto-rebuild PDF/DOCX/HTML/XLSX/MCDX outputs on change",
    )
    p_watch.add_argument("sheet", help="Path to .omath.json or .mcdx calculation sheet")
    p_watch.add_argument(
        "--to",
        dest="targets",
        action="append",
        required=True,
        help="Output target file path (repeatable, e.g. --to report.pdf --to report.html)",
    )
    p_watch.add_argument("--lint", action="store_true", help="Run engineering linter before exporting")
    p_watch.add_argument("--strict", action="store_true", help="With --lint, treat warnings as errors")
    p_watch.add_argument("--interval", type=float, default=0.5, help="Polling interval in seconds (default: 0.5)")
    p_watch.add_argument("--once", action="store_true", help="Run a single rebuild cycle and exit")

    # bundle (project portfolio builder)
    p_bnd = sub.add_parser(
        "bundle",
        help="Assemble multiple .omath.json/.mcdx sheets into a project deliverable package (dir or .zip)",
    )
    p_bnd.add_argument("inputs", nargs="+", help="One or more .omath.json/.mcdx files or directories")
    p_bnd.add_argument("-o", "--output", required=True, help="Output directory or .zip archive path")
    p_bnd.add_argument("--pdf", action="store_true", help="Export PDF copies of all sheets into pdfs/")
    p_bnd.add_argument("--strict", action="store_true", help="Fail bundle status on lint warnings as well")
    p_bnd.add_argument("--title", default="Реестр инженерных расчетов OpenMath", help="Project title for index.html")

    # plugins
    p_plug = sub.add_parser("plugins", help="Manage and inspect custom OpenMath function plugins")
    plug_sub = p_plug.add_subparsers(dest="plugins_command", required=True)
    p_plug_list = plug_sub.add_parser("list", help="List registered OpenMath plugin functions")
    p_plug_list.add_argument("--dir", dest="plugin_dir", default="", help="Optional directory to load .py plugins from")
    p_plug_list.add_argument(
        "--entry-points",
        action="store_true",
        help="Also discover installed Python entry_points(group='openmath.plugins')",
    )
    p_plug_list.add_argument("--json", dest="as_json", action="store_true", help="Output plugin list as JSON")

    # units (engineering unit converter)
    p_units = sub.add_parser(
        "units",
        help="Convert engineering physical quantities across SI, GOST, and USCS units",
    )
    p_units.add_argument("expr", nargs="?", default="", help="Quantity expression, e.g. '150 kPa' or '2500 кгс/см2'")
    p_units.add_argument("--to", dest="target_unit", default="", help="Target physical unit, e.g. 'MPa', 'psi', 'mm'")
    p_units.add_argument("--catalog", action="store_true", help="Print categorized engineering units catalog")
    p_units.add_argument("--json", dest="as_json", action="store_true", help="Output result as JSON")

    # optimize (universal worksheet parameter optimization)
    p_opt = sub.add_parser(
        "optimize",
        help="Optimize numeric input parameters of a calculation sheet subject to inequality constraints",
    )
    p_opt.add_argument("input", help="Path to .omath.json or .mcdx calculation sheet")
    p_opt.add_argument(
        "--var",
        dest="vars",
        action="append",
        required=True,
        help="Decision variable bounds 'name=low:high[:unit]' (repeatable, e.g. --var h=100:400 --var b=50:200)",
    )
    obj_grp = p_opt.add_mutually_exclusive_group(required=True)
    obj_grp.add_argument("--minimize", dest="minimize_obj", default="", help="Output variable name to minimize")
    obj_grp.add_argument("--maximize", dest="maximize_obj", default="", help="Output variable name to maximize")
    p_opt.add_argument(
        "--constraint",
        dest="constraints",
        action="append",
        default=[],
        help="Inequality constraint over outputs/variables (repeatable, e.g. --constraint 'util_M <= 0.95')",
    )
    p_opt.add_argument(
        "--method",
        default="auto",
        choices=("auto", "slsqp", "nelder-mead", "differential_evolution"),
        help="Optimization solver method (default: auto)",
    )
    p_opt.add_argument("--max-iter", dest="max_iter", type=int, default=80, help="Maximum solver iterations (default: 80)")
    p_opt.add_argument("--seed", type=int, default=42, help="Random seed for global fallback (default: 42)")
    p_opt.add_argument("-o", "--output", help="Optional path to save optimized .omath.json sheet")
    p_opt.add_argument("--json", dest="as_json", action="store_true", help="Print full optimization result as JSON")

    # gallery
    p_gal = sub.add_parser("gallery", help="Generate standalone offline HTML catalog/portal for a folder of worksheets")
    p_gal.add_argument("source_dir", nargs="?", help="Directory with *.omath.json files (default: examples/)")
    p_gal.add_argument("-o", "--output", required=True, help="Output standalone HTML file path")
    p_gal.add_argument("--title", default="OpenMath Engineering Calculations Gallery", help="Gallery portal title")
    p_gal.add_argument("--json", dest="as_json", action="store_true", help="Print gallery summary as JSON")

    # test (engineering regression test runner for .omath.test.json specs)
    p_tst = sub.add_parser("test", help="Run declarative .omath.test.json engineering regression tests (with JUnit XML)")
    p_tst.add_argument("paths", nargs="*", help="Paths to .omath.test.json files or directories (default: current dir)")
    p_tst.add_argument("--junit-xml", dest="junit_xml", help="Optional path to export JUnit XML report for CI/CD")
    p_tst.add_argument("--json", dest="as_json", action="store_true", help="Print test suite report as JSON")

    # ci-init (CI/CD pipeline generator for engineering repositories)
    p_ci = sub.add_parser(
        "ci-init",
        help="Generate GitHub Actions or GitLab CI verification pipeline (lint, test, audit, bundle)",
    )
    p_ci.add_argument(
        "--provider",
        required=True,
        choices=CI_PROVIDERS,
        help="CI/CD provider: github (.github/workflows/openmath-check.yml) or gitlab (.gitlab-ci.yml)",
    )
    p_ci.add_argument("-o", "--output", default=None, help="Optional custom output file path")
    p_ci.add_argument("--sheets-dir", dest="sheets_dir", default="calculations", help="Folder containing calculation sheets")
    p_ci.add_argument("--suite", dest="suite_path", default="calculations/suite.omath.test.json", help="Regression suite file path")
    p_ci.add_argument("--bundle-dir", dest="bundle_dir", default="dist/openmath-bundle", help="Bundle output directory in CI")
    p_ci.add_argument("--project-name", dest="project_name", default="Engineering Calculations", help="Project title in CI report")
    p_ci.add_argument("--python-version", dest="python_version", default="3.11", help="Python version in CI runner (default: 3.11)")
    p_ci.add_argument("--json", dest="as_json", action="store_true", help="Print generation summary as JSON")

    # cad
    register_cad_subparser(sub)

    # sbom
    p_sbom = sub.add_parser("sbom", help="Generate CycloneDX 1.5 SBOM and third-party license summary")
    p_sbom.add_argument(
        "--format",
        choices=("cyclonedx", "summary"),
        default="cyclonedx",
        help="Output format: cyclonedx (CycloneDX 1.5 JSON) or summary (default: cyclonedx)",
    )
    p_sbom.add_argument("-o", "--output", default=None, help="Write SBOM JSON/summary to file instead of stdout")
    p_sbom.add_argument("--include-dev", dest="include_dev", action="store_true", help="Include dev dependencies")
    p_sbom.add_argument("--json", dest="as_json", action="store_true", help="Force JSON output when --format summary")

    args = parser.parse_args(argv)

    if args.command == "serve":
        import uvicorn

        uvicorn.run("openmath.server:app", host=args.host, port=args.port, reload=False)
        return 0

    if args.command == "eval":
        ws = evaluate_worksheet(load_template(args.input))
        if args.output:
            pathlib.Path(args.output).write_text(ws.to_json(indent=2), encoding="utf-8")
        else:
            for r in ws.sorted_regions():
                if r.kind in ("math", "solve", "program") and r.result:
                    u = f" {r.result.unit}" if r.result.unit else ""
                    status = f"{r.result.display_value}{u}" if r.result.ok else f"ERROR: {r.result.error}"
                    print(f"[{r.id}] {r.expression or r.program_target or r.kind} => {status}")
        return 0

    if args.command == "inspect-mcdx":
        info = inspect_mcdx(args.mcdx_path)
        if args.validate:
            info["validation"] = validate_mcdx_archive(args.mcdx_path)
        print(json.dumps(info, ensure_ascii=False, indent=2))
        return 0

    if args.command == "export":
        ws = evaluate_worksheet(load_template(args.input))
        out = pathlib.Path(args.output)
        suf = out.suffix.lower()
        if suf == ".mcdx":
            write_mcdx(ws, out)
        elif suf == ".pdf":
            export_pdf(ws, out, signed=bool(args.signed))
        elif suf == ".docx":
            export_docx(ws, out)
        elif suf == ".xlsx":
            export_xlsx(ws, out, auto_evaluate=False)
        elif suf == ".tex":
            export_latex(ws, out, template=args.latex_template)
        elif suf == ".md":
            export_markdown(ws, out)
        elif suf in (".html", ".htm"):
            export_html(ws, out, signed=bool(args.signed))
        elif suf == ".py":
            export_python(ws, out)
        elif suf == ".ipynb":
            export_ipynb(ws, out, auto_evaluate=False)
        elif suf == ".m":
            export_matlab(ws, out, auto_evaluate=False)
        elif suf == ".json":
            out.write_text(ws.to_json(indent=2), encoding="utf-8")
        else:
            print(f"Unsupported output extension: {suf}", file=sys.stderr)
            return 2
        print(f"Exported: {out.resolve()}")
        return 0

    if args.command == "convert":
        in_path = pathlib.Path(args.input)
        ws_raw = _load_any_supported_sheet(in_path)
        if args.lint:
            report = lint_worksheet(ws_raw, source=str(args.input), strict=bool(args.strict))
            print(format_lint_report_text(report))
            if not report.ok:
                return 1
        ws = evaluate_worksheet(ws_raw)
        out = pathlib.Path(args.output)
        out.parent.mkdir(parents=True, exist_ok=True)
        suf = out.suffix.lower()
        if suf == ".mcdx":
            write_mcdx(ws, out)
        elif suf == ".pdf":
            export_pdf(ws, out, signed=bool(args.signed))
        elif suf == ".docx":
            export_docx(ws, out)
        elif suf == ".xlsx":
            export_xlsx(ws, out, auto_evaluate=False)
        elif suf == ".tex":
            export_latex(ws, out, template=args.latex_template)
        elif suf == ".md":
            export_markdown(ws, out)
        elif suf in (".html", ".htm"):
            export_html(ws, out, signed=bool(args.signed))
        elif suf == ".py":
            export_python(ws, out)
        elif suf == ".ipynb":
            export_ipynb(ws, out, auto_evaluate=False)
        elif suf == ".m":
            export_matlab(ws, out, auto_evaluate=False)
        elif suf == ".json":
            out.write_text(ws.to_json(indent=2), encoding="utf-8")
        elif suf == ".scad":
            generate_openscad_from_worksheet(ws, out, template=args.scad_template)
        else:
            print(
                f"Unsupported output extension: {suf}. Expected .omath.json, .mcdx, .pdf, .docx, .tex, .md, .html, or .scad.",
                file=sys.stderr,
            )
            return 2
        print(f"Converted: {out.resolve()}")
        return 0

    if args.command == "convert-dir":
        try:
            rep = convert_directory(
                args.src_dir,
                args.out_dir,
                to_format=args.to_format,
                workers=int(args.workers),
            )
        except (FileNotFoundError, ValueError) as exc:
            print(f"convert-dir error: {exc}", file=sys.stderr)
            return 2
        if args.as_json:
            print(json.dumps(rep, ensure_ascii=False, indent=2))
        else:
            print(
                f"Converted {rep['converted']}/{rep['total']} files -> {rep['target_format']} "
                f"(failed: {rep['failed']}, {rep['elapsed_ms']:.1f} ms) in {rep['output_dir']}"
            )
            for item in rep["files"]:
                st = "OK" if item["ok"] else f"FAIL: {item['error']}"
                print(f"  [{st}] {item['source']} -> {item['output']} ({item['elapsed_ms']:.1f} ms)")
        return 0 if rep["failed"] == 0 else 1

    if args.command == "batch":
        tpl_path = args.template_opt or args.template_pos
        if not tpl_path:
            print("Error: specify template path either positionally or via --template", file=sys.stderr)
            return 2
        variants = load_variants_file(args.variants, sheet=args.sheet)
        outputs = [x.strip() for x in args.outputs.split(",") if x.strip()] or None
        formats = tuple(x.strip() for x in args.formats.split(",") if x.strip())
        rows = batch_variants(
            template=tpl_path,
            variants=variants,
            out_dir=args.out_dir,
            outputs=outputs,
            formats=formats,
            workers=int(args.workers),
            merge_pdf=bool(args.merge_pdf),
        )
        print(f"Generated {len(rows)} variants in {pathlib.Path(args.out_dir).resolve()}")
        return 0

    if args.command == "bom":
        ws = load_template(args.input)
        target_out = args.output
        if not target_out and args.bom_format and args.bom_format != "json":
            in_p = pathlib.Path(args.input)
            stem = in_p.name[:-11] if in_p.name.lower().endswith(".omath.json") else in_p.stem
            target_out = str(in_p.parent / f"{stem} BOM.{args.bom_format}")
        if target_out:
            try:
                out_p, rep = export_bom(ws, target_out, auto_evaluate=True)
            except ValueError as exc:
                print(str(exc), file=sys.stderr)
                return 2
            if args.as_json:
                payload = rep.model_dump()
                payload["output_path"] = str(out_p)
                print(json.dumps(payload, ensure_ascii=False, indent=2))
            else:
                print(f"Exported BOM ({rep.total_items} items, total mass {rep.total_mass_kg} kg): {out_p}")
            return 0
        rep = extract_bom(ws, auto_evaluate=True)
        if args.as_json or args.bom_format == "json":
            print(rep.model_dump_json(indent=2))
        else:
            print(f"Спецификация: {rep.title} ({rep.total_items} поз., итого {rep.total_mass_kg} кг)")
            for it in rep.items:
                m_str = f"{it.total_mass_kg} кг" if it.total_mass_kg is not None else "-"
                print(f"  {it.pos:2d}. [{it.designation}] {it.name} | кол-во: {it.qty} | масса: {m_str}")
        return 0

    if args.command == "doctor":
        rep = run_doctor()
        if args.as_json:
            print(rep.model_dump_json(indent=2))
        else:
            print(format_doctor_text(rep))
        return 0 if rep.ok else 1

    if args.command == "audit":
        rep = audit_worksheet(args.input)
        if args.as_json:
            print(rep.model_dump_json(indent=2))
        else:
            print(format_audit_text(rep))
        return 0 if rep.ok else 1

    if args.command == "lint":
        report = lint_worksheet(args.input, strict=bool(args.strict))
        if args.as_json:
            print(report.model_dump_json(indent=2))
        else:
            print(format_lint_report_text(report))
        return 0 if report.ok else 1

    if args.command == "checks":
        rep = extract_design_checks(args.input, auto_evaluate=True)
        if args.as_json:
            print(rep.model_dump_json(indent=2))
        else:
            print(format_design_checks_text(rep))
        if args.strict and (not rep.ok or rep.total_checks == 0):
            return 1
        return 0 if rep.ok else 1

    if args.command == "diff":
        rep = diff_worksheets(
            args.old,
            args.new,
            include_unchanged=not args.changed_only,
        )
        if args.html_out:
            hp = pathlib.Path(args.html_out)
            hp.parent.mkdir(parents=True, exist_ok=True)
            hp.write_text(diff_to_html(rep), encoding="utf-8", newline="\n")
        if args.md_out:
            mp = pathlib.Path(args.md_out)
            mp.parent.mkdir(parents=True, exist_ok=True)
            mp.write_text(diff_to_markdown(rep), encoding="utf-8", newline="\n")
        if args.pdf_out:
            diff_to_pdf(rep, args.pdf_out)
        if args.as_json:
            print(rep.model_dump_json(indent=2))
        else:
            print(format_diff_text(rep))
        return 0

    if args.command == "sign":
        _ws_signed, stamp, sig_file = sign_worksheet(
            args.input,
            author=args.author,
            role=args.role,
            comment=args.comment,
            embed=bool(args.embed),
            save_sheet=bool(args.embed),
            sidecar_path=args.sig_out,
            write_sidecar=True,
        )
        payload = {"stamp": stamp.model_dump(), "sidecar_path": str(sig_file) if sig_file else None}
        print(json.dumps(payload, ensure_ascii=False, indent=2))
        return 0

    if args.command == "verify":
        rep = verify_worksheet(args.input, sig_path=args.sig_path, strict=bool(args.strict))
        if args.as_json:
            print(rep.model_dump_json(indent=2))
        else:
            print(format_verify_report_text(rep))
        return 0 if rep.ok else 1

    if args.command == "verify-benchmarks":
        rep = write_verification_book_doc(args.write_doc) if args.write_doc else run_verification_benchmarks()
        if args.as_json:
            print(rep.model_dump_json(indent=2))
        else:
            print(format_verification_text(rep))
        return 0 if rep.ok else 1

    if args.command == "handbook":
        if args.write_doc:
            info = write_function_reference(args.write_doc)
            if args.as_json:
                print(json.dumps(info, ensure_ascii=False, indent=2))
            else:
                print(f"Generated handbook ({info['sections']} domains, {info['functions']} functions): {args.write_doc}")
            return 0
        if args.as_json:
            print(json.dumps({"sections": collect_handbook_sections()}, ensure_ascii=False, indent=2))
        else:
            print(generate_function_reference_markdown())
        return 0

    if args.command == "init":
        try:
            cfg_path = init_project_config(
                args.target_dir,
                organization=args.organization,
                author=args.author,
                checker=args.checker,
                include_title_page=bool(args.include_title_page),
                plugins_dir=args.plugins_dir,
                overwrite=bool(args.force),
            )
            print(f"Created: {cfg_path}")
            return 0
        except FileExistsError as exc:
            print(str(exc), file=sys.stderr)
            return 2

    if args.command == "new":
        if args.list_templates or not args.template:
            print(json.dumps({"templates": list_scaffold_templates()}, ensure_ascii=False, indent=2))
            return 0
        if not args.output:
            print("Error: -o/--output is required when generating a template.", file=sys.stderr)
            return 2
        info = scaffold_project(args.template, args.output, title=args.title, author=args.author)
        print(json.dumps(info, ensure_ascii=False, indent=2))
        return 0

    if args.command == "watch":
        events = watch_worksheet(
            args.sheet,
            args.targets,
            run_lint=bool(args.lint),
            strict_lint=bool(args.strict),
            interval=float(args.interval),
            once=bool(args.once),
        )
        return 0 if (events and events[-1].get("ok")) else 1

    if args.command == "bundle":
        manifest = build_project_bundle(
            args.inputs,
            args.output,
            include_pdf=bool(args.pdf),
            strict=bool(args.strict),
            project_title=args.title,
        )
        print(json.dumps(manifest, ensure_ascii=False, indent=2))
        return 0 if manifest.get("ok") else 1

    if args.command == "plugins":
        if args.plugins_command == "list":
            if args.plugin_dir:
                load_plugins_from_dir(args.plugin_dir)
            if args.entry_points:
                load_entry_point_plugins()
            items = list_plugins()
            if args.as_json:
                print(json.dumps({"plugins": items}, ensure_ascii=False, indent=2))
            else:
                print(format_plugins_table(items))
            return 0

    if args.command == "units":
        if args.catalog or not args.expr:
            cat = get_units_catalog()
            if args.as_json:
                print(json.dumps({"catalog": cat}, ensure_ascii=False, indent=2))
            else:
                for grp in cat:
                    print(f"{grp['category']}: {', '.join(grp['units'])}")
            return 0
        try:
            res = convert_unit_expression(args.expr, args.target_unit)
        except ValueError as exc:
            print(f"Unit conversion error: {exc}", file=sys.stderr)
            return 2
        if args.as_json:
            print(json.dumps(res, ensure_ascii=False, indent=2))
        else:
            print(f"{res['input_expr']} = {res['display_value']} {res['unit']} ({res['dimensionality']})")
        return 0

    if args.command == "optimize":
        try:
            var_specs = [parse_cli_var_spec(v) for v in args.vars]
            con_specs = [OptimizeConstraintSpec(expr=c) for c in (args.constraints or [])]
            sense = "minimize" if args.minimize_obj else "maximize"
            obj_name = args.minimize_obj or args.maximize_obj
            res = optimize_worksheet(
                args.input,
                objective=obj_name,
                variables=var_specs,
                sense=sense,
                constraints=con_specs,
                method=args.method,
                max_iter=int(args.max_iter),
                seed=int(args.seed),
            )
        except ValueError as exc:
            print(f"Optimization error: {exc}", file=sys.stderr)
            return 2
        if args.output and res.optimized_worksheet is not None:
            out_p = pathlib.Path(args.output)
            out_p.parent.mkdir(parents=True, exist_ok=True)
            out_p.write_text(res.optimized_worksheet.to_json(indent=2), encoding="utf-8", newline="\n")
        if args.as_json:
            payload = res.model_dump(exclude={"optimized_worksheet"})
            if args.output:
                payload["output_path"] = str(pathlib.Path(args.output).resolve())
            print(json.dumps(payload, ensure_ascii=False, indent=2))
        else:
            status = "FEASIBLE" if res.feasible else "INFEASIBLE"
            u_obj = f" {res.objective_unit}" if res.objective_unit else ""
            print(
                f"[{status}] {res.sense} {res.objective_name}: "
                f"{res.initial_objective} -> {res.optimal_objective}{u_obj} "
                f"({res.improvement_pct}% | {res.evaluations} evals)"
            )
            for vn, vv in res.optimal_vars.items():
                vu = f" {res.var_units.get(vn, '')}" if res.var_units.get(vn) else ""
                print(f"  {vn} = {vv}{vu}")
            for cr in res.constraints:
                flag = "OK" if cr.satisfied else "FAIL"
                print(f"  constraint [{flag}] {cr.expr} (lhs={cr.lhs_value}, rhs={cr.rhs_value}, margin={cr.margin})")
            if args.output:
                print(f"Saved optimized sheet: {pathlib.Path(args.output).resolve()}")
        return 0 if res.ok else 1

    if args.command == "gallery":
        if args.source_dir:
            src_dir = pathlib.Path(args.source_dir)
        elif getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
            src_dir = pathlib.Path(getattr(sys, "_MEIPASS")) / "examples"
        else:
            src_dir = pathlib.Path(__file__).resolve().parent.parent / "examples"
        try:
            info = build_gallery_html(src_dir, args.output, title=args.title)
        except FileNotFoundError as exc:
            print(str(exc), file=sys.stderr)
            return 2
        if args.as_json:
            print(json.dumps(info, ensure_ascii=False, indent=2))
        else:
            print(
                f"Generated gallery ({info['total_sheets']} sheets, Grade A {info['grade_a_pct']}%, "
                f"{info['plots_count']} plots): {info['output_path']}"
            )
        return 0

    if args.command == "test":
        try:
            rep = run_sheet_tests(args.paths)
        except (FileNotFoundError, ValueError) as exc:
            print(f"Test runner error: {exc}", file=sys.stderr)
            return 2
        if args.junit_xml:
            write_junit_xml(rep, args.junit_xml)
        if args.as_json:
            print(rep.model_dump_json(indent=2))
        else:
            print(format_sheet_tests_text(rep))
        return 0 if rep.ok else 1

    if args.command == "ci-init":
        try:
            info = generate_ci_config(
                args.provider,
                args.output,
                python_version=args.python_version,
                sheets_dir=args.sheets_dir,
                suite_path=args.suite_path,
                bundle_dir=args.bundle_dir,
                project_name=args.project_name,
                write=True,
            )
        except ValueError as exc:
            print(f"CI template error: {exc}", file=sys.stderr)
            return 2
        if args.as_json:
            summary = {k: v for k, v in info.items() if k != "content"}
            print(json.dumps(summary, ensure_ascii=False, indent=2))
        else:
            print(f"Generated {info['provider']} CI pipeline ({info['size_bytes']} bytes): {info['output_path']}")
        return 0

    if args.command == "cad":
        return handle_cad_command(args)

    if args.command == "sbom":
        sbom_doc = generate_sbom(include_dev=bool(args.include_dev))
        if args.format == "summary":
            summary = summarize_sbom(sbom_doc)
            rendered = (
                json.dumps(summary, ensure_ascii=False, indent=2)
                if args.as_json
                else format_sbom_summary_text(summary)
            )
        else:
            rendered = json.dumps(sbom_doc, ensure_ascii=False, indent=2)
        if args.output:
            out_p = pathlib.Path(args.output)
            out_p.parent.mkdir(parents=True, exist_ok=True)
            out_p.write_text(rendered + "\n", encoding="utf-8", newline="\n")
            print(f"SBOM written: {out_p.resolve()}")
        else:
            print(rendered)
        return 0

    return 1


if __name__ == "__main__":
    raise SystemExit(main())
