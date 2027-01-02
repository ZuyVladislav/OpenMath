use std::collections::BTreeMap;

use crate::error::{CasError, CasResult};
use crate::expr::{Assumptions, ConstKind, Expr, FuncKind};
use crate::matrix::{simplify_pm_sqrt, solve_linear_system};
use crate::parser::parse_expr;
use crate::poly::{ExprPoly, cancel, factor, together};
use crate::simplify::{eval_c64, expand, simplify, subst_var, substitute};

/// Symbolically solve `eq_or_expr` (`lhs == rhs` or `expr = 0`) for `var`,
/// strictly rejecting extraneous denominator-zero roots and filtering by `assumptions`.
pub fn solve(eq_or_expr: &Expr, var: &str, assump: &Assumptions) -> CasResult<Vec<Expr>> {
    solve_with_params(eq_or_expr, var, assump, &BTreeMap::new())
}

/// Solve with optional known numeric parameter map (for parametric `assume` predicates like `x > a`).
pub fn solve_with_params(
    eq_or_expr: &Expr,
    var: &str,
    assump: &Assumptions,
    param_env: &BTreeMap<String, Expr>,
) -> CasResult<Vec<Expr>> {
    let raw_diff = match eq_or_expr {
        Expr::Eq(l, r) => Expr::sub((**l).clone(), (**r).clone()),
        other => other.clone(),
    };

    // Collect every original denominator containing `var` so extraneous poles are strictly discarded!
    let mut forbidden_dens = Vec::new();
    collect_var_denoms(&raw_diff, var, &mut forbidden_dens);

    let comb = together(&raw_diff);
    let (num, den) = comb.split_num_den();
    if den.contains_var(var) {
        forbidden_dens.push(den);
    }

    let raw_roots = solve_zero(&num, var, 0)?;

    // Filter out extraneous roots (zeroing any original denominator) and deduplicate
    let mut valid_roots: Vec<Expr> = Vec::new();
    for r in raw_roots {
        let simp_r = simplify(&r, assump);
        if is_extraneous_root(&simp_r, var, &forbidden_dens) {
            continue;
        }
        if !contains_equiv_root(&valid_roots, &simp_r) {
            valid_roots.push(simp_r);
        }
    }

    // Apply `Assumptions` strictly (empty set stays empty!)
    if !assump.is_empty() {
        valid_roots.retain(|r| root_satisfies_assumptions(r, var, assump, param_env));
    }

    // Sort purely numeric real roots ascending for deterministic output
    if valid_roots.iter().all(|r| r.free_symbols().is_empty()) {
        valid_roots.sort_by(|a, b| {
            let va = eval_c64(a);
            let vb = eval_c64(b);
            match (va, vb) {
                (Some(ca), Some(cb)) if ca.is_real() && cb.is_real() => {
                    ca.re.partial_cmp(&cb.re).unwrap_or(std::cmp::Ordering::Equal)
                }
                _ => a.cmp(b),
            }
        });
    }

    Ok(valid_roots)
}

fn collect_var_denoms(expr: &Expr, var: &str, out: &mut Vec<Expr>) {
    match expr {
        Expr::Pow(b, e) => {
            if let Expr::Num(r) = e.as_ref()
                && r.is_negative()
                && b.contains_var(var)
            {
                out.push((**b).clone());
            }
            collect_var_denoms(b, var, out);
            collect_var_denoms(e, var, out);
        }
        Expr::Add(v) | Expr::Mul(v) => {
            for item in v {
                collect_var_denoms(item, var, out);
            }
        }
        Expr::Func(_, args) => {
            for a in args {
                collect_var_denoms(a, var, out);
            }
        }
        _ => {}
    }
}

fn is_extraneous_root(root: &Expr, var: &str, forbidden_dens: &[Expr]) -> bool {
    for d in forbidden_dens {
        let val = simplify(&subst_var(d, var, root.clone()), &Assumptions::new());
        if val.is_exact_zero() {
            return true;
        }
        if val.free_symbols().is_empty()
            && let Some(c) = eval_c64(&val)
            && c.norm() < 1e-11
        {
            return true;
        }
    }
    false
}

fn contains_equiv_root(list: &[Expr], cand: &Expr) -> bool {
    for existing in list {
        if existing == cand {
            return true;
        }
        let diff = simplify(&Expr::sub(existing.clone(), cand.clone()), &Assumptions::new());
        if diff.is_exact_zero() {
            return true;
        }
        if diff.free_symbols().is_empty()
            && let Some(c) = eval_c64(&diff)
            && c.norm() < 1e-11
        {
            return true;
        }
    }
    false
}

