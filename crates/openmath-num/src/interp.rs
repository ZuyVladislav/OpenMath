use serde::{Deserialize, Serialize};

use crate::NumError;

/// Boundary condition for cubic spline interpolation matching `scipy.interpolate.CubicSpline`.
#[derive(Clone, Copy, Debug, PartialEq, Serialize, Deserialize)]
#[serde(tag = "type", rename_all = "snake_case")]
pub enum SplineBoundary {
    NotAKnot,
    Natural,
    Clamped { left: f64, right: f64 },
    Periodic,
}

impl SplineBoundary {
    pub fn parse(name: &str, left: f64, right: f64) -> Result<Self, NumError> {
        match name.trim().to_ascii_lowercase().as_str() {
            "" | "not-a-knot" | "not_a_knot" | "notaknot" => Ok(Self::NotAKnot),
            "natural" => Ok(Self::Natural),
            "clamped" => Ok(Self::Clamped { left, right }),
            "periodic" => Ok(Self::Periodic),
            other => Err(NumError::InvalidInput(format!(
                "Unknown cubic spline boundary '{other}' (expected 'not-a-knot', 'natural', 'clamped', or 'periodic')"
            ))),
        }
    }
}

fn validate_strictly_increasing(x: &[f64], label: &str, min_len: usize) -> Result<(), NumError> {
    if x.len() < min_len {
        return Err(NumError::InvalidInput(format!(
            "{label} requires at least {min_len} knots, got {}",
            x.len()
        )));
    }
    for (i, &v) in x.iter().enumerate() {
        if !v.is_finite() {
            return Err(NumError::InvalidInput(format!(
                "{label}[{i}] is not finite"
            )));
        }
        if i > 0 && v <= x[i - 1] {
            return Err(NumError::InvalidInput(format!(
                "{label} must be strictly increasing (x[{}]={} >= x[{}]={})",
                i - 1,
                x[i - 1],
                i,
                v
            )));
        }
    }
    Ok(())
}

fn validate_xy(x: &[f64], y: &[f64], min_len: usize) -> Result<(), NumError> {
    validate_strictly_increasing(x, "x", min_len)?;
    if x.len() != y.len() {
        return Err(NumError::InvalidInput(format!(
            "x length {} does not match y length {}",
            x.len(),
            y.len()
        )));
    }
    if y.iter().any(|v| !v.is_finite()) {
        return Err(NumError::InvalidInput("y contains non-finite values".to_owned()));
    }
    Ok(())
}

/// Find interval index `i in [0, x.len() - 2]` such that `x[i] <= xq <= x[i+1]` (clamped for extrapolation).
#[inline]
fn find_interval(x: &[f64], xq: f64) -> usize {
    let n = x.len();
    if xq <= x[0] {
        return 0;
    }
    if xq >= x[n - 1] {
        return n - 2;
    }
    match x.binary_search_by(|v| v.total_cmp(&xq)) {
        Ok(idx) => idx.min(n - 2),
        Err(ins) => (ins - 1).min(n - 2),
    }
}

/// Solve a tridiagonal linear system `lower[i]*u[i-1] + diag[i]*u[i] + upper[i]*u[i+1] = rhs[i]`
/// with partial pivoting for unconditional stability.
fn solve_tridiagonal(
    lower: &[f64],
    diag: &[f64],
    upper: &[f64],
    rhs: &[f64],
) -> Result<Vec<f64>, NumError> {
    let n = diag.len();
    if n == 0 {
        return Ok(Vec::new());
    }
    if n == 1 {
        if diag[0].abs() < 1e-300 {
            return Err(NumError::SingularMatrix("Singular 1x1 tridiagonal system".to_owned()));
        }
        return Ok(vec![rhs[0] / diag[0]]);
    }
    // Banded Gaussian elimination with partial pivoting (bandwidth 1 -> fill-in at most 1 superdiagonal)
    let mut d = diag.to_vec();
    let mut u1 = upper.to_vec();
    let mut u2 = vec![0.0_f64; n];
    let mut b = rhs.to_vec();

    for i in 0..(n - 1) {
        let mut l_next = lower[i + 1];
        if l_next.abs() > d[i].abs() {
            // Swap rows i and i+1
            let tmp_d = d[i];
            let tmp_u1 = u1[i];
            let tmp_u2 = u2[i];
            let tmp_b = b[i];

            d[i] = l_next;
            u1[i] = d[i + 1];
            u2[i] = u1[i + 1];
            b[i] = b[i + 1];

            l_next = tmp_d;
            d[i + 1] = tmp_u1;
            u1[i + 1] = tmp_u2;
            b[i + 1] = tmp_b;
        }
        if d[i].abs() < 1e-300 {
            return Err(NumError::SingularMatrix("Singular tridiagonal system".to_owned()));
        }
        let mult = l_next / d[i];
        d[i + 1] -= mult * u1[i];
        u1[i + 1] -= mult * u2[i];
        b[i + 1] -= mult * b[i];
    }

    if d[n - 1].abs() < 1e-300 {
        return Err(NumError::SingularMatrix("Singular tridiagonal system".to_owned()));
    }
    let mut x = vec![0.0_f64; n];
    x[n - 1] = b[n - 1] / d[n - 1];
    if n >= 2 {
        x[n - 2] = (b[n - 2] - u1[n - 2] * x[n - 1]) / d[n - 2];
    }
    for i in (0..n.saturating_sub(2)).rev() {
        x[i] = (b[i] - u1[i] * x[i + 1] - u2[i] * x[i + 2]) / d[i];
    }
    Ok(x)
}

