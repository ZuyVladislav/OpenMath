use std::f64::consts::PI;

use num_complex::Complex64;
use openmath_num::{
    NumError,
    expr::{CompiledExpr, CompiledVectorExpr},
    fft::{ConvolveMode, convolve, dct, fft, fft2, idct, ifft, ifft2, irfft, rfft},
    integrate::{QuadOptions, QuadRule, dblquad, quad, simpson, trapezoid},
    interp::{Bicubic2D, Bilinear2D, Linear1D, SplineBoundary, akima, cubic_spline, pchip},
    linalg::{
        ComplexMatrix, Matrix, NormKind, cholesky, cond, det, eig_general, eig_symmetric, inv,
        lstsq, norm, pinv, qr, rank, solve, solve_complex, svd,
    },
    ode::{OdeEvent, OdeMethod, OdeOptions, solve_ivp},
    optimize::{OptimizeOptions, l_bfgs_b, nelder_mead, slsqp},
    roots::{LmOptions, bisect, brentq, halley, hybr, levenberg_marquardt, newton, poly_roots},
    special,
    stats::{Distribution, linregress, mean, median, pearsonr, polyfit, quantile, std_dev, variance},
};

#[test]
fn linalg_full_suite_and_rowwise_residual_invariance() {
    let a = Matrix::new(3, 3, vec![4.0, 1.0, 2.0, 1.0, 3.0, 0.5, 2.0, 0.5, 5.0]).unwrap();
    let b = vec![1.0, 2.0, 3.0];
    let x = solve(&a, &b, 1e-10).unwrap();
    let ax = a.matvec(&x).unwrap();
    for i in 0..3 {
        assert!((ax[i] - b[i]).abs() < 1e-13);
    }

    // Inconsistent zero-row system masked by giant 1e14 row MUST fail!
    let a_bad = Matrix::new(2, 2, vec![1e14, 0.0, 0.0, 0.0]).unwrap();
    let b_bad = vec![1e14, 1.0];
    assert!(matches!(solve(&a_bad, &b_bad, 1e-6), Err(NumError::SingularMatrix(_))));
    assert!(matches!(
        lstsq(&a_bad, &b_bad, None, true, 1e-6),
        Err(NumError::SingularMatrix(_))
    ));

    // Real A with complex RHS preserves tiny 1e-16i alongside 1e14 real part!
    let ac = ComplexMatrix::new(
        2,
        2,
        vec![
            Complex64::new(2.0, 0.0),
            Complex64::new(0.0, 0.0),
            Complex64::new(0.0, 0.0),
            Complex64::new(4.0, 0.0),
        ],
    )
    .unwrap();
    let bc = vec![Complex64::new(2e14, 2e-16), Complex64::new(4e14, 4e-16)];
    let xc = solve_complex(&ac, &bc, 1e-10).unwrap();
    assert!((xc[0].re - 1e14).abs() < 1.0);
    assert!((xc[0].im - 1e-16).abs() < 1e-28);
    assert!((xc[1].im - 1e-16).abs() < 1e-28);

    // Cholesky, det, inv, QR, SVD, eigh, eig, cond, rank, pinv, norm
    let l = cholesky(&a).unwrap();
    let llt = l.mul(&l.transpose()).unwrap();
    for i in 0..9 {
        assert!((llt.data[i] - a.data[i]).abs() < 1e-13);
    }

    let d = det(&a).unwrap();
    let a_inv = inv(&a).unwrap();
    let id = a.mul(&a_inv).unwrap();
    for r in 0..3 {
        for c in 0..3 {
            let exp = if r == c { 1.0 } else { 0.0 };
            assert!((id.get(r, c) - exp).abs() < 1e-13);
        }
    }
    assert!((d - 44.0).abs() < 1e-12);

    let qr_res = qr(&a, true).unwrap();
    let qr_prod = qr_res.q.mul(&qr_res.r).unwrap();
    for i in 0..9 {
        assert!((qr_prod.data[i] - a.data[i]).abs() < 1e-13);
    }

    let svd_res = svd(&a, false).unwrap();
    assert_eq!(rank(&a, None).unwrap(), 3);
    assert!((cond(&a, NormKind::L2).unwrap() - svd_res.s[0] / svd_res.s[2]).abs() < 1e-12);
    assert!(norm(&a, NormKind::Frobenius).unwrap() > 0.0);

    let eigh = eig_symmetric(&a).unwrap();
    assert!(eigh.values[0] <= eigh.values[1] && eigh.values[1] <= eigh.values[2]);
    let rot = Matrix::new(2, 2, vec![0.0, -1.0, 1.0, 0.0]).unwrap();
    let eig = eig_general(&rot).unwrap();
    assert!((eig.values[0].re).abs() < 1e-13);
    assert!((eig.values[0].im.abs() - 1.0).abs() < 1e-13);

    let rect = Matrix::new(3, 2, vec![1.0, 0.0, 0.0, 2.0, 0.0, 0.0]).unwrap();
    let p = pinv(&rect, None).unwrap();
    assert!((p.get(0, 0) - 1.0).abs() < 1e-14);
    assert!((p.get(1, 1) - 0.5).abs() < 1e-14);
}

