use crate::calculus::diff;
use crate::error::{CasError, CasResult};
use crate::expr::{Assumptions, ConstKind, Expr, FuncKind};
use crate::matrix::simplify_pm_sqrt;
use crate::poly::{ExprPoly, cancel, parfrac, together};
use crate::simplify::{eval_c64, expand, simplify, subst_var};

// =========================================================================
// 1. Unilateral Laplace Transform `L{f(t)}(s)` & Inverse `L^-1{F(s)}(t)`
// =========================================================================

/// Compute the unilateral symbolic Laplace transform `L{expr(t)}(s) = int_0^oo expr(t) exp(-s*t) dt`.
pub fn laplace(expr: &Expr, t: &str, s: &str) -> CasResult<Expr> {
    if let Expr::Matrix(rows) = expr {
        let mut out = Vec::with_capacity(rows.len());
        for r in rows {
            let mut nr = Vec::with_capacity(r.len());
            for el in r {
                nr.push(laplace(el, t, s)?);
            }
            out.push(nr);
        }
        return Ok(Expr::Matrix(out));
    }
    let expanded = expand(expr);
    let mut parts = Vec::new();
    for term in expanded.add_terms() {
        parts.push(laplace_term(&term, t, s)?);
    }
    let raw = Expr::add_many(parts);
    Ok(simplify(&raw, &Assumptions::new()))
}

fn laplace_term(term: &Expr, t: &str, s: &str) -> CasResult<Expr> {
    let s_sym = Expr::sym(s);
    let (coeff, dep) = term.split_independent(t);
    if dep.is_one() {
        return Ok(Expr::div(coeff, s_sym));
    }

    // Check DiracDelta(a*t + b)
    if let Some((delta_arg, rest)) = extract_single_func(&dep, &FuncKind::DiracDelta)
        && let Some((a, b)) = delta_arg.as_linear(t)
        && !a.is_exact_zero()
    {
        let t0 = simplify(&cancel(&Expr::div(Expr::neg(b), a.clone())), &Assumptions::new());
        let val_at_t0 = subst_var(&rest, t, t0.clone());
        let shift_exp = if t0.is_exact_zero() {
            Expr::one()
        } else {
            Expr::exp(Expr::neg(Expr::mul(t0, s_sym)))
        };
        return Ok(Expr::div(
            Expr::mul_many(vec![coeff, val_at_t0, shift_exp]),
            Expr::abs(a),
        ));
    }

    // Check Heaviside(t - a): `f(t) * Heaviside(t - a) -> exp(-a*s) * L{f(u + a)}(s)`
    if let Some((h_arg, rest)) = extract_single_func(&dep, &FuncKind::Heaviside)
        && let Some((a_c, b_c)) = h_arg.as_linear(t)
        && a_c.is_one()
    {
        let delay = simplify(&Expr::neg(b_c), &Assumptions::new());
        if delay.is_exact_zero() {
            // Heaviside(t) == 1 on [0, oo)
            return laplace_term(&Expr::mul(coeff, rest), t, s);
        }
        // Shift: replace `t -> t + delay` in `rest`
        let shifted = expand(&subst_var(&rest, t, Expr::add(Expr::sym(t), delay.clone())));
        let lt_shifted = laplace(&shifted, t, s)?;
        return Ok(Expr::mul_many(vec![
            coeff,
            Expr::exp(Expr::neg(Expr::mul(delay, s_sym))),
            lt_shifted,
        ]));
    }

    // Factor `dep` into `t^n * exp(a*t + b) * trig_or_hyp(w*t + phi)`
    let mut t_pow: u32 = 0;
    let mut exp_rate = Expr::zero();
    let mut exp_const = Expr::one();
    let mut osc_factors: Vec<(FuncKind, Expr, Expr)> = Vec::new();
    let mut leftover = Vec::new();

    for f in dep.mul_factors() {
        if f == Expr::sym(t) {
            t_pow += 1;
        } else if let Expr::Pow(b, e) = &f
            && **b == Expr::sym(t)
            && let Some(k) = e.as_i64()
            && (1..=16).contains(&k)
        {
            t_pow += k as u32;
        } else if let Expr::Func(FuncKind::Exp, args) = &f
            && args.len() == 1
            && let Some((a, b)) = args[0].as_linear(t)
        {
            exp_rate = Expr::add(exp_rate, a);
            if !b.is_exact_zero() {
                exp_const = Expr::mul(exp_const, Expr::exp(b));
            }
        } else if let Expr::Func(
            k @ (FuncKind::Sin | FuncKind::Cos | FuncKind::Sinh | FuncKind::Cosh),
            args,
        ) = &f
            && args.len() == 1
            && let Some((w, phi)) = args[0].as_linear(t)
            && !w.is_exact_zero()
        {
            osc_factors.push((k.clone(), w, phi));
        } else if let Expr::Pow(b, e) = &f
            && e.as_i64() == Some(2)
            && let Expr::Func(k @ (FuncKind::Sin | FuncKind::Cos), args) = b.as_ref()
            && args.len() == 1
            && let Some((w, _phi)) = args[0].as_linear(t)
            && !w.is_exact_zero()
        {
            // Expand sin^2(u) = (1 - cos(2u))/2, cos^2(u) = (1 + cos(2u))/2 and recurse!
            let two_u = Expr::mul(Expr::int(2), args[0].clone());
            let cos_2u = Expr::func(FuncKind::Cos, vec![two_u]);
            let half = Expr::rat(1, 2);
            let repl = if *k == FuncKind::Sin {
                Expr::mul(half, Expr::sub(Expr::one(), cos_2u))
            } else {
                Expr::mul(half, Expr::add(Expr::one(), cos_2u))
            };
            let rest_term = crate::simplify::replace_subexpr(term, &f, &repl);
            return laplace(&rest_term, t, s);
        } else {
            leftover.push(f);
        }
    }

    // If product of 2 trig functions, apply product-to-sum and recurse
    if leftover.is_empty() && osc_factors.len() == 2 {
        let (k1, w1, p1) = &osc_factors[0];
        let (k2, w2, p2) = &osc_factors[1];
        if matches!(k1, FuncKind::Sin | FuncKind::Cos) && matches!(k2, FuncKind::Sin | FuncKind::Cos) {
            let u = Expr::add(Expr::mul(w1.clone(), Expr::sym(t)), p1.clone());
            let v = Expr::add(Expr::mul(w2.clone(), Expr::sym(t)), p2.clone());
            let rewritten = match (k1, k2) {
                (FuncKind::Sin, FuncKind::Cos) => Expr::div(
                    Expr::add(
                        Expr::func(FuncKind::Sin, vec![Expr::add(u.clone(), v.clone())]),
                        Expr::func(FuncKind::Sin, vec![Expr::sub(u, v)]),
                    ),
                    Expr::int(2),
                ),
                (FuncKind::Cos, FuncKind::Sin) => Expr::div(
                    Expr::add(
                        Expr::func(FuncKind::Sin, vec![Expr::add(u.clone(), v.clone())]),
                        Expr::func(FuncKind::Sin, vec![Expr::sub(v, u)]),
                    ),
                    Expr::int(2),
                ),
                (FuncKind::Cos, FuncKind::Cos) => Expr::div(
                    Expr::add(
                        Expr::func(FuncKind::Cos, vec![Expr::sub(u.clone(), v.clone())]),
                        Expr::func(FuncKind::Cos, vec![Expr::add(u, v)]),
                    ),
                    Expr::int(2),
                ),
                (FuncKind::Sin, FuncKind::Sin) => Expr::div(
                    Expr::sub(
                        Expr::func(FuncKind::Cos, vec![Expr::sub(u.clone(), v.clone())]),
                        Expr::func(FuncKind::Cos, vec![Expr::add(u, v)]),
                    ),
                    Expr::int(2),
                ),
                _ => unreachable!(),
            };
            let rest_fac = Expr::mul_many(vec![
                coeff,
                exp_const,
                Expr::pow(Expr::sym(t), Expr::int(t_pow as i64)),
                Expr::exp(Expr::mul(exp_rate, Expr::sym(t))),
                rewritten,
            ]);
            return laplace(&rest_fac, t, s);
        }
    }

    if !leftover.is_empty() || osc_factors.len() > 1 {
        return Err(CasError::Unsupported(format!(
            "Unsupported term in Laplace transform w.r.t. '{t}'"
        )));
    }

    // Frequency shift theorem: `L{exp(a*t) * g(t)}(s) = G(s - a)`
    let s_shifted = simplify(&Expr::sub(s_sym, exp_rate), &Assumptions::new());

    let mut base_lt = if osc_factors.is_empty() {
        // L{t^n * exp(a*t)} = n! / (s - a)^(n + 1)
        let fact = Expr::func(FuncKind::Factorial, vec![Expr::int(t_pow as i64)]);
        return Ok(Expr::mul_many(vec![
            coeff,
            exp_const,
            Expr::div(fact, Expr::pow(s_shifted, Expr::int((t_pow + 1) as i64))),
        ]));
    } else {
        let (kind, w, phi) = osc_factors.remove(0);
        let s2 = Expr::pow(s_shifted.clone(), Expr::int(2));
        let w2 = Expr::pow(w.clone(), Expr::int(2));
        match kind {
            FuncKind::Sin => {
                let den = Expr::add(s2, w2);
                if phi.is_exact_zero() {
                    Expr::div(w, den)
                } else {
                    // sin(w*t + phi) = sin(w*t)*cos(phi) + cos(w*t)*sin(phi)
                    let num = Expr::add(
                        Expr::mul(w, Expr::func(FuncKind::Cos, vec![phi.clone()])),
                        Expr::mul(s_shifted, Expr::func(FuncKind::Sin, vec![phi])),
                    );
                    Expr::div(num, den)
                }
            }
            FuncKind::Cos => {
                let den = Expr::add(s2, w2);
                if phi.is_exact_zero() {
                    Expr::div(s_shifted, den)
                } else {
                    let num = Expr::sub(
                        Expr::mul(s_shifted, Expr::func(FuncKind::Cos, vec![phi.clone()])),
                        Expr::mul(w, Expr::func(FuncKind::Sin, vec![phi])),
                    );
                    Expr::div(num, den)
                }
            }
            FuncKind::Sinh => {
                let den = Expr::sub(s2, w2);
                if phi.is_exact_zero() {
                    Expr::div(w, den)
                } else {
                    let num = Expr::add(
                        Expr::mul(w, Expr::func(FuncKind::Cosh, vec![phi.clone()])),
                        Expr::mul(s_shifted, Expr::func(FuncKind::Sinh, vec![phi])),
                    );
                    Expr::div(num, den)
                }
            }
            FuncKind::Cosh => {
                let den = Expr::sub(s2, w2);
                if phi.is_exact_zero() {
                    Expr::div(s_shifted, den)
                } else {
                    let num = Expr::add(
                        Expr::mul(s_shifted, Expr::func(FuncKind::Cosh, vec![phi.clone()])),
                        Expr::mul(w, Expr::func(FuncKind::Sinh, vec![phi])),
                    );
                    Expr::div(num, den)
                }
            }
            _ => unreachable!(),
        }
    };

    // Frequency differentiation theorem: `L{t^n * g(t)} = (-1)^n * d^n/ds^n G(s)`
    if t_pow > 0 {
        let deriv = diff(&base_lt, s, t_pow)?;
        base_lt = if t_pow % 2 == 1 {
            Expr::neg(deriv)
        } else {
            deriv
        };
    }

    Ok(Expr::mul_many(vec![coeff, exp_const, base_lt]))
}