/// Solve a general piecewise cubic polynomial `a + b*dx + c*dx^2 + d*dx^3` on each segment.
#[derive(Clone, Debug, Serialize, Deserialize)]
pub struct PiecewiseCubic {
    pub x: Vec<f64>,
    /// Polynomial coefficients `[a, b, c, d]` for segment `i`:
    /// `S_i(t) = a + b*(t - x_i) + c*(t - x_i)^2 + d*(t - x_i)^3`.
    pub coeffs: Vec<[f64; 4]>,
}

impl PiecewiseCubic {
    /// Construct from knots `x`, values `y`, and nodal first derivatives `slopes`.
    pub fn from_hermite(x: Vec<f64>, y: &[f64], slopes: &[f64]) -> Self {
        let m = x.len() - 1;
        let mut coeffs = Vec::with_capacity(m);
        for i in 0..m {
            let h = x[i + 1] - x[i];
            let dy = (y[i + 1] - y[i]) / h;
            let s0 = slopes[i];
            let s1 = slopes[i + 1];
            let a = y[i];
            let b = s0;
            let c = (3.0 * dy - 2.0 * s0 - s1) / h;
            let d = (s0 + s1 - 2.0 * dy) / (h * h);
            coeffs.push([a, b, c, d]);
        }
        Self { x, coeffs }
    }

    /// Evaluate spline at a single point `xq`.
    #[inline]
    pub fn eval(&self, xq: f64) -> f64 {
        let i = find_interval(&self.x, xq);
        let dx = xq - self.x[i];
        let [a, b, c, d] = self.coeffs[i];
        a + dx * (b + dx * (c + dx * d))
    }

    /// Evaluate spline at multiple query points using sequential interval hint (`O(1)` amortized for sorted queries).
    pub fn eval_many(&self, xq: &[f64]) -> Vec<f64> {
        let m = self.coeffs.len();
        let mut out = Vec::with_capacity(xq.len());
        let mut hint = 0usize;
        for &t in xq {
            let i = if t >= self.x[hint] && t <= self.x[hint + 1] {
                hint
            } else if hint + 1 < m && t >= self.x[hint + 1] && t <= self.x[hint + 2] {
                hint += 1;
                hint
            } else {
                let idx = find_interval(&self.x, t);
                hint = idx;
                idx
            };
            let dx = t - self.x[i];
            let [a, b, c, d] = self.coeffs[i];
            out.push(a + dx * (b + dx * (c + dx * d)));
        }
        out
    }

    /// Evaluate `order`-th derivative (`0`, `1`, `2`, `3`) at `xq`.
    pub fn derivative(&self, order: usize, xq: f64) -> f64 {
        let i = find_interval(&self.x, xq);
        let dx = xq - self.x[i];
        let [a, b, c, d] = self.coeffs[i];
        match order {
            0 => a + dx * (b + dx * (c + dx * d)),
            1 => b + dx * (2.0 * c + 3.0 * d * dx),
            2 => 2.0 * c + 6.0 * d * dx,
            3 => 6.0 * d,
            _ => 0.0,
        }
    }

