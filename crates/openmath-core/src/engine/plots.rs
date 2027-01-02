//! Pure-Rust structured plot data generator for Web UI (`Plot2D` / `XY`, `Polar`,
//! `Histogram`, `Boxplot`, and `3D Surface` / `Contour` JSON payloads).

use serde_json::{Value as JsonValue, json};

use crate::backends::Dimension;
use crate::engine::canonical::canonicalize_identifier;
use crate::engine::evaluator::EvalContext;
use crate::engine::parser::parse_expr;
use crate::engine::value::Value;
use crate::model::{EvalResult, Region};

/// Evaluate a `kind == "plot"` region and populate `plot_series` / `plot_grid` JSON for Web UI.
pub fn evaluate_plot_region(region: &Region, ctx: &mut EvalContext<'_>) -> EvalResult {
    match eval_plot_inner(region, ctx) {
        Ok(res) => res,
        Err(err) => EvalResult {
            ok: false,
            error: Some(err.clone()),
            display_value: format!("Error: {err}"),
            ..Default::default()
        },
    }
}

fn eval_bound(raw: &str, default_val: f64, unit_hint: &str, ctx: &mut EvalContext<'_>) -> (f64, Dimension) {
    let trimmed = raw.trim();
    if trimmed.is_empty() {
        return (default_val, Dimension::DIMENSIONLESS);
    }
    if let Ok(e) = parse_expr(trimmed)
        && let Ok(v) = ctx.eval_expr(&e)
        && let Some((si, dim)) = v.as_real_si()
        && si.is_finite()
    {
        if dim.is_dimensionless()
            && !unit_hint.trim().is_empty()
            && let Ok(spec) = ctx.backends.units.parse_unit(unit_hint)
        {
            return (spec.to_si(si), spec.dim);
        }
        return (si, dim);
    }
    (default_val, Dimension::DIMENSIONLESS)
}

fn unit_scale_offset(unit: &str, ctx: &EvalContext<'_>) -> (f64, f64) {
    let t = unit.trim();
    if t.is_empty() {
        return (1.0, 0.0);
    }
    ctx.backends
        .units
        .parse_unit(t)
        .map(|s| (s.scale, s.offset))
        .unwrap_or((1.0, 0.0))
}

fn build_grid_1d(lo: f64, hi: f64, n: usize, log_scale: bool) -> Vec<f64> {
    let count = n.clamp(2, 2000);
    if log_scale && lo > 0.0 && hi > lo {
        let l0 = lo.ln();
        let l1 = hi.ln();
        (0..count)
            .map(|i| (l0 + (l1 - l0) * (i as f64) / ((count - 1) as f64)).exp())
            .collect()
    } else {
        (0..count)
            .map(|i| lo + (hi - lo) * (i as f64) / ((count - 1) as f64))
            .collect()
    }
}

fn eval_plot_inner(region: &Region, ctx: &mut EvalContext<'_>) -> Result<EvalResult, String> {
    let ptype = region.plot_type.trim().to_ascii_lowercase();
    match ptype.as_str() {
        "surface" | "3d" | "contour" => eval_surface_plot(region, ctx, &ptype),
        "polar" => eval_polar_plot(region, ctx),
        "histogram" | "hist" => eval_histogram_plot(region, ctx),
        "boxplot" | "box" => eval_boxplot(region, ctx),
        _ => eval_xy_plot(region, ctx, &ptype),
    }
}

