# Changelog

All notable changes to **OpenMath** are documented in this file.

The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [5.5.0] - 2026-12-28

### Added
- Pure Apache-2.0 **IAPWS-IF97** thermodynamic module (`openmath/engine/iapws_if97.py`, zero GPL/LGPL dependencies): Regions 1, 2, 4, and B23 (verified to `< 1e-7` against official IAPWS-IF97 Tables 5, 15, and 35), IAPWS-2008 viscosity, IAPWS-2011 thermal conductivity, and IAPWS-1976 surface tension.
- Mathcad `if97_*` function wrappers with explicit worksheet-level `Pa`/`MPa` unit-system detection, plus CoolProp-compatible `PropsSI` / `Props1SI` for `Water`/`Steam` and dry `Air`.
- Expanded Engineering **Verification Book** from 200 to **250** benchmarks (`VB-201..VB-250`: IAPWS-IF97, bridges/plates/shells, SP 14 seismic, hydraulic networks, nonlinear statics, fracture mechanics, special functions, and electric drives; `250/250 PASS`, max error `0.03%`).
- Pressure/viscosity aliases and units `in_Hg` / `inHg`, `stokes`, `St`, `mSt`, `cSt`, `poise`, and `cP`.

### Fixed
- Extract dimensionless Pint magnitude (`val.to("dimensionless").magnitude`) in `iapws_if97._scalar` and use `Pa`/`MPa` voting so both `if97_Units_SI` and `if97_Units_IAPWS` match PTC Mathcad `if97.dll` to 6–9 significant digits.
- Protect physical unit symbols (`kg`, `h`, `s`, `m`, etc.) from being shadowed by same-named user functions inside arithmetic `BinOp` expressions while preserving function calls (`kg(P)`).
- Support indexed program block targets (`target="arr[i]"`) when the index variable is a range, 1D array, or scalar.
- Clean ellipsis truncation (`…`) for long node labels in `DependencyGraphModal`.

## [5.4.0] - 2026-12-28

### Added
- Orthogonal polynomial built-ins `Leg`, `Her`, `Lag`, `Tcheb`, `Ucheb`, `Jac` and the Gamma function `Γ` in both numeric and symbolic (`SymPy`) evaluation environments.
- Imperial/US mass unit alias `ton -> short_ton` (verified against Mathcad Prime cached values, keeping `tonne -> metric_ton` and `т -> metric_ton`).

### Fixed
- Generalize program function name parsing to Unicode identifiers (`[^\W\d_]\w*`) in `evaluator.py` and `program.py` (fixing functions such as `nskär(w)`), handle scalar accumulators in `_om_prog_setcol`, and keep `*` elementwise inside `vectorize(...)`.
- Support matrix and 1D array-of-square-matrices inversion (`((t)**(-1))[i]`) in Mathcad program blocks via `_om_prog_pow` without wrapping hot positive literal exponents (`x**2`, `x**3`).
- Protect built-in math functions (`tan`, `sin`, `cos`, etc.) from being shadowed by non-callable scalar variables with the same name.
- Route `object`-dtype nested arrays through the heterogeneous branch in `_stack_or_augment` instead of raising `ValueError: setting an array element with a sequence`.
- Add fast paths in `_om_prog_cmp` for plain scalars, same-unit Pint quantities, and cached dimensionless compound units (`_dimless_scale`), dramatically speeding up tight engineering program loops.
- Skip cached `<FlowDocument>` text inside `<fieldText>` elements containing `<pageNumber .../>` when reading `.mcdx` headers/footers so static values like `"Page 66 of 66"` do not overlap page titles.
- Detect top-level `<ml:if>`/`<ml:for>`/`<ml:while>` (including `<ml:eval>`-wrapped loops) containing `<ml:program>` or `<ml:localDefine>` inside `<ml:define>` as `kind="program"` (excluding indexed targets), and preserve implicit tail return values from trailing `for`/`while` loops (including nested branches).

## [5.3.0] - 2026-12-28

### Added
- First-pass evaluation of Mathcad global definitions (`<ml:globalDefine>` / `≡`) via `operator = "global_define"` (with `docs/OPENAPI.json` synchronized).
- Mathcad Prime built-ins `str2vec` and `vec2str`.
- Imperial/SI aliases `lbm -> lb` and `gm -> g` in `openmath/units.py`.

### Fixed
- Spec-accurate Mathcad Prime `polyfitc(vx, vy, deg)` returning a `(deg+2, 3)` headered table with coefficient `a_k` at `[k+1, 1]` and physical units `y_unit / x_unit^k` (converting offset temperatures to Kelvin).
- Support applying offset temperature units (`degF`, `degC`) to `np.ndarray` vectors/matrices (`matrix(...) * degF`).
- Support mixed `object`-arrays containing strings and `pint.Quantity` values in `match()`.
- Support Mathcad legacy/smart vector indexing `V(i)` on non-callable `np.ndarray` / `Quantity[ndarray]`.
- Generalize 1D range assignment LHS/token regexes to Unicode identifiers (`[^\W\d_]\w*`) and unwrap 1-element array indices/values before casting.
- Handle 0-D scalar accumulators in `_om_prog_setrow`.
- Preserve physical units in `Floor(x, y)` and `Ceil(x, y)`.
- Support implicit chained `substitute` pairs after `->` and guard `sp.solve` against `BooleanTrue`/`BooleanFalse` results.
- Preserve full-row section headers (e.g. `Решение:`) below all preceding columns during two-column A4 reflow.