    /// Exact definite integral `int_a^b S(t) dt`.
    pub fn integrate(&self, a: f64, b: f64) -> f64 {
        if a == b {
            return 0.0;
        }
        if a > b {
            return -self.integrate(b, a);
        }
        let seg_antideriv = |i: usize, x_val: f64| -> f64 {
            let dx = x_val - self.x[i];
            let [c0, c1, c2, c3] = self.coeffs[i];
            dx * (c0 + dx * (0.5 * c1 + dx * (c2 / 3.0 + dx * 0.25 * c3)))
        };
        let ia = find_interval(&self.x, a);
        let ib = find_interval(&self.x, b);
        if ia == ib {
            return seg_antideriv(ia, b) - seg_antideriv(ia, a);
        }
        let mut total = seg_antideriv(ia, self.x[ia + 1]) - seg_antideriv(ia, a);
        for i in (ia + 1)..ib {
            total += seg_antideriv(i, self.x[i + 1]);
        }
        total += seg_antideriv(ib, b);
        total
    }
}

/// Piecewise linear 1D interpolator (`interp1d(..., kind='linear')`).
#[derive(Clone, Debug, Serialize, Deserialize)]
pub struct Linear1D {
    pub x: Vec<f64>,
    pub y: Vec<f64>,
    pub extrapolate: bool,
}

impl Linear1D {
    pub fn new(x: Vec<f64>, y: Vec<f64>, extrapolate: bool) -> Result<Self, NumError> {
        validate_xy(&x, &y, 2)?;
        Ok(Self { x, y, extrapolate })
    }

    pub fn eval(&self, xq: f64) -> f64 {
        if !self.extrapolate {
            if xq <= self.x[0] {
                return self.y[0];
            }
            if xq >= self.x[self.x.len() - 1] {
                return self.y[self.y.len() - 1];
            }
        }
        let i = find_interval(&self.x, xq);
        let t = (xq - self.x[i]) / (self.x[i + 1] - self.x[i]);
        self.y[i] + t * (self.y[i + 1] - self.y[i])
    }

    pub fn eval_many(&self, xq: &[f64]) -> Vec<f64> {
        xq.iter().map(|&t| self.eval(t)).collect()
    }
}

