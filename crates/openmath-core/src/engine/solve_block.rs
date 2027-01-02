//! Native Rust Solve Block engine (`find`, `minimize`, `maximize`, `minerr`, `odesolve`)
//! with 54-digit arbitrary-exponent `BigFloat` verification, strict open-boundary checks,
//! scale-invariant unboundedness detection, adaptive RK45 / BDF2 ODE solver with AST
//! discontinuity/impulse splitting, and physical dimension preservation.

use std::cmp::Ordering;
use std::collections::BTreeMap;

use serde_json::{Value as JsonValue, json};

use crate::backends::Dimension;
use crate::engine::canonical::canonicalize_identifier;
use crate::engine::evaluator::{EvalContext, UserFn};
use crate::engine::highprec::{BigFloat, eval_diff_highprec, eval_expr_highprec};
use crate::engine::parser::{BinOp, Expr, UnaryOp, parse_expr};
use crate::engine::value::{Value, format_f64};
use crate::model::{EvalResult, Region, SolvedVarInfo};

#[derive(Clone, Debug)]
struct ParsedConstraint {
    lhs: Expr,
    rhs: Expr,
    kind: ConstraintKind,
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
enum ConstraintKind {
    Eq,
    Le, // lhs <= rhs
    Ge, // lhs >= rhs
    Lt, // lhs < rhs  (strict open boundary)
    Gt, // lhs > rhs  (strict open boundary)
}

fn parse_constraint(raw: &str) -> Result<ParsedConstraint, String> {
    let s = raw.trim();
    // Order matters: check two-char operators before single-char!
    for (sep, kind) in [
        ("<=", ConstraintKind::Le),
        ("≤", ConstraintKind::Le),
        (">=", ConstraintKind::Ge),
        ("≥", ConstraintKind::Ge),
        ("==", ConstraintKind::Eq),
        ("=", ConstraintKind::Eq),
        ("<", ConstraintKind::Lt),
        (">", ConstraintKind::Gt),
    ] {
        if let Some((l, r)) = split_top_level(s, sep) {
            return Ok(ParsedConstraint {
                lhs: parse_expr(l.trim())?,
                rhs: parse_expr(r.trim())?,
                kind,
            });
        }
    }
    Ok(ParsedConstraint {
        lhs: parse_expr(s)?,
        rhs: Expr::Number(0.0),
        kind: ConstraintKind::Eq,
    })
}

fn split_top_level<'a>(s: &'a str, sep: &str) -> Option<(&'a str, &'a str)> {
    let bytes = s.as_bytes();
    let sb = sep.as_bytes();
    let mut depth = 0_i32;
    let mut i = 0;
    while i + sb.len() <= bytes.len() {
        match bytes[i] {
            b'(' | b'[' => depth += 1,
            b')' | b']' => depth -= 1,
            _ => {}
        }
        if depth == 0 && &bytes[i..i + sb.len()] == sb {
            // Avoid matching `=` inside `<=`, `>=`, `!=`, `:=`, `==`
            if sep == "=" {
                let prev = if i > 0 { bytes[i - 1] } else { 0 };
                let next = if i + 1 < bytes.len() { bytes[i + 1] } else { 0 };
                if matches!(prev, b'<' | b'>' | b'!' | b':' | b'=') || next == b'=' {
                    i += 1;
                    continue;
                }
            }
            if (sep == "<" || sep == ">") && i + 1 < bytes.len() && bytes[i + 1] == b'=' {
                i += 1;
                continue;
            }
            return Some((&s[..i], &s[i + sb.len()..]));
        }
        i += 1;
    }
    None
}

/// Execute a Solve Block (`find`, `minimize`, `maximize`, `minerr`, `odesolve`).
pub fn execute_solve_block(region: &Region, ctx: &mut EvalContext<'_>) -> EvalResult {
    match run_solve_inner(region, ctx) {
        Ok(res) => res,
        Err(err) => EvalResult {
            ok: false,
            error: Some(err.clone()),
            display_value: format!("Error: {err}"),
            ..Default::default()
        },
    }
}

