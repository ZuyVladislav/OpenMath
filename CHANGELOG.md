# Changelog

All notable changes to **OpenMath** are documented in this file.

The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).
While OpenMath is in active pre-1.0 engineering development and field validation, releases follow the `0.x.y` series.

## [0.9.9] - 2027-01-02

### Five Pure-Rust Native Computational Cores (Units, CAS, Numerical, FEM, Excel) & Full Metamorphic Invariance

- **Three New Safe Pure-Rust/PyO3/WASM Engines (`crates/openmath-units`, `crates/openmath-cas`, `crates/openmath-num`):**
  - `crates/openmath-units` (`openmath/engine/units_rust.py`): `#![forbid(unsafe_code)]`, `Apache-2.0` dynamic physical units engine with rational exponents, affine temperature conversions, GOST/Russian + SI + Imperial unit registries, vectorized conversions, and full 1-to-1 parity with Pint fallback (including NIST international `acre = 43560 ft^2`).
  - `crates/openmath-cas` (`openmath/engine/cas_rust.py`): `#![forbid(unsafe_code)]`, `Apache-2.0` exact BigRational symbolic algebra engine (`simplify`, `expand`, `factor`, `collect`, `coeffs`, `cancel`, `parfrac`, `diff`, `integrate`, `limit`, `series`, `solve`, `solve_system` preserving requested variable ordering, `laplace`/`invlaplace`, `fourier`/`invfourier`, `ztrans`/`invztrans`, symbolic matrices) with 105/105 1-to-1 SymPy parity and transparent SymPy fallback.
  - `crates/openmath-num` (`openmath/engine/num_rust.py`): `#![forbid(unsafe_code)]`, `Apache-2.0` engineering numerical core (`faer` dense linear algebra, `RK45`/`DOP853`/`Radau`/`BDF` ODE integrators, root finding, `Nelder-Mead`/`L-BFGS-B`/`SLSQP` optimization, adaptive quadrature, 1D/2D spline interpolation, FFT/DCT, special functions, probability distributions & statistics) with transparent SciPy/NumPy fallback.
  - Exposed all 5 native Rust backends (`excel_backend`, `fem_backend`, `units_backend`, `cas_backend`, `num_backend`) in `/api/health`, unified CI (`9/9` jobs with `wasm32-unknown-unknown` & PyO3 checks), multi-stage `Dockerfile`, Linux `.deb`/AppImage, and Windows Portable/NSIS packaging.
- **Metamorphic Mathematical Invariance & Fail-Closed Core Hardening (`crates/openmath-fem`, `crates/openmath-excel`, `openmath/engine/*`, `checks.py`, `docx_exporter.py`, `server*.py`, `sbom.py`):**
  - Implemented exact Schur-Guyan static condensation for small and sparse `rho=0 + added_masses` modal FEM systems, hard `max_eigen_residual <= 1e-6` rejection in `finalize_modal_output()`, overflow-safe scaled von Mises stress calculation (`1e160` N loads), finite output verification, and strict input/mode/index validation across Rust and SciPy paths.
  - Hardened `root()`, `Find()`, `Minimize`/`Maximize`, and `Odesolve` against poles, discontinuities, removable singularities, silent `.real` truncation, float64 underflow/plateau masking, user-definition shadowing in `highprec.py`, scientific literal tokenization (`1e25` vs variable `e25`), narrow algebraic ODE discontinuities, and inconsistent linear systems beyond `n = 16` via Skeel scaling + exact rank checks.
  - Enforced closed unconditional engineering `PASS` whitelist in `checks.py`, shared UAX-31/PEP-3131 Unicode identifier scanning between `evaluator.py` and `incremental.py` (with fast ASCII path keeping 1600-formula incremental updates `< 15 ms`), and IAPWS-IF97 saturation phase consistency around `T = 623.15 K`.
  - Unified Rust & Python Excel engine semantics: typed `ExcelError`/`#CIRC!`/limit errors immune to `IFERROR`/`IFNA`, multi-pass `SEQUENCE` spill dependencies, exact SCC-only `circular_cells`, identical byte/token/depth/range limits, and full `NumberFormat` parity.
  - Extended `IsolatedEvalWorkerPool` to `stdio` MCP mode with end-to-end semaphore+execution deadlines, aligned GOST 2.104 DOCX frame (`20/5/5/5 mm`, `0.7 mm`) & Form 2 (`55 mm`) / Form 2a (`15 mm`) geometry, excluded dev/test packages from standalone bundles, and upgraded CycloneDX 1.5 SBOM to inventory actual PYZ/DLL/Cargo.lock artifacts (including `desktop/src-tauri/Cargo.lock`) with SHA-256 hashes and dependency graph.

## [0.9.8] - 2027-01-02

### Mathematical Invariance, Native Rust 2D/3D Sparse FEM Engine (`openmath-fem`), Full Server Isolation & Transitive SBOM

- **Native Rust/PyO3 2D/3D Sparse FEM Engine (`crates/openmath-fem`, `openmath/engine/fem_rust.py`):**
  - Added `#![forbid(unsafe_code)]`, `Apache-2.0` Rust/PyO3 (`abi3-py310`) crate `crates/openmath-fem` with `TRI3` (plane stress/strain), `QUAD4` (2×2 Gauss quadrature, Barlow-point stresses), and `TET4` (3D isotropic linear elasticity) elements, RCM Skyline Cholesky + SSOR/Jacobi-PCG static solvers, and modal eigenvalue solver (`fem_plane_stress`, `fem_tet4_3d`, `fem_modal_2d`, `fem_modal_3d`) with transparent SciPy fallback and Pint physical units.
  - Integrated `openmath-fem` into CI, multi-stage `Dockerfile` (`rust:1.90-slim-bookworm`), CycloneDX 1.5 SBOM, `/api/health` (`fem_backend: "rust_fem"`), and Windows/Linux standalone packaging (`openmath_fem.pyd` alongside `openmath_excel.pyd`).
- **Fundamental Mathematical Invariance Across Core Solvers (`openmath/engine/highprec.py`, `solver.py`, `optimization.py`, `evaluator.py`, `builtins_mathcad.py`, `iapws_if97.py`):**
  - Exact Rational SymPy reduction + adaptive-dps `mpmath` residual evaluation for `Find`, `Minimize`/`Maximize`, `Odesolve`, and `root()`, restoring invariance under arbitrary constant shifts (`10^6..10^20+`) and preventing float64 underflow/cancellation false roots (`exp(-1000)`, `(10^16 + x^2 + 1) - 10^16`).
  - Enforced strict open-boundary inequalities (`<`/`>`) in `Minimize`/`Maximize` (removing `allow_open_boundary` bypass) and scale-invariant unboundedness ray detection across `1e-30..1e30`.
  - Added AST localized-feature extraction, adaptive grid scanning, piecewise `max_step` integration, and independent Gauss-Legendre integral verification in `Odesolve` for sharp localized impulses (`10000*exp(-((t-0.42)*10000)^2)`).
  - Preserved arbitrarily small non-zero complex components (`0.9 + 1e-16*1i`), enforced row-wise and component-wise complex residual checks in `lsolve()`, unified Unicode identifier canonicalization (`μ/µ`, `φ/ϕ`, `π/ϖ`, `K/K`, fullwidth) between `evaluator.py` and `incremental.py`, and preserved IAPWS-IF97 saturation phase branches on `(T, D)` round-trips.
- **Fail-Closed Normative Checks & Full ExcelComponent Parity (`openmath/checks.py`, `openmath/engine/excel_component.py`):**
  - Switched textual Design Checks classifier to a fail-closed unconditional PASS whitelist rejecting partial, conditional, exception, and subset-quantified caveats.
  - Removed `round(val, 10)` from computed Excel tables (preserving full `float64` parity between named outputs and table cells), separated lazy `IFERROR` vs strict `IFNA`, added 3D `SUM`/`СУММ`, `SEQUENCE` dynamic spills, Python `NumberFormat` fallback, unified workbook/formula resource limits, and accurate `circular_cells` reporting.
- **Controls Race Immunity, Full Server Isolation, Repeatable DOCX GOST & Transitive SBOM (`web/src/App.tsx`, `server.py`, `server_worker.py`, `mcp_server.py`, `docx_exporter.py`, `sbom.py`):**
  - Replaced tab-resetting Controls sequence map with monotonic global sequence + tab epoch + `AbortController` preventing `A -> B -> A` stale response overwrites.
  - Routed ALL server-profile evaluations (REST, Live Sessions, Controls, WebSockets, embedded & standalone HTTP MCP) through `IsolatedEvalWorkerPool` with a single end-to-end wall-clock deadline covering both queue wait and child execution.
  - Added native repeatable GOST 2.104 `<w:pgBorders>`, `<w:titlePg/>`, and Form 2 / Form 2a headers & footers (`PAGE`/`NUMPAGES`) in Word 365-compatible DOCX (`shd=0`).
  - Upgraded CycloneDX 1.5 SBOM to full transitive Python/Rust/Web graphs with live binary artifact scanning and embedded `bom.cdx.json` inside `OpenMath-Windows-x64.zip`.

## [0.9.7] - 2027-01-02

### Native Rust Excel Engine (`ironcalc_base`), Multi-User Server Hardening, 30+ Page GOST 2.104 Stress Test & CycloneDX SBOM

