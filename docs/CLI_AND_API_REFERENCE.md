# OpenMath CLI, REST API & MCP Reference

Complete reference for the OpenMath command-line interface (`openmath`), HTTP REST API (`/api/*`, 89 paths / 92 operations + WebSocket/SSE live sessions), and Model Context Protocol server (`POST /mcp` / `openmath-mcp` stdio, 28 tools).

See also: [ARCHITECTURE.md](ARCHITECTURE.md), [CAD_INTEGRATION.md](CAD_INTEGRATION.md), [VERIFICATION_BOOK.md](VERIFICATION_BOOK.md), [FUNCTION_REFERENCE.md](FUNCTION_REFERENCE.md), [MIGRATION_FROM_MATHCAD.md](MIGRATION_FROM_MATHCAD.md), [SDK_AND_PLUGINS.md](SDK_AND_PLUGINS.md).

## 1. CLI Commands (`openmath`)

### Server & Evaluation

| Command | Description |
|---|---|
| `openmath serve [--host 127.0.0.1] [--port 8000]` | Start the FastAPI web server, REST API, and interactive 2D WYSIWYG editor. |
| `openmath eval <input> [-o out.omath.json]` | Evaluate `.omath.json` or `.mcdx` top-to-bottom with Pint physical units. |
| `openmath inspect-mcdx <file.mcdx> [--validate]` | Inspect `.mcdx` structure, regions, and run XSD / OPC schema validation. |

### Conversion, Export, Migration & Batch Generation

| Command | Description |
|---|---|
| `openmath export <input> -o <out> [--latex-template article\|gost\|ieee] [--signed]` | Export evaluated sheet to `.mcdx`, `.pdf`, `.docx`, `.xlsx`, `.ipynb`, `.tex` (with `article`/`gost`/`ieee` templates), `.md`, `.html`, `.py`, `.m`, or `.json`. Use `--signed` to embed a monochrome SHA-256 verification stamp & vector barcode in `.pdf` / `.html`. |
| `openmath convert <input> <output> [--lint] [--strict] [--scad-template ...] [--latex-template article\|gost\|ieee] [--signed]` | Universal converter supporting `.omath.json`, `.mcdx`, SMath `.sm`, MATLAB/Octave `.m`, Excel `.xlsx`, CSV/TSV (`.csv`/`.tsv`), and Jupyter `.ipynb` inputs into `.omath.json`, `.mcdx`, `.pdf`, `.docx`, `.xlsx`, `.ipynb`, `.tex`, `.md`, `.html`, `.py`, `.m`, or `.scad`. |
| `openmath convert-dir <src_dir> <out_dir> --to omath\|pdf\|docx\|html\|mcdx\|ipynb [--workers N] [--json]` | Recursively batch-convert directories of `.mcdx`, `.sm`, `.m`, `.xlsx`, `.ipynb`, `.csv`, `.tsv`, and `.omath.json` files in parallel (`ThreadPoolExecutor`) with structured migration reporting. |
| `openmath batch <template> --variants <file.json\|.csv\|.xlsx> --out-dir <dir> [--formats omath,mcdx,pdf,docx] [--outputs a,b] [--workers N] [--merge-pdf]` | Recalculate N parametric variants (single- or multi-threaded) and generate deliverables, optional combined `Batch Album.pdf`, and `summary.csv` / `summary.json` / `summary.xlsx`. |
| `openmath watch <sheet> --to <out1> [--to <out2>] [--lint] [--strict] [--interval 0.5] [--once]` | Watch a calculation sheet for changes and auto-rebuild PDF, DOCX, HTML, XLSX, MCDX, LaTeX, or Markdown outputs. |
| `openmath bundle <inputs...> -o <dir\|out.zip> [--pdf] [--strict] [--title "..."]` | Assemble multiple calculation sheets into a signed project deliverable portfolio (`index.html`, `summary.xlsx`, `project_manifest.json`, optional PDFs). |
| `openmath gallery [source_dir] -o <gallery.html> [--title "..."] [--json]` | Generate a standalone offline searchable HTML portal / catalog for a folder of calculation sheets with Grade A/B/C badges. |

### Quality Assurance, Verification, Regression Testing & CI/CD

