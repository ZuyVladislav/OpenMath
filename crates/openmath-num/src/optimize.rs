use serde::{Deserialize, Serialize};

use crate::NumError;

/// Optimization result returned by `nelder_mead`, `l_bfgs_b`, and `slsqp`.
#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
pub struct OptimizeResult {
    pub x: Vec<f64>,
    pub fun: f64,
    pub grad_norm: f64,
    pub max_constraint_violation: f64,
    pub iterations: usize,
    pub function_calls: usize,
    pub converged: bool,
    pub message: String,
}

/// Options for optimization algorithms.
#[derive(Clone, Debug, Serialize, Deserialize)]
pub struct OptimizeOptions {
    pub ftol: f64,
    pub xtol: f64,
    pub gtol: f64,
    pub constraint_tol: f64,
    pub maxiter: usize,
}

impl Default for OptimizeOptions {
    fn default() -> Self {
        Self {
            ftol: 1e-11,
            xtol: 1e-10,
            gtol: 1e-9,
            constraint_tol: 1e-7,
            maxiter: 1_000,
        }
    }
}

/// Box bounds `(low, high)` per variable (`NEG_INFINITY` / `INFINITY` for unbounded sides).
pub type Bounds = Vec<(f64, f64)>;

fn normalize_bounds(n: usize, bounds: Option<&[(f64, f64)]>) -> Result<Bounds, NumError> {
    match bounds {
        None => Ok(vec![(f64::NEG_INFINITY, f64::INFINITY); n]),
        Some(b) => {
            if b.len() != n {
                return Err(NumError::InvalidInput(format!(
                    "Bounds length {} does not match dimension {n}",
                    b.len()
                )));
            }
            for (i, &(lo, hi)) in b.iter().enumerate() {
                if lo.is_nan() || hi.is_nan() || lo > hi {
                    return Err(NumError::InvalidInput(format!(
                        "Invalid bound at index {i}: ({lo}, {hi})"
                    )));
                }
            }
            Ok(b.to_vec())
        }
    }
}

#[inline]
fn project_bounds(x: &[f64], bounds: &[(f64, f64)]) -> Vec<f64> {
    x.iter()
        .zip(bounds.iter())
        .map(|(&xi, &(lo, hi))| xi.clamp(lo, hi))
        .collect()
}

fn dot(a: &[f64], b: &[f64]) -> f64 {
    a.iter().zip(b.iter()).map(|(x, y)| x * y).sum()
}

fn norm2(a: &[f64]) -> f64 {
    dot(a, a).sqrt()
}

/// Central finite-difference gradient of scalar objective `f` respecting box bounds.
fn finite_diff_grad<F: FnMut(&[f64]) -> Result<f64, NumError>>(
    f: &mut F,
    x: &[f64],
    fx: f64,
    bounds: &[(f64, f64)],
    nfev: &mut usize,
) -> Result<Vec<f64>, NumError> {
    let n = x.len();
    let mut g = vec![0.0_f64; n];
    let mut xp = x.to_vec();
    let cbrt_eps = f64::EPSILON.cbrt(); // ~6.05e-6 optimal for central difference
    for j in 0..n {
        let h = cbrt_eps * x[j].abs().max(1.0);
        let (lo, hi) = bounds[j];
        let orig = xp[j];
        let can_plus = orig + h <= hi;
        let can_minus = orig - h >= lo;
        let deriv = if can_plus && can_minus {
            xp[j] = orig + h;
            let fp = f(&xp)?;
            xp[j] = orig - h;
            let fm = f(&xp)?;
            *nfev += 2;
            (fp - fm) / (2.0 * h)
        } else if can_plus {
            xp[j] = orig + h;
            let fp = f(&xp)?;
            *nfev += 1;
            (fp - fx) / h
        } else if can_minus {
            xp[j] = orig - h;
            let fm = f(&xp)?;
            *nfev += 1;
            (fx - fm) / h
        } else {
            0.0
        };
        xp[j] = orig;
        if !deriv.is_finite() {
            return Err(NumError::NumericalInstability(format!(
                "Non-finite objective gradient at coordinate {j}"
            )));
        }
        g[j] = deriv;
    }
    Ok(g)
}

