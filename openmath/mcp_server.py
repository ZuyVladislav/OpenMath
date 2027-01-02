"""Built-in Model Context Protocol (MCP) server for OpenMath (`openmath-mcp`).

Implements the standard Model Context Protocol (JSON-RPC 2.0, protocol version `2025-03-26`)
over both:
- `stdio` transport (`openmath-mcp` / `openmath-mcp --transport stdio`)
- `Streamable HTTP` transport (`POST /mcp`, via `openmath-mcp --transport http --port 8766`
  or mounted inside `openmath serve` at `/mcp`).

All tools delegate directly to `openmath.service` (single Core Engine -> Service API layer).
"""

from __future__ import annotations

import argparse
import json
import pathlib
import sys
from typing import Any

from openmath import __version__
from openmath.batch import extract_outputs, load_template
from openmath.cad.sync import (
    batch_cad_variants,
    detect_cad_bridge,
    export_worksheet_to_cad,
    import_cad_to_worksheet,
)
from openmath.linter import lint_worksheet
from openmath.models import Region, Worksheet
from openmath.sessions import DEFAULT_SESSION_MANAGER
from openmath.service import (
    batch_variants_service,
    create_sheet_service,
    evaluate_sheet_service,
    export_sheet_service,
    open_sheet_service,
    solve_service,
    symbolic_eval_service,
)

MCP_PROTOCOL_VERSION = "2025-03-26"

