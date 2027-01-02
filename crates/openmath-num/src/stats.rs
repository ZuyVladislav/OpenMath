use std::f64::consts::PI;

use serde::{Deserialize, Serialize};

use crate::{
    NumError,
    linalg::{Matrix, lstsq},
    special::{betainc, gammainc, gammaincc, lbeta, lgamma, ndtr, ndtri},
};

const SQRT_2PI: f64 = 2.5066282746310002;

/// Probability distribution family supported by `openmath-num`.
#[derive(Clone, Copy, Debug, PartialEq, Serialize, Deserialize)]
#[serde(tag = "kind", rename_all = "snake_case")]
pub enum Distribution {
    /// Normal distribution `N(mu, sigma^2)` with `sigma > 0`.
    Normal { mu: f64, sigma: f64 },
    /// Student's t-distribution with `df > 0` degrees of freedom.
    StudentT { df: f64 },
    /// Chi-squared distribution with `df > 0` degrees of freedom.
    Chi2 { df: f64 },
    /// Fisher-Snedecor F-distribution with `d1 > 0`, `d2 > 0`.
    F { d1: f64, d2: f64 },
    /// Two-parameter Weibull (`weibull_min`) with shape `k > 0` and scale `scale > 0`.
    Weibull { k: f64, scale: f64 },
    /// Log-normal distribution where `ln(X) ~ N(mu, sigma^2)` (`sigma > 0`).
    LogNormal { mu: f64, sigma: f64 },
    /// Exponential distribution with `scale = 1/rate > 0`.
    Exponential { scale: f64 },
    /// Continuous uniform distribution on `[a, b]` (`b > a`).
    Uniform { a: f64, b: f64 },
    /// Gamma distribution with shape `alpha > 0` and `scale > 0`.
    Gamma { alpha: f64, scale: f64 },
    /// Beta distribution on `[0, 1]` with `a > 0`, `b > 0`.
    Beta { a: f64, b: f64 },
    /// Discrete Poisson distribution with rate `lambda > 0`.
    Poisson { lambda: f64 },
    /// Discrete Binomial distribution `Bin(n, p)` with `p in [0, 1]`.
    Binomial { n: u64, p: f64 },
}

impl Distribution {
    pub fn validate(&self) -> Result<(), NumError> {
        let chk = |cond: bool, msg: &str| {
            if cond {
                Ok(())
            } else {
                Err(NumError::InvalidInput(msg.to_owned()))
            }
        };
        match *self {
            Self::Normal { mu, sigma } => {
                chk(mu.is_finite() && sigma.is_finite() && sigma > 0.0, "Normal requires finite mu and sigma > 0")
            }
            Self::StudentT { df } => chk(df.is_finite() && df > 0.0, "StudentT requires df > 0"),
            Self::Chi2 { df } => chk(df.is_finite() && df > 0.0, "Chi2 requires df > 0"),
            Self::F { d1, d2 } => chk(
                d1.is_finite() && d2.is_finite() && d1 > 0.0 && d2 > 0.0,
                "F distribution requires d1 > 0 and d2 > 0",
            ),
            Self::Weibull { k, scale } => chk(
                k.is_finite() && scale.is_finite() && k > 0.0 && scale > 0.0,
                "Weibull requires shape k > 0 and scale > 0",
            ),
            Self::LogNormal { mu, sigma } => chk(
                mu.is_finite() && sigma.is_finite() && sigma > 0.0,
                "LogNormal requires finite mu and sigma > 0",
            ),
            Self::Exponential { scale } => chk(
                scale.is_finite() && scale > 0.0,
                "Exponential requires scale > 0",
            ),
            Self::Uniform { a, b } => chk(
                a.is_finite() && b.is_finite() && b > a,
                "Uniform requires finite a < b",
            ),
            Self::Gamma { alpha, scale } => chk(
                alpha.is_finite() && scale.is_finite() && alpha > 0.0 && scale > 0.0,
                "Gamma requires alpha > 0 and scale > 0",
            ),
            Self::Beta { a, b } => chk(
                a.is_finite() && b.is_finite() && a > 0.0 && b > 0.0,
                "Beta requires a > 0 and b > 0",
            ),
            Self::Poisson { lambda } => chk(
                lambda.is_finite() && lambda > 0.0,
                "Poisson requires lambda > 0",
            ),
            Self::Binomial { p, .. } => chk(
                p.is_finite() && (0.0..=1.0).contains(&p),
                "Binomial requires p in [0, 1]",
            ),
        }
    }

