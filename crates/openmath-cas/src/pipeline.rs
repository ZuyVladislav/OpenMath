use std::collections::{BTreeMap, BTreeSet};

use serde::{Deserialize, Serialize};
use serde_json::{Value, json};

use crate::calculus::{diff, integrate, integrate_definite, limit, series};
use crate::error::{CasError, CasResult};
use crate::expr::{Assumptions, Expr, LimitDir};
use crate::matrix::{mat_det, mat_eigenvals, mat_inv, mat_rref, mat_trace, mat_transpose};
use crate::parser::{ParserConfig, parse_expr, parse_expr_with_config};
use crate::poly::{cancel, coeffs, collect, factor, parfrac};
use crate::printer::{to_latex, to_mathcad_string, to_sympy_string};
use crate::simplify::{eval_c64, eval_float, expand_checked, rewrite, simplify, substitute};
use crate::solve::{solve_system, solve_with_params};
use crate::transforms::{fourier, invfourier, invlaplace, invztrans, laplace, ztrans};

const MODIFIER_KEYWORDS: &[&str] = &[
    "simplify",
    "expand",
    "factor",
    "solve",
    "diff",
    "integrate",
    "limit",
    "series",
    "substitute",
    "float",
    "laplace",
    "invlaplace",
    "fourier",
    "invfourier",
    "ztrans",
    "invztrans",
    "parfrac",
    "collect",
    "cancel",
    "explicit",
    "coeffs",
    "assume",
    "rewrite",
    "det",
    "inv",
    "eigenvals",
    "transpose",
    "trace",
    "rref",
];

/// Structured result returned by `evaluate_symbolic`.
#[derive(Clone, Debug, Serialize, Deserialize)]
pub struct PipelineOutput {
    pub result_str: String,
    pub mathcad_str: String,
    pub latex: String,
    pub numeric_json: Option<String>,
    pub is_empty_list: bool,
    pub is_list: bool,
    pub is_matrix: bool,
    pub backend: String,
}

fn strip_outer_parens(s: &str) -> &str {
    let mut cur = s.trim();
    while cur.starts_with('(') && cur.ends_with(')') {
        let mut depth = 0i32;
        let mut wraps = true;
        for (idx, ch) in cur.char_indices() {
            match ch {
                '(' => depth += 1,
                ')' => {
                    depth -= 1;
                    if depth == 0 && idx + ch.len_utf8() < cur.len() {
                        wraps = false;
                        break;
                    }
                }
                _ => {}
            }
        }
        if wraps && depth == 0 {
            cur = cur[1..cur.len() - 1].trim();
        } else {
            break;
        }
    }
    cur
}

fn split_top_level_commas(text: &str) -> Vec<String> {
    let mut out = Vec::new();
    let mut depth = 0i32;
    let mut buf = String::new();
    for ch in text.chars() {
        match ch {
            '(' | '[' => {
                depth += 1;
                buf.push(ch);
            }
            ')' | ']' => {
                depth = (depth - 1).max(0);
                buf.push(ch);
            }
            ',' if depth == 0 => {
                let tok = buf.trim();
                if !tok.is_empty() {
                    out.push(tok.to_owned());
                }
                buf.clear();
            }
            _ => buf.push(ch),
        }
    }
    let tok = buf.trim();
    if !tok.is_empty() {
        out.push(tok.to_owned());
    }
    out
}

fn parse_call_style_modifier(tok: &str) -> Option<(String, Vec<String>)> {
    let open = tok.find('(')?;
    if !tok.ends_with(')') {
        return None;
    }
    let name = tok[..open].trim().to_ascii_lowercase();
    if !MODIFIER_KEYWORDS.contains(&name.as_str()) {
        return None;
    }
    let inner = &tok[open + 1..tok.len() - 1];
    Some((name, split_top_level_commas(inner)))
}