/// Projected gradient vector `g_proj[i] = 0` when at active bound pointing outward.
fn projected_grad(x: &[f64], g: &[f64], bounds: &[(f64, f64)]) -> Vec<f64> {
    let mut gp = vec![0.0_f64; x.len()];
    for i in 0..x.len() {
        let (lo, hi) = bounds[i];
        let at_lo = lo.is_finite() && x[i] <= lo + 1e-14 * lo.abs().max(1.0);
        let at_hi = hi.is_finite() && x[i] >= hi - 1e-14 * hi.abs().max(1.0);
        if (at_lo && g[i] > 0.0) || (at_hi && g[i] < 0.0) {
            gp[i] = 0.0;
        } else {
            gp[i] = g[i];
        }
    }
    gp
}

/// Scale-invariant check for unbounded minimization along a feasible descent ray `dir`.
fn check_unbounded_ray<F: FnMut(&[f64]) -> Result<f64, NumError>>(
    f: &mut F,
    x: &[f64],
    fx: f64,
    dir: &[f64],
    bounds: &[(f64, f64)],
    nfev: &mut usize,
) -> Result<bool, NumError> {
    let d_norm = norm2(dir);
    if d_norm == 0.0 {
        return Ok(false);
    }
    let unit: Vec<f64> = dir.iter().map(|&v| v / d_norm).collect();
    // Ensure ray is genuinely unbounded in at least one coordinate
    let mut ray_is_free = false;
    for (i, &u) in unit.iter().enumerate() {
        if u > 1e-12 && bounds[i].1.is_infinite() {
            ray_is_free = true;
        }
        if u < -1e-12 && bounds[i].0.is_infinite() {
            ray_is_free = true;
        }
    }
    if !ray_is_free {
        return Ok(false);
    }

    let mut prev_f = fx;
    let mut prev_drop = 0.0_f64;
    let mut decreasing_steps = 0usize;
    let base_scale = norm2(x).max(1.0);
    for &mult in &[1e2, 1e5, 1e8, 1e11] {
        let step = mult * base_scale;
        let cand: Vec<f64> = (0..x.len())
            .map(|i| (x[i] + step * unit[i]).clamp(bounds[i].0, bounds[i].1))
            .collect();
        let fc = f(&cand)?;
        *nfev += 1;
        if !fc.is_finite() {
            return Ok(fc.is_sign_negative());
        }
        let drop = prev_f - fc;
        if drop > 0.0 && (decreasing_steps == 0 || drop >= prev_drop * 10.0) {
            decreasing_steps += 1;
            prev_f = fc;
            prev_drop = drop;
        } else {
            return Ok(false);
        }
    }
    Ok(decreasing_steps >= 4)
}

