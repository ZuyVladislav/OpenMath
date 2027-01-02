//! Extended Mathcad built-in mathematical, matrix, linear algebra, interpolation,
//! polynomial, statistics/distribution, and string functions (100% pure Rust).

use crate::backends::Dimension;
use crate::engine::evaluator::{
    EvalContext, collect_real_args, matrix_to_real_rows, real_rows_to_matrix, unify_add_dim,
    unary_dimless, unary_dimless_real, unary_scalar,
};
use crate::engine::value::{Complex64, Value};

/// Dispatch extended Mathcad built-ins not handled in the core match of `evaluator.rs`.
/// Returns `Some(Result<Value, String>)` if handled, or `None` if unknown.
pub fn eval_extended_builtin(
    ctx: &mut EvalContext<'_>,
    name: &str,
    low: &str,
    args: Vec<Value>,
) -> Option<Result<Value, String>> {
    // Case-sensitive Greek / Mathcad symbols first
    if name == "Φ" || name == "Phi" || low == "heaviside" {
        return Some(unary_scalar(&args, |z, _| {
            Ok(Value::Real(if z.re >= 0.0 { 1.0 } else { 0.0 }))
        }));
    }
    if (name == "δ" || low == "kronecker" || low == "delta") && args.len() == 2 {
        return Some((|| {
            let a = args[0]
                .as_real()
                .ok_or_else(|| "delta expects real arguments".to_owned())?;
            let b = args[1]
                .as_real()
                .ok_or_else(|| "delta expects real arguments".to_owned())?;
            Ok(Value::Real(if (a - b).abs() <= 1e-12 { 1.0 } else { 0.0 }))
        })());
    }

    match low {
        // Extended trig & hyperbolic
        "sec" => Some(unary_dimless(&args, |z| {
            Ok(Value::from_complex(Complex64::ONE.c_div(z.cos())?))
        })),
        "csc" => Some(unary_dimless(&args, |z| {
            Ok(Value::from_complex(Complex64::ONE.c_div(z.sin())?))
        })),
        "cot" | "ctg" => Some(unary_dimless(&args, |z| {
            Ok(Value::from_complex(z.cos().c_div(z.sin())?))
        })),
        "tg" => Some(unary_dimless(&args, |z| Ok(Value::from_complex(z.tan()?)))),
        "sech" => Some(unary_dimless(&args, |z| {
            if z.im == 0.0 && z.re.abs() > 700.0 {
                return Ok(Value::Real(0.0));
            }
            Ok(Value::from_complex(Complex64::ONE.c_div(z.cosh())?))
        })),
        "csch" => Some(unary_dimless(&args, |z| {
            Ok(Value::from_complex(Complex64::ONE.c_div(z.sinh())?))
        })),
        "coth" | "ctgh" => Some(unary_dimless(&args, |z| {
            Ok(Value::from_complex(z.cosh().c_div(z.sinh())?))
        })),
        "asec" | "arcsec" => Some(unary_dimless_real(&args, |x| {
            if x.abs() < 1.0 {
                return Err("asec domain error: |x| < 1".to_owned());
            }
            Ok(Value::Real((1.0 / x).acos()))
        })),
        "acsc" | "arccsc" => Some(unary_dimless_real(&args, |x| {
            if x.abs() < 1.0 {
                return Err("acsc domain error: |x| < 1".to_owned());
            }
            Ok(Value::Real((1.0 / x).asin()))
        })),
        "acot" | "arccot" | "arcctg" => Some(unary_dimless_real(&args, |x| {
            Ok(Value::Real(std::f64::consts::FRAC_PI_2 - x.atan()))
        })),
        "asech" => Some(unary_dimless_real(&args, |x| {
            if x <= 0.0 || x > 1.0 {
                return Err("asech domain error".to_owned());
            }
            Ok(Value::Real((1.0 / x).acosh()))
        })),
        "acsch" => Some(unary_dimless_real(&args, |x| {
            if x == 0.0 {
                return Err("acsch domain error".to_owned());
            }
            Ok(Value::Real((1.0 / x).asinh()))
        })),
        "acoth" => Some(unary_dimless_real(&args, |x| {
            if x.abs() <= 1.0 {
                return Err("acoth domain error".to_owned());
            }
            Ok(Value::Real((1.0 / x).atanh()))
        })),
        "sinc" => Some(unary_dimless_real(&args, |x| {
            Ok(Value::Real(if x == 0.0 { 1.0 } else { x.sin() / x }))
        })),
        "cbrt" => Some(unary_scalar(&args, |z, d| {
            let nd = d
                .pow_f64(1.0 / 3.0)
                .ok_or_else(|| "Cannot take cube root of this physical dimension".to_owned())?;
            if z.is_pure_real() {
                Ok(Value::from_real_dim(z.re.cbrt(), nd))
            } else {
                Ok(Value::from_complex_dim(
                    z.pow(Complex64::real(1.0 / 3.0))?,
                    nd,
                ))
            }
        })),
        "hypot" => Some(fn_hypot(&args)),
        "deg2rad" => Some(unary_dimless_real(&args, |x| {
            Ok(Value::Real(x * std::f64::consts::PI / 180.0))
        })),
        "rad2deg" => Some(unary_dimless_real(&args, |x| {
            Ok(Value::Real(x * 180.0 / std::f64::consts::PI))
        })),

        // Rounding / integer / step / combinatorics
        "trunc" => Some(fn_trunc(&args)),
        "signum" => Some(unary_scalar(&args, |z, _| {
            let s = if z.re > 0.0 {
                1.0
            } else if z.re < 0.0 {
                -1.0
            } else {
                0.0
            };
            Ok(Value::Real(s))
        })),
        "until" => Some(fn_until(&args)),
        "gcd" => Some(fn_gcd(&args)),
        "lcm" => Some(fn_lcm(&args)),
        "combin" => Some(fn_combin(&args)),
        "permut" => Some(fn_permut(&args)),
        "ln0" => Some(unary_dimless_real(&args, |x| {
            Ok(Value::Real(if x <= 0.0 { 0.0 } else { x.ln() }))
        })),

        // Matrix construction, slicing, stacking & linear algebra
        "last" => Some(fn_last(ctx, &args)),
        "transp" => Some(fn_transpose(&args)),
        "tr" | "trace" => Some(fn_trace(&args)),
        "diag" => Some(fn_diag(&args)),
        "stack" => Some(fn_stack(&args)),
        "augment" => Some(fn_augment(&args)),
        "submatrix" => Some(fn_submatrix(ctx, &args)),
        "rank" => Some(fn_rank(&args)),
        "rref" => Some(fn_rref(&args)),
        "dot" => Some(fn_dot(&args)),
        "norm" | "norm2" | "norme" | "norm1" | "normi" | "norm_inf" => {
            Some(fn_norm(low, &args))
        }
        "eigenvals" => Some(fn_eigenvals(&args)),
        "eigenvecs" => Some(fn_eigenvecs(&args)),
        "eigenvec" => Some(fn_eigenvec(&args)),
        "genvals" => Some(fn_genvals(&args)),
        "cond1" | "cond2" | "conde" | "condi" => Some(fn_cond(low, &args)),
        "isarray" => Some(Ok(Value::Real(
            if matches!(
                args.first(),
                Some(Value::Matrix { .. } | Value::Nested { .. })
            ) {
                1.0
            } else {
                0.0
            },
        ))),
        "isscalar" => Some(Ok(Value::Real(
            if args.first().is_some_and(|v| v.as_complex_dim().is_some()) {
                1.0
            } else {
                0.0
            },
        ))),
        "isstring" => Some(Ok(Value::Real(
            if matches!(args.first(), Some(Value::Str(_))) {
                1.0
            } else {
                0.0
            },
        ))),
        "sort" => Some(fn_sort(&args)),
        "reverse" => Some(fn_reverse(&args)),
        "csort" => Some(fn_csort(ctx, &args)),
        "rsort" => Some(fn_rsort(ctx, &args)),
        "match" => Some(fn_match(ctx, &args)),
        "lookup" => Some(fn_lookup(&args)),
        "vlookup" => Some(fn_vlookup(ctx, &args)),
        "hlookup" => Some(fn_hlookup(ctx, &args)),
        "linspace" => Some(fn_linspace(&args)),

        // Interpolation, regression & polynomials
        "cspline" | "lspline" | "pspline" => Some(fn_cspline(&args)),
        "interp" => Some(fn_interp(&args)),
        "polyfit" | "regress" => Some(fn_polyfit(&args)),
        "polyval" => Some(fn_polyval(&args)),
        "polyroots" => Some(fn_polyroots(&args)),
        "slope" => Some(fn_slope_intercept(&args, true)),
        "intercept" => Some(fn_slope_intercept(&args, false)),
        "corr" => Some(fn_corr(&args)),
        "line" => Some(fn_line(&args)),

        // Statistics & probability distributions
        "var" | "variance" => Some(fn_variance(&args, name.starts_with('V'))),
        "median" => Some(fn_median(&args)),
        "gmean" => Some(fn_gmean(&args)),
        "hmean" => Some(fn_hmean(&args)),
        "cvar" => Some(fn_cvar(&args)),
        "dnorm" => Some(fn_dnorm(&args)),
        "pnorm" => Some(fn_pnorm(&args)),
        "qnorm" => Some(fn_qnorm(&args)),
        "cnorm" => Some(fn_cnorm(&args)),
        "dbinom" => Some(fn_dbinom(&args)),
        "pbinom" => Some(fn_pbinom(&args)),
        "dpois" => Some(fn_dpois(&args)),
        "ppois" => Some(fn_ppois(&args)),
        "dexp" => Some(fn_dexp(&args)),
        "pexp" => Some(fn_pexp(&args)),
        "qexp" => Some(fn_qexp(&args)),
        "dunif" => Some(fn_dunif(&args)),
        "punif" => Some(fn_punif(&args)),
        "qunif" => Some(fn_qunif(&args)),
        "hist" | "histogram" => Some(fn_hist(&args)),

        // Strings
        "strlen" => Some(fn_strlen(&args)),
        "substr" => Some(fn_substr(&args)),
        "search" => Some(fn_search(&args)),
        "str2num" => Some(fn_str2num(&args)),
        "str2vec" => Some(fn_str2vec(&args)),
        "vec2str" => Some(fn_vec2str(&args)),

        _ => None,
    }
}

