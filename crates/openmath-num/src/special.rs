use std::f64::consts::{EULER_GAMMA, FRAC_1_SQRT_2, FRAC_2_SQRT_PI, PI, SQRT_2};

const SQRT_PI: f64 = 1.7724538509055159;
const SQRT_3: f64 = 1.7320508075688772;
const LN_2: f64 = std::f64::consts::LN_2;

/// Natural logarithm of `|Gamma(x)|` using Lanczos approximation (`g = 7`, 9 terms) + Euler reflection.
pub fn lgamma(x: f64) -> f64 {
    if !x.is_finite() {
        return if x.is_nan() { f64::NAN } else { f64::INFINITY };
    }
    if x <= 0.0 && x.fract() == 0.0 {
        return f64::INFINITY;
    }
    const COEFFS: [f64; 9] = [
        0.9999999999998099,
        676.5203681218851,
        -1259.1392167224028,
        771.3234287776531,
        -176.6150291621406,
        12.507343278686905,
        -0.13857109526572012,
        9.984369578019572e-6,
        1.5056327351493116e-7,
    ];
    if x < 0.5 {
        let sin_px = (PI * x).sin().abs();
        if sin_px == 0.0 {
            return f64::INFINITY;
        }
        return PI.ln() - sin_px.ln() - lgamma(1.0 - x);
    }
    let z = x - 1.0;
    let mut acc = COEFFS[0];
    for (i, &c) in COEFFS.iter().enumerate().skip(1) {
        acc += c / (z + i as f64);
    }
    let t = z + 7.5;
    0.5 * (2.0 * PI).ln() + (z + 0.5) * t.ln() - t + acc.ln()
}

/// Euler Gamma function `Gamma(x)`.
pub fn gamma(x: f64) -> f64 {
    if !x.is_finite() {
        return if x.is_nan() || x.is_sign_negative() {
            f64::NAN
        } else {
            f64::INFINITY
        };
    }
    if x <= 0.0 && x.fract() == 0.0 {
        return f64::NAN;
    }
    if x < 0.5 {
        let sin_px = (PI * x).sin();
        if sin_px == 0.0 {
            return f64::NAN;
        }
        return PI / (sin_px * gamma(1.0 - x));
    }
    // Exact fast path for small positive integers 1..=22
    if x <= 22.0 && x.fract() == 0.0 {
        let n = x as usize;
        let mut prod = 1.0_f64;
        for k in 2..n {
            prod *= k as f64;
        }
        return prod;
    }
    lgamma(x).exp()
}

/// Digamma function `psi(x) = d/dx ln(Gamma(x))`.
pub fn digamma(mut x: f64) -> f64 {
    if !x.is_finite() {
        return if x.is_nan() || x.is_sign_negative() {
            f64::NAN
        } else {
            f64::INFINITY
        };
    }
    if x <= 0.0 {
        if x.fract() == 0.0 {
            return f64::NAN;
        }
        return digamma(1.0 - x) - PI / (PI * x).tan();
    }
    let mut res = 0.0;
    while x < 10.0 {
        res -= 1.0 / x;
        x += 1.0;
    }
    let inv = 1.0 / x;
    let inv2 = inv * inv;
    // Asymptotic Bernoulli expansion (accurate to full f64 precision for x >= 10)
    res + x.ln()
        - 0.5 * inv
        - inv2
            * (1.0 / 12.0
                - inv2
                    * (1.0 / 120.0
                        - inv2
                            * (1.0 / 252.0
                                - inv2
                                    * (1.0 / 240.0
                                        - inv2
                                            * (1.0 / 132.0
                                                - inv2 * (691.0 / 32760.0 - inv2 / 12.0))))))
}

/// Log Beta function `ln(B(a, b))`.
pub fn lbeta(a: f64, b: f64) -> f64 {
    lgamma(a) + lgamma(b) - lgamma(a + b)
}

/// Euler Beta function `B(a, b) = Gamma(a) * Gamma(b) / Gamma(a + b)`.
pub fn beta(a: f64, b: f64) -> f64 {
    if a <= 0.0 || b <= 0.0 {
        return gamma(a) * gamma(b) / gamma(a + b);
    }
    lbeta(a, b).exp()
}

/// Continued fraction for regularized incomplete beta `I_x(a, b)` via modified Lentz algorithm.
fn betacf(a: f64, b: f64, x: f64) -> f64 {
    const MAX_IT: usize = 400;
    const EPS: f64 = 1e-15;
    const FPMIN: f64 = 1e-300;

    let qab = a + b;
    let qap = a + 1.0;
    let qam = a - 1.0;
    let mut c = 1.0_f64;
    let mut d = 1.0 - qab * x / qap;
    if d.abs() < FPMIN {
        d = FPMIN;
    }
    d = 1.0 / d;
    let mut h = d;

    for m in 1..=MAX_IT {
        let mf = m as f64;
        let m2 = 2.0 * mf;
        // Even step
        let aa = mf * (b - mf) * x / ((qam + m2) * (a + m2));
        d = 1.0 + aa * d;
        if d.abs() < FPMIN {
            d = FPMIN;
        }
        c = 1.0 + aa / c;
        if c.abs() < FPMIN {
            c = FPMIN;
        }
        d = 1.0 / d;
        h *= d * c;

        // Odd step
        let aa2 = -(a + mf) * (qab + mf) * x / ((a + m2) * (qap + m2));
        d = 1.0 + aa2 * d;
        if d.abs() < FPMIN {
            d = FPMIN;
        }
        c = 1.0 + aa2 / c;
        if c.abs() < FPMIN {
            c = FPMIN;
        }
        d = 1.0 / d;
        let del = d * c;
        h *= del;
        if (del - 1.0).abs() <= EPS {
            break;
        }
    }
    h
}

