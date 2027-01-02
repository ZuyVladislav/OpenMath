use num_complex::Complex64;
use serde::{Deserialize, Serialize};

use crate::{
    NumError,
    linalg::{Matrix, eigvals_general, lstsq, solve},
};

/// Result of 1D scalar root finding (`brentq`, `bisect`, `newton`, `halley`).
#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
pub struct RootResult {
    pub root: f64,
    pub fval: f64,
    pub iterations: usize,
    pub function_calls: usize,
    pub converged: bool,
}

/// Result of multivariate nonlinear system / least-squares solver (`hybr`, `levenberg_marquardt`).
#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
pub struct MultiRootResult {
    pub x: Vec<f64>,
    pub residual: Vec<f64>,
    pub cost: f64,
    pub max_abs_residual: f64,
    pub iterations: usize,
    pub function_calls: usize,
    pub converged: bool,
}

/// Reject flat float64 underflow plateaus (e.g. `exp(-1000) == 0.0` everywhere near `x`)
/// while accepting genuine isolated/multiple roots where `f` is non-zero in a neighborhood.
fn verify_genuine_zero_endpoint<F: FnMut(f64) -> Result<f64, NumError>>(
    f: &mut F,
    x: f64,
    other: f64,
) -> Result<bool, NumError> {
    let dir = (other - x).signum();
    if dir == 0.0 {
        return Ok(false);
    }
    let scale = x.abs().max(1.0);
    // Probe progressively larger steps toward interior and opposite side
    for &eps in &[1e-12, 1e-8, 1e-4, 1e-1] {
        let h = eps * scale;
        let x_in = x + dir * h;
        let x_out = x - dir * h;
        let f_in = f(x_in)?;
        if f_in.is_finite() && f_in != 0.0 {
            let f_out = f(x_out)?;
            // If function changes sign across x or is nonzero on both sides (even multiplicity root)
            // AND does not just underflow to 0 on the far side (like exp(-x) at x=1000)
            if f_out.is_finite() && f_out != 0.0 {
                return Ok(true);
            }
        }
    }
    Ok(false)
}