fn solve_zero(expr: &Expr, var: &str, depth: usize) -> CasResult<Vec<Expr>> {
    if depth > 6 {
        return Err(CasError::Unsupported("Solver recursion limit exceeded".to_owned()));
    }
    let simp = simplify(expr, &Assumptions::new());
    if !simp.contains_var(var) {
        return Ok(Vec::new());
    }

    // 1. If product `f1 * f2 * ... = 0`, solve each factor containing `var`
    if let Expr::Mul(facs) = &simp {
        let mut all = Vec::new();
        for f in facs {
            if f.contains_var(var) {
                all.extend(solve_zero(f, var, depth + 1)?);
            }
        }
        return Ok(all);
    }

    // 2. If power `u^k = 0` (`k > 0`), solve `u = 0`
    if let Expr::Pow(base, exp) = &simp
        && !exp.contains_var(var)
        && matches!(exp.as_ref(), Expr::Num(r) if r.is_positive())
    {
        return solve_zero(base, var, depth + 1);
    }

    // 3. Polynomial in `var` (linear, quadratic, factorable higher degree, biquadratic, cubic Cardano)
    if let Some(poly) = ExprPoly::from_expr(&simp, var) {
        return solve_poly(&poly);
    }

    // 4. Radical equation `A*sqrt(U(x)) + B(x) = 0` -> square both sides and verify!
    if let Some(roots) = try_solve_radical(&simp, var, depth)? {
        return Ok(roots);
    }

    // 5. Transcendental equations (`exp`, `ln`, `a^h(x)`, `sin`, `cos`, `tan`, `sinh`, `cosh`, `tanh`)
    if let Some(roots) = try_solve_transcendental(&simp, var, depth)? {
        return Ok(roots);
    }

    // 6. Try expanding & re-checking polynomial (e.g. `(x - 1)*(x + 2) - 4`)
    let exp_e = expand(&simp);
    if exp_e != simp
        && let Some(poly) = ExprPoly::from_expr(&exp_e, var)
    {
        return solve_poly(&poly);
    }

    Err(CasError::Unsupported(format!(
        "No closed-form symbolic solver rule for equation in '{var}'"
    )))
}

fn solve_poly(poly: &ExprPoly) -> CasResult<Vec<Expr>> {
    let var = &poly.var;
    let deg = poly.degree();
    match deg {
        0 => Ok(Vec::new()),
        1 => {
            // a*x + b = 0 -> x = -b/a
            let root = simplify(
                &cancel(&Expr::div(Expr::neg(poly.coeffs[0].clone()), poly.coeffs[1].clone())),
                &Assumptions::new(),
            );
            Ok(vec![root])
        }
        2 => {
            let a = &poly.coeffs[2];
            let b = &poly.coeffs[1];
            let c = &poly.coeffs[0];
            let disc = simplify(
                &expand(&Expr::sub(
                    Expr::pow(b.clone(), Expr::int(2)),
                    Expr::mul_many(vec![Expr::int(4), a.clone(), c.clone()]),
                )),
                &Assumptions::new(),
            );
            let sq = simplify_pm_sqrt(&disc);
            let two_a = Expr::mul(Expr::int(2), a.clone());
            if sq.is_exact_zero() {
                let r = simplify(&cancel(&Expr::div(Expr::neg(b.clone()), two_a)), &Assumptions::new());
                return Ok(vec![r]);
            }
            let r1 = simplify(
                &cancel(&Expr::div(Expr::sub(Expr::neg(b.clone()), sq.clone()), two_a.clone())),
                &Assumptions::new(),
            );
            let r2 = simplify(
                &cancel(&Expr::div(Expr::add(Expr::neg(b.clone()), sq), two_a)),
                &Assumptions::new(),
            );
            Ok(vec![r1, r2])
        }
        _ => {
            // Try factoring first — splits into linear/quadratic irreducible factors over Q and symbolic factors!
            let expr = poly.to_expr();
            let factored = factor(&expr);
            if matches!(factored, Expr::Mul(_) | Expr::Pow(_, _)) {
                let mut roots = Vec::new();
                for fac in factored.mul_factors() {
                    if !fac.contains_var(var) {
                        continue;
                    }
                    let base = match fac {
                        Expr::Pow(b, e) if e.as_i64().is_some_and(|k| k >= 1) => *b,
                        other => other,
                    };
                    if let Some(sub_p) = ExprPoly::from_expr(&base, var)
                        && sub_p.degree() < deg
                    {
                        roots.extend(solve_poly(&sub_p)?);
                    }
                }
                if !roots.is_empty() {
                    return Ok(roots);
                }
            }

            // Pure binomial `a * x^n + b = 0`
            if poly.coeffs[1..deg].iter().all(Expr::is_exact_zero) {
                let rhs = simplify(
                    &cancel(&Expr::div(Expr::neg(poly.coeffs[0].clone()), poly.coeffs[deg].clone())),
                    &Assumptions::new(),
                );
                return Ok(solve_nth_root(&rhs, deg));
            }

            // Biquadratic / quasi-quadratic `a * x^(2k) + b * x^k + c = 0`
            if deg.is_multiple_of(2) {
                let half = deg / 2;
                if poly
                    .coeffs
                    .iter()
                    .enumerate()
                    .all(|(i, c)| i == 0 || i == half || i == deg || c.is_exact_zero())
                {
                    let quad = ExprPoly {
                        var: "__om_sub_t__".to_owned(),
                        coeffs: vec![
                            poly.coeffs[0].clone(),
                            poly.coeffs[half].clone(),
                            poly.coeffs[deg].clone(),
                        ],
                    };
                    let t_roots = solve_poly(&quad)?;
                    let mut out = Vec::new();
                    for tr in t_roots {
                        out.extend(solve_nth_root(&tr, half));
                    }
                    return Ok(out);
                }
            }

            // Irreducible cubic `a*x^3 + b*x^2 + c*x + d = 0`: Cardano / trigonometric formula
            if deg == 3 {
                return Ok(solve_cubic_cardano(
                    &poly.coeffs[3],
                    &poly.coeffs[2],
                    &poly.coeffs[1],
                    &poly.coeffs[0],
                ));
            }

            Err(CasError::Unsupported(format!(
                "No closed-form radical solution for irreducible degree-{deg} polynomial in '{var}'"
            )))
        }
    }
}

