use openmath_cas::{
    api_cancel, api_coeffs, api_collect, api_diff, api_eval_float, api_evaluate_symbolic,
    api_expand, api_factor, api_fourier, api_integrate, api_invfourier, api_invlaplace,
    api_invztrans, api_laplace, api_limit, api_matrix_det, api_matrix_eigenvals, api_matrix_inv,
    api_matrix_rref, api_matrix_solve, api_parfrac, api_rewrite, api_series, api_simplify,
    api_solve, api_solve_system, api_to_latex, api_ztrans,
};

#[test]
fn test_exact_rational_no_cancellation_loss() {
    assert_eq!(
        api_simplify("10^12 + x^2 + 0.0005 - 10^12", None).unwrap(),
        "x**2 + 1/2000"
    );
    assert_eq!(
        api_simplify("10^20 + 1/3 - 10^20 + 2/3", None).unwrap(),
        "1"
    );
    assert_eq!(
        api_simplify("(10^15 + x + 1e-6) - 10^15", None).unwrap(),
        "x + 1/1000000"
    );
}

#[test]
fn test_dos_and_sandbox_rejection() {
    let bad = [
        "().__class__.__base__.__subclasses__()",
        "__import__('os').system('echo pwned')",
        "eval('2 + 2')",
        "open('pyproject.toml')",
        "[x for x in (1, 2, 3)]",
        "(lambda x: x)(5)",
        "x.__class__",
        "10**1000000",
        &format!("{}x{}", "(".repeat(100), ")".repeat(100)),
        &"x + ".repeat(5000),
    ];
    for payload in bad {
        assert!(
            api_simplify(payload, None).is_err(),
            "Expected sandbox error for payload: {payload}"
        );
    }
    // Excessive expand degree must be blocked
    assert!(api_expand("(x + 1)^200").is_err());
}

#[test]
fn test_simplify_assumptions_and_trig() {
    assert_eq!(api_simplify("sin(x)^2 + cos(x)^2", None).unwrap(), "1");
    assert_eq!(api_simplify("cosh(x)^2 - sinh(x)^2", None).unwrap(), "1");
    assert_eq!(
        api_simplify("sqrt(x^2)", Some(&["x>0".to_owned()])).unwrap(),
        "x"
    );
    assert_eq!(
        api_simplify("sqrt(x^2)", Some(&["x<0".to_owned()])).unwrap(),
        "-x"
    );
    assert_eq!(
        api_simplify("sqrt(x^2)", Some(&["x=real".to_owned()])).unwrap(),
        "Abs(x)"
    );
    assert_eq!(
        api_simplify("ln(exp(x))", Some(&["x=real".to_owned()])).unwrap(),
        "x"
    );
    assert_eq!(
        api_simplify("sin(n*pi)", Some(&["n=integer".to_owned()])).unwrap(),
        "0"
    );
    assert_eq!(
        api_simplify("abs(a) + sqrt(a^2)", Some(&["positive".to_owned()])).unwrap(),
        "2*a"
    );
}

#[test]
fn test_polynomial_algebra_factor_cancel_parfrac() {
    assert_eq!(api_expand("(x + 2)^3").unwrap(), "x**3 + 6*x**2 + 12*x + 8");
    let f1 = api_factor("x^2 - 5*x + 6").unwrap();
    assert!(f1.contains("x - 2") && f1.contains("x - 3"), "got {f1}");

    // Sophie Germain quartic factorization over Q!
    let f_sg = api_factor("x^4 + 4").unwrap();
    assert!(
        f_sg.contains("x**2 - 2*x + 2") && f_sg.contains("x**2 + 2*x + 2"),
        "got {f_sg}"
    );

    // Difference of squares & grouping
    let f_mv = api_factor("a*x + a*y + b*x + b*y").unwrap();
    assert!(f_mv.contains("a + b") && f_mv.contains("x + y"), "got {f_mv}");

    assert_eq!(api_cancel("(x^2 - 1)/(x - 1)").unwrap(), "x + 1");
    assert_eq!(api_cancel("(x^2 - y^2)/(x - y)").unwrap(), "x + y");

    let col = api_collect("(a + b)*x^2 + c*x + d*x^2 + 2", "x").unwrap();
    assert!(col.contains("x**2") && col.contains("a + b + d"), "got {col}");

    let cs = api_coeffs("(x + 2)^3", "x").unwrap();
    assert_eq!(cs, vec!["8", "12", "6", "1"]);

    // Partial fractions: simple, repeated, and quadratic
    let pf1 = api_parfrac("1 / (s * (s + 2))", "s").unwrap();
    assert!(pf1.contains("2*s") && pf1.contains("s + 2"), "got {pf1}");
    let pf2 = api_parfrac("1 / (s * (s + 1)^2)", "s").unwrap();
    assert!(pf2.contains("1/s") && pf2.contains("(s + 1)**2"), "got {pf2}");
    let pf3 = api_parfrac("1 / (s * (s^2 + 4))", "s").unwrap();
    assert!(pf3.contains("4*s") && pf3.contains("s**2 + 4"), "got {pf3}");
}