    /// Probability density function (continuous) or probability mass function (discrete).
    pub fn pdf(&self, x: f64) -> Result<f64, NumError> {
        self.validate()?;
        if x.is_nan() {
            return Ok(f64::NAN);
        }
        let val = match *self {
            Self::Normal { mu, sigma } => {
                let z = (x - mu) / sigma;
                (-0.5 * z * z).exp() / (sigma * SQRT_2PI)
            }
            Self::StudentT { df } => {
                let ln_c = lgamma(0.5 * (df + 1.0)) - lgamma(0.5 * df) - 0.5 * (df * PI).ln();
                (ln_c - 0.5 * (df + 1.0) * (1.0 + (x * x) / df).ln()).exp()
            }
            Self::Chi2 { df } => {
                if x < 0.0 {
                    0.0
                } else if x == 0.0 {
                    if df < 2.0 {
                        f64::INFINITY
                    } else if (df - 2.0).abs() == 0.0 {
                        0.5
                    } else {
                        0.0
                    }
                } else {
                    let k2 = 0.5 * df;
                    ((k2 - 1.0) * x.ln() - 0.5 * x - k2 * std::f64::consts::LN_2 - lgamma(k2)).exp()
                }
            }
            Self::F { d1, d2 } => {
                if x <= 0.0 {
                    if x == 0.0 && d1 == 2.0 {
                        1.0
                    } else if x == 0.0 && d1 < 2.0 {
                        f64::INFINITY
                    } else {
                        0.0
                    }
                } else {
                    let h1 = 0.5 * d1;
                    let h2 = 0.5 * d2;
                    let ln_p = h1 * d1.ln() + h2 * d2.ln() + (h1 - 1.0) * x.ln()
                        - (h1 + h2) * (d1 * x + d2).ln()
                        - lbeta(h1, h2);
                    ln_p.exp()
                }
            }
            Self::Weibull { k, scale } => {
                if x < 0.0 {
                    0.0
                } else if x == 0.0 {
                    if k < 1.0 {
                        f64::INFINITY
                    } else if k == 1.0 {
                        1.0 / scale
                    } else {
                        0.0
                    }
                } else {
                    let z = x / scale;
                    (k / scale) * z.powf(k - 1.0) * (-z.powf(k)).exp()
                }
            }
            Self::LogNormal { mu, sigma } => {
                if x <= 0.0 {
                    0.0
                } else {
                    let z = (x.ln() - mu) / sigma;
                    (-0.5 * z * z).exp() / (x * sigma * SQRT_2PI)
                }
            }
            Self::Exponential { scale } => {
                if x < 0.0 {
                    0.0
                } else {
                    (-x / scale).exp() / scale
                }
            }
            Self::Uniform { a, b } => {
                if x < a || x > b {
                    0.0
                } else {
                    1.0 / (b - a)
                }
            }
            Self::Gamma { alpha, scale } => {
                if x < 0.0 {
                    0.0
                } else if x == 0.0 {
                    if alpha < 1.0 {
                        f64::INFINITY
                    } else if alpha == 1.0 {
                        1.0 / scale
                    } else {
                        0.0
                    }
                } else {
                    let z = x / scale;
                    ((alpha - 1.0) * z.ln() - z - lgamma(alpha) - scale.ln()).exp()
                }
            }
            Self::Beta { a, b } => {
                if x < 0.0 || x > 1.0 {
                    0.0
                } else if x == 0.0 {
                    if a < 1.0 {
                        f64::INFINITY
                    } else if a == 1.0 {
                        b
                    } else {
                        0.0
                    }
                } else if x == 1.0 {
                    if b < 1.0 {
                        f64::INFINITY
                    } else if b == 1.0 {
                        a
                    } else {
                        0.0
                    }
                } else {
                    ((a - 1.0) * x.ln() + (b - 1.0) * (1.0 - x).ln() - lbeta(a, b)).exp()
                }
            }
            Self::Poisson { lambda } => {
                if x < 0.0 || x.fract() != 0.0 {
                    0.0
                } else {
                    (x * lambda.ln() - lambda - lgamma(x + 1.0)).exp()
                }
            }
            Self::Binomial { n, p } => {
                if x < 0.0 || x.fract() != 0.0 || x > n as f64 {
                    0.0
                } else {
                    let k = x;
                    let nf = n as f64;
                    if p == 0.0 {
                        if k == 0.0 { 1.0 } else { 0.0 }
                    } else if p == 1.0 {
                        if k == nf { 1.0 } else { 0.0 }
                    } else {
                        let ln_comb = lgamma(nf + 1.0) - lgamma(k + 1.0) - lgamma(nf - k + 1.0);
                        (ln_comb + k * p.ln() + (nf - k) * (1.0 - p).ln()).exp()
                    }
                }
            }
        };
        Ok(val)
    }