fn parse_modifier_ops(tokens: &[String]) -> Vec<(String, Vec<String>)> {
    let mut ops: Vec<(String, Vec<String>)> = Vec::new();
    let mut cur_op = String::new();
    let mut cur_args: Vec<String> = Vec::new();

    for tok in tokens {
        let low = tok.trim().to_ascii_lowercase();
        if let Some((call_op, call_args)) = parse_call_style_modifier(tok.trim()) {
            if !cur_op.is_empty() {
                ops.push((cur_op, cur_args));
            }
            cur_op = call_op;
            cur_args = call_args;
        } else if MODIFIER_KEYWORDS.contains(&low.as_str()) {
            if !cur_op.is_empty() {
                ops.push((cur_op, cur_args));
            }
            cur_op = low;
            cur_args = Vec::new();
        } else {
            if cur_op.is_empty() {
                cur_op = "simplify".to_owned();
            }
            cur_args.push(tok.trim().to_owned());
        }
    }
    if !cur_op.is_empty() {
        ops.push((cur_op, cur_args));
    }
    if ops.is_empty() {
        ops.push(("simplify".to_owned(), Vec::new()));
    }
    ops
}

/// Evaluate a Mathcad-style symbolic expression with optional chained modifiers and variable environment.
pub fn evaluate_symbolic(
    expr_str: &str,
    modifiers: Option<&[String]>,
    env: Option<&BTreeMap<String, String>>,
    mathcad_mode: bool,
) -> CasResult<PipelineOutput> {
    let trimmed = strip_outer_parens(expr_str);
    if trimmed.is_empty() {
        return Err(CasError::ParseError(
            "Symbolic expression must not be empty".to_owned(),
        ));
    }

    let (lhs_raw, mut tokens) = if trimmed.contains("->") {
        let parts: Vec<&str> = trimmed
            .split("->")
            .map(str::trim)
            .filter(|p| !p.is_empty())
            .collect();
        if parts.is_empty() {
            return Err(CasError::ParseError("Empty symbolic expression".to_owned()));
        }
        let lhs = strip_outer_parens(parts[0]).to_owned();
        let mut toks = Vec::new();
        for seg in &parts[1..] {
            toks.extend(split_top_level_commas(seg));
        }
        (lhs, toks)
    } else {
        (trimmed.to_owned(), Vec::new())
    };

    if let Some(mods) = modifiers {
        for m in mods {
            tokens.extend(split_top_level_commas(m));
        }
    }
    if tokens.is_empty() {
        tokens.push("simplify".to_owned());
    }

    let ops = parse_modifier_ops(&tokens);

    // Separate substitute / assume / float from core operations
    let mut subs_map: BTreeMap<String, Expr> = BTreeMap::new();
    let mut assume_conds: Vec<String> = Vec::new();
    let mut other_ops: Vec<(String, Vec<String>)> = Vec::new();

    for (op_name, op_args) in ops {
        if op_name == "substitute" {
            for arg in op_args {
                if let Some((k, v)) = split_assign_pair(&arg) {
                    subs_map.insert(k.to_owned(), parse_expr(v)?);
                }
            }
        } else if op_name == "assume" {
            assume_conds.extend(op_args);
        } else {
            let mut rem = Vec::new();
            for arg in op_args {
                if (op_name == "simplify" || op_name == "float")
                    && arg.contains("==")
                    && let Some((k, v)) = split_assign_pair(&arg)
                {
                    subs_map.insert(k.to_owned(), parse_expr(v)?);
                    continue;
                }
                rem.push(arg);
            }
            other_ops.push((op_name, rem));
        }
    }

    // Choose parser config: enable imaginary `i`/`j` if integral transform is in chain
    let has_transform = other_ops.iter().any(|(op, _)| {
        matches!(
            op.as_str(),
            "laplace" | "invlaplace" | "fourier" | "invfourier" | "ztrans" | "invztrans"
        )
    });
    let mut cfg = if has_transform {
        let mut excl = Vec::new();
        for (op, args) in &other_ops {
            if matches!(
                op.as_str(),
                "laplace" | "invlaplace" | "fourier" | "invfourier" | "ztrans" | "invztrans"
            ) {
                for a in args {
                    excl.push(a.as_str());
                }
            }
        }
        ParserConfig::for_transforms(&excl)
    } else if mathcad_mode {
        ParserConfig::mathcad()
    } else {
        ParserConfig::default()
    };

    // If `env` defines variables named `E` or `I`, treat them as symbols!
    if let Some(env_map) = env {
        for k in env_map.keys() {
            cfg.symbol_overrides.insert(k.clone());
        }
    }

    // Parse LHS (handling system of equations `matrix([[eq1], [eq2]])`)
    let mut is_system = false;
    let mut eq_list: Vec<Expr> = Vec::new();
    let mut cur_expr = if let Some(sys) = try_parse_equation_system(&lhs_raw, &cfg)? {
        is_system = true;
        eq_list = sys;
        Expr::zero()
    } else {
        parse_expr_with_config(&lhs_raw, &cfg)?
    };

    // Identify target solve variables (never substitute numeric env values for them!)
    let mut solve_vars: BTreeSet<String> = BTreeSet::new();
    for (op, args) in &other_ops {
        if op == "solve" {
            for a in args {
                if !a.is_empty() {
                    solve_vars.insert(a.clone());
                }
            }
        }
    }

    // Build substitution map from `env` (matrices, units, numeric scalars)
    let mut env_exprs: BTreeMap<String, Expr> = BTreeMap::new();
    if let Some(env_map) = env {
        for (k, v_str) in env_map {
            if solve_vars.contains(k) {
                continue;
            }
            if let Ok(parsed_v) = parse_expr_with_config(v_str, &cfg) {
                env_exprs.insert(k.clone(), parsed_v);
            }
        }
    }

    // Substitute explicit `substitute` map first, and matrix/unit variables from `env`
    if !subs_map.is_empty() {
        if is_system {
            eq_list = eq_list.iter().map(|e| substitute(e, &subs_map)).collect();
        } else {
            cur_expr = substitute(&cur_expr, &subs_map);
        }
    }
    if !env_exprs.is_empty() {
        // Always substitute matrix variables before operations (so `det(K)`, `K -> inv`, `K -> eigenvals` work!)
        let matrix_env: BTreeMap<String, Expr> = env_exprs
            .iter()
            .filter(|(_, v)| matches!(v, Expr::Matrix(_)))
            .map(|(k, v)| (k.clone(), v.clone()))
            .collect();
        if !matrix_env.is_empty() && !is_system {
            cur_expr = substitute(&cur_expr, &matrix_env);
        }
    }

    // Parse assumptions
    let mut assump = Assumptions::parse_conditions(&assume_conds);
    if !is_system {
        assump.protected_abs_vars = cur_expr.abs_protected_vars();
    }

    if other_ops.is_empty() {
        other_ops.push(("simplify".to_owned(), Vec::new()));
    }

    let mut float_prec: Option<usize> = None;
    let mut ran_coeffs = false;
    let mut ran_solve = false;
    let mut ran_solve_system = false;

    for (op_name, op_args) in &other_ops {
        match op_name.as_str() {
            "float" => {
                float_prec = Some(
                    op_args
                        .first()
                        .and_then(|s| s.parse::<usize>().ok())
                        .unwrap_or(6),
                );
            }
            "explicit" => {}
            "simplify" => {
                if !env_exprs.is_empty() && !is_system {
                    cur_expr = substitute(&cur_expr, &env_exprs);
                }
                cur_expr = simplify(&cur_expr, &assump);
            }
            "expand" => {
                cur_expr = expand_checked(&cur_expr, &cfg.limits)?;
            }
            "factor" => {
                cur_expr = factor(&cur_expr);
            }
            "cancel" => {
                cur_expr = cancel(&cur_expr);
            }
            "collect" => {
                let var = resolve_var_arg(op_args.first().map(String::as_str), &cur_expr, "x");
                cur_expr = collect(&cur_expr, &var);
            }
            "coeffs" => {
                ran_coeffs = true;
                if !env_exprs.is_empty() {
                    cur_expr = substitute(&cur_expr, &env_exprs);
                }
                let var = resolve_var_arg(op_args.first().map(String::as_str), &cur_expr, "x");
                let cs = coeffs(&cur_expr, &var)?;
                cur_expr = Expr::List(cs);
            }
            "parfrac" => {
                let default_v = if cur_expr.contains_var("s") { "s" } else { "x" };
                let var = resolve_var_arg(op_args.first().map(String::as_str), &cur_expr, default_v);
                cur_expr = parfrac(&cur_expr, &var)?;
            }
            "rewrite" => {
                let target = op_args.first().map(String::as_str).unwrap_or("exp");
                cur_expr = rewrite(&cur_expr, target)?;
            }
            "diff" => {
                let var = resolve_var_arg(op_args.first().map(String::as_str), &cur_expr, "x");
                let order = op_args
                    .get(1)
                    .and_then(|s| s.parse::<u32>().ok())
                    .unwrap_or(1);
                cur_expr = diff(&cur_expr, &var, order)?;
            }
            "integrate" => {
                let var = resolve_var_arg(op_args.first().map(String::as_str), &cur_expr, "x");
                if op_args.len() >= 3 {
                    let lo = parse_expr_with_config(&op_args[1], &cfg)?;
                    let hi = parse_expr_with_config(&op_args[2], &cfg)?;
                    cur_expr = integrate_definite(&cur_expr, &var, &lo, &hi, &assump)?;
                } else {
                    cur_expr = integrate(&cur_expr, &var)?;
                }
            }
            "limit" => {
                let var = resolve_var_arg(op_args.first().map(String::as_str), &cur_expr, "x");
                let pt_s = op_args.get(1).map(String::as_str).unwrap_or("0");
                let pt = parse_expr_with_config(pt_s, &cfg)?;
                let dir = match op_args.get(2).map(|s| s.trim()) {
                    Some("+") => LimitDir::Plus,
                    Some("-") => LimitDir::Minus,
                    _ => LimitDir::Both,
                };
                cur_expr = limit(&cur_expr, &var, &pt, dir)?;
            }
            "series" => {
                let var = resolve_var_arg(op_args.first().map(String::as_str), &cur_expr, "x");
                let (x0, order) = match op_args.len() {
                    0 | 1 => (Expr::zero(), 6usize),
                    2 => (Expr::zero(), op_args[1].parse::<usize>().unwrap_or(6)),
                    _ => (
                        parse_expr_with_config(&op_args[1], &cfg)?,
                        op_args[2].parse::<usize>().unwrap_or(6),
                    ),
                };
                cur_expr = series(&cur_expr, &var, &x0, order)?;
            }
            "solve" => {
                ran_solve = true;
                if is_system {
                    ran_solve_system = true;
                    let target_vars: Vec<String> = if !op_args.is_empty() {
                        op_args.clone()
                    } else {
                        let mut all = BTreeSet::new();
                        for eq in &eq_list {
                            all.extend(eq.free_symbols());
                        }
                        for k in env_exprs.keys() {
                            all.remove(k);
                        }
                        all.into_iter().collect()
                    };
                    let eqs_sub: Vec<Expr> = if env_exprs.is_empty() {
                        eq_list.clone()
                    } else {
                        eq_list.iter().map(|e| substitute(e, &env_exprs)).collect()
                    };
                    let sols = solve_system(&eqs_sub, &target_vars, &assump)?;
                    if sols.len() == 1 {
                        let row: Vec<Expr> = target_vars
                            .iter()
                            .map(|v| sols[0].get(v).cloned().unwrap_or_else(Expr::zero))
                            .collect();
                        cur_expr = Expr::List(row);
                    } else {
                        let rows: Vec<Vec<Expr>> = sols
                            .into_iter()
                            .map(|m| {
                                target_vars
                                    .iter()
                                    .map(|v| m.get(v).cloned().unwrap_or_else(Expr::zero))
                                    .collect()
                            })
                            .collect();
                        cur_expr = if rows.is_empty() {
                            Expr::List(Vec::new())
                        } else {
                            Expr::Matrix(rows)
                        };
                    }
                    is_system = false;
                } else {
                    let eq_sub = if env_exprs.is_empty() {
                        cur_expr.clone()
                    } else {
                        substitute(&cur_expr, &env_exprs)
                    };
                    let var = resolve_var_arg(op_args.first().map(String::as_str), &eq_sub, "x");
                    let roots = solve_with_params(&eq_sub, &var, &assump, &env_exprs)?;
                    cur_expr = Expr::List(roots);
                }
            }
            "laplace" => {
                let t_v = op_args.first().map(String::as_str).unwrap_or("t");
                let s_v = op_args.get(1).map(String::as_str).unwrap_or("s");
                cur_expr = laplace(&cur_expr, t_v, s_v)?;
            }
            "invlaplace" => {
                let s_v = op_args.first().map(String::as_str).unwrap_or("s");
                let t_v = op_args.get(1).map(String::as_str).unwrap_or("t");
                cur_expr = invlaplace(&cur_expr, s_v, t_v)?;
            }
            "fourier" => {
                let t_v = op_args.first().map(String::as_str).unwrap_or("t");
                let w_v = op_args.get(1).map(String::as_str).unwrap_or("w");
                cur_expr = fourier(&cur_expr, t_v, w_v)?;
            }
            "invfourier" => {
                let w_v = op_args.first().map(String::as_str).unwrap_or("w");
                let t_v = op_args.get(1).map(String::as_str).unwrap_or("t");
                cur_expr = invfourier(&cur_expr, w_v, t_v)?;
            }
            "ztrans" => {
                let n_v = op_args.first().map(String::as_str).unwrap_or("n");
                let z_v = op_args.get(1).map(String::as_str).unwrap_or("z");
                cur_expr = ztrans(&cur_expr, n_v, z_v)?;
            }
            "invztrans" => {
                let z_v = op_args.first().map(String::as_str).unwrap_or("z");
                let n_v = op_args.get(1).map(String::as_str).unwrap_or("n");
                cur_expr = invztrans(&cur_expr, z_v, n_v)?;
            }
            "det" => {
                cur_expr = mat_det(&cur_expr)?;
            }
            "inv" => {
                cur_expr = mat_inv(&cur_expr)?;
            }
            "eigenvals" => {
                let vals = mat_eigenvals(&cur_expr)?;
                cur_expr = Expr::Matrix(vals.into_iter().map(|v| vec![v]).collect());
            }
            "transpose" => {
                cur_expr = mat_transpose(&cur_expr)?;
            }
            "trace" => {
                cur_expr = mat_trace(&cur_expr)?;
            }
            "rref" => {
                cur_expr = mat_rref(&cur_expr)?;
            }
            other => {
                return Err(CasError::Unsupported(format!(
                    "Unsupported symbolic modifier '{other}'"
                )));
            }
        }
    }

    // Substitute remaining numeric env variables if any still remain in result
    if !env_exprs.is_empty() && !matches!(cur_expr, Expr::Eq(_, _)) {
        cur_expr = substitute(&cur_expr, &env_exprs);
    }

    // Extract clean numeric value before applying float display rounding
    let numeric_val = extract_numeric_json(
        &cur_expr,
        ran_coeffs,
        ran_solve,
        ran_solve_system,
        !assume_conds.is_empty(),
    );

    // Apply `float, n` precision formatting at the end of the pipeline
    if let Some(prec) = float_prec {
        cur_expr = eval_float(&cur_expr, prec);
    }

    let is_empty_list = matches!(&cur_expr, Expr::List(v) if v.is_empty());
    let is_list = matches!(&cur_expr, Expr::List(_));
    let is_matrix = matches!(&cur_expr, Expr::Matrix(_));

    Ok(PipelineOutput {
        result_str: to_sympy_string(&cur_expr),
        mathcad_str: to_mathcad_string(&cur_expr),
        latex: to_latex(&cur_expr),
        numeric_json: numeric_val.map(|v| v.to_string()),
        is_empty_list,
        is_list,
        is_matrix,
        backend: "openmath_cas".to_owned(),
    })
}