#[test]
fn test_calculus_diff_integrate_series_limit() {
    assert_eq!(api_diff("x^4", "x", 3).unwrap(), "24*x");
    let d_ec = api_diff("exp(-2*x)*cos(3*x)", "x", 1).unwrap();
    assert!(
        d_ec.contains("-2*") && d_ec.contains("cos(3*x)") && d_ec.contains("- 3*") && d_ec.contains("sin(3*x)") && d_ec.contains("exp(-2*x)"),
        "got {d_ec}"
    );

    // Indefinite integration
    let i_rat = api_integrate("1 / (x^2 - 1)", "x", None, None, None).unwrap();
    assert!(i_rat.contains("log("), "got {i_rat}");
    let i_parts = api_integrate("x * exp(2*x)", "x", None, None, None).unwrap();
    assert!(i_parts.contains("exp(2*x)"), "got {i_parts}");
    let i_cyc = api_integrate("exp(x) * sin(x)", "x", None, None, None).unwrap();
    assert!(i_cyc.contains("sin(x)") && i_cyc.contains("cos(x)"), "got {i_cyc}");
    let i_sub = api_integrate("2*x * exp(x^2)", "x", None, None, None).unwrap();
    assert_eq!(i_sub, "exp(x**2)");

    // Definite & improper integrals
    assert_eq!(api_integrate("x^2", "x", Some("0"), Some("3"), None).unwrap(), "9");
    assert_eq!(
        api_integrate("exp(-2*x)", "x", Some("0"), Some("oo"), None).unwrap(),
        "1/2"
    );
    assert_eq!(
        api_integrate("exp(-x^2)", "x", Some("-oo"), Some("oo"), None).unwrap(),
        "sqrt(pi)"
    );

    // Series
    assert_eq!(
        api_series("sin(x)", "x", "0", 6).unwrap(),
        "x**5/120 - x**3/6 + x"
    );
    assert_eq!(
        api_series("exp(x)", "x", "0", 4).unwrap(),
        "x**3/6 + x**2/2 + x + 1"
    );

    // Limits
    assert_eq!(api_limit("sin(x)/x", "x", "0", "both").unwrap(), "1");
    assert_eq!(api_limit("(1 - cos(x))/x^2", "x", "0", "both").unwrap(), "1/2");
    assert_eq!(api_limit("(1 + a/x)^x", "x", "oo", "both").unwrap(), "exp(a)");
    assert_eq!(
        api_limit("(3*x^2 + 2*x)/(5*x^2 - 1)", "x", "oo", "both").unwrap(),
        "3/5"
    );
}

#[test]
fn test_solvers_single_and_system() {
    assert_eq!(api_solve("x^2 - 5*x + 6 = 0", "x", None).unwrap(), vec!["2", "3"]);
    // Rational extraneous root x = 1 rejected!
    assert_eq!(
        api_solve("(x^2 - 1)/(x - 1) = 0", "x", None).unwrap(),
        vec!["-1"]
    );
    // Strict assume filtering (empty set stays empty!)
    assert!(
        api_solve("x^2 - 4 = 0", "x", Some(&["x > 3".to_owned()]))
            .unwrap()
            .is_empty()
    );
    assert_eq!(
        api_solve("x^2 - 4 = 0", "x", Some(&["1 < x < 5".to_owned()])).unwrap(),
        vec!["2"]
    );
    // Linear system
    let sys_lin = api_solve_system(
        &["2*x + y = 7".to_owned(), "x - y = 2".to_owned()],
        &["x".to_owned(), "y".to_owned()],
        None,
    )
    .unwrap();
    assert!(sys_lin.contains("\"x\":\"3\"") && sys_lin.contains("\"y\":\"1\""), "got {sys_lin}");
    // Nonlinear system
    let sys_nl = api_solve_system(
        &["x + y = 5".to_owned(), "x * y = 6".to_owned()],
        &["x".to_owned(), "y".to_owned()],
        None,
    )
    .unwrap();
    assert!(sys_nl.contains("\"x\":\"2\"") && sys_nl.contains("\"x\":\"3\""), "got {sys_nl}");
}