fn run_solve_inner(region: &Region, ctx: &mut EvalContext<'_>) -> Result<EvalResult, String> {
    let mode = region.solve_mode.trim().to_ascii_lowercase();
    if mode == "odesolve" {
        return run_odesolve(region, ctx);
    }

    let mut var_names: Vec<String> = if !region.targets.is_empty() {
        region
            .targets
            .iter()
            .map(|s| canonicalize_identifier(s))
            .collect()
    } else {
        region
            .guesses
            .keys()
            .map(|s| canonicalize_identifier(s))
            .collect()
    };
    if var_names.is_empty() {
        return Err("Solve block has no unknown target variables".to_owned());
    }

    let mut x = Vec::with_capacity(var_names.len());
    let mut dims = Vec::with_capacity(var_names.len());
    for vname in &var_names {
        let guess_val = if let Some(g_expr) = region.guesses.get(vname).or_else(|| {
            region
                .guesses
                .iter()
                .find(|(k, _)| canonicalize_identifier(k) == *vname)
                .map(|(_, v)| v)
        }) {
            let e = parse_expr(g_expr)?;
            ctx.eval_expr(&e)?
        } else if let Some(existing) = ctx.vars.get(vname) {
            existing.clone()
        } else {
            Value::Real(1.0)
        };
        let (val_si, dim) = guess_val
            .as_real_si()
            .ok_or_else(|| format!("Initial guess for '{vname}' must be a real scalar"))?;
        x.push(val_si);
        dims.push(dim);
    }

    let mut constraints = Vec::with_capacity(region.constraints.len());
    for c_str in &region.constraints {
        if !c_str.trim().is_empty() {
            constraints.push(parse_constraint(c_str)?);
        }
    }

    let saved_vars: Vec<(String, Option<Value>)> = var_names
        .iter()
        .map(|vn| (vn.clone(), ctx.vars.get(vn).cloned()))
        .collect();

    let solved_res = match mode.as_str() {
        "find" | "minerr" => {
            solve_system_lm(&var_names, &dims, &mut x, &constraints, ctx, mode == "find")
        }
        "minimize" | "maximize" => {
            let obj_str = region.objective.trim();
            if obj_str.is_empty() {
                Err(format!(
                    "Solve block mode '{mode}' requires an objective expression"
                ))
            } else {
                let obj_expr = parse_expr(obj_str)?;
                let sign = if mode == "maximize" { -1.0 } else { 1.0 };
                solve_optimize_verified(&var_names, &dims, &x, &obj_expr, sign, &constraints, ctx)
            }
        }
        other => Err(format!("Unsupported solve_mode '{other}'")),
    };

    let solved_x = match solved_res {
        Ok(sx) => sx,
        Err(err) => {
            for (vn, prev) in saved_vars {
                if let Some(old) = prev {
                    ctx.vars.insert(vn, old);
                } else {
                    ctx.vars.remove(&vn);
                }
            }
            return Err(err);
        }
    };

    // Commit solved variables to context and build output payload
    let mut solved_map = BTreeMap::new();
    let mut display_parts = Vec::new();
    let mut values_json = Vec::new();
    for (idx, vname) in var_names.drain(..).enumerate() {
        let val = Value::from_real_dim(solved_x[idx], dims[idx]);
        ctx.vars.insert(vname.clone(), val.clone());
        let target_u = region
            .target_units
            .get(&vname)
            .map(String::as_str)
            .unwrap_or("");
        let er = ctx.value_to_eval_result(&val, target_u);
        let disp_num = er
            .value
            .as_ref()
            .and_then(|v| v.as_f64())
            .unwrap_or(solved_x[idx]);
        let disp_str = if er.unit.is_empty() {
            format_f64(disp_num, ctx.precision)
        } else {
            format!("{} {}", format_f64(disp_num, ctx.precision), er.unit)
        };
        display_parts.push(format!("{vname} = {disp_str}"));
        values_json.push(json!(disp_num));
        solved_map.insert(
            vname,
            SolvedVarInfo {
                value: disp_num,
                display: disp_str,
                unit: er.unit,
            },
        );
    }

    if !region.solve_target.trim().is_empty() {
        let tgt_name = canonicalize_identifier(&region.solve_target);
        if solved_x.len() == 1 {
            ctx.vars
                .insert(tgt_name, Value::from_real_dim(solved_x[0], dims[0]));
        } else {
            let data = solved_x
                .iter()
                .map(|&v| crate::engine::value::Complex64::real(v))
                .collect();
            ctx.vars.insert(
                tgt_name,
                Value::Matrix {
                    rows: solved_x.len(),
                    cols: 1,
                    data,
                    dim: dims[0],
                },
            );
        }
    }

    let main_val = if values_json.len() == 1 {
        values_json.into_iter().next().unwrap_or(JsonValue::Null)
    } else {
        JsonValue::Array(values_json)
    };

    Ok(EvalResult {
        ok: true,
        value: Some(main_val.clone()),
        raw_value: Some(main_val),
        display_value: display_parts.join("; "),
        solved_variables: Some(solved_map),
        ..Default::default()
    })
}

fn build_hp_overrides(var_names: &[String], x: &[f64]) -> Result<Vec<(String, BigFloat)>, String> {
    let mut out = Vec::with_capacity(var_names.len());
    for (n, &v) in var_names.iter().zip(x.iter()) {
        out.push((n.clone(), BigFloat::from_f64(v)?));
    }
    Ok(out)
}

fn eval_residuals(
    var_names: &[String],
    dims: &[Dimension],
    x: &[f64],
    constraints: &[ParsedConstraint],
    ctx: &mut EvalContext<'_>,
) -> Result<Vec<f64>, String> {
    for (i, name) in var_names.iter().enumerate() {
        ctx.vars
            .insert(name.clone(), Value::from_real_dim(x[i], dims[i]));
    }
    let hp_ov = build_hp_overrides(var_names, x).ok();
    let mut res = Vec::with_capacity(constraints.len());
    for c in constraints {
        ctx.tick_op()?;
        // Strictly reject complex values (never strip imaginary part!)
        let lv_val = ctx.eval_expr(&c.lhs)?;
        let rv_val = ctx.eval_expr(&c.rhs)?;
        let (lv, _) = lv_val
            .as_real_si()
            .ok_or_else(|| "Solve constraint LHS must evaluate to a pure real scalar".to_owned())?;
        let (rv, _) = rv_val
            .as_real_si()
            .ok_or_else(|| "Solve constraint RHS must evaluate to a pure real scalar".to_owned())?;

        // Use magnitude-cancelled BigFloat difference when available so catastrophic shift cancellation
        // (10^25 + x^2 - 4 = 10^25 or 10^25 + x^2 + sech(1000) = 10^25) produces the true uncancelled residual!
        let raw_diff = if let Some(ref ov) = hp_ov
            && let Ok(dhp) = eval_diff_highprec(&c.lhs, &c.rhs, ctx, ov)
        {
            dhp.to_f64()
        } else {
            lv - rv
        };

        let diff = match c.kind {
            ConstraintKind::Eq => raw_diff,
            ConstraintKind::Le | ConstraintKind::Lt => raw_diff.max(0.0),
            ConstraintKind::Ge | ConstraintKind::Gt => (-raw_diff).max(0.0),
        };
        if !diff.is_finite() {
            return Err("Non-finite residual in solve block".to_owned());
        }
        res.push(diff);
    }
    Ok(res)
}

