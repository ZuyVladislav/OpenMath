use faer::{Mat, linalg::solvers::Solve};
use serde::{Deserialize, Serialize};

use crate::{NumError, dop853_coeffs, roots::brentq};

/// ODE integration method.
#[derive(Clone, Copy, Debug, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum OdeMethod {
    /// Explicit Dormand-Prince 5(4) Runge-Kutta with 4th-order dense output.
    Rk45,
    /// Explicit Hairer-Norsett-Wanner 8(5,3) high-precision Runge-Kutta.
    Dop853,
    /// Implicit 3-stage 5th-order Radau IIA for stiff systems.
    Radau,
    /// Implicit variable-order (1-5) Backward Differentiation Formula for stiff systems.
    Bdf,
}

impl OdeMethod {
    pub fn parse(s: &str) -> Result<Self, NumError> {
        match s.trim().to_ascii_lowercase().as_str() {
            "" | "rk45" | "dopri5" => Ok(Self::Rk45),
            "dop853" | "rk8" => Ok(Self::Dop853),
            "radau" | "radau5" | "radau_iia" => Ok(Self::Radau),
            "bdf" | "stiff" => Ok(Self::Bdf),
            other => Err(NumError::InvalidInput(format!(
                "Unknown ODE method '{other}' (expected 'RK45', 'DOP853', 'Radau', or 'BDF')"
            ))),
        }
    }

    pub fn as_str(self) -> &'static str {
        match self {
            Self::Rk45 => "RK45",
            Self::Dop853 => "DOP853",
            Self::Radau => "Radau",
            Self::Bdf => "BDF",
        }
    }
}

/// ODE solver configuration options matching `scipy.integrate.solve_ivp`.
#[derive(Clone, Debug, Serialize, Deserialize)]
pub struct OdeOptions {
    pub method: OdeMethod,
    pub rtol: f64,
    pub atol: Vec<f64>,
    pub max_step: f64,
    pub first_step: Option<f64>,
    pub t_eval: Option<Vec<f64>>,
    pub max_steps: usize,
}

impl Default for OdeOptions {
    fn default() -> Self {
        Self {
            method: OdeMethod::Rk45,
            rtol: 1e-6,
            atol: vec![1e-9],
            max_step: f64::INFINITY,
            first_step: None,
            t_eval: None,
            max_steps: 200_000,
        }
    }
}

/// Callback signature for ODE event functions `g(t, y) -> scalar`.
pub type EventCallback<'a> = &'a mut dyn FnMut(f64, &[f64]) -> Result<f64, NumError>;

/// Event specification for zero-crossing detection `g(t, y) = 0`.
pub struct OdeEvent<'a> {
    pub func: EventCallback<'a>,
    pub terminal: bool,
    /// `0.0` detects both crossings, `+1.0` rising (`-` to `+`), `-1.0` falling (`+` to `-`).
    pub direction: f64,
}

/// Solution returned by `solve_ivp`.
#[derive(Clone, Debug, Serialize, Deserialize)]
pub struct OdeSolution {
    pub method: String,
    pub t: Vec<f64>,
    /// States `y[k]` of length `dim` corresponding to each `t[k]`.
    pub y: Vec<Vec<f64>>,
    pub t_events: Vec<Vec<f64>>,
    pub y_events: Vec<Vec<Vec<f64>>>,
    pub nfev: usize,
    pub njev: usize,
    pub nlu: usize,
    pub nsteps: usize,
    pub status: i32,
    pub success: bool,
    pub message: String,
}

fn expand_atol(atol: &[f64], dim: usize) -> Result<Vec<f64>, NumError> {
    if atol.is_empty() {
        return Ok(vec![1e-9; dim]);
    }
    let expanded = if atol.len() == 1 {
        vec![atol[0]; dim]
    } else if atol.len() == dim {
        atol.to_vec()
    } else {
        return Err(NumError::InvalidInput(format!(
            "atol length {} must be 1 or state dimension {dim}",
            atol.len()
        )));
    };
    if expanded.iter().any(|&v| !v.is_finite() || v <= 0.0) {
        return Err(NumError::InvalidInput(
            "atol entries must be finite and positive".to_owned(),
        ));
    }
    Ok(expanded)
}

fn rms_norm(err: &[f64], scale: &[f64]) -> f64 {
    let n = err.len() as f64;
    let sum_sq: f64 = err
        .iter()
        .zip(scale.iter())
        .map(|(&e, &s)| {
            let r = e / s;
            r * r
        })
        .sum();
    (sum_sq / n).sqrt()
}

/// Hairer-Norsett-Wanner automatic initial step size selection (`select_initial_step`).
#[allow(clippy::too_many_arguments)]
fn select_initial_step<F>(
    f: &mut F,
    t0: f64,
    y0: &[f64],
    f0: &[f64],
    direction: f64,
    order: f64,
    rtol: f64,
    atol: &[f64],
    t_bound: f64,
    max_step: f64,
    nfev: &mut usize,
) -> Result<f64, NumError>
where
    F: FnMut(f64, &[f64]) -> Result<Vec<f64>, NumError>,
{
    let n = y0.len();
    let span = (t_bound - t0).abs();
    if span == 0.0 {
        return Ok(0.0);
    }
    let scale: Vec<f64> = (0..n).map(|i| atol[i] + y0[i].abs() * rtol).collect();
    let d0 = rms_norm(y0, &scale);
    let d1 = rms_norm(f0, &scale);
    let h0 = if d0 < 1e-5 || d1 < 1e-5 {
        1e-6_f64
    } else {
        0.01 * d0 / d1
    };
    let h0 = h0.min(span).min(max_step);

    let y1: Vec<f64> = (0..n).map(|i| y0[i] + h0 * direction * f0[i]).collect();
    let f1 = f(t0 + h0 * direction, &y1)?;
    *nfev += 1;
    let df: Vec<f64> = (0..n).map(|i| f1[i] - f0[i]).collect();
    let d2 = rms_norm(&df, &scale) / h0;

    let h1 = if d1 <= 1e-15 && d2 <= 1e-15 {
        1e-6_f64.max(h0 * 1e-3)
    } else {
        (0.01 / d1.max(d2)).powf(1.0 / (order + 1.0))
    };
    Ok((100.0 * h0).min(h1).min(span).min(max_step))
}

/// Finite-difference Jacobian `df/dy` (`n x n`) with column scaling.
#[allow(clippy::too_many_arguments)]
fn compute_ode_jacobian<F>(
    f: &mut F,
    t: f64,
    y: &[f64],
    fy: &[f64],
    rtol: f64,
    atol: &[f64],
    nfev: &mut usize,
    njev: &mut usize,
) -> Result<Mat<f64>, NumError>
where
    F: FnMut(f64, &[f64]) -> Result<Vec<f64>, NumError>,
{
    let n = y.len();
    let mut jac = Mat::<f64>::zeros(n, n);
    let mut yp = y.to_vec();
    let sqrt_eps = f64::EPSILON.sqrt();
    for j in 0..n {
        let thresh = atol[j] / rtol.max(1e-15);
        let h = sqrt_eps * y[j].abs().max(thresh).max(1e-7);
        let orig = yp[j];
        yp[j] = orig + h;
        let fp = f(t, &yp)?;
        *nfev += 1;
        yp[j] = orig;
        for i in 0..n {
            let d = (fp[i] - fy[i]) / h;
            if !d.is_finite() {
                return Err(NumError::NumericalInstability(
                    "Non-finite ODE Jacobian entry".to_owned(),
                ));
            }
            jac[(i, j)] = d;
        }
    }
    *njev += 1;
    Ok(jac)
}

/// Cubic Hermite dense interpolant on `[t_old, t_new]` used as a fallback/uniform interface.
fn eval_hermite(
    t_old: f64,
    h: f64,
    y_old: &[f64],
    f_old: &[f64],
    y_new: &[f64],
    f_new: &[f64],
    t_q: f64,
) -> Vec<f64> {
    let s = (t_q - t_old) / h;
    let s2 = s * s;
    let s3 = s2 * s;
    let h00 = 2.0 * s3 - 3.0 * s2 + 1.0;
    let h10 = s3 - 2.0 * s2 + s;
    let h01 = -2.0 * s3 + 3.0 * s2;
    let h11 = s3 - s2;
    (0..y_old.len())
        .map(|i| h00 * y_old[i] + h * h10 * f_old[i] + h01 * y_new[i] + h * h11 * f_new[i])
        .collect()
}