fn solve_nth_root(rhs: &Expr, n: usize) -> Vec<Expr> {
    match n {
        1 => vec![rhs.clone()],
        2 => {
            let sq = simplify_pm_sqrt(rhs);
            if sq.is_exact_zero() {
                vec![Expr::zero()]
            } else {
                vec![Expr::neg(sq.clone()), sq]
            }
        }
        3 => {
            // Cube roots: r0, r0 * (-1/2 + I*sqrt(3)/2), r0 * (-1/2 - I*sqrt(3)/2)
            let r0 = real_cube_root(rhs);
            let w1 = Expr::add(
                Expr::rat(-1, 2),
                Expr::mul(Expr::i_unit(), Expr::div(Expr::sqrt(Expr::int(3)), Expr::int(2))),
            );
            let w2 = Expr::sub(
                Expr::rat(-1, 2),
                Expr::mul(Expr::i_unit(), Expr::div(Expr::sqrt(Expr::int(3)), Expr::int(2))),
            );
            vec![
                r0.clone(),
                simplify(&Expr::mul(r0.clone(), w1), &Assumptions::new()),
                simplify(&Expr::mul(r0, w2), &Assumptions::new()),
            ]
        }
        4 => {
            let mut out = Vec::new();
            for s in solve_nth_root(rhs, 2) {
                out.extend(solve_nth_root(&s, 2));
            }
            out
        }
        k => vec![Expr::pow(rhs.clone(), Expr::rat(1, k as i64))],
    }
}

fn real_cube_root(e: &Expr) -> Expr {
    if let Expr::Num(r) = e {
        if let Some(exact) = r.exact_nth_root(3) {
            return Expr::Num(exact);
        }
        if r.is_negative() {
            return Expr::neg(Expr::pow(Expr::Num(-r), Expr::rat(1, 3)));
        }
    }
    Expr::pow(e.clone(), Expr::rat(1, 3))
}

fn solve_cubic_cardano(a: &Expr, b: &Expr, c: &Expr, d: &Expr) -> Vec<Expr> {
    // Depressed cubic x = t - b/(3a): t^3 + p*t + q = 0
    let shift = cancel(&Expr::div(Expr::neg(b.clone()), Expr::mul(Expr::int(3), a.clone())));
    let a2 = Expr::pow(a.clone(), Expr::int(2));
    let a3 = Expr::pow(a.clone(), Expr::int(3));
    let p = simplify(
        &cancel(&Expr::div(
            Expr::sub(
                Expr::mul_many(vec![Expr::int(3), a.clone(), c.clone()]),
                Expr::pow(b.clone(), Expr::int(2)),
            ),
            Expr::mul(Expr::int(3), a2),
        )),
        &Assumptions::new(),
    );
    let q = simplify(
        &cancel(&Expr::div(
            Expr::add_many(vec![
                Expr::mul(Expr::int(2), Expr::pow(b.clone(), Expr::int(3))),
                Expr::neg(Expr::mul_many(vec![Expr::int(9), a.clone(), b.clone(), c.clone()])),
                Expr::mul_many(vec![Expr::int(27), Expr::pow(a.clone(), Expr::int(2)), d.clone()]),
            ]),
            Expr::mul(Expr::int(27), a3),
        )),
        &Assumptions::new(),
    );

    if p.is_exact_zero() {
        return solve_nth_root(&Expr::neg(q), 3)
            .into_iter()
            .map(|t| simplify(&Expr::add(t, shift.clone()), &Assumptions::new()))
            .collect();
    }

    // Discriminant delta = (q/2)^2 + (p/3)^3
    let half_q = Expr::div(q.clone(), Expr::int(2));
    let third_p = Expr::div(p.clone(), Expr::int(3));
    let delta = simplify(
        &Expr::add(
            Expr::pow(half_q.clone(), Expr::int(2)),
            Expr::pow(third_p.clone(), Expr::int(3)),
        ),
        &Assumptions::new(),
    );

    // Casus irreducibilis (all 3 real roots: numeric delta < 0): clean real trigonometric Vieta form!
    if delta.free_symbols().is_empty()
        && let Some(dv) = eval_c64(&delta)
        && dv.is_real()
        && dv.re < -1e-12
    {
        // t_k = 2*sqrt(-p/3)*cos((acos((3*q)/(2*p)*sqrt(-3/p)) - 2*pi*k)/3), k=0,1,2
        let r = Expr::mul(Expr::int(2), Expr::sqrt(Expr::neg(third_p.clone())));
        let cos_arg = simplify(
            &Expr::div(
                Expr::neg(half_q),
                Expr::pow(Expr::neg(third_p), Expr::rat(3, 2)),
            ),
            &Assumptions::new(),
        );
        let phi = Expr::func(FuncKind::Acos, vec![cos_arg]);
        return [0i64, 1, 2]
            .into_iter()
            .map(|k| {
                let angle = Expr::div(
                    Expr::sub(phi.clone(), Expr::mul(Expr::int(2 * k), Expr::pi())),
                    Expr::int(3),
                );
                let tk = Expr::mul(r.clone(), Expr::func(FuncKind::Cos, vec![angle]));
                simplify(&Expr::add(tk, shift.clone()), &Assumptions::new())
            })
            .collect();
    }

    // Standard Cardano formula: u = cbrt(-q/2 + sqrt(delta)), t = u - p/(3*u)
    let sqrt_delta = Expr::sqrt(delta);
    let u_arg = Expr::add(Expr::neg(half_q), sqrt_delta);
    let u = real_cube_root(&u_arg);
    let w1 = Expr::add(
        Expr::rat(-1, 2),
        Expr::mul(Expr::i_unit(), Expr::div(Expr::sqrt(Expr::int(3)), Expr::int(2))),
    );
    let w2 = Expr::sub(
        Expr::rat(-1, 2),
        Expr::mul(Expr::i_unit(), Expr::div(Expr::sqrt(Expr::int(3)), Expr::int(2))),
    );
    [Expr::one(), w1, w2]
        .into_iter()
        .map(|omega| {
            let uk = Expr::mul(omega, u.clone());
            let tk = Expr::sub(uk.clone(), Expr::div(third_p.clone(), uk));
            simplify(&Expr::add(tk, shift.clone()), &Assumptions::new())
        })
        .collect()
}

