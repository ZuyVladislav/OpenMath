# OpenMath CLI, REST API & MCP Reference

Complete reference for the OpenMath command-line interface (`openmath`), HTTP REST API (`/api/*`), and Model Context Protocol server (`/mcp` / stdio).

## 1. CLI Commands (`openmath`)

### Server & Evaluation

| Command | Description |
|---|---|
| `openmath serve [--host 127.0.0.1] [--port 8000]` | Start the FastAPI web server, REST API, and interactive 2D WYSIWYG editor. |
| `openmath eval <input> [-o out.omath.json]` | Evaluate `.omath.json` or `.mcdx` top-to-bottom with Pint physical units. |
| `openmath inspect-mcdx <file.mcdx> [--validate]` | Inspect `.mcdx` structure, regions, and run XSD / OPC schema validation. |

### Conversion, Export & Batch Generation

| Command | Description |
|---|---|
| `openmath export <input> -o <out>` | Export evaluated sheet to `.mcdx`, `.pdf`, `.docx`, `.xlsx`, `.tex`, `.md`, `.html`, `.py`, `.m`, or `.json`. |
| `openmath convert <input> <output> [--lint] [--strict] [--scad-template ...]` | Universal converter supporting `.omath.json`, `.mcdx`, SMath `.sm`, MATLAB/Octave `.m`, and Jupyter `.ipynb` inputs into `.omath.json`, `.mcdx`, `.pdf`, `.docx`, `.xlsx`, `.tex`, `.md`, `.html`, `.py`, `.m`, or `.scad`. |
| `openmath batch <template> --variants <file.json\|.csv\|.xlsx> --out-dir <dir> [--formats omath,mcdx,pdf,docx] [--outputs a,b] [--workers N] [--merge-pdf]` | Recalculate N parametric variants (single- or multi-threaded) and generate deliverables, optional combined `Batch Album.pdf`, and `summary.csv` / `summary.json` / `summary.xlsx`. |
| `openmath watch <sheet> --to <out1> [--to <out2>] [--lint] [--strict] [--interval 0.5] [--once]` | Watch a calculation sheet for changes and auto-rebuild PDF, DOCX, HTML, XLSX, MCDX, LaTeX, or Markdown outputs. |
| `openmath bundle <inputs...> -o <dir\|out.zip> [--pdf] [--strict] [--title "..."]` | Assemble multiple calculation sheets into a signed project deliverable portfolio (`index.html`, `summary.xlsx`, `project_manifest.json`, optional PDFs). |

### Optimization, Bill of Materials, Units & Diagnostics

| Command | Description |
|---|---|
| `openmath optimize <input> --var name=low:high [--minimize obj \| --maximize obj] [--constraint "expr <= val"] [--method auto\|slsqp\|nelder-mead\|differential_evolution] [-o out.omath.json] [--json]` | Optimize numeric input variables of a calculation sheet subject to inequality constraints while preserving Pint physical units. |
| `openmath bom <input> [-o spec.csv\|spec.xlsx\|spec.json] [--json]` | Extract a GOST Bill of Materials / Specification from catalog calls, BOM tables, and mass outputs. |
| `openmath units "<expr>" --to <unit> [--catalog] [--json]` | Convert physical quantities across SI, GOST, and USCS engineering units. |
| `openmath doctor [--json]` | Diagnose Python packages, `web/dist`, official examples, `openmath.toml`, plugins, CAD bridges, and run an engine self-test. |
| `openmath init [--dir .] [--org "..."] [--author "..."] [--checker "..."] [--title-page] [--force]` | Create a project-level `openmath.toml` defaults file. |
| `openmath checks <input> [--strict] [--json]` | Extract normative Design Checks (inequalities, utilization %, safety factors PASS/FAIL). |

### Quality Assurance, Diff & Integrity Sign-Off

| Command | Description |
|---|---|
| `openmath lint <input> [--json] [--strict]` | Check evaluation errors, unused definitions, A4/GOST layout bounds, and overlapping regions. |
| `openmath diff <old> <new> [--json] [--html diff.html] [--md diff.md] [--changed-only]` | Semantic engineering revision diff with Pint-converted numeric deltas (`delta_abs`, `delta_pct`). |
| `openmath sign <input> --author "<name>" [--role "..."] [--comment "..."] [--sig-out ...] [--embed]` | Generate a canonical SHA-256 sign-off stamp (`.omath.sig.json` or embedded metadata). |
| `openmath verify <input> [--sig ...] [--strict] [--json]` | Verify SHA-256 integrity hashes and calculation reproducibility against tampering. |