| Command | Description |
|---|---|
| `openmath lint <input> [--json] [--strict]` | Check evaluation errors, unused definitions, A4/GOST layout bounds, and overlapping regions. |
| `openmath checks <input> [--strict] [--json]` | Extract normative Design Checks (inequalities, utilization %, safety factors PASS/FAIL). |
| `openmath audit <input> [--json]` | Run comprehensive engineering quality audit (0..100 score, grade A..D, lint + checks + documentation + GOST stamp). |
| `openmath test [paths...] [--junit-xml report.xml] [--json]` | Run declarative `.omath.test.json` engineering regression test suites with Pint unit assertions, strict lint, Grade checks, and CI/CD JUnit XML output. |
| `openmath verify-benchmarks [--write-doc docs/VERIFICATION_BOOK.md] [--json]` | Run the automated OpenMath Engineering Verification Book (500 analytical & GOST/SP benchmarks). |
| `openmath handbook [--write-doc docs/FUNCTION_REFERENCE.md] [--json]` | Generate or inspect the complete Markdown function reference across all 45 engineering domains (235 canonical functions). |
| `openmath ci-init --provider github\|gitlab [-o <path>] [--sheets-dir ...] [--suite ...] [--json]` | Generate ready-to-use GitHub Actions (`.github/workflows/openmath-check.yml`) or GitLab CI (`.gitlab-ci.yml`) verification pipelines (`lint --strict`, `test --junit-xml`, `audit`, `bundle`). |
| `openmath diff <old> <new> [--json] [--html diff.html] [--md diff.md] [--pdf diff.pdf] [--changed-only]` | Semantic engineering revision diff with Pint-converted numeric deltas (`delta_abs`, `delta_pct`) and vector PDF protocol export. |
| `openmath sign <input> --author "<name>" [--role "..."] [--comment "..."] [--sig-out ...] [--embed]` | Generate a canonical SHA-256 sign-off stamp (`.omath.sig.json` or embedded metadata). |
| `openmath verify <input> [--sig ...] [--strict] [--json]` | Verify SHA-256 integrity hashes and calculation reproducibility against tampering. |

### Optimization, Bill of Materials, Units & Diagnostics

| Command | Description |
|---|---|
| `openmath optimize <input> --var name=low:high [--minimize obj \| --maximize obj] [--constraint "expr <= val"] [--method auto\|slsqp\|nelder-mead\|differential_evolution] [-o out.omath.json] [--json]` | Optimize numeric input variables of a calculation sheet subject to inequality constraints while preserving Pint physical units. |
| `openmath bom <input> [-o spec.csv\|spec.xlsx\|spec.docx\|spec.json] [--format csv\|xlsx\|docx\|json] [--json]` | Extract a GOST Bill of Materials / Specification to CSV, Excel `.xlsx`, strict monochrome GOST Word `.docx`, or JSON. |
| `openmath units "<expr>" --to <unit> [--catalog] [--json]` | Convert physical quantities across SI, GOST, and USCS engineering units. |
| `openmath doctor [--json]` | Diagnose Python packages, `web/dist`, official examples, `openmath.toml`, plugins, CAD bridges, and run an engine self-test. |
| `openmath init [--dir .] [--org "..."] [--author "..."] [--checker "..."] [--title-page] [--force]` | Create a project-level `openmath.toml` defaults file. |

### Scaffolding & Plugins

| Command | Description |
|---|---|
| `openmath new --list` | List built-in GOST calculation templates (`gost-report`, `sopromat-beam`, `cad-part`, `batch-study`). |
| `openmath new <template> -o <out> [--title "..."] [--author "..."]` | Generate a lint-clean starter `.omath.json` (plus `variants.xlsx` for `batch-study`). |
| `openmath plugins list [--dir <dir>] [--entry-points] [--json]` | List registered custom user plugin functions. |
| `openmath sbom [--format cyclonedx\|summary] [-o <out.json>] [--include-dev] [--json]` | Generate CycloneDX 1.5 SBOM and SPDX license inventory across Python, Rust `openmath-excel`, Web, and binary runtime notices. |

### Parametric CAD & 3D Geometry (`openmath cad ...`)

