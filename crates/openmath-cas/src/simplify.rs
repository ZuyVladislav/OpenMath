use std::collections::BTreeMap;

use num_traits::Signed;

use crate::error::{CasError, CasLimits, CasResult};
use crate::expr::{Assumptions, Cond, ConstKind, Expr, FuncKind};
use crate::poly::cancel;
use crate::rational::{BigDec, Rat, format_sig_digits};

/// Substitute symbols according to `map` throughout `expr`.
pub fn substitute(expr: &Expr, map: &BTreeMap<String, Expr>) -> Expr {
    if map.is_empty() {
        return expr.clone();
    }
    match expr {
        Expr::Sym(s) => map.get(s).cloned().unwrap_or_else(|| expr.clone()),
        Expr::Num(_) | Expr::Float(_) | Expr::Const(_) => expr.clone(),
        Expr::Add(terms) => Expr::add_many(terms.iter().map(|t| substitute(t, map)).collect()),
        Expr::Mul(facs) => Expr::mul_many(facs.iter().map(|f| substitute(f, map)).collect()),
        Expr::Pow(b, e) => Expr::pow(substitute(b, map), substitute(e, map)),
        Expr::Func(k, args) => Expr::func(
            k.clone(),
            args.iter().map(|a| substitute(a, map)).collect(),
        ),
        Expr::Derivative(e, v, ord) => {
            if map.contains_key(v) {
                expr.clone()
            } else {
                Expr::Derivative(Box::new(substitute(e, map)), v.clone(), *ord)
            }
        }
        Expr::Integral(e, v, bounds) => {
            let mut inner_map = map.clone();
            inner_map.remove(v);
            let new_e = substitute(e, &inner_map);
            let new_b = bounds
                .as_ref()
                .map(|(lo, hi)| (Box::new(substitute(lo, map)), Box::new(substitute(hi, map))));
            Expr::Integral(Box::new(new_e), v.clone(), new_b)
        }
        Expr::Sum(e, v, lo, hi) => {
            let mut inner_map = map.clone();
            inner_map.remove(v);
            Expr::Sum(
                Box::new(substitute(e, &inner_map)),
                v.clone(),
                Box::new(substitute(lo, map)),
                Box::new(substitute(hi, map)),
            )
        }
        Expr::Limit(e, v, pt, dir) => {
            let mut inner_map = map.clone();
            inner_map.remove(v);
            Expr::Limit(
                Box::new(substitute(e, &inner_map)),
                v.clone(),
                Box::new(substitute(pt, map)),
                *dir,
            )
        }
        Expr::Piecewise(bs) => Expr::Piecewise(
            bs.iter()
                .map(|(v, c)| (substitute(v, map), substitute_cond(c, map)))
                .collect(),
        ),
        Expr::Eq(a, b) => Expr::Eq(Box::new(substitute(a, map)), Box::new(substitute(b, map))),
        Expr::Matrix(rows) => Expr::Matrix(
            rows.iter()
                .map(|r| r.iter().map(|el| substitute(el, map)).collect())
                .collect(),
        ),
        Expr::List(items) => Expr::List(items.iter().map(|el| substitute(el, map)).collect()),
    }
}

fn substitute_cond(cond: &Cond, map: &BTreeMap<String, Expr>) -> Cond {
    match cond {
        Cond::True | Cond::False => cond.clone(),
        Cond::Cmp(a, op, b) => Cond::Cmp(
            Box::new(substitute(a, map)),
            *op,
            Box::new(substitute(b, map)),
        ),
        Cond::And(v) => Cond::And(v.iter().map(|c| substitute_cond(c, map)).collect()),
        Cond::Or(v) => Cond::Or(v.iter().map(|c| substitute_cond(c, map)).collect()),
    }
}

/// Replace every structural occurrence of `pattern` with `replacement` in `expr`.
pub fn replace_subexpr(expr: &Expr, pattern: &Expr, replacement: &Expr) -> Expr {
    if expr == pattern {
        return replacement.clone();
    }
    match expr {
        Expr::Add(v) => Expr::add_many(
            v.iter()
                .map(|t| replace_subexpr(t, pattern, replacement))
                .collect(),
        ),
        Expr::Mul(v) => Expr::mul_many(
            v.iter()
                .map(|f| replace_subexpr(f, pattern, replacement))
                .collect(),
        ),
        Expr::Pow(b, e) => Expr::pow(
            replace_subexpr(b, pattern, replacement),
            replace_subexpr(e, pattern, replacement),
        ),
        Expr::Func(k, args) => Expr::func(
            k.clone(),
            args.iter()
                .map(|a| replace_subexpr(a, pattern, replacement))
                .collect(),
        ),
        Expr::Eq(a, b) => Expr::Eq(
            Box::new(replace_subexpr(a, pattern, replacement)),
            Box::new(replace_subexpr(b, pattern, replacement)),
        ),
        _ => expr.clone(),
    }
}

/// Substitute a single variable `var -> val`.
pub fn subst_var(expr: &Expr, var: &str, val: Expr) -> Expr {
    let mut m = BTreeMap::new();
    m.insert(var.to_owned(), val);
    substitute(expr, &m)
}

/// Safe polynomial/algebraic expansion with DoS degree and term-count limits.
pub fn expand(expr: &Expr) -> Expr {
    expand_checked(expr, &CasLimits::default()).unwrap_or_else(|_| expr.clone())
}

pub fn expand_checked(expr: &Expr, limits: &CasLimits) -> CasResult<Expr> {
    match expr {
        Expr::Num(_) | Expr::Float(_) | Expr::Const(_) | Expr::Sym(_) => Ok(expr.clone()),
        Expr::Add(terms) => {
            let mut out = Vec::with_capacity(terms.len());
            for t in terms {
                out.push(expand_checked(t, limits)?);
            }
            Ok(Expr::add_many(out))
        }
        Expr::Pow(base, exp) => {
            let eb = expand_checked(base, limits)?;
            let ee = expand_checked(exp, limits)?;
            if let Some(k) = ee.as_i64()
                && k >= 2
            {
                if (k as usize) > limits.max_expand_degree {
                    return Err(CasError::LimitExceeded(format!(
                        "Expand degree {k} exceeds limit {}",
                        limits.max_expand_degree
                    )));
                }
                if matches!(eb, Expr::Add(_)) {
                    let mut acc = Expr::one();
                    let mut cur = eb;
                    let mut p = k as u64;
                    while p > 0 {
                        if p & 1 == 1 {
                            acc = distribute_mul(&acc, &cur, limits)?;
                        }
                        p >>= 1;
                        if p > 0 {
                            cur = distribute_mul(&cur, &cur, limits)?;
                        }
                    }
                    return Ok(acc);
                }
            }
            Ok(Expr::pow(eb, ee))
        }
        Expr::Mul(factors) => {
            let mut acc = Expr::one();
            for f in factors {
                let ef = expand_checked(f, limits)?;
                acc = distribute_mul(&acc, &ef, limits)?;
            }
            Ok(acc)
        }
        Expr::Func(k, args) => {
            let mut new_args = Vec::with_capacity(args.len());
            for a in args {
                new_args.push(expand_checked(a, limits)?);
            }
            Ok(Expr::func(k.clone(), new_args))
        }
        Expr::Eq(a, b) => Ok(Expr::Eq(
            Box::new(expand_checked(a, limits)?),
            Box::new(expand_checked(b, limits)?),
        )),
        Expr::Matrix(rows) => {
            let mut out = Vec::with_capacity(rows.len());
            for r in rows {
                let mut nr = Vec::with_capacity(r.len());
                for el in r {
                    nr.push(expand_checked(el, limits)?);
                }
                out.push(nr);
            }
            Ok(Expr::Matrix(out))
        }
        Expr::List(items) => {
            let mut out = Vec::with_capacity(items.len());
            for el in items {
                out.push(expand_checked(el, limits)?);
            }
            Ok(Expr::List(out))
        }
        other => Ok(other.clone()),
    }
}