/// Derivative-free Nelder-Mead simplex minimization with Gao-Han adaptive parameters.
pub fn nelder_mead<F: FnMut(&[f64]) -> Result<f64, NumError>>(
    mut f: F,
    x0: &[f64],
    opts: &OptimizeOptions,
) -> Result<OptimizeResult, NumError> {
    if x0.is_empty() || x0.iter().any(|v| !v.is_finite()) {
        return Err(NumError::InvalidInput(
            "nelder_mead requires non-empty finite x0".to_owned(),
        ));
    }
    let n = x0.len();
    let maxiter = opts.maxiter.clamp(1, 50_000);
    // Gao-Han (2012) adaptive simplex coefficients (exact classic 1, 2, 0.5, 0.5 for n <= 2)
    let nf = n as f64;
    let alpha = 1.0_f64;
    let gamma_c = if n <= 2 { 2.0 } else { 1.0 + 2.0 / nf };
    let rho = if n <= 2 { 0.5 } else { 0.75 - 1.0 / (2.0 * nf) };
    let sigma = if n <= 2 { 0.5 } else { 1.0 - 1.0 / nf };

    let mut simplex: Vec<Vec<f64>> = Vec::with_capacity(n + 1);
    simplex.push(x0.to_vec());
    for i in 0..n {
        let mut v = x0.to_vec();
        v[i] = if v[i].abs() > 1e-12 {
            v[i] * 1.05
        } else {
            0.00025
        };
        simplex.push(v);
    }

    let mut fvals = Vec::with_capacity(n + 1);
    for v in &simplex {
        let fv = f(v)?;
        if !fv.is_finite() {
            return Err(NumError::NumericalInstability(
                "nelder_mead initial simplex value is non-finite".to_owned(),
            ));
        }
        fvals.push(fv);
    }
    let mut nfev = n + 1;
    let mut order: Vec<usize> = (0..=n).collect();
    let x0_scale = norm2(x0).max(1.0);
    let mut converged = false;
    let mut iters_done = 0usize;

    for iter in 1..=maxiter {
        iters_done = iter;
        order.sort_by(|&a, &b| fvals[a].total_cmp(&fvals[b]));
        let best = order[0];
        let worst = order[n];
        let second_worst = order[n - 1];

        let f_best = fvals[best];
        let f_worst = fvals[worst];
        let mut max_dx = 0.0_f64;
        for &idx in &order[1..] {
            for j in 0..n {
                max_dx = max_dx.max((simplex[idx][j] - simplex[best][j]).abs());
            }
        }
        let f_scale = f_best.abs().max(f_worst.abs()).max(1e-30);
        if max_dx <= opts.xtol && (f_worst - f_best).abs() <= opts.ftol * f_scale {
            converged = true;
            break;
        }
        if norm2(&simplex[best]) > 1e14 * x0_scale {
            return Err(NumError::UnboundedProblem(
                "nelder_mead diverged (objective appears unbounded below)".to_owned(),
            ));
        }

        // Centroid of all points except worst
        let mut centroid = vec![0.0_f64; n];
        for &idx in &order[..n] {
            for j in 0..n {
                centroid[j] += simplex[idx][j];
            }
        }
        for c in &mut centroid {
            *c /= nf;
        }

        // Reflection
        let xr: Vec<f64> = (0..n)
            .map(|j| centroid[j] + alpha * (centroid[j] - simplex[worst][j]))
            .collect();
        let fr = f(&xr)?;
        nfev += 1;

        if fr < fvals[second_worst] && fr >= f_best {
            simplex[worst] = xr;
            fvals[worst] = fr;
        } else if fr < f_best {
            // Expansion
            let xe: Vec<f64> = (0..n)
                .map(|j| centroid[j] + gamma_c * (xr[j] - centroid[j]))
                .collect();
            let fe = f(&xe)?;
            nfev += 1;
            if fe < fr {
                simplex[worst] = xe;
                fvals[worst] = fe;
            } else {
                simplex[worst] = xr;
                fvals[worst] = fr;
            }
        } else {
            // Contraction
            let mut shrink = false;
            if fr < f_worst {
                let xc: Vec<f64> = (0..n)
                    .map(|j| centroid[j] + rho * (xr[j] - centroid[j]))
                    .collect();
                let fc = f(&xc)?;
                nfev += 1;
                if fc <= fr {
                    simplex[worst] = xc;
                    fvals[worst] = fc;
                } else {
                    shrink = true;
                }
            } else {
                let xic: Vec<f64> = (0..n)
                    .map(|j| centroid[j] - rho * (centroid[j] - simplex[worst][j]))
                    .collect();
                let fic = f(&xic)?;
                nfev += 1;
                if fic < f_worst {
                    simplex[worst] = xic;
                    fvals[worst] = fic;
                } else {
                    shrink = true;
                }
            }
            if shrink {
                let x_best = simplex[best].clone();
                for &idx in &order[1..] {
                    for j in 0..n {
                        simplex[idx][j] = x_best[j] + sigma * (simplex[idx][j] - x_best[j]);
                    }
                    fvals[idx] = f(&simplex[idx])?;
                    nfev += 1;
                }
            }
        }
    }

    order.sort_by(|&a, &b| fvals[a].total_cmp(&fvals[b]));
    let best = order[0];
    Ok(OptimizeResult {
        x: simplex[best].clone(),
        fun: fvals[best],
        grad_norm: 0.0,
        max_constraint_violation: 0.0,
        iterations: iters_done,
        function_calls: nfev,
        converged,
        message: if converged {
            "Nelder-Mead converged".to_owned()
        } else {
            "Nelder-Mead reached maxiter".to_owned()
        },
    })
}

