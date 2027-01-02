use std::collections::BTreeSet;

use crate::error::{CasError, CasLimits, CasResult};
use crate::expr::{Assumptions, ConstKind, Expr, FuncKind, LimitDir};
use crate::poly::{ExprPoly, cancel, parfrac, together};
use crate::rational::Rat;
use crate::simplify::{eval_c64, expand, replace_subexpr, simplify, subst_var};

// =========================================================================
// 1. Symbolic Differentiation (`diff`, `gradient`, `jacobian`, `hessian`)
// =========================================================================

/// Compute the `order`-th exact symbolic derivative of `expr` with respect to `var`.
pub fn diff(expr: &Expr, var: &str, order: u32) -> CasResult<Expr> {
    if order > 32 {
        return Err(CasError::LimitExceeded(format!(
            "Derivative order {order} exceeds limit 32"
        )));
    }
    let mut cur = expr.clone();
    for _ in 0..order {
        cur = diff_once(&cur, var);
        cur = simplify(&cur, &Assumptions::new());
    }
    Ok(cur)
}

fn diff_once(expr: &Expr, var: &str) -> Expr {
    if !expr.contains_var(var) {
        return Expr::zero();
    }
    match expr {
        Expr::Num(_) | Expr::Float(_) | Expr::Const(_) => Expr::zero(),
        Expr::Sym(s) => {
            if s == var {
                Expr::one()
            } else {
                Expr::zero()
            }
        }
        Expr::Add(terms) => Expr::add_many(terms.iter().map(|t| diff_once(t, var)).collect()),
        Expr::Mul(facs) => {
            let mut sum = Vec::with_capacity(facs.len());
            for i in 0..facs.len() {
                let df = diff_once(&facs[i], var);
                if df.is_exact_zero() {
                    continue;
                }
                let mut prod = Vec::with_capacity(facs.len());
                for (j, f) in facs.iter().enumerate() {
                    if i == j {
                        prod.push(df.clone());
                    } else {
                        prod.push(f.clone());
                    }
                }
                sum.push(Expr::mul_many(prod));
            }
            Expr::add_many(sum)
        }
        Expr::Pow(base, exp) => {
            let b_has = base.contains_var(var);
            let e_has = exp.contains_var(var);
            match (b_has, e_has) {
                (false, false) => Expr::zero(),
                (true, false) => {
                    // d(f^c)/dx = c * f^(c-1) * f'
                    let df = diff_once(base, var);
                    Expr::mul_many(vec![
                        (**exp).clone(),
                        Expr::pow((**base).clone(), Expr::sub((**exp).clone(), Expr::one())),
                        df,
                    ])
                }
                (false, true) => {
                    // d(c^g)/dx = c^g * ln(c) * g'
                    let dg = diff_once(exp, var);
                    Expr::mul_many(vec![expr.clone(), Expr::ln((**base).clone()), dg])
                }
                (true, true) => {
                    // d(f^g)/dx = f^g * (g' * ln(f) + g * f' / f)
                    let df = diff_once(base, var);
                    let dg = diff_once(exp, var);
                    let inner = Expr::add(
                        Expr::mul(dg, Expr::ln((**base).clone())),
                        Expr::div(Expr::mul((**exp).clone(), df), (**base).clone()),
                    );
                    Expr::mul(expr.clone(), inner)
                }
            }
        }
        Expr::Func(kind, args) => {
            if args.is_empty() {
                return Expr::zero();
            }
            if args.len() == 1 {
                let u = &args[0];
                let du = diff_once(u, var);
                if du.is_exact_zero() {
                    return Expr::zero();
                }
                let outer = match kind {
                    FuncKind::Sin => Expr::func(FuncKind::Cos, vec![u.clone()]),
                    FuncKind::Cos => Expr::neg(Expr::func(FuncKind::Sin, vec![u.clone()])),
                    FuncKind::Tan => Expr::pow(
                        Expr::func(FuncKind::Cos, vec![u.clone()]),
                        Expr::int(-2),
                    ),
                    FuncKind::Cot => Expr::neg(Expr::pow(
                        Expr::func(FuncKind::Sin, vec![u.clone()]),
                        Expr::int(-2),
                    )),
                    FuncKind::Sec => Expr::mul(
                        Expr::func(FuncKind::Sec, vec![u.clone()]),
                        Expr::func(FuncKind::Tan, vec![u.clone()]),
                    ),
                    FuncKind::Csc => Expr::neg(Expr::mul(
                        Expr::func(FuncKind::Csc, vec![u.clone()]),
                        Expr::func(FuncKind::Cot, vec![u.clone()]),
                    )),
                    FuncKind::Asin => Expr::div(
                        Expr::one(),
                        Expr::sqrt(Expr::sub(Expr::one(), Expr::pow(u.clone(), Expr::int(2)))),
                    ),
                    FuncKind::Acos => Expr::neg(Expr::div(
                        Expr::one(),
                        Expr::sqrt(Expr::sub(Expr::one(), Expr::pow(u.clone(), Expr::int(2)))),
                    )),
                    FuncKind::Atan => Expr::div(
                        Expr::one(),
                        Expr::add(Expr::one(), Expr::pow(u.clone(), Expr::int(2))),
                    ),
                    FuncKind::Acot => Expr::neg(Expr::div(
                        Expr::one(),
                        Expr::add(Expr::one(), Expr::pow(u.clone(), Expr::int(2))),
                    )),
                    FuncKind::Sinh => Expr::func(FuncKind::Cosh, vec![u.clone()]),
                    FuncKind::Cosh => Expr::func(FuncKind::Sinh, vec![u.clone()]),
                    FuncKind::Tanh => Expr::pow(
                        Expr::func(FuncKind::Cosh, vec![u.clone()]),
                        Expr::int(-2),
                    ),
                    FuncKind::Coth => Expr::neg(Expr::pow(
                        Expr::func(FuncKind::Sinh, vec![u.clone()]),
                        Expr::int(-2),
                    )),
                    FuncKind::Asinh => Expr::div(
                        Expr::one(),
                        Expr::sqrt(Expr::add(Expr::pow(u.clone(), Expr::int(2)), Expr::one())),
                    ),
                    FuncKind::Acosh => Expr::div(
                        Expr::one(),
                        Expr::sqrt(Expr::sub(Expr::pow(u.clone(), Expr::int(2)), Expr::one())),
                    ),
                    FuncKind::Atanh => Expr::div(
                        Expr::one(),
                        Expr::sub(Expr::one(), Expr::pow(u.clone(), Expr::int(2))),
                    ),
                    FuncKind::Exp => Expr::exp(u.clone()),
                    FuncKind::Ln => Expr::div(Expr::one(), u.clone()),
                    FuncKind::Abs => Expr::func(FuncKind::Sign, vec![u.clone()]),
                    FuncKind::Sign => Expr::mul(
                        Expr::int(2),
                        Expr::func(FuncKind::DiracDelta, vec![u.clone()]),
                    ),
                    FuncKind::Heaviside => Expr::func(FuncKind::DiracDelta, vec![u.clone()]),
                    FuncKind::Erf => Expr::mul(
                        Expr::div(Expr::int(2), Expr::sqrt(Expr::pi())),
                        Expr::exp(Expr::neg(Expr::pow(u.clone(), Expr::int(2)))),
                    ),
                    _ => return Expr::Derivative(Box::new(expr.clone()), var.to_owned(), 1),
                };
                return Expr::mul(outer, du);
            }
            Expr::Derivative(Box::new(expr.clone()), var.to_owned(), 1)
        }
        Expr::Matrix(rows) => Expr::Matrix(
            rows.iter()
                .map(|r| r.iter().map(|el| diff_once(el, var)).collect())
                .collect(),
        ),
        Expr::List(items) => Expr::List(items.iter().map(|el| diff_once(el, var)).collect()),
        Expr::Eq(a, b) => Expr::Eq(Box::new(diff_once(a, var)), Box::new(diff_once(b, var))),
        _ => Expr::Derivative(Box::new(expr.clone()), var.to_owned(), 1),
    }
}

pub fn gradient(expr: &Expr, vars: &[String]) -> CasResult<Vec<Expr>> {
    vars.iter().map(|v| diff(expr, v, 1)).collect()
}

pub fn jacobian(exprs: &[Expr], vars: &[String]) -> CasResult<Expr> {
    let mut rows = Vec::with_capacity(exprs.len());
    for e in exprs {
        rows.push(gradient(e, vars)?);
    }
    Ok(Expr::Matrix(rows))
}

pub fn hessian(expr: &Expr, vars: &[String]) -> CasResult<Expr> {
    let grad = gradient(expr, vars)?;
    jacobian(&grad, vars)
}

// =========================================================================
// 2. Symbolic Integration (`integrate` & `integrate_definite`)
// =========================================================================

/// Compute indefinite symbolic integral `int(expr, var)`.
pub fn integrate(expr: &Expr, var: &str) -> CasResult<Expr> {
    if let Expr::Matrix(rows) = expr {
        let mut out = Vec::with_capacity(rows.len());
        for r in rows {
            let mut nr = Vec::with_capacity(r.len());
            for el in r {
                nr.push(integrate(el, var)?);
            }
            out.push(nr);
        }
        return Ok(Expr::Matrix(out));
    }
    let res = integrate_rec(expr, var, 0)?;
    Ok(simplify(&res, &Assumptions::new()))
}