fn distribute_mul(a: &Expr, b: &Expr, limits: &CasLimits) -> CasResult<Expr> {
    let a_terms = a.add_terms();
    let b_terms = b.add_terms();
    if a_terms.len() == 1 && b_terms.len() == 1 {
        return Ok(Expr::mul(a.clone(), b.clone()));
    }
    if a_terms.len().saturating_mul(b_terms.len()) > limits.max_expand_terms {
        return Err(CasError::LimitExceeded(format!(
            "Expanded term count {} exceeds limit {}",
            a_terms.len() * b_terms.len(),
            limits.max_expand_terms
        )));
    }
    let mut prods = Vec::with_capacity(a_terms.len() * b_terms.len());
    for at in &a_terms {
        for bt in &b_terms {
            prods.push(Expr::mul(at.clone(), bt.clone()));
        }
    }
    Ok(Expr::add_many(prods))
}

/// Apply symbolic assumptions bottom-up (e.g. `sqrt(x^2) -> x` for `x > 0`, `sin(n*pi) -> 0` for integer `n`).
pub fn apply_assumptions(expr: &Expr, assump: &Assumptions) -> Expr {
    match expr {
        Expr::Num(_) | Expr::Float(_) | Expr::Const(_) | Expr::Sym(_) => expr.clone(),
        Expr::Add(terms) => Expr::add_many(terms.iter().map(|t| apply_assumptions(t, assump)).collect()),
        Expr::Mul(facs) => Expr::mul_many(facs.iter().map(|f| apply_assumptions(f, assump)).collect()),
        Expr::Pow(base, exp) => {
            let b = apply_assumptions(base, assump);
            let e = apply_assumptions(exp, assump);

            // Handle sqrt(u^2) or (u^(2*k))^(1/2)
            if let Expr::Num(re) = &e
                && *re == Rat::from_ratio(1, 2).unwrap()
                && let Some(res) = simplify_sqrt_with_assumptions(&b, assump)
            {
                return res;
            }

            // Abs(u)^(2*k) -> u^(2*k) when u is real
            if let Expr::Func(FuncKind::Abs, ref args) = b
                && args.len() == 1
                && let Some(k) = e.as_i64()
                && k % 2 == 0
                && assump.is_real(&args[0])
            {
                return Expr::pow(args[0].clone(), Expr::int(k));
            }

            // (a^p)^q -> a^(p*q) when a > 0 and p, q real
            if let Expr::Pow(inner_b, inner_e) = &b
                && assump.is_positive(inner_b)
                && assump.is_real(inner_e)
                && assump.is_real(&e)
            {
                return Expr::pow((**inner_b).clone(), Expr::mul((**inner_e).clone(), e));
            }

            Expr::pow(b, e)
        }
        Expr::Func(kind, args) => {
            let new_args: Vec<Expr> = args.iter().map(|a| apply_assumptions(a, assump)).collect();
            match (kind, new_args.as_slice()) {
                (FuncKind::Abs, [a]) => {
                    if assump.is_nonnegative(a) {
                        return a.clone();
                    }
                    if assump.is_negative(a) {
                        return Expr::neg(a.clone());
                    }
                    Expr::abs(a.clone())
                }
                (FuncKind::Sign, [a]) => {
                    if assump.is_positive(a) {
                        return Expr::one();
                    }
                    if assump.is_negative(a) {
                        return Expr::neg_one();
                    }
                    Expr::func(FuncKind::Sign, new_args)
                }
                (FuncKind::Ln, [Expr::Func(FuncKind::Exp, inner)]) if inner.len() == 1 => {
                    if assump.is_real(&inner[0]) {
                        return inner[0].clone();
                    }
                    Expr::ln(Expr::exp(inner[0].clone()))
                }
                (FuncKind::Ln, [Expr::Pow(b, e)]) if assump.is_positive(b) && assump.is_real(e) => {
                    Expr::mul((**e).clone(), Expr::ln((**b).clone()))
                }
                (FuncKind::Sin, [a]) => {
                    if is_integer_multiple_of_pi(a, assump) {
                        return Expr::zero();
                    }
                    Expr::func(FuncKind::Sin, new_args)
                }
                (FuncKind::Cos, [a]) => {
                    if let Some(mult) = integer_multiple_of_pi_factor(a, assump) {
                        if assump.is_even(&mult) {
                            return Expr::one();
                        }
                        if assump.is_odd(&mult) {
                            return Expr::neg_one();
                        }
                        return Expr::pow(Expr::neg_one(), mult);
                    }
                    Expr::func(FuncKind::Cos, new_args)
                }
                (FuncKind::Tan, [a]) => {
                    if is_integer_multiple_of_pi(a, assump) {
                        return Expr::zero();
                    }
                    Expr::func(FuncKind::Tan, new_args)
                }
                (FuncKind::Heaviside, [a]) => {
                    if assump.is_positive(a) {
                        return Expr::one();
                    }
                    if assump.is_negative(a) {
                        return Expr::zero();
                    }
                    Expr::func(FuncKind::Heaviside, new_args)
                }
                _ => Expr::func(kind.clone(), new_args),
            }
        }
        Expr::Eq(a, b) => Expr::Eq(
            Box::new(apply_assumptions(a, assump)),
            Box::new(apply_assumptions(b, assump)),
        ),
        Expr::Matrix(rows) => Expr::Matrix(
            rows.iter()
                .map(|r| r.iter().map(|el| apply_assumptions(el, assump)).collect())
                .collect(),
        ),
        Expr::List(items) => Expr::List(items.iter().map(|el| apply_assumptions(el, assump)).collect()),
        other => other.clone(),
    }
}