fn fn_hypot(args: &[Value]) -> Result<Value, String> {
    if args.len() != 2 {
        return Err("hypot expects 2 arguments".to_owned());
    }
    let (a, da) = args[0]
        .as_real_si()
        .ok_or_else(|| "hypot expects real arguments".to_owned())?;
    let (b, db) = args[1]
        .as_real_si()
        .ok_or_else(|| "hypot expects real arguments".to_owned())?;
    let dim = unify_add_dim(Complex64::real(a), da, Complex64::real(b), db)?;
    Ok(Value::from_real_dim(a.hypot(b), dim))
}

fn fn_trunc(args: &[Value]) -> Result<Value, String> {
    if args.is_empty() {
        return Err("trunc expects 1 or 2 arguments".to_owned());
    }
    let (z, d) = args[0]
        .as_complex_dim()
        .ok_or_else(|| "trunc expects numeric argument".to_owned())?;
    if args.len() >= 2 {
        let step = args[1]
            .as_real()
            .ok_or_else(|| "trunc 2nd arg must be real".to_owned())?;
        if step == 0.0 {
            return Err("trunc step cannot be zero".to_owned());
        }
        return Ok(Value::from_real_dim((z.re / step).trunc() * step, d));
    }
    Ok(Value::from_real_dim(z.re.trunc(), d))
}

fn fn_until(args: &[Value]) -> Result<Value, String> {
    if args.len() != 2 {
        return Err("until expects 2 arguments (ic, x)".to_owned());
    }
    let ic = args[0]
        .as_real()
        .ok_or_else(|| "until condition must be real".to_owned())?;
    if ic < 0.0 {
        return Err("until terminated (ic < 0)".to_owned());
    }
    Ok(args[1].clone())
}

fn gcd_u64(mut a: u64, mut b: u64) -> u64 {
    while b != 0 {
        let t = a % b;
        a = b;
        b = t;
    }
    a
}

fn fn_gcd(args: &[Value]) -> Result<Value, String> {
    let (vals, _) = collect_real_args(args)?;
    let mut g = 0_u64;
    for v in vals {
        g = gcd_u64(g, v.round().abs() as u64);
    }
    Ok(Value::Real(g as f64))
}

fn fn_lcm(args: &[Value]) -> Result<Value, String> {
    let (vals, _) = collect_real_args(args)?;
    let mut l = 1_u64;
    for v in vals {
        let n = v.round().abs() as u64;
        if n == 0 {
            return Ok(Value::Real(0.0));
        }
        let g = gcd_u64(l, n);
        l = (l / g).saturating_mul(n);
    }
    Ok(Value::Real(l as f64))
}

fn fn_combin(args: &[Value]) -> Result<Value, String> {
    if args.len() != 2 {
        return Err("combin expects 2 arguments (n, k)".to_owned());
    }
    let n = args[0].as_real().ok_or("combin expects integers")?.round() as i64;
    let k = args[1].as_real().ok_or("combin expects integers")?.round() as i64;
    if k < 0 || k > n || n < 0 {
        return Ok(Value::Real(0.0));
    }
    let k = k.min(n - k) as u64;
    let mut res = 1.0_f64;
    for i in 1..=k {
        res = res * ((n as u64 - k + i) as f64) / (i as f64);
    }
    Ok(Value::Real(res))
}

fn fn_permut(args: &[Value]) -> Result<Value, String> {
    if args.len() != 2 {
        return Err("permut expects 2 arguments (n, k)".to_owned());
    }
    let n = args[0].as_real().ok_or("permut expects integers")?.round() as i64;
    let k = args[1].as_real().ok_or("permut expects integers")?.round() as i64;
    if k < 0 || k > n || n < 0 {
        return Ok(Value::Real(0.0));
    }
    let mut res = 1.0_f64;
    for i in 0..(k as u64) {
        res *= (n as u64 - i) as f64;
    }
    Ok(Value::Real(res))
}

fn as_matrix_parts(v: &Value) -> Result<(usize, usize, Vec<Complex64>, Dimension), String> {
    match v {
        Value::Matrix {
            rows,
            cols,
            data,
            dim,
        } => Ok((*rows, *cols, data.clone(), *dim)),
        other => {
            let (c, d) = other
                .as_complex_dim()
                .ok_or_else(|| "Expected matrix, vector, or numeric scalar".to_owned())?;
            Ok((1, 1, vec![c], d))
        }
    }
}

fn fn_last(ctx: &EvalContext<'_>, args: &[Value]) -> Result<Value, String> {
    let len = match args.first() {
        Some(Value::Matrix { data, .. }) => data.len(),
        Some(Value::Nested { data, .. }) => data.len(),
        _ => return Err("last expects a vector".to_owned()),
    };
    if len == 0 {
        return Err("last called on empty vector".to_owned());
    }
    Ok(Value::Real((len as i64 - 1 + ctx.origin as i64) as f64))
}

fn fn_transpose(args: &[Value]) -> Result<Value, String> {
    let Some(Value::Matrix {
        rows,
        cols,
        data,
        dim,
    }) = args.first()
    else {
        return Err("transp expects a matrix".to_owned());
    };
    let mut out = vec![Complex64::ZERO; rows * cols];
    for r in 0..*rows {
        for c in 0..*cols {
            out[c * (*rows) + r] = data[r * (*cols) + c];
        }
    }
    Ok(Value::Matrix {
        rows: *cols,
        cols: *rows,
        data: out,
        dim: *dim,
    })
}

fn fn_trace(args: &[Value]) -> Result<Value, String> {
    let Some(Value::Matrix {
        rows,
        cols,
        data,
        dim,
    }) = args.first()
    else {
        return Err("tr expects a square matrix".to_owned());
    };
    if rows != cols {
        return Err(format!("tr requires a square matrix, got {rows}x{cols}"));
    }
    let mut acc = Complex64::ZERO;
    for i in 0..*rows {
        acc = acc.c_add(data[i * (*cols) + i]);
    }
    Ok(Value::from_complex_dim(acc, *dim))
}

fn fn_diag(args: &[Value]) -> Result<Value, String> {
    let Some(v) = args.first() else {
        return Err("diag expects 1 argument".to_owned());
    };
    let (rows, cols, data, dim) = as_matrix_parts(v)?;
    if rows == 1 || cols == 1 {
        let n = data.len();
        let mut out = vec![Complex64::ZERO; n * n];
        for i in 0..n {
            out[i * n + i] = data[i];
        }
        Ok(Value::Matrix {
            rows: n,
            cols: n,
            data: out,
            dim,
        })
    } else {
        // Extract diagonal of a matrix as column vector
        let n = rows.min(cols);
        let mut out = Vec::with_capacity(n);
        for i in 0..n {
            out.push(data[i * cols + i]);
        }
        Ok(Value::Matrix {
            rows: n,
            cols: 1,
            data: out,
            dim,
        })
    }
}

fn fn_stack(args: &[Value]) -> Result<Value, String> {
    if args.is_empty() {
        return Err("stack requires at least 1 argument".to_owned());
    }
    let mut parts = Vec::with_capacity(args.len());
    for a in args {
        parts.push(as_matrix_parts(a)?);
    }
    let cols = parts[0].1;
    let mut dim = Dimension::DIMENSIONLESS;
    let mut total_rows = 0_usize;
    for (r, c, _, d) in &parts {
        if *c != cols {
            return Err(format!(
                "stack column count mismatch: expected {cols}, got {c}"
            ));
        }
        if dim.is_dimensionless() && !d.is_dimensionless() {
            dim = *d;
        }
        total_rows += *r;
    }
    let mut data = Vec::with_capacity(total_rows * cols);
    for (_, _, d, _) in parts {
        data.extend(d);
    }
    Ok(Value::Matrix {
        rows: total_rows,
        cols,
        data,
        dim,
    })
}

fn fn_augment(args: &[Value]) -> Result<Value, String> {
    if args.is_empty() {
        return Err("augment requires at least 1 argument".to_owned());
    }
    let mut parts = Vec::with_capacity(args.len());
    for a in args {
        parts.push(as_matrix_parts(a)?);
    }
    let rows = parts[0].0;
    let mut dim = Dimension::DIMENSIONLESS;
    let mut total_cols = 0_usize;
    for (r, c, _, d) in &parts {
        if *r != rows {
            return Err(format!(
                "augment row count mismatch: expected {rows}, got {r}"
            ));
        }
        if dim.is_dimensionless() && !d.is_dimensionless() {
            dim = *d;
        }
        total_cols += *c;
    }
    let mut data = vec![Complex64::ZERO; rows * total_cols];
    let mut col_off = 0_usize;
    for (r, c, d, _) in parts {
        for ri in 0..r {
            for ci in 0..c {
                data[ri * total_cols + (col_off + ci)] = d[ri * c + ci];
            }
        }
        col_off += c;
    }
    Ok(Value::Matrix {
        rows,
        cols: total_cols,
        data,
        dim,
    })
}