fn integrate_rec(expr: &Expr, var: &str, depth: usize) -> CasResult<Expr> {
    if depth > 6 {
        return Err(CasError::Unsupported(format!(
            "Symbolic integration recursion depth exceeded for '{expr:?}'"
        )));
    }
    let x = Expr::sym(var);
    if !expr.contains_var(var) {
        return Ok(Expr::mul(expr.clone(), x));
    }

    // 1. Linearity over Add
    if let Expr::Add(terms) = expr {
        let mut parts = Vec::with_capacity(terms.len());
        for t in terms {
            parts.push(integrate_rec(t, var, depth + 1)?);
        }
        return Ok(Expr::add_many(parts));
    }

    // 2. Pull out constant factor independent of `var`
    let (coeff, dep) = expr.split_independent(var);
    if !coeff.is_one() {
        let inner = integrate_rec(&dep, var, depth + 1)?;
        return Ok(Expr::mul(coeff, inner));
    }

    // 3. Direct elementary patterns (powers, functions of linear `a*x + b`, standard irrationals)
    if let Some(res) = integrate_direct(&dep, var) {
        return Ok(res);
    }

    // 4. Rational functions P(x)/Q(x) via partial fractions!
    if let Some(res) = integrate_rational(&dep, var)? {
        return Ok(res);
    }

    // 5. Try expanding polynomial/trig products (e.g. `(x + 1)^2 * x`, `(sin(x) + cos(x))^2`)
    let exp_e = expand(&dep);
    if matches!(exp_e, Expr::Add(_)) && exp_e != dep {
        return integrate_rec(&exp_e, var, depth + 1);
    }

    // 6. Trigonometric products & powers (`sin^n(ax)*cos^m(ax)`, `sin(ax)*cos(bx)`, etc.)
    if let Some(res) = integrate_trig_product(&dep, var, depth)? {
        return Ok(res);
    }

    // 7. Integration by parts (LIATE: `P(x)*exp(ax+b)`, `P(x)*sin/cos/sinh/cosh(ax+b)`, `P(x)*ln(ax+b)`, `exp(ax)*sin/cos(bx)`)
    if let Some(res) = integrate_by_parts(&dep, var, depth)? {
        return Ok(res);
    }

    // 8. General u-substitution: `f'(x) * g(f(x))`
    if let Some(res) = integrate_u_sub(&dep, var, depth)? {
        return Ok(res);
    }

    // 9. Try simplifying first (e.g. `sin(x)^2 + cos(x)^2` or cancelling rational factors)
    let simp = simplify(&dep, &Assumptions::new());
    if simp != dep {
        return integrate_rec(&simp, var, depth + 1);
    }

    Err(CasError::Unsupported(format!(
        "No elementary antiderivative rule matched for integral w.r.t. '{var}'"
    )))
}

fn integrate_direct(expr: &Expr, var: &str) -> Option<Expr> {
    let x = Expr::sym(var);
    if *expr == x {
        return Some(Expr::div(Expr::pow(x, Expr::int(2)), Expr::int(2)));
    }

    // Power `(a*x + b)^p` where `p` is independent of `var`
    if let Expr::Pow(base, exp) = expr {
        if !exp.contains_var(var) {
            if let Some((a, b)) = base.as_linear(var)
                && !a.is_exact_zero()
            {
                let u = Expr::add(Expr::mul(a.clone(), x.clone()), b);
                if exp.is_neg_one() {
                    return Some(Expr::div(Expr::ln(u), a));
                }
                let np1 = Expr::add((**exp).clone(), Expr::one());
                if !np1.is_exact_zero() {
                    return Some(Expr::div(Expr::pow(u, np1.clone()), Expr::mul(a, np1)));
                }
            }
            // Standard irrationals: `(c2*x^2 + c0)^(-1/2)` and `(a^2 - x^2)^(1/2)`
            if let Expr::Num(re) = exp.as_ref()
                && *re.denom() == num_bigint::BigInt::from(2u32)
                && let Some((c2, c1, c0)) = base.as_quadratic(var)
                && c1.is_exact_zero()
                && !c2.is_exact_zero()
                && !c0.is_exact_zero()
            {
                let num_k = re.numer().to_string();
                if num_k == "-1" {
                    // 1 / sqrt(c0 + c2*x^2)
                    let neg_c2 = Expr::neg(c2.clone());
                    let is_c2_neg = matches!(&c2, Expr::Num(r) if r.is_negative())
                        || matches!(&c2, Expr::Mul(fs) if matches!(fs.first(), Some(Expr::Num(r)) if r.is_negative()));
                    if is_c2_neg {
                        // 1 / sqrt(c0 - |c2|*x^2) = asin(sqrt(|c2|/c0) * x) / sqrt(|c2|)
                        let k = Expr::sqrt(neg_c2);
                        let a_val = Expr::sqrt(c0);
                        return Some(Expr::div(
                            Expr::func(FuncKind::Asin, vec![Expr::div(Expr::mul(k.clone(), x), a_val)]),
                            k,
                        ));
                    }
                    let is_c0_neg = matches!(&c0, Expr::Num(r) if r.is_negative())
                        || matches!(&c0, Expr::Mul(fs) if matches!(fs.first(), Some(Expr::Num(r)) if r.is_negative()));
                    let k = Expr::sqrt(c2);
                    if is_c0_neg {
                        // 1 / sqrt(k^2*x^2 - a^2) = ln(k*x + sqrt(k^2*x^2 - a^2)) / k
                        return Some(Expr::div(
                            Expr::ln(Expr::add(Expr::mul(k.clone(), x), Expr::sqrt((**base).clone()))),
                            k,
                        ));
                    }
                    // 1 / sqrt(k^2*x^2 + a^2) = asinh(k*x / a) / k
                    let a_val = Expr::sqrt(c0);
                    return Some(Expr::div(
                        Expr::func(FuncKind::Asinh, vec![Expr::div(Expr::mul(k.clone(), x), a_val)]),
                        k,
                    ));
                }
                if num_k == "1" {
                    // sqrt(a^2 - k^2*x^2) = (x*sqrt(...) + (a^2/k)*asin(k*x/a)) / 2
                    let is_c2_neg = matches!(&c2, Expr::Num(r) if r.is_negative())
                        || matches!(&c2, Expr::Mul(fs) if matches!(fs.first(), Some(Expr::Num(r)) if r.is_negative()));
                    if is_c2_neg {
                        let k = Expr::sqrt(Expr::neg(c2));
                        let a_val = Expr::sqrt(c0.clone());
                        let term1 = Expr::mul(x.clone(), Expr::sqrt((**base).clone()));
                        let term2 = Expr::mul(
                            Expr::div(c0, k.clone()),
                            Expr::func(FuncKind::Asin, vec![Expr::div(Expr::mul(k, x), a_val)]),
                        );
                        return Some(Expr::div(Expr::add(term1, term2), Expr::int(2)));
                    }
                }
            }
        }
        // Exponential base `c^(a*x + b)` where `c` is independent of `var`
        if !base.contains_var(var)
            && let Some((a, _)) = exp.as_linear(var)
            && !a.is_exact_zero()
        {
            return Some(Expr::div(expr.clone(), Expr::mul(a, Expr::ln((**base).clone()))));
        }
        // `1 / cos(a*x+b)^2 -> tan(a*x+b)/a`, `1 / sin(a*x+b)^2 -> -cot(a*x+b)/a`, `1 / cosh^2 -> tanh/a`
        if exp.as_i64() == Some(-2)
            && let Expr::Func(kind, args) = base.as_ref()
            && args.len() == 1
            && let Some((a, _)) = args[0].as_linear(var)
            && !a.is_exact_zero()
        {
            let u = args[0].clone();
            return match kind {
                FuncKind::Cos => Some(Expr::div(Expr::func(FuncKind::Tan, vec![u]), a)),
                FuncKind::Sin => Some(Expr::neg(Expr::div(Expr::func(FuncKind::Cot, vec![u]), a))),
                FuncKind::Cosh => Some(Expr::div(Expr::func(FuncKind::Tanh, vec![u]), a)),
                FuncKind::Sinh => Some(Expr::neg(Expr::div(Expr::func(FuncKind::Coth, vec![u]), a))),
                _ => None,
            };
        }
        // `sec(u)^2 -> tan(u)/a`, `csc(u)^2 -> -cot(u)/a`
        if exp.as_i64() == Some(2)
            && let Expr::Func(kind, args) = base.as_ref()
            && args.len() == 1
            && let Some((a, _)) = args[0].as_linear(var)
            && !a.is_exact_zero()
        {
            let u = args[0].clone();
            return match kind {
                FuncKind::Sec => Some(Expr::div(Expr::func(FuncKind::Tan, vec![u]), a)),
                FuncKind::Csc => Some(Expr::neg(Expr::div(Expr::func(FuncKind::Cot, vec![u]), a))),
                FuncKind::Sech => Some(Expr::div(Expr::func(FuncKind::Tanh, vec![u]), a)),
                FuncKind::Sin => {
                    // int sin(a*x+b)^2 dx = x/2 - sin(2*(a*x+b))/(4*a)
                    Some(Expr::sub(
                        Expr::div(x, Expr::int(2)),
                        Expr::div(
                            Expr::func(FuncKind::Sin, vec![Expr::mul(Expr::int(2), u)]),
                            Expr::mul(Expr::int(4), a),
                        ),
                    ))
                }
                FuncKind::Cos => {
                    // int cos(a*x+b)^2 dx = x/2 + sin(2*(a*x+b))/(4*a)
                    Some(Expr::add(
                        Expr::div(x, Expr::int(2)),
                        Expr::div(
                            Expr::func(FuncKind::Sin, vec![Expr::mul(Expr::int(2), u)]),
                            Expr::mul(Expr::int(4), a),
                        ),
                    ))
                }
                FuncKind::Tan => {
                    // int tan(u)^2 = tan(u)/a - x
                    Some(Expr::sub(Expr::div(Expr::func(FuncKind::Tan, vec![u]), a), x))
                }
                _ => None,
            };
        }
    }

    // Elementary function of linear argument `f(a*x + b)`
    if let Expr::Func(kind, args) = expr
        && args.len() == 1
        && let Some((a, _)) = args[0].as_linear(var)
        && !a.is_exact_zero()
    {
        let u = args[0].clone();
        return match kind {
            FuncKind::Exp => Some(Expr::div(Expr::exp(u), a)),
            FuncKind::Sin => Some(Expr::neg(Expr::div(Expr::func(FuncKind::Cos, vec![u]), a))),
            FuncKind::Cos => Some(Expr::div(Expr::func(FuncKind::Sin, vec![u]), a)),
            FuncKind::Tan => Some(Expr::neg(Expr::div(
                Expr::ln(Expr::func(FuncKind::Cos, vec![u])),
                a,
            ))),
            FuncKind::Cot => Some(Expr::div(
                Expr::ln(Expr::func(FuncKind::Sin, vec![u])),
                a,
            )),
            FuncKind::Sinh => Some(Expr::div(Expr::func(FuncKind::Cosh, vec![u]), a)),
            FuncKind::Cosh => Some(Expr::div(Expr::func(FuncKind::Sinh, vec![u]), a)),
            FuncKind::Tanh => Some(Expr::div(
                Expr::ln(Expr::func(FuncKind::Cosh, vec![u])),
                a,
            )),
            FuncKind::Ln => Some(Expr::div(
                Expr::sub(Expr::mul(u.clone(), Expr::ln(u.clone())), u),
                a,
            )),
            FuncKind::Asin => Some(Expr::div(
                Expr::add(
                    Expr::mul(u.clone(), Expr::func(FuncKind::Asin, vec![u.clone()])),
                    Expr::sqrt(Expr::sub(Expr::one(), Expr::pow(u, Expr::int(2)))),
                ),
                a,
            )),
            FuncKind::Acos => Some(Expr::div(
                Expr::sub(
                    Expr::mul(u.clone(), Expr::func(FuncKind::Acos, vec![u.clone()])),
                    Expr::sqrt(Expr::sub(Expr::one(), Expr::pow(u, Expr::int(2)))),
                ),
                a,
            )),
            FuncKind::Atan => Some(Expr::div(
                Expr::sub(
                    Expr::mul(u.clone(), Expr::func(FuncKind::Atan, vec![u.clone()])),
                    Expr::div(
                        Expr::ln(Expr::add(Expr::one(), Expr::pow(u, Expr::int(2)))),
                        Expr::int(2),
                    ),
                ),
                a,
            )),
            FuncKind::DiracDelta => Some(Expr::div(
                Expr::func(FuncKind::Heaviside, vec![u]),
                Expr::abs(a),
            )),
            _ => None,
        };
    }

    None
}