#[test]
fn ode_rk45_dop853_radau_bdf_and_stiff_benchmarks() {
    // 1. Harmonic oscillator with RK45 & DOP853 + terminal zero-crossing event
    let rhs_ho = |_t: f64, y: &[f64]| Ok(vec![y[1], -y[0]]);
    let mut ev_fn = |_t: f64, y: &[f64]| Ok(y[0]);
    let opts_rk = OdeOptions {
        method: OdeMethod::Rk45,
        rtol: 1e-10,
        atol: vec![1e-12],
        t_eval: Some(vec![0.0, 0.5, 1.0, 1.5]),
        ..Default::default()
    };
    let sol_rk = solve_ivp(
        rhs_ho,
        (0.0, 5.0),
        &[1.0, 0.0],
        &opts_rk,
        None::<fn(f64, &[f64]) -> Result<Vec<f64>, NumError>>,
        vec![OdeEvent {
            func: &mut ev_fn,
            terminal: true,
            direction: -1.0,
        }],
    )
    .unwrap();
    assert_eq!(sol_rk.status, 1);
    assert!((sol_rk.t_events[0][0] - PI / 2.0).abs() < 1e-9);

    let opts_dop = OdeOptions {
        method: OdeMethod::Dop853,
        rtol: 1e-12,
        atol: vec![1e-14],
        ..Default::default()
    };
    let sol_dop = solve_ivp(
        rhs_ho,
        (0.0, 2.0 * PI),
        &[1.0, 0.0],
        &opts_dop,
        None::<fn(f64, &[f64]) -> Result<Vec<f64>, NumError>>,
        vec![],
    )
    .unwrap();
    let y_end = sol_dop.y.last().unwrap();
    assert!((y_end[0] - 1.0).abs() < 1e-11);
    assert!(y_end[1].abs() < 1e-11);

    // 2. Stiff Robertson chemical kinetics on [0, 1e4] with Radau IIA and BDF
    let robertson = |_t: f64, y: &[f64]| {
        Ok(vec![
            -0.04 * y[0] + 1e4 * y[1] * y[2],
            0.04 * y[0] - 1e4 * y[1] * y[2] - 3e7 * y[1] * y[1],
            3e7 * y[1] * y[1],
        ])
    };
    let opts_radau = OdeOptions {
        method: OdeMethod::Radau,
        rtol: 1e-7,
        atol: vec![1e-10, 1e-12, 1e-10],
        ..Default::default()
    };
    let sol_rad = solve_ivp(
        robertson,
        (0.0, 1e4),
        &[1.0, 0.0, 0.0],
        &opts_radau,
        None::<fn(f64, &[f64]) -> Result<Vec<f64>, NumError>>,
        vec![],
    )
    .unwrap();
    let yr = sol_rad.y.last().unwrap();
    // Conservation y0 + y1 + y2 = 1 and exact reference at t = 1e4: y0 ~ 0.107300429
    assert!((yr[0] + yr[1] + yr[2] - 1.0).abs() < 1e-9);
    assert!((yr[0] - 0.107300429).abs() < 1e-5, "Radau Robertson y0={}", yr[0]);

    let opts_bdf = OdeOptions {
        method: OdeMethod::Bdf,
        rtol: 1e-7,
        atol: vec![1e-10, 1e-12, 1e-10],
        ..Default::default()
    };
    let sol_bdf = solve_ivp(
        robertson,
        (0.0, 1e4),
        &[1.0, 0.0, 0.0],
        &opts_bdf,
        None::<fn(f64, &[f64]) -> Result<Vec<f64>, NumError>>,
        vec![],
    )
    .unwrap();
    let yb = sol_bdf.y.last().unwrap();
    assert!((yb[0] + yb[1] + yb[2] - 1.0).abs() < 1e-8);
    assert!((yb[0] - yr[0]).abs() < 1e-4, "BDF vs Radau diff: {} vs {}", yb[0], yr[0]);

    // 3. Stiff Van der Pol oscillator mu = 1000 on [0, 50] with Radau IIA
    let vdp = |_t: f64, y: &[f64]| Ok(vec![y[1], 1000.0 * (1.0 - y[0] * y[0]) * y[1] - y[0]]);
    let sol_vdp = solve_ivp(
        vdp,
        (0.0, 50.0),
        &[2.0, 0.0],
        &OdeOptions {
            method: OdeMethod::Radau,
            rtol: 1e-6,
            atol: vec![1e-9],
            ..Default::default()
        },
        None::<fn(f64, &[f64]) -> Result<Vec<f64>, NumError>>,
        vec![],
    )
    .unwrap();
    assert!(sol_vdp.success && sol_vdp.nsteps < 500);
}