fn simplify_sqrt_with_assumptions(arg: &Expr, assump: &Assumptions) -> Option<Expr> {
    match arg {
        Expr::Pow(u, e) => {
            if let Some(k) = e.as_i64()
                && k > 0
                && k % 2 == 0
            {
                let half = k / 2;
                let u_half = Expr::pow((**u).clone(), Expr::int(half));
                if assump.is_nonnegative(&u_half) {
                    return Some(u_half);
                }
                if assump.is_negative(&u_half) {
                    return Some(Expr::neg(u_half));
                }
                if assump.is_real(u) {
                    return Some(if half % 2 == 0 {
                        u_half
                    } else {
                        Expr::abs(u_half)
                    });
                }
            }
            None
        }
        Expr::Mul(facs) => {
            // Pull out positive constants and even powers of assumed real/positive factors
            let mut out = Vec::new();
            let mut rem = Vec::new();
            let mut changed = false;
            for f in facs {
                if let Expr::Num(r) = f
                    && r.is_positive()
                {
                    out.push(Expr::sqrt(f.clone()));
                    changed = true;
                } else if let Some(sf) = simplify_sqrt_with_assumptions(f, assump) {
                    out.push(sf);
                    changed = true;
                } else {
                    rem.push(f.clone());
                }
            }
            if changed {
                if !rem.is_empty() {
                    out.push(Expr::sqrt(Expr::mul_many(rem)));
                }
                return Some(Expr::mul_many(out));
            }
            None
        }
        _ => None,
    }
}

fn integer_multiple_of_pi_factor(arg: &Expr, assump: &Assumptions) -> Option<Expr> {
    if *arg == Expr::pi() {
        return Some(Expr::one());
    }
    if let Expr::Mul(fs) = arg {
        let mut has_pi = false;
        let mut rest = Vec::new();
        for f in fs {
            if *f == Expr::pi() && !has_pi {
                has_pi = true;
            } else {
                rest.push(f.clone());
            }
        }
        if has_pi {
            let coeff = Expr::mul_many(rest);
            if assump.is_integer(&coeff) {
                return Some(coeff);
            }
        }
    }
    None
}

fn is_integer_multiple_of_pi(arg: &Expr, assump: &Assumptions) -> bool {
    integer_multiple_of_pi_factor(arg, assump).is_some()
}

/// Apply standard trigonometric and hyperbolic identities (`sin^2+cos^2=1`, `cosh^2-sinh^2=1`, etc.).
pub fn trig_simplify(expr: &Expr) -> Expr {
    match expr {
        Expr::Num(_) | Expr::Float(_) | Expr::Const(_) | Expr::Sym(_) => expr.clone(),
        Expr::Pow(b, e) => Expr::pow(trig_simplify(b), trig_simplify(e)),
        Expr::Func(k, args) => Expr::func(k.clone(), args.iter().map(trig_simplify).collect()),
        Expr::Mul(facs) => {
            let simp: Vec<Expr> = facs.iter().map(trig_simplify).collect();
            let mut cur = Expr::mul_many(simp);
            // Simplify tan(u)*cos(u) -> sin(u), cot(u)*sin(u) -> cos(u), sin(u)/cos(u) -> tan(u) if simpler
            cur = simplify_trig_product(&cur);
            cur
        }
        Expr::Add(terms) => {
            let simp: Vec<Expr> = terms.iter().map(trig_simplify).collect();
            simplify_trig_sum(&Expr::add_many(simp))
        }
        Expr::Eq(a, b) => Expr::Eq(Box::new(trig_simplify(a)), Box::new(trig_simplify(b))),
        Expr::Matrix(rows) => Expr::Matrix(
            rows.iter()
                .map(|r| r.iter().map(trig_simplify).collect())
                .collect(),
        ),
        Expr::List(items) => Expr::List(items.iter().map(trig_simplify).collect()),
        other => other.clone(),
    }
}

fn simplify_trig_product(expr: &Expr) -> Expr {
    let Expr::Mul(facs) = expr else {
        return expr.clone();
    };
    let mut out = facs.clone();
    // Replace tan(u) with sin(u)/cos(u) ONLY if cos(u) is also present, then simplify
    let mut changed = false;
    for i in 0..out.len() {
        if let Expr::Func(FuncKind::Tan, ref a) = out[i]
            && a.len() == 1
        {
            let u = &a[0];
            if out.iter().any(|f| matches!(f, Expr::Func(FuncKind::Cos, ca) if ca.len() == 1 && ca[0] == *u)) {
                out[i] = Expr::div(
                    Expr::func(FuncKind::Sin, vec![u.clone()]),
                    Expr::func(FuncKind::Cos, vec![u.clone()]),
                );
                changed = true;
            }
        }
        if let Expr::Func(FuncKind::Cot, ref a) = out[i]
            && a.len() == 1
        {
            let u = &a[0];
            if out.iter().any(|f| matches!(f, Expr::Func(FuncKind::Sin, sa) if sa.len() == 1 && sa[0] == *u)) {
                out[i] = Expr::div(
                    Expr::func(FuncKind::Cos, vec![u.clone()]),
                    Expr::func(FuncKind::Sin, vec![u.clone()]),
                );
                changed = true;
            }
        }
    }
    if changed {
        Expr::mul_many(out)
    } else {
        expr.clone()
    }
}