    /// Cumulative distribution function `P(X <= x)`.
    pub fn cdf(&self, x: f64) -> Result<f64, NumError> {
        self.validate()?;
        if x.is_nan() {
            return Ok(f64::NAN);
        }
        let val = match *self {
            Self::Normal { mu, sigma } => ndtr((x - mu) / sigma),
            Self::StudentT { df } => {
                if x == 0.0 {
                    0.5
                } else if !x.is_finite() {
                    if x.is_sign_positive() { 1.0 } else { 0.0 }
                } else {
                    let t2 = x * x;
                    let ib = betainc(0.5 * df, 0.5, df / (df + t2));
                    if x > 0.0 {
                        1.0 - 0.5 * ib
                    } else {
                        0.5 * ib
                    }
                }
            }
            Self::Chi2 { df } => {
                if x <= 0.0 {
                    0.0
                } else {
                    gammainc(0.5 * df, 0.5 * x)
                }
            }
            Self::F { d1, d2 } => {
                if x <= 0.0 {
                    0.0
                } else if !x.is_finite() {
                    1.0
                } else {
                    let z = (d1 * x) / (d1 * x + d2);
                    betainc(0.5 * d1, 0.5 * d2, z)
                }
            }
            Self::Weibull { k, scale } => {
                if x <= 0.0 {
                    0.0
                } else {
                    -(-(x / scale).powf(k)).exp_m1()
                }
            }
            Self::LogNormal { mu, sigma } => {
                if x <= 0.0 {
                    0.0
                } else {
                    ndtr((x.ln() - mu) / sigma)
                }
            }
            Self::Exponential { scale } => {
                if x <= 0.0 {
                    0.0
                } else {
                    -(-x / scale).exp_m1()
                }
            }
            Self::Uniform { a, b } => {
                if x <= a {
                    0.0
                } else if x >= b {
                    1.0
                } else {
                    (x - a) / (b - a)
                }
            }
            Self::Gamma { alpha, scale } => {
                if x <= 0.0 {
                    0.0
                } else {
                    gammainc(alpha, x / scale)
                }
            }
            Self::Beta { a, b } => {
                if x <= 0.0 {
                    0.0
                } else if x >= 1.0 {
                    1.0
                } else {
                    betainc(a, b, x)
                }
            }
            Self::Poisson { lambda } => {
                if x < 0.0 {
                    0.0
                } else if !x.is_finite() {
                    1.0
                } else {
                    let k = x.floor();
                    gammaincc(k + 1.0, lambda)
                }
            }
            Self::Binomial { n, p } => {
                if x < 0.0 || p == 1.0 && x < n as f64 {
                    0.0
                } else if x >= n as f64 || p == 0.0 {
                    1.0
                } else {
                    let k = x.floor();
                    betainc((n as f64) - k, k + 1.0, 1.0 - p)
                }
            }
        };
        Ok(val.clamp(0.0, 1.0))
    }

