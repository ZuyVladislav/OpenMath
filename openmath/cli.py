"""Command-line interface (`openmath`) for evaluation, .mcdx conversion, export, batch generation, and web server."""

from __future__ import annotations

import argparse
import json
import pathlib
import sys

from openmath.batch import batch_variants, load_template
from openmath.cad.cli import handle_cad_command, register_cad_subparser
from openmath.engine.evaluator import evaluate_worksheet
from openmath.exporters.docx_exporter import export_docx
from openmath.exporters.pdf_exporter import export_pdf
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
    p_exp = sub.add_parser("export", help="Export an .omath.json or .mcdx sheet to .mcdx/.pdf/.docx/.omath.json")
    p_exp.add_argument("input", help="Input .omath.json or .mcdx")
    p_exp.add_argument("-o", "--output", required=True, help="Output file path (.mcdx, .pdf, .docx, .json)")

    # batch
    p_batch = sub.add_parser("batch", help="Batch-recalculate N variants from a template and variants JSON")
    p_batch.add_argument("--template", required=True, help="Template .omath.json or .mcdx")
    p_batch.add_argument("--variants", required=True, help="JSON file with array of variants")
    p_batch.add_argument("--outputs", default="", help="Comma-separated output variable/alias names")
    p_batch.add_argument("--formats", default="omath,mcdx,pdf,docx", help="Comma-separated formats: omath,mcdx,pdf,docx")
    p_batch.add_argument("--out-dir", required=True, help="Output directory")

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
        elif suf == ".json":
            out.write_text(ws.to_json(indent=2), encoding="utf-8")
        else:
            print(f"Unsupported output extension: {suf}", file=sys.stderr)
            return 2
        print(f"Exported: {out.resolve()}")
        return 0

    if args.command == "batch":
        variants = json.loads(pathlib.Path(args.variants).read_text(encoding="utf-8"))
        outputs = [x.strip() for x in args.outputs.split(",") if x.strip()] or None
        formats = tuple(x.strip() for x in args.formats.split(",") if x.strip())
        rows = batch_variants(
            template=args.template,
            variants=variants,
            out_dir=args.out_dir,
            outputs=outputs,
            formats=formats,
        )
        print(f"Generated {len(rows)} variants in {pathlib.Path(args.out_dir).resolve()}")
        return 0

    if args.command == "cad":
        return handle_cad_command(args)

    return 1


if __name__ == "__main__":
    raise SystemExit(main())