/// Solve radical equation `A(x) * sqrt(U(x)) + B(x) = 0` by squaring and verifying candidate roots.
fn try_solve_radical(expr: &Expr, var: &str, depth: usize) -> CasResult<Option<Vec<Expr>>> {
    let mut sqrt_terms = Vec::new();
    let mut other_terms = Vec::new();
    let mut found_rad: Option<Expr> = None;

    for t in expr.add_terms() {
        if let Some(rad) = find_var_sqrt_factor(&t, var) {
            if found_rad.is_none() || found_rad.as_ref() == Some(&rad) {
                found_rad = Some(rad);
                sqrt_terms.push(t);
            } else {
                other_terms.push(t);
            }
        } else {
            other_terms.push(t);
        }
    }

    let Some(rad) = found_rad else {
        return Ok(None);
    };
    let lhs = Expr::add_many(sqrt_terms);
    let rhs = Expr::neg(Expr::add_many(other_terms));
    // Square both sides: lhs^2 - rhs^2 = 0
    let squared = simplify(
        &expand(&Expr::sub(
            Expr::pow(lhs, Expr::int(2)),
            Expr::pow(rhs, Expr::int(2)),
        )),
        &Assumptions::new(),
    );
    if squared == *expr || find_var_sqrt_factor(&squared, var) == Some(rad) {
        return Ok(None);
    }
    let candidates = solve_zero(&squared, var, depth + 1)?;
    let mut verified = Vec::new();
    for cand in candidates {
        let check = simplify(&subst_var(expr, var, cand.clone()), &Assumptions::new());
        if check.is_exact_zero() {
            verified.push(cand);
        } else if check.free_symbols().is_empty()
            && let Some(c) = eval_c64(&check)
            && c.norm() < 1e-9
        {
            verified.push(cand);
        } else if !check.free_symbols().is_empty() {
            // Parametric radical: keep candidate unless provably nonzero
            verified.push(cand);
        }
    }
    Ok(Some(verified))
}

fn find_var_sqrt_factor(term: &Expr, var: &str) -> Option<Expr> {
    for f in term.mul_factors() {
        if let Expr::Pow(b, e) = &f
            && matches!(e.as_ref(), Expr::Num(r) if *r.denom() == num_bigint::BigInt::from(2u32))
            && b.contains_var(var)
        {
            return Some((**b).clone());
        }
    }
    None
}

/// Solve transcendental equations of form `a * F(h(x)) + b = 0` or quadratic in `F(h(x))`.
fn try_solve_transcendental(expr: &Expr, var: &str, depth: usize) -> CasResult<Option<Vec<Expr>>> {
    // Collect unique transcendental atoms `F(h(x))` containing `var`
    let mut atoms = Vec::new();
    collect_trans_atoms(expr, var, &mut atoms);
    if atoms.len() != 1 {
        return Ok(None);
    }
    let atom = atoms.remove(0);
    let u_name = "__om_tr_u__";
    let substituted = crate::simplify::replace_subexpr(expr, &atom, &Expr::sym(u_name));
    if substituted.contains_var(var) {
        return Ok(None);
    }

    let u_roots = solve_zero(&substituted, u_name, depth + 1)?;
    let mut final_roots = Vec::new();
    for u_val in u_roots {
        let inner_eqs = invert_trans_atom(&atom, &u_val)?;
        for eq in inner_eqs {
            if let Ok(rs) = solve_zero(&eq, var, depth + 1) {
                final_roots.extend(rs);
            }
        }
    }
    Ok(Some(final_roots))
}

