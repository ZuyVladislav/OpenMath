use std::cmp::Ordering;
use std::collections::BinaryHeap;

use serde::{Deserialize, Serialize};

use crate::NumError;

/// Gauss-Kronrod quadrature rule choice.
#[derive(Clone, Copy, Debug, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum QuadRule {
    /// 7-point Gauss / 15-point Kronrod rule (exact for polynomials up to degree 23).
    G7K15,
    /// 10-point Gauss / 21-point Kronrod rule (exact for polynomials up to degree 31).
    G10K21,
}

impl QuadRule {
    pub fn parse(s: &str) -> Result<Self, NumError> {
        match s.trim().to_ascii_lowercase().as_str() {
            "" | "g10k21" | "gk21" | "21" => Ok(Self::G10K21),
            "g7k15" | "gk15" | "15" => Ok(Self::G7K15),
            other => Err(NumError::InvalidInput(format!(
                "Unknown quadrature rule '{other}' (expected 'g7k15' or 'g10k21')"
            ))),
        }
    }
}

/// Configuration for adaptive Gauss-Kronrod integration (`quad`).
#[derive(Clone, Debug, Serialize, Deserialize)]
pub struct QuadOptions {
    pub epsabs: f64,
    pub epsrel: f64,
    pub limit: usize,
    pub rule: QuadRule,
    pub points: Vec<f64>,
}

impl Default for QuadOptions {
    fn default() -> Self {
        Self {
            epsabs: 1.49e-8,
            epsrel: 1.49e-8,
            limit: 200,
            rule: QuadRule::G10K21,
            points: Vec::new(),
        }
    }
}

/// Result of numerical quadrature.
#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
pub struct QuadResult {
    pub value: f64,
    pub abserr: f64,
    pub neval: usize,
    pub subdivisions: usize,
}

// ---------------------------------------------------------------------------
// QUADPACK G7K15 abscissae and weights on [0, 1] (symmetric around 0)
// ---------------------------------------------------------------------------
const XGK15: [f64; 8] = [
    0.9914553711208126,
    0.9491079123427585,
    0.8648644233597691,
    0.7415311855993945,
    0.5860872354676911,
    0.4058451513773972,
    0.2077849550078985,
    0.0,
];
const WGK15: [f64; 8] = [
    0.022935322010529224,
    0.06309209262997856,
    0.10479001032225019,
    0.14065325971552592,
    0.1690047266392679,
    0.1903505780647854,
    0.20443294007529889,
    0.20948214108472782,
];
const WG7: [f64; 4] = [
    0.1294849661688697,
    0.27970539148927664,
    0.3818300505051189,
    0.4179591836734694,
];

// ---------------------------------------------------------------------------
// QUADPACK G10K21 abscissae and weights on [0, 1] (symmetric around 0)
// ---------------------------------------------------------------------------
const XGK21: [f64; 11] = [
    0.9956571630258081,
    0.9739065285171717,
    0.9301574913557082,
    0.8650633666889845,
    0.7808177265864169,
    0.6794095682990244,
    0.5627571346686047,
    0.4333953941292472,
    0.2943928627014602,
    0.14887433898163122,
    0.0,
];
const WGK21: [f64; 11] = [
    0.011694638867371874,
    0.032558162307964725,
    0.054755896574351995,
    0.07503967481091996,
    0.0931254545836976,
    0.10938715880229764,
    0.12349197626206585,
    0.13470921731147333,
    0.14277593857706009,
    0.14773910490133849,
    0.1494455540029169,
];
const WG10: [f64; 5] = [
    0.06667134430868814,
    0.1494513491505806,
    0.21908636251598204,
    0.26926671930999635,
    0.29552422471475287,
];