/// Compute the inverse unilateral Laplace transform `L^-1{expr(s)}(t)` for `t >= 0`
/// using partial fraction decomposition over simple, repeated, and complex-conjugate poles.
pub fn invlaplace(expr: &Expr, s: &str, t: &str) -> CasResult<Expr> {
    if let Expr::Matrix(rows) = expr {
        let mut out = Vec::with_capacity(rows.len());
        for r in rows {
            let mut nr = Vec::with_capacity(r.len());
            for el in r {
                nr.push(invlaplace(el, s, t)?);
            }
            out.push(nr);
        }
        return Ok(Expr::Matrix(out));
    }

    let mut parts = Vec::new();
    for term in expr.add_terms() {
        parts.push(invlaplace_term(&term, s, t)?);
    }
    Ok(simplify(&Expr::add_many(parts), &Assumptions::new()))
}

fn invlaplace_term(term: &Expr, s: &str, t: &str) -> CasResult<Expr> {
    let t_sym = Expr::sym(t);
    if !term.contains_var(s) {
        return Ok(Expr::mul(
            term.clone(),
            Expr::func(FuncKind::DiracDelta, vec![t_sym]),
        ));
    }

    // Check delay exponential `exp(-a*s) * G(s) -> g(t - a) * Heaviside(t - a)`
    if let Some((exp_arg, rest)) = extract_single_func(term, &FuncKind::Exp)
        && let Some((a_c, b_c)) = exp_arg.as_linear(s)
        && !a_c.is_exact_zero()
    {
        let delay = simplify(&Expr::neg(a_c), &Assumptions::new());
        let scale = Expr::exp(b_c);
        if rest.is_one() {
            return Ok(Expr::mul(
                scale,
                Expr::func(FuncKind::DiracDelta, vec![Expr::sub(t_sym, delay)]),
            ));
        }
        let g_t = invlaplace_rational(&rest, s, t)?;
        let shifted_t = Expr::sub(t_sym, delay);
        let g_shifted = subst_var(&g_t, t, shifted_t.clone());
        return Ok(Expr::mul_many(vec![
            scale,
            g_shifted,
            Expr::func(FuncKind::Heaviside, vec![shifted_t]),
        ]));
    }

    invlaplace_rational(term, s, t)
}

fn invlaplace_rational(expr: &Expr, s: &str, t: &str) -> CasResult<Expr> {
    let pf = parfrac(expr, s)?;
    let mut parts = Vec::new();
    for piece in pf.add_terms() {
        parts.push(invlaplace_pf_piece(&piece, s, t)?);
    }
    Ok(Expr::add_many(parts))
}