TOOLS_SPEC: list[dict[str, Any]] = [
    {
        "name": "math_open_mcdx",
        "description": (
            "Open a PTC Mathcad Prime (.mcdx) or OpenMath (.omath.json) calculation sheet, "
            "recalculate all regions top-to-bottom with physical units, and return structured outputs."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "path": {"type": "string", "description": "Path to .mcdx or .omath.json file."},
                "evaluate": {"type": "boolean", "default": True, "description": "Recalculate sheet on open."},
            },
            "required": ["path"],
        },
    },
    {
        "name": "math_create_sheet",
        "description": (
            "Create a new OpenMath engineering calculation sheet from region definitions "
            "(math, text, table, plot, solve, program), evaluate it, and optionally save to .omath.json or .mcdx."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "title": {"type": "string", "description": "Worksheet title."},
                "author": {"type": "string", "default": ""},
                "description": {"type": "string", "default": ""},
                "gost_frame": {"type": "boolean", "default": False, "description": "Enable GOST 2.104 frame."},
                "gost_code": {"type": "string", "default": ""},
                "precision": {"type": "integer", "default": 4},
                "regions": {
                    "type": "array",
                    "description": "Ordered list of regions (each with kind, expression/text/rows/constraints, result_unit, alias, etc.).",
                    "items": {"type": "object"},
                },
                "save_path": {"type": "string", "description": "Optional output path (.omath.json or .mcdx)."},
            },
            "required": ["title", "regions"],
        },
    },
    {
        "name": "math_evaluate",
        "description": (
            "Evaluate an OpenMath worksheet (provided as file path or worksheet JSON object) "
            "top-to-bottom with automatic physical unit checking and optional input variable overrides."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "path": {"type": "string", "description": "Path to .mcdx or .omath.json (mutually exclusive with worksheet)."},
                "worksheet": {"type": "object", "description": "Inline OpenMath worksheet object."},
                "inputs": {
                    "type": "object",
                    "description": "Optional map of variable/alias overrides, e.g. {'q': {'value': 15, 'units': 'kN/m'}}.",
                },
                "outputs": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "Optional list of output variable/alias names to include.",
                },
            },
        },
    },
    {
        "name": "math_solve",
        "description": (
            "Solve nonlinear equations, systems of equations, constrained optimization, least-squares Minerr, "
            "or ODE systems (Mathcad Solve Block: find / minimize / maximize / minerr / odesolve) with full physical unit preservation."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "mode": {
                    "type": "string",
                    "enum": ["find", "minimize", "maximize", "minerr", "odesolve"],
                    "default": "find",
                },
                "variables": {
                    "type": "object",
                    "description": "Known parameters with units, e.g. {'M': '20 kN*m', 'b': '80 mm', 'sigma_adm': '160 MPa'}.",
                },
                "guesses": {
                    "type": "object",
                    "description": "Initial guess values for unknowns, e.g. {'h': '100 mm'}.",
                },
                "constraints": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "Equality or inequality constraints, e.g. ['6 * M / (b * h^2) = sigma_adm'].",
                },
                "objective": {"type": "string", "default": "", "description": "Objective expression for minimize/maximize."},
                "targets": {"type": "array", "items": {"type": "string"}},
                "target_units": {"type": "object", "description": "Desired output display units per variable."},
                "precision": {"type": "integer", "default": 4},
            },
            "required": ["guesses", "constraints"],
        },
    },
    {
        "name": "math_export",
        "description": (
            "Export a calculation sheet to PTC Mathcad Prime (.mcdx), vector A4/GOST PDF (.pdf), "
            "Word DOCX (.docx) with native OMML (<m:oMath>) equations, Excel (.xlsx), LaTeX (.tex), "
            "Markdown (.md), or standalone offline HTML (.html)."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "path": {"type": "string", "description": "Input path (.mcdx or .omath.json)."},
                "worksheet": {"type": "object", "description": "Inline OpenMath worksheet object."},
                "format": {"type": "string", "enum": ["mcdx", "pdf", "docx", "xlsx", "latex", "markdown", "html", "omath"]},
                "out_path": {"type": "string", "description": "Destination file path."},
                "gost_frame": {"type": "boolean", "description": "Override GOST 2.104 frame setting."},
            },
            "required": ["format", "out_path"],
        },
    },
    {
        "name": "math_batch_variants",
        "description": (
            "Batch-recalculate 1..100+ input variants against an .mcdx or .omath.json template "
            "and export deliverables (.omath.json, .mcdx, .pdf, .docx) plus summary.csv and summary.json."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "template_path": {"type": "string", "description": "Path to .mcdx or .omath.json template."},
                "worksheet": {"type": "object", "description": "Inline template worksheet object."},
                "variants": {
                    "type": "array",
                    "items": {"type": "object"},
                    "description": "List of variants [{'name': 'Variant 1', 'inputs': {...}}, ...].",
                },
                "out_dir": {"type": "string", "description": "Output directory for generated files and summary.csv."},
                "outputs": {"type": "array", "items": {"type": "string"}},
                "formats": {
                    "type": "array",
                    "items": {"type": "string", "enum": ["omath", "mcdx", "pdf", "docx"]},
                    "default": ["omath", "mcdx", "pdf", "docx"],
                },
            },
            "required": ["variants", "out_dir"],
        },
    },
    {
        "name": "cad_sync_variables",
        "description": (
            "Bidirectional parametric CAD variable sync between OpenMath worksheets and "
            "KOMPAS-3D (.m3d/.a3d), FreeCAD (.FCStd: Spreadsheet, VarSet, Sketcher, PartDesign), "
            "or JSON manifests. Supports actions: inspect, export, import, batch."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "action": {
                    "type": "string",
                    "enum": ["inspect", "export", "import", "batch"],
                    "description": "CAD sync operation to execute.",
                },
                "cad_path": {
                    "type": "string",
                    "description": "Path to CAD model (.m3d, .a3d, .FCStd) or JSON parameter manifest.",
                },
                "sheet_path": {
                    "type": "string",
                    "description": "Path to .omath.json or .mcdx worksheet (for export/import/batch).",
                },
                "worksheet": {
                    "type": "object",
                    "description": "Inline OpenMath worksheet object (alternative to sheet_path).",
                },
                "backend": {
                    "type": "string",
                    "enum": ["auto", "kompas3d", "freecad", "json"],
                    "default": "auto",
                },
                "names": {"type": "array", "items": {"type": "string"}},
                "role": {"type": "string", "enum": ["output", "input", "all"], "default": "output"},
                "name_map": {"type": "object", "description": "Variable rename map between OpenMath and CAD."},
                "unit_map": {"type": "object", "description": "Explicit target unit map per variable."},
                "rebuild": {"type": "boolean", "default": True},
                "save": {"type": "boolean", "default": True},
                "emit_macro": {"type": "boolean", "default": False},
                "only_inputs": {"type": "boolean", "default": True},
                "out_sheet_path": {"type": "string", "description": "Optional output path for imported .omath.json."},
                "variants": {
                    "type": "array",
                    "items": {"type": "object"},
                    "description": "Variant definitions for action='batch'.",
                },
                "out_dir": {"type": "string", "description": "Output directory for action='batch'."},
            },
            "required": ["action", "cad_path"],
        },
    },
    {
        "name": "lint_worksheet",
        "description": (
            "Lint an OpenMath (.omath.json) or Mathcad Prime (.mcdx) calculation sheet for "
            "evaluation/unit errors, NaN/Inf, undefined variables (with Levenshtein suggestions), "
            "unused definitions, duplicate aliases, and A4/GOST title block overlaps."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "path": {"type": "string", "description": "Path to .omath.json or .mcdx file."},
                "worksheet": {"type": "object", "description": "Inline OpenMath worksheet object."},
                "strict": {"type": "boolean", "default": False, "description": "Treat warnings as lint failures."},
            },
        },
    },
    {
        "name": "diff_worksheets",
        "description": (
            "Compute semantic engineering diff between two revisions of an OpenMath (.omath.json) "
            "or Mathcad Prime (.mcdx) calculation sheet, returning formula/unit/value changes and deltas."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "old_path": {"type": "string", "description": "Baseline .omath.json or .mcdx path."},
                "new_path": {"type": "string", "description": "New revision .omath.json or .mcdx path."},
                "old_worksheet": {"type": "object", "description": "Inline baseline worksheet object."},
                "new_worksheet": {"type": "object", "description": "Inline new worksheet object."},
                "include_unchanged": {"type": "boolean", "default": True},
                "format": {"type": "string", "enum": ["json", "markdown"], "default": "json"},
            },
        },
    },
    {
        "name": "design_checks",
        "description": (
            "Extract automatic normative Design Checks (inequalities, if_cond verdicts, utilization %, "
            "and safety factors PASS/FAIL) from an OpenMath (.omath.json) or Mathcad Prime (.mcdx) sheet."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "path": {"type": "string", "description": "Path to .omath.json or .mcdx file."},
                "worksheet": {"type": "object", "description": "Inline OpenMath worksheet object."},
            },
        },
    },
    {
        "name": "sign_and_verify",
        "description": (
            "Create or verify a canonical SHA-256 engineering integrity sign-off stamp on a calculation sheet."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "action": {"type": "string", "enum": ["sign", "verify"]},
                "path": {"type": "string", "description": "Path to .omath.json or .mcdx file."},
                "worksheet": {"type": "object", "description": "Inline OpenMath worksheet object."},
                "author": {"type": "string", "description": "Signer name (for action='sign')."},
                "role": {"type": "string", "default": "Инженер-расчетчик"},
                "comment": {"type": "string", "default": ""},
                "embed": {"type": "boolean", "default": True},
                "sig_path": {"type": "string", "description": "Optional sidecar .omath.sig.json path."},
                "strict": {"type": "boolean", "default": False},
            },
            "required": ["action"],
        },
    },
    {
        "name": "search_standards",
        "description": (
            "Search built-in OpenMath engineering standards and solver functions (GOST, SP, Eurocode 3, "
            "materials, machine elements, sections, electrical PUE, pressure vessels, geotechnics, vibration, "
            "welds, springs, piping/HVAC, FEM, control/DSP, Monte Carlo, symbolic ODE/LP) by keyword."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "Search keyword (RU or EN), e.g. 'eurocode', 'bearing', 'pipe', 'fem'."},
                "limit": {"type": "integer", "default": 20},
            },
            "required": ["query"],
        },
    },
    {
        "name": "optimize_worksheet",
        "description": (
            "Optimize numeric input parameters of an OpenMath (.omath.json) or Mathcad Prime (.mcdx) sheet "
            "to minimize or maximize an output variable subject to inequality constraints with Pint units."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "path": {"type": "string", "description": "Path to .omath.json or .mcdx file."},
                "worksheet": {"type": "object", "description": "Inline OpenMath worksheet object."},
                "objective": {"type": "string", "description": "Target output variable name."},
                "sense": {"type": "string", "enum": ["minimize", "maximize"], "default": "minimize"},
                "variables": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "properties": {
                            "name": {"type": "string"},
                            "low": {"type": "number"},
                            "high": {"type": "number"},
                            "initial": {"type": "number"},
                            "unit": {"type": "string"},
                        },
                        "required": ["name", "low", "high"],
                    },
                },
                "constraints": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "Inequality constraint strings, e.g. ['util_M <= 0.95'].",
                },
                "method": {"type": "string", "enum": ["auto", "slsqp", "nelder-mead", "differential_evolution"], "default": "auto"},
                "max_iter": {"type": "integer", "default": 80},
                "save_path": {"type": "string", "description": "Optional path to save optimized .omath.json."},
            },
            "required": ["objective", "variables"],
        },
    },
    {
        "name": "export_bom",
        "description": (
            "Extract a GOST Bill of Materials / Specification from a calculation sheet and optionally "
            "write it to .csv, .xlsx, or .json."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "path": {"type": "string", "description": "Path to .omath.json or .mcdx file."},
                "worksheet": {"type": "object", "description": "Inline OpenMath worksheet object."},
                "out_path": {"type": "string", "description": "Optional output path (.csv, .xlsx, or .json)."},
            },
        },
    },
    {
        "name": "system_doctor",
        "description": (
            "Run OpenMath environment diagnostics: core scientific packages, web bundle, official examples, "
            "project config, plugins, CAD bridges, and live Pint engine self-test."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {},
        },
    },
    {
        "name": "audit_worksheet",
        "description": (
            "Run comprehensive engineering quality audit (0..100 score, A..F grade, lint issues, "
            "design check status, documentation & GOST stamp readiness) on a worksheet."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "path": {"type": "string", "description": "Path to .omath.json or .mcdx file."},
                "worksheet": {"type": "object", "description": "Inline OpenMath worksheet object."},
            },
        },
    },
    {
        "name": "verify_benchmarks",
        "description": (
            "Run the automated OpenMath Engineering Verification Book analytical benchmark suite "
            "comparing live Pint calculations against classical closed-form solutions and GOST/SP standards."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {},
        },
    },
    {
        "name": "run_sheet_tests",
        "description": (
            "Run declarative `.omath.test.json` engineering regression tests (or inline test cases) "
            "with Pint unit assertions, design checks, audit grade thresholds, and optional JUnit XML export."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "paths": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "Paths to `.omath.test.json` files or directories.",
                },
                "cases": {
                    "type": "array",
                    "items": {"type": "object"},
                    "description": "Optional inline test case definitions (with `sheet` or `worksheet` and `assertions`).",
                },
                "junit_xml": {
                    "type": "string",
                    "description": "Optional output path to export JUnit XML report.",
                },
            },
        },
    },
    {
        "name": "session_create",
        "description": "Create a stateful live OpenMath Studio session synced over WebSocket/SSE with open browser tabs.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "session_id": {"type": "string", "description": "Optional explicit session identifier."},
                "title": {"type": "string", "default": "Live Engineering Session"},
                "worksheet": {"type": "object", "description": "Optional initial Worksheet JSON object."},
                "evaluate": {"type": "boolean", "default": True},
            },
        },
    },
    {
        "name": "session_list",
        "description": "List all active live OpenMath Studio sessions with versions and subscriber counts.",
        "inputSchema": {"type": "object", "properties": {}},
    },
    {
        "name": "session_get",
        "description": "Retrieve the current evaluated worksheet snapshot for a live session.",
        "inputSchema": {
            "type": "object",
            "properties": {"session_id": {"type": "string"}},
            "required": ["session_id"],
        },
    },
    {
        "name": "session_upsert_region",
        "description": "Insert or update a region (math, text, table, plot, solve, program, area) in a live session and broadcast to Studio UI.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "session_id": {"type": "string"},
                "region": {"type": "object", "description": "Region payload matching OpenMath Region schema."},
                "evaluate": {"type": "boolean", "default": True},
            },
            "required": ["session_id", "region"],
        },
    },
    {
        "name": "session_delete_region",
        "description": "Delete a region by ID from a live session, recalculate, and broadcast to Studio UI.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "session_id": {"type": "string"},
                "region_id": {"type": "string"},
            },
            "required": ["session_id", "region_id"],
        },
    },
    {
        "name": "session_evaluate",
        "description": "Recalculate a live session (with optional input overrides) and broadcast updated results to Studio UI.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "session_id": {"type": "string"},
                "inputs": {"type": "object", "description": "Optional variable override map."},
            },
            "required": ["session_id"],
        },
    },
    {
        "name": "session_delete",
        "description": "Close and remove an active live session.",
        "inputSchema": {
            "type": "object",
            "properties": {"session_id": {"type": "string"}},
            "required": ["session_id"],
        },
    },
    {
        "name": "session_trigger_control",
        "description": "Trigger an interactive worksheet Control (Slider/Checkbox/ComboBox/Button/TextBox) in a live session, execute its sandbox script, recalculate, and broadcast to Studio UI.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "session_id": {"type": "string"},
                "region_id": {"type": "string"},
                "action": {"type": "string", "enum": ["change", "click", "reset"], "default": "change"},
                "value": {"description": "Optional new control value (number, boolean, or string)."},
            },
            "required": ["session_id", "region_id"],
        },
    },
    {
        "name": "efi_registry",
        "description": "Manage and invoke sandboxed UserEFI (C/Rust/WebAssembly) external functions in OpenMath.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "action": {
                    "type": "string",
                    "enum": ["list", "register_wasm", "call", "unregister", "sdk_template"],
                    "default": "list",
                },
                "name": {"type": "string"},
                "wasm_base64": {"type": "string"},
                "export_name": {"type": "string"},
                "runtime": {"type": "string", "enum": ["wasm", "rust_wasm", "c_wasm"], "default": "wasm"},
                "param_units": {"type": "array", "items": {"type": "string"}},
                "return_unit": {"type": "string"},
                "description": {"type": "string"},
                "max_fuel": {"type": "integer", "default": 100000},
                "args": {"type": "array"},
                "language": {"type": "string", "enum": ["c", "rust"], "default": "rust"},
            },
            "required": ["action"],
        },
    },
    {
        "name": "math_symbolic",
        "description": (
            "Evaluate symbolic CAS expressions with chained modifiers: simplify, expand, factor, parfrac, "
            "collect, coeffs, assume (x>0, real, positive, integer), rewrite (exp/sin/cos/ln), solve, diff, "
            "integrate, series, float, Laplace/Fourier/Z-transforms (laplace/invlaplace, fourier/invfourier, "
            "ztrans/invztrans), and symbolic matrix algebra (det/inv/eigenvals/transpose/trace) with parameters and units."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "expression": {
                    "type": "string",
                    "description": "Symbolic expression with optional `->` modifiers, e.g. 'sqrt(x^2) -> simplify, assume, x>0'.",
                },
                "modifiers": {
                    "oneOf": [
                        {"type": "string"},
                        {"type": "array", "items": {"type": "string"}},
                    ],
                    "description": "Optional additional modifier chain, e.g. ['parfrac', 's', 'invlaplace', 's', 't'].",
                },
                "variables": {
                    "type": "object",
                    "description": "Optional variable/matrix definitions with units, e.g. {'A': 'matrix([[2, 0], [0, 3]]) * kN/m'}.",
                },
                "precision": {"type": "integer", "default": 6},
            },
            "required": ["expression"],
        },
    },
]