## [5.2.0] - 2026-12-28

### Fixed
- Prevent inline evaluation results in imported `.mcdx` worksheets from wrapping underneath expressions and overlapping subsequent blocks on A4 pages (`.om-region-mcdx-inline` layout scope, multi-pass vertical reflow, Playwright E2E regression test `w53_mcdx_inline_no_overlap.spec.ts`).
- Rename F-distribution CDF built-in from `pF` to `pf` so it no longer shadows the `pF` (picofarad) SI unit.
- Unwrap 1x1 `np.ndarray` values (including inside `pint.Quantity`) before comparisons inside Mathcad program blocks (`_om_prog_cmp`).
- Support summing identical offset temperature units (`degF + degF`, `degC + degC`) via Kelvin so expressions such as `(T1 + T2) / 2` evaluate cleanly.
- Extract `<math>` regions embedded inside `<text>/<regions>` FlowDocument blocks in `openmath/mcdx/reader.py`.
- Evaluate `Derivative` via `.doit()` prior to symbolic `solve`, handle 2D matrix indexing and symbolic call indexing (`M(a)[k]`), wrap 1x1 `transpose` / matrix products for scalar arithmetic, vectorize symbolic callables only for free 1D/column parameters, and clean negligible imaginary noise (`<1e-10`) in complex arrays.

### Added
- Built-in Mathcad Prime functions: `SIUnitsOf`, `LeastSquaresFit`, `vec`, `sign`, `stderr`, `polyfitc`, `Floor`, `Ceil`, 3-argument `Cholesky(M, pivot, upper)`, tuple-returning `LU(M)`, and pivoted 1-argument `QR(M)` returning `[P, Q, R]` (preserving legacy `lu(M)` and 2-argument `QR(M, mode)`).
- Per-worksheet cumulative numerical `integrate` time budget (10s) to bound pathological sheets.
- Median-of-5 stabilization for the 520-formula incremental performance test (local median ~5.1 ms).

## [5.0.0] - 2026-12-28