/// Build a C^2 cubic spline (`not-a-knot`, `natural`, `clamped`, or `periodic`)
/// matching `scipy.interpolate.CubicSpline`.
pub fn cubic_spline(x: &[f64], y: &[f64], bc: SplineBoundary) -> Result<PiecewiseCubic, NumError> {
    validate_xy(x, y, 2)?;
    let n = x.len();
    if n == 2 {
        let h = x[1] - x[0];
        let slope = (y[1] - y[0]) / h;
        return match bc {
            SplineBoundary::Clamped { left, right } => {
                Ok(PiecewiseCubic::from_hermite(x.to_vec(), y, &[left, right]))
            }
            _ => Ok(PiecewiseCubic::from_hermite(x.to_vec(), y, &[slope, slope])),
        };
    }

    let h: Vec<f64> = (0..(n - 1)).map(|i| x[i + 1] - x[i]).collect();
    let delta: Vec<f64> = (0..(n - 1)).map(|i| (y[i + 1] - y[i]) / h[i]).collect();

    if let SplineBoundary::Periodic = bc {
        if (y[0] - y[n - 1]).abs() > 1e-12 * (1.0 + y[0].abs() + y[n - 1].abs()) {
            return Err(NumError::InvalidInput(format!(
                "Periodic cubic spline requires y[0] == y[-1], got {} vs {}",
                y[0],
                y[n - 1]
            )));
        }
        // Solve cyclic (n-1) x (n-1) system for nodal slopes s[0..n-1] via Sherman-Morrison
        let m = n - 1;
        if m == 2 {
            // 3 knots periodic -> unique quadratic/constant slope s0 = s1 = 0? Actually linear system:
            // h[1]*s0 + 2*(h[0]+h[1])*s0 + h[0]*s1 = 3*(h[1]*d0 + h[0]*d1)
            let s0 = (3.0 * (h[1] * delta[0] + h[0] * delta[1]) * (2.0 * (h[0] + h[1]))
                - (h[0] + h[1]) * 3.0 * (h[0] * delta[1] + h[1] * delta[0]))
                / ((2.0 * (h[0] + h[1])).powi(2) - (h[0] + h[1]).powi(2));
            let s1 = (3.0 * (h[0] * delta[1] + h[1] * delta[0]) - (h[0] + h[1]) * s0)
                / (2.0 * (h[0] + h[1]));
            return Ok(PiecewiseCubic::from_hermite(x.to_vec(), y, &[s0, s1, s0]));
        }
        let mut lower = vec![0.0_f64; m];
        let mut diag = vec![0.0_f64; m];
        let mut upper = vec![0.0_f64; m];
        let mut rhs = vec![0.0_f64; m];
        for i in 0..m {
            let h_prev = h[(i + m - 1) % m];
            let h_curr = h[i];
            let d_prev = delta[(i + m - 1) % m];
            let d_curr = delta[i];
            lower[i] = h_curr;
            diag[i] = 2.0 * (h_prev + h_curr);
            upper[i] = h_prev;
            rhs[i] = 3.0 * (h_curr * d_prev + h_prev * d_curr);
        }
        // Cyclic corners: A[0, m-1] = lower[0] = alpha, A[m-1, 0] = upper[m-1] = beta
        let alpha = lower[0];
        let beta = upper[m - 1];
        let gamma_sm = -diag[0];
        lower[0] = 0.0;
        upper[m - 1] = 0.0;
        let mut diag_mod = diag.clone();
        diag_mod[0] -= gamma_sm;
        diag_mod[m - 1] -= (alpha * beta) / gamma_sm;

        let u_sol = solve_tridiagonal(&lower, &diag_mod, &upper, &rhs)?;
        let mut u_vec = vec![0.0_f64; m];
        u_vec[0] = gamma_sm;
        u_vec[m - 1] = beta;
        let z_sol = solve_tridiagonal(&lower, &diag_mod, &upper, &u_vec)?;
        let v_dot_y = u_sol[0] + (alpha / gamma_sm) * u_sol[m - 1];
        let v_dot_z = z_sol[0] + (alpha / gamma_sm) * z_sol[m - 1];
        let factor = v_dot_y / (1.0 + v_dot_z);
        let mut slopes = Vec::with_capacity(n);
        for i in 0..m {
            slopes.push(u_sol[i] - factor * z_sol[i]);
        }
        slopes.push(slopes[0]);
        return Ok(PiecewiseCubic::from_hermite(x.to_vec(), y, &slopes));
    }

    if n == 3 && matches!(bc, SplineBoundary::NotAKnot) {
        // Unique parabola through 3 points (matches SciPy CubicSpline not-a-knot for n=3)
        let d0 = delta[0];
        let d1 = delta[1];
        let h0 = h[0];
        let h1 = h[1];
        let s1 = (h1 * d0 + h0 * d1) / (h0 + h1);
        let s0 = 2.0 * d0 - s1;
        let s2 = 2.0 * d1 - s1;
        return Ok(PiecewiseCubic::from_hermite(x.to_vec(), y, &[s0, s1, s2]));
    }

    // Standard tridiagonal system for slopes s[0..n]:
    // Interior i = 1..n-2: h[i]*s[i-1] + 2*(h[i-1]+h[i])*s[i] + h[i-1]*s[i+1] = 3*(h[i]*delta[i-1] + h[i-1]*delta[i])
    let mut lower = vec![0.0_f64; n];
    let mut diag = vec![0.0_f64; n];
    let mut upper = vec![0.0_f64; n];
    let mut rhs = vec![0.0_f64; n];

    for i in 1..(n - 1) {
        lower[i] = h[i];
        diag[i] = 2.0 * (h[i - 1] + h[i]);
        upper[i] = h[i - 1];
        rhs[i] = 3.0 * (h[i] * delta[i - 1] + h[i - 1] * delta[i]);
    }

    match bc {
        SplineBoundary::Natural => {
            // S''(x_0) = 0 -> 2*s_0 + s_1 = 3*delta_0
            diag[0] = 2.0;
            upper[0] = 1.0;
            rhs[0] = 3.0 * delta[0];
            // S''(x_{n-1}) = 0 -> s_{n-2} + 2*s_{n-1} = 3*delta_{n-2}
            lower[n - 1] = 1.0;
            diag[n - 1] = 2.0;
            rhs[n - 1] = 3.0 * delta[n - 2];
        }
        SplineBoundary::Clamped { left, right } => {
            if !left.is_finite() || !right.is_finite() {
                return Err(NumError::InvalidInput(
                    "Clamped spline endpoint derivatives must be finite".to_owned(),
                ));
            }
            diag[0] = 1.0;
            upper[0] = 0.0;
            rhs[0] = left;
            lower[n - 1] = 0.0;
            diag[n - 1] = 1.0;
            rhs[n - 1] = right;
        }
        SplineBoundary::NotAKnot => {
            // Eliminate s[2] from not-a-knot condition at x_1 using interior row 1:
            // h[1]^2 * s_0 + (h[1]^2 - h[0]^2) * s_1 - h[0]^2 * s_2 = ... -> exact tridiagonal form:
            let d0 = x[2] - x[0];
            diag[0] = h[1];
            upper[0] = d0;
            rhs[0] = ((h[0] + 2.0 * d0) * h[1] * delta[0] + h[0] * h[0] * delta[1]) / d0;

            let dn = x[n - 1] - x[n - 3];
            lower[n - 1] = dn;
            diag[n - 1] = h[n - 3];
            rhs[n - 1] = (h[n - 2] * h[n - 2] * delta[n - 3]
                + (2.0 * dn + h[n - 2]) * h[n - 3] * delta[n - 2])
                / dn;
        }
        SplineBoundary::Periodic => unreachable!(),
    }

    let slopes = solve_tridiagonal(&lower, &diag, &upper, &rhs)?;
    Ok(PiecewiseCubic::from_hermite(x.to_vec(), y, &slopes))
}