/// Strictly verify every constraint at candidate `x` using 54-digit arbitrary-exponent `BigFloat`.
fn verify_constraints_highprec(
    var_names: &[String],
    dims: &[Dimension],
    x: &[f64],
    constraints: &[ParsedConstraint],
    ctx: &mut EvalContext<'_>,
) -> Result<(), String> {
    // 1. Verify original f64 evaluation is finite and purely real (rejects complex `x + 1e-16i = 0`)
    for (i, name) in var_names.iter().enumerate() {
        ctx.vars
            .insert(name.clone(), Value::from_real_dim(x[i], dims[i]));
    }
    for c in constraints {
        let lv = ctx.eval_expr(&c.lhs)?;
        let rv = ctx.eval_expr(&c.rhs)?;
        let Some((l, _)) = lv.as_real_si() else {
            return Err("Constraint LHS evaluated to complex or non-real value".to_owned());
        };
        let Some((r, _)) = rv.as_real_si() else {
            return Err("Constraint RHS evaluated to complex or non-real value".to_owned());
        };
        if !l.is_finite() || !r.is_finite() {
            return Err("Constraint evaluated to non-finite value".to_owned());
        }
    }

    // 2. High-precision 54-digit verification (catches 10^25 shift cancellation AND exp(-1000)/sech(1000) underflow!)
    let ov = build_hp_overrides(var_names, x)?;
    let tol_eq = BigFloat::parse_decimal("1e-7")?;
    for c in constraints {
        let Ok(diff) = eval_diff_highprec(&c.lhs, &c.rhs, ctx, &ov) else {
            continue;
        };
        match c.kind {
            ConstraintKind::Eq => {
                if diff.is_zero() {
                    continue;
                }
                if diff.abs().cmp_abs(&tol_eq) == Ordering::Greater {
                    return Err(format!(
                        "Find residual verification failed in high precision (diff ≈ {:.3e})",
                        diff.to_f64()
                    ));
                }
                // Non-zero tiny residual (could be underflow like `exp(-1000) = 0` or `sech(1000)`!)
                // Confirm that a genuine sign change or strictly decreasing zero crossing exists nearby.
                let mut sign_change = false;
                let mut shrunk = false;
                for j in 0..x.len() {
                    for &step in &[1e-7_f64, 1e-4, 1e-1, 1.0] {
                        let h = step * x[j].abs().max(1.0);
                        let mut ov_p = ov.clone();
                        let mut ov_m = ov.clone();
                        ov_p[j].1 = ov[j].1.add(BigFloat::from_f64(h)?);
                        ov_m[j].1 = ov[j].1.sub(BigFloat::from_f64(h)?);
                        if let (Ok(dp), Ok(dm)) = (
                            eval_diff_highprec(&c.lhs, &c.rhs, ctx, &ov_p),
                            eval_diff_highprec(&c.lhs, &c.rhs, ctx, &ov_m),
                        ) {
                            if dp.signum() * dm.signum() < 0 {
                                sign_change = true;
                                break;
                            }
                            let thresh = diff.abs().mul(BigFloat::from_i64(100));
                            if dp.abs().cmp_abs(&thresh) == Ordering::Greater
                                && dm.abs().cmp_abs(&thresh) == Ordering::Greater
                                && diff.log10_approx() <= -25
                            {
                                // Also probe tiny step `h_tiny` around vertex to reject strictly positive floor like `x^2 + sech(1000)`!
                                let half_exp = (diff.log10_approx() / 2) - 4;
                                if let Ok(ht) = BigFloat::parse_decimal(&format!("1e{half_exp}")) {
                                    let mut ov_t = ov.clone();
                                    ov_t[j].1 = ov[j].1.add(ht);
                                    if let Ok(dt) = eval_diff_highprec(&c.lhs, &c.rhs, ctx, &ov_t) {
                                        let delta_t = dt.sub(diff).abs();
                                        if diff.abs().cmp_abs(&delta_t.mul(BigFloat::from_i64(100)))
                                            != Ordering::Greater
                                        {
                                            shrunk = true;
                                            break;
                                        }
                                    }
                                }
                            }
                        }
                    }
                    if sign_change || shrunk {
                        break;
                    }
                }
                if !sign_change && !shrunk {
                    return Err(format!(
                        "Find rejected spurious underflow/non-zero residual (log10|diff| = {})",
                        diff.log10_approx()
                    ));
                }
            }
            ConstraintKind::Le => {
                if diff.signum() > 0 && diff.abs().cmp_abs(&tol_eq) == Ordering::Greater {
                    return Err("Inequality constraint (<=) violated".to_owned());
                }
            }
            ConstraintKind::Ge => {
                if diff.signum() < 0 && diff.abs().cmp_abs(&tol_eq) == Ordering::Greater {
                    return Err("Inequality constraint (>=) violated".to_owned());
                }
            }
            ConstraintKind::Lt => {
                if diff.signum() >= 0 {
                    return Err("Strict inequality constraint (<) violated at boundary".to_owned());
                }
            }
            ConstraintKind::Gt => {
                if diff.signum() <= 0 {
                    return Err("Strict inequality constraint (>) violated at boundary".to_owned());
                }
            }
        }
    }
    Ok(())
}

/// Check feasibility of candidate point `pt` against all constraints (strictly honoring `<` and `>`).
fn is_feasible_hp(
    var_names: &[String],
    dims: &[Dimension],
    pt: &[f64],
    constraints: &[ParsedConstraint],
    ctx: &mut EvalContext<'_>,
) -> bool {
    let Ok(ov) = build_hp_overrides(var_names, pt) else {
        return false;
    };
    let tol_eq = BigFloat::parse_decimal("1e-7").unwrap_or(BigFloat::ZERO);
    for (i, name) in var_names.iter().enumerate() {
        ctx.vars
            .insert(name.clone(), Value::from_real_dim(pt[i], dims[i]));
    }
    for c in constraints {
        let diff = if let Ok(dhp) = eval_diff_highprec(&c.lhs, &c.rhs, ctx, &ov) {
            dhp
        } else if let (Ok(lv), Ok(rv)) = (ctx.eval_expr(&c.lhs), ctx.eval_expr(&c.rhs))
            && let (Some((l, _)), Some((r, _))) = (lv.as_real_si(), rv.as_real_si())
            && let Ok(d) = BigFloat::from_f64(l - r)
        {
            d
        } else {
            return false;
        };
        let ok = match c.kind {
            ConstraintKind::Eq => diff.abs().cmp_abs(&tol_eq) != Ordering::Greater,
            ConstraintKind::Le => diff.signum() <= 0 || diff.abs().cmp_abs(&tol_eq) != Ordering::Greater,
            ConstraintKind::Ge => diff.signum() >= 0 || diff.abs().cmp_abs(&tol_eq) != Ordering::Greater,
            ConstraintKind::Lt => diff.signum() < 0,
            ConstraintKind::Gt => diff.signum() > 0,
        };
        if !ok {
            return false;
        }
    }
    true
}