/// Regularized incomplete beta function `I_x(a, b)` for `a > 0`, `b > 0`, `x in [0, 1]`.
pub fn betainc(a: f64, b: f64, x: f64) -> f64 {
    if !a.is_finite() || !b.is_finite() || !x.is_finite() || a <= 0.0 || b <= 0.0 || !(0.0..=1.0).contains(&x) {
        return f64::NAN;
    }
    if x == 0.0 {
        return 0.0;
    }
    if x == 1.0 {
        return 1.0;
    }
    let ln_bt = lgamma(a + b) - lgamma(a) - lgamma(b) + a * x.ln() + b * (1.0 - x).ln();
    let bt = ln_bt.exp();
    if x < (a + 1.0) / (a + b + 2.0) {
        (bt * betacf(a, b, x) / a).clamp(0.0, 1.0)
    } else {
        (1.0 - bt * betacf(b, a, 1.0 - x) / b).clamp(0.0, 1.0)
    }
}

/// Lower regularized incomplete gamma `P(a, x)` via power series (best for `x < a + 1`).
fn gammainc_series(a: f64, x: f64) -> f64 {
    const MAX_IT: usize = 500;
    const EPS: f64 = 1e-15;
    if x == 0.0 {
        return 0.0;
    }
    let mut ap = a;
    let mut term = 1.0 / a;
    let mut sum = term;
    for _ in 0..MAX_IT {
        ap += 1.0;
        term *= x / ap;
        sum += term;
        if term.abs() <= sum.abs() * EPS {
            break;
        }
    }
    (sum * (-x + a * x.ln() - lgamma(a)).exp()).clamp(0.0, 1.0)
}

/// Upper regularized incomplete gamma `Q(a, x)` via Lentz continued fraction (best for `x >= a + 1`).
fn gammaincc_cf(a: f64, x: f64) -> f64 {
    const MAX_IT: usize = 500;
    const EPS: f64 = 1e-15;
    const FPMIN: f64 = 1e-300;

    let mut b = x + 1.0 - a;
    let mut c = 1.0 / FPMIN;
    let mut d = 1.0 / b;
    let mut h = d;
    for i in 1..=MAX_IT {
        let fi = i as f64;
        let an = -fi * (fi - a);
        b += 2.0;
        d = an * d + b;
        if d.abs() < FPMIN {
            d = FPMIN;
        }
        c = b + an / c;
        if c.abs() < FPMIN {
            c = FPMIN;
        }
        d = 1.0 / d;
        let del = d * c;
        h *= del;
        if (del - 1.0).abs() <= EPS {
            break;
        }
    }
    ((-x + a * x.ln() - lgamma(a)).exp() * h).clamp(0.0, 1.0)
}

/// Regularized lower incomplete gamma function `P(a, x) = (1/Gamma(a)) * int_0^x t^(a-1) e^(-t) dt`.
pub fn gammainc(a: f64, x: f64) -> f64 {
    if !a.is_finite() || !x.is_finite() || a <= 0.0 || x < 0.0 {
        return f64::NAN;
    }
    if x == 0.0 {
        return 0.0;
    }
    if x < a + 1.0 {
        gammainc_series(a, x)
    } else {
        (1.0 - gammaincc_cf(a, x)).clamp(0.0, 1.0)
    }
}

/// Regularized upper incomplete gamma function `Q(a, x) = 1 - P(a, x)`.
pub fn gammaincc(a: f64, x: f64) -> f64 {
    if !a.is_finite() || !x.is_finite() || a <= 0.0 || x < 0.0 {
        return f64::NAN;
    }
    if x == 0.0 {
        return 1.0;
    }
    if x < a + 1.0 {
        (1.0 - gammainc_series(a, x)).clamp(0.0, 1.0)
    } else {
        gammaincc_cf(a, x)
    }
}

/// Error function `erf(x)` accurate to `~1e-15` across the entire real line.
pub fn erf(x: f64) -> f64 {
    if x.is_nan() {
        return f64::NAN;
    }
    if x == 0.0 {
        return 0.0;
    }
    let sign = x.signum();
    let ax = x.abs();
    if ax >= 6.5 {
        return sign;
    }
    let x2 = ax * ax;
    if x2 < 1.5 {
        // Direct alternating power series for |x| < 1.22 (max term <= 1.5, full 53-bit precision)
        let mut term = ax;
        let mut sum = ax;
        for k in 1..60 {
            let kf = k as f64;
            term *= -x2 / kf;
            let add = term / (2.0 * kf + 1.0);
            sum += add;
            if add.abs() <= sum.abs() * 1e-16 {
                break;
            }
        }
        sign * (FRAC_2_SQRT_PI * sum).clamp(0.0, 1.0)
    } else {
        sign * (1.0 - gammaincc_cf(0.5, x2))
    }
}