/// 1D Brent's method (`scipy.optimize.brentq`) with mandatory sign-change validation
/// and flat float64 underflow rejection.
pub fn brentq<F: FnMut(f64) -> Result<f64, NumError>>(
    mut f: F,
    a: f64,
    b: f64,
    xtol: f64,
    rtol: f64,
    maxiter: usize,
) -> Result<RootResult, NumError> {
    if !a.is_finite() || !b.is_finite() || a == b {
        return Err(NumError::InvalidInput(
            "brentq requires finite distinct bracket endpoints a and b".to_owned(),
        ));
    }
    if !xtol.is_finite() || xtol <= 0.0 || !rtol.is_finite() || rtol < 0.0 {
        return Err(NumError::InvalidInput(
            "brentq tolerances must be finite with xtol > 0, rtol >= 0".to_owned(),
        ));
    }
    let maxiter = maxiter.clamp(1, 10_000);

    let mut xa = a;
    let mut xb = b;
    let mut fa = f(xa)?;
    let mut fb = f(xb)?;
    let mut nfev = 2usize;

    if !fa.is_finite() || !fb.is_finite() {
        return Err(NumError::NumericalInstability(
            "brentq endpoint function evaluation is non-finite".to_owned(),
        ));
    }
    if fa == 0.0 && fb == 0.0 {
        return Err(NumError::InvalidInput(
            "brentq bracket endpoints both evaluate to 0.0 (flat zero / underflow)".to_owned(),
        ));
    }
    if fa == 0.0 {
        if verify_genuine_zero_endpoint(&mut f, xa, xb)? {
            return Ok(RootResult {
                root: xa,
                fval: 0.0,
                iterations: 0,
                function_calls: nfev + 2,
                converged: true,
            });
        }
        return Err(NumError::ConvergenceFailed(
            "brentq rejected flat underflow zero at left endpoint".to_owned(),
        ));
    }
    if fb == 0.0 {
        if verify_genuine_zero_endpoint(&mut f, xb, xa)? {
            return Ok(RootResult {
                root: xb,
                fval: 0.0,
                iterations: 0,
                function_calls: nfev + 2,
                converged: true,
            });
        }
        return Err(NumError::ConvergenceFailed(
            "brentq rejected flat underflow zero at right endpoint".to_owned(),
        ));
    }
    if fa.signum() == fb.signum() {
        return Err(NumError::InvalidInput(format!(
            "brentq requires opposite signs at bracket endpoints: f({a})={fa:.3e}, f({b})={fb:.3e}"
        )));
    }

    let mut xc = xa;
    let mut fc = fa;
    let mut d = xb - xa;
    let mut e = d;

    #[allow(clippy::explicit_counter_loop)]
    for iter in 1..=maxiter {
        if fb.signum() == fc.signum() {
            xc = xa;
            fc = fa;
            d = xb - xa;
            e = d;
        }
        if fc.abs() < fb.abs() {
            xa = xb;
            xb = xc;
            xc = xa;
            fa = fb;
            fb = fc;
            fc = fa;
        }
        let tol1 = 2.0 * f64::EPSILON * xb.abs() + 0.5 * (xtol + rtol * xb.abs());
        let xm = 0.5 * (xc - xb);
        if xm.abs() <= tol1 || fb == 0.0 {
            return Ok(RootResult {
                root: xb,
                fval: fb,
                iterations: iter,
                function_calls: nfev,
                converged: true,
            });
        }
        if e.abs() >= tol1 && fa.abs() > fb.abs() {
            let s = fb / fa;
            let (mut p, mut q) = if xa == xc {
                (2.0 * xm * s, 1.0 - s)
            } else {
                let q0 = fa / fc;
                let r = fb / fc;
                (
                    s * (2.0 * xm * q0 * (q0 - r) - (xb - xa) * (r - 1.0)),
                    (q0 - 1.0) * (r - 1.0) * (s - 1.0),
                )
            };
            if p > 0.0 {
                q = -q;
            }
            p = p.abs();
            let cond1 = 2.0 * p < (3.0 * xm * q - (tol1 * q).abs()).min((e * q).abs());
            if cond1 {
                e = d;
                d = p / q;
            } else {
                d = xm;
                e = d;
            }
        } else {
            d = xm;
            e = d;
        }
        xa = xb;
        fa = fb;
        if d.abs() > tol1 {
            xb += d;
        } else {
            xb += tol1.copysign(xm);
        }
        fb = f(xb)?;
        nfev += 1;
        if !fb.is_finite() {
            return Err(NumError::NumericalInstability(
                "brentq encountered non-finite function value".to_owned(),
            ));
        }
    }

    Err(NumError::ConvergenceFailed(format!(
        "brentq failed to converge in {maxiter} iterations (last x={xb:.6e}, f={fb:.3e})"
    )))
}

/// 1D bisection method with strict sign-change check and flat-underflow rejection.
pub fn bisect<F: FnMut(f64) -> Result<f64, NumError>>(
    mut f: F,
    a: f64,
    b: f64,
    xtol: f64,
    rtol: f64,
    maxiter: usize,
) -> Result<RootResult, NumError> {
    if !a.is_finite() || !b.is_finite() || a == b {
        return Err(NumError::InvalidInput(
            "bisect requires finite distinct endpoints".to_owned(),
        ));
    }
    let mut lo = a;
    let mut hi = b;
    let mut flo = f(lo)?;
    let fhi = f(hi)?;
    let mut nfev = 2usize;

    if !flo.is_finite() || !fhi.is_finite() {
        return Err(NumError::NumericalInstability(
            "bisect endpoint evaluation is non-finite".to_owned(),
        ));
    }
    if flo == 0.0 && fhi == 0.0 {
        return Err(NumError::InvalidInput(
            "bisect endpoints both evaluate to 0.0 (flat underflow)".to_owned(),
        ));
    }
    if flo == 0.0 {
        if verify_genuine_zero_endpoint(&mut f, lo, hi)? {
            return Ok(RootResult {
                root: lo,
                fval: 0.0,
                iterations: 0,
                function_calls: nfev + 2,
                converged: true,
            });
        }
        return Err(NumError::ConvergenceFailed(
            "bisect rejected flat underflow zero at left endpoint".to_owned(),
        ));
    }
    if fhi == 0.0 {
        if verify_genuine_zero_endpoint(&mut f, hi, lo)? {
            return Ok(RootResult {
                root: hi,
                fval: 0.0,
                iterations: 0,
                function_calls: nfev + 2,
                converged: true,
            });
        }
        return Err(NumError::ConvergenceFailed(
            "bisect rejected flat underflow zero at right endpoint".to_owned(),
        ));
    }
    if flo.signum() == fhi.signum() {
        return Err(NumError::InvalidInput(
            "bisect requires f(a) and f(b) to have opposite signs".to_owned(),
        ));
    }

    let maxiter = maxiter.clamp(1, 10_000);
    #[allow(clippy::explicit_counter_loop)]
    for iter in 1..=maxiter {
        let mid = lo + 0.5 * (hi - lo);
        let fmid = f(mid)?;
        nfev += 1;
        if !fmid.is_finite() {
            return Err(NumError::NumericalInstability(
                "bisect encountered non-finite value".to_owned(),
            ));
        }
        if fmid == 0.0 || (hi - lo).abs() <= xtol + rtol * mid.abs() {
            return Ok(RootResult {
                root: mid,
                fval: fmid,
                iterations: iter,
                function_calls: nfev,
                converged: true,
            });
        }
        if flo.signum() == fmid.signum() {
            lo = mid;
            flo = fmid;
        } else {
            hi = mid;
        }
    }
    let mid = 0.5 * (lo + hi);
    let fmid = f(mid)?;
    Err(NumError::ConvergenceFailed(format!(
        "bisect did not converge in {maxiter} iterations (x={mid:.6e}, f={fmid:.3e})"
    )))
}