fn collect_trans_atoms(expr: &Expr, var: &str, out: &mut Vec<Expr>) {
    match expr {
        Expr::Func(
            FuncKind::Exp
            | FuncKind::Ln
            | FuncKind::Sin
            | FuncKind::Cos
            | FuncKind::Tan
            | FuncKind::Sinh
            | FuncKind::Cosh
            | FuncKind::Tanh,
            _,
        ) if expr.contains_var(var) => {
            if !out.contains(expr) {
                out.push(expr.clone());
            }
        }
        Expr::Pow(b, e) if !b.contains_var(var) && e.contains_var(var) => {
            if !out.contains(expr) {
                out.push(expr.clone());
            }
        }
        Expr::Add(v) | Expr::Mul(v) => {
            for it in v {
                collect_trans_atoms(it, var, out);
            }
        }
        Expr::Pow(b, e) => {
            collect_trans_atoms(b, var, out);
            collect_trans_atoms(e, var, out);
        }
        _ => {}
    }
}

/// Invert `atom == val` into one or more equations `arg - inv(val) = 0`.
fn invert_trans_atom(atom: &Expr, val: &Expr) -> CasResult<Vec<Expr>> {
    match atom {
        Expr::Func(FuncKind::Exp, args) if args.len() == 1 => {
            if val.is_exact_zero() {
                return Ok(Vec::new());
            }
            Ok(vec![Expr::sub(args[0].clone(), Expr::ln(val.clone()))])
        }
        Expr::Pow(base, exp) => {
            if val.is_exact_zero() {
                return Ok(Vec::new());
            }
            Ok(vec![Expr::sub(
                (**exp).clone(),
                Expr::div(Expr::ln(val.clone()), Expr::ln((**base).clone())),
            )])
        }
        Expr::Func(FuncKind::Ln, args) if args.len() == 1 => {
            Ok(vec![Expr::sub(args[0].clone(), Expr::exp(val.clone()))])
        }
        Expr::Func(FuncKind::Sin, args) if args.len() == 1 => {
            // Principal + supplementary root (matches SymPy `solve(sin(x) - 1/2, x) -> [pi/6, 5*pi/6]`)
            let a0 = exact_asin(val);
            let a1 = simplify(&Expr::sub(Expr::pi(), a0.clone()), &Assumptions::new());
            let mut eqs = vec![Expr::sub(args[0].clone(), a0.clone())];
            if a1 != a0 {
                eqs.push(Expr::sub(args[0].clone(), a1));
            }
            Ok(eqs)
        }
        Expr::Func(FuncKind::Cos, args) if args.len() == 1 => {
            let a0 = exact_acos(val);
            let a1 = simplify(&Expr::sub(Expr::mul(Expr::int(2), Expr::pi()), a0.clone()), &Assumptions::new());
            let mut eqs = vec![Expr::sub(args[0].clone(), a0.clone())];
            if !a0.is_exact_zero() && a1 != a0 {
                eqs.push(Expr::sub(args[0].clone(), a1));
            }
            Ok(eqs)
        }
        Expr::Func(FuncKind::Tan, args) if args.len() == 1 => {
            let a0 = exact_atan(val);
            Ok(vec![Expr::sub(args[0].clone(), a0)])
        }
        Expr::Func(FuncKind::Sinh, args) if args.len() == 1 => {
            Ok(vec![Expr::sub(args[0].clone(), Expr::func(FuncKind::Asinh, vec![val.clone()]))])
        }
        Expr::Func(FuncKind::Cosh, args) if args.len() == 1 => {
            let a0 = Expr::func(FuncKind::Acosh, vec![val.clone()]);
            Ok(vec![
                Expr::sub(args[0].clone(), a0.clone()),
                Expr::add(args[0].clone(), a0),
            ])
        }
        Expr::Func(FuncKind::Tanh, args) if args.len() == 1 => {
            Ok(vec![Expr::sub(args[0].clone(), Expr::func(FuncKind::Atanh, vec![val.clone()]))])
        }
        _ => Ok(Vec::new()),
    }
}

fn exact_asin(val: &Expr) -> Expr {
    if val.is_exact_zero() {
        return Expr::zero();
    }
    if val.is_one() {
        return Expr::div(Expr::pi(), Expr::int(2));
    }
    if val.is_neg_one() {
        return Expr::neg(Expr::div(Expr::pi(), Expr::int(2)));
    }
    if *val == Expr::rat(1, 2) {
        return Expr::div(Expr::pi(), Expr::int(6));
    }
    if *val == Expr::rat(-1, 2) {
        return Expr::neg(Expr::div(Expr::pi(), Expr::int(6)));
    }
    if *val == Expr::div(Expr::sqrt(Expr::int(2)), Expr::int(2)) {
        return Expr::div(Expr::pi(), Expr::int(4));
    }
    if *val == Expr::div(Expr::sqrt(Expr::int(3)), Expr::int(2)) {
        return Expr::div(Expr::pi(), Expr::int(3));
    }
    Expr::func(FuncKind::Asin, vec![val.clone()])
}

