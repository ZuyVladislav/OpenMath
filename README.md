# OpenMath

[![CI](https://github.com/ZuyVladislav/OpenMath/actions/workflows/ci.yml/badge.svg)](https://github.com/ZuyVladislav/OpenMath/actions/workflows/ci.yml)
[![Linux Standalone](https://github.com/ZuyVladislav/OpenMath/actions/workflows/release-linux.yml/badge.svg)](https://github.com/ZuyVladislav/OpenMath/actions/workflows/release-linux.yml)
[![License: Apache-2.0](https://img.shields.io/badge/License-Apache_2.0-blue.svg)](LICENSE)
[Pre-1.0 Beta / Release Candidate v0.9.9](CHANGELOG.md#099---2027-01-02)
[![Python 3.11+](https://img.shields.io/badge/python-3.11%2B-blue.svg)](pyproject.toml)

**OpenMath** — открытая инженерная САПР-среда для живых 2D-расчетов (`Apache-2.0`), совместимая 1-в-1 с **PTC Mathcad Prime (`.mcdx`)** и **Mathcad 12–15 (`.xmcd`)**.
Расчетные листы A4 с автоматическим контролем физических единиц (`Pint`, СИ / ГОСТ / USCS), полным символьным CAS (`SymPy`: `laplace`/`fourier`/`ztrans`, `assume`, `parfrac`, `collect`, `coeffs`, `rewrite`, символьные матрицы с единицами), Solve Blocks (`Find`/`Minimize`/`Maximize`/`Minerr`/`Odesolve`/`Pdesolve`), разреженным 2D/3D МКЭ, живыми таблицами `ExcelComponent` на нативном безопасном Rust-движке `openmath-excel` (`ironcalc_base`, многолистовые ссылки, русские формулы, `DefinedName`, `Table`, dynamic spills, `R1C1`), интерактивными `Controls`, расширенным `Chart Component` (`XY`/Y2/Log-Log/`Polar`/`Quiver`/`Histogram`/`Boxplot`/кастомные стили кривых), модулями `Image Processing`, `Wavelets/DSP` и `WASM UserEFI`, экспортом по **ГОСТ 2.104 PDF** (стресс-проверен на 30+ стр. с 0 наездов на штамп) и нативным **OMML DOCX** (`<m:oMath>` + векторный SVG), криптозащитой областей (`AES-256-GCM`), защищенным многопользовательским сервером (`OPENMATH_PROFILE=server`, изолированные расчётные воркеры, rate-limiting `429`), автогенерацией **CycloneDX 1.5 SBOM** (`openmath sbom`), Live Session API (`WS`/`SSE`) и **28 инструментами MCP** (`openmath-mcp`).

> **English summary:** **OpenMath** is an open-source (`Apache-2.0`) engineering calculation notebook designed as a native `.mcdx`/`.xmcd`-compatible alternative to **PTC Mathcad Prime**, featuring live Pint physical units, full SymPy CAS (Laplace/Fourier/Z-transforms, `assume`, `parfrac`, `rewrite`, symbolic matrices with units), Solve Blocks, sparse 2D/3D FEM, inline `ExcelComponent` powered by a `#![forbid(unsafe_code)]` Rust/PyO3 `openmath-excel` engine (`ironcalc_base`, multi-sheet refs, Russian formulas, `DefinedName`, structured `Table`, dynamic spills, `R1C1`), interactive `Controls`, full `Chart Component` (Y2, Log-Log, Polar, Quiver, Histogram, Boxplot, custom styles), Image/Wavelets/DSP, sandboxed WASM `UserEFI`, 30+ page stress-tested GOST 2.104 PDF & Word 365-audited OMML DOCX with vector SVG charts, hardened multi-user `OPENMATH_PROFILE=server` with isolated evaluation workers and rate limiting, CycloneDX 1.5 SBOM (`openmath sbom`), AES-256-GCM Protect Area, Live Session API, and a 28-tool MCP server.

---

## Витрина интерфейса / Studio UI v6 (`v0.9.9`)

OpenMath Studio `0.9.9` (Pre-1.0 Beta, UI v6, Win11 Fluent / Mathcad Prime 10) сохраняет формулы, таблицы и графики на чистом белом листе A4 как в светлой, так и в графитовой теме `Dark Mica`.

### Встроенный `ExcelComponent` и интерактивные `Controls`

Живые ползунки (`Slider`) и списки (`ComboBox`) пересчитывают лист `< 16 мс` и передают переменные с физическими единицами внутрь встроенной формульной таблицы `ExcelComponent` на нативном Rust-движке `openmath-excel` (`ironcalc_base`: `SUM`/`AVERAGE`/`MAX`/`IF`/`VLOOKUP`/`INDEX`/`MATCH`/`SUMIFS`/`XLOOKUP`, русские формулы, `DefinedName`, `Table`, dynamic spills), возвращая итоговый результат обратно в расчетные формулы.

![OpenMath Studio v0.9.9 | Встроенный ExcelComponent и интерактивные Controls на листе A4](docs/images/openmath-excel-controls.png)

### Модули `Wavelets / DSP` и `Image Processing`

Встроенная цифровая обработка сигналов и изображений (`butter`, `cheby`, `fir`, `iir`, `psd`, `dwt`/`idwt` `db2`/`db4`, `sobel`, `canny`, `fft2d`/`ifft2d`) с наглядными 2D-графиками и точностью восстановления `~1e-15`.

![OpenMath Studio v0.9.9 | Wavelets/DSP и Image Processing на листе A4](docs/images/openmath-dsp-image.png)

### Графитовая тема `Dark Mica` и 3D-поверхность прогиба пластины `w(x, y)`

Откройте [пример подбора двутавра и 3D-изгиба пластины](examples/gost_beam_and_3d_plate.omath.json) (стр. 2): вращение 3D-поверхности мышью, цветовая шкала Viridis, проекция изолиний и белый лист A4 в темной теме `Dark Mica`.

![OpenMath Studio v0.9.9 | Темная тема Dark Mica, матрица жесткости и 3D-поверхность w(x, y)](docs/images/openmath-dark-shell.png)

### Расчет ж/б балки (СП 63 / СП 20) и штамп ГОСТ 2.104 (Форма 2)

Пример [расчета железобетонной балки](examples/rc_beam_sp63_design.omath.json) с автоматическим контролем полей и переносом блоков без наезда на рамку и основную надпись ГОСТ 2.104.

![OpenMath Studio v0.9.9 | Расчет ж/б балки СП 63 и штамп ГОСТ 2.104](docs/images/openmath-beam-gost.png)

### Справочник ГОСТ, 3D-поверхность, области, граф зависимостей и галерея

| 3D-поверхность и матрица жесткости | Справочник ГОСТ и сворачиваемые области |
| --- | --- |
| ![3D-поверхность и матрица](docs/images/openmath-3d-surface-matrix.png) | ![Справочник ГОСТ и области](docs/images/openmath-gost-area-symbolic.png) |

| Интерактивный граф зависимостей | Галерея 40 встроенных примеров |
| --- | --- |
| ![Граф зависимостей](docs/images/openmath-dependency-graph.png) | ![Галерея примеров](docs/images/openmath-examples-gallery.png) |

---

## Benchmarks & Parity Verification

All numerical parity, licensing, and performance checks are reproducible and automated in CI (`pytest`, `tools/corpus_benchmark.py`, `tools/perf_benchmark.py`):

| Benchmark | Result |
| --- | --- |
| **Live PTC Mathcad Prime 10.0.0.0 Oracle (`2 931` Real Worksheets)** | **2 931/2 931 (100.00%)** opened (`0` open fails), **2 827** verified `result.xml` archives, **21 911/21 927 (99.93%)** strict deterministic parity **`<= 1e-6`** (**99.89%** excl. `Seed()`/`time()`, **99.96%** SI-equivalent, **0 OpenMath bugs**), **CAS 105/105 (100%)**, **Chart 15/15 (100%)** |
| **Real-World Corpus (`3 102` Cached `.mcdx` + `.xmcd`, `67 006` Formulas)** | **0 timeouts**, **3 101/3 102 readable**, **1 940 exact-100% files** (`v0.9.7`: **45 441/47 186 = 96.30%**, **56 808/67 006 = 84.78%** all) |
| **PTC Mathcad Prime Reference Fixtures (15 `.mcdx`)** | **334/357** numerical `result.xml` matches (**97.7%** deterministic parity) |
| **Cross-Domain Holdout `.mcdx` Suite (8 complex sheets)** | **8/8 (100%, 28/28 checks)** direct accuracy, XSD validity & lossless round-trip |
| **Analytical Verification Book (`openmath verify-benchmarks`)** | **500/500** classical & standards benchmarks PASS through the live Pint engine (independent hardcoded IAPWS-IF97 Table 5/15/33/35/42 references; **max relative error `0.0252%` <= `0.05%`**) |
| **Official Engineering Suite (40 `.omath.json`)** | **40/40** pass `openmath lint --strict` (0 errors, 0 warnings), JSON Schema validation, `.mcdx` round-trip + XSD validation, and Playwright layout audit (**0 DOM overlaps**) |
| **Automated Test Suites** | **1 154 `pytest`** unit/integration/invariance/security/contract tests + **4 `cargo test`** (`openmath-excel`, `0` clippy warnings) + **65 Playwright E2E** live-browser scenarios |
| **Stress & Scale (`tools/stress_benchmark.py` / GOST 2.104 30+ pp.)** | **30+ page GOST 2.104 PDF** (Form 2 + Form 2a, 0 stamp/margin overlaps) & Word 365 DOCX (`shd=0`, native OMML); **2,000 Pint formulas / 67 A4 pages**: **`< 15 ms` incremental**; **50 concurrent `/api/evaluate`** `p50=115 ms` / `p95=221 ms` (**0 errors**) |
| **License Compliance & SBOM (`openmath sbom`)** | **Apache-2.0**; CycloneDX 1.5 SBOM covering Python + Rust `openmath-excel` (`ironcalc_base` `MIT OR Apache-2.0`) + Web (`MIT`/`ISC`/`Apache-2.0`) and explicit binary wheel runtime notices: `OpenBLAS` (`BSD-3-Clause`), `libgfortran`/`libgcc` (`GPL-3.0-or-later WITH GCC-exception-3.1`), `libquadmath` (`LGPL-2.1-or-later`); see `THIRD_PARTY_NOTICES.md` |

---

## Key Capabilities

| Capability | OpenMath Implementation |
| --- | --- |
| **2D WYSIWYG Math Canvas & Multi-Tab Studio** | React + TypeScript + **MathLive** + **KaTeX** on A4/Letter sheets with **Multi-Tab Workspace (`SheetTabsBar` + Compare Open Tabs + cross-tab `Ctrl+C`/`Ctrl+V`)**, **Live Inline `ExcelComponent` Formula Grid**, **Interactive `Controls` (`Slider`, `Checkbox`, `ComboBox`, `Button`, `TextBox`)**, **AES-256-GCM `Protect Area`**, **GOST Engineering Handbooks (`Прокат`, `Посадки`, `Резьбы`, `Материалы`)**, **Interactive Engineering Wizards** (**ISO 286 Fits**, **2D Mohr Circle**, **5-Profile Section Calculator**, **Beam Q/M/w Diagrams**, **Visual Matrix Editor (`Ctrl+M`)**, **Interactive 235-fn Handbook**, **Examples Gallery**, **Sheet Test Runner**), **A4 DOM Overlap Checker & 1-click Auto-Fixer**, **Lock Layout mode**, **`F9` recalc + `ms` telemetry**, **Fit A4 Width zoom**, **Math Symbols & CAS Palette (`->` Shift-chaining)**, **Multi-select Alignment Toolbar**, **Plot CSV/PNG/SVG export**, **Command Palette (`Ctrl+K`)**, **Search & Replace (`Ctrl+H`)**, **Document Outline**, **Calculator Form**, **Batch Variants**, **Optimization Wizard**, **Dependency Graph**, **Audit**, **Doctor**, **Diff PDF**, **Portfolio ZIP**, and **Chart Component (`XY`/Y2/Log-Log, `Polar`, `Quiver`, `Histogram`, Tukey `Boxplot`, custom `plot_series_styles`, `truss2d`/`truss3d`, `mesh2d`, `Tornado`, `Contour` & `3D Surface`)**. |
| **45 Engineering Domains (235 Canonical Functions)** | Built-in **GOST, SP, PUE, IEC, API & Eurocode 3** catalogs plus **Image Processing, Wavelets/DSP & WASM UserEFI** (`openmath/standards/`, `openmath/engine/`, documented in `docs/FUNCTION_REFERENCE.md`): steel profiles & SP 16 welds/connections/column stability, SP 20 loads, SP 63 concrete, SP 64 timber, SP 14 seismic, SP 51 acoustics, SP 22/24 geotechnics & piles, SP 34 roads, Rankine walls & Joukowsky water hammer, SP 52/60 building MEP & Manning channels, heat exchangers, composites CLT & heat pumps/valves, GOST 34233.2 vessels, GOST 33259 flanges, GOST 21354 gears / belts / motors, shafts/splines/hydraulics, GOST 25346 / ISO 286 fits & EV batteries, CNC milling/turning & sheet-metal bending, additive SLM/FDM & IIW weldability, marine stability / cryo LNG / radiation shields, oil & gas API 5C3 / Weymouth, optics/photonics, cranes/rail, IAPWS-IF97 steam / ISA aero / orbital, chemical process & renewables, power systems / IEC 60909, robotics/CNC, turbomachinery, 2D image filters/codecs (`READRGB`/`READBMP`/`canny`/`fft2d`), wavelets/DSP (`dwt`/`idwt`/`butter`/`cheby`/`fir`/`iir`/`psd`), and sandboxed C/Rust/WebAssembly `UserEFI`. |
| **Physical Units & Dimensions** | Powered by **Pint** with SI, USCS (`<currentUnitSystem name="us"/>`), exact rational fractional exponents (`m^(2/3)`), and engineering/GOST aliases (`mm`, `MPa`, `GPa`, `kN`, `kN·m`, `rpm`, `kW`, `man_hour`, `RUB`, Cyrillic `мм`, `МПа`, `кН`, `кВт`, `об/мин`), engineering `10^3k` notation, and dedicated CLI/REST/UI unit converter (`openmath units`, `/api/units/convert|catalog`). |
| **Full Symbolic CAS, Sparse 2D/3D FEM, BVP/PDE, Control/DSP & DoE** | **SymPy + NumPy + SciPy (`scipy.sparse`)**: **Full Symbolic CAS** (`laplace`/`invlaplace`, `fourier`/`invfourier`, `ztrans`/`invztrans`, `assume`, `parfrac`, `collect`, `coeffs`, `rewrite`, modifier chains, and symbolic matrices `det`/`inv`/`eigenvals` with Pint units in an AST-hardened sandbox), **quadratic Q8 & CST 2D stress/thermal FEM (`fem_plane_stress_q8`, `fem_thermal_2d_q8`, NAFEMS/Timoshenko `< 0.3%`)**, **sparse 2D/3D trusses & 6-DOF frames (`fem_truss_2d`, `fem_frame_2d`, `fem_truss_3d`, `fem_frame_3d`)**, **2D modal, buckling & Newmark-beta dynamics**, **BVP shooting (`sbval`/`bvalfit`) & 1D/2D PDE solvers (`pdesolve_poisson_2d`, `pdesolve_heat_2d`)**, **3D stress tensors / Mohr circle / Lame cylinders / rotating disks / Ramberg-Osgood & Neuber plasticity / Hertz contact / Mode-I SIF**, **Control/LQR/Kalman/DSP**, **DoE/LHS/RSM/Sobol & Kriging**, HiGHS MILP/LP, and universal worksheet optimization (`openmath optimize`). |
| **Solve Blocks & Programs** | Mathcad-style `Given / Constraints / Find / Minerr / Minimize / Maximize / Odesolve / Pdesolve` blocks (regular & parametric) preserving Pint units, plus AST-sandboxed **Mathcad** (`←`, `if/else if/else`, `for`, `while`, `break`, `continue`, `try / on error`, parallel destructuring, auto-growing 1D/2D arrays with `ORIGIN`) and **Python** script blocks with wall-clock timeout guards. |
| **`.mcdx`, `.xmcd`, `.sm`, `.m`, `.xlsx`, `.csv` & Bidirectional `.ipynb`** | Clean-room OPC/XML **Mathcad Prime `.mcdx`** reader & writer (XSD-validated lossless round-trip across **40/40 official examples**, **2 931/2 931** live Prime 10.0.0.0 sheets at **`99.93% <= 1e-6`** strict deterministic / **`99.89%`** excl. `Seed()`/`time()`, **CAS 105/105**, **Chart 15/15**, and **3 102** real-world `.mcdx`/`.xmcd` sheets with **`0` timeouts** and **`96.46%` raw clean**), native **Mathcad 12–15 `.xmcd`** importer & converter, plus zero-GPL importers for **SMath Studio `.sm`**, **MATLAB / GNU Octave `.m`**, **Excel `.xlsx`**, **`.csv`/`.tsv`**, **bidirectional `.ipynb`**, and parallel **`openmath convert-dir`**. |
| **Parametric CAD Bridges, 3D STL/STEP & Layered 2D DXF** | Bidirectional parameter sync (`openmath/cad/`) for **KOMPAS-3D** (COM API 7/5 + `.a3d` & external variable tables), **FreeCAD** (`.FCStd`, `.FCMacro`, **STEP AP214** headless macro CLI & REST), **SolidWorks / Inventor / T-FLEX** parameter tables, pure-Python watertight **3D STL** (`shaft`, `flange`, `ibeam`, `plate`, **`spur_gear`**, **`pressure_vessel`**), layered **2D DXF R12** (`CONTOUR`/`AXIS`/`DIMENSIONS`/`TEXT`, including **`flange_drawing`** & **`beam_elevation`**), **OpenSCAD** (`.scad`), and Open Core Local Bridge SDK (`CSV/XLSX/JSON`). |
| **Publication Exporters, CI/CD Testing, Governance & SDK** | GOST 2.104 **2D-math vector PDF** (Form 2 / Form 2a collision-free pagination, title page, auto-TOC, `/Outlines`, merged batch albums, monochrome **Diff PDF**), Word 365-audited native **OMML DOCX** (`<m:oMath>`, **native vector SVG `<asvg:svgBlip>` + PNG fallback**, `shd=0`, GOST Design Checks summary & `validate_docx_ooxml`), **bidirectional `.ipynb`**, **LaTeX (`.tex`)**, **Markdown (`.md`)**, **offline HTML & Gallery (`openmath gallery`)**, 3-tab **Excel (`.xlsx`)**, runnable **Python (`.py`)** & **MATLAB (`.m`)**, **GOST BOM (CSV/XLSX/DOCX)**, **Linter**, **Quality Audit**, **Verification Book (500/500)**, **Declarative CI Test Runner (`openmath test` JUnit XML + `openmath ci-init`)**, **System Doctor**, **Semantic Diff**, **SHA-256 Sign-off**, **Portfolio Bundler**, `openmath.toml`, typed **Python SDK (`py.typed`)**, and `@plugin_function` / WASM `UserEFI` plugins. |
| **Parallel Batch, Desktop Installers, Linux RF & Docker** | Multithreaded `openmath batch --workers N --merge-pdf` & `openmath convert-dir --workers N`; zero-Python **Windows x64 NSIS Installer (`OpenMath-Setup-x64.exe`) & Portable ZIP** (Tauri v2 + PyInstaller with `.omath`/`.mcdx`/`.xmcd` file associations), standalone **Linux `.deb` & `.AppImage`** (Astra Linux / RED OS / Debian / Ubuntu), and non-root **Docker**. |
| **Stateful Live Session API & MCP Server (`openmath-mcp`)** | Thread-safe **Live Session API** (`/api/sessions/*` REST + **WebSocket `/ws`** + **SSE `/events`** with 50-step Undo/Redo) and standard **Model Context Protocol** (`2025-03-26`) over `stdio` and `Streamable HTTP` (`POST /mcp`) exposing **28 engineering tools** (`math_*`, `session_*`, `efi_registry`, `math_symbolic`, `cad_sync_variables`, `lint_worksheet`, `diff_worksheets`, `design_checks`, `sign_and_verify`, `search_standards`, `optimize_worksheet`, `export_bom`, `system_doctor`, `audit_worksheet`, `verify_benchmarks`, `run_sheet_tests`). |

---

## Documentation & Schemas

- **[Architecture Overview](docs/ARCHITECTURE.md)** — core modules, data flow, Service API, and storage layout.
- **[Function Reference Handbook](docs/FUNCTION_REFERENCE.md)** — auto-generated catalog of 45 engineering domains and 235 canonical functions.
- **[Analytical Verification Book](docs/VERIFICATION_BOOK.md)** — 500 classical & standards analytical benchmarks (`openmath verify-benchmarks`, max error `0.0252%`).
- **[Migration Guide from PTC Mathcad Prime](docs/MIGRATION_FROM_MATHCAD.md)** — practical transition guide from Mathcad Prime 4–11 / Mathcad 15 / SMath / MATLAB / Excel to OpenMath.
- **[Performance & Stress Report](docs/PERFORMANCE.md)** — 500/1000/2000 Pint formula benchmarks & 50-client concurrency report.
- **[Python SDK & Plugins Guide](docs/SDK_AND_PLUGINS.md)** — fluent typed `Sheet` API (`py.typed`), Jupyter notebooks, `@plugin_function` / `entry_points`, and WASM `UserEFI` extensions.
- **[CLI & REST API Reference](docs/CLI_AND_API_REFERENCE.md)** — complete reference of `openmath` CLI commands, 89 FastAPI REST paths (`docs/OPENAPI.json`), WebSocket/SSE live sessions, and 28 MCP tools.
- **[CAD Integration Guide](docs/CAD_INTEGRATION.md)** — KOMPAS-3D, FreeCAD (STEP AP214), 3D STL, layered 2D DXF R12, OpenSCAD, SolidWorks/Inventor/T-FLEX, and batch 3D variants.
- **[Security & Multi-User Server Deployment](docs/SECURITY_DEPLOYMENT.md)** — `OPENMATH_PROFILE=server`, isolated calculation worker pool, rate limiting (`HTTP 429`), session quotas, hardened Docker/Compose, and CycloneDX SBOM (`openmath sbom`).
- **[Linux & On-Premise Deployment](docs/LINUX_DEPLOYMENT.md)** — standalone `.deb`/`.AppImage`, Astra Linux / RED OS, and Docker Compose.
- **[User Guide (RU)](docs/USER_GUIDE_RU.md)** — practical engineering workflow guide in Russian.
- **[Known Limits & Corpus Notes](docs/KNOWN_LIMITS.md)** — documented boundaries and `MCDX-351` parity history.
- **[Official `.omath.json` JSON Schema](schemas/omath.schema.json)** — Draft 2020-12 schema generated from `Worksheet.model_json_schema()`.
- **[Roadmap](docs/ROADMAP.md)** — pre-1.0 development roadmap and engineering milestones.
- **[Changelog](CHANGELOG.md)** — pre-1.0 release history (`v0.6.0` -> `v0.7.x` -> `v0.8.x` -> `v0.9.9` Beta).

---

## Architecture

OpenMath separates the calculation engine from delivery layers through a single JSON-contract **Service API**, keeping CLI, REST API, Web/Desktop UI, and MCP completely consistent:

```mermaid
flowchart TD
    Core["Core Engine (Python)<br/>SymPy · Pint · NumPy · SciPy · Pdesolve · MCDX OPC/XML · PDF/DOCX OMML · CAD Bridges"]
    Service["Unified Service API<br/>openmath/service.py · openmath/linter.py · openmath/cad/"]
    CLI["CLI (openmath)"]
    API["FastAPI REST API (openmath serve)"]
    MCP["MCP Server (openmath-mcp)<br/>stdio & Streamable HTTP (/mcp)"]
    Web["2D WYSIWYG Web Canvas<br/>React · TypeScript · MathLive · KaTeX"]
    Desktop["Desktop & Standalone<br/>Tauri v2 (Windows) · Linux .deb/.AppImage · Docker"]

    Core --> Service
    Service --> CLI
    Service --> API
    Service --> MCP
    API --> Web
    Web --> Desktop
```

---

## Quick Start

### 1. Install Python Backend & CLI

```bash
git clone https://github.com/ZuyVladislav/OpenMath.git
cd OpenMath
python -m venv .venv
# Linux / macOS: source .venv/bin/activate
# Windows PowerShell: .\.venv\Scripts\Activate.ps1
pip install -e ".[dev]"
```

### 2. Build the 2D WYSIWYG Web Frontend

```bash
cd web
npm ci
npm run build
cd ..
```

### 3. Launch OpenMath Studio

```bash
openmath serve --host 127.0.0.1 --port 8000
```

Open [http://127.0.0.1:8000](http://127.0.0.1:8000) in your browser, or run via Docker:

```bash
docker compose up --build
```

---

## Included Engineering Examples (40/40 Strict-Lint & Round-Trip Verified)

1. **Strength of Materials (Sopromat)** — [`examples/beam_bending_sopromat.omath.json`](examples/beam_bending_sopromat.omath.json): simply supported steel beam, `M(x)` plot, unit-aware Solve Block for `h_req`.
2. **Machine Design (Gearbox Shaft)** — [`examples/shaft_machine_design.omath.json`](examples/shaft_machine_design.omath.json): GOST Cyrillic units (`кВт`, `об/мин`, `МПа`), Mathcad Program Block for Ra40 diameter selection.
3. **Construction Costing (ENiR Earthwork)** — [`examples/enir_construction_earthwork.omath.json`](examples/enir_construction_earthwork.omath.json): excavation volume, soil table, `machine_hour`, and cost (`kRUB`).
4. **GOST Rolled Steel Beam & 3D Plate Deflection** — [`examples/gost_beam_and_3d_plate.omath.json`](examples/gost_beam_and_3d_plate.omath.json): `gost_pick_ibeam` (GOST 8239-89), `gost_steel`, collapsible Area, dual-Y plot with limit marker, 3D Surface + Contour plots.
5. **Bode Plot & 2D Vector Field** — [`examples/bode_and_vector_field.omath.json`](examples/bode_and_vector_field.omath.json): logarithmic decade grid (`log_x`), 2D `quiver` velocity field with `|V|` colorbar, A4 headers/footers.
6. **Reinforced Concrete Beam Flexure (SP 63.13330)** — [`examples/sp63_rc_beam_flexure.omath.json`](examples/sp63_rc_beam_flexure.omath.json): concrete B25, rebar A500 (`sp_concrete`, `sp_rebar`), `xi <= xi_R` check, reinforcement area `A_s`, and `M(x)` plot.
7. **Bolted Flange Joint (GOST 33259 / SP 16)** — [`examples/gost_bolt_flange_joint.omath.json`](examples/gost_bolt_flange_joint.omath.json): `gost_bolt`, `gost_bolt_class`, safety factor `k_safety`, with CAD output aliases wired to the 3D `flange` template.
8. **Pipeline Hydraulics (Darcy–Weisbach / Altshul)** — [`examples/hydraulics_darcy_weisbach.omath.json`](examples/hydraulics_darcy_weisbach.omath.json): Reynolds number, friction factor, head loss, pump power (`kW`), and `h_f(Q)` curve.
9. **Heat Exchanger Thermal Sizing (LMTD)** — [`examples/thermal_heat_exchanger.omath.json`](examples/thermal_heat_exchanger.omath.json): log-mean temperature difference, overall heat transfer coefficient `W/(m^2*K)`, surface area, and tube count.
10. **Cylindrical Gear Drive (GOST 21354)** — [`examples/gear_drive_gost21354.omath.json`](examples/gear_drive_gost21354.omath.json): torque, Hertzian contact stress `sigma_H`, safety factor `k_H`, and CAD output aliases (`d_1`, `d_2`, `a_w`, `b_w`, `z_2`).
11. **Eurocode 3 Steel Beam (EN 1993-1-1)** — [`examples/eurocode3_steel_beam.omath.json`](examples/eurocode3_steel_beam.omath.json): IPE profile selection, bending/shear/deflection utilization checks, and material properties.
12. **Rolling Bearing L10 Life (GOST 18855 / ISO 281)** — [`examples/bearing_l10_life_gost.omath.json`](examples/bearing_l10_life_gost.omath.json): dynamic load rating lookup, equivalent load `P`, `L_10` / `L_10h` fatigue life, and key/shaft checks.
13. **2D Truss Bridge Structural FEM** — [`examples/fem_truss_2d_bridge.omath.json`](examples/fem_truss_2d_bridge.omath.json): 2D finite-element truss solver (`fem_truss_2d`), member axial stresses, nodal displacements, and live `truss2d` deformed plot.
14. **PID Control & Bode Stability Margins** — [`examples/control_pid_bode_stability.omath.json`](examples/control_pid_bode_stability.omath.json): transfer function closed-loop synthesis (`pid_tf`, `bode_tf`, `margin_tf`, `step_tf`) with gain/phase margins.
15. **Cylindrical Pressure Vessel (GOST 34233.2-2016)** — [`examples/pressure_vessel_gost34233.omath.json`](examples/pressure_vessel_gost34233.omath.json): shell/head thickness, MAWP, and SP 16.13330 nozzle fillet weld (`6/6` design checks PASS).
16. **3-Phase 0.4 kV Feeder Cable & RLC Filter (PUE)** — [`examples/electrical_cable_pue_3ph.omath.json`](examples/electrical_cable_pue_3ph.omath.json): 3-phase current, GOST cable ampacity & voltage drop, and RLC resonance (`4/4` design checks PASS).
17. **RC Beam & Snow Load Design (SP 63 / SP 20)** — [`examples/rc_beam_sp63_design.omath.json`](examples/rc_beam_sp63_design.omath.json): snow load zoning, concrete/rebar sizing, cracking moment, and `M(x)` diagram.
18. **Shaft Fatigue & Weibull Reliability** — [`examples/fatigue_shaft_weibull.omath.json`](examples/fatigue_shaft_weibull.omath.json): Goodman/Miner fatigue life, GOST 27.002 Weibull reliability, and Wöhler S-N curve.
19. **Single-Stage Gearbox Reducer (GOST 21354 + AIR Motor)** — [`examples/gearbox_reducer_gost21354.omath.json`](examples/gearbox_reducer_gost21354.omath.json): AIR motor selection, spur gear contact/bending stress, bearing check, and `sigma_H(b_w)` plot.
20. **Shell-and-Tube Heat Exchanger (LMTD & ε-NTU)** — [`examples/shell_tube_heat_exchanger.omath.json`](examples/shell_tube_heat_exchanger.omath.json): water properties, `Re/Pr/Nu`, overall `U`, LMTD/ε-NTU, and dual temperature profile plot.
21. **Seismic Frame Building Analysis (SP 14.13330)** — [`examples/seismic_building_sp14_analysis.omath.json`](examples/seismic_building_sp14_analysis.omath.json): 3-story frame modal seismic forces, base shear/overturning, and response spectrum `beta(T)`.
22. **Hybrid PV + Wind Microgrid & LCOE** — [`examples/pv_wind_hybrid_microgrid.omath.json`](examples/pv_wind_hybrid_microgrid.omath.json): solar array & wind turbine output, NPV/LCOE economics, CO2 savings, and power curve.
23. **Aerospace ISA Atmosphere & Orbital Mission** — [`examples/aerospace_isa_and_orbital_mission.omath.json`](examples/aerospace_isa_and_orbital_mission.omath.json): ISA profile, lift/drag, Mach number, Tsiolkovsky delta-V, LEO velocity/period, and `rho(h)` plot.
24. **CNC Ballscrew & Servo Axis Drive** — [`examples/cnc_ballscrew_servo_drive.omath.json`](examples/cnc_ballscrew_servo_drive.omath.json): ballscrew torque/power, trapezoidal servo acceleration profile, bearing check, and `v(t)` plot.
25. **2D Continuum FEM Cantilever Plate (von Mises)** — [`examples/fem_plate_2d_von_mises.omath.json`](examples/fem_plate_2d_von_mises.omath.json): 192 CST elements, peak von Mises stress & deflection checks, and live `mesh2d` deformed stress colormap.
26. **CFRP Composite Wing Spar (CLT)** — [`examples/cfrp_composite_wing_spar.omath.json`](examples/cfrp_composite_wing_spar.omath.json): symmetric carbon/epoxy laminate stiffness, Tsai-Hill failure index, and ply stress distribution.
27. **2D Thermal FEM Electronics Heatsink** — [`examples/fem_thermal_2d_heatsink.omath.json`](examples/fem_thermal_2d_heatsink.omath.json): steady-state 2D conduction + convective Robin boundary with `mesh2d` temperature field colormap.
28. **Steel Column & Baseplate (SP 16.13330)** — [`examples/steel_column_baseplate_sp16.omath.json`](examples/steel_column_baseplate_sp16.omath.json): slenderness buckling curve `phi`, baseplate bearing pressure, and anchor bolts.
29. **EV Li-Ion Battery Pack & Cooling** — [`examples/ev_battery_pack_and_cooling.omath.json`](examples/ev_battery_pack_and_cooling.omath.json): 14S4P pack energy, C-rate heat generation, thermal rise checks, and ISO 286 housing fit.
30. **LQR Inverted Pendulum & 1D Kalman Filter** — [`examples/lqr_pendulum_and_kalman_filter.omath.json`](examples/lqr_pendulum_and_kalman_filter.omath.json): controllability/observability, CARE LQR pole placement, and gyroscope noise suppression plot.
31. **3D Spatial Steel Truss Tower (`truss3d`)** — [`examples/fem_truss_3d_tripod_tower.omath.json`](examples/fem_truss_3d_tripod_tower.omath.json): 7-node 12-member 3D spatial truss under wind + gravity with isometric `truss3d` deformed SVG.
32. **Rankine Retaining Wall & Joukowsky Water Hammer** — [`examples/retaining_wall_and_water_hammer.omath.json`](examples/retaining_wall_and_water_hammer.omath.json): sliding/overturning safety factors and direct/indirect surge pressure curve `dP(t_close)`.
33. **3D Portal Gantry Crane Frame (6-DOF `truss3d`)** — [`examples/fem_frame_3d_gantry_crane.omath.json`](examples/fem_frame_3d_gantry_crane.omath.json): 6-DOF 3D steel frame under combined biaxial bending, torsion, and compression.
34. **Cryogenic LNG Tank & Radiation Shields** — [`examples/cryo_lng_tank_and_radiation_shield.omath.json`](examples/cryo_lng_tank_and_radiation_shield.omath.json): boil-off rate (`BOR %/day`), multi-shield Stefan-Boltzmann heat leak, and `Q_rad(n_shields)` curve.
35. **SLM Laser Additive Manufacturing & Weldability** — [`examples/slm_laser_additive_and_weldability.omath.json`](examples/slm_laser_additive_and_weldability.omath.json): Gaussian laser beam caustic `w(z)`, SLM volumetric energy density, and IIW carbon equivalent.
36. **Seismic 3-Story MDOF Frame Response (Newmark-beta)** — [`examples/newmark_seismic_mdof_response.omath.json`](examples/newmark_seismic_mdof_response.omath.json): Rayleigh damping, Newmark-beta time history `u(t)`, interstory drift checks, and SDOF comparison.
37. **Gas Turbine Disk, Lame Cylinder & Neuber Plasticity** — [`examples/turbine_disk_lame_and_neuber.omath.json`](examples/turbine_disk_lame_and_neuber.omath.json): Inconel 718 rotating disk stress profile, thick-wall casing, 3D hub tensor, and Neuber notch correction.
38. **Hertz Bearing Contact, Mode-I SIF & 1D Quench PDE** — [`examples/hertz_contact_and_heat_quench_pde.omath.json`](examples/hertz_contact_and_heat_quench_pde.omath.json): spherical Hertz contact pressure, fracture `K_I`/`a_crit`, and Crank-Nicolson 1D transient heat quench profile `T(x)`.
39. **Winkler Elastic Foundation Beam FEM** — [`examples/winkler_foundation_beam_fem.omath.json`](examples/winkler_foundation_beam_fem.omath.json): 10 m reinforced concrete foundation beam under two columns on Winkler soil subgrade (`fem_winkler_beam`) with contact pressure, bending moment `M(x)`, and settlement `w(x)` checks.
40. **2D FEM Plate with Circular Hole (Kirsch Stress Concentration)** — [`examples/fem_plate_hole_stress_concentration.omath.json`](examples/fem_plate_hole_stress_concentration.omath.json): quarter-symmetry graded CST mesh (`fem_plate_hole_mesh`), `fem_plane_stress` von Mises field (`mesh2d`), and analytical Kirsch `K_t` verification.

---

## CLI Usage

```bash
# Evaluate or lint a worksheet (.omath.json or .mcdx)
openmath eval examples/beam_bending_sopromat.omath.json
openmath lint examples/gost_bolt_flange_joint.omath.json --strict

# Universal one-command converter (.mcdx / .omath.json -> .omath.json / .mcdx / .pdf / .docx / .scad)
openmath convert examples/beam_bending_sopromat.omath.json "Beam Report.pdf" --lint
openmath convert examples/gost_bolt_flange_joint.omath.json flange.scad --scad-template flange

# Inspect and XSD-validate a Mathcad Prime .mcdx archive
openmath inspect-mcdx tests/fixtures/io.mcdx --validate

# Batch-generate variants from .xlsx / .csv / .json -> .omath/.mcdx/.pdf/.docx + summary.xlsx/csv/json
openmath batch examples/beam_bending_sopromat.omath.json \
  --variants examples/beam_25_variants.json \
  --outputs "M_max,sigma,k_zap,f_max" \
  --formats "omath,mcdx,pdf,docx" \
  --out-dir out_group

# Parametric CAD templates, diagnostics, 2D DXF R12, and OpenSCAD
openmath cad doctor --json
openmath cad template flange -o flange.FCStd
openmath cad dxf ibeam --profile 20B1 -o ibeam_20b1.dxf
openmath cad export examples/gost_bolt_flange_joint.omath.json flange.FCStd -o flange_updated.FCStd
```

---

## Python API

```python
from openmath import batch_variants, evaluate_worksheet, export_docx, export_pdf, read_mcdx, write_mcdx
from openmath.linter import lint_worksheet

# 1. Open, evaluate, and lint a PTC Mathcad Prime .mcdx file without PTC Mathcad installed
ws = read_mcdx("tests/fixtures/io.mcdx")
evaluated = evaluate_worksheet(ws)
report = lint_worksheet(evaluated)

# 2. Export to clean vector PDF, native OMML DOCX, or updated .mcdx
export_pdf(evaluated, "Report.pdf")
export_docx(evaluated, "Report.docx")
write_mcdx(evaluated, "Updated.mcdx")

# 3. Batch-generate variants from .xlsx / .csv / Python list -> summary.xlsx + reports
summary = batch_variants(
    template="examples/beam_bending_sopromat.omath.json",
    variants=[
        {"name": "Variant 01", "inputs": {"q": {"value": 12, "units": "kN/m"}, "L": {"value": 4.0, "units": "m"}}},
        {"name": "Variant 02", "inputs": {"q": {"value": 16, "units": "kN/m"}, "L": {"value": 4.5, "units": "m"}}},
    ],
    outputs=["M_max", "sigma", "k_zap", "f_max"],
    formats=("omath", "mcdx", "pdf", "docx"),
    out_dir="out_variants",
)
```

---

## Model Context Protocol (MCP) Server (`openmath-mcp`)

OpenMath includes a standards-compliant **Model Context Protocol** server (`protocolVersion: 2025-03-26`) supporting both **`stdio`** and **`Streamable HTTP`** transports.

### Available MCP Tools (28)

| Tool | Description |
| --- | --- |
| `math_open_mcdx` | Open an `.mcdx` or `.omath.json` file, evaluate all regions, and return structured outputs & aliases. |
| `math_create_sheet` | Create a new worksheet from region specs, evaluate it, and optionally save as `.omath.json` or `.mcdx`. |
| `math_evaluate` | Recalculate a sheet with optional input overrides and dimensional verification. |
| `math_solve` | Execute a unit-aware Solve Block (`find`, `minimize`, `maximize`). |
| `math_export` | Export a worksheet to `.mcdx` (with XSD check), GOST `.pdf`, native OMML `.docx`, `.ipynb`, `.tex`, `.md`, `.html`, `.xlsx`, `.py`, or `.m`. |
| `math_batch_variants` | Generate 1..100+ variants in `.omath.json` / `.mcdx` / `.pdf` / `.docx` + `summary.xlsx`/`summary.csv`. |
| `cad_sync_variables` | Inspect, export, import, or batch-generate parametric CAD models (`.FCStd`, `.FCMacro`, `.scad`, `.stl`, `.dxf`, `.json`, KOMPAS-3D). |
| `lint_worksheet` | Run engineering linter checks (errors, units, NaN/Inf, undefined variables with suggestions, A4/GOST layout bounds). |
| `diff_worksheets` | Compute structured semantic diff between two worksheet versions (inputs, formulas, evaluated outputs). |
| `design_checks` | Run automated engineering utilization and pass/fail compliance checks across a worksheet. |
| `sign_and_verify` | Compute or verify cryptographic SHA-256 integrity sign-off stamps on worksheets. |
| `search_standards` | Search built-in GOST, SP, Eurocode 3, PUE, and material property tables. |
| `optimize_worksheet` | Run constrained optimization over numeric worksheet inputs with Pint units and feasibility reporting. |
| `export_bom` | Extract and export a GOST Bill of Materials / specification table (CSV, monochrome XLSX, JSON). |
| `system_doctor` | Run environment diagnostics, library checks, CAD bridge availability, and live Pint evaluation self-test. |
| `audit_worksheet` | Run comprehensive engineering quality audit (`A`–`D` grade, 0..100 score, lint + checks + layout). |
| `verify_benchmarks` | Execute all 500 analytical & GOST/SP engineering verification benchmarks through the live Pint engine. |
| `run_sheet_tests` | Execute declarative `.omath.test.json` calculation test suites with optional JUnit XML output. |
| `session_create` | Create a stateful live OpenMath Studio session synced over WebSocket/SSE with open browser tabs. |
| `session_list` | List all active live Studio sessions with versions and subscriber counts. |
| `session_get` | Retrieve the current evaluated worksheet snapshot for a live session. |
| `session_upsert_region` | Insert or update a region (`math`, `text`, `table`, `plot`, `solve`, `program`, `area`, `control`) in a live session and broadcast to Studio UI. |
| `session_delete_region` | Delete a region by ID from a live session, recalculate, and broadcast to Studio UI. |
| `session_evaluate` | Recalculate a live session (with optional input overrides) and broadcast updated results to Studio UI. |
| `session_delete` | Close and remove an active live session. |
| `session_trigger_control` | Trigger an interactive worksheet `Control` (`Slider`/`Checkbox`/`ComboBox`/`Button`/`TextBox`) in a live session and broadcast updates. |
| `efi_registry` | List, register, invoke, unregister, and scaffold sandboxed C/Rust/WebAssembly `UserEFI` external functions. |
| `math_symbolic` | Evaluate symbolic CAS expressions with modifier chains (`assume`, `parfrac`, `collect`, `coeffs`, `rewrite`, `laplace`/`fourier`/`ztrans`) and symbolic matrices (`det`/`inv`/`eigenvals`) with units. |

### Connecting via `stdio` / Streamable HTTP

```json
{
  "mcpServers": {
    "openmath": {
      "command": "openmath-mcp",
      "args": ["--transport", "stdio"]
    }
  }
}
```

```bash
openmath-mcp --transport http --host 127.0.0.1 --port 8766
# Endpoint: POST http://127.0.0.1:8766/mcp
```

---

## Packaging & Distribution (Windows, Linux, Docker)

- **Windows x64 NSIS Installer & Portable Bundle (zero Python required)**: [`.github/workflows/release-desktop.yml`](.github/workflows/release-desktop.yml), [`packaging/windows/openmath_installer.nsi`](packaging/windows/openmath_installer.nsi), and [`packaging/windows/build_windows_portable.ps1`](packaging/windows/build_windows_portable.ps1) build `OpenMath-Setup-x64.exe` (silent `/S` support, Start Menu/Desktop shortcuts, per-user HKCU `.omath`/`.omath.json`/`.mcdx`/`.xmcd` double-click associations, clean uninstaller) and `OpenMath-Windows-x64.zip` + `SHA256SUMS.txt` (Tauri v2 `OpenMath Desktop.exe` + PyInstaller `openmath-backend` sidecar).
- **Linux Standalone (`.deb` + `.AppImage` + Python Wheel/sdist, zero system Python)**: [`packaging/linux/build_linux_bundle.sh`](packaging/linux/build_linux_bundle.sh) and [`.github/workflows/release-linux.yml`](.github/workflows/release-linux.yml) (smoke-tested in sterile `env -i PATH=/usr/bin:/bin` on Ubuntu for Astra Linux / RED OS / Debian / Ubuntu).
- **On-Premise Docker**: [`Dockerfile`](Dockerfile) (multi-stage `node:22-alpine` -> `python:3.12-slim`, non-root user, `/api/health` `HEALTHCHECK`) + [`docker-compose.yml`](docker-compose.yml).

---

## Testing & Quality Gates

```bash
# Python engine, units, .mcdx/.xmcd round-trip, result.xml parity, PDF/DOCX, CAD, linter, MCP, security, licenses/hygiene
pytest -v

# Performance benchmark (250 Pint formulas, 25 batch variants, PDF/DOCX/MCDX)
python tools/perf_benchmark.py

# Frontend production build & Playwright E2E (all 40 examples + 64+ live UI scenarios)
cd web && npm run build
npx playwright test
```

---

## License & Attributions

Released under the [Apache License 2.0](LICENSE) (see also [NOTICE](NOTICE)). OpenMath contains zero proprietary PTC code or libraries and zero GPL/AGPL/LGPL/SSPL runtime dependencies. See [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md) for open-source library attributions.
