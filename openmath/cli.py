"""Command-line interface (`openmath`) for evaluation, .mcdx conversion, export, batch generation, and web server."""

from __future__ import annotations

import argparse
import json
import pathlib
import sys

from openmath.batch import batch_variants, load_template
from openmath.cad.cli import handle_cad_command, register_cad_subparser
from openmath.cad.openscad_bridge import generate_openscad_from_worksheet
from openmath.engine.evaluator import evaluate_worksheet
from openmath.excel_io import load_variants_file
from openmath.exporters.docx_exporter import export_docx
from openmath.exporters.html_exporter import export_html
from openmath.exporters.latex_exporter import export_latex
from openmath.exporters.markdown_exporter import export_markdown
from openmath.exporters.pdf_exporter import export_pdf
from openmath.linter import format_lint_report_text, lint_worksheet
from openmath.mcdx.reader import inspect_mcdx, read_mcdx
from openmath.mcdx.validator import validate_mcdx_archive
from openmath.mcdx.writer import write_mcdx


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="openmath",
        description="OpenMath — Open Source engineering calculation notebook & .mcdx engine",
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
    p_exp = sub.add_parser("export", help="Export an .omath.json or .mcdx sheet to .mcdx/.pdf/.docx/.tex/.md/.html/.omath.json")
    p_exp.add_argument("input", help="Input .omath.json or .mcdx")
    p_exp.add_argument("-o", "--output", required=True, help="Output file path (.mcdx, .pdf, .docx, .tex, .md, .html, .json)")

    # convert
    p_conv = sub.add_parser(
        "convert",
        help="Convert .mcdx or .omath.json into .omath.json, .mcdx, .pdf, .docx, .tex, .md, .html, or .scad",
    )
    p_conv.add_argument("input", help="Input .omath.json or .mcdx")
    p_conv.add_argument("output", help="Output path (.omath.json, .json, .mcdx, .pdf, .docx, .tex, .md, .html, .scad)")
    p_conv.add_argument("--lint", action="store_true", help="Run engineering linter before converting")
    p_conv.add_argument("--strict", action="store_true", help="With --lint, fail conversion on warnings as well")
    p_conv.add_argument(
        "--scad-template",
        default="generic",
        choices=("generic", "shaft", "flange", "ibeam", "plate"),
        help="OpenSCAD geometry template when converting to .scad (default: generic)",
    )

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
    p_batch.add_argument("--out-dir", required=True, help="Output directory")

    # lint
    p_lint = sub.add_parser("lint", help="Lint an .omath.json or .mcdx calculation sheet for engineering/layout issues")
    p_lint.add_argument("input", help="Path to .omath.json or .mcdx")
    p_lint.add_argument("--json", dest="as_json", action="store_true", help="Output report as JSON")
    p_lint.add_argument("--strict", action="store_true", help="Treat warnings as failures (non-zero exit code)")

    # cad
    register_cad_subparser(sub)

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
            export_pdf(ws, out)
        elif suf == ".docx":
            export_docx(ws, out)
        elif suf == ".tex":
            export_latex(ws, out)
        elif suf == ".md":
            export_markdown(ws, out)
        elif suf in (".html", ".htm"):
            export_html(ws, out)
        elif suf == ".json":
            out.write_text(ws.to_json(indent=2), encoding="utf-8")
        else:
            print(f"Unsupported output extension: {suf}", file=sys.stderr)
            return 2
        print(f"Exported: {out.resolve()}")
        return 0

    if args.command == "convert":
        ws_raw = load_template(args.input)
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
            export_pdf(ws, out)
        elif suf == ".docx":
            export_docx(ws, out)
        elif suf == ".tex":
            export_latex(ws, out)
        elif suf == ".md":
            export_markdown(ws, out)
        elif suf in (".html", ".htm"):
            export_html(ws, out)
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
        )
        print(f"Generated {len(rows)} variants in {pathlib.Path(args.out_dir).resolve()}")
        return 0

    if args.command == "lint":
        report = lint_worksheet(args.input, strict=bool(args.strict))
        if args.as_json:
            print(report.model_dump_json(indent=2))
        else:
            print(format_lint_report_text(report))
        return 0 if report.ok else 1

    if args.command == "cad":
        return handle_cad_command(args)

    return 1


if __name__ == "__main__":
    raise SystemExit(main())