fn eval_xy_plot(region: &Region, ctx: &mut EvalContext<'_>, ptype: &str) -> Result<EvalResult, String> {
    let var = canonicalize_identifier(if region.plot_var.trim().is_empty() {
        "x"
    } else {
        region.plot_var.trim()
    });
    let (x0, xdim) = eval_bound(&region.x_min, 0.0, &region.x_unit, ctx);
    let (x1, _) = eval_bound(&region.x_max, 10.0, &region.x_unit, ctx);
    let (x_scale, x_off) = unit_scale_offset(&region.x_unit, ctx);
    let (y_scale, y_off) = unit_scale_offset(&region.y_unit, ctx);
    let (y2_scale, y2_off) = unit_scale_offset(&region.y2_unit, ctx);

    let xs_si = build_grid_1d(x0, x1, region.samples.clamp(8, 2000), region.log_x);
    let prev_var = ctx.vars.get(&var).cloned();
    let mut series_out = Vec::new();

    let eval_list = |exprs: &[String],
                     axis: &str,
                     ys: f64,
                     yo: f64,
                     ctx: &mut EvalContext<'_>,
                     out: &mut Vec<JsonValue>|
     -> Result<(), String> {
        for expr_s in exprs {
            let trimmed = expr_s.trim();
            if trimmed.is_empty() {
                continue;
            }
            let ast = parse_expr(trimmed)?;
            let mut pts = Vec::with_capacity(xs_si.len());
            let mut y_min = f64::INFINITY;
            let mut y_max = f64::NEG_INFINITY;
            let mut min_pt: Option<(f64, f64)> = None;
            let mut max_pt: Option<(f64, f64)> = None;

            for &x_si in &xs_si {
                ctx.tick_op()?;
                ctx.vars
                    .insert(var.clone(), Value::from_real_dim(x_si, xdim));
                if let Ok(val) = ctx.eval_expr(&ast)
                    && let Some((y_si, _)) = val.as_real_si()
                    && y_si.is_finite()
                {
                    let xd = (x_si / x_scale) - x_off;
                    let yd = (y_si / ys) - yo;
                    if yd < y_min {
                        y_min = yd;
                        min_pt = Some((xd, yd));
                    }
                    if yd > y_max {
                        y_max = yd;
                        max_pt = Some((xd, yd));
                    }
                    pts.push(json!([xd, yd]));
                }
            }
            let mut item = json!({
                "type": if ptype.is_empty() { "xy" } else { ptype },
                "label": trimmed,
                "axis": axis,
                "points": pts,
                "count": pts.len(),
                "y_min": if y_min.is_finite() { json!(y_min) } else { JsonValue::Null },
                "y_max": if y_max.is_finite() { json!(y_max) } else { JsonValue::Null },
            });
            if region.annotate_extrema {
                item["extrema"] = json!({
                    "min": min_pt.map(|(x, y)| json!([x, y])),
                    "max": max_pt.map(|(x, y)| json!([x, y])),
                });
            }
            out.push(item);
        }
        Ok(())
    };

    let res1 = eval_list(&region.plot_exprs, "y", y_scale, y_off, ctx, &mut series_out);
    let res2 = if res1.is_ok() {
        eval_list(
            &region.plot_secondary_exprs,
            "y2",
            y2_scale,
            y2_off,
            ctx,
            &mut series_out,
        )
    } else {
        Ok(())
    };

    if let Some(old) = prev_var {
        ctx.vars.insert(var, old);
    } else {
        ctx.vars.remove(&var);
    }
    res1?;
    res2?;

    let summary = format!("Plot({}): {} series", ptype, series_out.len());
    Ok(EvalResult {
        ok: true,
        display_value: summary,
        plot_series: Some(series_out),
        ..Default::default()
    })
}