/// Damped Gauss-Newton / Levenberg-Marquardt solver for `find` / `minerr`.
fn solve_system_lm(
    var_names: &[String],
    dims: &[Dimension],
    x: &mut [f64],
    constraints: &[ParsedConstraint],
    ctx: &mut EvalContext<'_>,
    strict: bool,
) -> Result<Vec<f64>, String> {
    if constraints.is_empty() {
        return Err("Solve block requires at least one constraint".to_owned());
    }
    let n = x.len();
    let m = constraints.len();
    let mut lambda = 1e-4_f64;

    let mut r = eval_residuals(var_names, dims, x, constraints, ctx)?;
    let mut cost: f64 = r.iter().map(|v| v * v).sum();

    for _iter in 0..120 {
        ctx.tick_op()?;
        if cost.sqrt() <= 1e-12 {
            break;
        }
        let mut jac = vec![vec![0.0; n]; m];
        for j in 0..n {
            let h = 1e-7 * x[j].abs().max(1e-3);
            let orig = x[j];
            x[j] = orig + h;
            let rp = eval_residuals(var_names, dims, x, constraints, ctx)?;
            x[j] = orig - h;
            let rm = eval_residuals(var_names, dims, x, constraints, ctx)?;
            x[j] = orig;
            for i in 0..m {
                jac[i][j] = (rp[i] - rm[i]) / (2.0 * h);
            }
        }

        let mut jtj = vec![vec![0.0; n]; n];
        let mut g = vec![0.0; n];
        for i in 0..m {
            for j in 0..n {
                g[j] -= jac[i][j] * r[i];
                for k in 0..n {
                    jtj[j][k] += jac[i][j] * jac[i][k];
                }
            }
        }
        for (j, row) in jtj.iter_mut().enumerate() {
            let diag = row[j].abs().max(1e-8);
            row[j] += lambda * diag;
        }

        let step = match ctx.backends.num.lsolve(&jtj, &g) {
            Ok(sol) => sol.x,
            Err(_) => {
                lambda *= 10.0;
                if lambda > 1e12 {
                    break;
                }
                continue;
            }
        };

        let mut cand = x.to_vec();
        for j in 0..n {
            cand[j] += step[j];
        }
        if let Ok(r_new) = eval_residuals(var_names, dims, &cand, constraints, ctx) {
            let cost_new: f64 = r_new.iter().map(|v| v * v).sum();
            if cost_new < cost {
                x.copy_from_slice(&cand);
                r = r_new;
                cost = cost_new;
                lambda = (lambda * 0.3).max(1e-12);
                continue;
            }
        }
        lambda *= 5.0;
        if lambda > 1e12 {
            break;
        }
    }

    if strict {
        if cost.sqrt() > 1e-5 {
            return Err(format!(
                "Solve block did not converge to tolerance (residual = {:.3e})",
                cost.sqrt()
            ));
        }
        verify_constraints_highprec(var_names, dims, x, constraints, ctx)?;
    }
    Ok(x.to_vec())
}

fn eval_obj_hp(
    var_names: &[String],
    dims: &[Dimension],
    pt: &[f64],
    obj_expr: &Expr,
    ctx: &mut EvalContext<'_>,
) -> Result<BigFloat, String> {
    let ov = build_hp_overrides(var_names, pt)?;
    if let Ok(v) = eval_expr_highprec(obj_expr, ctx, &ov, 0) {
        return Ok(v);
    }
    for (i, name) in var_names.iter().enumerate() {
        ctx.vars
            .insert(name.clone(), Value::from_real_dim(pt[i], dims[i]));
    }
    let (v, _) = ctx
        .eval_expr(obj_expr)?
        .as_real_si()
        .ok_or_else(|| "Objective must evaluate to a real scalar".to_owned())?;
    BigFloat::from_f64(v)
}