/// 1D Newton-Raphson method (with analytical derivative or central finite-difference fallback)
/// and protection against float64 underflow plateaus.
pub fn newton<F, DF>(
    mut f: F,
    mut df: Option<DF>,
    x0: f64,
    tol: f64,
    maxiter: usize,
) -> Result<RootResult, NumError>
where
    F: FnMut(f64) -> Result<f64, NumError>,
    DF: FnMut(f64) -> Result<f64, NumError>,
{
    if !x0.is_finite() || !tol.is_finite() || tol <= 0.0 {
        return Err(NumError::InvalidInput(
            "newton requires finite x0 and tol > 0".to_owned(),
        ));
    }
    let maxiter = maxiter.clamp(1, 5_000);
    let mut x = x0;
    let mut nfev = 0usize;

    for iter in 0..maxiter {
        let fx = f(x)?;
        nfev += 1;
        if !fx.is_finite() {
            return Err(NumError::NumericalInstability(
                "newton encountered non-finite f(x)".to_owned(),
            ));
        }
        let h = 1e-7 * x.abs().max(1.0);
        let dfx = match df.as_mut() {
            Some(df_fn) => df_fn(x)?,
            None => {
                let fp = f(x + h)?;
                let fm = f(x - h)?;
                nfev += 2;
                (fp - fm) / (2.0 * h)
            }
        };
        if !dfx.is_finite() {
            return Err(NumError::NumericalInstability(
                "newton encountered non-finite derivative".to_owned(),
            ));
        }
        if fx == 0.0 {
            // Reject flat underflow plateau (e.g. exp(-1000))
            if dfx == 0.0 && !verify_genuine_zero_endpoint(&mut f, x, x + 1.0)? {
                return Err(NumError::ConvergenceFailed(
                    "newton rejected flat underflow zero (f=0 and df=0 on plateau)".to_owned(),
                ));
            }
            return Ok(RootResult {
                root: x,
                fval: 0.0,
                iterations: iter,
                function_calls: nfev,
                converged: true,
            });
        }
        if dfx.abs() < 1e-300 {
            return Err(NumError::ConvergenceFailed(format!(
                "newton derivative vanished at x={x:.6e} (f={fx:.3e})"
            )));
        }
        let step = fx / dfx;
        let x_next = x - step;
        if !x_next.is_finite() {
            return Err(NumError::ConvergenceFailed("newton diverged".to_owned()));
        }
        x = x_next;
        if step.abs() <= tol * (1.0 + x.abs()) {
            let f_end = f(x)?;
            nfev += 1;
            if f_end.abs() <= tol.sqrt().max(1e-8) * (1.0 + dfx.abs()) {
                return Ok(RootResult {
                    root: x,
                    fval: f_end,
                    iterations: iter + 1,
                    function_calls: nfev,
                    converged: true,
                });
            }
        }
    }
    Err(NumError::ConvergenceFailed(format!(
        "newton failed to converge in {maxiter} iterations (last x={x:.6e})"
    )))
}