fn simplify_trig_sum(expr: &Expr) -> Expr {
    let Expr::Add(terms) = expr else {
        return expr.clone();
    };
    let mut cur_terms = terms.clone();
    // 1. Scan for `c * sin(u)^2 + c * cos(u)^2 -> c` and `c * cosh(u)^2 - c * sinh(u)^2 -> c`
    let mut changed = true;
    while changed {
        changed = false;
        'outer: for i in 0..cur_terms.len() {
            if let Some((u, rest_i, kind_i)) = extract_trig_sq(&cur_terms[i]) {
                for j in (i + 1)..cur_terms.len() {
                    if let Some((v, rest_j, kind_j)) = extract_trig_sq(&cur_terms[j])
                        && u == v
                    {
                        // sin^2(u) + cos^2(u) == 1
                        if ((kind_i == FuncKind::Sin && kind_j == FuncKind::Cos)
                            || (kind_i == FuncKind::Cos && kind_j == FuncKind::Sin))
                            && rest_i == rest_j
                        {
                            cur_terms.remove(j);
                            cur_terms[i] = rest_i;
                            changed = true;
                            break 'outer;
                        }
                        // cosh^2(u) - sinh^2(u) == 1
                        if kind_i == FuncKind::Cosh
                            && kind_j == FuncKind::Sinh
                            && rest_i == Expr::neg(rest_j.clone())
                        {
                            cur_terms.remove(j);
                            cur_terms[i] = rest_i;
                            changed = true;
                            break 'outer;
                        }
                        if kind_i == FuncKind::Sinh
                            && kind_j == FuncKind::Cosh
                            && rest_j == Expr::neg(rest_i.clone())
                        {
                            cur_terms.remove(j);
                            cur_terms[i] = rest_j;
                            changed = true;
                            break 'outer;
                        }
                    }
                }
                // Check `c - c * sin(u)^2 -> c * cos(u)^2` and `c - c * cos(u)^2 -> c * sin(u)^2`
                for j in 0..cur_terms.len() {
                    if i == j {
                        continue;
                    }
                    if kind_i == FuncKind::Sin && cur_terms[j] == Expr::neg(rest_i.clone()) {
                        let repl = Expr::mul(
                            cur_terms[j].clone(),
                            Expr::pow(Expr::func(FuncKind::Cos, vec![u.clone()]), Expr::int(2)),
                        );
                        let (lo, hi) = if i < j { (i, j) } else { (j, i) };
                        cur_terms.remove(hi);
                        cur_terms[lo] = repl;
                        changed = true;
                        break 'outer;
                    }
                    if kind_i == FuncKind::Cos && cur_terms[j] == Expr::neg(rest_i.clone()) {
                        let repl = Expr::mul(
                            cur_terms[j].clone(),
                            Expr::pow(Expr::func(FuncKind::Sin, vec![u.clone()]), Expr::int(2)),
                        );
                        let (lo, hi) = if i < j { (i, j) } else { (j, i) };
                        cur_terms.remove(hi);
                        cur_terms[lo] = repl;
                        changed = true;
                        break 'outer;
                    }
                    // 1 + sinh(u)^2 -> cosh(u)^2
                    if kind_i == FuncKind::Sinh && cur_terms[j] == rest_i {
                        let repl = Expr::mul(
                            rest_i.clone(),
                            Expr::pow(Expr::func(FuncKind::Cosh, vec![u.clone()]), Expr::int(2)),
                        );
                        let (lo, hi) = if i < j { (i, j) } else { (j, i) };
                        cur_terms.remove(hi);
                        cur_terms[lo] = repl;
                        changed = true;
                        break 'outer;
                    }
                    // cosh(u)^2 - 1 -> sinh(u)^2
                    if kind_i == FuncKind::Cosh && cur_terms[j] == Expr::neg(rest_i.clone()) {
                        let repl = Expr::mul(
                            rest_i.clone(),
                            Expr::pow(Expr::func(FuncKind::Sinh, vec![u.clone()]), Expr::int(2)),
                        );
                        let (lo, hi) = if i < j { (i, j) } else { (j, i) };
                        cur_terms.remove(hi);
                        cur_terms[lo] = repl;
                        changed = true;
                        break 'outer;
                    }
                }
            }
        }
    }
    Expr::add_many(cur_terms)
}

fn extract_trig_sq(term: &Expr) -> Option<(Expr, Expr, FuncKind)> {
    let facs = term.mul_factors();
    for (idx, f) in facs.iter().enumerate() {
        if let Expr::Pow(b, e) = f
            && e.as_i64() == Some(2)
            && let Expr::Func(kind, args) = b.as_ref()
            && args.len() == 1
            && matches!(kind, FuncKind::Sin | FuncKind::Cos | FuncKind::Sinh | FuncKind::Cosh)
        {
            let mut rest = facs.clone();
            rest.remove(idx);
            return Some((args[0].clone(), Expr::mul_many(rest), kind.clone()));
        }
    }
    None
}

/// Full engineering symbolic simplification with `Assumptions` and cost-guarded rewrites.
pub fn simplify(expr: &Expr, assump: &Assumptions) -> Expr {
    match expr {
        Expr::Matrix(rows) => {
            return Expr::Matrix(
                rows.iter()
                    .map(|r| r.iter().map(|el| simplify(el, assump)).collect())
                    .collect(),
            );
        }
        Expr::List(items) => {
            return Expr::List(items.iter().map(|el| simplify(el, assump)).collect());
        }
        Expr::Eq(a, b) => {
            return Expr::Eq(
                Box::new(simplify(a, assump)),
                Box::new(simplify(b, assump)),
            );
        }
        _ => {}
    }

    let mut best = apply_assumptions(expr, assump);
    best = trig_simplify(&best);

    // Try cancel on fractions or sums containing fractions
    let has_div = expr_has_negative_power(&best);
    if has_div {
        let cand_cancel = apply_assumptions(&trig_simplify(&cancel(&best)), assump);
        if cand_cancel.cost() <= best.cost() + 2 {
            best = cand_cancel;
        }
    }

    // Try expand -> trig_simplify -> assumptions if it collapses terms (e.g. `(sin(x)+cos(x))^2 - 2*sin(x)*cos(x) -> 1`)
    if best.node_count() <= 80 {
        let cand_exp = apply_assumptions(&trig_simplify(&expand(&best)), assump);
        if cand_exp.cost() < best.cost() {
            best = cand_exp;
        }
    }

    // Simplify rational logs: `ln(a) + ln(b)` / `ln(a) - ln(b)` for positive integer arguments
    let cand_log = simplify_logs(&best);
    if cand_log.cost() < best.cost() {
        best = cand_log;
    }

    // One more pass of assumptions & trig identities
    let final_pass = trig_simplify(&apply_assumptions(&best, assump));
    if final_pass.cost() <= best.cost() {
        best = final_pass;
    }

    best
}

fn expr_has_negative_power(expr: &Expr) -> bool {
    match expr {
        Expr::Pow(_, e) => matches!(e.as_ref(), Expr::Num(r) if r.is_negative()),
        Expr::Add(v) | Expr::Mul(v) => v.iter().any(expr_has_negative_power),
        Expr::Func(_, args) => args.iter().any(expr_has_negative_power),
        _ => false,
    }
}

fn simplify_logs(expr: &Expr) -> Expr {
    match expr {
        Expr::Add(terms) => {
            let mut log_prod = Rat::one();
            let mut has_rat_log = false;
            let mut other = Vec::new();
            for t in terms {
                let (c, rest) = t.split_coeff();
                if let Expr::Func(FuncKind::Ln, ref args) = rest
                    && args.len() == 1
                    && let Expr::Num(ref r) = args[0]
                    && r.is_positive()
                    && let Some(k) = c.to_i64()
                    && k.abs() <= 10
                    && let Ok(rk) = r.checked_pow(k, &CasLimits::default())
                {
                    log_prod = log_prod * rk;
                    has_rat_log = true;
                    continue;
                }
                other.push(simplify_logs(t));
            }
            if has_rat_log {
                if !log_prod.is_one() {
                    other.push(Expr::ln(Expr::Num(log_prod)));
                }
                Expr::add_many(other)
            } else {
                expr.clone()
            }
        }
        _ => expr.clone(),
    }
}