| Command | Description |
|---|---|
| `openmath cad doctor [--json]` | Check CAD bridge readiness (Pint, lxml, FreeCAD, FreeCADCmd, pywin32, KOMPAS-3D). |
| `openmath cad inspect <model>` | Read parametric variables from `.m3d`/`.a3d`, `.FCStd`, or `.cad.json`. |
| `openmath cad export <sheet> -t <target> [--backend auto\|kompas3d\|freecad\|json] [--role output\|input\|all] [--vars ...] [--map ...] [--unit ...] [--emit-macro]` | Push evaluated OpenMath parameters into KOMPAS-3D, FreeCAD, or JSON manifest with Pint conversion. |
| `openmath cad import <sheet> -s <source> [-o updated.omath.json] [--all-vars]` | Pull modified CAD dimensions back into OpenMath inputs and recalculate. |
| `openmath cad template <shaft\|ibeam\|flange\|plate> -o <out.FCStd> [--container both\|spreadsheet\|varset\|partdesign] [--set k=v]` | Generate ready-to-use parametric GOST `.FCStd` starter models. |
| `openmath cad dxf <ibeam\|channel\|angle\|flange\|pipe\|box\|flange_drawing\|beam_elevation> [--profile 20] [--set ...] [--gost-frame] [--designation ...] [--material ...] [--author ...] -o <out.dxf>` | Export 2D DXF R12 (AC1009) GOST cross-sections and layered engineering drawings (`CONTOUR`/`AXIS`/`DIMENSIONS`/`TEXT`/`FRAME`) with optional GOST 2.104 border & title block. |
| `openmath cad openscad <sheet> --template <generic\|shaft\|flange\|ibeam\|plate> -o <out.scad>` | Generate parametric OpenSCAD 3D source scripts from a calculation sheet. |
| `openmath cad stl <shaft\|ibeam\|flange\|plate\|spur_gear\|pressure_vessel> [--sheet <sheet>] [--set ...] [--binary] [--segments 32] -o <out.stl>` | Export watertight ASCII or Binary 3D STL meshes with verified unit normals and volume. |
| `openmath cad table <sheet> --format <solidworks\|inventor\|tflex> [--vars ...] -o <out>` | Export parametric CAD tables for SolidWorks (`.txt`/`.xlsx`), Autodesk Inventor (`.xml`), or T-FLEX CAD (`.txt`). |
| `openmath cad step-macro <shaft\|ibeam\|flange\|plate> [--sheet <sheet>] [--set ...] [--step-out ...] -o <out.FCMacro>` | Generate headless FreeCAD B-Rep `.FCMacro` scripts exporting STEP AP214 geometry. |
| `openmath cad kompas-export <sheet> -o <out.csv\|out.xlsx> [--format csv\|xlsx] [--vars ...] [--role all] [--unit ...] [--unit-lang ru\|en]` | Export worksheet parameters as a KOMPAS-3D external variables table (`.csv` UTF-8 BOM or monochrome `.xlsx`) with units and comments. |
| `openmath cad kompas-import <sheet> -s <vars.csv\|vars.xlsx> [-o <out.omath.json>] [--only-inputs] [--add-missing]` | Import a KOMPAS-3D external variables table (`.csv`/`.xlsx`) back into a worksheet, preserving units/comments, and recalculate. |

## 2. REST API Endpoints (90 Paths / 93 Operations + WebSocket)

### Core Worksheet, QA, Gallery & Publishing API