    /// Survival function `S(x) = P(X > x) = 1 - CDF(x)`, tail-accurate where applicable.
    pub fn sf(&self, x: f64) -> Result<f64, NumError> {
        self.validate()?;
        if x.is_nan() {
            return Ok(f64::NAN);
        }
        let val = match *self {
            Self::Normal { mu, sigma } => ndtr(-(x - mu) / sigma),
            Self::StudentT { df } => {
                if x == 0.0 {
                    0.5
                } else if !x.is_finite() {
                    if x.is_sign_positive() { 0.0 } else { 1.0 }
                } else {
                    let ib = betainc(0.5 * df, 0.5, df / (df + x * x));
                    if x > 0.0 {
                        0.5 * ib
                    } else {
                        1.0 - 0.5 * ib
                    }
                }
            }
            Self::Chi2 { df } => {
                if x <= 0.0 {
                    1.0
                } else {
                    gammaincc(0.5 * df, 0.5 * x)
                }
            }
            Self::F { d1, d2 } => {
                if x <= 0.0 {
                    1.0
                } else if !x.is_finite() {
                    0.0
                } else {
                    betainc(0.5 * d2, 0.5 * d1, d2 / (d1 * x + d2))
                }
            }
            Self::Weibull { k, scale } => {
                if x <= 0.0 {
                    1.0
                } else {
                    (-(x / scale).powf(k)).exp()
                }
            }
            Self::LogNormal { mu, sigma } => {
                if x <= 0.0 {
                    1.0
                } else {
                    ndtr(-(x.ln() - mu) / sigma)
                }
            }
            Self::Exponential { scale } => {
                if x <= 0.0 {
                    1.0
                } else {
                    (-x / scale).exp()
                }
            }
            Self::Uniform { a, b } => {
                if x <= a {
                    1.0
                } else if x >= b {
                    0.0
                } else {
                    (b - x) / (b - a)
                }
            }
            Self::Gamma { alpha, scale } => {
                if x <= 0.0 {
                    1.0
                } else {
                    gammaincc(alpha, x / scale)
                }
            }
            Self::Beta { a, b } => {
                if x <= 0.0 {
                    1.0
                } else if x >= 1.0 {
                    0.0
                } else {
                    betainc(b, a, 1.0 - x)
                }
            }
            Self::Poisson { lambda } => {
                if x < 0.0 {
                    1.0
                } else if !x.is_finite() {
                    0.0
                } else {
                    gammainc(x.floor() + 1.0, lambda)
                }
            }
            Self::Binomial { n, p } => {
                if x < 0.0 || p == 1.0 && x < n as f64 {
                    1.0
                } else if x >= n as f64 || p == 0.0 {
                    0.0
                } else {
                    let k = x.floor();
                    betainc(k + 1.0, (n as f64) - k, p)
                }
            }
        };
        Ok(val.clamp(0.0, 1.0))
    }