fn eval_polar_plot(region: &Region, ctx: &mut EvalContext<'_>) -> Result<EvalResult, String> {
    let var = canonicalize_identifier(if region.plot_var.trim().is_empty() {
        "theta"
    } else {
        region.plot_var.trim()
    });
    let (t0, tdim) = eval_bound(&region.x_min, 0.0, &region.x_unit, ctx);
    let (t1, _) = eval_bound(&region.x_max, 2.0 * std::f64::consts::PI, &region.x_unit, ctx);
    let (r_scale, r_off) = unit_scale_offset(&region.y_unit, ctx);
    let thetas = build_grid_1d(t0, t1, region.samples.clamp(16, 2000), false);
    let prev_var = ctx.vars.get(&var).cloned();
    let mut series_out = Vec::new();
    let mut err_opt: Option<String> = None;

    for expr_s in &region.plot_exprs {
        let trimmed = expr_s.trim();
        if trimmed.is_empty() {
            continue;
        }
        let ast = match parse_expr(trimmed) {
            Ok(a) => a,
            Err(e) => {
                err_opt = Some(e);
                break;
            }
        };
        let mut pts = Vec::with_capacity(thetas.len());
        for &th in &thetas {
            if let Err(e) = ctx.tick_op() {
                err_opt = Some(e);
                break;
            }
            ctx.vars
                .insert(var.clone(), Value::from_real_dim(th, tdim));
            if let Ok(v) = ctx.eval_expr(&ast)
                && let Some((r_si, _)) = v.as_real_si()
                && r_si.is_finite()
            {
                let r = (r_si / r_scale) - r_off;
                pts.push(json!({
                    "theta": th,
                    "r": r,
                    "x": r * th.cos(),
                    "y": r * th.sin(),
                }));
            }
        }
        series_out.push(json!({
            "type": "polar",
            "label": trimmed,
            "points": pts,
            "count": pts.len(),
        }));
    }

    if let Some(old) = prev_var {
        ctx.vars.insert(var, old);
    } else {
        ctx.vars.remove(&var);
    }
    if let Some(e) = err_opt {
        return Err(e);
    }

    Ok(EvalResult {
        ok: true,
        display_value: format!("Polar Plot: {} series", series_out.len()),
        plot_series: Some(series_out),
        ..Default::default()
    })
}

fn eval_vector_samples(expr_s: &str, ctx: &mut EvalContext<'_>) -> Result<Vec<f64>, String> {
    let ast = parse_expr(expr_s.trim())?;
    let val = ctx.eval_expr(&ast)?;
    match val {
        Value::Matrix { data, .. } => Ok(data.into_iter().map(|z| z.re).filter(|v| v.is_finite()).collect()),
        other => {
            if let Some((r, _)) = other.as_real_si() {
                Ok(vec![r])
            } else {
                Err("Histogram/Boxplot expression must evaluate to a numeric vector".to_owned())
            }
        }
    }
}

fn eval_histogram_plot(region: &Region, ctx: &mut EvalContext<'_>) -> Result<EvalResult, String> {
    let (scale, off) = unit_scale_offset(&region.x_unit, ctx);
    let mut series_out = Vec::new();
    for expr_s in &region.plot_exprs {
        let trimmed = expr_s.trim();
        if trimmed.is_empty() {
            continue;
        }
        let samples: Vec<f64> = eval_vector_samples(trimmed, ctx)?
            .into_iter()
            .map(|v| (v / scale) - off)
            .collect();
        if samples.is_empty() {
            continue;
        }
        let n = samples.len();
        let lo = samples.iter().copied().fold(f64::INFINITY, f64::min);
        let hi = samples.iter().copied().fold(f64::NEG_INFINITY, f64::max);
        let span = (hi - lo).max(1e-12);
        let bin_count = if region.samples >= 3 && region.samples <= 100 {
            region.samples
        } else {
            ((n as f64).log2().ceil() as usize + 1).clamp(5, 30)
        };
        let width = span / (bin_count as f64);
        let mut counts = vec![0_usize; bin_count];
        for &v in &samples {
            let idx = (((v - lo) / width).floor() as isize).clamp(0, bin_count as isize - 1) as usize;
            counts[idx] += 1;
        }
        let mean = samples.iter().sum::<f64>() / (n as f64);
        let stdev = (samples.iter().map(|v| (v - mean).powi(2)).sum::<f64>() / (n as f64)).sqrt();
        let bins: Vec<JsonValue> = (0..bin_count)
            .map(|i| {
                let e0 = lo + (i as f64) * width;
                let e1 = e0 + width;
                json!({
                    "edge_lo": e0,
                    "edge_hi": e1,
                    "center": 0.5 * (e0 + e1),
                    "count": counts[i],
                    "density": (counts[i] as f64) / ((n as f64) * width),
                })
            })
            .collect();
        series_out.push(json!({
            "type": "histogram",
            "label": trimmed,
            "count": n,
            "mean": mean,
            "stdev": stdev,
            "bins": bins,
        }));
    }
    Ok(EvalResult {
        ok: true,
        display_value: format!("Histogram: {} series", series_out.len()),
        plot_series: Some(series_out),
        ..Default::default()
    })
}

