# `openmath-num`

Pure-Rust, zero-GPL (`Apache-2.0`), `#![forbid(unsafe_code)]` engineering numerical core for **OpenMath Studio**, targeting native Rust (`rlib`), Python (`PyO3` `abi3-py310`), and WebAssembly (`wasm32-unknown-unknown`).

## Capabilities

- **Linear Algebra (`linalg`)** — 100% Pure Rust (`faer`, zero OpenBLAS/libgfortran): `solve` & `solve_complex` with strict row-wise Re/Im residual verification and iterative refinement, `det`, `inv`, `cholesky`, `qr`, `svd`, `lstsq`, `eig_symmetric`, `eig_general`, `cond`, `rank`, `pinv`, `norm`.
- **Stiff & Non-Stiff ODE Solvers (`ode`)** — `RK45` (Dormand-Prince 5(4) + dense output), `DOP853` (Hairer-Norsett-Wanner 8(5,3)), `Radau` IIA (3-stage order 5 with complex block-diagonalization and collocation dense output), `BDF` (variable-order 1–5), `t_eval`, and `events` zero-crossing detection with `brentq` refinement.
- **Root-Finding & Nonlinear Systems (`roots`)** — `brentq` & `bisect` with flat-underflow rejection, `newton`, `halley`, `poly_roots` (balanced companion matrix + Horner polishing), Powell dogleg `hybr`, and scaled `levenberg_marquardt`.
- **Optimization (`optimize`)** — `nelder_mead`, box-constrained `l_bfgs_b`, and nonlinearly constrained `slsqp` (Augmented Lagrangian SQP) with scale-invariant unboundedness detection and strict feasibility verification.
- **Quadrature (`integrate`)** — Adaptive Gauss-Kronrod `G7K15` / `G10K21` (`quad`) with breakpoints and QUADPACK `QAGI` infinite-limit transforms, `dblquad`, `simpson`, `trapezoid`.
- **Interpolation (`interp`)** — `Linear1D`, `CubicSpline` (`not-a-knot`, `natural`, `clamped`, `periodic`, derivatives & exact integrals), `PCHIP`, `Akima` / `Makima`, `Bilinear2D`, `Bicubic2D`.
- **FFT & Signal Processing (`fft`)** — Arbitrary-length `fft`, `ifft`, `rfft`, `irfft`, `fft2`, `ifft2` (`rustfft`), `O(N log N)` `dct`/`idct`, and `convolve`.
- **Special Functions (`special`)** — `gamma`, `lgamma`, `digamma`, `beta`, `betainc`, `gammainc`, `gammaincc`, `erf`, `erfc`, `erfinv`, `erfcinv`, Bessel `j0/j1/jn/jv/y0/y1/yn/yv/i0/i1/iv/k0/k1/kv`, Airy `ai/bi/aip/bip`, orthogonal polynomials (`legendre_p`, `chebyshev_t/u`, `hermite_h/he`, `laguerre_l`).
- **Statistics (`stats`)** — 12 probability distributions (`Normal`, `StudentT`, `Chi2`, `F`, `Weibull`, `LogNormal`, `Exponential`, `Uniform`, `Gamma`, `Beta`, `Poisson`, `Binomial`) with `pdf/pmf`, `cdf`, `sf`, `ppf`, `mean`, `var`, plus `mean`, `std_dev`, `variance`, `median`, `quantile`, `pearsonr`, `linregress`, `polyfit`.

## Quick Example (Rust)

```rust
use openmath_num::linalg::{Matrix, solve};
use openmath_num::integrate::{QuadOptions, quad};

let a = Matrix::new(2, 2, vec![3.0, 1.0, 1.0, 2.0]).unwrap();
let x = solve(&a, &[9.0, 8.0], 1e-10).unwrap();
assert!((x[0] - 2.0).abs() < 1e-12 && (x[1] - 3.0).abs() < 1e-12);

let q = quad(|t| Ok((-t * t).exp()), f64::NEG_INFINITY, f64::INFINITY, &QuadOptions::default()).unwrap();
assert!((q.value - std::f64::consts::PI.sqrt()).abs() < 1e-10);
```

## Building

```bash
# Pure Rust tests & lints
cargo test --locked
cargo clippy --locked --all-targets -- -D warnings

# WebAssembly check
cargo clippy --target wasm32-unknown-unknown --features wasm -- -D warnings

# Python PyO3 wheel (abi3-py310)
maturin build --release --locked
```

## License

Apache-2.0 — see the repository `LICENSE` file.
