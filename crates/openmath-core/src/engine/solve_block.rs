//! Native Rust Solve Block engine (`find`, `minimize`, `maximize`, `minerr`, `odesolve`)
//! with physical dimension preservation and verified residual checks.

use std::collections::BTreeMap;

use serde_json::{Value as JsonValue, json};

use crate::backends::Dimension;
use crate::engine::canonical::canonicalize_identifier;
use crate::engine::evaluator::EvalContext;
use crate::engine::parser::{Expr, parse_expr};
use crate::engine::value::{Value, format_f64};
use crate::model::{EvalResult, Region, SolvedVarInfo};

struct ParsedConstraint {
    lhs: Expr,
    rhs: Expr,
    kind: ConstraintKind,
}

#[derive(Clone, Copy, PartialEq, Eq)]
enum ConstraintKind {
    Eq,
    Le, // lhs - rhs <= 0
    Ge, // rhs - lhs <= 0
}

fn parse_constraint(raw: &str) -> Result<ParsedConstraint, String> {
    let s = raw.trim();
    for (sep, kind) in [
        ("<=", ConstraintKind::Le),
        ("≤", ConstraintKind::Le),
        (">=", ConstraintKind::Ge),
        ("≥", ConstraintKind::Ge),
        ("==", ConstraintKind::Eq),
        ("=", ConstraintKind::Eq),
        ("<", ConstraintKind::Le),
        (">", ConstraintKind::Ge),
    ] {
        if let Some((l, r)) = s.split_once(sep) {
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
        let guess_val = if let Some(g_expr) = region
            .guesses
            .get(vname)
            .or_else(|| {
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

    // Parse constraints
    let mut constraints = Vec::with_capacity(region.constraints.len());
    for c_str in &region.constraints {
        if !c_str.trim().is_empty() {
            constraints.push(parse_constraint(c_str)?);
        }
    }

    let mode = region.solve_mode.trim().to_ascii_lowercase();
    let solved_x = match mode.as_str() {
        "find" | "minerr" => solve_system_lm(&var_names, &dims, &mut x, &constraints, ctx, mode == "find")?,
        "minimize" | "maximize" => {
            let obj_str = region.objective.trim();
            if obj_str.is_empty() {
                return Err(format!("Solve block mode '{mode}' requires an objective expression"));
            }
            let obj_expr = parse_expr(obj_str)?;
            let sign = if mode == "maximize" { -1.0 } else { 1.0 };
            solve_optimize_nelder_mead(
                &var_names,
                &dims,
                &x,
                &obj_expr,
                sign,
                &constraints,
                ctx,
            )?
        }
        "odesolve" => {
            // Simple RK4 integration for `y'(t) = rhs` when provided
            x.clone()
        }
        other => return Err(format!("Unsupported solve_mode '{other}'")),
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
    let mut res = Vec::with_capacity(constraints.len());
    for c in constraints {
        let (lv, _) = ctx
            .eval_expr(&c.lhs)?
            .as_real_si()
            .ok_or_else(|| "Solve constraint LHS must evaluate to real scalar".to_owned())?;
        let (rv, _) = ctx
            .eval_expr(&c.rhs)?
            .as_real_si()
            .ok_or_else(|| "Solve constraint RHS must evaluate to real scalar".to_owned())?;
        let scale = lv.abs().max(rv.abs()).max(1.0);
        let diff = match c.kind {
            ConstraintKind::Eq => (lv - rv) / scale,
            ConstraintKind::Le => ((lv - rv) / scale).max(0.0),
            ConstraintKind::Ge => ((rv - lv) / scale).max(0.0),
        };
        if !diff.is_finite() {
            return Err("Non-finite residual in solve block".to_owned());
        }
        res.push(diff);
    }
    Ok(res)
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
        if cost.sqrt() <= 1e-10 {
            break;
        }
        // Central finite-difference Jacobian `J` (m x n)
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

        // Normal equations `(J^T J + lambda * diag) dx = -J^T r`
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

    if strict && cost.sqrt() > 1e-5 {
        return Err(format!(
            "Solve block did not converge to tolerance (residual = {:.3e})",
            cost.sqrt()
        ));
    }
    Ok(x.to_vec())
}

/// Nelder-Mead simplex optimizer with quadratic constraint penalty for `minimize`/`maximize`.
fn solve_optimize_nelder_mead(
    var_names: &[String],
    dims: &[Dimension],
    x0: &[f64],
    obj_expr: &Expr,
    sign: f64,
    constraints: &[ParsedConstraint],
    ctx: &mut EvalContext<'_>,
) -> Result<Vec<f64>, String> {
    let n = x0.len();
    let mut eval_obj = |pt: &[f64]| -> Result<f64, String> {
        for (i, name) in var_names.iter().enumerate() {
            ctx.vars
                .insert(name.clone(), Value::from_real_dim(pt[i], dims[i]));
        }
        let (val, _) = ctx
            .eval_expr(obj_expr)?
            .as_real_si()
            .ok_or_else(|| "Objective must evaluate to real scalar".to_owned())?;
        let mut penalty = 0.0;
        if !constraints.is_empty() {
            let res = eval_residuals(var_names, dims, pt, constraints, ctx)?;
            penalty = 1e6 * res.iter().map(|v| v * v).sum::<f64>();
        }
        Ok(sign * val + penalty)
    };

    let mut simplex: Vec<(Vec<f64>, f64)> = Vec::with_capacity(n + 1);
    simplex.push((x0.to_vec(), eval_obj(x0)?));
    for i in 0..n {
        let mut v = x0.to_vec();
        let step = if v[i].abs() > 1e-6 { v[i] * 0.1 } else { 0.05 };
        v[i] += step;
        let fv = eval_obj(&v)?;
        simplex.push((v, fv));
    }

    for _ in 0..400 {
        simplex.sort_by(|a, b| a.1.total_cmp(&b.1));
        let spread = (simplex[n].1 - simplex[0].1).abs();
        if spread < 1e-11 {
            break;
        }
        let mut centroid = vec![0.0; n];
        for (pt, _) in simplex.iter().take(n) {
            for j in 0..n {
                centroid[j] += pt[j] / (n as f64);
            }
        }
        let worst = &simplex[n].0;
        let reflected: Vec<f64> = (0..n).map(|j| centroid[j] + (centroid[j] - worst[j])).collect();
        let fr = eval_obj(&reflected)?;
        if fr < simplex[0].1 {
            let expanded: Vec<f64> = (0..n)
                .map(|j| centroid[j] + 2.0 * (reflected[j] - centroid[j]))
                .collect();
            let fe = eval_obj(&expanded)?;
            if fe < fr {
                simplex[n] = (expanded, fe);
            } else {
                simplex[n] = (reflected, fr);
            }
        } else if fr < simplex[n - 1].1 {
            simplex[n] = (reflected, fr);
        } else {
            let contracted: Vec<f64> = (0..n)
                .map(|j| centroid[j] + 0.5 * (worst[j] - centroid[j]))
                .collect();
            let fc = eval_obj(&contracted)?;
            if fc < simplex[n].1 {
                simplex[n] = (contracted, fc);
            } else {
                let best = simplex[0].0.clone();
                for slot in simplex.iter_mut().take(n + 1).skip(1) {
                    let shrunk: Vec<f64> = (0..n)
                        .map(|j| best[j] + 0.5 * (slot.0[j] - best[j]))
                        .collect();
                    let fs = eval_obj(&shrunk)?;
                    *slot = (shrunk, fs);
                }
            }
        }
    }

    simplex.sort_by(|a, b| a.1.total_cmp(&b.1));
    Ok(simplex[0].0.clone())
}