/// Integrate rational function `P(x) / Q(x)` via `parfrac` (`ln`, power rule, and `atan`).
fn integrate_rational(expr: &Expr, var: &str) -> CasResult<Option<Expr>> {
    let comb = together(expr);
    let (num, den) = comb.split_num_den();
    if !den.contains_var(var) {
        return Ok(None);
    }
    if ExprPoly::from_expr(&num, var).is_none() || ExprPoly::from_expr(&den, var).is_none() {
        return Ok(None);
    }

    let pf = parfrac(&comb, var)?;
    let mut parts = Vec::new();
    for term in pf.add_terms() {
        if let Some(piece) = integrate_rational_piece(&term, var)? {
            parts.push(piece);
        } else {
            return Ok(None);
        }
    }
    Ok(Some(Expr::add_many(parts)))
}

fn integrate_rational_piece(term: &Expr, var: &str) -> CasResult<Option<Expr>> {
    let (num, den) = term.split_num_den();
    if !den.contains_var(var) {
        // Pure polynomial term
        let Some(p) = ExprPoly::from_expr(&num, var) else {
            return Ok(None);
        };
        let mut acc = Vec::new();
        for (deg, c) in p.coeffs.into_iter().enumerate() {
            let np1 = (deg + 1) as i64;
            acc.push(Expr::div(
                Expr::mul(c, Expr::pow(Expr::sym(var), Expr::int(np1))),
                Expr::mul(Expr::int(np1), den.clone()),
            ));
        }
        return Ok(Some(Expr::add_many(acc)));
    }

    // Check `c / (a*x + b)^m`
    let (den_indep, den_dep) = den.split_independent(var);
    let (base, mult) = match &den_dep {
        Expr::Pow(b, e) if e.as_i64().is_some_and(|k| k >= 1) => ((**b).clone(), e.as_i64().unwrap()),
        other => (other.clone(), 1i64),
    };

    if let Some((a, _b)) = base.as_linear(var)
        && !a.is_exact_zero()
        && !num.contains_var(var)
    {
        let scale = Expr::div(num, den_indep);
        return if mult == 1 {
            Ok(Some(Expr::div(Expr::mul(scale, Expr::ln(base)), a)))
        } else {
            let new_exp = 1 - mult;
            Ok(Some(Expr::div(
                Expr::mul(scale, Expr::pow(base, Expr::int(new_exp))),
                Expr::mul(a, Expr::int(new_exp)),
            )))
        };
    }

    // Irreducible quadratic denominator `(A*x + B) / (c2*x^2 + c1*x + c0)` (multiplicity 1)
    if mult == 1
        && let Some((c2, c1, c0)) = base.as_quadratic(var)
        && !c2.is_exact_zero()
        && let Some((a_num, b_num)) = num.as_linear(var)
    {
        // Rewrite A*x + B = (A / (2*c2)) * (2*c2*x + c1) + (B - A*c1/(2*c2))
        let scale_inv = Expr::div(Expr::one(), den_indep);
        let log_coeff = cancel(&Expr::div(a_num.clone(), Expr::mul(Expr::int(2), c2.clone())));
        let rem_const = simplify(
            &Expr::sub(
                b_num,
                Expr::mul(log_coeff.clone(), c1.clone()),
            ),
            &Assumptions::new(),
        );

        let mut parts = Vec::new();
        if !log_coeff.is_exact_zero() {
            parts.push(Expr::mul_many(vec![
                scale_inv.clone(),
                log_coeff,
                Expr::ln(base.clone()),
            ]));
        }
        if !rem_const.is_exact_zero() {
            // Complete square: c2*x^2 + c1*x + c0 = c2 * ((x + c1/(2*c2))^2 + delta)
            // where delta = c0/c2 - c1^2/(4*c2^2) = (4*c2*c0 - c1^2) / (4*c2^2)
            let four_ac_m_b2 = simplify(
                &expand(&Expr::sub(
                    Expr::mul_many(vec![Expr::int(4), c2.clone(), c0]),
                    Expr::pow(c1.clone(), Expr::int(2)),
                )),
                &Assumptions::new(),
            );
            let is_neg_disc = matches!(&four_ac_m_b2, Expr::Num(r) if r.is_negative());
            if is_neg_disc {
                // Real roots exist: int 1/(c2*(u^2 - k^2)) = 1/(2*c2*k) * ln((u - k)/(u + k))
                let d_pos = Expr::neg(four_ac_m_b2);
                let sq = Expr::sqrt(d_pos);
                let two_c2_x_p_c1 = Expr::add(Expr::mul(Expr::mul(Expr::int(2), c2), Expr::sym(var)), c1);
                let log_term = Expr::ln(Expr::div(
                    Expr::sub(two_c2_x_p_c1.clone(), sq.clone()),
                    Expr::add(two_c2_x_p_c1, sq.clone()),
                ));
                parts.push(Expr::div(Expr::mul_many(vec![scale_inv, rem_const, log_term]), sq));
            } else {
                // int dx / (c2*x^2 + c1*x + c0) = 2 / sqrt(4*c2*c0 - c1^2) * atan((2*c2*x + c1) / sqrt(4*c2*c0 - c1^2))
                let sq = Expr::sqrt(four_ac_m_b2);
                let arg = cancel(&Expr::div(
                    Expr::add(Expr::mul(Expr::mul(Expr::int(2), c2), Expr::sym(var)), c1),
                    sq.clone(),
                ));
                parts.push(Expr::mul_many(vec![
                    scale_inv,
                    rem_const,
                    Expr::div(Expr::int(2), sq),
                    Expr::func(FuncKind::Atan, vec![arg]),
                ]));
            }
        }
        return Ok(Some(Expr::add_many(parts)));
    }

    // Repeated quadratic `(A*x + B) / (x^2 + a^2)^2`
    if mult == 2
        && let Some((c2, c1, c0)) = base.as_quadratic(var)
        && c1.is_exact_zero()
        && !c2.is_exact_zero()
        && !c0.is_exact_zero()
        && let Some((a_num, b_num)) = num.as_linear(var)
    {
        let scale_inv = Expr::div(Expr::one(), den_indep);
        let mut parts = Vec::new();
        if !a_num.is_exact_zero() {
            // int A*x / (c2*x^2 + c0)^2 = -A / (2*c2*(c2*x^2 + c0))
            parts.push(Expr::neg(Expr::div(
                Expr::mul(scale_inv.clone(), a_num),
                Expr::mul_many(vec![Expr::int(2), c2.clone(), base.clone()]),
            )));
        }
        if !b_num.is_exact_zero() {
            // int 1 / (c2*x^2 + c0)^2 = x / (2*c0*(c2*x^2 + c0)) + 1/(2*c0) * int 1/(c2*x^2 + c0)
            let t1 = Expr::div(
                Expr::sym(var),
                Expr::mul_many(vec![Expr::int(2), c0.clone(), base]),
            );
            let a_sq = cancel(&Expr::div(c0.clone(), c2.clone()));
            let a_root = Expr::sqrt(a_sq);
            let t2 = Expr::div(
                Expr::func(FuncKind::Atan, vec![Expr::div(Expr::sym(var), a_root.clone())]),
                Expr::mul_many(vec![Expr::int(2), c0, c2, a_root]),
            );
            parts.push(Expr::mul_many(vec![scale_inv, b_num, Expr::add(t1, t2)]));
        }
        return Ok(Some(Expr::add_many(parts)));
    }

    Ok(None)
}

