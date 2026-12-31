# Third-Party Open Source Notices

OpenMath is licensed under **Apache License 2.0**. All OpenMath source code and
direct/transitive Python and npm package dependencies use permissive open-source
licenses (MIT, BSD-3-Clause, Apache-2.0, ISC, PSF) compatible with Apache-2.0.

## Core Libraries

- **SymPy** (BSD-3-Clause) — symbolic mathematics engine.
- **Pint** (BSD-3-Clause) — physical units, dimensional analysis, and unit conversions.
- **NumPy** (BSD-3-Clause) — numerical arrays and linear algebra.
- **SciPy** (BSD-3-Clause) — numerical integration, root finding, optimization, and interpolation.
- **lxml** (BSD-3-Clause) — XML/OOXML processing for `.mcdx` and `.docx`.
- **ReportLab** (BSD-3-Clause) — vector PDF generation.
- **latex2mathml** (MIT) — LaTeX to Presentation MathML translation.
- **FastAPI** (MIT), **Uvicorn** (BSD-3-Clause), **websockets** (BSD-3-Clause), and **python-multipart** (Apache-2.0) — REST API, live WebSocket/SSE sessions, multipart file import, and web server.
- **Pydantic** (MIT) — structured worksheet schema validation.
- **cryptography** (Apache-2.0 OR BSD-3-Clause) — authenticated AES-256-GCM + PBKDF2-HMAC-SHA256 encryption for `Protect Area`.
- **Pillow** (MIT-CMU) — raster PNG fallback rendering alongside native vector SVG charts in `.docx` exports.
- **MathLive** (`arnog/mathlive`, MIT) — 2D WYSIWYG mathematical formula editor (`<math-field>`).
- **KaTeX** (MIT) — fast mathematical typesetting in the browser.
- **React** (MIT) & **Vite** (MIT) — web UI runtime and build tooling.

## Binary Wheel & Packaging Runtime Exceptions

- **NumPy / SciPy Binary Wheels (OpenBLAS & GCC Runtime Libraries):** Official prebuilt PyPI wheels for NumPy and SciPy bundle OpenBLAS (BSD-3-Clause) together with GCC runtime support libraries: `libgfortran` and `libgcc` licensed under **GPL-3.0-or-later WITH GCC-exception-3.1** (**GCC Runtime Library Exception 3.1**), and `libquadmath` licensed under **LGPL-2.1-or-later** (GNU Library/Lesser General Public License, as declared in GCC `libquadmath/quadmath.h`). Under GCC Runtime Library Exception 3.1 and LGPL dynamic linking rules, target code linked against these runtime libraries may be distributed under Apache-2.0 without triggering GPL copyleft obligations on OpenMath. Binary release packages should verify bundled runtime notices against the exact installed wheel manifest.
- **PyInstaller (Optional Packaging Tool Only):** Used exclusively at build time to assemble standalone desktop/portable bundles; not a Python runtime dependency of OpenMath. Distributed under GPL-2.0-or-later with the PyInstaller Bootloader Exception, which permits distributing bundled Apache-2.0 applications.

## Community Specifications & Inspiration

- **EngineeringPaper.xyz** (`mgreminger/EngineeringPaper.xyz`, MIT) — architectural inspiration for browser-based engineering calculation notebooks with MathLive and symbolic unit-aware math.
- **Calcpad / CalcpadCE** (MIT) — inspiration for engineering documentation output and step-by-step calculation formatting.
- **mcad2py** (`ChristianCruger/mcad2py`, MIT) and **mcdx-toolbox** (`scodge-24/mcdx-toolbox`, MIT) — community-documented `.mcdx` OPC/XML schema conventions (`worksheet50`, `math50`, `units10`, `result10`, `presentation10`, `calculation10`, `integration10`) that inform OpenMath's clean-room `.mcdx` reader and writer.
