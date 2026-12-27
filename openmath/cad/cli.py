"""CLI subcommands for `openmath cad` (export, import, inspect)."""

from __future__ import annotations

import argparse
import json
import pathlib
import sys

from openmath.batch import load_template
from openmath.cad.base import CadBridgeError
from openmath.cad.commercial_tables import (
    COMMERCIAL_TABLE_FORMATS,
    export_commercial_cad_table,
)
from openmath.cad.doctor import format_cad_doctor_text, run_cad_doctor
from openmath.cad.dxf_profile import DXF_PROFILE_KINDS, export_gost_profile_dxf
from openmath.cad.freecad_bridge import export_freecad_step_macro
from openmath.cad.kompas_table import (
    export_kompas_variables_table,
    import_kompas_variables_table,
)
from openmath.cad.openscad_bridge import generate_openscad_from_worksheet
from openmath.cad.stl_export import STL_PART_KINDS, export_gost_part_stl
from openmath.cad.sync import (
    detect_cad_bridge,
    export_worksheet_to_cad,
    import_cad_to_worksheet,
)
from openmath.cad.templates import TEMPLATE_CATALOG, generate_cad_template, list_cad_templates


def _parse_kv_pairs(raw: str | None) -> dict[str, str]:
    if not raw:
        return {}
    out: dict[str, str] = {}
    for item in raw.split(","):
        chunk = item.strip()
        if not chunk:
            continue
        if "=" not in chunk:
            raise ValueError(f"Expected 'key=value' pair, got '{chunk}'")
        k, v = chunk.split("=", 1)
        out[k.strip()] = v.strip()
    return out


def _parse_csv(raw: str | None) -> list[str] | None:
    if not raw:
        return None
    items = [x.strip() for x in raw.split(",") if x.strip()]
    return items or None