| Method & Path | Purpose |
|---|---|
| `GET /api/health` | Service status, version, server profile, worker isolation, rate-limit settings, and active Excel backend (`rust_ironcalc`/`python`). |
| `GET /api/sbom` | Generate CycloneDX 1.5 JSON SBOM (`?format=cyclonedx`) or license summary (`?format=summary`). |
| `GET /api/doctor` | Full environment, package, CAD bridge, plugin, and engine self-test diagnostics. |
| `GET /api/initial-file` | Return startup worksheet path when launched from desktop/CLI file association. |
| `GET /api/verify-benchmarks` | Run the automated Verification Book benchmarks and return structured JSON results. |
| `GET /api/gallery/html` | Render standalone offline HTML gallery portal of shipped calculation sheets. |
| `POST /api/evaluate` | Evaluate an inline `Worksheet` JSON payload and return results + SVG plots. |
| `POST /api/checks` | Extract automatic normative Design Checks (utilization %, safety factors, inequalities). |
| `POST /api/audit` | Run comprehensive engineering readiness audit (score 0..100, grade A..D, findings). |
| `POST /api/test/run` | Execute `.omath.test.json` or inline declarative regression test cases. |
| `POST /api/optimize` | Run constrained parameter optimization (`OptimizeRequest` -> `OptimizeResult` with convergence history). |
| `GET /api/units/catalog` | Return categorized SI, GOST, and USCS engineering units catalog. |
| `POST /api/units/convert` | Convert a physical quantity string into a target engineering unit. |
| `GET /api/examples` | List all shipped official calculation examples. |
| `GET /api/examples/{example_id}` | Load and evaluate an official example worksheet. |
| `GET /api/templates` | List built-in project templates. |
| `POST /api/templates/{name}` | Instantiate a built-in template worksheet. |
| `GET /api/scaffold/templates` | List GOST scaffold wizard templates. |
| `POST /api/scaffold/create` | Create a new scaffolded GOST worksheet from wizard parameters. |
| `POST /api/import/mcdx` | Upload and parse a Mathcad Prime `.mcdx` archive into OpenMath JSON. |
| `POST /api/import/xmcd` | Upload and parse a Mathcad 12/13/14/15 `.xmcd` XML worksheet into OpenMath JSON. |
| `POST /api/import/smath` | Upload and parse an SMath Studio `.sm` XML worksheet into OpenMath JSON. |
| `POST /api/import/matlab` | Upload and parse a MATLAB / GNU Octave `.m` script into OpenMath JSON. |
| `POST /api/import/xlsx` | Upload and parse an Excel `.xlsx` calculation sheet or data table into OpenMath JSON. |
| `POST /api/import/csv` | Upload and parse experimental `.csv`/`.tsv` sensor data (table, Pint vectors, stats & 2D plot). |
| `POST /api/import/ipynb` | Upload and parse a Jupyter Notebook `.ipynb` into OpenMath JSON. |
| `POST /api/import/table` | Upload a `.csv` or `.xlsx` file as a structured `TableRegion`. |
| `POST /api/inspect/mcdx` | Inspect `.mcdx` metadata and OPC/XSD structure. |
| `POST /api/inspect/xmcd` | Inspect `.xmcd` metadata, settings, and region summary. |
| `POST /api/export/mcdx` | Export `Worksheet` to `.mcdx`. |
| `POST /api/export/pdf` | Export `Worksheet` to monochrome vector A4/GOST `.pdf` (`?signed=true` for SHA-256 stamp & barcode). |
| `POST /api/export/docx` | Export `Worksheet` to Word `.docx` with native OMML equations and GOST Design Checks table. |
| `POST /api/export/xlsx` | Export `Worksheet` to a 3-sheet business Excel `.xlsx` workbook. |
| `POST /api/export/ipynb` | Export `Worksheet` to executable `nbformat 4.5` Jupyter Notebook `.ipynb`. |
| `POST /api/export/latex` | Export `Worksheet` to standalone LaTeX `.tex` (`?template=article\|gost\|ieee`). |
| `POST /api/export/markdown` | Export `Worksheet` to Markdown `.md` with embedded SVG plots. |
| `POST /api/export/html` | Export `Worksheet` to offline standalone `.html` with Presentation MathML (`?signed=true` for SHA-256 stamp). |
| `POST /api/export/python` | Export `Worksheet` to a runnable standalone Python `.py` script. |
| `POST /api/export/matlab` | Export `Worksheet` to a MATLAB / GNU Octave `.m` script. |
| `POST /api/export/bom` | Export GOST Bill of Materials / Specification (`?format=xlsx\|docx\|csv\|json`). |
| `POST /api/portfolio/bundle` | Bundle multiple worksheets into a project deliverable ZIP (`index.html`, `summary.xlsx`, PDFs). |
| `POST /api/batch/preview` | Preview recalculated outputs for a batch of input variants. |
| `POST /api/batch/zip` | Download a `.zip` bundle with variant deliverables and `summary.xlsx`. |
| `POST /api/lint` | Run the engineering linter on a `Worksheet`. |
| `POST /api/diff` | Compute semantic revision diff between two worksheets (`json`, `html`, `md`). |
| `POST /api/diff/pdf` | Export a monochrome vector A4 PDF revision diff protocol between two worksheets. |
| `POST /api/sign` | Create a canonical SHA-256 sign-off stamp for a worksheet. |
| `POST /api/verify` | Verify worksheet SHA-256 stamp and calculation reproducibility. |
| `POST /api/table/parse-clipboard` | Parse pasted Excel TSV, CSV, or Word HTML `<table>` preserving column units. |
| `POST /api/table/format-clipboard` | Format a table/matrix into Excel TSV and monochrome Word HTML `<table>` with units. |
| `POST /api/excel-component/export-xlsx` | Export a live ExcelComponent grid (preserving Excel `=...` formulas and cached values) to `.xlsx`. |
| `POST /api/excel-component/import-xlsx` | Import an `.xlsx` workbook into a live ExcelComponent grid preserving `=...` formulas and base64 archive. |
| `GET /api/bridge/info` | Open Core Local Bridge API version, registered connectors, and active plugin count. |
| `POST /api/bridge/sync` | Synchronize typed parameters with physical units between external CAD/CAE tools and a worksheet. |
| `GET /api/gost/handbook` | Searchable GOST engineering handbook (rolled steel profiles, ESDP fits, M3..M64 metric threads, steels, aluminum, concrete, rebar) with SI formula snippets. |
| `GET /api/gost/fit` | Compute GOST 25346 / 25347 (ISO 286) hole/shaft deviations, clearances/interferences, and ready-to-insert SI formulas for a nominal diameter (1..500 mm). |
| `POST /api/area/lock` | Encrypt a collapsible Area and its enclosed child regions with AES-256-GCM + PBKDF2-HMAC-SHA256 (`Protect Area`). |
| `POST /api/area/unlock` | Verify password and decrypt a protected Area, restoring all enclosed child regions (HTTP 403 on wrong password). |
| `POST /api/sessions` | Create a stateful live worksheet session synced over WebSocket/SSE. |
| `GET /api/sessions` | List active live sessions with versions and subscriber counts. |
| `GET /api/sessions/{session_id}` | Fetch the current evaluated snapshot for a live session. |
| `DELETE /api/sessions/{session_id}` | Close and remove a live session (notifying connected subscribers). |
| `PUT /api/sessions/{session_id}/worksheet` | Replace the worksheet of a live session and broadcast to subscribers. |
| `POST /api/sessions/{session_id}/regions` | Upsert a region (math, text, table, plot, solve, program, area) in a live session. |
| `PATCH /api/sessions/{session_id}/regions/{region_id}` | Partially update fields of a region in a live session and broadcast. |
| `DELETE /api/sessions/{session_id}/regions/{region_id}` | Delete a region from a live session, recalculate, and broadcast. |
| `POST /api/sessions/{session_id}/evaluate` | Recalculate a live session (with optional input overrides) and broadcast. |
| `POST /api/controls/trigger` | Execute a Control interaction (`change`/`click`/`reset` + sandbox script) on an inline worksheet and recalculate. |
| `POST /api/sessions/{session_id}/controls/{region_id}/trigger` | Trigger an interactive Control in a live session, recalculate, and broadcast via WS/SSE. |
| `POST /api/sessions/{session_id}/undo` | Undo the last live session mutation and broadcast. |
| `POST /api/sessions/{session_id}/redo` | Redo an undone live session mutation and broadcast. |
| `GET /api/sessions/{session_id}/events` | Stream Server-Sent Events (`text/event-stream`) for live Studio synchronization. |
| `WS /api/sessions/{session_id}/ws` | Bidirectional WebSocket live sync channel between Studio UI, REST, and MCP clients. |
| `GET /api/plugins` | List currently registered OpenMath plugin functions. |
| `GET /api/efi/functions` | List registered sandboxed UserEFI (C/Rust/WASM) external functions. |
| `POST /api/efi/register` | Validate and register a compiled WebAssembly UserEFI function (base64 `.wasm` + units + fuel cap). |
| `POST /api/efi/call` | Execute a registered sandboxed UserEFI WebAssembly function with automatic unit handling. |
| `DELETE /api/efi/functions/{name}` | Unregister a UserEFI external function by name. |
| `POST /api/symbolic` | Evaluate symbolic CAS expressions with chained modifiers (`assume`, `parfrac`, `collect`, `coeffs`, `rewrite`, `laplace`/`fourier`/`ztrans`, symbolic matrices with units). |
| `POST /mcp` | JSON-RPC 2.0 Model Context Protocol endpoint (28 engineering tools). |