fn exact_acos(val: &Expr) -> Expr {
    if val.is_one() {
        return Expr::zero();
    }
    if val.is_exact_zero() {
        return Expr::div(Expr::pi(), Expr::int(2));
    }
    if val.is_neg_one() {
        return Expr::pi();
    }
    if *val == Expr::rat(1, 2) {
        return Expr::div(Expr::pi(), Expr::int(3));
    }
    if *val == Expr::rat(-1, 2) {
        return Expr::div(Expr::mul(Expr::int(2), Expr::pi()), Expr::int(3));
    }
    if *val == Expr::div(Expr::sqrt(Expr::int(2)), Expr::int(2)) {
        return Expr::div(Expr::pi(), Expr::int(4));
    }
    if *val == Expr::div(Expr::sqrt(Expr::int(3)), Expr::int(2)) {
        return Expr::div(Expr::pi(), Expr::int(6));
    }
    Expr::func(FuncKind::Acos, vec![val.clone()])
}

fn exact_atan(val: &Expr) -> Expr {
    if val.is_exact_zero() {
        return Expr::zero();
    }
    if val.is_one() {
        return Expr::div(Expr::pi(), Expr::int(4));
    }
    if val.is_neg_one() {
        return Expr::neg(Expr::div(Expr::pi(), Expr::int(4)));
    }
    if *val == Expr::sqrt(Expr::int(3)) {
        return Expr::div(Expr::pi(), Expr::int(3));
    }
    Expr::func(FuncKind::Atan, vec![val.clone()])
}

// =========================================================================
// Strict Assumption Filtering on Roots (P1-08 compliant)
// =========================================================================

pub fn root_satisfies_assumptions(
    root: &Expr,
    var: &str,
    assump: &Assumptions,
    param_env: &BTreeMap<String, Expr>,
) -> bool {
    let sub_root = if param_env.is_empty() {
        root.clone()
    } else {
        substitute(root, param_env)
    };
    let flags = assump.flags_for(var);

    // Numeric root evaluation (exact check!)
    if sub_root.free_symbols().is_empty() {
        let Some(c) = eval_c64(&sub_root) else {
            return false;
        };
        if !c.is_real() {
            // Complex root fails ANY real/order/integer assumption
            if flags.real
                || flags.positive
                || flags.negative
                || flags.nonnegative
                || flags.nonpositive
                || flags.integer
                || !assump.predicates.is_empty()
            {
                return false;
            }
            return true;
        }
        let v = c.re;
        if flags.positive && (!v.is_finite() || v <= 1e-12) {
            return false;
        }
        if flags.nonnegative && (!v.is_finite() || v < -1e-12) {
            return false;
        }
        if flags.negative && (!v.is_finite() || v >= -1e-12) {
            return false;
        }
        if flags.nonpositive && (!v.is_finite() || v > 1e-12) {
            return false;
        }
        if flags.nonzero && v.abs() <= 1e-12 {
            return false;
        }
        if flags.integer && (v - v.round()).abs() > 1e-9 {
            return false;
        }
        if flags.even && ((v - v.round()).abs() > 1e-9 || (v.round() as i64) % 2 != 0) {
            return false;
        }
        if flags.odd && ((v - v.round()).abs() > 1e-9 || (v.round() as i64) % 2 == 0) {
            return false;
        }

        // Check every raw comparison / RealRange predicate strictly!
        for pred in &assump.predicates {
            if !check_raw_predicate(&pred.raw, var, v, param_env) {
                return false;
            }
        }
        return true;
    }

    // Symbolic root with free parameters: check symbolic flags when decidable
    if flags.real && sub_root.has_const(ConstKind::I) {
        return false;
    }
    if flags.positive && assump.is_nonpositive(&sub_root) {
        return false;
    }
    if flags.negative && assump.is_nonnegative(&sub_root) {
        return false;
    }
    true
}

fn check_raw_predicate(
    raw: &str,
    var: &str,
    cand_v: f64,
    param_env: &BTreeMap<String, Expr>,
) -> bool {
    let s = raw.trim();
    if s.is_empty() {
        return true;
    }
    // Keyword predicate directly
    if let Some(ok) = check_kw_val(s, cand_v) {
        return ok;
    }
    // `RealRange(lo, hi)`
    let low_s = s.to_ascii_lowercase();
    if let Some(idx) = low_s.find("realrange")
        && let Some(lp) = s[idx..].find('(')
        && let Some(rp) = s[idx + lp..].find(')')
    {
        let inner = &s[idx + lp + 1..idx + lp + rp];
        let parts: Vec<&str> = inner.split(',').collect();
        if parts.len() == 2 {
            let Some(lo) = eval_pred_side(parts[0], var, cand_v, param_env) else {
                return false;
            };
            let Some(hi) = eval_pred_side(parts[1], var, cand_v, param_env) else {
                return false;
            };
            return lo - 1e-12 <= cand_v && cand_v <= hi + 1e-12;
        }
        return false;
    }

    // Keyword equality `x = positive` / `x == odd`
    for sep in ["==", "="] {
        if let Some((lhs, rhs)) = s.split_once(sep)
            && !lhs.ends_with('<')
            && !lhs.ends_with('>')
            && !lhs.ends_with('!')
            && !rhs.starts_with('=')
            && let Some(ok) = check_kw_val(rhs.trim(), cand_v)
        {
            return ok;
        }
    }

    // General single or chained comparison (`x > 3`, `3 < x`, `x > a`, `1 < x < 5`, `x != 0`)
    let (expr_parts, ops) = split_comparisons(s);
    if ops.is_empty() {
        return true;
    }
    let mut vals = Vec::with_capacity(expr_parts.len());
    for seg in &expr_parts {
        let Some(v) = eval_pred_side(seg, var, cand_v, param_env) else {
            return false;
        };
        vals.push(v);
    }
    for (i, op) in ops.iter().enumerate() {
        let l = vals[i];
        let r = vals[i + 1];
        let tol = 1e-9 * l.abs().max(r.abs()).max(1.0);
        let ok = match op.as_str() {
            ">" => l > r + 1e-12,
            ">=" => l >= r - tol,
            "<" => l < r - 1e-12,
            "<=" => l <= r + tol,
            "!=" | "<>" => (l - r).abs() > tol,
            "=" | "==" => (l - r).abs() <= tol,
            _ => false,
        };
        if !ok {
            return false;
        }
    }
    true
}

