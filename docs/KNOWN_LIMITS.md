# Known Limits & Pareto Engineering Policy

This document records the explicit compatibility boundaries of OpenMath relative to PTC Mathcad Prime `.mcdx` files and defines the Pareto engineering rule governing engine improvements.

## 1. Pareto Engineering Rule

Engine work on external `.mcdx` compatibility follows a strict **80/20 Pareto rule**:

1. Measure every failure on the open training corpus (`tools/corpus_benchmark.py`) before editing engine or reader code.
2. Prioritize failure categories by **number of real cached evaluations recovered per unit of engineering effort** (XML reader tags, Pint unit aliases/conversions, common built-in functions, matrix/vector semantics, Solve Blocks, and Mathcad programs).
3. **Time-box rule:** do not spend more than **35–45 minutes** chasing a single niche edge case or undocumented proprietary quirk. If a construct cannot be cleanly generalized within the budget, document it here with a deterministic fallback or clear diagnostic error and move to the next highest-impact Pareto category.
4. Keep the closed blind test split strictly untouched during development so parity gains are verified independently against unseen worksheets.

## 2. Hard Proprietary Boundaries (Non-Goals for Bit-Exact Matching)

The following PTC Mathcad Prime behaviors rely on undisclosed proprietary internals and are **not** targets for bit-exact numerical matching:

### 2.1 Proprietary Pseudo-Random Number Generator (PRNG)
- Functions: `rnorm`, `runif`, `rbinom`, `rpois`, `rexp`, `rgam`, `rbeta`, `rcauchy`, `rchisq`, `rf`, `rgeom`, `rlogis`, `rlnorm`, `rnbinom`, `rt`, `rweib`, `rnd`, and `seed`.
- PTC Mathcad Prime uses an undocumented internal PRNG stream. OpenMath implements statistically valid distributions via NumPy/SciPy (matching theoretical moments, quantiles, and PDF/CDF functions `d*`/`p*`/`q*`), but random sample realizations in `result.xml` will naturally differ from PTC's cached draws and propagate to any downstream calculations using those samples.

### 2.2 Proprietary `Spline2` / `Binterp` Knot-Selection Heuristics
- PTC Mathcad Prime's Data Analysis Extension `Spline2` uses proprietary adaptive knot placement and internal regularization heuristics that are not publicly specified.
- OpenMath provides a clean-room weighted least-squares B-spline fit (`openmath/engine/mathcad_interp.py`) with `Binterp` and `DWS`, which yields smooth, engineering-valid fits, though exact coefficient values may deviate from PTC's internal heuristic on noisy datasets.

### 2.3 Cached `define` Regions Without Live Evaluation (`result.xml` Snapshots)
- Some `.mcdx` worksheets attach a `resultRef` entry in `mathcad/result.xml` to assignment-only (`:=`) or stale regions whose displayed value was captured under a different worksheet state or external file dependency.
- OpenMath evaluates worksheets deterministically top-to-bottom, left-to-right from current definitions; `tools/corpus_benchmark.py` reports both aggregate parity and `eval_only` parity so assignment-cache artifacts are clearly separated from live evaluation mismatches.

### 2.4 External OS / COM / Proprietary Add-In Integrations & Unbundled External Files
- Worksheets depending on Windows COM automation objects, external `.dll` user-defined functions (such as NIST REFPROP `rp_*` / `REFPROP` or CoolProp `HAProp` external wrappers), proprietary PTC Creo/Windchill live links, external `<ws:include>` referenced `.mcdx` libraries, or local `READCSV`/`READEXCEL` data files absent from the `.mcdx` archive cannot reproduce cached external outputs without the original external binaries or files.

### 2.5 Partial Differential Equations (`Pdesolve`)
- OpenMath implements `Pdesolve` / `pdesolve` (`openmath/engine/pdesolve.py`) for 1D parabolic (first-order in time, e.g. heat/diffusion/advection-diffusion) and 1D hyperbolic (second-order in time, e.g. wave equation) PDEs with Dirichlet and Neumann boundary conditions via the Method of Lines (finite differences in space + `scipy.integrate.solve_ivp` in time) with full Pint unit propagation, returning a callable 2D-interpolated solution `u(x, t)`.
- Higher-dimensional (2D/3D) coupled PDE systems and implicit algebraic-differential boundary constraints remain outside the current 1D MOL solver scope.