def dispatch_tool_call(name: str, arguments: dict[str, Any]) -> dict[str, Any]:
    """Execute a named MCP tool through the unified Service API."""
    args = arguments or {}
    if name == "math_open_mcdx":
        return open_sheet_service(path=args["path"], evaluate=bool(args.get("evaluate", True)))

    if name == "math_create_sheet":
        return create_sheet_service(
            title=args["title"],
            regions=args["regions"],
            author=args.get("author", ""),
            description=args.get("description", ""),
            gost_frame=bool(args.get("gost_frame", False)),
            gost_code=args.get("gost_code", ""),
            precision=int(args.get("precision", 4)),
            save_path=args.get("save_path"),
        )

    if name == "math_evaluate":
        src = args.get("worksheet") if args.get("worksheet") is not None else args.get("path")
        if src is None:
            raise ValueError("Provide either 'path' or 'worksheet'.")
        return evaluate_sheet_service(src, inputs=args.get("inputs"), outputs=args.get("outputs"))

    if name == "math_solve":
        return solve_service(
            guesses=args["guesses"],
            constraints=args["constraints"],
            mode=args.get("mode", "find"),
            objective=args.get("objective", ""),
            variables=args.get("variables"),
            targets=args.get("targets"),
            target_units=args.get("target_units"),
            precision=int(args.get("precision", 4)),
        )

    if name == "math_export":
        src = args.get("worksheet") if args.get("worksheet") is not None else args.get("path")
        if src is None:
            raise ValueError("Provide either 'path' or 'worksheet'.")
        return export_sheet_service(
            src,
            export_format=args["format"],
            out_path=args["out_path"],
            gost_frame=args.get("gost_frame"),
        )

    if name == "math_batch_variants":
        src = args.get("worksheet") if args.get("worksheet") is not None else args.get("template_path")
        if src is None:
            raise ValueError("Provide either 'template_path' or 'worksheet'.")
        return batch_variants_service(
            template=src,
            variants=args["variants"],
            out_dir=args["out_dir"],
            outputs=args.get("outputs"),
            formats=args.get("formats", ["omath", "mcdx", "pdf", "docx"]),
        )

    if name == "cad_sync_variables":
        action = str(args["action"]).strip().lower()
        cad_path = args["cad_path"]
        backend = args.get("backend", "auto")

        if action == "inspect":
            bridge = detect_cad_bridge(cad_path, backend=backend)
            params = bridge.read_variables(cad_path, unit_map=args.get("unit_map"))
            return {
                "ok": True,
                "action": "inspect",
                "backend": bridge.backend_name,
                "diagnostics": bridge.diagnostics(),
                "parameters": [p.model_dump() for p in params],
            }

        ws_obj = args.get("worksheet")
        if ws_obj is not None:
            ws = Worksheet.model_validate(ws_obj)
        elif args.get("sheet_path"):
            ws = load_template(args["sheet_path"])
        else:
            raise ValueError(f"Action '{action}' requires 'sheet_path' or 'worksheet'.")

        if action == "export":
            report = export_worksheet_to_cad(
                ws,
                cad_path,
                backend=backend,
                names=args.get("names"),
                role=args.get("role", "output"),
                name_map=args.get("name_map"),
                unit_map=args.get("unit_map"),
                rebuild=bool(args.get("rebuild", True)),
                save=bool(args.get("save", True)),
                emit_macro=bool(args.get("emit_macro", False)),
            )
            return {"ok": True, "action": "export", "report": report.model_dump()}

        if action == "import":
            ws_eval, report = import_cad_to_worksheet(
                ws,
                cad_path,
                backend=backend,
                names=args.get("names"),
                name_map=args.get("name_map"),
                unit_map=args.get("unit_map"),
                only_inputs=bool(args.get("only_inputs", True)),
                recalculate=True,
            )
            out_sheet = args.get("out_sheet_path")
            if out_sheet:
                out_p = pathlib.Path(out_sheet)
                out_p.parent.mkdir(parents=True, exist_ok=True)
                out_p.write_text(ws_eval.to_json(indent=2), encoding="utf-8")
            return {
                "ok": True,
                "action": "import",
                "report": report.model_dump(),
                "outputs": extract_outputs(ws_eval),
                "out_sheet_path": str(pathlib.Path(out_sheet).resolve()) if out_sheet else None,
            }

        if action == "batch":
            if not args.get("variants") or not args.get("out_dir"):
                raise ValueError("Action 'batch' requires 'variants' and 'out_dir'.")
            summary = batch_cad_variants(
                template=ws,
                cad_template=cad_path,
                variants=args["variants"],
                out_dir=args["out_dir"],
                names=args.get("names"),
                role=args.get("role", "output"),
                name_map=args.get("name_map"),
                unit_map=args.get("unit_map"),
                emit_macro=bool(args.get("emit_macro", False)),
            )
            return {
                "ok": True,
                "action": "batch",
                "count": len(summary),
                "out_dir": str(pathlib.Path(args["out_dir"]).resolve()),
                "summary": summary,
            }

        raise ValueError(f"Unsupported cad_sync_variables action: '{action}'")

    if name == "lint_worksheet":
        ws_obj = args.get("worksheet")
        if ws_obj is not None:
            src_ws: Worksheet | str = Worksheet.model_validate(ws_obj)
        elif args.get("path"):
            src_ws = str(args["path"])
        else:
            raise ValueError("Provide either 'path' or 'worksheet'.")
        report = lint_worksheet(src_ws, strict=bool(args.get("strict", False)))
        return {
            "ok": True,
            "passed": report.ok,
            "report": report.model_dump(),
        }

    if name == "diff_worksheets":
        from openmath.diff import diff_to_markdown, diff_worksheets as run_diff

        old_src: Any = (
            Worksheet.model_validate(args["old_worksheet"])
            if args.get("old_worksheet") is not None
            else args.get("old_path")
        )
        new_src: Any = (
            Worksheet.model_validate(args["new_worksheet"])
            if args.get("new_worksheet") is not None
            else args.get("new_path")
        )
        if old_src is None or new_src is None:
            raise ValueError("Provide both old (old_path/old_worksheet) and new (new_path/new_worksheet).")
        rep = run_diff(old_src, new_src, include_unchanged=bool(args.get("include_unchanged", True)))
        out: dict[str, Any] = {"ok": True, "report": rep.model_dump()}
        if str(args.get("format", "json")).lower() == "markdown":
            out["markdown"] = diff_to_markdown(rep)
        return out

    if name == "design_checks":
        from openmath.checks import extract_design_checks

        ws_obj = args.get("worksheet")
        src_chk: Worksheet | str = (
            Worksheet.model_validate(ws_obj) if ws_obj is not None else str(args.get("path") or "")
        )
        if not src_chk:
            raise ValueError("Provide either 'path' or 'worksheet'.")
        rep = extract_design_checks(src_chk, auto_evaluate=True)
        return {
            "ok": True,
            "passed": rep.ok,
            "report": rep.model_dump(),
        }

    if name == "sign_and_verify":
        from openmath.signoff import sign_worksheet, verify_worksheet

        action = str(args.get("action") or "").strip().lower()
        ws_obj = args.get("worksheet")
        has_inline = ws_obj is not None
        src_sv: Worksheet | str = Worksheet.model_validate(ws_obj) if has_inline else str(args.get("path") or "")
        if not src_sv:
            raise ValueError("Provide either 'path' or 'worksheet'.")
        if action == "sign":
            ws_signed, stamp, sig_file = sign_worksheet(
                src_sv,
                author=str(args.get("author") or "Engineer"),
                role=str(args.get("role") or "Инженер-расчетчик"),
                comment=str(args.get("comment") or ""),
                embed=bool(args.get("embed", True)),
                save_sheet=not has_inline and bool(args.get("embed", True)),
                sidecar_path=args.get("sig_path"),
                write_sidecar=not has_inline,
            )
            return {
                "ok": True,
                "action": "sign",
                "signoff": stamp.model_dump(),
                "worksheet": ws_signed.model_dump() if has_inline else None,
                "sidecar_path": str(sig_file) if sig_file else None,
            }
        if action == "verify":
            rep = verify_worksheet(
                src_sv,
                sig_path=args.get("sig_path"),
                strict=bool(args.get("strict", False)),
            )
            return {
                "ok": True,
                "action": "verify",
                "passed": rep.ok,
                "report": rep.model_dump(),
            }
        raise ValueError(f"Unsupported sign_and_verify action: '{action}'")

    if name == "search_standards":
        import inspect

        from openmath.engine.builtins_mathcad import make_mathcad_builtins
        from openmath.engine.gost_catalog import make_gost_builtins

        q = str(args.get("query") or "").strip().lower()
        limit = max(1, min(100, int(args.get("limit", 20))))
        pool: dict[str, Any] = {}
        pool.update(make_mathcad_builtins())
        pool.update(make_gost_builtins())

        matches: list[dict[str, str]] = []
        seen_ids: set[str] = set()
        for fn_name, obj in sorted(pool.items()):
            if not callable(obj):
                continue
            mod = str(getattr(obj, "__module__", "") or "")
            doc_first = ((getattr(obj, "__doc__", "") or "").strip().splitlines() or [""])[0].strip()
            haystack = f"{fn_name} {mod} {doc_first}".lower()
            if q and q not in haystack:
                continue
            if fn_name in seen_ids:
                continue
            seen_ids.add(fn_name)
            try:
                sig = str(inspect.signature(obj))
            except Exception:
                sig = "(...)"
            matches.append(
                {
                    "name": fn_name,
                    "signature": f"{fn_name}{sig}",
                    "module": mod,
                    "description": doc_first,
                }
            )
            if len(matches) >= limit:
                break
        return {"ok": True, "query": q, "count": len(matches), "results": matches}

    if name == "optimize_worksheet":
        from openmath.optimize_sheet import OptimizeConstraintSpec, OptimizeVarSpec, optimize_worksheet

        ws_obj = args.get("worksheet")
        src_opt: Worksheet | str
        if ws_obj is not None:
            src_opt = Worksheet.model_validate(ws_obj)
        elif args.get("path"):
            src_opt = str(args["path"])
        else:
            raise ValueError("Provide either 'path' or 'worksheet'.")

        var_specs = [OptimizeVarSpec.model_validate(v) for v in (args.get("variables") or [])]
        raw_cons = args.get("constraints") or []
        con_specs = [
            OptimizeConstraintSpec(expr=c["expr"] if isinstance(c, dict) else str(c))
            for c in raw_cons
        ]
        res = optimize_worksheet(
            src_opt,
            objective=str(args["objective"]),
            variables=var_specs,
            sense=args.get("sense", "minimize"),
            constraints=con_specs,
            method=args.get("method", "auto"),
            max_iter=int(args.get("max_iter", 80)),
        )
        saved_path = None
        if args.get("save_path") and res.optimized_worksheet is not None:
            out_p = pathlib.Path(str(args["save_path"])).resolve()
            out_p.parent.mkdir(parents=True, exist_ok=True)
            out_p.write_text(res.optimized_worksheet.to_json(indent=2), encoding="utf-8", newline="\n")
            saved_path = str(out_p)
        payload = res.model_dump(exclude={"optimized_worksheet"})
        if saved_path:
            payload["saved_path"] = saved_path
        return payload

    if name == "export_bom":
        from openmath.exporters.bom_exporter import export_bom as _export_bom
        from openmath.exporters.bom_exporter import extract_bom as _extract_bom

        ws_obj = args.get("worksheet")
        if ws_obj is not None:
            ws_bom = Worksheet.model_validate(ws_obj)
        elif args.get("path"):
            ws_bom = load_template(args["path"])
        else:
            raise ValueError("Provide either 'path' or 'worksheet'.")

        if args.get("out_path"):
            out_p, rep = _export_bom(ws_bom, args["out_path"], auto_evaluate=True)
            return {"ok": True, "output_path": str(out_p), "report": rep.model_dump()}
        rep = _extract_bom(ws_bom, auto_evaluate=True)
        return {"ok": True, "report": rep.model_dump()}

    if name == "system_doctor":
        from openmath.doctor import run_doctor

        return run_doctor().model_dump()

    if name == "audit_worksheet":
        from openmath.audit_sheet import audit_worksheet as _audit_worksheet

        ws_obj = args.get("worksheet")
        src_aud: Worksheet | str
        if ws_obj is not None:
            src_aud = Worksheet.model_validate(ws_obj)
        elif args.get("path"):
            src_aud = str(args["path"])
        else:
            raise ValueError("Provide either 'path' or 'worksheet'.")
        rep = _audit_worksheet(src_aud)
        return {
            "ok": True,
            "passed": rep.ok,
            "grade": rep.grade,
            "score": rep.score,
            "report": rep.model_dump(),
        }

    if name == "verify_benchmarks":
        from openmath.verification import run_verification_benchmarks

        return run_verification_benchmarks().model_dump()

    if name == "run_sheet_tests":
        from openmath.sheet_tester import run_inline_sheet_tests, run_sheet_tests, write_junit_xml

        cases = args.get("cases") or []
        paths = args.get("paths") or []
        if cases:
            rep = run_inline_sheet_tests(cases)
        elif paths:
            rep = run_sheet_tests(paths)
        else:
            base_root = (
                pathlib.Path(getattr(sys, "_MEIPASS"))
                if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS")
                else pathlib.Path(__file__).resolve().parent.parent
            )
            default_suite = base_root / "examples" / "official_suite.omath.test.json"
            if not default_suite.is_file():
                raise ValueError("Provide 'paths' or 'cases' for run_sheet_tests.")
            rep = run_sheet_tests([default_suite])
        payload = rep.model_dump()
        if args.get("junit_xml"):
            out_j = write_junit_xml(rep, args["junit_xml"])
            payload["junit_xml_path"] = str(out_j.resolve())
        return payload

    if name == "session_create":
        ws_init = Worksheet.model_validate(args["worksheet"]) if args.get("worksheet") is not None else None
        snap = DEFAULT_SESSION_MANAGER.create_session(
            worksheet=ws_init,
            title=str(args.get("title") or "Live Engineering Session"),
            session_id=args.get("session_id"),
            evaluate=bool(args.get("evaluate", True)),
        )
        return {"ok": True, "session": snap.model_dump(mode="json")}

    if name == "session_list":
        return {
            "ok": True,
            "sessions": [s.model_dump(mode="json") for s in DEFAULT_SESSION_MANAGER.list_sessions()],
        }

    if name == "session_get":
        snap = DEFAULT_SESSION_MANAGER.get_session(str(args["session_id"]))
        return {"ok": True, "session": snap.model_dump(mode="json")}

    if name == "session_upsert_region":
        reg = Region.model_validate(args["region"])
        exp_v = args.get("expected_version")
        snap = DEFAULT_SESSION_MANAGER.upsert_region(
            str(args["session_id"]),
            reg,
            evaluate=bool(args.get("evaluate", True)),
            expected_version=int(exp_v) if isinstance(exp_v, int) else None,
            source="mcp",
        )
        return {"ok": True, "session": snap.model_dump(mode="json")}

    if name == "session_delete_region":
        exp_v = args.get("expected_version")
        snap = DEFAULT_SESSION_MANAGER.delete_region(
            str(args["session_id"]),
            str(args["region_id"]),
            evaluate=bool(args.get("evaluate", True)),
            expected_version=int(exp_v) if isinstance(exp_v, int) else None,
            source="mcp",
        )
        return {"ok": True, "session": snap.model_dump(mode="json")}

    if name == "session_evaluate":
        exp_v = args.get("expected_version")
        snap = DEFAULT_SESSION_MANAGER.evaluate_session(
            str(args["session_id"]),
            inputs=args.get("inputs"),
            expected_version=int(exp_v) if isinstance(exp_v, int) else None,
            source="mcp",
        )
        return {"ok": True, "session": snap.model_dump(mode="json")}

    if name == "session_delete":
        deleted = DEFAULT_SESSION_MANAGER.delete_session(str(args["session_id"]))
        return {"ok": deleted, "session_id": str(args["session_id"]), "deleted": deleted}

    if name == "session_trigger_control":
        exp_v = args.get("expected_version")
        snap = DEFAULT_SESSION_MANAGER.trigger_control(
            str(args["session_id"]),
            str(args["region_id"]),
            action=str(args.get("action") or "change"),
            value=args.get("value"),
            expected_version=int(exp_v) if isinstance(exp_v, int) else None,
            source="mcp",
        )
        return {"ok": True, "session": snap.model_dump(mode="json")}

    if name == "efi_registry":
        import pint as _pint

        from openmath.engine.user_efi import DEFAULT_EFI_REGISTRY, efi_c_header, efi_rust_template

        action = str(args.get("action") or "list").strip().lower()
        if action == "list":
            return {"ok": True, "functions": DEFAULT_EFI_REGISTRY.list_functions()}
        if action == "register_wasm":
            spec = DEFAULT_EFI_REGISTRY.register_wasm_base64(
                str(args["name"]),
                str(args["wasm_base64"]),
                export_name=str(args.get("export_name") or ""),
                runtime=str(args.get("runtime") or "wasm"),
                param_units=list(args.get("param_units") or []),
                return_unit=str(args.get("return_unit") or ""),
                description=str(args.get("description") or ""),
                max_fuel=int(args.get("max_fuel", 100_000)),
            )
            return {"ok": True, "function": spec.to_dict()}
        if action == "call":
            res = DEFAULT_EFI_REGISTRY.call(str(args["name"]), *list(args.get("args") or []))
            if isinstance(res, _pint.Quantity):
                return {"ok": True, "name": str(args["name"]), "value": float(res.magnitude), "unit": str(res.units)}
            return {"ok": True, "name": str(args["name"]), "value": res, "unit": ""}
        if action == "unregister":
            removed = DEFAULT_EFI_REGISTRY.unregister(str(args["name"]))
            return {"ok": removed, "name": str(args["name"]), "removed": removed}
        if action == "sdk_template":
            lang = str(args.get("language") or "rust").strip().lower()
            fn = str(args.get("name") or "my_efi_fn")
            code = efi_c_header(fn) if lang == "c" else efi_rust_template(fn)
            return {"ok": True, "language": lang, "name": fn, "source": code}
        raise ValueError(f"Unsupported efi_registry action: {action!r}")

    if name == "math_symbolic":
        return symbolic_eval_service(
            expression=str(args["expression"]),
            modifiers=args.get("modifiers"),
            variables=args.get("variables"),
            precision=int(args.get("precision", 6)),
        )

    raise KeyError(f"Unknown tool: {name}")