/// Integrate trigonometric products and powers (`sin(ax)*cos(bx)`, `sin^k(x)*cos^m(x)`).
fn integrate_trig_product(expr: &Expr, var: &str, depth: usize) -> CasResult<Option<Expr>> {
    let facs = expr.mul_factors();
    // Product of two trig functions: sin(u)*cos(v), sin(u)*sin(v), cos(u)*cos(v)
    if facs.len() == 2 {
        match (&facs[0], &facs[1]) {
            (Expr::Func(FuncKind::Sin, a), Expr::Func(FuncKind::Cos, b))
            | (Expr::Func(FuncKind::Cos, b), Expr::Func(FuncKind::Sin, a))
                if a.len() == 1 && b.len() == 1 =>
            {
                let rewritten = Expr::div(
                    Expr::add(
                        Expr::func(FuncKind::Sin, vec![Expr::add(a[0].clone(), b[0].clone())]),
                        Expr::func(FuncKind::Sin, vec![Expr::sub(a[0].clone(), b[0].clone())]),
                    ),
                    Expr::int(2),
                );
                return Ok(Some(integrate_rec(&rewritten, var, depth + 1)?));
            }
            (Expr::Func(FuncKind::Sin, a), Expr::Func(FuncKind::Sin, b))
                if a.len() == 1 && b.len() == 1 =>
            {
                let rewritten = Expr::div(
                    Expr::sub(
                        Expr::func(FuncKind::Cos, vec![Expr::sub(a[0].clone(), b[0].clone())]),
                        Expr::func(FuncKind::Cos, vec![Expr::add(a[0].clone(), b[0].clone())]),
                    ),
                    Expr::int(2),
                );
                return Ok(Some(integrate_rec(&rewritten, var, depth + 1)?));
            }
            (Expr::Func(FuncKind::Cos, a), Expr::Func(FuncKind::Cos, b))
                if a.len() == 1 && b.len() == 1 =>
            {
                let rewritten = Expr::div(
                    Expr::add(
                        Expr::func(FuncKind::Cos, vec![Expr::sub(a[0].clone(), b[0].clone())]),
                        Expr::func(FuncKind::Cos, vec![Expr::add(a[0].clone(), b[0].clone())]),
                    ),
                    Expr::int(2),
                );
                return Ok(Some(integrate_rec(&rewritten, var, depth + 1)?));
            }
            _ => {}
        }
    }

    // Power `sin(a*x+b)^n` or `cos(a*x+b)^n` for small integer `n >= 3` via reduction formula
    if let Expr::Pow(base, exp) = expr
        && let Some(n) = exp.as_i64()
        && (3..=10).contains(&n)
        && let Expr::Func(kind, args) = base.as_ref()
        && args.len() == 1
        && let Some((a, _)) = args[0].as_linear(var)
        && !a.is_exact_zero()
    {
        let u = args[0].clone();
        match kind {
            FuncKind::Sin => {
                // int sin^n(u) dx = -sin^(n-1)(u)*cos(u)/(a*n) + ((n-1)/n)*int sin^(n-2)(u) dx
                let term1 = Expr::neg(Expr::div(
                    Expr::mul(
                        Expr::pow(Expr::func(FuncKind::Sin, vec![u.clone()]), Expr::int(n - 1)),
                        Expr::func(FuncKind::Cos, vec![u.clone()]),
                    ),
                    Expr::mul(a, Expr::int(n)),
                ));
                let lower = integrate_rec(
                    &Expr::pow(Expr::func(FuncKind::Sin, vec![u]), Expr::int(n - 2)),
                    var,
                    depth + 1,
                )?;
                return Ok(Some(Expr::add(
                    term1,
                    Expr::mul(Expr::rat(n - 1, n), lower),
                )));
            }
            FuncKind::Cos => {
                let term1 = Expr::div(
                    Expr::mul(
                        Expr::pow(Expr::func(FuncKind::Cos, vec![u.clone()]), Expr::int(n - 1)),
                        Expr::func(FuncKind::Sin, vec![u.clone()]),
                    ),
                    Expr::mul(a, Expr::int(n)),
                );
                let lower = integrate_rec(
                    &Expr::pow(Expr::func(FuncKind::Cos, vec![u]), Expr::int(n - 2)),
                    var,
                    depth + 1,
                )?;
                return Ok(Some(Expr::add(
                    term1,
                    Expr::mul(Expr::rat(n - 1, n), lower),
                )));
            }
            _ => {}
        }
    }

    Ok(None)
}

/// Integration by parts (tabular LIATE + cyclic `exp(ax)*sin/cos(bx)`).
fn integrate_by_parts(expr: &Expr, var: &str, depth: usize) -> CasResult<Option<Expr>> {
    let facs = expr.mul_factors();
    if facs.len() < 2 {
        return Ok(None);
    }

    // Separate into polynomial factor `P(x)` and transcendental factors
    let mut poly_facs = Vec::new();
    let mut trans_facs = Vec::new();
    for f in &facs {
        if ExprPoly::from_expr(f, var).is_some() {
            poly_facs.push(f.clone());
        } else {
            trans_facs.push(f.clone());
        }
    }

    // Case A: Cyclic `exp(a*x + c1) * sin/cos(b*x + c2)` (optionally times a polynomial!)
    if trans_facs.len() == 2 && poly_facs.is_empty() {
        let pair = match (&trans_facs[0], &trans_facs[1]) {
            (Expr::Func(FuncKind::Exp, ea), Expr::Func(tk @ (FuncKind::Sin | FuncKind::Cos), ta))
            | (Expr::Func(tk @ (FuncKind::Sin | FuncKind::Cos), ta), Expr::Func(FuncKind::Exp, ea))
                if ea.len() == 1 && ta.len() == 1 =>
            {
                Some((&ea[0], tk, &ta[0]))
            }
            _ => None,
        };
        if let Some((e_arg, tk, t_arg)) = pair
            && let (Some((a, _)), Some((b, _))) = (e_arg.as_linear(var), t_arg.as_linear(var))
            && !a.is_exact_zero()
            && !b.is_exact_zero()
        {
            let denom = Expr::add(Expr::pow(a.clone(), Expr::int(2)), Expr::pow(b.clone(), Expr::int(2)));
            let e_term = Expr::exp(e_arg.clone());
            let s_term = Expr::func(FuncKind::Sin, vec![t_arg.clone()]);
            let c_term = Expr::func(FuncKind::Cos, vec![t_arg.clone()]);
            let numer = if *tk == FuncKind::Sin {
                Expr::sub(Expr::mul(a, s_term), Expr::mul(b, c_term))
            } else {
                Expr::add(Expr::mul(a, c_term), Expr::mul(b, s_term))
            };
            return Ok(Some(Expr::div(Expr::mul(e_term, numer), denom)));
        }
    }

    // Case B: `P(x) * g(x)` where `g(x)` is single transcendental factor
    if !poly_facs.is_empty() && trans_facs.len() == 1 {
        let p_expr = expand(&Expr::mul_many(poly_facs));
        let g_expr = &trans_facs[0];
        let Some(p_poly) = ExprPoly::from_expr(&p_expr, var) else {
            return Ok(None);
        };
        if p_poly.degree() > 10 {
            return Ok(None);
        }

        // B1: `P(x) * ln(a*x + b)` or `P(x) * atan(a*x)` or `P(x) * asin(a*x)` -> u = g, dv = P(x)
        if let Expr::Func(FuncKind::Ln | FuncKind::Atan | FuncKind::Asin | FuncKind::Acos, _) = g_expr {
            let v = integrate_rec(&p_expr, var, depth + 1)?;
            let du = diff_once(g_expr, var);
            let rem_integrand = simplify(&Expr::mul(v.clone(), du), &Assumptions::new());
            if let Ok(rem_int) = integrate_rec(&rem_integrand, var, depth + 1) {
                return Ok(Some(Expr::sub(Expr::mul(g_expr.clone(), v), rem_int)));
            }
        }

        // B2: `P(x) * ln(x)^k`
        if let Expr::Pow(b, e) = g_expr
            && let Some(k) = e.as_i64()
            && (2..=4).contains(&k)
            && matches!(b.as_ref(), Expr::Func(FuncKind::Ln, _))
        {
            let v = integrate_rec(&p_expr, var, depth + 1)?;
            let du = diff_once(g_expr, var);
            let rem_integrand = simplify(&Expr::mul(v.clone(), du), &Assumptions::new());
            if let Ok(rem_int) = integrate_rec(&rem_integrand, var, depth + 1) {
                return Ok(Some(Expr::sub(Expr::mul(g_expr.clone(), v), rem_int)));
            }
        }

        // B3: Tabular integration by parts for `P(x) * (exp | sin | cos | sinh | cosh)(a*x + b)`
        if let Expr::Func(FuncKind::Exp | FuncKind::Sin | FuncKind::Cos | FuncKind::Sinh | FuncKind::Cosh, args) = g_expr
            && args.len() == 1
            && args[0].as_linear(var).is_some_and(|(a, _)| !a.is_exact_zero())
        {
            let mut acc = Vec::new();
            let mut u = p_expr;
            let mut v = g_expr.clone();
            let mut sign = 1i64;
            for _ in 0..=(p_poly.degree() + 1) {
                if u.is_exact_zero() {
                    break;
                }
                let (vc, vdep) = v.split_independent(var);
                let v_next = integrate_direct(&vdep, var).ok_or_else(|| {
                    CasError::Unsupported("Tabular integration step failed".to_owned())
                })?;
                v = Expr::mul(vc, v_next);
                let term = Expr::mul(u.clone(), v.clone());
                acc.push(if sign > 0 { term } else { Expr::neg(term) });
                u = simplify(&diff_once(&u, var), &Assumptions::new());
                sign = -sign;
            }
            return Ok(Some(Expr::add_many(acc)));
        }
    }

    Ok(None)
}

/// General u-substitution: collect nontrivial subexpressions `u(x)`, check if `expr / u'` depends on `x` only via `u`.
fn integrate_u_sub(expr: &Expr, var: &str, depth: usize) -> CasResult<Option<Expr>> {
    let mut candidates = BTreeSet::new();
    collect_subexpr_candidates(expr, var, &mut candidates);
    let u_sym_name = "__om_u_sub__";
    let u_sym = Expr::sym(u_sym_name);

    for cand in candidates {
        if cand == Expr::sym(var) || !cand.contains_var(var) {
            continue;
        }
        let du = simplify(&diff_once(&cand, var), &Assumptions::new());
        if du.is_exact_zero() {
            continue;
        }
        let quotient = simplify(&cancel(&Expr::div(expr.clone(), du)), &Assumptions::new());
        let replaced = replace_subexpr(&quotient, &cand, &u_sym);
        if !replaced.contains_var(var)
            && replaced.contains_var(u_sym_name)
            && let Ok(antideriv_u) = integrate_rec(&replaced, u_sym_name, depth + 1)
        {
            let back = subst_var(&antideriv_u, u_sym_name, cand);
            return Ok(Some(back));
        }
    }
    Ok(None)
}