## 3. Active Engineering Backlog Categories

Tracked by `tools/corpus_benchmark.py`:

| Category | Scope |
| --- | --- |
| `reader_xml_tags` | Unhandled `<ml:*>` / `<ws:*>` XML constructs, syntax translation edge cases |
| `pint_units` | Missing unit aliases, offset temperature units (`°C`/`°F`), display `unitOverride` scaling |
| `solve_block` | `Given`/`Find`/`Minimize`/`Maximize`/`Odesolve` multi-variable and unit-aware blocks |
| `programs` | Nested `if`/`else`/`for`/`while`/`break`/`continue`/`return`/`on error` and local mutation |
| `builtins` | Standard Mathcad mathematical, statistical, signal-processing, and matrix built-ins |
| `matrices_vectors` | `ORIGIN`-aware indexing, range variables, vectorization, column-major parsing |
| `symbolic` | Symbolic `->` modifiers (`simplify`, `expand`, `factor`, `solve`, `substitute`, `float`) |
| `prng_or_define_cache` | Documented proprietary PRNG/Spline2/cache boundaries (Section 2) |
| `cascading_dependency` | Downstream `NameError` caused by an upstream definition failure |
| `numeric_mismatch_other` | Remaining numerical discrepancies not explained by the categories above |

## 4. Baseline Tracking (Open Training Corpus)