/// 1D Halley's method (cubic convergence) with analytical or finite-difference derivatives.
pub fn halley<F, DF, D2F>(
    mut f: F,
    mut df: Option<DF>,
    mut d2f: Option<D2F>,
    x0: f64,
    tol: f64,
    maxiter: usize,
) -> Result<RootResult, NumError>
where
    F: FnMut(f64) -> Result<f64, NumError>,
    DF: FnMut(f64) -> Result<f64, NumError>,
    D2F: FnMut(f64) -> Result<f64, NumError>,
{
    if !x0.is_finite() || !tol.is_finite() || tol <= 0.0 {
        return Err(NumError::InvalidInput(
            "halley requires finite x0 and tol > 0".to_owned(),
        ));
    }
    let maxiter = maxiter.clamp(1, 5_000);
    let mut x = x0;
    let mut nfev = 0usize;

    for iter in 0..maxiter {
        let fx = f(x)?;
        nfev += 1;
        if !fx.is_finite() {
            return Err(NumError::NumericalInstability(
                "halley encountered non-finite f(x)".to_owned(),
            ));
        }
        let h = 1e-5 * x.abs().max(1.0);
        let (dfx, d2fx) = match (df.as_mut(), d2f.as_mut()) {
            (Some(d1), Some(d2)) => (d1(x)?, d2(x)?),
            (Some(d1), None) => {
                let g = d1(x)?;
                let gp = d1(x + h)?;
                let gm = d1(x - h)?;
                (g, (gp - gm) / (2.0 * h))
            }
            (None, _) => {
                let fp = f(x + h)?;
                let fm = f(x - h)?;
                nfev += 2;
                ((fp - fm) / (2.0 * h), (fp - 2.0 * fx + fm) / (h * h))
            }
        };
        if fx == 0.0 {
            if dfx == 0.0 && !verify_genuine_zero_endpoint(&mut f, x, x + 1.0)? {
                return Err(NumError::ConvergenceFailed(
                    "halley rejected flat underflow zero".to_owned(),
                ));
            }
            return Ok(RootResult {
                root: x,
                fval: 0.0,
                iterations: iter,
                function_calls: nfev,
                converged: true,
            });
        }
        let denom = 2.0 * dfx * dfx - fx * d2fx;
        if !denom.is_finite() || denom.abs() < 1e-300 {
            return Err(NumError::ConvergenceFailed(format!(
                "halley denominator vanished at x={x:.6e}"
            )));
        }
        let step = (2.0 * fx * dfx) / denom;
        let x_next = x - step;
        if !x_next.is_finite() {
            return Err(NumError::ConvergenceFailed("halley diverged".to_owned()));
        }
        x = x_next;
        if step.abs() <= tol * (1.0 + x.abs()) {
            let f_end = f(x)?;
            nfev += 1;
            if f_end.abs() <= tol.sqrt().max(1e-8) * (1.0 + dfx.abs()) {
                return Ok(RootResult {
                    root: x,
                    fval: f_end,
                    iterations: iter + 1,
                    function_calls: nfev,
                    converged: true,
                });
            }
        }
    }
    Err(NumError::ConvergenceFailed(format!(
        "halley failed to converge in {maxiter} iterations"
    )))
}

/// Evaluate polynomial `c[0]*z^n + c[1]*z^(n-1) + ... + c[n]` and its derivative via Horner's method.
fn horner_complex(coeffs: &[f64], z: Complex64) -> (Complex64, Complex64) {
    let mut p = Complex64::new(coeffs[0], 0.0);
    let mut dp = Complex64::new(0.0, 0.0);
    for &c in &coeffs[1..] {
        dp = dp * z + p;
        p = p * z + Complex64::new(c, 0.0);
    }
    (p, dp)
}