fn invlaplace_pf_piece(piece: &Expr, s: &str, t: &str) -> CasResult<Expr> {
    let t_sym = Expr::sym(t);
    if !piece.contains_var(s) {
        return Ok(Expr::mul(
            piece.clone(),
            Expr::func(FuncKind::DiracDelta, vec![t_sym]),
        ));
    }

    let (num, den) = piece.split_num_den();
    let (den_indep, den_dep) = den.split_independent(s);
    let scale_inv = Expr::div(Expr::one(), den_indep);

    let (base, mult) = match &den_dep {
        Expr::Pow(b, e) if e.as_i64().is_some_and(|k| k >= 1) => ((**b).clone(), e.as_i64().unwrap() as u32),
        other => (other.clone(), 1u32),
    };

    // 1. Linear pole: `C / (a*s + b)^m` -> `(C / a^m) * t^(m-1)/(m-1)! * exp(-(b/a)*t)`
    if let Some((a, b)) = base.as_linear(s)
        && !a.is_exact_zero()
        && !num.contains_var(s)
    {
        let pole = simplify(&cancel(&Expr::div(Expr::neg(b), a.clone())), &Assumptions::new());
        let fact = Expr::func(FuncKind::Factorial, vec![Expr::int((mult - 1) as i64)]);
        let t_factor = if mult == 1 {
            Expr::one()
        } else {
            Expr::div(Expr::pow(t_sym.clone(), Expr::int((mult - 1) as i64)), fact)
        };
        let exp_factor = if pole.is_exact_zero() {
            Expr::one()
        } else {
            Expr::exp(Expr::mul(pole, t_sym))
        };
        let a_pow = Expr::pow(a, Expr::int(mult as i64));
        return Ok(Expr::mul_many(vec![
            scale_inv,
            Expr::div(num, a_pow),
            t_factor,
            exp_factor,
        ]));
    }

    // 2. Quadratic pole: `(A*s + B) / (c2*s^2 + c1*s + c0)` (and `mult == 2`)
    if let Some((c2, c1, c0)) = base.as_quadratic(s)
        && !c2.is_exact_zero()
        && let Some((a_num, b_num)) = num.as_linear(s)
    {
        // Complete square: c2 * ((s + alpha)^2 + omega^2)
        // alpha = c1 / (2*c2), omega_sq = c0/c2 - alpha^2
        let alpha = simplify(&cancel(&Expr::div(c1, Expr::mul(Expr::int(2), c2.clone()))), &Assumptions::new());
        let omega_sq = simplify(
            &cancel(&Expr::sub(
                Expr::div(c0, c2.clone()),
                Expr::pow(alpha.clone(), Expr::int(2)),
            )),
            &Assumptions::new(),
        );
        // Rewrite A*s + B = A*(s + alpha) + (B - A*alpha)
        let k_cos = simplify(&cancel(&Expr::div(a_num.clone(), c2.clone())), &Assumptions::new());
        let k_sin_raw = simplify(
            &cancel(&Expr::div(
                Expr::sub(b_num, Expr::mul(a_num, alpha.clone())),
                c2.clone(),
            )),
            &Assumptions::new(),
        );

        let damp = if alpha.is_exact_zero() {
            Expr::one()
        } else {
            Expr::exp(Expr::neg(Expr::mul(alpha, t_sym.clone())))
        };

        if mult == 1 {
            if omega_sq.is_exact_zero() {
                // Double real root (s + alpha)^2
                return Ok(Expr::mul_many(vec![
                    scale_inv,
                    damp,
                    Expr::add(k_cos, Expr::mul(k_sin_raw, t_sym)),
                ]));
            }
            // Check if omega_sq is explicitly negative (real hyperbolic poles `s^2 - a^2`)
            if is_explicitly_negative(&omega_sq) {
                let beta = simplify_pm_sqrt(&Expr::neg(omega_sq));
                let wt = Expr::mul(beta.clone(), t_sym);
                let term_c = Expr::mul(k_cos, Expr::func(FuncKind::Cosh, vec![wt.clone()]));
                let term_s = Expr::mul(
                    cancel(&Expr::div(k_sin_raw, beta)),
                    Expr::func(FuncKind::Sinh, vec![wt]),
                );
                return Ok(Expr::mul_many(vec![scale_inv, damp, Expr::add(term_c, term_s)]));
            }
            // Oscillatory complex-conjugate poles (e.g., `s^2 + w^2`, `(s + a)^2 + w^2`, `s^2 + 2*s + 5`)
            let omega = simplify_pm_sqrt(&omega_sq);
            let wt = Expr::mul(omega.clone(), t_sym);
            let term_c = Expr::mul(k_cos, Expr::func(FuncKind::Cos, vec![wt.clone()]));
            let term_s = Expr::mul(
                cancel(&Expr::div(k_sin_raw, omega)),
                Expr::func(FuncKind::Sin, vec![wt]),
            );
            return Ok(Expr::mul_many(vec![scale_inv, damp, Expr::add(term_c, term_s)]));
        }

        // Resonant repeated complex-conjugate pole `((s + alpha)^2 + omega^2)^2`
        if mult == 2 && !omega_sq.is_exact_zero() && !is_explicitly_negative(&omega_sq) {
            let omega = simplify_pm_sqrt(&omega_sq);
            let wt = Expr::mul(omega.clone(), t_sym.clone());
            // L^-1{ (s+a)/((s+a)^2+w^2)^2 } = (t / (2*w)) * exp(-a*t) * sin(w*t)
            // L^-1{ 1/((s+a)^2+w^2)^2 } = (1 / (2*w^3)) * exp(-a*t) * (sin(w*t) - w*t*cos(w*t))
            let c2_extra = Expr::div(Expr::one(), c2);
            let p1 = Expr::mul_many(vec![
                k_cos,
                c2_extra.clone(),
                Expr::div(t_sym.clone(), Expr::mul(Expr::int(2), omega.clone())),
                Expr::func(FuncKind::Sin, vec![wt.clone()]),
            ]);
            let p2 = Expr::mul_many(vec![
                k_sin_raw,
                c2_extra,
                Expr::div(
                    Expr::sub(
                        Expr::func(FuncKind::Sin, vec![wt.clone()]),
                        Expr::mul(wt.clone(), Expr::func(FuncKind::Cos, vec![wt])),
                    ),
                    Expr::mul(Expr::int(2), Expr::pow(omega, Expr::int(3))),
                ),
            ]);
            return Ok(Expr::mul_many(vec![scale_inv, damp, Expr::add(p1, p2)]));
        }
    }

    Err(CasError::Unsupported(format!(
        "Unsupported partial fraction term in inverse Laplace transform w.r.t. '{s}'"
    )))
}

// =========================================================================
// 2. Angular-Frequency Fourier Transform & Inverse
//    F(w) = int_{-oo}^{oo} f(t) exp(-i*w*t) dt
//    f(t) = 1/(2*pi) int_{-oo}^{oo} F(w) exp(i*w*t) dw
// =========================================================================

pub fn fourier(expr: &Expr, t: &str, w: &str) -> CasResult<Expr> {
    if let Expr::Matrix(rows) = expr {
        let mut out = Vec::with_capacity(rows.len());
        for r in rows {
            let mut nr = Vec::with_capacity(r.len());
            for el in r {
                nr.push(fourier(el, t, w)?);
            }
            out.push(nr);
        }
        return Ok(Expr::Matrix(out));
    }

    // Check exponential divergence on purely numeric functions before decomposing (P1-09 invariant!)
    check_fourier_divergence(expr, t)?;

    let expanded = expand(expr);
    let mut parts = Vec::new();
    for term in expanded.add_terms() {
        parts.push(fourier_term(&term, t, w)?);
    }
    Ok(simplify(&Expr::add_many(parts), &Assumptions::new()))
}

fn check_fourier_divergence(expr: &Expr, t: &str) -> CasResult<()> {
    if expr.has_func(&FuncKind::DiracDelta) || expr.has_func(&FuncKind::Heaviside) {
        return Ok(());
    }
    let syms = expr.free_symbols();
    if syms.len() == 1 && syms.contains(t) {
        for sign_t in [1.0f64, -1.0f64] {
            let e10 = subst_var(expr, t, Expr::Float(format!("{}", sign_t * 10.0)));
            let e60 = subst_var(expr, t, Expr::Float(format!("{}", sign_t * 60.0)));
            if let Some(c10) = eval_c64(&e10) {
                let v10 = c10.norm();
                let grows = match eval_c64(&e60) {
                    Some(c60) => {
                        let v60 = c60.norm();
                        !v60.is_finite() || v60 > 1e12 * v10.max(1.0)
                    }
                    None => true,
                };
                if v10.is_finite() && grows {
                    return Err(CasError::Divergent(
                        "Fourier transform integral diverges (exponential growth at infinity)"
                            .to_owned(),
                    ));
                }
            }
        }
    }
    Ok(())
}

