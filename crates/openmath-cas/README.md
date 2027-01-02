# `openmath-cas`

Native Rust engineering Computer Algebra System (CAS) for **OpenMath Studio** (`Apache-2.0`, `#![forbid(unsafe_code)]`, zero GPL/AGPL dependencies).

## Capabilities

- **Exact arbitrary-precision rational arithmetic** (`num-bigint` + `num-rational`) — immune to IEEE-754 cancellation (`10^12 + x^2 + 0.0005 - 10^12 -> x**2 + 1/2000`).
- **Safe sandboxed parser & formatters** — strict input-length, nesting-depth, AST-node, and exponent DoS limits with zero `eval`, outputting SymPy strings, Mathcad strings, and LaTeX.
- **Algebra & polynomial engine** — `simplify` (with `Assumptions`: `real`, `positive`, `negative`, `nonzero`, `integer`, `even`, `odd`, inequalities), `expand`, `factor` (univariate Q[x] Yun square-free + rational roots + quartic resolvent, plus multivariate common factor, difference of squares/cubes, grouping), `collect`, `coeffs`, `cancel` (polynomial GCD), `parfrac` (Bezout & symbolic partial fractions), `rewrite` (`exp`, `sin`, `cos`, `tan`, `ln`, `sinh`, `cosh`, `trig`, `hyperbolic`), `eval_float(n)` (arbitrary-precision BigInt decimal rounding).
- **Calculus** — `diff` (higher-order, gradient, Jacobian, Hessian), `integrate` (indefinite & definite: rational via `parfrac`, u-substitution, LIATE & cyclic integration by parts, trigonometric products, standard irrationals, improper `[0, oo)` / `(-oo, oo)`), `series` (fast $O(N^2)$ truncated power series algebra), `limit` (Laurent/TPS, L'Hopital, `oo`, `1^oo`).
- **Equation & system solvers** — `solve` (linear, quadratic, cubic Cardano/Vieta, biquadratic, factorable higher-degree, rational with extraneous root removal, radical with verification, transcendental, strict `assume` filtering) and `solve_system` (symbolic linear + polynomial elimination).
- **Integral transforms** — `laplace` / `invlaplace`, `fourier` / `invfourier` (with divergence rejection & exact even/odd parity), `ztrans` / `invztrans`, preserving `Abs(...)` without silent positive assumptions.
- **Symbolic matrices** — `det` (direct + Laplace + fraction-free Bareiss), `inv`, `rref`, `solve_linear`, `trace`, `transpose`, `charpoly`, `eigenvals` (2x2, 3x3, diagonal, triangular, factorable n x n).
- **Mathcad chained modifier pipelines** — e.g. `sqrt(2)*sqrt(x^2) -> simplify, assume, x>0, float, 4` and `2 / (s*(s + 2)) -> parfrac, s, invlaplace, s, t`.

## Targets

- **Rust crate (`rlib`)**: `cargo test --locked`
- **Python wheel (`PyO3` `abi3-py310`)**: `maturin build --release --features extension-module`
- **WebAssembly (`wasm32-unknown-unknown`)**: `cargo check --target wasm32-unknown-unknown --features wasm`

## License

Apache License 2.0. All transitive dependencies in `Cargo.lock` are strictly permissive (MIT / Apache-2.0 / BSD / ISC / Unicode-3.0) with 0% GPL/AGPL.
