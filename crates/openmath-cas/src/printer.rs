use std::cmp::Ordering;

use num_traits::One;

use crate::expr::{Cond, ConstKind, Expr, FuncKind, LimitDir};

/// Output syntax target for expression formatting.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum PrintStyle {
    SymPy,
    Mathcad,
}

/// Format an `Expr` as a SymPy-compatible string (`**`, `log`, `Abs`, `Matrix`, `sqrt`).
pub fn to_sympy_string(expr: &Expr) -> String {
    fmt_expr(expr, 0, PrintStyle::SymPy)
}

/// Format an `Expr` as a Mathcad-style string (`^`, `ln`, `abs`, `sqrt`).
pub fn to_mathcad_string(expr: &Expr) -> String {
    fmt_expr(expr, 0, PrintStyle::Mathcad)
}

/// Format an `Expr` as clean engineering LaTeX.
pub fn to_latex(expr: &Expr) -> String {
    fmt_latex(expr, 0)
}

fn term_display_key(e: &Expr) -> (i32, i64, String) {
    // Higher degree terms first, constants last, positive terms before negative
    let (_, body) = e.split_coeff();
    match &body {
        Expr::Num(_) | Expr::Float(_) => (3, 0, String::new()),
        Expr::Sym(s) => (1, -1, s.clone()),
        Expr::Pow(b, exp) => {
            let deg = exp.as_i64().unwrap_or(1);
            let name = match b.as_ref() {
                Expr::Sym(s) => s.clone(),
                other => fmt_expr(other, 0, PrintStyle::SymPy),
            };
            if deg > 0 {
                (0, -deg, name)
            } else {
                (2, -deg, name)
            }
        }
        Expr::Mul(fs) => {
            let mut max_deg = 0i64;
            let mut sym_name = String::new();
            for f in fs {
                match f {
                    Expr::Sym(s) => {
                        if max_deg < 1 {
                            max_deg = 1;
                            sym_name = s.clone();
                        }
                    }
                    Expr::Pow(b, exp) => {
                        if let Some(d) = exp.as_i64()
                            && d > max_deg
                        {
                            max_deg = d;
                            sym_name = fmt_expr(b, 0, PrintStyle::SymPy);
                        }
                    }
                    _ => {}
                }
            }
            if max_deg > 0 {
                (0, -max_deg, sym_name)
            } else {
                (2, 0, fmt_expr(&body, 0, PrintStyle::SymPy))
            }
        }
        _ => (2, 0, fmt_expr(&body, 0, PrintStyle::SymPy)),
    }
}

fn sort_add_terms_for_display(terms: &[Expr]) -> Vec<Expr> {
    let mut ordered = terms.to_vec();
    ordered.sort_by(|a, b| {
        let ka = term_display_key(a);
        let kb = term_display_key(b);
        match ka.cmp(&kb) {
            Ordering::Equal => {
                // Positive before negative
                let na = crate::expr::is_leading_negative(a);
                let nb = crate::expr::is_leading_negative(b);
                na.cmp(&nb).then_with(|| a.cmp(b))
            }
            other => other,
        }
    });
    // Avoid leading minus if there is a positive term available (e.g. `1/2 - exp(-2*t)/2`, `x - 3`)
    if ordered.first().is_some_and(crate::expr::is_leading_negative)
        && let Some(pos_idx) = ordered
            .iter()
            .position(|t| !crate::expr::is_leading_negative(t))
    {
        // Only swap if it doesn't demote a higher polynomial degree variable term below a constant
        let first_deg = term_display_key(&ordered[0]).0;
        let pos_deg = term_display_key(&ordered[pos_idx]).0;
        if pos_deg <= first_deg || first_deg >= 2 {
            let positive = ordered.remove(pos_idx);
            ordered.insert(0, positive);
        }
    }
    ordered
}

fn is_sqrt_pow(base: &Expr, exp: &Expr) -> Option<bool> {
    if let Expr::Num(r) = exp
        && *r.denom() == num_bigint::BigInt::from(2u32)
    {
        if *r.numer() == num_bigint::BigInt::from(1u32) {
            return Some(true); // sqrt(base)
        }
        if *r.numer() == num_bigint::BigInt::from(-1) {
            let _ = base;
            return Some(false); // 1/sqrt(base)
        }
    }
    None
}

