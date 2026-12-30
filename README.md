# OpenMath

[![CI](https://github.com/ZuyVladislav/OpenMath/actions/workflows/ci.yml/badge.svg)](https://github.com/ZuyVladislav/OpenMath/actions/workflows/ci.yml)
[![Linux Standalone](https://github.com/ZuyVladislav/OpenMath/actions/workflows/release-linux.yml/badge.svg)](https://github.com/ZuyVladislav/OpenMath/actions/workflows/release-linux.yml)
[![License: Apache-2.0](https://img.shields.io/badge/License-Apache_2.0-blue.svg)](LICENSE)
[Pre-release v0.8.2](CHANGELOG.md#082---2026-12-30)
[![Python 3.11+](https://img.shields.io/badge/python-3.11%2B-blue.svg)](pyproject.toml)

**OpenMath** is an open-source, Apache-2.0 engineering calculation notebook designed as a modern, 1-to-1 `.mcdx`-compatible alternative to **PTC Mathcad Prime**.

Write live 2D mathematical formulas on multi-tab A4 calculation sheets with automatic physical unit checking, symbolic algebra & Laplace transforms, Solve Blocks (`Find`/`Minimize`/`Maximize`/`Odesolve`/`Pdesolve`), 2D/3D structural, modal, buckling, dynamic (Newmark-beta) & thermal FEM (`mesh2d`/`truss3d` SVG), control/LQR/Kalman/DSP, DoE/RSM/Sobol/Kriging, elastoplasticity/Hertz contact/1D transient PDEs, universal worksheet optimization (`openmath optimize`), 45 engineering standards & signal domains (235 canonical functions), live inline `ExcelComponent` (formula grid + `.xlsx`/`.mcdx`), interactive worksheet `Controls` (`Slider`/`Checkbox`/`ComboBox`/`Button`/`TextBox`), Image Processing & Wavelets/DSP, sandboxed WebAssembly `UserEFI` (C/Rust/WASM), Mathcad & Python program blocks, GOST 2.104 PDF (title page, TOC, `/Outlines`, merged batch albums, monochrome diff reports), Word 365-audited native OMML (`<m:oMath>`) DOCX, bidirectional Jupyter `.ipynb`, LaTeX/Markdown/HTML/Gallery/Excel/Python/MATLAB/BOM export, `.mcdx` / `.xmcd` (Mathcad 12–15) / `.sm` / `.m` / `.xlsx` / `.csv` / `.ipynb` import & parallel directory migration (`openmath convert-dir`), bidirectional CAD integration (KOMPAS-3D, FreeCAD + STEP AP214, watertight 3D STL including gears & vessels, layered 2D DXF R12 drawings, OpenSCAD, SolidWorks/Inventor/T-FLEX), automated Design Checks, Quality Audit (`openmath audit`), declarative CI test runner (`openmath test` + `openmath ci-init`), 250-case Analytical Verification Book (`openmath verify-benchmarks`), SHA-256 sign-off, AES-256-GCM Protect Area, Stateful Live Session API (WebSocket/SSE), Python SDK & plugins (`py.typed`), and a 27-tool Model Context Protocol (`openmath-mcp`) server.

---

## Studio Interface

OpenMath Studio 0.8.2 (UI v6) keeps formulas, tables and charts on white A4 paper in both light and graphite workspaces. Select an operator in the math palette or hover over a Greek letter to see its keyboard shortcut.

### Plate Deflection in the Graphite Workspace

Open [the GOST beam and plate example](examples/gost_beam_and_3d_plate.omath.json) and go to page 2. Drag the surface to rotate it. Hover over a face to read the nearest sampled node. Select the chart to toggle the contour projection below the plate.

![White A4 sheet in the dark workspace with a stiffness matrix, projected contours and a deflection scale in millimeters](docs/images/openmath-dark-shell.png)

### Beam Flexure, 2D Moment Diagram `M(x)` & GOST 2.104 Frame

The [reinforced concrete beam](examples/rc_beam_sp63_design.omath.json) shows the sampled maximum at midspan. Select the diagram to switch extrema labels on or off. The crosshair follows the plotted axis range, including any space beyond the data.

![OpenMath Studio | Beam calculation with 2D bending moment diagram M(x) and GOST 2.104 stamp](docs/images/openmath-beam-gost.png)

### 2D Stiffness Matrix & 3D Plate Deflection Surface `w(x, y)`

The surface uses a Viridis scale, directional shading and a fine mesh. The scale reports deflection in millimeters. Lighting affects the faces only.

![OpenMath Studio | 2D cylindrical stiffness matrix and 3D plate deflection surface](docs/images/openmath-3d-surface-matrix.png)

### GOST Handbook, Calculation Areas and Symbolic Operators

Search for a section, fit, thread or material. Insert a single property or a set of formulas with units. Collapse an area to hide intermediate steps while keeping its results available. The print control is independent of the collapse state.

![GOST handbook and collapsible steel properties](docs/images/openmath-gost-area-symbolic.png)

### Formula Dependency Graph & Built-in Engineering Examples Gallery

| Interactive Formula Dependency Graph | Built-in Engineering Templates Gallery |
| --- | --- |
| ![Formula Dependency Graph](docs/images/openmath-dependency-graph.png) | ![Engineering Examples Gallery](docs/images/openmath-examples-gallery.png) |

---

## Benchmarks & Parity Verification

All numerical parity, licensing, and performance checks are reproducible and automated in CI (`pytest`, `tools/corpus_benchmark.py`, `tools/perf_benchmark.py`):

| Benchmark | Result |
| --- | --- |
| **PTC Mathcad Prime Reference Fixtures (15 `.mcdx`)** | **334/357** numerical `result.xml` matches (**97.7%** deterministic parity) |
| **External Corpus `MCDX-351` — Open Train (246 `.mcdx`)** | **93.86%** (`3254/3467`) self-contained excl. PRNG (**96.30%** excl. 27 `Pending`-cache templates; **117 exact 100%**, **0 timeouts**, **57 s**) |
| **External Corpus `MCDX-351` — Blind Validation (105 `.mcdx`)** | **94.59%** self-contained excl. PRNG (**105/105 readable**, **58 exact 100%**, **0 timeouts**) |
| **Cross-Domain Holdout `.mcdx` Suite (8 complex sheets)** | **8/8 (100%, 28/28 checks)** direct accuracy, XSD validity & lossless round-trip |
| **Analytical Verification Book (`openmath verify-benchmarks`)** | **250/250** classical engineering benchmarks PASS through the live Pint engine (**max relative error `0.03%`**) |
| **Official Engineering Suite (38 `.omath.json`)** | **38/38** pass `openmath lint --strict` (0 errors, 0 warnings), JSON Schema validation, `.mcdx` round-trip + XSD validation, and Playwright layout audit (**0 DOM overlaps**) |
| **Automated Test Suites** | **747+ `pytest`** unit/integration/contract tests + **48+ Playwright E2E** live-browser scenarios |
| **Stress & Scale (`tools/stress_benchmark.py`)** | **1000 Pint formulas in 1.38 s** (`5.47 MB` RAM), **50 concurrent `/api/evaluate` requests** `p50=115 ms` / `p95=221 ms` (**0 errors**), PDF `0.30 s`, OMML DOCX `0.08 s` |
| **License Compliance** | **Apache-2.0**, **0% GPL/AGPL/LGPL/SSPL** runtime dependencies (enforced by `tests/test_licenses_and_hygiene.py`) |

---

## Key Capabilities

| Capability | OpenMath Implementation |
| --- | --- |
| **2D WYSIWYG Math Canvas & Multi-Tab Studio** | React + TypeScript + **MathLive** + **KaTeX** on A4/Letter sheets with **Multi-Tab Workspace (`SheetTabsBar` + Compare Open Tabs + cross-tab `Ctrl+C`/`Ctrl+V`)**, **Interactive Engineering Wizards** (**ISO 286 Fits**, **2D Mohr Circle**, **5-Profile Section Calculator**, **Beam Q/M/w Diagrams**, **Visual Matrix Editor**, **Interactive 262-fn Handbook**, **Examples Gallery**, **Sheet Test Runner**), **A4 DOM Overlap Checker & 1-click Auto-Fixer**, **Lock Layout mode**, **`F9` recalc + `ms` telemetry**, **Fit A4 Width zoom**, **Math Symbols Palette & Quick Units Popover**, **Multi-select Alignment Toolbar**, **9 1-click Engineering Snippets**, **Plot CSV/PNG/SVG export**, **Variables CSV & Markdown copy**, **Command Palette (`Ctrl+K`)**, **Search & Replace (`Ctrl+H`)**, **Document Outline**, **Calculator Form**, **Batch Variants**, **Optimization Wizard**, **Dependency Graph**, **Audit**, **Doctor**, **Diff PDF**, **Portfolio ZIP**, and **2D/3D FEM `mesh2d`/`truss3d`, Polar, Histogram, Truss 2D, Tornado, Log, Quiver, Contour & 3D Surface plots**. |
| **42 Engineering Standards Domains (200 Canonical Functions)** | Built-in **GOST, SP, PUE, IEC, API & Eurocode 3** catalogs with Pint units (`openmath/standards/`, documented in `docs/FUNCTION_REFERENCE.md`): steel profiles & SP 16 welds/connections/column stability, SP 20 loads, SP 63 concrete, SP 64 timber, SP 14 seismic, SP 51 acoustics, SP 22/24 geotechnics & piles, SP 34 roads, Rankine walls & Joukowsky water hammer, SP 52/60 building MEP & Manning channels, heat exchangers, composites CLT & heat pumps/valves, GOST 34233.2 vessels, GOST 33259 flanges, GOST 21354 gears / belts / motors, shafts/splines/hydraulics, GOST 25346 / ISO 286 fits & EV batteries, CNC milling/turning & sheet-metal bending, additive SLM/FDM & IIW weldability, marine stability / cryo LNG / radiation shields, oil & gas API 5C3 / Weymouth, optics/photonics, cranes/rail, IAPWS-IF97 steam / ISA aero / orbital, chemical process & renewables, power systems / IEC 60909, robotics/CNC, and turbomachinery. |
| **Physical Units & Dimensions** | Powered by **Pint** with SI, USCS (`<currentUnitSystem name="us"/>`), and engineering/GOST aliases (`mm`, `MPa`, `GPa`, `kN`, `kN·m`, `rpm`, `kW`, `man_hour`, `RUB`, Cyrillic `мм`, `МПа`, `кН`, `кВт`, `об/мин`), engineering `10^3k` notation, and dedicated CLI/REST/UI unit converter (`openmath units`, `/api/units/convert|catalog`). |
| **2D/3D FEM, Dynamics, Plasticity, Control/DSP, DoE & Symbolic Engine** | **SymPy + NumPy + SciPy**: **3D spatial trusses (`fem_truss_3d`) & 6-DOF 3D frames (`fem_frame_3d`) with isometric `truss3d` SVG**, **2D CST stress (`fem_plane_stress`) & thermal (`fem_thermal_2d`) FEM with `mesh2d` colormaps**, **2D modal (`fem_truss_modal_2d`), buckling (`fem_truss_buckling_2d`), Rayleigh damping & Newmark-beta SDOF/MDOF dynamics**, **3D stress tensors / Mohr circle / polygon Green's theorem sections / Lame thick cylinders / rotating disks / Ramberg-Osgood & Neuber plasticity / circular plates / Hertz contact / Mode-I SIF / 1D Crank-Nicolson heat & wave PDEs**, **symbolic Laplace/series/limits**, **Control/LQR/1D & ND Kalman/Ricker CWT/Holt/DSP**, **DoE/LHS/RSM/Sobol & Kriging/Bayesian EI**, HiGHS MILP/LP, PCHIP/STFT, Monte Carlo/Tornado, and universal worksheet optimization (`openmath optimize`). |
| **Solve Blocks & Programs** | Mathcad-style `Given / Constraints / Find / Minerr / Minimize / Maximize / Odesolve / Pdesolve` blocks (regular & parametric) preserving Pint units, plus sandboxed **Mathcad** (`←`, `if/else if/else`, `for`, `while`, `break`, `continue`, `try / on error`, local lambdas, auto-growing 1D/2D arrays with `ORIGIN`) and **Python** script blocks with wall-clock timeout guards. |
| **`.mcdx`, `.sm`, `.m`, `.xlsx`, `.csv` & Bidirectional `.ipynb`** | Clean-room OPC/XML `.mcdx` reader & writer (XSD-validated round-trip across **38/38 official examples**, **92.09%** `OPEN_TRAIN` / **82.12%** `BLIND_105` on `MCDX-351`), plus zero-GPL pure-Python importers for **SMath Studio `.sm`**, **MATLAB / GNU Octave `.m`**, **Excel `.xlsx`**, **experimental `.csv`/`.tsv` sensors**, **bidirectional lossless Jupyter `.ipynb`**, and parallel **`openmath convert-dir`**. |
| **Parametric CAD Bridges, 3D STL/STEP & Layered 2D DXF** | Bidirectional parameter sync (`openmath/cad/`) for **KOMPAS-3D** (COM API 7/5 + `.a3d`), **FreeCAD** (`.FCStd`, `.FCMacro`, **STEP AP214** headless macro CLI & REST), **SolidWorks / Inventor / T-FLEX** parameter tables, pure-Python watertight **3D STL** (`shaft`, `flange`, `ibeam`, `plate`, **`spur_gear`**, **`pressure_vessel`**), layered **2D DXF R12** (`CONTOUR`/`AXIS`/`DIMENSIONS`/`TEXT`, including **`flange_drawing`** & **`beam_elevation`**), **OpenSCAD** (`.scad`), and JSON manifests. |
| **Publication Exporters, CI/CD Testing, Governance & SDK** | GOST 2.104 **2D-math PDF** (title page, auto-TOC, `/Outlines`, merged batch albums, monochrome **Diff PDF**), Word 365-audited native **OMML DOCX** (with GOST Design Checks summary & `validate_docx_ooxml`), **bidirectional `.ipynb`**, **LaTeX (`.tex`)**, **Markdown (`.md`)**, **offline HTML & Gallery (`openmath gallery`)**, 3-tab **Excel (`.xlsx`)**, runnable **Python (`.py`)** & **MATLAB (`.m`)**, **GOST BOM (CSV/XLSX)**, **Linter**, **Quality Audit**, **Verification Book (38/38)**, **Declarative CI Test Runner (`openmath test` JUnit XML + `openmath ci-init`)**, **System Doctor**, **Semantic Diff**, **SHA-256 Sign-off**, **Portfolio Bundler**, `openmath.toml`, **8 templates**, typed **Python SDK (`py.typed`)**, and `@plugin_function` plugins. |
| **Parallel Batch, Desktop, Linux & Docker** | Multithreaded `openmath batch --workers N --merge-pdf` & `openmath convert-dir --workers N`; zero-Python **Windows x64 portable** (Tauri v2 + PyInstaller), standalone **Linux `.deb` & `.AppImage`**, and non-root **Docker**. |
| **Built-in MCP Server (`openmath-mcp`)** | Standard **Model Context Protocol** (`2025-03-26`) over `stdio` and `Streamable HTTP` (`POST /mcp`) exposing **18 stable tools** (`math_*`, `cad_sync_variables`, `lint_worksheet`, `diff_worksheets`, `design_checks`, `sign_and_verify`, `search_standards`, `optimize_worksheet`, `export_bom`, `system_doctor`, `audit_worksheet`, `verify_benchmarks`, `run_sheet_tests`). |

---

## Documentation & Schemas

- **[Architecture Overview](docs/ARCHITECTURE.md)** — core modules, data flow, Service API, and storage layout.
- **[Function Reference Handbook](docs/FUNCTION_REFERENCE.md)** — auto-generated catalog of 42 engineering domains and 200 canonical functions.
- **[Analytical Verification Book](docs/VERIFICATION_BOOK.md)** — 250 classical analytical benchmarks (`openmath verify-benchmarks`, max error `0.03%`).
- **[Migration Guide from PTC Mathcad Prime](docs/MIGRATION_FROM_MATHCAD.md)** — practical transition guide from Mathcad Prime 4–11 / SMath / MATLAB / Excel to OpenMath.
- **[Performance & Stress Report](docs/PERFORMANCE.md)** — 500/1000 Pint formula benchmarks & 50-client concurrency report.
- **[Python SDK & Plugins Guide](docs/SDK_AND_PLUGINS.md)** — fluent typed `Sheet` API (`py.typed`), Jupyter notebooks, and `@plugin_function` / `entry_points` extensions.
- **[CLI & REST API Reference](docs/CLI_AND_API_REFERENCE.md)** — complete reference of `openmath` CLI commands, 58 FastAPI endpoints (`docs/OPENAPI.json`), and 18 MCP tools.
- **[CAD Integration Guide](docs/CAD_INTEGRATION.md)** — KOMPAS-3D, FreeCAD (STEP AP214), 3D STL, layered 2D DXF R12, OpenSCAD, SolidWorks/Inventor/T-FLEX, and batch 3D variants.
- **[Linux & On-Premise Deployment](docs/LINUX_DEPLOYMENT.md)** — standalone `.deb`/`.AppImage`, Astra Linux / RED OS, and Docker Compose.
- **[User Guide (RU)](docs/USER_GUIDE_RU.md)** — practical engineering workflow guide in Russian.
- **[Known Limits & Corpus Notes](docs/KNOWN_LIMITS.md)** — documented boundaries and `MCDX-351` parity history.
- **[Official `.omath.json` JSON Schema](schemas/omath.schema.json)** — Draft 2020-12 schema generated from `Worksheet.model_json_schema()`.
- **[Roadmap](docs/ROADMAP.md)** — pre-1.0 development roadmap and engineering milestones.
- **[Changelog](CHANGELOG.md)** — pre-1.0 release history (`v0.6.0` -> `v0.7.0` -> `v0.7.1` -> `v0.7.2`).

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

## Included Engineering Examples (38/38 Strict-Lint & Round-Trip Verified)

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

### Available MCP Tools (18)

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
| `verify_benchmarks` | Execute all 38 analytical engineering verification benchmarks through the live Pint engine. |
| `run_sheet_tests` | Execute declarative `.omath.test.json` calculation test suites with optional JUnit XML output. |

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

- **Windows x64 Portable (zero Python required)**: run [`packaging/windows/build_windows_portable.ps1`](packaging/windows/build_windows_portable.ps1) (builds `web/dist`, PyInstaller `openmath-backend`, Tauri v2 `OpenMath Desktop.exe`, runs `/api/health` smoke check, and writes `out/OpenMath-Windows-x64.zip` + `SHA256SUMS.txt` with all caches isolated in `.cache/`). Also configured in [`.github/workflows/release-desktop.yml`](.github/workflows/release-desktop.yml).
- **Linux Standalone (`.deb` + `.AppImage`, zero system Python)**: [`packaging/linux/build_linux_bundle.sh`](packaging/linux/build_linux_bundle.sh) and [`.github/workflows/release-linux.yml`](.github/workflows/release-linux.yml) (tested in sterile `env -i PATH=/usr/bin:/bin` on Ubuntu for Astra Linux / RED OS / Debian / Ubuntu).
- **On-Premise Docker**: [`Dockerfile`](Dockerfile) (multi-stage `node:22-alpine` -> `python:3.12-slim`, non-root user, `/api/health` `HEALTHCHECK`) + [`docker-compose.yml`](docker-compose.yml).

---

## Testing & Quality Gates

```bash
# Python engine, units, .mcdx round-trip, result.xml parity, PDF/DOCX, CAD, linter, MCP, licenses/hygiene
pytest -v

# Performance benchmark (250 Pint formulas, 25 batch variants, PDF/DOCX/MCDX)
python tools/perf_benchmark.py

# Frontend production build & Playwright E2E (all 38 examples + 40 UI scenarios)
cd web && npm run build
npx playwright test
```

---

## License & Attributions

Released under the [Apache License 2.0](LICENSE) (see also [NOTICE](NOTICE)). OpenMath contains zero proprietary PTC code or libraries and zero GPL/AGPL/LGPL/SSPL runtime dependencies. See [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md) for open-source library attributions.