def register_cad_subparser(subparsers: argparse._SubParsersAction) -> None:  # type: ignore[type-arg]
    """Register `openmath cad {export,import,inspect}` commands."""
    p_cad = subparsers.add_parser(
        "cad",
        help="Bidirectional parametric CAD sync (KOMPAS-3D .m3d/.a3d, FreeCAD .FCStd, JSON)",
    )
    cad_sub = p_cad.add_subparsers(dest="cad_command", required=True)

    # openmath cad export
    p_exp = cad_sub.add_parser(
        "export",
        help="Export computed OpenMath worksheet parameters to KOMPAS-3D, FreeCAD, or JSON manifest",
    )
    p_exp.add_argument("sheet", help="Input .omath.json or .mcdx worksheet")
    p_exp.add_argument("-t", "--target", required=True, help="Target CAD file (.m3d, .a3d, .FCStd, .json)")
    p_exp.add_argument(
        "--backend",
        default="auto",
        choices=("auto", "kompas3d", "freecad", "json"),
        help="CAD backend (default: auto by extension)",
    )
    p_exp.add_argument("--vars", default="", help="Comma-separated OpenMath variable/alias names to export")
    p_exp.add_argument(
        "--role",
        default="output",
        choices=("output", "input", "all"),
        help="Alias role filter when --vars is not specified (default: output)",
    )
    p_exp.add_argument("--map", default="", help="Comma-separated OpenMath=CAD variable rename map")
    p_exp.add_argument("--unit", default="", help="Comma-separated var=unit overrides (e.g. d_std=mm,L=m)")
    p_exp.add_argument("--no-rebuild", action="store_true", help="Do not trigger CAD model rebuild")
    p_exp.add_argument("--dry-run", action="store_true", help="Compute conversions without saving CAD file")
    p_exp.add_argument(
        "--emit-macro",
        action="store_true",
        help="Generate FreeCAD .FCMacro recompute script alongside .FCStd",
    )

    # openmath cad import
    p_imp = cad_sub.add_parser(
        "import",
        help="Import CAD parameters back into OpenMath input variables and recalculate",
    )
    p_imp.add_argument("sheet", help="Input .omath.json or .mcdx worksheet")
    p_imp.add_argument("-s", "--source", required=True, help="Source CAD file (.m3d, .a3d, .FCStd, .json)")
    p_imp.add_argument("-o", "--output", help="Save recalculated .omath.json worksheet")
    p_imp.add_argument(
        "--backend",
        default="auto",
        choices=("auto", "kompas3d", "freecad", "json"),
        help="CAD backend (default: auto by extension)",
    )
    p_imp.add_argument("--vars", default="", help="Comma-separated CAD/OpenMath variable names to import")
    p_imp.add_argument("--map", default="", help="Comma-separated CAD=OpenMath variable rename map")
    p_imp.add_argument("--unit", default="", help="Comma-separated var=unit overrides when reading CAD")
    p_imp.add_argument(
        "--all-vars",
        action="store_true",
        help="Allow updating non-input math definitions in addition to alias_role=input",
    )

    # openmath cad inspect
    p_ins = cad_sub.add_parser(
        "inspect",
        help="Read and print parametric variables from a CAD model or JSON manifest",
    )
    p_ins.add_argument("source", help="CAD file (.m3d, .a3d, .FCStd, .json)")
    p_ins.add_argument(
        "--backend",
        default="auto",
        choices=("auto", "kompas3d", "freecad", "json"),
        help="CAD backend (default: auto by extension)",
    )
    p_ins.add_argument("--unit", default="", help="Comma-separated var=unit overrides")

    # openmath cad template
    p_tpl = cad_sub.add_parser(
        "template",
        help="Generate parametric GOST 3D starter .FCStd templates (shaft, ibeam, flange, plate)",
    )
    p_tpl.add_argument(
        "kind",
        nargs="?",
        choices=tuple(sorted(TEMPLATE_CATALOG.keys())),
        help="Template kind: shaft, ibeam, flange, plate",
    )
    p_tpl.add_argument("-o", "--output", help="Output .FCStd or .json path")
    p_tpl.add_argument(
        "--container",
        default="both",
        choices=("both", "spreadsheet", "varset", "partdesign"),
        help="FreeCAD parameter container layout (default: both)",
    )
    p_tpl.add_argument(
        "--set",
        dest="overrides",
        default="",
        help="Comma-separated parameter overrides (e.g. d_shaft=45,L_total=400)",
    )
    p_tpl.add_argument("--emit-macro", action="store_true", help="Also write FreeCAD .FCMacro next to .FCStd")
    p_tpl.add_argument("--list", action="store_true", help="List available GOST CAD templates")

    # openmath cad doctor
    p_doc = cad_sub.add_parser(
        "doctor",
        help="Inspect CAD bridge readiness (Pint, lxml, FreeCAD, FreeCADCmd, pywin32, KOMPAS-3D)",
    )
    p_doc.add_argument(
        "--format",
        choices=("text", "json"),
        default="text",
        help="Output format (default: text)",
    )
    p_doc.add_argument("--json", dest="as_json", action="store_true", help="Shorthand for --format json")

    # openmath cad dxf
    p_dxf = cad_sub.add_parser(
        "dxf",
        help="Export 2D DXF R12 profiles & layered engineering drawings (ibeam, channel, angle, flange, pipe, box, flange_drawing, beam_elevation)",
    )
    p_dxf.add_argument("kind", choices=DXF_PROFILE_KINDS, help="GOST profile or drawing kind")
    p_dxf.add_argument("--profile", default=None, help="Standard profile number/size (e.g. 20, 75x6, 108x4)")
    p_dxf.add_argument("--set", dest="params", default="", help="Comma-separated numeric dimension overrides in mm")
    p_dxf.add_argument("-o", "--output", required=True, help="Output .dxf file path")
    p_dxf.add_argument("--no-axes", action="store_true", help="Omit centerlines on AXES/AXIS layer")
    p_dxf.add_argument("--no-label", action="store_true", help="Omit profile text label")
    p_dxf.add_argument("--gost-frame", dest="gost_frame", action="store_true", help="Add GOST 2.104 A4/A3 border and title block on layer FRAME")
    p_dxf.add_argument("--sheet-title", dest="sheet_title", default="", help="Title text for GOST 2.104 title block")
    p_dxf.add_argument("--designation", default="", help="Document designation for GOST 2.104 title block")
    p_dxf.add_argument("--material", default="", help="Material specification for GOST 2.104 title block")
    p_dxf.add_argument("--author", default="", help="Author name for GOST 2.104 title block")

    # openmath cad openscad
    p_scad = cad_sub.add_parser(
        "openscad",
        help="Generate a parametric OpenSCAD (.scad) 3D model from an OpenMath worksheet",
    )
    p_scad.add_argument("sheet", help="Input .omath.json or .mcdx worksheet")
    p_scad.add_argument("-o", "--output", required=True, help="Output .scad file path")
    p_scad.add_argument(
        "--template",
        default="generic",
        choices=("generic", "shaft", "flange", "ibeam", "plate"),
        help="Built-in parametric 3D OpenSCAD geometry template (default: generic)",
    )
    p_scad.add_argument("--vars", default="", help="Comma-separated variable names to export")
    p_scad.add_argument(
        "--role",
        default="all",
        choices=("output", "input", "all"),
        help="Alias role filter when --vars is omitted (default: all)",
    )
    p_scad.add_argument("--unit", default="", help="Comma-separated var=unit overrides")

    # openmath cad stl
    p_stl = cad_sub.add_parser(
        "stl",
        help="Export watertight 3D STL mesh (ASCII or Binary) for GOST parts (shaft, ibeam, flange, plate)",
    )
    p_stl.add_argument("kind", choices=STL_PART_KINDS, help="GOST 3D part kind")
    p_stl.add_argument("--sheet", default=None, help="Optional .omath.json or .mcdx worksheet for dimensions")
    p_stl.add_argument("--set", dest="params", default="", help="Comma-separated numeric dimension overrides in mm")
    p_stl.add_argument("--binary", action="store_true", help="Write compact Binary STL instead of ASCII STL")
    p_stl.add_argument("--segments", type=int, default=32, help="Radial tessellation segments (default: 32)")
    p_stl.add_argument("-o", "--output", required=True, help="Output .stl file path")

    # openmath cad table
    p_tbl = cad_sub.add_parser(
        "table",
        help="Export parametric CAD tables for SolidWorks (.txt/.xlsx), Autodesk Inventor (.xml), or T-FLEX CAD (.txt)",
    )
    p_tbl.add_argument("sheet", help="Input .omath.json or .mcdx worksheet")
    p_tbl.add_argument(
        "--format",
        dest="cad_format",
        required=True,
        choices=COMMERCIAL_TABLE_FORMATS,
        help="Target commercial CAD format: solidworks, inventor, tflex",
    )
    p_tbl.add_argument("--vars", default="", help="Comma-separated variable names to export")
    p_tbl.add_argument(
        "--role",
        default="all",
        choices=("output", "input", "all"),
        help="Alias role filter when --vars is omitted (default: all)",
    )
    p_tbl.add_argument("--unit", default="", help="Comma-separated var=unit overrides")
    p_tbl.add_argument("-o", "--output", required=True, help="Output table file path (.txt, .xlsx, or .xml)")

    # openmath cad step-macro
    p_step = cad_sub.add_parser(
        "step-macro",
        help="Generate a headless FreeCAD .FCMacro script to build a 3D B-Rep GOST part and export STEP AP214",
    )
    p_step.add_argument("kind", choices=("shaft", "ibeam", "flange", "plate"), help="GOST 3D part kind: shaft, ibeam, flange, plate")
    p_step.add_argument("--sheet", default=None, help="Optional .omath.json or .mcdx worksheet for dimensions")
    p_step.add_argument("--set", dest="params", default="", help="Comma-separated numeric dimension overrides in mm")
    p_step.add_argument("--step-out", dest="step_out", default=None, help="Target .step file path inside the macro")
    p_step.add_argument("-o", "--output", required=True, help="Output .FCMacro script path")

    # openmath cad kompas-export
    p_kexp = cad_sub.add_parser(
        "kompas-export",
        help="Export worksheet parameters to a KOMPAS-3D external variables table (.csv or .xlsx)",
    )
    p_kexp.add_argument("sheet", help="Input .omath.json or .mcdx worksheet")
    p_kexp.add_argument("-o", "--output", required=True, help="Output .csv or .xlsx path")
    p_kexp.add_argument("--format", dest="file_format", choices=("auto", "csv", "xlsx"), default="auto")
    p_kexp.add_argument("--vars", default="", help="Comma-separated variable names to export")
    p_kexp.add_argument("--role", default="all", choices=("output", "input", "all"))
    p_kexp.add_argument("--unit", default="", help="Comma-separated var=unit overrides")
    p_kexp.add_argument("--unit-lang", choices=("ru", "en"), default="ru")
    p_kexp.add_argument("--decimal-comma", action="store_true", help="Format decimals with comma in CSV")

    # openmath cad kompas-import
    p_kimp = cad_sub.add_parser(
        "kompas-import",
        help="Import a KOMPAS-3D external variables table (.csv or .xlsx) into a worksheet and recalculate",
    )
    p_kimp.add_argument("sheet", help="Input .omath.json or .mcdx worksheet")
    p_kimp.add_argument("-s", "--source", required=True, help="Input .csv or .xlsx KOMPAS-3D variables table")
    p_kimp.add_argument("-o", "--output", help="Optional output recalculated .omath.json path")
    p_kimp.add_argument("--vars", default="", help="Comma-separated variable names to import")
    p_kimp.add_argument("--only-inputs", action="store_true", help="Update only alias_role=input definitions")
    p_kimp.add_argument("--add-missing", action="store_true", help="Append missing table variables as new input regions")


