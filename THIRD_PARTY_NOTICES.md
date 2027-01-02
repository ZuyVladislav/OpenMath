# Third-Party Open Source Notices

OpenMath Studio is licensed under **Apache License 2.0**. All OpenMath source code
(Python, TypeScript/React, and Rust `#![forbid(unsafe_code)]`) and direct/transitive
source dependencies use permissive open-source licenses (`Apache-2.0`, `MIT`,
`BSD-3-Clause`, `ISC`, `PSF-2.0`) compatible with Apache-2.0.

Machine-readable CycloneDX 1.5 inventory can be generated anytime via `openmath sbom`.

## Core Python Libraries

- **SymPy** (`BSD-3-Clause`) — symbolic mathematics engine.
- **Pint** (`BSD-3-Clause`) — physical units, dimensional analysis, and unit conversions.
- **NumPy** (`BSD-3-Clause`) — numerical arrays and linear algebra.
- **SciPy** (`BSD-3-Clause`) — numerical integration, root finding, optimization, and interpolation.
- **lxml** (`BSD-3-Clause`) — XML/OOXML processing for `.mcdx` and `.docx`.
- **ReportLab** (`BSD-3-Clause`) — vector PDF generation.
- **latex2mathml** (`MIT`) — LaTeX to Presentation MathML translation.
- **FastAPI** (`MIT`), **Uvicorn** (`BSD-3-Clause`), **websockets** (`BSD-3-Clause`), and **python-multipart** (`Apache-2.0`) — REST API, live WebSocket/SSE sessions, multipart file import, and web server.
- **Pydantic** (`MIT`) — structured worksheet schema validation.
- **cryptography** (`Apache-2.0 OR BSD-3-Clause`) — authenticated AES-256-GCM + PBKDF2-HMAC-SHA256 encryption for `Protect Area`.
- **Pillow** (`MIT-CMU`) — raster PNG fallback rendering alongside native vector SVG charts in `.docx` exports.

## Native Rust Excel Engine (`crates/openmath-excel`)

- **openmath-excel** (`Apache-2.0`, `#![forbid(unsafe_code)]`) — native multi-sheet Excel formula engine and PyO3 (`abi3-py310`) extension for `ExcelComponent`.
- **ironcalc_base** (`0.9.1`, `MIT OR Apache-2.0`) — core spreadsheet formula lexer, parser, and evaluator.
- **petgraph** (`0.8.3`, `MIT OR Apache-2.0`) — directed dependency graph and strongly connected component cycle detection.
- **ssfmt** (`0.1.2`, `MIT OR Apache-2.0`) — Excel number format parsing and locale-aware rendering.
- **PyO3** (`0.30.1`, `MIT OR Apache-2.0`) — safe Python/Rust FFI bindings.
- **serde** / **serde_json** / **anyhow** (`MIT OR Apache-2.0`) — serialization and error handling.

## Native Rust 2D/3D Sparse FEM Engine (`crates/openmath-fem`)

- **openmath-fem** (`Apache-2.0`, `#![forbid(unsafe_code)]`) — native 2D (`TRI3`, `QUAD4`) and 3D (`TET4`) sparse finite element static and modal solver with PyO3 (`abi3-py310`) bindings.
- **rayon** (`1.12`, `MIT OR Apache-2.0`) — safe data-parallel element assembly and sparse matrix operations.
- **PyO3** (`0.30.1`, `MIT OR Apache-2.0`) — safe Python/Rust FFI bindings.
- **serde** / **serde_json** (`MIT OR Apache-2.0`) — structured JSON diagnostics and serialization.

## Web Frontend Libraries

- **MathLive** (`arnog/mathlive`, `MIT`) — 2D WYSIWYG mathematical formula editor (`<math-field>`).
- **KaTeX** (`MIT`) — fast mathematical typesetting in the browser.
- **React** (`MIT`) & **Vite** (`MIT`) — web UI runtime and build tooling.
- **lucide-react** (`ISC`) — clean monochrome engineering icons.

## Binary Wheel & Packaging Runtime Exceptions

- **NumPy / SciPy Binary Wheels (OpenBLAS & GCC Runtime Libraries):** Official prebuilt PyPI wheels for NumPy and SciPy bundle:
  - **OpenBLAS** (`BSD-3-Clause`) — BLAS/LAPACK numerical linear algebra kernels.
  - **libgfortran** and **libgcc** (`GPL-3.0-or-later WITH GCC-exception-3.1`) — GCC runtime support libraries distributed under GCC Runtime Library Exception 3.1.
  - **libquadmath** (`LGPL-2.1-or-later`) — GNU Library/Lesser General Public License quad-precision math runtime library.
  Under GCC Runtime Library Exception 3.1 and LGPL dynamic linking rules, target code linked against these runtime libraries may be distributed under Apache-2.0 without triggering GPL copyleft obligations on OpenMath Studio. Binary release packages should verify bundled runtime notices against the exact installed wheel manifest (`openmath sbom --format summary`).
- **PyInstaller (Optional Packaging Tool Only):** Used exclusively at build time to assemble standalone desktop/portable bundles; not a Python runtime dependency of OpenMath. Distributed under `GPL-2.0-or-later` with the PyInstaller Bootloader Exception, which permits distributing bundled Apache-2.0 applications.

## Community Specifications & Inspiration

- **EngineeringPaper.xyz** (`mgreminger/EngineeringPaper.xyz`, `MIT`) — architectural inspiration for browser-based engineering calculation notebooks with MathLive and symbolic unit-aware math.
- **Calcpad / CalcpadCE** (`MIT`) — inspiration for engineering documentation output and step-by-step calculation formatting.
- **mcad2py** (`ChristianCruger/mcad2py`, `MIT`) and **mcdx-toolbox** (`scodge-24/mcdx-toolbox`, `MIT`) — community-documented `.mcdx` OPC/XML schema conventions (`worksheet50`, `math50`, `units10`, `result10`, `presentation10`, `calculation10`, `integration10`) that inform OpenMath's clean-room `.mcdx` reader and writer.