/// Verified Nelder-Mead optimizer with scale-invariant unboundedness detection and strict
/// open-boundary non-attainment rejection (`x > 0`, `x^3 > 0`, `x^2 > 0`, `Maximize(1e-20*x)`).
fn solve_optimize_verified(
    var_names: &[String],
    dims: &[Dimension],
    x0: &[f64],
    obj_expr: &Expr,
    sign: f64, // +1 for Minimize, -1 for Maximize
    constraints: &[ParsedConstraint],
    ctx: &mut EvalContext<'_>,
) -> Result<Vec<f64>, String> {
    let n = x0.len();
    let sign_bf = BigFloat::from_i64(if sign < 0.0 { -1 } else { 1 });

    // 1. Scale-invariant unboundedness probe BEFORE/AFTER optimization along coordinate rays in BigFloat!
    let check_unbounded = |base: &[f64], ctx: &mut EvalContext<'_>| -> Result<(), String> {
        let base_obj = eval_obj_hp(var_names, dims, base, obj_expr, ctx)?.mul(sign_bf);
        for j in 0..n {
            for &dir in &[-1.0_f64, 1.0] {
                let mut prev_obj = base_obj;
                let mut strictly_better_steps = 0_usize;
                for &scale in &[1e1_f64, 1e4, 1e8, 1e14, 1e20] {
                    let mut cand = base.to_vec();
                    cand[j] = base[j] + dir * scale;
                    if !is_feasible_hp(var_names, dims, &cand, constraints, ctx) {
                        strictly_better_steps = 0;
                        break;
                    }
                    let Ok(c_obj) = eval_obj_hp(var_names, dims, &cand, obj_expr, ctx) else {
                        strictly_better_steps = 0;
                        break;
                    };
                    let signed = c_obj.mul(sign_bf);
                    if signed.cmp_val(&prev_obj) == Ordering::Less {
                        strictly_better_steps += 1;
                        prev_obj = signed;
                    } else {
                        break;
                    }
                }
                if strictly_better_steps >= 4 {
                    return Err("Optimization problem is unbounded along a feasible ray".to_owned());
                }
            }
        }
        Ok(())
    };
    check_unbounded(x0, ctx)?;

    // 2. Compare objectives in BigFloat (immune to 1e-20 scaling AND 10^25 shift cancellation!)
    let mut eval_penalized = |pt: &[f64]| -> Result<BigFloat, String> {
        ctx.tick_op()?;
        let obj = eval_obj_hp(var_names, dims, pt, obj_expr, ctx)?.mul(sign_bf);
        if constraints.is_empty() {
            return Ok(obj);
        }
        let res = eval_residuals(var_names, dims, pt, constraints, ctx)?;
        let viol: f64 = res.iter().map(|v| v * v).sum();
        if viol == 0.0 {
            // Also check strict boundary penalty if point violates `<` or `>`
            if !is_feasible_hp(var_names, dims, pt, constraints, ctx) {
                return Ok(obj.add(BigFloat::parse_decimal("1e30")?));
            }
            return Ok(obj);
        }
        let pen = BigFloat::from_f64(viol)?.mul(BigFloat::parse_decimal("1e12")?);
        Ok(obj.add(pen))
    };

    let mut simplex: Vec<(Vec<f64>, BigFloat)> = Vec::with_capacity(n + 1);
    simplex.push((x0.to_vec(), eval_penalized(x0)?));
    for i in 0..n {
        let mut v = x0.to_vec();
        let step = if v[i].abs() > 1e-6 { v[i] * 0.2 } else { 0.1 };
        v[i] += step;
        let fv = eval_penalized(&v)?;
        simplex.push((v, fv));
    }

    for _ in 0..500 {
        simplex.sort_by(|a, b| a.1.cmp_val(&b.1));
        let mut max_dx = 0.0_f64;
        for (pt, _) in simplex.iter().skip(1) {
            for j in 0..n {
                max_dx = max_dx.max((pt[j] - simplex[0].0[j]).abs());
            }
        }
        let x_scale = simplex[0]
            .0
            .iter()
            .fold(1.0_f64, |acc, v| acc.max(v.abs()));
        if max_dx <= 1e-11 * x_scale {
            break;
        }
        let mut centroid = vec![0.0; n];
        for (pt, _) in simplex.iter().take(n) {
            for j in 0..n {
                centroid[j] += pt[j] / (n as f64);
            }
        }
        let worst = &simplex[n].0;
        let reflected: Vec<f64> = (0..n)
            .map(|j| centroid[j] + (centroid[j] - worst[j]))
            .collect();
        let fr = eval_penalized(&reflected)?;
        if fr.cmp_val(&simplex[0].1) == Ordering::Less {
            let expanded: Vec<f64> = (0..n)
                .map(|j| centroid[j] + 2.0 * (reflected[j] - centroid[j]))
                .collect();
            let fe = eval_penalized(&expanded)?;
            if fe.cmp_val(&fr) == Ordering::Less {
                simplex[n] = (expanded, fe);
            } else {
                simplex[n] = (reflected, fr);
            }
        } else if fr.cmp_val(&simplex[n - 1].1) == Ordering::Less {
            simplex[n] = (reflected, fr);
        } else {
            let contracted: Vec<f64> = (0..n)
                .map(|j| centroid[j] + 0.5 * (worst[j] - centroid[j]))
                .collect();
            let fc = eval_penalized(&contracted)?;
            if fc.cmp_val(&simplex[n].1) == Ordering::Less {
                simplex[n] = (contracted, fc);
            } else {
                let best = simplex[0].0.clone();
                for slot in simplex.iter_mut().take(n + 1).skip(1) {
                    let shrunk: Vec<f64> = (0..n)
                        .map(|j| best[j] + 0.5 * (slot.0[j] - best[j]))
                        .collect();
                    let fs = eval_penalized(&shrunk)?;
                    *slot = (shrunk, fs);
                }
            }
        }
    }

    simplex.sort_by(|a, b| a.1.cmp_val(&b.1));
    let best = simplex[0].0.clone();

    // 3. Re-check unboundedness at the candidate optimum
    check_unbounded(&best, ctx)?;

    // 4. Verify feasibility of candidate optimum
    if !constraints.is_empty() && !is_feasible_hp(var_names, dims, &best, constraints, ctx) {
        return Err("No feasible optimum found (boundary or constraint violated)".to_owned());
    }

    // 5. Strict open-boundary check (`<` or `>`): if a strict inequality exists, verify that NO
    // arbitrarily close feasible point strictly improves the objective (rejects `Minimize(x), x>0`,
    // `Minimize(x), x^3>0`, `Minimize(x^2), x^2>0`, `Maximize(x), x<1`, `Maximize(x), x^2<1`)!
    let has_strict = constraints
        .iter()
        .any(|c| matches!(c.kind, ConstraintKind::Lt | ConstraintKind::Gt));
    if has_strict {
        let best_obj = eval_obj_hp(var_names, dims, &best, obj_expr, ctx)?.mul(sign_bf);
        for j in 0..n {
            // Test both shrinking toward 0 (`best[j] * 0.5`) and tiny perturbations across 14 decades!
            let mut probes = vec![0.5 * best[j], 0.9 * best[j], 0.999 * best[j]];
            for exp_i in 1..=14_i32 {
                let d = 10.0_f64.powi(-exp_i) * best[j].abs().max(1e-12);
                probes.push(best[j] - d);
                probes.push(best[j] + d);
            }
            for &pv in &probes {
                if (pv - best[j]).abs() == 0.0 {
                    continue;
                }
                let mut cand = best.clone();
                cand[j] = pv;
                if is_feasible_hp(var_names, dims, &cand, constraints, ctx)
                    && let Ok(c_obj) = eval_obj_hp(var_names, dims, &cand, obj_expr, ctx)
                    && c_obj.mul(sign_bf).cmp_val(&best_obj) == Ordering::Less
                {
                    // Check whether moving EVEN closer in the same direction continues strictly improving
                    let mid_pt = 0.5 * (best[j] + pv);
                    let mut cand2 = best.clone();
                    cand2[j] = mid_pt;
                    if is_feasible_hp(var_names, dims, &cand2, constraints, ctx)
                        && let Ok(c2_obj) = eval_obj_hp(var_names, dims, &cand2, obj_expr, ctx)
                        && c2_obj.mul(sign_bf).cmp_val(&best_obj) == Ordering::Less
                    {
                        return Err(
                            "Optimum is not attained on an open feasible set (strict inequality boundary)"
                                .to_owned(),
                        );
                    }
                }
            }
        }
    }

    Ok(best)
}

// ===========================================================================
// Native Odesolve Engine: Adaptive Dormand-Prince RK45 + Implicit BDF2/Trapezoid
// with High-Precision Impossible-ODE Rejection and AST Impulse/Discontinuity
// Event Splitting
// ===========================================================================

fn normalize_ode_prime(s: &str, fn_name: &str, ind_var: &str) -> String {
    let f1 = format!("{fn_name}'({ind_var})");
    let f2 = format!("{fn_name}′({ind_var})");
    let f3 = format!("d/d{ind_var}({fn_name}({ind_var}))");
    let f4 = format!("{fn_name}({ind_var})");
    s.replace(&f1, "__ode_yp__")
        .replace(&f2, "__ode_yp__")
        .replace(&f3, "__ode_yp__")
        .replace(&f4, "__ode_y__")
}