    /// Percent point function (inverse CDF) `F^{-1}(p)` for `p in [0, 1]`.
    pub fn ppf(&self, p: f64) -> Result<f64, NumError> {
        self.validate()?;
        if !p.is_finite() || !(0.0..=1.0).contains(&p) {
            return Err(NumError::InvalidInput(format!(
                "ppf probability p must be in [0, 1], got {p}"
            )));
        }
        match *self {
            Self::Normal { mu, sigma } => Ok(mu + sigma * ndtri(p)),
            Self::Uniform { a, b } => Ok(a + p * (b - a)),
            Self::Exponential { scale } => {
                if p == 0.0 {
                    Ok(0.0)
                } else if p == 1.0 {
                    Ok(f64::INFINITY)
                } else {
                    Ok(-scale * (-p).ln_1p())
                }
            }
            Self::Weibull { k, scale } => {
                if p == 0.0 {
                    Ok(0.0)
                } else if p == 1.0 {
                    Ok(f64::INFINITY)
                } else {
                    Ok(scale * (-(-p).ln_1p()).powf(1.0 / k))
                }
            }
            Self::LogNormal { mu, sigma } => {
                if p == 0.0 {
                    Ok(0.0)
                } else if p == 1.0 {
                    Ok(f64::INFINITY)
                } else {
                    Ok((mu + sigma * ndtri(p)).exp())
                }
            }
            Self::StudentT { df } => {
                if p == 0.0 {
                    return Ok(f64::NEG_INFINITY);
                }
                if p == 1.0 {
                    return Ok(f64::INFINITY);
                }
                if (p - 0.5).abs() == 0.0 {
                    return Ok(0.0);
                }
                let sign = if p < 0.5 { -1.0 } else { 1.0 };
                let q = if p < 0.5 { p } else { 1.0 - p };
                // Solve sf(t) = q for t > 0
                let z = ndtri(1.0 - q).max(1e-6);
                let init = z + (z * z * z + z) / (4.0 * df);
                let t = invert_monotone_positive(
                    |x| self.sf(x).unwrap_or(0.0),
                    q,
                    init.max(1e-8),
                    false,
                )?;
                Ok(sign * t)
            }
            Self::Chi2 { df } => {
                if p == 0.0 {
                    return Ok(0.0);
                }
                if p == 1.0 {
                    return Ok(f64::INFINITY);
                }
                // Wilson-Hilferty approximation
                let z = ndtri(p);
                let c = 2.0 / (9.0 * df);
                let init = df * (1.0 - c + z * c.sqrt()).max(0.1).powi(3);
                if p <= 0.5 {
                    invert_monotone_positive(|x| self.cdf(x).unwrap_or(0.0), p, init.max(1e-8), true)
                } else {
                    invert_monotone_positive(
                        |x| self.sf(x).unwrap_or(0.0),
                        1.0 - p,
                        init.max(1e-8),
                        false,
                    )
                }
            }
            Self::Gamma { alpha, scale } => {
                if p == 0.0 {
                    return Ok(0.0);
                }
                if p == 1.0 {
                    return Ok(f64::INFINITY);
                }
                let z = ndtri(p);
                let c = 1.0 / (9.0 * alpha);
                let init = scale * alpha * (1.0 - c + z * c.sqrt()).max(0.1).powi(3);
                if p <= 0.5 {
                    invert_monotone_positive(|x| self.cdf(x).unwrap_or(0.0), p, init.max(1e-10), true)
                } else {
                    invert_monotone_positive(
                        |x| self.sf(x).unwrap_or(0.0),
                        1.0 - p,
                        init.max(1e-10),
                        false,
                    )
                }
            }
            Self::F { d1, d2 } => {
                if p == 0.0 {
                    return Ok(0.0);
                }
                if p == 1.0 {
                    return Ok(f64::INFINITY);
                }
                // Map F quantile cleanly via Beta(d1/2, d2/2) quantile: x = d2 * b / (d1 * (1 - b))
                let beta_dist = Self::Beta {
                    a: 0.5 * d1,
                    b: 0.5 * d2,
                };
                let b_q = beta_dist.ppf(p)?;
                Ok((d2 * b_q) / (d1 * (1.0 - b_q)))
            }
            Self::Beta { a, b } => {
                if p == 0.0 {
                    return Ok(0.0);
                }
                if p == 1.0 {
                    return Ok(1.0);
                }
                // Bracketed bisection + safeguarded Newton on [0, 1]
                let mut lo = 0.0_f64;
                let mut hi = 1.0_f64;
                let mut x = a / (a + b);
                let use_sf = p > 0.5;
                let target = if use_sf { 1.0 - p } else { p };
                for _ in 0..100 {
                    let fx = if use_sf {
                        self.sf(x)? - target
                    } else {
                        self.cdf(x)? - target
                    };
                    if fx.abs() <= 1e-15 * target.max(1e-15) || (hi - lo) <= 1e-15 * x.max(1e-15) {
                        return Ok(x);
                    }
                    // For cdf: increasing -> fx < 0 means x < root; for sf: decreasing -> fx > 0 means x < root
                    let move_right = if use_sf { fx > 0.0 } else { fx < 0.0 };
                    if move_right {
                        lo = x;
                    } else {
                        hi = x;
                    }
                    let pdf_x = self.pdf(x)?;
                    let deriv = if use_sf { -pdf_x } else { pdf_x };
                    let cand = if deriv.is_finite() && deriv.abs() > 1e-300 {
                        x - fx / deriv
                    } else {
                        0.5 * (lo + hi)
                    };
                    x = if cand > lo && cand < hi {
                        cand
                    } else {
                        0.5 * (lo + hi)
                    };
                }
                Ok(0.5 * (lo + hi))
            }
            Self::Poisson { lambda } => {
                if p == 0.0 {
                    return Ok(0.0);
                }
                if p == 1.0 {
                    return Ok(f64::INFINITY);
                }
                let mut hi: u64 = ((lambda + 6.0 * lambda.sqrt()).ceil() as u64).max(16);
                while self.cdf(hi as f64)? < p {
                    hi = hi.saturating_mul(2);
                    if hi > 1_000_000_000 {
                        break;
                    }
                }
                let mut lo: u64 = 0;
                while lo < hi {
                    let mid = lo + (hi - lo) / 2;
                    if self.cdf(mid as f64)? >= p {
                        hi = mid;
                    } else {
                        lo = mid + 1;
                    }
                }
                Ok(lo as f64)
            }
            Self::Binomial { n, p: prob } => {
                if p == 0.0 {
                    return Ok(0.0);
                }
                if p == 1.0 {
                    return Ok(n as f64);
                }
                if prob == 0.0 {
                    return Ok(0.0);
                }
                if prob == 1.0 {
                    return Ok(n as f64);
                }
                let mut lo: u64 = 0;
                let mut hi: u64 = n;
                while lo < hi {
                    let mid = lo + (hi - lo) / 2;
                    if self.cdf(mid as f64)? >= p {
                        hi = mid;
                    } else {
                        lo = mid + 1;
                    }
                }
                Ok(lo as f64)
            }
        }
    }

