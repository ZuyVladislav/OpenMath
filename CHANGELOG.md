# Changelog

All notable changes to **OpenMath** are documented in this file.

The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [1.2.0] - 2026-12-26

### Added
- **Engineering Computation & Scientific Engine**:
  - **2D Structural FEM & Modal/Buckling** (`openmath/engine/fem_structural.py`, `openmath/engine/fem_frame_modal.py`): 2D trusses (`fem_truss_2d`), 1D multi-span Euler-Bernoulli beams (`fem_beam_1d`), 2D frames (`fem_frame_2d`), natural frequency modal analysis (`fem_modal_beam`), and Euler column buckling (`fem_buckling_column`).
  - **Control Systems & DSP** (`openmath/engine/control_dsp.py`): transfer functions, Bode plots (`bode_tf`), gain/phase stability margins (`margin_tf`), step response (`step_tf`), PID controller synthesis (`pid_tf`), Butterworth IIR filtering (`butter_filter`), and PSD (`psd_welch`).
  - **Uncertainty, Risk & Sensitivity** (`openmath/engine/uncertainty.py`): Monte Carlo propagation (`monte_carlo`), sensitivity Tornado analysis (`tornado_sensitivity`), and wall-clock timeout guards across heavy numerical loops and symbolic operations.
  - **Advanced Symbolic Calculus & Linear/Convex Optimization** (`openmath/engine/symbolic_advanced.py`, `openmath/engine/optimization.py`): symbolic ODE solving (`sym_dsolve`), Jacobian/Hessian/Taylor/Fourier expansions, HiGHS linear programming (`linprog`), nonlinear curve fitting with statistics (`curve_fit_stats`), constrained SLSQP optimization (`minimize_constrained`), differential-evolution global optimization (`global_minimize`), Brent root finding (`root_brent`), and Pareto front extraction (`pareto_front`).
  - **Advanced Linear Algebra, 2D Interpolation & Signal Peaks** (`openmath/engine/linalg_advanced.py`): `cholesky_decomp`, `svd_decomp`, `pinv_mat`, `nullspace`, `expm_mat`, `logm_mat`, `sqrtm_mat`, `interp2d_grid`, `dblquad`, and `find_peaks`.
  - **Fatigue, Fracture, HVAC Psychrometrics, Gas Dynamics & 2D Heat Transfer** (`openmath/engine/fatigue_fracture.py`, `openmath/engine/thermo_fluids.py`): S-N Wöhler curves, Palmgren-Miner damage, Goodman safety factor, Paris crack-growth life, ASHRAE psychrometrics (`psychro_dewpoint`, `psychro_enthalpy`), isentropic/normal-shock gas dynamics, and 2D steady-state heat conduction (`heat_plate_2d`).
  - **Engineering Economics & Reliability** (`openmath/engine/engineering_econ.py`): `npv_cashflow`, `irr_cashflow`, `payback_period`, `lcoe_cost`, `annuity_payment`, and GOST 27.002 / Weibull reliability (`weibull_reliability`, `weibull_mttf`, series/parallel/k-out-of-n systems).
- **Engineering Standards & Reference Catalogs (`openmath/standards/`)**:
  - **Eurocode 3** steel design (EN 1993-1-1 IPE/HEA/HEB profiles & checks), **18 engineering materials**, GOST bearings/threads/keys, water/air thermophysics, **arbitrary cross-section properties** (`sections.py`), **PUE electrical** 3-phase cable sizing & RLC filters (`electrical.py`), **GOST 34233.2 pressure vessels** (`pressure_vessels.py`), **SP 22.13330 geotechnics** (`geotechnics.py`), **vibration/acoustics** (`vibration.py`), **SP 16 fillet welds & GOST 13765 helical springs** (`welds_springs.py`), **piping/insulation/pumps** (`piping_hvac.py`), **SP 64.13330 timber** (`timber_sp64.py`), and **SP 60.13330 HVAC ducts** (`hvac_ducts.py`).