fn resolve_var_arg(explicit: Option<&str>, expr: &Expr, default_name: &str) -> String {
    if let Some(v) = explicit
        && !v.trim().is_empty()
    {
        return v.trim().to_owned();
    }
    if expr.contains_var(default_name) {
        return default_name.to_owned();
    }
    expr.free_symbols()
        .into_iter()
        .next()
        .unwrap_or_else(|| default_name.to_owned())
}

fn split_assign_pair(arg: &str) -> Option<(&str, &str)> {
    if let Some((k, v)) = arg.split_once("==") {
        Some((k.trim(), v.trim()))
    } else if let Some((k, v)) = arg.split_once('=') {
        Some((k.trim(), v.trim()))
    } else {
        None
    }
}

fn try_parse_equation_system(lhs: &str, cfg: &ParserConfig) -> CasResult<Option<Vec<Expr>>> {
    let t = lhs.trim();
    if !(t.starts_with("matrix(") && t.ends_with(')') && (t.contains("==") || t.contains('='))) {
        return Ok(None);
    }
    let parsed = parse_expr_with_config(t, cfg)?;
    if let Expr::Matrix(rows) = parsed {
        let mut eqs = Vec::new();
        for r in rows {
            for el in r {
                if matches!(el, Expr::Eq(_, _)) {
                    eqs.push(el);
                } else {
                    return Ok(None);
                }
            }
        }
        if !eqs.is_empty() {
            return Ok(Some(eqs));
        }
    }
    Ok(None)
}