    /// Analytical mean `E[X]`.
    pub fn mean(&self) -> Result<f64, NumError> {
        self.validate()?;
        Ok(match *self {
            Self::Normal { mu, .. } => mu,
            Self::StudentT { df } => {
                if df > 1.0 {
                    0.0
                } else {
                    f64::NAN
                }
            }
            Self::Chi2 { df } => df,
            Self::F { d2, .. } => {
                if d2 > 2.0 {
                    d2 / (d2 - 2.0)
                } else {
                    f64::NAN
                }
            }
            Self::Weibull { k, scale } => scale * crate::special::gamma(1.0 + 1.0 / k),
            Self::LogNormal { mu, sigma } => (mu + 0.5 * sigma * sigma).exp(),
            Self::Exponential { scale } => scale,
            Self::Uniform { a, b } => 0.5 * (a + b),
            Self::Gamma { alpha, scale } => alpha * scale,
            Self::Beta { a, b } => a / (a + b),
            Self::Poisson { lambda } => lambda,
            Self::Binomial { n, p } => (n as f64) * p,
        })
    }

    /// Analytical variance `Var[X]`.
    pub fn var(&self) -> Result<f64, NumError> {
        self.validate()?;
        Ok(match *self {
            Self::Normal { sigma, .. } => sigma * sigma,
            Self::StudentT { df } => {
                if df > 2.0 {
                    df / (df - 2.0)
                } else if df > 1.0 {
                    f64::INFINITY
                } else {
                    f64::NAN
                }
            }
            Self::Chi2 { df } => 2.0 * df,
            Self::F { d1, d2 } => {
                if d2 > 4.0 {
                    (2.0 * d2 * d2 * (d1 + d2 - 2.0)) / (d1 * (d2 - 2.0).powi(2) * (d2 - 4.0))
                } else if d2 > 2.0 {
                    f64::INFINITY
                } else {
                    f64::NAN
                }
            }
            Self::Weibull { k, scale } => {
                let g1 = crate::special::gamma(1.0 + 1.0 / k);
                let g2 = crate::special::gamma(1.0 + 2.0 / k);
                scale * scale * (g2 - g1 * g1)
            }
            Self::LogNormal { mu, sigma } => {
                let s2 = sigma * sigma;
                s2.exp_m1() * (2.0 * mu + s2).exp()
            }
            Self::Exponential { scale } => scale * scale,
            Self::Uniform { a, b } => (b - a).powi(2) / 12.0,
            Self::Gamma { alpha, scale } => alpha * scale * scale,
            Self::Beta { a, b } => (a * b) / ((a + b).powi(2) * (a + b + 1.0)),
            Self::Poisson { lambda } => lambda,
            Self::Binomial { n, p } => (n as f64) * p * (1.0 - p),
        })
    }
}

/// Invert a monotone positive function `f(x) = target` on `(0, +inf)` using bracketing + bisection/secant.
fn invert_monotone_positive<F: Fn(f64) -> f64>(
    f: F,
    target: f64,
    init: f64,
    increasing: bool,
) -> Result<f64, NumError> {
    let mut lo = 0.0_f64;
    let mut hi = init.max(1e-8);
    // Expand upper bracket until target is bracketed
    let mut f_hi = f(hi);
    for _ in 0..200 {
        let bracketed = if increasing {
            f_hi >= target
        } else {
            f_hi <= target
        };
        if bracketed {
            break;
        }
        lo = hi;
        hi *= 2.0;
        if !hi.is_finite() {
            return Err(NumError::ConvergenceFailed(
                "Failed to bracket quantile".to_owned(),
            ));
        }
        f_hi = f(hi);
    }
    // Refine lower bracket if init was already past target
    let mut f_lo = f(lo);
    if lo == 0.0 {
        let mut probe = hi * 0.5;
        for _ in 0..80 {
            let fp = f(probe);
            let still_past = if increasing { fp >= target } else { fp <= target };
            if still_past {
                hi = probe;
                probe *= 0.5;
                if probe < 1e-300 {
                    break;
                }
            } else {
                lo = probe;
                f_lo = fp;
                break;
            }
        }
    }
    let _ = f_lo;

    for _ in 0..120 {
        let mid = 0.5 * (lo + hi);
        if (hi - lo) <= 1e-14 * mid.abs().max(1e-15) {
            return Ok(mid);
        }
        let fm = f(mid);
        let go_right = if increasing { fm < target } else { fm > target };
        if go_right {
            lo = mid;
        } else {
            hi = mid;
        }
    }
    Ok(0.5 * (lo + hi))
}

// ---------------------------------------------------------------------------
// Descriptive Statistics & Regressions
// ---------------------------------------------------------------------------