fn fn_submatrix(ctx: &EvalContext<'_>, args: &[Value]) -> Result<Value, String> {
    if args.len() != 5 {
        return Err("submatrix expects 5 arguments (M, ir, jr, ic, jc)".to_owned());
    }
    let Value::Matrix {
        rows,
        cols,
        data,
        dim,
    } = &args[0]
    else {
        return Err("submatrix 1st argument must be a matrix".to_owned());
    };
    let o = ctx.origin as i64;
    let ir = args[1].as_real().ok_or("submatrix ir must be int")?.round() as i64 - o;
    let jr = args[2].as_real().ok_or("submatrix jr must be int")?.round() as i64 - o;
    let ic = args[3].as_real().ok_or("submatrix ic must be int")?.round() as i64 - o;
    let jc = args[4].as_real().ok_or("submatrix jc must be int")?.round() as i64 - o;
    if ir < 0
        || jr < ir
        || ic < 0
        || jc < ic
        || (jr as usize) >= *rows
        || (jc as usize) >= *cols
    {
        return Err(format!(
            "submatrix bounds [{ir}..={jr}, {ic}..={jc}] out of range for {rows}x{cols} (ORIGIN={})",
            ctx.origin
        ));
    }
    let r_start = ir as usize;
    let r_end = jr as usize;
    let c_start = ic as usize;
    let c_end = jc as usize;
    let out_r = r_end - r_start + 1;
    let out_c = c_end - c_start + 1;
    let mut out = Vec::with_capacity(out_r * out_c);
    for r in r_start..=r_end {
        for c in c_start..=c_end {
            out.push(data[r * (*cols) + c]);
        }
    }
    Ok(Value::Matrix {
        rows: out_r,
        cols: out_c,
        data: out,
        dim: *dim,
    })
}

/// Reduced Row Echelon Form (Gaussian elimination with partial pivoting).
/// Returns `(rref_matrix, rank)`.
pub fn compute_rref(mat: &[Vec<f64>]) -> (Vec<Vec<f64>>, usize) {
    let rows = mat.len();
    let cols = mat.first().map_or(0, Vec::len);
    let mut a = mat.to_vec();
    let max_abs = a
        .iter()
        .flatten()
        .fold(0.0_f64, |acc, v| acc.max(v.abs()));
    let tol = 1e-10 * max_abs.max(1.0) * (rows.max(cols) as f64);

    let mut lead_row = 0_usize;
    for col in 0..cols {
        if lead_row >= rows {
            break;
        }
        let mut piv_row = lead_row;
        let mut best = a[lead_row][col].abs();
        for (r, row) in a.iter().enumerate().skip(lead_row + 1) {
            let v = row[col].abs();
            if v > best {
                best = v;
                piv_row = r;
            }
        }
        if best <= tol {
            continue;
        }
        a.swap(lead_row, piv_row);
        let piv = a[lead_row][col];
        for cell in a[lead_row].iter_mut().take(cols).skip(col) {
            *cell /= piv;
        }
        for r in 0..rows {
            if r == lead_row {
                continue;
            }
            let factor = a[r][col];
            if factor != 0.0 {
                for c in col..cols {
                    a[r][c] -= factor * a[lead_row][c];
                }
            }
        }
        lead_row += 1;
    }
    // Clean near-zero noise
    for row in &mut a {
        for v in row.iter_mut() {
            if v.abs() < 1e-13 {
                *v = 0.0;
            }
        }
    }
    (a, lead_row)
}

fn fn_rank(args: &[Value]) -> Result<Value, String> {
    let Some(Value::Matrix {
        rows, cols, data, ..
    }) = args.first()
    else {
        return Err("rank expects a matrix".to_owned());
    };
    let mat = matrix_to_real_rows(*rows, *cols, data)?;
    let (_, r) = compute_rref(&mat);
    Ok(Value::Real(r as f64))
}

fn fn_rref(args: &[Value]) -> Result<Value, String> {
    let Some(Value::Matrix {
        rows, cols, data, ..
    }) = args.first()
    else {
        return Err("rref expects a matrix".to_owned());
    };
    let mat = matrix_to_real_rows(*rows, *cols, data)?;
    let (rr, _) = compute_rref(&mat);
    Ok(real_rows_to_matrix(&rr, Dimension::DIMENSIONLESS))
}

fn fn_dot(args: &[Value]) -> Result<Value, String> {
    if args.len() != 2 {
        return Err("dot expects 2 vectors".to_owned());
    }
    let (
        Value::Matrix {
            data: a, dim: da, ..
        },
        Value::Matrix {
            data: b, dim: db, ..
        },
    ) = (&args[0], &args[1])
    else {
        return Err("dot expects 2 vectors".to_owned());
    };
    if a.len() != b.len() {
        return Err(format!("dot vector length mismatch: {} vs {}", a.len(), b.len()));
    }
    let mut acc = Complex64::ZERO;
    for (x, y) in a.iter().zip(b.iter()) {
        acc = acc.c_add(x.c_mul(y.conj()));
    }
    Ok(Value::from_complex_dim(acc, da.mul_dim(*db)))
}

fn fn_norm(kind: &str, args: &[Value]) -> Result<Value, String> {
    let Some(Value::Matrix {
        rows,
        cols,
        data,
        dim,
    }) = args.first()
    else {
        if let Some(v) = args.first()
            && let Some((z, d)) = v.as_complex_dim()
        {
            return Ok(Value::from_real_dim(z.abs(), d));
        }
        return Err(format!("{kind} expects a vector or matrix"));
    };
    let val = match kind {
        "norm1" => {
            if *rows == 1 || *cols == 1 {
                data.iter().map(|z| z.abs()).sum()
            } else {
                // Max column sum
                (0..*cols)
                    .map(|c| (0..*rows).map(|r| data[r * (*cols) + c].abs()).sum::<f64>())
                    .fold(0.0_f64, f64::max)
            }
        }
        "normi" | "norm_inf" => {
            if *rows == 1 || *cols == 1 {
                data.iter().map(|z| z.abs()).fold(0.0_f64, f64::max)
            } else {
                // Max row sum
                (0..*rows)
                    .map(|r| (0..*cols).map(|c| data[r * (*cols) + c].abs()).sum::<f64>())
                    .fold(0.0_f64, f64::max)
            }
        }
        _ => {
            // Frobenius / Euclidean 2-norm
            data.iter().map(|z| z.abs().powi(2)).sum::<f64>().sqrt()
        }
    };
    Ok(Value::from_real_dim(val, *dim))
}

/// Real symmetric Jacobi eigenvalues/eigenvectors OR general QR iteration for square matrices.
fn jacobi_symmetric(a_in: &[Vec<f64>]) -> (Vec<f64>, Vec<Vec<f64>>) {
    let n = a_in.len();
    let mut a = a_in.to_vec();
    let mut v = vec![vec![0.0; n]; n];
    for (i, row) in v.iter_mut().enumerate() {
        row[i] = 1.0;
    }
    for _ in 0..(100 * n * n).max(50) {
        let mut p = 0;
        let mut q = 1.min(n.saturating_sub(1));
        let mut max_off = 0.0_f64;
        for (i, row) in a.iter().enumerate() {
            for (j, &val) in row.iter().enumerate().skip(i + 1) {
                if val.abs() > max_off {
                    max_off = val.abs();
                    p = i;
                    q = j;
                }
            }
        }
        if max_off < 1e-13 || p == q {
            break;
        }
        let app = a[p][p];
        let aqq = a[q][q];
        let apq = a[p][q];
        let tau = (aqq - app) / (2.0 * apq);
        let t = if tau >= 0.0 {
            1.0 / (tau + (1.0 + tau * tau).sqrt())
        } else {
            -1.0 / (-tau + (1.0 + tau * tau).sqrt())
        };
        let c = 1.0 / (1.0 + t * t).sqrt();
        let s = t * c;
        a[p][p] = app - t * apq;
        a[q][q] = aqq + t * apq;
        a[p][q] = 0.0;
        a[q][p] = 0.0;
        for r in 0..n {
            if r != p && r != q {
                let arp = a[r][p];
                let arq = a[r][q];
                a[r][p] = c * arp - s * arq;
                a[p][r] = a[r][p];
                a[r][q] = s * arp + c * arq;
                a[q][r] = a[r][q];
            }
            let vrp = v[r][p];
            let vrq = v[r][q];
            v[r][p] = c * vrp - s * vrq;
            v[r][q] = s * vrp + c * vrq;
        }
    }
    let eigs: Vec<f64> = (0..n).map(|i| a[i][i]).collect();
    (eigs, v)
}

fn qr_eigenvals_general(a_in: &[Vec<f64>]) -> Vec<Complex64> {
    let n = a_in.len();
    if n == 0 {
        return Vec::new();
    }
    if n == 1 {
        return vec![Complex64::real(a_in[0][0])];
    }
    let is_sym = (0..n).all(|i| (i + 1..n).all(|j| (a_in[i][j] - a_in[j][i]).abs() <= 1e-11));
    if is_sym {
        let (eigs, _) = jacobi_symmetric(a_in);
        return eigs.into_iter().map(Complex64::real).collect();
    }
    // Francis-like unshifted/Wilkinson shifted QR iteration on dense matrix
    let mut h = a_in.to_vec();
    for _ in 0..400 {
        let shift = h[n - 1][n - 1];
        for (i, row) in h.iter_mut().enumerate() {
            row[i] -= shift;
        }
        // Modified Gram-Schmidt QR
        let mut q = vec![vec![0.0; n]; n];
        let mut r = vec![vec![0.0; n]; n];
        for j in 0..n {
            let mut v: Vec<f64> = (0..n).map(|i| h[i][j]).collect();
            for k in 0..j {
                let mut dot = 0.0;
                for i in 0..n {
                    dot += q[i][k] * v[i];
                }
                r[k][j] = dot;
                for i in 0..n {
                    v[i] -= dot * q[i][k];
                }
            }
            let norm = v.iter().map(|x| x * x).sum::<f64>().sqrt();
            r[j][j] = norm;
            if norm > 1e-15 {
                for i in 0..n {
                    q[i][j] = v[i] / norm;
                }
            }
        }
        // H = R * Q + shift * I
        let mut next = vec![vec![0.0; n]; n];
        for i in 0..n {
            for j in 0..n {
                let mut acc = 0.0;
                for k in i..n {
                    acc += r[i][k] * q[k][j];
                }
                next[i][j] = acc;
            }
            next[i][i] += shift;
        }
        h = next;
    }
    // Extract 1x1 real and 2x2 complex conjugate blocks
    let mut out = Vec::with_capacity(n);
    let mut i = 0;
    while i < n {
        if i + 1 < n && h[i + 1][i].abs() > 1e-6 {
            let tr = h[i][i] + h[i + 1][i + 1];
            let det = h[i][i] * h[i + 1][i + 1] - h[i][i + 1] * h[i + 1][i];
            let disc = tr * tr - 4.0 * det;
            if disc >= 0.0 {
                let s = disc.sqrt();
                out.push(Complex64::real(0.5 * (tr + s)));
                out.push(Complex64::real(0.5 * (tr - s)));
            } else {
                let s = (-disc).sqrt();
                out.push(Complex64::new(0.5 * tr, 0.5 * s));
                out.push(Complex64::new(0.5 * tr, -0.5 * s));
            }
            i += 2;
        } else {
            out.push(Complex64::real(h[i][i]));
            i += 1;
        }
    }
    out
}