fn fourier_term(term: &Expr, t: &str, w: &str) -> CasResult<Expr> {
    let w_sym = Expr::sym(w);
    let (coeff, dep) = term.split_independent(t);

    // 1. Constant: `1 -> 2*pi*DiracDelta(w)`
    if dep.is_one() {
        return Ok(Expr::mul_many(vec![
            coeff,
            Expr::int(2),
            Expr::pi(),
            Expr::func(FuncKind::DiracDelta, vec![w_sym]),
        ]));
    }

    // 2. DiracDelta(a*t + b) -> exp(-I*w*t0) / |a|
    if let Expr::Func(FuncKind::DiracDelta, args) = &dep
        && args.len() == 1
        && let Some((a, b)) = args[0].as_linear(t)
        && !a.is_exact_zero()
    {
        let t0 = simplify(&cancel(&Expr::div(Expr::neg(b), a.clone())), &Assumptions::new());
        let phase = if t0.is_exact_zero() {
            Expr::one()
        } else {
            Expr::exp(Expr::neg(Expr::mul_many(vec![Expr::i_unit(), w_sym, t0])))
        };
        return Ok(Expr::div(Expr::mul(coeff, phase), Expr::abs(a)));
    }

    // 3. Causal `g(t) * Heaviside(t) -> L{g(t)}(I*w)` and anti-causal `exp(a*t)*Heaviside(-t) -> 1/(a - I*w)`
    if let Some((h_arg, rest)) = extract_single_func(&dep, &FuncKind::Heaviside)
        && let Some((a_c, b_c)) = h_arg.as_linear(t)
    {
        if a_c.is_one() && b_c.is_exact_zero() {
            let tmp_s = "__om_ft_s__";
            let lt = laplace(&rest, t, tmp_s)?;
            let sub = subst_var(&lt, tmp_s, Expr::mul(Expr::i_unit(), w_sym));
            return Ok(Expr::mul(coeff, sub));
        }
        if a_c.is_neg_one() && b_c.is_exact_zero() {
            // int_{-oo}^0 g(t) exp(-i*w*t) dt = int_0^oo g(-u) exp(i*w*u) du = L{g(-u)}(-i*w)
            let reflected = subst_var(&rest, t, Expr::neg(Expr::sym(t)));
            let tmp_s = "__om_ft_s__";
            let lt = laplace(&reflected, t, tmp_s)?;
            let sub = subst_var(&lt, tmp_s, Expr::neg(Expr::mul(Expr::i_unit(), w_sym)));
            return Ok(Expr::mul(coeff, sub));
        }
    }

    // 4. Modulation `exp(I*w0*t) * g(t) -> G(w - w0)`
    if let Expr::Mul(_) = &dep
        && let Some((exp_arg, rest)) = extract_single_func(&dep, &FuncKind::Exp)
        && !rest.is_one()
        && let Some((a_c, b_c)) = exp_arg.as_linear(t)
        && let Some(w0) = extract_imag_factor(&a_c)
    {
        let g_ft = fourier_term(&rest, t, w)?;
        let shifted = subst_var(&g_ft, w, Expr::sub(w_sym, w0));
        return Ok(Expr::mul_many(vec![coeff, Expr::exp(b_c), shifted]));
    }

    // 5. Pure exponentials: Gaussian `exp(-a*t^2 + b*t + c)`, `exp(-a*Abs(t - t0))`, `exp(I*w0*t)`
    if let Expr::Func(FuncKind::Exp, args) = &dep
        && args.len() == 1
    {
        let arg = &args[0];

        // 5a. Linear argument: only purely imaginary `I*w0*t` converges (as DiracDelta)! Real nonzero growth diverges!
        if let Some((a1, a0)) = arg.as_linear(t)
            && !a1.is_exact_zero()
        {
            if let Some(w0) = extract_imag_factor(&a1) {
                return Ok(Expr::mul_many(vec![
                    coeff,
                    Expr::exp(a0),
                    Expr::int(2),
                    Expr::pi(),
                    Expr::func(FuncKind::DiracDelta, vec![Expr::sub(w_sym, w0)]),
                ]));
            }
            if is_nonzero_real_expr(&a1) {
                return Err(CasError::Divergent(
                    "Fourier transform of non-decaying real exponential diverges".to_owned(),
                ));
            }
        }

        // 5b. Gaussian `exp(-a*t^2 + b*t + c)` -> exp(c) * sqrt(pi/a) * exp((b - I*w)^2 / (4*a))
        if let Some((c2, c1, c0)) = arg.as_quadratic(t)
            && !c2.is_exact_zero()
        {
            let alpha = simplify(&Expr::neg(c2), &Assumptions::new());
            if is_explicitly_nonpositive(&alpha) {
                return Err(CasError::Divergent(
                    "Fourier transform of growing Gaussian exp(+a*t^2) diverges".to_owned(),
                ));
            }
            let num_exp = Expr::pow(
                Expr::sub(c1, Expr::mul(Expr::i_unit(), w_sym)),
                Expr::int(2),
            );
            return Ok(Expr::mul_many(vec![
                coeff,
                Expr::exp(c0),
                Expr::sqrt(Expr::div(Expr::pi(), alpha.clone())),
                Expr::exp(Expr::div(num_exp, Expr::mul(Expr::int(4), alpha))),
            ]));
        }

        // 5c. Double-sided decaying exponential `exp(-a * Abs(t - t0))` -> exp(-I*w*t0) * 2*a / (a^2 + w^2)
        if let Some((abs_arg, alpha)) = extract_neg_abs_rate(arg, t) {
            if is_explicitly_nonpositive(&alpha) {
                return Err(CasError::Divergent(
                    "Fourier transform of exp(+a*Abs(t)) diverges at infinity".to_owned(),
                ));
            }
            if let Some((k, b)) = abs_arg.as_linear(t)
                && !k.is_exact_zero()
            {
                let t0 = simplify(&cancel(&Expr::div(Expr::neg(b), k.clone())), &Assumptions::new());
                let eff_alpha = simplify(&Expr::mul(alpha, Expr::abs(k)), &Assumptions::new());
                let phase = if t0.is_exact_zero() {
                    Expr::one()
                } else {
                    Expr::exp(Expr::neg(Expr::mul_many(vec![Expr::i_unit(), w_sym.clone(), t0])))
                };
                let lorentz = Expr::div(
                    Expr::mul(Expr::int(2), eff_alpha.clone()),
                    Expr::add(Expr::pow(eff_alpha, Expr::int(2)), Expr::pow(w_sym, Expr::int(2))),
                );
                return Ok(Expr::mul_many(vec![coeff, phase, lorentz]));
            }
        }
    }

    // 6. Pure sinusoids: `cos(w0*t)`, `sin(w0*t)` -> DiracDelta pairs
    if let Expr::Func(FuncKind::Cos, args) = &dep
        && args.len() == 1
        && let Some((w0, phi)) = args[0].as_linear(t)
        && !w0.is_exact_zero()
        && phi.is_exact_zero()
    {
        return Ok(Expr::mul_many(vec![
            coeff,
            Expr::pi(),
            Expr::add(
                Expr::func(FuncKind::DiracDelta, vec![Expr::sub(w_sym.clone(), w0.clone())]),
                Expr::func(FuncKind::DiracDelta, vec![Expr::add(w_sym, w0)]),
            ),
        ]));
    }
    if let Expr::Func(FuncKind::Sin, args) = &dep
        && args.len() == 1
        && let Some((w0, phi)) = args[0].as_linear(t)
        && !w0.is_exact_zero()
        && phi.is_exact_zero()
    {
        return Ok(Expr::mul_many(vec![
            coeff,
            Expr::neg(Expr::i_unit()),
            Expr::pi(),
            Expr::sub(
                Expr::func(FuncKind::DiracDelta, vec![Expr::sub(w_sym.clone(), w0.clone())]),
                Expr::func(FuncKind::DiracDelta, vec![Expr::add(w_sym, w0)]),
            ),
        ]));
    }

    // 7. Lorentzian & shifted quadratic rational: `(p1*t + p0) / (c2*t^2 + c1*t + c0)` (P1-09 even/odd/shifted!)
    let comb = together(&dep);
    let (num, den) = comb.split_num_den();
    if let (Some(pn), Some(pd)) = (ExprPoly::from_expr(&num, t), ExprPoly::from_expr(&den, t))
        && pd.degree() == 2
        && pn.degree() <= 1
    {
        let c2 = pd.coeffs[2].clone();
        let c1 = pd.coeffs[1].clone();
        let c0 = pd.coeffs[0].clone();
        let t0_shift = simplify(&cancel(&Expr::div(Expr::neg(c1.clone()), Expr::mul(Expr::int(2), c2.clone()))), &Assumptions::new());
        let a_sq = simplify(
            &cancel(&Expr::sub(
                Expr::div(c0, c2.clone()),
                Expr::div(Expr::pow(c1, Expr::int(2)), Expr::mul(Expr::int(4), Expr::pow(c2.clone(), Expr::int(2)))),
            )),
            &Assumptions::new(),
        );
        if !a_sq.is_exact_zero() && !is_explicitly_negative(&a_sq) {
            let a_root = simplify_pm_sqrt(&a_sq);
            let p1 = if pn.degree() == 1 { pn.coeffs[1].clone() } else { Expr::zero() };
            let p0 = if !pn.coeffs.is_empty() { pn.coeffs[0].clone() } else { Expr::zero() };
            let const_part = simplify(&Expr::add(Expr::mul(p1.clone(), t0_shift.clone()), p0), &Assumptions::new());
            let bracket = Expr::sub(
                Expr::mul(const_part, Expr::div(Expr::pi(), a_root.clone())),
                Expr::mul_many(vec![
                    Expr::i_unit(),
                    Expr::pi(),
                    p1,
                    Expr::func(FuncKind::Sign, vec![w_sym.clone()]),
                ]),
            );
            let phase = if t0_shift.is_exact_zero() {
                Expr::one()
            } else {
                Expr::exp(Expr::neg(Expr::mul_many(vec![Expr::i_unit(), w_sym.clone(), t0_shift])))
            };
            let decay = Expr::exp(Expr::neg(Expr::mul(a_root, Expr::abs(w_sym))));
            return Ok(Expr::mul_many(vec![
                coeff,
                Expr::div(phase, c2),
                decay,
                bracket,
            ]));
        }
    }

    // 8. Frequency differentiation property: `t^n * g(t) -> (I * d/dw)^n F{g}(w)`
    if let Expr::Mul(facs) = &dep {
        let mut t_pow: u32 = 0;
        let mut rest_facs = Vec::new();
        for f in facs {
            if *f == Expr::sym(t) {
                t_pow += 1;
            } else if let Expr::Pow(b, e) = f
                && **b == Expr::sym(t)
                && let Some(k) = e.as_i64()
                && (1..=6).contains(&k)
            {
                t_pow += k as u32;
            } else {
                rest_facs.push(f.clone());
            }
        }
        if t_pow > 0 && !rest_facs.is_empty() {
            let base_ft = fourier_term(&Expr::mul_many(rest_facs), t, w)?;
            let deriv = diff(&base_ft, w, t_pow)?;
            let i_pow = Expr::pow(Expr::i_unit(), Expr::int(t_pow as i64));
            return Ok(Expr::mul_many(vec![coeff, i_pow, deriv]));
        }
    }

    Err(CasError::Unsupported(format!(
        "Unsupported expression in Fourier transform w.r.t. '{t}'"
    )))
}