/// Exact complex roots of a real polynomial given in descending power order
/// `c[0]*x^n + c[1]*x^(n-1) + ... + c[n]` (matches `numpy.roots`), via balanced companion matrix
/// eigenvalues + Horner Newton polishing.
pub fn poly_roots(coeffs: &[f64]) -> Result<Vec<Complex64>, NumError> {
    if coeffs.is_empty() {
        return Err(NumError::InvalidInput(
            "poly_roots requires at least one coefficient".to_owned(),
        ));
    }
    if coeffs.iter().any(|v| !v.is_finite()) {
        return Err(NumError::InvalidInput(
            "poly_roots coefficients must be finite".to_owned(),
        ));
    }
    // Strip leading zeros
    let Some(first_nz) = coeffs.iter().position(|&v| v != 0.0) else {
        return Ok(Vec::new());
    };
    let trimmed = &coeffs[first_nz..];
    if trimmed.len() == 1 {
        return Ok(Vec::new());
    }
    // Strip trailing zeros (each corresponds to an exact root at z = 0)
    let mut last_nz = trimmed.len() - 1;
    let mut zero_roots = 0usize;
    while last_nz > 0 && trimmed[last_nz] == 0.0 {
        last_nz -= 1;
        zero_roots += 1;
    }
    let active = &trimmed[..=last_nz];
    let deg = active.len() - 1;
    let mut roots = Vec::with_capacity(deg + zero_roots);

    if deg == 1 {
        roots.push(Complex64::new(-active[1] / active[0], 0.0));
    } else if deg == 2 {
        let a = active[0];
        let b = active[1];
        let c = active[2];
        let disc = b * b - 4.0 * a * c;
        if disc >= 0.0 {
            let sd = disc.sqrt();
            let q = -0.5 * (b + sd.copysign(b));
            if q != 0.0 {
                roots.push(Complex64::new(q / a, 0.0));
                roots.push(Complex64::new(c / q, 0.0));
            } else {
                roots.push(Complex64::new((-b + sd) / (2.0 * a), 0.0));
                roots.push(Complex64::new((-b - sd) / (2.0 * a), 0.0));
            }
        } else {
            let re = -b / (2.0 * a);
            let im = (-disc).sqrt() / (2.0 * a).abs();
            roots.push(Complex64::new(re, im));
            roots.push(Complex64::new(re, -im));
        }
    } else if deg > 2 {
        // Geometric scaling z = s * w so |c_0 / c_n| == 1 for well-conditioned companion matrix
        let c_lead = active[0];
        let scale = (active[deg].abs() / c_lead.abs()).powf(1.0 / (deg as f64));
        let scale = if scale.is_finite() && scale > 0.0 {
            scale
        } else {
            1.0
        };
        let mut comp = Matrix::zeros(deg, deg);
        for i in 1..deg {
            comp.set(i, i - 1, 1.0);
        }
        let mut s_pow = scale;
        for (k, &ak_raw) in active.iter().enumerate().skip(1) {
            let a_k = (ak_raw / c_lead) / s_pow;
            comp.set(0, k - 1, -a_k);
            s_pow *= scale;
        }
        let raw_eigs = eigvals_general(&comp)?;
        for w in raw_eigs {
            let mut z = w * scale;
            // Up to 3 safe Newton polishing steps if it strictly reduces residual
            let (mut p, mut dp) = horner_complex(active, z);
            for _ in 0..3 {
                if dp.norm() <= 1e-300 || p.norm() == 0.0 {
                    break;
                }
                let z_new = z - p / dp;
                if !z_new.re.is_finite() || !z_new.im.is_finite() {
                    break;
                }
                let (p_new, dp_new) = horner_complex(active, z_new);
                if p_new.norm() < p.norm() {
                    z = z_new;
                    p = p_new;
                    dp = dp_new;
                } else {
                    break;
                }
            }
            if z.im.abs() <= 1e-13 * z.re.abs().max(1.0) {
                z = Complex64::new(z.re, 0.0);
            }
            roots.push(z);
        }
    }

    for _ in 0..zero_roots {
        roots.push(Complex64::new(0.0, 0.0));
    }
    // Canonical deterministic ordering: descending magnitude, then descending real, then descending imag
    roots.sort_by(|a, b| {
        b.norm()
            .total_cmp(&a.norm())
            .then_with(|| b.re.total_cmp(&a.re))
            .then_with(|| b.im.total_cmp(&a.im))
    });
    Ok(roots)
}

/// Finite-difference Jacobian `J` (`m x n`) of `f: R^n -> R^m` at `x`.
pub fn finite_diff_jacobian<F: FnMut(&[f64]) -> Result<Vec<f64>, NumError>>(
    f: &mut F,
    x: &[f64],
    fx: &[f64],
    nfev: &mut usize,
) -> Result<Matrix, NumError> {
    let m = fx.len();
    let n = x.len();
    let mut jac = Matrix::zeros(m, n);
    let mut x_pert = x.to_vec();
    let sqrt_eps = f64::EPSILON.sqrt();

    for j in 0..n {
        let h = sqrt_eps * x[j].abs().max(1.0);
        let orig = x_pert[j];
        x_pert[j] = orig + h;
        let fp = f(&x_pert)?;
        *nfev += 1;
        x_pert[j] = orig;
        if fp.len() != m {
            return Err(NumError::InvalidInput(format!(
                "Residual length changed from {m} to {}",
                fp.len()
            )));
        }
        for i in 0..m {
            let d = (fp[i] - fx[i]) / h;
            if !d.is_finite() {
                return Err(NumError::NumericalInstability(
                    "Non-finite Jacobian entry".to_owned(),
                ));
            }
            jac.set(i, j, d);
        }
    }
    Ok(jac)
}