- **Native Rust/PyO3 Excel Engine (`crates/openmath-excel`, `openmath/engine/excel_component.py`):**
  - Added standalone safe Rust (`#![forbid(unsafe_code)]`, `Apache-2.0`) + PyO3 (`abi3-py310`) crate `crates/openmath-excel` built on `ironcalc_base = 0.9.1`, `petgraph`, and `ssfmt` with stripped symbols and `--remap-path-prefix` path hygiene.
  - Supports multi-sheet cross-references (`Sheet1!A1:C10`, `'Лист 2'!B4`, 3D `SUM(Q1:Q3!C2)`), hundreds of standard Excel functions plus Russian localized names (`СУММ`, `СРЗНАЧ`, `МИН`, `МАКС`, `ЕСЛИ`, `ВПР`, `ГПР`, `ИНДЕКС`, `ПОИСКПОЗ`, `СУММЕСЛИ`, `СЧЁТЕСЛИ`, `ЕСЛИОШИБКА`, `ОКРУГЛ`, `КОРЕНЬ`, `СТЕПЕНЬ`, `ИСТИНА`/`ЛОЖЬ`), `DefinedName`, structured `Table` references, dynamic array `spill` (`SEQUENCE`, `FILTER`, `UNIQUE`), `R1C1` conversion, `NumberFormat/Locale` (`en-US`/`ru-RU`), and formula-bomb/cycle safety limits (`max_sheets`, `max_cells`, `max_formula_len`, `max_range_cells`, `#CIRC!`).
  - Integrated as the priority `ExcelComponent` backend (`backend="rust_ironcalc"`) with transparent pure-Python fallback, full Pint physical unit bindings, multi-sheet `.xlsx` export/import, and lossless `.mcdx` round-trip.
  - Added `rust-excel` CI job with Cargo caching and integrated native `openmath_excel` bundling into Windows Desktop and Linux release workflows.
- **Multi-User Server Hardening (`openmath/server_worker.py`, `openmath/server.py`, `openmath/sessions.py`, `Dockerfile`, `docker-compose.yml`, `docs/SECURITY_DEPLOYMENT.md`):**
  - Added `IsolatedEvalWorker` / `IsolatedEvalWorkerPool` running `/api/evaluate` in isolated subprocesses (`CREATE_NO_WINDOW` on Windows) with hard `timeout_sec` (`HTTP 504`), POSIX address-space memory cap, iteration limit, and automatic worker restart after timeout or crash (`HTTP 503`).
  - Added per-IP / per-token sliding-window rate limiting (`HTTP 429` with `Retry-After` and `X-RateLimit-*` headers), configurable session quotas (`OPENMATH_MAX_SESSIONS`, `OPENMATH_SESSION_TTL_SEC`, `OPENMATH_MAX_SESSIONS_MEMORY_BYTES`), and chunked-body `OPENMATH_MAX_BODY_BYTES` enforcement.
  - Hardened multi-stage `Dockerfile` (frontend + Rust `openmath-excel` + non-root `USER openmath` runtime + `HEALTHCHECK`), `docker-compose.yml` (`read_only: true`, `tmpfs`, `mem_limit`, `cpus`, `pids_limit`, `cap_drop: [ALL]`, `no-new-privileges`), and published `docs/SECURITY_DEPLOYMENT.md`.
- **30+ Page GOST 2.104 Stress Verification & Keyboard-First UX (`tests/test_veha57_server_gost30_sbom.py`, `web/src/components/MathRegionCard.tsx`, `web/e2e/veha57_keyboard_ux.spec.ts`):**
  - Added end-to-end 30+ page GOST 2.104 calculation report stress test verifying Form 2 (p. 1), Form 2a (p. 2..30+), multi-page tables, 6×6 matrices, 2D/3D plots, collapsible Areas, `0` PDF stamp/frame overlaps, and Word 365-compatible OMML DOCX (`shd=0`, `word365_compatible=True`).
  - Polished keyboard-first MathLive UX (`Tab`/`Shift+Tab` placeholder/matrix traversal, `Escape` blur to sheet-level `Ctrl+Z`/`Ctrl+Y`, raw-mode `Ctrl+M` matrix insertion) and added targeted Playwright E2E coverage (`veha57_keyboard_ux.spec.ts`).
- **Automated CycloneDX 1.5 SBOM & License Transparency (`openmath/sbom.py`, `openmath/cli.py`, `openmath/server.py`, `THIRD_PARTY_NOTICES.md`):**
  - Added `openmath sbom` CLI command and `GET /api/sbom` endpoint emitting CycloneDX 1.5 JSON and license summaries across Python, Rust `openmath-excel`, Web, and explicit binary wheel runtime notices (`OpenBLAS` `BSD-3-Clause`, `libgfortran`/`libgcc` `GPL-3.0-or-later WITH GCC-exception-3.1`, `libquadmath` `LGPL-2.1-or-later`).

## [0.9.6] - 2026-12-31

### Mathematical Invariance, IF97 Stability, Strict Normative Audit, Complex Preservation & Full P1 Hardening

- **Mathematical Invariance & Solver Correctness (`openmath/engine/solver.py`, `openmath/engine/evaluator.py`, `openmath/engine/builtins_mathcad.py`, `openmath/engine/optimization.py`, `openmath/optimize_sheet.py`):**
  - Replaced constant-inflated tolerances (`1e-4 * max(|lhs|, |rhs|)` / `1e-8` floor) in Solve Block verification with shift-, scale-, and unit-invariant verification (`4 * eps * scale` IEEE-754 cancellation floor + quadratic Newton step contraction + ULP-level tangent vertex curvature verification), rejecting shifted positive-definite quadratics (`(x - 10^9)^2 + 1 = 0`), non-vanishing asymptotes (`exp(-200000*(x-1)) = 0`), and `10^14` constant-shifted contradictions while enforcing strict inequalities (`x > 0; x < 0` rejected; Slater LP interior check for optimization boundaries like `N > 10`) and initial-guess unit invariance (`0*m` vs `0*mm`).
  - Unified scale- and shift-invariant root verification (`verify_real_root_1d`) across all `root()` arities, `root_brent()`, and `find_all_roots()` so scaled and shifted positive-definite functions (`1e-9 * (x^2 + 1)`, `(x - 10^9)^2 + 1`) are strictly rejected.
  - Added independent KKT/descent-ray boundedness verification with Gauss-Newton curvilinear equality projection across Solve Block `Minimize`/`Maximize`, direct worksheet `Minimize(f, x)`/`Maximize(f, x)`, `minimize_constrained()`, and unit-aware `/api/optimize` constraints so unbounded or non-converged problems never return false success.
  - Fixed `Minerr` least-squares weights to use unscaled residuals (`fixed_scale=1.0`), ensuring exact invariance under equivalent rearrangements (`x = 0; x = 2` vs `x - 0 = 0; x - 2 = 0` -> `1.0`).
  - Enforced strict dimensional compatibility for Solve Block `target_units` (rejecting incompatible requests such as `"s"` for `"mm"`).
  - Hardened `Odesolve` with local Jacobian SVD rank/singularity checks, scale-invariant residual bounds, and independent 4th-order dense-trajectory residual verification across all equations.
- **Thermodynamic Stability & Consistency (`openmath/engine/iapws_if97.py`):**
  - Enforced mechanical stability `(dP/drho)_T > 0` and `Cp > 0`, eliminating negative or undefined `Cp` at the critical point (`647.096 K, 22.064 MPa`) and inside the two-phase saturation/spinodal region across `(T, P)`, `(T, D)`, `(T, Q)`, and `(P, Q)` (`0 < Q < 1`), while preserving single-phase boundary limits `Q = 0` and `Q = 1`.
  - Replaced Region-3-only `PropsSI(T, D)` with region-aware dispatch across Regions 1/2/3/4/5, ensuring exact forward/inverse `(T, D) <-> (T, P)` density consistency (`650 K, 1/10 kg/m³`) and aligned `t_sat` lower bound with `p_sat(273.15 K)`.
- **Strict Normative Design Checks & Audit (`openmath/checks.py`, `openmath/audit_sheet.py`, `examples/ev_battery_pack_and_cooling.omath.json`):**
  - Rejected partial/caveat/zero-margin/hedged Russian & English verdicts (`только на 70%`, `выполнено частично`, `запас отсутствует`, `не была обеспечена`, `вряд ли`, `условно`), classified interrogative strings (`Прочность обеспечена?`) as `UNKNOWN`, recognized safe double-negations (`не превышает норму`), and blocked overall `AuditReport.ok` when `UNKNOWN` checks exist.
  - Removed the `1e-9` overshoot tolerance (`0.0 <= util <= 1.0`, `k_safety >= 1.0`), fixed negative utilization wording, recorded dimensional/complex/non-finite `util`/`k_safety` coefficients as explicit `ERROR` checks instead of silently skipping them, and fixed denominator grouping in `examples/ev_battery_pack_and_cooling.omath.json`.
- **Complex Linear Algebra & Core Parity (`openmath/engine/builtins_mathcad.py`, `openmath/engine/evaluator.py`, `openmath/engine/plotting.py`, `openmath/units.py`, `openmath/engine/symbolic_transforms.py`, `openmath/engine/excel_component.py`):**
  - Solved real-`A` / complex-`B` linear systems independently for Re/Im components and removed relative imaginary-part truncation across `lsolve`, `A^-1*B`, `inv`, arithmetic, and `_format_value` so internal values, `raw_value`, REST, and MCP match identically (`5e13 + 0.5i`).
  - Fixed XY plot error-poisoning for variables named `y`, temperature-interval conversion (`20*degC - 0*degC` to `degF` -> `36 delta_degF`) and compound `W/(m*°C)`, reversed & parametric CAS `assume` (`3 < x`, `x > a`), Fourier even/odd parity (`1/(1+t^2) -> pi*exp(-Abs(w))`, `t/(1+t^2) -> -I*pi*sign(w)*exp(-Abs(w))`), time-shift phase, and exponential divergence rejection (`exp(Abs(t))`), ExcelComponent negative-digit `ROUND(125, -1) -> 130`, fractional array index rejection across reads, LHS writes, `V(i)`, and program blocks (`A[-0.1, 0]`, `A[0.9]`), and exact integer-power AST parity in user functions and Mathcad programs (`(9^17+1)-9^17 == 1`).