fn collect_subexpr_candidates(expr: &Expr, var: &str, out: &mut BTreeSet<Expr>) {
    match expr {
        Expr::Func(_, args) => {
            if expr.contains_var(var) {
                out.insert(expr.clone());
            }
            for a in args {
                if a.contains_var(var) {
                    out.insert(a.clone());
                    collect_subexpr_candidates(a, var, out);
                }
            }
        }
        Expr::Pow(b, e) => {
            if b.contains_var(var) {
                out.insert((**b).clone());
                collect_subexpr_candidates(b, var, out);
            }
            if e.contains_var(var) {
                out.insert((**e).clone());
                collect_subexpr_candidates(e, var, out);
            }
        }
        Expr::Add(v) | Expr::Mul(v) => {
            for item in v {
                collect_subexpr_candidates(item, var, out);
            }
        }
        _ => {}
    }
}

/// Compute definite integral `int_{lower}^{upper} expr d(var)` via improper-integral rules or Newton-Leibniz.
pub fn integrate_definite(
    expr: &Expr,
    var: &str,
    lower: &Expr,
    upper: &Expr,
    assump: &Assumptions,
) -> CasResult<Expr> {
    // 1. Classical improper integrals on [0, oo) and (-oo, oo)
    if *upper == Expr::inf() {
        if lower.is_exact_zero()
            && let Some(val) = improper_zero_to_inf(expr, var, assump)?
        {
            return Ok(simplify(&val, assump));
        }
        if *lower == Expr::neg_inf()
            && let Some(val) = improper_neg_inf_to_inf(expr, var, assump)?
        {
            return Ok(simplify(&val, assump));
        }
    }

    // 2. Compute antiderivative and evaluate F(upper) - F(lower) using limits
    let antideriv = integrate(expr, var)?;
    let f_hi = if matches!(upper, Expr::Const(ConstKind::Inf | ConstKind::NegInf)) {
        limit(&antideriv, var, upper, LimitDir::Minus)?
    } else {
        limit(&antideriv, var, upper, LimitDir::Minus)
            .unwrap_or_else(|_| subst_var(&antideriv, var, upper.clone()))
    };
    let f_lo = if matches!(lower, Expr::Const(ConstKind::Inf | ConstKind::NegInf)) {
        limit(&antideriv, var, lower, LimitDir::Plus)?
    } else {
        limit(&antideriv, var, lower, LimitDir::Plus)
            .unwrap_or_else(|_| subst_var(&antideriv, var, lower.clone()))
    };

    if matches!(f_hi, Expr::Const(ConstKind::Inf | ConstKind::NegInf))
        || matches!(f_lo, Expr::Const(ConstKind::Inf | ConstKind::NegInf))
    {
        return Err(CasError::Divergent(
            "Definite integral diverges at integration boundary".to_owned(),
        ));
    }

    Ok(simplify(&Expr::sub(f_hi, f_lo), assump))
}

fn improper_zero_to_inf(expr: &Expr, var: &str, assump: &Assumptions) -> CasResult<Option<Expr>> {
    if let Expr::Add(terms) = expr {
        let mut acc = Vec::new();
        for t in terms {
            if let Some(v) = improper_zero_to_inf(t, var, assump)? {
                acc.push(v);
            } else {
                return Ok(None);
            }
        }
        return Ok(Some(Expr::add_many(acc)));
    }
    let (coeff, dep) = expr.split_independent(var);
    // Gaussian: `exp(-a*x^2)` on [0, oo) -> sqrt(pi/a)/2; `x^2*exp(-a*x^2)` -> sqrt(pi)/(4*a^(3/2))
    if let Expr::Func(FuncKind::Exp, args) = &dep
        && args.len() == 1
        && let Some((c2, c1, c0)) = args[0].as_quadratic(var)
        && !c2.is_exact_zero()
        && c1.is_exact_zero()
    {
        let alpha = simplify(&Expr::neg(c2), assump);
        if is_definitely_nonpositive(&alpha, assump) {
            return Err(CasError::Divergent(
                "Gaussian integral diverges (non-positive decay coefficient)".to_owned(),
            ));
        }
        return Ok(Some(Expr::mul_many(vec![
            coeff,
            Expr::exp(c0),
            Expr::rat(1, 2),
            Expr::sqrt(Expr::div(Expr::pi(), alpha)),
        ])));
    }
    // `x^n * exp(-a*x)` on [0, oo) -> n! / a^(n+1)
    let mut x_pow: i64 = 0;
    let mut exp_alpha: Option<Expr> = None;
    let mut trig_part: Option<(FuncKind, Expr)> = None;
    let mut handled = true;
    for f in dep.mul_factors() {
        if f == Expr::sym(var) {
            x_pow += 1;
        } else if let Expr::Pow(b, e) = &f
            && **b == Expr::sym(var)
            && let Some(k) = e.as_i64()
            && k >= 1
        {
            x_pow += k;
        } else if let Expr::Func(FuncKind::Exp, args) = &f
            && args.len() == 1
            && let Some((a, b)) = args[0].as_linear(var)
            && !a.is_exact_zero()
            && b.is_exact_zero()
            && exp_alpha.is_none()
        {
            exp_alpha = Some(simplify(&Expr::neg(a), assump));
        } else if let Expr::Func(k @ (FuncKind::Sin | FuncKind::Cos), args) = &f
            && args.len() == 1
            && let Some((w, b)) = args[0].as_linear(var)
            && !w.is_exact_zero()
            && b.is_exact_zero()
            && trig_part.is_none()
        {
            trig_part = Some((k.clone(), w));
        } else {
            handled = false;
            break;
        }
    }
    if handled
        && let Some(alpha) = exp_alpha
    {
        if is_definitely_nonpositive(&alpha, assump) {
            return Err(CasError::Divergent(
                "Exponential integral on [0, oo) diverges".to_owned(),
            ));
        }
        if let Some((tk, w)) = trig_part {
            if x_pow == 0 {
                let den = Expr::add(
                    Expr::pow(alpha.clone(), Expr::int(2)),
                    Expr::pow(w.clone(), Expr::int(2)),
                );
                let num = if tk == FuncKind::Sin { w } else { alpha };
                return Ok(Some(Expr::mul(coeff, Expr::div(num, den))));
            }
        } else if (0..=20).contains(&x_pow) {
            let fact = Expr::func(FuncKind::Factorial, vec![Expr::int(x_pow)]);
            return Ok(Some(Expr::mul(
                coeff,
                Expr::div(fact, Expr::pow(alpha, Expr::int(x_pow + 1))),
            )));
        }
    }

    Ok(None)
}

fn improper_neg_inf_to_inf(expr: &Expr, var: &str, assump: &Assumptions) -> CasResult<Option<Expr>> {
    let (coeff, dep) = expr.split_independent(var);
    // Gaussian `exp(-a*x^2 + b*x + c)` on (-oo, oo) -> exp(c + b^2/(4*a)) * sqrt(pi / a)
    if let Expr::Func(FuncKind::Exp, args) = &dep
        && args.len() == 1
        && let Some((c2, c1, c0)) = args[0].as_quadratic(var)
        && !c2.is_exact_zero()
    {
        let alpha = simplify(&Expr::neg(c2), assump);
        if is_definitely_nonpositive(&alpha, assump) {
            return Err(CasError::Divergent(
                "Gaussian integral on (-oo, oo) diverges".to_owned(),
            ));
        }
        let shift_exp = Expr::add(
            c0,
            Expr::div(
                Expr::pow(c1, Expr::int(2)),
                Expr::mul(Expr::int(4), alpha.clone()),
            ),
        );
        return Ok(Some(Expr::mul_many(vec![
            coeff,
            Expr::exp(shift_exp),
            Expr::sqrt(Expr::div(Expr::pi(), alpha)),
        ])));
    }
    Ok(None)
}

fn is_definitely_nonpositive(e: &Expr, assump: &Assumptions) -> bool {
    if assump.is_nonpositive(e) {
        return true;
    }
    if e.free_symbols().is_empty()
        && let Some(c) = eval_c64(e)
        && c.re <= 0.0
    {
        return true;
    }
    false
}

// =========================================================================
// 3. Taylor & Maclaurin Series (`series`) via Truncated Power Series Algebra
// =========================================================================

/// Truncated formal power series `sum_{k=0..order-1} coeffs[k] * t^k` (around `t = var - x0`).
#[derive(Clone, Debug)]
struct Tps {
    /// Leading valuation shift (`t^shift * sum c[k] t^k`), allows Laurent series for limits!
    shift: i32,
    coeffs: Vec<Expr>,
}

impl Tps {
    fn zero(n: usize) -> Self {
        Self {
            shift: 0,
            coeffs: vec![Expr::zero(); n],
        }
    }

    fn constant(c: Expr, n: usize) -> Self {
        let mut coeffs = vec![Expr::zero(); n];
        if n > 0 {
            coeffs[0] = c;
        }
        Self { shift: 0, coeffs }
    }

    fn t_var(n: usize) -> Self {
        let mut coeffs = vec![Expr::zero(); n];
        if n > 1 {
            coeffs[1] = Expr::one();
        }
        Self { shift: 0, coeffs }
    }

    fn normalize(&mut self) {
        let mut first_nz = 0usize;
        while first_nz < self.coeffs.len() && self.coeffs[first_nz].is_exact_zero() {
            first_nz += 1;
        }
        if first_nz == self.coeffs.len() {
            self.shift = 0;
            return;
        }
        if first_nz > 0 {
            let n = self.coeffs.len();
            self.coeffs.drain(0..first_nz);
            self.coeffs.resize(n, Expr::zero());
            self.shift += first_nz as i32;
        }
    }