### Scaffolding & Plugins

| Command | Description |
|---|---|
| `openmath new --list` | List built-in GOST calculation templates (`gost-report`, `sopromat-beam`, `cad-part`, `batch-study`). |
| `openmath new <template> -o <out> [--title "..."] [--author "..."]` | Generate a lint-clean starter `.omath.json` (plus `variants.xlsx` for `batch-study`). |
| `openmath plugins list [--dir <dir>] [--entry-points] [--json]` | List registered custom user plugin functions. |

### Parametric CAD & 3D Geometry (`openmath cad ...`)

| Command | Description |
|---|---|
| `openmath cad doctor [--json]` | Check CAD bridge readiness (Pint, lxml, FreeCAD, FreeCADCmd, pywin32, KOMPAS-3D). |
| `openmath cad inspect <model>` | Read parametric variables from `.m3d`/`.a3d`, `.FCStd`, or `.cad.json`. |
| `openmath cad export <sheet> -t <target> [--backend auto\|kompas3d\|freecad\|json] [--role output\|input\|all] [--vars ...] [--map ...] [--unit ...] [--emit-macro]` | Push evaluated OpenMath parameters into KOMPAS-3D, FreeCAD, or JSON manifest with Pint conversion. |
| `openmath cad import <sheet> -s <source> [-o updated.omath.json] [--all-vars]` | Pull modified CAD dimensions back into OpenMath inputs and recalculate. |
| `openmath cad template <shaft\|ibeam\|flange\|plate> -o <out.FCStd> [--container both\|spreadsheet\|varset\|partdesign] [--set k=v]` | Generate ready-to-use parametric GOST `.FCStd` starter models. |
| `openmath cad dxf <ibeam\|channel\|angle\|flange\|pipe\|box> [--profile 20] [--set ...] -o <out.dxf>` | Export 2D DXF R12 (AC1009) cross-sections of GOST profiles. |
| `openmath cad openscad <sheet> --template <generic\|shaft\|flange\|ibeam\|plate> -o <out.scad>` | Generate parametric OpenSCAD 3D source scripts from a calculation sheet. |
| `openmath cad stl <shaft\|ibeam\|flange\|plate> [--sheet <sheet>] [--set ...] [--binary] [--segments 32] -o <out.stl>` | Export watertight ASCII or Binary 3D STL meshes with verified unit normals and volume. |
| `openmath cad table <sheet> --format <solidworks\|inventor\|tflex> [--vars ...] -o <out>` | Export parametric CAD tables for SolidWorks (`.txt`/`.xlsx`), Autodesk Inventor (`.xml`), or T-FLEX CAD (`.txt`). |

## 2. REST API Endpoints

### Core Worksheet & Publishing API

| Method & Path | Purpose |
|---|---|
| `GET /api/health` | Service status, version, and engine readiness. |
| `GET /api/doctor` | Full environment, package, CAD bridge, plugin, and engine self-test diagnostics. |
| `POST /api/evaluate` | Evaluate an inline `Worksheet` JSON payload and return results + SVG plots. |
| `POST /api/checks` | Extract automatic normative Design Checks (utilization %, safety factors, inequalities). |
| `POST /api/optimize` | Run constrained parameter optimization (`OptimizeRequest` -> `OptimizeResult` with convergence history). |
| `GET /api/units/catalog` | Return categorized SI, GOST, and USCS engineering units catalog. |
| `POST /api/units/convert` | Convert a physical quantity string into a target engineering unit. |
| `GET /api/examples` | List all shipped official calculation examples. |
| `GET /api/examples/{example_id}` | Load and evaluate an official example worksheet. |
| `POST /api/import/mcdx` | Upload and parse a Mathcad Prime `.mcdx` archive into OpenMath JSON. |
| `POST /api/import/smath` | Upload and parse an SMath Studio `.sm` XML worksheet into OpenMath JSON. |
| `POST /api/import/matlab` | Upload and parse a MATLAB / GNU Octave `.m` script into OpenMath JSON. |
| `POST /api/import/ipynb` | Upload and parse a Jupyter Notebook `.ipynb` into OpenMath JSON. |
| `POST /api/import/table` | Upload a `.csv` or `.xlsx` file as a structured `TableRegion`. |
| `POST /api/inspect/mcdx` | Inspect `.mcdx` metadata and OPC/XSD structure. |
| `POST /api/export/mcdx` | Export `Worksheet` to `.mcdx`. |
| `POST /api/export/pdf` | Export `Worksheet` to monochrome vector A4/GOST `.pdf`. |
| `POST /api/export/docx` | Export `Worksheet` to Word `.docx` with native OMML equations. |
| `POST /api/export/xlsx` | Export `Worksheet` to a 3-sheet business Excel `.xlsx` workbook. |
| `POST /api/export/latex` | Export `Worksheet` to standalone LaTeX `.tex`. |
| `POST /api/export/markdown` | Export `Worksheet` to Markdown `.md` with embedded SVG plots. |
| `POST /api/export/html` | Export `Worksheet` to offline standalone `.html` with Presentation MathML. |
| `POST /api/export/python` | Export `Worksheet` to a runnable standalone Python `.py` script. |
| `POST /api/export/matlab` | Export `Worksheet` to a MATLAB / GNU Octave `.m` script. |
| `POST /api/export/bom` | Export GOST Bill of Materials / Specification (`?format=xlsx\|csv\|json`). |
| `POST /api/portfolio/bundle` | Bundle multiple worksheets into a project deliverable ZIP (`index.html`, `summary.xlsx`, PDFs). |
| `POST /api/batch/preview` | Preview recalculated outputs for a batch of input variants. |
| `POST /api/batch/zip` | Download a `.zip` bundle with variant deliverables and `summary.xlsx`. |
| `POST /api/lint` | Run the engineering linter on a `Worksheet`. |
| `POST /api/diff` | Compute semantic revision diff between two worksheets (`json`, `html`, `md`). |
| `POST /api/sign` | Create a canonical SHA-256 sign-off stamp for a worksheet. |
| `POST /api/verify` | Verify worksheet SHA-256 stamp and calculation reproducibility. |