/// Shape-preserving monotone PCHIP interpolator (Fritsch-Carlson / Moler)
/// matching `scipy.interpolate.PchipInterpolator`.
pub fn pchip(x: &[f64], y: &[f64]) -> Result<PiecewiseCubic, NumError> {
    validate_xy(x, y, 2)?;
    let n = x.len();
    if n == 2 {
        let s = (y[1] - y[0]) / (x[1] - x[0]);
        return Ok(PiecewiseCubic::from_hermite(x.to_vec(), y, &[s, s]));
    }
    let h: Vec<f64> = (0..(n - 1)).map(|i| x[i + 1] - x[i]).collect();
    let mk: Vec<f64> = (0..(n - 1)).map(|i| (y[i + 1] - y[i]) / h[i]).collect();

    let mut slopes = vec![0.0_f64; n];
    for k in 1..(n - 1) {
        if mk[k - 1] * mk[k] > 0.0 {
            let w1 = 2.0 * h[k] + h[k - 1];
            let w2 = h[k] + 2.0 * h[k - 1];
            slopes[k] = (w1 + w2) / (w1 / mk[k - 1] + w2 / mk[k]);
        } else {
            slopes[k] = 0.0;
        }
    }

    let edge_slope = |h0: f64, h1: f64, m0: f64, m1: f64| -> f64 {
        let mut d = ((2.0 * h0 + h1) * m0 - h0 * m1) / (h0 + h1);
        if d.signum() != m0.signum() || m0 == 0.0 {
            d = 0.0;
        } else if (m0.signum() != m1.signum()) && (d.abs() > 3.0 * m0.abs()) {
            d = 3.0 * m0;
        }
        d
    };

    slopes[0] = edge_slope(h[0], h[1], mk[0], mk[1]);
    slopes[n - 1] = edge_slope(h[n - 2], h[n - 3], mk[n - 2], mk[n - 3]);
    Ok(PiecewiseCubic::from_hermite(x.to_vec(), y, &slopes))
}

/// Akima 1D cubic interpolator matching `scipy.interpolate.Akima1DInterpolator`
/// (`modified = false` for classic Akima 1970, `modified = true` for `makima`).
pub fn akima(x: &[f64], y: &[f64], modified: bool) -> Result<PiecewiseCubic, NumError> {
    validate_xy(x, y, 2)?;
    let n = x.len();
    if n == 2 {
        let s = (y[1] - y[0]) / (x[1] - x[0]);
        return Ok(PiecewiseCubic::from_hermite(x.to_vec(), y, &[s, s]));
    }
    let m_seg = n - 1;
    // Extended slopes array of length m_seg + 4 (2 padded slopes on each side)
    let mut dm = vec![0.0_f64; m_seg + 4];
    for i in 0..m_seg {
        dm[i + 2] = (y[i + 1] - y[i]) / (x[i + 1] - x[i]);
    }
    // Extrapolate 2 virtual slopes at each boundary (Akima 1970)
    dm[1] = 2.0 * dm[2] - dm[3];
    dm[0] = 2.0 * dm[1] - dm[2];
    dm[m_seg + 2] = 2.0 * dm[m_seg + 1] - dm[m_seg];
    dm[m_seg + 3] = 2.0 * dm[m_seg + 2] - dm[m_seg + 1];

    let mut slopes = vec![0.0_f64; n];
    for i in 0..n {
        let m_m2 = dm[i];
        let m_m1 = dm[i + 1];
        let m_p0 = dm[i + 2];
        let m_p1 = dm[i + 3];
        let (w1, w2) = if modified {
            (
                (m_p1 - m_p0).abs() + 0.5 * (m_p1 + m_p0).abs(),
                (m_m1 - m_m2).abs() + 0.5 * (m_m1 + m_m2).abs(),
            )
        } else {
            ((m_p1 - m_p0).abs(), (m_m1 - m_m2).abs())
        };
        if w1 + w2 == 0.0 {
            slopes[i] = 0.5 * (m_m1 + m_p0);
        } else {
            slopes[i] = (w1 * m_m1 + w2 * m_p0) / (w1 + w2);
        }
    }
    Ok(PiecewiseCubic::from_hermite(x.to_vec(), y, &slopes))
}