fn eval_gk15<F: FnMut(f64) -> Result<f64, NumError>>(
    f: &mut F,
    a: f64,
    b: f64,
) -> Result<(f64, f64, usize), NumError> {
    let center = 0.5 * (a + b);
    let half_len = 0.5 * (b - a);
    let fc = f(center)?;
    let mut res_g = WG7[3] * fc;
    let mut res_k = WGK15[7] * fc;
    let mut res_abs = res_k.abs();

    let mut fv1 = [0.0_f64; 7];
    let mut fv2 = [0.0_f64; 7];
    for j in 0..7 {
        let absc = half_len * XGK15[j];
        let f1 = f(center - absc)?;
        let f2 = f(center + absc)?;
        fv1[j] = f1;
        fv2[j] = f2;
        let fsum = f1 + f2;
        if j % 2 == 1 {
            res_g += WG7[j / 2] * fsum;
        }
        res_k += WGK15[j] * fsum;
        res_abs += WGK15[j] * (f1.abs() + f2.abs());
    }
    let res_mean = 0.5 * res_k;
    let mut res_asc = WGK15[7] * (fc - res_mean).abs();
    for j in 0..7 {
        res_asc += WGK15[j] * ((fv1[j] - res_mean).abs() + (fv2[j] - res_mean).abs());
    }
    let result = res_k * half_len;
    let mut abserr = ((res_k - res_g) * half_len).abs();
    res_abs *= half_len.abs();
    res_asc *= half_len.abs();
    if res_asc != 0.0 && abserr != 0.0 {
        let scale = (200.0 * abserr / res_asc).powf(1.5);
        abserr = if scale < 1.0 { res_asc * scale } else { res_asc };
    }
    if res_abs > f64::MIN_POSITIVE / (50.0 * f64::EPSILON) {
        abserr = abserr.max(50.0 * f64::EPSILON * res_abs);
    }
    Ok((result, abserr, 15))
}

fn eval_gk21<F: FnMut(f64) -> Result<f64, NumError>>(
    f: &mut F,
    a: f64,
    b: f64,
) -> Result<(f64, f64, usize), NumError> {
    let center = 0.5 * (a + b);
    let half_len = 0.5 * (b - a);
    let fc = f(center)?;
    let mut res_g = 0.0_f64;
    let mut res_k = WGK21[10] * fc;
    let mut res_abs = res_k.abs();

    let mut fv1 = [0.0_f64; 10];
    let mut fv2 = [0.0_f64; 10];
    for j in 0..10 {
        let absc = half_len * XGK21[j];
        let f1 = f(center - absc)?;
        let f2 = f(center + absc)?;
        fv1[j] = f1;
        fv2[j] = f2;
        let fsum = f1 + f2;
        if j % 2 == 1 {
            res_g += WG10[j / 2] * fsum;
        }
        res_k += WGK21[j] * fsum;
        res_abs += WGK21[j] * (f1.abs() + f2.abs());
    }
    let res_mean = 0.5 * res_k;
    let mut res_asc = WGK21[10] * (fc - res_mean).abs();
    for j in 0..10 {
        res_asc += WGK21[j] * ((fv1[j] - res_mean).abs() + (fv2[j] - res_mean).abs());
    }
    let result = res_k * half_len;
    let mut abserr = ((res_k - res_g) * half_len).abs();
    res_abs *= half_len.abs();
    res_asc *= half_len.abs();
    if res_asc != 0.0 && abserr != 0.0 {
        let scale = (200.0 * abserr / res_asc).powf(1.5);
        abserr = if scale < 1.0 { res_asc * scale } else { res_asc };
    }
    if res_abs > f64::MIN_POSITIVE / (50.0 * f64::EPSILON) {
        abserr = abserr.max(50.0 * f64::EPSILON * res_abs);
    }
    Ok((result, abserr, 21))
}

#[derive(Clone, Copy, Debug)]
struct SubInterval {
    a: f64,
    b: f64,
    val: f64,
    err: f64,
}

impl PartialEq for SubInterval {
    fn eq(&self, other: &Self) -> bool {
        self.err == other.err
    }
}
impl Eq for SubInterval {}
impl PartialOrd for SubInterval {
    fn partial_cmp(&self, other: &Self) -> Option<Ordering> {
        Some(self.cmp(other))
    }
}
impl Ord for SubInterval {
    fn cmp(&self, other: &Self) -> Ordering {
        self.err.total_cmp(&other.err)
    }
}