- **Incremental Cache, Live Sessions, MCDX, PDF, Controls & Server Auth (`openmath/engine/incremental.py`, `openmath/sessions.py`, `openmath/server.py`, `openmath/mcp_server.py`, `openmath/mcdx/writer.py`, `openmath/exporters/pdf_exporter.py`, `web/src/App.tsx`, `web/src/api.ts`, `web/src/bridgeClient.ts`, `THIRD_PARTY_NOTICES.md`):**
  - Included `alias_role` and full region metadata in incremental signatures with fast isolated cache cloning, `substitution_latex` & `result_unit="g"` parity, and parsed-AST caching (`< 15 ms` on 1,600 formulas).
  - Invalidated Live Session cached results on `ORIGIN`/settings changes, region downward moves, `global_define` edits, or tampered client results, and rejected duplicate `create_session(session_id=existing)` with `409 Conflict` instead of resetting version numbers.
  - Added per-control request sequence tokens (`controlRequestSeqRef`) in `web/src/App.tsx` preventing out-of-order responses from overwriting newer control values, wired `Authorization: Bearer` / `X-OpenMath-Token` + WS/SSE `?token=` across all `web/src/api.ts` and `web/src/bridgeClient.ts` calls, advertised `minerr`/`odesolve` in MCP `tools/list`, added XSD-valid `<ml:tryCatch>` MCDX round-trip for `try ... on error`, paginated tall PDF table headers cleanly inside physical margins, and separated `libquadmath` (`LGPL-2.1-or-later`) in `THIRD_PARTY_NOTICES.md`.

## [0.9.5] - 2026-12-31

### Zero-False-PASS Engine Hardening, IAPWS-IF97 Region 3/5, Strict Checks & Network Defaults