/// Box-constrained `L-BFGS-B` minimizer with projected gradient optimality check,
/// projected line search, and scale-invariant unboundedness detection.
pub fn l_bfgs_b<F, G>(
    mut f: F,
    mut grad_fn: Option<G>,
    x0: &[f64],
    bounds: Option<&[(f64, f64)]>,
    opts: &OptimizeOptions,
) -> Result<OptimizeResult, NumError>
where
    F: FnMut(&[f64]) -> Result<f64, NumError>,
    G: FnMut(&[f64]) -> Result<Vec<f64>, NumError>,
{
    if x0.is_empty() || x0.iter().any(|v| !v.is_finite()) {
        return Err(NumError::InvalidInput(
            "l_bfgs_b requires non-empty finite x0".to_owned(),
        ));
    }
    let n = x0.len();
    let bnds = normalize_bounds(n, bounds)?;
    let maxiter = opts.maxiter.clamp(1, 10_000);
    let m_hist = 10usize;

    let mut x = project_bounds(x0, &bnds);
    let mut fx = f(&x)?;
    let mut nfev = 1usize;
    if !fx.is_finite() {
        return Err(NumError::NumericalInstability(
            "l_bfgs_b initial objective is non-finite".to_owned(),
        ));
    }

    let mut g = match grad_fn.as_mut() {
        Some(gf) => gf(&x)?,
        None => finite_diff_grad(&mut f, &x, fx, &bnds, &mut nfev)?,
    };

    let mut s_hist: Vec<Vec<f64>> = Vec::with_capacity(m_hist);
    let mut y_hist: Vec<Vec<f64>> = Vec::with_capacity(m_hist);
    let mut rho_hist: Vec<f64> = Vec::with_capacity(m_hist);

    let x0_scale = norm2(&x).max(1.0);
    let mut converged = false;
    let mut iters_done = 0usize;
    let mut msg = "L-BFGS-B reached maxiter".to_owned();

    // Scale-invariant gradient normalization baseline
    let gp0 = projected_grad(&x, &g, &bnds);
    let g0_inf = gp0.iter().map(|v| v.abs()).fold(0.0_f64, f64::max);

    for iter in 0..maxiter {
        let gp = projected_grad(&x, &g, &bnds);
        let gp_inf = gp.iter().map(|v| v.abs()).fold(0.0_f64, f64::max);
        let gp_norm = norm2(&gp);

        // Scale-invariant gradient stop: only stop on tiny gradient when also tiny relative to initial scale
        // OR verify the ray is not unbounded (catches 1e-20 * x linear unbounded functions!).
        let abs_ok = gp_inf <= opts.gtol;
        let rel_ok = g0_inf > 0.0 && gp_inf <= opts.gtol * g0_inf.min(1.0);
        if gp_norm == 0.0 || (abs_ok && (rel_ok || g0_inf == 0.0)) {
            converged = true;
            msg = "L-BFGS-B converged (projected gradient norm within tolerance)".to_owned();
            break;
        }
        if abs_ok && iter == 0 {
            let neg_gp: Vec<f64> = gp.iter().map(|&v| -v).collect();
            if check_unbounded_ray(&mut f, &x, fx, &neg_gp, &bnds, &mut nfev)? {
                return Err(NumError::UnboundedProblem(
                    "Objective is unbounded below along feasible descent direction".to_owned(),
                ));
            }
        }

        iters_done = iter + 1;

        // Compute search direction via two-loop L-BFGS recursion on free variables
        let mut q = gp.clone();
        let k_len = s_hist.len();
        let mut alpha_arr = vec![0.0_f64; k_len];
        for i in (0..k_len).rev() {
            let a_i = rho_hist[i] * dot(&s_hist[i], &q);
            alpha_arr[i] = a_i;
            for j in 0..n {
                q[j] -= a_i * y_hist[i][j];
            }
        }
        let gamma_h = if k_len > 0 {
            let yy = dot(&y_hist[k_len - 1], &y_hist[k_len - 1]);
            let sy = dot(&s_hist[k_len - 1], &y_hist[k_len - 1]);
            if yy > 1e-300 && sy > 0.0 {
                sy / yy
            } else {
                1.0 / gp_norm.max(1e-30)
            }
        } else {
            // Normalize initial steepest-descent step to O(1) regardless of objective scale 1e-30..1e30!
            1.0 / gp_norm.max(1e-30)
        };
        let mut r: Vec<f64> = q.iter().map(|&v| gamma_h * v).collect();
        for i in 0..k_len {
            let beta = rho_hist[i] * dot(&y_hist[i], &r);
            let diff = alpha_arr[i] - beta;
            for j in 0..n {
                r[j] += s_hist[i][j] * diff;
            }
        }
        // Negate and zero out directions pointing outside active bounds
        let mut dir: Vec<f64> = r.iter().map(|&v| -v).collect();
        for i in 0..n {
            let (lo, hi) = bnds[i];
            if (lo.is_finite() && x[i] <= lo + 1e-14 * lo.abs().max(1.0) && dir[i] < 0.0)
                || (hi.is_finite() && x[i] >= hi - 1e-14 * hi.abs().max(1.0) && dir[i] > 0.0)
            {
                dir[i] = 0.0;
            }
        }
        let mut dg = dot(&g, &dir);
        if !dg.is_finite() || dg >= 0.0 {
            // Reset to normalized projected steepest descent
            s_hist.clear();
            y_hist.clear();
            rho_hist.clear();
            dir = gp.iter().map(|&v| -v / gp_norm.max(1e-30)).collect();
            dg = dot(&g, &dir);
            if dg >= 0.0 {
                converged = true;
                msg = "L-BFGS-B converged (no feasible descent direction)".to_owned();
                break;
            }
        }

        // Projected Armijo backtracking line search with optional forward step expansion
        let c1 = 1e-4;
        let mut alpha = 1.0_f64;
        let mut x_new = project_bounds(
            &(0..n).map(|i| x[i] + alpha * dir[i]).collect::<Vec<_>>(),
            &bnds,
        );
        let mut fx_new = f(&x_new)?;
        nfev += 1;

        let mut accepted = false;
        let actual_step: Vec<f64> = (0..n).map(|i| x_new[i] - x[i]).collect();
        let mut pred_drop = dot(&g, &actual_step);

        if fx_new.is_finite() && fx_new <= fx + c1 * pred_drop && fx_new < fx {
            accepted = true;
            // Probe step expansion if objective is linearly/superlinearly unbounded
            if k_len == 0 || alpha == 1.0 {
                let mut grow_count = 0usize;
                while grow_count < 6 {
                    let a_try = alpha * 4.0;
                    let x_try = project_bounds(
                        &(0..n).map(|i| x[i] + a_try * dir[i]).collect::<Vec<_>>(),
                        &bnds,
                    );
                    if norm2(&x_try) > 1e14 * x0_scale {
                        if check_unbounded_ray(&mut f, &x, fx, &dir, &bnds, &mut nfev)? {
                            return Err(NumError::UnboundedProblem(
                                "Objective is unbounded below".to_owned(),
                            ));
                        }
                        break;
                    }
                    let f_try = f(&x_try)?;
                    nfev += 1;
                    if f_try.is_finite() && f_try < fx_new {
                        alpha = a_try;
                        x_new = x_try;
                        fx_new = f_try;
                        grow_count += 1;
                    } else {
                        break;
                    }
                }
            }
        } else {
            for _ in 0..45 {
                alpha *= 0.5;
                x_new = project_bounds(
                    &(0..n).map(|i| x[i] + alpha * dir[i]).collect::<Vec<_>>(),
                    &bnds,
                );
                let step_v: Vec<f64> = (0..n).map(|i| x_new[i] - x[i]).collect();
                if norm2(&step_v) <= 1e-15 * norm2(&x).max(1.0) {
                    break;
                }
                pred_drop = dot(&g, &step_v);
                fx_new = f(&x_new)?;
                nfev += 1;
                if fx_new.is_finite() && fx_new <= fx + c1 * pred_drop {
                    accepted = true;
                    break;
                }
            }
        }

        if !accepted {
            // Check whether current direction is unbounded or we hit precision floor
            if check_unbounded_ray(&mut f, &x, fx, &dir, &bnds, &mut nfev)? {
                return Err(NumError::UnboundedProblem(
                    "Objective is unbounded below".to_owned(),
                ));
            }
            if !s_hist.is_empty() {
                s_hist.clear();
                y_hist.clear();
                rho_hist.clear();
                continue;
            }
            converged = gp_inf <= opts.gtol.sqrt();
            msg = if converged {
                "L-BFGS-B converged at machine precision floor".to_owned()
            } else {
                "L-BFGS-B line search terminated without further decrease".to_owned()
            };
            break;
        }

        let s_vec: Vec<f64> = (0..n).map(|i| x_new[i] - x[i]).collect();
        let g_new = match grad_fn.as_mut() {
            Some(gf) => gf(&x_new)?,
            None => finite_diff_grad(&mut f, &x_new, fx_new, &bnds, &mut nfev)?,
        };
        let y_vec: Vec<f64> = (0..n).map(|i| g_new[i] - g[i]).collect();
        let sy = dot(&s_vec, &y_vec);

        let f_change = (fx - fx_new).abs();
        let f_scale = fx.abs().max(fx_new.abs()).max(1e-30);
        let s_norm = norm2(&s_vec);

        x = x_new;
        fx = fx_new;
        g = g_new;

        if norm2(&x) > 1e14 * x0_scale
            && check_unbounded_ray(&mut f, &x, fx, &dir, &bnds, &mut nfev)?
        {
            return Err(NumError::UnboundedProblem(
                "Objective is unbounded below (iterates diverged)".to_owned(),
            ));
        }

        if sy > 1e-14 * norm2(&s_vec) * norm2(&y_vec) {
            if s_hist.len() == m_hist {
                s_hist.remove(0);
                y_hist.remove(0);
                rho_hist.remove(0);
            }
            s_hist.push(s_vec);
            y_hist.push(y_vec);
            rho_hist.push(1.0 / sy);
        }

        let gp_after = projected_grad(&x, &g, &bnds);
        let gp_after_inf = gp_after.iter().map(|v| v.abs()).fold(0.0_f64, f64::max);
        if gp_after_inf <= opts.gtol * g0_inf.clamp(1e-30, 1.0)
            || (f_change <= opts.ftol * f_scale && s_norm <= opts.xtol * norm2(&x).max(1.0))
        {
            // Verify not stopped prematurely on an unbounded linear function
            let neg_gp: Vec<f64> = gp_after.iter().map(|&v| -v).collect();
            if gp_after_inf > 0.0
                && check_unbounded_ray(&mut f, &x, fx, &neg_gp, &bnds, &mut nfev)?
            {
                return Err(NumError::UnboundedProblem(
                    "Objective is unbounded below".to_owned(),
                ));
            }
            converged = true;
            msg = "L-BFGS-B converged".to_owned();
            break;
        }
    }

    let gp_final = projected_grad(&x, &g, &bnds);
    let grad_norm = gp_final.iter().map(|v| v.abs()).fold(0.0_f64, f64::max);
    Ok(OptimizeResult {
        x,
        fun: fx,
        grad_norm,
        max_constraint_violation: 0.0,
        iterations: iters_done,
        function_calls: nfev,
        converged,
        message: msg,
    })
}