### CAD REST API (`/api/cad/*`, 14 Endpoints)

| Method & Path | Purpose |
|---|---|
| `GET /api/cad/doctor` | Environment diagnostics for KOMPAS-3D, FreeCAD, Pint, and lxml. |
| `GET /api/cad/templates` | List built-in GOST 3D parametric CAD templates. |
| `POST /api/cad/templates/{kind}` | Generate a parametric `.FCStd` template (`shaft`, `ibeam`, `flange`, `plate`). |
| `POST /api/cad/inspect` | Inspect uploaded `.FCStd` or `.cad.json` parameters. |
| `POST /api/cad/export` | Export computed worksheet parameters to `.FCStd`, KOMPAS-3D, or JSON manifest. |
| `POST /api/cad/export/step-macro` | Generate a headless FreeCAD B-Rep `.FCMacro` script exporting STEP AP214 geometry. |
| `POST /api/cad/import` | Import CAD parameters back into a worksheet and recalculate. |
| `POST /api/cad/batch` | Batch-generate updated `.FCStd` models as a `.zip` archive. |
| `POST /api/cad/dxf` | Generate 2D DXF R12 profiles and layered engineering drawings (`flange_drawing`, `beam_elevation`, optional `include_gost_frame`). |
| `POST /api/cad/openscad` | Generate parametric `.scad` 3D scripts. |
| `POST /api/cad/stl` | Generate watertight 3D STL meshes (`shaft`, `ibeam`, `flange`, `plate`, `spur_gear`, `pressure_vessel`). |
| `POST /api/cad/table` | Export SolidWorks (`.txt`/`.xlsx`), Inventor (`.xml`), or T-FLEX (`.txt`) tables. |
| `POST /api/cad/kompas/table/export` | Export worksheet parameters as a KOMPAS-3D external variables table (`.csv` UTF-8 BOM or monochrome `.xlsx`). |
| `POST /api/cad/kompas/table/import` | Import a KOMPAS-3D external variables table (`.csv`/`.xlsx`, multipart upload) into a worksheet and recalculate. |