- **Critical Reliability Fixes (`P0-01`..`P0-07`, PR #273):**
  - **Solve Block Feasibility (`openmath/engine/solver.py`, `openmath/engine/evaluator.py`, `openmath/engine/builtins_mathcad.py`):** Mandatory post-solve verification (`_verify_solve_constraints`) of all original equality, inequality, and chained constraints in native physical units (including `um`, `cm^4`, `mm^2` micro-scales) plus residual verification across all built-in `root()` arities; infeasible systems (`x >= 2; x <= 1`, `w >= 2*um; w <= 1*um`, `x^2 + 0.001 = 0` in real mode) strictly fail (`ok=False`), reserving approximate solutions exclusively for `Minerr`.
  - **IAPWS-IF97 Region 3 & 5 + Pint Unit Conversion (`openmath/engine/iapws_if97.py`):** Full Helmholtz free-energy implementation for Region 3 (Table 30, 40 coefficients, spinodal-safe density inverter) and Region 5 (Table 37/38), strict domain bounds (never returning negative density), explicit Pint conversion for all physical arguments (`T -> K`, `P -> Pa/MPa`, `H -> J/kg`, `S -> J/(kg·K)`, `D -> kg/m³`), and independent hardcoded IAPWS-IF97 Table 5/15/33/35/42 references in `openmath/verification_extended_500.py`.
  - **Strict Design Checks & Full-Precision Machine Values (`openmath/checks.py`, `openmath/audit_sheet.py`, `openmath/engine/evaluator.py`, `openmath/models.py`):** Eliminated false-PASS substring matching (word-bounded negation & violation priority + `PASS`/`FAIL`/`UNKNOWN`/`ERROR` states) and separated full `float64` `EvalResult.raw_value` from formatted display strings so boundary checks (`util := 1.0000004`, `k_safety := 0.9999996` under both `define` and `define_eval`) evaluate on exact machine precision.
  - **Stable `.mcdx` Region IDs & Transactional Protect Area (`openmath/mcdx/writer.py`, `openmath/mcdx/reader.py`, `openmath/area_crypto.py`):** Preserved stable `Region.id` metadata across `.mcdx` round-trips and made `unlock_worksheet_area` transactional without `r1` ID collisions.
  - **Multi-Equation `Odesolve` (`openmath/engine/solver.py`, `openmath/engine/builtins_mathcad.py`):** Coupled ODE system support, mandatory initial-condition completeness & conflict checking (no silent `0` fallback), residual verification, and out-of-interval range rejection (removed `np.clip`).
- **Systemic Precision, Round-Trip, Live Session, PDF & Security Hardening (`P1-01`..`P1-17`):**
  - **Incremental & Core Evaluator (`incremental.py`, `evaluator.py`, `plotting.py`, `program.py`, `units.py`, `builtins_mathcad.py`):** Positional dependency scoping with redefinition/use-before-def/error-poisoning invariants (`< 15 ms` on 1,600 formulas), poisoned failed variable redefinitions across math/solve/program/plot regions, element-wise complex preservation in `A^-1 * B`, `lsolve(A, B)`, and `A^-1`/`inv(A)`, exact `float64` matrix JSON values preserving 2D complex shape, offset temperature (`degC`/`degF`/`delta_degC`) arithmetic & compound rates, unit-consistent `angle(x, y)` and `atan2(x, y)`, strict negative-index rejection below `ORIGIN` across indexing and `submatrix`/`matcol`/`matrow`/`csort`/`rsort`/`vlookup`/`hlookup`, and exact `int`/`float` parity in AST compilers (`2^53`).
  - **Symbolic CAS & ExcelComponent (`symbolic_transforms.py`, `evaluator.py`, `excel_component.py`):** Empty `assume` solution sets (relational, `RealRange`, and keyword modifiers `positive`/`negative`/`odd`) never leak unfiltered roots; Laplace/Fourier/Z transforms no longer attach silent `positive=True` assumptions; ExcelComponent enforces Excel unary-minus/left-associative `^`, `ROUND_HALF_UP`, and lazy `IF`.
  - **MCDX Round-Trip & PDF Pagination (`mcdx/writer.py`, `mcdx/reader.py`, `mcdx/exporter.py`, `exporters/pdf_exporter.py`):** Native `<ws:picture>` binary image preservation + `openmath-program` metadata + honest compatibility warnings and full structural round-trip verification; tall table cells and long Solve Blocks split safely across A4/GOST pages without overlapping bottom margins or stamps.
  - **Live Sessions, Control Race Guards & Safe Network Defaults (`sessions.py`, `server.py`, `mcp_server.py`, `web/src/App.tsx`, `web/src/api.ts`, `Dockerfile`, `docker-compose.yml`):** Optimistic concurrency (`expected_version` -> `409 Conflict`), `stale` result invalidation on `evaluate=False`, per-session locking + TTL/memory budgets, control trigger revision/tab guards, SSE `control_triggered` subscription, restricted default CORS allow-list, `OPENMATH_API_TOKEN` bearer authentication (`OPENMATH_PROFILE=server` fail-closed across both FastAPI REST/WS and standalone HTTP MCP), body-size & concurrency caps, and localhost-bound Docker Compose port.
- **Metadata, Honest Pre-1.0 Status & Licensing:**
  - Restored `Development Status :: 4 - Beta` in `pyproject.toml`, documented NumPy/SciPy OpenBLAS **GCC Runtime Library Exception 3.1** and PyInstaller Bootloader Exception in `THIRD_PARTY_NOTICES.md` and `README.md`, and synchronized version `0.9.4 -> 0.9.5` across all manifests, `Cargo.lock`, UI badges, and `docs/OPENAPI.json`.
  - Verified **1,049/1,049 `pytest`** (incl. **500/500** Verification Book, **40/40** examples, 39 P0 tests, 21 P1 tests, 19 cross-audit hardening tests), **64/64** Playwright E2E, live `1440×900` Chrome render (`0` errors), Prime 10 offline (`34/34` XSD, `21,911/21,927 = 99.93%`), and `3,102` real-world corpus (`0` timeouts).

## [0.9.4] - 2026-12-31

### PTC Mathcad Prime 10 Near-100% Parity (`99.93%` Strict Deterministic, `0` OpenMath Bugs)

- **Systemic Engine Precision & Scoping (`openmath/engine/evaluator.py`, `openmath/models.py`):**
  - Promoted vectorized 1D range loop arrays to IEEE-754 `float64` before power/polynomial evaluation, preventing signed `int64` wrap-around overflow on large range indices (`ZKZ[5000]`).
  - Added dedicated `Region.solve_target` field (synced to `schemas/omath.schema.json` and `docs/OPENAPI.json`) and isolated `kind == "solve"` variable scope so named (`c := Find(x)`) and bare (`Find(x) =`) solve blocks never clobber outer worksheet variables while preserving matrix destructuring and new-variable publication.
  - Replaced explicit inverse multiplication `(A)**(-1) * B` with numerically stable `np.linalg.solve(A, B)` (preserving Pint physical units and falling back to `_inv_fn` for heterogeneous/object-dtype square matrices and singular cases), eliminating Vandermonde ill-conditioning drift on degree-5/6 regression systems.
- **Native `.mcdx` & `.xmcd` Reader/Writer Parity (`openmath/mcdx/writer.py`, `openmath/mcdx/reader.py`, `openmath/xmcd/reader.py`):**
  - Serialized system variables (`ORIGIN`, `TOL`, `CTOL`, `PRNPRECISION`, `PRNCOLWIDTH`) with `labels="SYSTEM"` (non-contextual) and omitted illegal `<ml:eval>` wrappers on system definitions and `<ml:globalDefine>`.
  - Fixed `<solveblock>` `.mcdx` export with non-contextual `KEYWORD` labels, matrix-LHS `<ml:define>`, parametric `<ml:function>` LHS, explicit `solve_target`, region height, and `>= 16 px` post-block spacing; preserved vertical evaluation order across collapsed `<area>` boundaries (`>= 30 px` row separation).
  - Parsed indexed/function program LHS (`N[t, p]`, `M[m, n]`, `f(x)`) into native `<ml:indexer>` / `<ml:function>` and registered base symbols in `defined_vars` so `det(N)` resolves as a variable rather than Newton (`N`).
  - Inherited parent `<text>` horizontal offset (`left`) for inline `<regions>` in `.mcdx`, skipped non-evaluating decorative inline symbols inside text blocks, preserved per-region `top` inside `.xmcd` `<text><p><region><math>`, and preserved `solve_target` / `operator` on solve blocks.
- **Verification & Manifest Sync:**
  - Added 8 targeted regression tests (`tests/test_veha51_prime10_100pct.py`); **962/962** `pytest` checks (including **500/500** Verification Book and **40/40** examples) and **64/64** Playwright E2E green.
  - Full **2,931-file** PTC Mathcad Prime 10.0.0.0 verification improved from `21,863 / 21,936 (99.67%)` to **`21,911 / 21,936 (99.89%)`** excl. `Seed()`/`time()` (**`21,911 / 21,927 = 99.93%`** strict deterministic excl. 9 indexed PRNG calls; **`99.96%`** SI-equivalent; **`34/34` XSD valid**; **0 remaining OpenMath bugs**).
  - Full **3,102-file** real-world corpus improved to **`45,334 / 47,000 (96.46%)`**, **`1,939` exact-100% files** (`PRIOR_1923: 97.01%`, `NIGHT_NEW_1179: 95.22%`, **`0` timeouts**), with `RC_col.mcdx` at **`0.80s` (`0` errors)**.
  - Synchronized version `0.9.3 -> 0.9.4` across all 25 project manifests, `Cargo.lock`, UI badges, OpenAPI, docs, and README benchmarks.

## [0.9.3] - 2026-12-31

### Systemic Engine Speed, Program Copy-on-Write, PRNG & Parity Hardening

- **Fast Cached Pint Arithmetic & Program Copy-on-Write (`PR #267`):**
  - Added cached scalar Pint fast paths (`_om_prog_mul`, `_om_prog_div`, `_om_prog_add`, `_om_prog_sub`) bypassing generic Pint dispatch for non-offset scalar quantities inside Mathcad program blocks, plus 4-panel Gauss-Legendre bisection in `_om_prog_integrate` and reduced per-call deadline overhead (`openmath/engine/program.py`).
  - Added context-scoped copy-on-write array ownership tracking (`_OWNED_ARRS` / `__om_detach__`) in `_om_prog_setitem` to eliminate repeated full-array `.copy()` inside loops while preserving Mathcad alias isolation.
- **Compiled Pure-Scalar Fast Paths & Shadowing Safety (`PR #267`, `PR #268`):**
  - Added AST-whitelisted Python compilation for pure scalar user functions (`_try_compile_scalar_fn`) and 1D range recurrence loops (`_try_compile_1d_range_loop`) with `_safe_fast_pow` exponent guards, cutting `RC_col.mcdx` to `1.55s` and 10k-20k RK4 range loops from `29.2s` timeout to `1.16s` (`0` errors).
  - Checked worksheet `base_env`/`le` before built-in `pi`/`e` constants inside fast-path compilers so user variables named `e` (e.g., elementary charge `1.602176634e-19`) are never shadowed.
  - Raised `_matrix_to_text` / `_matrix_to_latex` preview truncation thresholds to `25,000` elements while preserving full `result.value`.
- **PRNG Distributions, Matrix Optimization & Diagnostics (`PR #267`):**
  - Added `rpois` and `rexp` (rate parameterization) and wired all `r*` random distribution generators to the worksheet's stateful `Seed` RNG (`openmath/engine/builtins_mathcad.py`).
  - Added 1D/2D matrix guess support to `Maximize` / `Minimize` (`openmath/engine/builtins_mathcad.py`).
  - Improved subscript diagnostics when indexing an undefined variable matching a Pint unit name (`Undefined variable or unit: '<name>'`, `openmath/engine/evaluator.py`).
- **Pre-Release Security, CoW, Quadrature & PRNG Hardening:**
  - Hardened `_OWNED_ARRS` copy-on-write tracking with `weakref` lifecycle cleanup, CPython reference-count alias detection, and per-call program isolation so conditional (`if`), nested 2D (`M[0, 0] ← A`), and cross-function (`f(A)`) array aliases never mutate shared buffers or leak stale `id()` entries (`openmath/engine/program.py`).
  - Enforced IEEE-754 `float` evaluation, dunder/keyword identifier guards, bounded composition depth, huge-exponent DoS guards (`2 ** 10**9`), and user-function override precedence (`sin`, `log`) across fast AST compilers and range loops (`openmath/engine/evaluator.py`).
  - Upgraded `_om_prog_integrate` fallback to priority adaptive `GL8` bisection for step/singular/oscillatory integrands, unwrapped `(1, 1)` NumPy 2.x quadratic-form outputs in `Maximize`/`Minimize`, wired `runif` to stateful `Seed`, and excluded all `r*` PRNG calls from function memoization and range vectorization.
- **Verification & Manifest Sync:**
  - Added 15 targeted regression and security audit tests (`tests/test_veha49_parity_v093.py`, `tests/test_veha50_audit_v093.py`); **954** `pytest` checks (including **500/500** Verification Book and **40/40** examples) and **64/64** Playwright E2E green.
  - Full 3,102-file real-world corpus improved to **`45,390 / 47,100 (96.37%)`** (`+42` matched vs `v0.9.2`), **`1,936` exact-100% files** (`+7`), **`0` timeouts** (`PRIOR_1923: 96.90%`, `NIGHT_NEW_1179: 95.17%`).
  - Offline Prime 10 reference verification improved to **`21,863 / 21,944 (99.63%)`** (**`99.67%`** excl. `Seed()`/`time()`).
  - Synchronized version `0.9.2 -> 0.9.3` across all project manifests, `Cargo.lock`, UI badges, OpenAPI, docs, and README benchmarks.

## [0.9.2] - 2026-12-30

### Systemic Mathcad Parity Fixes & Documentation Sync

- **Systemic Engine, Parser & Units Fixes (`PR #264`):**
  - Preserved indexed LHS expressions (`x[i + 1]`, `M[m, n]`, `M.a[i, j] -> M_dot_a[i, j]`) inside `<ml:id>` when sanitizing Mathcad variable identifiers (`openmath/mcdx/reader.py`).
  - Applied Mathcad multiplication semantics (dot product for column vectors `(n, 1)` and matrix multiplication for compatible matrices) in `mproduct` while keeping 1D range-broadcast slices elementwise (`openmath/engine/evaluator.py`), closing remaining `mproduct` mismatches against Prime 10 (`rel_err <= 1.9e-13`).
  - Made `rnd(x)` stateful and reproducible via `Seed(x)` (`openmath/engine/builtins_mathcad.py`) and bypassed the constant-folding vectorized range fast path whenever PRNG functions appear on the RHS (`openmath/engine/evaluator.py`).
  - Aligned `yr` with the PTC Mathcad / NIST tropical year (`365.24219878125 * day = 31556925.9747 s`, `openmath/units.py`).
  - Rewrote inline `on_error(expr, fallback)` calls (with arbitrary nested parentheses) inside programs into lazy `__om_try__` lambdas (`openmath/engine/program.py`).
  - Stripped optional named constraint labels (`y1 := lhs = rhs`) inside solve blocks (`openmath/engine/solver.py`).
- **Verification & Manifest Sync:**
  - Added 7 targeted regression tests (`tests/test_veha47_systemic_parity.py`); **934** `pytest` checks (including **500/500** Verification Book and **40/40** examples) and **64/64** Playwright E2E green.
  - Against the materialized Prime 10 reference archive (`2,931/2,931` opened, `2,827` `result.xml`), deterministic parity improved from `21,857 / 21,944 (99.60%)` to **`21,861 / 21,944 (99.62%)`** (**`99.66%`** excl. `Seed()`/`time()`), with **105/105** CAS and **15/15** Chart Component parity verified in `v0.9.1`.
  - Synchronized version `0.9.1 -> 0.9.2` across all project manifests, UI, packaging, OpenAPI, docs, and README benchmarks.

## [0.9.1] - 2026-12-30

### Prime 10 Full-Corpus Parity & Engine Precision

- **Full-Corpus Live Prime 10 Verification & Symbolic CAS/Chart Parity (`PR #257`–`#262`):**
  - Verified **105/105 (100.00%)** new symbolic CAS transforms/modifiers (`laplace`, `invlaplace`, `fourier`, `invfourier`, `ztrans`, `invztrans`, `assume`, `parfrac`, `collect`, `coeffs`, `rewrite`, symbolic matrices) and **15/15 (100.00%)** Chart Component sheets (Polar, Y2, Quiver, Boxplot, Log-Log, custom series styles) 1-to-1 against live PTC Mathcad Prime 10.
  - Fixed native `.mcdx` serialization of `<ml:lowerBound>` / `<ml:upperBound>` on `summation`/`mproduct`, Prime 10 `<ws:traceStyle symbol>` enum normalization (`square -> rectangle`, `triangle -> filledTriangle`), explicit `__om_unit__("...")` unit tags, `<ml:globalDefine>` with variable pre-scan, `if_cond -> if`, bare `g` constant vs numeric gram, non-contextual LHS variable defines, and monotonic region `top` ordering (`openmath/mcdx/writer.py`, `openmath/mcdx/reader.py`).
  - Verified **2,931 / 2,931 (100.00%)** real-world `.mcdx`/`.xmcd` worksheets in live PTC Mathcad Prime 10 (**0** open failures, **2,827** verified `result.xml` reference archives, **99.60%** deterministic parity `<= 1e-6`, **99.64%** excluding `Seed()`/`time()`).
- **Engine & Physical Units Improvements (`PR #258`–`#262`):**
  - Relative imaginary-noise snapping in `_snap_zero_imag` preserving sub-`1e-13` phasors, scalar-by-square-matrix inversion (`scalar / M -> scalar * inv(M)`), infinite-bound `summation`/`mproduct`, native `limit()`, and complex-safe `diff()`.
  - Short-circuit lazy `if_cond(cond, a, b)`, 2-argument linear-regression `stderr(vx, vy)` alongside 1-argument `stderr(v)`, and complex-safe `norm*`/`cond*`/`rank`/`min`/`max`.
  - Added SI/EM units (`T`, `mT`, `uT`, `nT`, `S`, `mS`, `uS`, `nH`, `mWb`, `Bq`, `Gy`, `Sv`, `year`, `in_v` inch alias), `standard_gravity` (`g_0`) preservation for `result_unit="g"` on acceleration, dimensionless Pint `Quantity` range indexing in 1D/2D assignments, bare contextual `g -> g_0` remap in `.mcdx`, and context-aware `GL32` / `scipy.integrate.quad` precision (`<= 1e-8` on endpoint singularities with fast loop/root budget fallback).
  - Real-world 3,102-file cached corpus improved to **96.33%** raw clean (`45,326 / 47,052`, **1,919** exact-100% sheets, **0** timeouts; **~97.97%** on computable deterministic formulas) with **500/500** Verification Book (`0.0252%`), **40/40** examples, **927/927** pytest, and **64/64** Playwright E2E.

## [0.9.0] - 2026-12-30

### Pre-1.0 Release Candidate

- **Release Candidate Milestone (`0.9.x` Pre-1.0 RC):**
  - Promoted OpenMath Studio to the pre-1.0 Release Candidate series (`v0.9.0`) after full completion of the `0.8.x` engineering parity waves (`v0.8.0`–`v0.8.4`) and independent security, packaging, and UI readiness audit (`PR #254`, `PR #255`).
  - Synchronized version manifests across Python (`pyproject.toml`, `openmath/__init__.py`), Web UI (`web/package.json`, `App.tsx`, `api.ts`, `DoctorModal.tsx`), Tauri Desktop (`Cargo.toml`, `Cargo.lock`, `tauri.conf.json`), Docker (`Dockerfile`), Windows NSIS/WiX & Linux `.deb`/`AppImage` packaging, OpenAPI (`docs/OPENAPI.json`), and documentation (`README.md`, `FUNCTION_REFERENCE.md`, `VERIFICATION_BOOK.md`, `PERFORMANCE.md`).
  - Consolidated release-candidate quality baseline: **500/500** Verification Book (`max_rel_error = 0.0252% <= 0.05%`), **45** engineering domains / **235** canonical functions, **40** shipped examples, **28** MCP tools, hardened AST/WASM/XML/WebSocket sandboxes, lossless `.mcdx` `Protect Area` (AES-256-GCM) and chart vector SVG/DOCX exports, **64/64** Playwright E2E, verified sterile frozen PyInstaller backend, `0%` GPL/AGPL.

## [0.8.4] - 2026-12-30

### Added & Improved

- **Full Symbolic CAS Parity (`PR #250`):**
  - Added symbolic angular-frequency Fourier (`fourier`/`invfourier`, `fourier_transform`/`inv_fourier_transform`) and unilateral Z-transforms (`ztrans`/`invztrans`, `z_transform`/`inv_z_transform`) alongside enhanced Laplace transforms (`laplace`/`invlaplace`) in `openmath/engine/symbolic_transforms.py`.
  - Implemented genuine SymPy assumptions for `assume` (`x>0`, `x<0`, `real`, `positive`, `negative`, `integer`, `nonzero`), `parfrac`, `collect`, `coeffs`, `rewrite` (`exp`/`sin`/`cos`/`tan`/`ln`/`sinh`/`cosh`/`sincos`), full modifier chaining (e.g. `simplify, assume, x>0, float, 4`, `parfrac, s, invlaplace, s, t`), and symbolic matrices (`det`, `inv`, `eigenvals`, `transpose`, `trace`) preserving parameters and Pint physical units.
  - Added `POST /api/symbolic`, the 28th MCP tool `math_symbolic`, and the compact `CAS ▾` selector + Shift-click modifier chaining in Studio UI v6 (`MathRegionCard.tsx`, `FunctionCatalogDropdown.tsx`).
- **Chart Component & Lossless `.mcdx` Plots (`PR #251`):**
  - Added Tukey `boxplot` (`Q1..Q3`, median, `1.5*IQR` whiskers, mean cross, outlier detection, Pint units) and per-series `plot_series_styles` (custom curve labels, hex colors, line dashes, widths, and `circle`/`square`/`triangle` markers) across 2D XY (Y1 + Y2), Log-Log decade grids, Polar, Quiver, Histogram, vector PDF, and Studio UI v6.
  - Achieved full lossless `.mcdx` round-trip of all plot settings and native `<ws:traceStyle>` attributes while staying XSD-valid.
  - Upgraded OMML DOCX export (`docx_exporter.py`) to embed native vector SVG charts (`word/media/plot_N.svg` + OOXML `<asvg:svgBlip>`) alongside PNG fallback with Word 365 compatibility and `shd=0`.
- **Verification Book 500/500 + Sparse FEM & Large-Sheet Speedup (`PR #252`):**
  - Doubled `openmath verify-benchmarks` from **250 to 500** analytical & standards benchmarks (**500/500 PASS**, `max_rel_error_pct = 0.0252% <= 0.05%`) covering SP 16.13330, SP 63.13330, SP 20.13330, GOST 21354, GOST 34233, Control Theory (Bode/Phase/Nyquist/Root Locus), and live IAPWS-IF97 thermodynamic cycles.
  - Optimized `IncrementalEvaluator` (`incremental.py`) with O(N) pointer-reuse fast path: **2,000 Pint formulas across 67 A4 pages** recalculate incrementally in **`6.1 ms`** (`< 15 ms` target, `384×` speedup over full pass).
  - Accelerated 2D/3D FEM assembly and sparse solves (`scipy.sparse` COO->CSC + `spsolve` in `fem_plate_2d.py` Q8, `fem_frame_modal.py`, `fem_structural.py`).

### Security, Packaging & Release Readiness (`PR #254`, `PR #255`)

- **Sandbox & Input Hardening (`PR #254`):**
  - Added strict AST whitelist validation (`safe_sympify`) ahead of all symbolic CAS parsing (`symbolic_advanced.py`, `symbolic_transforms.py`, `evaluator.py`, `POST /api/symbolic`, MCP `math_symbolic`), blocking attribute/lambda/comprehension/builtin evaluation and huge constant exponents.
  - Hardened Python `Program` (`program.py`: blocked generator `gi_frame` access and NumPy file-I/O/pickle/ctypes attributes via `_SafeNumpyProxy`), `Controls` (`controls.py`: blocked private `control_var`, oversized sequence repetitions, and chained huge integer powers), and `UserEFI` WASM binary decoder (`user_efi.py`: capped `.wasm` binary size, section counts, and per-function local declarations `<= 4096`).
  - Enforced entity-free/network-free `lxml.etree.XMLParser` across `.xlsx`, `.sm`, and `.mcdx` readers/validators, capped Excel cell ranges (`<= 250k`) and uncompressed `.xlsx` size (`<= 64 MiB`), guarded PNG/BMP/PNM decoders against oversized image headers, sanitized custom `plot_series_styles` SVG colors/dashes, preserved `Area.id` across `.mcdx` round-trip so AES-256-GCM `Protect Area` unlocks losslessly after export/re-import, escaped `--` in `.mcdx` XML comments, enforced `excel_sandbox_context` on WebSocket live sessions, and confined `/api/test/run` and SPA static paths.
- **Standalone Windows & Linux Packaging Audit (`PR #255`):**
  - Declared explicit `pillow>=10.0.0` and `websockets>=12.0` runtime dependencies in `pyproject.toml` and updated `THIRD_PARTY_NOTICES.md` (`0%` GPL/AGPL).
  - Updated PyInstaller frozen bundle definitions (`release-desktop.yml`, `build_windows_portable.ps1`, `build_linux_bundle.sh`) to include `schemas/omath.schema.json`, `uvicorn` WebSocket protocols (`websockets`), `cryptography` (`_cffi_backend`), `python-multipart`, and `PIL`, plus `sys._MEIPASS` resolution in `template_gallery.py`, `cli.py`, and `mcp_server.py`.
  - Refined `MathRegionCard` inspector layout so the symbolic modifier strip stays single-row with right-aligned `Код` / `2D WYSIWYG` toggle and `CAS ▾` grouping, and synchronized `README.md` (RU + EN) and `docs/CLI_AND_API_REFERENCE.md` for `v0.8.4`.

## [0.8.3] - 2026-12-30

### Added & Improved

- **Solve Block & Mathcad Engine Parity Wave (`PR #246`, `PR #247`, `PR #248`):**
  - Native 1st- and 2nd-order ODE Solve Block solver (`_execute_odesolve_block` with `RK45`/`Radau` fallback, Pint unit propagation, and dense callable solutions) plus `<solveblock>` parsing for `odesolve`/`pdesolve`/`minerr` (`PR #246`).
  - 2D tensor-product bicubic splines (`cspline`/`lspline`/`pspline` + `interp` with 2-element `[x, y]` query vectors via `RectBivariateSpline`) and full 3-parameter Mathcad regression family (`lgsfit`, `sinfit`, optional guess vector `vg` for `pwrfit` and `logfit`) (`PR #247`).
  - Complex-safe `pint.Quantity` arrays/matrices across 1D/2D range assignments, `_matrix_fn`, `_vectorize_apply`, `_stack_or_augment`, and text/LaTeX formatters; complex-valued definite numerical integration (`integrate` over `Re`/`Im` + complex Gauss-Legendre 16/32) (`PR #247`).
  - Parallel `<ml:matrix><ml:localDefine>` assignments inside `<ml:program>` (including simultaneous swaps), trailing `for`/`while` + `if/assign/break` return propagation, inline `.xmcd` `<ml:program>` with `<ml:ifThen>`/`<ml:otherwise>`, constant `e_const` isolation, complex-safe `acos`/`asin`, bare degree symbol (`°` -> `deg`), and leading-zero `<ml:real>` normalization (`PR #246`, `PR #247`).
  - Fixed per-constraint normalization scales (`_probe_constraint_scales`) and balanced outer-parenthesis stripping `(lhs = rhs)` in `solver.py`, parenthesized LHS indexed assignment `(arr)[i] := ...`, stateful `Seed(n)`, and live `time(0)` (`PR #247`, `PR #248`).
- **Live PTC Mathcad Prime 10.0.0.0 Exporter Parity (`PR #248`):**
  - Native `labels="SYSTEM"` for built-in Mathcad system variables (`ORIGIN`, `TOL`, `CTOL`, `PRNPRECISION`, `PRNCOLWIDTH`), explicit non-contextual `labels="VARIABLE"` for user variables shadowing constants/units (`e`, `N`, `α`, `g`, `m`), `<ml:placeholder/>` for 0-argument template calls (`tan()`), and `<ml:apply><ml:indexer/>` on LHS for `X[i] := ...`.
- **Fresh Studio UI v6 Showcase & Bilingual Overview (`PR #249`):**
  - Updated `1440x900` UI v6 screenshots in `docs/images/` showcasing `ExcelComponent` + interactive `Controls`, `Wavelets/DSP` + `Image Processing`, `Dark Mica` 3D plate deflection, and `GOST 2.104` RC beam layout (`v0.8.3`).

## [0.8.2] - 2026-12-30

### Fixed & Improved

- **Mathcad Engine & Corpus Parity Wave (`PR #240`, `PR #241`, `PR #242`, `PR #243`, `PR #244`):**
  - Inline `<ml:tryCatch>` / `on error` parsing in `.xmcd`/`.mcdx` readers with lazy `on_error` evaluation, extended SI electromagnetic and thermal/molar units (`C`/`mC`/`uC`/`nC`/`pC`/`Кл`/`Тл`/`См`/`keV`/`MeV`/`GeV`/`моль`/`кмоль`/`ммоль`/`мкмоль`/`кал`/`ккал`), `mrange` expansion to 200k points, and complex range buffer preservation (`PR #240`).
  - Loop-variable tracking in cumulative quadrature cache (`_om_quad_loop_vars`), native Prime 10-compatible `.mcdx` export for interactive `control` regions (preserving lossless round-trip), and elementwise vector fallback for 1-arg user functions containing `root`/`integrate`/`summation` (`PR #241`).
  - Complex-safe `log`, `ln`, hyperbolic and inverse trigonometric functions (including out-of-domain real inputs and `ndarray`s), negligible imaginary-part snapping on binary arithmetic, Mathcad `rows(scalar) == 0` / `cols(scalar) == 0` semantics, variadic `mean`/`stdev`/`Stdev`, parenthesized symbolic evaluation `(expr -> mod)`, `Minimize`/`Maximize` trailing-argument handling, default `0` initialization for Mathcad program scalar locals, vectorized 1D range `summation`, and single-compile range program targets (`PR #242`).
  - Complex phasor exponents with dimensionless angle units (`e**(1j * 259 * deg)`), complex imaginary-part preservation in object-array packing and matrix multiplication, and 1D range-vector indices in 2D matrix subscripting (`M[k, col]`) (`PR #243`).
  - `O(n)` prefix-sum fast path for `T[i] := summation(f(j), j, lo, i)`, vectorized range-variable evaluation tables (up to 105x speedup), 4.0 s iteration budget in `Minerr` solve blocks, and worksheet deadline enforcement in plot rendering (`PR #244`).

## [0.8.1] - 2026-12-30

### Added

- **Live Inline ExcelComponent on A4 Sheet (`PR #236`):** editable formula grid directly inside Studio UI v6 (`fx Excel` mode with `A/B/C` column letters, row indices, formula bar, live evaluated cell preview, input/output variable bindings with Pint unit conversion), expanded formula engine (`SUM`, `AVERAGE`, `MIN`, `MAX`, `IF`, `VLOOKUP`/`ВПР`, `HLOOKUP`/`ГПР`, `INDEX`/`ИНДЕКС`, `MATCH`/`ПОИСКПОЗ`, `COUNT`/`COUNTA`, `IFERROR`, `SUMIF`, `COUNTIF`), 2-way `.xlsx` import/export REST endpoints (`/api/excel-component/export-xlsx`, `/api/excel-component/import-xlsx`), and lossless XSD-valid `.mcdx` round-trip.
- **Interactive Worksheet Controls (`PR #237`):** new `control` region kind (`Slider`, `Checkbox`, `ComboBox`, `Button`, `TextBox`) with a strict AST-whitelisted sandbox script handler (`openmath/engine/controls.py`, reactive recalculation `< 16 ms`), full `.omath` and `.mcdx` serialization, Live Session API + WebSocket/SSE triggers (`POST /api/controls/trigger`, `POST /api/sessions/{session_id}/controls/{region_id}/trigger`), MCP tool `session_trigger_control`, and Playwright E2E coverage (`W54`).
- **Image Processing, Wavelets/DSP & Sandboxed WASM UserEFI (`PR #238`):**
  - `openmath/engine/image_processing.py` (Apache-2.0): pure built-in BMP/PNG/PPM/PGM codecs (`READRGB`, `WRITERGB`, `READBMP`, `WRITEBMP`) with strict sandbox path checks, `rgb_to_gray`, `convol2d`, `median2d` + 2-arg `median(img, k)`, `gaussian_blur`, `sobel`, `canny`, `fft2d`/`ifft2d`, `dct2d`/`idct2d`, and `threshold_otsu`.
  - `openmath/engine/wavelets_dsp.py` (Apache-2.0): orthonormal `dwt`/`idwt` (`haar`, `db2`, `db4`, `db6`, `sym4` with `wave`/`iwave` aliases), windowed-sinc `fir`/`fir_coeffs`, direct `iir`, SOS zero-phase `butter` and `cheby` (Type I/II), and Welch `psd` with Pint unit support.
  - `openmath/engine/user_efi.py` (Apache-2.0): pure WebAssembly 1.0 sandboxed interpreter with instruction fuel limit, call depth cap, 1 MiB memory cap, zero host imports, native `.dll`/`.so` blocking, automatic Pint unit conversion, C99/Rust WASM SDK scaffolding (`efi_c_header`, `efi_rust_template`), REST API (`/api/efi/*`), and MCP tool `efi_registry` (27 MCP tools total; 45 handbook domains, 235 functions).

## [0.8.0] - 2026-12-29

### Added

- **Protect Area Cryptography (AES-256-GCM + PBKDF2-HMAC-SHA256, 200k iterations, `PR #233`):** new `openmath/area_crypto.py`, REST endpoints `POST /api/area/lock` and `POST /api/area/unlock` (HTTP 403 on wrong password), full `.omath` and XSD-valid `.mcdx` round-trip, Mathcad 15 `<confidentialArea>` metadata extraction, and native Win11 Fluent lock/unlock controls on `AreaRegionCard` in Studio UI v6.
- **Stateful Live Session API + WebSocket/SSE + 7 MCP Tools (`PR #234`):** thread-safe `openmath/sessions.py` registry with undo/redo stacks (50 steps), REST `/api/sessions/*` CRUD, Server-Sent Events (`GET /api/sessions/{id}/events`), bidirectional WebSocket (`WS /api/sessions/{id}/ws`), automatic Studio UI live synchronization via `?session=<id>`, and 7 new MCP tools (`session_create`, `session_list`, `session_get`, `session_upsert_region`, `session_delete_region`, `session_evaluate`, `session_delete` — 25 MCP tools total).
- **Clean-Room Thermodynamic & EFI Compatibility (`openmath/engine/extensions_compat.py`, `PR #233`):** public NIST Chemistry WebBook / ASHRAE 34 refrigerant reference constants (`name_i`, `μ_i`, `T_tp_i`, `T_nb_i`, `T_c_i`, `p_c_i`, `ρ_c_i`, `z_c_i`, `acf_i`, `dip_i`, `R_i`, `x_kg`, `x_mol`, `rfp_set_fluids`) and pure math/string EFI helpers with zero third-party DLLs.

### Fixed

- **167/167 Prime 10 `.xmcd -> .mcdx` Converter Parity (`PR #232`):** eliminated all `Open returned null` failures caused by empty `<ml:sequence/>` in `<solveblock>`, added native `odesolve`/`pdesolve` solve modes, top-level relational constraint splitting (preserving nested `=` inside `solve(...)`), and exact rational fractional unit powers (`m^(2/3)`) across Pint formatting, parsing, and `<u:unitMonomial>` export (`167/167` opened, `879/879 = 100.00%` deterministic values `<= 1e-6`, `EX40 40/40`, `VB250 250/250`).
- **Real-World 1,923-Sheet Corpus Parity & Speed (`PR #233`):** native Mathcad cubic spline coefficient vectors `[type, 3, 1, S''(x_0), ...]` in `cspline`/`lspline`/`pspline` + `interp`, deterministic complex root ordering in `polyroots`, Mathcad 15 `Given...Find` positioning at `solver_region` coordinates, complex residual handling in `solver.py`, additive 2-eval Simpson cumulative-integral fast-path in range loops, and pure lexical memoization for scalar user functions (`10-15x` speedup; `xmcd_expanded_853` reached `97.26%`, aggregate `ALL_1923` reached `96.39%` with `1,150` exact-100% files and `0` timeouts).

## [0.7.10] - 2026-12-29

### Added

- **BVP Shooting Solvers (`sbval`, `bvalfit`):** Mathcad-compatible single-point and two-point shooting boundary-value ODE solvers (`DOP853`/`Radau` + `root`/`least_squares`) with Pint physical unit support (`<= 1e-6` vs closed-form analytical solutions).
- **2D PDE Solvers (`pdesolve_poisson_2d`, `pdesolve_heat_2d`, `pdesolve_2d`):** sparse LU elliptic Poisson/Laplace solver with Dirichlet/Neumann BCs and sparse MOL+BDF 2D transient heat conduction solver with Pint units (`< 0.3%` / `< 0.5%` vs analytical Fourier series).
- **Quadratic 8-Node (Q8) 2D Elasticity & Thermal FEM:** added `fem_rect_mesh_q8`, `fem_nafems_le1_mesh_q8`, `fem_plane_stress_q8` (3x3 Gauss integration, curved quadratic-edge normal pressure, superconvergent 2x2 Barlow nodal stress recovery), and `fem_thermal_2d_q8` (Robin convection), verified against NAFEMS LE1 (`0.225%`), Timoshenko cantilever beam (`0.286%` deflection, `0.000%` bending stress), and NAFEMS T4 (`0.154%`).
- **Stiff ODE & Solve Block Enhancements:** added `stiffb`/`Stiffb`/`stiffr`/`Stiffr` aliases, per-component heterogeneous Pint unit propagation in `ode_solve_ivp`/`radau`/`bdf`/`Odesolve`, full `Minerr` solve-block mode (`trf` nonlinear least squares + Powell fallback), and improved unit-normalized feasibility checks in constrained `Minimize`/`Maximize`.

### Fixed

- **Native Mathcad Prime 10 `.mcdx` Export Parity (`PR #228`):** integer `region-id` + `<FlowDocument>` in `header.xml`, native `<plot><xyPlot>` with `scale-type="logarithmic"` and positive log bounds (plus lossless reader round-trip), Prime 10 constant/unit mapping (`pi -> π`, `g -> gm`, `rpm -> 1/min`), native `<ml:integral>/<ml:summation>/<ml:product>` `boundVars`, and arbitrary fractional/negative Unicode superscript unit parsing (`MPa·m⁰⋅⁵`). Verified 40/40 built-in examples (371/371 formulas `<= 1e-6`) and 250/250 Verification Book sheets (172/172 standard formulas `<= 1e-6`, `0` mismatches).
- **Real-World `.mcdx`/`.xmcd` Corpus Parity (`PR #229`):** zero-magnitude Pint Quantity absorption in trig/exp/pow/Add/Sub, `%` / `0.01` numeric `unitOverride` scaling, inline math inside Mathcad 15 `<text><p><region><math>`, `<confidentialArea>` and `<ml:limit>` parsing, 2D range-indexed `program_target` with dynamic `ORIGIN`, complex matrix `det`/`inv`/`lsolve`, relative small-step `mrange`, `Angstrom`/`pci`/`kci` units and `μ_0`/`ε_0`/`c_0` constants, parametric Solve Block argument guesses, and TRF least squares for overdetermined equality systems (`1 923` real worksheets, `0` timeouts, `95.92%` clean / `96.29%` on expanded `.xmcd`).

## [0.7.9] - 2026-12-29

### Added

- Surface charts show three gridded planes, labeled ticks, a Viridis color scale and optional projected contours. Drag to rotate and hover to inspect a mesh node.
- XY plots support sampled extrema labels, minor grid lines and a light fill to the zero baseline for a single linear series. Existing worksheets open with both new options disabled.

### Changed

- Studio UI v6 aligns the File tab and ribbon captions, typesets operator previews and shows Greek letter shortcuts. The dark workspace keeps the A4 page white.
- The GOST handbook aligns properties with units and groups the two insertion actions. Worksheet tables align numeric cells to the right. Calculation areas reserve space for the print control.
- The beam and plate examples now sample the center of each span. XY cursor readouts use the actual SVG plot bounds.

## [0.7.8] - 2026-12-29

### Changed

- Studio UI v5 aligns ribbon icons and commands across seven tabs. The title bar shows the running version and the saved light or dark theme.
- The graphite workspace includes rulers, dialogs and palettes. A4 paper and GOST 2.104 title blocks retain their print colors.
- The GOST handbook groups sections, fits, threads and materials in a searchable parameter table. Calculation areas have compact collapse and print controls.
- Symbolic modifiers, matrix and table focus indicators, and plot readouts use the same desktop control styles.

## [0.7.7] - 2026-12-28

### Added
- **Bessel, Airy & Mathcad Predicate Built-ins (`PR #224`):** added 22 standard Mathcad Bessel and Airy functions (`J0`, `J1`, `Jn`, `Y0`, `Y1`, `Yn`, `I0`, `I1`, `In`, `K0`, `K1`, `Kn`, `j0`, `j1`, `y0`, `y1`, `i0`, `i1`, `k0`, `k1`, `Ai`, `Bi`), type predicates (`IsNaN`, `IsScalar`, `IsArray`, `IsString`), `trace`, `_deg_C`/`_deg_F`, metric `tonf` (`tf`) unit alias, and `PropsSI(..., "T", T, "Q", 0|1, "Water")` IAPWS-IF97 saturation lookup by temperature; regenerated `docs/FUNCTION_REFERENCE.md` (42 domains, 204 functions).
- **Native PTC Mathcad Prime 10 `.mcdx` Export Conformance (`PR #224`):** updated `openmath/mcdx/writer.py` and `reader.py` to emit unprefixed default-namespace `<worksheet>`/`<header>`/`<footer>` XML, `xmlns:xsd` in `docProps/app.xml`, native `<Area IsCollapsed=...>` with lossless comment metadata recovery, and integer `region-id`s + `resultData` entries inside `<solveblock>`; verified 6/6 exported archetypes (beam with SI units, shaft torsion, matrices, collapsible `Area`, loop program, solve block) open, synchronize, and match 1-to-1 in live PTC Mathcad Prime 10.

### Fixed
- **Sub-Unit Float Precision, Fractional Compound Unit Powers & Zero Timeouts (`PR #224`):** preserved full float precision in `_format_value` for magnitudes in `(0, 1)`, normalized compound Pint quantities to base units with exact integer exponent snapping before fractional powers (e.g. `(m^-29)^(1/29) -> 1/m`), preserved callable functions during function-to-matrix range reassignment (`F[i, j] := F(x[i], y[j])`), and enforced worksheet time budgets in `matrix(r, c, fn)`, `CreateMesh`, `root`, `integrate`, and 1D/2D range loops (`0` timeouts across 2 265 unique real `.mcdx`/`.xmcd` worksheets and 8 000/8 000 differential oracle checks = 10 265 verified documents).
- **Mathcad 12–15 `.xmcd` Parser Parity (`PR #224`):** flattened regions nested directly inside collapsed/expanded `<area>` blocks with accurate vertical ordering, added sibling `<ml:otherwise>` program branch handling (`ifThen` + `otherwise`), `apply(pow(fn, exp), x)` (`cos^2(x)`, `tan^-1(x) -> atan(x)`), `<ml:mixed>` fractions, `<ml:vectorSum/>`, infix operator ids, postfix `°C`/`°F`, Greek glyph variant normalization (`ϕ->φ`, `ϵ->ε`, `ϑ->θ`, etc.), bare `in -> inch`, and standard gravity fallback `g -> g_0` (260-file `.xmcd` corpus `96.82% -> 97.18%`; 853-file expanded `.xmcd` corpus `66.70% -> 92.47%`, `0` timeouts).

## [0.7.6] - 2026-12-28

### Added
- **Windows NSIS `.exe` Installer in Release Workflow (`PR #221`):** upgraded `packaging/windows/openmath_installer.nsi` (NSIS Modern UI 2, Unicode, per-user HKCU, `/S` silent install) to package `OpenMath Desktop.exe` + `openmath-backend` with `.omath`/`.omath.json`/`.mcdx`/`.xmcd` double-click associations, Start Menu/Desktop shortcuts, and clean uninstallation; wired `makensis` build of `OpenMath-Setup-x64.exe` and dual-asset `SHA256SUMS.txt` into `.github/workflows/release-desktop.yml`.
- **Searchable GOST Engineering Handbooks in API & UI v4 (`PR #222`):** added `openmath/gost_handbook.py` and `GET /api/gost/handbook` / `GET /api/gost/fit`, expanded GOST 24705/8724 metric threads to full `M3..M64` coarse + 16 fine-pitch sizes, added GOST 8509 angles (`140x10..200x12`), steels (`12Х18Н10Т`, `30ХГСА`), GOST 4784 aluminum alloys (`gost_aluminum` / `алюминий`: `АД31`, `АМг2`, `АМг6`, `Д16Т`, `В95`), concrete `rho`/`nu`, and `gost_fit` alias; upgraded UI v4 «Сортамент ГОСТ ▾» to `GostHandbookDropdown` with live search, 4 flat tabs (`Прокат`, `Посадки`, `Резьбы`, `Материалы`), live Ø nominal recalculation (1..500 mm), and single/batch SI formula insertion.
- **High-Level `.mcdx` Exporter & Lossless Round-Trip Verification (`openmath/mcdx/exporter.py`):** added `export_mcdx(..., validate_xsd=True)` and `verify_mcdx_roundtrip(...)`, extended `writer.py` with 1D/2D matrix and complex cached results in `result.xml`, compound Pint unit monomials (`kN*m`, `cm^3`, `kg/m^3`), `Area` (`area_hide_on_export`, `area_collapsed`, `area_height_mm`), and full 2D/3D `plot` attributes with matching `reader.py` round-trip restoration.

### Fixed
- **Substitution LaTeX KaTeX Escaping (`PR #222`):** escaped underscores in function names (`iso286\_fit`) and string literals (`"S\_max"`) inside `_build_substitution_latex`.
- **1 070-File Corpus Parity Improvements (`+191` clean / `+87` all-cached matches, `0` timeouts):** preserved lexical scope of formal `<ml:function>` `boundVars` against constant shadowing (`c -> c_0`), fixed `<ml:limit>`/`<ml:leftLimit>`/`<ml:rightLimit>` XML translation, added Mathcad 15 `.xmcd` `<ml:ifThen>`/`<ml:ifOtherwise>` program parsing (`xmcd`: `96.45% -> 96.82%`), handled complex zero-imag numbers in `READFILE`/`WRITEFILE`, `_om_prog_add`, and 2D range assignments (`open_train`: `93.79% -> 94.50%`, `BLIND_WEB_179` all cached: `84.87% -> 87.25%`).

## [0.7.5] - 2026-12-28

### Added
- **Sandboxed File I/O (`PR #217`):** added `READFILE`, `WRITEFILE`, `READTEXT`, `WRITETEXT`, `READPRN`, `WRITEPRN`, and `APPENDPRN` guarded by `resolve_sandboxed_io_path` (including cross-platform backslash normalization and `.prn` extension support).
- **Native LaTeX Formatting for `.xmcd` Range & Vector Operators (`PR #219`):** added direct LaTeX rendering for `sum_vec`/`vectorSum` (`\sum`), `prod_vec` (`\prod`), and `mrange(a, b[, s])` (`a \ldots b`).

### Fixed
- **Zero Timeouts Across 1 070-File `.mcdx`/`.xmcd` Corpus (`PR #217`):** eliminated all `12` worksheet evaluation timeouts via vectorized chained comparisons and `_VECTORIZE_MODE` propagation in user functions, vectorized NumPy fast-paths for large non-recurrent 1D range assignments and array indexing, 2-level Gauss-Legendre `integrate(...)` and separable BLAS Gram-matrix integration, AST-cached `diff(...)`, and non-extendable `_ACTIVE_DEADLINE` / `_WORKSHEET_HEAVY_DEADLINE` program budgets.
- **Symbolic, Matrix, FFT & Unicode Engine Parity (`PR #218`):** added symbolic 1D indexing (`T[1]`) and `ImmutableDenseMatrix` unpacking for user functions, symbolic `mproduct`/`summation` expansion with `lambdify` fast-paths, `local_ns` protection against `sympy.Q` shadowing, Mathcad-order `eigenvals`/`eigenvecs` sorting, distinct `CFFT`/`FFT` (`1/N`) vs `cfft`/`fft` (`1/sqrt(N)`) normalization, 1-column `hist` vs 2-column `histogram`, `vectorSum`/`pF` aliases, improper integral bounds (`±inf`), 2D `ndarray` multi-solution storage, Unicode-safe unit tokenization (e.g. Ukrainian/Cyrillic identifiers), complex dtype auto-promotion in programs, and one-sided boundary `_fderiv_fn`.
- **Imported `.mcdx`/`.xmcd` A4 Layout & Text Auto-Height (`PR #219`):** extended auto-width `isImportedMath` layout to `.xmcd`, clamped imported regions inside the right A4 margin with subtle horizontal scroll (`overflow-x: auto`) eliminating right-edge clipping and GOST 2.104 stamp collisions across heavy real-world sheets, and added `useLayoutEffect` auto-height sizing for `TextRegionCard`.

## [0.7.4] - 2026-12-28

### Added
- **Sandboxed Excel/CSV I/O & Keyboard Matrix/Table Editor (`PR #213`):** added `resolve_sandboxed_io_path`, `excel_sandbox_context`, `OPENMATH_DATA_ROOT`, and per-request HTTP sandbox middleware in `create_app()` guarding `READEXCEL`/`WRITEEXCEL`/`READCSV`/`WRITECSV` against path traversal, UNC paths, NUL bytes, and disallowed extensions; added Mathcad shorthand range syntax (`Sheet1!B2:D3`, `B2:D3`); bound `Ctrl+M` on canvas to open the Matrix Editor with `Tab`/arrow/`Enter`/`Ctrl+Enter` cell navigation and direct `Ctrl+V` Excel range paste with unit extraction in both matrices and tables.
- **Collapsible Areas with Print/Export Hide Option (`PR #214`):** added `Region.area_hide_on_export` so intermediate calculation sections can stay expanded on screen while remaining hidden in browser print, Report mode, GOST 2.104 PDF, OMML DOCX (`shd=0`, Word 365 compatible), and standalone HTML reports without breaking downstream dependencies.
- **Interactive Symbolic Modifiers, Plot Units & Large Matrix/Table A4 Pagination:** added on-sheet symbolic modifier buttons (`simplify`, `expand`, `factor`, `substitute`, `float`, `solve`) with Mathcad-style labeled arrow rendering (`\xrightarrow`), flat UI v4 Symbolic palette group, `float` precision rounding for `solve` lists/dicts, localized auto-detected units in 2D plot hover tooltips and 3D/contour `Ед. Z` inspector, and multi-page GOST 2.104/2.105 pagination for large tables and matrices (`> 10–12` rows) across PDF, DOCX (`<w:tblHeader/>`), and A4 layout.

## [0.7.3] - 2026-12-28

### Changed
- Studio UI v4 separates the document title from the ribbon, groups palette tools in collapsible sections and simplifies the examples gallery and dependency graph.
- A4 sheets have finer rulers and grid lines. Plot export controls appear on hover or keyboard focus.

### Fixed
- Comparison results stay inline with the expression. The 3D surface and its axis labels fit inside the plot.

## [0.7.2] - 2026-12-28

### Added
- **Studio UI v3 (Win11 Fluent / Mathcad Prime 10 Polish):** refined 2-level Ribbon (`31 px` tabs + `70 px` command bar) with live `v0.7.2` version badge, rounded tabs/buttons/menus (`4–6 px`), elevated modal and context-menu flyout surfaces (`8 px`, zero backdrop blur), custom SVG-chevron `<select>` and `<input type="checkbox">` controls, spacious left operator/unit palette cards, and subtle accent-bordered Solve / Program cards.
- **Native 2D Matrix Result Rendering (`\begin{bmatrix}`):** 2D numeric matrix evaluation results (`2×2` up to `8×8`) in `web/src/numberFormat.ts` now render directly as 2D bracketed KaTeX matrices alongside `matrix([[...]])` definitions on the worksheet canvas.
- **Studio Screenshot Showcase (`docs/images/`, `README.md`):** added `1440×900` screenshots covering beam calculation with 2D `M(x)` diagram and GOST 2.104 frame, 2D stiffness matrix with 3D plate deflection surface, interactive dependency graph, and the 40-sheet engineering examples gallery.

## [0.7.1] - 2026-12-28

### Added
- **Mathcad 12/13/14/15 `.xmcd` XML Importer (`openmath/xmcd/`):** pure `lxml` importer supporting metadata, `ORIGIN`, unit systems, `<region>` coordinates (`pt -> mm`) with `align-y` baseline ordering and negative-top clamping, nested `<area>`, `<text><p>`, `<ml:define>`/`<ml:globalDefine>`/`<ml:eval>`/`<ml:symEval>` (including `<ml:symEval>` inside `<ml:define>`), `<ml:provenance>` unwrapping (skipping `<comment>` and `<resultFormat>`), subscript attributes, hyphenated/percent identifiers, `<ml:bounds>` for `integral`/`summation`/`product`, `<ml:matrix>`, `<ml:program>`, flat `Given ... Find/Minimize/Maximize/Minerr` solve blocks (tolerating intermediate plots and inheriting prior guesses), `<u:unitMonomial>`, and cached `<ml:result>`.
- **API, CLI & Web UI Integration:** added `POST /api/import/xmcd`, `POST /api/inspect/xmcd`, CLI batch conversion for `.xmcd`, updated `docs/OPENAPI.json` and `docs/CLI_AND_API_REFERENCE.md`, and wired `.xmcd` file picker / drag-and-drop in the Web UI.

### Fixed
- **1D Vector Transpose Shape:** `transpose(v)` on a 1D column vector now returns a `(1, n)` row matrix matching Mathcad semantics, fixing `stack(transpose(matcol(...)), ...)` matrix construction.
- **Program Builtins:** added `trunc` / `Trunc` (worksheet + program blocks) and numerical central-difference `diff(body, var, at[, order])` inside program blocks.
- **Unicode User Functions:** updated user-function and symbolic-assignment identifier regexes in `evaluator.py` to full Unicode (`[^\W\d_]\w*`) so Cyrillic and Greek `ϕ` function names parse cleanly.
- **Mathcad 15 Physical Constants:** fallback mapping of bare undefined `c`/`ε0` to `c_0`/`eps_0` when not user-defined in the worksheet.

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