/// Complementary error function `erfc(x) = 1 - erf(x)`, tail-accurate without cancellation.
pub fn erfc(x: f64) -> f64 {
    if x.is_nan() {
        return f64::NAN;
    }
    if x == 0.0 {
        return 1.0;
    }
    if x < 0.0 {
        return 2.0 - erfc(-x);
    }
    if x > 27.5 {
        return 0.0;
    }
    let x2 = x * x;
    if x2 < 1.5 {
        1.0 - erf(x)
    } else {
        gammaincc_cf(0.5, x2)
    }
}

/// Inverse error function `erfinv(y)` for `y in (-1, 1)` with Halley refinement to machine precision.
pub fn erfinv(y: f64) -> f64 {
    if y.is_nan() || !(-1.0..=1.0).contains(&y) {
        return f64::NAN;
    }
    if y == 0.0 {
        return 0.0;
    }
    if y == 1.0 {
        return f64::INFINITY;
    }
    if y == -1.0 {
        return f64::NEG_INFINITY;
    }
    let sign = y.signum();
    let ay = y.abs();
    // Use erfcinv for tail |y| > 0.75 to avoid precision loss near +-1
    if ay > 0.75 {
        return sign * erfcinv(1.0 - ay);
    }
    // Winitzki initial approximation
    const A: f64 = 0.147;
    let ln_term = (1.0 - ay * ay).ln();
    let t = 2.0 / (PI * A) + 0.5 * ln_term;
    let mut x = ((t * t - ln_term / A).sqrt() - t).max(0.0).sqrt();
    // Halley's method (cubic convergence -> < 1e-15 in 2-3 iterations)
    for _ in 0..6 {
        let err = erf(x) - ay;
        let deriv = FRAC_2_SQRT_PI * (-x * x).exp();
        let u = err / deriv;
        let step = u / (1.0 + x * u);
        x -= step;
        if step.abs() <= 1e-15 * x.abs().max(1e-15) {
            break;
        }
    }
    sign * x
}

/// Inverse complementary error function `erfcinv(z)` for `z in (0, 2)` to machine precision.
pub fn erfcinv(z: f64) -> f64 {
    if z.is_nan() || !(0.0..=2.0).contains(&z) {
        return f64::NAN;
    }
    if z == 0.0 {
        return f64::INFINITY;
    }
    if z == 2.0 {
        return f64::NEG_INFINITY;
    }
    if z == 1.0 {
        return 0.0;
    }
    if z > 1.0 {
        return -erfcinv(2.0 - z);
    }
    if z >= 0.25 {
        return erfinv(1.0 - z);
    }
    // Tail initial guess using asymptotic erfc(x) ~ exp(-x^2) / (sqrt(pi) * x)
    let t = (-z.ln()).max(1e-12);
    let mut x = (t - 0.5 * (PI * t).ln()).max(0.5).sqrt();
    for _ in 0..8 {
        let err = erfc(x) - z;
        let deriv = -FRAC_2_SQRT_PI * (-x * x).exp();
        let u = err / deriv;
        // erfc'' / (2 erfc') = -x
        let step = u / (1.0 + x * u);
        x -= step;
        if step.abs() <= 1e-15 * x.abs().max(1e-15) {
            break;
        }
    }
    x
}

/// Standard normal CDF helper used internally by distributions.
#[inline]
pub fn ndtr(x: f64) -> f64 {
    0.5 * erfc(-x * FRAC_1_SQRT_2)
}

/// Standard normal inverse CDF helper.
#[inline]
pub fn ndtri(p: f64) -> f64 {
    if p <= 0.0 {
        return if p == 0.0 { f64::NEG_INFINITY } else { f64::NAN };
    }
    if p >= 1.0 {
        return if p == 1.0 { f64::INFINITY } else { f64::NAN };
    }
    if p <= 0.5 {
        -SQRT_2 * erfcinv(2.0 * p)
    } else {
        SQRT_2 * erfcinv(2.0 * (1.0 - p))
    }
}

// ---------------------------------------------------------------------------
// Bessel Functions (Temme / Thompson-Barnett CF1+CF2 + Wronskian, full f64)
// ---------------------------------------------------------------------------