fn quad_finite_segment<F: FnMut(f64) -> Result<f64, NumError>>(
    f: &mut F,
    a: f64,
    b: f64,
    epsabs: f64,
    epsrel: f64,
    limit: usize,
    rule: QuadRule,
) -> Result<QuadResult, NumError> {
    if a == b {
        return Ok(QuadResult {
            value: 0.0,
            abserr: 0.0,
            neval: 0,
            subdivisions: 0,
        });
    }
    let eval_rule = |func: &mut F, lo: f64, hi: f64| match rule {
        QuadRule::G7K15 => eval_gk15(func, lo, hi),
        QuadRule::G10K21 => eval_gk21(func, lo, hi),
    };

    let (val0, err0, n0) = eval_rule(f, a, b)?;
    if !val0.is_finite() {
        return Err(NumError::NumericalInstability(
            "Integrand evaluated to non-finite value".to_owned(),
        ));
    }
    let mut total_val = val0;
    let mut total_err = err0;
    let mut total_neval = n0;
    let mut subdivisions = 1usize;

    let mut heap = BinaryHeap::new();
    heap.push(SubInterval {
        a,
        b,
        val: val0,
        err: err0,
    });

    while total_err > epsabs.max(epsrel * total_val.abs()) && subdivisions < limit {
        let Some(top) = heap.pop() else {
            break;
        };
        let mid = 0.5 * (top.a + top.b);
        if mid == top.a || mid == top.b || (top.b - top.a).abs() <= 1e-14 * top.a.abs().max(top.b.abs()).max(1.0) {
            heap.push(top);
            break;
        }
        let (v1, e1, n1) = eval_rule(f, top.a, mid)?;
        let (v2, e2, n2) = eval_rule(f, mid, top.b)?;
        total_neval += n1 + n2;
        if !v1.is_finite() || !v2.is_finite() {
            return Err(NumError::NumericalInstability(
                "Integrand evaluated to non-finite value during subdivision".to_owned(),
            ));
        }
        total_val += (v1 + v2) - top.val;
        total_err += (e1 + e2) - top.err;
        if total_err < 0.0 {
            total_err = 0.0;
        }
        heap.push(SubInterval {
            a: top.a,
            b: mid,
            val: v1,
            err: e1,
        });
        heap.push(SubInterval {
            a: mid,
            b: top.b,
            val: v2,
            err: e2,
        });
        subdivisions += 1;
    }

    Ok(QuadResult {
        value: total_val,
        abserr: total_err,
        neval: total_neval,
        subdivisions,
    })
}