fn validate_non_empty_finite(x: &[f64], label: &str) -> Result<(), NumError> {
    if x.is_empty() {
        return Err(NumError::InvalidInput(format!("{label} must be non-empty")));
    }
    if x.iter().any(|v| !v.is_finite()) {
        return Err(NumError::InvalidInput(format!(
            "{label} contains non-finite values"
        )));
    }
    Ok(())
}

/// Arithmetic mean.
pub fn mean(x: &[f64]) -> Result<f64, NumError> {
    validate_non_empty_finite(x, "x")?;
    Ok(x.iter().sum::<f64>() / (x.len() as f64))
}

/// Variance with `ddof` degrees of freedom (`0` for population, `1` for sample).
pub fn variance(x: &[f64], ddof: usize) -> Result<f64, NumError> {
    validate_non_empty_finite(x, "x")?;
    if x.len() <= ddof {
        return Err(NumError::InvalidInput(format!(
            "Variance requires len(x) > ddof (got len={}, ddof={ddof})",
            x.len()
        )));
    }
    let m = mean(x)?;
    // Two-pass compensated variance for numerical stability
    let mut s2 = 0.0;
    let mut comp = 0.0;
    for &v in x {
        let d = v - m;
        s2 += d * d;
        comp += d;
    }
    let denom = (x.len() - ddof) as f64;
    Ok(((s2 - (comp * comp) / (x.len() as f64)) / denom).max(0.0))
}

/// Standard deviation with `ddof` degrees of freedom.
pub fn std_dev(x: &[f64], ddof: usize) -> Result<f64, NumError> {
    Ok(variance(x, ddof)?.sqrt())
}

/// Quantile `q in [0, 1]` using NumPy/SciPy default linear interpolation (`i + g * (x[i+1] - x[i])`),
/// computed in `O(N)` expected time via `select_nth_unstable_by`.
pub fn quantile(x: &[f64], q: f64) -> Result<f64, NumError> {
    validate_non_empty_finite(x, "x")?;
    if !q.is_finite() || !(0.0..=1.0).contains(&q) {
        return Err(NumError::InvalidInput(format!(
            "Quantile q must be in [0, 1], got {q}"
        )));
    }
    let n = x.len();
    if n == 1 {
        return Ok(x[0]);
    }
    let mut work = x.to_vec();
    let pos = q * ((n - 1) as f64);
    let lo = pos.floor() as usize;
    let hi = pos.ceil() as usize;
    let frac = pos - (lo as f64);
    let (_, lo_val, right) = work.select_nth_unstable_by(lo, f64::total_cmp);
    let v_lo = *lo_val;
    if lo == hi {
        return Ok(v_lo);
    }
    let v_hi = right.iter().copied().fold(f64::INFINITY, f64::min);
    Ok(v_lo + frac * (v_hi - v_lo))
}

/// Sample median (`quantile(x, 0.5)`).
pub fn median(x: &[f64]) -> Result<f64, NumError> {
    quantile(x, 0.5)
}

/// Pearson correlation coefficient `(r, two_sided_p_value)` matching `scipy.stats.pearsonr`.
pub fn pearsonr(x: &[f64], y: &[f64]) -> Result<(f64, f64), NumError> {
    validate_non_empty_finite(x, "x")?;
    validate_non_empty_finite(y, "y")?;
    if x.len() != y.len() || x.len() < 2 {
        return Err(NumError::InvalidInput(
            "pearsonr requires equal-length vectors with len >= 2".to_owned(),
        ));
    }
    let n = x.len();
    let mx = mean(x)?;
    let my = mean(y)?;
    let mut sxx = 0.0;
    let mut syy = 0.0;
    let mut sxy = 0.0;
    for (&xi, &yi) in x.iter().zip(y.iter()) {
        let dx = xi - mx;
        let dy = yi - my;
        sxx += dx * dx;
        syy += dy * dy;
        sxy += dx * dy;
    }
    if sxx == 0.0 || syy == 0.0 {
        return Err(NumError::InvalidInput(
            "pearsonr undefined for constant input vector".to_owned(),
        ));
    }
    let r = (sxy / (sxx * syy).sqrt()).clamp(-1.0, 1.0);
    if n == 2 {
        return Ok((r, 1.0));
    }
    let p_val = if (1.0 - r * r) <= 1e-30 {
        0.0
    } else {
        let df = (n - 2) as f64;
        let t_stat = r.abs() * (df / (1.0 - r * r)).sqrt();
        (2.0 * Distribution::StudentT { df }.sf(t_stat)?).clamp(0.0, 1.0)
    };
    Ok((r, p_val))
}