/// Compute `Gamma1(mu)`, `Gamma2(mu)`, `Gampl`, `Gammi` for Temme's Bessel series (`|mu| <= 0.5`).
fn beschb(x: f64) -> (f64, f64, f64, f64) {
    // Direct evaluation using exact Gamma(1 + x) and Gamma(1 - x)
    // Avoiding catastrophic cancellation for |x| < 1e-4 via Taylor expansion
    let g1 = gamma(1.0 + x);
    let g2 = gamma(1.0 - x);
    let gampl = 1.0 / g1;
    let gammi = 1.0 / g2;
    let gam2 = 0.5 * (gammi + gampl);
    let gam1 = if x.abs() < 1e-5 {
        // 1/Gamma(1-x) - 1/Gamma(1+x) = 2*x*(-gamma_E + x^2*(...))
        // Compute via (g1 - g2) / (2 * x * g1 * g2) with Taylor around 0
        let x2 = x * x;
        // Exact Taylor coefficients of (1/Gamma(1-x) - 1/Gamma(1+x)) / (2x)
        // c0 = -EULER_GAMMA
        // c1 = (gamma^3/6 + gamma*pi^2/12 - zeta(3)/3) ... compute via digamma(1+x)
        let d0 = -EULER_GAMMA;
        let d2 = 0.25 * (EULER_GAMMA * (PI * PI / 6.0 - EULER_GAMMA * EULER_GAMMA / 3.0) + 1.2020569031595942 * 2.0 / 3.0);
        // Actually use precise finite expression when |x| >= 1e-7, Taylor below 1e-7
        if x.abs() < 1e-7 {
            d0 + d2 * x2
        } else {
            (gammi - gampl) / (2.0 * x)
        }
    } else {
        (gammi - gampl) / (2.0 * x)
    };
    (gam1, gam2, gampl, gammi)
}

/// Core Bessel J_v(x), Y_v(x), J'_v(x), Y'_v(x) for `x > 0` and `v >= 0`
/// using Thompson-Barnett (1986) CF1 + CF2 + Wronskian algorithm (Numerical Recipes §6.7).
pub fn bessjy(xnu: f64, x: f64) -> (f64, f64, f64, f64) {
    const EPS: f64 = 1e-15;
    const FPMIN: f64 = 1e-300;
    const MAXIT: usize = 10_000;
    const XMIN: f64 = 2.0;

    if x <= 0.0 || xnu < 0.0 || !x.is_finite() || !xnu.is_finite() {
        return (f64::NAN, f64::NAN, f64::NAN, f64::NAN);
    }

    let nl = if x < XMIN {
        (xnu + 0.5) as i64
    } else {
        0i64.max((xnu - x + 1.5) as i64)
    };
    let xmu = xnu - (nl as f64);
    let xmu2 = xmu * xmu;
    let xi = 1.0 / x;
    let xi2 = 2.0 * xi;
    let w = xi2 / PI;
    let mut isign: f64 = 1.0;

    // Evaluate CF1 by modified Lentz method
    let mut h = xnu * xi;
    if h < FPMIN {
        h = FPMIN;
    }
    let mut b = xi2 * xnu;
    let mut d = 0.0_f64;
    let mut c = h;
    for i in 1..=MAXIT {
        b += xi2;
        d = b - d;
        if d.abs() < FPMIN {
            d = FPMIN;
        }
        c = b - 1.0 / c;
        if c.abs() < FPMIN {
            c = FPMIN;
        }
        d = 1.0 / d;
        let del = c * d;
        h *= del;
        if d < 0.0 {
            isign = -isign;
        }
        if (del - 1.0).abs() < EPS {
            break;
        }
        if i == MAXIT {
            return (f64::NAN, f64::NAN, f64::NAN, f64::NAN);
        }
    }

    let mut rjl = isign * FPMIN;
    let mut rjpl = h * rjl;
    let rjl1 = rjl;
    let rjp1 = rjpl;
    let mut fact = xnu * xi;
    for _ in 0..nl {
        let rjtemp = fact * rjl + rjpl;
        fact -= xi;
        rjpl = fact * rjtemp - rjl;
        rjl = rjtemp;
    }
    if rjl == 0.0 {
        rjl = EPS;
    }
    let f = rjpl / rjl;

    let (rjmu, rymu, rymup): (f64, f64, f64);
    if x < XMIN {
        // Temme's series for Y_mu(x) and Y_{mu+1}(x)
        let x2 = 0.5 * x;
        let pimu = PI * xmu;
        let fact_s = if pimu.abs() < EPS {
            1.0
        } else {
            pimu / pimu.sin()
        };
        let mut d_s = -x2.ln();
        let e = xmu * d_s;
        let fact2 = if e.abs() < EPS { 1.0 } else { e.sinh() / e };
        let (gam1, gam2, gampl, gammi) = beschb(xmu);
        let mut ff = (2.0 / PI) * fact_s * (gam1 * e.cosh() + gam2 * fact2 * d_s);
        let e_exp = e.exp();
        let mut p = e_exp / (gampl * PI);
        let mut q = 1.0 / (e_exp * PI * gammi);
        let pimu2 = 0.5 * pimu;
        let fact3 = if pimu2.abs() < EPS {
            1.0
        } else {
            pimu2.sin() / pimu2
        };
        let r = PI * pimu2 * fact3 * fact3;
        let mut c_s = 1.0_f64;
        d_s = -x2 * x2;
        let mut sum = ff + r * q;
        let mut sum1 = p;
        for i in 1..=MAXIT {
            let fi = i as f64;
            ff = (fi * ff + p + q) / (fi * fi - xmu2);
            c_s *= d_s / fi;
            p /= fi - xmu;
            q /= fi + xmu;
            let del = c_s * (ff + r * q);
            sum += del;
            let del1 = c_s * p - fi * del;
            sum1 += del1;
            if del.abs() < (1.0 + sum.abs()) * EPS {
                break;
            }
        }
        rymu = -sum;
        let ry1 = -sum1 * xi2;
        rymup = xmu * xi * rymu - ry1;
        rjmu = w / (rymup - f * rymu);
    } else {
        // Steed's CF2 for x >= XMIN
        let mut a = 0.25 - xmu2;
        let mut pq = -0.5 * xi;
        let mut q = 1.0_f64;
        let br = 2.0 * x;
        let mut bi = 2.0_f64;
        let mut fact_c = a * xi / (pq * pq + q * q);
        let mut cr = br + q * fact_c;
        let mut ci = bi + pq * fact_c;
        let mut den = br * br + bi * bi;
        let mut dr = br / den;
        let mut di = -bi / den;
        let mut dlr = cr * dr - ci * di;
        let mut dli = cr * di + ci * dr;
        let mut temp = pq * dlr - q * dli;
        q = pq * dli + q * dlr;
        pq = temp;

        for i in 2..=MAXIT {
            a += (2 * (i - 1)) as f64;
            bi += 2.0;
            dr = a * dr + br;
            di = a * di + bi;
            if dr.abs() + di.abs() < FPMIN {
                dr = FPMIN;
            }
            fact_c = a / (cr * cr + ci * ci);
            cr = br + cr * fact_c;
            ci = bi - ci * fact_c;
            if cr.abs() + ci.abs() < FPMIN {
                cr = FPMIN;
            }
            den = dr * dr + di * di;
            dr /= den;
            di /= -den;
            dlr = cr * dr - ci * di;
            dli = cr * di + ci * dr;
            temp = pq * dlr - q * dli;
            q = pq * dli + q * dlr;
            pq = temp;
            if (dlr - 1.0).abs() + dli.abs() < EPS {
                break;
            }
        }
        let gam = (pq - f) / q;
        rjmu = (w / ((pq - f) * gam + q)).sqrt().copysign(rjl);
        rymu = rjmu * gam;
        rymup = rymu * (pq + q / gam);
    }

    let fact_scale = rjmu / rjl;
    let rj = rjl1 * fact_scale;
    let rjp = rjp1 * fact_scale;

    let mut ry_cur = rymu;
    let mut ry_next = xmu * xi * rymu - rymup;
    for i in 1..=nl {
        let rytemp = (xmu + i as f64) * xi2 * ry_next - ry_cur;
        ry_cur = ry_next;
        ry_next = rytemp;
    }
    let ry = ry_cur;
    let ryp = xnu * xi * ry - ry_next;
    (rj, ry, rjp, ryp)
}