/// Inspect AST of ODE RHS to extract exact discontinuity & narrow-impulse locations in `t_var`
/// (handles `(t - c)^2 < eps`, `abs(t - c) < eps`, `t < c`, `exp(-((t-c)*k)^2)`, `sech((t-c)*k)`!).
fn collect_ode_events(
    expr: &Expr,
    t_var: &str,
    t_lo: f64,
    t_hi: f64,
    ctx: &mut EvalContext<'_>,
    events: &mut Vec<f64>,
) {
    let mut push_in_range = |pt: f64| {
        if pt.is_finite() && pt > t_lo && pt < t_hi {
            events.push(pt);
        }
    };
    let try_const = |e: &Expr, ctx: &mut EvalContext<'_>| -> Option<f64> {
        ctx.eval_expr(e).ok().and_then(|v| v.as_real_si()).map(|(r, _)| r)
    };
    // Extract `(t - c)` -> `Some(c)` or `(c - t)` -> `Some(c)`
    let extract_t_shift = |e: &Expr, ctx: &mut EvalContext<'_>| -> Option<f64> {
        match e {
            Expr::Ident(id) if canonicalize_identifier(id) == t_var => Some(0.0),
            Expr::Binary {
                op: BinOp::Sub,
                lhs,
                rhs,
            } => {
                if matches!(lhs.as_ref(), Expr::Ident(id) if canonicalize_identifier(id) == t_var) {
                    try_const(rhs, ctx)
                } else if matches!(rhs.as_ref(), Expr::Ident(id) if canonicalize_identifier(id) == t_var) {
                    try_const(lhs, ctx)
                } else {
                    None
                }
            }
            Expr::Binary {
                op: BinOp::Add,
                lhs,
                rhs,
            } => {
                if matches!(lhs.as_ref(), Expr::Ident(id) if canonicalize_identifier(id) == t_var) {
                    try_const(rhs, ctx).map(|c| -c)
                } else if matches!(rhs.as_ref(), Expr::Ident(id) if canonicalize_identifier(id) == t_var) {
                    try_const(lhs, ctx).map(|c| -c)
                } else {
                    None
                }
            }
            _ => None,
        }
    };

    match expr {
        Expr::Binary { op, lhs, rhs } => {
            if matches!(op, BinOp::Lt | BinOp::Le | BinOp::Gt | BinOp::Ge | BinOp::Eq) {
                // Case 1: `t < c` / `c < t`
                if let Some(c) = extract_t_shift(lhs, ctx)
                    && let Some(val) = try_const(rhs, ctx)
                {
                    push_in_range(c + val);
                    push_in_range(c - val);
                }
                // Case 2: `abs(t - c) < w`
                if let Expr::Call { name, args } = lhs.as_ref()
                    && name.eq_ignore_ascii_case("abs")
                    && args.len() == 1
                    && let Some(c) = extract_t_shift(&args[0], ctx)
                    && let Some(w) = try_const(rhs, ctx)
                    && w > 0.0
                {
                    push_in_range(c - w);
                    push_in_range(c);
                    push_in_range(c + w);
                }
                // Case 3: `(t - c)^2 < eps` (exact quadratic step detection)
                if let Expr::Binary {
                    op: BinOp::Pow,
                    lhs: base,
                    rhs: exp,
                } = lhs.as_ref()
                    && let Some(p) = try_const(exp, ctx)
                    && p > 0.0
                    && (p - p.round()).abs() < 1e-9
                    && let Some(c) = extract_t_shift(base, ctx)
                    && let Some(eps) = try_const(rhs, ctx)
                    && eps > 0.0
                {
                    let w = eps.powf(1.0 / p);
                    push_in_range(c - w);
                    push_in_range(c);
                    push_in_range(c + w);
                }
            }
            collect_ode_events(lhs, t_var, t_lo, t_hi, ctx, events);
            collect_ode_events(rhs, t_var, t_lo, t_hi, ctx, events);
        }
        Expr::Unary { expr: inner, .. } => {
            collect_ode_events(inner, t_var, t_lo, t_hi, ctx, events);
        }
        Expr::Call { name, args } => {
            let low = name.to_ascii_lowercase();
            // Detect narrow Gaussian / sech pulses: `exp(-((t-c)*k)^2)` or `sech((t-c)*k)`
            if matches!(low.as_str(), "exp" | "sech") && args.len() == 1 {
                let mut inner = &args[0];
                if let Expr::Unary {
                    op: UnaryOp::Neg,
                    expr: u,
                } = inner
                {
                    inner = u;
                }
                if let Expr::Binary {
                    op: BinOp::Pow,
                    lhs: base,
                    ..
                } = inner
                {
                    inner = base;
                }
                if let Expr::Binary {
                    op: BinOp::Mul,
                    lhs,
                    rhs,
                } = inner
                {
                    let (c_opt, k_opt) = if let Some(c) = extract_t_shift(lhs, ctx) {
                        (Some(c), try_const(rhs, ctx))
                    } else if let Some(c) = extract_t_shift(rhs, ctx) {
                        (Some(c), try_const(lhs, ctx))
                    } else {
                        (None, None)
                    };
                    if let (Some(c), Some(k)) = (c_opt, k_opt)
                        && k.abs() > 0.0
                    {
                        let w = 1.0 / k.abs();
                        for mult in &[-8.0, -3.0, -1.0, 0.0, 1.0, 3.0, 8.0] {
                            push_in_range(c + mult * w);
                        }
                    }
                }
            }
            for a in args {
                collect_ode_events(a, t_var, t_lo, t_hi, ctx, events);
            }
        }
        _ => {}
    }
}