fn percentile_sorted(sorted: &[f64], p: f64) -> f64 {
    if sorted.is_empty() {
        return 0.0;
    }
    if sorted.len() == 1 {
        return sorted[0];
    }
    let idx = p.clamp(0.0, 1.0) * ((sorted.len() - 1) as f64);
    let lo = idx.floor() as usize;
    let hi = idx.ceil() as usize;
    let frac = idx - (lo as f64);
    sorted[lo] * (1.0 - frac) + sorted[hi] * frac
}

fn eval_boxplot(region: &Region, ctx: &mut EvalContext<'_>) -> Result<EvalResult, String> {
    let (scale, off) = unit_scale_offset(&region.y_unit, ctx);
    let mut series_out = Vec::new();
    for expr_s in &region.plot_exprs {
        let trimmed = expr_s.trim();
        if trimmed.is_empty() {
            continue;
        }
        let mut vals: Vec<f64> = eval_vector_samples(trimmed, ctx)?
            .into_iter()
            .map(|v| (v / scale) - off)
            .collect();
        if vals.is_empty() {
            continue;
        }
        vals.sort_by(f64::total_cmp);
        let n = vals.len();
        let q1 = percentile_sorted(&vals, 0.25);
        let median = percentile_sorted(&vals, 0.50);
        let q3 = percentile_sorted(&vals, 0.75);
        let iqr = q3 - q1;
        let lo_fence = q1 - 1.5 * iqr;
        let hi_fence = q3 + 1.5 * iqr;
        let whisker_lo = vals
            .iter()
            .copied()
            .find(|&v| v >= lo_fence)
            .unwrap_or(vals[0]);
        let whisker_hi = vals
            .iter()
            .rev()
            .copied()
            .find(|&v| v <= hi_fence)
            .unwrap_or(vals[n - 1]);
        let outliers: Vec<f64> = vals
            .iter()
            .copied()
            .filter(|&v| v < lo_fence || v > hi_fence)
            .collect();
        let mean = vals.iter().sum::<f64>() / (n as f64);
        series_out.push(json!({
            "type": "boxplot",
            "label": trimmed,
            "n": n,
            "min": vals[0],
            "q1": q1,
            "median": median,
            "q3": q3,
            "max": vals[n - 1],
            "iqr": iqr,
            "whisker_lo": whisker_lo,
            "whisker_hi": whisker_hi,
            "outliers": outliers,
            "mean": mean,
        }));
    }
    Ok(EvalResult {
        ok: true,
        display_value: format!("Boxplot: {} series", series_out.len()),
        plot_series: Some(series_out),
        ..Default::default()
    })
}

