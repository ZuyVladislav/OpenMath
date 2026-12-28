# Changelog

All notable changes to **OpenMath** are documented in this file.

The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).
While OpenMath is in active pre-1.0 engineering development and field validation, releases follow the `0.x.y` series.

## [0.7.0] - 2026-12-28

### Added
- **Pure Apache-2.0 IAPWS-IF97 & PropsSI (`openmath/engine/iapws_if97.py`):** Regions 1, 2, 4, and B23 (verified to `< 1e-7` against official IAPWS-IF97 Tables 5, 15, and 35), IAPWS-2008 viscosity, IAPWS-2011 thermal conductivity, IAPWS-1976 surface tension, `if97_*` Mathcad wrappers, and `PropsSI`/`Props1SI` for `Water`/`Steam`/dry `Air`.
- **250-Case Analytical Verification Book (`openmath verify-benchmarks`):** `250/250 PASS` (max relative error `0.03%`), spanning beams/plates/shells, bridges, SP 14 seismic, hydraulics, 2D elastoplastic FEM (J2 bilinear hardening), stiff ODE (`Radau`/`BDF`), thermodynamics, and electric drives.
- **Native 2-Level Fluent Ribbon & GOST 2.104 Form 2/2a Layout:** `30 px` tab row + `68 px` grouped ribbon with monochrome SVG icons, borderless inactive math regions, context menus, dependency chain highlighting, multi-sheet `Include Worksheet`, 16 industrial calculation templates, and zero stamp collisions on A4 canvas, PDF, and native OMML DOCX (`shd=0`, Word 365 compatible).
- **Incremental Dependency-Graph Evaluator:** `< 10 ms` incremental recomputation on 520-formula / 22-page worksheets (`28x–40x` speedup over full evaluation).
- **Open Core Plugin SDK & Local Bridge API:** vendor-neutral REST/JSON contract, Python/TS SDK, and `18` MCP tools.
- **Mathcad Prime `.mcdx` Parity Improvements:** `<ml:globalDefine>`, full `if`/`for`/`while`/`try` program blocks with units, `ExcelComponent` evaluation and Office clipboard, orthogonal polynomials (`Leg`, `Her`, `Lag`, `Tcheb`, `Ucheb`, `Jac`), `polyfitc`, `Floor`/`Ceil` with units, `LU`/`QR`/`Cholesky`, `str2vec`/`vec2str`, and broad blind-corpus validation (`BLIND_105`: `94.59%`, `BLIND_WEB_179`: `95.76%`, `BLIND_WEB_DIVERSE_202`: `94.51%` self-contained).

## [0.6.0] - 2026-12-27

### Added
- 2D/3D structural, modal, buckling, dynamic (Newmark-beta) & thermal FEM (`mesh2d`/`truss3d` SVG), Kirsch stress-concentration mesh, 1D PDE solver (`Pdesolve`), control/LQR/Kalman/DSP, DoE/RSM/Sobol/Kriging, and 42 engineering standards domains (GOST, SP, PUE, IEC, Eurocode 3).
- Industrial 2D/3D plotting with logarithmic scales, curve extrema auto-markers, contour/surface plots, and vector SVG export into GOST PDF/DOCX.
- Importers/exporters for `.mcdx`, `.sm` (SMath), `.m` (MATLAB/Octave), `.xlsx`, `.csv`, bidirectional `.ipynb`, LaTeX, Markdown, standalone HTML, GOST BOM, and OpenSCAD/DXF R12/STL.
- Interactive studio wizards (Fits ISO 286, Mohr Circle, Cross-Sections, Beam Diagrams, Bearing ISO 281, Matrix Editor, Sheet Tests, Optimization, and Diff PDF).

## [0.5.0] - 2026-12-25

### Added
- Initial standalone Windows x64 portable desktop bundle (Tauri v2 + PyInstaller backend, zero Python setup) with `.mcdx` file association and crash-recovery autosave.
- Core SymPy + Pint + NumPy/SciPy calculation engine with SI/GOST/USCS physical units, Solve Blocks (`Find`/`Minimize`/`Maximize`/`Odesolve`), 2D WYSIWYG React + MathLive canvas, and GOST PDF + Word 365-compatible OMML DOCX exporters.