fn dot(a: &[f64], b: &[f64]) -> f64 {
    a.iter().zip(b.iter()).map(|(x, y)| x * y).sum()
}

fn norm2(a: &[f64]) -> f64 {
    dot(a, a).sqrt()
}

/// Solve square nonlinear system `F(x) = 0` (`F: R^n -> R^n`) using Powell's Trust-Region Dogleg
/// method with finite-difference Jacobian and strict residual verification.
pub fn hybr<F: FnMut(&[f64]) -> Result<Vec<f64>, NumError>>(
    mut f: F,
    x0: &[f64],
    tol: f64,
    maxiter: usize,
) -> Result<MultiRootResult, NumError> {
    if x0.is_empty() || x0.iter().any(|v| !v.is_finite()) {
        return Err(NumError::InvalidInput(
            "hybr requires non-empty finite initial guess x0".to_owned(),
        ));
    }
    if !tol.is_finite() || tol <= 0.0 {
        return Err(NumError::InvalidInput("hybr requires tol > 0".to_owned()));
    }
    let n = x0.len();
    let maxiter = maxiter.clamp(1, 5_000);
    let mut x = x0.to_vec();
    let mut fx = f(&x)?;
    let mut nfev = 1usize;
    if fx.len() != n {
        return Err(NumError::InvalidInput(format!(
            "hybr requires square system (len(F)={} != len(x)={n})",
            fx.len()
        )));
    }
    if fx.iter().any(|v| !v.is_finite()) {
        return Err(NumError::NumericalInstability(
            "hybr initial residual is non-finite".to_owned(),
        ));
    }

    let mut fn_norm = norm2(&fx);
    let mut max_res = fx.iter().map(|v| v.abs()).fold(0.0_f64, f64::max);
    if max_res <= tol {
        return Ok(MultiRootResult {
            x,
            residual: fx,
            cost: 0.5 * fn_norm * fn_norm,
            max_abs_residual: max_res,
            iterations: 0,
            function_calls: nfev,
            converged: true,
        });
    }

    let mut delta = (10.0 * norm2(&x)).max(1.0);
    let mut jac = finite_diff_jacobian(&mut f, &x, &fx, &mut nfev)?;
    let mut stale_jac = 0usize;

    for iter in 1..=maxiter {
        // Compute gradient g = J^T * fx and Gauss-Newton / Newton step p_n via J * p_n = -fx
        let mut g = vec![0.0_f64; n];
        for (j, gj) in g.iter_mut().enumerate() {
            let mut s = 0.0;
            for (i, &fxi) in fx.iter().enumerate() {
                s += jac.get(i, j) * fxi;
            }
            *gj = s;
        }
        let g_norm = norm2(&g);
        if g_norm == 0.0 {
            break;
        }

        let neg_fx: Vec<f64> = fx.iter().map(|&v| -v).collect();
        let p_n = match solve(&jac, &neg_fx, 1e-4) {
            Ok(p) => p,
            Err(_) => {
                // Fall back to damped least-squares step when Jacobian is near-singular
                lstsq(&jac, &neg_fx, Some(1e-12), false, 1e-4)?.x
            }
        };
        let pn_norm = norm2(&p_n);

        // Compute Cauchy point p_c = -alpha * g minimizing ||fx + J * (-alpha * g)||^2
        let jg = jac.matvec(&g)?;
        let jg_sq = dot(&jg, &jg);
        let alpha = if jg_sq > 1e-300 {
            (g_norm * g_norm) / jg_sq
        } else {
            delta / g_norm
        };
        let pc_norm = alpha * g_norm;

        // Powell Dogleg path within trust radius `delta`
        let step: Vec<f64> = if pn_norm <= delta {
            p_n.clone()
        } else if pc_norm >= delta {
            let scale = -delta / g_norm;
            g.iter().map(|&gi| scale * gi).collect()
        } else {
            let p_c: Vec<f64> = g.iter().map(|&gi| -alpha * gi).collect();
            let diff: Vec<f64> = (0..n).map(|i| p_n[i] - p_c[i]).collect();
            let a_q = dot(&diff, &diff);
            let b_q = 2.0 * dot(&p_c, &diff);
            let c_q = dot(&p_c, &p_c) - delta * delta;
            let disc = (b_q * b_q - 4.0 * a_q * c_q).max(0.0);
            let tau = if a_q > 1e-300 {
                ((-b_q + disc.sqrt()) / (2.0 * a_q)).clamp(0.0, 1.0)
            } else {
                0.0
            };
            (0..n).map(|i| p_c[i] + tau * diff[i]).collect()
        };
        let step_norm = norm2(&step);
        if step_norm == 0.0 {
            break;
        }

        let x_new: Vec<f64> = (0..n).map(|i| x[i] + step[i]).collect();
        let fx_new = f(&x_new)?;
        nfev += 1;
        if fx_new.iter().any(|v| !v.is_finite()) {
            delta *= 0.25;
            if delta < 1e-15 {
                break;
            }
            continue;
        }

        let fn_new = norm2(&fx_new);
        let j_step = jac.matvec(&step)?;
        let pred_vec: Vec<f64> = (0..n).map(|i| fx[i] + j_step[i]).collect();
        let pred_norm = norm2(&pred_vec);
        let act_red = 0.5 * (fn_norm * fn_norm - fn_new * fn_new);
        let pred_red = 0.5 * (fn_norm * fn_norm - pred_norm * pred_norm);
        let rho = if pred_red > 1e-300 {
            act_red / pred_red
        } else if act_red > 0.0 {
            1.0
        } else {
            0.0
        };

        if rho < 0.25 {
            delta = (0.25 * step_norm).min(0.5 * delta);
        } else if rho > 0.75 && (step_norm - delta).abs() <= 1e-6 * delta {
            delta = (2.0 * delta).min(1e12);
        }

        if rho > 1e-4 && fn_new < fn_norm {
            let y_diff: Vec<f64> = (0..n).map(|i| fx_new[i] - fx[i]).collect();
            x = x_new;
            fx = fx_new;
            fn_norm = fn_new;
            max_res = fx.iter().map(|v| v.abs()).fold(0.0_f64, f64::max);
            if max_res <= tol {
                return Ok(MultiRootResult {
                    x,
                    residual: fx,
                    cost: 0.5 * fn_norm * fn_norm,
                    max_abs_residual: max_res,
                    iterations: iter,
                    function_calls: nfev,
                    converged: true,
                });
            }
            // Broyden rank-1 update, refreshing full FD Jacobian periodically or when rho is modest
            stale_jac += 1;
            if stale_jac >= 5 || rho < 0.3 {
                jac = finite_diff_jacobian(&mut f, &x, &fx, &mut nfev)?;
                stale_jac = 0;
            } else {
                let s_sq = dot(&step, &step);
                if s_sq > 1e-300 {
                    for i in 0..n {
                        let corr = (y_diff[i] - j_step[i]) / s_sq;
                        for (j, &sj) in step.iter().enumerate() {
                            let cur = jac.get(i, j);
                            jac.set(i, j, cur + corr * sj);
                        }
                    }
                }
            }
        } else {
            if stale_jac > 0 {
                jac = finite_diff_jacobian(&mut f, &x, &fx, &mut nfev)?;
                stale_jac = 0;
            }
            if delta < 1e-14 * norm2(&x).max(1.0) {
                break;
            }
        }
    }

    Ok(MultiRootResult {
        x,
        residual: fx,
        cost: 0.5 * fn_norm * fn_norm,
        max_abs_residual: max_res,
        iterations: maxiter,
        function_calls: nfev,
        converged: max_res <= tol,
    })
}