def handle_jsonrpc_message(msg: dict[str, Any]) -> dict[str, Any] | None:
    """Process a single MCP JSON-RPC 2.0 request/notification and return response dict (or None for notifications)."""
    method = msg.get("method")
    msg_id = msg.get("id")
    params = msg.get("params") or {}

    # Notifications (no id) require no response
    if msg_id is None:
        return None

    try:
        if method == "initialize":
            return {
                "jsonrpc": "2.0",
                "id": msg_id,
                "result": {
                    "protocolVersion": MCP_PROTOCOL_VERSION,
                    "capabilities": {"tools": {"listChanged": False}},
                    "serverInfo": {"name": "openmath-mcp", "version": __version__},
                },
            }

        if method == "ping":
            return {"jsonrpc": "2.0", "id": msg_id, "result": {}}

        if method == "tools/list":
            return {"jsonrpc": "2.0", "id": msg_id, "result": {"tools": TOOLS_SPEC}}

        if method == "tools/call":
            tool_name = params.get("name", "")
            tool_args = params.get("arguments") or {}
            try:
                payload = dispatch_tool_call(tool_name, tool_args)
                return {
                    "jsonrpc": "2.0",
                    "id": msg_id,
                    "result": {
                        "content": [
                            {"type": "text", "text": json.dumps(payload, ensure_ascii=False)}
                        ],
                        "structuredContent": payload,
                        "isError": not bool(payload.get("ok", True)),
                    },
                }
            except KeyError as exc:
                return {
                    "jsonrpc": "2.0",
                    "id": msg_id,
                    "error": {"code": -32601, "message": str(exc)},
                }
            except Exception as exc:
                err_payload = {"ok": False, "error": str(exc)}
                return {
                    "jsonrpc": "2.0",
                    "id": msg_id,
                    "result": {
                        "content": [{"type": "text", "text": json.dumps(err_payload, ensure_ascii=False)}],
                        "structuredContent": err_payload,
                        "isError": True,
                    },
                }

        return {
            "jsonrpc": "2.0",
            "id": msg_id,
            "error": {"code": -32601, "message": f"Method not found: {method}"},
        }
    except Exception as exc:
        return {
            "jsonrpc": "2.0",
            "id": msg_id,
            "error": {"code": -32603, "message": f"Internal error: {exc}"},
        }