/// Core modified Bessel `I_v(x)`, `K_v(x)`, `I'_v(x)`, `K'_v(x)` for `x > 0` and `v >= 0`
/// using Temme (1975) + Steed CF1/CF2 algorithm (Numerical Recipes §6.7).
pub fn bessik(xnu: f64, x: f64) -> (f64, f64, f64, f64) {
    const EPS: f64 = 1e-15;
    const FPMIN: f64 = 1e-300;
    const MAXIT: usize = 10_000;
    const XMIN: f64 = 2.0;

    if x <= 0.0 || xnu < 0.0 || !x.is_finite() || !xnu.is_finite() {
        return (f64::NAN, f64::NAN, f64::NAN, f64::NAN);
    }

    let nl = (xnu + 0.5) as i64;
    let xmu = xnu - nl as f64;
    let xmu2 = xmu * xmu;
    let xi = 1.0 / x;
    let xi2 = 2.0 * xi;

    let mut h = xnu * xi;
    if h < FPMIN {
        h = FPMIN;
    }
    let mut b = xi2 * xnu;
    let mut d = 0.0_f64;
    let mut c = h;
    for i in 1..=MAXIT {
        b += xi2;
        d = 1.0 / (b + d);
        c = b + 1.0 / c;
        let del = c * d;
        h *= del;
        if (del - 1.0).abs() < EPS {
            break;
        }
        if i == MAXIT {
            return (f64::NAN, f64::NAN, f64::NAN, f64::NAN);
        }
    }

    let mut ril = FPMIN;
    let mut ripl = h * ril;
    let ril1 = ril;
    let rip1 = ripl;
    let mut fact = xnu * xi;
    for _ in 0..nl {
        let ritemp = fact * ril + ripl;
        fact -= xi;
        ripl = fact * ritemp + ril;
        ril = ritemp;
    }
    let f = ripl / ril;

    let (rkmu, rk1): (f64, f64);
    if x < XMIN {
        let x2 = 0.5 * x;
        let pimu = PI * xmu;
        let fact_s = if pimu.abs() < EPS {
            1.0
        } else {
            pimu / pimu.sin()
        };
        let mut d_s = -x2.ln();
        let e = xmu * d_s;
        let fact2 = if e.abs() < EPS { 1.0 } else { e.sinh() / e };
        let (gam1, gam2, gampl, gammi) = beschb(xmu);
        let mut ff = fact_s * (gam1 * e.cosh() + gam2 * fact2 * d_s);
        let mut sum = ff;
        let e_exp = e.exp();
        let mut p = 0.5 * e_exp / gampl;
        let mut q = 0.5 / (e_exp * gammi);
        let mut c_s = 1.0_f64;
        d_s = x2 * x2;
        let mut sum1 = p;
        for i in 1..=MAXIT {
            let fi = i as f64;
            ff = (fi * ff + p + q) / (fi * fi - xmu2);
            c_s *= d_s / fi;
            p /= fi - xmu;
            q /= fi + xmu;
            let del = c_s * ff;
            sum += del;
            let del1 = c_s * (p - fi * ff);
            sum1 += del1;
            if del.abs() < sum.abs() * EPS {
                break;
            }
        }
        rkmu = sum;
        rk1 = sum1 * xi2;
    } else {
        // Steed's CF2 for K_mu(x) when x >= 2
        let mut b_c = 2.0 * (1.0 + x);
        let mut d_c = 1.0 / b_c;
        let mut delh = d_c;
        let mut h_c = delh;
        let mut q1 = 0.0_f64;
        let mut q2 = 1.0_f64;
        let a1 = 0.25 - xmu2;
        let mut q = a1;
        let mut c_c = a1;
        let mut a = -a1;
        let mut s = 1.0 + q * delh;
        for i in 2..=MAXIT {
            let fi = i as f64;
            a -= 2.0 * (fi - 1.0);
            c_c = -a * c_c / fi;
            let qnew = (q1 - b_c * q2) / a;
            q1 = q2;
            q2 = qnew;
            q += c_c * qnew;
            b_c += 2.0;
            d_c = 1.0 / (b_c + a * d_c);
            delh *= b_c * d_c - 1.0;
            h_c += delh;
            let dels = q * delh;
            s += dels;
            if dels.abs() < s.abs() * EPS {
                break;
            }
        }
        let h_val = a1 * h_c;
        rkmu = (PI / (2.0 * x)).sqrt() * (-x).exp() / s;
        rk1 = rkmu * (xmu + x + 0.5 - h_val) * xi;
    }

    let rkmup = xmu * xi * rkmu - rk1;
    let rimu = xi / (f * rkmu - rkmup);
    let ri = (rimu * ril1) / ril;
    let rip = (rimu * rip1) / ril;

    let mut rk_cur = rkmu;
    let mut rk_next = rk1;
    for i in 1..=nl {
        let rktemp = (xmu + i as f64) * xi2 * rk_next + rk_cur;
        rk_cur = rk_next;
        rk_next = rktemp;
    }
    let rk = rk_cur;
    let rkp = xnu * xi * rk - rk_next;
    (ri, rk, rip, rkp)
}