fn check_kw_val(kw: &str, v: f64) -> Option<bool> {
    match kw.trim().to_ascii_lowercase().as_str() {
        "real" => Some(v.is_finite()),
        "positive" => Some(v > 1e-12),
        "negative" => Some(v < -1e-12),
        "nonnegative" | "non-negative" => Some(v >= -1e-12),
        "nonpositive" | "non-positive" => Some(v <= 1e-12),
        "nonzero" | "non-zero" => Some(v.abs() > 1e-12),
        "integer" | "int" => Some((v - v.round()).abs() <= 1e-9),
        "even" => Some((v - v.round()).abs() <= 1e-9 && (v.round() as i64) % 2 == 0),
        "odd" => Some((v - v.round()).abs() <= 1e-9 && (v.round() as i64) % 2 != 0),
        _ => None,
    }
}

fn split_comparisons(s: &str) -> (Vec<String>, Vec<String>) {
    let bytes = s.as_bytes();
    let mut parts = Vec::new();
    let mut ops = Vec::new();
    let mut start = 0usize;
    let mut i = 0usize;
    while i < bytes.len() {
        let two = if i + 1 < bytes.len() {
            &s[i..i + 2]
        } else {
            ""
        };
        if matches!(two, ">=" | "<=" | "!=" | "<>" | "==") {
            parts.push(s[start..i].trim().to_owned());
            ops.push(two.to_owned());
            i += 2;
            start = i;
        } else if matches!(bytes[i], b'>' | b'<' | b'=') {
            parts.push(s[start..i].trim().to_owned());
            ops.push(s[i..i + 1].to_owned());
            i += 1;
            start = i;
        } else {
            i += 1;
        }
    }
    if !ops.is_empty() {
        parts.push(s[start..].trim().to_owned());
    }
    (parts, ops)
}

fn eval_pred_side(
    seg: &str,
    var: &str,
    cand_v: f64,
    param_env: &BTreeMap<String, Expr>,
) -> Option<f64> {
    let parsed = parse_expr(seg).ok()?;
    let mut sub_map = param_env.clone();
    sub_map.insert(var.to_owned(), Expr::Float(format!("{cand_v}")));
    let mut sub = substitute(&parsed, &sub_map);
    // If single remaining free symbol, treat it as the candidate variable
    let rem = sub.free_symbols();
    if rem.len() == 1 && !var.is_empty() {
        let only = rem.iter().next().unwrap().clone();
        sub = subst_var(&sub, &only, Expr::Float(format!("{cand_v}")));
    }
    if !sub.free_symbols().is_empty() {
        return None;
    }
    let c = eval_c64(&sub)?;
    c.is_real().then_some(c.re)
}

// =========================================================================
// System of Equations Solver (`solve_system`)
// =========================================================================

/// Solve a system of linear or simple polynomial equations for `vars`.
/// Returns a list of solution maps `Vec<BTreeMap<String, Expr>>`.
pub fn solve_system(
    eqs: &[Expr],
    vars: &[String],
    assump: &Assumptions,
) -> CasResult<Vec<BTreeMap<String, Expr>>> {
    let n = vars.len();
    if n == 0 || eqs.is_empty() {
        return Ok(Vec::new());
    }
    let diffs: Vec<Expr> = eqs
        .iter()
        .map(|e| match e {
            Expr::Eq(l, r) => expand(&Expr::sub((**l).clone(), (**r).clone())),
            other => expand(other),
        })
        .collect();

    // 1. Fast exact linear system path: `A * x = b`
    if diffs.len() == n
        && let Some((a_mat, b_vec)) = extract_linear_system(&diffs, vars)
    {
        let sol_vec = solve_linear_system(&a_mat, &b_vec)?;
        let mut sol_map = BTreeMap::new();
        for (v, val) in vars.iter().zip(sol_vec) {
            sol_map.insert(v.clone(), simplify(&val, assump));
        }
        return Ok(vec![sol_map]);
    }

    // 2. Nonlinear polynomial system via sequential elimination (handles `x+y=5, x*y=6`, `x^2+y^2=25, x-y=1`, etc.)
    solve_system_elim(&diffs, vars, assump, 0)
}