/// Constrained nonlinear minimization via Augmented Lagrangian SQP (`slsqp` interface):
/// `min f(x)` subject to `lo <= x <= hi`, `h_i(x) = 0` (`eq_constraints`), and
/// `g_j(x) >= 0` (`ineq_constraints`, matching SciPy SLSQP sign convention).
///
/// Enforces strict feasibility verification on exit and detects unbounded problems.
pub fn slsqp<F, HEQ, GINEQ>(
    mut f: F,
    x0: &[f64],
    bounds: Option<&[(f64, f64)]>,
    mut eq_constraints: HEQ,
    mut ineq_constraints: GINEQ,
    opts: &OptimizeOptions,
) -> Result<OptimizeResult, NumError>
where
    F: FnMut(&[f64]) -> Result<f64, NumError>,
    HEQ: FnMut(&[f64]) -> Result<Vec<f64>, NumError>,
    GINEQ: FnMut(&[f64]) -> Result<Vec<f64>, NumError>,
{
    if x0.is_empty() || x0.iter().any(|v| !v.is_finite()) {
        return Err(NumError::InvalidInput(
            "slsqp requires non-empty finite x0".to_owned(),
        ));
    }
    let n = x0.len();
    let bnds = normalize_bounds(n, bounds)?;
    let mut x = project_bounds(x0, &bnds);

    let h0 = eq_constraints(&x)?;
    let g0 = ineq_constraints(&x)?;
    let n_eq = h0.len();
    let n_ineq = g0.len();

    // Fast path: purely box-constrained / unconstrained -> directly call L-BFGS-B
    if n_eq == 0 && n_ineq == 0 {
        return l_bfgs_b(f, None::<fn(&[f64]) -> Result<Vec<f64>, NumError>>, &x, Some(&bnds), opts);
    }

    let mut total_nfev = 1usize;
    let mut lambda_eq = vec![0.0_f64; n_eq];
    let mut mu_ineq = vec![0.0_f64; n_ineq]; // >= 0 for g_j(x) >= 0
    let mut rho = 10.0_f64;
    let max_outer = 35usize;
    let inner_maxiter = (opts.maxiter / 4).clamp(60, 400);

    let mut best_feasible: Option<(Vec<f64>, f64, f64)> = None;
    let mut last_viol = f64::INFINITY;
    let mut total_iters = 0usize;
    let x0_scale = norm2(&x).max(1.0);

    for outer in 0..max_outer {
        let lam_snap = lambda_eq.clone();
        let mu_snap = mu_ineq.clone();
        let rho_cur = rho;

        let inner_opts = OptimizeOptions {
            ftol: (opts.ftol * 0.1).max(1e-14),
            xtol: (opts.xtol * 0.1).max(1e-13),
            gtol: (opts.gtol * 0.1).max(1e-10),
            constraint_tol: opts.constraint_tol,
            maxiter: inner_maxiter,
        };

        // Augmented Lagrangian:
        // L(x; lam, mu, rho) = f(x)
        //   + sum_i [ lam_i * h_i(x) + 0.5 * rho * h_i(x)^2 ]
        //   + (1 / (2*rho)) * sum_j [ max(0, mu_j - rho * g_j(x))^2 - mu_j^2 ]
        let inner_res = l_bfgs_b(
            |xv: &[f64]| -> Result<f64, NumError> {
                let fv = f(xv)?;
                let hv = eq_constraints(xv)?;
                let gv = ineq_constraints(xv)?;
                if hv.len() != n_eq || gv.len() != n_ineq {
                    return Err(NumError::InvalidInput(
                        "Constraint vector length changed during slsqp".to_owned(),
                    ));
                }
                let mut val = fv;
                for i in 0..n_eq {
                    val += lam_snap[i] * hv[i] + 0.5 * rho_cur * hv[i] * hv[i];
                }
                for j in 0..n_ineq {
                    let s = (mu_snap[j] - rho_cur * gv[j]).max(0.0);
                    val += (s * s - mu_snap[j] * mu_snap[j]) / (2.0 * rho_cur);
                }
                Ok(val)
            },
            None::<fn(&[f64]) -> Result<Vec<f64>, NumError>>,
            &x,
            Some(&bnds),
            &inner_opts,
        )?;

        total_nfev += inner_res.function_calls;
        total_iters += inner_res.iterations;
        let x_prev = x;
        x = project_bounds(&inner_res.x, &bnds);

        let fx = f(&x)?;
        let hv = eq_constraints(&x)?;
        let gv = ineq_constraints(&x)?;
        total_nfev += 1;

        let eq_viol = hv.iter().map(|v| v.abs()).fold(0.0_f64, f64::max);
        let ineq_viol = gv.iter().map(|&v| (-v).max(0.0)).fold(0.0_f64, f64::max);
        let viol = eq_viol.max(ineq_viol);

        if viol <= opts.constraint_tol {
            match &best_feasible {
                None => best_feasible = Some((x.clone(), fx, viol)),
                Some((_, best_f, _)) if fx < *best_f => best_feasible = Some((x.clone(), fx, viol)),
                _ => {}
            }
        }

        // Check unboundedness: feasible point running away to infinity
        if norm2(&x) > 1e13 * x0_scale && viol <= opts.constraint_tol * 100.0 {
            return Err(NumError::UnboundedProblem(
                "Constrained objective appears unbounded below".to_owned(),
            ));
        }

        // Multiplier updates (Rockafellar-Wets)
        for i in 0..n_eq {
            lambda_eq[i] = (lambda_eq[i] + rho * hv[i]).clamp(-1e12, 1e12);
        }
        for j in 0..n_ineq {
            mu_ineq[j] = (mu_ineq[j] - rho * gv[j]).clamp(0.0, 1e12);
        }

        let step_dx = norm2(&(0..n).map(|i| x[i] - x_prev[i]).collect::<Vec<_>>());
        if outer > 0
            && viol <= opts.constraint_tol
            && step_dx <= opts.xtol.max(1e-9) * norm2(&x).max(1.0)
        {
            return Ok(OptimizeResult {
                x,
                fun: fx,
                grad_norm: inner_res.grad_norm,
                max_constraint_violation: viol,
                iterations: total_iters,
                function_calls: total_nfev,
                converged: true,
                message: "SLSQP (Augmented Lagrangian) converged".to_owned(),
            });
        }

        if viol > 0.25 * last_viol {
            rho = (rho * 5.0).min(1e10);
        } else if viol > opts.constraint_tol {
            rho = (rho * 2.0).min(1e10);
        }
        last_viol = viol;
    }

    // Final strict feasibility check
    let fx = f(&x)?;
    let hv = eq_constraints(&x)?;
    let gv = ineq_constraints(&x)?;
    let eq_viol = hv.iter().map(|v| v.abs()).fold(0.0_f64, f64::max);
    let ineq_viol = gv.iter().map(|&v| (-v).max(0.0)).fold(0.0_f64, f64::max);
    let viol = eq_viol.max(ineq_viol);

    if viol <= opts.constraint_tol {
        return Ok(OptimizeResult {
            x,
            fun: fx,
            grad_norm: 0.0,
            max_constraint_violation: viol,
            iterations: total_iters,
            function_calls: total_nfev,
            converged: true,
            message: "SLSQP converged within constraint tolerance".to_owned(),
        });
    }
    if let Some((bx, bf, bv)) = best_feasible {
        return Ok(OptimizeResult {
            x: bx,
            fun: bf,
            grad_norm: 0.0,
            max_constraint_violation: bv,
            iterations: total_iters,
            function_calls: total_nfev,
            converged: true,
            message: "SLSQP returned best feasible point".to_owned(),
        });
    }

    Err(NumError::InfeasibleProblem(format!(
        "Constraints could not be satisfied (max violation={viol:.3e} > tol={:.3e})",
        opts.constraint_tol
    )))
}