fn fmt_expr(expr: &Expr, parent_prec: u8, style: PrintStyle) -> String {
    let pow_op = match style {
        PrintStyle::SymPy => "**",
        PrintStyle::Mathcad => "^",
    };

    match expr {
        Expr::Num(r) => {
            if r.is_integer() {
                let s = r.numer().to_string();
                if r.is_negative() && parent_prec >= 3 {
                    format!("({s})")
                } else {
                    s
                }
            } else {
                let s = format!("{}/{}", r.numer(), r.denom());
                if parent_prec >= 2 {
                    format!("({s})")
                } else {
                    s
                }
            }
        }
        Expr::Float(s) => {
            if s.starts_with('-') && parent_prec >= 3 {
                format!("({s})")
            } else {
                s.clone()
            }
        }
        Expr::Const(c) => match c {
            ConstKind::Pi => "pi".to_owned(),
            ConstKind::E => match style {
                PrintStyle::SymPy => "E".to_owned(),
                PrintStyle::Mathcad => "e".to_owned(),
            },
            ConstKind::I => "I".to_owned(),
            ConstKind::Inf => "oo".to_owned(),
            ConstKind::NegInf => {
                if parent_prec >= 2 {
                    "(-oo)".to_owned()
                } else {
                    "-oo".to_owned()
                }
            }
        },
        Expr::Sym(s) => s.clone(),
        Expr::Add(terms) => {
            let ordered = sort_add_terms_for_display(terms);
            let mut out = String::new();
            for (idx, t) in ordered.iter().enumerate() {
                let neg = crate::expr::is_leading_negative(t);
                if idx == 0 {
                    out.push_str(&fmt_expr(t, 1, style));
                } else if neg {
                    let pos = Expr::neg(t.clone());
                    out.push_str(" - ");
                    out.push_str(&fmt_expr(&pos, 2, style));
                } else {
                    out.push_str(" + ");
                    out.push_str(&fmt_expr(t, 1, style));
                }
            }
            if parent_prec >= 2 {
                format!("({out})")
            } else {
                out
            }
        }
        Expr::Mul(_) | Expr::Pow(_, _) => fmt_mul_or_pow(expr, parent_prec, style, pow_op),
        Expr::Func(kind, args) => {
            let name = match style {
                PrintStyle::SymPy => kind.sympy_name(),
                PrintStyle::Mathcad => kind.mathcad_name(),
            };
            let arg_strs: Vec<String> = args.iter().map(|a| fmt_expr(a, 0, style)).collect();
            format!("{name}({})", arg_strs.join(", "))
        }
        Expr::Derivative(e, v, ord) => {
            if *ord == 1 {
                format!("Derivative({}, {v})", fmt_expr(e, 0, style))
            } else {
                format!("Derivative({}, ({v}, {ord}))", fmt_expr(e, 0, style))
            }
        }
        Expr::Integral(e, v, bounds) => match bounds {
            None => format!("Integral({}, {v})", fmt_expr(e, 0, style)),
            Some((lo, hi)) => format!(
                "Integral({}, ({v}, {}, {}))",
                fmt_expr(e, 0, style),
                fmt_expr(lo, 0, style),
                fmt_expr(hi, 0, style)
            ),
        },
        Expr::Sum(e, v, lo, hi) => format!(
            "Sum({}, ({v}, {}, {}))",
            fmt_expr(e, 0, style),
            fmt_expr(lo, 0, style),
            fmt_expr(hi, 0, style)
        ),
        Expr::Limit(e, v, pt, dir) => {
            let d = match dir {
                LimitDir::Both => "+-",
                LimitDir::Plus => "+",
                LimitDir::Minus => "-",
            };
            format!(
                "Limit({}, {v}, {}, '{d}')",
                fmt_expr(e, 0, style),
                fmt_expr(pt, 0, style)
            )
        }
        Expr::Piecewise(branches) => {
            let parts: Vec<String> = branches
                .iter()
                .map(|(val, cond)| format!("({}, {})", fmt_expr(val, 0, style), fmt_cond(cond, style)))
                .collect();
            format!("Piecewise({})", parts.join(", "))
        }
        Expr::Eq(a, b) => format!(
            "Eq({}, {})",
            fmt_expr(a, 0, style),
            fmt_expr(b, 0, style)
        ),
        Expr::Matrix(rows) => {
            let row_strs: Vec<String> = rows
                .iter()
                .map(|r| {
                    let els: Vec<String> = r.iter().map(|el| fmt_expr(el, 0, style)).collect();
                    format!("[{}]", els.join(", "))
                })
                .collect();
            match style {
                PrintStyle::SymPy => format!("Matrix([{}])", row_strs.join(", ")),
                PrintStyle::Mathcad => format!("matrix([{}])", row_strs.join(", ")),
            }
        }
        Expr::List(items) => {
            let els: Vec<String> = items.iter().map(|el| fmt_expr(el, 0, style)).collect();
            format!("[{}]", els.join(", "))
        }
    }
}