/// Compute the inverse angular-frequency Fourier transform `1/(2*pi) int F(w) exp(i*w*t) dw`.
pub fn invfourier(expr: &Expr, w: &str, t: &str) -> CasResult<Expr> {
    if let Expr::Matrix(rows) = expr {
        let mut out = Vec::with_capacity(rows.len());
        for r in rows {
            let mut nr = Vec::with_capacity(r.len());
            for el in r {
                nr.push(invfourier(el, w, t)?);
            }
            out.push(nr);
        }
        return Ok(Expr::Matrix(out));
    }
    let mut parts = Vec::new();
    for term in expr.add_terms() {
        parts.push(invfourier_term(&term, w, t)?);
    }
    Ok(simplify(&Expr::add_many(parts), &Assumptions::new()))
}

fn invfourier_term(term: &Expr, w: &str, t: &str) -> CasResult<Expr> {
    let t_sym = Expr::sym(t);
    let (coeff, dep) = term.split_independent(w);

    // 1. Constant: `1 -> DiracDelta(t)`
    if dep.is_one() {
        return Ok(Expr::mul(coeff, Expr::func(FuncKind::DiracDelta, vec![t_sym])));
    }

    // 2. DiracDelta(a*w + b) -> exp(I*w0*t) / (2*pi*|a|)
    if let Expr::Func(FuncKind::DiracDelta, args) = &dep
        && args.len() == 1
        && let Some((a, b)) = args[0].as_linear(w)
        && !a.is_exact_zero()
    {
        let w0 = simplify(&cancel(&Expr::div(Expr::neg(b), a.clone())), &Assumptions::new());
        let phase = if w0.is_exact_zero() {
            Expr::one()
        } else {
            Expr::exp(Expr::mul_many(vec![Expr::i_unit(), w0, t_sym]))
        };
        return Ok(Expr::div(
            Expr::mul(coeff, phase),
            Expr::mul_many(vec![Expr::int(2), Expr::pi(), Expr::abs(a)]),
        ));
    }

    // 3. Exponentials: `exp(-I*w*t0) -> DiracDelta(t - t0)`, Gaussian `exp(-a*w^2 + b*w + c)`, `exp(-a*Abs(w))`
    if let Expr::Func(FuncKind::Exp, args) = &dep
        && args.len() == 1
    {
        let arg = &args[0];
        if let Some((a1, a0)) = arg.as_linear(w)
            && !a1.is_exact_zero()
            && let Some(neg_t0) = extract_imag_factor(&a1)
        {
            let t0 = simplify(&Expr::neg(neg_t0), &Assumptions::new());
            return Ok(Expr::mul_many(vec![
                coeff,
                Expr::exp(a0),
                Expr::func(FuncKind::DiracDelta, vec![Expr::sub(t_sym, t0)]),
            ]));
        }
        if let Some((c2, c1, c0)) = arg.as_quadratic(w)
            && !c2.is_exact_zero()
        {
            let alpha = simplify(&Expr::neg(c2), &Assumptions::new());
            if is_explicitly_nonpositive(&alpha) {
                return Err(CasError::Divergent(
                    "Inverse Fourier transform of growing Gaussian diverges".to_owned(),
                ));
            }
            let num_exp = Expr::pow(
                Expr::add(c1, Expr::mul(Expr::i_unit(), t_sym)),
                Expr::int(2),
            );
            return Ok(Expr::div(
                Expr::mul_many(vec![
                    coeff,
                    Expr::exp(c0),
                    Expr::exp(Expr::div(num_exp, Expr::mul(Expr::int(4), alpha.clone()))),
                ]),
                Expr::mul(Expr::int(2), Expr::sqrt(Expr::mul(Expr::pi(), alpha))),
            ));
        }
        // `exp(-a*Abs(w)) -> a / (pi*(a^2 + t^2))`
        if let Some((abs_arg, alpha)) = extract_neg_abs_rate(arg, w)
            && abs_arg == Expr::sym(w)
        {
            if is_explicitly_nonpositive(&alpha) {
                return Err(CasError::Divergent(
                    "Inverse Fourier transform of exp(+a*Abs(w)) diverges".to_owned(),
                ));
            }
            return Ok(Expr::mul(
                coeff,
                Expr::div(
                    alpha.clone(),
                    Expr::mul(
                        Expr::pi(),
                        Expr::add(Expr::pow(alpha, Expr::int(2)), Expr::pow(t_sym, Expr::int(2))),
                    ),
                ),
            ));
        }
    }

    // 4. Rational functions of `w` via `parfrac`
    let pf = parfrac(&dep, w)?;
    let mut parts = Vec::new();
    for piece in pf.add_terms() {
        let comb = together(&piece);
        let (num, den) = comb.split_num_den();
        if let (Some(pn), Some(pd)) = (ExprPoly::from_expr(&num, w), ExprPoly::from_expr(&den, w)) {
            if pd.degree() == 1 && pn.degree() == 0 {
                // num / (c1*w + c0) = (num * I / c1) / (I*w + I*c0/c1)
                let c1 = pd.coeffs[1].clone();
                let c0 = pd.coeffs[0].clone();
                let a_val = simplify(&cancel(&Expr::div(Expr::mul(Expr::i_unit(), c0), c1.clone())), &Assumptions::new());
                let scale = simplify(&cancel(&Expr::div(Expr::mul(num, Expr::i_unit()), c1)), &Assumptions::new());
                if is_explicitly_negative(&a_val) {
                    parts.push(Expr::neg(Expr::mul_many(vec![
                        scale,
                        Expr::exp(Expr::neg(Expr::mul(a_val, t_sym.clone()))),
                        Expr::func(FuncKind::Heaviside, vec![Expr::neg(t_sym.clone())]),
                    ])));
                } else {
                    parts.push(Expr::mul_many(vec![
                        scale,
                        Expr::exp(Expr::neg(Expr::mul(a_val, t_sym.clone()))),
                        Expr::func(FuncKind::Heaviside, vec![t_sym.clone()]),
                    ]));
                }
                continue;
            }
            if pd.degree() == 2 && pn.degree() <= 1 {
                let c2 = pd.coeffs[2].clone();
                let c1 = pd.coeffs[1].clone();
                let c0 = pd.coeffs[0].clone();
                if c1.is_exact_zero() {
                    let a_sq = simplify(&cancel(&Expr::div(c0, c2.clone())), &Assumptions::new());
                    let a_root = simplify_pm_sqrt(&a_sq);
                    let p1 = if pn.degree() == 1 { pn.coeffs[1].clone() } else { Expr::zero() };
                    let p0 = if !pn.coeffs.is_empty() { pn.coeffs[0].clone() } else { Expr::zero() };
                    let decay = Expr::exp(Expr::neg(Expr::mul(a_root.clone(), Expr::abs(t_sym.clone()))));
                    let mut sub = Vec::new();
                    if !p0.is_exact_zero() {
                        sub.push(Expr::div(
                            Expr::mul(p0, decay.clone()),
                            Expr::mul_many(vec![Expr::int(2), c2.clone(), a_root]),
                        ));
                    }
                    if !p1.is_exact_zero() {
                        sub.push(Expr::div(
                            Expr::mul_many(vec![
                                p1,
                                Expr::i_unit(),
                                Expr::func(FuncKind::Sign, vec![t_sym.clone()]),
                                decay,
                            ]),
                            Expr::mul(Expr::int(2), c2),
                        ));
                    }
                    parts.push(Expr::add_many(sub));
                    continue;
                }
            }
        }
        return Err(CasError::Unsupported(format!(
            "Unsupported term in inverse Fourier transform w.r.t. '{w}'"
        )));
    }
    Ok(Expr::mul(coeff, Expr::add_many(parts)))
}