#[test]
fn roots_and_optimization_safety_checks() {
    // brentq rejects flat underflow exp(-1000) == 0.0
    assert!(brentq(|x| Ok((-x).exp()), 1.0, 1000.0, 1e-12, 1e-12, 100).is_err());
    assert!(brentq(|x| Ok((-x).exp()), 900.0, 1100.0, 1e-12, 1e-12, 100).is_err());

    // Genuine roots
    let r1 = brentq(|x| Ok(x.cos() - x), 0.0, 1.0, 1e-14, 1e-14, 100).unwrap();
    assert!((r1.root - 0.7390851332151607).abs() < 1e-13);
    let r2 = bisect(|x| Ok(x * x - 2.0), 1.0, 2.0, 1e-13, 1e-13, 100).unwrap();
    assert!((r2.root - 2.0_f64.sqrt()).abs() < 1e-12);
    let r3 = newton(|x| Ok(x * x * x - 2.0), Some(|x| Ok(3.0 * x * x)), 1.5, 1e-14, 50).unwrap();
    assert!((r3.root - 2.0_f64.cbrt()).abs() < 1e-13);
    let r4 = halley(|x| Ok(x.exp() - 2.0), None::<fn(f64) -> Result<f64, NumError>>, None::<fn(f64) -> Result<f64, NumError>>, 0.5, 1e-14, 50).unwrap();
    assert!((r4.root - 2.0_f64.ln()).abs() < 1e-13);

    // Polynomial roots: (x - 1)(x^2 + 1) = x^3 - x^2 + x - 1
    let pr = poly_roots(&[1.0, -1.0, 1.0, -1.0]).unwrap();
    assert_eq!(pr.len(), 3);
    for z in &pr {
        let p = z * z * z - z * z + z - Complex64::new(1.0, 0.0);
        assert!(p.norm() < 1e-13);
    }

    // Powell dogleg hybr & Levenberg-Marquardt
    let hres = hybr(
        |x| Ok(vec![x[0] * x[0] + x[1] * x[1] - 4.0, x[0] - x[1]]),
        &[1.0, 0.5],
        1e-12,
        200,
    )
    .unwrap();
    assert!(hres.converged);
    assert!((hres.x[0] - 2.0_f64.sqrt()).abs() < 1e-11);

    let lm = levenberg_marquardt(
        |x| Ok(vec![10.0 * (x[1] - x[0] * x[0]), 1.0 - x[0]]),
        &[-1.2, 1.0],
        &LmOptions::default(),
    )
    .unwrap();
    assert!(lm.converged);
    assert!((lm.x[0] - 1.0).abs() < 1e-9 && (lm.x[1] - 1.0).abs() < 1e-9);

    // Optimization: Rosenbrock via Nelder-Mead & L-BFGS-B + constrained SLSQP + unbounded rejection
    let rosen = |x: &[f64]| Ok((1.0 - x[0]).powi(2) + 100.0 * (x[1] - x[0] * x[0]).powi(2));
    let nm = nelder_mead(rosen, &[-1.2, 1.0], &OptimizeOptions::default()).unwrap();
    assert!((nm.x[0] - 1.0).abs() < 1e-5 && (nm.x[1] - 1.0).abs() < 1e-5);

    let lb = l_bfgs_b(
        rosen,
        None::<fn(&[f64]) -> Result<Vec<f64>, NumError>>,
        &[-1.2, 1.0],
        Some(&[(0.0, 0.5), (0.0, 2.0)]),
        &OptimizeOptions::default(),
    )
    .unwrap();
    assert!((lb.x[0] - 0.5).abs() < 1e-6);

    // Scale-invariant unbounded detection (1e-20 * x)
    let unb = l_bfgs_b(
        |x: &[f64]| Ok(1e-20 * x[0]),
        None::<fn(&[f64]) -> Result<Vec<f64>, NumError>>,
        &[0.0],
        None,
        &OptimizeOptions::default(),
    );
    assert!(matches!(unb, Err(NumError::UnboundedProblem(_))));

    // Constrained SLSQP: min x^2 + y^2 s.t. x + y = 2 -> (1, 1)
    let sqp = slsqp(
        |x| Ok(x[0] * x[0] + x[1] * x[1]),
        &[0.0, 0.0],
        None,
        |x| Ok(vec![x[0] + x[1] - 2.0]),
        |_x| Ok(vec![]),
        &OptimizeOptions::default(),
    )
    .unwrap();
    assert!(sqp.converged);
    assert!((sqp.x[0] - 1.0).abs() < 1e-6 && (sqp.x[1] - 1.0).abs() < 1e-6);

    // Infeasible SLSQP: x >= 2 and x <= 1 -> MUST fail
    let inf = slsqp(
        |x| Ok(x[0] * x[0]),
        &[1.5],
        None,
        |_x| Ok(vec![]),
        |x| Ok(vec![x[0] - 2.0, 1.0 - x[0]]),
        &OptimizeOptions::default(),
    );
    assert!(matches!(inf, Err(NumError::InfeasibleProblem(_))));
}