### Fixed
- **Diverse Blind Web Parity & Core Engine Hardening (#187–#190)**:
  - Column-vector shape preservation on `(n,) ± (n, 1)`, range-indexed destructuring, `range_vars.discard`, and legacy infinity glyph `¥ -> _inf` (#187).
  - Boolean/array arithmetic with Pint quantities (`(x >= a) * q * a`), solve-block matrix destructuring (`matrix([[u1], [u2]]) := Find(u, v)`), symbolic `coeffs`/`assume` (incl. `RealRange`) with top-level comma splitting, user-defined function inlining, SymPy transcendental `sp.solve` guard, and `min`/`sec` symbol protection (#188).
  - Full `<ml:symEval>` command chains (`-> collect, t -> coeffs, t`), symbolic `matrix`/vector-norm `det`/`identity`/`factorial`, list-returning symbolic callables, backtick identifier sanitization, and Mathcad built-ins `concat`, `kronecker`, and `Rkadapt` (#189).
  - Column-preserving `csort` for 1D inputs, Mathcad real odd-root convention (`(-x)^(1/3)`), one-sided finite-difference fallback near domain boundaries in `diff` with complex-residual cleanup in `integrate`, and empty `<ml:symEval>` fast numeric path (#190).
- **UI & LaTeX Export Polish (#191)**:
  - Clean LaTeX rendering for `__om_unit__("...")`, spaced `BoolOp`/`Compare`, and `if_cond -> \mathrm{if}`.
  - Default `show_substitution=False` on imported `.mcdx` math regions to prevent dense-layout overlaps while preserving clean GOST 2.104 Form 2/2a PDF and `shd=0` OMML DOCX output.

### Verified
- **`BLIND_WEB_DIVERSE_160`** (160 unique `.mcdx`, 42 independent repos, max 15/repo, 0 SHA-256 overlap): `160/160` readable, `0` timeouts, all cached `62.82% -> 81.30%` (`+591`), self-contained excl. PRNG `66.37% -> 86.08%` (`2584/3002`, errored `937 -> 351`).
- **`BLIND_105`**: `104/105 (1 timeout) -> 105/105 (0 timeouts)`, `50 -> 55` exact `100%`, all cached `79.15% -> 80.06%`, self-contained excl. PRNG `91.42% -> 92.48%` (`972/1051`).
- **`open_train`**: `246/246` readable, `0` timeouts, `119` exact `100%`, all cached `81.21% -> 81.28%`, self-contained excl. PRNG `93.86% -> 93.98%` (`3277/3487`).
- **`BLIND_WEB_179`**: `179/179` readable, `0` timeouts, `127` exact `100%`, self-contained excl. PRNG `95.76%` (`1716/1792`).
- **`Verification Book`**: `200/200 PASS` (`max err 0.03%`).

## [4.5.0] - 2026-12-28

### Added
- **Native 2-Level Fluent Ribbon & GOST 2.104 Form 2/2a Zero-Overlap Layout (#180)**: `30 px` tab/QAT row + `68 px` grouped ribbon (`24 px` monochrome SVG icons, `0 px` overflow across all 7 tabs at `1280×800` and `1440×900`); strict Form 2 (`55 mm`, sheet 1) and Form 2a (`15 mm`, sheets 2+) safe-bottom pagination with automatic plot/region carry-over and zero stamp collisions on canvas, PDF, and DOCX; localized Russian engineering units (`кН·м`, `МПа`, `мм`) without axis duplicates.
- **UX-2 Engineering Productivity (#182)**: region-aware right-click `ContextMenu` (number format/precision, quick output units, plot style & `Log X/Y`, SVG/PNG plot export, table row/column CRUD & TSV copy, alignment), `2 mm` smart alignment snap guides, whole-word variable search & replace (`\b`), and client-side transitive dependency chain highlighting (`←N →M` status chip).
- **200-Case Analytical Verification Book & Stabilized ODE/NLP Solvers (#183)**: expanded `openmath verify-benchmarks` from `150` to **`200/200 PASS`** (`max err 0.03%`, `570.0 ms`); added constraint residual scaling + `trust-constr`/`Nelder-Mead` fallback in `Minimize`/`Maximize` and `RK45/DOP853 -> Radau -> BDF` fallback in `ode_solve_ivp`.
- **Industrial Template Gallery & GOST PDF/OMML DOCX Verification (#184)**: curated 16-template registry (`openmath/template_gallery.py`) across beams, trusses, shafts, bearings, gears, bolted joints, vessels, heat exchangers, hydraulics, 3-phase electrical drives, RC, 2D/3D FEM, column baseplates, fatigue, and rotating disks (`17/17` tests verifying valid GOST PDF and clean OMML DOCX with `shading_count == 0`, `word365_compatible == True`).
- **Multi-Sheet `Include Worksheet` & 520-Formula Performance Benchmark (#185)**: `openmath/include_worksheet.py` supporting `metadata["includes"]` and inline `include("path")` directives with cycle detection (`CircularIncludeError`), depth limits, and root traversal guards; benchmarked `520` formulas across `22` A4 pages (`full=186.05 ms`, `incremental=6.56 ms`, `28.3x` speedup).

### Fixed
- **MCDX Corpus Parity Improvements (#181)**: legacy Mathcad 14 -> Prime `<solveblock>` + `<ml:symEval>` wrappers and multi-target alias vectors, embedded `<cachedWorksheet>` include parts, nested `object`/`Quantity` `min`/`max`, `lsolve` 1-element ndarray guards, ORIGIN-aware string builtins (`isstring`, `search`, `substr`, `strlen`, `num2str`, `str2num`), and bounded Simpson fallback for oscillatory `quad` integrals. Untouched `corpus_benchmark.py`: `open_train` `246/246` readable, `0` timeouts, `119` exact, all cached `79.46% -> 81.21%` (`+74`), self-contained excl. PRNG `93.74% -> 93.89%` (`+24`); `BLIND_105` all cached `74.89% -> 79.15%` (`+58`), self-contained excl. PRNG `91.33% -> 91.42%` (`959/1049`; remaining gap dominated by optional external `CoolProp`/`REFPROP` add-ins and stale author caches); `MCDX-351` all cached `4513/5592` (`+132`), `169` exact.

## [4.0.0] - 2026-12-27

### Added
- **PTC Mathcad Prime 10 Style Ribbon UI Redesign (Milestone 11, #174)**: borderless inactive math regions, focus-only MathLive virtual keyboard/menu icons via Shadow DOM injection, localized Russian display units (`кН·м`, `МПа`, `мм`, `ГПа`), compact wrapping Ribbon toolbar verified via `1440x900` Chrome screenshot and `46/46` Playwright E2E.
- **Industrial 2D/3D Plotting & Vector SVG Export (Milestone 13, #176)**: multi-curve overlays, logarithmic decade ticks, automatic extrema detection and annotation markers (`detect_curve_extrema`, `annotate_extrema`), contour/3D surface plotting, and vector SVG export (`export_plot_svg_file`) into GOST PDF/DOCX.
- **Deep Engineering Solvers (Milestone 14, #177)**: elastoplastic 2D plane-stress FEM (`fem_plane_stress_nl` — J2 von Mises bilinear isotropic hardening, Newton-Raphson with exact Simo & Taylor return mapping, `fem_plate_max_pstrain`), configurable `rtol`/`atol` on stiff `Radau`/`BDF` ODE solver (`ode_solve_ivp`), and nonlinear unit-aware solve-block tests.
- **Incremental Dependency-Graph Evaluator & 150-Case Verification Book (Milestone 15, #178)**: `openmath/engine/incremental.py` achieves `3.17 ms` incremental recomputation on a 240-formula sheet (vs `125.97 ms` full, ~40x speedup, well under `50 ms` target); `openmath/verification_extended_150.py` expands `Verification Book` from `100` to **`150/150 PASS`** (`max err 0.03%`, `326.4 ms`).
- **Release Packaging `v4.0.0` (Milestone 16)**: synchronized manifests, regenerated `OPENAPI.json`, `PERFORMANCE.md`, `FUNCTION_REFERENCE.md`, rebuilt `OpenMath-Windows-x64.zip` with live standalone smoke-test (`150/150 PASS`).

### Fixed
- **MCDX-351 Recovery & New `BLIND_105` Record (Milestone 12, #175)**: fixed contextual `g -> g_0` over-replacement (preserving user functions `g(x)`), restored cached `ExcelComponent` outputs with live-recalc probe, and handled indexed Excel array outputs via `_om_prog_setitem`. Results (untouched `corpus_benchmark.py`): `open_train` **`93.74%`** (`3250/3467`, `+106` matches, `0` timeouts), `BLIND_105` **`91.33%`** (`958/1049`, `50` exact 100%), `MCDX-351` **`93.18%`** (`4208/4516`, `167` exact).

## [3.0.0] - 2026-12-27

### Added
- **Native Engineering UI (Wave UI-1, #164)**: monochrome Win11 Fluent / Mathcad Prime ribbon chrome, zero decorative emojis/AI styling, verified across 1280px/1440px Playwright E2E.
- **Mathcad Prime Programs (Milestone 3, #166)**: full `if / else if / also if / else / otherwise`, `for v in a..b` / `a, step..b` / `∈`, `while / break / continue / return`, multiline & inline `try / on error`, column destructuring with Pint units, and `<ml:break/>`/`<ml:continue/>` MCDX reading.
- **Live `ExcelComponent` & Office Clipboard (Milestone 4, #167)**: pure-Python recursive-descent Excel formula evaluator, reactive embedded `.xlsx` recalculation, bidirectional Excel TSV / Word HTML `<table>` clipboard with unit preservation (`POST /api/table/parse-clipboard`, `POST /api/table/format-clipboard`).
- **Keyboard-First WYSIWYG UX (Milestone 5, #168)**: `:` → `:=` with smart `=` deduplication, `Ctrl+G` Greek letter shortcuts, `Ctrl+M` 2x2 matrix insertion, and `Ctrl+Space` `< 16 ms` autocomplete for functions, units, and sheet variables.
- **Open Core Plugin SDK & Local Bridge API v1.0.0 (Milestone 7, #170)**: vendor-neutral `openmath/bridge_sdk.py`, `web/src/bridgeClient.ts`, `GET /api/bridge/info`, `POST /api/bridge/sync`, `GET /api/plugins`, and `docs/OPENMATH_BRIDGE_SDK.md` (zero proprietary Windows COM dependencies).
- **100-Case Analytical Verification Book (Milestone 8, #171)**: expanded `openmath verify-benchmarks` from `50` → **`100/100 PASS`** (`max err 0.03%`, `338 ms`).
- **GOST 2.104-2006 / ESKD DOCX Export (Milestone 9, #172)**: Form 2 / Form 2a monochrome title block (`180 mm` fixed grid, `0` `<w:shd>` fills), auto-numbered native OMML `<m:oMath>` equations via center/right tab stops, visual PDF verification via OxDocx.
- **Industrial Packaging (Milestone 10)**: NSIS (`openmath_installer.nsi`) and WiX v4 (`openmath_installer.wxs`) Windows installers with `.omath`/`.mcdx` associations, Astra Linux / RED OS `.deb`/`.AppImage` configs, and freshly built `OpenMath-Windows-x64.zip` v3.0.0 with live smoke-test.

### Fixed
- **BLIND_105 & MCDX-351 Parity (Milestones 2 & 6, #165, #169)**: reached `90.56%` (`950/1049`, excl. PRNG) on `BLIND_105` (untouched `corpus_benchmark.py`); fixed `Minimize(W, dw, Dm, N)` fn-in-guesses, chained inequalities, SLSQP scaling, `matrix` solve destructuring, `rev` unit alias, and contextual `g -> g_0` (`Spring_Design_Optimizer 0/9 -> 9/9`, `6_1what 3/11 -> 7/11`, `solve_block` failures `8 -> 4`).

## [2.5.0] - 2026-12-27

### Added
- **Cross-Domain Holdout `.mcdx` Suite & `BLIND_105` Verification (`v2.3`, #161)**:
  - 8-sheet cross-domain holdout suite (`tests/test_v23_holdout_mcdx_roundtrip.py`, 28 checks, 100% XSD & lossless round-trip): beam bending, Darcy-Weisbach hydraulics, LMTD heat transfer, AC RLC complex impedance, damped oscillator, 3x3 stiffness eigenvalues, mixed SI/USCS units, programs/summation/root.
  - Real held-out `BLIND_105`: `105/105` readable (`90/90` self-contained vs `87/90` previously), `866/1052 (82.32%, +7)`, `47` exact 100% sheets, `0` timeouts.
- **KOMPAS-3D Expressions, API 7 Contract & Web UI A4/Controls (`v2.4`, #162)**:
  - `openmath/cad/kompas_table.py`: preserves real formulas in `Выражение` column on export, safely evaluates pure numeric arithmetic expressions via AST on import (zero `eval`), full Cyrillic & Russian unit support.
  - Contract test for `Win32KompasAdapter(api_version="7")` (`tests/test_v24_kompas_api7_and_expr.py`) covering `[мм]`/`[м]` notes and `RebuildModel(True)`.
  - 1-to-1 A4 GOST PDF print margin guides in `MathCanvas.tsx` and interactive parameter control modes (`Слайдер` / `Перекл. 0/1` / `Список`) in `MathRegionCard.tsx`.
- **Roadmap (`docs/ROADMAP.md`)** and synchronized `2.5.0` release metadata across manifests, Tauri, Dockerfile, OpenAPI, and documentation.

### Fixed
- **MCDX-351 Parity Pack 7 (`v2.2`, #160)**: `cmath` complex math in `_math_unary`, Mathcad `g` override for accelerations (`g_0 = 9.80665 m/s²`), USCS `inch * plf -> lbf` collapse, dimensionless scaled overrides (`((1)*0.01)`), angular `deg` override on inverse hyperbolic floats, symbolic 4-arg `diff(expr, x, x, order)`, solve-block strict `<`/`>` + bare-zero comparison + scoped non-target `guesses` + scalar `alias` (`Veq`, `tblock`), and program destructuring row assignments + conditional local default `0`. `open_train` self-contained improved **`93.45% -> 93.86%`** (`3254/3467`, `117` exact 100%, `0` regressions), clean excl. 27 `Pending`-cache templates **`95.89% -> 96.30%`**.
- **Native `<ml:imag>` serialization** in `openmath/mcdx/writer.py` (fixed complex round-trip) and double `g`-override application guard in `openmath/engine/evaluator.py`.

## [2.0.0] - 2026-12-27

### Added
- **50-Case Analytical Verification Book & Excel Checks with Live Formulas** (`openmath/verification.py`, `openmath/exporters/xlsx_exporter.py`, `docs/COOKBOOK.md`): expanded `openmath verify-benchmarks` from `38` -> `50/50` classical engineering benchmarks PASS, added live Excel formula checks sheet in `.xlsx` export, and published practical `docs/COOKBOOK.md`.
- **Kirsch Circular-Hole FEM Mesh & 40th Official Example Gate** (`openmath/engine/fem_plate_2d.py`, `examples/fem_plate_hole_stress_concentration.omath.json`, `tests/test_w40_engine_robustness_and_all40_examples.py`): added Kirsch stress-concentration CST mesh generator, 40th official example, and pre-v2.0.0 quality gate with corrupt-input robustness checks.
- **MCDX-351 Pareto Pack 5 (`93.08%` Open Train)**: improved `openmath/mcdx/reader.py`, `openmath/engine/evaluator.py`, and `openmath/engine/excel_io.py` (general construct fixes without per-file tuning).
- **Web Studio Wizards & Onboarding Hub** (`web/src/components/BearingWizardModal.tsx`, `web/src/components/QuickStartModal.tsx`): added GOST 8338 / ISO 281 bearing wizard with SVG cross-section, 4-section QuickStart hub, HotkeysModal polish, and 1280px E2E verification.
- **Packaging, Docker Hardening & 25-Case Official Suite** (`MANIFEST.in`, `Dockerfile`, `.dockerignore`, `docker-compose.yml`, `pyproject.toml`, `openmath/doctor.py`, `openmath/server.py`, `examples/official_suite.omath.test.json`, `docs/PERFORMANCE.md`): hardened distribution/container packaging, expanded official regression suite to 25 cases, and refreshed performance benchmarks.

## [1.4.0] - 2026-12-26

### Added
- **3D Structural FEM, Direct Dynamics, Elastoplasticity, Contact Mechanics & 1D Transient PDEs**:
  - **3D Spatial Trusses & 6-DOF 3D Frames** (`openmath/engine/fem_truss_3d.py`, `openmath/engine/fem_frame_3d.py`, `openmath/engine/plotting.py`): direct stiffness 3D truss (`fem_truss_3d`) and full 12x12 6-DOF 3D frame (`fem_frame_3d`: axial, Saint-Venant torsion, biaxial Euler-Bernoulli bending) with isometric 3D visualization (`plot_type="truss3d"`) across Web SVG, PDF, and DOCX.
  - **2D Modal & Linear Buckling FEM, Rayleigh Damping & Newmark-beta Dynamics** (`openmath/engine/fem_modal_2d.py`, `openmath/engine/fem_buckling_2d.py`, `openmath/engine/fem_dynamics_newmark.py`): consistent/lumped mass eigenvalue solver (`fem_truss_modal_2d`), geometric stiffness Cholesky buckling (`fem_truss_buckling_2d`), `rayleigh_damping`, `newmark_beta_sdof`, and LU-factored `newmark_beta_mdof`.
  - **3D Stress Tensors, Thick Cylinders, Rotating Disks, Neuber Plasticity, Contact & 1D PDEs** (`openmath/engine/geometry_tensors.py`, `openmath/engine/plasticity_shells.py`, `openmath/engine/contact_fracture_pro.py`, `openmath/engine/pde_1d_solvers.py`): `principal_stresses_3d`, `mohr_circle_2d`, Green's theorem `polygon_section_props`, `spline_arc_length`, `convex_hull_area`, `lame_thick_cylinder`, `rotating_disk_stress`, `ramberg_osgood_strain/stress`, `neuber_notch_stress`, `circular_plate_bending`, `hertz_contact_sphere/cylinder`, `sif_mode1_plate`, Crank-Nicolson `pde_heat_1d`, and CFL-guarded `pde_wave_1d`.
  - **Symbolic Laplace/Algebra, Numerical Pro, State-Space/LQR/Kalman, Wavelets, DoE/RSM/Sobol & Kriging/Bayesian EI** (`symbolic_transforms.py`, `numerical_pro.py`, `state_space_kalman.py`, `bvp_and_nonlinear.py`, `doe_rsm.py`, `surrogate_kriging.py`, `kalman_nd_wavelets.py`): `laplace_transform`, `inv_laplace_transform`, `sym_partfrac`, `sym_limit`, `sym_series`, HiGHS MILP, PCHIP, STFT, `ss_controllability/observability`, `lqr_gain`, 1D & Joseph-stabilized ND `kalman_filter`, `freqz_response`, `bvp_solve_2nd`, `nonlinear_system_solve`, `lyapunov_solve`, `doe_full_factorial/latin_hypercube`, `rsm_fit_quadratic/predict`, `sobol_indices`, `kriging_fit/predict`, `bayesian_next_point`, `ricker_cwt`, and `holt_forecast`.
- **42 Engineering Standards Domains / 200 Canonical Functions (`docs/FUNCTION_REFERENCE.md`)**:
  - Added 11 new domains: **Composites CLT & Heat Pumps/Valves** (`composites_hvac_pro.py`), **SP 16 Steel Connections & Column Stability** (`connections_sp16.py`), **Building MEP / Manning Channels / SP 52 Lighting** (`building_mep.py`), **GOST 25346 / ISO 286 Fits & EV Battery Packs** (`fits_and_batteries.py`), **CNC Milling/Turning & Sheet-Metal Bending** (`manufacturing_cnc.py`), **Civil Infra / Rankine Walls / SP 34 Roads / Joukowsky Water Hammer** (`civil_infra.py`), **Marine Stability / Cryo LNG Boil-Off / Radiation Shields** (`marine_cryo_shield.py`), **Oil & Gas API 5C3 / Weymouth Pipelines / SP 24 Piles** (`oil_gas_geo.py`), **Additive Manufacturing SLM/FDM & IIW Weldability/Hardness** (`additive_metallurgy.py`), **Optics & Photonics** (`optics_photonics.py`), and **Cranes / Wire Ropes / Rail Traction** (`rail_mining_cranes.py`).
- **Interoperability, CAD, CI/CD Testing, Verification & MCP (58 OpenAPI Endpoints, 18 MCP Tools)**:
  - **Bidirectional Jupyter `.ipynb`** (`ipynb_exporter.py`, `POST /api/export/ipynb`, lossless round-trip), **Experimental CSV/TSV Sensor Importer** (`csv_reader.py`, `POST /api/import/csv`), **Parallel Directory Migrator** (`openmath convert-dir --to omath|pdf|docx|html|mcdx|ipynb`), **Offline HTML Gallery** (`openmath gallery`, `GET /api/gallery/html`), and **Monochrome PDF Revision Diff Report** (`openmath diff A B --pdf`, `POST /api/diff/pdf`).
  - **Declarative Sheet Regression Testing & CI Generator**: `openmath test` with JUnit XML (`sheet_tester.py`, `POST /api/test/run`, `examples/official_suite.omath.test.json` 16 cases / 83 assertions) and `openmath ci-init --provider github|gitlab` (`ci_templates.py`).
  - **GOST DOCX Hardening & Parametric CAD**: automatic monochrome Design Checks summary table and `validate_docx_ooxml` (Word 365 compatibility, `0` `<w:shd>` shading, native `<m:oMath>`); watertight 3D STL `spur_gear` & `pressure_vessel`; layered 2D DXF R12 drawings `flange_drawing` & `beam_elevation` (`CONTOUR`/`AXIS`/`DIMENSIONS`/`TEXT`).
  - **Verification Book (`38/38` PASS, max err `0.0006%`)**, **18 MCP tools** (`+audit_worksheet`, `verify_benchmarks`, `run_sheet_tests`), and **Migration Guide** (`docs/MIGRATION_FROM_MATHCAD.md`).
- **Web 2D WYSIWYG Studio Wizards & 13 New Official Examples (38 Examples, 40 Playwright E2E)**:
  - **Interactive Engineering Wizards (pure TS + monochrome SVG)**: **ISO 286 Fits Calculator (`FitsCalculatorModal`)**, **2D Mohr Circle (`MohrCircleModal`)**, **5-Profile Cross-Section Calculator (`SectionCalculatorModal`)**, **Beam & Q/M/w Diagrams Wizard (`BeamWizardModal`)**, **Visual Matrix Editor (`MatrixEditorModal`)**, **Interactive Handbook (`HandbookModal`, 262 functions)**, **Examples Gallery (`ExamplesGalleryModal` + New Tab)**, and **Sheet Test Runner (`SheetTestModal`)**.
  - **Studio Ergonomics**: **1-click Compare Open Tabs**, **Multi-select Alignment Toolbar**, **Math Symbols Palette**, **Quick Units Popover**, **A4 DOM Overlap Detector & 1-click Auto-Fixer**, **Lock Layout mode**, **`F9` recalc + `ms` telemetry**, **Fit A4 Width zoom**, **`Ctrl+D`/`Ctrl+S`/`Ctrl+0`/`Ctrl+=/-`**, **9 1-click Engineering Snippets**, **Plot CSV export (`↓ CSV`)**, **Variables CSV & Markdown export**, **3D STL dims badge**, **Diff PDF & `.ipynb` export**, and **CSV/TSV import**.
  - **13 new strict-linted Grade-A official examples (total 38/38 with 0 DOM overlaps)**: `cfrp_composite_wing_spar`, `fem_thermal_2d_heatsink`, `steel_column_baseplate_sp16`, `ev_battery_pack_and_cooling`, `lqr_pendulum_and_kalman_filter`, `fem_truss_3d_tripod_tower`, `retaining_wall_and_water_hammer`, `fem_frame_3d_gantry_crane`, `cryo_lng_tank_and_radiation_shield`, `slm_laser_additive_and_weldability`, `newmark_seismic_mdof_response`, `turbine_disk_lame_and_neuber`, and `hertz_contact_and_heat_quench_pde`.

### Changed
- Expanded external `.mcdx` verification corpus from **310 -> 351 unique files** (`246` open train / `105` held-out blind validation, `0` external `.mcdx` tracked in git) and shipped Pareto Packs 3 & 4: `OPEN_TRAIN` improved to **92.09%** self-contained excl. PRNG (`111` exact 100%, `0` timeouts, `0` regressions) and `BLIND_105` improved to **82.12%** self-contained excl. PRNG (`-24%` eval time).
- Expanded automated test suites to **499+ `pytest`** tests and **40 Playwright E2E** live-browser scenarios.

## [1.3.0] - 2026-12-26

### Added
- **2D Continuum FEM (Structural & Thermal), Stiff ODEs & Signal Diagnostics**:
  - **2D Plane-Stress / Plane-Strain CST FEM** (`openmath/engine/fem_plate_2d.py`): `fem_rect_mesh`, `fem_mesh_nodes`, `fem_mesh_elements`, `fem_plane_stress`, `fem_plate_max_disp`, `fem_plate_max_vm` (`scipy.sparse` + Pint).
  - **2D Steady-State Thermal FEM** (`openmath/engine/fem_thermal_2d.py`): `fem_thermal_2d` with Dirichlet, Robin convection, and internal heat-generation BCs (`fem_thermal_t_max`, `fem_thermal_t_min`, `fem_thermal_flux_max`).
  - **2D FEM Visualization (`plot_type="mesh2d"`)** (`openmath/engine/plotting.py`, `openmath/models.py`, `schemas/omath.schema.json`): pure SVG deformed CST stress colormap (`sigma_vm [MPa]`) and undeformed temperature colormap (`T [degC]`) across Web UI, PDF, DOCX, and HTML.
  - **Advanced Statistics, PCA, Stiff ODEs & Vibration Diagnostics** (`openmath/engine/stats_advanced.py`, `openmath/engine/ode_signals_pro.py`): `anova_oneway`, `shapiro_test`, `mann_whitney`, `ttest_welch`, `chi2_gof`, `conf_interval_mean`, `pca_decompose`, `savgol_smooth`, `ode_solve_ivp` (`RK45`/`Radau`/`BDF`/`LSODA`), `step_metrics`, `hilbert_envelope`, and `xcorr_lag`.
- **Expanded Engineering Standards (31 Domains / 165 Canonical Functions)**:
  - **SP 20.13330 Snow & Wind Loads** (`loads_sp20.py`), **SP 63.13330 Reinforced Concrete** (`concrete_sp63.py`), **GOST 33259 Flanges** (`flanges_gost33259.py`), **GOST 21354 Gears / GOST 1284 V-Belts / AIR Motors** (`gears_belts.py`), **SP 14.13330 Seismic** (`seismic_sp14.py`), **SP 51.13330 Acoustics** (`acoustics_sp51.py`), **Heat Exchangers LMTD/ε-NTU/Nusselt** (`heat_exchangers.py`), **RF/EM/Optics/WGS-84 Geodesy/3D Kinematics** (`em_geo.py`), **Chemical Process & Renewables** (`process_energy.py`: Peng-Robinson, Arrhenius, PV, Wind, CO2), **IAPWS-IF97 Steam / ISA Atmosphere / Aero / Orbital** (`steam_aero.py`), **Shafts / GOST 1139 Splines / Hydraulic Cylinders** (`machines_hydraulics.py`), **Power Systems / IEC 60909 Short-Circuit / Transformers** (`power_systems.py`), **Robotics 2R FK/IK / DH / CNC Ballscrews / Servo** (`robotics_mechatronics.py`), and **Turbomachinery & Brayton Cycle** (`turbomachinery.py`).
  - Auto-generated **Function Reference Handbook** (`openmath/handbook_gen.py`, `openmath handbook`, `docs/FUNCTION_REFERENCE.md`).
- **Importers, Exporters, Optimization, BOM, Audit & Verification**:
  - **Pure-Python Importers & Exporters (0% GPL)**: **MATLAB / GNU Octave `.m`** import & runnable export (`matlab_reader.py`, `matlab_exporter.py`, CLI/SDK/REST) and native **Excel `.xlsx` -> Worksheet** importer (`xlsx_reader.py`, `zipfile` + `lxml.etree`, CLI/SDK/`POST /api/import/xlsx`).
  - **Universal Worksheet Optimizer** (`openmath/optimize_sheet.py`, `openmath optimize`, `POST /api/optimize`): Pint-preserving SLSQP / Differential Evolution / Nelder-Mead optimization with constraint satisfaction margins and iteration history.
  - **GOST Bill of Materials (BOM)** (`openmath/exporters/bom_exporter.py`, `openmath bom`, `POST /api/export/bom` -> CSV, monochrome native OOXML XLSX, JSON), **Parallel Batch + Merged PDF Album** (`openmath batch --workers N --merge-pdf`), **System Diagnostics** (`openmath doctor`, `GET /api/doctor`), **Quality Audit** (`openmath audit`, `POST /api/audit`, A–D grade & 0..100 score), and **8 strict-lint-clean templates** (`GET /api/templates`, `POST /api/templates/{name}`, `POST /api/cad/export/step-macro`).
  - **Engineering Verification Book** (`openmath/verification.py`, `openmath verify-benchmarks`, `GET /api/verify-benchmarks`, `docs/VERIFICATION_BOOK.md`): **18/18** classical analytical benchmarks passing with max relative error **0.0006%**.
  - **OpenAPI 3.1, PEP 561, Stress Benchmark & 15 MCP Tools**: `openmath/py.typed`, synced `docs/OPENAPI.json` (**53 endpoints**), `tools/stress_benchmark.py` + `docs/PERFORMANCE.md` (1000 Pint formulas in 1.38 s / 5.47 MB RAM; 50 concurrent API evaluations p95 = 221 ms, 0 errors), and 3 new MCP tools (`optimize_worksheet`, `export_bom`, `system_doctor`, total **15 tools**).
- **Web 2D WYSIWYG Studio & Official Examples (25 Examples, 27 Playwright E2E)**:
  - **Multi-Tab Workspace (`SheetTabsBar`)** with independent per-tab state and cross-tab `Ctrl+C`/`Ctrl+V`, **Calculator Form Mode (`CalculatorFormModal`)**, **Batch Variants Wizard (`BatchVariantsModal`)**, **Optimization Wizard (`OptimizeModal` + convergence SVG)**, **Project Portfolio ZIP (`PortfolioModal`)**, **Report & GOST Stamp Designer (`ReportSettingsModal` + live A4 preview)**, **Formula Dependency Graph (`DependencyGraphModal` SVG)**, **Quality Audit (`AuditModal`)**, **System Doctor & Live Verification (`DoctorModal`)**, **Search & Replace (`Ctrl+H`)**, **Document Outline (`OutlineDrawer`)**, **1-click Snapshot & Compare Diff**, **2x HiDPI PNG plot export (`↓ PNG`)**, **Excel TSV paste in tables**, **ContextMenu LaTeX/value copy**, and **draft autosave recovery**.
  - **9 new strict-linted official examples (total 25/25 with 0 DOM overlaps)**: `rc_beam_sp63_design`, `fatigue_shaft_weibull`, `gearbox_reducer_gost21354`, `shell_tube_heat_exchanger`, `seismic_building_sp14_analysis`, `pv_wind_hybrid_microgrid`, `aerospace_isa_and_orbital_mission`, `cnc_ballscrew_servo_drive`, and `fem_plate_2d_von_mises`.

### Changed
- Improved external `MCDX-310` parity on `OPEN_TRAIN` (`217` sheets) to **90.73%** self-contained excl. PRNG (**90 exact 100%**, **0 timeouts**, `median 47.4 ms`, 0 regressions) and broke **80%+** on `BLIND_93` (**80.02%** self-contained excl. PRNG, 0 regressions).
- Expanded automated test coverage to **385+ `pytest`** tests and **27 Playwright E2E** live-browser scenarios.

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