// =========================================================================
// 3. Unilateral Z-Transform `Z{x[n]}(z) = sum_{n=0..oo} x[n] z^(-n)` & Inverse
// =========================================================================

pub fn ztrans(expr: &Expr, n: &str, z: &str) -> CasResult<Expr> {
    if let Expr::Matrix(rows) = expr {
        let mut out = Vec::with_capacity(rows.len());
        for r in rows {
            let mut nr = Vec::with_capacity(r.len());
            for el in r {
                nr.push(ztrans(el, n, z)?);
            }
            out.push(nr);
        }
        return Ok(Expr::Matrix(out));
    }
    let expanded = expand(expr);
    let mut parts = Vec::new();
    for term in expanded.add_terms() {
        parts.push(ztrans_term(&term, n, z)?);
    }
    Ok(simplify(&Expr::add_many(parts), &Assumptions::new()))
}

fn ztrans_term(term: &Expr, n: &str, z: &str) -> CasResult<Expr> {
    let z_sym = Expr::sym(z);
    let (coeff, dep) = term.split_independent(n);
    if dep.is_one() {
        return Ok(Expr::mul(
            coeff,
            Expr::div(z_sym.clone(), Expr::sub(z_sym, Expr::one())),
        ));
    }

    // KroneckerDelta(n, k) -> z^(-k)
    if let Expr::Func(FuncKind::KroneckerDelta, args) = &dep
        && args.len() == 2
    {
        let d = simplify(&Expr::sub(args[0].clone(), args[1].clone()), &Assumptions::new());
        if let Some((c1, c0)) = d.as_linear(n)
            && !c1.is_exact_zero()
        {
            let k_val = simplify(&cancel(&Expr::div(Expr::neg(c0), c1)), &Assumptions::new());
            return Ok(Expr::mul(coeff, Expr::pow(z_sym, Expr::neg(k_val))));
        }
    }

    // `a^n / factorial(n) -> exp(a / z)`
    if let Some((base_a, true)) = extract_inv_factorial_scaled(&dep, n) {
        return Ok(Expr::mul(coeff, Expr::exp(Expr::div(base_a, z_sym))));
    }

    // General form: `n^p * base^n * (sin|cos)(w*n + phi)`
    let mut p_pow: u32 = 0;
    let mut base_val = Expr::one();
    let mut extra_coeff = coeff;
    let mut trig_part: Option<(FuncKind, Expr, Expr)> = None;

    for f in dep.mul_factors() {
        if f == Expr::sym(n) {
            p_pow += 1;
        } else if let Expr::Pow(b, e) = &f
            && **b == Expr::sym(n)
            && let Some(k) = e.as_i64()
            && (1..=12).contains(&k)
        {
            p_pow += k as u32;
        } else if let Expr::Pow(b, e) = &f
            && !b.contains_var(n)
            && let Some((c1, c0)) = e.as_linear(n)
            && !c1.is_exact_zero()
        {
            if !c0.is_exact_zero() {
                extra_coeff = Expr::mul(extra_coeff, Expr::pow((**b).clone(), c0));
            }
            base_val = Expr::mul(base_val, Expr::pow((**b).clone(), c1));
        } else if let Expr::Func(FuncKind::Exp, args) = &f
            && args.len() == 1
            && let Some((c1, c0)) = args[0].as_linear(n)
            && !c1.is_exact_zero()
        {
            if !c0.is_exact_zero() {
                extra_coeff = Expr::mul(extra_coeff, Expr::exp(c0));
            }
            base_val = Expr::mul(base_val, Expr::exp(c1));
        } else if let Expr::Func(k @ (FuncKind::Sin | FuncKind::Cos), args) = &f
            && args.len() == 1
            && trig_part.is_none()
            && let Some((w_c, phi_c)) = args[0].as_linear(n)
            && !w_c.is_exact_zero()
        {
            trig_part = Some((k.clone(), w_c, phi_c));
        } else {
            return Err(CasError::Unsupported(format!(
                "Unsupported term in Z-transform w.r.t. '{n}'"
            )));
        }
    }

    let mut cur = if let Some((kind, w_c, phi_c)) = trig_part {
        let den = Expr::add_many(vec![
            Expr::pow(z_sym.clone(), Expr::int(2)),
            Expr::neg(Expr::mul_many(vec![
                Expr::int(2),
                base_val.clone(),
                z_sym.clone(),
                Expr::func(FuncKind::Cos, vec![w_c.clone()]),
            ])),
            Expr::pow(base_val.clone(), Expr::int(2)),
        ]);
        match kind {
            FuncKind::Sin => {
                if phi_c.is_exact_zero() {
                    Expr::div(
                        Expr::mul_many(vec![base_val, z_sym.clone(), Expr::func(FuncKind::Sin, vec![w_c])]),
                        den,
                    )
                } else {
                    let num = Expr::mul(
                        z_sym.clone(),
                        Expr::add(
                            Expr::mul(z_sym.clone(), Expr::func(FuncKind::Sin, vec![phi_c.clone()])),
                            Expr::mul(base_val, Expr::func(FuncKind::Sin, vec![Expr::sub(w_c, phi_c)])),
                        ),
                    );
                    Expr::div(num, den)
                }
            }
            FuncKind::Cos => {
                if phi_c.is_exact_zero() {
                    Expr::div(
                        Expr::mul(
                            z_sym.clone(),
                            Expr::sub(
                                z_sym.clone(),
                                Expr::mul(base_val, Expr::func(FuncKind::Cos, vec![w_c])),
                            ),
                        ),
                        den,
                    )
                } else {
                    let num = Expr::mul(
                        z_sym.clone(),
                        Expr::sub(
                            Expr::mul(z_sym.clone(), Expr::func(FuncKind::Cos, vec![phi_c.clone()])),
                            Expr::mul(base_val, Expr::func(FuncKind::Cos, vec![Expr::sub(w_c, phi_c)])),
                        ),
                    );
                    Expr::div(num, den)
                }
            }
            _ => unreachable!(),
        }
    } else {
        Expr::div(z_sym.clone(), Expr::sub(z_sym.clone(), base_val))
    };

    // Differentiation in z-domain: `Z{n^p * x[n]} = (-z * d/dz)^p Z{x[n]}`
    for _ in 0..p_pow {
        let d = diff(&cur, z, 1)?;
        cur = simplify(&Expr::neg(Expr::mul(z_sym.clone(), d)), &Assumptions::new());
    }

    Ok(Expr::mul(extra_coeff, cur))
}