- **Exporters, Importers, Interoperability & CAD**:
  - **Publication Exporters**: LaTeX (`.tex`), Markdown (`.md`), standalone offline MathML HTML (`.html`), 3-tab monochrome **Excel workbook (`.xlsx`)**, and runnable standalone **Python script (`.py`)** across CLI, Python SDK, REST API, and Web UI.
  - **Importers**: **SMath Studio `.sm`** XML/RPN worksheet importer (`openmath/importers/smath_reader.py`, `openmath convert`, `Sheet.from_file`, `POST /api/import/smath`) and **Jupyter `.ipynb`** notebook import (`import_jupyter_notebook` + canvas drag-and-drop).
  - **CAD & 3D Geometry**: watertight pure-Python **3D STL** mesh generator, **SolidWorks / Autodesk Inventor / T-FLEX** parameter bridge tables, and headless **FreeCAD STEP AP214** macro generator (`openmath cad step-macro`).
  - **GOST Reports & PDF Outlines**: configurable GOST title page & auto-TOC in PDF/DOCX (`PageSettings`), hierarchical clickable PDF `/Outlines` bookmarks, and `Polar`, `Histogram`, `Truss 2D`, and `Tornado` plot types across Web SVG, vector PDF, and DOCX.
- **Workflow, SDK, Plugins, Config & MCP**:
  - **Python SDK & Plugin System** (`openmath/sdk.py`, `openmath/plugins.py`, `docs/SDK_AND_PLUGINS.md`): fluent `Sheet` API, Jupyter `_repr_html_()`, `@plugin_function` and `entry_points` plugin loader.
  - **Engineering Operations & Governance**: semantic worksheet diff (`openmath diff`, `POST /api/diff`), cryptographic SHA-256 sign-off (`openmath sign`/`verify`, `POST /api/sign|verify`), automated engineering Design Checks (`openmath checks`, `POST /api/checks`), project portfolio bundler (`openmath bundle`, `POST /api/portfolio/bundle`), project configuration (`openmath.toml` / `openmath init`), engineering unit converter (`openmath units`, `POST /api/units/convert`, `GET /api/units/catalog`), scaffolding (`openmath new`), and live reload watcher (`openmath watch`).
  - **MCP Server Expansion (`openmath-mcp`)**: grown from 8 to **12 tools** with `diff_worksheets`, `design_checks`, `sign_and_verify`, and `search_standards`, plus full API/CLI reference (`docs/CLI_AND_API_REFERENCE.md`).
- **Web 2D WYSIWYG Studio & Official Examples**:
  - Full **RU/EN internationalization**, A4 mm rulers, `Ctrl+Wheel` zoom, dark UI chrome theme, **PDF Split live preview**, canvas **Context Menu**, interactive **What-If sliders**, **DiffModal**, **SignoffModal**, **3D STL Canvas preview**, **NewSheetModal**, **SensitivityModal (Tornado)**, **ChecksDrawer**, **Command Palette (`Ctrl+K`)**, **Engineering Unit Converter modal (`⇄ Units`)**, keyboard arrow-key nudging + `Distribute Y`, compact **Edit History** popover, page navigator (`Page X of Y`), engineering `10^3k` number formatting, and expanded function catalog.
  - **6 new strict-linted engineering examples (total 16/16 official examples with 0 DOM overlaps)**: `eurocode3_steel_beam`, `bearing_l10_life_gost`, `fem_truss_2d_bridge`, `control_pid_bode_stability`, `pressure_vessel_gost34233`, and `electrical_cable_pue_3ph`.

### Changed
- Expanded external `.mcdx` verification corpus from **106 -> 220 -> 310 unique files** (`217` open train / `93` blind validation, `0` external `.mcdx` tracked in git); achieved **91.15%** self-contained excl. PRNG on `MCDX-220` and **88.18%** (`85` exact 100% sheets) on the newly expanded `MCDX-310` baseline (`79.28%` on `BLIND_93` self-contained excl. PRNG).
- Accelerated `.mcdx` XML reader by **11.5x** (`total_read_ms -57.9%`) and evaluation throughput (`total_eval_ms -38.3%`), with per-file `read_ms`/`eval_ms` profiling in `tools/corpus_benchmark.py`.
- Unified single-source version reporting (`openmath.__version__`, `pyproject.toml`, `/api/health`, `openmath --version`, `openmath-mcp`) and expanded automated test suites to **300+ pytest tests** and **17 Playwright E2E scenarios**.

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