def run_stdio_server(worker_pool: Any | None = None) -> None:
    """Run MCP server over newline-delimited JSON-RPC 2.0 stdin/stdout.

    When `OPENMATH_PROFILE=server` or `OPENMATH_ISOLATED_WORKER=1`, routes all worksheet and
    symbolic evaluations through `IsolatedEvalWorkerPool` with a per-message end-to-end deadline.
    """
    import os
    import time

    from openmath.engine.evaluator import isolated_eval_hook_context
    from openmath.engine.excel_io import excel_sandbox_context
    from openmath.server import _worker_isolation_enabled
    from openmath.server_worker import IsolatedEvalWorkerPool, WorkerConfig, request_deadline_context

    env_root = os.environ.get("OPENMATH_DATA_ROOT", "").strip()
    sb_root = (pathlib.Path(env_root) if env_root else pathlib.Path.cwd()).resolve()
    iso_on = _worker_isolation_enabled()
    owned_pool: IsolatedEvalWorkerPool | None = None
    active_pool = worker_pool
    if iso_on and active_pool is None:
        owned_pool = IsolatedEvalWorkerPool(WorkerConfig.from_env(sandbox_root=sb_root))
        active_pool = owned_pool

    eval_hook = (lambda ws: active_pool.evaluate(ws, sandbox_root=sb_root)) if (iso_on and active_pool is not None) else None
    sym_hook = (lambda args: active_pool.evaluate_symbolic(args, sandbox_root=sb_root)) if (iso_on and active_pool is not None) else None
    msg_timeout_s = (
        float(active_pool.config.timeout_sec)
        if (iso_on and active_pool is not None and hasattr(active_pool, "config"))
        else WorkerConfig.from_env().timeout_sec
    )

    try:
        with excel_sandbox_context(sb_root), isolated_eval_hook_context(eval_hook, sym_hook):
            for raw_line in sys.stdin:
                line = raw_line.strip()
                if not line:
                    continue
                try:
                    req = json.loads(line)
                except json.JSONDecodeError as exc:
                    err = {
                        "jsonrpc": "2.0",
                        "id": None,
                        "error": {"code": -32700, "message": f"Parse error: {exc}"},
                    }
                    sys.stdout.write(json.dumps(err, ensure_ascii=False) + "\n")
                    sys.stdout.flush()
                    continue

                dl = (time.monotonic() + max(0.05, msg_timeout_s)) if iso_on else None
                with request_deadline_context(dl):
                    if isinstance(req, list):
                        resps = [r for item in req if (r := handle_jsonrpc_message(item)) is not None]
                        if resps:
                            sys.stdout.write(json.dumps(resps, ensure_ascii=False) + "\n")
                            sys.stdout.flush()
                    else:
                        resp = handle_jsonrpc_message(req)
                        if resp is not None:
                            sys.stdout.write(json.dumps(resp, ensure_ascii=False) + "\n")
                            sys.stdout.flush()
    finally:
        if owned_pool is not None:
            owned_pool.shutdown()