/// Rewrite expression in terms of target family: `exp`, `sin`, `cos`, `tan`, `ln`/`log`, `sinh`, `cosh`, `trig`/`sincos`, `hyperbolic`.
pub fn rewrite(expr: &Expr, target: &str) -> CasResult<Expr> {
    if let Expr::Matrix(rows) = expr {
        let mut out = Vec::with_capacity(rows.len());
        for r in rows {
            let mut nr = Vec::with_capacity(r.len());
            for el in r {
                nr.push(rewrite(el, target)?);
            }
            out.push(nr);
        }
        return Ok(Expr::Matrix(out));
    }
    let tgt = target.trim().to_ascii_lowercase();
    match tgt.as_str() {
        "exp" | "sin" | "cos" | "tan" | "ln" | "log" | "sinh" | "cosh" | "sincos" | "trig"
        | "hyperbolic" => Ok(rewrite_rec(expr, &tgt)),
        _ => Err(CasError::InvalidInput(format!(
            "Unsupported rewrite target '{target}'. Use exp, sin, cos, tan, ln, sinh, cosh, trig, or hyperbolic."
        ))),
    }
}

fn rewrite_rec(expr: &Expr, tgt: &str) -> Expr {
    match expr {
        Expr::Add(v) => Expr::add_many(v.iter().map(|t| rewrite_rec(t, tgt)).collect()),
        Expr::Mul(v) => Expr::mul_many(v.iter().map(|f| rewrite_rec(f, tgt)).collect()),
        Expr::Pow(b, e) => {
            // Special clean cases: `sin(x)^2 -> rewrite(cos)` = `1 - cos(x)^2`, `cos(x)^2 -> rewrite(sin)` = `1 - sin(x)^2`
            if e.as_i64() == Some(2) {
                if tgt == "cos"
                    && let Expr::Func(FuncKind::Sin, ref args) = **b
                    && args.len() == 1
                {
                    let u = rewrite_rec(&args[0], tgt);
                    return Expr::sub(
                        Expr::one(),
                        Expr::pow(Expr::func(FuncKind::Cos, vec![u]), Expr::int(2)),
                    );
                }
                if tgt == "sin"
                    && let Expr::Func(FuncKind::Cos, ref args) = **b
                    && args.len() == 1
                {
                    let u = rewrite_rec(&args[0], tgt);
                    return Expr::sub(
                        Expr::one(),
                        Expr::pow(Expr::func(FuncKind::Sin, vec![u]), Expr::int(2)),
                    );
                }
            }
            Expr::pow(rewrite_rec(b, tgt), rewrite_rec(e, tgt))
        }
        Expr::Func(kind, args) => {
            let r_args: Vec<Expr> = args.iter().map(|a| rewrite_rec(a, tgt)).collect();
            let Some(u) = r_args.first().cloned() else {
                return Expr::func(kind.clone(), r_args);
            };
            let i_u = Expr::mul(Expr::i_unit(), u.clone());
            let neg_i_u = Expr::neg(i_u.clone());
            match tgt {
                "exp" => match kind {
                    FuncKind::Sin => Expr::div(
                        Expr::sub(Expr::exp(i_u), Expr::exp(neg_i_u)),
                        Expr::mul(Expr::int(2), Expr::i_unit()),
                    ),
                    FuncKind::Cos => Expr::div(
                        Expr::add(Expr::exp(i_u), Expr::exp(neg_i_u)),
                        Expr::int(2),
                    ),
                    FuncKind::Tan => Expr::div(
                        Expr::sub(Expr::exp(i_u.clone()), Expr::exp(neg_i_u.clone())),
                        Expr::mul(
                            Expr::i_unit(),
                            Expr::add(Expr::exp(i_u), Expr::exp(neg_i_u)),
                        ),
                    ),
                    FuncKind::Sinh => Expr::div(
                        Expr::sub(Expr::exp(u.clone()), Expr::exp(Expr::neg(u))),
                        Expr::int(2),
                    ),
                    FuncKind::Cosh => Expr::div(
                        Expr::add(Expr::exp(u.clone()), Expr::exp(Expr::neg(u))),
                        Expr::int(2),
                    ),
                    FuncKind::Tanh => Expr::div(
                        Expr::sub(Expr::exp(u.clone()), Expr::exp(Expr::neg(u.clone()))),
                        Expr::add(Expr::exp(u.clone()), Expr::exp(Expr::neg(u))),
                    ),
                    _ => Expr::func(kind.clone(), r_args),
                },
                "sin" => match kind {
                    FuncKind::Cos => Expr::func(
                        FuncKind::Sin,
                        vec![Expr::add(u, Expr::div(Expr::pi(), Expr::int(2)))],
                    ),
                    FuncKind::Tan => Expr::div(
                        Expr::mul(
                            Expr::int(2),
                            Expr::pow(Expr::func(FuncKind::Sin, vec![u.clone()]), Expr::int(2)),
                        ),
                        Expr::func(FuncKind::Sin, vec![Expr::mul(Expr::int(2), u)]),
                    ),
                    FuncKind::Csc => Expr::div(Expr::one(), Expr::func(FuncKind::Sin, vec![u])),
                    _ => Expr::func(kind.clone(), r_args),
                },
                "cos" => match kind {
                    FuncKind::Sin => Expr::func(
                        FuncKind::Cos,
                        vec![Expr::sub(u, Expr::div(Expr::pi(), Expr::int(2)))],
                    ),
                    FuncKind::Sec => Expr::div(Expr::one(), Expr::func(FuncKind::Cos, vec![u])),
                    FuncKind::Exp => {
                        if let Some(real_part) = extract_pure_imag(&u) {
                            Expr::add(
                                Expr::func(FuncKind::Cos, vec![real_part.clone()]),
                                Expr::mul(
                                    Expr::i_unit(),
                                    Expr::func(FuncKind::Sin, vec![real_part]),
                                ),
                            )
                        } else {
                            Expr::exp(u)
                        }
                    }
                    _ => Expr::func(kind.clone(), r_args),
                },
                "tan" => match kind {
                    FuncKind::Sin => {
                        let t = Expr::func(FuncKind::Tan, vec![Expr::div(u, Expr::int(2))]);
                        Expr::div(
                            Expr::mul(Expr::int(2), t.clone()),
                            Expr::add(Expr::one(), Expr::pow(t, Expr::int(2))),
                        )
                    }
                    FuncKind::Cos => {
                        let t = Expr::func(FuncKind::Tan, vec![Expr::div(u, Expr::int(2))]);
                        let t2 = Expr::pow(t, Expr::int(2));
                        Expr::div(Expr::sub(Expr::one(), t2.clone()), Expr::add(Expr::one(), t2))
                    }
                    FuncKind::Cot => Expr::div(Expr::one(), Expr::func(FuncKind::Tan, vec![u])),
                    _ => Expr::func(kind.clone(), r_args),
                },
                "trig" | "sincos" => match kind {
                    FuncKind::Tan => Expr::div(
                        Expr::func(FuncKind::Sin, vec![u.clone()]),
                        Expr::func(FuncKind::Cos, vec![u]),
                    ),
                    FuncKind::Cot => Expr::div(
                        Expr::func(FuncKind::Cos, vec![u.clone()]),
                        Expr::func(FuncKind::Sin, vec![u]),
                    ),
                    FuncKind::Sec => Expr::div(Expr::one(), Expr::func(FuncKind::Cos, vec![u])),
                    FuncKind::Csc => Expr::div(Expr::one(), Expr::func(FuncKind::Sin, vec![u])),
                    FuncKind::Exp => {
                        if let Some((re_p, im_p)) = split_real_imag_sum(&u)
                            && !im_p.is_exact_zero()
                        {
                            let trig_part = Expr::add(
                                Expr::func(FuncKind::Cos, vec![im_p.clone()]),
                                Expr::mul(Expr::i_unit(), Expr::func(FuncKind::Sin, vec![im_p])),
                            );
                            if re_p.is_exact_zero() {
                                trig_part
                            } else {
                                Expr::mul(Expr::exp(re_p), trig_part)
                            }
                        } else {
                            Expr::exp(u)
                        }
                    }
                    _ => Expr::func(kind.clone(), r_args),
                },
                "ln" | "log" => match kind {
                    FuncKind::Asinh => Expr::ln(Expr::add(
                        u.clone(),
                        Expr::sqrt(Expr::add(Expr::pow(u, Expr::int(2)), Expr::one())),
                    )),
                    FuncKind::Acosh => Expr::ln(Expr::add(
                        u.clone(),
                        Expr::sqrt(Expr::sub(Expr::pow(u, Expr::int(2)), Expr::one())),
                    )),
                    FuncKind::Atanh => Expr::div(
                        Expr::sub(
                            Expr::ln(Expr::add(Expr::one(), u.clone())),
                            Expr::ln(Expr::sub(Expr::one(), u)),
                        ),
                        Expr::int(2),
                    ),
                    FuncKind::Asin => Expr::mul(
                        Expr::neg(Expr::i_unit()),
                        Expr::ln(Expr::add(
                            Expr::mul(Expr::i_unit(), u.clone()),
                            Expr::sqrt(Expr::sub(Expr::one(), Expr::pow(u, Expr::int(2)))),
                        )),
                    ),
                    FuncKind::Acos => Expr::add(
                        Expr::div(Expr::pi(), Expr::int(2)),
                        Expr::mul(
                            Expr::i_unit(),
                            Expr::ln(Expr::add(
                                Expr::mul(Expr::i_unit(), u.clone()),
                                Expr::sqrt(Expr::sub(Expr::one(), Expr::pow(u, Expr::int(2)))),
                            )),
                        ),
                    ),
                    FuncKind::Atan => Expr::div(
                        Expr::mul(
                            Expr::i_unit(),
                            Expr::sub(
                                Expr::ln(Expr::sub(Expr::one(), Expr::mul(Expr::i_unit(), u.clone()))),
                                Expr::ln(Expr::add(Expr::one(), Expr::mul(Expr::i_unit(), u))),
                            ),
                        ),
                        Expr::int(2),
                    ),
                    _ => Expr::func(kind.clone(), r_args),
                },
                "sinh" => match kind {
                    FuncKind::Exp => Expr::add(
                        Expr::func(FuncKind::Cosh, vec![u.clone()]),
                        Expr::func(FuncKind::Sinh, vec![u]),
                    ),
                    FuncKind::Sin => Expr::mul(
                        Expr::neg(Expr::i_unit()),
                        Expr::func(FuncKind::Sinh, vec![i_u]),
                    ),
                    FuncKind::Tanh => Expr::div(
                        Expr::func(FuncKind::Sinh, vec![u.clone()]),
                        Expr::func(FuncKind::Cosh, vec![u]),
                    ),
                    _ => Expr::func(kind.clone(), r_args),
                },
                "cosh" | "hyperbolic" => match kind {
                    FuncKind::Exp => Expr::add(
                        Expr::func(FuncKind::Cosh, vec![u.clone()]),
                        Expr::func(FuncKind::Sinh, vec![u]),
                    ),
                    FuncKind::Cos => Expr::func(FuncKind::Cosh, vec![i_u]),
                    FuncKind::Sin => Expr::mul(
                        Expr::neg(Expr::i_unit()),
                        Expr::func(FuncKind::Sinh, vec![i_u]),
                    ),
                    FuncKind::Tanh => Expr::div(
                        Expr::func(FuncKind::Sinh, vec![u.clone()]),
                        Expr::func(FuncKind::Cosh, vec![u]),
                    ),
                    _ => Expr::func(kind.clone(), r_args),
                },
                _ => Expr::func(kind.clone(), r_args),
            }
        }
        other => other.clone(),
    }
}