## 3. MCP Server (`POST /mcp` and `openmath-mcp` stdio — 28 Tools)

OpenMath exposes a JSON-RPC 2.0 MCP server (`protocolVersion: "2025-03-26"`) with 28 engineering tools:

- `math_open_mcdx` — open and evaluate `.mcdx` or `.omath.json`.
- `math_create_sheet` — create and evaluate a new calculation sheet from structured expressions.
- `math_evaluate` — recalculate a sheet with optional input parameter overrides.
- `math_solve` — solve nonlinear equations and constrained optimization problems with physical units.
- `math_export` — export to `mcdx`, `pdf`, `docx`, `xlsx`, `latex`, `markdown`, `html`, or `omath`.
- `math_batch_variants` — recalculate 1..N parametric variants with summary spreadsheets.
- `cad_sync_variables` — inspect, export, or import parameters with KOMPAS-3D, FreeCAD, or JSON manifests.
- `lint_worksheet` — run engineering & A4/GOST layout diagnostics.
- `diff_worksheets` — compute semantic revision diffs between two calculation versions.
- `design_checks` — extract normative Design Checks (utilization %, safety factors, PASS/FAIL inequalities).
- `sign_and_verify` — create or verify canonical SHA-256 integrity sign-off stamps.
- `search_standards` — search built-in GOST, SP, Eurocode 3, and physics/solver functions by keyword.
- `optimize_worksheet` — optimize numeric sheet inputs subject to inequality constraints with Pint units.
- `export_bom` — extract GOST Bill of Materials / Specification to JSON, CSV, or XLSX.
- `system_doctor` — run environment, package, CAD bridge, plugin, and engine self-test diagnostics.
- `audit_worksheet` — run comprehensive engineering quality audit (0..100 score, grade A..D, lint + checks).
- `verify_benchmarks` — run the automated OpenMath Engineering Verification Book analytical benchmark suite.
- `run_sheet_tests` — execute declarative `.omath.test.json` engineering regression test suites.
- `session_create` — create a stateful live Studio session synchronized over WebSocket/SSE.
- `session_list` — list active live Studio sessions with version and subscriber counts.
- `session_get` — fetch the current evaluated worksheet snapshot for a live session.
- `session_upsert_region` — insert or update a region in a live session and broadcast to Studio UI.
- `session_delete_region` — delete a region from a live session, recalculate, and broadcast to Studio UI.
- `session_evaluate` — recalculate a live session with optional input overrides and broadcast updates.
- `session_delete` — close and remove an active live session.
- `session_trigger_control` — trigger an interactive worksheet Control (Slider/Checkbox/ComboBox/Button/TextBox) in a live session and broadcast updates.
- `efi_registry` — list, register, call, unregister, and scaffold C/Rust/WebAssembly UserEFI external functions.
- `math_symbolic` — evaluate symbolic CAS expressions, Laplace/Fourier/Z-transforms, `assume`/`parfrac`/`collect`/`coeffs`/`rewrite` chains, and symbolic matrices (`det`/`inv`/`eigenvals`) with units.