#[test]
fn integrate_interp_fft_special_stats_and_expr() {
    // Quadrature: exact degree-30 polynomial on G10K21, degree-22 on G7K15, (-inf, +inf) Gaussian
    let q_poly = quad(
        |x| Ok(x.powi(30)),
        -1.0,
        1.0,
        &QuadOptions {
            rule: QuadRule::G10K21,
            limit: 1,
            ..Default::default()
        },
    )
    .unwrap();
    assert!((q_poly.value - 2.0 / 31.0).abs() < 1e-14);

    let q_gk15 = quad(
        |x| Ok(x.powi(22)),
        -1.0,
        1.0,
        &QuadOptions {
            rule: QuadRule::G7K15,
            limit: 1,
            ..Default::default()
        },
    )
    .unwrap();
    assert!((q_gk15.value - 2.0 / 23.0).abs() < 1e-14);

    let q_inf = quad(|x| Ok((-x * x).exp()), f64::NEG_INFINITY, f64::INFINITY, &QuadOptions::default()).unwrap();
    assert!((q_inf.value - PI.sqrt()).abs() < 1e-10);

    let q2 = dblquad(|x, y| Ok(x * y), 0.0, 2.0, |_| 0.0, |x| x, &QuadOptions::default()).unwrap();
    assert!((q2.value - 2.0).abs() < 1e-11);

    let xs = vec![0.0, 0.5, 1.0, 1.5, 2.0];
    let ys: Vec<f64> = xs.iter().map(|x| x * x).collect();
    assert!((simpson(&ys, Some(&xs), 0.5).unwrap() - 8.0 / 3.0).abs() < 1e-13);
    assert!(trapezoid(&ys, Some(&xs), 0.5).unwrap() > 2.6);

    // Interpolation
    let lin = Linear1D::new(vec![0.0, 1.0, 2.0], vec![0.0, 2.0, 4.0], true).unwrap();
    assert!((lin.eval(0.5) - 1.0).abs() < 1e-15);
    let sp = cubic_spline(&xs, &ys, SplineBoundary::NotAKnot).unwrap();
    assert!((sp.eval(1.25) - 1.5625).abs() < 1e-13);
    assert!((sp.integrate(0.0, 2.0) - 8.0 / 3.0).abs() < 1e-13);
    let pc = pchip(&xs, &ys).unwrap();
    assert!((pc.eval(1.0) - 1.0).abs() < 1e-15);
    let ak = akima(&xs, &ys, false).unwrap();
    assert!((ak.eval(1.0) - 1.0).abs() < 1e-15);
    let g2 = Bilinear2D::new(vec![0.0, 1.0], vec![0.0, 1.0], vec![0.0, 1.0, 1.0, 2.0]).unwrap();
    assert!((g2.eval(0.5, 0.5) - 1.0).abs() < 1e-15);
    let gx = vec![0.0, 1.0, 2.0, 3.0];
    let mut gz = Vec::new();
    for &x in &gx {
        for &y in &gx {
            gz.push(x * x + y * y);
        }
    }
    let bc2 = Bicubic2D::new(gx.clone(), gx, &gz).unwrap();
    assert!((bc2.eval(1.5, 2.5).unwrap() - (2.25 + 6.25)).abs() < 1e-12);

    // FFT prime length 17, RFFT/IRFFT, FFT2, DCT/IDCT, Convolve
    let sig: Vec<Complex64> = (0..17).map(|i| Complex64::new((i as f64).sin(), 0.2 * i as f64)).collect();
    let rec = ifft(&fft(&sig).unwrap()).unwrap();
    for (a, b) in sig.iter().zip(rec.iter()) {
        assert!((a - b).norm() < 1e-13);
    }
    let real_sig: Vec<f64> = (0..19).map(|i| (0.3 * i as f64).cos()).collect();
    let rec_r = irfft(&rfft(&real_sig).unwrap(), Some(19)).unwrap();
    for (a, b) in real_sig.iter().zip(rec_r.iter()) {
        assert!((a - b).abs() < 1e-13);
    }
    let g2c: Vec<Complex64> = (0..15).map(|i| Complex64::new(i as f64, -(i as f64))).collect();
    let g2_rec = ifft2(&fft2(&g2c, 3, 5).unwrap(), 3, 5).unwrap();
    for (a, b) in g2c.iter().zip(g2_rec.iter()) {
        assert!((a - b).norm() < 1e-13);
    }
    let dct_rec = idct(&dct(&real_sig, true).unwrap(), true).unwrap();
    for (a, b) in real_sig.iter().zip(dct_rec.iter()) {
        assert!((a - b).abs() < 1e-13);
    }
    assert_eq!(convolve(&[1.0, 2.0, 3.0], &[0.0, 1.0, 0.5], ConvolveMode::Full).unwrap(), vec![0.0, 1.0, 2.5, 4.0, 1.5]);

    // Special functions
    assert!((special::gamma(5.0) - 24.0).abs() < 1e-13);
    assert!((special::erf(special::erfinv(0.75)) - 0.75).abs() < 1e-14);
    assert!((special::j0(0.0) - 1.0).abs() < 1e-15);
    assert!((special::j0(2.404825557695773)).abs() < 1e-13);
    assert!((special::i0(0.0) - 1.0).abs() < 1e-15);
    assert!((special::k0(1.0) - 0.42102443824070834).abs() < 1e-13);
    assert!((special::ai(0.0) - 0.3550280538878172).abs() < 1e-13);
    assert!((special::bi(0.0) - 0.6149266274460007).abs() < 1e-13);
    assert!((special::legendre_p(3, 0.5) - (-0.4375)).abs() < 1e-15);

    // Stats & all 12 distributions roundtrip CDF(PPF(p)) == p
    let dists = [
        Distribution::Normal { mu: 2.0, sigma: 1.5 },
        Distribution::StudentT { df: 7.0 },
        Distribution::Chi2 { df: 5.0 },
        Distribution::F { d1: 4.0, d2: 9.0 },
        Distribution::Weibull { k: 2.5, scale: 3.0 },
        Distribution::LogNormal { mu: 0.3, sigma: 0.8 },
        Distribution::Exponential { scale: 2.0 },
        Distribution::Uniform { a: -1.0, b: 4.0 },
        Distribution::Gamma { alpha: 3.5, scale: 1.2 },
        Distribution::Beta { a: 2.0, b: 5.0 },
    ];
    for dist in dists {
        for &p in &[0.05, 0.25, 0.5, 0.9, 0.99] {
            let x = dist.ppf(p).unwrap();
            let c = dist.cdf(x).unwrap();
            assert!((c - p).abs() < 1e-10, "dist={dist:?}, p={p}, x={x}, cdf={c}");
        }
        assert!(dist.mean().unwrap().is_finite());
        assert!(dist.var().unwrap().is_finite());
    }
    let pois = Distribution::Poisson { lambda: 4.5 };
    assert!((pois.mean().unwrap() - 4.5).abs() < 1e-15);
    assert_eq!(pois.ppf(0.5).unwrap(), 4.0);
    let bino = Distribution::Binomial { n: 20, p: 0.3 };
    assert!((bino.mean().unwrap() - 6.0).abs() < 1e-15);
    assert!((bino.var().unwrap() - 4.2).abs() < 1e-14);

    let data = vec![1.0, 2.0, 3.0, 4.0, 5.0];
    assert!((mean(&data).unwrap() - 3.0).abs() < 1e-15);
    assert!((variance(&data, 1).unwrap() - 2.5).abs() < 1e-15);
    assert!((std_dev(&data, 0).unwrap() - 2.0_f64.sqrt()).abs() < 1e-15);
    assert!((median(&data).unwrap() - 3.0).abs() < 1e-15);
    assert!((quantile(&data, 0.25).unwrap() - 2.0).abs() < 1e-15);
    let y_lin = vec![3.0, 5.0, 7.0, 9.0, 11.0];
    let (r, _) = pearsonr(&data, &y_lin).unwrap();
    assert!((r - 1.0).abs() < 1e-14);
    let lr = linregress(&data, &y_lin).unwrap();
    assert!((lr.slope - 2.0).abs() < 1e-14 && (lr.intercept - 1.0).abs() < 1e-14);
    let pf = polyfit(&data, &y_lin, 1).unwrap();
    assert!((pf[0] - 2.0).abs() < 1e-13 && (pf[1] - 1.0).abs() < 1e-13);

    // Bytecode expression compiler
    let ce = CompiledExpr::compile("sin(x)^2 + cos(x)^2 + j0(0)", &["x".to_owned()]).unwrap();
    assert!((ce.eval(&[1.234]).unwrap() - 2.0).abs() < 1e-14);
    let cve = CompiledVectorExpr::compile(
        &["-0.04*y0 + 1e4*y1*y2".to_owned(), "3e7*y1^2".to_owned()],
        &["t".to_owned(), "y0".to_owned(), "y1".to_owned(), "y2".to_owned()],
    )
    .unwrap();
    let mut stack = Vec::new();
    let ev = cve.eval_into(&[0.0, 1.0, 0.0, 0.0], &mut stack).unwrap();
    assert!((ev[0] + 0.04).abs() < 1e-15 && ev[1] == 0.0);
}