/// Adaptive Gauss-Kronrod 1D quadrature (`G7K15` / `G10K21`) supporting finite intervals,
/// breakpoints (`points`), and infinite bounds (`-inf`, `+inf`) via QUADPACK `QAGI` transformation.
pub fn quad<F: FnMut(f64) -> Result<f64, NumError>>(
    mut f: F,
    a: f64,
    b: f64,
    opts: &QuadOptions,
) -> Result<QuadResult, NumError> {
    if a.is_nan() || b.is_nan() {
        return Err(NumError::InvalidInput("quad bounds must not be NaN".to_owned()));
    }
    if !opts.epsabs.is_finite() || opts.epsabs < 0.0 || !opts.epsrel.is_finite() || opts.epsrel < 0.0 {
        return Err(NumError::InvalidInput(
            "quad tolerances epsabs and epsrel must be finite and non-negative".to_owned(),
        ));
    }
    if opts.limit == 0 || opts.limit > 100_000 {
        return Err(NumError::LimitExceeded(format!(
            "quad limit {} must be in 1..=100000",
            opts.limit
        )));
    }
    if a == b {
        return Ok(QuadResult {
            value: 0.0,
            abserr: 0.0,
            neval: 0,
            subdivisions: 0,
        });
    }
    let sign = if a > b { -1.0 } else { 1.0 };
    let (lo, hi) = if a > b { (b, a) } else { (a, b) };

    let mut total_val = 0.0;
    let mut total_err = 0.0;
    let mut total_neval = 0usize;
    let mut total_sub = 0usize;

    let mut add_res = |r: QuadResult| {
        total_val += r.value;
        total_err += r.abserr;
        total_neval += r.neval;
        total_sub += r.subdivisions;
    };

    // Collect valid interior breakpoints sorted strictly ascending
    let mut pts: Vec<f64> = opts
        .points
        .iter()
        .copied()
        .filter(|p| p.is_finite() && *p > lo && *p < hi)
        .collect();
    pts.sort_by(f64::total_cmp);
    pts.dedup();

    if lo.is_finite() && hi.is_finite() {
        let mut knots = Vec::with_capacity(pts.len() + 2);
        knots.push(lo);
        knots.extend(pts);
        knots.push(hi);
        let seg_epsabs = opts.epsabs / (knots.len() - 1) as f64;
        for w in knots.windows(2) {
            let r = quad_finite_segment(&mut f, w[0], w[1], seg_epsabs, opts.epsrel, opts.limit, opts.rule)?;
            add_res(r);
        }
    } else if lo.is_finite() && hi.is_infinite() {
        // Split finite prefix up to last breakpoint (if any), then [anchor, +inf)
        let anchor = pts.last().copied().unwrap_or(lo);
        if anchor > lo {
            let mut knots = Vec::with_capacity(pts.len() + 1);
            knots.push(lo);
            knots.extend(pts);
            for w in knots.windows(2) {
                let r = quad_finite_segment(&mut f, w[0], w[1], opts.epsabs * 0.5, opts.epsrel, opts.limit, opts.rule)?;
                add_res(r);
            }
        }
        // Transform x = anchor + (1 - t)/t, dx = -dt / t^2, t in (0, 1]
        let mut g = |t: f64| -> Result<f64, NumError> {
            let x = anchor + (1.0 - t) / t;
            let fx = f(x)?;
            let jac = 1.0 / (t * t);
            let prod = fx * jac;
            Ok(if prod.is_finite() { prod } else { 0.0 })
        };
        let r = quad_finite_segment(&mut g, 0.0, 1.0, opts.epsabs, opts.epsrel, opts.limit, opts.rule)?;
        add_res(r);
    } else if lo.is_infinite() && hi.is_finite() {
        let anchor = pts.first().copied().unwrap_or(hi);
        // Transform x = anchor - (1 - t)/t, dx = dt / t^2, t in (0, 1]
        let mut g = |t: f64| -> Result<f64, NumError> {
            let x = anchor - (1.0 - t) / t;
            let fx = f(x)?;
            let jac = 1.0 / (t * t);
            let prod = fx * jac;
            Ok(if prod.is_finite() { prod } else { 0.0 })
        };
        let r_inf = quad_finite_segment(&mut g, 0.0, 1.0, opts.epsabs * 0.5, opts.epsrel, opts.limit, opts.rule)?;
        add_res(r_inf);
        if anchor < hi {
            let mut knots = pts;
            knots.push(hi);
            for w in knots.windows(2) {
                let r = quad_finite_segment(&mut f, w[0], w[1], opts.epsabs * 0.5, opts.epsrel, opts.limit, opts.rule)?;
                add_res(r);
            }
        }
    } else {
        // (-inf, +inf): split at breakpoints (or 0.0 if none)
        let left_anchor = pts.first().copied().unwrap_or(0.0);
        let right_anchor = pts.last().copied().unwrap_or(0.0);
        // (-inf, left_anchor]
        {
            let mut g_neg = |t: f64| -> Result<f64, NumError> {
                let x = left_anchor - (1.0 - t) / t;
                let fx = f(x)?;
                let prod = fx / (t * t);
                Ok(if prod.is_finite() { prod } else { 0.0 })
            };
            let r = quad_finite_segment(&mut g_neg, 0.0, 1.0, opts.epsabs * 0.5, opts.epsrel, opts.limit, opts.rule)?;
            add_res(r);
        }
        // Finite middle segments between breakpoints
        if pts.len() >= 2 {
            for w in pts.windows(2) {
                let r = quad_finite_segment(&mut f, w[0], w[1], opts.epsabs * 0.25, opts.epsrel, opts.limit, opts.rule)?;
                add_res(r);
            }
        }
        // [right_anchor, +inf)
        {
            let mut g_pos = |t: f64| -> Result<f64, NumError> {
                let x = right_anchor + (1.0 - t) / t;
                let fx = f(x)?;
                let prod = fx / (t * t);
                Ok(if prod.is_finite() { prod } else { 0.0 })
            };
            let r = quad_finite_segment(&mut g_pos, 0.0, 1.0, opts.epsabs * 0.5, opts.epsrel, opts.limit, opts.rule)?;
            add_res(r);
        }
    }

    Ok(QuadResult {
        value: sign * total_val,
        abserr: total_err,
        neval: total_neval,
        subdivisions: total_sub,
    })
}

/// 2D adaptive double quadrature `int_a^b (int_{g(x)}^{h(x)} f(x, y) dy) dx`.
pub fn dblquad<F, G, H>(
    mut f: F,
    a: f64,
    b: f64,
    mut y_low: G,
    mut y_high: H,
    opts: &QuadOptions,
) -> Result<QuadResult, NumError>
where
    F: FnMut(f64, f64) -> Result<f64, NumError>,
    G: FnMut(f64) -> f64,
    H: FnMut(f64) -> f64,
{
    let inner_opts = QuadOptions {
        epsabs: opts.epsabs * 0.25,
        epsrel: opts.epsrel * 0.25,
        limit: opts.limit,
        rule: opts.rule,
        points: Vec::new(),
    };
    let mut inner_neval = 0usize;
    let outer = quad(
        |x| {
            let yl = y_low(x);
            let yh = y_high(x);
            let r = quad(|y| f(x, y), yl, yh, &inner_opts)?;
            inner_neval += r.neval;
            Ok(r.value)
        },
        a,
        b,
        opts,
    )?;
    Ok(QuadResult {
        value: outer.value,
        abserr: outer.abserr,
        neval: inner_neval,
        subdivisions: outer.subdivisions,
    })
}