#[test]
fn test_integral_transforms_and_p109_invariants() {
    // Laplace & inverse Laplace
    let l1 = api_laplace("exp(-a*t)*sin(w*t)", "t", "s").unwrap();
    assert!(l1.contains("w") && (l1.contains("s + a") || l1.contains("a + s")), "got {l1}");
    let l_abs = api_laplace("abs(a) * t", "t", "s").unwrap();
    assert!(l_abs.contains("Abs(a)") && l_abs.contains("s**2"), "got {l_abs}");

    let il1 = api_invlaplace("1 / (s * (s + 2))", "s", "t").unwrap();
    assert!(il1.contains("1/2") && il1.contains("exp(-2*t)"), "got {il1}");
    let il2 = api_invlaplace("w / (s^2 + w^2)", "s", "t").unwrap();
    assert_eq!(il2, "sin(t*w)");

    // Fourier parity, shift, Abs preservation, and divergence rejection
    let f1 = api_fourier("exp(-a*abs(t))", "t", "w").unwrap();
    assert!(f1.contains("2*a") && f1.contains("a**2 + w**2"), "got {f1}");
    let f_even = api_fourier("1 / (1 + t^2)", "t", "w").unwrap();
    assert!(f_even.contains("pi") && f_even.contains("Abs(w)"), "got {f_even}");
    let f_odd = api_fourier("t / (1 + t^2)", "t", "w").unwrap();
    assert!(f_odd.contains("sign(w)") && f_odd.contains("Abs(w)"), "got {f_odd}");
    let f_abs = api_fourier("abs(a) * exp(-t^2)", "t", "w").unwrap();
    assert!(f_abs.contains("Abs(a)"), "got {f_abs}");
    assert!(api_fourier("exp(Abs(t))", "t", "w").is_err());
    assert!(api_fourier("exp(t^2)", "t", "w").is_err());

    let if1 = api_invfourier("1 / (a + I*w)", "w", "t").unwrap();
    assert!(if1.contains("exp(-a*t)") && if1.contains("Heaviside(t)"), "got {if1}");

    // Z-transform & inverse Z-transform
    let z1 = api_ztrans("n * a^n", "n", "z").unwrap();
    assert!(z1.contains("a*z") && z1.contains("z - a"), "got {z1}");
    let z_abs = api_ztrans("abs(a)", "n", "z").unwrap();
    assert!(z_abs.contains("Abs(a)"), "got {z_abs}");
    assert_eq!(api_invztrans("z / (z - a)", "z", "n").unwrap(), "a**n");
    assert_eq!(api_invztrans("z / (z - 1)^2", "z", "n").unwrap(), "n");
    let iz_cos = api_invztrans("z*(z - cos(w)) / (z^2 - 2*z*cos(w) + 1)", "z", "n").unwrap();
    assert_eq!(iz_cos, "cos(n*w)");
}

#[test]
fn test_symbolic_matrices_and_pipelines() {
    assert_eq!(
        api_matrix_det("matrix([[2*k, -k], [-k, 2*k]])").unwrap(),
        "3*k**2"
    );
    let inv = api_matrix_inv("matrix([[a, 0], [0, b]])").unwrap();
    assert!(inv.contains("1/a") && inv.contains("1/b"), "got {inv}");
    let eig = api_matrix_eigenvals("matrix([[2*k, -k], [-k, 2*k]])").unwrap();
    assert!(eig.contains(&"3*k".to_owned()) && eig.contains(&"k".to_owned()), "got {eig:?}");
    let rref = api_matrix_rref("matrix([[1, 2, 3], [2, 4, 6]])").unwrap();
    assert!(rref.contains("[1, 2, 3]") && rref.contains("[0, 0, 0]"), "got {rref}");
    let msol = api_matrix_solve("matrix([[2, 1], [1, 3]])", "[5, 5]").unwrap();
    assert_eq!(msol, "[2, 1]");

    // Chained Mathcad pipelines
    let p1 = api_evaluate_symbolic("sqrt(2)*sqrt(x^2) -> simplify, assume, x>0, float, 4", None, None, false).unwrap();
    assert!(p1.result_str.contains("1.414") && p1.result_str.contains('x') && !p1.result_str.contains("sqrt"), "got {:?}", p1);

    let p2 = api_evaluate_symbolic("2 / (s*(s + 2)) -> parfrac, s, invlaplace, s, t", None, None, false).unwrap();
    assert!(p2.result_str.contains("exp(-2*t)"), "got {:?}", p2);

    // High-precision float (>15 digits!)
    let pi_30 = api_eval_float("pi", 30).unwrap();
    assert!(pi_30.starts_with("3.14159265358979323846264338328"), "got {pi_30}");
    let sq2_25 = api_eval_float("sqrt(2)", 25).unwrap();
    assert!(sq2_25.starts_with("1.414213562373095048801689"), "got {sq2_25}");

    // Rewrite & LaTeX
    assert!(api_rewrite("cos(x)", "exp").unwrap().contains("exp"));
    assert!(api_rewrite("asinh(x)", "ln").unwrap().contains("log"));
    let tex = api_to_latex("(x + 2)^3").unwrap();
    assert!(tex.contains("x + 2") && tex.contains("^{3}"), "got {tex}");
}
