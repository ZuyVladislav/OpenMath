#![forbid(unsafe_code)]

//! Pure-Rust engineering numerical core for OpenMath Studio (`Apache-2.0`).
//!
//! Provides a zero-GPL, `#![forbid(unsafe_code)]` engineering numerical suite across
//! native Rust, Python (`PyO3` `abi3-py310`), and WebAssembly (`wasm32-unknown-unknown`):
//! - Dense real & complex linear algebra (`linalg`, backed by pure-Rust `faer`) with
//!   row-wise Re/Im residual verification
//! - Stiff and non-stiff ODE solvers (`ode`: `RK45`, `DOP853`, `Radau` IIA, `BDF` 1–5)
//!   with dense output and root-found events
//! - 1D & multivariate root-finding (`roots`: `brentq`, `bisect`, `newton`, `halley`,
//!   `poly_roots`, Powell dogleg `hybr`, `levenberg_marquardt`)
//! - Unconstrained, box-constrained, and nonlinearly constrained optimization
//!   (`optimize`: `nelder_mead`, `l_bfgs_b`, `slsqp`) with unboundedness & feasibility checks
//! - Adaptive Gauss-Kronrod quadrature (`integrate`: `G7K15`/`G10K21`, infinite limits, `dblquad`)
//! - 1D & 2D splines and shape-preserving interpolators (`interp`: `CubicSpline`, `PCHIP`,
//!   `Akima`, `Bilinear2D`, `Bicubic2D`)
//! - Arbitrary-length FFT / RFFT / FFT2 / DCT / Convolution (`fft`, backed by `rustfft`)
//! - Double-precision special functions (`special`: Gamma, Beta, Erf, Bessel `J/Y/I/K`, Airy,
//!   orthogonal polynomials)
//! - 12 probability distributions and descriptive/regression statistics (`stats`)
//!
//! # Example
//! ```
//! use openmath_num::linalg::{Matrix, solve};
//! use openmath_num::special::erf;
//!
//! let a = Matrix::new(2, 2, vec![3.0, 1.0, 1.0, 2.0]).unwrap();
//! let x = solve(&a, &[9.0, 8.0], 1e-10).unwrap();
//! assert!((x[0] - 2.0).abs() < 1e-12 && (x[1] - 3.0).abs() < 1e-12);
//! assert!((erf(1.0) - 0.8427007929497149).abs() < 1e-12);
//! ```

use std::fmt;

use serde::Serialize;

mod dop853_coeffs;
pub mod expr;
pub mod fft;
pub mod integrate;
pub mod interp;
pub mod linalg;
pub mod ode;
pub mod optimize;
pub mod roots;
pub mod special;
pub mod stats;

#[cfg(feature = "python")]
mod python;

#[cfg(feature = "wasm")]
mod wasm;

/// Errors returned by `openmath-num` numerical routines.
#[derive(Clone, Debug, PartialEq, Eq)]
pub enum NumError {
    InvalidInput(String),
    SingularMatrix(String),
    ConvergenceFailed(String),
    NumericalInstability(String),
    UnboundedProblem(String),
    InfeasibleProblem(String),
    LimitExceeded(String),
}

impl fmt::Display for NumError {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        match self {
            Self::InvalidInput(msg) => write!(f, "Invalid numerical input: {msg}"),
            Self::SingularMatrix(msg) => write!(f, "Singular or inconsistent linear system: {msg}"),
            Self::ConvergenceFailed(msg) => write!(f, "Numerical method did not converge: {msg}"),
            Self::NumericalInstability(msg) => write!(f, "Numerical instability: {msg}"),
            Self::UnboundedProblem(msg) => write!(f, "Optimization problem is unbounded: {msg}"),
            Self::InfeasibleProblem(msg) => write!(f, "Constrained problem is infeasible: {msg}"),
            Self::LimitExceeded(msg) => write!(f, "Numerical resource limit exceeded: {msg}"),
        }
    }
}

impl std::error::Error for NumError {}

/// Engine metadata exposed to Rust, Python, and WebAssembly callers.
#[derive(Clone, Debug, Serialize)]
pub struct EngineInfo {
    pub name: &'static str,
    pub version: &'static str,
    pub license: &'static str,
    pub unsafe_code: &'static str,
    pub modules: &'static [&'static str],
    pub ode_methods: &'static [&'static str],
    pub opt_methods: &'static [&'static str],
    pub distributions: &'static [&'static str],
}

/// Return static metadata describing this `openmath-num` build.
/// Return engine metadata serialized as JSON.
pub fn engine_info_json() -> Result<String, NumError> {
    serde_json::to_string(&engine_info()).map_err(|e| NumError::InvalidInput(e.to_string()))
}

/// Return static metadata describing this `openmath-num` build.
pub fn engine_info() -> EngineInfo {
    EngineInfo {
        name: "openmath_num",
        version: env!("CARGO_PKG_VERSION"),
        license: "Apache-2.0",
        unsafe_code: "forbidden",
        modules: &[
            "linalg",
            "ode",
            "roots",
            "optimize",
            "integrate",
            "interp",
            "fft",
            "special",
            "stats",
            "expr",
        ],
        ode_methods: &["RK45", "DOP853", "Radau", "BDF"],
        opt_methods: &["Nelder-Mead", "L-BFGS-B", "SLSQP"],
        distributions: &[
            "normal",
            "student_t",
            "chi2",
            "f",
            "weibull",
            "log_normal",
            "exponential",
            "uniform",
            "gamma",
            "beta",
            "poisson",
            "binomial",
        ],
    }
}