fn fn_eigenvals(args: &[Value]) -> Result<Value, String> {
    let Some(Value::Matrix {
        rows,
        cols,
        data,
        dim,
    }) = args.first()
    else {
        return Err("eigenvals expects a square matrix".to_owned());
    };
    if rows != cols {
        return Err("eigenvals requires a square matrix".to_owned());
    }
    let mat = matrix_to_real_rows(*rows, *cols, data)?;
    let mut eigs = qr_eigenvals_general(&mat);
    // Mathcad returns eigenvalues sorted by descending real part (then magnitude)
    eigs.sort_by(|a, b| b.re.total_cmp(&a.re).then_with(|| b.im.total_cmp(&a.im)));
    Ok(Value::Matrix {
        rows: eigs.len(),
        cols: 1,
        data: eigs,
        dim: *dim,
    })
}

fn fn_eigenvecs(args: &[Value]) -> Result<Value, String> {
    let Some(Value::Matrix {
        rows, cols, data, ..
    }) = args.first()
    else {
        return Err("eigenvecs expects a square matrix".to_owned());
    };
    if rows != cols {
        return Err("eigenvecs requires a square matrix".to_owned());
    }
    let mat = matrix_to_real_rows(*rows, *cols, data)?;
    let (_, vecs) = jacobi_symmetric(&mat);
    Ok(real_rows_to_matrix(&vecs, Dimension::DIMENSIONLESS))
}

fn fn_eigenvec(args: &[Value]) -> Result<Value, String> {
    if args.len() != 2 {
        return Err("eigenvec expects (M, lambda)".to_owned());
    }
    let Value::Matrix {
        rows, cols, data, ..
    } = &args[0]
    else {
        return Err("eigenvec expects a square matrix".to_owned());
    };
    if rows != cols {
        return Err("eigenvec requires a square matrix".to_owned());
    }
    let n = *rows;
    let lam = args[1]
        .as_real()
        .ok_or_else(|| "eigenvec lambda must be real".to_owned())?;
    let mat = matrix_to_real_rows(n, n, data)?;
    let is_sym = (0..n).all(|i| (i + 1..n).all(|j| (mat[i][j] - mat[j][i]).abs() <= 1e-11));
    if is_sym {
        let (eigs, vecs) = jacobi_symmetric(&mat);
        let mut best_col = 0;
        let mut best_diff = f64::INFINITY;
        for (idx, &e) in eigs.iter().enumerate() {
            let d = (e - lam).abs();
            if d < best_diff {
                best_diff = d;
                best_col = idx;
            }
        }
        let col: Vec<Complex64> = (0..n).map(|r| Complex64::real(vecs[r][best_col])).collect();
        return Ok(Value::Matrix {
            rows: n,
            cols: 1,
            data: col,
            dim: Dimension::DIMENSIONLESS,
        });
    }
    // General (non-symmetric) matrix: shifted inverse power iteration on (A - (lambda + eps) I)
    let mut shifted = mat.clone();
    let eps = 1e-9 * lam.abs().max(1.0);
    for (i, row) in shifted.iter_mut().enumerate() {
        row[i] -= lam + eps;
    }
    let num = crate::backends::BuiltinNumBackend;
    let mut v: Vec<f64> = (0..n).map(|i| 1.0 + 0.137 * (i as f64)).collect();
    let norm0 = v.iter().map(|x| x * x).sum::<f64>().sqrt();
    for x in &mut v {
        *x /= norm0;
    }
    for _ in 0..8 {
        if let Ok(sol) = crate::backends::NumBackend::lsolve(&num, &shifted, &v) {
            let norm = sol.x.iter().map(|x| x * x).sum::<f64>().sqrt();
            if norm > 1e-15 && norm.is_finite() {
                v = sol.x.into_iter().map(|x| x / norm).collect();
            } else {
                break;
            }
        } else {
            break;
        }
    }
    Ok(Value::Matrix {
        rows: n,
        cols: 1,
        data: v.into_iter().map(Complex64::real).collect(),
        dim: Dimension::DIMENSIONLESS,
    })
}

fn fn_genvals(args: &[Value]) -> Result<Value, String> {
    if args.len() != 2 {
        return Err("genvals expects (A, B)".to_owned());
    }
    let (
        Value::Matrix {
            rows: r1,
            cols: c1,
            data: d1,
            ..
        },
        Value::Matrix {
            rows: r2,
            cols: c2,
            data: d2,
            ..
        },
    ) = (&args[0], &args[1])
    else {
        return Err("genvals expects two square matrices".to_owned());
    };
    if r1 != c1 || r2 != c2 || r1 != r2 {
        return Err("genvals requires square matrices of identical size".to_owned());
    }
    let n = *r1;
    let a = matrix_to_real_rows(n, n, d1)?;
    let b = matrix_to_real_rows(n, n, d2)?;
    let num = crate::backends::BuiltinNumBackend;
    let b_inv = crate::backends::NumBackend::inv(&num, &b)?;
    let mut c = vec![vec![0.0; n]; n];
    for i in 0..n {
        for j in 0..n {
            let mut s = 0.0;
            for k in 0..n {
                s += b_inv[i][k] * a[k][j];
            }
            c[i][j] = s;
        }
    }
    let mut eigs = qr_eigenvals_general(&c);
    eigs.sort_by(|x, y| y.re.total_cmp(&x.re).then_with(|| y.im.total_cmp(&x.im)));
    Ok(Value::Matrix {
        rows: eigs.len(),
        cols: 1,
        data: eigs,
        dim: Dimension::DIMENSIONLESS,
    })
}

fn fn_cond(kind: &str, args: &[Value]) -> Result<Value, String> {
    let Some(Value::Matrix {
        rows, cols, data, ..
    }) = args.first()
    else {
        return Err(format!("{kind} expects a square matrix"));
    };
    if rows != cols {
        return Err(format!("{kind} requires a square matrix"));
    }
    let mat = matrix_to_real_rows(*rows, *cols, data)?;
    let num = crate::backends::BuiltinNumBackend;
    let inv_m = crate::backends::NumBackend::inv(&num, &mat)?;
    let inv_val = real_rows_to_matrix(&inv_m, Dimension::DIMENSIONLESS);
    let norm_kind = match kind {
        "cond1" => "norm1",
        "condi" => "normi",
        _ => "norme",
    };
    let n1 = fn_norm(norm_kind, &[args[0].clone()])?.as_real().unwrap_or(0.0);
    let n2 = fn_norm(norm_kind, &[inv_val])?.as_real().unwrap_or(0.0);
    Ok(Value::Real(n1 * n2))
}

fn fn_sort(args: &[Value]) -> Result<Value, String> {
    let Some(Value::Matrix {
        rows,
        cols,
        data,
        dim,
    }) = args.first()
    else {
        return Err("sort expects a vector".to_owned());
    };
    let mut sorted = data.clone();
    sorted.sort_by(|a, b| a.re.total_cmp(&b.re));
    Ok(Value::Matrix {
        rows: *rows,
        cols: *cols,
        data: sorted,
        dim: *dim,
    })
}

fn fn_reverse(args: &[Value]) -> Result<Value, String> {
    let Some(Value::Matrix {
        rows,
        cols,
        data,
        dim,
    }) = args.first()
    else {
        return Err("reverse expects a vector or matrix".to_owned());
    };
    let mut out = vec![Complex64::ZERO; rows * cols];
    for r in 0..*rows {
        let src_r = *rows - 1 - r;
        for c in 0..*cols {
            out[r * (*cols) + c] = data[src_r * (*cols) + c];
        }
    }
    Ok(Value::Matrix {
        rows: *rows,
        cols: *cols,
        data: out,
        dim: *dim,
    })
}

fn fn_csort(ctx: &EvalContext<'_>, args: &[Value]) -> Result<Value, String> {
    if args.len() != 2 {
        return Err("csort expects (M, col)".to_owned());
    }
    let Value::Matrix {
        rows,
        cols,
        data,
        dim,
    } = &args[0]
    else {
        return Err("csort expects a matrix".to_owned());
    };
    let col_i = args[1].as_real().ok_or("csort col must be int")?.round() as i64 - ctx.origin as i64;
    if col_i < 0 || (col_i as usize) >= *cols {
        return Err("csort column out of bounds".to_owned());
    }
    let c = col_i as usize;
    let mut row_idxs: Vec<usize> = (0..*rows).collect();
    row_idxs.sort_by(|&a, &b| data[a * (*cols) + c].re.total_cmp(&data[b * (*cols) + c].re));
    let mut out = Vec::with_capacity(rows * cols);
    for r in row_idxs {
        out.extend_from_slice(&data[r * (*cols)..(r + 1) * (*cols)]);
    }
    Ok(Value::Matrix {
        rows: *rows,
        cols: *cols,
        data: out,
        dim: *dim,
    })
}

