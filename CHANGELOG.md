# Changelog

All notable changes to **OpenMath** are documented in this file.

The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [1.1.0] - 2026-12-25

### Added
- **Engine & `.mcdx` Compatibility**:
  - 1D PDE solver **`Pdesolve`** (`openmath/engine/pdesolve.py`) supporting parabolic (heat/diffusion) and hyperbolic (wave) equations via method of lines (`scipy.integrate.solve_ivp`), Dirichlet and Neumann boundary conditions, and full Pint unit support.
  - `rkfixed` fixed-step RK4 ODE solver, Heaviside step function (`Φ`/`Heaviside`, numeric and symbolic), direct `Minimize`/`Maximize` with Pint units, `QR`/`qr`, `FFT`/`IFFT`/`CFFT`/`ICFFT`, `regress` + `interp`, and `CreateMesh`.
  - Mathcad Prime reader & unit parity: explicit `labels="UNIT"` vs `labels="VARIABLE"` precedence, USCS unit system (`<currentUnitSystem name="us"/>`), partial `unitOverride` scaling, `<ml:percent/>`, `<ml:product/>`, `<ml:integral/>` with `<ml:lambda>`, `<ml:polar/>`, `<ml:functionDerivative/>`, inline `<ml:if>`, `<ws:spec-table>`, cached `<ws:excelComponent>` outputs, nested `<ml:program>` + `<ml:tryCatch>`, vectorized conditionals, 1D/2D recurrent range assignments, local program lambdas, auto-growing arrays with `ORIGIN`, and symbolic `lhs := eq -> solve/substitute/float/laplace/invlaplace`.
  - Automated MCDX corpus benchmarking tool (`tools/corpus_benchmark.py`) with per-file timeouts, Pareto taxonomy, and `docs/KNOWN_LIMITS.md`.
- **Parametric CAD Bridges & Templates (`openmath/cad/`)**:
  - Bidirectional CAD parameter sync with Pint unit conversions for **KOMPAS-3D** (COM API 7/5 + recursive `.a3d` subassemblies), **FreeCAD** (native API + headless `.FCStd` `Spreadsheet::Sheet`/`App::VarSet`/`Sketcher`/`PartDesign` + `.FCMacro`), **OpenSCAD** (`.scad`), and JSON manifests.
  - Pure-Python **2D DXF R12 (AC1009)** GOST cross-section exporter (`ibeam`, `channel`, `angle`, `flange`, `pipe`, `box`).
  - Parametric GOST 3D template generator (`openmath cad template shaft|ibeam|flange|plate`), environment diagnostics (`openmath cad doctor`), `batch_cad_variants`, CAD REST endpoints (`/api/cad/inspect|export|import|batch|doctor|templates|dxf|openscad`), and MCP tool `cad_sync_variables`.
- **Visual Plots, PDF/DOCX Reports & Web UI**:
  - Logarithmic decade grids (`Log X` / `Log Y`) and 2D Quiver vector fields with `|V|` colorbar across Web SVG, vector PDF, and DOCX export, plus direct `↓ SVG` download on every plot.
  - Two-pass A4 PDF headers/footers (`Лист X из Y`), smart `keep-with-next` page breaks, and GOST 2.105 multipage table continuation (`Продолжение таблицы N` + repeated headers) with auto-fitted column widths in PDF and OMML DOCX.
  - Live `TableRegionCard` CSV/XLSX import/export and column auto-fit, `CadSyncModal` (Sync + GOST 3D Templates / DXF / OpenSCAD / Doctor), `VariablesDrawer`, interactive Error Navigator, `Ctrl+F` worksheet search, GOST/SP/ODE function catalog, `ProgramRegionCard` toolbar with line numbers, Report/Print A4 mode (`@media print`), `.mcdx`/`.omath.json` canvas drag-and-drop, and `F1`/`?` hotkeys cheatsheet.
- **Engineering Workflow, Linter, Schema & Examples**:
  - Engineering worksheet linter (`openmath/linter.py`, CLI `openmath lint`, `POST /api/lint`, MCP `lint_worksheet`, UI drawer) with Levenshtein variable suggestions and A4/GOST stamp layout checks.
  - Direct `.xlsx`/`.csv` variant input and pure-OOXML monochrome business `summary.xlsx` report generation (`openmath/excel_io.py`, `openmath/batch.py`).
  - Universal converter CLI `openmath convert <in> <out> [--lint]`.
  - Official Draft 2020-12 JSON Schema (`schemas/omath.schema.json`).
  - 6 new strict-linted engineering examples (total **10 official examples**): `bode_and_vector_field`, `sp63_rc_beam_flexure`, `gost_bolt_flange_joint`, `hydraulics_darcy_weisbach`, `thermal_heat_exchanger`, and `gear_drive_gost21354`.
- **Packaging, Deployment, Docs & Quality Gates**:
  - Standalone Linux `.deb` + `.AppImage` builder (`packaging/linux/`) and GitHub Actions workflow (`.github/workflows/release-linux.yml`, zero system Python).
  - Parameterized reproducible Windows x64 portable builder (`packaging/windows/build_windows_portable.ps1`).
  - Multi-stage non-root `Dockerfile` and `docker-compose.yml` for on-premise deployment.
  - Industrial documentation: `docs/ARCHITECTURE.md`, `docs/CAD_INTEGRATION.md`, `docs/LINUX_DEPLOYMENT.md`, `docs/USER_GUIDE_RU.md`.
  - Automated license compliance & hygiene test suite (`tests/test_licenses_and_hygiene.py`, 0% GPL/AGPL/LGPL/SSPL), performance/scale benchmark (`tools/perf_benchmark.py`, `tests/test_performance_scale.py`), full 10-example `.mcdx` round-trip + XSD validation suite (`tests/test_mcdx_writer_roundtrip.py`), and 6-scenario Playwright E2E suite auditing all 10 examples for zero console errors and zero layout overlaps.

### Changed
- Improved numerical parity on external `MCDX-106` open benchmark from **39.83% to 81.18%** (**90.47%** / **91.38%** excl. PRNG on self-contained sheets, 0 timeouts) and on blind validation from **28.52% to 56.52%** (**61.46%** on self-contained sheets, 0 regressions).
- Hardened `.mcdx` writer (`openmath/mcdx/writer.py`) for operator precedence `<ml:parens>`, `math50.xsd`-compliant `<ml:program>`, headers/footers, `<ws:Area>`, and `<ws:plot>` so all 10/10 official examples pass round-trip with 0 mismatches.

## [1.0.0] - 2026-12-24

### Added
- Initial release of OpenMath Studio: 2D WYSIWYG React + MathLive + KaTeX canvas on A4 sheets, Pint physical units, SymPy/NumPy/SciPy symbolic & numerical engine, Solve Blocks, Mathcad & Python program blocks, clean-room `.mcdx` reader/writer, GOST/SP catalogs, vector PDF and native OMML DOCX exporters, batch variant generator, MCP server (`openmath-mcp`), and Tauri v2 + PyInstaller Windows desktop bundle.