### CAD REST API (`/api/cad/*`)

| Method & Path | Purpose |
|---|---|
| `GET /api/cad/doctor` | Environment diagnostics for KOMPAS-3D, FreeCAD, Pint, and lxml. |
| `GET /api/cad/templates` | List built-in GOST 3D parametric CAD templates. |
| `POST /api/cad/templates/{kind}` | Generate a parametric `.FCStd` template (`shaft`, `ibeam`, `flange`, `plate`). |
| `POST /api/cad/inspect` | Inspect uploaded `.FCStd` or `.cad.json` parameters. |
| `POST /api/cad/export` | Export computed worksheet parameters to `.FCStd`, KOMPAS-3D, or JSON manifest. |
| `POST /api/cad/import` | Import CAD parameters back into a worksheet and recalculate. |
| `POST /api/cad/batch` | Batch-generate updated `.FCStd` models as a `.zip` archive. |
| `POST /api/cad/dxf` | Generate 2D DXF R12 profile drawings. |
| `POST /api/cad/openscad` | Generate parametric `.scad` 3D scripts. |
| `POST /api/cad/stl` | Generate watertight 3D STL meshes (ASCII/Binary or JSON metadata + base64). |
| `POST /api/cad/table` | Export SolidWorks (`.txt`/`.xlsx`), Inventor (`.xml`), or T-FLEX (`.txt`) tables. |

## 3. MCP Server (`POST /mcp` and `openmath-mcp` stdio)

OpenMath exposes a JSON-RPC 2.0 MCP server (`protocolVersion: "2025-03-26"`) with engineering tools:

- `math_open_mcdx` — open and evaluate `.mcdx` or `.omath.json`.
- `math_create_sheet` — create and evaluate a new calculation sheet from structured expressions.
- `math_evaluate` — recalculate a sheet with optional input parameter overrides.
- `math_solve` — solve nonlinear equations and constrained optimization problems with physical units.
- `math_export` — export to `mcdx`, `pdf`, `docx`, `xlsx`, `latex`, `markdown`, `html`, or `omath`.
- `math_batch_variants` — recalculate 1..N parametric variants with summary spreadsheets.
- `lint_worksheet` — run engineering & A4/GOST layout diagnostics.
- `diff_worksheets` — compute semantic revision diffs between two calculation versions.
- `cad_sync_variables` — inspect, export, or import parameters with KOMPAS-3D, FreeCAD, or JSON manifests.
- `design_checks` — extract normative Design Checks (utilization %, safety factors, PASS/FAIL inequalities).
- `sign_and_verify` — create or verify canonical SHA-256 integrity sign-off stamps.
- `search_standards` — search built-in GOST, SP, Eurocode 3, and physics/solver functions by keyword.
- `optimize_worksheet` — optimize numeric sheet inputs subject to inequality constraints with Pint units.
- `export_bom` — extract GOST Bill of Materials / Specification to JSON, CSV, or XLSX.
- `system_doctor` — run environment, package, CAD bridge, plugin, and engine self-test diagnostics.