fn fn_rsort(ctx: &EvalContext<'_>, args: &[Value]) -> Result<Value, String> {
    if args.len() != 2 {
        return Err("rsort expects (M, row)".to_owned());
    }
    let Value::Matrix {
        rows,
        cols,
        data,
        dim,
    } = &args[0]
    else {
        return Err("rsort expects a matrix".to_owned());
    };
    let row_i = args[1].as_real().ok_or("rsort row must be int")?.round() as i64 - ctx.origin as i64;
    if row_i < 0 || (row_i as usize) >= *rows {
        return Err("rsort row out of bounds".to_owned());
    }
    let r = row_i as usize;
    let mut col_idxs: Vec<usize> = (0..*cols).collect();
    col_idxs.sort_by(|&a, &b| data[r * (*cols) + a].re.total_cmp(&data[r * (*cols) + b].re));
    let mut out = Vec::with_capacity(rows * cols);
    for ri in 0..*rows {
        for &ci in &col_idxs {
            out.push(data[ri * (*cols) + ci]);
        }
    }
    Ok(Value::Matrix {
        rows: *rows,
        cols: *cols,
        data: out,
        dim: *dim,
    })
}

fn match_cmp(a: f64, b: f64, mode: &str) -> bool {
    let tol = 1e-9 * 1.0_f64.max(a.abs()).max(b.abs());
    match mode {
        "lt" => a < b - tol,
        "leq" => a <= b + tol,
        "gt" => a > b + tol,
        "geq" => a >= b - tol,
        "neq" => (a - b).abs() > tol,
        _ => (a - b).abs() <= tol,
    }
}

fn fn_match(ctx: &EvalContext<'_>, args: &[Value]) -> Result<Value, String> {
    if args.len() < 2 {
        return Err("match expects (z, A[, modifier])".to_owned());
    }
    let mode = match args.get(2) {
        Some(Value::Str(s)) => s.to_ascii_lowercase(),
        _ => "eq".to_owned(),
    };
    // Support string / nested array matching (`match("B40", grade)`)
    if let Value::Nested { rows, cols, data } = &args[1] {
        let mut hits = Vec::new();
        for r in 0..*rows {
            for c in 0..*cols {
                let cell = &data[r * (*cols) + c];
                let matched = match (&args[0], cell) {
                    (Value::Str(s1), Value::Str(s2)) => match mode.as_str() {
                        "neq" => s1 != s2,
                        "lt" => s2 < s1,
                        "leq" => s2 <= s1,
                        "gt" => s2 > s1,
                        "geq" => s2 >= s1,
                        _ => s1 == s2,
                    },
                    (a, b) => {
                        if let (Some((va, _)), Some((vb, _))) = (a.as_real_si(), b.as_real_si()) {
                            match_cmp(vb, va, &mode)
                        } else {
                            false
                        }
                    }
                };
                if matched {
                    let idx_val = if *rows == 1 {
                        (c as i64 + ctx.origin as i64) as f64
                    } else {
                        (r as i64 + ctx.origin as i64) as f64
                    };
                    hits.push(Complex64::real(idx_val));
                }
            }
        }
        if hits.is_empty() {
            return Err("match: no matching element found".to_owned());
        }
        return Ok(Value::Matrix {
            rows: hits.len(),
            cols: 1,
            data: hits,
            dim: Dimension::DIMENSIONLESS,
        });
    }
    let (z, _) = args[0]
        .as_real_si()
        .ok_or_else(|| "match target z must be real".to_owned())?;
    let Value::Matrix {
        rows, cols, data, ..
    } = &args[1]
    else {
        return Err("match 2nd argument must be a vector or matrix".to_owned());
    };
    let mut hits = Vec::new();
    for r in 0..*rows {
        for c in 0..*cols {
            let v = data[r * (*cols) + c].re;
            if match_cmp(v, z, &mode) {
                if *cols == 1 {
                    hits.push(Complex64::real((r as i64 + ctx.origin as i64) as f64));
                } else if *rows == 1 {
                    hits.push(Complex64::real((c as i64 + ctx.origin as i64) as f64));
                } else {
                    hits.push(Complex64::real((r as i64 + ctx.origin as i64) as f64));
                }
            }
        }
    }
    if hits.is_empty() {
        return Err("match: no matching element found".to_owned());
    }
    Ok(Value::Matrix {
        rows: hits.len(),
        cols: 1,
        data: hits,
        dim: Dimension::DIMENSIONLESS,
    })
}

fn fn_lookup(args: &[Value]) -> Result<Value, String> {
    if args.len() < 3 {
        return Err("lookup expects (z, A, B[, modifier])".to_owned());
    }
    let (z, _) = args[0]
        .as_real_si()
        .ok_or_else(|| "lookup target must be real".to_owned())?;
    let (
        Value::Matrix { data: a, .. },
        Value::Matrix {
            data: b, dim: db, ..
        },
    ) = (&args[1], &args[2])
    else {
        return Err("lookup expects vectors/matrices A, B".to_owned());
    };
    let mode = match args.get(3) {
        Some(Value::Str(s)) => s.to_ascii_lowercase(),
        _ => "eq".to_owned(),
    };
    let mut hits = Vec::new();
    for (i, val) in a.iter().enumerate() {
        if i < b.len() && match_cmp(val.re, z, &mode) {
            hits.push(b[i]);
        }
    }
    if hits.is_empty() {
        return Err("lookup: no match found".to_owned());
    }
    if hits.len() == 1 {
        return Ok(Value::from_complex_dim(hits[0], *db));
    }
    Ok(Value::Matrix {
        rows: hits.len(),
        cols: 1,
        data: hits,
        dim: *db,
    })
}

fn fn_vlookup(ctx: &EvalContext<'_>, args: &[Value]) -> Result<Value, String> {
    if args.len() < 3 {
        return Err("vlookup expects (z, A, c[, modifier])".to_owned());
    }
    let (z, _) = args[0]
        .as_real_si()
        .ok_or_else(|| "vlookup target must be real".to_owned())?;
    let Value::Matrix {
        rows,
        cols,
        data,
        dim,
    } = &args[1]
    else {
        return Err("vlookup 2nd argument must be matrix".to_owned());
    };
    let ci = args[2].as_real().ok_or("vlookup col must be int")?.round() as i64 - ctx.origin as i64;
    if ci < 0 || (ci as usize) >= *cols {
        return Err("vlookup column out of bounds".to_owned());
    }
    let col = ci as usize;
    let mode = match args.get(3) {
        Some(Value::Str(s)) => s.to_ascii_lowercase(),
        _ => "eq".to_owned(),
    };
    let mut hits = Vec::new();
    for r in 0..*rows {
        if match_cmp(data[r * (*cols)].re, z, &mode) {
            hits.push(data[r * (*cols) + col]);
        }
    }
    if hits.is_empty() {
        return Err("vlookup: no match found".to_owned());
    }
    if hits.len() == 1 {
        return Ok(Value::from_complex_dim(hits[0], *dim));
    }
    Ok(Value::Matrix {
        rows: hits.len(),
        cols: 1,
        data: hits,
        dim: *dim,
    })
}

fn fn_hlookup(ctx: &EvalContext<'_>, args: &[Value]) -> Result<Value, String> {
    if args.len() < 3 {
        return Err("hlookup expects (z, A, r[, modifier])".to_owned());
    }
    let (z, _) = args[0]
        .as_real_si()
        .ok_or_else(|| "hlookup target must be real".to_owned())?;
    let Value::Matrix {
        rows,
        cols,
        data,
        dim,
    } = &args[1]
    else {
        return Err("hlookup 2nd argument must be matrix".to_owned());
    };
    let ri = args[2].as_real().ok_or("hlookup row must be int")?.round() as i64 - ctx.origin as i64;
    if ri < 0 || (ri as usize) >= *rows {
        return Err("hlookup row out of bounds".to_owned());
    }
    let row = ri as usize;
    let mode = match args.get(3) {
        Some(Value::Str(s)) => s.to_ascii_lowercase(),
        _ => "eq".to_owned(),
    };
    let mut hits = Vec::new();
    for c in 0..*cols {
        if match_cmp(data[c].re, z, &mode) {
            hits.push(data[row * (*cols) + c]);
        }
    }
    if hits.is_empty() {
        return Err("hlookup: no match found".to_owned());
    }
    if hits.len() == 1 {
        return Ok(Value::from_complex_dim(hits[0], *dim));
    }
    Ok(Value::Matrix {
        rows: 1,
        cols: hits.len(),
        data: hits,
        dim: *dim,
    })
}

fn fn_linspace(args: &[Value]) -> Result<Value, String> {
    if args.len() < 2 {
        return Err("linspace expects (start, end[, n])".to_owned());
    }
    let (a, da) = args[0].as_real_si().ok_or("linspace start must be real")?;
    let (b, db) = args[1].as_real_si().ok_or("linspace end must be real")?;
    let dim = unify_add_dim(Complex64::real(a), da, Complex64::real(b), db)?;
    let n = args
        .get(2)
        .and_then(Value::as_real)
        .map(|v| v.round() as usize)
        .unwrap_or(50)
        .clamp(2, 50_000);
    let mut data = Vec::with_capacity(n);
    for i in 0..n {
        let t = (i as f64) / ((n - 1) as f64);
        data.push(Complex64::real(a + t * (b - a)));
    }
    Ok(Value::Matrix {
        rows: n,
        cols: 1,
        data,
        dim,
    })
}