fn eval_surface_plot(region: &Region, ctx: &mut EvalContext<'_>, ptype: &str) -> Result<EvalResult, String> {
    let var_x = canonicalize_identifier(if region.plot_var.trim().is_empty() {
        "x"
    } else {
        region.plot_var.trim()
    });
    let var_y = canonicalize_identifier(if region.plot_var_y.trim().is_empty() {
        "y"
    } else {
        region.plot_var_y.trim()
    });
    let Some(expr_s) = region.plot_exprs.first().map(|s| s.trim()).filter(|s| !s.is_empty()) else {
        return Err("3D Surface plot requires at least one expression z(x, y)".to_owned());
    };
    let ast = parse_expr(expr_s)?;
    let (x0, xdim) = eval_bound(&region.x_min, -3.0, &region.x_unit, ctx);
    let (x1, _) = eval_bound(&region.x_max, 3.0, &region.x_unit, ctx);
    let (y0, ydim) = eval_bound(&region.y_min, -3.0, &region.y_unit, ctx);
    let (y1, _) = eval_bound(&region.y_max, 3.0, &region.y_unit, ctx);
    let (xs_sc, xs_off) = unit_scale_offset(&region.x_unit, ctx);
    let (ys_sc, ys_off) = unit_scale_offset(&region.y_unit, ctx);
    let (zs_sc, zs_off) = unit_scale_offset(&region.z_unit, ctx);

    let grid_n = region.samples.clamp(8, 60);
    let xs_si = build_grid_1d(x0, x1, grid_n, region.log_x);
    let ys_si = build_grid_1d(y0, y1, grid_n, region.log_y);

    let prev_x = ctx.vars.get(&var_x).cloned();
    let prev_y = ctx.vars.get(&var_y).cloned();
    let mut z_rows = Vec::with_capacity(ys_si.len());
    let mut z_min = f64::INFINITY;
    let mut z_max = f64::NEG_INFINITY;
    let mut err_opt: Option<String> = None;

    'outer: for &y_si in &ys_si {
        ctx.vars
            .insert(var_y.clone(), Value::from_real_dim(y_si, ydim));
        let mut row = Vec::with_capacity(xs_si.len());
        for &x_si in &xs_si {
            if let Err(e) = ctx.tick_op() {
                err_opt = Some(e);
                break 'outer;
            }
            ctx.vars
                .insert(var_x.clone(), Value::from_real_dim(x_si, xdim));
            let cell = match ctx.eval_expr(&ast) {
                Ok(v) => match v.as_real_si() {
                    Some((z_si, _)) if z_si.is_finite() => {
                        let zd = (z_si / zs_sc) - zs_off;
                        if zd < z_min {
                            z_min = zd;
                        }
                        if zd > z_max {
                            z_max = zd;
                        }
                        json!(zd)
                    }
                    _ => JsonValue::Null,
                },
                Err(_) => JsonValue::Null,
            };
            row.push(cell);
        }
        z_rows.push(JsonValue::Array(row));
    }

    if let Some(old) = prev_x {
        ctx.vars.insert(var_x, old);
    } else {
        ctx.vars.remove(&var_x);
    }
    if let Some(old) = prev_y {
        ctx.vars.insert(var_y, old);
    } else {
        ctx.vars.remove(&var_y);
    }
    if let Some(e) = err_opt {
        return Err(e);
    }

    let x_disp: Vec<f64> = xs_si.iter().map(|&v| (v / xs_sc) - xs_off).collect();
    let y_disp: Vec<f64> = ys_si.iter().map(|&v| (v / ys_sc) - ys_off).collect();
    let grid = json!({
        "type": ptype,
        "expr": expr_s,
        "x": x_disp,
        "y": y_disp,
        "z": z_rows,
        "z_min": if z_min.is_finite() { json!(z_min) } else { JsonValue::Null },
        "z_max": if z_max.is_finite() { json!(z_max) } else { JsonValue::Null },
        "x_label": region.x_label,
        "y_label": region.y_label,
        "z_label": region.z_label,
        "azimuth": region.azimuth,
        "elevation": region.elevation,
        "project_contours": region.project_contours,
    });
    Ok(EvalResult {
        ok: true,
        display_value: format!("Surface3D: {}x{} grid", x_disp.len(), y_disp.len()),
        plot_grid: Some(grid),
        ..Default::default()
    })
}
