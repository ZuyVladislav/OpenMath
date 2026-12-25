# OpenMath

[![CI](https://github.com/ZuyVladislav/OpenMath/actions/workflows/ci.yml/badge.svg)](https://github.com/ZuyVladislav/OpenMath/actions/workflows/ci.yml)
[![Linux Standalone](https://github.com/ZuyVladislav/OpenMath/actions/workflows/release-linux.yml/badge.svg)](https://github.com/ZuyVladislav/OpenMath/actions/workflows/release-linux.yml)
[![License: Apache-2.0](https://img.shields.io/badge/License-Apache_2.0-blue.svg)](LICENSE)
[![Python 3.11+](https://img.shields.io/badge/python-3.11%2B-blue.svg)](pyproject.toml)

**OpenMath** is an open-source, Apache-2.0 engineering calculation notebook designed as a modern, 1-to-1 `.mcdx`-compatible alternative to **PTC Mathcad Prime**.

Write live 2D mathematical formulas on A4 calculation sheets with automatic physical unit checking, symbolic algebra, Solve Blocks (`Find`/`Minimize`/`Maximize`/`Odesolve`/`Pdesolve`), Mathcad & Python program blocks, logarithmic/quiver/contour/3D plots, clean GOST 2.104 PDF and native Word OMML (`<m:oMath>`) DOCX export, bidirectional CAD integration (KOMPAS-3D, FreeCAD, 2D DXF R12, OpenSCAD), Excel `.xlsx`/`.csv` batch variant generation, an engineering worksheet linter, and a built-in Model Context Protocol (`openmath-mcp`) server.

---

## Benchmarks & Parity Verification

All numerical parity, licensing, and performance checks are reproducible and automated in CI (`pytest`, `tools/corpus_benchmark.py`, `tools/perf_benchmark.py`):

| Benchmark | Result |
| --- | --- |
| **PTC Mathcad Prime Reference Fixtures (15 `.mcdx`)** | **334/357** numerical `result.xml` matches (**97.7%** deterministic parity) |
| **External Corpus `MCDX-106` — Open Train (74 `.mcdx`)** | **39.83% -> 81.18%** (`1376/1695`, **0 timeouts**); **90.47%** (`1357/1500`) / **91.38%** excl. PRNG on 68 self-contained sheets (34/74 exact 100%) |
| **External Corpus `MCDX-106` — Blind Validation (32 `.mcdx`)** | **28.52% -> 56.52%** (`325/575`, **0 regressions**, **0 timeouts**); **61.46%** (`319/519`, 16/30 exact 100%) on 30 self-contained sheets |
| **Official Engineering Suite (10 `.omath.json`)** | **10/10** pass `openmath lint --strict` (0 errors, 0 warnings), JSON Schema validation, `.mcdx` round-trip + XSD validation (0 mismatches), and Playwright layout audit (0 DOM overlaps) |
| **Performance & Scale (`tools/perf_benchmark.py`)** | **250 Pint formulas in 0.37 s** (1.5 ms/formula), **25 batch variants** (`summary.xlsx`/`.csv`/`.json`) in **0.25 s**, PDF in **0.09 s**, OMML DOCX in **0.02 s**, `.mcdx` in **0.01 s** |
| **License Compliance** | **Apache-2.0**, **0% GPL/AGPL/LGPL/SSPL** runtime dependencies (enforced by `tests/test_licenses_and_hygiene.py`) |

---

## Key Capabilities

| Capability | OpenMath Implementation |
| --- | --- |
| **2D WYSIWYG Math Canvas** | React + TypeScript + **MathLive** (`<math-field>`) + **KaTeX** on A4/Letter sheets with Mathcad-style **click-to-type red crosshair (`+`)**, inline output unit selector right next to `=`, **collapsible Area regions**, ribbon tabs, 50-step Undo/Redo, **Report / Print A4 mode (`@media print`)**, **Variables Drawer**, **Error Navigator**, **`Ctrl+F` worksheet search**, **GOST/SP/ODE function catalog**, **F1 / `?` hotkeys cheatsheet**, **`.mcdx`/`.omath.json` drag-and-drop**, **2D plots with `Log X`/`Log Y` decade grids, 2D Quiver vector fields with colorbar, dual Y-axis, tolerance markers, direct `↓ SVG` export**, plus Contour & interactive 3D Surface plots and optional **GOST 2.104-2006** title block frame. |
| **GOST Steel, SP Tables & Live Tables** | Built-in **GOST & SP engineering catalogs** with Pint units: I-beams (GOST 8239-89), channels (GOST 8240-97), angles (GOST 8509-93), round pipes (GOST 10704-91), profile box pipes (GOST 30245-2003), cold-formed channels (GOST 8278-83), metric bolts & strength classes (GOST 7798-70 / GOST 33259 / SP 16), steels, SP 16 buckling `sp_phi`, SP 63 concrete/rebar, SP 20 snow/wind; plus zero-dependency **`READEXCEL`/`WRITEEXCEL`/`READCSV`/`WRITECSV`**, in-card CSV/XLSX import/export, auto-fit column widths, and GOST 2.105 multipage table continuation in PDF/DOCX. |
| **Physical Units & Dimensions** | Powered by **Pint** with SI, USCS (`<currentUnitSystem name="us"/>`, `ft`/`in`/`lbf`/`psi`/`kip`/`ksi`/`pcf`), and engineering/GOST aliases (`mm`, `m`, `MPa`, `GPa`, `kN`, `kN·m`, `rpm`, `kW`, `rad/s`, `man_hour`, `machine_hour`, `RUB`, Cyrillic units `мм`, `МПа`, `кН`, `кВт`, `об/мин`), explicit variable vs. unit precedence, partial `unitOverride` scaling, and strict dimensionality checking. |
| **Symbolic, ODE, PDE & Numerical Engine** | **SymPy + NumPy + SciPy**: `:=` definitions, `=` evaluations, `->` symbolic transforms (`simplify`, `expand`, `factor`, `solve`, `substitute`, `diff`, `integrate`, `series`, `laplace`, `invlaplace`), **1D PDE solver `Pdesolve`** (parabolic heat/diffusion and hyperbolic wave equations via method of lines with Dirichlet/Neumann BCs and Pint units), **ODE solvers** (`Odesolve`, `rkfixed`, `rkadapt`, `radau`, `bdf`), **polar phasors**, `FFT`/`IFFT`/`CFFT`/`ICFFT`, regressions (`linfit`, `genfit`, `polyfit`, `regress` + `interp`, `loess`, `expfit`, `logfit`, `pwrfit`), `QR`/`det`/`inv`/`cholesky`/`rref`, Heaviside `Φ`, vectorized conditionals, and 1D/2D recurrent range evaluation. |
| **Solve Blocks & Programs** | Mathcad-style `Given / Constraints / Find / Minerr / Minimize / Maximize / Odesolve / Pdesolve` blocks (regular & parametric) preserving Pint units, plus sandboxed **Mathcad** (`←`, `if/else if/else`, `for`, `while`, `break`, `continue`, `try / on error`, local lambdas, auto-growing 1D/2D arrays with `ORIGIN`, `ProgramRegionCard` toolbar with line numbers) and **Python** script blocks. |
| **1-to-1 `.mcdx` Compatibility** | Clean-room OPC/XML reader & writer (`worksheet30`/`50`, `math30`/`50`, `units10`, `result10`, `integration10`, `presentation10`, `XamlPackage`, headers/footers, `<ws:Area>`, `<ws:picture>`, `<ws:excel>`, `<ws:table>`, `<ws:spec-table>`, `<ws:solveblock>`, `<ml:program>`), XSD-validated and verified round-trip across all **10/10 official examples** and **106 external `.mcdx` files**. |
| **Parametric CAD Bridges** | Bidirectional parameter sync (`openmath/cad/`) for **KOMPAS-3D** (Windows COM API 7/5 + recursive `.a3d` subassemblies), **FreeCAD** (native API + headless `.FCStd` `Spreadsheet::Sheet`/`App::VarSet`/`Sketcher`/`PartDesign` + `.FCMacro`), **2D DXF R12** pure-Python GOST profile exporter (6 profiles), **OpenSCAD** (`.scad`), and JSON manifests; 4 built-in GOST 3D templates (`shaft`, `ibeam`, `flange`, `plate`), `openmath cad doctor`, REST `/api/cad/*`, MCP `cad_sync_variables`, and Web `CAD 3D` modal. |
| **Engineering Report Export & Linter** | Two-pass vector **2D-math PDF** (`Лист X из Y` headers/footers, smart `keep-with-next` page breaks, GOST 2.104 frame, log10/quiver/3D plots, GOST 2.105 multipage tables), native **OMML DOCX** (`<m:oMath>`, verified `word365Compatibility: pass`, monochrome black-border tables), **engineering worksheet linter** (`openmath lint`, `POST /api/lint`, MCP `lint_worksheet`, UI drawer with Levenshtein variable suggestions), and universal **`openmath convert`**. |
| **Batch Variants, Desktop, Linux & Docker** | `batch_variants` with direct **`.xlsx`/`.csv`/`.json`** variant tables generating `.omath.json`, `.mcdx`, `.pdf`, `.docx`, monochrome business **`summary.xlsx`**, `summary.csv`, and `summary.json`; zero-Python **Windows x64 portable** (Tauri v2 + PyInstaller), standalone **Linux `.deb` and `.AppImage`** (Ubuntu / Astra Linux / RED OS), and multi-stage non-root **Docker** (`Dockerfile` + `docker-compose.yml`). |
| **Built-in MCP Server** | Standard **Model Context Protocol** (`openmath-mcp`, protocol `2025-03-26`) over `stdio` and `Streamable HTTP` (`POST /mcp`) exposing **8 stable tools** over the unified Service API. |

---

## Documentation & Schemas

- **[Architecture Overview](docs/ARCHITECTURE.md)** — core modules, data flow, Service API, and storage layout.
- **[CAD Integration Guide](docs/CAD_INTEGRATION.md)** — KOMPAS-3D, FreeCAD, 2D DXF R12, OpenSCAD, templates, and batch 3D variants.
- **[Linux & On-Premise Deployment](docs/LINUX_DEPLOYMENT.md)** — standalone `.deb`/`.AppImage`, Astra Linux / RED OS, and Docker Compose.
- **[User Guide (RU)](docs/USER_GUIDE_RU.md)** — practical engineering workflow guide in Russian.
- **[Known Limits & Corpus Notes](docs/KNOWN_LIMITS.md)** — documented boundaries (external proprietary DLLs, 1D `Pdesolve` scope, external `<include>`).
- **[Official `.omath.json` JSON Schema](schemas/omath.schema.json)** — Draft 2020-12 schema generated from `Worksheet.model_json_schema()`.
- **[Changelog](CHANGELOG.md)** — release history (`v1.0.0` -> `v1.1.0`).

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

## Included Engineering Examples (10/10 Strict-Lint & Round-Trip Verified)

1. **Strength of Materials (Sopromat)** — [`examples/beam_bending_sopromat.omath.json`](examples/beam_bending_sopromat.omath.json): simply supported steel beam, `M(x)` plot, unit-aware Solve Block for `h_req`.
2. **Machine Design (Gearbox Shaft)** — [`examples/shaft_machine_design.omath.json`](examples/shaft_machine_design.omath.json): GOST Cyrillic units (`кВт`, `об/мин`, `МПа`), Mathcad Program Block for Ra40 diameter selection.
3. **Construction Costing (ENiR Earthwork)** — [`examples/enir_construction_earthwork.omath.json`](examples/enir_construction_earthwork.omath.json): excavation volume, soil table, `machine_hour`, and cost (`kRUB`).
4. **GOST Rolled Steel Beam & 3D Plate Deflection** — [`examples/gost_beam_and_3d_plate.omath.json`](examples/gost_beam_and_3d_plate.omath.json): `gost_pick_ibeam` (GOST 8239-89), `gost_steel`, collapsible Area, dual-Y plot with limit marker, 3D Surface + Contour plots.
5. **Bode Plot & 2D Vector Field** — [`examples/bode_and_vector_field.omath.json`](examples/bode_and_vector_field.omath.json): logarithmic decade grid (`log_x`), 2D `quiver` velocity field with `|V|` colorbar, A4 headers/footers.
6. **Reinforced Concrete Beam Flexure (SP 63.13330)** — [`examples/sp63_rc_beam_flexure.omath.json`](examples/sp63_rc_beam_flexure.omath.json): concrete B25, rebar A500 (`sp_concrete`, `sp_rebar`), `xi <= xi_R` check, reinforcement area `A_s`, and `M(x)` plot.
7. **Bolted Flange Joint (GOST 33259 / SP 16)** — [`examples/gost_bolt_flange_joint.omath.json`](examples/gost_bolt_flange_joint.omath.json): `gost_bolt`, `gost_bolt_class`, safety factor `k_safety`, with CAD output aliases (`D_outer`, `d_hole`, `t_flange`) wired to the 3D `flange` template.
8. **Pipeline Hydraulics (Darcy–Weisbach / Altshul)** — [`examples/hydraulics_darcy_weisbach.omath.json`](examples/hydraulics_darcy_weisbach.omath.json): Reynolds number, friction factor, head loss, pump power (`kW`), and `h_f(Q)` curve.
9. **Heat Exchanger Thermal Sizing (LMTD)** — [`examples/thermal_heat_exchanger.omath.json`](examples/thermal_heat_exchanger.omath.json): log-mean temperature difference, overall heat transfer coefficient `W/(m^2*K)`, surface area, and tube count.
10. **Cylindrical Gear Drive (GOST 21354)** — [`examples/gear_drive_gost21354.omath.json`](examples/gear_drive_gost21354.omath.json): torque, Hertzian contact stress `sigma_H`, safety factor `k_H`, and CAD output aliases (`d_1`, `d_2`, `a_w`, `b_w`, `z_2`).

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

### Available MCP Tools (8)

| Tool | Description |
| --- | --- |
| `math_open_mcdx` | Open an `.mcdx` or `.omath.json` file, evaluate all regions, and return structured outputs & aliases. |
| `math_create_sheet` | Create a new worksheet from region specs, evaluate it, and optionally save as `.omath.json` or `.mcdx`. |
| `math_evaluate` | Recalculate a sheet with optional input overrides and dimensional verification. |
| `math_solve` | Execute a unit-aware Solve Block (`find`, `minimize`, `maximize`). |
| `math_export` | Export a worksheet to `.mcdx` (with XSD check), GOST `.pdf`, or native OMML `.docx`. |
| `math_batch_variants` | Generate 1..100+ variants in `.omath.json` / `.mcdx` / `.pdf` / `.docx` + `summary.xlsx`/`summary.csv`. |
| `cad_sync_variables` | Inspect, export, import, or batch-generate parametric CAD models (`.FCStd`, `.FCMacro`, `.scad`, `.json`, KOMPAS-3D). |
| `lint_worksheet` | Run engineering linter checks (errors, units, NaN/Inf, undefined variables with suggestions, A4/GOST layout bounds). |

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

# Frontend production build & Playwright E2E (all 10 examples + UI features)
cd web && npm run build
npx playwright test
```

---

## License & Attributions

Released under the [Apache License 2.0](LICENSE) (see also [NOTICE](NOTICE)). OpenMath contains zero proprietary PTC code or libraries and zero GPL/AGPL/LGPL/SSPL runtime dependencies. See [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md) for open-source library attributions.