/// 2D bilinear interpolation on a regular rectilinear grid `(xs, ys, Z)` (`Z` is row-major `nx x ny`).
#[derive(Clone, Debug, Serialize, Deserialize)]
pub struct Bilinear2D {
    pub xs: Vec<f64>,
    pub ys: Vec<f64>,
    pub z: Vec<f64>,
}

impl Bilinear2D {
    pub fn new(xs: Vec<f64>, ys: Vec<f64>, z: Vec<f64>) -> Result<Self, NumError> {
        validate_strictly_increasing(&xs, "xs", 2)?;
        validate_strictly_increasing(&ys, "ys", 2)?;
        if z.len() != xs.len() * ys.len() {
            return Err(NumError::InvalidInput(format!(
                "2D grid Z length {} does not match {}x{}",
                z.len(),
                xs.len(),
                ys.len()
            )));
        }
        if z.iter().any(|v| !v.is_finite()) {
            return Err(NumError::InvalidInput("2D grid Z contains non-finite values".to_owned()));
        }
        Ok(Self { xs, ys, z })
    }

    pub fn eval(&self, xq: f64, yq: f64) -> f64 {
        let ny = self.ys.len();
        let ix = find_interval(&self.xs, xq);
        let iy = find_interval(&self.ys, yq);
        let tx = (xq - self.xs[ix]) / (self.xs[ix + 1] - self.xs[ix]);
        let ty = (yq - self.ys[iy]) / (self.ys[iy + 1] - self.ys[iy]);
        let z00 = self.z[ix * ny + iy];
        let z01 = self.z[ix * ny + iy + 1];
        let z10 = self.z[(ix + 1) * ny + iy];
        let z11 = self.z[(ix + 1) * ny + iy + 1];
        let z0 = z00 + ty * (z01 - z00);
        let z1 = z10 + ty * (z11 - z10);
        z0 + tx * (z1 - z0)
    }
}

/// 2D C^2 bicubic spline interpolation on a regular rectilinear grid `(xs, ys, Z)` (`Z` is row-major `nx x ny`).
#[derive(Clone, Debug, Serialize, Deserialize)]
pub struct Bicubic2D {
    pub xs: Vec<f64>,
    pub ys: Vec<f64>,
    row_splines: Vec<PiecewiseCubic>,
}

impl Bicubic2D {
    pub fn new(xs: Vec<f64>, ys: Vec<f64>, z: &[f64]) -> Result<Self, NumError> {
        validate_strictly_increasing(&xs, "xs", 2)?;
        validate_strictly_increasing(&ys, "ys", 2)?;
        let nx = xs.len();
        let ny = ys.len();
        if z.len() != nx * ny {
            return Err(NumError::InvalidInput(format!(
                "2D grid Z length {} does not match {}x{}",
                z.len(),
                nx,
                ny
            )));
        }
        let mut row_splines = Vec::with_capacity(nx);
        for ix in 0..nx {
            let row = &z[ix * ny..(ix + 1) * ny];
            row_splines.push(cubic_spline(&ys, row, SplineBoundary::NotAKnot)?);
        }
        Ok(Self {
            xs,
            ys,
            row_splines,
        })
    }

    pub fn eval(&self, xq: f64, yq: f64) -> Result<f64, NumError> {
        let col_vals: Vec<f64> = self.row_splines.iter().map(|sp| sp.eval(yq)).collect();
        let col_spline = cubic_spline(&self.xs, &col_vals, SplineBoundary::NotAKnot)?;
        Ok(col_spline.eval(xq))
    }
}