    fn is_zero(&self) -> bool {
        self.coeffs.iter().all(Expr::is_exact_zero)
    }

    fn add(&self, other: &Self, n: usize) -> Self {
        if self.is_zero() {
            return other.clone();
        }
        if other.is_zero() {
            return self.clone();
        }
        let min_shift = self.shift.min(other.shift);
        let mut out = vec![Expr::zero(); n];
        for (i, slot) in out.iter_mut().enumerate().take(n) {
            let deg = min_shift + i as i32;
            let a = self.coeff_at(deg);
            let b = other.coeff_at(deg);
            *slot = simplify(&Expr::add(a, b), &Assumptions::new());
        }
        let mut res = Self {
            shift: min_shift,
            coeffs: out,
        };
        res.normalize();
        res
    }

    fn coeff_at(&self, deg: i32) -> Expr {
        let idx = deg - self.shift;
        if idx >= 0 && (idx as usize) < self.coeffs.len() {
            self.coeffs[idx as usize].clone()
        } else {
            Expr::zero()
        }
    }

    fn mul(&self, other: &Self, n: usize) -> Self {
        if self.is_zero() || other.is_zero() {
            return Self::zero(n);
        }
        let mut out = vec![Expr::zero(); n];
        for i in 0..n {
            if self.coeffs[i].is_exact_zero() {
                continue;
            }
            for j in 0..(n - i) {
                if other.coeffs[j].is_exact_zero() {
                    continue;
                }
                let p = Expr::mul(self.coeffs[i].clone(), other.coeffs[j].clone());
                out[i + j] = Expr::add(out[i + j].clone(), p);
            }
        }
        for c in &mut out {
            *c = simplify(c, &Assumptions::new());
        }
        let mut res = Self {
            shift: self.shift + other.shift,
            coeffs: out,
        };
        res.normalize();
        res
    }

    fn recip(&self, n: usize) -> CasResult<Self> {
        let mut s = self.clone();
        s.normalize();
        if s.is_zero() {
            return Err(CasError::DivisionByZero(
                "Division by identically zero power series".to_owned(),
            ));
        }
        let c0 = s.coeffs[0].clone();
        let inv_c0 = cancel(&Expr::div(Expr::one(), c0));
        let mut out = vec![Expr::zero(); n];
        out[0] = inv_c0.clone();
        for k in 1..n {
            let mut sum = Expr::zero();
            for j in 1..=k {
                if !s.coeffs[j].is_exact_zero() && !out[k - j].is_exact_zero() {
                    sum = Expr::add(sum, Expr::mul(s.coeffs[j].clone(), out[k - j].clone()));
                }
            }
            out[k] = simplify(&Expr::mul(Expr::neg(inv_c0.clone()), sum), &Assumptions::new());
        }
        Ok(Self {
            shift: -s.shift,
            coeffs: out,
        })
    }

    /// Extract constant term `a0` and zero-constant remainder `u` (when `shift >= 0`).
    fn split_const_and_rem(&self, n: usize) -> Option<(Expr, Vec<Expr>)> {
        if self.shift < 0 {
            return None;
        }
        let mut rem = vec![Expr::zero(); n];
        let a0 = self.coeff_at(0);
        for (k, slot) in rem.iter_mut().enumerate().take(n).skip(1) {
            *slot = self.coeff_at(k as i32);
        }
        Some((a0, rem))
    }

    /// Compose `f(u)` where `f(y) = sum_{m=0..n-1} f_coeffs[m] * y^m` and `u[0] == 0`.
    fn compose_zero_const(u_coeffs: &[Expr], f_coeffs: &[Expr], n: usize) -> Self {
        let mut out = vec![Expr::zero(); n];
        if n == 0 {
            return Self::zero(0);
        }
        out[0] = f_coeffs[0].clone();
        let u_tps = Self {
            shift: 0,
            coeffs: u_coeffs.to_vec(),
        };
        let mut u_pow = Self::constant(Expr::one(), n);
        for f_c in f_coeffs.iter().take(n).skip(1) {
            u_pow = u_pow.mul(&u_tps, n);
            if f_c.is_exact_zero() || u_pow.is_zero() {
                continue;
            }
            for (k, slot) in out.iter_mut().enumerate().take(n) {
                let c_k = u_pow.coeff_at(k as i32);
                if !c_k.is_exact_zero() {
                    *slot = Expr::add(slot.clone(), Expr::mul(f_c.clone(), c_k));
                }
            }
        }
        for c in &mut out {
            *c = simplify(c, &Assumptions::new());
        }
        let mut res = Self {
            shift: 0,
            coeffs: out,
        };
        res.normalize();
        res
    }
}

fn eval_tps(expr: &Expr, var: &str, x0: &Expr, n: usize) -> CasResult<Tps> {
    if !expr.contains_var(var) {
        return Ok(Tps::constant(expr.clone(), n));
    }
    match expr {
        Expr::Sym(s) if s == var => {
            // x = x0 + t
            let mut out = Tps::t_var(n);
            if !x0.is_exact_zero() {
                out = out.add(&Tps::constant(x0.clone(), n), n);
            }
            Ok(out)
        }
        Expr::Add(terms) => {
            let mut acc = Tps::zero(n);
            for t in terms {
                acc = acc.add(&eval_tps(t, var, x0, n)?, n);
            }
            Ok(acc)
        }
        Expr::Mul(facs) => {
            let mut acc = Tps::constant(Expr::one(), n);
            for f in facs {
                acc = acc.mul(&eval_tps(f, var, x0, n)?, n);
            }
            Ok(acc)
        }
        Expr::Pow(base, exp) => {
            let b_tps = eval_tps(base, var, x0, n)?;
            if !exp.contains_var(var) {
                if let Some(k) = exp.as_i64() {
                    if k == 0 {
                        return Ok(Tps::constant(Expr::one(), n));
                    }
                    let (mut cur, abs_k) = if k < 0 {
                        (b_tps.recip(n)?, k.unsigned_abs())
                    } else {
                        (b_tps, k as u64)
                    };
                    let mut acc = Tps::constant(Expr::one(), n);
                    let mut p = abs_k;
                    while p > 0 {
                        if p & 1 == 1 {
                            acc = acc.mul(&cur, n);
                        }
                        p >>= 1;
                        if p > 0 {
                            cur = cur.mul(&cur, n);
                        }
                    }
                    return Ok(acc);
                }
                // General binomial expansion `(a0 + u)^alpha = a0^alpha * sum C(alpha, k) (u/a0)^k`
                if let Some((a0, rem)) = b_tps.split_const_and_rem(n)
                    && !a0.is_exact_zero()
                {
                    let inv_a0 = cancel(&Expr::div(Expr::one(), a0.clone()));
                    let u_norm: Vec<Expr> = rem
                        .into_iter()
                        .map(|c| simplify(&Expr::mul(c, inv_a0.clone()), &Assumptions::new()))
                        .collect();
                    let mut binom = Vec::with_capacity(n);
                    let mut cur_c = Expr::one();
                    for k in 0..n {
                        binom.push(cur_c.clone());
                        let num = Expr::sub((**exp).clone(), Expr::int(k as i64));
                        cur_c = simplify(
                            &Expr::div(Expr::mul(cur_c, num), Expr::int((k + 1) as i64)),
                            &Assumptions::new(),
                        );
                    }
                    let composed = Tps::compose_zero_const(&u_norm, &binom, n);
                    return Ok(composed.mul(&Tps::constant(Expr::pow(a0, (**exp).clone()), n), n));
                }
            }
            // Fallback: exp(e * ln(b))
            let ln_b = eval_tps(&Expr::ln((**base).clone()), var, x0, n)?;
            let e_tps = eval_tps(exp, var, x0, n)?;
            let prod = ln_b.mul(&e_tps, n);
            tps_exp(&prod, n)
        }
        Expr::Func(kind, args) if args.len() == 1 => {
            let arg_tps = eval_tps(&args[0], var, x0, n)?;
            match kind {
                FuncKind::Exp => tps_exp(&arg_tps, n),
                FuncKind::Ln => tps_ln(&arg_tps, n),
                FuncKind::Sin => tps_sin(&arg_tps, n),
                FuncKind::Cos => tps_cos(&arg_tps, n),
                FuncKind::Tan => {
                    let s = tps_sin(&arg_tps, n)?;
                    let c = tps_cos(&arg_tps, n)?;
                    Ok(s.mul(&c.recip(n)?, n))
                }
                FuncKind::Sinh => tps_sinh(&arg_tps, n),
                FuncKind::Cosh => tps_cosh(&arg_tps, n),
                FuncKind::Tanh => {
                    let s = tps_sinh(&arg_tps, n)?;
                    let c = tps_cosh(&arg_tps, n)?;
                    Ok(s.mul(&c.recip(n)?, n))
                }
                FuncKind::Atan => tps_atan(&arg_tps, n),
                FuncKind::Asin => tps_asin(&arg_tps, n),
                _ => Err(CasError::Unsupported(format!(
                    "Series expansion for '{}' not directly supported in TPS",
                    kind.sympy_name()
                ))),
            }
        }
        _ => Err(CasError::Unsupported(
            "Unsupported expression in power series".to_owned(),
        )),
    }
}

fn tps_exp(s: &Tps, n: usize) -> CasResult<Tps> {
    let Some((a0, u)) = s.split_const_and_rem(n) else {
        return Err(CasError::DomainError("Essential singularity in exp series".to_owned()));
    };
    let mut f = Vec::with_capacity(n);
    let mut fact = Rat::one();
    for k in 0..n {
        if k > 0 {
            fact = fact * Rat::from_i64(k as i64);
        }
        f.push(Expr::Num(fact.recip()?));
    }
    let composed = Tps::compose_zero_const(&u, &f, n);
    Ok(composed.mul(&Tps::constant(Expr::exp(a0), n), n))
}