/// Natural / not-a-knot cubic spline second derivatives `vs` (Mathcad `cspline(vx, vy)`).
fn fn_cspline(args: &[Value]) -> Result<Value, String> {
    if args.len() != 2 {
        return Err("cspline expects (vx, vy)".to_owned());
    }
    let (Value::Matrix { data: vx, .. }, Value::Matrix { data: vy, .. }) = (&args[0], &args[1])
    else {
        return Err("cspline expects vectors vx, vy".to_owned());
    };
    let n = vx.len();
    if n != vy.len() || n < 2 {
        return Err("cspline requires equal-length vectors of len >= 2".to_owned());
    }
    let xs: Vec<f64> = vx.iter().map(|z| z.re).collect();
    let ys: Vec<f64> = vy.iter().map(|z| z.re).collect();
    if n == 2 {
        return Ok(Value::Matrix {
            rows: 2,
            cols: 1,
            data: vec![Complex64::ZERO, Complex64::ZERO],
            dim: Dimension::DIMENSIONLESS,
        });
    }
    // Solve tridiagonal system for natural cubic spline second derivatives M_0..M_{n-1}
    let mut h = vec![0.0; n - 1];
    for i in 0..(n - 1) {
        h[i] = xs[i + 1] - xs[i];
        if h[i] <= 0.0 {
            return Err("cspline requires strictly increasing vx".to_owned());
        }
    }
    let m_sz = n - 2;
    let mut sub = vec![0.0; m_sz];
    let mut diag = vec![0.0; m_sz];
    let mut sup = vec![0.0; m_sz];
    let mut rhs = vec![0.0; m_sz];
    for i in 0..m_sz {
        sub[i] = h[i];
        diag[i] = 2.0 * (h[i] + h[i + 1]);
        sup[i] = h[i + 1];
        rhs[i] = 6.0 * ((ys[i + 2] - ys[i + 1]) / h[i + 1] - (ys[i + 1] - ys[i]) / h[i]);
    }
    // Thomas algorithm
    for i in 1..m_sz {
        let w = sub[i] / diag[i - 1];
        diag[i] -= w * sup[i - 1];
        rhs[i] -= w * rhs[i - 1];
    }
    let mut m_int = vec![0.0; m_sz];
    m_int[m_sz - 1] = rhs[m_sz - 1] / diag[m_sz - 1];
    for i in (0..(m_sz - 1)).rev() {
        m_int[i] = (rhs[i] - sup[i] * m_int[i + 1]) / diag[i];
    }
    let mut out = Vec::with_capacity(n);
    out.push(Complex64::ZERO);
    for v in m_int {
        out.push(Complex64::real(v));
    }
    out.push(Complex64::ZERO);
    Ok(Value::Matrix {
        rows: n,
        cols: 1,
        data: out,
        dim: Dimension::DIMENSIONLESS,
    })
}

fn fn_interp(args: &[Value]) -> Result<Value, String> {
    if args.len() != 4 {
        return Err("interp expects (vs, vx, vy, x)".to_owned());
    }
    let (
        Value::Matrix { data: vs, .. },
        Value::Matrix { data: vx, .. },
        Value::Matrix {
            data: vy, dim: dy, ..
        },
    ) = (&args[0], &args[1], &args[2])
    else {
        return Err("interp expects vectors (vs, vx, vy, x)".to_owned());
    };
    let (xq, _) = args[3].as_real_si().ok_or("interp x must be real")?;
    let n = vx.len();
    if n != vy.len() || n < 2 {
        return Err("interp requires equal-length vx, vy of len >= 2".to_owned());
    }
    let xs: Vec<f64> = vx.iter().map(|z| z.re).collect();
    let ys: Vec<f64> = vy.iter().map(|z| z.re).collect();
    let ms: Vec<f64> = vs.iter().map(|z| z.re).collect();

    // If vs is polynomial coefficients (from regress/polyfit where vs.len() != n)
    if ms.len() != n {
        let mut acc = 0.0;
        let mut xp = 1.0;
        for &c in &ms {
            acc += c * xp;
            xp *= xq;
        }
        return Ok(Value::from_real_dim(acc, *dy));
    }

    let mut i = 0_usize;
    while i + 2 < n && xq > xs[i + 1] {
        i += 1;
    }
    let h = xs[i + 1] - xs[i];
    if h == 0.0 {
        return Ok(Value::from_real_dim(ys[i], *dy));
    }
    let a = (xs[i + 1] - xq) / h;
    let b = (xq - xs[i]) / h;
    let y = a * ys[i]
        + b * ys[i + 1]
        + ((a.powi(3) - a) * ms[i] + (b.powi(3) - b) * ms[i + 1]) * (h * h) / 6.0;
    Ok(Value::from_real_dim(y, *dy))
}

fn fn_polyfit(args: &[Value]) -> Result<Value, String> {
    if args.len() != 3 {
        return Err("polyfit expects (vx, vy, degree)".to_owned());
    }
    let (Value::Matrix { data: vx, .. }, Value::Matrix { data: vy, .. }) = (&args[0], &args[1])
    else {
        return Err("polyfit expects vectors vx, vy".to_owned());
    };
    let deg = args[2].as_real().ok_or("polyfit degree must be int")?.round() as usize;
    let n = vx.len();
    if n != vy.len() || n <= deg {
        return Err("polyfit requires len(vx) == len(vy) > degree".to_owned());
    }
    let m = deg + 1;
    let mut ata = vec![vec![0.0; m]; m];
    let mut atb = vec![0.0; m];
    for i in 0..n {
        let x = vx[i].re;
        let y = vy[i].re;
        let mut p = vec![1.0; m];
        for j in 1..m {
            p[j] = p[j - 1] * x;
        }
        for r in 0..m {
            atb[r] += p[r] * y;
            for c in 0..m {
                ata[r][c] += p[r] * p[c];
            }
        }
    }
    let num = crate::backends::BuiltinNumBackend;
    let sol = crate::backends::NumBackend::lsolve(&num, &ata, &atb)?;
    Ok(Value::Matrix {
        rows: m,
        cols: 1,
        data: sol.x.into_iter().map(Complex64::real).collect(),
        dim: Dimension::DIMENSIONLESS,
    })
}

fn fn_polyval(args: &[Value]) -> Result<Value, String> {
    if args.len() != 2 {
        return Err("polyval expects (coeffs, x)".to_owned());
    }
    let Value::Matrix { data: coeffs, .. } = &args[0] else {
        return Err("polyval expects coefficient vector".to_owned());
    };
    let (x, _) = args[1].as_complex_dim().ok_or("polyval x must be numeric")?;
    let mut acc = Complex64::ZERO;
    let mut xp = Complex64::ONE;
    for &c in coeffs {
        acc = acc.c_add(c.c_mul(xp));
        xp = xp.c_mul(x);
    }
    Ok(Value::from_complex(acc))
}

/// Mathcad `polyroots(v)` where `v[0] + v[1]*x + ... + v[n]*x^n = 0` via Aberth-Ehrlich.
fn fn_polyroots(args: &[Value]) -> Result<Value, String> {
    let Some(Value::Matrix { data, .. }) = args.first() else {
        return Err("polyroots expects a coefficient vector".to_owned());
    };
    let mut coeffs = data.clone();
    while coeffs.len() > 1 && coeffs.last().is_some_and(|z| z.abs() == 0.0) {
        coeffs.pop();
    }
    let deg = coeffs.len().saturating_sub(1);
    if deg == 0 {
        return Err("polyroots requires degree >= 1".to_owned());
    }
    let lead = coeffs[deg];
    let p: Vec<Complex64> = coeffs
        .into_iter()
        .map(|c| c.c_div(lead).unwrap_or(Complex64::ZERO))
        .collect();
    if deg == 1 {
        return Ok(Value::Matrix {
            rows: 1,
            cols: 1,
            data: vec![p[0].c_neg()],
            dim: Dimension::DIMENSIONLESS,
        });
    }
    // Initial Cauchy bound circle with slight asymmetry
    let radius = 1.0
        + p[..deg]
            .iter()
            .map(|c| c.abs())
            .fold(0.0_f64, f64::max);
    let mut roots: Vec<Complex64> = (0..deg)
        .map(|k| {
            let theta = 2.0 * std::f64::consts::PI * (k as f64) / (deg as f64) + 0.12345;
            Complex64::new(radius * theta.cos(), radius * theta.sin())
        })
        .collect();

    for _ in 0..300 {
        let mut max_step = 0.0_f64;
        for i in 0..deg {
            let z = roots[i];
            // Horner evaluation of p(z) and p'(z)
            let mut pz = p[deg];
            let mut dpz = Complex64::ZERO;
            for k in (0..deg).rev() {
                dpz = dpz.c_mul(z).c_add(pz);
                pz = pz.c_mul(z).c_add(p[k]);
            }
            if pz.abs() < 1e-15 {
                continue;
            }
            let newton = match pz.c_div(dpz) {
                Ok(v) => v,
                Err(_) => continue,
            };
            let mut sum = Complex64::ZERO;
            for (j, &rj) in roots.iter().enumerate() {
                if i != j
                    && let Ok(inv_d) = Complex64::ONE.c_div(z.c_sub(rj))
                {
                    sum = sum.c_add(inv_d);
                }
            }
            let denom = Complex64::ONE.c_sub(newton.c_mul(sum));
            let delta = match newton.c_div(denom) {
                Ok(v) => v,
                Err(_) => newton,
            };
            roots[i] = z.c_sub(delta);
            max_step = max_step.max(delta.abs());
        }
        if max_step < 1e-14 {
            break;
        }
    }
    // Snap tiny numeric imaginary noise (< 1e-12) to pure real only for real-coefficient polynomials
    let all_real_coeffs = p.iter().all(|c| c.im == 0.0);
    if all_real_coeffs {
        for r in &mut roots {
            if r.im.abs() < 1e-11 * r.re.abs().max(1.0) {
                r.im = 0.0;
            }
        }
    }
    roots.sort_by(|a, b| a.re.total_cmp(&b.re).then_with(|| a.im.total_cmp(&b.im)));
    Ok(Value::Matrix {
        rows: roots.len(),
        cols: 1,
        data: roots,
        dim: Dimension::DIMENSIONLESS,
    })
}

fn fn_slope_intercept(args: &[Value], want_slope: bool) -> Result<Value, String> {
    if args.len() != 2 {
        return Err("slope/intercept expects (vx, vy)".to_owned());
    }
    let (Value::Matrix { data: vx, .. }, Value::Matrix { data: vy, .. }) = (&args[0], &args[1])
    else {
        return Err("slope/intercept expects vectors".to_owned());
    };
    let n = vx.len();
    if n != vy.len() || n < 2 {
        return Err("slope/intercept requires equal-length vectors of len >= 2".to_owned());
    }
    let mx = vx.iter().map(|z| z.re).sum::<f64>() / (n as f64);
    let my = vy.iter().map(|z| z.re).sum::<f64>() / (n as f64);
    let mut num = 0.0;
    let mut den = 0.0;
    for i in 0..n {
        let dx = vx[i].re - mx;
        num += dx * (vy[i].re - my);
        den += dx * dx;
    }
    if den == 0.0 {
        return Err("slope denominator is zero".to_owned());
    }
    let sl = num / den;
    Ok(Value::Real(if want_slope { sl } else { my - sl * mx }))
}

