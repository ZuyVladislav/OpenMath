# Third-Party Open Source Notices

OpenMath builds on and interoperates with the following open-source libraries and
community engineering specifications. All dependencies use permissive open-source
licenses (MIT, BSD-3-Clause, Apache-2.0) compatible with Apache License 2.0.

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

## Community Specifications & Inspiration

- **EngineeringPaper.xyz** (`mgreminger/EngineeringPaper.xyz`, MIT) — architectural inspiration for browser-based engineering calculation notebooks with MathLive and symbolic unit-aware math.
- **Calcpad / CalcpadCE** (MIT) — inspiration for engineering documentation output and step-by-step calculation formatting.
- **mcad2py** (`ChristianCruger/mcad2py`, MIT) and **mcdx-toolbox** (`scodge-24/mcdx-toolbox`, MIT) — community-documented `.mcdx` OPC/XML schema conventions (`worksheet50`, `math50`, `units10`, `result10`, `presentation10`, `calculation10`, `integration10`) that inform OpenMath's clean-room `.mcdx` reader and writer.