fn extract_numeric_json(
    expr: &Expr,
    ran_coeffs: bool,
    ran_solve: bool,
    ran_solve_system: bool,
    has_assumes: bool,
) -> Option<Value> {
    match expr {
        Expr::Matrix(rows) => {
            let mut out_rows = Vec::with_capacity(rows.len());
            for r in rows {
                let mut nr = Vec::with_capacity(r.len());
                for el in r {
                    if !el.free_symbols().is_empty() {
                        return None;
                    }
                    let c = eval_c64(el)?;
                    if c.is_real() {
                        nr.push(json!(c.re));
                    } else {
                        nr.push(json!({"re": c.re, "im": c.im}));
                    }
                }
                out_rows.push(Value::Array(nr));
            }
            Some(Value::Array(out_rows))
        }
        Expr::List(items) => {
            if items.is_empty() {
                return None;
            }
            let mut reals = Vec::new();
            for it in items {
                if !it.free_symbols().is_empty() {
                    return None;
                }
                let c = eval_c64(it)?;
                if c.is_real() {
                    reals.push(c.re);
                }
            }
            if reals.is_empty() {
                return None;
            }
            if ran_coeffs {
                let col: Vec<Value> = reals.into_iter().map(|v| json!([v])).collect();
                return Some(Value::Array(col));
            }
            if ran_solve_system {
                return Some(json!(reals));
            }
            if reals.len() > 1 && ran_solve && !has_assumes {
                reals.sort_by(|a, b| a.partial_cmp(b).unwrap_or(std::cmp::Ordering::Equal));
                return Some(json!(reals));
            }
            Some(json!(reals[0]))
        }
        other => {
            if !other.free_symbols().is_empty() {
                return None;
            }
            let c = eval_c64(other)?;
            if c.is_real() {
                Some(json!(c.re))
            } else {
                Some(json!({"re": c.re, "im": c.im}))
            }
        }
    }
}