fn fmt_mul_or_pow(expr: &Expr, parent_prec: u8, style: PrintStyle, pow_op: &str) -> String {
    if let Expr::Pow(base, exp) = expr {
        if let Some(is_pos_sqrt) = is_sqrt_pow(base, exp) {
            let sq = format!("sqrt({})", fmt_expr(base, 0, style));
            if is_pos_sqrt {
                return sq;
            }
            let s = format!("1/{sq}");
            return if parent_prec >= 3 { format!("({s})") } else { s };
        }
        if let Expr::Num(r) = exp.as_ref()
            && r.is_negative()
        {
            let pos_pow = Expr::pow((**base).clone(), Expr::Num(-r));
            let den_s = fmt_expr(&pos_pow, 3, style);
            let s = format!("1/{den_s}");
            return if parent_prec >= 3 { format!("({s})") } else { s };
        }
        let b_prec = if matches!(base.as_ref(), Expr::Add(_) | Expr::Mul(_) | Expr::Pow(_, _) | Expr::Num(_)) {
            4
        } else {
            3
        };
        let b_s = fmt_expr(base, b_prec, style);
        let e_s = fmt_expr(exp, 3, style);
        let s = format!("{b_s}{pow_op}{e_s}");
        return if parent_prec >= 4 { format!("({s})") } else { s };
    }

    // `Expr::Mul`: split into sign, numerator factors, denominator factors
    let (mut sign_neg, num_facs, den_facs) = split_product_for_print(expr);
    let mut num_parts: Vec<String> = Vec::new();
    for nf in &num_facs {
        if let Expr::Float(s) = nf
            && let Some(rest) = s.strip_prefix('-')
        {
            sign_neg = !sign_neg;
            num_parts.push(rest.to_owned());
            continue;
        }
        num_parts.push(fmt_expr(nf, 2, style));
    }
    let num_str = if num_parts.is_empty() {
        "1".to_owned()
    } else {
        num_parts.join("*")
    };

    let body = if den_facs.is_empty() {
        num_str
    } else if den_facs.len() == 1 {
        let d_expr = &den_facs[0];
        let d_prec = if matches!(d_expr, Expr::Add(_) | Expr::Mul(_)) {
            3
        } else {
            2
        };
        format!("{num_str}/{}", fmt_expr(d_expr, d_prec, style))
    } else {
        let den_parts: Vec<String> = den_facs.iter().map(|df| fmt_expr(df, 2, style)).collect();
        format!("{num_str}/({})", den_parts.join("*"))
    };

    let signed = if sign_neg {
        format!("-{body}")
    } else {
        body
    };
    if parent_prec >= 3 || (sign_neg && parent_prec >= 2) {
        format!("({signed})")
    } else {
        signed
    }
}