/// Linear regression result matching `scipy.stats.linregress`.
#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
pub struct LinRegressResult {
    pub slope: f64,
    pub intercept: f64,
    pub r_value: f64,
    pub p_value: f64,
    pub std_err: f64,
    pub intercept_stderr: f64,
}

/// Ordinary least-squares simple linear regression `y = slope * x + intercept`.
pub fn linregress(x: &[f64], y: &[f64]) -> Result<LinRegressResult, NumError> {
    validate_non_empty_finite(x, "x")?;
    validate_non_empty_finite(y, "y")?;
    if x.len() != y.len() || x.len() < 2 {
        return Err(NumError::InvalidInput(
            "linregress requires equal-length vectors with len >= 2".to_owned(),
        ));
    }
    let n = x.len();
    let nf = n as f64;
    let mx = mean(x)?;
    let my = mean(y)?;
    let mut sxx = 0.0;
    let mut syy = 0.0;
    let mut sxy = 0.0;
    for (&xi, &yi) in x.iter().zip(y.iter()) {
        let dx = xi - mx;
        let dy = yi - my;
        sxx += dx * dx;
        syy += dy * dy;
        sxy += dx * dy;
    }
    if sxx == 0.0 {
        return Err(NumError::InvalidInput(
            "linregress cannot fit when all x values are identical".to_owned(),
        ));
    }
    let slope = sxy / sxx;
    let intercept = my - slope * mx;
    let r_value = if syy == 0.0 {
        0.0
    } else {
        (sxy / (sxx * syy).sqrt()).clamp(-1.0, 1.0)
    };
    let (p_value, std_err, intercept_stderr) = if n == 2 {
        (0.0, 0.0, 0.0)
    } else {
        let df = (n - 2) as f64;
        let p_val = if (1.0 - r_value * r_value) <= 1e-30 {
            0.0
        } else {
            let t_stat = r_value.abs() * (df / (1.0 - r_value * r_value)).sqrt();
            (2.0 * Distribution::StudentT { df }.sf(t_stat)?).clamp(0.0, 1.0)
        };
        let ss_res = (syy - slope * sxy).max(0.0);
        let mse = ss_res / df;
        let se_slope = (mse / sxx).sqrt();
        let se_int = (mse * (1.0 / nf + (mx * mx) / sxx)).sqrt();
        (p_val, se_slope, se_int)
    };

    Ok(LinRegressResult {
        slope,
        intercept,
        r_value,
        p_value,
        std_err,
        intercept_stderr,
    })
}

/// Polynomial least-squares fit returning coefficients in descending powers `[c_d, ..., c_0]`
/// (matches `numpy.polyfit`), using column scaling for numerical stability.
pub fn polyfit(x: &[f64], y: &[f64], deg: usize) -> Result<Vec<f64>, NumError> {
    validate_non_empty_finite(x, "x")?;
    validate_non_empty_finite(y, "y")?;
    if x.len() != y.len() {
        return Err(NumError::InvalidInput(
            "polyfit requires x and y of equal length".to_owned(),
        ));
    }
    let m = x.len();
    let cols = deg + 1;
    if m < cols {
        return Err(NumError::InvalidInput(format!(
            "polyfit degree {deg} requires at least {cols} data points, got {m}"
        )));
    }
    // Build column-scaled Vandermonde matrix in descending powers
    let mut v = Matrix::zeros(m, cols);
    for (r, &xr) in x.iter().enumerate() {
        let mut p = 1.0_f64;
        for j in (0..cols).rev() {
            v.set(r, j, p);
            p *= xr;
        }
    }
    let mut col_norms = vec![1.0_f64; cols];
    for (c, norm_slot) in col_norms.iter_mut().enumerate().take(cols) {
        let mut s2 = 0.0;
        for r in 0..m {
            let val = v.get(r, c);
            s2 += val * val;
        }
        let nrm = s2.sqrt();
        if nrm > 0.0 {
            *norm_slot = nrm;
            for r in 0..m {
                v.set(r, c, v.get(r, c) / nrm);
            }
        }
    }
    let ls = lstsq(&v, y, None, false, 1e-6)?;
    let coeffs: Vec<f64> = ls
        .x
        .into_iter()
        .zip(col_norms)
        .map(|(val, s)| val / s)
        .collect();
    Ok(coeffs)
}