fn extract_pure_imag(expr: &Expr) -> Option<Expr> {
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

fn split_real_imag_sum(expr: &Expr) -> Option<(Expr, Expr)> {
    let mut re = Vec::new();
    let mut im = Vec::new();
    for term in expr.add_terms() {
        if let Some(im_part) = extract_pure_imag(&term) {
            im.push(im_part);
        } else if !term.has_const(ConstKind::I) {
            re.push(term);
        } else {
            return None;
        }
    }
    Some((Expr::add_many(re), Expr::add_many(im)))
}

// =========================================================================
// High-Precision Decimal Evaluation (`eval_float` & complex `f64` evaluator)
// =========================================================================

/// Complex `f64` value for fast numerical checking & root filtering.
#[derive(Clone, Copy, Debug, PartialEq)]
pub struct C64 {
    pub re: f64,
    pub im: f64,
}

impl C64 {
    pub fn real(re: f64) -> Self {
        Self { re, im: 0.0 }
    }
    pub fn new(re: f64, im: f64) -> Self {
        Self { re, im }
    }
    pub fn is_finite(self) -> bool {
        self.re.is_finite() && self.im.is_finite()
    }
    pub fn is_real(self) -> bool {
        self.im.abs() <= 1e-10 * self.re.abs().max(1.0)
    }
    pub fn norm(self) -> f64 {
        self.re.hypot(self.im)
    }
    #[allow(clippy::should_implement_trait)]
    pub fn add(self, o: Self) -> Self {
        Self::new(self.re + o.re, self.im + o.im)
    }
    #[allow(clippy::should_implement_trait)]
    pub fn sub(self, o: Self) -> Self {
        Self::new(self.re - o.re, self.im - o.im)
    }
    #[allow(clippy::should_implement_trait)]
    pub fn mul(self, o: Self) -> Self {
        Self::new(self.re * o.re - self.im * o.im, self.re * o.im + self.im * o.re)
    }
    #[allow(clippy::should_implement_trait)]
    pub fn div(self, o: Self) -> Option<Self> {
        let d = o.re * o.re + o.im * o.im;
        if d == 0.0 || !d.is_finite() {
            return None;
        }
        Some(Self::new(
            (self.re * o.re + self.im * o.im) / d,
            (self.im * o.re - self.re * o.im) / d,
        ))
    }
    pub fn exp(self) -> Self {
        let er = self.re.exp();
        Self::new(er * self.im.cos(), er * self.im.sin())
    }
    pub fn ln(self) -> Option<Self> {
        let r = self.norm();
        if r == 0.0 {
            return None;
        }
        Some(Self::new(r.ln(), self.im.atan2(self.re)))
    }
    pub fn pow(self, e: Self) -> Option<Self> {
        if self.re == 0.0 && self.im == 0.0 {
            if e.re > 0.0 && e.im == 0.0 {
                return Some(Self::real(0.0));
            }
            return None;
        }
        if self.im == 0.0 && e.im == 0.0 && self.re > 0.0 {
            return Some(Self::real(self.re.powf(e.re)));
        }
        if e.im == 0.0 && e.re.fract() == 0.0 && e.re.abs() <= 1000.0 {
            let mut n = e.re as i64;
            let mut base = self;
            if n < 0 {
                base = Self::real(1.0).div(base)?;
                n = -n;
            }
            let mut acc = Self::real(1.0);
            let mut k = n as u64;
            while k > 0 {
                if k & 1 == 1 {
                    acc = acc.mul(base);
                }
                k >>= 1;
                if k > 0 {
                    base = base.mul(base);
                }
            }
            return Some(acc);
        }
        Some(self.ln()?.mul(e).exp())
    }
    pub fn sin(self) -> Self {
        Self::new(self.re.sin() * self.im.cosh(), self.re.cos() * self.im.sinh())
    }
    pub fn cos(self) -> Self {
        Self::new(self.re.cos() * self.im.cosh(), -self.re.sin() * self.im.sinh())
    }
    pub fn sinh(self) -> Self {
        Self::new(self.re.sinh() * self.im.cos(), self.re.cosh() * self.im.sin())
    }
    pub fn cosh(self) -> Self {
        Self::new(self.re.cosh() * self.im.cos(), self.re.sinh() * self.im.sin())
    }
}

/// Evaluate a constant (variable-free) expression to complex `f64`.
pub fn eval_c64(expr: &Expr) -> Option<C64> {
    match expr {
        Expr::Num(r) => Some(C64::real(r.to_f64()?)),
        Expr::Float(s) => Some(C64::real(s.parse::<f64>().ok()?)),
        Expr::Const(ConstKind::Pi) => Some(C64::real(std::f64::consts::PI)),
        Expr::Const(ConstKind::E) => Some(C64::real(std::f64::consts::E)),
        Expr::Const(ConstKind::I) => Some(C64::new(0.0, 1.0)),
        Expr::Const(ConstKind::Inf | ConstKind::NegInf) | Expr::Sym(_) => None,
        Expr::Add(terms) => {
            let mut acc = C64::real(0.0);
            for t in terms {
                acc = acc.add(eval_c64(t)?);
            }
            acc.is_finite().then_some(acc)
        }
        Expr::Mul(facs) => {
            let mut acc = C64::real(1.0);
            for f in facs {
                acc = acc.mul(eval_c64(f)?);
            }
            acc.is_finite().then_some(acc)
        }
        Expr::Pow(b, e) => {
            let bv = eval_c64(b)?;
            let ev = eval_c64(e)?;
            let r = bv.pow(ev)?;
            r.is_finite().then_some(r)
        }
        Expr::Func(kind, args) => {
            if args.is_empty() {
                return None;
            }
            let z = eval_c64(&args[0])?;
            let res = match kind {
                FuncKind::Sin => z.sin(),
                FuncKind::Cos => z.cos(),
                FuncKind::Tan => z.sin().div(z.cos())?,
                FuncKind::Cot => z.cos().div(z.sin())?,
                FuncKind::Sec => C64::real(1.0).div(z.cos())?,
                FuncKind::Csc => C64::real(1.0).div(z.sin())?,
                FuncKind::Sinh => z.sinh(),
                FuncKind::Cosh => z.cosh(),
                FuncKind::Tanh => z.sinh().div(z.cosh())?,
                FuncKind::Exp => z.exp(),
                FuncKind::Ln => z.ln()?,
                FuncKind::Abs => C64::real(z.norm()),
                FuncKind::Sign => {
                    if z.is_real() {
                        C64::real(if z.re > 0.0 {
                            1.0
                        } else if z.re < 0.0 {
                            -1.0
                        } else {
                            0.0
                        })
                    } else {
                        z.div(C64::real(z.norm()))?
                    }
                }
                FuncKind::Asin if z.is_real() && z.re.abs() <= 1.0 => C64::real(z.re.asin()),
                FuncKind::Acos if z.is_real() && z.re.abs() <= 1.0 => C64::real(z.re.acos()),
                FuncKind::Atan if z.is_real() => C64::real(z.re.atan()),
                FuncKind::Asinh if z.is_real() => C64::real(z.re.asinh()),
                FuncKind::Acosh if z.is_real() && z.re >= 1.0 => C64::real(z.re.acosh()),
                FuncKind::Atanh if z.is_real() && z.re.abs() < 1.0 => C64::real(z.re.atanh()),
                FuncKind::Heaviside if z.is_real() => {
                    C64::real(if z.re > 0.0 { 1.0 } else if z.re < 0.0 { 0.0 } else { 0.5 })
                }
                FuncKind::Floor if z.is_real() => C64::real(z.re.floor()),
                FuncKind::Ceil if z.is_real() => C64::real(z.re.ceil()),
                FuncKind::Re => C64::real(z.re),
                FuncKind::Im => C64::real(z.im),
                FuncKind::Conjugate => C64::new(z.re, -z.im),
                FuncKind::Factorial if z.is_real() && z.re >= 0.0 && z.re.fract() == 0.0 && z.re <= 170.0 => {
                    let mut acc = 1.0f64;
                    for k in 2..=(z.re as u64) {
                        acc *= k as f64;
                    }
                    C64::real(acc)
                }
                _ => return None,
            };
            res.is_finite().then_some(res)
        }
        _ => None,
    }
}

/// Evaluate a constant real expression with arbitrary precision using `BigDec` when `digits > 15`.
fn eval_bigdec(expr: &Expr, scale: u32) -> Option<BigDec> {
    match expr {
        Expr::Num(r) => Some(BigDec::from_rat(r, scale)),
        Expr::Const(ConstKind::Pi) => Some(BigDec::pi(scale)),
        Expr::Const(ConstKind::E) => Some(BigDec::e(scale)),
        Expr::Add(terms) => {
            let mut acc = BigDec::from_i64(0, scale);
            for t in terms {
                acc = acc.add(&eval_bigdec(t, scale)?);
            }
            Some(acc)
        }
        Expr::Mul(facs) => {
            let mut acc = BigDec::from_i64(1, scale);
            for f in facs {
                acc = acc.mul(&eval_bigdec(f, scale)?);
            }
            Some(acc)
        }
        Expr::Pow(b, e) => {
            let bv = eval_bigdec(b, scale)?;
            if let Expr::Num(r) = e.as_ref() {
                if *r == Rat::from_ratio(1, 2).unwrap() {
                    return bv.sqrt().ok();
                }
                if *r == Rat::from_ratio(-1, 2).unwrap() {
                    let s = bv.sqrt().ok()?;
                    return BigDec::from_i64(1, scale).div(&s).ok();
                }
                if let Some(k) = r.to_i64()
                    && k.abs() <= 50
                {
                    let mut base = if k < 0 {
                        BigDec::from_i64(1, scale).div(&bv).ok()?
                    } else {
                        bv
                    };
                    let mut acc = BigDec::from_i64(1, scale);
                    let mut p = k.unsigned_abs();
                    while p > 0 {
                        if p & 1 == 1 {
                            acc = acc.mul(&base);
                        }
                        p >>= 1;
                        if p > 0 {
                            base = base.mul(&base);
                        }
                    }
                    return Some(acc);
                }
            }
            let ev = eval_bigdec(e, scale)?;
            let ln_b = bv.ln().ok()?;
            ln_b.mul(&ev).exp().ok()
        }
        Expr::Func(kind, args) if args.len() == 1 => {
            let x = eval_bigdec(&args[0], scale)?;
            match kind {
                FuncKind::Exp => x.exp().ok(),
                FuncKind::Ln => x.ln().ok(),
                FuncKind::Sin => Some(x.sin()),
                FuncKind::Cos => Some(x.cos()),
                FuncKind::Tan => x.sin().div(&x.cos()).ok(),
                FuncKind::Abs => {
                    if x.val.is_negative() {
                        Some(x.neg())
                    } else {
                        Some(x)
                    }
                }
                _ => None,
            }
        }
        _ => None,
    }
}

/// Format an `f64` to `sig_figs` significant digits cleanly.
pub fn format_f64_sig(v: f64, sig_figs: usize) -> String {
    let prec = sig_figs.clamp(1, 17);
    if v == 0.0 || v.abs() < 1e-300 {
        return "0".to_owned();
    }
    let neg = v.is_sign_negative();
    let av = v.abs();
    let sci = format!("{av:.*}e", prec.saturating_sub(1));
    // Parse scientific string like "1.414e0"
    if let Some((mant, exp_s)) = sci.split_once('e') {
        let exp10: i64 = exp_s.parse().unwrap_or(0);
        let digits: String = mant.chars().filter(char::is_ascii_digit).collect();
        return format_sig_digits(neg, &digits, exp10, prec);
    }
    format!("{v}")
}

/// Evaluate numeric constants and constant subexpressions to `digits` significant figures,
/// preserving free variables (e.g. `sqrt(2)*x` with `digits=4` -> `1.414*x`).
pub fn eval_float(expr: &Expr, digits: usize) -> Expr {
    let prec = digits.clamp(1, 100);
    match expr {
        Expr::Matrix(rows) => Expr::Matrix(
            rows.iter()
                .map(|r| r.iter().map(|el| eval_float(el, prec)).collect())
                .collect(),
        ),
        Expr::List(items) => Expr::List(items.iter().map(|el| eval_float(el, prec)).collect()),
        Expr::Eq(a, b) => Expr::Eq(Box::new(eval_float(a, prec)), Box::new(eval_float(b, prec))),
        _ => eval_float_rec(expr, prec),
    }
}

fn eval_float_rec(expr: &Expr, prec: usize) -> Expr {
    if expr.free_symbols().is_empty() {
        // Exact rational -> exact BigInt rounding to `prec` significant digits
        if let Expr::Num(r) = expr {
            return Expr::Float(r.format_decimal_sig(prec));
        }
        // High-precision path when `prec > 15`
        if prec > 15
            && !expr.has_const(ConstKind::I)
            && let Some(bd) = eval_bigdec(expr, (prec + 12) as u32)
        {
            return Expr::Float(bd.format_sig(prec));
        }
        // Fast complex f64 path
        if let Some(c) = eval_c64(expr) {
            if c.is_real() {
                return Expr::Float(format_f64_sig(c.re, prec));
            }
            let im_part = Expr::mul(Expr::Float(format_f64_sig(c.im, prec)), Expr::i_unit());
            if c.re.abs() <= 1e-12 * c.im.abs().max(1.0) {
                return im_part;
            }
            return Expr::add(Expr::Float(format_f64_sig(c.re, prec)), im_part);
        }
    }

    match expr {
        Expr::Add(terms) => {
            // Fold all variable-free numeric terms together before converting to float
            let mut const_terms = Vec::new();
            let mut var_terms = Vec::new();
            for t in terms {
                if t.free_symbols().is_empty() {
                    const_terms.push(t.clone());
                } else {
                    var_terms.push(eval_float_rec(t, prec));
                }
            }
            if !const_terms.is_empty() {
                let c_sum = Expr::add_many(const_terms);
                var_terms.push(eval_float_rec(&c_sum, prec));
            }
            Expr::add_many(var_terms)
        }
        Expr::Mul(facs) => {
            // Fold all variable-free numeric factors into one float coefficient (e.g. `sqrt(2)*3*x -> 4.243*x`)
            let mut const_facs = Vec::new();
            let mut var_facs = Vec::new();
            for f in facs {
                if f.free_symbols().is_empty() {
                    const_facs.push(f.clone());
                } else {
                    var_facs.push(eval_float_rec(f, prec));
                }
            }
            if !const_facs.is_empty() {
                let c_prod = Expr::mul_many(const_facs);
                let cf = eval_float_rec(&c_prod, prec);
                if !matches!(&cf, Expr::Float(s) if s == "1") {
                    var_facs.insert(0, cf);
                }
            }
            Expr::mul_many(var_facs)
        }
        Expr::Pow(b, e) => {
            // Keep integer exponents exact (`x**2`, not `x**2.0`)
            if e.as_i64().is_some() {
                Expr::pow(eval_float_rec(b, prec), (**e).clone())
            } else {
                Expr::pow(eval_float_rec(b, prec), eval_float_rec(e, prec))
            }
        }
        Expr::Func(k, args) => Expr::func(
            k.clone(),
            args.iter().map(|a| eval_float_rec(a, prec)).collect(),
        ),
        other => other.clone(),
    }
}