fn split_product_for_print(expr: &Expr) -> (bool, Vec<Expr>, Vec<Expr>) {
    let mut neg = false;
    let mut num = Vec::new();
    let mut den = Vec::new();
    let mut num_int = num_bigint::BigInt::one();
    let mut den_int = num_bigint::BigInt::one();

    for f in expr.mul_factors() {
        match f {
            Expr::Num(r) => {
                if r.is_negative() {
                    neg = !neg;
                }
                let ar = r.abs();
                num_int *= ar.numer();
                den_int *= ar.denom();
            }
            Expr::Pow(b, e) => {
                if let Expr::Num(r) = e.as_ref()
                    && r.is_negative()
                {
                    let pos_e = Expr::Num(-r);
                    den.push(if pos_e.is_one() {
                        *b
                    } else {
                        Expr::Pow(b, Box::new(pos_e))
                    });
                } else {
                    num.push(Expr::Pow(b, e));
                }
            }
            other => num.push(other),
        }
    }

    if !num_int.is_one() {
        num.insert(0, Expr::Num(crate::rational::Rat::from_bigint(num_int)));
    }
    if !den_int.is_one() {
        den.insert(0, Expr::Num(crate::rational::Rat::from_bigint(den_int)));
    }
    (neg, num, den)
}

fn fmt_cond(cond: &Cond, style: PrintStyle) -> String {
    match cond {
        Cond::True => "True".to_owned(),
        Cond::False => "False".to_owned(),
        Cond::Cmp(a, op, b) => {
            let op_s = match op {
                crate::expr::CmpOp::Lt => "<",
                crate::expr::CmpOp::Le => "<=",
                crate::expr::CmpOp::Gt => ">",
                crate::expr::CmpOp::Ge => ">=",
                crate::expr::CmpOp::Eq => "==",
                crate::expr::CmpOp::Ne => "!=",
            };
            format!("{} {op_s} {}", fmt_expr(a, 0, style), fmt_expr(b, 0, style))
        }
        Cond::And(v) => v
            .iter()
            .map(|c| fmt_cond(c, style))
            .collect::<Vec<_>>()
            .join(" & "),
        Cond::Or(v) => v
            .iter()
            .map(|c| fmt_cond(c, style))
            .collect::<Vec<_>>()
            .join(" | "),
    }
}