fn tps_ln(s: &Tps, n: usize) -> CasResult<Tps> {
    let Some((a0, u)) = s.split_const_and_rem(n) else {
        return Err(CasError::DomainError("Logarithmic branch point in ln series".to_owned()));
    };
    if a0.is_exact_zero() {
        return Err(CasError::DomainError("ln(0) singularity in series expansion".to_owned()));
    }
    let inv_a0 = cancel(&Expr::div(Expr::one(), a0.clone()));
    let u_norm: Vec<Expr> = u
        .into_iter()
        .map(|c| simplify(&Expr::mul(c, inv_a0.clone()), &Assumptions::new()))
        .collect();
    let mut f = vec![Expr::zero(); n];
    for (k, slot) in f.iter_mut().enumerate().skip(1) {
        let sign = if k % 2 == 1 { 1i64 } else { -1i64 };
        *slot = Expr::rat(sign, k as i64);
    }
    let mut composed = Tps::compose_zero_const(&u_norm, &f, n);
    if !a0.is_one() {
        composed = composed.add(&Tps::constant(Expr::ln(a0), n), n);
    }
    Ok(composed)
}

fn tps_sin_cos_zero(u: &[Expr], n: usize) -> (Tps, Tps) {
    let mut sin_f = vec![Expr::zero(); n];
    let mut cos_f = vec![Expr::zero(); n];
    let mut fact = Rat::one();
    for k in 0..n {
        if k > 0 {
            fact = fact * Rat::from_i64(k as i64);
        }
        let inv = fact.recip().unwrap();
        match k % 4 {
            0 => cos_f[k] = Expr::Num(inv),
            1 => sin_f[k] = Expr::Num(inv),
            2 => cos_f[k] = Expr::Num(-inv),
            3 => sin_f[k] = Expr::Num(-inv),
            _ => unreachable!(),
        }
    }
    (
        Tps::compose_zero_const(u, &sin_f, n),
        Tps::compose_zero_const(u, &cos_f, n),
    )
}

fn tps_sin(s: &Tps, n: usize) -> CasResult<Tps> {
    let Some((a0, u)) = s.split_const_and_rem(n) else {
        return Err(CasError::DomainError("Essential singularity in sin series".to_owned()));
    };
    let (su, cu) = tps_sin_cos_zero(&u, n);
    if a0.is_exact_zero() {
        return Ok(su);
    }
    // sin(a0 + u) = sin(a0)*cos(u) + cos(a0)*sin(u)
    let t1 = cu.mul(&Tps::constant(Expr::func(FuncKind::Sin, vec![a0.clone()]), n), n);
    let t2 = su.mul(&Tps::constant(Expr::func(FuncKind::Cos, vec![a0]), n), n);
    Ok(t1.add(&t2, n))
}

fn tps_cos(s: &Tps, n: usize) -> CasResult<Tps> {
    let Some((a0, u)) = s.split_const_and_rem(n) else {
        return Err(CasError::DomainError("Essential singularity in cos series".to_owned()));
    };
    let (su, cu) = tps_sin_cos_zero(&u, n);
    if a0.is_exact_zero() {
        return Ok(cu);
    }
    // cos(a0 + u) = cos(a0)*cos(u) - sin(a0)*sin(u)
    let t1 = cu.mul(&Tps::constant(Expr::func(FuncKind::Cos, vec![a0.clone()]), n), n);
    let t2 = su.mul(
        &Tps::constant(Expr::neg(Expr::func(FuncKind::Sin, vec![a0])), n),
        n,
    );
    Ok(t1.add(&t2, n))
}

fn tps_sinh(s: &Tps, n: usize) -> CasResult<Tps> {
    let ep = tps_exp(s, n)?;
    let neg_s = s.mul(&Tps::constant(Expr::neg_one(), n), n);
    let em = tps_exp(&neg_s, n)?;
    let diff = ep.add(&em.mul(&Tps::constant(Expr::neg_one(), n), n), n);
    Ok(diff.mul(&Tps::constant(Expr::rat(1, 2), n), n))
}

fn tps_cosh(s: &Tps, n: usize) -> CasResult<Tps> {
    let ep = tps_exp(s, n)?;
    let neg_s = s.mul(&Tps::constant(Expr::neg_one(), n), n);
    let em = tps_exp(&neg_s, n)?;
    Ok(ep.add(&em, n).mul(&Tps::constant(Expr::rat(1, 2), n), n))
}

fn tps_atan(s: &Tps, n: usize) -> CasResult<Tps> {
    let Some((a0, u)) = s.split_const_and_rem(n) else {
        return Err(CasError::DomainError("Singularity in atan series".to_owned()));
    };
    if a0.is_exact_zero() {
        let mut f = vec![Expr::zero(); n];
        for (k, slot) in f.iter_mut().enumerate() {
            if k % 2 == 1 {
                let sign = if (k / 2) % 2 == 0 { 1i64 } else { -1i64 };
                *slot = Expr::rat(sign, k as i64);
            }
        }
        return Ok(Tps::compose_zero_const(&u, &f, n));
    }
    Err(CasError::Unsupported("Non-zero center atan falls back to derivative Taylor".to_owned()))
}

fn tps_asin(s: &Tps, n: usize) -> CasResult<Tps> {
    let Some((a0, u)) = s.split_const_and_rem(n) else {
        return Err(CasError::DomainError("Singularity in asin series".to_owned()));
    };
    if a0.is_exact_zero() {
        let mut f = vec![Expr::zero(); n];
        // asin(x) = sum_{m>=0} (2m)! / (4^m * (m!)^2 * (2m+1)) * x^(2m+1)
        let mut c = Rat::one();
        for m in 0..n.div_ceil(2) {
            let deg = 2 * m + 1;
            if deg >= n {
                break;
            }
            if m > 0 {
                let prev = Rat::from_ratio((2 * m - 1) as i64, (2 * m) as i64)?;
                c = c * prev;
            }
            let coeff = &c / &Rat::from_i64(deg as i64);
            f[deg] = Expr::Num(coeff);
        }
        return Ok(Tps::compose_zero_const(&u, &f, n));
    }
    Err(CasError::Unsupported("Non-zero center asin falls back to derivative Taylor".to_owned()))
}

/// Truncated Taylor/Maclaurin series expansion of `expr` around `x0` up to `O((var - x0)^order)` (exclusive).
pub fn series(expr: &Expr, var: &str, x0: &Expr, order: usize) -> CasResult<Expr> {
    let limits = CasLimits::default();
    if order == 0 {
        return Ok(Expr::zero());
    }
    if order > limits.max_series_order {
        return Err(CasError::LimitExceeded(format!(
            "Series order {order} exceeds limit {}",
            limits.max_series_order
        )));
    }
    let dx = if x0.is_exact_zero() {
        Expr::sym(var)
    } else {
        Expr::sub(Expr::sym(var), x0.clone())
    };

    // Fast path: Truncated Power Series algebra O(N^2)
    if let Ok(tps) = eval_tps(expr, var, x0, order) {
        let mut terms = Vec::new();
        for deg in tps.shift..(order as i32) {
            let c = tps.coeff_at(deg);
            if c.is_exact_zero() {
                continue;
            }
            let term = match deg {
                0 => c,
                1 => Expr::mul(c, dx.clone()),
                k => Expr::mul(c, Expr::pow(dx.clone(), Expr::int(k as i64))),
            };
            terms.push(term);
        }
        return Ok(Expr::add_many(terms));
    }

    // Fallback: direct Taylor formula `sum_{k=0..order-1} f^(k)(x0) / k! * (x - x0)^k`
    let mut terms = Vec::new();
    let mut cur_deriv = expr.clone();
    let mut fact = Rat::one();
    for k in 0..order {
        if k > 0 {
            fact = fact * Rat::from_i64(k as i64);
            cur_deriv = simplify(&diff_once(&cur_deriv, var), &Assumptions::new());
        }
        let val_x0 = simplify(&subst_var(&cur_deriv, var, x0.clone()), &Assumptions::new());
        if !val_x0.is_exact_zero() {
            let coeff = Expr::mul(val_x0, Expr::Num(fact.recip()?));
            let term = match k {
                0 => coeff,
                1 => Expr::mul(coeff, dx.clone()),
                m => Expr::mul(coeff, Expr::pow(dx.clone(), Expr::int(m as i64))),
            };
            terms.push(term);
        }
    }
    Ok(Expr::add_many(terms))
}

// =========================================================================
// 4. Symbolic Limits (`limit`)
// =========================================================================

/// Compute symbolic limit `lim_{var -> point} expr` (`dir`: Both, Plus, Minus).
pub fn limit(expr: &Expr, var: &str, point: &Expr, dir: LimitDir) -> CasResult<Expr> {
    limit_rec(expr, var, point, dir, 0)
}