/// Check and locate zero-crossings for all events over step `[t_old, t_new]` using `brentq`
/// on the continuous dense interpolant `interp(t) -> y(t)`.
/// Returns `Some(t_terminate)` if a terminal event fired.
#[allow(clippy::too_many_arguments)]
fn handle_step_events<I>(
    events: &mut [OdeEvent<'_>],
    g_prev: &mut [f64],
    t_old: f64,
    t_new: f64,
    y_new: &[f64],
    direction: f64,
    interp: &I,
    t_events: &mut [Vec<f64>],
    y_events: &mut [Vec<Vec<f64>>],
) -> Result<Option<(f64, Vec<f64>)>, NumError>
where
    I: Fn(f64) -> Vec<f64>,
{
    if events.is_empty() {
        return Ok(None);
    }
    let mut g_curr = Vec::with_capacity(events.len());
    for ev in events.iter_mut() {
        g_curr.push((ev.func)(t_new, y_new)?);
    }

    let mut active_hits: Vec<(usize, f64, Vec<f64>, bool)> = Vec::new();
    for (idx, ev) in events.iter_mut().enumerate() {
        let g0 = g_prev[idx];
        let g1 = g_curr[idx];
        let crossed_up = g0 <= 0.0 && g1 > 0.0;
        let crossed_down = g0 >= 0.0 && g1 < 0.0;
        let exact_hit = g1 == 0.0 && g0 != 0.0;
        let triggered = if ev.direction > 0.0 {
            crossed_up || (exact_hit && g0 < 0.0)
        } else if ev.direction < 0.0 {
            crossed_down || (exact_hit && g0 > 0.0)
        } else {
            crossed_up || crossed_down || exact_hit
        };

        if triggered && g0 != 0.0 {
            let root_t = if g1 == 0.0 {
                t_new
            } else {
                let tol = 4.0 * f64::EPSILON * t_old.abs().max(t_new.abs()).max(1.0);
                match brentq(
                    |tq| {
                        let yq = interp(tq);
                        (ev.func)(tq, &yq)
                    },
                    t_old,
                    t_new,
                    tol,
                    4.0 * f64::EPSILON,
                    100,
                ) {
                    Ok(r) => r.root,
                    Err(_) => 0.5 * (t_old + t_new),
                }
            };
            let root_y = interp(root_t);
            active_hits.push((idx, root_t, root_y, ev.terminal));
        }
    }

    g_prev.copy_from_slice(&g_curr);

    if active_hits.is_empty() {
        return Ok(None);
    }
    // Sort hits in integration direction
    active_hits.sort_by(|a, b| (direction * a.1).total_cmp(&(direction * b.1)));

    let mut term_stop: Option<(f64, Vec<f64>)> = None;
    for (idx, rt, ry, is_term) in active_hits {
        if let Some((t_stop, _)) = &term_stop
            && direction * (rt - *t_stop) > 0.0
        {
            continue;
        }
        t_events[idx].push(rt);
        y_events[idx].push(ry.clone());
        if is_term && term_stop.is_none() {
            term_stop = Some((rt, ry));
        }
    }
    Ok(term_stop)
}

/// General ODE initial value problem solver (`solve_ivp`) supporting `RK45`, `DOP853`, `Radau`,
/// and `BDF` with adaptive step size, dense output (`t_eval`), event detection, and optional
/// analytical Jacobian.
pub fn solve_ivp<F, J>(
    mut f: F,
    t_span: (f64, f64),
    y0: &[f64],
    opts: &OdeOptions,
    mut jac: Option<J>,
    mut events: Vec<OdeEvent<'_>>,
) -> Result<OdeSolution, NumError>
where
    F: FnMut(f64, &[f64]) -> Result<Vec<f64>, NumError>,
    J: FnMut(f64, &[f64]) -> Result<Vec<f64>, NumError>,
{
    let (t0, t_end) = t_span;
    if !t0.is_finite() || !t_end.is_finite() {
        return Err(NumError::InvalidInput(
            "t_span endpoints must be finite".to_owned(),
        ));
    }
    if y0.is_empty() || y0.iter().any(|v| !v.is_finite()) {
        return Err(NumError::InvalidInput(
            "y0 must be non-empty and finite".to_owned(),
        ));
    }
    if !opts.rtol.is_finite() || opts.rtol <= 0.0 {
        return Err(NumError::InvalidInput("rtol must be positive".to_owned()));
    }
    if !opts.max_step.is_nan() && opts.max_step <= 0.0 {
        return Err(NumError::InvalidInput(
            "max_step must be positive".to_owned(),
        ));
    }
    if opts.max_steps == 0 {
        return Err(NumError::InvalidInput("max_steps must be > 0".to_owned()));
    }

    let n = y0.len();
    let rtol = opts.rtol.max(100.0 * f64::EPSILON);
    let atol = expand_atol(&opts.atol, n)?;
    let direction = if t_end >= t0 { 1.0 } else { -1.0 };

    // Validate t_eval monotonicity and bounds
    let t_eval_vec = if let Some(te) = &opts.t_eval {
        let (tmin, tmax) = if t0 <= t_end { (t0, t_end) } else { (t_end, t0) };
        for (i, &tv) in te.iter().enumerate() {
            if !tv.is_finite() || tv < tmin - 1e-14 * tmin.abs().max(1.0) || tv > tmax + 1e-14 * tmax.abs().max(1.0) {
                return Err(NumError::InvalidInput(format!(
                    "t_eval[{i}]={tv} is outside t_span=({t0}, {t_end})"
                )));
            }
            if i > 0 && direction * (tv - te[i - 1]) < 0.0 {
                return Err(NumError::InvalidInput(
                    "t_eval must be sorted in integration direction".to_owned(),
                ));
            }
        }
        Some(te.clone())
    } else {
        None
    };

    let mut t_events = vec![Vec::new(); events.len()];
    let mut y_events = vec![Vec::new(); events.len()];
    let mut g_prev = Vec::with_capacity(events.len());
    for ev in events.iter_mut() {
        g_prev.push((ev.func)(t0, y0)?);
    }

    if t0 == t_end {
        return Ok(OdeSolution {
            method: opts.method.as_str().to_owned(),
            t: vec![t0],
            y: vec![y0.to_vec()],
            t_events,
            y_events,
            nfev: 0,
            njev: 0,
            nlu: 0,
            nsteps: 0,
            status: 0,
            success: true,
            message: "Zero-length integration interval".to_owned(),
        });
    }

    match opts.method {
        OdeMethod::Rk45 => solve_rk45(
            &mut f,
            t0,
            t_end,
            y0,
            rtol,
            &atol,
            opts.max_step,
            opts.first_step,
            t_eval_vec.as_deref(),
            opts.max_steps,
            &mut events,
            &mut g_prev,
            &mut t_events,
            &mut y_events,
        ),
        OdeMethod::Dop853 => solve_dop853(
            &mut f,
            t0,
            t_end,
            y0,
            rtol,
            &atol,
            opts.max_step,
            opts.first_step,
            t_eval_vec.as_deref(),
            opts.max_steps,
            &mut events,
            &mut g_prev,
            &mut t_events,
            &mut y_events,
        ),
        OdeMethod::Radau => solve_radau(
            &mut f,
            &mut jac,
            t0,
            t_end,
            y0,
            rtol,
            &atol,
            opts.max_step,
            opts.first_step,
            t_eval_vec.as_deref(),
            opts.max_steps,
            &mut events,
            &mut g_prev,
            &mut t_events,
            &mut y_events,
        ),
        OdeMethod::Bdf => solve_bdf(
            &mut f,
            &mut jac,
            t0,
            t_end,
            y0,
            rtol,
            &atol,
            opts.max_step,
            opts.first_step,
            t_eval_vec.as_deref(),
            opts.max_steps,
            &mut events,
            &mut g_prev,
            &mut t_events,
            &mut y_events,
        ),
    }
}

// ===========================================================================
// 1. RK45 — Dormand-Prince 5(4) with 4th-order dense output (FSAL)
// ===========================================================================

#[allow(clippy::too_many_arguments)]
fn solve_rk45<F>(
    f: &mut F,
    t0: f64,
    t_end: f64,
    y0: &[f64],
    rtol: f64,
    atol: &[f64],
    max_step: f64,
    first_step: Option<f64>,
    t_eval: Option<&[f64]>,
    max_steps: usize,
    events: &mut [OdeEvent<'_>],
    g_prev: &mut [f64],
    t_events: &mut [Vec<f64>],
    y_events: &mut [Vec<Vec<f64>>],
) -> Result<OdeSolution, NumError>
where
    F: FnMut(f64, &[f64]) -> Result<Vec<f64>, NumError>,
{
    const C: [f64; 6] = [0.0, 0.2, 0.3, 0.8, 8.0 / 9.0, 1.0];
    const A21: f64 = 0.2;
    const A31: f64 = 3.0 / 40.0;
    const A32: f64 = 9.0 / 40.0;
    const A41: f64 = 44.0 / 45.0;
    const A42: f64 = -56.0 / 15.0;
    const A43: f64 = 32.0 / 9.0;
    const A51: f64 = 19372.0 / 6561.0;
    const A52: f64 = -25360.0 / 2187.0;
    const A53: f64 = 64448.0 / 6561.0;
    const A54: f64 = -212.0 / 729.0;
    const A61: f64 = 9017.0 / 3168.0;
    const A62: f64 = -355.0 / 33.0;
    const A63: f64 = 46732.0 / 5247.0;
    const A64: f64 = 49.0 / 176.0;
    const A65: f64 = -5103.0 / 18656.0;
    const B: [f64; 6] = [
        35.0 / 384.0,
        0.0,
        500.0 / 1113.0,
        125.0 / 192.0,
        -2187.0 / 6784.0,
        11.0 / 84.0,
    ];
    const E: [f64; 7] = [
        -71.0 / 57600.0,
        0.0,
        71.0 / 16695.0,
        -71.0 / 1920.0,
        17253.0 / 339200.0,
        -22.0 / 525.0,
        1.0 / 40.0,
    ];
    // Shampine 4th-order dense output polynomial P (7 stages x 4 powers s, s^2, s^3, s^4)
    const P: [[f64; 4]; 7] = [
        [1.0, -8048581381.0 / 2820520608.0, 8663915743.0 / 2820520608.0, -12715105075.0 / 11282082432.0],
        [0.0, 0.0, 0.0, 0.0],
        [0.0, 131558114200.0 / 32700410799.0, -68118460800.0 / 10900136933.0, 87487479700.0 / 32700410799.0],
        [0.0, -1754552775.0 / 470086768.0, 14199869525.0 / 1410260304.0, -10690763975.0 / 1880347072.0],
        [0.0, 127303824393.0 / 49829197408.0, -318862633887.0 / 49829197408.0, 701980252875.0 / 199316789632.0],
        [0.0, -282668133.0 / 205662961.0, 2019193451.0 / 616988883.0, -1453857185.0 / 822651844.0],
        [0.0, 40617522.0 / 29380423.0, -110615467.0 / 29380423.0, 69997945.0 / 29380423.0],
    ];

    let n = y0.len();
    let direction = if t_end >= t0 { 1.0 } else { -1.0 };
    let mut t = t0;
    let mut y = y0.to_vec();
    let mut f0 = f(t, &y)?;
    let mut nfev = 1usize;

    let mut h_abs = match first_step {
        Some(h) if h > 0.0 => h.min((t_end - t0).abs()).min(max_step),
        _ => select_initial_step(f, t, &y, &f0, direction, 4.0, rtol, atol, t_end, max_step, &mut nfev)?,
    };

    let mut ts = Vec::new();
    let mut ys = Vec::new();
    let mut eval_idx = 0usize;
    if let Some(te) = t_eval {
        while eval_idx < te.len() && (te[eval_idx] - t0).abs() <= 1e-14 * t0.abs().max(1.0) {
            ts.push(te[eval_idx]);
            ys.push(y.clone());
            eval_idx += 1;
        }
    } else {
        ts.push(t);
        ys.push(y.clone());
    }

    let mut nsteps = 0usize;
    let mut status = 0i32;
    let mut message = "Integration reached end of t_span".to_owned();

    let mut k2 = vec![0.0; n];
    let mut k3 = vec![0.0; n];
    let mut k4 = vec![0.0; n];
    let mut k5 = vec![0.0; n];
    let mut k6 = vec![0.0; n];
    let mut y_tmp = vec![0.0; n];
    let mut y_new = vec![0.0; n];
    let mut err_vec = vec![0.0; n];
    let mut scale = vec![0.0; n];

    while direction * (t_end - t) > 0.0 {
        if nsteps >= max_steps {
            return Err(NumError::LimitExceeded(format!(
                "RK45 exceeded max_steps={max_steps} at t={t:.6e}"
            )));
        }
        let min_step = 10.0 * f64::EPSILON * t.abs().max(1.0);
        if h_abs > max_step {
            h_abs = max_step;
        }
        if h_abs < min_step {
            h_abs = min_step;
        }

        let mut step_accepted = false;
        let mut h = h_abs * direction;
        let mut k7 = vec![0.0; n];
        let mut t_new = t;

        for _ in 0..60 {
            if direction * (t + h - t_end) > 0.0 {
                h = t_end - t;
                h_abs = h.abs();
            }
            t_new = t + h;
            if t_new == t {
                return Err(NumError::NumericalInstability(format!(
                    "RK45 step size underflow at t={t:.6e}"
                )));
            }

            for i in 0..n {
                y_tmp[i] = y[i] + h * A21 * f0[i];
            }
            k2 = f(t + C[1] * h, &y_tmp)?;

            for i in 0..n {
                y_tmp[i] = y[i] + h * (A31 * f0[i] + A32 * k2[i]);
            }
            k3 = f(t + C[2] * h, &y_tmp)?;

            for i in 0..n {
                y_tmp[i] = y[i] + h * (A41 * f0[i] + A42 * k2[i] + A43 * k3[i]);
            }
            k4 = f(t + C[3] * h, &y_tmp)?;

            for i in 0..n {
                y_tmp[i] = y[i] + h * (A51 * f0[i] + A52 * k2[i] + A53 * k3[i] + A54 * k4[i]);
            }
            k5 = f(t + C[4] * h, &y_tmp)?;

            for i in 0..n {
                y_tmp[i] = y[i]
                    + h * (A61 * f0[i] + A62 * k2[i] + A63 * k3[i] + A64 * k4[i] + A65 * k5[i]);
            }
            k6 = f(t + C[5] * h, &y_tmp)?;

            for i in 0..n {
                y_new[i] = y[i]
                    + h * (B[0] * f0[i] + B[2] * k3[i] + B[3] * k4[i] + B[4] * k5[i] + B[5] * k6[i]);
            }
            k7 = f(t_new, &y_new)?;
            nfev += 6;

            if y_new.iter().any(|v| !v.is_finite()) || k7.iter().any(|v| !v.is_finite()) {
                h_abs *= 0.25;
                h = h_abs * direction;
                continue;
            }

            for i in 0..n {
                scale[i] = atol[i] + y[i].abs().max(y_new[i].abs()) * rtol;
                err_vec[i] = h
                    * (E[0] * f0[i]
                        + E[2] * k3[i]
                        + E[3] * k4[i]
                        + E[4] * k5[i]
                        + E[5] * k6[i]
                        + E[6] * k7[i]);
            }
            let err_norm = rms_norm(&err_vec, &scale);

            if err_norm <= 1.0 {
                let factor = if err_norm == 0.0 {
                    10.0
                } else {
                    (0.9 * err_norm.powf(-0.2)).clamp(0.2, 10.0)
                };
                h_abs = (h_abs * factor).min(max_step);
                step_accepted = true;
                break;
            } else {
                let factor = (0.9 * err_norm.powf(-0.2)).clamp(0.2, 0.8);
                h_abs *= factor;
                h = h_abs * direction;
                if h_abs < min_step {
                    return Err(NumError::NumericalInstability(format!(
                        "RK45 required step size smaller than machine epsilon at t={t:.6e}"
                    )));
                }
            }
        }
        if !step_accepted {
            return Err(NumError::ConvergenceFailed(format!(
                "RK45 could not find acceptable step at t={t:.6e}"
            )));
        }

        // Dense output polynomial on [t, t_new]
        let t_old = t;
        let y_old = y.clone();
        let interp = |tq: f64| -> Vec<f64> {
            let s = (tq - t_old) / h;
            let s2 = s * s;
            let s3 = s2 * s;
            let s4 = s2 * s2;
            let mut out = y_old.clone();
            let stages: [&[f64]; 7] = [&f0, &k2, &k3, &k4, &k5, &k6, &k7];
            for (st_i, kvec) in stages.iter().enumerate() {
                let w = h * (P[st_i][0] * s + P[st_i][1] * s2 + P[st_i][2] * s3 + P[st_i][3] * s4);
                if w != 0.0 {
                    for j in 0..n {
                        out[j] += w * kvec[j];
                    }
                }
            }
            out
        };

        let term = handle_step_events(
            events,
            g_prev,
            t_old,
            t_new,
            &y_new,
            direction,
            &interp,
            t_events,
            y_events,
        )?;
        let (eff_t, eff_y, terminated) = match term {
            Some((tt, ty)) => (tt, ty, true),
            None => (t_new, y_new.clone(), false),
        };

        if let Some(te) = t_eval {
            while eval_idx < te.len()
                && direction * (te[eval_idx] - eff_t) <= 1e-14 * eff_t.abs().max(1.0)
            {
                let tq = te[eval_idx];
                ts.push(tq);
                if (tq - eff_t).abs() <= 1e-14 * eff_t.abs().max(1.0) {
                    ys.push(eff_y.clone());
                } else {
                    ys.push(interp(tq));
                }
                eval_idx += 1;
            }
        } else {
            ts.push(eff_t);
            ys.push(eff_y.clone());
        }

        t = eff_t;
        y = eff_y;
        f0 = k7;
        nsteps += 1;

        if terminated {
            status = 1;
            message = "A termination event occurred".to_owned();
            break;
        }
    }

    Ok(OdeSolution {
        method: "RK45".to_owned(),
        t: ts,
        y: ys,
        t_events: t_events.to_vec(),
        y_events: y_events.to_vec(),
        nfev,
        njev: 0,
        nlu: 0,
        nsteps,
        status,
        success: true,
        message,
    })
}

// ===========================================================================
// 2. DOP853 — Hairer-Norsett-Wanner 8(5,3) high-order Runge-Kutta
// ===========================================================================

#[allow(clippy::too_many_arguments)]
fn solve_dop853<F>(
    f: &mut F,
    t0: f64,
    t_end: f64,
    y0: &[f64],
    rtol: f64,
    atol: &[f64],
    max_step: f64,
    first_step: Option<f64>,
    t_eval: Option<&[f64]>,
    max_steps: usize,
    events: &mut [OdeEvent<'_>],
    g_prev: &mut [f64],
    t_events: &mut [Vec<f64>],
    y_events: &mut [Vec<Vec<f64>>],
) -> Result<OdeSolution, NumError>
where
    F: FnMut(f64, &[f64]) -> Result<Vec<f64>, NumError>,
{
    let n = y0.len();
    let direction = if t_end >= t0 { 1.0 } else { -1.0 };
    let mut t = t0;
    let mut y = y0.to_vec();
    let mut f0 = f(t, &y)?;
    let mut nfev = 1usize;

    let mut h_abs = match first_step {
        Some(h) if h > 0.0 => h.min((t_end - t0).abs()).min(max_step),
        _ => select_initial_step(f, t, &y, &f0, direction, 7.0, rtol, atol, t_end, max_step, &mut nfev)?,
    };

    let mut ts = Vec::new();
    let mut ys = Vec::new();
    let mut eval_idx = 0usize;
    if let Some(te) = t_eval {
        while eval_idx < te.len() && (te[eval_idx] - t0).abs() <= 1e-14 * t0.abs().max(1.0) {
            ts.push(te[eval_idx]);
            ys.push(y.clone());
            eval_idx += 1;
        }
    } else {
        ts.push(t);
        ys.push(y.clone());
    }

    let mut k = vec![vec![0.0_f64; n]; 16];
    let mut y_tmp = vec![0.0_f64; n];
    let mut y_new = vec![0.0_f64; n];
    let mut err5 = vec![0.0_f64; n];
    let mut err3 = vec![0.0_f64; n];
    let mut scale = vec![0.0_f64; n];
    let mut nsteps = 0usize;
    let mut status = 0i32;
    let mut message = "Integration reached end of t_span".to_owned();

    while direction * (t_end - t) > 0.0 {
        if nsteps >= max_steps {
            return Err(NumError::LimitExceeded(format!(
                "DOP853 exceeded max_steps={max_steps} at t={t:.6e}"
            )));
        }
        let min_step = 10.0 * f64::EPSILON * t.abs().max(1.0);
        h_abs = h_abs.clamp(min_step, max_step);

        let mut step_accepted = false;
        let mut h = h_abs * direction;
        let mut t_new = t;
        k[0].copy_from_slice(&f0);

        for _ in 0..60 {
            if direction * (t + h - t_end) > 0.0 {
                h = t_end - t;
                h_abs = h.abs();
            }
            t_new = t + h;
            if t_new == t {
                return Err(NumError::NumericalInstability(format!(
                    "DOP853 step size underflow at t={t:.6e}"
                )));
            }

            // 11 internal stages (s = 1..12)
            for s in 1..12 {
                let a_row = &dop853_coeffs::A[s];
                for i in 0..n {
                    let mut sum = 0.0;
                    for j in 0..s {
                        let a_sj = a_row[j];
                        if a_sj != 0.0 {
                            sum += a_sj * k[j][i];
                        }
                    }
                    y_tmp[i] = y[i] + h * sum;
                }
                k[s] = f(t + dop853_coeffs::C[s] * h, &y_tmp)?;
            }
            // 8th-order solution update
            for (i, y_out) in y_new.iter_mut().enumerate() {
                let mut sum = 0.0;
                for (&bj, kj) in dop853_coeffs::B.iter().zip(k.iter()) {
                    if bj != 0.0 {
                        sum += bj * kj[i];
                    }
                }
                *y_out = y[i] + h * sum;
            }
            // FSAL stage k[12] = f(t_new, y_new)
            k[12] = f(t_new, &y_new)?;
            nfev += 12;

            if y_new.iter().any(|v| !v.is_finite()) || k[12].iter().any(|v| !v.is_finite()) {
                h_abs *= 0.25;
                h = h_abs * direction;
                continue;
            }

            // Combined 5th & 3rd order Hairer-Norsett-Wanner error estimator
            for i in 0..n {
                scale[i] = atol[i] + y[i].abs().max(y_new[i].abs()) * rtol;
                let mut e5 = 0.0;
                let mut e3 = 0.0;
                for ((&cj5, &cj3), kj) in dop853_coeffs::E5
                    .iter()
                    .zip(dop853_coeffs::E3.iter())
                    .zip(k.iter())
                {
                    if cj5 != 0.0 {
                        e5 += cj5 * kj[i];
                    }
                    if cj3 != 0.0 {
                        e3 += cj3 * kj[i];
                    }
                }
                err5[i] = h * e5;
                err3[i] = h * e3;
            }
            let e5_norm_sq = err5
                .iter()
                .zip(scale.iter())
                .map(|(&e, &s)| (e / s).powi(2))
                .sum::<f64>();
            let e3_norm_sq = err3
                .iter()
                .zip(scale.iter())
                .map(|(&e, &s)| (e / s).powi(2))
                .sum::<f64>();
            let denom = e5_norm_sq + 0.01 * e3_norm_sq;
            let err_norm = if denom == 0.0 {
                0.0
            } else {
                let err_val = (e5_norm_sq / (n as f64)) * (e5_norm_sq / denom).sqrt();
                err_val.sqrt()
            };

            if err_norm <= 1.0 {
                let factor = if err_norm == 0.0 {
                    10.0
                } else {
                    (0.9 * err_norm.powf(-1.0 / 8.0)).clamp(0.2, 10.0)
                };
                h_abs = (h_abs * factor).min(max_step);
                step_accepted = true;
                break;
            } else {
                let factor = (0.9 * err_norm.powf(-1.0 / 8.0)).clamp(0.2, 0.8);
                h_abs *= factor;
                h = h_abs * direction;
                if h_abs < min_step {
                    return Err(NumError::NumericalInstability(format!(
                        "DOP853 step size underflow at t={t:.6e}"
                    )));
                }
            }
        }
        if !step_accepted {
            return Err(NumError::ConvergenceFailed(format!(
                "DOP853 failed to accept step at t={t:.6e}"
            )));
        }

        // Native 7th-order Hairer-Norsett-Wanner DOP853 dense output (3 extra stages only when needed)
        let t_old = t;
        let y_old = y.clone();
        let f_old = f0.clone();
        let f_new = k[12].clone();
        let need_interp = !events.is_empty()
            || t_eval.is_some_and(|te| {
                eval_idx < te.len()
                    && direction * (te[eval_idx] - t_new) < -1e-14 * t_new.abs().max(1.0)
            });

        let dense_f: Option<[Vec<f64>; 7]> = if need_interp {
            for s in 13..16 {
                let a_row = &dop853_coeffs::A[s];
                for (i, yt) in y_tmp.iter_mut().enumerate() {
                    let mut sum = 0.0;
                    for j in 0..s {
                        let a_sj = a_row[j];
                        if a_sj != 0.0 {
                            sum += a_sj * k[j][i];
                        }
                    }
                    *yt = y_old[i] + h * sum;
                }
                k[s] = f(t_old + dop853_coeffs::C[s] * h, &y_tmp)?;
            }
            nfev += 3;

            let f0_d: Vec<f64> = (0..n).map(|i| y_new[i] - y_old[i]).collect();
            let f1_d: Vec<f64> = (0..n).map(|i| h * f_old[i] - f0_d[i]).collect();
            let f2_d: Vec<f64> = (0..n).map(|i| f0_d[i] - h * f_new[i] - f1_d[i]).collect();
            let mut d_terms = [vec![0.0; n], vec![0.0; n], vec![0.0; n], vec![0.0; n]];
            for (r, term_slot) in d_terms.iter_mut().enumerate() {
                for (i, out_v) in term_slot.iter_mut().enumerate() {
                    let mut sum = 0.0;
                    for (&drj, kj) in dop853_coeffs::D[r].iter().zip(k.iter()) {
                        if drj != 0.0 {
                            sum += drj * kj[i];
                        }
                    }
                    *out_v = h * sum;
                }
            }
            Some([
                f0_d,
                f1_d,
                f2_d,
                d_terms[0].clone(),
                d_terms[1].clone(),
                d_terms[2].clone(),
                d_terms[3].clone(),
            ])
        } else {
            None
        };

        let interp = |tq: f64| -> Vec<f64> {
            if let Some(ref f_poly) = dense_f {
                let s = (tq - t_old) / h;
                let s1 = 1.0 - s;
                (0..n)
                    .map(|i| {
                        let mut v = f_poly[6][i];
                        v = f_poly[5][i] + s * v;
                        v = f_poly[4][i] + s1 * v;
                        v = f_poly[3][i] + s * v;
                        v = f_poly[2][i] + s1 * v;
                        v = f_poly[1][i] + s * v;
                        v = f_poly[0][i] + s1 * v;
                        y_old[i] + s * v
                    })
                    .collect()
            } else {
                eval_hermite(t_old, h, &y_old, &f_old, &y_new, &f_new, tq)
            }
        };

        let term = handle_step_events(
            events,
            g_prev,
            t_old,
            t_new,
            &y_new,
            direction,
            &interp,
            t_events,
            y_events,
        )?;
        let (eff_t, eff_y, terminated) = match term {
            Some((tt, ty)) => (tt, ty, true),
            None => (t_new, y_new.clone(), false),
        };

        if let Some(te) = t_eval {
            while eval_idx < te.len()
                && direction * (te[eval_idx] - eff_t) <= 1e-14 * eff_t.abs().max(1.0)
            {
                let tq = te[eval_idx];
                ts.push(tq);
                if (tq - eff_t).abs() <= 1e-14 * eff_t.abs().max(1.0) {
                    ys.push(eff_y.clone());
                } else {
                    ys.push(interp(tq));
                }
                eval_idx += 1;
            }
        } else {
            ts.push(eff_t);
            ys.push(eff_y.clone());
        }

        t = eff_t;
        y = eff_y;
        f0 = f_new;
        nsteps += 1;

        if terminated {
            status = 1;
            message = "A termination event occurred".to_owned();
            break;
        }
    }

    Ok(OdeSolution {
        method: "DOP853".to_owned(),
        t: ts,
        y: ys,
        t_events: t_events.to_vec(),
        y_events: y_events.to_vec(),
        nfev,
        njev: 0,
        nlu: 0,
        nsteps,
        status,
        success: true,
        message,
    })
}

// ===========================================================================
// 3. Radau IIA — 3-stage 5th-order implicit Runge-Kutta (Hairer & Wanner IV.8)
// ===========================================================================

#[allow(clippy::too_many_arguments)]
fn solve_radau<F, J>(
    f: &mut F,
    jac_fn: &mut Option<J>,
    t0: f64,
    t_end: f64,
    y0: &[f64],
    rtol: f64,
    atol: &[f64],
    max_step: f64,
    first_step: Option<f64>,
    t_eval: Option<&[f64]>,
    max_steps: usize,
    events: &mut [OdeEvent<'_>],
    g_prev: &mut [f64],
    t_events: &mut [Vec<f64>],
    y_events: &mut [Vec<Vec<f64>>],
) -> Result<OdeSolution, NumError>
where
    F: FnMut(f64, &[f64]) -> Result<Vec<f64>, NumError>,
    J: FnMut(f64, &[f64]) -> Result<Vec<f64>, NumError>,
{
    const SQRT6: f64 = 2.449489742783178;
    const C: [f64; 3] = [(4.0 - SQRT6) / 10.0, (4.0 + SQRT6) / 10.0, 1.0];
    const GAMMA: f64 = 3.637834252744496;
    const ALPHA: f64 = 2.681082873627754;
    const BETA: f64 = 3.0504301992474123;
    const T: [[f64; 3]; 3] = [
        [0.09123239487089307, 0.12845806217830086, -0.0273086547513214],
        [0.24171793270710726, -0.18563595103095715, 0.3482489043965752],
        [0.966048182615093, -0.909403517646862, 0.0],
    ];
    const TI: [[f64; 3]; 3] = [
        [4.325579890063156, 0.339199251815809, 0.5417705399358742],
        [4.59501036719607, 0.36032719733585505, -0.5241056860367596],
        [-0.5529697490581569, 2.8281471315512685, -0.6554177471960013],
    ];
    const E_ERR: [f64; 3] = [
        (-13.0 - 7.0 * SQRT6) / 3.0,
        (-13.0 + 7.0 * SQRT6) / 3.0,
        -1.0 / 3.0,
    ];
    const P_COLLOC: [[f64; 3]; 3] = [
        [10.048809399827416, -1.3821427331607492, 1.0 / 3.0],
        [-25.629591449482246, 10.296258116148914, -8.0 / 3.0],
        [15.58078204965483, -8.914115382988165, 10.0 / 3.0],
    ];

    let n = y0.len();
    let direction = if t_end >= t0 { 1.0 } else { -1.0 };
    let mut t = t0;
    let mut y = y0.to_vec();
    let mut f0 = f(t, &y)?;
    let mut nfev = 1usize;
    let mut njev = 0usize;
    let mut nlu = 0usize;

    let mut h_abs = match first_step {
        Some(h) if h > 0.0 => h.min((t_end - t0).abs()).min(max_step),
        _ => select_initial_step(f, t, &y, &f0, direction, 3.0, rtol, atol, t_end, max_step, &mut nfev)?,
    };

    let mut ts = Vec::new();
    let mut ys = Vec::new();
    let mut eval_idx = 0usize;
    if let Some(te) = t_eval {
        while eval_idx < te.len() && (te[eval_idx] - t0).abs() <= 1e-14 * t0.abs().max(1.0) {
            ts.push(te[eval_idx]);
            ys.push(y.clone());
            eval_idx += 1;
        }
    } else {
        ts.push(t);
        ys.push(y.clone());
    }

    let newton_tol = (10.0 * f64::EPSILON / rtol).max(0.03_f64.min(rtol.powf(0.5)));
    let mut jac_mat: Option<Mat<f64>> = None;
    let mut jac_current = false;
    let mut lu_real: Option<faer::linalg::solvers::PartialPivLu<f64>> = None;
    let mut lu_cplx: Option<faer::linalg::solvers::PartialPivLu<faer::c64>> = None;
    let mut h_lu = 0.0_f64;

    let mut prev_colloc: Option<([Vec<f64>; 3], f64)> = None;
    let mut nsteps = 0usize;
    let mut status = 0i32;
    let mut message = "Integration reached end of t_span".to_owned();

    let eval_jac = |f_cb: &mut F,
                    j_cb: &mut Option<J>,
                    t_c: f64,
                    y_c: &[f64],
                    f_c: &[f64],
                    nfev_c: &mut usize,
                    njev_c: &mut usize|
     -> Result<Mat<f64>, NumError> {
        if let Some(jf) = j_cb.as_mut() {
            let flat = jf(t_c, y_c)?;
            if flat.len() != n * n {
                return Err(NumError::InvalidInput(format!(
                    "Analytical ODE Jacobian length {} != {}x{}",
                    flat.len(),
                    n,
                    n
                )));
            }
            *njev_c += 1;
            Ok(Mat::from_fn(n, n, |r, c| flat[r * n + c]))
        } else {
            compute_ode_jacobian(f_cb, t_c, y_c, f_c, rtol, atol, nfev_c, njev_c)
        }
    };

    while direction * (t_end - t) > 0.0 {
        if nsteps >= max_steps {
            return Err(NumError::LimitExceeded(format!(
                "Radau exceeded max_steps={max_steps} at t={t:.6e}"
            )));
        }
        let min_step = 10.0 * f64::EPSILON * t.abs().max(1.0);
        h_abs = h_abs.clamp(min_step, max_step);

        let mut step_accepted = false;
        let mut rejected_once = false;
        let mut h = h_abs * direction;
        let mut t_new = t;
        let mut z = [vec![0.0; n], vec![0.0; n], vec![0.0; n]];
        let mut y_new = vec![0.0; n];
        let mut f_new = vec![0.0; n];

        for _ in 0..80 {
            if direction * (t + h - t_end) > 0.0 {
                h = t_end - t;
                h_abs = h.abs();
            }
            t_new = t + h;
            if t_new == t {
                return Err(NumError::NumericalInstability(format!(
                    "Radau step size underflow at t={t:.6e}"
                )));
            }

            // Compute or reuse Jacobian & LU factorizations
            if jac_mat.is_none() {
                jac_mat = Some(eval_jac(f, jac_fn, t, &y, &f0, &mut nfev, &mut njev)?);
                jac_current = true;
                lu_real = None;
                lu_cplx = None;
            }
            if lu_real.is_none() || (h - h_lu).abs() > 1e-12 * h.abs() {
                let jm = jac_mat.as_ref().unwrap();
                let gh = GAMMA / h;
                let a_re = ALPHA / h;
                let b_im = -BETA / h;
                let m_r = Mat::from_fn(n, n, |r, c| {
                    if r == c { gh - jm[(r, c)] } else { -jm[(r, c)] }
                });
                let m_c = Mat::from_fn(n, n, |r, c| {
                    if r == c {
                        faer::c64::new(a_re - jm[(r, c)], b_im)
                    } else {
                        faer::c64::new(-jm[(r, c)], 0.0)
                    }
                });
                lu_real = Some(m_r.partial_piv_lu());
                lu_cplx = Some(m_c.partial_piv_lu());
                h_lu = h;
                nlu += 1;
            }

            // Initial guess for stage increments Z via collocation extrapolation
            if let Some((ref prev_q, prev_h)) = prev_colloc {
                let ratio = h / prev_h;
                for s in 0..3 {
                    let th = 1.0 + C[s] * ratio;
                    for i in 0..n {
                        let q_end = prev_q[0][i] + prev_q[1][i] + prev_q[2][i];
                        let q_val = th * (prev_q[0][i] + th * (prev_q[1][i] + th * prev_q[2][i]));
                        z[s][i] = q_val - q_end;
                    }
                }
            } else {
                for zs in &mut z {
                    zs.fill(0.0);
                }
            }

            // Transform Z -> W = TI * Z
            let mut w = [vec![0.0; n], vec![0.0; n], vec![0.0; n]];
            for s in 0..3 {
                for i in 0..n {
                    w[s][i] = TI[s][0] * z[0][i] + TI[s][1] * z[1][i] + TI[s][2] * z[2][i];
                }
            }

            let scale: Vec<f64> = (0..n).map(|i| atol[i] + y[i].abs() * rtol).collect();
            let mut newton_converged = false;
            let mut d_w_norm_old = 0.0_f64;
            let mut rate = 0.0_f64;
            let mut f_stages = [vec![0.0; n], vec![0.0; n], vec![0.0; n]];
            let max_newton = 7usize;

            let lur = lu_real.as_ref().unwrap();
            let luc = lu_cplx.as_ref().unwrap();
            let gh = GAMMA / h;
            let a_re = ALPHA / h;
            let b_im = -BETA / h;

            for k_it in 0..max_newton {
                let mut finite_ok = true;
                for s in 0..3 {
                    let ys_stage: Vec<f64> = (0..n).map(|i| y[i] + z[s][i]).collect();
                    let fs = f(t + C[s] * h, &ys_stage)?;
                    nfev += 1;
                    if fs.iter().any(|v| !v.is_finite()) {
                        finite_ok = false;
                        break;
                    }
                    f_stages[s] = fs;
                }
                if !finite_ok {
                    break;
                }

                // RHS in transformed basis: rhs_s = (TI * F)_s - (A_diag / h) * w_s
                let rhs_r = Mat::from_fn(n, 1, |i, _| {
                    let tf0 = TI[0][0] * f_stages[0][i]
                        + TI[0][1] * f_stages[1][i]
                        + TI[0][2] * f_stages[2][i];
                    tf0 - gh * w[0][i]
                });
                let rhs_c = Mat::from_fn(n, 1, |i, _| {
                    let tf1 = TI[1][0] * f_stages[0][i]
                        + TI[1][1] * f_stages[1][i]
                        + TI[1][2] * f_stages[2][i];
                    let tf2 = TI[2][0] * f_stages[0][i]
                        + TI[2][1] * f_stages[1][i]
                        + TI[2][2] * f_stages[2][i];
                    // (a_re + i*b_im) * (w1 + i*w2)
                    let aw_re = a_re * w[1][i] - b_im * w[2][i];
                    let aw_im = a_re * w[2][i] + b_im * w[1][i];
                    faer::c64::new(tf1 - aw_re, tf2 - aw_im)
                });

                let dw_r = lur.solve(&rhs_r);
                let dw_c = luc.solve(&rhs_c);

                let mut dw = [vec![0.0; n], vec![0.0; n], vec![0.0; n]];
                let mut sum_sq = 0.0_f64;
                for i in 0..n {
                    dw[0][i] = dw_r[(i, 0)];
                    dw[1][i] = dw_c[(i, 0)].re;
                    dw[2][i] = dw_c[(i, 0)].im;
                    for s in 0..3 {
                        w[s][i] += dw[s][i];
                        let r = dw[s][i] / scale[i];
                        sum_sq += r * r;
                    }
                }
                for s in 0..3 {
                    for i in 0..n {
                        z[s][i] = T[s][0] * w[0][i] + T[s][1] * w[1][i] + T[s][2] * w[2][i];
                    }
                }

                let dw_norm = (sum_sq / (3.0 * n as f64)).sqrt();
                if !dw_norm.is_finite() {
                    break;
                }
                if k_it > 0 {
                    let theta = dw_norm / d_w_norm_old.max(1e-30);
                    rate = theta;
                    if theta >= 1.0 {
                        break;
                    }
                    let eta = theta / (1.0 - theta);
                    if eta * dw_norm < newton_tol {
                        newton_converged = true;
                        break;
                    }
                } else if dw_norm < newton_tol * 0.1 {
                    newton_converged = true;
                    break;
                }
                d_w_norm_old = dw_norm;
            }

            if !newton_converged {
                if !jac_current {
                    jac_mat = Some(eval_jac(f, jac_fn, t, &y, &f0, &mut nfev, &mut njev)?);
                    jac_current = true;
                    lu_real = None;
                    lu_cplx = None;
                    continue;
                }
                h_abs *= 0.5;
                h = h_abs * direction;
                lu_real = None;
                lu_cplx = None;
                rejected_once = true;
                if h_abs < min_step {
                    return Err(NumError::ConvergenceFailed(format!(
                        "Radau Newton iteration failed to converge at t={t:.6e}"
                    )));
                }
                continue;
            }

            // Compute error estimate using the already-factored real matrix (gamma/h I - J)
            for i in 0..n {
                y_new[i] = y[i] + z[2][i];
            }
            let rhs_err = Mat::from_fn(n, 1, |i, _| {
                f0[i] + (E_ERR[0] * z[0][i] + E_ERR[1] * z[1][i] + E_ERR[2] * z[2][i]) / h
            });
            let err_mat = lur.solve(&rhs_err);
            let scale_new: Vec<f64> = (0..n)
                .map(|i| atol[i] + y[i].abs().max(y_new[i].abs()) * rtol)
                .collect();
            let err_vec: Vec<f64> = (0..n).map(|i| err_mat[(i, 0)]).collect();
            let mut err_norm = rms_norm(&err_vec, &scale_new);

            // Hairer & Wanner safety check on first rejection
            if err_norm > 1.0 && rejected_once {
                let y_e: Vec<f64> = (0..n).map(|i| y[i] + err_vec[i]).collect();
                let fe = f(t, &y_e)?;
                nfev += 1;
                let rhs_e2 = Mat::from_fn(n, 1, |i, _| {
                    fe[i] + (E_ERR[0] * z[0][i] + E_ERR[1] * z[1][i] + E_ERR[2] * z[2][i]) / h
                });
                let err2_m = lur.solve(&rhs_e2);
                let err2_v: Vec<f64> = (0..n).map(|i| err2_m[(i, 0)]).collect();
                err_norm = rms_norm(&err2_v, &scale_new);
            }

            if err_norm <= 1.0 {
                f_new = f(t_new, &y_new)?;
                nfev += 1;
                // Step-size prediction (order 4 error estimator)
                let safety = 0.9 * (2.0 * max_newton as f64 + 1.0) / (2.0 * max_newton as f64 + 4.0);
                let factor = if err_norm == 0.0 {
                    10.0
                } else {
                    (safety * err_norm.powf(-0.25)).clamp(0.2, 10.0)
                };
                let h_next = (h_abs * factor).min(max_step);
                // Keep Jacobian & LU when step ratio is near 1 and Newton converged fast
                if rate < 0.001 && h_next / h_abs >= 1.0 && h_next / h_abs <= 1.2 {
                    // Keep exact h_abs to reuse LU factorization!
                } else {
                    h_abs = h_next;
                    lu_real = None;
                    lu_cplx = None;
                }
                if rate > 0.001 {
                    jac_current = false;
                }
                step_accepted = true;
                break;
            } else {
                rejected_once = true;
                let factor = (0.9 * err_norm.powf(-0.25)).clamp(0.2, 0.8);
                h_abs *= factor;
                h = h_abs * direction;
                lu_real = None;
                lu_cplx = None;
                if !jac_current {
                    jac_mat = Some(eval_jac(f, jac_fn, t, &y, &f0, &mut nfev, &mut njev)?);
                    jac_current = true;
                }
                if h_abs < min_step {
                    return Err(NumError::NumericalInstability(format!(
                        "Radau step size underflow at t={t:.6e}"
                    )));
                }
            }
        }
        if !step_accepted {
            return Err(NumError::ConvergenceFailed(format!(
                "Radau failed to accept step at t={t:.6e}"
            )));
        }

        // Exact cubic collocation dense polynomial Q(theta) = y_old + q0*theta + q1*theta^2 + q2*theta^3
        let mut q_poly = [vec![0.0; n], vec![0.0; n], vec![0.0; n]];
        for p_idx in 0..3 {
            for i in 0..n {
                q_poly[p_idx][i] = P_COLLOC[p_idx][0] * z[0][i]
                    + P_COLLOC[p_idx][1] * z[1][i]
                    + P_COLLOC[p_idx][2] * z[2][i];
            }
        }

        let t_old = t;
        let y_old = y.clone();
        let interp = |tq: f64| -> Vec<f64> {
            let th = (tq - t_old) / h;
            (0..n)
                .map(|i| y_old[i] + th * (q_poly[0][i] + th * (q_poly[1][i] + th * q_poly[2][i])))
                .collect()
        };

        let term = handle_step_events(
            events,
            g_prev,
            t_old,
            t_new,
            &y_new,
            direction,
            &interp,
            t_events,
            y_events,
        )?;
        let (eff_t, eff_y, terminated) = match term {
            Some((tt, ty)) => (tt, ty, true),
            None => (t_new, y_new.clone(), false),
        };

        if let Some(te) = t_eval {
            while eval_idx < te.len()
                && direction * (te[eval_idx] - eff_t) <= 1e-14 * eff_t.abs().max(1.0)
            {
                let tq = te[eval_idx];
                ts.push(tq);
                if (tq - eff_t).abs() <= 1e-14 * eff_t.abs().max(1.0) {
                    ys.push(eff_y.clone());
                } else {
                    ys.push(interp(tq));
                }
                eval_idx += 1;
            }
        } else {
            ts.push(eff_t);
            ys.push(eff_y.clone());
        }

        prev_colloc = Some((q_poly, h));
        t = eff_t;
        y = eff_y;
        f0 = f_new;
        nsteps += 1;

        if terminated {
            status = 1;
            message = "A termination event occurred".to_owned();
            break;
        }
    }

    Ok(OdeSolution {
        method: "Radau".to_owned(),
        t: ts,
        y: ys,
        t_events: t_events.to_vec(),
        y_events: y_events.to_vec(),
        nfev,
        njev,
        nlu,
        nsteps,
        status,
        success: true,
        message,
    })
}

// ===========================================================================
// 4. BDF — Variable-Order (1..=5) Variable-Step Backward Differentiation Formula
// ===========================================================================

/// Evaluate Newton interpolating polynomial `P(t_q)` and its derivative `P'(t_q)`
/// through `(t_hist[0..m], y_hist[0..m])` (where `t_hist[0]` is most recent).
fn newton_poly_eval_and_deriv(
    t_hist: &[f64],
    y_hist: &[Vec<f64>],
    m: usize,
    t_q: f64,
) -> (Vec<f64>, Vec<f64>) {
    let n = y_hist[0].len();
    if m == 1 {
        return (y_hist[0].clone(), vec![0.0; n]);
    }
    // Divided differences table dd[j][i] for j = 0..m
    let mut dd: Vec<Vec<f64>> = y_hist[..m].to_vec();
    for order in 1..m {
        for j in (order..m).rev() {
            let denom = t_hist[j] - t_hist[j - order];
            for i in 0..n {
                dd[j][i] = (dd[j][i] - dd[j - 1][i]) / denom;
            }
        }
    }
    // Horner evaluation of value and first derivative simultaneously
    let mut val = dd[m - 1].clone();
    let mut deriv = vec![0.0_f64; n];
    for j in (0..(m - 1)).rev() {
        let dt = t_q - t_hist[j];
        for i in 0..n {
            deriv[i] = deriv[i] * dt + val[i];
            val[i] = val[i] * dt + dd[j][i];
        }
    }
    (val, deriv)
}

#[allow(clippy::too_many_arguments)]
fn solve_bdf<F, J>(
    f: &mut F,
    jac_fn: &mut Option<J>,
    t0: f64,
    t_end: f64,
    y0: &[f64],
    rtol: f64,
    atol: &[f64],
    max_step: f64,
    first_step: Option<f64>,
    t_eval: Option<&[f64]>,
    max_steps: usize,
    events: &mut [OdeEvent<'_>],
    g_prev: &mut [f64],
    t_events: &mut [Vec<f64>],
    y_events: &mut [Vec<Vec<f64>>],
) -> Result<OdeSolution, NumError>
where
    F: FnMut(f64, &[f64]) -> Result<Vec<f64>, NumError>,
    J: FnMut(f64, &[f64]) -> Result<Vec<f64>, NumError>,
{
    let n = y0.len();
    let direction = if t_end >= t0 { 1.0 } else { -1.0 };
    let mut t = t0;
    let mut y = y0.to_vec();
    let mut f0 = f(t, &y)?;
    let mut nfev = 1usize;
    let mut njev = 0usize;
    let mut nlu = 0usize;

    let mut h_abs = match first_step {
        Some(h) if h > 0.0 => h.min((t_end - t0).abs()).min(max_step),
        _ => select_initial_step(f, t, &y, &f0, direction, 1.0, rtol, atol, t_end, max_step, &mut nfev)?,
    };

    let mut ts = Vec::new();
    let mut ys = Vec::new();
    let mut eval_idx = 0usize;
    if let Some(te) = t_eval {
        while eval_idx < te.len() && (te[eval_idx] - t0).abs() <= 1e-14 * t0.abs().max(1.0) {
            ts.push(te[eval_idx]);
            ys.push(y.clone());
            eval_idx += 1;
        }
    } else {
        ts.push(t);
        ys.push(y.clone());
    }

    // Ring history of up to 7 accepted states (index 0 = latest t_n)
    let mut t_hist: Vec<f64> = vec![t0];
    let mut y_hist: Vec<Vec<f64>> = vec![y0.to_vec()];
    let mut order = 1usize;
    let mut n_equal_order = 0usize;

    let newton_tol = (10.0 * f64::EPSILON / rtol).max(0.03_f64.min(rtol.powf(0.5)));
    let mut jac_mat: Option<Mat<f64>> = None;
    let mut jac_current = false;
    let mut lu_mat: Option<faer::linalg::solvers::PartialPivLu<f64>> = None;
    let mut alpha_lu = 0.0_f64;

    let mut nsteps = 0usize;
    let mut status = 0i32;
    let mut message = "Integration reached end of t_span".to_owned();

    let eval_jac = |f_cb: &mut F,
                    j_cb: &mut Option<J>,
                    t_c: f64,
                    y_c: &[f64],
                    f_c: &[f64],
                    nfev_c: &mut usize,
                    njev_c: &mut usize|
     -> Result<Mat<f64>, NumError> {
        if let Some(jf) = j_cb.as_mut() {
            let flat = jf(t_c, y_c)?;
            if flat.len() != n * n {
                return Err(NumError::InvalidInput(format!(
                    "Analytical ODE Jacobian length {} != {}x{}",
                    flat.len(),
                    n,
                    n
                )));
            }
            *njev_c += 1;
            Ok(Mat::from_fn(n, n, |r, c| flat[r * n + c]))
        } else {
            compute_ode_jacobian(f_cb, t_c, y_c, f_c, rtol, atol, nfev_c, njev_c)
        }
    };

    while direction * (t_end - t) > 0.0 {
        if nsteps >= max_steps {
            return Err(NumError::LimitExceeded(format!(
                "BDF exceeded max_steps={max_steps} at t={t:.6e}"
            )));
        }
        let min_step = 10.0 * f64::EPSILON * t.abs().max(1.0);
        h_abs = h_abs.clamp(min_step, max_step);

        let mut step_accepted = false;
        let mut h = h_abs * direction;
        let mut t_new = t;
        let mut y_new = vec![0.0; n];
        let mut f_new = vec![0.0; n];

        for _ in 0..80 {
            if direction * (t + h - t_end) > 0.0 {
                h = t_end - t;
                h_abs = h.abs();
            }
            t_new = t + h;
            if t_new == t {
                return Err(NumError::NumericalInstability(format!(
                    "BDF step size underflow at t={t:.6e}"
                )));
            }

            let k = order.min(t_hist.len());
            // Predictor y_pred = P_{k-1}(t_new) and derivative P'_{k-1}(t_new)
            let (y_pred, dy_pred) = newton_poly_eval_and_deriv(&t_hist, &y_hist, k, t_new);

            // Variable-step BDF leading derivative coefficient alpha0 = sum_{j=0}^{k-1} 1/(t_new - t_{n-j})
            let mut alpha0 = 0.0_f64;
            for &tj in &t_hist[..k] {
                alpha0 += 1.0 / (t_new - tj);
            }

            if jac_mat.is_none() {
                jac_mat = Some(eval_jac(f, jac_fn, t, &y, &f0, &mut nfev, &mut njev)?);
                jac_current = true;
                lu_mat = None;
            }
            if lu_mat.is_none() || (alpha0 - alpha_lu).abs() > 0.2 * alpha_lu.abs().max(1e-30) {
                let jm = jac_mat.as_ref().unwrap();
                let m = Mat::from_fn(n, n, |r, c| {
                    if r == c {
                        alpha0 - jm[(r, c)]
                    } else {
                        -jm[(r, c)]
                    }
                });
                lu_mat = Some(m.partial_piv_lu());
                alpha_lu = alpha0;
                nlu += 1;
            }

            let scale: Vec<f64> = (0..n).map(|i| atol[i] + y_pred[i].abs().max(y[i].abs()) * rtol).collect();
            let mut y_cur = y_pred.clone();
            let mut newton_ok = false;
            let mut d_old = 0.0_f64;
            let max_newton = 6usize;
            let lu = lu_mat.as_ref().unwrap();

            for k_it in 0..max_newton {
                let fk = f(t_new, &y_cur)?;
                nfev += 1;
                if fk.iter().any(|v| !v.is_finite()) {
                    break;
                }
                // Solve (alpha0 * I - J) dy = fk - dy_pred - alpha0 * (y_cur - y_pred)
                let rhs = Mat::from_fn(n, 1, |i, _| {
                    fk[i] - dy_pred[i] - alpha0 * (y_cur[i] - y_pred[i])
                });
                let dy = lu.solve(&rhs);
                let mut dy_vec = vec![0.0_f64; n];
                for i in 0..n {
                    dy_vec[i] = dy[(i, 0)];
                    y_cur[i] += dy_vec[i];
                }
                let d_norm = rms_norm(&dy_vec, &scale);
                if !d_norm.is_finite() {
                    break;
                }
                if k_it > 0 {
                    let rate = d_norm / d_old.max(1e-30);
                    if rate >= 1.0 {
                        break;
                    }
                    let eta = rate / (1.0 - rate);
                    if eta * d_norm < newton_tol {
                        newton_ok = true;
                        f_new = fk;
                        break;
                    }
                } else if d_norm < newton_tol * 0.01 {
                    newton_ok = true;
                    f_new = fk;
                    break;
                }
                d_old = d_norm;
            }

            if !newton_ok {
                if !jac_current {
                    jac_mat = Some(eval_jac(f, jac_fn, t, &y, &f0, &mut nfev, &mut njev)?);
                    jac_current = true;
                    lu_mat = None;
                    continue;
                }
                h_abs *= 0.5;
                h = h_abs * direction;
                lu_mat = None;
                if h_abs < min_step {
                    return Err(NumError::ConvergenceFailed(format!(
                        "BDF Newton failed to converge at t={t:.6e}"
                    )));
                }
                continue;
            }

            // Variable-step BDF exact local truncation error estimate (Hairer-Wanner III.5):
            // LTE_k = (y_cur - y_pred_k) / (alpha0 * (t_new - t_{n-k}))
            let err_scale: Vec<f64> = (0..n)
                .map(|i| atol[i] + y[i].abs().max(y_cur[i].abs()) * rtol)
                .collect();
            let err_vec: Vec<f64> = if t_hist.len() > k {
                let (y_pred_k, _) = newton_poly_eval_and_deriv(&t_hist, &y_hist, k + 1, t_new);
                let factor = 1.0 / (alpha0 * (t_new - t_hist[k])).abs();
                (0..n).map(|i| factor * (y_cur[i] - y_pred_k[i])).collect()
            } else {
                // First step (k=1): compare BDF1 against trapezoidal (BDF1 - Trap = 0.5*h*(f_new - f0))
                (0..n).map(|i| 0.5 * h * (f_new[i] - f0[i])).collect()
            };
            let err_norm = rms_norm(&err_vec, &err_scale);

            if err_norm <= 1.0 {
                y_new = y_cur;
                f_new = f(t_new, &y_new)?;
                nfev += 1;
                jac_current = false;

                // Push new point into history (front = most recent; keep up to 8 points for BDF5 order raising)
                t_hist.insert(0, t_new);
                y_hist.insert(0, y_new.clone());
                if t_hist.len() > 8 {
                    t_hist.pop();
                    y_hist.pop();
                }

                n_equal_order += 1;
                let mut best_factor = if err_norm == 0.0 {
                    10.0
                } else {
                    (0.9 * err_norm.powf(-1.0 / (k as f64 + 1.0))).clamp(0.2, 10.0)
                };

                // Order selection after k+1 accepted steps at current order
                if n_equal_order > k {
                    let mut best_order = k;
                    // Consider lowering order to k - 1 (predictor uses k past points: t_hist[1..=k])
                    if k > 1 && t_hist.len() > k {
                        let (yp_m, _) = newton_poly_eval_and_deriv(&t_hist[1..], &y_hist[1..], k, t_new);
                        let alpha_m: f64 = (1..k).map(|j| 1.0 / (t_new - t_hist[j])).sum();
                        let fac_m = 1.0 / (alpha_m * (t_new - t_hist[k])).abs();
                        let em: Vec<f64> = (0..n).map(|i| fac_m * (y_new[i] - yp_m[i])).collect();
                        let em_norm = rms_norm(&em, &err_scale);
                        let f_m = if em_norm == 0.0 {
                            10.0
                        } else {
                            (0.85 * em_norm.powf(-1.0 / (k as f64))).clamp(0.2, 10.0)
                        };
                        if f_m > best_factor * 1.15 {
                            best_factor = f_m;
                            best_order = k - 1;
                        }
                    }
                    // Consider raising order to k + 1 (up to 5; predictor uses k + 2 past points: t_hist[1..=k+2])
                    if k < 5 && t_hist.len() > k + 2 {
                        let (yp_p, _) =
                            newton_poly_eval_and_deriv(&t_hist[1..], &y_hist[1..], k + 2, t_new);
                        let alpha_p: f64 = (1..=(k + 1)).map(|j| 1.0 / (t_new - t_hist[j])).sum();
                        let fac_p = 1.0 / (alpha_p * (t_new - t_hist[k + 2])).abs();
                        let ep: Vec<f64> = (0..n).map(|i| fac_p * (y_new[i] - yp_p[i])).collect();
                        let ep_norm = rms_norm(&ep, &err_scale);
                        let f_p = if ep_norm == 0.0 {
                            10.0
                        } else {
                            (0.85 * ep_norm.powf(-1.0 / (k as f64 + 2.0))).clamp(0.2, 10.0)
                        };
                        if f_p > best_factor * 1.05 {
                            best_factor = f_p;
                            best_order = k + 1;
                        }
                    }
                    if best_order != order {
                        order = best_order;
                        n_equal_order = 0;
                    }
                } else if order == 1 && t_hist.len() >= 3 && err_norm < 0.5 {
                    order = 2;
                    n_equal_order = 0;
                }

                h_abs = (h_abs * best_factor).min(max_step);
                step_accepted = true;
                break;
            } else {
                let factor = (0.9 * err_norm.powf(-1.0 / (k as f64 + 1.0))).clamp(0.2, 0.8);
                h_abs *= factor;
                h = h_abs * direction;
                lu_mat = None;
                if h_abs < min_step {
                    return Err(NumError::NumericalInstability(format!(
                        "BDF step size underflow at t={t:.6e}"
                    )));
                }
            }
        }
        if !step_accepted {
            return Err(NumError::ConvergenceFailed(format!(
                "BDF failed to accept step at t={t:.6e}"
            )));
        }

        // Dense output via Newton polynomial of current order (with Hermite fallback on order 1)
        let t_old = t;
        let y_old = y.clone();
        let f_old = f0.clone();
        let m_interp = (order + 1).min(t_hist.len());
        let interp = |tq: f64| -> Vec<f64> {
            if m_interp >= 3 {
                newton_poly_eval_and_deriv(&t_hist, &y_hist, m_interp, tq).0
            } else {
                eval_hermite(t_old, h, &y_old, &f_old, &y_new, &f_new, tq)
            }
        };

        let term = handle_step_events(
            events,
            g_prev,
            t_old,
            t_new,
            &y_new,
            direction,
            &interp,
            t_events,
            y_events,
        )?;
        let (eff_t, eff_y, terminated) = match term {
            Some((tt, ty)) => (tt, ty, true),
            None => (t_new, y_new.clone(), false),
        };

        if let Some(te) = t_eval {
            while eval_idx < te.len()
                && direction * (te[eval_idx] - eff_t) <= 1e-14 * eff_t.abs().max(1.0)
            {
                let tq = te[eval_idx];
                ts.push(tq);
                if (tq - eff_t).abs() <= 1e-14 * eff_t.abs().max(1.0) {
                    ys.push(eff_y.clone());
                } else {
                    ys.push(interp(tq));
                }
                eval_idx += 1;
            }
        } else {
            ts.push(eff_t);
            ys.push(eff_y.clone());
        }

        t = eff_t;
        y = eff_y;
        f0 = f_new;
        nsteps += 1;

        if terminated {
            status = 1;
            message = "A termination event occurred".to_owned();
            break;
        }
    }

    Ok(OdeSolution {
        method: "BDF".to_owned(),
        t: ts,
        y: ys,
        t_events: t_events.to_vec(),
        y_events: y_events.to_vec(),
        nfev,
        njev,
        nlu,
        nsteps,
        status,
        success: true,
        message,
    })
}