fn fmt_latex(expr: &Expr, parent_prec: u8) -> String {
    match expr {
        Expr::Num(r) => {
            if r.is_integer() {
                let s = r.numer().to_string();
                if r.is_negative() && parent_prec >= 3 {
                    format!(r"\left({s}\right)")
                } else {
                    s
                }
            } else if r.is_negative() {
                let ar = r.abs();
                let s = format!(r"-\frac{{{}}}{{{}}}", ar.numer(), ar.denom());
                if parent_prec >= 2 {
                    format!(r"\left({s}\right)")
                } else {
                    s
                }
            } else {
                format!(r"\frac{{{}}}{{{}}}", r.numer(), r.denom())
            }
        }
        Expr::Float(s) => s.clone(),
        Expr::Const(c) => match c {
            ConstKind::Pi => r"\pi".to_owned(),
            ConstKind::E => "e".to_owned(),
            ConstKind::I => "i".to_owned(),
            ConstKind::Inf => r"\infty".to_owned(),
            ConstKind::NegInf => r"-\infty".to_owned(),
        },
        Expr::Sym(s) => fmt_latex_sym(s),
        Expr::Add(terms) => {
            let ordered = sort_add_terms_for_display(terms);
            let mut out = String::new();
            for (idx, t) in ordered.iter().enumerate() {
                let neg = crate::expr::is_leading_negative(t);
                if idx == 0 {
                    out.push_str(&fmt_latex(t, 1));
                } else if neg {
                    let pos = Expr::neg(t.clone());
                    out.push_str(" - ");
                    out.push_str(&fmt_latex(&pos, 2));
                } else {
                    out.push_str(" + ");
                    out.push_str(&fmt_latex(t, 1));
                }
            }
            if parent_prec >= 2 {
                format!(r"\left({out}\right)")
            } else {
                out
            }
        }
        Expr::Pow(base, exp) => {
            if let Some(is_pos_sqrt) = is_sqrt_pow(base, exp) {
                let sq = format!(r"\sqrt{{{}}}", fmt_latex(base, 0));
                if is_pos_sqrt {
                    return sq;
                }
                return format!(r"\frac{{1}}{{{sq}}}");
            }
            if let Expr::Num(r) = exp.as_ref()
                && r.is_negative()
            {
                let pos_pow = Expr::pow((**base).clone(), Expr::Num(-r));
                return format!(r"\frac{{1}}{{{}}}", fmt_latex(&pos_pow, 0));
            }
            let b_s = fmt_latex(base, 3);
            let e_s = fmt_latex(exp, 0);
            format!("{b_s}^{{{e_s}}}")
        }
        Expr::Mul(_) => {
            let (mut neg, num_facs, den_facs) = split_product_for_print(expr);
            let mut num_parts: Vec<String> = Vec::new();
            for nf in &num_facs {
                if let Expr::Float(s) = nf
                    && let Some(rest) = s.strip_prefix('-')
                {
                    neg = !neg;
                    num_parts.push(rest.to_owned());
                    continue;
                }
                num_parts.push(fmt_latex(nf, 2));
            }
            let num_s = if num_parts.is_empty() {
                "1".to_owned()
            } else {
                join_latex_product(&num_facs, &num_parts)
            };
            let body = if den_facs.is_empty() {
                num_s
            } else {
                let den_parts: Vec<String> = den_facs.iter().map(|df| fmt_latex(df, 2)).collect();
                let den_s = join_latex_product(&den_facs, &den_parts);
                format!(r"\frac{{{num_s}}}{{{den_s}}}")
            };
            let signed = if neg { format!("-{body}") } else { body };
            if parent_prec >= 3 {
                format!(r"\left({signed}\right)")
            } else {
                signed
            }
        }
        Expr::Func(kind, args) => {
            let a0 = args.first().map(|a| fmt_latex(a, 0)).unwrap_or_default();
            match kind {
                FuncKind::Sin => format!(r"\sin{{\left({a0} \right)}}"),
                FuncKind::Cos => format!(r"\cos{{\left({a0} \right)}}"),
                FuncKind::Tan => format!(r"\tan{{\left({a0} \right)}}"),
                FuncKind::Cot => format!(r"\cot{{\left({a0} \right)}}"),
                FuncKind::Sec => format!(r"\sec{{\left({a0} \right)}}"),
                FuncKind::Csc => format!(r"\csc{{\left({a0} \right)}}"),
                FuncKind::Asin => format!(r"\operatorname{{asin}}{{\left({a0} \right)}}"),
                FuncKind::Acos => format!(r"\operatorname{{acos}}{{\left({a0} \right)}}"),
                FuncKind::Atan => format!(r"\operatorname{{atan}}{{\left({a0} \right)}}"),
                FuncKind::Sinh => format!(r"\sinh{{\left({a0} \right)}}"),
                FuncKind::Cosh => format!(r"\cosh{{\left({a0} \right)}}"),
                FuncKind::Tanh => format!(r"\tanh{{\left({a0} \right)}}"),
                FuncKind::Exp => format!(r"e^{{{a0}}}"),
                FuncKind::Ln => format!(r"\log{{\left({a0} \right)}}"),
                FuncKind::Abs => format!(r"\left|{a0}\right|"),
                FuncKind::Factorial => format!(r"{a0}!"),
                FuncKind::DiracDelta => format!(r"\delta\left({a0}\right)"),
                FuncKind::Heaviside => format!(r"\theta\left({a0}\right)"),
                FuncKind::Gamma => format!(r"\Gamma\left({a0}\right)"),
                FuncKind::Erf => format!(r"\operatorname{{erf}}\left({a0}\right)"),
                FuncKind::Binomial if args.len() == 2 => {
                    format!(r"\binom{{{}}}{{{}}}", fmt_latex(&args[0], 0), fmt_latex(&args[1], 0))
                }
                _ => {
                    let arg_s: Vec<String> = args.iter().map(|a| fmt_latex(a, 0)).collect();
                    format!(
                        r"\operatorname{{{}}}\left({}\right)",
                        kind.sympy_name(),
                        arg_s.join(", ")
                    )
                }
            }
        }
        Expr::Derivative(e, v, ord) => {
            if *ord == 1 {
                format!(r"\frac{{d}}{{d {v}}} {}", fmt_latex(e, 2))
            } else {
                format!(r"\frac{{d^{{{ord}}}}}{{d {v}^{{{ord}}}}} {}", fmt_latex(e, 2))
            }
        }
        Expr::Integral(e, v, bounds) => match bounds {
            None => format!(r"\int {} \, d{v}", fmt_latex(e, 1)),
            Some((lo, hi)) => format!(
                r"\int_{{{}}}^{{{}}} {} \, d{v}",
                fmt_latex(lo, 0),
                fmt_latex(hi, 0),
                fmt_latex(e, 1)
            ),
        },
        Expr::Sum(e, v, lo, hi) => format!(
            r"\sum_{{{v}={}}}^{{{}}} {}",
            fmt_latex(lo, 0),
            fmt_latex(hi, 0),
            fmt_latex(e, 1)
        ),
        Expr::Limit(e, v, pt, _) => {
            format!(r"\lim_{{{v} \to {}}} {}", fmt_latex(pt, 0), fmt_latex(e, 1))
        }
        Expr::Eq(a, b) => format!("{} = {}", fmt_latex(a, 0), fmt_latex(b, 0)),
        Expr::Matrix(rows) => {
            let row_strs: Vec<String> = rows
                .iter()
                .map(|r| {
                    r.iter()
                        .map(|el| fmt_latex(el, 0))
                        .collect::<Vec<_>>()
                        .join(" & ")
                })
                .collect();
            format!(r"\left[\begin{{matrix}}{}\end{{matrix}}\right]", row_strs.join(r"\\"))
        }
        Expr::List(items) => {
            let els: Vec<String> = items.iter().map(|el| fmt_latex(el, 0)).collect();
            format!(r"\left[ {} \right]", els.join(", "))
        }
        Expr::Piecewise(branches) => {
            let row_strs: Vec<String> = branches
                .iter()
                .map(|(v, c)| format!("{} & \\text{{for }} {}", fmt_latex(v, 0), fmt_cond(c, PrintStyle::SymPy)))
                .collect();
            format!(r"\begin{{cases}} {} \end{{cases}}", row_strs.join(r" \\ "))
        }
    }
}