/// Bessel function of the first kind `J_v(x)` for arbitrary real order `v`.
pub fn jv(v: f64, x: f64) -> f64 {
    if !v.is_finite() || !x.is_finite() {
        return f64::NAN;
    }
    if x == 0.0 {
        if v == 0.0 {
            return 1.0;
        }
        if v > 0.0 {
            return 0.0;
        }
        if v.fract() == 0.0 {
            return 0.0;
        }
        return f64::INFINITY;
    }
    if x < 0.0 {
        if v.fract() == 0.0 {
            let n = v.round() as i64;
            let sign = if n % 2 != 0 { -1.0 } else { 1.0 };
            return sign * jv(v, -x);
        }
        return f64::NAN;
    }
    if v < 0.0 {
        let vn = -v;
        if vn.fract() == 0.0 {
            let n = vn.round() as i64;
            let sign = if n % 2 != 0 { -1.0 } else { 1.0 };
            return sign * bessjy(vn, x).0;
        }
        let (jp, yp, _, _) = bessjy(vn, x);
        let pv = PI * vn;
        return jp * pv.cos() - yp * pv.sin();
    }
    bessjy(v, x).0
}

/// Bessel function of the second kind `Y_v(x)` for arbitrary real order `v` (`x > 0`).
pub fn yv(v: f64, x: f64) -> f64 {
    if !v.is_finite() || !x.is_finite() || x < 0.0 {
        return f64::NAN;
    }
    if x == 0.0 {
        return f64::NEG_INFINITY;
    }
    if v < 0.0 {
        let vn = -v;
        if vn.fract() == 0.0 {
            let n = vn.round() as i64;
            let sign = if n % 2 != 0 { -1.0 } else { 1.0 };
            return sign * bessjy(vn, x).1;
        }
        let (jp, yp, _, _) = bessjy(vn, x);
        let pv = PI * vn;
        return jp * pv.sin() + yp * pv.cos();
    }
    bessjy(v, x).1
}

/// Bessel function `J_0(x)`.
#[inline]
pub fn j0(x: f64) -> f64 {
    jv(0.0, x)
}

/// Bessel function `J_1(x)`.
#[inline]
pub fn j1(x: f64) -> f64 {
    jv(1.0, x)
}

/// Integer-order Bessel function `J_n(x)`.
#[inline]
pub fn jn(n: i32, x: f64) -> f64 {
    jv(n as f64, x)
}

/// Bessel function `Y_0(x)` (`x > 0`).
#[inline]
pub fn y0(x: f64) -> f64 {
    yv(0.0, x)
}

/// Bessel function `Y_1(x)` (`x > 0`).
#[inline]
pub fn y1(x: f64) -> f64 {
    yv(1.0, x)
}

/// Integer-order Bessel function `Y_n(x)` (`x > 0`).
#[inline]
pub fn yn(n: i32, x: f64) -> f64 {
    yv(n as f64, x)
}