/// Composite trapezoidal rule matching `scipy.integrate.trapezoid`.
pub fn trapezoid(y: &[f64], x: Option<&[f64]>, dx: f64) -> Result<f64, NumError> {
    if y.is_empty() {
        return Ok(0.0);
    }
    if y.iter().any(|v| !v.is_finite()) {
        return Err(NumError::InvalidInput("trapezoid y contains non-finite values".to_owned()));
    }
    if y.len() == 1 {
        return Ok(0.0);
    }
    match x {
        Some(xs) => {
            if xs.len() != y.len() {
                return Err(NumError::InvalidInput(format!(
                    "trapezoid x length {} != y length {}",
                    xs.len(),
                    y.len()
                )));
            }
            let mut sum = 0.0;
            for i in 0..(y.len() - 1) {
                sum += 0.5 * (xs[i + 1] - xs[i]) * (y[i] + y[i + 1]);
            }
            Ok(sum)
        }
        None => {
            let mut sum = 0.5 * (y[0] + y[y.len() - 1]);
            for &v in &y[1..y.len() - 1] {
                sum += v;
            }
            Ok(sum * dx)
        }
    }
}

/// Composite Simpson's rule for uniform or non-uniform grids matching `scipy.integrate.simpson`.
pub fn simpson(y: &[f64], x: Option<&[f64]>, dx: f64) -> Result<f64, NumError> {
    let n = y.len();
    if n == 0 {
        return Ok(0.0);
    }
    if y.iter().any(|v| !v.is_finite()) {
        return Err(NumError::InvalidInput("simpson y contains non-finite values".to_owned()));
    }
    if n == 1 {
        return Ok(0.0);
    }
    if n == 2 {
        return trapezoid(y, x, dx);
    }
    match x {
        Some(xs) => {
            if xs.len() != n {
                return Err(NumError::InvalidInput(format!(
                    "simpson x length {} != y length {n}",
                    xs.len()
                )));
            }
            // Non-uniform Simpson pairs (Cartwright / SciPy formula)
            let mut total = 0.0;
            let last_pair_end = if n % 2 == 1 { n - 1 } else { n - 2 };
            let mut i = 0usize;
            while i < last_pair_end {
                let h0 = xs[i + 1] - xs[i];
                let h1 = xs[i + 2] - xs[i + 1];
                let hsum = h0 + h1;
                let hprod = h0 * h1;
                let h0divh1 = h0 / h1;
                let w0 = (hsum / 6.0) * (2.0 - 1.0 / h0divh1);
                let w1 = (hsum / 6.0) * (hsum * hsum / hprod);
                let w2 = (hsum / 6.0) * (2.0 - h0divh1);
                total += w0 * y[i] + w1 * y[i + 1] + w2 * y[i + 2];
                i += 2;
            }
            if n.is_multiple_of(2) {
                // SciPy exact last-interval parabolic correction for even sample count
                let h0 = xs[n - 2] - xs[n - 3];
                let h1 = xs[n - 1] - xs[n - 2];
                let alpha = (2.0 * h1 * h1 + 3.0 * h0 * h1) / (6.0 * (h0 + h1));
                let beta = (h1 * h1 + 3.0 * h0 * h1) / (6.0 * h0);
                let eta = (h1 * h1 * h1) / (6.0 * h0 * (h0 + h1));
                total += alpha * y[n - 1] + beta * y[n - 2] - eta * y[n - 3];
            }
            Ok(total)
        }
        None => {
            let last_pair_end = if n % 2 == 1 { n - 1 } else { n - 2 };
            let mut sum = y[0] + y[last_pair_end];
            for (i, &yi) in y.iter().enumerate().take(last_pair_end).skip(1) {
                sum += if i % 2 == 1 { 4.0 * yi } else { 2.0 * yi };
            }
            let mut total = sum * (dx / 3.0);
            if n.is_multiple_of(2) {
                total += (dx / 12.0) * (5.0 * y[n - 1] + 8.0 * y[n - 2] - y[n - 3]);
            }
            Ok(total)
        }
    }
}