fn join_latex_product(facs: &[Expr], rendered: &[String]) -> String {
    let mut out = String::new();
    for (idx, part) in rendered.iter().enumerate() {
        if idx == 0 {
            out.push_str(part);
        } else {
            let prev_num = matches!(facs.get(idx - 1), Some(Expr::Num(_) | Expr::Float(_)));
            let cur_num = matches!(facs.get(idx), Some(Expr::Num(_) | Expr::Float(_)));
            if prev_num && cur_num {
                out.push_str(r" \cdot ");
            } else {
                out.push(' ');
            }
            out.push_str(part);
        }
    }
    out
}

fn fmt_latex_sym(s: &str) -> String {
    match s {
        "alpha" => r"\alpha".to_owned(),
        "beta" => r"\beta".to_owned(),
        "gamma" => r"\gamma".to_owned(),
        "delta" => r"\delta".to_owned(),
        "epsilon" => r"\epsilon".to_owned(),
        "zeta" => r"\zeta".to_owned(),
        "eta" => r"\eta".to_owned(),
        "theta" => r"\theta".to_owned(),
        "lambda" => r"\lambda".to_owned(),
        "mu" => r"\mu".to_owned(),
        "nu" => r"\nu".to_owned(),
        "xi" => r"\xi".to_owned(),
        "rho" => r"\rho".to_owned(),
        "sigma" => r"\sigma".to_owned(),
        "tau" => r"\tau".to_owned(),
        "phi" => r"\phi".to_owned(),
        "psi" => r"\psi".to_owned(),
        "omega" => r"\omega".to_owned(),
        "Omega" => r"\Omega".to_owned(),
        "Delta" => r"\Delta".to_owned(),
        "Sigma" => r"\Sigma".to_owned(),
        _ => s.to_owned(),
    }
}