| Wave | Corpus Split | Readable Files | Exact 100% Sheets | Matched / Total (All Cached) | Matched / Total (Excl. PRNG/Cache) | Top Pareto Focus |
| --- | --- | --- | --- | --- | --- | --- |
| W1 Baseline | `open_train` (74 sheets) | 73 / 74 (1 timeout) | 10 | 658 / 1652 (39.83%) | 658 / 1639 (40.15%) | Range-indexed assignments, Pint unit/variable disambiguation, missing `<ml:*>` tags, display unit conversion |
| W2 Pack 1 | `open_train` (74 sheets) | 74 / 74 (0 timeouts) | 26 | 1318 / 1695 (77.76%) | 1318 / 1680 (78.45%) | Identifier sanitization, explicit `UNIT` labels, partial `unitOverride` & coherent SI default, `<spec-table>`, `<excelComponent>`, `<tryCatch>`, auto-growing program arrays, vector norm/dot, heterogeneous `Quantity` matrix inverse, complex `sqrt(-1)` + range arrays |
| W3 Pack 2 | `open_train` (74 sheets; 68 self-contained) | 74 / 74 (0 timeouts) | 34 | 1370 / 1695 (80.83%) [self-contained: 1351 / 1500 = 90.07%] | 1370 / 1679 (81.60%) [self-contained: 1351 / 1485 = 90.98%] | Vectorized `if_cond`/`min`/`max`/comparisons, symbolic `solve`/`substitute`/`float`/SymPy reserved symbol guards, 1D/2D recurrent range assignments & 2D range eval, scalar `det`, direct `Minimize`/`Maximize`/`QR`/`FFT`/`regress`/`CreateMesh`, program matrix algebra & USCS unit system, derivative-free Solve Block fallback |
| W4 Final (`Pdesolve` + Pareto) | `open_train` (74 sheets; 68 self-contained) | 74 / 74 (0 timeouts) | 34 | 1376 / 1695 (81.18%) [self-contained: 1357 / 1500 = 90.47%] | 1376 / 1679 (81.95%) [self-contained: 1357 / 1485 = 91.38%] | 1D parabolic/hyperbolic `Pdesolve` (MOL + `solve_ivp` + Pint units), `rkfixed` RK4 ODE solver, `Φ`/`Heaviside` step function, local program lambdas (`f(x) ← expr`), unit-preserving self-named program arrays (`M(w)` -> `M[i] ← ...`) & `tonne` program constant |
| W11 Baseline (MCDX-220) | `open_train` (154 sheets; 132 self-contained) | 154 / 154 (0 timeouts) | 60 (59 self-contained) | 2070 / 3060 (67.65%) [self-contained: 2041 / 2612 = 78.14%] | 2070 / 2954 (70.07%) [self-contained: 2041 / 2511 = 81.28%] | Expanded corpus 106 -> 220 unique `.mcdx` from 50 public repos (154 open / 66 blind, W1 splits frozen); automated `self_contained` detector in `tools/corpus_benchmark.py` (`<reference>`, `READ*`, external DLL/COM); next Pareto focus: `cascading_dependency`, `builtins`, `numeric_mismatch_other`, `pint_units`, `programs` |
| W12 Pack 1 (MCDX-220) | `open_train` (154 sheets; 132 self-contained) | 154 / 154 (0 timeouts) | 60 (59 self-contained) | 2316 / 3060 (75.69%) [self-contained: 2268 / 2612 = 86.83%] | 2316 / 2938 (78.83%) [self-contained: 2268 / 2498 = 90.79%] | Fix implicit multiplication splitting mid-identifier digits (`k1EB`, `i12STAS`, `Vs1ϕ`), heterogeneous Pint-unit `lsolve`, `<ml:ComboBoxControl>`, collapsed `<Area>` ordering, inline `<ml:program>`/`<ml:localDefine>`, diagonal 2D range (`M[n,n]`), 1D `submatrix`, extended `scipy.stats` distributions (`beta`/`gamma`/`logis`/`geom`/`nbinom`/`hypergeom`/`weibull`/`cauchy`/`lnorm`), `mph`/`newton`/`20*min`, program `integrate` & chained Pint comparisons, wall-clock timeout guards in `program.py`/`solver.py` |
| W15 Pack 2 (MCDX-220 + Uncertainty) | `open_train` (154 sheets; 132 self-contained) | 154 / 154 (0 timeouts) | 61 (60 self-contained) | 2325 / 3060 (75.98%) [self-contained: 2277 / 2612 = 87.17%] | 2325 / 2938 (79.14%) [self-contained: 2277 / 2498 = 91.15%] | Monte Carlo & Tornado sensitivity module (`openmath/engine/uncertainty.py`), NFKC Greek symbol lookup in symbolic `solve`, overdetermined `lsolve` via `lstsq`, pre-parsed AST + wall-clock timeout guards across `quad`/`summation`/`mproduct`/1D-2D ranges/`rkadapt`/SymPy `simplify`+`solve` |
| W22 Baseline (MCDX-310) | `open_train` (217 sheets; 188 self-contained) | 216 / 217 (1 timeout) | 85 (84 self-contained) | 2923 / 3916 (74.64%) [self-contained: 2828 / 3341 = 84.65%] | 2923 / 3772 (77.49%) [self-contained: 2828 / 3207 = 88.18%] | Expanded corpus 220 -> 310 unique `.mcdx` from 51 public repos (217 open / 93 blind, W1+W11 splits frozen); W19 reader/eval speedup (`median_ms=65.7`, `p95_ms=1295.9`); W23 Pareto focus (self-contained excl. PRNG): `cascading_dependency` (148), `numeric_mismatch_other` (81), `programs` (57), `matrices_vectors` (29), `pint_units` (24), `builtins` (21) + 1 timeout |
| W23 Pack 1 (MCDX-310) | `open_train` (217 sheets; 189 self-contained) | 217 / 217 (0 timeouts) | 89 (88 self-contained) | 2984 / 3929 (75.95%) [self-contained: 2894 / 3360 = 86.13%] | 2984 / 3778 (78.98%) [self-contained: 2894 / 3219 = 89.90%] | Scalar 2D/1D indexed assignments preserving Pint units & float promotion, destructuring `matrix([[...]]) := expr`, array-safe `BoolOp`, `sec` time-unit disambiguation, Mathcad `root(expr, var, a?, b?)` special form, descending `eigenvals` sort matching `eigenvecs`, vector dot product + nested `Quantity` vectors + vectorized `summation`/`mproduct` in `program.py`, cumulative 5s plot budget & per-iteration program time guard (0 timeouts, +66 self-contained matched, 0 deterministic regressions); remaining tail: `cascading_dependency` on 625-integral Pint loops (`78a0`), Solve Block convergence edge cases, symbolic `substitute`/`explicit` |
| W25 Pack 2 (`mesh2d` + MCDX-310) | `open_train` (217 sheets; 189 self-contained) | 217 / 217 (0 timeouts) | 90 (89 self-contained) | 3009 / 3929 (76.58%) [self-contained: 2917 / 3360 = 86.82%] | 3009 / 3774 (79.73%) [self-contained: 2917 / 3215 = 90.73%] | 2D FEM `plot_type="mesh2d"` deformed CST SVG + von Mises stress map (`openmath/engine/plotting.py`, `examples/fem_plate_2d_von_mises.omath.json`); symbolic function definitions `f(x) := expr ->` registered as callables (`Heaviside`/`Piecewise`), infinite `summation`/`mproduct` (`inf` -> `oo`), Pint-unit preservation in `eigenvals`, 2D column-vector / `Quantity` flattening in `linterp`/`cspline`, complex `polyroots`, 3-arg `expfit(vx, vy, vg)`, `rnd(x)`, Mathcad-compatible `Grubbs`/`ThreeSigma` outlier matrices & 2D `trim`, program `matcol`/`matrow` slice assignments & local array shadowing guard, relative-tolerance Solve Block convergence, fast Pint-unit integration path (3009/3929, +25 matched, 0 deterministic regressions, 0 timeouts) |
| W28 Pack 3 (Laplace + MCDX-351) | `open_train` (246 sheets; 213 self-contained) | 246 / 246 (0 timeouts) | 109 (108 self-contained) | 3254 / 4230 (76.93%) [self-contained: 3150 / 3609 = 87.28%] | 3254 / 4070 (79.95%) [self-contained: 3150 / 3460 = 91.04%] | Expanded corpus 310 -> 351 unique `.mcdx` (246 open / 105 blind, W1+W11+W22 splits frozen); `openmath/engine/symbolic_transforms.py` (`laplace_transform`, `inv_laplace_transform`, `partial_fractions`, `solve_symbolic`); 4-point $O(h^4)$ central difference & arbitrary higher-order `diff(expr, x, x0, order)` resilient to nested differentiation `f1 -> f2 -> f3 -> f4`, sheet-level `matcol(M, k) := expr` / `matrow(M, k) := expr` range assignments, Mathcad-compatible `lu(M)` (`[P | L | U]` with $P M = L U$); +12 matched over MCDX-351 baseline (`90.69% -> 91.04%` self-contained excl. PRNG), 109 exact 100%, 0 timeouts, 0 deterministic regressions |
| W34 Pack 4 (Newmark + MCDX-351) | `open_train` (246 sheets; 213 self-contained) | 246 / 246 (0 timeouts) | 111 (110 self-contained) | 3301 / 4230 (78.04%) [self-contained: 3190 / 3609 = 88.39%] | 3301 / 4076 (80.99%) [self-contained: 3190 / 3464 = 92.09%] | Structural dynamics (`openmath/engine/fem_dynamics_newmark.py`: `rayleigh_damping`, `newmark_beta_sdof`, `newmark_beta_mdof`); case-insensitive `<ml:elseif>`/`<ml:alsoif>` handling in `mcdx/reader.py` (with trailing `else` guard), subscript vs plain identifier disambiguation (`M0` vs `M<Subscript>0`), Pint-preserving `stack`/`augment` (with zero-broadcasting), nested `Quantity` object-array conversion in `_format_value`, outer-shadowing pre-initialization (`Si ← Si(U)`) & object-array `sqrt` in `program.py`/`evaluator.py`; **+47 matched** across 14 sheets (`91.04% -> 92.09%` self-contained excl. PRNG), **111 exact 100%**, **0 timeouts**, **0 deterministic regressions** (`DROPS: []`) |