fn limit_rec(expr: &Expr, var: &str, point: &Expr, dir: LimitDir, depth: usize) -> CasResult<Expr> {
    if depth > 8 {
        return Err(CasError::Unsupported("Limit recursion depth exceeded".to_owned()));
    }
    if !expr.contains_var(var) {
        return Ok(expr.clone());
    }

    // 1. Handle infinite points `x -> oo` or `x -> -oo`
    if *point == Expr::inf() || *point == Expr::neg_inf() {
        return limit_at_infinity(expr, var, *point == Expr::neg_inf(), depth);
    }

    // 2. Handle `f(x)^g(x)` indeterminate forms (`1^oo`, `0^0`, `oo^0`) via `exp(lim g*ln(f))`
    if let Expr::Pow(base, exp) = expr
        && exp.contains_var(var)
        && base.contains_var(var)
    {
        let prod = Expr::mul((**exp).clone(), Expr::ln((**base).clone()));
        if let Ok(lim_p) = limit_rec(&prod, var, point, dir, depth + 1) {
            if lim_p == Expr::inf() {
                return Ok(Expr::inf());
            }
            if lim_p == Expr::neg_inf() {
                return Ok(Expr::zero());
            }
            return Ok(simplify(&Expr::exp(lim_p), &Assumptions::new()));
        }
    }

    // 3. Fast Laurent/TPS series expansion around `point` (solves 0/0, sin(x)/x, (1-cos(x))/x^2, (tan(x)-x)/x^3 instantly!)
    if let Ok(mut tps) = eval_tps(expr, var, point, 10) {
        tps.normalize();
        if tps.is_zero() {
            return Ok(Expr::zero());
        }
        if tps.shift > 0 {
            return Ok(Expr::zero());
        }
        if tps.shift == 0 {
            return Ok(simplify(&tps.coeffs[0], &Assumptions::new()));
        }
        // Pole: `c0 / t^k`
        let lead = &tps.coeffs[0];
        if let Some(c) = eval_c64(lead)
            && c.is_real()
            && c.re != 0.0
        {
            let pole_ord = (-tps.shift) as i64;
            let sign_t = match dir {
                LimitDir::Plus => 1.0,
                LimitDir::Minus => if pole_ord % 2 == 0 { 1.0 } else { -1.0 },
                LimitDir::Both => {
                    if pole_ord % 2 == 0 {
                        1.0
                    } else {
                        return Err(CasError::DomainError(
                            "Two-sided limit does not exist at odd-order pole".to_owned(),
                        ));
                    }
                }
            };
            return Ok(if c.re * sign_t > 0.0 {
                Expr::inf()
            } else {
                Expr::neg_inf()
            });
        }
    }

    // 4. Combine fractions & cancel common factors, then try direct substitution
    let comb = cancel(&together(expr));
    if let Some(val) = try_direct_subst(&comb, var, point) {
        return Ok(simplify(&val, &Assumptions::new()));
    }

    // 5. L'Hopital's rule on `num / den` when both evaluate to 0 or both to +-oo
    let (num, den) = comb.split_num_den();
    if den.contains_var(var) {
        let n_val = try_direct_subst(&num, var, point);
        let d_val = try_direct_subst(&den, var, point);
        if n_val.as_ref().is_some_and(Expr::is_exact_zero)
            && d_val.as_ref().is_some_and(Expr::is_exact_zero)
        {
            let dn = simplify(&diff_once(&num, var), &Assumptions::new());
            let dd = simplify(&diff_once(&den, var), &Assumptions::new());
            if !dd.is_exact_zero() {
                return limit_rec(&Expr::div(dn, dd), var, point, dir, depth + 1);
            }
        }
    }

    Err(CasError::Unsupported(format!(
        "Could not determine limit as '{var}' approaches point"
    )))
}

fn limit_at_infinity(expr: &Expr, var: &str, neg_inf: bool, depth: usize) -> CasResult<Expr> {
    if depth > 8 {
        return Err(CasError::Unsupported("Limit at infinity recursion depth exceeded".to_owned()));
    }

    // 1. Handle `(1 + a/x + ...)^(c*x + d)` -> `exp(lim g*ln(f))` (e.g. `(1 + a/x)^x -> exp(a)`)
    if let Expr::Pow(base, exp) = expr
        && exp.contains_var(var)
    {
        if base.contains_var(var) {
            let prod = Expr::mul((**exp).clone(), Expr::ln((**base).clone()));
            let lim_p = limit_at_infinity(&prod, var, neg_inf, depth + 1)?;
            if lim_p == Expr::inf() {
                return Ok(Expr::inf());
            }
            if lim_p == Expr::neg_inf() {
                return Ok(Expr::zero());
            }
            return Ok(simplify(&Expr::exp(lim_p), &Assumptions::new()));
        }
        // `c^g(x)` with constant base `c > 0`
        let lim_e = limit_at_infinity(exp, var, neg_inf, depth + 1)?;
        if lim_e == Expr::neg_inf()
            && let Some(bv) = eval_c64(base)
            && bv.is_real()
            && bv.re > 1.0
        {
            return Ok(Expr::zero());
        }
    }

    // 2. Pure rational function `P(x)/Q(x)`: compare degrees and leading coefficients directly!
    let comb = together(expr);
    let (num, den) = comb.split_num_den();
    if let (Some(pn), Some(pd)) = (ExprPoly::from_expr(&num, var), ExprPoly::from_expr(&den, var)) {
        if pn.is_zero() {
            return Ok(Expr::zero());
        }
        let dn = pn.degree();
        let dd = pd.degree();
        if dn < dd {
            return Ok(Expr::zero());
        }
        if dn == dd {
            return Ok(simplify(
                &cancel(&Expr::div(pn.leading(), pd.leading())),
                &Assumptions::new(),
            ));
        }
        // dn > dd -> +-oo
        let ratio = cancel(&Expr::div(pn.leading(), pd.leading()));
        let diff_deg = dn - dd;
        let sign_x = if neg_inf && diff_deg % 2 == 1 { -1.0 } else { 1.0 };
        if let Some(c) = eval_c64(&ratio)
            && c.is_real()
        {
            return Ok(if c.re * sign_x > 0.0 {
                Expr::inf()
            } else {
                Expr::neg_inf()
            });
        }
        return Ok(Expr::inf());
    }

    // 3. Exponential decay dominance: `P(x) * exp(-a*x)` as `x -> +oo` -> `0` (and `exp(a*x)` as `x -> -oo` -> `0`)
    let facs = expr.mul_factors();
    let mut has_decaying_exp = false;
    let mut all_poly_or_exp = true;
    for f in &facs {
        if let Expr::Func(FuncKind::Exp, args) = f
            && args.len() == 1
            && let Some((a, _)) = args[0].as_linear(var)
            && !a.is_exact_zero()
        {
            let eff = if neg_inf { Expr::neg(a) } else { a };
            if is_definitely_negative_coeff(&eff) {
                has_decaying_exp = true;
            }
        } else if ExprPoly::from_expr(f, var).is_none()
            && !matches!(f, Expr::Func(FuncKind::Sin | FuncKind::Cos, _))
        {
            all_poly_or_exp = false;
        }
    }
    if has_decaying_exp && all_poly_or_exp {
        return Ok(Expr::zero());
    }

    // 4. Substitution `x = +-1/t` as `t -> 0+` (handles `(1 + a/x)^x`, `x*sin(1/x)`, `x*(sqrt(x^2+1)-x)`, etc.!)
    let t_var = "__om_lim_t__";
    let repl = if neg_inf {
        Expr::neg(Expr::div(Expr::one(), Expr::sym(t_var)))
    } else {
        Expr::div(Expr::one(), Expr::sym(t_var))
    };
    let transformed = subst_var(expr, var, repl);
    // Avoid infinite loop if substitution produced an unchanged form
    if let Ok(val) = limit_rec(&transformed, t_var, &Expr::zero(), LimitDir::Plus, depth + 1) {
        return Ok(val);
    }

    // 5. Additivity when each term has finite limit
    if let Expr::Add(terms) = expr {
        let mut acc = Vec::new();
        for t in terms {
            acc.push(limit_at_infinity(t, var, neg_inf, depth + 1)?);
        }
        return Ok(simplify(&Expr::add_many(acc), &Assumptions::new()));
    }

    // 6. Logarithmic decay `ln(x) / x^a -> 0` for `a > 0`
    if let Some(val) = check_ln_over_pow(&num, &den, var, neg_inf) {
        return Ok(val);
    }

    Err(CasError::Unsupported(format!(
        "Could not compute limit as '{var}' -> {}oo",
        if neg_inf { "-" } else { "" }
    )))
}

fn is_definitely_negative_coeff(e: &Expr) -> bool {
    if let Some(c) = eval_c64(e)
        && c.is_real()
        && c.re < 0.0
    {
        return true;
    }
    // Symbolic negative `-a` with simple positive-intended decay param
    matches!(e, Expr::Mul(fs) if matches!(fs.first(), Some(Expr::Num(r)) if r.is_negative()))
}

fn check_ln_over_pow(num: &Expr, den: &Expr, var: &str, neg_inf: bool) -> Option<Expr> {
    if neg_inf {
        return None;
    }
    if matches!(num, Expr::Func(FuncKind::Ln, args) if args.len() == 1 && args[0] == Expr::sym(var)) {
        if *den == Expr::sym(var) {
            return Some(Expr::zero());
        }
        if let Expr::Pow(b, e) = den
            && **b == Expr::sym(var)
            && let Some(c) = eval_c64(e)
            && c.is_real()
            && c.re > 0.0
        {
            return Some(Expr::zero());
        }
    }
    None
}

fn try_direct_subst(expr: &Expr, var: &str, point: &Expr) -> Option<Expr> {
    // Check that no denominator vanishes at `point`
    if has_vanishing_denom(expr, var, point) {
        return None;
    }
    let val = subst_var(expr, var, point.clone());
    // Reject unevaluated ln(0)
    if has_bad_log(&val) {
        return None;
    }
    Some(val)
}

fn has_vanishing_denom(expr: &Expr, var: &str, point: &Expr) -> bool {
    match expr {
        Expr::Pow(b, e) => {
            if let Expr::Num(r) = e.as_ref()
                && r.is_negative()
            {
                let bv = simplify(&subst_var(b, var, point.clone()), &Assumptions::new());
                if bv.is_exact_zero() {
                    return true;
                }
            }
            has_vanishing_denom(b, var, point) || has_vanishing_denom(e, var, point)
        }
        Expr::Add(v) | Expr::Mul(v) => v.iter().any(|it| has_vanishing_denom(it, var, point)),
        Expr::Func(_, args) => args.iter().any(|a| has_vanishing_denom(a, var, point)),
        _ => false,
    }
}

fn has_bad_log(expr: &Expr) -> bool {
    match expr {
        Expr::Func(FuncKind::Ln, args) if args.len() == 1 => {
            args[0].is_exact_zero()
                || matches!(&args[0], Expr::Const(ConstKind::Inf | ConstKind::NegInf))
        }
        Expr::Add(v) | Expr::Mul(v) => v.iter().any(has_bad_log),
        Expr::Pow(a, b) => has_bad_log(a) || has_bad_log(b),
        Expr::Func(_, args) => args.iter().any(has_bad_log),
        _ => false,
    }
}