def create_http_mcp_app():
    """Create a standalone FastAPI Streamable HTTP MCP application at POST /mcp with unified security guards."""
    import asyncio
    from contextlib import asynccontextmanager
    import os
    import threading

    from fastapi import Body, FastAPI, Request
    from fastapi.middleware.cors import CORSMiddleware
    from fastapi.responses import JSONResponse, Response

    from openmath.engine.evaluator import isolated_eval_hook_context
    from openmath.engine.excel_io import excel_sandbox_context
    from openmath.models import Worksheet
    from openmath.server import (
        _SlidingWindowRateLimiter,
        _check_request_auth,
        _effective_rate_limit_rpm,
        _enforce_streaming_body_limit,
        _is_protected_api_path,
        _normalize_api_path,
        _rate_limit_key,
        _resolve_cors_origins,
        _worker_isolation_enabled,
    )
    from openmath.server_worker import IsolatedEvalWorkerPool, WorkerConfig, request_deadline_context

    worker_pool_holder: dict[str, IsolatedEvalWorkerPool | None] = {"pool": None}
    worker_pool_lock = threading.Lock()

    def _sandbox_root() -> pathlib.Path:
        env_root = os.environ.get("OPENMATH_DATA_ROOT", "").strip()
        return (pathlib.Path(env_root) if env_root else pathlib.Path.cwd()).resolve()

    def _get_worker_pool() -> IsolatedEvalWorkerPool:
        with worker_pool_lock:
            pool = worker_pool_holder["pool"]
            if pool is None:
                cfg = WorkerConfig.from_env(sandbox_root=_sandbox_root())
                pool = IsolatedEvalWorkerPool(cfg)
                worker_pool_holder["pool"] = pool
            return pool

    def _isolated_eval_runner(ws: Worksheet) -> Worksheet:
        return _get_worker_pool().evaluate(ws, sandbox_root=_sandbox_root())

    def _isolated_symbolic_runner(args: dict[str, Any]) -> dict[str, Any]:
        return _get_worker_pool().evaluate_symbolic(args, sandbox_root=_sandbox_root())

    @asynccontextmanager
    async def _mcp_lifespan(_app: FastAPI):
        try:
            yield
        finally:
            pool = worker_pool_holder.get("pool")
            if pool is not None:
                pool.shutdown()
                worker_pool_holder["pool"] = None

    mcp_app = FastAPI(title="openmath-mcp", version=__version__, lifespan=_mcp_lifespan)
    mcp_app.state.worker_pool_holder = worker_pool_holder
    mcp_app.add_middleware(
        CORSMiddleware,
        allow_origins=_resolve_cors_origins(),
        allow_credentials=False,
        allow_methods=["GET", "POST", "OPTIONS"],
        allow_headers=["Authorization", "Content-Type", "X-OpenMath-Token"],
    )

    max_conc = max(1, int(os.environ.get("OPENMATH_MAX_CONCURRENT_EVALS", "16") or "16"))
    mcp_semaphore = asyncio.Semaphore(max_conc)
    rate_window_sec = float(os.environ.get("OPENMATH_RATE_LIMIT_WINDOW_SEC", "60") or "60")
    rate_max_buckets = int(os.environ.get("OPENMATH_RATE_LIMIT_MAX_BUCKETS", "4096") or "4096")
    rate_limiter = _SlidingWindowRateLimiter(window_sec=rate_window_sec, max_buckets=rate_max_buckets)

    @mcp_app.middleware("http")
    async def _mcp_security_middleware(request: Request, call_next: Any) -> Response:
        norm_path = _normalize_api_path(request.url.path)
        if request.method != "OPTIONS":
            auth_err = _check_request_auth(norm_path, request.headers, request.query_params)
            if auth_err is not None:
                code, msg = auth_err
                return JSONResponse(status_code=code, content={"detail": msg})

        max_body = max(
            256,
            int(os.environ.get("OPENMATH_MAX_BODY_BYTES", str(32 * 1024 * 1024)) or str(32 * 1024 * 1024)),
        )
        body_err = await _enforce_streaming_body_limit(request, max_body)
        if body_err is not None:
            return body_err

        rl_limit = _effective_rate_limit_rpm()
        rl_remaining: int | None = None
        if rl_limit > 0 and request.method != "OPTIONS" and _is_protected_api_path(norm_path):
            allowed, remaining, retry_after = rate_limiter.check(_rate_limit_key(request), rl_limit)
            if not allowed:
                return JSONResponse(
                    status_code=429,
                    content={"detail": f"Rate limit exceeded ({rl_limit} requests per window). Retry later."},
                    headers={
                        "Retry-After": str(retry_after),
                        "X-RateLimit-Limit": str(rl_limit),
                        "X-RateLimit-Remaining": "0",
                    },
                )
            rl_remaining = remaining

        import time as _time

        iso_on = _worker_isolation_enabled()
        eval_hook = _isolated_eval_runner if iso_on else None
        sym_hook = _isolated_symbolic_runner if iso_on else None
        _pool_obj = worker_pool_holder.get("pool")
        _pool_cfg = getattr(_pool_obj, "config", None)
        req_timeout_s = (
            float(_pool_cfg.timeout_sec)
            if _pool_cfg is not None
            else WorkerConfig.from_env().timeout_sec
        )
        req_deadline = (_time.monotonic() + max(0.05, req_timeout_s)) if iso_on else None
        if req_deadline is not None:
            rem_sem = req_deadline - _time.monotonic()
            if rem_sem <= 0.0:
                return JSONResponse(
                    status_code=504,
                    content={"detail": f"MCP request timed out after {req_timeout_s:.2f}s."},
                )
            try:
                await asyncio.wait_for(mcp_semaphore.acquire(), timeout=rem_sem)
            except asyncio.TimeoutError:
                return JSONResponse(
                    status_code=504,
                    content={"detail": f"MCP request timed out after {req_timeout_s:.2f}s waiting for concurrency slot."},
                )
        else:
            await mcp_semaphore.acquire()
        try:
            with (
                excel_sandbox_context(_sandbox_root()),
                isolated_eval_hook_context(eval_hook, sym_hook),
                request_deadline_context(req_deadline),
            ):
                resp = await call_next(request)
        finally:
            mcp_semaphore.release()
        resp.headers.setdefault("X-Content-Type-Options", "nosniff")
        resp.headers.setdefault("X-Frame-Options", "SAMEORIGIN")
        resp.headers.setdefault("Referrer-Policy", "no-referrer")
        if rl_remaining is not None:
            resp.headers["X-RateLimit-Limit"] = str(rl_limit)
            resp.headers["X-RateLimit-Remaining"] = str(rl_remaining)
        return resp

    @mcp_app.get("/api/health")
    def mcp_health() -> dict[str, Any]:
        profile = os.environ.get("OPENMATH_PROFILE", "desktop").strip().lower() or "desktop"
        auth_enabled = bool(os.environ.get("OPENMATH_API_TOKEN", "").strip())
        return {
            "status": "ok",
            "version": __version__,
            "profile": profile,
            "auth_enabled": auth_enabled,
            "worker_isolation": _worker_isolation_enabled(),
        }

    @mcp_app.post("/mcp")
    async def mcp_endpoint(body: Any = Body(...)):
        if isinstance(body, list):
            responses = []
            for item in body:
                r = await asyncio.to_thread(handle_jsonrpc_message, item)
                if r is not None:
                    responses.append(r)
            return JSONResponse(content=responses, status_code=200 if responses else 202)
        resp = await asyncio.to_thread(handle_jsonrpc_message, body)
        if resp is None:
            return Response(status_code=202)
        return JSONResponse(content=resp)

    return mcp_app


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="openmath-mcp",
        description="OpenMath Model Context Protocol (MCP) server (stdio & Streamable HTTP).",
    )
    parser.add_argument(
        "--transport",
        choices=["stdio", "http"],
        default="stdio",
        help="MCP transport mode (default: stdio)",
    )
    parser.add_argument("--host", default="127.0.0.1", help="HTTP bind host (for --transport http)")
    parser.add_argument("--port", type=int, default=8766, help="HTTP bind port (for --transport http)")
    args = parser.parse_args(argv)

    if args.transport == "stdio":
        run_stdio_server()
        return 0

    import uvicorn

    uvicorn.run(create_http_mcp_app(), host=args.host, port=args.port, reload=False)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