/// Configuration for Levenberg-Marquardt nonlinear least squares.
#[derive(Clone, Debug, Serialize, Deserialize)]
pub struct LmOptions {
    pub ftol: f64,
    pub xtol: f64,
    pub gtol: f64,
    pub maxiter: usize,
}

impl Default for LmOptions {
    fn default() -> Self {
        Self {
            ftol: 1e-10,
            xtol: 1e-10,
            gtol: 1e-10,
            maxiter: 500,
        }
    }
}

/// Nonlinear least squares `min 0.5 * ||r(x)||_2^2` via scaled Levenberg-Marquardt (Moré 1978)
/// solving the augmented SVD/QR system `[J; sqrt(lambda)*D] p = [-r; 0]` without squaring cond(J).
pub fn levenberg_marquardt<F: FnMut(&[f64]) -> Result<Vec<f64>, NumError>>(
    mut r: F,
    x0: &[f64],
    opts: &LmOptions,
) -> Result<MultiRootResult, NumError> {
    if x0.is_empty() || x0.iter().any(|v| !v.is_finite()) {
        return Err(NumError::InvalidInput(
            "levenberg_marquardt requires non-empty finite x0".to_owned(),
        ));
    }
    let n = x0.len();
    let maxiter = opts.maxiter.clamp(1, 5_000);
    let mut x = x0.to_vec();
    let mut res = r(&x)?;
    let mut nfev = 1usize;
    let m = res.len();
    if m == 0 || res.iter().any(|v| !v.is_finite()) {
        return Err(NumError::InvalidInput(
            "levenberg_marquardt initial residual must be non-empty and finite".to_owned(),
        ));
    }
    let mut cost = 0.5 * dot(&res, &res);
    let mut lambda = 1e-3_f64;
    let mut converged = false;
    let mut iters_done = 0usize;

    for iter in 1..=maxiter {
        iters_done = iter;
        let jac = finite_diff_jacobian(&mut r, &x, &res, &mut nfev)?;
        // Gradient g = J^T * res and column scaling D_j = ||J[:, j]||_2
        let mut g = vec![0.0_f64; n];
        let mut col_scale = vec![1.0_f64; n];
        for j in 0..n {
            let mut gj = 0.0;
            let mut s2 = 0.0;
            for (i, &ri) in res.iter().enumerate() {
                let v = jac.get(i, j);
                gj += v * ri;
                s2 += v * v;
            }
            g[j] = gj;
            let cn = s2.sqrt();
            col_scale[j] = if cn > 1e-12 { cn } else { 1.0 };
        }
        let g_inf = g.iter().map(|v| v.abs()).fold(0.0_f64, f64::max);
        if g_inf <= opts.gtol {
            converged = true;
            break;
        }

        // Try damped LM steps until cost strictly decreases or lambda saturates
        let mut accepted = false;
        for _ in 0..25 {
            // Augmented linear least-squares system of shape (m + n) x n:
            // [ J ; sqrt(lambda) * diag(col_scale) ] p = [ -res ; 0 ]
            let mut aug = Matrix::zeros(m + n, n);
            let mut rhs = vec![0.0_f64; m + n];
            for i in 0..m {
                rhs[i] = -res[i];
                for j in 0..n {
                    aug.set(i, j, jac.get(i, j));
                }
            }
            let sqrt_lam = lambda.sqrt();
            for (j, &cs) in col_scale.iter().enumerate() {
                aug.set(m + j, j, sqrt_lam * cs);
            }
            let ls = lstsq(&aug, &rhs, Some(1e-14), false, 1e-6)?;
            let step = ls.x;
            let step_norm = norm2(&step);
            if step_norm <= opts.xtol * (norm2(&x) + opts.xtol) {
                converged = true;
                accepted = true;
                break;
            }

            let x_new: Vec<f64> = (0..n).map(|i| x[i] + step[i]).collect();
            let res_new = r(&x_new)?;
            nfev += 1;
            if res_new.iter().any(|v| !v.is_finite()) {
                lambda = (lambda * 10.0).min(1e16);
                continue;
            }
            let cost_new = 0.5 * dot(&res_new, &res_new);
            let j_step = jac.matvec(&step)?;
            let pred_res: Vec<f64> = (0..m).map(|i| res[i] + j_step[i]).collect();
            let pred_cost = 0.5 * dot(&pred_res, &pred_res);
            let act_red = cost - cost_new;
            let pred_red = cost - pred_cost;

            if cost_new < cost {
                let rel_red = act_red / cost.max(1e-30);
                let rho = if pred_red > 1e-300 {
                    act_red / pred_red
                } else {
                    1.0
                };
                x = x_new;
                res = res_new;
                cost = cost_new;
                if rho > 0.75 {
                    lambda = (lambda * 0.3).max(1e-12);
                } else if rho < 0.25 {
                    lambda = (lambda * 2.0).min(1e16);
                }
                accepted = true;
                if rel_red <= opts.ftol && pred_red / cost.max(1e-30) <= opts.ftol {
                    converged = true;
                }
                break;
            } else {
                lambda = (lambda * 5.0).min(1e16);
                if lambda >= 1e16 {
                    break;
                }
            }
        }
        if converged || !accepted {
            break;
        }
    }

    let max_res = res.iter().map(|v| v.abs()).fold(0.0_f64, f64::max);
    Ok(MultiRootResult {
        x,
        residual: res,
        cost,
        max_abs_residual: max_res,
        iterations: iters_done,
        function_calls: nfev,
        converged,
    })
}
