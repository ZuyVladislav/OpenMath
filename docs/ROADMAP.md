# OpenMath Roadmap

This document tracks delivered milestones and forward engineering priorities for **OpenMath** (Apache-2.0, 0% GPL/AGPL runtime dependencies).

## Delivered Milestones

| Version | Highlights | Key Verified Metrics |
| --- | --- | --- |
| **v1.0 – v1.4** | Core 2D WYSIWYG canvas (MathLive/KaTeX), Pint units, SymPy algebra & Laplace, Solve Blocks, Mathcad/Python program blocks, 2D/3D structural/modal/buckling/thermal FEM, 42 engineering standards domains (200+ functions), OPC/XML `.mcdx` reader/writer, GOST 2.104 PDF & OMML DOCX, CAD bridges, MCP server (`openmath-mcp`). | `38/38` Verification Book, `38` official examples, `499+` pytest |
| **v2.0.0** | 50/50 Analytical Verification Book, Excel Checks sheet with live formulas, `docs/COOKBOOK.md`, Kirsch circular-hole FEM (`40th` official example), `BearingWizardModal`, `QuickStartModal`, Docker/pyproject hardening, 25-case official suite. | `93.08%` `open_train`, `50/50` Verification Book |
| **v2.1** | Vectorized `linterp`/`cspline`/`interp`, exact Mathcad `Grubbs`/`ThreeSigma`, square-matrix `abs(M) = det(M)`, GL16/32 `_om_prog_integrate` (>2x faster), bidirectional KOMPAS-3D external variables table (`.csv`/`.xlsx`, CLI, REST, Web UI), zero-GPL Pillow SVG rasterizer embedding `mesh2d`/`truss3d` in DOCX & PDF. | `93.42%` official / `95.86%` clean `open_train` |
| **v2.2** | `MCDX-351` Parity Pack 7: complex `cmath`, `g`-override on accelerations, USCS `in·plf -> lbf`, scaled dimensionless overrides (`((1)*0.01)`), `deg` override on inverse hyperbolic floats, symbolic 4-arg `diff`, solve-block strict `<`/`>` + scoped `guesses` + scalar `alias`, program destructuring row & conditional local defaults. | **`93.86%` official / `96.30%` clean `open_train`**, `117` exact 100%, `0` regressions, `57 s` |
| **v2.3** | 8-sheet cross-domain holdout `.mcdx` suite (sopromat, hydraulics, heat transfer, complex AC RLC, ODE oscillator, stiffness eigenvalues, SI/USCS, programs/root), native `<ml:imag>` serialization fix, double `g`-override guard, `BLIND_105` re-measurement. | **`8/8 (100%, 28/28 checks)`**, **`BLIND_105` `105/105` readable, `82.32%`** |
| **v2.4** | KOMPAS-3D expressions preservation + safe AST arithmetic import + Cyrillic/Russian units + `Win32KompasAdapter(api_version="7")` contract test; 1-to-1 A4 GOST PDF print margin guides in Web UI; interactive `slider` / `toggle (0/1)` / `select` parameter controls with live recalc. | All 4 CI jobs green (incl. 46 Playwright E2E) |
| **v2.5.0** | Unified version sync (`2.5.0`), full regression audit (`pytest` + Playwright E2E + multi-page GOST PDF/DOCX), `docs/ROADMAP.md`, and fresh standalone `OpenMath-Windows-x64.zip` portable bundle with live smoke-test. | Released |

## Planned After v2.5

- **Pure-Python Thermodynamic Property Library (Apache-2.0 / MIT)**: reduce external `CoolProp` (`PropsSI`/`HAPropsSI`) and `REFPROP` gaps on held-out thermodynamic sheets without non-permissive dependencies.
- **Multi-equation `Odesolve` Systems**: expand coupled ODE solve-block parsing and Pint unit normalization for multi-tank/chemical kinetics worksheets.
- **Live KOMPAS-3D Windows Validation**: run end-to-end tests against a live KOMPAS-3D v22/v23 workstation with `pywin32` installed alongside the existing API 7 contract suite.
- **Interactive Page Break Pagination**: add automatic flow-pagination preview option in Web UI matching ReportLab multi-page splits for long tables and plots.