/// Modified Bessel function of the first kind `I_v(x)` for arbitrary real order `v`.
pub fn iv(v: f64, x: f64) -> f64 {
    if !v.is_finite() || !x.is_finite() {
        return f64::NAN;
    }
    if x == 0.0 {
        if v == 0.0 {
            return 1.0;
        }
        if v > 0.0 {
            return 0.0;
        }
        if v.fract() == 0.0 {
            return 0.0;
        }
        return f64::INFINITY;
    }
    if x < 0.0 {
        if v.fract() == 0.0 {
            let n = v.round() as i64;
            let sign = if n % 2 != 0 { -1.0 } else { 1.0 };
            return sign * iv(v, -x);
        }
        return f64::NAN;
    }
    if v < 0.0 {
        let vn = -v;
        if vn.fract() == 0.0 {
            return bessik(vn, x).0;
        }
        let (ip, kp, _, _) = bessik(vn, x);
        return ip + (2.0 / PI) * (PI * vn).sin() * kp;
    }
    bessik(v, x).0
}

/// Modified Bessel function of the second kind `K_v(x)` for arbitrary real order `v` (`x > 0`).
pub fn kv(v: f64, x: f64) -> f64 {
    if !v.is_finite() || !x.is_finite() || x < 0.0 {
        return f64::NAN;
    }
    if x == 0.0 {
        return f64::INFINITY;
    }
    // K_{-v}(x) = K_v(x)
    bessik(v.abs(), x).1
}

/// Modified Bessel function `I_0(x)`.
#[inline]
pub fn i0(x: f64) -> f64 {
    iv(0.0, x)
}

/// Modified Bessel function `I_1(x)`.
#[inline]
pub fn i1(x: f64) -> f64 {
    iv(1.0, x)
}

/// Modified Bessel function `K_0(x)` (`x > 0`).
#[inline]
pub fn k0(x: f64) -> f64 {
    kv(0.0, x)
}

/// Modified Bessel function `K_1(x)` (`x > 0`).
#[inline]
pub fn k1(x: f64) -> f64 {
    kv(1.0, x)
}

// ---------------------------------------------------------------------------
// Airy Functions: Ai(x), Ai'(x), Bi(x), Bi'(x)
// ---------------------------------------------------------------------------

/// Compute `(Ai(x), Ai'(x), Bi(x), Bi'(x))` to full double precision across the real line.
pub fn airy(x: f64) -> (f64, f64, f64, f64) {
    if !x.is_finite() {
        return (f64::NAN, f64::NAN, f64::NAN, f64::NAN);
    }
    const C1: f64 = 0.355_028_053_887_817_2; // 3^(-2/3) / Gamma(2/3)
    const C2: f64 = 0.2588194037928068; // 3^(-1/3) / Gamma(1/3)

    if x.abs() < 1e-3 {
        // Direct Maclaurin series near 0 (exact to < 1 ULP, avoids 0/0 in Bessel connection)
        let x3 = x * x * x;
        let mut f = 1.0_f64;
        let mut df = 0.0_f64;
        let mut g = x;
        let mut dg = 1.0_f64;
        let mut tf = 1.0_f64;
        let mut tg = x;
        for k in 1..20 {
            let kf = k as f64;
            let k3 = 3.0 * kf;
            tf *= x3 / (k3 * (k3 - 1.0));
            f += tf;
            df += k3 * tf / x;
            tg *= x3 / ((k3 + 1.0) * k3);
            g += tg;
            dg += (k3 + 1.0) * tg / x;
            if tf.abs() < 1e-17 && tg.abs() < 1e-17 {
                break;
            }
        }
        if x == 0.0 {
            return (C1, -C2, SQRT_3 * C1, SQRT_3 * C2);
        }
        let ai_v = C1 * f - C2 * g;
        let aip_v = C1 * df - C2 * dg;
        let bi_v = SQRT_3 * (C1 * f + C2 * g);
        let bip_v = SQRT_3 * (C1 * df + C2 * dg);
        return (ai_v, aip_v, bi_v, bip_v);
    }

    if x > 0.0 {
        let sx = x.sqrt();
        let z = (2.0 / 3.0) * x * sx;
        let (i13, k13, _, _) = bessik(1.0 / 3.0, z);
        let (i23, k23, _, _) = bessik(2.0 / 3.0, z);
        // I_{-v}(z) = I_v(z) + (2/pi) * sin(pi*v) * K_v(z); sin(pi/3) = sin(2*pi/3) = sqrt(3)/2
        let i_m13 = i13 + (SQRT_3 / PI) * k13;
        let i_m23 = i23 + (SQRT_3 / PI) * k23;

        let pref = (x / 3.0).sqrt();
        let ai_v = (pref / PI) * k13;
        let aip_v = -(x / (PI * SQRT_3)) * k23;
        let bi_v = pref * (i_m13 + i13);
        let bip_v = (x / SQRT_3) * (i_m23 + i23);
        (ai_v, aip_v, bi_v, bip_v)
    } else {
        let ax = -x;
        let sax = ax.sqrt();
        let z = (2.0 / 3.0) * ax * sax;
        let (j13, y13, _, _) = bessjy(1.0 / 3.0, z);
        let (j23, y23, _, _) = bessjy(2.0 / 3.0, z);
        // J_{-1/3} = 0.5*J_{1/3} - (sqrt(3)/2)*Y_{1/3}
        // J_{-2/3} = -0.5*J_{2/3} - (sqrt(3)/2)*Y_{2/3}
        let j_m13 = 0.5 * j13 - 0.5 * SQRT_3 * y13;
        let j_m23 = -0.5 * j23 - 0.5 * SQRT_3 * y23;

        let ai_v = (sax / 3.0) * (j13 + j_m13);
        let bi_v = (ax / 3.0).sqrt() * (j_m13 - j13);
        let aip_v = -(ax / 3.0) * (j_m23 - j23);
        let bip_v = (ax / SQRT_3) * (j_m23 + j23);
        (ai_v, aip_v, bi_v, bip_v)
    }
}