/// Compute inverse unilateral Z-transform `Z^-1{X(z)}(n)` for `n >= 0`.
pub fn invztrans(expr: &Expr, z: &str, n: &str) -> CasResult<Expr> {
    if let Expr::Matrix(rows) = expr {
        let mut out = Vec::with_capacity(rows.len());
        for r in rows {
            let mut nr = Vec::with_capacity(r.len());
            for el in r {
                nr.push(invztrans(el, z, n)?);
            }
            out.push(nr);
        }
        return Ok(Expr::Matrix(out));
    }
    let mut parts = Vec::new();
    for term in expr.add_terms() {
        parts.push(invztrans_single(&term, z, n)?);
    }
    Ok(simplify(&Expr::add_many(parts), &Assumptions::new()))
}

fn invztrans_single(expr: &Expr, z: &str, n: &str) -> CasResult<Expr> {
    let z_sym = Expr::sym(z);
    let n_sym = Expr::sym(n);
    let (coeff, dep) = expr.split_independent(z);

    // Special case: `exp(a / z) -> a^n / factorial(n)`
    if let Expr::Func(FuncKind::Exp, args) = &dep
        && args.len() == 1
    {
        let scaled = simplify(&Expr::mul(args[0].clone(), z_sym.clone()), &Assumptions::new());
        if !scaled.contains_var(z) {
            return Ok(Expr::mul(
                coeff,
                Expr::div(
                    Expr::pow(scaled, n_sym.clone()),
                    Expr::func(FuncKind::Factorial, vec![n_sym]),
                ),
            ));
        }
    }

    // Pure non-positive power `z^(-k) -> KroneckerDelta(n, k)`
    if dep.is_one() {
        return Ok(Expr::mul(
            coeff,
            Expr::func(FuncKind::KroneckerDelta, vec![n_sym, Expr::zero()]),
        ));
    }
    if let Expr::Pow(b, e) = &dep
        && **b == z_sym
        && let Some(k) = e.as_i64()
        && k <= 0
    {
        return Ok(Expr::mul(
            coeff,
            Expr::func(FuncKind::KroneckerDelta, vec![n_sym, Expr::int(-k)]),
        ));
    }

    // Standard rational inversion: partial-fraction `X(z) / z`!
    let xz_over_z = together(&Expr::div(dep, z_sym.clone()));
    let pf = parfrac(&xz_over_z, z)?;
    let mut inv_parts = Vec::new();
    for piece in pf.add_terms() {
        inv_parts.push(invz_pf_piece(&piece, z, n)?);
    }
    Ok(Expr::mul(coeff, Expr::add_many(inv_parts)))
}