def handle_cad_command(args: argparse.Namespace) -> int:
    """Execute `openmath cad ...` subcommand and print JSON summary."""
    try:
        if args.cad_command == "export":
            ws = load_template(args.sheet)
            report = export_worksheet_to_cad(
                ws,
                args.target,
                backend=args.backend,
                names=_parse_csv(args.vars),
                role=args.role,
                name_map=_parse_kv_pairs(args.map) or None,
                unit_map=_parse_kv_pairs(args.unit) or None,
                rebuild=not args.no_rebuild,
                save=not args.dry_run,
                emit_macro=bool(args.emit_macro),
            )
            print(report.model_dump_json(indent=2))
            return 0

        if args.cad_command == "import":
            ws = load_template(args.sheet)
            ws_eval, report = import_cad_to_worksheet(
                ws,
                args.source,
                backend=args.backend,
                names=_parse_csv(args.vars),
                name_map=_parse_kv_pairs(args.map) or None,
                unit_map=_parse_kv_pairs(args.unit) or None,
                only_inputs=not args.all_vars,
                recalculate=True,
            )
            if args.output:
                out_p = pathlib.Path(args.output)
                out_p.parent.mkdir(parents=True, exist_ok=True)
                out_p.write_text(ws_eval.to_json(indent=2), encoding="utf-8")
            print(report.model_dump_json(indent=2))
            return 0

        if args.cad_command == "inspect":
            bridge = detect_cad_bridge(args.source, backend=args.backend)
            params = bridge.read_variables(args.source, unit_map=_parse_kv_pairs(args.unit) or None)
            payload = {
                "backend": bridge.backend_name,
                "diagnostics": bridge.diagnostics(),
                "parameters": [p.model_dump() for p in params],
            }
            print(json.dumps(payload, ensure_ascii=False, indent=2))
            return 0

        if args.cad_command == "template":
            if args.list or not args.kind:
                print(json.dumps(list_cad_templates(), ensure_ascii=False, indent=2))
                return 0
            if not args.output:
                raise ValueError("Option -o/--output is required when generating a CAD template.")
            raw_ov = _parse_kv_pairs(args.overrides)
            parsed_ov: dict[str, object] = {}
            for k, v in raw_ov.items():
                parts = v.split(None, 1)
                num = float(parts[0])
                parsed_ov[k] = (num, parts[1]) if len(parts) == 2 else num
            info = generate_cad_template(
                args.kind,
                args.output,
                container=args.container,
                overrides=parsed_ov or None,
                emit_macro=bool(args.emit_macro),
            )
            print(json.dumps(info, ensure_ascii=False, indent=2))
            return 0

        if args.cad_command == "doctor":
            report = run_cad_doctor()
            if args.as_json or args.format == "json":
                print(json.dumps(report, ensure_ascii=False, indent=2))
            else:
                print(format_cad_doctor_text(report))
            return 0

        if args.cad_command == "dxf":
            raw_params = _parse_kv_pairs(args.params)
            parsed_params = {k: float(v) for k, v in raw_params.items()} if raw_params else None
            frame_meta = {
                k: v
                for k, v in (
                    ("title", args.sheet_title),
                    ("designation", args.designation),
                    ("material", args.material),
                    ("author", args.author),
                )
                if v
            }
            info = export_gost_profile_dxf(
                args.kind,
                args.output,
                profile=args.profile,
                params=parsed_params,
                include_axes=not args.no_axes,
                include_label=not args.no_label,
                include_gost_frame=bool(args.gost_frame),
                gost_frame_meta=frame_meta or None,
            )
            print(json.dumps(info, ensure_ascii=False, indent=2))
            return 0

        if args.cad_command == "openscad":
            ws = load_template(args.sheet)
            info = generate_openscad_from_worksheet(
                ws,
                args.output,
                template=args.template,
                names=_parse_csv(args.vars),
                role=args.role,
                unit_map=_parse_kv_pairs(args.unit) or None,
            )
            summary = {k: v for k, v in info.items() if k != "scad_text"}
            print(json.dumps(summary, ensure_ascii=False, indent=2))
            return 0

        if args.cad_command == "stl":
            ws = load_template(args.sheet) if args.sheet else None
            raw_params = _parse_kv_pairs(args.params)
            parsed_params = {k: float(v) for k, v in raw_params.items()} if raw_params else None
            info = export_gost_part_stl(
                args.kind,
                args.output,
                worksheet=ws,
                params=parsed_params,
                binary=bool(args.binary),
                segments=int(args.segments),
            )
            print(json.dumps(info, ensure_ascii=False, indent=2))
            return 0

        if args.cad_command == "table":
            ws = load_template(args.sheet)
            _raw, info = export_commercial_cad_table(
                ws,
                cad_format=args.cad_format,
                output_path=args.output,
                names=_parse_csv(args.vars),
                role=args.role,
                unit_map=_parse_kv_pairs(args.unit) or None,
            )
            print(json.dumps(info, ensure_ascii=False, indent=2))
            return 0

        if args.cad_command == "step-macro":
            ws = load_template(args.sheet) if args.sheet else None
            raw_params = _parse_kv_pairs(args.params)
            parsed_params = {k: float(v) for k, v in raw_params.items()} if raw_params else None
            info = export_freecad_step_macro(
                args.kind,
                args.output,
                worksheet=ws,
                params=parsed_params,
                step_output_path=args.step_out,
            )
            print(json.dumps(info, ensure_ascii=False, indent=2))
            return 0

        if args.cad_command == "kompas-export":
            ws = load_template(args.sheet)
            fmt = args.file_format
            if fmt == "auto":
                fmt = "xlsx" if str(args.output).lower().endswith(".xlsx") else "csv"
            _raw, info = export_kompas_variables_table(
                ws,
                file_format=fmt,
                output_path=args.output,
                names=_parse_csv(args.vars),
                role=args.role,
                unit_map=_parse_kv_pairs(args.unit) or None,
                unit_lang=args.unit_lang,
                decimal_comma=bool(args.decimal_comma),
            )
            print(json.dumps(info, ensure_ascii=False, indent=2))
            return 0

        if args.cad_command == "kompas-import":
            ws = load_template(args.sheet)
            ws_eval, report = import_kompas_variables_table(
                ws,
                args.source,
                names=_parse_csv(args.vars),
                only_inputs=bool(args.only_inputs),
                add_missing=bool(args.add_missing),
                recalculate=True,
            )
            if args.output:
                out_p = pathlib.Path(args.output)
                out_p.parent.mkdir(parents=True, exist_ok=True)
                out_p.write_text(ws_eval.to_json(indent=2), encoding="utf-8")
            print(json.dumps(report, ensure_ascii=False, indent=2))
            return 0

    except (CadBridgeError, ValueError) as exc:
        print(f"CAD bridge error: {exc}", file=sys.stderr)
        return 2

    return 1