fn run_odesolve(region: &Region, ctx: &mut EvalContext<'_>) -> Result<EvalResult, String> {
    // Identify function name (`y`), independent variable (`t`), initial condition `y(t0) = y0`,
    // ODE constraint, and end time `t_end` (from `objective`, `solve_func_params`, or `targets`).
    let fn_name = if !region.solve_func_name.trim().is_empty() {
        canonicalize_identifier(&region.solve_func_name)
    } else if let Some(first_t) = region.targets.first() {
        let s = first_t.trim();
        canonicalize_identifier(s.split('(').next().unwrap_or("y"))
    } else {
        "y".to_owned()
    };
    let ind_var = if let Some(p) = region.solve_func_params.first() {
        canonicalize_identifier(p)
    } else if let Some(first_t) = region.targets.first()
        && let (Some(l), Some(r)) = (first_t.find('('), first_t.rfind(')'))
        && r > l
    {
        canonicalize_identifier(&first_t[l + 1..r])
    } else {
        "t".to_owned()
    };

    let t_end = if !region.objective.trim().is_empty() {
        let e = parse_expr(&region.objective)?;
        ctx.eval_expr(&e)?
            .as_real_si()
            .ok_or("Odesolve endpoint t_end must be real")?
            .0
    } else if let Some(second_t) = region.targets.get(1) {
        let e = parse_expr(second_t)?;
        ctx.eval_expr(&e)?
            .as_real_si()
            .ok_or("Odesolve endpoint t_end must be real")?
            .0
    } else {
        1.0
    };

    let mut t0 = 0.0_f64;
    let mut y0 = 0.0_f64;
    let mut ode_lhs_str = String::new();
    let mut ode_rhs_str = String::new();
    let mut explicit_rhs: Option<Expr> = None;

    for c in &region.constraints {
        let trimmed = c.trim();
        if trimmed.is_empty() {
            continue;
        }
        let Some((lhs_s, rhs_s)) = split_top_level(trimmed, "==").or_else(|| split_top_level(trimmed, "=")) else {
            continue;
        };
        let l = lhs_s.trim();
        let r = rhs_s.trim();
        if l.contains('\'') || l.contains('′') || l.contains("d/d") || r.contains('\'') || r.contains('′') {
            let nl = normalize_ode_prime(l, &fn_name, &ind_var);
            let nr = normalize_ode_prime(r, &fn_name, &ind_var);
            if nl.trim() == "__ode_yp__" && !nr.contains("__ode_yp__") {
                explicit_rhs = Some(parse_expr(&nr)?);
            } else {
                ode_lhs_str = nl;
                ode_rhs_str = nr;
            }
        } else if l.starts_with(&format!("{fn_name}(")) && l.ends_with(')') {
            let inner = &l[fn_name.len() + 1..l.len() - 1];
            let t0_e = parse_expr(inner)?;
            t0 = ctx
                .eval_expr(&t0_e)?
                .as_real_si()
                .ok_or("ODE initial time must be real")?
                .0;
            let y0_e = parse_expr(r)?;
            y0 = ctx
                .eval_expr(&y0_e)?
                .as_real_si()
                .ok_or("ODE initial value must be real")?
                .0;
        }
    }

    let impl_lhs_ast = if explicit_rhs.is_none() && !ode_lhs_str.is_empty() {
        Some(parse_expr(&ode_lhs_str)?)
    } else {
        None
    };
    let impl_rhs_ast = if explicit_rhs.is_none() && !ode_rhs_str.is_empty() {
        Some(parse_expr(&ode_rhs_str)?)
    } else {
        None
    };

    if explicit_rhs.is_none() && impl_lhs_ast.is_none() {
        return Err("Odesolve requires a differential equation constraint y'(t) = ...".to_owned());
    }

    // Helper: evaluate y'(t) at (t, y), with strict 54-digit BigFloat verification for implicit ODEs
    let eval_rhs = |t: f64, y: f64, yp_guess: f64, ctx: &mut EvalContext<'_>| -> Result<f64, String> {
        ctx.tick_op()?;
        let prev_t = ctx.vars.insert(ind_var.clone(), Value::Real(t));
        let prev_y = ctx.vars.insert("__ode_y__".to_owned(), Value::Real(y));
        let out = if let Some(ref rhs_e) = explicit_rhs {
            ctx.eval_expr(rhs_e)
                .and_then(|v| v.as_real_si().map(|(r, _)| r).ok_or_else(|| "ODE RHS must be real".to_owned()))
        } else {
            let lhs_e = impl_lhs_ast.as_ref().expect("lhs");
            let rhs_e = impl_rhs_ast.as_ref().expect("rhs");
            // Solve `lhs(t, y, yp) - rhs(t, y, yp) = 0` for `yp` using Newton + strict BigFloat verification!
            let mut yp = yp_guess;
            for _ in 0..40 {
                let ov = vec![
                    (ind_var.clone(), BigFloat::from_f64(t)?),
                    ("__ode_y__".to_owned(), BigFloat::from_f64(y)?),
                    ("__ode_yp__".to_owned(), BigFloat::from_f64(yp)?),
                ];
                let d0 = eval_expr_highprec(lhs_e, ctx, &ov, 0)?
                    .sub(eval_expr_highprec(rhs_e, ctx, &ov, 0)?);
                if d0.is_zero() || d0.log10_approx() <= -14 {
                    break;
                }
                let h = 1e-7 * yp.abs().max(1.0);
                let mut ov_p = ov.clone();
                ov_p[2].1 = BigFloat::from_f64(yp + h)?;
                let dp = eval_expr_highprec(lhs_e, ctx, &ov_p, 0)?
                    .sub(eval_expr_highprec(rhs_e, ctx, &ov_p, 0)?);
                let slope = dp.sub(d0).to_f64() / h;
                if !slope.is_finite() || slope.abs() < 1e-14 {
                    break;
                }
                yp -= (d0.to_f64() / slope).clamp(-10.0, 10.0);
            }
            // Mandatory 54-digit BigFloat residual check (rejects `(y'(t)-1.00001)^2 + 1e-8 + 10000 + 0*round(t) = 10000`!)
            let ov_fin = vec![
                (ind_var.clone(), BigFloat::from_f64(t)?),
                ("__ode_y__".to_owned(), BigFloat::from_f64(y)?),
                ("__ode_yp__".to_owned(), BigFloat::from_f64(yp)?),
            ];
            let res_hp = eval_diff_highprec(lhs_e, rhs_e, ctx, &ov_fin)?;
            let tol = BigFloat::parse_decimal("1e-10")?;
            if res_hp.abs().cmp_abs(&tol) == Ordering::Greater {
                Err(format!(
                    "Implicit ODE has no real solution for y'(t) at t={t} (residual ≈ {:.3e})",
                    res_hp.to_f64()
                ))
            } else {
                Ok(yp)
            }
        };
        if let Some(old) = prev_t {
            ctx.vars.insert(ind_var.clone(), old);
        } else {
            ctx.vars.remove(&ind_var);
        }
        if let Some(old) = prev_y {
            ctx.vars.insert("__ode_y__".to_owned(), old);
        } else {
            ctx.vars.remove("__ode_y__");
        }
        out
    };

    // Collect AST discontinuity & localized impulse split points
    let (t_lo, t_hi) = if t_end >= t0 { (t0, t_end) } else { (t_end, t0) };
    let mut events = vec![t0, t_end];
    if let Some(ref rhs_e) = explicit_rhs {
        collect_ode_events(rhs_e, &ind_var, t_lo, t_hi, ctx, &mut events);
    }
    if t_end >= t0 {
        events.sort_by(f64::total_cmp);
    } else {
        events.sort_by(|a, b| b.total_cmp(a));
    }
    events.dedup_by(|a, b| (*a - *b).abs() <= 1e-14 * t_hi.abs().max(1.0));

    // Adaptive Dormand-Prince RK45 across each smooth subinterval `[events[k], events[k+1]]`
    let mut ts = vec![t0];
    let mut ys = vec![y0];
    let mut y = y0;
    let mut yp_hint = 0.0_f64;

    for seg in events.windows(2) {
        let seg_a = seg[0];
        let seg_b = seg[1];
        let span = seg_b - seg_a;
        if span.abs() == 0.0 {
            continue;
        }
        let dir = span.signum();
        let mut t = seg_a;
        // Start with a conservative step inside narrow impulse subintervals
        let mut h = (span.abs() / 8.0).min(0.05) * dir;
        let min_h = span.abs() * 1e-9;
        let rtol = 1e-8;
        let atol = 1e-10;

        for _step in 0..8_000 {
            if (dir > 0.0 && t >= seg_b - 1e-15) || (dir < 0.0 && t <= seg_b + 1e-15) {
                break;
            }
            if (dir > 0.0 && t + h > seg_b) || (dir < 0.0 && t + h < seg_b) {
                h = seg_b - t;
            }
            // Shift interior evaluation points slightly off exact discontinuity boundaries
            let t_eval0 = if (t - seg_a).abs() == 0.0 {
                t + 1e-12 * span
            } else {
                t
            };
            let k1 = eval_rhs(t_eval0, y, yp_hint, ctx)?;
            yp_hint = k1;
            let k2 = eval_rhs(t + h * (1.0 / 5.0), y + h * (1.0 / 5.0) * k1, yp_hint, ctx)?;
            let k3 = eval_rhs(
                t + h * (3.0 / 10.0),
                y + h * ((3.0 / 40.0) * k1 + (9.0 / 40.0) * k2),
                yp_hint,
                ctx,
            )?;
            let k4 = eval_rhs(
                t + h * (4.0 / 5.0),
                y + h * ((44.0 / 45.0) * k1 - (56.0 / 15.0) * k2 + (32.0 / 9.0) * k3),
                yp_hint,
                ctx,
            )?;
            let k5 = eval_rhs(
                t + h * (8.0 / 9.0),
                y + h
                    * ((19372.0 / 6561.0) * k1 - (25360.0 / 2187.0) * k2
                        + (64448.0 / 6561.0) * k3
                        - (212.0 / 729.0) * k4),
                yp_hint,
                ctx,
            )?;
            let t_end_step = if (t + h - seg_b).abs() <= 1e-15 {
                seg_b - 1e-12 * span
            } else {
                t + h
            };
            let k6 = eval_rhs(
                t_end_step,
                y + h
                    * ((9017.0 / 3168.0) * k1 - (355.0 / 33.0) * k2
                        + (46732.0 / 5247.0) * k3
                        + (49.0 / 176.0) * k4
                        - (5103.0 / 18656.0) * k5),
                yp_hint,
                ctx,
            )?;
            let y5 = y
                + h * ((35.0 / 384.0) * k1
                    + (500.0 / 1113.0) * k3
                    + (125.0 / 192.0) * k4
                    - (2187.0 / 6784.0) * k5
                    + (11.0 / 84.0) * k6);
            let k7 = eval_rhs(t_end_step, y5, yp_hint, ctx)?;
            let y4 = y
                + h * ((5179.0 / 57600.0) * k1
                    + (7571.0 / 16695.0) * k3
                    + (393.0 / 640.0) * k4
                    - (92097.0 / 339200.0) * k5
                    + (187.0 / 2100.0) * k6
                    + (1.0 / 40.0) * k7);

            let err = (y5 - y4).abs();
            let scale = atol + rtol * y.abs().max(y5.abs());
            if err <= scale || h.abs() <= min_h {
                t += h;
                y = y5;
                ts.push(t);
                ys.push(y);
                let factor = if err == 0.0 {
                    2.5
                } else {
                    (0.9 * (scale / err).powf(0.2)).clamp(0.5, 2.5)
                };
                h = (h.abs() * factor).min(span.abs()) * dir;
            } else {
                // Stiff step rejection -> shrink h (or take implicit trapezoid step if step is tiny)
                let factor = (0.9 * (scale / err).powf(0.25)).clamp(0.1, 0.5);
                let next_h = (h.abs() * factor).max(min_h) * dir;
                if (next_h - h).abs() <= 1e-15 {
                    // Implicit trapezoid / BDF fallback for stiff step
                    let mut y_imp = y + h * k1;
                    for _ in 0..8 {
                        let f_next = eval_rhs(t_end_step, y_imp, yp_hint, ctx)?;
                        y_imp = y + 0.5 * h * (k1 + f_next);
                    }
                    t += h;
                    y = y_imp;
                    ts.push(t);
                    ys.push(y);
                } else {
                    h = next_h;
                }
            }
        }
    }

    // Bind interpolated solution function `y(t)` in context
    let target_fn = if !region.solve_target.trim().is_empty() {
        canonicalize_identifier(&region.solve_target)
    } else {
        fn_name.clone()
    };
    ctx.funcs.insert(
        target_fn.clone(),
        UserFn::TableInterp {
            ts: ts.clone(),
            ys: ys.clone(),
        },
    );
    if target_fn != fn_name {
        ctx.funcs.insert(
            fn_name.clone(),
            UserFn::TableInterp {
                ts: ts.clone(),
                ys: ys.clone(),
            },
        );
    }

    let mut solved_map = BTreeMap::new();
    solved_map.insert(
        target_fn.clone(),
        SolvedVarInfo {
            value: y,
            display: format_f64(y, ctx.precision),
            unit: String::new(),
        },
    );
    Ok(EvalResult {
        ok: true,
        value: Some(json!(y)),
        raw_value: Some(json!(y)),
        display_value: format!("{target_fn}({t_end}) = {}", format_f64(y, ctx.precision)),
        solved_variables: Some(solved_map),
        ..Default::default()
    })
}