fn fn_line(args: &[Value]) -> Result<Value, String> {
    let sl = fn_slope_intercept(args, true)?.as_real().unwrap_or(0.0);
    let ic = fn_slope_intercept(args, false)?.as_real().unwrap_or(0.0);
    Ok(Value::Matrix {
        rows: 2,
        cols: 1,
        data: vec![Complex64::real(ic), Complex64::real(sl)],
        dim: Dimension::DIMENSIONLESS,
    })
}

fn fn_corr(args: &[Value]) -> Result<Value, String> {
    if args.len() != 2 {
        return Err("corr expects (vx, vy)".to_owned());
    }
    let (Value::Matrix { data: vx, .. }, Value::Matrix { data: vy, .. }) = (&args[0], &args[1])
    else {
        return Err("corr expects vectors".to_owned());
    };
    let n = vx.len();
    if n != vy.len() || n < 2 {
        return Err("corr requires equal-length vectors of len >= 2".to_owned());
    }
    let mx = vx.iter().map(|z| z.re).sum::<f64>() / (n as f64);
    let my = vy.iter().map(|z| z.re).sum::<f64>() / (n as f64);
    let mut cov = 0.0;
    let mut sx = 0.0;
    let mut sy = 0.0;
    for i in 0..n {
        let dx = vx[i].re - mx;
        let dy = vy[i].re - my;
        cov += dx * dy;
        sx += dx * dx;
        sy += dy * dy;
    }
    if sx == 0.0 || sy == 0.0 {
        return Err("corr zero variance".to_owned());
    }
    Ok(Value::Real(cov / (sx * sy).sqrt()))
}

fn fn_variance(args: &[Value], sample: bool) -> Result<Value, String> {
    let (vals, dim) = collect_real_args(args)?;
    let n = vals.len();
    if sample && n < 2 {
        return Err("Var requires at least 2 elements".to_owned());
    }
    let m = vals.iter().sum::<f64>() / (n as f64);
    let denom = if sample { (n - 1) as f64 } else { n as f64 };
    let v = vals.iter().map(|x| (x - m).powi(2)).sum::<f64>() / denom;
    let out_dim = dim.pow_f64(2.0).unwrap_or(Dimension::DIMENSIONLESS);
    Ok(Value::from_real_dim(v, out_dim))
}

fn fn_median(args: &[Value]) -> Result<Value, String> {
    let (mut vals, dim) = collect_real_args(args)?;
    vals.sort_by(f64::total_cmp);
    let n = vals.len();
    let med = if n % 2 == 1 {
        vals[n / 2]
    } else {
        0.5 * (vals[n / 2 - 1] + vals[n / 2])
    };
    Ok(Value::from_real_dim(med, dim))
}

fn fn_gmean(args: &[Value]) -> Result<Value, String> {
    let (vals, dim) = collect_real_args(args)?;
    if vals.iter().any(|&x| x <= 0.0) {
        return Err("gmean requires strictly positive values".to_owned());
    }
    let avg_ln = vals.iter().map(|x| x.ln()).sum::<f64>() / (vals.len() as f64);
    Ok(Value::from_real_dim(avg_ln.exp(), dim))
}

fn fn_hmean(args: &[Value]) -> Result<Value, String> {
    let (vals, dim) = collect_real_args(args)?;
    if vals.contains(&0.0) {
        return Err("hmean cannot accept zero".to_owned());
    }
    let inv_sum: f64 = vals.iter().map(|x| 1.0 / x).sum();
    Ok(Value::from_real_dim((vals.len() as f64) / inv_sum, dim))
}

fn fn_cvar(args: &[Value]) -> Result<Value, String> {
    if args.len() != 2 {
        return Err("cvar expects (vx, vy)".to_owned());
    }
    let (Value::Matrix { data: vx, .. }, Value::Matrix { data: vy, .. }) = (&args[0], &args[1])
    else {
        return Err("cvar expects vectors".to_owned());
    };
    let n = vx.len();
    if n != vy.len() || n == 0 {
        return Err("cvar requires equal-length non-empty vectors".to_owned());
    }
    let mx = vx.iter().map(|z| z.re).sum::<f64>() / (n as f64);
    let my = vy.iter().map(|z| z.re).sum::<f64>() / (n as f64);
    let cov = (0..n).map(|i| (vx[i].re - mx) * (vy[i].re - my)).sum::<f64>() / (n as f64);
    Ok(Value::Real(cov))
}

fn erf_accurate(x: f64) -> f64 {
    // Abramowitz & Stegun 7.1.26
    let sign = if x < 0.0 { -1.0 } else { 1.0 };
    let ax = x.abs();
    let t = 1.0 / (1.0 + 0.3275911 * ax);
    let poly = ((((1.061405429 * t - 1.453152027) * t + 1.421413741) * t - 0.284496736) * t
        + 0.254829592)
        * t;
    sign * (1.0 - poly * (-ax * ax).exp())
}

fn std_norm_cdf(z: f64) -> f64 {
    0.5 * (1.0 + erf_accurate(z / std::f64::consts::SQRT_2))
}

/// Acklam's rational approximation for inverse standard normal CDF `qnorm(p, 0, 1)`.
fn std_norm_inv_cdf(p: f64) -> Result<f64, String> {
    if p <= 0.0 || p >= 1.0 {
        return Err(format!("qnorm probability p={p} must be in (0, 1)"));
    }
    const A: [f64; 6] = [
        -3.969683028665376e1,
        2.209460984245205e2,
        -2.759285104469687e2,
        1.383_577_518_672_69e2,
        -3.066479806614716e1,
        2.506628277459239e0,
    ];
    const B: [f64; 5] = [
        -5.447609879822406e1,
        1.615858368580409e2,
        -1.556989798598866e2,
        6.680131188771972e1,
        -1.328068155288572e1,
    ];
    const C: [f64; 6] = [
        -7.784894002430293e-3,
        -3.223964580411365e-1,
        -2.400758277161838e0,
        -2.549732539343734e0,
        4.374664141464968e0,
        2.938163982698783e0,
    ];
    const D: [f64; 4] = [
        7.784695709041462e-3,
        3.224671290700398e-1,
        2.445134137142996e0,
        3.754408661907416e0,
    ];
    let p_low = 0.02425;
    let p_high = 1.0 - p_low;
    let x = if p < p_low {
        let q = (-2.0 * p.ln()).sqrt();
        (((((C[0] * q + C[1]) * q + C[2]) * q + C[3]) * q + C[4]) * q + C[5])
            / ((((D[0] * q + D[1]) * q + D[2]) * q + D[3]) * q + 1.0)
    } else if p <= p_high {
        let q = p - 0.5;
        let r = q * q;
        (((((A[0] * r + A[1]) * r + A[2]) * r + A[3]) * r + A[4]) * r + A[5]) * q
            / (((((B[0] * r + B[1]) * r + B[2]) * r + B[3]) * r + B[4]) * r + 1.0)
    } else {
        let q = (-2.0 * (1.0 - p).ln()).sqrt();
        -(((((C[0] * q + C[1]) * q + C[2]) * q + C[3]) * q + C[4]) * q + C[5])
            / ((((D[0] * q + D[1]) * q + D[2]) * q + D[3]) * q + 1.0)
    };
    Ok(x)
}

fn fn_cnorm(args: &[Value]) -> Result<Value, String> {
    let x = args
        .first()
        .and_then(Value::as_real)
        .ok_or("cnorm expects real x")?;
    Ok(Value::Real(std_norm_cdf(x)))
}

fn fn_dnorm(args: &[Value]) -> Result<Value, String> {
    if args.len() != 3 {
        return Err("dnorm expects (x, mu, sigma)".to_owned());
    }
    let x = args[0].as_real().ok_or("dnorm x must be real")?;
    let mu = args[1].as_real().ok_or("dnorm mu must be real")?;
    let sig = args[2].as_real().ok_or("dnorm sigma must be real")?;
    if sig <= 0.0 {
        return Err("dnorm sigma must be > 0".to_owned());
    }
    let z = (x - mu) / sig;
    Ok(Value::Real(
        (-0.5 * z * z).exp() / (sig * (2.0 * std::f64::consts::PI).sqrt()),
    ))
}

fn fn_pnorm(args: &[Value]) -> Result<Value, String> {
    if args.len() != 3 {
        return Err("pnorm expects (x, mu, sigma)".to_owned());
    }
    let x = args[0].as_real().ok_or("pnorm x must be real")?;
    let mu = args[1].as_real().ok_or("pnorm mu must be real")?;
    let sig = args[2].as_real().ok_or("pnorm sigma must be real")?;
    if sig <= 0.0 {
        return Err("pnorm sigma must be > 0".to_owned());
    }
    Ok(Value::Real(std_norm_cdf((x - mu) / sig)))
}

fn fn_qnorm(args: &[Value]) -> Result<Value, String> {
    if args.len() != 3 {
        return Err("qnorm expects (p, mu, sigma)".to_owned());
    }
    let p = args[0].as_real().ok_or("qnorm p must be real")?;
    let mu = args[1].as_real().ok_or("qnorm mu must be real")?;
    let sig = args[2].as_real().ok_or("qnorm sigma must be real")?;
    if sig <= 0.0 {
        return Err("qnorm sigma must be > 0".to_owned());
    }
    Ok(Value::Real(mu + sig * std_norm_inv_cdf(p)?))
}

fn binom_pmf(k: i64, n: i64, p: f64) -> f64 {
    if k < 0 || k > n || !(0.0..=1.0).contains(&p) {
        return 0.0;
    }
    let mut c = 1.0_f64;
    let kk = k.min(n - k) as u64;
    for i in 1..=kk {
        c = c * ((n as u64 - kk + i) as f64) / (i as f64);
    }
    c * p.powi(k as i32) * (1.0 - p).powi((n - k) as i32)
}

