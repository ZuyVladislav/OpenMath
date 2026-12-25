# OpenMath

[![CI](https://github.com/ZuyVladislav/OpenMath/actions/workflows/ci.yml/badge.svg)](https://github.com/ZuyVladislav/OpenMath/actions/workflows/ci.yml)
[![License: Apache-2.0](https://img.shields.io/badge/License-Apache_2.0-blue.svg)](LICENSE)
[![Python 3.11+](https://img.shields.io/badge/python-3.11%2B-blue.svg)](pyproject.toml)

**OpenMath** is an open-source engineering calculation notebook designed as a modern, 1-to-1 `.mcdx`-compatible alternative to **PTC Mathcad Prime**.

Write live 2D mathematical formulas on A4 calculation sheets with automatic physical unit checking, symbolic algebra, Solve Blocks, programming blocks, 2D vector plots, clean GOST PDF and native Word OMML (`<m:oMath>`) DOCX export, batch variant generation (`batch_variants`), and a built-in Model Context Protocol (`openmath-mcp`) server.

---

## Key Capabilities

| Capability | OpenMath Implementation |
| --- | --- |
| **2D WYSIWYG Math Canvas** | React + TypeScript + **MathLive** (`<math-field>`) + **KaTeX** on A4/Letter sheets with Mathcad-style **click-to-type red crosshair (`+`)**, inline output unit selector right next to `=`, **collapsible Area regions** (hidden visually while formulas stay active), ribbon tabs (Math / Matrices / Plots / Document), 50-step Undo/Redo, auto-shift layout, **multi-curve 2D plots (dual Y-axis, tolerance markers, `Log X`/`Log Y`, crosshair tooltip) + Contour & interactive 3D Surface plots**, optional **GOST 2.104-2006** title block frame, and debounced reactive top-to-bottom / left-to-right recalculation. |
| **GOST Steel, SP Tables & Excel/CSV** | Built-in **GOST & SP engineering catalogs** with Pint units: I-beams (GOST 8239-89), channels (GOST 8240-97), angles (GOST 8509-93), round pipes (GOST 10704-91), profile box pipes (GOST 30245-2003), cold-formed channels (GOST 8278-83), metric bolts & strength classes (GOST 7798-70 / SP 16), steels, SP 16 buckling `sp_phi`, SP 63 concrete/rebar, SP 20 snow/wind; plus zero-dependency **`READEXCEL`/`WRITEEXCEL`/`READCSV`/`WRITECSV`**, Excel TSV paste, and per-column table units. |
| **Physical Units & Dimensions** | Powered by **Pint** with full SI and engineering/GOST aliases (`mm`, `m`, `MPa`, `GPa`, `kN`, `kN·m`, `rpm`, `kW`, `rad/s`, `man_hour`, `machine_hour`, `RUB`, Cyrillic units `мм`, `МПа`, `кН`, `кВт`, `об/мин`), automatic conversion (`result_unit`), and strict dimensionality mismatch detection. |
| **Symbolic & Numerical Engine** | **SymPy + NumPy + SciPy**: `:=` definitions, `=` evaluations, `->` symbolic transforms (`simplify`, `expand`, `factor`, `solve`, `diff`, `integrate`, `series`), **ODE & stiff solvers** (`Odesolve`, `rkadapt`, `radau`, `bdf` via `solve_ivp` with Pint units), **polar complex phasors (`220 V ∠ 30 deg`)**, `fft`/`ifft`, **regressions** (`linfit`, `genfit`, `polyfit`, `loess`, `expfit`, `logfit`, `pwrfit`), matrices (`det`, `inv`, `norm*`, `cond*`, `rank`, `cholesky`, `rref`), numerical integration (`quad`), splines, and step-by-step substitution in LaTeX. |
| **Solve Blocks & Programs** | Mathcad-style `Given / Constraints / Find / Minimize / Maximize` blocks (regular & parametric `f(a,b) := Find(x)`) preserving physical units, plus sandboxed **Mathcad** (`←`, `if/else if/else`, `for`, `while`, `break`, `continue`, `try / on error`, recursive program functions, Pint units) and **Python** script blocks. |
| **1-to-1 `.mcdx` Compatibility** | Native clean-room OPC/XML reader & writer (`worksheet30`/`50`, `math30`/`50`, `units10`, `result10`, `integration10`, `presentation10`, nested `FlowDocument*.XamlPackage`, embedded `<ws:picture>`, `<ws:excel>` `.xlsx` components, `<ws:table>`, `<ml:vectorize>`, multi-level `<Area>`, `<ws:solveblock>`, `<ml:program>`), XSD-validated and stress-tested across **55+ complex `.mcdx` archives** (Prime 4–10) with **187/357** numerical `result.xml` matches across 15 real PTC fixtures. |
| **Engineering Report Export** | Vector **2D-math PDF** (ReportLab 2D recursive formula layout, multi-page auto-splitting tables with repeated headers, vector 2D/Contour/3D plots, GOST 2.104 frame) and clean **Word DOCX** built on `lxml` with **native OMML (`<m:oMath>`) equations**, verified `word365Compatibility: pass` across 10 real reports, and crisp monochrome black-border tables. |
| **Industrial Canvas UX & Desktop** | **Marquee multi-select & cross-sheet copy/paste** (`Ctrl+C/X/V`), **Smart A4 Auto-Pagination**, `React.memo` + `AbortController` smooth performance on **200+ formula sheets**, **Mathcad Prime 1-to-1 hotkeys** (`Ctrl+Shift+T/M/P/A`, `Ctrl+2`, `F9`), crash-recovery **autosave**, and standalone zero-Python **Windows Tauri v2 + PyInstaller** bundle with `.mcdx` double-click file association. |
| **Batch Variant Generator** | `batch_variants` (CLI, Python API, REST API, Web modal, MCP): feed an `.omath.json` or `.mcdx` template + JSON with N variants (e.g., 25 variants) -> recalculate and export `.omath.json`, `.mcdx`, `.pdf`, `.docx`, `summary.csv`, and `summary.json` in seconds. |
| **Built-in MCP Server** | Standard **Model Context Protocol** (`openmath-mcp`, protocol `2025-03-26`) over `stdio` and `Streamable HTTP` (`POST /mcp`) exposing 6 stable tools over the unified Service API. |

---

## Architecture

OpenMath separates the calculation engine from delivery layers through a single JSON-contract **Service API**, keeping CLI, REST API, Web/Desktop UI, and MCP completely consistent:

```mermaid
flowchart TD
    Core["Core Engine (Python)<br/>SymPy · Pint · NumPy · SciPy · MCDX OPC/XML · PDF/DOCX OMML"]
    Service["Unified Service API<br/>openmath/service.py (stable JSON contracts)"]
    CLI["CLI (openmath)"]
    API["FastAPI REST API (openmath serve)"]
    MCP["MCP Server (openmath-mcp)<br/>stdio & Streamable HTTP (/mcp)"]
    Web["2D WYSIWYG Web Canvas<br/>React · TypeScript · MathLive · KaTeX"]
    Desktop["Desktop App Shell (desktop/)<br/>Tauri v2 (Windows / macOS / Linux)"]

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
npm install
npm run build
cd ..
```

### 3. Launch OpenMath Studio

```bash
openmath serve --host 127.0.0.1 --port 8000
```

Open [http://127.0.0.1:8000](http://127.0.0.1:8000) in your browser. The app ships with three ready-to-run engineering templates selectable from the top bar.

---

## Included Engineering Examples

1. **Strength of Materials (Sopromat)** — [`examples/beam_bending_sopromat.omath.json`](examples/beam_bending_sopromat.omath.json)
   - Simply supported steel beam (`q := 14 kN/m`, `L := 4.5 m`, `E := 206 GPa`, `W_x := 232 cm^3`, `I_x := 2550 cm^4`): computes `M_max` (`kN·m`), bending stress `sigma` (`MPa`), safety factor `k_zap`, deflection `f_max` (`mm`), plots `M(x)` vector diagram, and solves for minimum rectangular section height `h_req` (`mm`) via a unit-aware **Solve Block**.
2. **Machine Design (Gearbox Shaft)** — [`examples/shaft_machine_design.omath.json`](examples/shaft_machine_design.omath.json)
   - Uses Russian GOST units (`P := 18 кВт`, `n := 750 об/мин`, `tau_adm := 25 МПа`), computes angular velocity `omega` (`rad/s`), torque `T` (`N·m`), required diameter `d_calc` (`mm`), selects a standard Ra40 diameter `d_std` inside a **Mathcad Program Block**, and verifies actual shear stress `tau_fact` (`MPa`).
3. **Construction Costing (ENiR Earthwork)** — [`examples/enir_construction_earthwork.omath.json`](examples/enir_construction_earthwork.omath.json)
   - Calculates excavation pit volume (`m³`), soil reference table, excavator machine-hours (`machine_hour`), number of shifts, and estimated work cost (`kRUB`).
4. **GOST Rolled Steel Beam & 3D Plate Deflection (`v1.2`)** — [`examples/gost_beam_and_3d_plate.omath.json`](examples/gost_beam_and_3d_plate.omath.json)
   - Auto-selects a **GOST 8239-89** I-beam profile (`gost_pick_ibeam`) for **C245** steel (`gost_steel`), uses a unit-typed load table, collapsible **Area** block, dual-Y 2D plot (`σ(x)` + `w(x)` with horizontal `R_y` limit marker), and 3D Surface + Contour plots of plate deflection `w(x, y)`.

---

## CLI Usage

```bash
# Evaluate a worksheet (.omath.json or .mcdx)
openmath eval examples/beam_bending_sopromat.omath.json

# Inspect and XSD-validate a Mathcad Prime .mcdx archive
openmath inspect-mcdx tests/fixtures/io.mcdx --validate

# Export to .mcdx, vector PDF, or native OMML DOCX
openmath export examples/beam_bending_sopromat.omath.json -o "Beam Report.pdf"
openmath export examples/beam_bending_sopromat.omath.json -o "Beam Report.docx"
openmath export examples/beam_bending_sopromat.omath.json -o "Beam Sheet.mcdx"

# Batch-generate 25 variants (.omath.json, .mcdx, .pdf, .docx + summary.csv/json)
openmath batch \
  --template examples/beam_bending_sopromat.omath.json \
  --variants examples/beam_25_variants.json \
  --outputs "M_max,sigma,k_zap,f_max" \
  --formats "omath,mcdx,pdf,docx" \
  --out-dir out_group
```

---

## Python API

```python
from openmath import batch_variants, evaluate_worksheet, export_docx, export_pdf, read_mcdx, write_mcdx

# 1. Open and recalculate a PTC Mathcad Prime .mcdx file without PTC Mathcad installed
ws = read_mcdx("tests/fixtures/io.mcdx")
evaluated = evaluate_worksheet(ws)

# 2. Export to clean vector PDF, native OMML DOCX, or updated .mcdx
export_pdf(evaluated, "Report.pdf")
export_docx(evaluated, "Report.docx")
write_mcdx(evaluated, "Updated.mcdx")

# 3. Batch-generate variants from any .mcdx or .omath.json template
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

### Available MCP Tools

| Tool | Description |
| --- | --- |
| `math_open_mcdx` | Open an `.mcdx` or `.omath.json` file, evaluate all regions, and return structured outputs & aliases. |
| `math_create_sheet` | Create a new worksheet from region specs, evaluate it, and optionally save as `.omath.json` or `.mcdx`. |
| `math_evaluate` | Recalculate a sheet with optional input overrides and dimensional verification. |
| `math_solve` | Execute a unit-aware Solve Block (`find`, `minimize`, `maximize`). |
| `math_export` | Export a worksheet to `.mcdx` (with XSD check), GOST `.pdf`, or native OMML `.docx`. |
| `math_batch_variants` | Generate 1..100+ variants in `.omath.json` / `.mcdx` / `.pdf` / `.docx` + `summary.csv`. |

### Connecting via `stdio`

Add to any MCP-compatible client configuration:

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

### Connecting via Streamable HTTP

Start standalone on port `8766` (or use `/mcp` directly on `openmath serve`):

```bash
openmath-mcp --transport http --host 127.0.0.1 --port 8766
```

Endpoint: `POST http://127.0.0.1:8766/mcp` (standard JSON-RPC 2.0 MCP Streamable HTTP).

---

## Desktop Packaging (Tauri v2 + Standalone Sidecar)

The `desktop/` directory provides a native Tauri v2 desktop shell that automatically launches a bundled standalone `openmath-backend` sidecar (`PyInstaller`, **zero Python installation required** on end-user machines) or falls back to a local `.venv` in development mode.

Build locally (Windows):

```powershell
# 1. Standalone Python sidecar
pyinstaller --noconfirm --onedir --name openmath-backend --paths . --collect-submodules openmath `
  --add-data "examples;examples" --add-data "openmath/mcdx/xsd;openmath/mcdx/xsd" `
  --collect-all pint --collect-all latex2mathml desktop/backend_entry.py

# 2. Web bundle + Tauri v2 release binary
cd web && npm run build
cd ../desktop/src-tauri && cargo build --release
```

A ready-to-run portable Windows build workflow (`OpenMath-Windows-x64.zip`) is configured in [`.github/workflows/release-desktop.yml`](.github/workflows/release-desktop.yml).

---

## Testing (Unit, `.mcdx` Parity & Playwright E2E)

```bash
# Python engine, units, .mcdx round-trip, result.xml numerical parity, PDF/DOCX, MCP
pytest -v

# Frontend production build
cd web && npm run build

# End-to-end browser verification in real Chromium (click-to-type, inline units, plots, batch)
npx playwright test
```

---

## License & Attributions

Released under the [Apache License 2.0](LICENSE) (see also [NOTICE](NOTICE)). OpenMath contains zero proprietary PTC code or libraries. See [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md) for open-source library attributions.