fn invz_pf_piece(piece: &Expr, z: &str, n: &str) -> CasResult<Expr> {
    let z_sym = Expr::sym(z);
    let n_sym = Expr::sym(n);

    // Full term in X(z) is `piece * z`
    let full = cancel(&Expr::mul(piece.clone(), z_sym.clone()));
    let (fc, fdep) = full.split_independent(z);
    if fdep.is_one() {
        return Ok(Expr::mul(
            fc,
            Expr::func(FuncKind::KroneckerDelta, vec![n_sym, Expr::zero()]),
        ));
    }
    if let Expr::Pow(b, e) = &fdep
        && **b == z_sym
        && let Some(k) = e.as_i64()
        && k <= 0
    {
        return Ok(Expr::mul(
            fc,
            Expr::func(FuncKind::KroneckerDelta, vec![n_sym, Expr::int(-k)]),
        ));
    }

    let (num, den) = piece.split_num_den();
    let (den_indep, den_dep) = den.split_independent(z);
    let scale_inv = Expr::div(Expr::one(), den_indep);

    let (base, mult) = match &den_dep {
        Expr::Pow(b, e) if e.as_i64().is_some_and(|k| k >= 1) => ((**b).clone(), e.as_i64().unwrap() as u32),
        other => (other.clone(), 1u32),
    };

    // 1. Linear pole: `C / (c1*z + c0)^m` in `X(z)/z` -> `C/c1^m * C(n, m-1) * pole^(n - m + 1)`
    if let Some((c1, c0)) = base.as_linear(z)
        && !c1.is_exact_zero()
        && !num.contains_var(z)
    {
        let pole = simplify(&cancel(&Expr::div(Expr::neg(c0), c1.clone())), &Assumptions::new());
        let scale = Expr::mul(scale_inv, Expr::div(num, Expr::pow(c1, Expr::int(mult as i64))));
        if pole.is_exact_zero() {
            return Ok(Expr::mul(
                scale,
                Expr::func(
                    FuncKind::KroneckerDelta,
                    vec![n_sym, Expr::int((mult - 1) as i64)],
                ),
            ));
        }
        return match mult {
            1 => Ok(Expr::mul(scale, Expr::pow(pole, n_sym))),
            2 => Ok(Expr::mul_many(vec![
                scale,
                n_sym.clone(),
                Expr::pow(pole, Expr::sub(n_sym, Expr::one())),
            ])),
            m => Ok(Expr::mul_many(vec![
                scale,
                Expr::func(FuncKind::Binomial, vec![n_sym.clone(), Expr::int((m - 1) as i64)]),
                Expr::pow(pole, Expr::sub(n_sym, Expr::int((m - 1) as i64))),
            ])),
        };
    }

    // 2. Quadratic denominator in `X(z)/z`: `(a_num*z + b_num) / (c2*z^2 + c1*z + c0)`
    if mult == 1
        && let Some((c2, c1, c0)) = base.as_quadratic(z)
        && !c2.is_exact_zero()
        && let Some((a_num_raw, b_num_raw)) = num.as_linear(z)
    {
        let b1 = simplify(&cancel(&Expr::div(c1, c2.clone())), &Assumptions::new());
        let b0 = simplify(&cancel(&Expr::div(c0, c2.clone())), &Assumptions::new());
        let a_num = simplify(&cancel(&Expr::div(a_num_raw, c2.clone())), &Assumptions::new());
        let b_num = simplify(&cancel(&Expr::div(b_num_raw, c2)), &Assumptions::new());

        // Recognize `z^2 - 2*r*cos(w)*z + r^2` symbolically!
        let r_val = simplify_pm_sqrt(&b0);
        let cos_w = simplify(
            &cancel(&Expr::div(Expr::neg(b1.clone()), Expr::mul(Expr::int(2), r_val.clone()))),
            &Assumptions::new(),
        );
        if let Expr::Func(FuncKind::Cos, ref ca) = cos_w
            && ca.len() == 1
        {
            let w_ang = ca[0].clone();
            let sin_w = Expr::func(FuncKind::Sin, vec![w_ang.clone()]);
            let c_cos = a_num.clone();
            let c_sin = simplify(
                &cancel(&Expr::div(
                    Expr::add(b_num, Expr::mul_many(vec![a_num, r_val.clone(), cos_w])),
                    Expr::mul(r_val.clone(), sin_w),
                )),
                &Assumptions::new(),
            );
            let wn = Expr::mul(w_ang, n_sym.clone());
            let r_pow = if r_val.is_one() {
                Expr::one()
            } else {
                Expr::pow(r_val, n_sym)
            };
            return Ok(Expr::mul_many(vec![
                scale_inv,
                r_pow,
                Expr::add(
                    Expr::mul(c_cos, Expr::func(FuncKind::Cos, vec![wn.clone()])),
                    Expr::mul(c_sin, Expr::func(FuncKind::Sin, vec![wn])),
                ),
            ]));
        }

        // General numeric/symbolic complex roots `p1, p2` via quadratic formula
        let disc = simplify(
            &Expr::sub(Expr::pow(b1.clone(), Expr::int(2)), Expr::mul(Expr::int(4), b0)),
            &Assumptions::new(),
        );
        if !disc.is_exact_zero() {
            let sq = simplify_pm_sqrt(&disc);
            let p1 = simplify(&Expr::div(Expr::add(Expr::neg(b1.clone()), sq.clone()), Expr::int(2)), &Assumptions::new());
            let p2 = simplify(&Expr::div(Expr::sub(Expr::neg(b1), sq), Expr::int(2)), &Assumptions::new());
            let r1 = simplify(&cancel(&Expr::div(Expr::add(Expr::mul(a_num.clone(), p1.clone()), b_num.clone()), Expr::sub(p1.clone(), p2.clone()))), &Assumptions::new());
            let r2 = simplify(&cancel(&Expr::div(Expr::add(Expr::mul(a_num, p2.clone()), b_num), Expr::sub(p2.clone(), p1.clone()))), &Assumptions::new());
            return Ok(Expr::mul(
                scale_inv,
                Expr::add(
                    Expr::mul(r1, Expr::pow(p1, n_sym.clone())),
                    Expr::mul(r2, Expr::pow(p2, n_sym)),
                ),
            ));
        }
    }

    Err(CasError::Unsupported(format!(
        "Unsupported partial fraction term in inverse Z-transform w.r.t. '{z}'"
    )))
}

// =========================================================================
// Helpers
// =========================================================================

fn extract_single_func(expr: &Expr, target: &FuncKind) -> Option<(Expr, Expr)> {
    if let Expr::Func(k, args) = expr
        && k == target
        && args.len() == 1
    {
        return Some((args[0].clone(), Expr::one()));
    }
    if let Expr::Mul(facs) = expr {
        for (idx, f) in facs.iter().enumerate() {
            if let Expr::Func(k, args) = f
                && k == target
                && args.len() == 1
            {
                let mut rest = facs.clone();
                rest.remove(idx);
                return Some((args[0].clone(), Expr::mul_many(rest)));
            }
        }
    }
    None
}

fn extract_imag_factor(expr: &Expr) -> Option<Expr> {
    if *expr == Expr::i_unit() {
        return Some(Expr::one());
    }
    if let Expr::Mul(fs) = expr
        && let Some(pos) = fs.iter().position(|f| *f == Expr::i_unit())
    {
        let mut rest = fs.clone();
        rest.remove(pos);
        let r = Expr::mul_many(rest);
        if !r.has_const(ConstKind::I) {
            return Some(r);
        }
    }
    None
}

fn extract_neg_abs_rate(arg: &Expr, var: &str) -> Option<(Expr, Expr)> {
    // Match `-alpha * Abs(u)` where `u` contains `var` and `alpha` is free of `var`
    for (idx, f) in arg.mul_factors().iter().enumerate() {
        if let Expr::Func(FuncKind::Abs, args) = f
            && args.len() == 1
            && args[0].contains_var(var)
        {
            let mut rest = arg.mul_factors();
            rest.remove(idx);
            let coeff = Expr::mul_many(rest);
            if !coeff.contains_var(var) {
                let alpha = simplify(&Expr::neg(coeff), &Assumptions::new());
                return Some((args[0].clone(), alpha));
            }
        }
    }
    None
}

fn extract_inv_factorial_scaled(dep: &Expr, n: &str) -> Option<(Expr, bool)> {
    let mut has_inv_fact = false;
    let mut base_a = Expr::one();
    for f in dep.mul_factors() {
        if let Expr::Pow(b, e) = &f
            && e.is_neg_one()
            && matches!(b.as_ref(), Expr::Func(FuncKind::Factorial, args) if args.len() == 1 && args[0] == Expr::sym(n))
        {
            has_inv_fact = true;
        } else if let Expr::Pow(b, e) = &f
            && !b.contains_var(n)
            && **e == Expr::sym(n)
        {
            base_a = Expr::mul(base_a, (**b).clone());
        } else {
            return None;
        }
    }
    has_inv_fact.then_some((base_a, true))
}

fn is_explicitly_negative(e: &Expr) -> bool {
    if let Expr::Num(r) = e {
        return r.is_negative();
    }
    if e.free_symbols().is_empty()
        && let Some(c) = eval_c64(e)
        && c.is_real()
        && c.re < -1e-12
    {
        return true;
    }
    matches!(e, Expr::Mul(fs) if matches!(fs.first(), Some(Expr::Num(r)) if r.is_negative()))
}

fn is_explicitly_nonpositive(e: &Expr) -> bool {
    if e.is_exact_zero() {
        return true;
    }
    if let Expr::Num(r) = e {
        return !r.is_positive();
    }
    if e.free_symbols().is_empty()
        && let Some(c) = eval_c64(e)
        && c.is_real()
        && c.re <= 1e-12
    {
        return true;
    }
    matches!(e, Expr::Mul(fs) if matches!(fs.first(), Some(Expr::Num(r)) if r.is_negative()))
}

fn is_nonzero_real_expr(e: &Expr) -> bool {
    if e.free_symbols().is_empty()
        && let Some(c) = eval_c64(e)
        && c.re.abs() > 1e-12
    {
        return true;
    }
    false
}