fn fn_dbinom(args: &[Value]) -> Result<Value, String> {
    if args.len() != 3 {
        return Err("dbinom expects (k, n, p)".to_owned());
    }
    let k = args[0].as_real().ok_or("dbinom k")? as i64;
    let n = args[1].as_real().ok_or("dbinom n")? as i64;
    let p = args[2].as_real().ok_or("dbinom p")?;
    Ok(Value::Real(binom_pmf(k, n, p)))
}

fn fn_pbinom(args: &[Value]) -> Result<Value, String> {
    if args.len() != 3 {
        return Err("pbinom expects (k, n, p)".to_owned());
    }
    let k = args[0].as_real().ok_or("pbinom k")?.floor() as i64;
    let n = args[1].as_real().ok_or("pbinom n")? as i64;
    let p = args[2].as_real().ok_or("pbinom p")?;
    let mut s = 0.0;
    for j in 0..=k.min(n) {
        s += binom_pmf(j, n, p);
    }
    Ok(Value::Real(s.min(1.0)))
}

fn fn_dpois(args: &[Value]) -> Result<Value, String> {
    if args.len() != 2 {
        return Err("dpois expects (k, lambda)".to_owned());
    }
    let k = args[0].as_real().ok_or("dpois k")? as i64;
    let lam = args[1].as_real().ok_or("dpois lambda")?;
    if k < 0 || lam <= 0.0 {
        return Ok(Value::Real(0.0));
    }
    let mut fact = 1.0_f64;
    for i in 2..=(k as u64) {
        fact *= i as f64;
    }
    Ok(Value::Real(lam.powi(k as i32) * (-lam).exp() / fact))
}

fn fn_ppois(args: &[Value]) -> Result<Value, String> {
    if args.len() != 2 {
        return Err("ppois expects (k, lambda)".to_owned());
    }
    let k = args[0].as_real().ok_or("ppois k")?.floor() as i64;
    let lam = args[1].as_real().ok_or("ppois lambda")?;
    if k < 0 || lam <= 0.0 {
        return Ok(Value::Real(0.0));
    }
    let mut term = (-lam).exp();
    let mut sum = term;
    for i in 1..=(k.min(1000) as u64) {
        term *= lam / (i as f64);
        sum += term;
    }
    Ok(Value::Real(sum.min(1.0)))
}

fn fn_dexp(args: &[Value]) -> Result<Value, String> {
    if args.len() != 2 {
        return Err("dexp expects (x, r)".to_owned());
    }
    let x = args[0].as_real().ok_or("dexp x")?;
    let r = args[1].as_real().ok_or("dexp r")?;
    if r <= 0.0 {
        return Err("dexp rate must be > 0".to_owned());
    }
    Ok(Value::Real(if x < 0.0 { 0.0 } else { r * (-r * x).exp() }))
}

fn fn_pexp(args: &[Value]) -> Result<Value, String> {
    if args.len() != 2 {
        return Err("pexp expects (x, r)".to_owned());
    }
    let x = args[0].as_real().ok_or("pexp x")?;
    let r = args[1].as_real().ok_or("pexp r")?;
    if r <= 0.0 {
        return Err("pexp rate must be > 0".to_owned());
    }
    Ok(Value::Real(if x < 0.0 { 0.0 } else { 1.0 - (-r * x).exp() }))
}

fn fn_qexp(args: &[Value]) -> Result<Value, String> {
    if args.len() != 2 {
        return Err("qexp expects (p, r)".to_owned());
    }
    let p = args[0].as_real().ok_or("qexp p")?;
    let r = args[1].as_real().ok_or("qexp r")?;
    if r <= 0.0 || !(0.0..1.0).contains(&p) {
        return Err("qexp domain error".to_owned());
    }
    Ok(Value::Real(-(1.0 - p).ln() / r))
}

fn fn_dunif(args: &[Value]) -> Result<Value, String> {
    if args.len() != 3 {
        return Err("dunif expects (x, a, b)".to_owned());
    }
    let x = args[0].as_real().ok_or("dunif x")?;
    let a = args[1].as_real().ok_or("dunif a")?;
    let b = args[2].as_real().ok_or("dunif b")?;
    if b <= a {
        return Err("dunif requires b > a".to_owned());
    }
    Ok(Value::Real(if x >= a && x <= b { 1.0 / (b - a) } else { 0.0 }))
}

fn fn_punif(args: &[Value]) -> Result<Value, String> {
    if args.len() != 3 {
        return Err("punif expects (x, a, b)".to_owned());
    }
    let x = args[0].as_real().ok_or("punif x")?;
    let a = args[1].as_real().ok_or("punif a")?;
    let b = args[2].as_real().ok_or("punif b")?;
    if b <= a {
        return Err("punif requires b > a".to_owned());
    }
    Ok(Value::Real(((x - a) / (b - a)).clamp(0.0, 1.0)))
}

fn fn_qunif(args: &[Value]) -> Result<Value, String> {
    if args.len() != 3 {
        return Err("qunif expects (p, a, b)".to_owned());
    }
    let p = args[0].as_real().ok_or("qunif p")?;
    let a = args[1].as_real().ok_or("qunif a")?;
    let b = args[2].as_real().ok_or("qunif b")?;
    if b <= a || !(0.0..=1.0).contains(&p) {
        return Err("qunif domain error".to_owned());
    }
    Ok(Value::Real(a + p * (b - a)))
}

fn fn_hist(args: &[Value]) -> Result<Value, String> {
    if args.len() != 2 {
        return Err("hist expects (bins, data)".to_owned());
    }
    let Value::Matrix { data: samples, .. } = &args[1] else {
        return Err("hist 2nd arg must be data vector".to_owned());
    };
    let xs: Vec<f64> = samples.iter().map(|z| z.re).collect();
    if xs.is_empty() {
        return Err("hist data cannot be empty".to_owned());
    }
    let edges: Vec<f64> = match &args[0] {
        Value::Matrix { data: b, .. } => b.iter().map(|z| z.re).collect(),
        other => {
            let n = other.as_real().ok_or("hist bins must be int or vector")?.round() as usize;
            let n = n.max(1);
            let lo = xs.iter().copied().fold(f64::INFINITY, f64::min);
            let hi = xs.iter().copied().fold(f64::NEG_INFINITY, f64::max);
            let span = (hi - lo).max(1e-12);
            (0..=n).map(|i| lo + span * (i as f64) / (n as f64)).collect()
        }
    };
    let bins = edges.len().saturating_sub(1);
    if bins == 0 {
        return Err("hist requires at least 2 bin edges".to_owned());
    }
    let mut counts = vec![0_usize; bins];
    for &x in &xs {
        for i in 0..bins {
            let in_bin = if i + 1 == bins {
                x >= edges[i] && x <= edges[i + 1]
            } else {
                x >= edges[i] && x < edges[i + 1]
            };
            if in_bin {
                counts[i] += 1;
                break;
            }
        }
    }
    let mut out = Vec::with_capacity(bins * 2);
    for i in 0..bins {
        out.push(Complex64::real(0.5 * (edges[i] + edges[i + 1])));
        out.push(Complex64::real(counts[i] as f64));
    }
    Ok(Value::Matrix {
        rows: bins,
        cols: 2,
        data: out,
        dim: Dimension::DIMENSIONLESS,
    })
}

fn fn_strlen(args: &[Value]) -> Result<Value, String> {
    let Some(Value::Str(s)) = args.first() else {
        return Err("strlen expects a string".to_owned());
    };
    Ok(Value::Real(s.chars().count() as f64))
}

fn fn_substr(args: &[Value]) -> Result<Value, String> {
    if args.len() != 3 {
        return Err("substr expects (s, start, len)".to_owned());
    }
    let Value::Str(s) = &args[0] else {
        return Err("substr 1st arg must be string".to_owned());
    };
    let start = args[1].as_real().ok_or("substr start")?.max(0.0).round() as usize;
    let len = args[2].as_real().ok_or("substr len")?.max(0.0).round() as usize;
    let sub: String = s.chars().skip(start).take(len).collect();
    Ok(Value::Str(sub))
}

fn fn_search(args: &[Value]) -> Result<Value, String> {
    if args.len() < 2 {
        return Err("search expects (s, sub[, start])".to_owned());
    }
    let (Value::Str(s), Value::Str(sub)) = (&args[0], &args[1]) else {
        return Err("search expects strings".to_owned());
    };
    let start = args
        .get(2)
        .and_then(Value::as_real)
        .map(|v| v.max(0.0).round() as usize)
        .unwrap_or(0);
    let tail: String = s.chars().skip(start).collect();
    if let Some(byte_idx) = tail.find(sub.as_str()) {
        let char_off = tail[..byte_idx].chars().count();
        Ok(Value::Real((start + char_off) as f64))
    } else {
        Ok(Value::Real(-1.0))
    }
}

fn fn_str2num(args: &[Value]) -> Result<Value, String> {
    let Some(Value::Str(s)) = args.first() else {
        return Err("str2num expects a string".to_owned());
    };
    let v: f64 = s
        .trim()
        .parse()
        .map_err(|_| format!("str2num cannot parse '{s}'"))?;
    Ok(Value::Real(v))
}

fn fn_str2vec(args: &[Value]) -> Result<Value, String> {
    let Some(Value::Str(s)) = args.first() else {
        return Err("str2vec expects a string".to_owned());
    };
    let data: Vec<Complex64> = s.chars().map(|c| Complex64::real(c as u32 as f64)).collect();
    Ok(Value::Matrix {
        rows: data.len(),
        cols: 1,
        data,
        dim: Dimension::DIMENSIONLESS,
    })
}

fn fn_vec2str(args: &[Value]) -> Result<Value, String> {
    let Some(Value::Matrix { data, .. }) = args.first() else {
        return Err("vec2str expects a numeric vector".to_owned());
    };
    let mut s = String::with_capacity(data.len());
    for z in data {
        if let Some(ch) = char::from_u32(z.re.round() as u32) {
            s.push(ch);
        }
    }
    Ok(Value::Str(s))
}