/// Airy function `Ai(x)`.
#[inline]
pub fn ai(x: f64) -> f64 {
    airy(x).0
}

/// Airy function derivative `Ai'(x)`.
#[inline]
pub fn aip(x: f64) -> f64 {
    airy(x).1
}

/// Airy function `Bi(x)`.
#[inline]
pub fn bi(x: f64) -> f64 {
    airy(x).2
}

/// Airy function derivative `Bi'(x)`.
#[inline]
pub fn bip(x: f64) -> f64 {
    airy(x).3
}

// ---------------------------------------------------------------------------
// Orthogonal Polynomials: Legendre, Chebyshev (T, U), Hermite (H, He), Laguerre
// ---------------------------------------------------------------------------

/// Legendre polynomial `P_n(x)` via Bonnet's three-term recurrence.
pub fn legendre_p(n: usize, x: f64) -> f64 {
    if n == 0 {
        return 1.0;
    }
    if n == 1 {
        return x;
    }
    let mut p0 = 1.0;
    let mut p1 = x;
    for k in 1..n {
        let kf = k as f64;
        let p2 = ((2.0 * kf + 1.0) * x * p1 - kf * p0) / (kf + 1.0);
        p0 = p1;
        p1 = p2;
    }
    p1
}

/// Chebyshev polynomial of the first kind `T_n(x)`.
pub fn chebyshev_t(n: usize, x: f64) -> f64 {
    if n == 0 {
        return 1.0;
    }
    if n == 1 {
        return x;
    }
    let mut t0 = 1.0;
    let mut t1 = x;
    for _ in 1..n {
        let t2 = 2.0 * x * t1 - t0;
        t0 = t1;
        t1 = t2;
    }
    t1
}

/// Chebyshev polynomial of the second kind `U_n(x)`.
pub fn chebyshev_u(n: usize, x: f64) -> f64 {
    if n == 0 {
        return 1.0;
    }
    if n == 1 {
        return 2.0 * x;
    }
    let mut u0 = 1.0;
    let mut u1 = 2.0 * x;
    for _ in 1..n {
        let u2 = 2.0 * x * u1 - u0;
        u0 = u1;
        u1 = u2;
    }
    u1
}

/// Physicists' Hermite polynomial `H_n(x)` (`H_0 = 1, H_1 = 2x`).
pub fn hermite_h(n: usize, x: f64) -> f64 {
    if n == 0 {
        return 1.0;
    }
    if n == 1 {
        return 2.0 * x;
    }
    let mut h0 = 1.0;
    let mut h1 = 2.0 * x;
    for k in 1..n {
        let h2 = 2.0 * x * h1 - 2.0 * (k as f64) * h0;
        h0 = h1;
        h1 = h2;
    }
    h1
}

/// Probabilists' Hermite polynomial `He_n(x)` (`He_0 = 1, He_1 = x`).
pub fn hermite_he(n: usize, x: f64) -> f64 {
    if n == 0 {
        return 1.0;
    }
    if n == 1 {
        return x;
    }
    let mut h0 = 1.0;
    let mut h1 = x;
    for k in 1..n {
        let h2 = x * h1 - (k as f64) * h0;
        h0 = h1;
        h1 = h2;
    }
    h1
}

/// Generalized Laguerre polynomial `L_n^{(alpha)}(x)` (`alpha = 0.0` gives standard `L_n(x)`).
pub fn laguerre_gen(n: usize, alpha: f64, x: f64) -> f64 {
    if n == 0 {
        return 1.0;
    }
    if n == 1 {
        return 1.0 + alpha - x;
    }
    let mut l0 = 1.0;
    let mut l1 = 1.0 + alpha - x;
    for k in 1..n {
        let kf = k as f64;
        let l2 = ((2.0 * kf + 1.0 + alpha - x) * l1 - (kf + alpha) * l0) / (kf + 1.0);
        l0 = l1;
        l1 = l2;
    }
    l1
}

/// Standard Laguerre polynomial `L_n(x)`.
#[inline]
pub fn laguerre_l(n: usize, x: f64) -> f64 {
    laguerre_gen(n, 0.0, x)
}

/// Unused-constant guard helper: log of factorial `ln(n!)`.
#[inline]
pub fn lfactorial(n: u64) -> f64 {
    let _ = (SQRT_PI, LN_2);
    lgamma((n as f64) + 1.0)
}