fn extract_linear_system(diffs: &[Expr], vars: &[String]) -> Option<(Vec<Vec<Expr>>, Vec<Expr>)> {
    let n = vars.len();
    let mut a = vec![vec![Expr::zero(); n]; n];
    let mut b = vec![Expr::zero(); n];

    for (r_idx, eq) in diffs.iter().enumerate() {
        for term in eq.add_terms() {
            let mut matched_var: Option<usize> = None;
            let mut coeff = Expr::zero();
            for (c_idx, v) in vars.iter().enumerate() {
                if term.contains_var(v) {
                    if matched_var.is_some() {
                        // Cross term `x*y` -> nonlinear!
                        return None;
                    }
                    let (indep, dep) = term.split_independent(v);
                    if dep != Expr::Sym(v.clone()) {
                        // Higher power `x^2` or transcendental -> nonlinear!
                        return None;
                    }
                    matched_var = Some(c_idx);
                    coeff = indep;
                }
            }
            if let Some(ci) = matched_var {
                a[r_idx][ci] = Expr::add(a[r_idx][ci].clone(), coeff);
            } else {
                // Move constant term to RHS: A*x + c = 0 => A*x = -c
                b[r_idx] = Expr::sub(b[r_idx].clone(), term);
            }
        }
    }
    Some((a, b))
}

fn solve_system_elim(
    diffs: &[Expr],
    vars: &[String],
    assump: &Assumptions,
    depth: usize,
) -> CasResult<Vec<BTreeMap<String, Expr>>> {
    if depth > 6 {
        return Err(CasError::Unsupported(
            "System solver elimination depth exceeded".to_owned(),
        ));
    }
    if vars.len() == 1 {
        let v = &vars[0];
        let roots = solve(&diffs[0], v, assump)?;
        let mut out = Vec::new();
        for r in roots {
            // Check remaining equations if overdetermined
            let ok = diffs[1..].iter().all(|e| {
                let val = simplify(&subst_var(e, v, r.clone()), assump);
                val.is_exact_zero()
                    || (val.free_symbols().is_empty()
                        && eval_c64(&val).is_some_and(|c| c.norm() < 1e-9))
            });
            if ok {
                let mut m = BTreeMap::new();
                m.insert(v.clone(), r);
                out.push(m);
            }
        }
        return Ok(out);
    }

    // Find an equation that is linear (or solvable directly) in one of the variables
    for (eq_idx, eq) in diffs.iter().enumerate() {
        for (var_idx, v) in vars.iter().enumerate() {
            if let Some((a, b)) = eq.as_linear(v)
                && !a.is_exact_zero()
            {
                // Solve for `v = -b / a`
                let v_expr = simplify(&cancel(&Expr::div(Expr::neg(b), a)), assump);
                let mut rem_vars = vars.to_vec();
                rem_vars.remove(var_idx);
                let mut rem_eqs = Vec::with_capacity(diffs.len() - 1);
                for (i, other_eq) in diffs.iter().enumerate() {
                    if i == eq_idx {
                        continue;
                    }
                    rem_eqs.push(expand(&subst_var(other_eq, v, v_expr.clone())));
                }
                let sub_sols = solve_system_elim(&rem_eqs, &rem_vars, assump, depth + 1)?;
                let mut full_sols = Vec::new();
                for mut sol in sub_sols {
                    let v_val = simplify(&substitute(&v_expr, &sol), assump);
                    if !assump.is_empty()
                        && !root_satisfies_assumptions(&v_val, v, assump, &BTreeMap::new())
                    {
                        continue;
                    }
                    sol.insert(v.clone(), v_val);
                    full_sols.push(sol);
                }
                return Ok(full_sols);
            }
        }
    }

    // Fallback: if an equation only involves 1 variable directly, solve it first
    for (eq_idx, eq) in diffs.iter().enumerate() {
        let present: Vec<usize> = vars
            .iter()
            .enumerate()
            .filter(|(_, v)| eq.contains_var(v))
            .map(|(i, _)| i)
            .collect();
        if present.len() == 1 {
            let var_idx = present[0];
            let v = &vars[var_idx];
            let roots = solve(eq, v, assump)?;
            let mut rem_vars = vars.to_vec();
            rem_vars.remove(var_idx);
            let mut full_sols = Vec::new();
            for r in roots {
                let mut rem_eqs = Vec::new();
                for (i, other_eq) in diffs.iter().enumerate() {
                    if i != eq_idx {
                        rem_eqs.push(expand(&subst_var(other_eq, v, r.clone())));
                    }
                }
                if let Ok(sub_sols) = solve_system_elim(&rem_eqs, &rem_vars, assump, depth + 1) {
                    for mut sol in sub_sols {
                        sol.insert(v.clone(), r.clone());
                        full_sols.push(sol);
                    }
                }
            }
            return Ok(full_sols);
        }
    }

    Err(CasError::Unsupported(
        "Could not symbolically eliminate nonlinear system".to_owned(),
    ))
}
